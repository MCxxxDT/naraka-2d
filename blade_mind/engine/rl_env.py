"""v2.0 Headless Gym-like RL environment with anti-spam mind-game reward shaping."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from blade_mind.core.config import ACTION_REPEAT, FAIR_DELAY_TICKS, MAX_HP
from blade_mind.core.features import BaseAgent, compute_action_masks, extract_observation
from blade_mind.core.types import ActionCommand, ArenaSnapshot, CombatAction, CombatEvent, EventType, MoveDir
from blade_mind.engine.combat_engine import CombatEngine


class _IdleAgent(BaseAgent):
    name = "IdleDummy"
    delay_ticks = FAIR_DELAY_TICKS

    def act(self, self_f, opp_f, arena) -> ActionCommand:
        return ActionCommand(move_dir=MoveDir.IDLE, combat=CombatAction.NONE)


class HeadlessBladeEnv:
    """Gym-like headless environment for v2.0 True-Naraka PPO training & evaluation."""

    def __init__(
        self,
        opponent: Optional[BaseAgent] = None,
        agent_delay_ticks: int = FAIR_DELAY_TICKS,
        action_repeat: int = ACTION_REPEAT,
        single_round: bool = True,
        multi_floor: bool = False,
        seed: Optional[int] = None,
    ) -> None:
        self.engine = CombatEngine(seed=seed)
        self.opponent: BaseAgent = opponent if opponent is not None else _IdleAgent()
        self.agent_delay_ticks: int = max(0, int(agent_delay_ticks))
        self.action_repeat: int = max(1, int(action_repeat))
        self.single_round: bool = single_round
        self.multi_floor: bool = multi_floor
        self.style_probs: Tuple[float, float, float, float] = (0.25, 0.25, 0.25, 0.25)
        self._last_dist: float = 0.0

    def set_opponent(self, opponent: BaseAgent) -> None:
        self.opponent = opponent

    def set_agent_delay(self, delay_ticks: int) -> None:
        self.agent_delay_ticks = max(0, int(delay_ticks))

    def set_style_probs(self, probs: Sequence[float]) -> None:
        self.style_probs = (float(probs[0]), float(probs[1]), float(probs[2]), float(probs[3]))

    def _build_obs_and_masks(self) -> Tuple[np.ndarray, np.ndarray, np.ndarray, ArenaSnapshot]:
        self_f, opp_delayed, arena = self.engine.delay_buffer.get_perceived_pair(0, self.agent_delay_ticks)
        obs = extract_observation(self_f, opp_delayed, arena.pillars, style_probs=self.style_probs)
        move_mask, combat_mask = compute_action_masks(self_f, opp_delayed)
        return obs, move_mask, combat_mask, arena

    def reset(
        self, seed: Optional[int] = None, opponent: Optional[BaseAgent] = None
    ) -> Tuple[np.ndarray, Dict[str, Any]]:
        if opponent is not None:
            self.opponent = opponent
        arena = self.engine.reset(seed=seed, single_round=self.single_round, multi_floor=self.multi_floor)
        self.opponent.reset()
        f0, f1 = arena.fighters
        self._last_dist = math.hypot(f1.x - f0.x, f1.y - f0.y)
        obs, move_mask, combat_mask, arena = self._build_obs_and_masks()
        return obs, {
            "move_mask": move_mask,
            "combat_mask": combat_mask,
            "events": [],
            "winner": -1,
            "stats": self.engine.stats,
            "ticks_elapsed": 0,
            "arena": arena,
        }

    def step(
        self, move_dir: int | MoveDir, combat_action: int | CombatAction
    ) -> Tuple[np.ndarray, float, bool, bool, Dict[str, Any]]:
        m_dir = MoveDir(int(move_dir))
        c_act = CombatAction(int(combat_action))

        all_events: List[CombatEvent] = []
        ticks_elapsed = 0
        reward = 0.0

        prev_hp0 = self.engine.fighters[0].hp
        prev_hp1 = self.engine.fighters[1].hp
        arena = self.engine.get_snapshot()

        for rep in range(self.action_repeat):
            if rep == 0 or c_act in (CombatAction.HOLD_CHARGE, CombatAction.HEAL_C):
                cmd0 = ActionCommand(move_dir=m_dir, combat=c_act)
            else:
                cmd0 = ActionCommand(move_dir=m_dir, combat=CombatAction.NONE)

            opp_self, opp_seen, opp_arena = self.engine.delay_buffer.get_perceived_pair(
                1, getattr(self.opponent, "delay_ticks", FAIR_DELAY_TICKS)
            )
            cmd1 = self.opponent.act(opp_self, opp_seen, opp_arena)
            arena, step_events = self.engine.step(cmd0, cmd1)
            all_events.extend(step_events)
            ticks_elapsed += 1
            if arena.match_over or (self.single_round and arena.round_over):
                break

        # Damage differential shaping
        dmg_0 = prev_hp1 - self.engine.fighters[1].hp
        dmg_1 = prev_hp0 - self.engine.fighters[0].hp
        reward += (dmg_0 - dmg_1) * 0.018

        # Strong Naraka mind-game tactical reward shaping (prevents mindless white-spam!)
        for ev in all_events:
            et = ev.event_type
            if et == EventType.PARRY_SUCCESS:
                reward += 6.5 if ev.actor_id == 0 else -3.5
            elif et == EventType.EXECUTION_HIT:
                reward += 8.0 if ev.actor_id == 0 else -4.5
            elif et == EventType.FEINT_BAIT_SUCCESS:
                reward += 5.5 if ev.actor_id == 0 else -2.5
            elif et == EventType.CHARGE_DODGE_CANCEL and ev.actor_id == 0:
                reward += 0.35
            elif et == EventType.BLUE_ARMOR_ABSORB:
                # Reward absorbing opponent white spam with Blue Armor; penalize swinging white into Blue!
                reward += 2.2 if ev.actor_id == 0 else -1.4
            elif et == EventType.WHITE_HIT and ev.detail == "vs_parry":
                reward += 3.0 if ev.actor_id == 0 else -1.5
            elif et in (EventType.WHITE_HIT, EventType.BLUE_HIT) and ev.detail == "vs_heal":
                reward += 3.0 if ev.actor_id == 0 else -2.0
            elif et == EventType.PARRY_WHIFF and ev.actor_id == 0:
                reward -= 0.75
            elif et == EventType.CLASH:
                reward += 0.45
            elif et == EventType.HEAL_COMPLETE:
                reward += 2.5 if ev.actor_id == 0 else -2.5
            elif et == EventType.GRAPPLE_HIT_ENEMY and ev.actor_id == 0:
                reward += 0.9

        f0, f1 = arena.fighters
        curr_dist = math.hypot(f1.x - f0.x, f1.y - f0.y)
        if curr_dist > 250.0:
            reward += 0.02 * ((self._last_dist - curr_dist) / 20.0)
        if curr_dist > 310.0:
            reward -= 0.015
        self._last_dist = curr_dist

        terminated = bool(arena.match_over or (self.single_round and arena.round_over))
        winner = arena.match_winner if arena.match_over else arena.round_winner
        if terminated:
            if winner == 0:
                reward += 16.0 + 5.0 * (f0.hp / MAX_HP)
            elif winner == 1:
                reward -= 16.0 + 5.0 * (f1.hp / MAX_HP)

        obs, move_mask, combat_mask, arena = self._build_obs_and_masks()
        return obs, float(reward), terminated, False, {
            "move_mask": move_mask,
            "combat_mask": combat_mask,
            "events": all_events,
            "winner": winner,
            "stats": self.engine.stats,
            "ticks_elapsed": ticks_elapsed,
            "arena": arena,
        }
