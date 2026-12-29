"""Frozen v2.0 immutable data contracts across engine, multi-floor map, Showdown, AI, UI & coach."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from typing import List, Optional, Tuple


class MoveDir(IntEnum):
    """9-way movement direction in agent-relative coordinates."""

    IDLE = 0
    FORWARD = 1
    BACK = 2
    LEFT = 3
    RIGHT = 4
    FWD_LEFT = 5
    FWD_RIGHT = 6
    BACK_LEFT = 7
    BACK_RIGHT = 8


class CombatAction(IntEnum):
    """11-way discrete combat intent shared identically by human mapper and all AIs."""

    NONE = 0
    WHITE_ATTACK = 1
    HOLD_CHARGE = 2
    RELEASE_BLUE = 3
    PARRY = 4
    DODGE = 5
    GRAPPLE_ENEMY = 6
    GRAPPLE_PILLAR = 7
    BREAK_F = 8
    ULTIMATE_V = 9
    HEAL_C = 10


class FighterState(IntEnum):
    """Explicit state machine enum for a katana fighter."""

    IDLE = 0
    MOVE = 1
    WHITE_1 = 2
    WHITE_2 = 3
    WHITE_3 = 4
    CHARGING = 5
    BLUE_RELEASE_1 = 6
    BLUE_RELEASE_2 = 7
    PARRY = 8
    DODGE = 9
    GRAPPLE_CAST = 10
    GRAPPLE_PULL_ENEMY = 11
    GRAPPLE_PULL_PILLAR = 12
    BREAK_F = 13
    ULTIMATE_V = 14
    EXECUTION = 15
    HITSTUN = 16
    DISARMED = 17
    KO = 18
    HEALING = 19
    AEGIS_BROKEN = 20
    CHUANG_BU = 21


class AIMode(IntEnum):
    """Selectable AI opponent tiers (hotkeys 1 / 2 / 3)."""

    RULE_FSM = 1
    CHEAT_0MS = 2
    FAIR_200MS_PPO = 3


class GameMode(IntEnum):
    """Top-level playable game modes selectable from the Main Menu."""

    DUEL_1V1 = 0        # 论剑台 · 1v1 公平博弈 (BO3, 3 AI对照)
    SHOWDOWN_PVE = 1    # 征神之路 · 落日武阁四层闯关 (罡气破防 + 魂玉3选1)
    DOJO_TUTORIAL = 2   # 武道试招 · 4步互动教学


class ScreenState(IntEnum):
    """Full game UI state machine (real-game menus & transitions)."""

    MAIN_MENU = 0
    DUEL_SETUP = 1
    CODEX = 2
    SETTINGS = 3
    IN_GAME = 4
    PAUSE = 5
    SOULJADE_PICK = 6
    SHOWDOWN_HUB = 7
    SHOWDOWN_PREP = 8
    BACKPACK = 9
    LOOT_BOX = 10
    PORTAL_CONFIRM = 11


class PlayerStyle(IntEnum):
    """4 canonical Naraka katana playstyles classified online by GRU."""

    WHITE_RUSH = 0
    BLUE_GAMBLE = 1
    PARRY_TURTLE = 2
    FEINT_MASTER = 3


class EventType(IntEnum):
    """Structured combat events driving SFX, VFX, RL rewards, GRU, Showdown, and LLM reports."""

    WHITE_SWING = 0
    WHITE_HIT = 1
    CLASH = 2
    CHARGE_START = 3
    CHARGE_TIER1 = 4
    CHARGE_TIER2 = 5
    BLUE_RELEASE = 6
    BLUE_HIT = 7
    BLUE_ARMOR_ABSORB = 8
    PARRY_START = 9
    PARRY_SUCCESS = 10
    PARRY_WHIFF = 11
    EXECUTION_HIT = 12
    DODGE_START = 13
    CHARGE_DODGE_CANCEL = 14
    FEINT_BAIT_SUCCESS = 15
    GRAPPLE_LAUNCH = 16
    GRAPPLE_HIT_ENEMY = 17
    GRAPPLE_HIT_PILLAR = 18
    GRAPPLE_MISS = 19
    BREAK_F_TRIGGER = 20
    ULTIMATE_V_TRIGGER = 21
    ROUND_END = 22
    MATCH_END = 23
    HEAL_START = 24
    HEAL_COMPLETE = 25
    HEAL_INTERRUPTED = 26
    FLOOR_CHANGE = 27
    SOUL_BLOOM_PICKUP = 28
    AEGIS_BROKEN = 29
    SHRINE_PICKUP = 30
    CHUANG_BU = 31
    HERO_TETHER_LOCK = 32
    HERO_TETHER_DETONATE = 33
    HERO_TETHER_BREAK = 34
    FIREBALL_HIT = 35
    ICE_SHATTER = 36
    FROST_DASH = 37
    GROUND_GRAPPLE = 38
    WEAPON_DROP = 39
    ITEM_PICKUP = 40
    WEAPON_SWAP = 41


@dataclass(frozen=True)
class ActionCommand:
    """Unified per-tick control command accepted by the headless combat engine."""

    move_dir: MoveDir = MoveDir.IDLE
    combat: CombatAction = CombatAction.NONE
    world_move: Optional[Tuple[float, float]] = None
    aim_angle: Optional[float] = None
    grapple_target: Optional[Tuple[float, float]] = None  # Exact clicked world point for 2-step Q grapple
    interact: bool = False                                # Official Naraka [E] interact key (portal / pickup)
    attack_variant: str = "h"                             # "h" = LMB Horizontal (平击) | "v" = RMB Vertical (纵击)


@dataclass(frozen=True)
class GrappleSnapshot:
    """Active grapple rope state for rendering and spatial reasoning."""

    active: bool = False
    kind: str = "none"  # "flying", "enemy", "pillar", "retract"
    start_x: float = 0.0
    start_y: float = 0.0
    tip_x: float = 0.0
    tip_y: float = 0.0
    pillar_idx: int = -1


@dataclass(frozen=True)
class ProjectileSnapshot:
    """Immutable snapshot of a hero skill projectile (fireball / kunlun wave)."""

    proj_id: int
    owner_id: int
    kind: str           # "fireball" | "kunlun_wave"
    floor: int
    x: float
    y: float
    vx: float
    vy: float
    radius: float
    life_ticks: int
    max_life: int
    facing: float


@dataclass(frozen=True)
class WeaponItemSnapshot:
    """One carried weapon slot with authentic 6-tier rarity."""

    weapon_id: str
    rarity: str = "white"


@dataclass(frozen=True)
class GroundDropSnapshot:
    """Interactive world pickup on the floor (dropped weapon / healing pill / grapple spool / medkit)."""

    drop_id: int
    kind: str           # "weapon" | "heal" | "grapple" | "medkit"
    floor: int
    x: float
    y: float
    weapon_id: str = ""
    rarity: str = "white"
    amount: int = 1
    owner_id: int = -1  # >=0 if disarmed from that fighter
    label: str = ""


@dataclass(frozen=True)
class SoulBloomSnapshot:
    """Periodic healing Soul Bloom pickup on a floor."""

    floor: int
    x: float
    y: float
    active: bool
    respawn_ticks: int = 0


@dataclass(frozen=True)
class BladeShrineSnapshot:
    """Contested Blade Shrine (剑意碑) granting temporary damage & stamina regen buff."""

    floor: int
    x: float
    y: float
    active: bool
    respawn_ticks: int = 0


@dataclass(frozen=True)
class SouljadeSpec:
    """Showdown mode (征神之路) upgradeable Souljade definition."""

    jade_id: str
    name: str
    rarity: str          # "金" / "靛" / "青" / "赤"
    summary: str
    detail: str


@dataclass(frozen=True)
class FighterSnapshot:
    """Immutable point-in-time snapshot of one fighter."""

    fighter_id: int
    x: float
    y: float
    vx: float
    vy: float
    facing: float
    hp: float
    max_hp: float
    stamina: float
    max_stamina: float
    rage: float
    max_rage: float
    state: FighterState
    state_tick: int
    state_duration: int
    charge_ticks: int
    charge_tier: int
    combo_step: int
    grapple_cd: int
    break_cd: int
    awakened_ticks: int
    hitstun_ticks: int
    disarm_ticks: int
    can_execute_ticks: int
    iframe_ticks: int
    parry_active: bool
    parry_recovery: bool
    blue_armor: bool
    has_hit_current_swing: bool
    grapple: GrappleSnapshot = field(default_factory=GrappleSnapshot)
    # v2.0 fields with safe defaults for full backward compatibility
    floor: int = 0
    in_stealth: bool = False
    grapple_charges: int = 3
    grapple_recharge_ticks: int = 0
    heal_charges: int = 2
    heal_progress: float = 0.0
    aegis: float = 0.0
    max_aegis: float = 0.0
    aegis_broken_ticks: int = 0
    floor_cd: int = 0
    post_grapple_blue_ticks: int = 0
    souljades: Tuple[str, ...] = ()
    shrine_ticks: int = 0
    # v3.0 hero / weapon / status effects
    hero_id: str = "ning_hongye"
    weapon_id: str = "hengdao"
    chill_ticks: int = 0
    burn_ticks: int = 0
    silence_ticks: int = 0
    chuangbu_cd: int = 0
    chuangbu_was_charging: bool = False
    # v3.2 authentic hero signature mechanics
    ice_block_ticks: int = 0        # 顾清寒「冰心诀」hexagonal crystal shield
    ice_dash_charges: int = 0       # 顾清寒「冰寒飞影」2-charge 飞影剑 charges
    frozen_ticks: int = 0           # 顾清寒 frozen solid statue lock
    tether_ticks: int = 0           # 宁红夜「赤练无明」active serpent-eye tether countdown
    tether_broken_ticks: int = 0    # Brief visual flash when LOS snaps the tether
    # v4.0 disarm drop, unarmed combat & 6-tier weapon rarity
    is_unarmed: bool = False
    weapon_rarity: str = "white"
    active_slot: int = 0
    attack_variant: str = "h"
    # v7.0 Naraka 6-tier armor shield (0.0 in classic Duel / RL so obs unchanged!)
    armor: float = 0.0
    max_armor: float = 0.0
    armor_rarity: str = "none"


@dataclass(frozen=True)
class CombatEvent:
    """Single discrete event emitted on a simulation tick."""

    tick: int
    event_type: EventType
    actor_id: int
    target_id: int = -1
    value: float = 0.0
    x: float = 0.0
    y: float = 0.0
    detail: str = ""
    floor: int = 0


@dataclass(frozen=True)
class ArenaSnapshot:
    """Full read-only world snapshot emitted by the headless engine each tick."""

    tick: int
    round_index: int
    scores: Tuple[int, int]
    time_left_ticks: int
    hitstop_ticks: int
    fighters: Tuple[FighterSnapshot, FighterSnapshot]
    pillars: Tuple[Tuple[float, float, float], ...]  # Active floor pillars for legacy callers
    round_over: bool = False
    round_winner: int = -1
    match_over: bool = False
    match_winner: int = -1
    multi_floor_enabled: bool = True
    blooms: Tuple[SoulBloomSnapshot, ...] = ()
    shrines: Tuple[BladeShrineSnapshot, ...] = ()
    max_unlocked_floor: int = 5
    projectiles: Tuple[ProjectileSnapshot, ...] = ()
    ground_drops: Tuple[GroundDropSnapshot, ...] = ()
    interact_prompt: str = ""
    interact_prompt_pos: Tuple[float, float] = (0.0, 0.0)


@dataclass
class RoundStats:
    """Accumulated battle telemetry per fighter (index 0 and 1) for a round or match."""

    rounds_played: int = 0
    scores: List[int] = field(default_factory=lambda: [0, 0])
    winner_id: int = -1
    total_ticks: int = 0
    damage_dealt: List[float] = field(default_factory=lambda: [0.0, 0.0])
    white_hits: List[int] = field(default_factory=lambda: [0, 0])
    blue_hits: List[int] = field(default_factory=lambda: [0, 0])
    parry_attempts: List[int] = field(default_factory=lambda: [0, 0])
    parry_successes: List[int] = field(default_factory=lambda: [0, 0])
    parry_whiffs: List[int] = field(default_factory=lambda: [0, 0])
    execution_hits: List[int] = field(default_factory=lambda: [0, 0])
    clashes: int = 0
    dodges: List[int] = field(default_factory=lambda: [0, 0])
    feint_cancels: List[int] = field(default_factory=lambda: [0, 0])
    feint_baits: List[int] = field(default_factory=lambda: [0, 0])
    grapple_enemy_hits: List[int] = field(default_factory=lambda: [0, 0])
    grapple_pillar_pulls: List[int] = field(default_factory=lambda: [0, 0])
    break_f_uses: List[int] = field(default_factory=lambda: [0, 0])
    ult_v_uses: List[int] = field(default_factory=lambda: [0, 0])
    heals_completed: List[int] = field(default_factory=lambda: [0, 0])
    floor_transitions: List[int] = field(default_factory=lambda: [0, 0])
    aegis_breaks: List[int] = field(default_factory=lambda: [0, 0])
    shrines_claimed: List[int] = field(default_factory=lambda: [0, 0])
    key_moments: List[str] = field(default_factory=list)


@dataclass
class MatchSummary:
    """Structured end-of-round/BO3 summary passed to the async LLM coach & HTML reporter."""

    ai_mode_name: str
    ai_delay_ms: int
    dda_enabled: bool
    dda_level: float
    detected_style: str
    style_probs: Tuple[float, float, float, float]
    stats: RoundStats
    is_match_final: bool = True
    timestamp: str = ""
    style_source: str = "gru"   # "gru" (PPO online) | "stats" (FSM/Cheat/Showdown empirical)
    p1_label: str = "少侠 (P1)"
    p2_label: str = "对手 (P2)"


@dataclass
class CoachReview:
    """Output returned asynchronously by the cloud LLM coach (or local wuxia fallback)."""

    source: str
    title: str
    wuxia_comment: str
    tactical_tips: List[str]
    highlight_tag: str
    report_path: str = ""
    latency_ms: float = 0.0


@dataclass
class TelemetrySnapshot:
    """Read-only telemetry bundle displayed in the right-hand HUD panel & arena overlays."""

    ai_mode: AIMode = AIMode.FAIR_200MS_PPO
    ai_label: str = "200ms 公平深度 AI"
    effective_delay_ms: int = 200
    style_probs: Tuple[float, float, float, float] = (0.25, 0.25, 0.25, 0.25)
    detected_style_idx: int = 0
    counter_tactic_label: str = "均衡立回观察"
    action_probs: Tuple[Tuple[str, float], ...] = ()
    dda_enabled: bool = True
    deep_ai_active: bool = True  # False when opponent is FSM/cheat (GRU+DDA panels idle)
    dda_level: float = 0.5
    dda_label: str = "均衡对弈"
    spectator_mode: bool = False
    debug_overlay: bool = False
    slow_motion: bool = False
    fps: float = 60.0
    ghost_fighter: Optional[FighterSnapshot] = None
    coach_status: str = "idle"
    latest_review: Optional[CoachReview] = None
    # v2.0 interactive visual state
    game_mode: GameMode = GameMode.DUEL_1V1
    grapple_aiming: bool = False
    grapple_aim_pos: Tuple[float, float] = (480.0, 360.0)
    showdown_stage: int = 0          # 1..6 when in SHOWDOWN_PVE
    showdown_total_stages: int = 6
    showdown_boss_name: str = ""
    boss_adapt_label: str = ""
    boss_habit_probs: Tuple[float, float, float, float] = (0.25, 0.25, 0.25, 0.25)
    boss_habit_rounds: int = 0
    dojo_step_title: str = ""
    dojo_step_hint: str = ""
    dojo_progress: str = ""
    active_keys: Tuple[str, ...] = ()
    ready_ticks: int = 0
    # v3.0 hero / weapon / Showdown level telemetry
    hero_name: str = "宁红夜"
    weapon_name: str = "横刀"
    player_level: int = 1
    player_xp: int = 0
    next_level_xp: int = 120
    stage_req_level: int = 1
    level_suppression_gap: int = 0
    stage_clear_delay: int = 0
    # v3.2 Dojo interactive training room telemetry
    dojo_ai_mode_idx: int = 0
    dojo_ai_mode_label: str = ""
    dojo_hero_id: str = "ning_hongye"
    dojo_weapon_id: str = "hengdao"
    # v4.0 Infinite Tower & Backpack telemetry
    tower_mode: bool = False
    tower_floor: int = 0
    tower_cleared_awaiting_exit: bool = False
    boss_vision_range: float = 430.0
    boss_counter_tag: str = ""
    tower_affix_label: str = ""
    inventory_count: int = 0
    interact_prompt: str = ""
    equipped_jade_ids: Tuple[str, ...] = ()
    tower_next_floor: int = 1
    tower_last_status: str = "new"
    # v7.0 Armor, consumables cap warnings, backtrack floor & milestone telemetry
    armor_powders: int = 0
    tower_min_backtrack_floor: int = 1
    tower_is_milestone: bool = False
    tower_notice_msg: str = ""
