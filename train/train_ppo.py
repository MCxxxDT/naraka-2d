"""Two-stage GPU training for 200ms Fair Deep AI: BC warm-start -> Masked PPO + Self-Play."""

from __future__ import annotations

import copy
import json
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import DataLoader, TensorDataset

from blade_mind.ai.fsm_agent import RuleFSMAgent
from blade_mind.ai.gru_style import OnlineStyleClassifier
from blade_mind.ai.ppo_agent import BladeActorCritic
from blade_mind.core.config import (
    ACTION_REPEAT,
    COMBAT_ACTION_DIM,
    FAIR_DELAY_TICKS,
    MOVE_DIR_DIM,
    OBS_DIM,
)
from blade_mind.core.features import BaseAgent, compute_action_masks, extract_observation
from blade_mind.core.types import ActionCommand, ArenaSnapshot, CombatAction, FighterSnapshot, MoveDir
from blade_mind.engine.rl_env import HeadlessBladeEnv

OPPONENT_STYLES: Tuple[str, ...] = (
    "balanced",
    "white_rush",
    "blue_gamble",
    "parry_turtle",
    "feint_master",
)


class _SnapshotPolicyOpponent(BaseAgent):
    """Frozen past PPO checkpoint used in self-play opponent pool (strict 200ms delay)."""

    name = "SelfPlaySnapshot"
    delay_ticks = FAIR_DELAY_TICKS

    def __init__(self, state_dict: dict, hidden_dim: int, device: torch.device, seed: int = 0) -> None:
        self._device = device
        self._rng = np.random.default_rng(seed)
        self._model = BladeActorCritic(OBS_DIM, hidden_dim, MOVE_DIR_DIM, COMBAT_ACTION_DIM).to(device)
        self._model.load_state_dict(state_dict)
        self._model.eval()
        self._tick = 0
        self._cached = ActionCommand()

    def reset(self) -> None:
        self._tick = 0
        self._cached = ActionCommand()

    def act(self, self_f: FighterSnapshot, opp_f: FighterSnapshot, arena: ArenaSnapshot) -> ActionCommand:
        self._tick += 1
        if (self._tick - 1) % ACTION_REPEAT != 0:
            return self._cached
        obs = extract_observation(self_f, opp_f, arena.pillars)
        m_mask, c_mask = compute_action_masks(self_f, opp_f)
        with torch.no_grad():
            obs_t = torch.from_numpy(obs).unsqueeze(0).to(self._device)
            mm_t = torch.from_numpy(m_mask).unsqueeze(0).to(self._device)
            cm_t = torch.from_numpy(c_mask).unsqueeze(0).to(self._device)
            m_act, c_act, _, _, _ = self._model.get_action_and_value(
                obs_t, mm_t, cm_t, temperature=0.95, deterministic=False
            )
        self._cached = ActionCommand(move_dir=MoveDir(int(m_act.item())), combat=CombatAction(int(c_act.item())))
        return self._cached


