"""200ms Fair Deep PPO Actor-Critic network + GRU style adaptation + DDA agent."""

from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Optional, Tuple

import numpy as np
import torch
import torch.nn as nn
from torch.distributions import Categorical

from blade_mind.ai.dda_controller import DDAController
from blade_mind.ai.fsm_agent import make_portal_move_cmd, steer_toward_point, wants_safe_heal
from blade_mind.ai.gru_style import OnlineStyleClassifier
from blade_mind.ai.player_profile import PlayerHabitProfile
from blade_mind.core.config import (
    ACTION_REPEAT,
    BOSS_VISION_RANGE_PX,
    CHARGE_TIER1_TICKS,
    COMBAT_ACTION_DIM,
    FAIR_DELAY_TICKS,
    MOVE_DIR_DIM,
    OBS_DIM,
    TICK_RATE,
    resolve_project_path,
)
from blade_mind.core.world_map import floor_los_blocked, get_floor_layout
from blade_mind.core.features import (
    BaseAgent,
    compute_action_masks,
    extract_observation,
    line_intersects_any_pillar,
)
from blade_mind.core.types import (
    ActionCommand,
    ArenaSnapshot,
    CombatAction,
    FighterSnapshot,
    FighterState,
    MoveDir,
    PlayerStyle,
)
from blade_mind.core.world_map import get_floor_layout

COMBAT_ACTION_NAMES_CN: Tuple[str, ...] = (
    "静观走位",
    "白刀连击",
    "靛蓝蓄力",
    "释放蓝斩",
    "红光振刀",
    "闪避/蓄转闪",
    "飞索勾人",
    "飞索拉柱",
    "受击拆火",
    "奥义觉醒",
    "凝血回春",
)
assert len(COMBAT_ACTION_NAMES_CN) == COMBAT_ACTION_DIM

_BLUE_ATTACK_STATES = (
    FighterState.WHITE_3,
    FighterState.BLUE_RELEASE_1,
    FighterState.BLUE_RELEASE_2,
)

_STYLE_COUNTER_LABELS = {
    int(PlayerStyle.WHITE_RUSH): "流派反制 · 蓝霸体顶白刀",
    int(PlayerStyle.BLUE_GAMBLE): "流派反制 · 预判红光振刀",
    int(PlayerStyle.PARRY_TURTLE): "流派反制 · 蓄转闪骗振+白刀",
    int(PlayerStyle.FEINT_MASTER): "流派反制 · 稳健抓闪+飞索压制",
}
NOVICE_TACTIC_LABEL: str = "新手喂招 · 慢速蓝蓄教学"
BALANCED_TACTIC_LABEL: str = "均衡立回 · 读节奏博弈"


def _layer_init(layer: nn.Linear, std: float = math.sqrt(2.0), bias_const: float = 0.0) -> nn.Linear:
    nn.init.orthogonal_(layer.weight, std)
    nn.init.constant_(layer.bias, bias_const)
    return layer


