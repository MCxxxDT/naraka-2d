"""Shared v2.0 observation extractor, 11-action legality mask, spatial helpers, and BaseAgent."""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from typing import Optional, Sequence, Tuple

import numpy as np

from blade_mind.core.config import (
    ARENA_CENTER,
    ARENA_RADIUS,
    AWAKEN_DODGE_COST_MULT,
    AWAKEN_DURATION_TICKS,
    BREAK_COOLDOWN_TICKS,
    CHARGE_TIER2_TICKS,
    COMBAT_ACTION_DIM,
    DODGE_STAMINA_COST,
    EXECUTION_TRIGGER_RANGE,
    GRAPPLE_COOLDOWN_TICKS,
    GRAPPLE_MAX_RANGE,
    GRU_FEAT_DIM,
    MAX_HP,
    MAX_RAGE,
    MAX_STAMINA,
    MOVE_DIR_DIM,
    OBS_DIM,
    PARRY_STAMINA_COST,
    PILLAR_POSITIONS,
    PILLAR_RADIUS,
    WHITE_1,
    WHITE_2,
)
from blade_mind.core.types import (
    ActionCommand,
    ArenaSnapshot,
    CombatAction,
    FighterSnapshot,
    FighterState,
    MoveDir,
)
from blade_mind.core.world_map import floor_los_blocked, get_floor_layout

_INV_SQRT2: float = 0.7071067811865475

_REL_DIR_BASIS: Tuple[Tuple[float, float], ...] = (
    (0.0, 0.0),
    (1.0, 0.0),
    (-1.0, 0.0),
    (0.0, -1.0),
    (0.0, 1.0),
    (_INV_SQRT2, -_INV_SQRT2),
    (_INV_SQRT2, _INV_SQRT2),
    (-_INV_SQRT2, -_INV_SQRT2),
    (-_INV_SQRT2, _INV_SQRT2),
)


def relative_move_to_world(
    move_dir: MoveDir, self_f: FighterSnapshot, opp_f: FighterSnapshot
) -> Tuple[float, float]:
    """Convert opponent-relative MoveDir into a normalized world (dx, dy) vector."""
    fwd, right = _REL_DIR_BASIS[int(move_dir)]
    if fwd == 0.0 and right == 0.0:
        return (0.0, 0.0)
    dx = opp_f.x - self_f.x
    dy = opp_f.y - self_f.y
    dist = math.hypot(dx, dy)
    if dist < 1e-5:
        ux, uy = math.cos(self_f.facing), math.sin(self_f.facing)
    else:
        ux, uy = dx / dist, dy / dist
    rx, ry = -uy, ux
    return (fwd * ux + right * rx, fwd * uy + right * ry)


def segment_circle_intersects(
    x1: float, y1: float, x2: float, y2: float, cx: float, cy: float, r: float
) -> bool:
    vx, vy = x2 - x1, y2 - y1
    seg_len_sq = vx * vx + vy * vy
    if seg_len_sq < 1e-9:
        return (x1 - cx) ** 2 + (y1 - cy) ** 2 <= r * r
    t = max(0.0, min(1.0, ((cx - x1) * vx + (cy - y1) * vy) / seg_len_sq))
    px = x1 + t * vx
    py = y1 + t * vy
    return (px - cx) ** 2 + (py - cy) ** 2 <= r * r


def line_intersects_any_pillar(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    pillars: Sequence[Tuple[float, float, float]] = (),
    floor_id: Optional[int] = None,
) -> bool:
    if floor_id is not None:
        return floor_los_blocked(x1, y1, x2, y2, floor_id)
    if not pillars:
        pillars = tuple((px, py, PILLAR_RADIUS) for px, py in PILLAR_POSITIONS)
    for px, py, pr in pillars:
        if segment_circle_intersects(x1, y1, x2, y2, px, py, pr):
            return True
    return False


