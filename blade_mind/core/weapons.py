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
    has_chuangbu: bool = False       # 拳刃「闯步」: directional burst dash during attack/charge
    chuangbu_speed: float = 0.0
    chuangbu_stamina: float = 0.0
    qubu_lunge_bonus: float = 1.0    # 横刀「曲步」: crisp curved step lunge on blue release
    aegis_bonus_mult: float = 1.0    # 长枪「哪吒闹海」: extra Aegis shatter pressure
    blue_1_name: str = "蓄力一式"
    blue_2_name: str = "蓄力二式"
    white_3_name: str = "三段蓝斩"


# 1. 横刀 (Hengdao) — Balanced Chinese Tang straight blade (default baseline matching frozen PPO timings!)
HENGDAO_SPEC = WeaponSpec(
    weapon_id="hengdao",
    name="横刀",
    short_tag="横",
    archetype="均衡灵动 · 直刃中式唐刀",
    trait_name="曲步",
    trait_desc="白白蓝三连衔接流畅，蓝蓄释放带「曲步」滑步追身，进退均衡。",
    accent=(186, 206, 232),
    white_1=WHITE_1,
    white_2=WHITE_2,
    white_3=WHITE_3,
    blue_1=BLUE_1,
    blue_2=BLUE_2,
    execution=EXECUTION_SPEC,
    qubu_lunge_bonus=1.08,
    blue_1_name="曲步斩",
    blue_2_name="破风二段",
    white_3_name="横刀蓝三",
)

# 2. 长枪 (Spear) — Long-reach polearm with narrow thrust & sweeping finisher
SPEAR_SPEC = WeaponSpec(
    weapon_id="spear",
    name="长枪",
    short_tag="枪",
    archetype="长兵压制 · 远距破罡突刺",
    trait_name="哪吒闹海 / 横扫千军",
    trait_desc="白刀射程远且窄弧控距，蓄 1.0「哪吒闹海」超远破罡突刺，蓄 2.0「横扫千军」大弧击飞。",
    accent=(232, 168, 92),
    white_1=AttackSpec(
        startup=12, active=6, recovery=20,
        range_px=104.0, arc_deg=74.0, lunge_speed=135.0,
        damage=42.0, hitstun=23, knockback_px=34.0,
        is_blue=False, stamina_cost=7.0, aegis_damage=28.0,
        cancel_start=15, cancel_end=32,
    ),
    white_2=AttackSpec(
        startup=12, active=6, recovery=22,
        range_px=112.0, arc_deg=80.0, lunge_speed=155.0,
        damage=52.0, hitstun=25, knockback_px=42.0,
        is_blue=False, stamina_cost=8.0, aegis_damage=34.0,
        cancel_start=15, cancel_end=34,
    ),
    white_3=AttackSpec(
        startup=14, active=7, recovery=28,
        range_px=130.0, arc_deg=88.0, lunge_speed=240.0,
        damage=84.0, hitstun=28, knockback_px=135.0,
        is_blue=True, stamina_cost=11.0, aegis_damage=78.0,
    ),
    blue_1=AttackSpec(
        startup=14, active=8, recovery=28,
        range_px=164.0, arc_deg=72.0, lunge_speed=360.0,
        damage=122.0, hitstun=30, knockback_px=125.0,
        is_blue=True, stamina_cost=9.0, aegis_damage=112.0,
    ),
    blue_2=AttackSpec(
        startup=15, active=9, recovery=32,
        range_px=178.0, arc_deg=175.0, lunge_speed=340.0,
        damage=176.0, hitstun=36, knockback_px=170.0,
        is_blue=True, stamina_cost=13.0, aegis_damage=155.0,
    ),
    execution=AttackSpec(
        startup=10, active=7, recovery=18,
        range_px=218.0, arc_deg=110.0, lunge_speed=640.0,
        damage=220.0, hitstun=30, knockback_px=165.0,
        is_blue=False, aegis_damage=175.0,
    ),
    aegis_bonus_mult=1.18,
    blue_1_name="哪吒闹海",
    blue_2_name="横扫千军",
    white_3_name="龙王破",
)

# 3. 拳刃 (Fist Blades) — Close-quarters blistering combos with authentic Chuangbu (闯步)!
FIST_BLADE_SPEC = WeaponSpec(
    weapon_id="fist_blade",
    name="拳刃",
    short_tag="拳",
    archetype="近身狂压 · 闯步连段骗振",
    trait_name="闯步",
    trait_desc="极速短弧近战；蓄力与白刀连段期间按方向键+闪避触发「闯步」——滑步突进且保留蓄力层数！",
    accent=(96, 214, 218),
    white_1=AttackSpec(
        startup=8, active=5, recovery=15,
        range_px=64.0, arc_deg=124.0, lunge_speed=165.0,
        damage=34.0, hitstun=21, knockback_px=18.0,
        is_blue=False, stamina_cost=5.0, aegis_damage=22.0,
        cancel_start=10, cancel_end=24,
    ),
    white_2=AttackSpec(
        startup=9, active=5, recovery=16,
        range_px=68.0, arc_deg=130.0, lunge_speed=180.0,
        damage=44.0, hitstun=23, knockback_px=24.0,
        is_blue=False, stamina_cost=6.0, aegis_damage=28.0,
        cancel_start=11, cancel_end=26,
    ),
    white_3=AttackSpec(
        startup=14, active=7, recovery=22,
        range_px=80.0, arc_deg=138.0, lunge_speed=260.0,
        damage=76.0, hitstun=28, knockback_px=100.0,
        is_blue=True, stamina_cost=9.0, aegis_damage=70.0,
    ),
    blue_1=AttackSpec(
        startup=14, active=7, recovery=23,
        range_px=96.0, arc_deg=136.0, lunge_speed=390.0,
        damage=112.0, hitstun=28, knockback_px=105.0,
        is_blue=True, stamina_cost=7.0, aegis_damage=88.0,
    ),
    blue_2=AttackSpec(
        startup=15, active=9, recovery=26,
        range_px=116.0, arc_deg=155.0, lunge_speed=445.0,
        damage=168.0, hitstun=35, knockback_px=140.0,
        is_blue=True, stamina_cost=10.0, aegis_damage=138.0,
    ),
    execution=AttackSpec(
        startup=9, active=7, recovery=16,
        range_px=175.0, arc_deg=165.0, lunge_speed=660.0,
        damage=205.0, hitstun=30, knockback_px=145.0,
        is_blue=False, aegis_damage=155.0,
    ),
    has_chuangbu=True,
    chuangbu_speed=520.0,
    chuangbu_stamina=14.0,
    blue_1_name="破空踢",
    blue_2_name="裂空碎拳",
    white_3_name="旋风勾拳",
)

WEAPON_CATALOG: Tuple[WeaponSpec, ...] = (HENGDAO_SPEC, SPEAR_SPEC, FIST_BLADE_SPEC)
WEAPONS_BY_ID: Dict[str, WeaponSpec] = {w.weapon_id: w for w in WEAPON_CATALOG}
DEFAULT_WEAPON_ID: str = "hengdao"


def get_weapon_spec(weapon_id: str) -> WeaponSpec:
    return WEAPONS_BY_ID.get(weapon_id, HENGDAO_SPEC)
