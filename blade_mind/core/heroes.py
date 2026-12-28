"""Authentic Naraka: Bladepoint heroes with unique F skills & V ultimates (zero pygame!).

Non-commercial academic tribute; unrelated to NetEase Naraka: Bladepoint.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Tuple


@dataclass(frozen=True)
class HeroSpec:
    hero_id: str
    name: str
    title: str
    role: str
    portrait_rel: str
    primary_color: Tuple[int, int, int]
    secondary_color: Tuple[int, int, int]
    accent_color: Tuple[int, int, int]
    skin_color: Tuple[int, int, int]
    # F skill (Break/Utility)
    f_name: str
    f_desc: str
    f_cooldown_ticks: int
    f_damage: float
    # V ultimate (Awakening)
    v_name: str
    v_desc: str
    v_duration_ticks: int
    v_damage: float
    v_speed_mult: float
    v_dmg_mult: float
    v_stamina_regen_mult: float
    v_dodge_cost_mult: float
    # Optional skill modifiers
    f_radius_mult: float = 1.0
    f_heal_hp: float = 0.0
    f_restore_stamina: float = 0.0
    f_chill_ticks: int = 0          # Heavy frost slow (顾清寒 冰心诀)
    f_silence_ticks: int = 0        # True F/V silence + regen suppress (宁红夜 昆仑诀)
    f_burn_ticks: int = 0           # Fire DoT burn (季沧海 燎原劲)
    f_knockback_mult: float = 1.0
    v_chill_ticks: int = 0
    v_burn_ticks: int = 0
    v_dash_px: float = 0.0          # 顾清寒 冰寒飞影 directional dash burst!


NING_HONGYE = HeroSpec(
    hero_id="ning_hongye",
    name="宁红夜",
    title="西出昆仑 · 赤练蛇心",
    role="控制封印 · 均衡全能",
    portrait_rel="assets/images/hero_ninghongye.jpg",
    primary_color=(148, 36, 46),
    secondary_color=(28, 22, 30),
    accent_color=(236, 68, 62),
    skin_color=(232, 206, 192),
    f_name="昆仑诀",
    f_desc="赤紫封印冲击（8s CD），沉默敌方 F/V 技能并压制回精 2.8s！",
    f_cooldown_ticks=480,
    f_damage=50.0,
    f_radius_mult=1.22,
    f_silence_ticks=168,
    v_name="赤练无明",
    v_desc="血红蛇眼大阵震开周围敌方（8s 觉醒，全伤 +22%、移速 +18%、高额破罡）。",
    v_duration_ticks=480,
    v_damage=88.0,
    v_speed_mult=1.18,
    v_dmg_mult=1.22,
    v_stamina_regen_mult=1.55,
    v_dodge_cost_mult=0.78,
)

JI_CANGHAI = HeroSpec(
    hero_id="ji_canghai",
    name="季沧海",
    title="烈豪狂饮 · 焚天烈焰",
    role="狂暴火系 · 高伤速攻",
    portrait_rel="assets/images/hero_jicanghai.jpg",
    primary_color=(196, 82, 34),
    secondary_color=(32, 24, 24),
    accent_color=(255, 182, 68),
    skin_color=(224, 190, 162),
    f_name="燎原劲",
    f_desc="烈焰爆冲强击飞（7s CD），造成 68 伤害并点燃持续灼烧 4s！",
    f_cooldown_ticks=420,
    f_damage=68.0,
    f_radius_mult=1.26,
    f_burn_ticks=240,
    f_knockback_mult=1.45,
    v_name="迅烈如火",
    v_desc="烈焰龙卷炎爆 125 伤+4s 灼烧！7.5s 极速火神（移速 +32%、回精 +85%）。",
    v_duration_ticks=450,
    v_damage=125.0,
    v_speed_mult=1.32,
    v_dmg_mult=1.28,
    v_stamina_regen_mult=1.85,
    v_dodge_cost_mult=0.68,
    v_burn_ticks=240,
)

GU_QINGHAN = HeroSpec(
    hero_id="gu_qinghan",
    name="顾清寒",
    title="霜天孤月 · 寒冰剑意",
    role="机动续航 · 寒霜减速",
    portrait_rel="assets/images/hero_guqinghan.jpg",
    primary_color=(68, 152, 182),
    secondary_color=(214, 224, 236),
    accent_color=(138, 228, 248),
    skin_color=(238, 220, 212),
    f_name="冰心诀",
    f_desc="霜华莲花护体（6.5s CD），瞬回 110 HP + 35 精力并冰缓敌方 3s！",
    f_cooldown_ticks=390,
    f_damage=34.0,
    f_radius_mult=1.08,
    f_heal_hp=110.0,
    f_restore_stamina=35.0,
    f_chill_ticks=180,
    v_name="冰寒飞影",
    v_desc="向前冰影疾冲 135px 展开霜雪大阵！9s 觉醒（闪避耗精 -35%、重度冰缓 4s）。",
    v_duration_ticks=540,
    v_damage=78.0,
    v_speed_mult=1.24,
    v_dmg_mult=1.18,
    v_stamina_regen_mult=1.65,
    v_dodge_cost_mult=0.65,
    v_chill_ticks=240,
    v_dash_px=135.0,
)

HERO_CATALOG: Tuple[HeroSpec, ...] = (NING_HONGYE, JI_CANGHAI, GU_QINGHAN)
HEROES_BY_ID: Dict[str, HeroSpec] = {h.hero_id: h for h in HERO_CATALOG}
DEFAULT_HERO_ID: str = "ning_hongye"


def get_hero_spec(hero_id: str) -> HeroSpec:
    return HEROES_BY_ID.get(hero_id, NING_HONGYE)