def select_best_escape_pillar(
    self_f: FighterSnapshot,
    opp_f: FighterSnapshot,
    pillars: Sequence[Tuple[float, float, float]] = (),
) -> Tuple[int, float]:
    """Select the best in-range stone pillar on self's floor for grapple disengagement."""
    if not pillars:
        pillars = get_floor_layout(self_f.floor).pillars
    best_idx = -1
    best_score = -1e9
    best_angle = math.atan2(ARENA_CENTER[1] - self_f.y, ARENA_CENTER[0] - self_f.x)
    for idx, (px, py, _pr) in enumerate(pillars):
        dist_self = math.hypot(px - self_f.x, py - self_f.y)
        if dist_self < 65.0 or dist_self > GRAPPLE_MAX_RANGE:
            continue
        dist_opp = math.hypot(px - opp_f.x, py - opp_f.y)
        score = dist_opp - 0.35 * dist_self
        if score > best_score:
            best_score = score
            best_idx = idx
            best_angle = math.atan2(py - self_f.y, px - self_f.x)
    return best_idx, best_angle


def compute_action_masks(
    self_f: FighterSnapshot, opp_f: FighterSnapshot
) -> Tuple[np.ndarray, np.ndarray]:
    """Return boolean legal masks: (move_mask[9], combat_mask[11])."""
    move_mask = np.zeros(MOVE_DIR_DIM, dtype=np.bool_)
    combat_mask = np.zeros(COMBAT_ACTION_DIM, dtype=np.bool_)

    move_mask[MoveDir.IDLE] = True
    combat_mask[CombatAction.NONE] = True

    st = self_f.state
    if st == FighterState.KO:
        return move_mask, combat_mask

    dodge_cost = DODGE_STAMINA_COST * (
        AWAKEN_DODGE_COST_MULT if self_f.awakened_ticks > 0 else 1.0
    )
    if "youming" in self_f.souljades:
        dodge_cost *= 0.60
    can_dodge_stamina = self_f.stamina >= dodge_cost - 1e-4
    can_parry_stamina = self_f.stamina >= PARRY_STAMINA_COST - 1e-4
    can_grapple = (
        self_f.grapple_cd <= 0
        and self_f.grapple_charges > 0
        and not self_f.grapple.active
    )
    can_break = self_f.break_cd <= 0
    can_ult = self_f.rage >= MAX_RAGE - 1e-4
    can_heal = self_f.heal_charges > 0 and self_f.hp < self_f.max_hp - 25.0
    same_floor = self_f.floor == opp_f.floor

    # 1. Locked states
    if st in (
        FighterState.DISARMED,
        FighterState.AEGIS_BROKEN,
        FighterState.EXECUTION,
        FighterState.GRAPPLE_CAST,
        FighterState.GRAPPLE_PULL_ENEMY,
        FighterState.GRAPPLE_PULL_PILLAR,
        FighterState.BREAK_F,
        FighterState.ULTIMATE_V,
        FighterState.DODGE,
        FighterState.BLUE_RELEASE_1,
        FighterState.BLUE_RELEASE_2,
        FighterState.PARRY,
        FighterState.WHITE_3,
    ):
        return move_mask, combat_mask

    # 2. Regular Hitstun: ONLY F Combo-Breaker or V Ultimate can break out!
    if st == FighterState.HITSTUN:
        if can_break:
            combat_mask[CombatAction.BREAK_F] = True
        if can_ult:
            combat_mask[CombatAction.ULTIMATE_V] = True
        return move_mask, combat_mask

    # 3. Healing Pill Channel: slow walk + cancel via dodge / white / charge / parry / ult
    if st == FighterState.HEALING:
        move_mask[:] = True
        combat_mask[CombatAction.HEAL_C] = True
        if can_dodge_stamina:
            combat_mask[CombatAction.DODGE] = True
        if can_parry_stamina:
            combat_mask[CombatAction.PARRY] = True
        combat_mask[CombatAction.WHITE_ATTACK] = True
        combat_mask[CombatAction.HOLD_CHARGE] = True
        if can_ult:
            combat_mask[CombatAction.ULTIMATE_V] = True
        return move_mask, combat_mask

    # 4. White 1 / White 2 cancel windows (can chain into White 2 / Blue 3, Charge, or Dodge!)
    if st in (FighterState.WHITE_1, FighterState.WHITE_2):
        spec = WHITE_1 if st == FighterState.WHITE_1 else WHITE_2
        if spec.cancel_start <= self_f.state_tick <= spec.cancel_end:
            combat_mask[CombatAction.WHITE_ATTACK] = True
            combat_mask[CombatAction.HOLD_CHARGE] = True
            if can_dodge_stamina:
                move_mask[:] = True
                combat_mask[CombatAction.DODGE] = True
        if can_ult:
            combat_mask[CombatAction.ULTIMATE_V] = True
        return move_mask, combat_mask

    # 5. Blue Focus Charging: slow stalk + hold / release / 蓄转闪 / V-ult
    if st == FighterState.CHARGING:
        move_mask[:] = True
        combat_mask[CombatAction.HOLD_CHARGE] = True
        combat_mask[CombatAction.RELEASE_BLUE] = True
        if can_dodge_stamina:
            combat_mask[CombatAction.DODGE] = True
        if can_ult:
            combat_mask[CombatAction.ULTIMATE_V] = True
        return move_mask, combat_mask

    # 6. Neutral (IDLE / MOVE)
    move_mask[:] = True
    combat_mask[CombatAction.WHITE_ATTACK] = True
    combat_mask[CombatAction.HOLD_CHARGE] = True
    if can_parry_stamina:
        combat_mask[CombatAction.PARRY] = True
    if can_dodge_stamina:
        combat_mask[CombatAction.DODGE] = True
    if can_grapple:
        dist = math.hypot(opp_f.x - self_f.x, opp_f.y - self_f.y)
        if same_floor and dist <= GRAPPLE_MAX_RANGE + 24.0:
            combat_mask[CombatAction.GRAPPLE_ENEMY] = True
        p_idx, _ = select_best_escape_pillar(self_f, opp_f)
        if p_idx >= 0:
            combat_mask[CombatAction.GRAPPLE_PILLAR] = True
    if can_break:
        combat_mask[CombatAction.BREAK_F] = True
    if can_ult:
        combat_mask[CombatAction.ULTIMATE_V] = True
    if can_heal:
        combat_mask[CombatAction.HEAL_C] = True

    return move_mask, combat_mask


