"""Authentic Chinese weapons inspired by Naraka: Bladepoint (横刀 / 长枪 / 拳刃).

Every weapon preserves the 200ms Mathematical Fairness Theorem:
  WHITE_3.startup, BLUE_1.startup, BLUE_2.startup < FAIR_DELAY_TICKS (12) + PARRY_STARTUP_TICKS (4) = 16!
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Tuple

from blade_mind.core.config import (
    BLUE_1,
    BLUE_2,
    EXECUTION_SPEC,
    WHITE_1,
    WHITE_2,
    WHITE_3,
    AttackSpec,
)


@dataclass(frozen=True)
class WeaponSpec:
    weapon_id: str
    name: str
    short_tag: str
    archetype: str
    trait_name: str
    trait_desc: str
    accent: Tuple[int, int, int]
    white_1: AttackSpec
    white_2: AttackSpec
    white_3: AttackSpec
    blue_1: AttackSpec
    blue_2: AttackSpec
    execution: AttackSpec
    # Authentic Naraka weapon trait parameters
    has_chuangbu: bool = False       # 拳刃「闯步」: directional burst slide dash preserving charge/combo
    chuangbu_speed: float = 0.0
    chuangbu_stamina: float = 0.0
    chuangbu_ticks: int = 10
    chuangbu_cd_ticks: int = 6
    qubu_lunge_bonus: float = 1.0    # 横刀「曲步」: crisp curved step lunge on blue release
    aegis_bonus_mult: float = 1.0    # 长枪「哪吒闹海」: extra Aegis shatter pressure
    blue_1_is_thrust: bool = False   # 长枪「哪吒闹海」 straight-line multi-hit flurry!
    blue_1_hits: int = 1
    white_is_thrust: bool = False
    blue_1_name: str = "蓄力一式"
    blue_2_name: str = "蓄力二式"
    white_3_name: str = "三段蓝斩"


# 1. 横刀 (Hengdao) — Balanced Chinese Tang straight blade with crisp 曲步 slide
HENGDAO_SPEC = WeaponSpec(
    weapon_id="hengdao",
    name="横刀",
    short_tag="横",
    archetype="均衡灵动 · 直刃中式唐刀",
    trait_name="曲步",
    trait_desc="白白蓝三连流畅均衡，蓝蓄释放自带「曲步」弧线滑步追身，进退自如。",
    accent=(186, 206, 232),
    white_1=WHITE_1,
    white_2=WHITE_2,
    white_3=WHITE_3,
    blue_1=BLUE_1,
    blue_2=BLUE_2,
    execution=EXECUTION_SPEC,
    qubu_lunge_bonus=1.24,
    blue_1_name="曲步斩",
    blue_2_name="破风二段",
    white_3_name="横刀蓝三",
)

# 2. 长枪 (Spear) — Long-reach narrow thrust polearm + 3-hit 哪吒闹海 + sweeping 横扫千军!
SPEAR_SPEC = WeaponSpec(
    weapon_id="spear",
    name="长枪",
    short_tag="枪",
    archetype="长兵压制 · 远距破罡突刺",
    trait_name="哪吒闹海 / 横扫千军",
    trait_desc="白刀狭长直刺远控，蓄 1.0「哪吒闹海」三段超远疾刺破罡，蓄 2.0「横扫千军」196px 大弧击飞。",
    accent=(232, 168, 92),
    white_1=AttackSpec(
        startup=12, active=6, recovery=20,
        range_px=116.0, arc_deg=62.0, lunge_speed=145.0,
        damage=44.0, hitstun=23, knockback_px=38.0,
        is_blue=False, stamina_cost=7.0, aegis_damage=30.0,
        cancel_start=15, cancel_end=33,
    ),
    white_2=AttackSpec(
        startup=12, active=6, recovery=22,
        range_px=126.0, arc_deg=66.0, lunge_speed=165.0,
        damage=54.0, hitstun=25, knockback_px=46.0,
        is_blue=False, stamina_cost=8.0, aegis_damage=38.0,
        cancel_start=15, cancel_end=35,
    ),
    white_3=AttackSpec(
        startup=14, active=7, recovery=27,
        range_px=142.0, arc_deg=72.0, lunge_speed=260.0,
        damage=88.0, hitstun=28, knockback_px=140.0,
        is_blue=True, stamina_cost=11.0, aegis_damage=86.0,
    ),
    blue_1=AttackSpec(
        startup=14, active=12, recovery=26,
        range_px=182.0, arc_deg=60.0, lunge_speed=340.0,
        damage=46.0, hitstun=24, knockback_px=44.0,
        is_blue=True, stamina_cost=9.0, aegis_damage=44.0,
    ),
    blue_2=AttackSpec(
        startup=15, active=10, recovery=30,
        range_px=196.0, arc_deg=185.0, lunge_speed=350.0,
        damage=188.0, hitstun=38, knockback_px=185.0,
        is_blue=True, stamina_cost=13.0, aegis_damage=168.0,
    ),
    execution=AttackSpec(
        startup=10, active=7, recovery=18,
        range_px=226.0, arc_deg=96.0, lunge_speed=650.0,
        damage=225.0, hitstun=30, knockback_px=170.0,
        is_blue=False, aegis_damage=180.0,
    ),
    aegis_bonus_mult=1.22,
    blue_1_is_thrust=True,
    blue_1_hits=3,
    white_is_thrust=True,
    blue_1_name="哪吒闹海",
    blue_2_name="横扫千军",
    white_3_name="龙王破",
)

# 3. 拳刃 (Fist Blades) — Blistering close-quarters combos with silky Naraka-accurate 闯步!
FIST_BLADE_SPEC = WeaponSpec(
    weapon_id="fist_blade",
    name="拳刃",
    short_tag="拳",
    archetype="近身狂压 · 闯步连段骗振",
    trait_name="闯步",
    trait_desc="极速近身连段；蓄力或白刀期间按方向+闪避触发无后摇「闯步」滑步，保层蓄力随时松手放蓝或连段！",
    accent=(96, 214, 218),
    white_1=AttackSpec(
        startup=7, active=5, recovery=13,
        range_px=62.0, arc_deg=128.0, lunge_speed=175.0,
        damage=34.0, hitstun=21, knockback_px=16.0,
        is_blue=False, stamina_cost=5.0, aegis_damage=22.0,
        cancel_start=9, cancel_end=24,
    ),
    white_2=AttackSpec(
        startup=8, active=5, recovery=14,
        range_px=68.0, arc_deg=134.0, lunge_speed=190.0,
        damage=44.0, hitstun=23, knockback_px=22.0,
        is_blue=False, stamina_cost=6.0, aegis_damage=28.0,
        cancel_start=10, cancel_end=26,
    ),
    white_3=AttackSpec(
        startup=14, active=7, recovery=20,
        range_px=80.0, arc_deg=142.0, lunge_speed=275.0,
        damage=78.0, hitstun=28, knockback_px=96.0,
        is_blue=True, stamina_cost=9.0, aegis_damage=72.0,
    ),
    blue_1=AttackSpec(
        startup=14, active=7, recovery=20,
        range_px=98.0, arc_deg=138.0, lunge_speed=415.0,
        damage=116.0, hitstun=28, knockback_px=100.0,
        is_blue=True, stamina_cost=7.0, aegis_damage=92.0,
    ),
    blue_2=AttackSpec(
        startup=15, active=9, recovery=22,
        range_px=118.0, arc_deg=155.0, lunge_speed=470.0,
        damage=174.0, hitstun=35, knockback_px=138.0,
        is_blue=True, stamina_cost=10.0, aegis_damage=144.0,
    ),
    execution=AttackSpec(
        startup=9, active=7, recovery=15,
        range_px=172.0, arc_deg=165.0, lunge_speed=670.0,
        damage=208.0, hitstun=30, knockback_px=140.0,
        is_blue=False, aegis_damage=155.0,
    ),
    has_chuangbu=True,
    chuangbu_speed=540.0,
    chuangbu_stamina=10.0,
    chuangbu_ticks=10,
    chuangbu_cd_ticks=6,
    blue_1_name="破空踢",
    blue_2_name="裂空碎拳",
    white_3_name="旋风勾拳",
)

WEAPON_CATALOG: Tuple[WeaponSpec, ...] = (HENGDAO_SPEC, SPEAR_SPEC, FIST_BLADE_SPEC)
WEAPONS_BY_ID: Dict[str, WeaponSpec] = {w.weapon_id: w for w in WEAPON_CATALOG}
DEFAULT_WEAPON_ID: str = "hengdao"


def get_weapon_spec(weapon_id: str) -> WeaponSpec:
    return WEAPONS_BY_ID.get(weapon_id, HENGDAO_SPEC)