def collect_bc_demonstrations(
    num_episodes: int = 45,
    gru_path: str = "models/gru_style.pt",
    seed: int = 100,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Collect 200ms-fair expert demonstrations for Behavior Cloning warm-start."""
    rng = np.random.default_rng(seed)
    gru = OnlineStyleClassifier(model_path=gru_path, device="cpu")
    obs_list, mm_list, cm_list, ma_list, ca_list = [], [], [], [], []

    for ep in range(num_episodes):
        ep_seed = int(rng.integers(0, 1_000_000))
        opp_style = OPPONENT_STYLES[ep % len(OPPONENT_STYLES)]
        teacher_style = "balanced" if ep % 3 != 0 else "feint_master"
        teacher = RuleFSMAgent(style=teacher_style, seed=ep_seed + 3)
        opp = RuleFSMAgent(style=opp_style, seed=ep_seed + 7)

        env = HeadlessBladeEnv(
            opponent=opp,
            agent_delay_ticks=FAIR_DELAY_TICKS,
            single_round=True,
            seed=ep_seed,
        )
        gru.reset()
        env.set_style_probs((0.25, 0.25, 0.25, 0.25))
        obs, info = env.reset(seed=ep_seed)
        teacher.reset()
        done = False

        while not done:
            self_f, opp_f, arena = env.engine.delay_buffer.get_perceived_pair(0, FAIR_DELAY_TICKS)
            style_probs = gru.update(opp_delayed=opp_f, self_realtime=self_f)
            env.set_style_probs(style_probs)
            obs = extract_observation(self_f, opp_f, arena.pillars, style_probs)
            cmd = teacher.act(self_f, opp_f, arena)
            m_mask = info["move_mask"]
            c_mask = info["combat_mask"]

            m_act = int(cmd.move_dir) if m_mask[int(cmd.move_dir)] else 0
            c_act = int(cmd.combat) if c_mask[int(cmd.combat)] else 0

            # Only record informative decision states where at least >1 action is legal
            if int(m_mask.sum()) > 1 or int(c_mask.sum()) > 1:
                obs_list.append(obs)
                mm_list.append(m_mask)
                cm_list.append(c_mask)
                ma_list.append(m_act)
                ca_list.append(c_act)

            obs, _rew, terminated, truncated, info = env.step(m_act, c_act)
            done = terminated or truncated

    return (
        np.asarray(obs_list, dtype=np.float32),
        np.asarray(mm_list, dtype=np.bool_),
        np.asarray(cm_list, dtype=np.bool_),
        np.asarray(ma_list, dtype=np.int64),
        np.asarray(ca_list, dtype=np.int64),
    )


def run_bc_warmstart(
    model: BladeActorCritic,
    device: torch.device,
    gru_path: str = "models/gru_style.pt",
    episodes: int = 45,
    epochs: int = 18,
    batch_size: int = 256,
    seed: int = 100,
) -> float:
    """Warm-start policy heads via masked supervised Behavior Cloning."""
    print(f"[BC] Collecting {episodes} fair-200ms demonstration episodes...")
    obs, mm, cm, ma, ca = collect_bc_demonstrations(episodes, gru_path=gru_path, seed=seed)
    print(f"[BC] Dataset size: {len(obs)} transitions. Pretraining for {epochs} epochs on {device}...")

    ds = TensorDataset(
        torch.from_numpy(obs),
        torch.from_numpy(mm),
        torch.from_numpy(cm),
        torch.from_numpy(ma),
        torch.from_numpy(ca),
    )
    loader = DataLoader(ds, batch_size=batch_size, shuffle=True)
    opt = torch.optim.AdamW(model.parameters(), lr=2.0e-3, weight_decay=1e-4)
    ce = nn.CrossEntropyLoss()

    model.train()
    last_loss = 0.0
    for ep in range(1, epochs + 1):
        ep_loss = 0.0
        n = 0
        for b_obs, b_mm, b_cm, b_ma, b_ca in loader:
            b_obs, b_mm, b_cm = b_obs.to(device), b_mm.to(device), b_cm.to(device)
            b_ma, b_ca = b_ma.to(device), b_ca.to(device)
            m_logits, c_logits, _ = model(b_obs)
            m_logits = BladeActorCritic.apply_mask(m_logits, b_mm)
            c_logits = BladeActorCritic.apply_mask(c_logits, b_cm)
            loss = ce(m_logits, b_ma) + 1.5 * ce(c_logits, b_ca)
            opt.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            ep_loss += float(loss.item()) * len(b_obs)
            n += len(b_obs)
        last_loss = ep_loss / max(1, n)
        if ep % 6 == 0 or ep == epochs:
            print(f"[BC] Epoch {ep:02d}/{epochs} | loss={last_loss:.4f}")
    return last_loss


def evaluate_policy_vs_fsm(
    model: BladeActorCritic,
    device: torch.device,
    gru_path: str = "models/gru_style.pt",
    episodes_per_style: int = 4,
    seed: int = 777,
) -> Dict[str, float]:
    """Quick deterministic benchmark against balanced + 4 style Rule FSMs (strict 200ms)."""
    cpu_dev = torch.device("cpu")
    eval_model = BladeActorCritic(
        model.obs_dim, model.hidden_dim, MOVE_DIR_DIM, COMBAT_ACTION_DIM
    ).to(cpu_dev)
    eval_model.load_state_dict({k: v.detach().cpu() for k, v in model.state_dict().items()})
    eval_model.eval()
    gru = OnlineStyleClassifier(model_path=gru_path, device="cpu", infer_every=4)
    wins = 0
    total = 0
    hp_margins: List[float] = []
    parries = 0
    feints = 0
    ep_rewards: List[float] = []

    for s_idx, style in enumerate(OPPONENT_STYLES):
        for k in range(episodes_per_style):
            ep_seed = seed + s_idx * 100 + k
            opp = RuleFSMAgent(style=style, seed=ep_seed + 13)
            env = HeadlessBladeEnv(
                opponent=opp,
                agent_delay_ticks=FAIR_DELAY_TICKS,
                single_round=True,
                seed=ep_seed,
            )
            gru.reset()
            env.set_style_probs((0.25, 0.25, 0.25, 0.25))
            obs, info = env.reset(seed=ep_seed)
            done = False
            ep_rew = 0.0
            while not done:
                self_f, opp_f, arena = env.engine.delay_buffer.get_perceived_pair(0, FAIR_DELAY_TICKS)
                sp = gru.update(opp_delayed=opp_f, self_realtime=self_f)
                env.set_style_probs(sp)
                obs = extract_observation(self_f, opp_f, arena.pillars, sp)
                with torch.no_grad():
                    obs_t = torch.from_numpy(obs).unsqueeze(0)
                    mm_t = torch.from_numpy(info["move_mask"]).unsqueeze(0)
                    cm_t = torch.from_numpy(info["combat_mask"]).unsqueeze(0)
                    m_act, c_act, _, _, _ = eval_model.get_action_and_value(
                        obs_t, mm_t, cm_t, temperature=0.75, deterministic=True
                    )
                obs, rew, terminated, truncated, info = env.step(
                    int(m_act.item()), int(c_act.item())
                )
                ep_rew += rew
                done = terminated or truncated

            total += 1
            if info.get("winner") == 0:
                wins += 1
            snap = info.get("arena")
            if snap is not None:
                hp_margins.append(snap.fighters[0].hp - snap.fighters[1].hp)
            stats = info.get("stats")
            if stats is not None:
                parries += int(stats.parry_successes[0])
                feints += int(stats.feint_cancels[0])
            ep_rewards.append(ep_rew)

    return {
        "win_rate": wins / max(1, total),
        "avg_hp_margin": float(np.mean(hp_margins)) if hp_margins else 0.0,
        "avg_reward": float(np.mean(ep_rewards)) if ep_rewards else 0.0,
        "parries_per_round": parries / max(1, total),
        "feints_per_round": feints / max(1, total),
    }


def train_ppo(
    num_updates: int = 35,
    rollout_steps: int = 2048,
    ppo_epochs: int = 4,
    num_minibatches: int = 8,
    hidden_dim: int = 192,
    bc_episodes: int = 45,
    seed: int = 42,
    gru_path: str = "models/gru_style.pt",
    save_path: str = "models/ppo_fair_200ms.pt",
    log_path: str = "results/ppo_training_log.json",
) -> Dict[str, object]:
    """Train 200ms Fair PPO with BC warm-start, masked dual heads, and self-play pool."""
    t0 = time.perf_counter()
    torch.manual_seed(seed)
    np.random.seed(seed)
    rng = np.random.default_rng(seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"[PPO] Starting 200ms Fair RL training on {device} (updates={num_updates}, batch={rollout_steps})")

    model = BladeActorCritic(OBS_DIM, hidden_dim, MOVE_DIR_DIM, COMBAT_ACTION_DIM).to(device)
    rollout_model = BladeActorCritic(OBS_DIM, hidden_dim, MOVE_DIR_DIM, COMBAT_ACTION_DIM).to(torch.device("cpu"))
    bc_loss = run_bc_warmstart(
        model, device=device, gru_path=gru_path, episodes=bc_episodes, epochs=18, seed=seed + 1
    )

    # Evaluate initial BC policy at update 0
    eval0 = evaluate_policy_vs_fsm(model, device=device, gru_path=gru_path, episodes_per_style=4)
    print(
        f"[PPO] Update 00 (post-BC) | win_rate={eval0['win_rate']*100:.1f}% "
        f"| hp_margin={eval0['avg_hp_margin']:+.1f} | avg_rew={eval0['avg_reward']:+.2f}"
    )

    optimizer = torch.optim.Adam(model.parameters(), lr=3.0e-4, eps=1e-5)
    gru = OnlineStyleClassifier(model_path=gru_path, device="cpu", infer_every=4)

    # Self-play snapshot pool
    self_play_pool: List[dict] = [copy.deepcopy({k: v.detach().cpu() for k, v in model.state_dict().items()})]

    def sample_opponent(update_idx: int) -> BaseAgent:
        sp_prob = 0.25 if update_idx >= 15 else 0.12
        if self_play_pool and float(rng.random()) < sp_prob:
            snap_sd = self_play_pool[int(rng.integers(0, len(self_play_pool)))]
            return _SnapshotPolicyOpponent(
                snap_sd, hidden_dim, device=torch.device("cpu"), seed=int(rng.integers(0, 1_000_000))
            )
        # Emphasize balanced FSM + full style diversity
        probs = [0.32, 0.17, 0.17, 0.17, 0.17]
        style = str(rng.choice(OPPONENT_STYLES, p=probs))
        return RuleFSMAgent(style=style, seed=int(rng.integers(0, 1_000_000)))

    # Rollout buffers
    buf_obs = np.zeros((rollout_steps, OBS_DIM), dtype=np.float32)
    buf_mm = np.zeros((rollout_steps, MOVE_DIR_DIM), dtype=np.bool_)
    buf_cm = np.zeros((rollout_steps, COMBAT_ACTION_DIM), dtype=np.bool_)
    buf_ma = np.zeros(rollout_steps, dtype=np.int64)
    buf_ca = np.zeros(rollout_steps, dtype=np.int64)
    buf_logp = np.zeros(rollout_steps, dtype=np.float32)
    buf_rew = np.zeros(rollout_steps, dtype=np.float32)
    buf_done = np.zeros(rollout_steps, dtype=np.float32)
    buf_val = np.zeros(rollout_steps, dtype=np.float32)

    gamma = 0.99
    gae_lambda = 0.95
    clip_coef = 0.20
    ent_coef = 0.012
    vf_coef = 0.50

    env = HeadlessBladeEnv(
        opponent=sample_opponent(1),
        agent_delay_ticks=FAIR_DELAY_TICKS,
        single_round=True,
        seed=seed,
    )
    gru.reset()
    env.set_style_probs((0.25, 0.25, 0.25, 0.25))
    obs, info = env.reset(seed=seed)

    best_score = eval0["win_rate"] * 1000.0 + eval0["avg_hp_margin"]
    best_state = {k: v.detach().cpu() for k, v in model.state_dict().items()}
    best_win_rate = eval0["win_rate"]

    logs: List[Dict[str, float]] = [
        {
            "update": 0,
            "total_decision_steps": 0,
            "train_ep_return": eval0["avg_reward"],
            "train_win_rate": eval0["win_rate"],
            "eval_win_rate": eval0["win_rate"],
            "eval_hp_margin": eval0["avg_hp_margin"],
            "eval_parries": eval0["parries_per_round"],
            "eval_feints": eval0["feints_per_round"],
            "policy_loss": 0.0,
            "value_loss": 0.0,
            "entropy": 0.0,
        }
    ]

    total_steps = 0
    cur_ep_ret = 0.0
    recent_ep_returns: List[float] = []
    recent_ep_wins: List[float] = []

    for update in range(1, num_updates + 1):
        # Cosine LR anneal
        frac = 1.0 - (update - 1) / max(1, num_updates)
        optimizer.param_groups[0]["lr"] = 3.0e-4 * (0.15 + 0.85 * frac)

        # Sync lightweight CPU shadow model for zero-transfer batch=1 rollouts
        rollout_model.load_state_dict({k: v.detach().cpu() for k, v in model.state_dict().items()})
        rollout_model.eval()
        for step in range(rollout_steps):
            self_f, opp_f, arena = env.engine.delay_buffer.get_perceived_pair(0, FAIR_DELAY_TICKS)
            sp = gru.update(opp_delayed=opp_f, self_realtime=self_f)
            env.set_style_probs(sp)
            obs = extract_observation(self_f, opp_f, arena.pillars, sp)

            buf_obs[step] = obs
            buf_mm[step] = info["move_mask"]
            buf_cm[step] = info["combat_mask"]

            with torch.no_grad():
                obs_t = torch.from_numpy(obs).unsqueeze(0)
                mm_t = torch.from_numpy(buf_mm[step]).unsqueeze(0)
                cm_t = torch.from_numpy(buf_cm[step]).unsqueeze(0)
                m_act, c_act, logp, _, val = rollout_model.get_action_and_value(obs_t, mm_t, cm_t)

            ma_i = int(m_act.item())
            ca_i = int(c_act.item())
            buf_ma[step] = ma_i
            buf_ca[step] = ca_i
            buf_logp[step] = float(logp.item())
            buf_val[step] = float(val.item())

            next_obs, rew, terminated, truncated, next_info = env.step(ma_i, ca_i)
            done = terminated or truncated
            buf_rew[step] = float(rew)
            buf_done[step] = float(done)
            cur_ep_ret += float(rew)
            total_steps += 1

            if done:
                recent_ep_returns.append(cur_ep_ret)
                recent_ep_wins.append(1.0 if next_info.get("winner") == 0 else 0.0)
                cur_ep_ret = 0.0
                env.set_opponent(sample_opponent(update))
                gru.reset()
                env.set_style_probs((0.25, 0.25, 0.25, 0.25))
                obs, info = env.reset(seed=int(rng.integers(0, 1_000_000)))
            else:
                obs, info = next_obs, next_info

        # Compute GAE advantages
        with torch.no_grad():
            next_val = float(rollout_model(torch.from_numpy(obs).unsqueeze(0))[2].item())
        advantages = np.zeros(rollout_steps, dtype=np.float32)
        last_gae = 0.0
        for t in reversed(range(rollout_steps)):
            next_non_terminal = 1.0 - buf_done[t]
            next_v = next_val if t == rollout_steps - 1 else buf_val[t + 1]
            delta = buf_rew[t] + gamma * next_v * next_non_terminal - buf_val[t]
            last_gae = delta + gamma * gae_lambda * next_non_terminal * last_gae
            advantages[t] = last_gae
        returns = advantages + buf_val

        # PPO minibatch updates on GPU
        b_obs_t = torch.from_numpy(buf_obs).to(device)
        b_mm_t = torch.from_numpy(buf_mm).to(device)
        b_cm_t = torch.from_numpy(buf_cm).to(device)
        b_ma_t = torch.from_numpy(buf_ma).to(device)
        b_ca_t = torch.from_numpy(buf_ca).to(device)
        b_logp_t = torch.from_numpy(buf_logp).to(device)
        b_adv_t = torch.from_numpy(advantages).to(device)
        b_ret_t = torch.from_numpy(returns).to(device)

        model.train()
        batch_inds = np.arange(rollout_steps)
        mb_size = rollout_steps // num_minibatches
        pg_losses, vf_losses, ent_vals = [], [], []

        for _ in range(ppo_epochs):
            rng.shuffle(batch_inds)
            for start in range(0, rollout_steps, mb_size):
                mb = batch_inds[start : start + mb_size]
                _, _, new_logp, entropy, new_val = model.get_action_and_value(
                    b_obs_t[mb], b_mm_t[mb], b_cm_t[mb], b_ma_t[mb], b_ca_t[mb]
                )
                logratio = new_logp - b_logp_t[mb]
                ratio = logratio.exp()

                mb_adv = b_adv_t[mb]
                mb_adv = (mb_adv - mb_adv.mean()) / (mb_adv.std() + 1e-8)

                pg1 = -mb_adv * ratio
                pg2 = -mb_adv * torch.clamp(ratio, 1.0 - clip_coef, 1.0 + clip_coef)
                pg_loss = torch.max(pg1, pg2).mean()
                vf_loss = 0.5 * ((new_val - b_ret_t[mb]) ** 2).mean()
                ent_loss = entropy.mean()

                loss = pg_loss + vf_coef * vf_loss - ent_coef * ent_loss
                optimizer.zero_grad()
                loss.backward()
                nn.utils.clip_grad_norm_(model.parameters(), 0.5)
                optimizer.step()

                pg_losses.append(float(pg_loss.item()))
                vf_losses.append(float(vf_loss.item()))
                ent_vals.append(float(ent_loss.item()))

        if update % 12 == 0:
            self_play_pool.append(
                copy.deepcopy({k: v.detach().cpu() for k, v in model.state_dict().items()})
            )
            if len(self_play_pool) > 5:
                self_play_pool.pop(0)

        train_ret = float(np.mean(recent_ep_returns[-25:])) if recent_ep_returns else 0.0
        train_wr = float(np.mean(recent_ep_wins[-25:])) if recent_ep_wins else 0.0

        eval_wr = logs[-1]["eval_win_rate"]
        eval_hp = logs[-1]["eval_hp_margin"]
        eval_parry = logs[-1]["eval_parries"]
        eval_feint = logs[-1]["eval_feints"]

        if update % 5 == 0 or update == num_updates:
            ev = evaluate_policy_vs_fsm(model, device=device, gru_path=gru_path, episodes_per_style=4)
            eval_wr = ev["win_rate"]
            eval_hp = ev["avg_hp_margin"]
            eval_parry = ev["parries_per_round"]
            eval_feint = ev["feints_per_round"]
            score = eval_wr * 1000.0 + eval_hp
            if score >= best_score:
                best_score = score
                best_win_rate = eval_wr
                best_state = {k: v.detach().cpu() for k, v in model.state_dict().items()}
                Path(save_path).parent.mkdir(parents=True, exist_ok=True)
                torch.save(
                    {
                        "state_dict": best_state,
                        "obs_dim": OBS_DIM,
                        "hidden_dim": hidden_dim,
                        "move_dim": MOVE_DIR_DIM,
                        "combat_dim": COMBAT_ACTION_DIM,
                        "best_eval_win_rate": best_win_rate,
                        "fair_delay_ticks": FAIR_DELAY_TICKS,
                    },
                    save_path,
                )
            print(
                f"[PPO] Update {update:02d}/{num_updates} | steps={total_steps:,} "
                f"| train_wr={train_wr*100:.1f}% | eval_wr={eval_wr*100:.1f}% "
                f"| hp_margin={eval_hp:+.1f} | ent={np.mean(ent_vals):.2f}"
            )

        logs.append(
            {
                "update": update,
                "total_decision_steps": total_steps,
                "train_ep_return": round(train_ret, 3),
                "train_win_rate": round(train_wr, 4),
                "eval_win_rate": round(eval_wr, 4),
                "eval_hp_margin": round(eval_hp, 2),
                "eval_parries": round(eval_parry, 3),
                "eval_feints": round(eval_feint, 3),
                "policy_loss": round(float(np.mean(pg_losses)), 4),
                "value_loss": round(float(np.mean(vf_losses)), 4),
                "entropy": round(float(np.mean(ent_vals)), 4),
            }
        )

    Path(save_path).parent.mkdir(parents=True, exist_ok=True)
    torch.save(
        {
            "state_dict": best_state,
            "obs_dim": OBS_DIM,
            "hidden_dim": hidden_dim,
            "move_dim": MOVE_DIR_DIM,
            "combat_dim": COMBAT_ACTION_DIM,
            "best_eval_win_rate": best_win_rate,
            "fair_delay_ticks": FAIR_DELAY_TICKS,
        },
        save_path,
    )

    elapsed = time.perf_counter() - t0
    summary = {
        "bc_loss": round(bc_loss, 4),
        "best_eval_win_rate": round(best_win_rate, 4),
        "total_decision_steps": total_steps,
        "elapsed_sec": round(elapsed, 2),
        "device": str(device),
        "logs": logs,
    }
    Path(log_path).parent.mkdir(parents=True, exist_ok=True)
    Path(log_path).write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[PPO] Saved best checkpoint to {save_path} (best_eval_wr={best_win_rate*100:.1f}%, {elapsed:.1f}s)")
    return summary


if __name__ == "__main__":
    train_ppo()