def _coarse_state_flags_self(st: FighterState) -> Tuple[float, ...]:
    is_neutral = float(st in (FighterState.IDLE, FighterState.MOVE, FighterState.HEALING))
    is_white = float(st in (FighterState.WHITE_1, FighterState.WHITE_2, FighterState.EXECUTION))
    is_charge = float(st == FighterState.CHARGING)
    is_blue = float(st in (FighterState.WHITE_3, FighterState.BLUE_RELEASE_1, FighterState.BLUE_RELEASE_2))
    is_parry = float(st == FighterState.PARRY)
    is_mobility = float(
        st in (
            FighterState.DODGE,
            FighterState.GRAPPLE_CAST,
            FighterState.GRAPPLE_PULL_ENEMY,
            FighterState.GRAPPLE_PULL_PILLAR,
            FighterState.BREAK_F,
            FighterState.ULTIMATE_V,
        )
    )
    is_vuln = float(st in (FighterState.HITSTUN, FighterState.DISARMED, FighterState.AEGIS_BROKEN, FighterState.KO))
    return (is_neutral, is_white, is_charge, is_blue, is_parry, is_mobility, is_vuln)


def _coarse_state_flags_opp(st: FighterState) -> Tuple[float, ...]:
    is_neutral = float(st in (FighterState.IDLE, FighterState.MOVE))
    is_white = float(st in (FighterState.WHITE_1, FighterState.WHITE_2, FighterState.EXECUTION))
    is_charge = float(st == FighterState.CHARGING)
    is_blue = float(st in (FighterState.WHITE_3, FighterState.BLUE_RELEASE_1, FighterState.BLUE_RELEASE_2))
    is_heal_or_mob = float(
        st in (
            FighterState.HEALING,
            FighterState.DODGE,
            FighterState.GRAPPLE_CAST,
            FighterState.GRAPPLE_PULL_ENEMY,
            FighterState.GRAPPLE_PULL_PILLAR,
        )
    )
    return (is_neutral, is_white, is_charge, is_blue, is_heal_or_mob)


