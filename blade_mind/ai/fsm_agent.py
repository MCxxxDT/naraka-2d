"""v2.0 Rule-based Finite State Machine AI agents.

Presets: balanced + 4 Naraka playstyles + novice proxy + 2 Dojo teaching dummies
(``dojo_blue`` slow clean Blue 1.0 telegrapher, ``dojo_parry`` charge-loving parrier).

v2.0 awareness: 4-floor chase via portals, ``WHITE_3`` as a parryable Blue attack,
respect for opponent ``blue_armor``, healing-pill punishes, Aegis-broken / Disarmed executions.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple, Union

import numpy as np

from blade_mind.ai.player_profile import PlayerHabitProfile
from blade_mind.core.config import (
    ACTION_REPEAT,
    ARENA_CENTER,
    ARENA_RADIUS,
    BOSS_VISION_RANGE_PX,
    CHARGE_TIER1_TICKS,
    CHARGE_TIER2_TICKS,
    EXECUTION_TRIGGER_RANGE,
    FAIR_DELAY_TICKS,
    FIGHTER_RADIUS,
    GRAPPLE_MAX_RANGE,
)
from blade_mind.core.features import (
    BaseAgent,
    compute_action_masks,
    line_intersects_any_pillar,
    segment_circle_intersects,
)
from blade_mind.core.world_map import floor_los_blocked
from blade_mind.core.types import (
    ActionCommand,
    ArenaSnapshot,
    CombatAction,
    FighterSnapshot,
    FighterState,
    MoveDir,
    PlayerStyle,
)
from blade_mind.core.world_map import (
    FloorPortal,
    find_portal_toward_floor,
    get_floor_layout,
    segment_intersects_rect,
)

STYLE_PRESET_LABELS: Dict[str, str] = {
    "balanced": "均衡基准",
    "white_rush": "莽夫白刀流",
    "blue_gamble": "蓄力赌狗流",
    "parry_turtle": "龟缩振刀流",
    "feint_master": "蓄转闪骗振流",
    "novice": "新手代理",
    "dojo_dummy": "试招·木桩(关AI)",
    "dojo_blue": "试招·慢速蓝斩",
    "dojo_parry": "试招·振刀陪练",
}

_STYLE_ENUM_TO_NAME: Dict[PlayerStyle, str] = {
    PlayerStyle.WHITE_RUSH: "white_rush",
    PlayerStyle.BLUE_GAMBLE: "blue_gamble",
    PlayerStyle.PARRY_TURTLE: "parry_turtle",
    PlayerStyle.FEINT_MASTER: "feint_master",
}

_DEFAULT_TACTIC_LABELS: Dict[str, str] = {
    "balanced": "均衡立回 · 读节奏博弈",
    "white_rush": "白刀压制 · 贴身连段",
    "blue_gamble": "蓝霸体赌招 · 重击博弈",
    "parry_turtle": "龟缩防守 · 守株待振",
    "feint_master": "蓄转闪骗振 · 飞索拉扯",
    "novice": "新手试探 · 慢速出招",
    "dojo_dummy": "训练木桩 · 自由试招",
    "dojo_blue": "教学 · 慢速蓝斩示范",
    "dojo_parry": "教学 · 振刀陪练",
}

# Blue-flagged (parryable) attacks in the true Naraka katana ruleset: 3rd white hit + Blue 1.0/2.0 releases.
BLUE_ATTACK_STATES: Tuple[FighterState, ...] = (
    FighterState.WHITE_3,
    FighterState.BLUE_RELEASE_1,
    FighterState.BLUE_RELEASE_2,
)
_VULNERABLE_STATES: Tuple[FighterState, ...] = (FighterState.DISARMED, FighterState.AEGIS_BROKEN)
_DOJO_STYLES: Tuple[str, ...] = ("dojo_dummy", "dojo_blue", "dojo_parry")
HEAL_LOW_HP_RATIO: float = 0.35
HEAL_SAFE_DIST: float = 250.0


# ---------------------------------------------------------------------------
# Shared multi-floor navigation helpers (also used by Cheat0msAgent / Fair200msPPOAgent)
# ---------------------------------------------------------------------------
def _path_clear(x: float, y: float, dx: float, dy: float, floor_id: int, length: float = 105.0) -> bool:
    """Probe a short fighter-width segment for pillars / walls on `floor_id`."""
    layout = get_floor_layout(floor_id)
    ex, ey = x + dx * length, y + dy * length
    for px, py, pr in layout.pillars:
        if segment_circle_intersects(x, y, ex, ey, px, py, pr + FIGHTER_RADIUS + 3.0):
            return False
    for w in layout.walls:
        if segment_intersects_rect(x, y, ex, ey, w, pad=FIGHTER_RADIUS + 2.0):
            return False
    return True


def steer_toward_point(
    self_f: FighterSnapshot, tx: float, ty: float
) -> Tuple[float, float]:
    """Unit world-move vector heading to (tx, ty), steering around pillars / walls."""
    dx, dy = tx - self_f.x, ty - self_f.y
    dist = math.hypot(dx, dy)
    if dist < 3.0:
        return (math.cos(self_f.facing), math.sin(self_f.facing))
    ux, uy = dx / dist, dy / dist
    probe = min(105.0, dist)
    base = math.atan2(uy, ux)
    # Prefer the turn side consistent with the sign of the cross product for stable steering
    for off_deg in (0.0, 38.0, -38.0, 72.0, -72.0, 108.0, -108.0):
        a = base + math.radians(off_deg)
        cx, cy = math.cos(a), math.sin(a)
        if _path_clear(self_f.x, self_f.y, cx, cy, self_f.floor, probe):
            return (cx, cy)
    return (ux, uy)


def navigate_toward_opponent_floor(
    self_f: FighterSnapshot, opp_f: FighterSnapshot
) -> Optional[Tuple[Tuple[float, float], FloorPortal]]:
    """Return (unit world_move, portal) toward the doorway/staircase leading to opp's floor."""
    if self_f.floor == opp_f.floor:
        return None
    portal = find_portal_toward_floor(self_f.floor, opp_f.floor)
    if portal is None:
        return None
    return steer_toward_point(self_f, portal.x, portal.y), portal


def make_portal_move_cmd(
    self_f: FighterSnapshot,
    opp_f: FighterSnapshot,
    move_mask: np.ndarray,
    combat: CombatAction = CombatAction.NONE,
) -> Optional[ActionCommand]:
    """Build a `world_move` command pointing straight toward the portal to opp's floor."""
    nav = navigate_toward_opponent_floor(self_f, opp_f)
    if nav is None:
        return None
    vec, _portal = nav
    if not move_mask[int(MoveDir.FORWARD)]:
        return ActionCommand(MoveDir.IDLE, combat)
    return ActionCommand(MoveDir.FORWARD, combat, world_move=vec)


def wants_safe_heal(
    self_f: FighterSnapshot,
    opp_f: FighterSnapshot,
    combat_mask: np.ndarray,
    dist: float,
    los_blocked: bool,
    ratio: float = HEAL_LOW_HP_RATIO,
) -> bool:
    """Low HP + charges + legal + opponent far (>250 px) or occluded / on another floor."""
    if not combat_mask[int(CombatAction.HEAL_C)]:
        return False
    if self_f.heal_charges <= 0 or self_f.hp / max(1.0, self_f.max_hp) >= ratio:
        return False
    if self_f.floor != opp_f.floor:
        return True
    return dist > HEAL_SAFE_DIST or los_blocked


