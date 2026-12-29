"""Infinite Tower (无尽征神塔) & Player Backpack / Inventory (zero pygame!).

Rotates 8 distinct Sunset Pavilion architectural themes infinitely (`theme = (floor-1) % 8`)
with escalating Boss stats, 6-tier weapon rarity drops, unique ranged/melee/control boss
archetypes, persistent Tower HP & supplies, and silent background counter-adaptation.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from blade_mind.ai.boss_trainer import BossCounterPlan
from blade_mind.core.types import WeaponItemSnapshot
from blade_mind.core.weapons import (
    DEFAULT_RARITY_ID,
    DEFAULT_WEAPON_ID,
    WEAPON_CATALOG,
    get_weapon_display_name,
    roll_tower_rarity,
)
from blade_mind.core.world_map import NUM_FLOORS

MAX_BAG_WEAPONS: int = 8
MAX_EQUIPPED_SOULJADES: int = 6
MAX_HEAL_PILLS: int = 6
MAX_GRAPPLE_SPOOLS: int = 8
MAX_ARMOR_POWDERS: int = 4
BAG_CONSUMABLE_STACK_CAPS: Dict[str, int] = {
    "heal": MAX_HEAL_PILLS,
    "grapple": MAX_GRAPPLE_SPOOLS,
    "armor_powder": MAX_ARMOR_POWDERS,
}
CONSUMABLE_LABELS: Dict[str, str] = {
    "heal": "凝血丸",
    "grapple": "飞索线轴",
    "armor_powder": "护甲粉末",
}


@dataclass
class WeaponItem:
    weapon_id: str
    rarity: str = DEFAULT_RARITY_ID

    @property
    def display_name(self) -> str:
        return get_weapon_display_name(self.weapon_id, self.rarity)

    def snapshot(self) -> WeaponItemSnapshot:
        return WeaponItemSnapshot(weapon_id=self.weapon_id, rarity=self.rarity)


@dataclass
class PlayerInventory:
    """Official-style 2-slot equipped weapons ([1]/[2]) + reserve backpack ([Tab])."""

    slots: List[Optional[WeaponItem]] = field(default_factory=lambda: [WeaponItem("hengdao", "white"), None])
    active_slot: int = 0
    bag: List[WeaponItem] = field(default_factory=list)
    heal_pills: int = 2
    grapple_spools: int = 3
    armor_rarity: str = "white"
    armor_powders: int = 2
    bag_consumables: List[Dict[str, object]] = field(default_factory=list)
    equipped_jades: List[str] = field(default_factory=list)
    spare_jades: List[str] = field(default_factory=list)

    def reset_for_tower(
        self,
        start_weapon_id: str = DEFAULT_WEAPON_ID,
        start_rarity: str = "white",
        keep_jades: bool = True,
    ) -> None:
        self.slots = [WeaponItem(start_weapon_id or DEFAULT_WEAPON_ID, start_rarity or "white"), None]
        self.active_slot = 0
        self.bag = []
        self.heal_pills = 2
        self.grapple_spools = 3
        self.armor_rarity = "white"
        self.armor_powders = 2
        self.bag_consumables = []
        if not keep_jades:
            self.equipped_jades = []
            self.spare_jades = []

    @property
    def used_bag_slots(self) -> int:
        return len(self.bag) + len(self.bag_consumables)

    @property
    def free_bag_slots(self) -> int:
        return max(0, MAX_BAG_WEAPONS - self.used_bag_slots)

    def get_quick_cap(self, kind: str) -> int:
        return int(BAG_CONSUMABLE_STACK_CAPS.get(kind, 6))

    def get_quick_count(self, kind: str) -> int:
        if kind == "heal":
            return int(self.heal_pills)
        if kind == "grapple":
            return int(self.grapple_spools)
        if kind == "armor_powder":
            return int(self.armor_powders)
        return 0

    def set_quick_count(self, kind: str, val: int) -> None:
        cap = self.get_quick_cap(kind)
        clamped = max(0, min(cap, int(val)))
        if kind == "heal":
            self.heal_pills = clamped
        elif kind == "grapple":
            self.grapple_spools = clamped
        elif kind == "armor_powder":
            self.armor_powders = clamped

    def add_consumable(self, kind: str, amount: int) -> Tuple[int, int, str]:
        """Add consumables to quick slot up to cap, overflow into reserve bag stacks, else warn loudly!

        Returns (added_to_quick, added_to_bag, overflow_warning_msg).
        """
        amt = max(0, int(amount))
        if amt <= 0 or kind not in BAG_CONSUMABLE_STACK_CAPS:
            return (0, 0, "")
        label = CONSUMABLE_LABELS.get(kind, kind)
        cap = self.get_quick_cap(kind)
        cur = self.get_quick_count(kind)
        to_quick = min(amt, max(0, cap - cur))
        self.set_quick_count(kind, cur + to_quick)
        rem = amt - to_quick
        to_bag = 0
        if rem > 0:
            # First top up existing stacks in the reserve bag
            for st in self.bag_consumables:
                if rem <= 0:
                    break
                if str(st.get("kind", "")) == kind:
                    sc = int(st.get("count", 0) or 0)
                    space = max(0, cap - sc)
                    if space > 0:
                        put = min(rem, space)
                        st["count"] = sc + put
                        rem -= put
                        to_bag += put
            # Then allocate new reserve bag slots up to MAX_BAG_WEAPONS total
            while rem > 0 and self.used_bag_slots < MAX_BAG_WEAPONS:
                put = min(rem, cap)
                self.bag_consumables.append({"kind": kind, "count": put})
                rem -= put
                to_bag += put
        warn = ""
        if rem > 0:
            warn = (
                f"【已达上限】{label} +{rem} 无法拾取"
                f"（快捷 {cap}/{cap}，行囊 {self.used_bag_slots}/{MAX_BAG_WEAPONS} 已满），已留在地面！"
            )
        return (to_quick, to_bag, warn)

    def move_bag_consumable_to_quick(self, idx: int) -> Tuple[str, int, str]:
        """Move items from a reserve bag consumable stack into quick slot if space exists."""
        if not (0 <= idx < len(self.bag_consumables)):
            return ("", 0, "")
        st = self.bag_consumables[idx]
        kind = str(st.get("kind", ""))
        cnt = int(st.get("count", 0) or 0)
        cap = self.get_quick_cap(kind)
        cur = self.get_quick_count(kind)
        space = max(0, cap - cur)
        label = CONSUMABLE_LABELS.get(kind, kind)
        if space <= 0:
            return (kind, 0, f"快捷栏{label}已满 ({cur}/{cap})！")
        moved = min(cnt, space)
        self.set_quick_count(kind, cur + moved)
        left = cnt - moved
        if left <= 0:
            self.bag_consumables.pop(idx)
        else:
            st["count"] = left
        return (kind, moved, f"已补入 {label} ×{moved} 至快捷栏")

    def drop_consumable_from_bag(self, idx: int) -> Optional[Dict[str, object]]:
        if 0 <= idx < len(self.bag_consumables):
            return self.bag_consumables.pop(idx)
        return None

    @property
    def all_jades(self) -> List[str]:
        return list(self.equipped_jades) + list(self.spare_jades)

    def add_jade(self, jade_id: str) -> str:
        """Store a newly obtained Souljade into an equipped slot (max 6) or spare bag."""
        if not jade_id or jade_id in self.equipped_jades or jade_id in self.spare_jades:
            return "dup"
        if len(self.equipped_jades) < MAX_EQUIPPED_SOULJADES:
            self.equipped_jades.append(jade_id)
            return "equipped"
        self.spare_jades.append(jade_id)
        return "spare"

    def equip_jade(self, jade_id: str, replace_idx: Optional[int] = None) -> bool:
        """Equip a Souljade from the spare bag (max 6 equipped at a time)."""
        if jade_id not in self.spare_jades:
            return False
        if len(self.equipped_jades) < MAX_EQUIPPED_SOULJADES:
            self.spare_jades.remove(jade_id)
            self.equipped_jades.append(jade_id)
            return True
        if replace_idx is not None and 0 <= replace_idx < len(self.equipped_jades):
            displaced = self.equipped_jades[replace_idx]
            self.equipped_jades[replace_idx] = jade_id
            self.spare_jades.remove(jade_id)
            self.spare_jades.append(displaced)
            return True
        return False

    def unequip_jade(self, jade_id: str) -> bool:
        """Move an equipped Souljade back into the spare bag."""
        if jade_id not in self.equipped_jades:
            return False
        self.equipped_jades.remove(jade_id)
        if jade_id not in self.spare_jades:
            self.spare_jades.append(jade_id)
        return True

    def sync_jades_from_owned(self, owned_jades: Sequence[str]) -> None:
        """Backward-compatible migration ensuring every owned jade sits in loadout or spare bag."""
        for jid in owned_jades:
            self.add_jade(jid)

    def to_dict(self) -> Dict[str, object]:
        return {
            "slots": [
                {"weapon_id": s.weapon_id, "rarity": s.rarity} if s is not None else None
                for s in self.slots
            ],
            "active_slot": self.active_slot,
            "bag": [{"weapon_id": w.weapon_id, "rarity": w.rarity} for w in self.bag],
            "heal_pills": self.heal_pills,
            "grapple_spools": self.grapple_spools,
            "armor_rarity": self.armor_rarity,
            "armor_powders": self.armor_powders,
            "bag_consumables": [
                {"kind": str(c.get("kind", "")), "count": max(1, int(c.get("count", 1) or 1))}
                for c in self.bag_consumables
                if isinstance(c, dict) and str(c.get("kind", "")) in BAG_CONSUMABLE_STACK_CAPS
            ],
            "equipped_jades": list(self.equipped_jades[:MAX_EQUIPPED_SOULJADES]),
            "spare_jades": list(self.spare_jades),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, object]) -> "PlayerInventory":
        inv = cls()
        if not isinstance(data, dict):
            return inv
        raw_slots = data.get("slots")
        if isinstance(raw_slots, list) and len(raw_slots) >= 2:
            slots: List[Optional[WeaponItem]] = []
            for entry in raw_slots[:2]:
                if isinstance(entry, dict) and entry.get("weapon_id"):
                    slots.append(WeaponItem(str(entry["weapon_id"]), str(entry.get("rarity", "white"))))
                else:
                    slots.append(None)
            inv.slots = slots
        inv.active_slot = 0 if int(data.get("active_slot", 0) or 0) == 0 else 1
        if inv.slots[inv.active_slot] is None and inv.slots[1 - inv.active_slot] is not None:
            inv.active_slot = 1 - inv.active_slot
        raw_bag = data.get("bag")
        if isinstance(raw_bag, list):
            inv.bag = [
                WeaponItem(str(e["weapon_id"]), str(e.get("rarity", "white")))
                for e in raw_bag[:MAX_BAG_WEAPONS]
                if isinstance(e, dict) and e.get("weapon_id")
            ]
        inv.heal_pills = max(0, min(MAX_HEAL_PILLS, int(data.get("heal_pills", 2) or 0)))
        inv.grapple_spools = max(0, min(MAX_GRAPPLE_SPOOLS, int(data.get("grapple_spools", 3) or 0)))
        inv.armor_rarity = str(data.get("armor_rarity", "white") or "white")
        inv.armor_powders = max(0, min(MAX_ARMOR_POWDERS, int(data.get("armor_powders", 2) or 0)))
        raw_bc = data.get("bag_consumables")
        if isinstance(raw_bc, list):
            for entry in raw_bc:
                if len(inv.bag) + len(inv.bag_consumables) >= MAX_BAG_WEAPONS:
                    break
                if isinstance(entry, dict) and str(entry.get("kind", "")) in BAG_CONSUMABLE_STACK_CAPS:
                    kind = str(entry["kind"])
                    cap = BAG_CONSUMABLE_STACK_CAPS[kind]
                    cnt = max(1, min(cap, int(entry.get("count", 1) or 1)))
                    inv.bag_consumables.append({"kind": kind, "count": cnt})
        raw_eq = data.get("equipped_jades")
        if isinstance(raw_eq, list):
            inv.equipped_jades = [str(j) for j in raw_eq[:MAX_EQUIPPED_SOULJADES] if j]
        raw_sp = data.get("spare_jades")
        if isinstance(raw_sp, list):
            inv.spare_jades = [str(j) for j in raw_sp if j and str(j) not in inv.equipped_jades]
        return inv

    @property
    def active_weapon(self) -> Optional[WeaponItem]:
        return self.slots[self.active_slot] if 0 <= self.active_slot < 2 else None

    @property
    def total_items(self) -> int:
        cnt = sum(1 for s in self.slots if s is not None) + self.used_bag_slots
        return cnt

    def add_weapon(self, weapon_id: str, rarity: str = "white", auto_equip_empty: bool = True) -> str:
        """Store picked-up weapon into an empty slot first, else into the reserve bag."""
        item = WeaponItem(weapon_id=weapon_id, rarity=rarity)
        if auto_equip_empty:
            for idx in (0, 1):
                if self.slots[idx] is None:
                    self.slots[idx] = item
                    return f"slot_{idx}"
        if self.used_bag_slots < MAX_BAG_WEAPONS:
            self.bag.append(item)
            return "bag"
        return "full"

    def swap_slot(self, slot_idx: int) -> Optional[WeaponItem]:
        if slot_idx not in (0, 1):
            return None
        if self.slots[slot_idx] is None:
            return None
        self.active_slot = slot_idx
        return self.slots[slot_idx]

    def equip_from_bag(self, bag_idx: int, slot_idx: Optional[int] = None) -> bool:
        if not (0 <= bag_idx < len(self.bag)):
            return False
        target = self.active_slot if slot_idx is None else (0 if slot_idx == 0 else 1)
        new_item = self.bag.pop(bag_idx)
        old_item = self.slots[target]
        self.slots[target] = new_item
        if old_item is not None:
            self.bag.append(old_item)
        return True

    def drop_from_bag(self, bag_idx: int) -> Optional[WeaponItem]:
        if 0 <= bag_idx < len(self.bag):
            return self.bag.pop(bag_idx)
        return None

    def drop_active_weapon(self) -> Optional[WeaponItem]:
        cur = self.slots[self.active_slot]
        self.slots[self.active_slot] = None
        return cur


@dataclass(frozen=True)
class TowerBossSpec:
    tower_floor: int
    theme_floor_id: int       # 0..7 rotating across 8 architectural environments
    boss_name: str
    archetype_tag: str
    ai_preset: str
    boss_hero_id: str
    boss_weapon_id: str
    boss_rarity: str
    boss_hp: float
    boss_aegis: float
    boss_dmg_mult: float
    vision_range: float
    affix_label: str = ""
    req_level: int = 1
    is_milestone: bool = False


_BOSS_TEMPLATES: Tuple[Tuple[str, str, str, str, str, float], ...] = (
    # (name, archetype_tag, ai_preset, hero_id, weapon_id, vision_range)
    ("铁竹武师", "近战蓝蓄", "blue_gamble", "ji_canghai", "hengdao", 410.0),
    ("白影护法", "闯步狂压", "white_rush", "ning_hongye", "fist_blade", 430.0),
    ("玄冥宗师", "防反控场", "parry_turtle", "gu_qinghan", "spear", 440.0),
    ("青霜刺客", "寒霜封禁", "feint_master", "gu_qinghan", "hengdao", 450.0),
    ("赤焰炮手", "远程火球", "balanced", "ji_canghai", "spear", 470.0),
    ("蛇瞳执事", "锁链封印", "ppo", "ning_hongye", "hengdao", 460.0),
    ("霜渊守卫", "冰茧反制", "parry_turtle", "gu_qinghan", "fist_blade", 445.0),
    ("熔炉督军", "灼烧重兵", "blue_gamble", "ji_canghai", "spear", 465.0),
)

_AFFIXES: Tuple[Tuple[str, float, float, float], ...] = (
    # (label, hp_mult, aegis_mult, dmg_mult)
    ("狂暴·攻+12%", 1.00, 1.00, 1.12),
    ("铁壁·罡+25%", 1.04, 1.25, 1.00),
    ("巨灵·血+18%", 1.18, 1.05, 1.04),
    ("嗜血·攻+18%", 1.06, 1.08, 1.18),
)


def build_tower_floor_boss(
    tower_floor: int,
    counter_plan: Optional[BossCounterPlan] = None,
) -> TowerBossSpec:
    """Generate an escalating Boss for ANY floor `1..∞` cycling 8 environments."""
    fl = max(1, int(tower_floor))
    theme_id = (fl - 1) % NUM_FLOORS
    tpl_idx = (fl - 1) % len(_BOSS_TEMPLATES)
    cycle = (fl - 1) // len(_BOSS_TEMPLATES)
    name, arch, preset, hero_id, wp_id, vis = _BOSS_TEMPLATES[tpl_idx]

    # Starting on Floor 4+, bosses actively adopt the counter-plan learned from player habits!
    if counter_plan is not None and counter_plan.rounds_trained >= 2 and fl >= 4:
        if fl % 2 == 0:
            hero_id = counter_plan.recommended_hero
        wp_id = counter_plan.recommended_weapon

    # Rarity escalates smoothly across the 6 Naraka tiers (white -> red)
    if fl <= 1:
        rarity = "white"
    elif fl <= 3:
        rarity = "green"
    elif fl <= 5:
        rarity = "blue"
    elif fl <= 8:
        rarity = "purple"
    elif fl <= 12:
        rarity = "gold"
    else:
        rarity = "red"

    # Rebalanced infinite-tower curve so Floor 20+ bosses stay fair (no absurd 1-shot sponges!)
    req_level = max(1, 1 + int((fl - 1) * 0.85))
    base_hp = 760.0 + (fl - 1) * 58.0
    base_aegis = 200.0 + (fl - 1) * 22.0
    dmg_mult = min(2.15, 1.0 + max(0, fl - 2) * 0.022)
    affix_label = ""
    if fl >= 7:
        aff = _AFFIXES[(fl + cycle) % len(_AFFIXES)]
        affix_label = aff[0]
        base_hp *= aff[1]
        base_aegis *= aff[2]
        dmg_mult *= aff[3]
    if cycle > 0:
        name = f"{name}·{cycle + 1}重"

    is_milestone = (fl % 10 == 0)
    if is_milestone:
        base_hp *= 1.16
        base_aegis *= 1.18
        dmg_mult *= 1.06
        affix_label = f"十层大关 · {affix_label}" if affix_label else "十层大关 · 丰厚重宝"
        if rarity in ("white", "green", "blue"):
            rarity = "purple"
        elif rarity == "purple":
            rarity = "gold"
        elif rarity == "gold":
            rarity = "red"

    return TowerBossSpec(
        tower_floor=fl,
        theme_floor_id=theme_id,
        boss_name=name,
        archetype_tag=arch,
        ai_preset=preset,
        boss_hero_id=hero_id,
        boss_weapon_id=wp_id,
        boss_rarity=rarity,
        boss_hp=round(base_hp, 0),
        boss_aegis=round(base_aegis, 0),
        boss_dmg_mult=round(min(2.35, dmg_mult), 3),
        vision_range=min(500.0, vis + cycle * 15.0),
        affix_label=affix_label,
        req_level=req_level,
        is_milestone=is_milestone,
    )


def roll_boss_loot(tower_floor: int, rng: Optional[random.Random] = None) -> Tuple[str, str, int, int]:
    """Return (drop_weapon_id, drop_rarity, heal_pills, grapple_spools) after Boss defeat."""
    rr = rng or random
    is_ms = (max(1, int(tower_floor)) % 10 == 0)
    w_id = rr.choice(WEAPON_CATALOG).weapon_id
    rar = roll_tower_rarity(tower_floor, rr, is_milestone=is_ms)
    if is_ms:
        pills = 2 if rr.random() < 0.70 else 3
        spools = 3
    else:
        pills = 1 if rr.random() < 0.72 else 2
        spools = 2 if rr.random() < 0.75 else 3
    return (w_id, rar, pills, spools)


def roll_boss_extra_loot(tower_floor: int, rng: Optional[random.Random] = None) -> Dict[str, object]:
    """Return v7.0 extra drops: armor_rarity (guaranteed on milestone 10/20/30!), powders & XP mult."""
    rr = rng or random
    fl = max(1, int(tower_floor))
    is_ms = (fl % 10 == 0)
    armor_rarity: Optional[str] = None
    if is_ms or rr.random() < 0.45:
        armor_rarity = roll_tower_rarity(fl, rr, is_milestone=is_ms)
    powders = 2 if (is_ms or rr.random() < 0.35) else 1
    return {
        "armor_rarity": armor_rarity,
        "armor_powders": powders,
        "is_milestone": is_ms,
        "xp_mult": 2.5 if is_ms else 1.0,
    }
