"""v2.0 0ms Input-Reading Cheat AI baseline for course defense fairness contrast."""

from __future__ import annotations

import math
from typing import Tuple

from blade_mind.ai.fsm_agent import (
    BLUE_ATTACK_STATES,
    make_portal_move_cmd,
    wants_safe_heal,
)
from blade_mind.core.config import (
    ACTION_REPEAT,
    ARENA_CENTER,
    ARENA_RADIUS,
    CHARGE_ARMOR_TICKS,
    CHARGE_TIER1_TICKS,
    CHEAT_DELAY_TICKS,
    EXECUTION_TRIGGER_RANGE,
    GRAPPLE_MAX_RANGE,
    WHITE_3,
    BLUE_1,
    BLUE_2,
)
from blade_mind.core.features import BaseAgent, compute_action_masks, line_intersects_any_pillar
from blade_mind.core.types import (
    ActionCommand,
    ArenaSnapshot,
    CombatAction,
    FighterSnapshot,
    FighterState,
    MoveDir,
)

AUTO_PARRY_RANGE_PX: float = 220.0
CHEAT_TACTIC_LABEL: str = "0ms 读帧锁死蓝霸体"

_AUTO_PARRY_LAST_TICK = {
    FighterState.WHITE_3: WHITE_3.startup + WHITE_3.active - 1,
    FighterState.BLUE_RELEASE_1: BLUE_1.startup + BLUE_1.active - 1,
    FighterState.BLUE_RELEASE_2: BLUE_2.startup + BLUE_2.active - 1,
}