def extract_observation(
    self_f: FighterSnapshot,
    opp_f: FighterSnapshot,
    pillars: Sequence[Tuple[float, float, float]] = (),
    style_probs: Sequence[float] = (0.25, 0.25, 0.25, 0.25),
) -> np.ndarray:
    """Build the frozen 48-dim float32 observation vector for PPO / BC / Evaluation."""
    floor_layout = get_floor_layout(self_f.floor)
    if not pillars:
        pillars = floor_layout.pillars

    same_floor = self_f.floor == opp_f.floor
    dx = opp_f.x - self_f.x
    dy = opp_f.y - self_f.y
    dist = math.hypot(dx, dy) if same_floor else 2.0 * ARENA_RADIUS
    angle_to_opp = math.atan2(dy, dx) if dist > 1e-5 else self_f.facing
    rel_facing = angle_to_opp - self_f.facing

    self_center_dist = math.hypot(self_f.x - ARENA_CENTER[0], self_f.y - ARENA_CENTER[1])
    opp_center_dist = math.hypot(opp_f.x - ARENA_CENTER[0], opp_f.y - ARENA_CENTER[1])
    los_blocked = float(
        (not same_floor)
        or opp_f.in_stealth
        or floor_los_blocked(self_f.x, self_f.y, opp_f.x, opp_f.y, self_f.floor)
    )

    nearest_p_dist = 9999.0
    nearest_p_angle = 0.0
    for px, py, _pr in pillars:
        pd = math.hypot(px - self_f.x, py - self_f.y)
        if pd < nearest_p_dist:
            nearest_p_dist = pd
            nearest_p_angle = math.atan2(py - self_f.y, px - self_f.x)

    angle_opp_to_self = math.atan2(-dy, -dx) if dist > 1e-5 else 0.0
    opp_facing_align = math.cos(opp_f.facing - angle_opp_to_self)

    self_timer = (
        min(1.0, self_f.state_tick / max(1, self_f.state_duration))
        if self_f.state_duration > 0
        else 0.0
    )
    opp_timer = (
        min(1.0, opp_f.state_tick / max(1, opp_f.state_duration))
        if opp_f.state_duration > 0
        else 0.0
    )

    obs = np.empty(OBS_DIM, dtype=np.float32)
    # 0..9: Relative Geometry & Multi-floor LOS (10)
    obs[0] = min(1.0, dist / (2.0 * ARENA_RADIUS))
    obs[1] = math.cos(rel_facing)
    obs[2] = math.sin(rel_facing)
    obs[3] = math.cos(angle_to_opp)
    obs[4] = math.sin(angle_to_opp)
    obs[5] = min(1.0, self_center_dist / ARENA_RADIUS)
    obs[6] = min(1.0, opp_center_dist / ARENA_RADIUS)
    obs[7] = los_blocked
    obs[8] = min(1.0, nearest_p_dist / ARENA_RADIUS)
    obs[9] = math.cos(nearest_p_angle - angle_to_opp)

    # 10..26: Self Real-time State (17)
    obs[10] = max(0.0, self_f.hp / max(1.0, self_f.max_hp))
    obs[11] = max(0.0, self_f.stamina / MAX_STAMINA)
    obs[12] = max(0.0, self_f.rage / MAX_RAGE)
    obs[13] = float(self_f.awakened_ticks > 0)
    obs[14] = float(self_f.heal_charges) / 3.0
    obs[15] = float(self_f.grapple_charges) / 3.0
    obs[16] = min(1.0, self_f.break_cd / BREAK_COOLDOWN_TICKS)
    obs[17] = min(1.0, self_f.charge_ticks / CHARGE_TIER2_TICKS)
    obs[18] = float(self_f.can_execute_ticks > 0)
    obs[19] = self_timer
    obs[20:27] = _coarse_state_flags_self(self_f.state)

    # 27..43: Opponent Delayed State (17)
    obs[27] = max(0.0, opp_f.hp / max(1.0, opp_f.max_hp))
    obs[28] = max(0.0, opp_f.stamina / MAX_STAMINA)
    obs[29] = max(0.0, opp_f.rage / MAX_RAGE)
    obs[30] = float(opp_f.awakened_ticks > 0)
    obs[31] = float(opp_f.state == FighterState.HEALING)
    obs[32] = float(opp_f.floor - self_f.floor) / 5.0
    obs[33] = min(1.0, opp_f.charge_ticks / CHARGE_TIER2_TICKS)
    obs[34] = opp_facing_align
    obs[35] = opp_timer
    obs[36] = float(opp_f.parry_active)
    obs[37] = float(opp_f.parry_recovery)
    obs[38] = float(opp_f.state in (FighterState.DISARMED, FighterState.AEGIS_BROKEN))
    obs[39:44] = _coarse_state_flags_opp(opp_f.state)

    # 44..47: Online GRU Playstyle Prior (4)
    obs[44] = float(style_probs[0])
    obs[45] = float(style_probs[1])
    obs[46] = float(style_probs[2])
    obs[47] = float(style_probs[3])
    return obs