class RuleFSMAgent(BaseAgent):
    """Fair 200ms Finite-State Machine baseline with distinct playstyle presets.

    All actions strictly obey `compute_action_masks(self_f, opp_f)` and use
    `ACTION_REPEAT = 3` (50 ms tactical cadence) to prevent frame-by-frame jitter.
    """

    delay_ticks: int = FAIR_DELAY_TICKS

    def __init__(
        self,
        style: Union[str, PlayerStyle] = "balanced",
        seed: Optional[int] = None,
        delay_ticks: int = FAIR_DELAY_TICKS,
        habit_profile: Optional[PlayerHabitProfile] = None,
        vision_range: float = BOSS_VISION_RANGE_PX,
    ) -> None:
        if isinstance(style, PlayerStyle):
            style_key = _STYLE_ENUM_TO_NAME[style]
        else:
            style_key = str(style).strip().lower()
        if style_key not in STYLE_PRESET_LABELS:
            valid = ", ".join(STYLE_PRESET_LABELS.keys())
            raise ValueError(f"Unknown RuleFSMAgent style {style!r}. Expected one of: {valid}")

        self.style: str = style_key
        self.delay_ticks: int = int(delay_ticks)
        self.name: str = f"FSM-{STYLE_PRESET_LABELS[style_key]}"
        self._rng = np.random.default_rng(seed)
        self._is_dojo: bool = style_key in _DOJO_STYLES
        self._habit_profile: Optional[PlayerHabitProfile] = habit_profile
        self.vision_range: float = float(vision_range)
        self._saw_opp_enter_portal: bool = False

        if style_key == "novice":
            self._decision_repeat = 6
        elif style_key == "dojo_blue":
            self._decision_repeat = 4
        else:
            self._decision_repeat = ACTION_REPEAT
        self._repeat_left: int = 0
        self._cached_cmd: ActionCommand = ActionCommand()
        self._strafe_dir: MoveDir = MoveDir.LEFT if self._rng.random() < 0.5 else MoveDir.RIGHT
        self._strafe_timer: int = 0
        self._charge_target_ticks: int = CHARGE_TIER1_TICKS
        self._charge_feint_planned: bool = False
        self._charge_feint_at: int = 18
        self._dojo_wait: int = 0
        self._tactic_override: Optional[str] = None
        # Stealth loss-of-sight & cross-floor pursuit hesitation
        self._last_known_pos: Optional[Tuple[float, float]] = None
        self._last_known_floor: Optional[int] = None
        self._last_opp_stealth: bool = False
        self._prev_opp_floor: Optional[int] = None
        self._cross_floor_wait_ticks: int = 0
        self._stealth_patrol_angle: float = float(self._rng.uniform(0.0, math.tau))
        self._stealth_patrol_timer: int = 0
        self._parry_seen_ticks: int = 0
        self._parry_react_checked: bool = False
        self._action_probs: Tuple[Tuple[str, float], ...] = (
            ("游走试探", 0.55),
            ("白刀压制", 0.25),
            ("蓄力威慑", 0.20),
        )

    def _habit_deltas(self) -> Dict[str, float]:
        if self._habit_profile is None or self._habit_profile.rounds_observed <= 0 or self._is_dojo:
            return {
                "blue_armor_bias": 0.0,
                "parry_vs_blue_bias": 0.0,
                "parry_caution": 0.0,
                "feint_bias": 0.0,
                "rush_heal_bias": 0.0,
            }
        return self._habit_profile.get_tactical_deltas()

    def get_style_probs(self) -> Tuple[float, float, float, float]:
        if self._habit_profile is not None and self._habit_profile.rounds_observed > 0:
            return self._habit_profile.get_style_probs()
        return (0.25, 0.25, 0.25, 0.25)

    def reset(self) -> None:
        self._repeat_left = 0
        self._cached_cmd = ActionCommand()
        self._strafe_dir = MoveDir.LEFT if self._rng.random() < 0.5 else MoveDir.RIGHT
        self._strafe_timer = 0
        self._charge_target_ticks = CHARGE_TIER1_TICKS
        self._charge_feint_planned = False
        self._charge_feint_at = 18
        self._dojo_wait = 0
        self._tactic_override = None
        self._last_known_pos = None
        self._last_known_floor = None
        self._last_opp_stealth = False
        self._prev_opp_floor = None
        self._cross_floor_wait_ticks = 0
        self._saw_opp_enter_portal = False
        self._stealth_patrol_angle = float(self._rng.uniform(0.0, math.tau))
        self._stealth_patrol_timer = 0
        self._parry_seen_ticks = 0
        self._parry_react_checked = False
        self._action_probs = (
            ("游走试探", 0.55),
            ("白刀压制", 0.25),
            ("蓄力威慑", 0.20),
        )

    def get_action_probs(self) -> Tuple[Tuple[str, float], ...]:
        return self._action_probs

    def get_counter_tactic_label(self) -> str:
        if self._tactic_override:
            return self._tactic_override
        if self._habit_profile is not None and self._habit_profile.rounds_observed > 0 and not self._is_dojo:
            return self._habit_profile.get_adaptation_summary()
        return _DEFAULT_TACTIC_LABELS.get(self.style, "均衡立回 · 读节奏博弈")

    def get_dda_info(self) -> Tuple[float, str, int]:
        label = STYLE_PRESET_LABELS[self.style]
        delay_ms = int(round(self.delay_ticks * 1000 / 60))
        level_map = {
            "novice": 0.15,
            "balanced": 0.50,
            "white_rush": 0.55,
            "blue_gamble": 0.55,
            "parry_turtle": 0.60,
            "feint_master": 0.65,
            "dojo_dummy": 0.0,
            "dojo_blue": 0.20,
            "dojo_parry": 0.30,
        }
        return (level_map.get(self.style, 0.50), f"规则-{label}", delay_ms)

    def _set_probs(self, items: List[Tuple[str, float]]) -> None:
        total = sum(max(0.0, p) for _, p in items)
        if total <= 1e-6:
            self._action_probs = (("游走试探", 1.0),)
            return
        norm = [(lbl, round(max(0.0, p) / total, 3)) for lbl, p in items]
        norm.sort(key=lambda kv: kv[1], reverse=True)
        self._action_probs = tuple(norm[:3])

    def _sanitize_cmd(
        self,
        cmd: ActionCommand,
        move_mask: np.ndarray,
        combat_mask: np.ndarray,
    ) -> ActionCommand:
        m = cmd.move_dir if move_mask[int(cmd.move_dir)] else MoveDir.IDLE
        c = cmd.combat if combat_mask[int(cmd.combat)] else CombatAction.NONE
        wm = cmd.world_move if (cmd.world_move is not None and m != MoveDir.IDLE) else None
        return ActionCommand(move_dir=m, combat=c, world_move=wm)

    def _plan_new_charge(self) -> None:
        r = float(self._rng.random())
        if self.style == "blue_gamble":
            self._charge_feint_planned = r < 0.06
            self._charge_feint_at = int(self._rng.integers(14, 28))
            self._charge_target_ticks = (
                int(self._rng.integers(CHARGE_TIER2_TICKS, CHARGE_TIER2_TICKS + 12))
                if self._rng.random() < 0.58
                else int(self._rng.integers(CHARGE_TIER1_TICKS, CHARGE_TIER1_TICKS + 10))
            )
        elif self.style == "feint_master":
            self._charge_feint_planned = r < 0.72
            self._charge_feint_at = int(self._rng.integers(14, 34))
            self._charge_target_ticks = (
                int(self._rng.integers(CHARGE_TIER2_TICKS, CHARGE_TIER2_TICKS + 8))
                if self._rng.random() < 0.40
                else int(self._rng.integers(CHARGE_TIER1_TICKS, CHARGE_TIER1_TICKS + 8))
            )
        elif self.style == "white_rush":
            self._charge_feint_planned = r < 0.15
            self._charge_feint_at = 16
            self._charge_target_ticks = CHARGE_TIER1_TICKS + int(self._rng.integers(0, 6))
        elif self.style == "parry_turtle":
            self._charge_feint_planned = r < 0.30
            self._charge_feint_at = int(self._rng.integers(15, 26))
            self._charge_target_ticks = CHARGE_TIER1_TICKS + int(self._rng.integers(0, 10))
        elif self.style == "novice":
            self._charge_feint_planned = r < 0.05
            self._charge_feint_at = 18
            self._charge_target_ticks = int(
                self._rng.integers(CHARGE_TIER1_TICKS, CHARGE_TIER1_TICKS + 24)
            )
        elif self.style == "dojo_blue":
            self._charge_feint_planned = False
            self._charge_feint_at = 999
            self._charge_target_ticks = CHARGE_TIER1_TICKS + 6  # Clean, readable Blue 1.0
        else:  # balanced
            self._charge_feint_planned = r < 0.32
            self._charge_feint_at = int(self._rng.integers(15, 30))
            self._charge_target_ticks = (
                CHARGE_TIER2_TICKS + int(self._rng.integers(0, 8))
                if self._rng.random() < 0.32
                else CHARGE_TIER1_TICKS + int(self._rng.integers(0, 10))
            )

    def _pick_strafe(self) -> MoveDir:
        self._strafe_timer -= 1
        if self._strafe_timer <= 0:
            self._strafe_dir = MoveDir.LEFT if self._rng.random() < 0.5 else MoveDir.RIGHT
            self._strafe_timer = int(self._rng.integers(10, 26))
        return self._strafe_dir

    # ------------------------------------------------------------------
    # Multi-floor chase & healing
    # ------------------------------------------------------------------
    def _decide_multifloor(
        self,
        self_f: FighterSnapshot,
        opp_f: FighterSnapshot,
        move_mask: np.ndarray,
        combat_mask: np.ndarray,
    ) -> ActionCommand:
        hp_ratio = self_f.hp / max(1.0, self_f.max_hp)
        if self_f.state == FighterState.HEALING and combat_mask[CombatAction.HEAL_C]:
            self._tactic_override = "回血休整 · 稳住阵脚"
            self._set_probs([("凝血回春", 0.90), ("追击换层", 0.07), ("静观走位", 0.03)])
            return ActionCommand(MoveDir.IDLE, CombatAction.HEAL_C)
        # Opponent is on another floor: totally safe to finish a healing pill first
        if (
            hp_ratio < 0.60
            and self_f.heal_charges > 0
            and combat_mask[CombatAction.HEAL_C]
            and not self._is_dojo
        ):
            self._tactic_override = "回血休整 · 稳住阵脚"
            self._set_probs([("凝血回春", 0.90), ("追击换层", 0.07), ("静观走位", 0.03)])
            return ActionCommand(MoveDir.IDLE, CombatAction.HEAL_C)
        if self_f.state == FighterState.CHARGING and combat_mask[CombatAction.RELEASE_BLUE]:
            return ActionCommand(MoveDir.IDLE, CombatAction.RELEASE_BLUE)
        if self._cross_floor_wait_ticks > 0:
            # Realistic pursuit hesitation so Boss NEVER teleports instantaneously down stairs!
            self._tactic_override = "敌方脱战 · 搜寻去向"
            self._set_probs([("搜寻去向", 0.62), ("警戒守层", 0.28), ("凝血休整", 0.10)])
            if self._last_known_pos is not None and self._last_known_floor == self_f.floor:
                lx, ly = self._last_known_pos
                if math.hypot(lx - self_f.x, ly - self_f.y) > 58.0 and move_mask[int(MoveDir.FORWARD)]:
                    return ActionCommand(MoveDir.FORWARD, CombatAction.NONE, world_move=steer_toward_point(self_f, lx, ly))
            return ActionCommand(MoveDir.IDLE, CombatAction.NONE)
        self._tactic_override = "追击换层 · 穿梭楼阁"
        self._set_probs([("追击换层", 0.82), ("穿梭楼阁", 0.12), ("静观走位", 0.06)])
        cmd = make_portal_move_cmd(self_f, opp_f, move_mask)
        return cmd if cmd is not None else ActionCommand(MoveDir.IDLE, CombatAction.NONE)

    def _decide_search_stealth(
        self,
        self_f: FighterSnapshot,
        arena: ArenaSnapshot,
        move_mask: np.ndarray,
        combat_mask: np.ndarray,
    ) -> ActionCommand:
        """Opponent is hidden in stealth bamboo: NEVER cheat-read their live (x, y)!"""
        hp_ratio = self_f.hp / max(1.0, self_f.max_hp)
        if (
            self_f.state == FighterState.HEALING
            or (hp_ratio < 0.55 and self_f.heal_charges > 0 and combat_mask[CombatAction.HEAL_C])
        ):
            self._tactic_override = "失去视野 · 借隙回春"
            self._set_probs([("凝血回春", 0.72), ("失去视野", 0.18), ("警戒巡逻", 0.10)])
            return ActionCommand(MoveDir.IDLE, CombatAction.HEAL_C)

        if self_f.state == FighterState.CHARGING and combat_mask[CombatAction.RELEASE_BLUE]:
            return ActionCommand(MoveDir.IDLE, CombatAction.RELEASE_BLUE)

        self._tactic_override = "失去视野 · 搜寻草丛"
        self._set_probs([("失去视野", 0.55), ("搜寻草丛", 0.30), ("警戒游走", 0.15)])
        layout = get_floor_layout(self_f.floor)
        fx, fy, fw, fh = (
            (layout.bounds[0], layout.bounds[1], 0.0, 0.0)
            if layout.shape == "circle"
            else (layout.bounds[0] + layout.bounds[2] * 0.5, layout.bounds[1] + layout.bounds[3] * 0.5, layout.bounds[2], layout.bounds[3])
        )
        # Head toward last visible position OR patrol around the center / non-stealth ring
        if self._last_known_pos is not None and self._last_known_floor == self_f.floor:
            tx, ty = self._last_known_pos
            if math.hypot(tx - self_f.x, ty - self_f.y) <= 68.0:
                self._last_known_pos = None
        if self._last_known_pos is None or self._last_known_floor != self_f.floor:
            self._stealth_patrol_timer -= 1
            if self._stealth_patrol_timer <= 0:
                self._stealth_patrol_angle += float(self._rng.uniform(0.9, 2.2))
                self._stealth_patrol_timer = int(self._rng.integers(40, 85))
            patrol_r = min(180.0, max(110.0, (fw or 540.0) * 0.22))
            tx = fx + math.cos(self._stealth_patrol_angle) * patrol_r
            ty = fy + math.sin(self._stealth_patrol_angle) * patrol_r
        else:
            tx, ty = self._last_known_pos

        if move_mask[int(MoveDir.FORWARD)]:
            return ActionCommand(MoveDir.FORWARD, CombatAction.NONE, world_move=steer_toward_point(self_f, tx, ty))
        return ActionCommand(MoveDir.IDLE, CombatAction.NONE)

    def _decide_healing(
        self,
        self_f: FighterSnapshot,
        opp_f: FighterSnapshot,
        dist: float,
        move_mask: np.ndarray,
        combat_mask: np.ndarray,
    ) -> ActionCommand:
        """Keep the pill channel unless an attack is about to land (then dodge-cancel)."""
        threat = opp_f.state in (
            FighterState.WHITE_1,
            FighterState.WHITE_2,
            FighterState.WHITE_3,
            FighterState.BLUE_RELEASE_1,
            FighterState.BLUE_RELEASE_2,
            FighterState.EXECUTION,
        )
        if threat and dist < 150.0 and combat_mask[CombatAction.DODGE]:
            self._tactic_override = "回血被袭 · 闪避脱身"
            self._set_probs([("闪避脱身", 0.70), ("凝血回春", 0.20), ("拉开距离", 0.10)])
            return ActionCommand(MoveDir.BACK, CombatAction.DODGE)
        move = MoveDir.BACK if dist < 200.0 else MoveDir.IDLE
        self._tactic_override = "回血休整 · 拉开距离"
        self._set_probs([("凝血回春", 0.86), ("拉开距离", 0.10), ("静观走位", 0.04)])
        return ActionCommand(move, CombatAction.HEAL_C)

    # ------------------------------------------------------------------
    # Punish helpers (healing / disarmed / aegis-broken)
    # ------------------------------------------------------------------
    def _punish_helpless(
        self,
        opp_f: FighterSnapshot,
        dist: float,
        los_blocked: bool,
        combat_mask: np.ndarray,
        reason: str,
    ) -> Optional[ActionCommand]:
        """Rush down an opponent who is healing, disarmed, or aegis-broken."""
        if dist <= 118.0 and combat_mask[CombatAction.WHITE_ATTACK]:
            self._tactic_override = f"{reason} · 近身斩杀"
            self._set_probs([("白刀斩杀", 0.80), ("追击压制", 0.14), ("蓄力终结", 0.06)])
            return ActionCommand(MoveDir.FORWARD, CombatAction.WHITE_ATTACK)
        if (
            120.0 < dist <= GRAPPLE_MAX_RANGE
            and not los_blocked
            and combat_mask[CombatAction.GRAPPLE_ENEMY]
            and (self.style != "novice" or self._rng.random() < 0.5)
        ):
            self._tactic_override = f"{reason} · 飞索锁敌"
            self._set_probs([("飞索锁敌", 0.78), ("追击压制", 0.14), ("白刀斩杀", 0.08)])
            return ActionCommand(MoveDir.FORWARD, CombatAction.GRAPPLE_ENEMY)
        if dist > 118.0:
            self._tactic_override = f"{reason} · 全速追击"
            self._set_probs([("全速追击", 0.76), ("飞索锁敌", 0.14), ("白刀斩杀", 0.10)])
            return ActionCommand(MoveDir.FORWARD, CombatAction.NONE)
        return None

    # ------------------------------------------------------------------
    # Dojo teaching presets
    # ------------------------------------------------------------------
    def _decide_dojo_neutral(
        self,
        self_f: FighterSnapshot,
        opp_f: FighterSnapshot,
        dist: float,
        combat_mask: np.ndarray,
    ) -> ActionCommand:
        if self.style == "dojo_dummy":
            self._tactic_override = "训练木桩 · 自由试招"
            self._set_probs([("原地待机", 1.0)])
            return ActionCommand(MoveDir.IDLE, CombatAction.NONE)
        strafe = self._pick_strafe()
        if self.style == "dojo_blue":
            if self._dojo_wait > 0:
                self._dojo_wait -= 1
                move = MoveDir.BACK if dist < 125.0 else MoveDir.IDLE
                self._set_probs([("静候示范", 0.70), ("拉开距离", 0.20), ("慢速蓄力", 0.10)])
                return ActionCommand(move, CombatAction.NONE)
            if dist > 215.0:
                self._set_probs([("缓步逼近", 0.78), ("慢速蓄力", 0.14), ("静候示范", 0.08)])
                return ActionCommand(MoveDir.FORWARD, CombatAction.NONE)
            if dist < 105.0:
                self._set_probs([("拉开距离", 0.74), ("慢速蓄力", 0.16), ("静候示范", 0.10)])
                return ActionCommand(MoveDir.BACK, CombatAction.NONE)
            if combat_mask[CombatAction.HOLD_CHARGE]:
                self._plan_new_charge()
                self._set_probs([("慢速蓝霸蓄力", 0.82), ("静候示范", 0.12), ("缓步逼近", 0.06)])
                return ActionCommand(MoveDir.IDLE, CombatAction.HOLD_CHARGE)
            return ActionCommand(MoveDir.IDLE, CombatAction.NONE)

        # dojo_parry: loves parrying every telegraphed charge / blue swing
        if (
            opp_f.state in (FighterState.CHARGING, *BLUE_ATTACK_STATES)
            and dist < 245.0
            and combat_mask[CombatAction.PARRY]
            and self._rng.random() < 0.92
        ):
            self._tactic_override = "教学 · 抢先红光振刀"
            self._set_probs([("红光振刀", 0.88), ("观察蓄力", 0.08), ("静候示范", 0.04)])
            return ActionCommand(MoveDir.IDLE, CombatAction.PARRY)
        self._tactic_override = None
        if dist < 95.0 and combat_mask[CombatAction.WHITE_ATTACK] and self._rng.random() < 0.18:
            self._set_probs([("白刀试探", 0.60), ("拉开距离", 0.28), ("红光振刀", 0.12)])
            return ActionCommand(MoveDir.FORWARD, CombatAction.WHITE_ATTACK)
        if dist > 210.0:
            move = MoveDir.FORWARD
        elif dist < 125.0:
            move = MoveDir.BACK
        else:
            move = strafe
        self._set_probs([("守株待振", 0.60), ("缓步游走", 0.28), ("红光振刀", 0.12)])
        return ActionCommand(move, CombatAction.NONE)

    def _decide_dojo_charging(
        self,
        self_f: FighterSnapshot,
        opp_f: FighterSnapshot,
        dist: float,
        move_mask: np.ndarray,
        combat_mask: np.ndarray,
    ) -> ActionCommand:
        """dojo_blue: stand still, telegraph a clean Blue 1.0 and release at ~38 ticks."""
        ct = self_f.charge_ticks
        if ct <= self._decision_repeat:
            self._plan_new_charge()
        if combat_mask[CombatAction.RELEASE_BLUE] and (
            ct >= self._charge_target_ticks or ct >= CHARGE_TIER1_TICKS + 16
        ):
            self._dojo_wait = 14
            self._set_probs([("一段蓝霸释放", 0.90), ("静候示范", 0.06), ("慢速蓄力", 0.04)])
            return ActionCommand(MoveDir.FORWARD, CombatAction.RELEASE_BLUE)
        move = MoveDir.FORWARD if dist > 175.0 else MoveDir.IDLE
        if not move_mask[int(move)]:
            move = MoveDir.IDLE
        self._set_probs([("慢速蓝霸蓄力", 0.86), ("静候示范", 0.10), ("缓步逼近", 0.04)])
        return ActionCommand(move, CombatAction.HOLD_CHARGE)

    # ------------------------------------------------------------------
    # Combat states
    # ------------------------------------------------------------------
    def _decide_hitstun(
        self,
        self_f: FighterSnapshot,
        opp_f: FighterSnapshot,
        dist: float,
        center_dist: float,
        combat_mask: np.ndarray,
    ) -> ActionCommand:
        hp_ratio = self_f.hp / max(1.0, self_f.max_hp)
        cornered = center_dist > 0.72 * ARENA_RADIUS

        if combat_mask[CombatAction.ULTIMATE_V]:
            ult_prob = 0.25 if self.style == "novice" else (0.85 if hp_ratio < 0.45 else 0.55)
            if self._rng.random() < ult_prob:
                self._set_probs([("怒气觉醒反打", 0.78), ("受击拆火", 0.14), ("等待硬直", 0.08)])
                return ActionCommand(MoveDir.IDLE, CombatAction.ULTIMATE_V)

        if combat_mask[CombatAction.BREAK_F]:
            if self.style == "novice":
                break_prob = 0.08 if hp_ratio < 0.35 else 0.02
            elif cornered or hp_ratio < 0.45:
                break_prob = 0.72
            else:
                break_prob = 0.28 if dist < 130.0 else 0.10
            if self._rng.random() < break_prob:
                self._set_probs([("受击拆火", 0.80), ("重整身位", 0.12), ("反击准备", 0.08)])
                return ActionCommand(MoveDir.IDLE, CombatAction.BREAK_F)

        self._set_probs([("受击硬直", 0.70), ("等待脱困", 0.20), ("拆火蓄势", 0.10)])
        return ActionCommand(MoveDir.IDLE, CombatAction.NONE)

    def _decide_charging(
        self,
        self_f: FighterSnapshot,
        opp_f: FighterSnapshot,
        dist: float,
        move_mask: np.ndarray,
        combat_mask: np.ndarray,
    ) -> ActionCommand:
        if self.style == "dojo_blue":
            return self._decide_dojo_charging(self_f, opp_f, dist, move_mask, combat_mask)
        if self.style == "dojo_parry":
            # Never charges; if somehow charging just release.
            if combat_mask[CombatAction.RELEASE_BLUE]:
                return ActionCommand(MoveDir.IDLE, CombatAction.RELEASE_BLUE)
            return ActionCommand(MoveDir.IDLE, CombatAction.NONE)

        ct = self_f.charge_ticks
        if ct <= self._decision_repeat:
            self._plan_new_charge()

        if combat_mask[CombatAction.ULTIMATE_V] and (self_f.hp / max(1.0, self_f.max_hp) < 0.45):
            self._set_probs([("怒气觉醒", 0.75), ("蓄力释放", 0.15), ("蓄转闪避", 0.10)])
            return ActionCommand(MoveDir.IDLE, CombatAction.ULTIMATE_V)

        # Fair human-like feint-dodge cancel when opponent flashes red parry:
        # roll AT MOST ONCE per parry and only after parry is active or seen >= 6 ticks (+200ms delay)!
        hd = self._habit_deltas()
        if combat_mask[CombatAction.DODGE] and opp_f.state == FighterState.PARRY:
            if (self._parry_seen_ticks >= 6 or opp_f.parry_active) and not self._parry_react_checked:
                self._parry_react_checked = True
                cancel_prob_map = {
                    "feint_master": 0.42,
                    "parry_turtle": 0.28,
                    "balanced": 0.24,
                    "white_rush": 0.14,
                    "blue_gamble": 0.08,
                    "novice": 0.04,
                }
                c_prob = min(0.55, cancel_prob_map.get(self.style, 0.22) + hd["feint_bias"] * 0.35)
                if self._rng.random() < c_prob:
                    self._set_probs([("蓄转闪骗振", 0.82), ("侧闪绕后", 0.12), ("取消蓄力", 0.06)])
                    side = self._pick_strafe()
                    return ActionCommand(side, CombatAction.DODGE)

        # Planned feint-dodge cancel (signature move of feint_master + adapted vs parry-heavy players)
        if (
            (self._charge_feint_planned or (hd["feint_bias"] >= 0.18 and self._rng.random() < hd["feint_bias"] * 0.4))
            and ct >= self._charge_feint_at
            and ct < CHARGE_TIER2_TICKS + 4
            and combat_mask[CombatAction.DODGE]
            and dist < 240.0
        ):
            side = MoveDir.FWD_LEFT if self._rng.random() < 0.5 else MoveDir.FWD_RIGHT
            if self.style == "feint_master" and self._rng.random() < 0.45:
                side = self._pick_strafe()
            self._set_probs([("蓄转闪骗振", 0.76), ("拉扯换位", 0.14), ("等待反打", 0.10)])
            return ActionCommand(side, CombatAction.DODGE)

        # Release Blue 1.0 / 2.0 when charge target met and in range
        release_range = 175.0 if self_f.charge_tier >= 2 else 148.0
        if self.style == "blue_gamble":
            release_range += 25.0

        if ct >= self._charge_target_ticks and combat_mask[CombatAction.RELEASE_BLUE]:
            if dist <= release_range or ct >= CHARGE_TIER2_TICKS + 18:
                lbl = "二段蓝霸释放" if self_f.charge_tier >= 2 else "一段蓝霸释放"
                self._set_probs([(lbl, 0.78), ("压制斩击", 0.14), ("霸体强拼", 0.08)])
                return ActionCommand(MoveDir.FORWARD, CombatAction.RELEASE_BLUE)

        # Continue stalking forward while charging
        move = MoveDir.FORWARD if dist > 95.0 else self._pick_strafe()
        if not move_mask[int(move)]:
            move = MoveDir.IDLE
        self._set_probs([("蓝霸蓄力", 0.64), ("蓄转闪准备", 0.22), ("逼近压迫", 0.14)])
        return ActionCommand(move, CombatAction.HOLD_CHARGE)

    def _respect_blue_armor(
        self,
        self_f: FighterSnapshot,
        opp_f: FighterSnapshot,
        dist: float,
        move_mask: np.ndarray,
        combat_mask: np.ndarray,
    ) -> ActionCommand:
        """Opponent charges with Blue Armor: white is only 35% chip -> never spam white into it."""
        charge_back = {
            "balanced": 0.34,
            "white_rush": 0.40,
            "blue_gamble": 0.55,
            "parry_turtle": 0.12,
            "feint_master": 0.30,
            "novice": 0.06,
        }.get(self.style, 0.25)
        r = float(self._rng.random())
        if combat_mask[CombatAction.HOLD_CHARGE] and r < charge_back and dist >= 70.0:
            self._tactic_override = "蓝霸体对峙 · 蓄力回敬"
            self._set_probs([("蓄力回敬", 0.64), ("拉扯控距", 0.22), ("闪避规避", 0.14)])
            return ActionCommand(MoveDir.FORWARD, CombatAction.HOLD_CHARGE)
        if (
            combat_mask[CombatAction.DODGE]
            and dist < 150.0
            and r < charge_back + 0.28
            and self.style != "novice"
        ):
            self._tactic_override = "蓝霸体对峙 · 闪避规避"
            self._set_probs([("闪避规避", 0.66), ("拉扯控距", 0.22), ("蓄力回敬", 0.12)])
            return ActionCommand(self._pick_strafe(), CombatAction.DODGE)
        move = MoveDir.BACK if dist < 135.0 else self._pick_strafe()
        if center_dist_is_edge(self_f) and move == MoveDir.BACK:
            move = self._pick_strafe()
        self._tactic_override = "蓝霸体对峙 · 避其锋芒"
        self._set_probs([("拉扯控距", 0.60), ("红光振刀", 0.22), ("蓄力回敬", 0.18)])
        return ActionCommand(move, CombatAction.NONE)

    def _decide_white_combo(
        self,
        self_f: FighterSnapshot,
        opp_f: FighterSnapshot,
        dist: float,
        combat_mask: np.ndarray,
    ) -> ActionCommand:
        if self._is_dojo:
            return ActionCommand(MoveDir.IDLE, CombatAction.NONE)

        if combat_mask[CombatAction.ULTIMATE_V] and self_f.hp / max(1.0, self_f.max_hp) < 0.50:
            return ActionCommand(MoveDir.IDLE, CombatAction.ULTIMATE_V)

        # Dodge out if opponent shows blue release / blue 3rd hit during cancel window
        if (
            combat_mask[CombatAction.DODGE]
            and opp_f.state in BLUE_ATTACK_STATES
            and self.style != "novice"
        ):
            if self._rng.random() < 0.60:
                self._set_probs([("闪避取消", 0.74), ("规避蓝霸", 0.18), ("拉扯换位", 0.08)])
                return ActionCommand(self._pick_strafe(), CombatAction.DODGE)

        # Never keep swinging white into a blue-armored charger: chip only, no stagger
        if opp_f.blue_armor and opp_f.state == FighterState.CHARGING and dist < 200.0:
            if combat_mask[CombatAction.HOLD_CHARGE] and self._rng.random() < 0.45:
                self._tactic_override = "蓝霸体对峙 · 连段转蓄"
                self._set_probs([("连段转蓄力", 0.70), ("闪避取消", 0.20), ("蓝霸骗振", 0.10)])
                return ActionCommand(MoveDir.FORWARD, CombatAction.HOLD_CHARGE)
            if combat_mask[CombatAction.DODGE] and self.style != "novice":
                self._tactic_override = "蓝霸体对峙 · 闪避取消"
                self._set_probs([("闪避取消", 0.72), ("拉扯换位", 0.18), ("连段转蓄力", 0.10)])
                return ActionCommand(MoveDir.BACK, CombatAction.DODGE)
            return ActionCommand(MoveDir.IDLE, CombatAction.NONE)

        # Style-specific combo continuation vs charge mixup
        if self.style == "white_rush":
            cont_prob = 0.88 if dist < 130.0 else 0.35
            charge_prob = 0.06
        elif self.style == "blue_gamble":
            cont_prob = 0.32
            charge_prob = 0.56
        elif self.style == "feint_master":
            cont_prob = 0.45
            charge_prob = 0.38
        elif self.style == "parry_turtle":
            cont_prob = 0.40
            charge_prob = 0.18
        elif self.style == "novice":
            cont_prob = 0.58 if dist < 120.0 else 0.18
            charge_prob = 0.10
        else:  # balanced
            cont_prob = 0.62 if dist < 125.0 else 0.25
            charge_prob = 0.24

        r = float(self._rng.random())
        if combat_mask[CombatAction.WHITE_ATTACK] and r < cont_prob:
            self._set_probs([("白刀连段", 0.76), ("追击压制", 0.16), ("变招蓄力", 0.08)])
            return ActionCommand(MoveDir.FORWARD, CombatAction.WHITE_ATTACK)
        if combat_mask[CombatAction.HOLD_CHARGE] and r < cont_prob + charge_prob:
            self._set_probs([("连段转蓄力", 0.68), ("蓝霸骗振", 0.20), ("霸体抢先", 0.12)])
            return ActionCommand(MoveDir.FORWARD, CombatAction.HOLD_CHARGE)
        if combat_mask[CombatAction.DODGE] and dist < 145.0:
            self._set_probs([("闪避取消", 0.62), ("拉开身位", 0.24), ("白刀压制", 0.14)])
            return ActionCommand(MoveDir.BACK, CombatAction.DODGE)

        return ActionCommand(MoveDir.IDLE, CombatAction.NONE)

    def _decide_neutral(
        self,
        self_f: FighterSnapshot,
        opp_f: FighterSnapshot,
        arena: ArenaSnapshot,
        dist: float,
        center_dist: float,
        move_mask: np.ndarray,
        combat_mask: np.ndarray,
    ) -> ActionCommand:
        hp_ratio = self_f.hp / max(1.0, self_f.max_hp)
        stamina_ratio = self_f.stamina / max(1.0, self_f.max_stamina)
        los_blocked = line_intersects_any_pillar(
            self_f.x, self_f.y, opp_f.x, opp_f.y, arena.pillars, floor_id=self_f.floor
        )

        # Dojo teaching dummies follow dedicated, transparent scripts
        if self._is_dojo:
            return self._decide_dojo_neutral(self_f, opp_f, dist, combat_mask)

        # 0. Low HP and safely away -> pop a healing pill (C)
        if wants_safe_heal(self_f, opp_f, combat_mask, dist, los_blocked) and (
            opp_f.state not in BLUE_ATTACK_STATES
        ):
            self._tactic_override = "残血回春 · 伺机凝血"
            self._set_probs([("凝血回春", 0.88), ("拉开距离", 0.08), ("静观走位", 0.04)])
            return ActionCommand(MoveDir.BACK, CombatAction.HEAL_C)

        # 1. Execution punish on disarmed target
        if (
            self_f.can_execute_ticks > 0
            and opp_f.state == FighterState.DISARMED
            and dist <= EXECUTION_TRIGGER_RANGE
            and combat_mask[CombatAction.WHITE_ATTACK]
        ):
            exec_prob = 0.55 if self.style == "novice" else 1.0
            if self._rng.random() < exec_prob:
                self._tactic_override = "振刀处决 · 一击必杀"
                self._set_probs([("处决斩击", 0.96), ("近身收割", 0.04)])
                return ActionCommand(MoveDir.FORWARD, CombatAction.WHITE_ATTACK)

        # 1b. Punish helpless targets: disarmed / aegis-broken / healing pill channel
        if self.style != "novice" or self._rng.random() < 0.6:
            if opp_f.state == FighterState.AEGIS_BROKEN:
                cmd = self._punish_helpless(opp_f, dist, los_blocked, combat_mask, "罡气破碎")
                if cmd is not None:
                    return cmd
            elif opp_f.state == FighterState.DISARMED:
                cmd = self._punish_helpless(opp_f, dist, los_blocked, combat_mask, "缴械斩首")
                if cmd is not None:
                    return cmd
            elif opp_f.state == FighterState.HEALING:
                cmd = self._punish_helpless(opp_f, dist, los_blocked, combat_mask, "抓回血破绽")
                if cmd is not None:
                    return cmd

        # 2. Ultimate awakening (V)
        if combat_mask[CombatAction.ULTIMATE_V] and self.style != "novice":
            if hp_ratio < 0.62 or dist < 155.0:
                self._set_probs([("怒气觉醒", 0.86), ("震飞反打", 0.10), ("压制斩击", 0.04)])
                return ActionCommand(MoveDir.FORWARD, CombatAction.ULTIMATE_V)

        hd = self._habit_deltas()
        # 3. Defensive reactions to opponent Blue attacks (WHITE_3 is Blue too!) / Charging
        if opp_f.state in BLUE_ATTACK_STATES and dist < 210.0:
            parry_probs = {
                "parry_turtle": 0.82,
                "balanced": 0.50,
                "feint_master": 0.42,
                "blue_gamble": 0.24,
                "white_rush": 0.16,
                "novice": 0.06,
            }
            p_blue_react = min(0.92, parry_probs.get(self.style, 0.45) + hd["parry_vs_blue_bias"])
            if combat_mask[CombatAction.PARRY] and self._rng.random() < p_blue_react:
                self._set_probs([("红振反制", 0.78), ("闪避规避", 0.14), ("硬扛吃招", 0.08)])
                return ActionCommand(MoveDir.IDLE, CombatAction.PARRY)
            if combat_mask[CombatAction.DODGE] and self._rng.random() < (0.18 if self.style == "novice" else 0.48):
                self._set_probs([("闪避蓝霸", 0.70), ("拉开距离", 0.20), ("准备反打", 0.10)])
                return ActionCommand(self._pick_strafe(), CombatAction.DODGE)

        armored_charger = opp_f.blue_armor and opp_f.state == FighterState.CHARGING
        if opp_f.state == FighterState.CHARGING and dist < 195.0:
            # Parry turtle & balanced can be baited by feint-dodge cancels!
            # Cross-stage habit adaptation: if player feint-baits often, reduce premature parry!
            novice_parry_p = 0.28 if opp_f.charge_ticks >= 28 else 0.02
            bait_parry_probs = {
                "parry_turtle": 0.46 if opp_f.charge_ticks >= 16 else 0.18,
                "balanced": 0.20 if opp_f.charge_ticks >= 20 else 0.06,
                "feint_master": 0.16 if opp_f.charge_ticks >= 20 else 0.04,
                "blue_gamble": 0.05,
                "white_rush": 0.04,
                "novice": novice_parry_p,
            }
            adj_p = max(0.02, min(0.68, bait_parry_probs.get(self.style, 0.12) + hd["parry_vs_blue_bias"] - hd["parry_caution"]))
            if combat_mask[CombatAction.PARRY] and self._rng.random() < adj_p:
                self._set_probs([("预判红振", 0.62), ("观察蓄力", 0.26), ("后撤拉扯", 0.12)])
                return ActionCommand(MoveDir.IDLE, CombatAction.PARRY)

        # Cross-stage adaptation: player spams white -> proactively charge Blue Armor at mid-range!
        if (
            hd["blue_armor_bias"] >= 0.10
            and opp_f.state in (FighterState.WHITE_1, FighterState.WHITE_2)
            and 75.0 <= dist <= 165.0
            and combat_mask[CombatAction.HOLD_CHARGE]
            and self._rng.random() < hd["blue_armor_bias"] * 1.4
        ):
            self._tactic_override = "习得反制 · 蓝霸迎击白刀"
            self._set_probs([("蓝霸迎击", 0.78), ("蓄力威慑", 0.14), ("拉扯控距", 0.08)])
            return ActionCommand(MoveDir.FORWARD, CombatAction.HOLD_CHARGE)

        # Cross-stage adaptation: player heals often -> pressure closer with grapple!
        if (
            hd["rush_heal_bias"] >= 0.12
            and 170.0 <= dist <= GRAPPLE_MAX_RANGE
            and not los_blocked
            and combat_mask[CombatAction.GRAPPLE_ENEMY]
            and self._rng.random() < hd["rush_heal_bias"] * 0.65
        ):
            self._tactic_override = "习得反制 · 飞索压制打药"
            self._set_probs([("飞索紧逼", 0.80), ("前压贴身", 0.20)])
            return ActionCommand(MoveDir.FORWARD, CombatAction.GRAPPLE_ENEMY)

        # 3b. Opponent has Blue Armor up: do not throw white into it
        if armored_charger and dist < 205.0:
            return self._respect_blue_armor(self_f, opp_f, dist, move_mask, combat_mask)

        # 4. Punish opponent whiffed parry or blue-attack recovery
        recovering_blue = (
            opp_f.state in BLUE_ATTACK_STATES
            and opp_f.state_tick >= max(1, opp_f.state_duration - 10)
        )
        if (opp_f.parry_recovery or recovering_blue) and dist < 145.0:
            if self.style != "novice" and combat_mask[CombatAction.WHITE_ATTACK]:
                self._set_probs([("抓后摇白刀", 0.74), ("蓄力压制", 0.18), ("贴身逼迫", 0.08)])
                return ActionCommand(MoveDir.FORWARD, CombatAction.WHITE_ATTACK)

        # 5. Style-specific neutral gameplans
        strafe = self._pick_strafe()

        if self.style == "white_rush":
            if dist > 210.0 and not los_blocked and combat_mask[CombatAction.GRAPPLE_ENEMY] and self._rng.random() < 0.35:
                self._set_probs([("飞索锁敌", 0.72), ("近身逼迫", 0.20), ("白刀压制", 0.08)])
                return ActionCommand(MoveDir.FORWARD, CombatAction.GRAPPLE_ENEMY)
            if dist <= 118.0 and combat_mask[CombatAction.WHITE_ATTACK]:
                if self._rng.random() < 0.78:
                    self._set_probs([("白刀压制", 0.74), ("近身贴脸", 0.18), ("变招蓄力", 0.08)])
                    return ActionCommand(MoveDir.FORWARD, CombatAction.WHITE_ATTACK)
                if combat_mask[CombatAction.HOLD_CHARGE]:
                    self._set_probs([("偶尔蓄力", 0.50), ("白刀压制", 0.38), ("贴身逼迫", 0.12)])
                    return ActionCommand(MoveDir.FORWARD, CombatAction.HOLD_CHARGE)
            move = MoveDir.FORWARD if dist > 78.0 else strafe
            self._set_probs([("激进逼近", 0.68), ("白刀压制", 0.22), ("飞索突进", 0.10)])
            return ActionCommand(move, CombatAction.NONE)

        if self.style == "blue_gamble":
            if 85.0 <= dist <= 235.0 and combat_mask[CombatAction.HOLD_CHARGE]:
                if self._rng.random() < 0.66:
                    self._set_probs([("蓝霸赌招", 0.74), ("二段蓄力", 0.18), ("霸体硬拼", 0.08)])
                    return ActionCommand(MoveDir.FORWARD, CombatAction.HOLD_CHARGE)
            if dist > 250.0 and not los_blocked and combat_mask[CombatAction.GRAPPLE_ENEMY] and self._rng.random() < 0.18:
                self._set_probs([("飞索拉近", 0.58), ("蓄力威慑", 0.30), ("游走逼近", 0.12)])
                return ActionCommand(MoveDir.FORWARD, CombatAction.GRAPPLE_ENEMY)
            if dist <= 92.0 and combat_mask[CombatAction.WHITE_ATTACK] and self._rng.random() < 0.35:
                self._set_probs([("白刀起手", 0.50), ("蓄力赌招", 0.36), ("拉开蓄力", 0.14)])
                return ActionCommand(MoveDir.FORWARD, CombatAction.WHITE_ATTACK)
            move = MoveDir.FORWARD if dist > 165.0 else MoveDir.BACK if dist < 85.0 else strafe
            self._set_probs([("寻找蓄力位", 0.60), ("蓝霸赌招", 0.30), ("游走试探", 0.10)])
            return ActionCommand(move, CombatAction.NONE)

        if self.style == "parry_turtle":
            # Disengage to pillar when pressured / low HP
            if (
                combat_mask[CombatAction.GRAPPLE_PILLAR]
                and (hp_ratio < 0.52 or dist < 95.0)
                and self._rng.random() < 0.14
            ):
                self._set_probs([("飞索借柱拉扯", 0.72), ("后撤防守", 0.18), ("等待振刀", 0.10)])
                return ActionCommand(MoveDir.BACK, CombatAction.GRAPPLE_PILLAR)
            # Defensive parry fishing against aggressive close opponents
            if (
                opp_f.state in (FighterState.WHITE_1, FighterState.WHITE_2)
                and dist < 115.0
                and combat_mask[CombatAction.DODGE]
                and self._rng.random() < 0.34
            ):
                self._set_probs([("闪避脱身", 0.66), ("拉开间距", 0.24), ("守株待振", 0.10)])
                return ActionCommand(MoveDir.BACK, CombatAction.DODGE)
            if dist < 105.0 and combat_mask[CombatAction.PARRY] and self._rng.random() < 0.08:
                self._set_probs([("守株待振", 0.65), ("稳健游走", 0.25), ("防反白刀", 0.10)])
                return ActionCommand(MoveDir.IDLE, CombatAction.PARRY)
            if dist < 102.0 and combat_mask[CombatAction.WHITE_ATTACK] and self._rng.random() < 0.22:
                self._set_probs([("防反白刀", 0.58), ("稳健后撤", 0.30), ("红振准备", 0.12)])
                return ActionCommand(MoveDir.BACK, CombatAction.WHITE_ATTACK)
            move = MoveDir.BACK if dist < 130.0 else (MoveDir.FORWARD if dist > 230.0 else strafe)
            if center_dist > 0.78 * ARENA_RADIUS and move == MoveDir.BACK:
                move = strafe
            self._set_probs([("龟缩游走", 0.60), ("守株待振", 0.28), ("借柱拉扯", 0.12)])
            return ActionCommand(move, CombatAction.NONE)

        if self.style == "feint_master":
            # Pillar grapple kiting when low stamina / recovering
            if (
                combat_mask[CombatAction.GRAPPLE_PILLAR]
                and (stamina_ratio < 0.38 or hp_ratio < 0.55)
                and self._rng.random() < 0.22
            ):
                self._set_probs([("飞索借柱拉扯", 0.76), ("回体蓄势", 0.16), ("蓄转闪骗振", 0.08)])
                return ActionCommand(MoveDir.BACK, CombatAction.GRAPPLE_PILLAR)
            # Signature charge -> dodge cancel bait from mid-range
            if 105.0 <= dist <= 235.0 and combat_mask[CombatAction.HOLD_CHARGE] and stamina_ratio > 0.32:
                if self._rng.random() < 0.56:
                    self._set_probs([("蓄转闪骗振", 0.72), ("拉扯控距", 0.18), ("蓝霸威慑", 0.10)])
                    return ActionCommand(MoveDir.FORWARD, CombatAction.HOLD_CHARGE)
            if dist <= 112.0 and combat_mask[CombatAction.WHITE_ATTACK] and self._rng.random() < 0.36:
                self._set_probs([("骗振后白刀", 0.62), ("蓄转闪骗振", 0.26), ("侧闪拉扯", 0.12)])
                return ActionCommand(MoveDir.FORWARD, CombatAction.WHITE_ATTACK)
            if dist <= 155.0 and combat_mask[CombatAction.DODGE] and self._rng.random() < 0.18:
                self._set_probs([("灵动侧闪", 0.58), ("借柱拉扯", 0.24), ("蓄力骗振", 0.18)])
                return ActionCommand(strafe, CombatAction.DODGE)
            move = strafe if 125.0 <= dist <= 215.0 else (MoveDir.FORWARD if dist > 215.0 else MoveDir.BACK)
            self._set_probs([("游走骗振", 0.56), ("蓄转闪准备", 0.28), ("控距拉扯", 0.16)])
            return ActionCommand(move, CombatAction.NONE)

        if self.style == "novice":
            # Frequent aimless dodges burning stamina
            if stamina_ratio > 0.30 and combat_mask[CombatAction.DODGE] and self._rng.random() < 0.14:
                self._set_probs([("慌乱闪避", 0.58), ("胡乱挥刀", 0.28), ("原地发呆", 0.14)])
                return ActionCommand(MoveDir.BACK, CombatAction.DODGE)
            # Slow hesitation
            if self._rng.random() < 0.28:
                move = MoveDir.FORWARD if dist > 130.0 else MoveDir.IDLE
                self._set_probs([("反应迟缓", 0.55), ("慢速接近", 0.30), ("胡乱挥刀", 0.15)])
                return ActionCommand(move, CombatAction.NONE)
            if dist <= 112.0 and combat_mask[CombatAction.WHITE_ATTACK] and self._rng.random() < 0.55:
                self._set_probs([("莽撞白刀", 0.64), ("慌乱闪避", 0.22), ("瞎蓄力", 0.14)])
                return ActionCommand(MoveDir.FORWARD, CombatAction.WHITE_ATTACK)
            if 95.0 <= dist <= 190.0 and combat_mask[CombatAction.HOLD_CHARGE] and self._rng.random() < 0.16:
                self._set_probs([("慢速蓄力", 0.54), ("莽撞白刀", 0.30), ("慌乱闪避", 0.16)])
                return ActionCommand(MoveDir.FORWARD, CombatAction.HOLD_CHARGE)
            move = MoveDir.FORWARD if dist > 98.0 else MoveDir.IDLE
            self._set_probs([("慢速接近", 0.58), ("反应迟缓", 0.28), ("莽撞白刀", 0.14)])
            return ActionCommand(move, CombatAction.NONE)

        # Balanced competition baseline
        if dist > 235.0 and not los_blocked and combat_mask[CombatAction.GRAPPLE_ENEMY] and self._rng.random() < 0.16:
            self._set_probs([("飞索突进", 0.60), ("游走逼近", 0.28), ("蓄力威慑", 0.12)])
            return ActionCommand(MoveDir.FORWARD, CombatAction.GRAPPLE_ENEMY)
        if hp_ratio < 0.38 and combat_mask[CombatAction.GRAPPLE_PILLAR] and self._rng.random() < 0.10:
            self._set_probs([("借柱拉扯", 0.62), ("稳健游走", 0.26), ("红振防反", 0.12)])
            return ActionCommand(MoveDir.BACK, CombatAction.GRAPPLE_PILLAR)
        if dist <= 115.0 and combat_mask[CombatAction.WHITE_ATTACK] and self._rng.random() < 0.52:
            self._set_probs([("白刀试探", 0.56), ("蓄力变招", 0.28), ("侧闪拉扯", 0.16)])
            return ActionCommand(MoveDir.FORWARD, CombatAction.WHITE_ATTACK)
        if 95.0 <= dist <= 220.0 and combat_mask[CombatAction.HOLD_CHARGE] and self._rng.random() < 0.34:
            self._set_probs([("蓝霸博弈", 0.58), ("蓄转闪骗振", 0.24), ("白刀压制", 0.18)])
            return ActionCommand(MoveDir.FORWARD, CombatAction.HOLD_CHARGE)
        if dist < 120.0 and combat_mask[CombatAction.DODGE] and self._rng.random() < 0.12:
            self._set_probs([("闪避拉扯", 0.56), ("游走试探", 0.30), ("红振准备", 0.14)])
            return ActionCommand(strafe, CombatAction.DODGE)

        move = MoveDir.FORWARD if dist > 155.0 else (strafe if dist > 95.0 else MoveDir.BACK)
        self._set_probs([("游走试探", 0.54), ("白刀压制", 0.26), ("蓝霸博弈", 0.20)])
        return ActionCommand(move, CombatAction.NONE)

    def act(
        self,
        self_f: FighterSnapshot,
        opp_f: FighterSnapshot,
        arena: ArenaSnapshot,
    ) -> ActionCommand:
        move_mask, combat_mask = compute_action_masks(self_f, opp_f)

        # Disabled AI training dummy stays completely still on its floor!
        if self.style == "dojo_dummy":
            self._tactic_override = "训练木桩 · 自由试招"
            self._set_probs([("原地待机", 1.0)])
            return ActionCommand(MoveDir.IDLE, CombatAction.NONE)

        # Real multi-floor isolation: Boss does NOT wallhack which floor you fled to!
        if self_f.floor != opp_f.floor:
            if self._prev_opp_floor == self_f.floor or self._prev_opp_floor is None:
                # Only chase through the portal if Boss ACTUALLY saw the player escape near a doorway!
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
            if not self._saw_opp_enter_portal:
                # Stay on own floor patrolling / healing — zero cross-floor wallhack!
                self._tactic_override = "失去目标 · 守层警戒"
                self._set_probs([("守层警戒", 0.65), ("凝血休整", 0.20), ("巡逻搜寻", 0.15)])
                raw_cmd = self._decide_search_stealth(self_f, arena, move_mask, combat_mask)
                self._tactic_override = "失去目标 · 守层警戒"
                cmd = self._sanitize_cmd(raw_cmd, move_mask, combat_mask)
                self._cached_cmd = cmd
                self._repeat_left = 0
                return cmd
            self._tactic_override = None
            raw_cmd = self._decide_multifloor(self_f, opp_f, move_mask, combat_mask)
            cmd = self._sanitize_cmd(raw_cmd, move_mask, combat_mask)
            self._cached_cmd = cmd
            self._repeat_left = 0
            return cmd
        self._prev_opp_floor = opp_f.floor
        self._cross_floor_wait_ticks = 0
        self._saw_opp_enter_portal = False

        # If disarmed & unarmed, walk back to pick up dropped weapon with [E]!
        if self_f.is_unarmed and self_f.state in (FighterState.IDLE, FighterState.MOVE):
            own_drops = [d for d in arena.ground_drops if d.floor == self_f.floor and d.kind == "weapon"]
            if own_drops:
                tgt_d = min(own_drops, key=lambda d: math.hypot(d.x - self_f.x, d.y - self_f.y))
                dd = math.hypot(tgt_d.x - self_f.x, tgt_d.y - self_f.y)
                self._tactic_override = "失刃赤手 · 拾回兵器"
                self._set_probs([("拾回兵器", 0.92), ("拉扯闪避", 0.08)])
                cmd_pick = ActionCommand(
                    MoveDir.FORWARD if dd > 40.0 else MoveDir.IDLE,
                    CombatAction.NONE,
                    world_move=steer_toward_point(self_f, tgt_d.x, tgt_d.y) if dd > 40.0 else None,
                    interact=(dd <= 68.0),
                )
                self._cached_cmd = cmd_pick
                self._repeat_left = 0
                return cmd_pick

        # True vision check: stealth bamboo OR beyond vision range OR occluded behind wall/pillar (>190px)!
        dist_now = math.hypot(opp_f.x - self_f.x, opp_f.y - self_f.y)
        wall_blind = (dist_now > 190.0) and floor_los_blocked(self_f.x, self_f.y, opp_f.x, opp_f.y, self_f.floor)
        out_of_vision = (dist_now > self.vision_range) or wall_blind
        if (opp_f.in_stealth or out_of_vision) and not self._is_dojo:
            self._last_opp_stealth = bool(opp_f.in_stealth)
            raw_cmd = self._decide_search_stealth(self_f, arena, move_mask, combat_mask)
            if out_of_vision and not opp_f.in_stealth:
                self._tactic_override = "超出视野 · 警戒巡逻"
            cmd = self._sanitize_cmd(raw_cmd, move_mask, combat_mask)
            self._cached_cmd = cmd
            self._repeat_left = 0
            return cmd
        self._last_opp_stealth = False
        self._last_known_pos = (opp_f.x, opp_f.y)
        self._last_known_floor = opp_f.floor
        if opp_f.state == FighterState.PARRY:
            self._parry_seen_ticks += 1
        else:
            self._parry_seen_ticks = 0
            self._parry_react_checked = False

        # Keep ACTION_REPEAT cadence for smooth non-jittery decisions,
        # while still falling back gracefully if cached action becomes illegal.
        if self._repeat_left > 0:
            self._repeat_left -= 1
            if (
                move_mask[int(self._cached_cmd.move_dir)]
                and combat_mask[int(self._cached_cmd.combat)]
                and self._cached_cmd.world_move is None
            ):
                return self._cached_cmd

        self._tactic_override = None
        dist = math.hypot(opp_f.x - self_f.x, opp_f.y - self_f.y)
        center_dist = math.hypot(self_f.x - ARENA_CENTER[0], self_f.y - ARENA_CENTER[1])
        st = self_f.state

        if st == FighterState.HITSTUN:
            if self._is_dojo:
                raw_cmd = ActionCommand(MoveDir.IDLE, CombatAction.NONE)
            else:
                raw_cmd = self._decide_hitstun(self_f, opp_f, dist, center_dist, combat_mask)
        elif st == FighterState.CHARGING:
            raw_cmd = self._decide_charging(self_f, opp_f, dist, move_mask, combat_mask)
        elif st == FighterState.HEALING:
            raw_cmd = self._decide_healing(self_f, opp_f, dist, move_mask, combat_mask)
        elif st in (FighterState.WHITE_1, FighterState.WHITE_2):
            raw_cmd = self._decide_white_combo(self_f, opp_f, dist, combat_mask)
        elif st in (FighterState.IDLE, FighterState.MOVE):
            raw_cmd = self._decide_neutral(
                self_f, opp_f, arena, dist, center_dist, move_mask, combat_mask
            )
        else:
            raw_cmd = ActionCommand(MoveDir.IDLE, CombatAction.NONE)

        cmd = self._sanitize_cmd(raw_cmd, move_mask, combat_mask)
        self._cached_cmd = cmd
        self._repeat_left = self._decision_repeat - 1
        return cmd


def center_dist_is_edge(self_f: FighterSnapshot) -> bool:
    """True when the fighter is hugging the arena edge (avoid retreating into the wall)."""
    return math.hypot(self_f.x - ARENA_CENTER[0], self_f.y - ARENA_CENTER[1]) > 0.78 * ARENA_RADIUS