class BladeActorCritic(nn.Module):
    """Factored Dual-Head Actor-Critic with exact illegal-action masking.

    Outputs:
      - move_logits:   (B, 9)  opponent-relative movement
      - combat_logits: (B, 11) Naraka katana combat intent (index 10 = HEAL_C)
      - value:         (B,)    state value estimate
    """

    def __init__(
        self,
        obs_dim: int = OBS_DIM,
        hidden_dim: int = 192,
        move_dim: int = MOVE_DIR_DIM,
        combat_dim: int = COMBAT_ACTION_DIM,
    ) -> None:
        super().__init__()
        self.obs_dim = obs_dim
        self.hidden_dim = hidden_dim
        self.backbone = nn.Sequential(
            _layer_init(nn.Linear(obs_dim, hidden_dim)),
            nn.LayerNorm(hidden_dim),
            nn.Tanh(),
            _layer_init(nn.Linear(hidden_dim, hidden_dim)),
            nn.LayerNorm(hidden_dim),
            nn.Tanh(),
        )
        self.move_head = _layer_init(nn.Linear(hidden_dim, move_dim), std=0.01)
        self.combat_head = _layer_init(nn.Linear(hidden_dim, combat_dim), std=0.01)
        self.value_head = _layer_init(nn.Linear(hidden_dim, 1), std=1.0)

    def forward(
        self, obs: torch.Tensor
    ) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        feat = self.backbone(obs)
        return self.move_head(feat), self.combat_head(feat), self.value_head(feat).squeeze(-1)

    @staticmethod
    def apply_mask(logits: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
        """Mask invalid actions to large negative logits while guaranteeing >=1 valid action."""
        safe_mask = mask.bool()
        # Safety fallback: if a row is ever all-False, allow index 0 (IDLE / NONE)
        empty_rows = ~safe_mask.any(dim=-1, keepdim=True)
        if empty_rows.any():
            safe_mask = safe_mask.clone()
            safe_mask[..., 0] = safe_mask[..., 0] | empty_rows.squeeze(-1)
        return logits.masked_fill(~safe_mask, -1e9)

    def get_action_and_value(
        self,
        obs: torch.Tensor,
        move_mask: torch.Tensor,
        combat_mask: torch.Tensor,
        move_action: Optional[torch.Tensor] = None,
        combat_action: Optional[torch.Tensor] = None,
        temperature: float = 1.0,
        deterministic: bool = False,
    ) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
        move_logits, combat_logits, value = self.forward(obs)
        temp = max(0.15, float(temperature))
        masked_move = self.apply_mask(move_logits / temp, move_mask)
        masked_combat = self.apply_mask(combat_logits / temp, combat_mask)

        move_dist = Categorical(logits=masked_move)
        combat_dist = Categorical(logits=masked_combat)

        if move_action is None:
            move_action = (
                torch.argmax(masked_move, dim=-1) if deterministic else move_dist.sample()
            )
        if combat_action is None:
            combat_action = (
                torch.argmax(masked_combat, dim=-1)
                if deterministic
                else combat_dist.sample()
            )

        log_prob = move_dist.log_prob(move_action) + combat_dist.log_prob(combat_action)
        entropy = move_dist.entropy() + combat_dist.entropy()
        return move_action, combat_action, log_prob, entropy, value


class Fair200msPPOAgent(BaseAgent):
    """200ms Fair Human-Latency Deep AI combining PPO + online GRU + DDA.

    Fairness invariant:
      `self.delay_ticks` is ALWAYS >= `FAIR_DELAY_TICKS` (12 ticks = 200 ms).
      Never reads 0ms opponent state under any circumstance.
    """

    name: str = "200ms 公平深度 AI (PPO+GRU)"
    delay_ticks: int = FAIR_DELAY_TICKS

    def __init__(
        self,
        model_path: Optional[str | Path] = "models/ppo_fair_200ms.pt",
        gru_path: Optional[str | Path] = "models/gru_style.pt",
        dda_enabled: bool = True,
        deterministic: bool = False,
        device: str = "cpu",
        seed: Optional[int] = None,
        vision_range: float = BOSS_VISION_RANGE_PX,
    ) -> None:
        self._device = torch.device(device)
        self._deterministic = deterministic
        self._rng = np.random.default_rng(seed)
        self._model: Optional[BladeActorCritic] = None
        self.model_loaded: bool = False

        self.style_classifier = OnlineStyleClassifier(model_path=gru_path, device=device)
        self.dda = DDAController(enabled=dda_enabled)
        self._habit_profile: Optional[PlayerHabitProfile] = None

        self._tick_counter: int = 0
        self._cached_cmd: ActionCommand = ActionCommand()
        self._last_action_probs: Tuple[Tuple[str, float], ...] = ()
        self._dda_feeding_blue: bool = False
        # Stealth loss-of-sight & cross-floor pursuit hesitation
        self._tactic_override: Optional[str] = None
        self._last_known_pos: Optional[Tuple[float, float]] = None
        self._last_known_floor: Optional[int] = None
        self._last_opp_stealth: bool = False
        self._prev_opp_floor: Optional[int] = None
        self._cross_floor_wait_ticks: int = 0
        self._saw_opp_enter_portal: bool = False
        self.vision_range: float = float(vision_range)
        self._stealth_patrol_angle: float = float(self._rng.uniform(0.0, math.tau))
        self._stealth_patrol_timer: int = 0

        if model_path is not None:
            self.load(model_path)

    def load(self, model_path: str | Path) -> bool:
        path = resolve_project_path(model_path)
        if not path.is_file():
            print(f"[naraka-2d] WARNING: PPO model not found: {path}", file=sys.stderr)
            self._model = None
            self.model_loaded = False
            return False
        # v2.0 safety: a legacy 10-action (or otherwise mismatched) checkpoint must NEVER crash;
        # we leave `_model = None` and use the smart fallback until v2.0 retraining completes.
        self._model = None
        self.model_loaded = False
        try:
            ckpt = torch.load(path, map_location=self._device, weights_only=True)
            is_dict = isinstance(ckpt, dict)
            state_dict = ckpt["state_dict"] if is_dict and "state_dict" in ckpt else ckpt
            if not isinstance(state_dict, dict):
                return False
            if is_dict and "combat_dim" in ckpt and int(ckpt["combat_dim"]) != COMBAT_ACTION_DIM:
                return False
            head_w = state_dict.get("combat_head.weight")
            if head_w is None or int(head_w.shape[0]) != COMBAT_ACTION_DIM:
                return False
            first_w = state_dict.get("backbone.0.weight")
            if first_w is None or int(first_w.shape[1]) != OBS_DIM:
                return False
            hidden_dim = int(first_w.shape[0])
            model = BladeActorCritic(OBS_DIM, hidden_dim, MOVE_DIR_DIM, COMBAT_ACTION_DIM).to(
                self._device
            )
            model.load_state_dict(state_dict)
            model.eval()
        except Exception:  # noqa: BLE001 - corrupted / shape-mismatched checkpoints are non-fatal
            self._model = None
            self.model_loaded = False
            return False
        self._model = model
        self.model_loaded = True
        return True

    def set_dda_enabled(self, enabled: bool) -> None:
        self.dda.enabled = bool(enabled)
        self.delay_ticks = max(FAIR_DELAY_TICKS, self.dda.effective_delay_ticks)

    def set_habit_profile(self, profile: Optional[PlayerHabitProfile]) -> None:
        """Attach cross-stage player habit memory (strictly >=200ms strategic prior)."""
        self._habit_profile = profile
        if profile is not None and profile.rounds_observed > 0:
            self.style_classifier.seed_prior(profile.get_style_probs())

    def reset_match(self) -> None:
        """Full match-level reset (clears cross-round DDA carryover)."""
        self.dda.reset()
        self.reset()

    def reset(self) -> None:
        self._tick_counter = 0
        self._cached_cmd = ActionCommand()
        self._last_action_probs = ()
        self._dda_feeding_blue = False
        self._tactic_override = None
        self._last_known_pos = None
        self._last_known_floor = None
        self._last_opp_stealth = False
        self._prev_opp_floor = None
        self._cross_floor_wait_ticks = 0
        self._saw_opp_enter_portal = False
        self._stealth_patrol_angle = float(self._rng.uniform(0.0, math.tau))
        self._stealth_patrol_timer = 0
        prior = (
            self._habit_profile.get_style_probs()
            if (self._habit_profile is not None and self._habit_profile.rounds_observed > 0)
            else None
        )
        self.style_classifier.reset(prior_probs=prior)
        self.dda.reset_round()
        self.delay_ticks = max(FAIR_DELAY_TICKS, self.dda.effective_delay_ticks)

    def get_counter_tactic_label(self) -> str:
        """Chinese tactical readout shown on the right-hand HUD (GRU style + DDA state)."""
        if self._tactic_override:
            return self._tactic_override
        if self.dda.dda_level < 0.35:
            return NOVICE_TACTIC_LABEL
        probs = self.style_classifier.get_probs()
        top_idx = int(np.argmax(probs))
        if float(probs[top_idx]) >= 0.40 and top_idx in _STYLE_COUNTER_LABELS:
            return _STYLE_COUNTER_LABELS[top_idx]
        if self._habit_profile is not None and self._habit_profile.rounds_observed > 0:
            return self._habit_profile.get_adaptation_summary()
        return BALANCED_TACTIC_LABEL

    def record_events(self, events, opp_id: int = 0, ai_id: int = 1) -> None:
        """Forward combat events to the DDA controller for exact parry/hit adaptation."""
        self.dda.record_events(events, opp_id=opp_id, ai_id=ai_id)
        self.delay_ticks = max(FAIR_DELAY_TICKS, self.dda.effective_delay_ticks)

    def on_round_end(self, ai_won: bool) -> None:
        """Update DDA cross-round difficulty tracking after a round concludes."""
        self.dda.record_round_end(opp_won=not ai_won)
        self.delay_ticks = max(FAIR_DELAY_TICKS, self.dda.effective_delay_ticks)

    def _compute_style_counter_bias(
        self,
        self_f: FighterSnapshot,
        opp_f: FighterSnapshot,
        style_probs: Tuple[float, float, float, float],
        counter_strength: float,
    ) -> np.ndarray:
        """Bounded tactical logit modulation based on GRU online opponent style belief."""
        bias = np.zeros(COMBAT_ACTION_DIM, dtype=np.float32)
        if counter_strength <= 1e-4:
            return bias

        dist = math.hypot(opp_f.x - self_f.x, opp_f.y - self_f.y)
        p_white, p_blue, p_parry, p_feint = style_probs
        top_idx = int(np.argmax(style_probs))
        s_gen = max(0.5, counter_strength)
        # v2.0 universal tactical rules (independent of detected style)
        if opp_f.state == FighterState.HEALING and self_f.floor == opp_f.floor:
            bias[CombatAction.WHITE_ATTACK] += 2.4 * s_gen
            bias[CombatAction.GRAPPLE_ENEMY] += 2.0 * s_gen
        if opp_f.state in (FighterState.DISARMED, FighterState.AEGIS_BROKEN):
            bias[CombatAction.WHITE_ATTACK] += 2.2 * s_gen
            bias[CombatAction.GRAPPLE_ENEMY] += 1.2 * s_gen
        if opp_f.blue_armor and opp_f.state == FighterState.CHARGING:
            # White into Blue Armor is only chip damage with no stagger
            bias[CombatAction.WHITE_ATTACK] -= 2.2 * s_gen
            bias[CombatAction.HOLD_CHARGE] += 0.9 * s_gen
            if dist <= 150.0:
                bias[CombatAction.DODGE] += 0.8 * s_gen
        if opp_f.state in _BLUE_ATTACK_STATES and dist <= 210.0:
            bias[CombatAction.PARRY] += 1.4 * s_gen
        if (
            self_f.hp / max(1.0, self_f.max_hp) < 0.35
            and self_f.heal_charges > 0
            and dist > 250.0
        ):
            bias[CombatAction.HEAL_C] += 3.0 * s_gen
        top_p = style_probs[top_idx]
        if top_p < 0.40:
            return bias
        s = counter_strength * min(1.0, (top_p - 0.35) / 0.45)

        if top_idx == PlayerStyle.WHITE_RUSH:
            # Counter relentless white spam with Blue Focus armor + F-break + spacing dodge
            if 85.0 <= dist <= 185.0:
                bias[CombatAction.HOLD_CHARGE] += 1.45 * s
            bias[CombatAction.BREAK_F] += 1.25 * s
            bias[CombatAction.PARRY] -= 1.00 * s  # White beats parry!
        elif top_idx == PlayerStyle.BLUE_GAMBLE:
            # Counter predictable blue focus gamblers with timely anticipatory Red Parry
            if opp_f.state == FighterState.CHARGING and opp_f.charge_ticks >= 15 and dist <= 205.0:
                bias[CombatAction.PARRY] += 3.60 * s
            elif dist <= 130.0:
                bias[CombatAction.WHITE_ATTACK] += 0.65 * s
        elif top_idx == PlayerStyle.PARRY_TURTLE:
            # Counter defensive parry spammers with White combo + Charge-Dodge feint bait!
            if self_f.state == FighterState.CHARGING and self_f.charge_ticks >= 16:
                bias[CombatAction.DODGE] += 2.60 * s  # 蓄转闪!
                bias[CombatAction.RELEASE_BLUE] -= 1.40 * s
            if dist <= 135.0:
                bias[CombatAction.WHITE_ATTACK] += 1.50 * s
            if opp_f.parry_recovery or opp_f.parry_active:
                bias[CombatAction.WHITE_ATTACK] += 2.20 * s
        elif top_idx == PlayerStyle.FEINT_MASTER:
            # Under 200ms human delay, even an adaptive AI still faces real mind-game tension:
            # slightly lower parry bias once recognized, yet late charges can still tempt a read!
            if opp_f.state == FighterState.CHARGING and opp_f.charge_ticks >= 21 and dist <= 185.0:
                bias[CombatAction.PARRY] += 1.25 * s
                bias[CombatAction.WHITE_ATTACK] += 0.85 * s
            if 170.0 <= dist <= 420.0:
                bias[CombatAction.GRAPPLE_ENEMY] += 0.90 * s

        # General human-like anticipatory read on deep charge when style not yet locked on WHITE_RUSH
        if (
            top_idx != PlayerStyle.WHITE_RUSH
            and opp_f.state == FighterState.CHARGING
            and opp_f.charge_ticks >= 22
            and dist <= 190.0
        ):
            bias[CombatAction.PARRY] += 1.85 * counter_strength

        # Cross-stage player habit scouting deltas (bounded, strictly >=200ms delayed obs!)
        if self._habit_profile is not None and self._habit_profile.rounds_observed > 0:
            d = self._habit_profile.get_tactical_deltas()
            if d["blue_armor_bias"] > 0.0 and 75.0 <= dist <= 175.0:
                bias[CombatAction.HOLD_CHARGE] += 2.2 * d["blue_armor_bias"] * counter_strength
            if d["feint_bias"] > 0.0 and self_f.state == FighterState.CHARGING and self_f.charge_ticks >= 14:
                bias[CombatAction.DODGE] += 2.8 * d["feint_bias"] * counter_strength
            if d["parry_caution"] > 0.0 and opp_f.state == FighterState.CHARGING and opp_f.charge_ticks < 24:
                bias[CombatAction.PARRY] -= 2.4 * d["parry_caution"] * counter_strength
            if d["parry_vs_blue_bias"] > 0.0 and opp_f.state == FighterState.CHARGING and opp_f.charge_ticks >= 16:
                bias[CombatAction.PARRY] += 2.5 * d["parry_vs_blue_bias"] * counter_strength
            if d["rush_heal_bias"] > 0.0 and dist > 160.0:
                bias[CombatAction.GRAPPLE_ENEMY] += 2.6 * d["rush_heal_bias"] * counter_strength

        return bias

    def act(
        self,
        self_f: FighterSnapshot,
        opp_f: FighterSnapshot,
        arena: ArenaSnapshot,
    ) -> ActionCommand:
        """Select a legal 200ms-fair tactical command every ACTION_REPEAT ticks."""
        self._tick_counter += 1
        # Enforce fairness floor: never drop below 12 ticks (200ms)
        self.delay_ticks = max(FAIR_DELAY_TICKS, self.dda.effective_delay_ticks)

        # Update DDA telemetry on every tick (cheap O(1))
        self.dda.update_tick(opp_f=opp_f, ai_f=self_f)

        # 1. Cross-floor isolation: NEVER wallhack which floor the player fled to!
        if self_f.floor != opp_f.floor:
            if self._prev_opp_floor == self_f.floor or self._prev_opp_floor is None:
                saw_near_portal = False
                if self._last_known_pos is not None and self._last_known_floor == self_f.floor:
                    lx, ly = self._last_known_pos
                    if math.hypot(lx - self_f.x, ly - self_f.y) <= self.vision_range and not self._last_opp_stealth:
                        for pt in get_floor_layout(self_f.floor).portals:
                            if math.hypot(lx - pt.x, ly - pt.y) <= pt.radius + 95.0:
                                saw_near_portal = True
                                break
                self._saw_opp_enter_portal = saw_near_portal
                self._cross_floor_wait_ticks = 120 if saw_near_portal else 999999
            elif self._cross_floor_wait_ticks > 0 and self._saw_opp_enter_portal:
                self._cross_floor_wait_ticks -= 1
            self._prev_opp_floor = opp_f.floor
            self._dda_feeding_blue = False
            move_mask_np, combat_mask_np = compute_action_masks(self_f, opp_f)
            if not self._saw_opp_enter_portal:
                search_cmd = self._stealth_search_command(self_f, move_mask_np, combat_mask_np)
                self._tactic_override = "失去目标 · 守层警戒"
                self._cached_cmd = search_cmd
                return search_cmd
            nav_cmd = self._multifloor_command(self_f, opp_f, move_mask_np, combat_mask_np)
            self._cached_cmd = nav_cmd
            return nav_cmd
        self._prev_opp_floor = opp_f.floor
        self._cross_floor_wait_ticks = 0
        self._saw_opp_enter_portal = False

        # 1a. Retrieve dropped weapon with [E] when disarmed & unarmed!
        if self_f.is_unarmed and self_f.state in (FighterState.IDLE, FighterState.MOVE):
            own_drops = [d for d in arena.ground_drops if d.floor == self_f.floor and d.kind == "weapon"]
            if own_drops:
                tgt_d = min(own_drops, key=lambda d: math.hypot(d.x - self_f.x, d.y - self_f.y))
                dd = math.hypot(tgt_d.x - self_f.x, tgt_d.y - self_f.y)
                self._tactic_override = "失刃赤手 · 拾回兵器"
                self._last_action_probs = (("拾回兵器", 0.92), ("拉扯闪避", 0.08))
                cmd_pick = ActionCommand(
                    MoveDir.FORWARD if dd > 40.0 else MoveDir.IDLE,
                    CombatAction.NONE,
                    world_move=steer_toward_point(self_f, tgt_d.x, tgt_d.y) if dd > 40.0 else None,
                    interact=(dd <= 68.0),
                )
                self._cached_cmd = cmd_pick
                return cmd_pick

        # 1b. True vision check: stealth bamboo OR beyond vision range OR wall-occluded (>190px)!
        dist_now = math.hypot(opp_f.x - self_f.x, opp_f.y - self_f.y)
        wall_blind = (dist_now > 190.0) and floor_los_blocked(self_f.x, self_f.y, opp_f.x, opp_f.y, self_f.floor)
        out_of_vision = (dist_now > self.vision_range) or wall_blind
        if opp_f.in_stealth or out_of_vision:
            self._last_opp_stealth = bool(opp_f.in_stealth)
            self._dda_feeding_blue = False
            move_mask_np, combat_mask_np = compute_action_masks(self_f, opp_f)
            search_cmd = self._stealth_search_command(self_f, move_mask_np, combat_mask_np)
            if out_of_vision and not opp_f.in_stealth:
                self._tactic_override = "超出视野 · 警戒巡逻"
            self._cached_cmd = search_cmd
            return search_cmd
        self._last_opp_stealth = False
        self._last_known_pos = (opp_f.x, opp_f.y)
        self._last_known_floor = opp_f.floor
        self._tactic_override = None

        # Action repeat cadence (50ms) — EXCEPT immediate execution on disarmed foe
        can_instant_exec = (
            self_f.can_execute_ticks > 0
            and opp_f.state == FighterState.DISARMED
            and self_f.state in (FighterState.IDLE, FighterState.MOVE)
        )
        if (self._tick_counter - 1) % ACTION_REPEAT != 0 and not can_instant_exec:
            return self._cached_cmd

        # 1. Update online GRU opponent style belief from delayed snapshot
        style_probs = self.style_classifier.update(opp_delayed=opp_f, self_realtime=self_f)

        # 2. Extract frozen 48-dim observation & exact legality masks
        obs_np = extract_observation(self_f, opp_f, arena.pillars, style_probs)
        move_mask_np, combat_mask_np = compute_action_masks(self_f, opp_f)

        # 2b. Multi-floor navigation override: chase the opponent through portals (or finish healing)
        if self_f.floor != opp_f.floor:
            self._dda_feeding_blue = False
            nav_cmd = self._multifloor_command(self_f, opp_f, move_mask_np, combat_mask_np)
            self._cached_cmd = nav_cmd
            return nav_cmd

        # 3. Always capitalize on earned parry execution window (clean tactical invariant)
        dist = math.hypot(opp_f.x - self_f.x, opp_f.y - self_f.y)
        los_blocked = line_intersects_any_pillar(
            self_f.x, self_f.y, opp_f.x, opp_f.y, arena.pillars, floor_id=self_f.floor
        )

        # 3b. Safe healing pill when badly wounded and far away / occluded
        if wants_safe_heal(self_f, opp_f, combat_mask_np, dist, los_blocked) and (
            opp_f.state not in _BLUE_ATTACK_STATES
        ):
            self._dda_feeding_blue = False
            self._last_action_probs = (("凝血回春", 0.90), ("静观走位", 0.10))
            self._cached_cmd = ActionCommand(MoveDir.BACK, CombatAction.HEAL_C)
            return self._cached_cmd
        if (
            self_f.state == FighterState.HEALING
            and combat_mask_np[CombatAction.HEAL_C]
            and opp_f.state not in _BLUE_ATTACK_STATES
            and dist > 130.0
        ):
            self._last_action_probs = (("凝血回春", 0.90), ("静观走位", 0.10))
            self._cached_cmd = ActionCommand(MoveDir.IDLE, CombatAction.HEAL_C)
            return self._cached_cmd
        if can_instant_exec and dist <= 220.0 and combat_mask_np[CombatAction.WHITE_ATTACK]:
            self._last_action_probs = (("振刀处决", 0.99), ("前压贴身", 0.01))
            self._cached_cmd = ActionCommand(
                move_dir=MoveDir.FORWARD, combat=CombatAction.WHITE_ATTACK
            )
            return self._cached_cmd

        # 4. Novice DDA coaching mode ("新手喂招" + breathing room for flow-zone experience)
        if self.dda.enabled and self.dda.dda_level < 0.44:
            novice_factor = max(0.0, min(1.0, (0.44 - self.dda.dda_level) / 0.44))
            # Continue an ongoing telegraphed Blue 1.0 feed cleanly until ~38 ticks so novices can parry!
            if self._dda_feeding_blue and self_f.state == FighterState.CHARGING:
                if self_f.charge_ticks < CHARGE_TIER1_TICKS + 16:
                    self._last_action_probs = (("喂招蓄力(DDA)", 0.86), ("静观走位", 0.14))
                    self._cached_cmd = ActionCommand(
                        move_dir=MoveDir.FORWARD if dist > 110.0 else MoveDir.IDLE,
                        combat=CombatAction.HOLD_CHARGE,
                    )
                    return self._cached_cmd
                if combat_mask_np[CombatAction.RELEASE_BLUE]:
                    self._dda_feeding_blue = False
                    self._last_action_probs = (("放出蓝霸体(DDA)", 0.88), ("静观走位", 0.12))
                    self._cached_cmd = ActionCommand(
                        move_dir=MoveDir.FORWARD, combat=CombatAction.RELEASE_BLUE
                    )
                    return self._cached_cmd
            else:
                self._dda_feeding_blue = False

            # Initiate a clean telegraphed Blue 1.0 feed when in mid-close range
            if (
                self.dda.feed_blue_prob > 0.0
                and 75.0 <= dist <= 185.0
                and self_f.state in (FighterState.IDLE, FighterState.MOVE)
                and combat_mask_np[CombatAction.HOLD_CHARGE]
                and float(self._rng.random()) < min(0.55, self.dda.feed_blue_prob * 1.15)
            ):
                self._dda_feeding_blue = True
                self._last_action_probs = (("喂招蓄力(DDA)", 0.85), ("静观走位", 0.15))
                self._cached_cmd = ActionCommand(
                    move_dir=MoveDir.FORWARD if dist > 115.0 else MoveDir.IDLE,
                    combat=CombatAction.HOLD_CHARGE,
                )
                return self._cached_cmd

            # Give struggling novices realistic sparring pacing instead of 20Hz ruthless rushdown
            pace_prob = 0.88 * (novice_factor ** 0.85)
            if (
                self_f.state in (FighterState.IDLE, FighterState.MOVE, FighterState.WHITE_1, FighterState.WHITE_2)
                and float(self._rng.random()) < pace_prob
            ):
                pace_move = MoveDir.FORWARD if dist > 145.0 else (MoveDir.LEFT if dist > 85.0 else MoveDir.IDLE)
                if not move_mask_np[int(pace_move)]:
                    pace_move = MoveDir.IDLE
                self._last_action_probs = (("留隙游走(DDA)", 0.72), ("喂招蓄力(DDA)", 0.18), ("观察对手", 0.10))
                self._cached_cmd = ActionCommand(move_dir=pace_move, combat=CombatAction.NONE)
                return self._cached_cmd
        else:
            self._dda_feeding_blue = False

        # 5. Forward through PPO Actor-Critic (or clean fallback prior if weights absent)
        if self._model is not None:
            with torch.no_grad():
                obs_t = torch.from_numpy(obs_np).unsqueeze(0).to(self._device)
                m_mask_t = torch.from_numpy(move_mask_np).unsqueeze(0).to(self._device)
                c_mask_t = torch.from_numpy(combat_mask_np).unsqueeze(0).to(self._device)

                move_logits, combat_logits, _ = self._model(obs_t)
                # Scale GRU style-counter modulation proportionally to policy logit dispersion
                valid_c = combat_logits[0][c_mask_t[0]]
                logit_scale = float(valid_c.std().item()) if valid_c.numel() > 1 else 1.0
                logit_scale = max(1.0, min(3.5, logit_scale))
                counter_bias = (
                    self._compute_style_counter_bias(
                        self_f, opp_f, style_probs, self.dda.style_counter_strength
                    )
                    * logit_scale
                )
                combat_logits = combat_logits + torch.from_numpy(counter_bias).unsqueeze(0).to(
                    self._device
                )

                temp = max(0.35, float(self.dda.policy_temperature))
                masked_move = BladeActorCritic.apply_mask(move_logits / temp, m_mask_t)[0]
                masked_combat = BladeActorCritic.apply_mask(combat_logits / temp, c_mask_t)[0]

                move_probs = torch.softmax(masked_move, dim=-1).cpu().numpy()
                combat_probs = torch.softmax(masked_combat, dim=-1).cpu().numpy()

                if self._deterministic:
                    m_idx = int(np.argmax(move_probs))
                    c_idx = int(np.argmax(combat_probs))
                else:
                    m_idx = int(self._rng.choice(MOVE_DIR_DIM, p=move_probs))
                    c_idx = int(self._rng.choice(COMBAT_ACTION_DIM, p=combat_probs))
        else:
            # Lightweight fallback prior before checkpoint training completes
            m_idx, c_idx, combat_probs = self._fallback_policy(
                self_f, opp_f, move_mask_np, combat_mask_np, style_probs
            )

        # Record Top-3 combat intent probabilities for right-panel HUD telemetry
        top_indices = np.argsort(combat_probs)[::-1][:3]
        self._last_action_probs = tuple(
            (COMBAT_ACTION_NAMES_CN[int(i)], float(combat_probs[int(i)]))
            for i in top_indices
            if combat_probs[int(i)] > 0.005
        )
        self._cached_cmd = ActionCommand(
            move_dir=MoveDir(m_idx), combat=CombatAction(c_idx)
        )
        return self._cached_cmd

    def _multifloor_command(
        self,
        self_f: FighterSnapshot,
        opp_f: FighterSnapshot,
        move_mask: np.ndarray,
        combat_mask: np.ndarray,
    ) -> ActionCommand:
        """Opponent is on another floor: finish healing if wounded, else walk to the portal."""
        hp_ratio = self_f.hp / max(1.0, self_f.max_hp)
        if combat_mask[CombatAction.HEAL_C] and (
            self_f.state == FighterState.HEALING
            or (hp_ratio < 0.60 and self_f.heal_charges > 0)
        ):
            self._last_action_probs = (("凝血回春", 0.90), ("追击换层", 0.10))
            return ActionCommand(MoveDir.IDLE, CombatAction.HEAL_C)
        if self_f.state == FighterState.CHARGING and combat_mask[CombatAction.RELEASE_BLUE]:
            self._last_action_probs = (("释放蓝斩", 0.80), ("追击换层", 0.20))
            return ActionCommand(MoveDir.IDLE, CombatAction.RELEASE_BLUE)
        if self._cross_floor_wait_ticks > 0:
            self._tactic_override = "敌方脱战 · 搜寻去向"
            self._last_action_probs = (("搜寻去向", 0.64), ("警戒守层", 0.26), ("回春休整", 0.10))
            if self._last_known_pos is not None and self._last_known_floor == self_f.floor:
                lx, ly = self._last_known_pos
                if math.hypot(lx - self_f.x, ly - self_f.y) > 58.0 and move_mask[int(MoveDir.FORWARD)]:
                    return ActionCommand(MoveDir.FORWARD, CombatAction.NONE, world_move=steer_toward_point(self_f, lx, ly))
            return ActionCommand(MoveDir.IDLE, CombatAction.NONE)
        self._tactic_override = "追击换层 · 穿梭楼阁"
        cmd = make_portal_move_cmd(self_f, opp_f, move_mask)
        self._last_action_probs = (("追击换层", 0.86), ("穿梭楼阁", 0.14))
        return cmd if cmd is not None else ActionCommand(MoveDir.IDLE, CombatAction.NONE)

    def _stealth_search_command(
        self,
        self_f: FighterSnapshot,
        move_mask: np.ndarray,
        combat_mask: np.ndarray,
    ) -> ActionCommand:
        """Patrol last-known location / arena center when player hides inside bamboo."""
        hp_ratio = self_f.hp / max(1.0, self_f.max_hp)
        if combat_mask[CombatAction.HEAL_C] and (
            self_f.state == FighterState.HEALING
            or (hp_ratio < 0.55 and self_f.heal_charges > 0)
        ):
            self._tactic_override = "失去视野 · 借隙回春"
            self._last_action_probs = (("凝血回春", 0.72), ("失去视野", 0.18), ("警戒巡逻", 0.10))
            return ActionCommand(MoveDir.IDLE, CombatAction.HEAL_C)
        if self_f.state == FighterState.CHARGING and combat_mask[CombatAction.RELEASE_BLUE]:
            return ActionCommand(MoveDir.IDLE, CombatAction.RELEASE_BLUE)

        self._tactic_override = "失去视野 · 搜寻草丛"
        self._last_action_probs = (("失去视野", 0.58), ("搜寻草丛", 0.28), ("警戒游走", 0.14))
        layout = get_floor_layout(self_f.floor)
        fx, fy, fw = (
            (layout.bounds[0], layout.bounds[1], 540.0)
            if layout.shape == "circle"
            else (layout.bounds[0] + layout.bounds[2] * 0.5, layout.bounds[1] + layout.bounds[3] * 0.5, layout.bounds[2])
        )
        if self._last_known_pos is not None and self._last_known_floor == self_f.floor:
            tx, ty = self._last_known_pos
            if math.hypot(tx - self_f.x, ty - self_f.y) <= 68.0:
                self._last_known_pos = None
        if self._last_known_pos is None or self._last_known_floor != self_f.floor:
            self._stealth_patrol_timer -= 1
            if self._stealth_patrol_timer <= 0:
                self._stealth_patrol_angle += float(self._rng.uniform(0.9, 2.2))
                self._stealth_patrol_timer = int(self._rng.integers(40, 85))
            patrol_r = min(180.0, max(110.0, fw * 0.22))
            tx = fx + math.cos(self._stealth_patrol_angle) * patrol_r
            ty = fy + math.sin(self._stealth_patrol_angle) * patrol_r
        else:
            tx, ty = self._last_known_pos

        if move_mask[int(MoveDir.FORWARD)]:
            return ActionCommand(MoveDir.FORWARD, CombatAction.NONE, world_move=steer_toward_point(self_f, tx, ty))
        return ActionCommand(MoveDir.IDLE, CombatAction.NONE)

    def _fallback_policy(
        self,
        self_f: FighterSnapshot,
        opp_f: FighterSnapshot,
        move_mask: np.ndarray,
        combat_mask: np.ndarray,
        style_probs: Tuple[float, float, float, float],
    ) -> Tuple[int, int, np.ndarray]:
        """Safe masked tactical heuristic used only if ppo_fair_200ms.pt does not exist yet."""
        dist = math.hypot(opp_f.x - self_f.x, opp_f.y - self_f.y)
        logits = np.zeros(COMBAT_ACTION_DIM, dtype=np.float32)
        logits += self._compute_style_counter_bias(
            self_f, opp_f, style_probs, self.dda.style_counter_strength
        )
        if self_f.state == FighterState.CHARGING:
            if self_f.charge_ticks >= CHARGE_TIER1_TICKS:
                logits[CombatAction.RELEASE_BLUE] += 2.2
                logits[CombatAction.DODGE] += 1.0
            else:
                logits[CombatAction.HOLD_CHARGE] += 2.5
        elif dist < 110.0:
            logits[CombatAction.WHITE_ATTACK] += 1.8
            logits[CombatAction.HOLD_CHARGE] += 1.0
            if opp_f.state == FighterState.CHARGING:
                logits[CombatAction.PARRY] += 1.6
        elif dist < 210.0:
            logits[CombatAction.HOLD_CHARGE] += 1.2
            logits[CombatAction.NONE] += 1.4
        else:
            logits[CombatAction.GRAPPLE_ENEMY] += 1.4
            logits[CombatAction.NONE] += 1.5
        if opp_f.blue_armor and opp_f.state == FighterState.CHARGING and dist < 200.0:
            logits[CombatAction.WHITE_ATTACK] -= 2.0
            logits[CombatAction.HOLD_CHARGE] += 1.2
            logits[CombatAction.DODGE] += 0.8
        if combat_mask[CombatAction.BREAK_F] and self_f.state == FighterState.HITSTUN:
            logits[CombatAction.BREAK_F] += 4.0
        if combat_mask[CombatAction.ULTIMATE_V]:
            logits[CombatAction.ULTIMATE_V] += 3.0

        logits = np.where(combat_mask, logits, -1e9)
        logits -= float(logits.max())
        probs = np.exp(logits)
        probs /= probs.sum()
        c_idx = int(self._rng.choice(COMBAT_ACTION_DIM, p=probs))
        m_idx = (
            int(MoveDir.FORWARD)
            if dist > 105.0 and move_mask[MoveDir.FORWARD]
            else int(MoveDir.LEFT if move_mask[MoveDir.LEFT] else MoveDir.IDLE)
        )
        return m_idx, c_idx, probs

    def get_action_probs(self) -> Tuple[Tuple[str, float], ...]:
        return self._last_action_probs

    def get_style_probs(self) -> Tuple[float, float, float, float]:
        return self.style_classifier.get_probs()

    def get_dda_info(self) -> Tuple[float, str, int]:
        delay_ms = int(round(max(FAIR_DELAY_TICKS, self.dda.effective_delay_ticks) * 1000 / TICK_RATE))
        return (self.dda.dda_level, self.dda.get_label(), delay_ms)