def extract_gru_step_features(
    opp_f: FighterSnapshot,
    self_f: FighterSnapshot,
    prev_opp_state: FighterState = FighterState.IDLE,
    prev_dist: Optional[float] = None,
) -> np.ndarray:
    """Extract 14-dim per-decision-step opponent behavioral feature for GRU classifier."""
    dist = math.hypot(opp_f.x - self_f.x, opp_f.y - self_f.y)
    closing_speed = 0.0 if prev_dist is None else max(-1.0, min(1.0, (prev_dist - dist) / 40.0))
    st = opp_f.state
    is_feint_cancel = float(prev_opp_state == FighterState.CHARGING and st == FighterState.DODGE)

    feat = np.empty(GRU_FEAT_DIM, dtype=np.float32)
    feat[0] = min(1.0, dist / (2.0 * ARENA_RADIUS))
    feat[1] = closing_speed
    feat[2] = float(st in (FighterState.WHITE_1, FighterState.WHITE_2))
    feat[3] = float(st == FighterState.CHARGING)
    feat[4] = min(1.0, opp_f.charge_ticks / CHARGE_TIER2_TICKS)
    feat[5] = float(st in (FighterState.WHITE_3, FighterState.BLUE_RELEASE_1, FighterState.BLUE_RELEASE_2))
    feat[6] = float(st == FighterState.PARRY)
    feat[7] = float(st == FighterState.DODGE)
    feat[8] = is_feint_cancel
    feat[9] = float(
        st in (FighterState.GRAPPLE_CAST, FighterState.GRAPPLE_PULL_ENEMY, FighterState.GRAPPLE_PULL_PILLAR)
    )
    feat[10] = float(st in (FighterState.BREAK_F, FighterState.HEALING))
    feat[11] = float(opp_f.awakened_ticks > 0)
    feat[12] = max(0.0, opp_f.hp / max(1.0, opp_f.max_hp))
    feat[13] = max(0.0, opp_f.stamina / MAX_STAMINA)
    return feat


class BaseAgent(ABC):
    """Uniform control interface implemented by FSM, 0ms Cheat AI, and 200ms Fair PPO+GRU AI."""

    name: str = "BaseAgent"
    delay_ticks: int = 12

    def reset(self) -> None:
        """Reset per-round internal state."""

    @abstractmethod
    def act(
        self,
        self_f: FighterSnapshot,
        opp_f: FighterSnapshot,
        arena: ArenaSnapshot,
    ) -> ActionCommand:
        """Produce an ActionCommand given self real-time state and (possibly delayed) opp state."""

    def get_action_probs(self) -> Tuple[Tuple[str, float], ...]:
        return ()

    def get_style_probs(self) -> Tuple[float, float, float, float]:
        return (0.25, 0.25, 0.25, 0.25)

    def get_counter_tactic_label(self) -> str:
        return "均衡立回观察"

    def get_dda_info(self) -> Tuple[float, str, int]:
        return (0.5, "标准档", int(round(self.delay_ticks * 1000 / 60)))
