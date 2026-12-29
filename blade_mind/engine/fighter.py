"""Mutable v2.0 Fighter entity exporting immutable FighterSnapshot / GrappleSnapshot."""

from __future__ import annotations

from typing import List, Optional, Sequence

from blade_mind.core.config import (
    AWAKEN_DMG_MULT,
    AWAKEN_DODGE_COST_MULT,
    AWAKEN_SPEED_MULT,
    AWAKEN_STAMINA_REGEN_MULT,
    BLADE_SHRINE_DMG_MULT,
    BLADE_SHRINE_STAMINA_MULT,
    BLUE_1,
    BLUE_2,
    BLUE_ARMOR_CHIP_RATIO,
    DODGE_IFRAME_TICKS,
    DODGE_STAMINA_COST,
    EXECUTION_SPEC,
    GRAPPLE_MAX_CHARGES,
    HEAL_DURATION_TICKS,
    HEAL_MAX_CHARGES,
    HEAL_START_CHARGES,
    MAX_HP,
    MAX_RAGE,
    MAX_STAMINA,
    WHITE_1,
    WHITE_2,
    WHITE_3,
    AttackSpec,
)
from blade_mind.core.heroes import DEFAULT_HERO_ID, get_hero_spec
from blade_mind.core.types import FighterSnapshot, FighterState, GrappleSnapshot
from blade_mind.core.weapons import (
    DEFAULT_RARITY_ID,
    DEFAULT_WEAPON_ID,
    UNARMED_SPEC,
    get_rarity_spec,
    get_weapon_spec,
)


