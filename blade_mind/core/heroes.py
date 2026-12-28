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
    f_desc="向前挥出赤紫掌印波（8s CD），破蓝霸体并沉默敌方 F/V 与压制回精 3.5s！",
    f_cooldown_ticks=480,
    f_damage=48.0,
    f_radius_mult=1.05,
    f_silence_ticks=210,
    v_name="赤练无明",
    v_desc="召阴神之眼锁链红线 2.8s；未躲柱后断线则引爆 95 伤+1.8s 眩晕+4s 封印！",
    v_duration_ticks=480,
    v_damage=42.0,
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
    f_desc="射出巨焰火球远距轰击（7s CD，觉醒 1.8s！），72 伤击飞并灼烧 4.5s！",
    f_cooldown_ticks=420,
    f_damage=72.0,
    f_radius_mult=1.05,
    f_burn_ticks=270,
    f_knockback_mult=1.45,
    v_name="迅烈如火",
    v_desc="烈焰爆发留灼烧火痕；7.5s 火神（F CD 缩至 1.8s 连发火球、移速 +32%）。",
    v_duration_ticks=450,
    v_damage=125.0,
    v_speed_mult=1.32,
    v_dmg_mult=1.28,
    v_stamina_regen_mult=1.85,
    v_dodge_cost_mult=0.68,
    v_burn_ticks=270,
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
    f_desc="凝六棱玄冰护茧 1.2s 免伤回 120 HP/40 精，净化异常并在碎冰时冰缓敌方！",
    f_cooldown_ticks=420,
    f_damage=36.0,
    f_radius_mult=1.08,
    f_heal_hp=120.0,
    f_restore_stamina=40.0,
    f_chill_ticks=210,
    v_name="冰寒飞影",
    v_desc="获 2 层「飞影剑」：觉醒期按 F 疾冲穿刺冻结敌方 1.4s（9s 寒霜觉醒）！",
    v_duration_ticks=540,
    v_damage=62.0,
    v_speed_mult=1.24,
    v_dmg_mult=1.18,
    v_stamina_regen_mult=1.65,
    v_dodge_cost_mult=0.65,
    v_chill_ticks=240,
    v_dash_px=95.0,
)

HERO_CATALOG: Tuple[HeroSpec, ...] = (NING_HONGYE, JI_CANGHAI, GU_QINGHAN)
HEROES_BY_ID: Dict[str, HeroSpec] = {h.hero_id: h for h in HERO_CATALOG}
DEFAULT_HERO_ID: str = "ning_hongye"


def get_hero_spec(hero_id: str) -> HeroSpec:
    return HEROES_BY_ID.get(hero_id, NING_HONGYE)
