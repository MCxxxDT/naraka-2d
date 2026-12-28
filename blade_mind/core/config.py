"""v2.5 Single source of truth: True Naraka katana timings, spacious 6-floor Sunset Pavilion, Showdown & RL."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Tuple, Union

# Repository root (parent of the blade_mind package). Model/report paths are
# resolved against this so launching from any working directory still finds
# models/*.pt instead of silently falling back to the heuristic policy.
PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]


def resolve_project_path(path: Union[str, Path]) -> Path:
    """Resolve a possibly-relative project path independent of the CWD."""
    p = Path(path)
    if p.is_absolute() or p.exists():
        return p
    return PROJECT_ROOT / p

# ---------------------------------------------------------------------------
# Window & Arena Layout
# ---------------------------------------------------------------------------
WINDOW_WIDTH: int = 1280
WINDOW_HEIGHT: int = 720
ARENA_WIDTH: int = 960
ARENA_HEIGHT: int = 720
PANEL_WIDTH: int = 320

ARENA_CENTER: Tuple[float, float] = (480.0, 360.0)
ARENA_RADIUS: float = 540.0  # Spacious 1080px-diameter courtyard (2.68x area vs v2.0)

PILLAR_RADIUS: float = 28.0
PILLAR_POSITIONS: Tuple[Tuple[float, float], ...] = (
    (260.0, 160.0),
    (700.0, 160.0),
    (260.0, 560.0),
    (700.0, 560.0),
)

SPAWN_POSITIONS: Tuple[Tuple[float, float], Tuple[float, float]] = (
    (250.0, 390.0),
    (710.0, 390.0),
)
SPAWN_FACINGS: Tuple[float, float] = (0.0, 3.141592653589793)

# ---------------------------------------------------------------------------
# Fixed-Timestep Simulation & Fair Human Latency Contract
# ---------------------------------------------------------------------------
TICK_RATE: int = 60
DT: float = 1.0 / TICK_RATE
ACTION_REPEAT: int = 3  # 50 ms per tactical decision (20 Hz)
FAIR_DELAY_TICKS: int = 12  # Exact 200 ms human visual-motor reaction latency
CHEAT_DELAY_TICKS: int = 0  # 0 ms instant input reading cheat baseline
MAX_DELAY_BUFFER_TICKS: int = 36

ROUND_TIME_LIMIT_TICKS: int = 90 * TICK_RATE  # 90 s per round for deliberate spacing
BO3_WINS_NEEDED: int = 2
ROUND_END_BANNER_TICKS: int = 90

# ---------------------------------------------------------------------------
# Fighter Base Attributes (v2.0 Slower, Deliberate, High-Readability Pacing)
# ---------------------------------------------------------------------------
FIGHTER_RADIUS: float = 20.0
MAX_HP: float = 1000.0
MAX_STAMINA: float = 100.0
MAX_RAGE: float = 100.0

MOVE_SPEED: float = 225.0           # Crisp footwork across larger arenas
CHARGE_MOVE_SPEED: float = 96.0     # Deliberate stalk while charging blue
HEAL_MOVE_SPEED: float = 72.0       # Slow walk while taking healing pill
STAMINA_REGEN_PER_SEC: float = 22.0
STAMINA_REGEN_PAUSE_TICKS: int = 28

RAGE_ON_DEAL_DMG_RATIO: float = 0.11
RAGE_ON_TAKE_DMG_RATIO: float = 0.15
RAGE_ON_CLASH: float = 10.0
RAGE_ON_PARRY_SUCCESS: float = 24.0
RAGE_ON_BEING_PARRIED: float = 12.0

# ---------------------------------------------------------------------------
# True Naraka Katana Frame Data (60 Hz ticks, ~1.4x more readable than v1)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class AttackSpec:
    startup: int
    active: int
    recovery: int
    range_px: float
    arc_deg: float
    lunge_speed: float
    damage: float
    hitstun: int
    knockback_px: float
    is_blue: bool = False
    stamina_cost: float = 0.0
    aegis_damage: float = 25.0
    cancel_start: int = 999
    cancel_end: int = 0

    @property
    def total(self) -> int:
        return self.startup + self.active + self.recovery


# True Naraka 3-hit combo: White 1 -> White 2 -> BLUE 3 (is_blue=True, parryable!)
WHITE_1 = AttackSpec(
    startup=11,       # 183 ms readable windup
    active=6,
    recovery=18,
    range_px=76.0,
    arc_deg=110.0,
    lunge_speed=125.0,
    damage=38.0,
    hitstun=22,
    knockback_px=24.0,
    is_blue=False,
    stamina_cost=6.0,
    aegis_damage=24.0,
    cancel_start=14,
    cancel_end=30,
)
WHITE_2 = AttackSpec(
    startup=11,
    active=6,
    recovery=20,
    range_px=82.0,
    arc_deg=118.0,
    lunge_speed=140.0,
    damage=48.0,
    hitstun=24,
    knockback_px=34.0,
    is_blue=False,
    stamina_cost=7.0,
    aegis_damage=28.0,
    cancel_start=14,
    cancel_end=32,
)
WHITE_3 = AttackSpec(
    startup=14,       # 233 ms < 200ms (12t) + 67ms parry startup (4t) = 267ms!
    active=7,
    recovery=26,
    range_px=98.0,
    arc_deg=130.0,
    lunge_speed=210.0,
    damage=78.0,
    hitstun=28,
    knockback_px=120.0,  # Forces clean neutral reset!
    is_blue=True,        # Authentic Naraka 3rd-hit Blue Focus (parryable, beats white!)
    stamina_cost=10.0,
    aegis_damage=65.0,
)

# True Blue Focus Charge: near-instant Blue Armor (5 ticks = 83ms)!
CHARGE_ARMOR_TICKS: int = 5     # 83 ms -> True Blue Super-Armor immune to ALL White & Grapple!
CHARGE_TIER1_TICKS: int = 32    # 0.53 s -> Clear 1.0 indigo chime
CHARGE_TIER2_TICKS: int = 66    # 1.10 s -> Clear 2.0 gold double-chime
CHARGE_MAX_HOLD_TICKS: int = 104
BLUE_ARMOR_CHIP_RATIO: float = 0.35

# Mathematical Fairness Theorem (strictly preserved in v2.0!):
#   BLUE_1 startup = 14 ticks (233 ms) < FAIR_DELAY_TICKS (12) + PARRY_STARTUP_TICKS (4) = 16 ticks (267 ms)!
#   BLUE_2 startup = 15 ticks (250 ms) < 16 ticks (267 ms)!
#   -> 0ms Cheat AI triggers Parry at t=0 -> active at t=4 < 14 (100% auto-parry, 0% baitable!).
#   -> 200ms Fair AI sees release at t=12 -> active at t=16 > 15 (MUST read charge tempo, genuinely baitable!).
BLUE_1 = AttackSpec(
    startup=14,
    active=7,
    recovery=26,
    range_px=116.0,
    arc_deg=122.0,
    lunge_speed=310.0,
    damage=115.0,
    hitstun=28,
    knockback_px=115.0,
    is_blue=True,
    stamina_cost=8.0,
    aegis_damage=85.0,
)
BLUE_2 = AttackSpec(
    startup=15,
    active=9,
    recovery=30,
    range_px=142.0,
    arc_deg=142.0,
    lunge_speed=380.0,
    damage=170.0,
    hitstun=34,
    knockback_px=145.0,
    is_blue=True,
    stamina_cost=12.0,
    aegis_damage=135.0,
)

# Red Parry & High-Payoff Counter Execution (true centerpiece!)
PARRY_STARTUP_TICKS: int = 4       # 67 ms
PARRY_ACTIVE_TICKS: int = 18       # 300 ms crisp window
PARRY_RECOVERY_TICKS: int = 22     # 367 ms whiff punish window
PARRY_TOTAL_TICKS: int = PARRY_STARTUP_TICKS + PARRY_ACTIVE_TICKS + PARRY_RECOVERY_TICKS
PARRY_STAMINA_COST: float = 10.0
PARRY_ARC_DEG: float = 240.0
PARRY_AEGIS_SHATTER: float = 185.0  # Huge Showdown Aegis shatter on parry!

PARRY_HITSTOP_TICKS: int = 18      # 300 ms dramatic freeze frame
CLASH_HITSTOP_TICKS: int = 10
HEAVY_HITSTOP_TICKS: int = 7

DISARM_DURATION_TICKS: int = 84    # 1.4 s disarmed vulnerability
EXECUTION_WINDOW_TICKS: int = 66
EXECUTION_TRIGGER_RANGE: float = 195.0
EXECUTION_SPEC = AttackSpec(
    startup=10,
    active=7,
    recovery=18,
    range_px=200.0,
    arc_deg=165.0,
    lunge_speed=620.0,
    damage=210.0,       # Crown-jewel burst reward!
    hitstun=30,
    knockback_px=155.0,
    is_blue=False,
    aegis_damage=160.0,
)

# Dodge & Charge-Dodge Cancel (蓄转闪)
DODGE_STAMINA_COST: float = 24.0
DODGE_IFRAME_TICKS: int = 12
DODGE_TOTAL_TICKS: int = 18
DODGE_SPEED: float = 470.0
FEINT_BAIT_WINDOW_TICKS: int = 26

# Two-step Grapple Hook (Q aim -> LMB fire, strict range limit & 3-spool charges!)
GRAPPLE_MAX_CHARGES: int = 3
GRAPPLE_RECHARGE_TICKS: int = 270   # 4.5 s per spool recharge
GRAPPLE_COOLDOWN_TICKS: int = 75    # 1.25 s internal refire delay (gated by charges)
GRAPPLE_MISS_COOLDOWN_TICKS: int = 60
GRAPPLE_MAX_RANGE: float = 420.0    # Scaled for 1080px-diameter arenas!
GRAPPLE_PROJECTILE_SPEED: float = 1140.0
GRAPPLE_PULL_SPEED: float = 720.0
GRAPPLE_TARGET_STUN_TICKS: int = 18
GRAPPLE_STRIKE_DAMAGE: float = 45.0
GRAPPLE_STRIKE_HITSTUN: int = 20
GRAPPLE_RETRACT_TICKS: int = 12

# Combo Breaker (F) — True uninterruptible escape
BREAK_COOLDOWN_TICKS: int = 480
BREAK_STARTUP_TICKS: int = 1
BREAK_ACTIVE_TICKS: int = 6
BREAK_RECOVERY_TICKS: int = 9
BREAK_RADIUS: float = 142.0
BREAK_DAMAGE: float = 40.0
BREAK_KNOCKBACK_PX: float = 220.0
BREAK_HITSTUN_TICKS: int = 28

# Rage Ultimate Awakening (V)
ULT_STARTUP_TICKS: int = 4
ULT_ACTIVE_TICKS: int = 6
ULT_RECOVERY_TICKS: int = 10
ULT_RADIUS: float = 156.0
ULT_DAMAGE: float = 70.0
ULT_KNOCKBACK_PX: float = 220.0
ULT_HITSTUN_TICKS: int = 26
AWAKEN_DURATION_TICKS: int = 480
AWAKEN_SPEED_MULT: float = 1.18
AWAKEN_DMG_MULT: float = 1.22
AWAKEN_STAMINA_REGEN_MULT: float = 1.55
AWAKEN_DODGE_COST_MULT: float = 0.78

# Healing Pill (C) & Soul Bloom (返魂花) — NO dark-zone shrink!
HEAL_START_CHARGES: int = 2
HEAL_MAX_CHARGES: int = 3
HEAL_DURATION_TICKS: int = 108      # 1.8 s channel (cancelable by dodge/attack, broken by damage)
HEAL_AMOUNT: float = 320.0
SOUL_BLOOM_RESPAWN_TICKS: int = 1200  # 20 s periodic respawn on courtyard, 2F & 3F
SOUL_BLOOM_HEAL: float = 150.0
SOUL_BLOOM_RADIUS: float = 22.0

# Blade Shrine (剑意碑) — contested spatial buff objective!
BLADE_SHRINE_RESPAWN_TICKS: int = 1500  # 25 s respawn
BLADE_SHRINE_DURATION_TICKS: int = 480  # 8 s sword-qi buff
BLADE_SHRINE_RADIUS: float = 24.0
BLADE_SHRINE_DMG_MULT: float = 1.18
BLADE_SHRINE_STAMINA_MULT: float = 1.35

# Multi-Floor Transition & Interactive Vision
FLOOR_TRANSITION_COOLDOWN_TICKS: int = 90
BAMBOO_REVEAL_DIST: float = 110.0   # Stealth bamboo hides fighter beyond 110 px unless attacking
BOSS_VISION_RANGE_PX: float = 430.0 # Boss loses target outside vision range or behind walls/floors!
INTERACT_RADIUS_PX: float = 72.0    # [E] interact radius for portals & ground loot pickups

# Showdown Mode (征神之路) Aegis Break
AEGIS_BREAK_STUN_TICKS: int = 180   # 3.0 s broken vulnerability
AEGIS_BROKEN_DMG_MULT: float = 1.45

# ---------------------------------------------------------------------------
# RL / GRU Observation & Action Dimensions (Frozen v2.0 Contract)
# ---------------------------------------------------------------------------
OBS_DIM: int = 48
MOVE_DIR_DIM: int = 9
COMBAT_ACTION_DIM: int = 11         # 0..10 (added HEAL_C = 10)
GRU_FEAT_DIM: int = 14
GRU_SEQ_LEN: int = 48
NUM_STYLES: int = 4

STYLE_NAMES_CN: Tuple[str, ...] = (
    "莽夫白刀流",
    "蓄力赌狗流",
    "龟缩振刀流",
    "蓄转闪骗振流",
)

# ---------------------------------------------------------------------------
# Dark Dusk Sumi-e & Crimson Sunset Palette (暮色玄墨 + 赤阳朱砂 × 狂草绯弧)
# ---------------------------------------------------------------------------
# Deep obsidian-slate arenas keep visual noise calm so the six combat signals
# (silver-ivory white slash, electric azure blue focus, blazing gold tier-2,
# crimson red parry, amber dodge, cyan grapple, jade heal) pop with stark
# cinematic contrast.
COLOR_PALETTE: Dict[str, Tuple[int, int, int]] = {
    # Surfaces & ink hierarchy (dark dusk theme; legacy key names preserved)
    "paper_bg": (18, 21, 28),          # Deep dusk obsidian canvas
    "paper_panel": (22, 25, 33),       # Translucent ink drawer / bar base
    "paper_card": (29, 33, 43),        # Elevated dark lacquer plate
    "ink_dark": (242, 235, 222),       # Warm ivory primary ink text (high contrast on dark!)
    "ink_mid": (176, 168, 156),        # Muted ash-ivory secondary text
    "ink_light": (88, 92, 104),        # Hairline frame / subtle rule
    "ink_wash": (42, 46, 58),          # Subtle dark wash fill / track
    "vermilion": (208, 62, 46),        # 朱砂赤阳 — primary UI accent / seal
    "vermilion_wash": (64, 30, 30),    # Deep crimson wash highlight
    "indigo": (78, 134, 206),          # 靛蓝 — blue-focus accent, crisp on dark
    "ochre_gold": (214, 166, 78),      # 赭金 — sparse antique gold highlight
    "obsidian": (12, 14, 19),          # Pure deep shadow ink
    # World architecture
    "pillar_fill": (74, 72, 78),
    "pillar_rim": (28, 26, 30),
    "wall_fill": (66, 54, 48),
    "wall_rim": (28, 22, 20),
    "bamboo_fill": (52, 118, 86),
    "bamboo_rim": (26, 68, 48),
    "portal_gold": (222, 168, 72),
    "bloom_jade": (52, 214, 156),
    "aegis_silver": (216, 228, 244),
    "aegis_rim": (146, 178, 218),
    # Six High-Contrast Combat Signals (vivid against dark stone!)
    "white_blade": (236, 240, 246),    # Crisp steel-ivory slash
    "blue_focus": (58, 148, 255),      # Electric azure blue focus
    "blue_tier2": (255, 206, 82),      # Blazing solar gold tier-2
    "red_parry": (240, 62, 58),        # Vivid crimson parry
    "dodge_gold": (250, 178, 46),      # Amber-gold dodge / feint
    "grapple_cyan": (34, 202, 186),    # Bright teal grapple hook
    "awaken_flame": (255, 118, 38),    # Blazing sunset awakening flame
    "heal_jade": (56, 210, 138),       # Glowing jade healing pill
    # Fighter Identity Accents
    "p1_accent": (68, 138, 214),       # Player: moonlit indigo-cyan haori
    "p2_accent": (196, 62, 58),        # Enemy: crimson-iron ronin haori
    "hp_green": (58, 186, 118),
    "hp_red": (228, 72, 66),
    "stamina_gold": (238, 176, 52),
    "rage_flame": (248, 114, 42),
    "ghost_tint": (96, 178, 255),
}