class Cheat0msAgent(BaseAgent):
    """Unfair 0ms reaction-delay opponent that reads exact frame-0 attack releases.

    Contract for course defense contrast:
      - `delay_ticks = 0` (0 ms input reading; intentionally bypasses bamboo stealth
        as part of the course defense contrast vs fair 200ms AI).
      - NEVER parries during opponent `CHARGING` -> immune to 「蓄转闪」 feint-dodge bait!
      - The EXACT tick (t=0) opponent enters `WHITE_3`, `BLUE_RELEASE_1` or `BLUE_RELEASE_2`
        within 220 px and `PARRY` is legal, immediately fires `CombatAction.PARRY`
        (bypassing `ACTION_REPEAT`).
      - Blue startup is 14-15 ticks and Parry startup is 4 ticks, so it achieves
        100% deterministic auto-parry + instant Execution punish.
      - Chases across floors through portals and punishes healing with an instant grapple.
    """

    name: str = "0ms 读指令作弊 AI"
    delay_ticks: int = CHEAT_DELAY_TICKS

    def __init__(self, seed: int | None = None) -> None:
        self.seed = seed
        self.delay_ticks = CHEAT_DELAY_TICKS
        self._repeat_left: int = 0
        self._cached_cmd: ActionCommand = ActionCommand()
        self._action_probs: Tuple[Tuple[str, float], ...] = (
            ("0ms 锁定监测", 0.90),
            ("精确控距", 0.07),
            ("抓帧反击", 0.03),
        )

    def reset(self) -> None:
        self._repeat_left = 0
        self._cached_cmd = ActionCommand()
        self._action_probs = (
            ("0ms 锁定监测", 0.90),
            ("精确控距", 0.07),
            ("抓帧反击", 0.03),
        )

    def get_action_probs(self) -> Tuple[Tuple[str, float], ...]:
        return self._action_probs

    def get_dda_info(self) -> Tuple[float, str, int]:
        return (1.0, "作弊锁帧", 0)

    def get_counter_tactic_label(self) -> str:
        return CHEAT_TACTIC_LABEL

    def _emit(self, cmd: ActionCommand, probs: Tuple[Tuple[str, float], ...]) -> ActionCommand:
        """Bypass ACTION_REPEAT: instantaneous reaction."""
        self._action_probs = probs
        self._cached_cmd = cmd
        self._repeat_left = 0
        return cmd

    def act(
        self,
        self_f: FighterSnapshot,
        opp_f: FighterSnapshot,
        arena: ArenaSnapshot,
    ) -> ActionCommand:
        move_mask, combat_mask = compute_action_masks(self_f, opp_f)
        same_floor = self_f.floor == opp_f.floor
        dist = math.hypot(opp_f.x - self_f.x, opp_f.y - self_f.y) if same_floor else 9999.0
        center_dist = math.hypot(self_f.x - ARENA_CENTER[0], self_f.y - ARENA_CENTER[1])
        hp_ratio = self_f.hp / max(1.0, self_f.max_hp)

        # --- PRIORITY 0: multi-floor chase (finish healing first if wounded) ---
        if not same_floor:
            if self_f.state == FighterState.HEALING and combat_mask[CombatAction.HEAL_C]:
                return self._emit(
                    ActionCommand(MoveDir.IDLE, CombatAction.HEAL_C),
                    (("凝血回春", 0.90), ("追击换层", 0.10)),
                )
            if hp_ratio < 0.60 and self_f.heal_charges > 0 and combat_mask[CombatAction.HEAL_C]:
                return self._emit(
                    ActionCommand(MoveDir.IDLE, CombatAction.HEAL_C),
                    (("凝血回春", 0.90), ("追击换层", 0.10)),
                )
            if self_f.state == FighterState.CHARGING and combat_mask[CombatAction.RELEASE_BLUE]:
                return self._emit(
                    ActionCommand(MoveDir.IDLE, CombatAction.RELEASE_BLUE),
                    (("放出蓝霸", 0.80), ("追击换层", 0.20)),
                )
            nav = make_portal_move_cmd(self_f, opp_f, move_mask)
            if nav is None:
                nav = ActionCommand(MoveDir.IDLE, CombatAction.NONE)
            return self._emit(nav, (("0ms 追击换层", 0.88), ("穿梭楼阁", 0.12)))

        los_blocked = line_intersects_any_pillar(
            self_f.x, self_f.y, opp_f.x, opp_f.y, arena.pillars, floor_id=self_f.floor
        )

        # --- PRIORITY 1: 0ms frame-perfect AUTO-PARRY (bypasses ACTION_REPEAT) ---
        last_tick = _AUTO_PARRY_LAST_TICK.get(opp_f.state)
        if (
            opp_f.state in BLUE_ATTACK_STATES
            and last_tick is not None
            and opp_f.state_tick <= last_tick
            and dist <= AUTO_PARRY_RANGE_PX
            and combat_mask[CombatAction.PARRY]
        ):
            return self._emit(
                ActionCommand(MoveDir.IDLE, CombatAction.PARRY),
                (("0ms 读指令必振", 0.99), ("瞬发处决", 0.01)),
            )

        # --- PRIORITY 2: Instant Disarmed Execution punish (bypasses ACTION_REPEAT) ---
        if (
            self_f.can_execute_ticks > 0
            and opp_f.state == FighterState.DISARMED
            and dist <= EXECUTION_TRIGGER_RANGE
            and combat_mask[CombatAction.WHITE_ATTACK]
        ):
            return self._emit(
                ActionCommand(MoveDir.FORWARD, CombatAction.WHITE_ATTACK),
                (("瞬发处决斩", 0.98), ("0ms 锁帧", 0.02)),
            )

        # --- PRIORITY 2b: Punish Healing / Aegis-broken / Disarmed instantly ---
        if opp_f.state in (FighterState.HEALING, FighterState.AEGIS_BROKEN, FighterState.DISARMED):
            label = "0ms 抓回血" if opp_f.state == FighterState.HEALING else "0ms 抓破绽"
            if (
                dist > 120.0
                and dist <= GRAPPLE_MAX_RANGE
                and not los_blocked
                and combat_mask[CombatAction.GRAPPLE_ENEMY]
            ):
                return self._emit(
                    ActionCommand(MoveDir.FORWARD, CombatAction.GRAPPLE_ENEMY),
                    ((f"{label} · 瞬发飞索", 0.95), ("全速追击", 0.05)),
                )
            if dist <= 118.0 and combat_mask[CombatAction.WHITE_ATTACK]:
                return self._emit(
                    ActionCommand(MoveDir.FORWARD, CombatAction.WHITE_ATTACK),
                    ((f"{label} · 白刀斩杀", 0.92), ("压制斩击", 0.08)),
                )
            if dist > 118.0 and move_mask[int(MoveDir.FORWARD)]:
                return self._emit(
                    ActionCommand(MoveDir.FORWARD, CombatAction.NONE),
                    ((f"{label} · 全速追击", 0.90), ("飞索准备", 0.10)),
                )

        # --- PRIORITY 3: Instant Hitstun Break / Ultimate (bypasses ACTION_REPEAT) ---
        if self_f.state == FighterState.HITSTUN:
            if combat_mask[CombatAction.ULTIMATE_V]:
                return self._emit(
                    ActionCommand(MoveDir.IDLE, CombatAction.ULTIMATE_V),
                    (("瞬发觉醒反打", 0.96), ("受击拆火", 0.04)),
                )
            if combat_mask[CombatAction.BREAK_F]:
                return self._emit(
                    ActionCommand(MoveDir.IDLE, CombatAction.BREAK_F),
                    (("瞬发拆火", 0.95), ("反击准备", 0.05)),
                )

        # --- PRIORITY 3b: Safe healing when wounded and far away ---
        if wants_safe_heal(self_f, opp_f, combat_mask, dist, los_blocked) and (
            opp_f.state not in BLUE_ATTACK_STATES
        ):
            return self._emit(
                ActionCommand(MoveDir.BACK, CombatAction.HEAL_C),
                (("凝血回春", 0.90), ("0ms 监测", 0.10)),
            )

        # --- PRIORITY 4: Hold patient spacing during opponent CHARGING (NEVER fooled!) ---
        if opp_f.state == FighterState.CHARGING:
            # Never fire PARRY during CHARGING; wait for frame-0 release trigger!
            if self_f.state == FighterState.CHARGING and combat_mask[CombatAction.RELEASE_BLUE]:
                if dist <= 135.0 and self_f.charge_ticks >= CHARGE_TIER1_TICKS:
                    return self._emit(
                        ActionCommand(MoveDir.FORWARD, CombatAction.RELEASE_BLUE),
                        (("读帧霸体抢招", 0.85), ("静候红振", 0.15)),
                    )
            # White only interrupts a charger that has NOT yet formed Blue Armor
            if (
                dist <= 105.0
                and combat_mask[CombatAction.WHITE_ATTACK]
                and not opp_f.blue_armor
                and opp_f.charge_ticks < CHARGE_ARMOR_TICKS
            ):
                return self._emit(
                    ActionCommand(MoveDir.FORWARD, CombatAction.WHITE_ATTACK),
                    (("打断未霸体蓄力", 0.90), ("静候红振", 0.10)),
                )
            move = MoveDir.FORWARD if dist > 155.0 else (MoveDir.BACK if dist < 110.0 else MoveDir.IDLE)
            if not move_mask[int(move)]:
                move = MoveDir.IDLE
            return self._emit(
                ActionCommand(move, CombatAction.NONE),
                (("免疫骗振监控", 0.94), ("0ms 锁帧待机", 0.06)),
            )

        # Normal cadence for neutral pressure/punishes
        if self._repeat_left > 0:
            self._repeat_left -= 1
            if (
                move_mask[int(self._cached_cmd.move_dir)]
                and combat_mask[int(self._cached_cmd.combat)]
                and self._cached_cmd.world_move is None
            ):
                return self._cached_cmd

        cmd = self._decide_tactical(self_f, opp_f, arena, dist, center_dist, move_mask, combat_mask, los_blocked)
        m = cmd.move_dir if move_mask[int(cmd.move_dir)] else MoveDir.IDLE
        c = cmd.combat if combat_mask[int(cmd.combat)] else CombatAction.NONE
        cmd = ActionCommand(m, c)
        self._cached_cmd = cmd
        self._repeat_left = ACTION_REPEAT - 1
        return cmd

    def _decide_tactical(
        self,
        self_f: FighterSnapshot,
        opp_f: FighterSnapshot,
        arena: ArenaSnapshot,
        dist: float,
        center_dist: float,
        move_mask: object,
        combat_mask: object,
        los_blocked: bool,
    ) -> ActionCommand:
        st = self_f.state
        hp_ratio = self_f.hp / max(1.0, self_f.max_hp)

        # Healing: dodge out of an incoming hit, otherwise keep the channel
        if st == FighterState.HEALING:
            if (
                opp_f.state in (
                    FighterState.WHITE_1,
                    FighterState.WHITE_2,
                    FighterState.WHITE_3,
                    FighterState.BLUE_RELEASE_1,
                    FighterState.BLUE_RELEASE_2,
                )
                and dist < 150.0
                and combat_mask[CombatAction.DODGE]
            ):
                self._action_probs = (("读帧避招", 0.92), ("凝血回春", 0.08))
                return ActionCommand(MoveDir.BACK, CombatAction.DODGE)
            self._action_probs = (("凝血回春", 0.90), ("0ms 监测", 0.10))
            return ActionCommand(MoveDir.BACK if dist < 200.0 else MoveDir.IDLE, CombatAction.HEAL_C)

        # In Charging state: release crisply on Tier 1/2, or dodge-cancel if opp parries
        if st == FighterState.CHARGING:
            if opp_f.state == FighterState.PARRY and combat_mask[CombatAction.DODGE]:
                self._action_probs = (("读帧避振", 0.95), ("反击准备", 0.05))
                return ActionCommand(MoveDir.LEFT, CombatAction.DODGE)
            if self_f.charge_ticks >= CHARGE_TIER1_TICKS and dist <= 145.0 and combat_mask[CombatAction.RELEASE_BLUE]:
                self._action_probs = (("蓝霸斩击", 0.88), ("抓帧压制", 0.12))
                return ActionCommand(MoveDir.FORWARD, CombatAction.RELEASE_BLUE)
            return ActionCommand(MoveDir.FORWARD, CombatAction.HOLD_CHARGE)

        # In White combo: extend safely unless opponent is about to hit/parry/armor up
        if st in (FighterState.WHITE_1, FighterState.WHITE_2):
            if opp_f.state == FighterState.PARRY and combat_mask[CombatAction.DODGE]:
                self._action_probs = (("读帧避振", 0.92), ("拉开身位", 0.08))
                return ActionCommand(MoveDir.BACK, CombatAction.DODGE)
            if opp_f.blue_armor and opp_f.state == FighterState.CHARGING and combat_mask[CombatAction.DODGE]:
                self._action_probs = (("读帧避蓝霸体", 0.90), ("拉开身位", 0.10))
                return ActionCommand(MoveDir.BACK, CombatAction.DODGE)
            if dist <= 112.0 and combat_mask[CombatAction.WHITE_ATTACK]:
                self._action_probs = (("白刀精准连段", 0.90), ("压制斩击", 0.10))
                return ActionCommand(MoveDir.FORWARD, CombatAction.WHITE_ATTACK)
            return ActionCommand(MoveDir.IDLE, CombatAction.NONE)

        # Optimal V awakening when pressured or ready for lethal push
        if combat_mask[CombatAction.ULTIMATE_V] and (hp_ratio < 0.70 or dist < 170.0):
            self._action_probs = (("瞬发觉醒压制", 0.92), ("抓帧反击", 0.08))
            return ActionCommand(MoveDir.FORWARD, CombatAction.ULTIMATE_V)

        # Punish whiffed parry / recovery frame-perfectly
        if (
            opp_f.parry_recovery
            or (opp_f.state in BLUE_ATTACK_STATES and opp_f.state_tick >= max(1, opp_f.state_duration - 12))
            or (opp_f.state in (FighterState.DODGE,) and opp_f.state_tick >= 10)
        ) and dist <= 125.0 and combat_mask[CombatAction.WHITE_ATTACK]:
            self._action_probs = (("抓后摇必中", 0.96), ("白刀连段", 0.04))
            return ActionCommand(MoveDir.FORWARD, CombatAction.WHITE_ATTACK)

        # Grapple interrupt when opponent is mid/far range and unobstructed
        if (
            dist > 195.0
            and not los_blocked
            and combat_mask[CombatAction.GRAPPLE_ENEMY]
            and opp_f.state in (FighterState.IDLE, FighterState.MOVE, FighterState.DISARMED)
        ):
            self._action_probs = (("飞索抓人", 0.88), ("贴身压制", 0.12))
            return ActionCommand(MoveDir.FORWARD, CombatAction.GRAPPLE_ENEMY)

        # Dodge out of incoming white attack if too close
        if (
            opp_f.state in (FighterState.WHITE_1, FighterState.WHITE_2)
            and opp_f.state_tick <= 6
            and dist <= 112.0
            and combat_mask[CombatAction.DODGE]
        ):
            self._action_probs = (("读帧躲白刀", 0.93), ("抓后摇", 0.07))
            return ActionCommand(MoveDir.BACK, CombatAction.DODGE)

        # Close-range robotic white pressure
        if dist <= 104.0 and combat_mask[CombatAction.WHITE_ATTACK] and opp_f.state != FighterState.PARRY:
            self._action_probs = (("0ms 白刀压制", 0.86), ("抓帧反击", 0.14))
            return ActionCommand(MoveDir.FORWARD, CombatAction.WHITE_ATTACK)

        # Approach cleanly without getting cornered
        move = MoveDir.FORWARD if dist > 92.0 else MoveDir.BACK
        if center_dist > 0.82 * ARENA_RADIUS and move == MoveDir.BACK:
            move = MoveDir.LEFT
        self._action_probs = (("0ms 锁定逼近", 0.84), ("精确控距", 0.16))
        return ActionCommand(move, CombatAction.NONE)
