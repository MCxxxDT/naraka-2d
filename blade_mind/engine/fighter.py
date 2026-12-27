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
from blade_mind.core.types import FighterSnapshot, FighterState, GrappleSnapshot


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
    ) -> None:
        self.souljades = list(souljades)
        self.x = x
        self.y = y
        self.vx = 0.0
        self.vy = 0.0
        self.facing = facing
        self.floor = int(floor)
        self.in_stealth = False
        self.floor_cd = 0

        self.max_hp = float(max_hp)
        self.hp = float(max_hp)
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
        self.grapple_charges = self.grapple_max_charges
        self.grapple_recharge_ticks = 0
        self.break_cd = 0
        self.awakened_ticks = 0
        self.hitstun_ticks = 0
        self.disarm_ticks = 0
        self.can_execute_ticks = 0
        self.iframe_ticks = 0
        self.stamina_regen_pause_ticks = 0

        self.heal_charges = min(
            HEAL_MAX_CHARGES + (1 if self.has_jade("qingnang") else 0),
            HEAL_START_CHARGES + (2 if self.has_jade("qingnang") else 0),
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
        return AWAKEN_SPEED_MULT if self.awakened_ticks > 0 else 1.0

    @property
    def dmg_mult(self) -> float:
        m = AWAKEN_DMG_MULT if self.awakened_ticks > 0 else 1.0
        if self.shrine_ticks > 0:
            m *= BLADE_SHRINE_DMG_MULT
        if self.post_grapple_blue_ticks > 0 or self.post_grapple_buff_active:
            m *= 1.25
        return m

    @property
    def stamina_regen_mult(self) -> float:
        m = AWAKEN_STAMINA_REGEN_MULT if self.awakened_ticks > 0 else 1.0
        if self.shrine_ticks > 0:
            m *= BLADE_SHRINE_STAMINA_MULT
        return m

    @property
    def dodge_cost(self) -> float:
        c = DODGE_STAMINA_COST * (AWAKEN_DODGE_COST_MULT if self.awakened_ticks > 0 else 1.0)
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

    def apply_damage(self, amount: float) -> float:
        if amount <= 0.0 or self.hp <= 0.0:
            return 0.0
        prev = self.hp
        self.hp = max(0.0, self.hp - amount)
        return prev - self.hp

    def heal(self, amount: float) -> float:
        if amount <= 0.0 or self.hp <= 0.0:
            return 0.0
        prev = self.hp
        self.hp = min(self.max_hp, self.hp + amount)
        return self.hp - prev

    def current_attack_spec(self) -> Optional[AttackSpec]:
        st = self.state
        if st == FighterState.WHITE_1:
            return WHITE_1
        if st == FighterState.WHITE_2:
            return WHITE_2
        if st == FighterState.WHITE_3:
            if self.has_jade("lianhuan"):
                return AttackSpec(
                    startup=WHITE_3.startup,
                    active=WHITE_3.active,
                    recovery=WHITE_3.recovery,
                    range_px=WHITE_3.range_px,
                    arc_deg=WHITE_3.arc_deg,
                    lunge_speed=WHITE_3.lunge_speed,
                    damage=WHITE_3.damage * 1.30,
                    hitstun=WHITE_3.hitstun,
                    knockback_px=WHITE_3.knockback_px,
                    is_blue=True,
                    stamina_cost=WHITE_3.stamina_cost,
                    aegis_damage=WHITE_3.aegis_damage * 1.30,
                )
            return WHITE_3
        if st == FighterState.BLUE_RELEASE_1:
            return BLUE_1
        if st == FighterState.BLUE_RELEASE_2:
            if self.has_jade("shihun"):
                return AttackSpec(
                    startup=BLUE_2.startup,
                    active=BLUE_2.active,
                    recovery=BLUE_2.recovery,
                    range_px=BLUE_2.range_px + 95.0,
                    arc_deg=BLUE_2.arc_deg,
                    lunge_speed=BLUE_2.lunge_speed,
                    damage=BLUE_2.damage * 1.30,
                    hitstun=BLUE_2.hitstun,
                    knockback_px=BLUE_2.knockback_px + 25.0,
                    is_blue=True,
                    stamina_cost=BLUE_2.stamina_cost,
                    aegis_damage=BLUE_2.aegis_damage * 1.30,
                )
            return BLUE_2
        if st == FighterState.EXECUTION:
            if self.has_jade("jinshi"):
                return AttackSpec(
                    startup=EXECUTION_SPEC.startup,
                    active=EXECUTION_SPEC.active,
                    recovery=EXECUTION_SPEC.recovery,
                    range_px=EXECUTION_SPEC.range_px,
                    arc_deg=EXECUTION_SPEC.arc_deg,
                    lunge_speed=EXECUTION_SPEC.lunge_speed,
                    damage=EXECUTION_SPEC.damage * 1.35,
                    hitstun=EXECUTION_SPEC.hitstun,
                    knockback_px=EXECUTION_SPEC.knockback_px,
                    is_blue=False,
                    aegis_damage=EXECUTION_SPEC.aegis_damage,
                )
            return EXECUTION_SPEC
        return None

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
        )