class Fighter:
    """Mutable simulation state for one katana fighter inside CombatEngine."""

    def __init__(self, fighter_id: int) -> None:
        self.fighter_id: int = fighter_id
        self.x: float = 0.0
        self.y: float = 0.0
        self.vx: float = 0.0
        self.vy: float = 0.0
        self.facing: float = 0.0
        self.floor: int = 0
        self.in_stealth: bool = False
        self.floor_cd: int = 0

        self.hp: float = MAX_HP
        self.max_hp: float = MAX_HP
        self.stamina: float = MAX_STAMINA
        self.max_stamina: float = MAX_STAMINA
        self.rage: float = 0.0
        self.max_rage: float = MAX_RAGE

        self.state: FighterState = FighterState.IDLE
        self.state_tick: int = 0
        self.state_duration: int = 0
        self.charge_ticks: int = 0
        self.charge_tier: int = 0
        self.combo_step: int = 0

        self.grapple_cd: int = 0
        self.grapple_charges: int = GRAPPLE_MAX_CHARGES
        self.grapple_recharge_ticks: int = 0
        self.break_cd: int = 0
        self.awakened_ticks: int = 0
        self.hitstun_ticks: int = 0
        self.disarm_ticks: int = 0
        self.can_execute_ticks: int = 0
        self.iframe_ticks: int = 0
        self.stamina_regen_pause_ticks: int = 0

        # Healing pill (C)
        self.heal_charges: int = HEAL_START_CHARGES
        self.heal_ticks: int = 0
        self.heal_duration: int = HEAL_DURATION_TICKS

        # Showdown Aegis shield & Souljades
        self.aegis: float = 0.0
        self.max_aegis: float = 0.0
        self.aegis_broken_ticks: int = 0
        self.post_grapple_blue_ticks: int = 0
        self.post_grapple_buff_active: bool = False
        self.shrine_ticks: int = 0
        self.souljades: List[str] = []
        # v3.0 hero / weapon / combat statuses & level multipliers
        self.hero_id: str = DEFAULT_HERO_ID
        self.weapon_id: str = DEFAULT_WEAPON_ID
        self.chill_ticks: int = 0
        self.burn_ticks: int = 0
        self.silence_ticks: int = 0
        self.chuangbu_cd: int = 0
        self.chuangbu_was_charging: bool = False
        self.multi_hits_done: int = 0
        self.base_dmg_mult: float = 1.0
        # v3.2 hero signature mechanics
        self.ice_block_ticks: int = 0
        self.ice_dash_charges: int = 0
        self.frozen_ticks: int = 0
        self.tether_ticks: int = 0
        self.tether_broken_ticks: int = 0
        # v4.0 disarm drop, unarmed combat & 6-tier weapon rarity
        self.is_unarmed: bool = False
        self.weapon_rarity: str = DEFAULT_RARITY_ID
        self.active_slot: int = 0
        self.attack_variant: str = "h"
        # v7.0 Naraka 6-tier armor shield (0.0 in classic Duel / RL so obs unchanged!)
        self.armor: float = 0.0
        self.max_armor: float = 0.0
        self.armor_rarity: str = "none"

        self.parry_active: bool = False
        self.parry_recovery: bool = False
        self.parry_succeeded: bool = False
        self.blue_armor: bool = False
        self.has_hit_current_swing: bool = False
        self.aoe_triggered: bool = False

        # Feint-bait tracking
        self.last_cancel_tick: int = -10_000
        self.last_cancel_bait_awarded: bool = True
        self.last_parry_start_tick: int = -10_000
        self.last_parry_bait_awarded: bool = True

        # Active grapple rope state
        self.grapple_active: bool = False
        self.grapple_kind: str = "none"
        self.grapple_dir_x: float = 1.0
        self.grapple_dir_y: float = 0.0
        self.grapple_origin_x: float = 0.0
        self.grapple_origin_y: float = 0.0
        self.grapple_tip_x: float = 0.0
        self.grapple_tip_y: float = 0.0
        self.grapple_target_x: float = 0.0
        self.grapple_target_y: float = 0.0
        self.grapple_max_dist: float = 360.0
        self.grapple_pillar_idx: int = -1
        self.grapple_retract_ticks: int = 0

        # Move / dodge direction cache
        self.dodge_dir_x: float = 1.0
        self.dodge_dir_y: float = 0.0

    def has_jade(self, jade_id: str) -> bool:
        return jade_id in self.souljades

    def reset_for_round(
        self,
        x: float,
        y: float,
        facing: float,
        floor: int = 0,
        max_hp: float = MAX_HP,
        max_aegis: float = 0.0,
        souljades: Sequence[str] = (),
        hero_id: str = DEFAULT_HERO_ID,
        weapon_id: str = DEFAULT_WEAPON_ID,
        base_dmg_mult: float = 1.0,
        weapon_rarity: str = DEFAULT_RARITY_ID,
        start_hp: Optional[float] = None,
        start_heal_charges: Optional[int] = None,
        start_grapple_charges: Optional[int] = None,
        active_slot: int = 0,
    ) -> None:
        self.souljades = list(souljades)
        self.hero_id = hero_id or DEFAULT_HERO_ID
        self.weapon_id = weapon_id or DEFAULT_WEAPON_ID
        self.is_unarmed = self.weapon_id == "unarmed"
        self.weapon_rarity = weapon_rarity or DEFAULT_RARITY_ID
        self.active_slot = int(active_slot)
        self.attack_variant = "h"
        self.armor = 0.0
        self.max_armor = 0.0
        self.armor_rarity = "none"
        self.base_dmg_mult = float(base_dmg_mult)
        self.chill_ticks = 0
        self.burn_ticks = 0
        self.silence_ticks = 0
        self.chuangbu_cd = 0
        self.chuangbu_was_charging = False
        self.multi_hits_done = 0
        self.ice_block_ticks = 0
        self.ice_dash_charges = 0
        self.frozen_ticks = 0
        self.tether_ticks = 0
        self.tether_broken_ticks = 0
        self.x = x
        self.y = y
        self.vx = 0.0
        self.vy = 0.0
        self.facing = facing
        self.floor = int(floor)
        self.in_stealth = False
        self.floor_cd = 0

        self.max_hp = float(max_hp)
        self.hp = float(max_hp) if start_hp is None else max(1.0, min(float(max_hp), float(start_hp)))
        self.stamina = MAX_STAMINA
        self.max_stamina = MAX_STAMINA
        self.rage = 0.0
        self.max_rage = MAX_RAGE

        self.state = FighterState.IDLE
        self.state_tick = 0
        self.state_duration = 0
        self.charge_ticks = 0
        self.charge_tier = 0
        self.combo_step = 0

        self.grapple_cd = 0
        self.grapple_charges = (
            self.grapple_max_charges
            if start_grapple_charges is None
            else max(0, min(self.grapple_max_charges + 2, int(start_grapple_charges)))
        )
        self.grapple_recharge_ticks = 0
        self.break_cd = 0
        self.awakened_ticks = 0
        self.hitstun_ticks = 0
        self.disarm_ticks = 0
        self.can_execute_ticks = 0
        self.iframe_ticks = 0
        self.stamina_regen_pause_ticks = 0

        self.heal_charges = (
            min(
                HEAL_MAX_CHARGES + (1 if self.has_jade("qingnang") else 0),
                HEAL_START_CHARGES + (2 if self.has_jade("qingnang") else 0),
            )
            if start_heal_charges is None
            else max(0, min(6, int(start_heal_charges)))
        )
        self.heal_ticks = 0
        self.heal_duration = (
            HEAL_DURATION_TICKS // 2 if self.has_jade("qingnang") else HEAL_DURATION_TICKS
        )

        self.max_aegis = float(max_aegis)
        self.aegis = float(max_aegis)
        self.aegis_broken_ticks = 0
        self.post_grapple_blue_ticks = 0
        self.post_grapple_buff_active = False
        self.shrine_ticks = 0

        self.parry_active = False
        self.parry_recovery = False
        self.parry_succeeded = False
        self.blue_armor = False
        self.has_hit_current_swing = False
        self.aoe_triggered = False

        self.last_cancel_tick = -10_000
        self.last_cancel_bait_awarded = True
        self.last_parry_start_tick = -10_000
        self.last_parry_bait_awarded = True
        self.clear_grapple()

    def clear_grapple(self) -> None:
        self.grapple_active = False
        self.grapple_kind = "none"
        self.grapple_pillar_idx = -1
        self.grapple_retract_ticks = 0

    @property
    def grapple_max_charges(self) -> int:
        return GRAPPLE_MAX_CHARGES + (1 if self.has_jade("pojun") else 0)

    @property
    def blue_armor_chip_ratio(self) -> float:
        return 0.18 if self.has_jade("jingang") else BLUE_ARMOR_CHIP_RATIO

    @property
    def speed_mult(self) -> float:
        hs = get_hero_spec(self.hero_id)
        m = hs.v_speed_mult if self.awakened_ticks > 0 else 1.0
        if self.chill_ticks > 0:
            m *= 0.58
        return m

    @property
    def dmg_mult(self) -> float:
        hs = get_hero_spec(self.hero_id)
        m = self.base_dmg_mult * (hs.v_dmg_mult if self.awakened_ticks > 0 else 1.0)
        if not self.is_unarmed:
            m *= get_rarity_spec(self.weapon_rarity).dmg_mult
        if self.shrine_ticks > 0:
            m *= BLADE_SHRINE_DMG_MULT
        if self.post_grapple_blue_ticks > 0 or self.post_grapple_buff_active:
            m *= 1.25
        return m

    @property
    def stamina_regen_mult(self) -> float:
        hs = get_hero_spec(self.hero_id)
        m = hs.v_stamina_regen_mult if self.awakened_ticks > 0 else 1.0
        if self.shrine_ticks > 0:
            m *= BLADE_SHRINE_STAMINA_MULT
        if self.chill_ticks > 0:
            m *= 0.68
        if self.silence_ticks > 0:
            m *= 0.55
        return m

    @property
    def dodge_cost(self) -> float:
        hs = get_hero_spec(self.hero_id)
        c = DODGE_STAMINA_COST * (hs.v_dodge_cost_mult if self.awakened_ticks > 0 else 1.0)
        if self.has_jade("youming"):
            c *= 0.60
        return c

    @property
    def dodge_iframes(self) -> int:
        return DODGE_IFRAME_TICKS + (4 if self.has_jade("youming") else 0)

    def add_rage(self, amount: float) -> None:
        if self.awakened_ticks > 0:
            return
        mult = 1.50 if self.has_jade("fentian") else 1.0
        self.rage = min(self.max_rage, self.rage + max(0.0, amount * mult))

    def apply_damage(self, amount: float, pierce_armor: bool = False) -> float:
        if amount <= 0.0 or (self.hp <= 0.0 and self.armor <= 0.0):
            return 0.0
        rem = float(amount)
        absorbed = 0.0
        if (not pierce_armor) and self.armor > 0.0:
            absorbed = min(self.armor, rem)
            self.armor = max(0.0, self.armor - absorbed)
            rem -= absorbed
        prev = self.hp
        self.hp = max(0.0, self.hp - rem)
        return absorbed + (prev - self.hp)

    def heal(self, amount: float) -> float:
        if amount <= 0.0 or self.hp <= 0.0:
            return 0.0
        prev = self.hp
        self.hp = min(self.max_hp, self.hp + amount)
        return self.hp - prev

    def current_attack_spec(self) -> Optional[AttackSpec]:
        ws = UNARMED_SPEC if self.is_unarmed else get_weapon_spec(self.weapon_id)
        rar_aegis = 1.0 if self.is_unarmed else get_rarity_spec(self.weapon_rarity).aegis_mult
        st = self.state
        if st == FighterState.WHITE_1:
            sp = ws.white_1
        elif st == FighterState.WHITE_2:
            sp = ws.white_2
        elif st == FighterState.WHITE_3:
            sp = ws.white_3
            if self.has_jade("lianhuan") and not self.is_unarmed:
                return AttackSpec(
                    startup=sp.startup, active=sp.active, recovery=sp.recovery,
                    range_px=sp.range_px, arc_deg=sp.arc_deg, lunge_speed=sp.lunge_speed,
                    damage=sp.damage * 1.30, hitstun=sp.hitstun, knockback_px=sp.knockback_px,
                    is_blue=sp.is_blue, stamina_cost=sp.stamina_cost, aegis_damage=sp.aegis_damage * 1.30 * rar_aegis,
                )
        elif st == FighterState.BLUE_RELEASE_1:
            sp = ws.blue_1
        elif st == FighterState.BLUE_RELEASE_2:
            sp = ws.blue_2
            if self.has_jade("shihun") and not self.is_unarmed:
                return AttackSpec(
                    startup=sp.startup, active=sp.active, recovery=sp.recovery,
                    range_px=sp.range_px + 95.0, arc_deg=sp.arc_deg, lunge_speed=sp.lunge_speed,
                    damage=sp.damage * 1.30, hitstun=sp.hitstun, knockback_px=sp.knockback_px + 25.0,
                    is_blue=sp.is_blue, stamina_cost=sp.stamina_cost, aegis_damage=sp.aegis_damage * 1.30 * rar_aegis,
                )
        elif st == FighterState.EXECUTION:
            sp = ws.execution
            if self.has_jade("jinshi") and not self.is_unarmed:
                return AttackSpec(
                    startup=sp.startup, active=sp.active, recovery=sp.recovery,
                    range_px=sp.range_px, arc_deg=sp.arc_deg, lunge_speed=sp.lunge_speed,
                    damage=sp.damage * 1.35, hitstun=sp.hitstun, knockback_px=sp.knockback_px,
                    is_blue=False, aegis_damage=sp.aegis_damage * rar_aegis,
                )
        else:
            return None
        # v4.2 Authentic Naraka RMB Vertical Heavy (`纵击`): narrower, longer, stronger Aegis break!
        if (
            self.attack_variant == "v"
            and not self.is_unarmed
            and st in (
                FighterState.WHITE_1,
                FighterState.WHITE_2,
                FighterState.WHITE_3,
                FighterState.BLUE_RELEASE_1,
                FighterState.BLUE_RELEASE_2,
            )
        ):
            return AttackSpec(
                startup=sp.startup, active=sp.active, recovery=sp.recovery,
                range_px=sp.range_px * 1.20,
                arc_deg=max(32.0, sp.arc_deg * 0.68),
                lunge_speed=sp.lunge_speed * 1.16,
                damage=sp.damage * 1.18,
                hitstun=sp.hitstun + 2,
                knockback_px=sp.knockback_px * 1.18,
                is_blue=sp.is_blue,
                stamina_cost=sp.stamina_cost,
                aegis_damage=sp.aegis_damage * 1.28 * rar_aegis,
                cancel_start=sp.cancel_start,
                cancel_end=sp.cancel_end,
            )
        if abs(rar_aegis - 1.0) > 1e-4:
            return AttackSpec(
                startup=sp.startup, active=sp.active, recovery=sp.recovery,
                range_px=sp.range_px, arc_deg=sp.arc_deg, lunge_speed=sp.lunge_speed,
                damage=sp.damage, hitstun=sp.hitstun, knockback_px=sp.knockback_px,
                is_blue=sp.is_blue, stamina_cost=sp.stamina_cost, aegis_damage=sp.aegis_damage * rar_aegis,
                cancel_start=sp.cancel_start, cancel_end=sp.cancel_end,
            )
        return sp

    def is_attacking_white(self) -> bool:
        return self.state in (FighterState.WHITE_1, FighterState.WHITE_2)

    def is_attacking_blue(self) -> bool:
        return self.state in (
            FighterState.WHITE_3,
            FighterState.BLUE_RELEASE_1,
            FighterState.BLUE_RELEASE_2,
        )

    def is_active_attack_frame(self) -> bool:
        spec = self.current_attack_spec()
        if spec is None:
            return False
        return spec.startup <= self.state_tick < (spec.startup + spec.active)

    def snapshot(self) -> FighterSnapshot:
        return FighterSnapshot(
            fighter_id=self.fighter_id,
            x=self.x,
            y=self.y,
            vx=self.vx,
            vy=self.vy,
            facing=self.facing,
            hp=self.hp,
            max_hp=self.max_hp,
            stamina=self.stamina,
            max_stamina=self.max_stamina,
            rage=self.rage,
            max_rage=self.max_rage,
            state=self.state,
            state_tick=self.state_tick,
            state_duration=self.state_duration,
            charge_ticks=self.charge_ticks,
            charge_tier=self.charge_tier,
            combo_step=self.combo_step,
            grapple_cd=self.grapple_cd,
            break_cd=self.break_cd,
            awakened_ticks=self.awakened_ticks,
            hitstun_ticks=self.hitstun_ticks,
            disarm_ticks=self.disarm_ticks,
            can_execute_ticks=self.can_execute_ticks,
            iframe_ticks=self.iframe_ticks,
            parry_active=self.parry_active,
            parry_recovery=self.parry_recovery,
            blue_armor=self.blue_armor,
            has_hit_current_swing=self.has_hit_current_swing,
            grapple=GrappleSnapshot(
                active=self.grapple_active,
                kind=self.grapple_kind,
                start_x=self.x,
                start_y=self.y,
                tip_x=self.grapple_tip_x,
                tip_y=self.grapple_tip_y,
                pillar_idx=self.grapple_pillar_idx,
            ),
            floor=self.floor,
            in_stealth=self.in_stealth,
            grapple_charges=self.grapple_charges,
            grapple_recharge_ticks=self.grapple_recharge_ticks,
            heal_charges=self.heal_charges,
            heal_progress=(
                min(1.0, self.heal_ticks / max(1, self.heal_duration))
                if self.state == FighterState.HEALING
                else 0.0
            ),
            aegis=self.aegis,
            max_aegis=self.max_aegis,
            aegis_broken_ticks=self.aegis_broken_ticks,
            floor_cd=self.floor_cd,
            post_grapple_blue_ticks=self.post_grapple_blue_ticks,
            souljades=tuple(self.souljades),
            shrine_ticks=self.shrine_ticks,
            hero_id=self.hero_id,
            weapon_id=self.weapon_id,
            chill_ticks=self.chill_ticks,
            burn_ticks=self.burn_ticks,
            silence_ticks=self.silence_ticks,
            chuangbu_cd=self.chuangbu_cd,
            chuangbu_was_charging=self.chuangbu_was_charging,
            ice_block_ticks=self.ice_block_ticks,
            ice_dash_charges=self.ice_dash_charges,
            frozen_ticks=self.frozen_ticks,
            tether_ticks=self.tether_ticks,
            tether_broken_ticks=self.tether_broken_ticks,
            is_unarmed=self.is_unarmed,
            weapon_rarity=self.weapon_rarity,
            active_slot=self.active_slot,
            attack_variant=self.attack_variant,
            armor=self.armor,
            max_armor=self.max_armor,
            armor_rarity=self.armor_rarity,
        )
