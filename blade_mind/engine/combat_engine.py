"""v2.0 Headless 60Hz True-Naraka Combat Engine + 4-Floor Sunset Pavilion (zero pygame!)."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from blade_mind.core.config import (
    AEGIS_BREAK_STUN_TICKS,
    AEGIS_BROKEN_DMG_MULT,
    AWAKEN_DURATION_TICKS,
    BAMBOO_REVEAL_DIST,
    BLADE_SHRINE_DURATION_TICKS,
    BLADE_SHRINE_RADIUS,
    BLADE_SHRINE_RESPAWN_TICKS,
    BLUE_1,
    BLUE_2,
    BLUE_ARMOR_CHIP_RATIO,
    BO3_WINS_NEEDED,
    BREAK_ACTIVE_TICKS,
    BREAK_COOLDOWN_TICKS,
    BREAK_DAMAGE,
    BREAK_HITSTUN_TICKS,
    BREAK_KNOCKBACK_PX,
    BREAK_RADIUS,
    BREAK_RECOVERY_TICKS,
    BREAK_STARTUP_TICKS,
    CHARGE_ARMOR_TICKS,
    CHARGE_MAX_HOLD_TICKS,
    CHARGE_MOVE_SPEED,
    CHARGE_TIER1_TICKS,
    CHARGE_TIER2_TICKS,
    CLASH_HITSTOP_TICKS,
    DISARM_DURATION_TICKS,
    DODGE_SPEED,
    DODGE_TOTAL_TICKS,
    DT,
    EXECUTION_SPEC,
    EXECUTION_TRIGGER_RANGE,
    EXECUTION_WINDOW_TICKS,
    FEINT_BAIT_WINDOW_TICKS,
    FIGHTER_RADIUS,
    FLOOR_TRANSITION_COOLDOWN_TICKS,
    GRAPPLE_COOLDOWN_TICKS,
    GRAPPLE_MAX_CHARGES,
    GRAPPLE_MAX_RANGE,
    GRAPPLE_MISS_COOLDOWN_TICKS,
    GRAPPLE_PROJECTILE_SPEED,
    GRAPPLE_PULL_SPEED,
    GRAPPLE_RECHARGE_TICKS,
    GRAPPLE_RETRACT_TICKS,
    GRAPPLE_STRIKE_DAMAGE,
    GRAPPLE_STRIKE_HITSTUN,
    GRAPPLE_TARGET_STUN_TICKS,
    HEAL_AMOUNT,
    HEAL_MAX_CHARGES,
    HEAL_MOVE_SPEED,
    HEAVY_HITSTOP_TICKS,
    INTERACT_RADIUS_PX,
    MAX_DELAY_BUFFER_TICKS,
    MAX_HP,
    MAX_RAGE,
    MOVE_SPEED,
    PARRY_ACTIVE_TICKS,
    PARRY_AEGIS_SHATTER,
    PARRY_ARC_DEG,
    PARRY_HITSTOP_TICKS,
    PARRY_STAMINA_COST,
    PARRY_STARTUP_TICKS,
    PARRY_TOTAL_TICKS,
    RAGE_ON_BEING_PARRIED,
    RAGE_ON_CLASH,
    RAGE_ON_DEAL_DMG_RATIO,
    RAGE_ON_PARRY_SUCCESS,
    RAGE_ON_TAKE_DMG_RATIO,
    ROUND_END_BANNER_TICKS,
    ROUND_TIME_LIMIT_TICKS,
    SOUL_BLOOM_HEAL,
    SOUL_BLOOM_RADIUS,
    SOUL_BLOOM_RESPAWN_TICKS,
    SPAWN_FACINGS,
    SPAWN_POSITIONS,
    STAMINA_REGEN_PAUSE_TICKS,
    STAMINA_REGEN_PER_SEC,
    TICK_RATE,
    ULT_ACTIVE_TICKS,
    ULT_DAMAGE,
    ULT_HITSTUN_TICKS,
    ULT_KNOCKBACK_PX,
    ULT_RADIUS,
    ULT_RECOVERY_TICKS,
    ULT_STARTUP_TICKS,
    WHITE_1,
    WHITE_2,
    WHITE_3,
    AttackSpec,
)
from blade_mind.core.delay_buffer import DelayBuffer
from blade_mind.core.features import (
    relative_move_to_world,
    segment_circle_intersects,
    select_best_escape_pillar,
)
from blade_mind.core.types import (
    ActionCommand,
    ArenaSnapshot,
    BladeShrineSnapshot,
    CombatAction,
    CombatEvent,
    EventType,
    FighterState,
    GroundDropSnapshot,
    MoveDir,
    ProjectileSnapshot,
    RoundStats,
    SoulBloomSnapshot,
)
from blade_mind.core.heroes import DEFAULT_HERO_ID, get_hero_spec
from blade_mind.core.weapons import (
    DEFAULT_RARITY_ID,
    DEFAULT_WEAPON_ID,
    get_weapon_display_name,
    get_weapon_spec,
)
from blade_mind.core.world_map import (
    FLOOR_LAYOUTS,
    clamp_to_floor,
    floor_los_blocked,
    get_floor_layout,
    is_in_bamboo,
    push_circle_out_of_rect,
    segment_intersects_rect,
)
from blade_mind.engine.fighter import Fighter

_KEY_MOMENT_LIMIT = 12


@dataclass
class _SoulBloomState:
    floor: int
    x: float
    y: float
    active: bool = True
    respawn_ticks: int = 0

    def snapshot(self) -> SoulBloomSnapshot:
        return SoulBloomSnapshot(
            floor=self.floor,
            x=self.x,
            y=self.y,
            active=self.active,
            respawn_ticks=self.respawn_ticks,
        )


@dataclass
class _BladeShrineState:
    floor: int
    x: float
    y: float
    active: bool = True
    respawn_ticks: int = 0

    def snapshot(self) -> BladeShrineSnapshot:
        return BladeShrineSnapshot(
            floor=self.floor,
            x=self.x,
            y=self.y,
            active=self.active,
            respawn_ticks=self.respawn_ticks,
        )


@dataclass
class _ProjectileState:
    proj_id: int
    owner_id: int
    kind: str
    floor: int
    x: float
    y: float
    vx: float
    vy: float
    radius: float
    life_ticks: int
    max_life: int
    facing: float
    damage: float
    knockback_px: float
    burn_ticks: int = 0
    silence_ticks: int = 0
    hit_done: bool = False

    def snapshot(self) -> ProjectileSnapshot:
        return ProjectileSnapshot(
            proj_id=self.proj_id,
            owner_id=self.owner_id,
            kind=self.kind,
            floor=self.floor,
            x=self.x,
            y=self.y,
            vx=self.vx,
            vy=self.vy,
            radius=self.radius,
            life_ticks=self.life_ticks,
            max_life=self.max_life,
            facing=self.facing,
        )


@dataclass
class _GroundDropState:
    drop_id: int
    kind: str
    floor: int
    x: float
    y: float
    weapon_id: str = ""
    rarity: str = "white"
    amount: int = 1
    owner_id: int = -1
    label: str = ""

    def snapshot(self) -> GroundDropSnapshot:
        return GroundDropSnapshot(
            drop_id=self.drop_id,
            kind=self.kind,
            floor=self.floor,
            x=self.x,
            y=self.y,
            weapon_id=self.weapon_id,
            rarity=self.rarity,
            amount=self.amount,
            owner_id=self.owner_id,
            label=self.label,
        )


def _angle_diff(a: float, b: float) -> float:
    return (a - b + math.pi) % (2.0 * math.pi) - math.pi


def _fighter_name(fighter_id: int) -> str:
    return "青衫客(P1)" if fighter_id == 0 else "绛袍客(P2)"


class CombatEngine:
    """Deterministic 60Hz Naraka-style katana simulation with 4-floor Sunset Pavilion."""

    def __init__(
        self,
        max_delay_ticks: int = MAX_DELAY_BUFFER_TICKS,
        seed: Optional[int] = None,
    ) -> None:
        self.fighters: Tuple[Fighter, Fighter] = (Fighter(0), Fighter(1))
        self.delay_buffer: DelayBuffer = DelayBuffer(max_ticks=max_delay_ticks)

        self._rng: random.Random = random.Random(seed)
        self.seed: Optional[int] = seed
        self.single_round: bool = False
        self.multi_floor_enabled: bool = True
        self._start_floor: int = 0
        self._p1_souljades: Tuple[str, ...] = ()
        self._boss_aegis: float = 0.0
        self._boss_hp: float = MAX_HP
        self._max_unlocked_floor: int = len(FLOOR_LAYOUTS) - 1
        self._p1_hero_id: str = DEFAULT_HERO_ID
        self._p1_weapon_id: str = DEFAULT_WEAPON_ID
        self._p1_weapon_rarity: str = DEFAULT_RARITY_ID
        self._p2_hero_id: str = "ji_canghai"
        self._p2_weapon_id: str = DEFAULT_WEAPON_ID
        self._p2_weapon_rarity: str = DEFAULT_RARITY_ID
        self._p1_max_hp: float = MAX_HP
        self._p1_start_hp: Optional[float] = None
        self._p1_start_heals: Optional[int] = None
        self._p1_start_grapples: Optional[int] = None
        self._p1_dmg_mult: float = 1.0
        self._p2_dmg_mult: float = 1.0
        self._p2_display_name: str = ""
        self.require_interact_for_portal: bool = False
        self.loot_phase: bool = False
        self.on_pickup_weapon = None  # Optional callback(fighter_id, weapon_id, rarity, replaced_weapon)
        self.on_drop_weapon = None    # Optional callback(fighter_id, weapon_id, rarity)
        self._waters: Tuple = ()
        self._hazards: List[dict] = []
        self._water_flags: List[bool] = [False, False]

        self._blooms: List[_SoulBloomState] = []
        self._shrines: List[_BladeShrineState] = []
        self._projectiles: List[_ProjectileState] = []
        self._ground_drops: List[_GroundDropState] = []
        self._next_proj_id: int = 1
        self._next_drop_id: int = 1

        self.tick: int = 0
        self.round_index: int = 1
        self.scores: List[int] = [0, 0]
        self.time_left_ticks: int = ROUND_TIME_LIMIT_TICKS
        self.hitstop_ticks: int = 0
        self.round_over: bool = False
        self.round_winner: int = -1
        self.round_banner_ticks: int = 0
        self.match_over: bool = False
        self.match_winner: int = -1
        self.stats: RoundStats = RoundStats()

        self.reset(seed=seed, single_round=False)

    def reset(
        self,
        seed: Optional[int] = None,
        single_round: bool = False,
        start_floor: int = 0,
        multi_floor: bool = True,
        p1_souljades: Sequence[str] = (),
        boss_aegis: float = 0.0,
        boss_hp: float = MAX_HP,
        max_unlocked_floor: Optional[int] = None,
        p1_hero: str = DEFAULT_HERO_ID,
        p1_weapon: str = DEFAULT_WEAPON_ID,
        p2_hero: str = "ji_canghai",
        p2_weapon: str = DEFAULT_WEAPON_ID,
        p1_max_hp: float = MAX_HP,
        p1_dmg_mult: float = 1.0,
        p2_dmg_mult: float = 1.0,
        p2_name: str = "",
        p1_weapon_rarity: str = DEFAULT_RARITY_ID,
        p2_weapon_rarity: str = DEFAULT_RARITY_ID,
        p1_start_hp: Optional[float] = None,
        p1_start_heals: Optional[int] = None,
        p1_start_grapples: Optional[int] = None,
        require_interact_for_portal: bool = False,
    ) -> ArenaSnapshot:
        self.seed = seed
        self._rng = random.Random(seed)
        self.single_round = single_round
        self._start_floor = max(0, min(len(FLOOR_LAYOUTS) - 1, int(start_floor)))
        self.multi_floor_enabled = bool(multi_floor)
        self._p1_souljades = tuple(p1_souljades)
        self._boss_aegis = float(boss_aegis)
        self._boss_hp = float(boss_hp)
        self._max_unlocked_floor = (
            len(FLOOR_LAYOUTS) - 1
            if max_unlocked_floor is None
            else max(self._start_floor, min(len(FLOOR_LAYOUTS) - 1, int(max_unlocked_floor)))
        )
        self._p1_hero_id = p1_hero or DEFAULT_HERO_ID
        self._p1_weapon_id = p1_weapon or DEFAULT_WEAPON_ID
        self._p1_weapon_rarity = p1_weapon_rarity or DEFAULT_RARITY_ID
        self._p2_hero_id = p2_hero or "ji_canghai"
        self._p2_weapon_id = p2_weapon or DEFAULT_WEAPON_ID
        self._p2_weapon_rarity = p2_weapon_rarity or DEFAULT_RARITY_ID
        self._p1_max_hp = float(p1_max_hp)
        self._p1_start_hp = p1_start_hp
        self._p1_start_heals = p1_start_heals
        self._p1_start_grapples = p1_start_grapples
        self._p1_dmg_mult = float(p1_dmg_mult)
        self._p2_dmg_mult = float(p2_dmg_mult)
        self._p2_display_name = str(p2_name).strip()
        self.require_interact_for_portal = bool(require_interact_for_portal)

        self.tick = 0
        self.round_index = 1
        self.scores = [0, 0]
        self.match_over = False
        self.match_winner = -1
        self.round_banner_ticks = 0
        self.stats = RoundStats()

        return self._start_round()

    def start_next_round(self) -> ArenaSnapshot:
        if self.match_over:
            return self.get_snapshot()
        self.round_index += 1
        return self._start_round()

    def _init_blooms(self) -> None:
        self._blooms = []
        self._shrines = []
        for fid, layout in FLOOR_LAYOUTS.items():
            if layout.bloom_spawn is not None:
                self._blooms.append(
                    _SoulBloomState(
                        floor=fid,
                        x=layout.bloom_spawn[0],
                        y=layout.bloom_spawn[1],
                        active=True,
                        respawn_ticks=0,
                    )
                )
            if layout.shrine_spawn is not None:
                self._shrines.append(
                    _BladeShrineState(
                        floor=fid,
                        x=layout.shrine_spawn[0],
                        y=layout.shrine_spawn[1],
                        active=True,
                        respawn_ticks=0,
                    )
                )

    def _start_round(self) -> ArenaSnapshot:
        sf = self._start_floor
        layout = get_floor_layout(sf)
        p0, p1 = layout.spawn_p0, layout.spawn_p1

        self.fighters[0].reset_for_round(
            p0[0], p0[1], SPAWN_FACINGS[0], floor=sf,
            max_hp=self._p1_max_hp, max_aegis=0.0, souljades=self._p1_souljades,
            hero_id=self._p1_hero_id, weapon_id=self._p1_weapon_id, base_dmg_mult=self._p1_dmg_mult,
            weapon_rarity=self._p1_weapon_rarity, start_hp=self._p1_start_hp,
            start_heal_charges=self._p1_start_heals, start_grapple_charges=self._p1_start_grapples,
        )
        self.fighters[1].reset_for_round(
            p1[0], p1[1], SPAWN_FACINGS[1], floor=sf,
            max_hp=self._boss_hp, max_aegis=self._boss_aegis,
            hero_id=self._p2_hero_id, weapon_id=self._p2_weapon_id, base_dmg_mult=self._p2_dmg_mult,
            weapon_rarity=self._p2_weapon_rarity,
        )
        self._init_blooms()
        self._projectiles = []
        self._ground_drops = []
        self.loot_phase = False
        self.time_left_ticks = ROUND_TIME_LIMIT_TICKS
        self.hitstop_ticks = 0
        self.round_over = False
        self.round_winner = -1
        self.round_banner_ticks = 0

        snap = self.get_snapshot()
        self.delay_buffer.reset(snap)
        return snap

    def set_tower_terrain(self, waters=(), hazards=()) -> None:
        """Install optional swimming WaterZones & telegraphed ArenaHazards for Tower floors."""
        self._waters = tuple(waters)
        self._hazards = [
            {
                "id": h.hazard_id,
                "kind": h.kind,
                "x": float(h.x),
                "y": float(h.y),
                "radius": float(h.radius),
                "cycle_ticks": int(h.cycle_ticks),
                "telegraph_ticks": int(h.telegraph_ticks),
                "active_ticks": int(h.active_ticks),
                "damage": float(h.damage),
                "knockback_px": float(h.knockback_px),
                "timer": 0,
                "state": "idle",
                "hit_ids": set(),
            }
            for h in hazards
        ]
        self._water_flags = [False, False]

    def clear_tower_terrain(self) -> None:
        self._waters = ()
        self._hazards = []
        self._water_flags = [False, False]

    def is_in_water(self, fighter_id: int) -> bool:
        return bool(self._water_flags[fighter_id]) if 0 <= fighter_id < 2 else False

    def get_active_terrain(self) -> Tuple[Tuple, Tuple[dict, ...]]:
        return (
            self._waters,
            tuple({k: v for k, v in h.items() if k != "hit_ids"} for h in self._hazards),
        )

    def _step_terrain_and_hazards(self, events: List[CombatEvent]) -> None:
        if not self._waters and not self._hazards:
            self._water_flags = [False, False]
            return
        for i in (0, 1):
            f = self.fighters[i]
            in_w = any(w.contains(f.x, f.y) for w in self._waters)
            self._water_flags[i] = in_w
            if in_w and f.state != FighterState.KO and math.hypot(f.vx, f.vy) > 5.0:
                f.stamina = max(0.0, f.stamina - 0.16)
        for h in self._hazards:
            if h["kind"] == "spikes":
                cyc = max(120, h["cycle_ticks"])
                t = (h["timer"] + 1) % cyc
                h["timer"] = t
                tele_start = cyc - h["telegraph_ticks"] - h["active_ticks"]
                act_start = cyc - h["active_ticks"]
                if t < tele_start:
                    h["state"] = "idle"
                    h["hit_ids"].clear()
                elif t < act_start:
                    h["state"] = "telegraph"
                    h["hit_ids"].clear()
                else:
                    h["state"] = "active"
                    for i in (0, 1):
                        f = self.fighters[i]
                        if i in h["hit_ids"] or f.state == FighterState.KO or f.iframe_ticks > 0:
                            continue
                        if math.hypot(f.x - h["x"], f.y - h["y"]) <= h["radius"] + FIGHTER_RADIUS * 0.4:
                            h["hit_ids"].add(i)
                            f.apply_damage(h["damage"])
                            if f.state not in (FighterState.EXECUTION, FighterState.ULTIMATE_V, FighterState.DISARMED):
                                self._enter_hitstun(f, 18, events)
                            self._apply_knockback(f, h["x"], h["y"], h["knockback_px"])
                            self._record_event(events, EventType.WHITE_HIT, 1 - i, target_id=i, value=h["damage"], x=f.x, y=f.y, detail="hazard_spikes")
            elif h["kind"] == "barrel" and h["state"] != "exploded":
                if h["state"] == "idle":
                    lit = any(
                        f.is_active_attack_frame() and math.hypot(f.x - h["x"], f.y - h["y"]) <= h["radius"] + 96.0
                        for f in self.fighters
                    ) or any(
                        math.hypot(p.x - h["x"], p.y - h["y"]) <= h["radius"] + p.radius + 14.0
                        for p in self._projectiles
                    )
                    if lit:
                        h["state"] = "telegraph"
                        h["timer"] = h["telegraph_ticks"]
                elif h["state"] == "telegraph":
                    h["timer"] -= 1
                    if h["timer"] <= 0:
                        h["state"] = "exploded"
                        for i in (0, 1):
                            f = self.fighters[i]
                            if f.state == FighterState.KO or f.iframe_ticks > 0:
                                continue
                            if math.hypot(f.x - h["x"], f.y - h["y"]) <= 120.0:
                                f.apply_damage(h["damage"])
                                f.burn_ticks = max(f.burn_ticks, 150)
                                if f.state not in (FighterState.EXECUTION, FighterState.ULTIMATE_V, FighterState.DISARMED):
                                    self._enter_hitstun(f, 26, events)
                                self._apply_knockback(f, h["x"], h["y"], h["knockback_px"])
                                self._record_event(events, EventType.FIREBALL_HIT, 1 - i, target_id=i, value=h["damage"], x=f.x, y=f.y, detail="hazard_barrel")
                        self._record_event(events, EventType.FIREBALL_HIT, -1, x=h["x"], y=h["y"], detail="barrel_boom")

    def spawn_ground_drop(
        self,
        kind: str,
        floor: int,
        x: float,
        y: float,
        weapon_id: str = "",
        rarity: str = "white",
        amount: int = 1,
        owner_id: int = -1,
        label: str = "",
    ) -> GroundDropSnapshot:
        cx, cy = clamp_to_floor(x, y, FIGHTER_RADIUS + 14.0, floor)
        if not label:
            if kind == "weapon":
                label = get_weapon_display_name(weapon_id, rarity)
            elif kind == "heal":
                label = f"凝血丸 x{amount}"
            elif kind == "grapple":
                label = f"飞索线轴 x{amount}"
            elif kind == "medkit":
                label = f"返魂药包 +{amount}HP"
            elif kind == "loot_box":
                label = "首领魂冢 · 舔包"
        st = _GroundDropState(
            drop_id=self._next_drop_id,
            kind=kind,
            floor=int(floor),
            x=cx,
            y=cy,
            weapon_id=weapon_id,
            rarity=rarity,
            amount=int(amount),
            owner_id=int(owner_id),
            label=label,
        )
        self._next_drop_id += 1
        self._ground_drops.append(st)
        return st.snapshot()

    def _compute_p0_interact_prompt(self) -> Tuple[str, Tuple[float, float]]:
        f = self.fighters[0]
        if f.state == FighterState.KO:
            return "", (0.0, 0.0)
        best_d = 1e9
        best_txt = ""
        best_pos = (0.0, 0.0)
        for d in self._ground_drops:
            if d.floor != f.floor:
                continue
            dist = math.hypot(d.x - f.x, d.y - f.y)
            if dist <= INTERACT_RADIUS_PX and dist < best_d:
                best_d = dist
                if d.kind == "loot_box":
                    best_txt = f"[E] 开启 {d.label}"
                else:
                    verb = "拾回" if (d.kind == "weapon" and d.owner_id == 0) else "拾取"
                    best_txt = f"[E] {verb} {d.label}"
                best_pos = (d.x, d.y)
        if best_txt:
            return best_txt, best_pos
        if self.multi_floor_enabled:
            layout = get_floor_layout(f.floor)
            for p in layout.portals:
                if p.target_floor > self._max_unlocked_floor:
                    continue
                dist = math.hypot(p.x - f.x, p.y - f.y)
                if dist <= p.radius + 28.0 and dist < best_d:
                    best_d = dist
                    best_txt = f"[E] {p.label}"
                    best_pos = (p.x, p.y)
        return best_txt, best_pos

    def get_snapshot(self) -> ArenaSnapshot:
        p0_layout = get_floor_layout(self.fighters[0].floor)
        ip_txt, ip_pos = self._compute_p0_interact_prompt()
        return ArenaSnapshot(
            tick=self.tick,
            round_index=self.round_index,
            scores=(self.scores[0], self.scores[1]),
            time_left_ticks=self.time_left_ticks,
            hitstop_ticks=self.hitstop_ticks,
            fighters=(self.fighters[0].snapshot(), self.fighters[1].snapshot()),
            pillars=p0_layout.pillars,
            round_over=self.round_over,
            round_winner=self.round_winner,
            match_over=self.match_over,
            match_winner=self.match_winner,
            multi_floor_enabled=self.multi_floor_enabled,
            blooms=tuple(b.snapshot() for b in self._blooms),
            shrines=tuple(sh.snapshot() for sh in self._shrines),
            max_unlocked_floor=self._max_unlocked_floor,
            projectiles=tuple(p.snapshot() for p in self._projectiles),
            ground_drops=tuple(d.snapshot() for d in self._ground_drops),
            interact_prompt=ip_txt,
            interact_prompt_pos=ip_pos,
        )

    def _record_event(
        self,
        events: List[CombatEvent],
        event_type: EventType,
        actor_id: int,
        target_id: int = -1,
        value: float = 0.0,
        x: float = 0.0,
        y: float = 0.0,
        detail: str = "",
        floor: Optional[int] = None,
    ) -> None:
        fl = self.fighters[actor_id].floor if (floor is None and actor_id in (0, 1)) else (floor or 0)
        ev = CombatEvent(
            tick=self.tick,
            event_type=event_type,
            actor_id=actor_id,
            target_id=target_id,
            value=value,
            x=x,
            y=y,
            detail=detail,
            floor=fl,
        )
        events.append(ev)
        self._update_stats(ev)

    def _actor_label(self, fighter_id: int) -> str:
        if fighter_id == 0:
            return f"{get_hero_spec(self._p1_hero_id).name}(P1)"
        nm = self._p2_display_name or get_hero_spec(self._p2_hero_id).name
        return f"{nm}(P2)"

    def _add_key_moment(self, text: str) -> None:
        sec = self.stats.total_ticks / TICK_RATE
        if len(self.stats.key_moments) < _KEY_MOMENT_LIMIT:
            self.stats.key_moments.append(f"[{sec:4.1f}s] {text}")
        elif text.startswith("绝杀") or text.startswith("终局") or text.startswith("回合"):
            self.stats.key_moments[-1] = f"[{sec:4.1f}s] {text}"

    def _update_stats(self, ev: CombatEvent) -> None:
        et = ev.event_type
        a = ev.actor_id
        s = self.stats
        if et == EventType.WHITE_HIT and a in (0, 1):
            s.white_hits[a] += 1
            s.damage_dealt[a] += ev.value
        elif et == EventType.BLUE_HIT and a in (0, 1):
            s.blue_hits[a] += 1
            s.damage_dealt[a] += ev.value
        elif et == EventType.BLUE_ARMOR_ABSORB and ev.target_id in (0, 1):
            s.damage_dealt[ev.target_id] += ev.value
        elif et == EventType.CLASH:
            s.clashes += 1
        elif et == EventType.PARRY_START and a in (0, 1):
            s.parry_attempts[a] += 1
        elif et == EventType.PARRY_SUCCESS and a in (0, 1):
            s.parry_successes[a] += 1
            self._add_key_moment(f"{self._actor_label(a)} 精准振刀缴械！")
        elif et == EventType.PARRY_WHIFF and a in (0, 1):
            s.parry_whiffs[a] += 1
        elif et == EventType.EXECUTION_HIT and a in (0, 1):
            s.execution_hits[a] += 1
            s.damage_dealt[a] += ev.value
            self._add_key_moment(f"{self._actor_label(a)} 处决反击重创({ev.value:.0f})！")
        elif et == EventType.DODGE_START and a in (0, 1):
            s.dodges[a] += 1
        elif et == EventType.CHARGE_DODGE_CANCEL and a in (0, 1):
            s.feint_cancels[a] += 1
        elif et == EventType.FEINT_BAIT_SUCCESS and a in (0, 1):
            s.feint_baits[a] += 1
            self._add_key_moment(f"{self._actor_label(a)} 蓄转闪成功骗振！")
        elif et == EventType.GRAPPLE_HIT_ENEMY and a in (0, 1):
            s.grapple_enemy_hits[a] += 1
        elif et == EventType.GRAPPLE_HIT_PILLAR and a in (0, 1):
            s.grapple_pillar_pulls[a] += 1
        elif et == EventType.BREAK_F_TRIGGER and a in (0, 1):
            s.break_f_uses[a] += 1
            if ev.target_id in (0, 1) and ev.value > 0:
                s.damage_dealt[a] += ev.value
        elif et == EventType.ULTIMATE_V_TRIGGER and a in (0, 1):
            s.ult_v_uses[a] += 1
            if ev.target_id in (0, 1) and ev.value > 0:
                s.damage_dealt[a] += ev.value
            self._add_key_moment(f"{self._actor_label(a)} 施放奥义「{get_hero_spec(self.fighters[a].hero_id).v_name}」！")
        elif et == EventType.HEAL_COMPLETE and a in (0, 1):
            s.heals_completed[a] += 1
            self._add_key_moment(f"{self._actor_label(a)} 凝血丸回春(+{ev.value:.0f})！")
        elif et == EventType.FLOOR_CHANGE and a in (0, 1):
            s.floor_transitions[a] += 1
        elif et == EventType.AEGIS_BROKEN and a in (0, 1):
            s.aegis_breaks[a] += 1
            self._add_key_moment(f"{self._actor_label(a)} 破罡成功！")
        elif et == EventType.SHRINE_PICKUP and a in (0, 1):
            s.shrines_claimed[a] += 1
            self._add_key_moment(f"{self._actor_label(a)} 夺得剑意碑加持！")
        elif et == EventType.ROUND_END:
            s.rounds_played = self.round_index
            s.scores = [self.scores[0], self.scores[1]]
            if a in (0, 1):
                self._add_key_moment(f"回合{self.round_index} {self._actor_label(a)} 胜出！")
        elif et == EventType.MATCH_END:
            s.winner_id = a
            if a in (0, 1):
                self._add_key_moment(f"终局 {self._actor_label(a)} 夺得魁首！")

    def _compute_move_vec(self, f: Fighter, opp: Fighter, cmd: ActionCommand) -> Tuple[float, float]:
        if cmd.world_move is not None:
            wx, wy = cmd.world_move
            mag = math.hypot(wx, wy)
            return (wx / mag, wy / mag) if mag > 1.0 else (wx, wy)
        if cmd.move_dir == MoveDir.IDLE:
            return (0.0, 0.0)
        return relative_move_to_world(cmd.move_dir, f.snapshot(), opp.snapshot())

    def _desired_facing(self, f: Fighter, opp: Fighter, cmd: ActionCommand) -> float:
        if cmd.aim_angle is not None:
            return cmd.aim_angle
        if f.floor == opp.floor:
            dx = opp.x - f.x
            dy = opp.y - f.y
            if dx * dx + dy * dy > 1e-6:
                return math.atan2(dy, dx)
        return f.facing

    # ------------------------------------------------------------------
    # Fixed 60Hz Simulation Step
    # ------------------------------------------------------------------
    def step(
        self, cmd0: ActionCommand, cmd1: ActionCommand
    ) -> Tuple[ArenaSnapshot, List[CombatEvent]]:
        events: List[CombatEvent] = []
        self.tick += 1

        if self.match_over:
            if self.loot_phase:
                # Peaceful post-boss Tower floor: P0 can roam, loot drops [E], heal [4], and climb stairs [E]!
                self.hitstop_ticks = 0
                self.fighters[0].can_execute_ticks = 0
                self.fighters[1].can_execute_ticks = 0
                self._advance_state_and_apply_command(self.fighters[0], self.fighters[1], cmd0, events)
                self._integrate_motion(self.fighters[0], self.fighters[1], cmd0, events)
                self._resolve_collisions()
                self._step_projectiles(events)
                self._resolve_environment(events, (cmd0, ActionCommand()))
            snap = self.get_snapshot()
            self.delay_buffer.push(snap)
            return snap, events

        if self.round_over:
            if not self.single_round:
                self.round_banner_ticks += 1
                if self.round_banner_ticks >= ROUND_END_BANNER_TICKS:
                    self.start_next_round()
                    return self.get_snapshot(), events
            snap = self.get_snapshot()
            self.delay_buffer.push(snap)
            return snap, events

        if self.hitstop_ticks > 0:
            self.hitstop_ticks -= 1
            snap = self.get_snapshot()
            self.delay_buffer.push(snap)
            return snap, events

        self.stats.total_ticks += 1
        self.time_left_ticks = max(0, self.time_left_ticks - 1)
        cmds = (cmd0, cmd1)

        # 1. Tick cooldowns, grapple spool recharge, stamina regen, blooms
        for i in (0, 1):
            f = self.fighters[i]
            if f.grapple_cd > 0:
                f.grapple_cd -= 1
            if f.grapple_charges < f.grapple_max_charges:
                f.grapple_recharge_ticks += 1
                if f.grapple_recharge_ticks >= GRAPPLE_RECHARGE_TICKS:
                    f.grapple_recharge_ticks = 0
                    f.grapple_charges += 1
            else:
                f.grapple_recharge_ticks = 0
            if f.shrine_ticks > 0:
                f.shrine_ticks -= 1
            if f.break_cd > 0:
                f.break_cd -= 1
            if f.awakened_ticks > 0:
                f.awakened_ticks -= 1
            if f.can_execute_ticks > 0:
                f.can_execute_ticks -= 1
            if f.iframe_ticks > 0:
                f.iframe_ticks -= 1
            if f.floor_cd > 0:
                f.floor_cd -= 1
            if f.post_grapple_blue_ticks > 0:
                f.post_grapple_blue_ticks -= 1
            if f.chuangbu_cd > 0:
                f.chuangbu_cd -= 1
            if f.chill_ticks > 0:
                f.chill_ticks -= 1
            if f.silence_ticks > 0:
                f.silence_ticks -= 1
            if f.frozen_ticks > 0:
                f.frozen_ticks -= 1
            if f.tether_broken_ticks > 0:
                f.tether_broken_ticks -= 1
            if f.ice_block_ticks > 0:
                f.ice_block_ticks -= 1
                f.iframe_ticks = max(f.iframe_ticks, 2)
                f.heal(1.65)
                f.stamina = min(f.max_stamina, f.stamina + 0.55)
                f.burn_ticks = 0
                f.silence_ticks = 0
                if f.ice_block_ticks == 0:
                    self._shatter_ice_block(f, self.fighters[1 - i], events)
            if f.burn_ticks > 0:
                f.burn_ticks -= 1
                if f.burn_ticks % 30 == 0 and f.hp > 1.0 and f.state != FighterState.KO:
                    burned = min(12.0, f.hp - 1.0)
                    f.apply_damage(burned, pierce_armor=True)
                    self._record_event(events, EventType.FIREBALL_HIT, 1 - i, target_id=i, value=burned, x=f.x, y=f.y, detail="burn_dot")
            if f.stamina_regen_pause_ticks > 0:
                f.stamina_regen_pause_ticks -= 1
            elif f.state not in (
                FighterState.DODGE,
                FighterState.CHARGING,
                FighterState.WHITE_1,
                FighterState.WHITE_2,
                FighterState.WHITE_3,
            ):
                f.stamina = min(
                    f.max_stamina,
                    f.stamina + STAMINA_REGEN_PER_SEC * f.stamina_regen_mult * DT,
                )
            f.vx = 0.0
            f.vy = 0.0

        for b in self._blooms:
            if not b.active:
                b.respawn_ticks -= 1
                if b.respawn_ticks <= 0:
                    b.active = True
                    b.respawn_ticks = 0
        for sh in self._shrines:
            if not sh.active:
                sh.respawn_ticks -= 1
                if sh.respawn_ticks <= 0:
                    sh.active = True
                    sh.respawn_ticks = 0

        # 2. Advance state timers & process commands
        for i in (0, 1):
            self._advance_state_and_apply_command(self.fighters[i], self.fighters[1 - i], cmds[i], events)

        # 3. Integrate motion
        for i in (0, 1):
            self._integrate_motion(self.fighters[i], self.fighters[1 - i], cmds[i], events)

        # 4. Resolve per-floor collisions (fighter-fighter, pillars, walls, floor boundary)
        self._resolve_collisions()

        # 5. Resolve portals (multi-floor transitions), ground loot/weapon pickups & bamboo stealth
        self._resolve_environment(events, cmds)

        # 6. Resolve AoE skills, projectiles, terrain swimming/hazards & hero tethers
        for i in (0, 1):
            self._resolve_aoe_skills(self.fighters[i], self.fighters[1 - i], events)
        self._step_projectiles(events)
        self._step_terrain_and_hazards(events)
        self._resolve_tethers(events)

        # 7. Resolve melee combat (same floor only!)
        self._resolve_melee_combat(events)

        # 8. Check KO / Round end
        self._check_round_end(events)

        snap = self.get_snapshot()
        self.delay_buffer.push(snap)
        return snap, events

    # ------------------------------------------------------------------
    # State Transitions
    # ------------------------------------------------------------------
    def _enter_idle(self, f: Fighter) -> None:
        f.state = FighterState.IDLE
        f.state_tick = 0
        f.state_duration = 0
        f.charge_ticks = 0
        f.charge_tier = 0
        f.combo_step = 0
        f.heal_ticks = 0
        f.parry_active = False
        f.parry_recovery = False
        f.parry_succeeded = False
        f.blue_armor = False
        f.post_grapple_buff_active = False
        f.has_hit_current_swing = False
        f.aoe_triggered = False

    def _enter_hitstun(self, f: Fighter, duration: int, events: Optional[List[CombatEvent]] = None) -> None:
        was_healing = f.state == FighterState.HEALING
        eff_dur = max(1, int(round(duration * 0.80))) if f.has_jade("jingang") else max(1, duration)
        f.state = FighterState.HITSTUN
        f.state_tick = 0
        f.state_duration = eff_dur
        f.hitstun_ticks = eff_dur
        f.disarm_ticks = 0
        f.charge_ticks = 0
        f.charge_tier = 0
        f.combo_step = 0
        f.heal_ticks = 0
        f.parry_active = False
        f.parry_recovery = False
        f.parry_succeeded = False
        f.blue_armor = False
        f.post_grapple_buff_active = False
        f.has_hit_current_swing = False
        f.aoe_triggered = False
        f.clear_grapple()
        if was_healing and events is not None:
            self._record_event(events, EventType.HEAL_INTERRUPTED, f.fighter_id, x=f.x, y=f.y)

    def _enter_disarmed(self, f: Fighter) -> None:
        f.state = FighterState.DISARMED
        f.state_tick = 0
        f.state_duration = DISARM_DURATION_TICKS
        f.disarm_ticks = DISARM_DURATION_TICKS
        f.hitstun_ticks = 0
        f.charge_ticks = 0
        f.charge_tier = 0
        f.combo_step = 0
        f.heal_ticks = 0
        f.parry_active = False
        f.parry_recovery = False
        f.blue_armor = False
        f.post_grapple_buff_active = False
        f.has_hit_current_swing = True
        f.clear_grapple()

    def _enter_aegis_broken(self, f: Fighter, attacker: Fighter, events: List[CombatEvent]) -> None:
        f.aegis = 0.0
        f.state = FighterState.AEGIS_BROKEN
        f.state_tick = 0
        f.state_duration = AEGIS_BREAK_STUN_TICKS
        f.aegis_broken_ticks = AEGIS_BREAK_STUN_TICKS
        f.hitstun_ticks = 0
        f.disarm_ticks = 0
        f.charge_ticks = 0
        f.charge_tier = 0
        f.combo_step = 0
        f.heal_ticks = 0
        f.blue_armor = False
        f.post_grapple_buff_active = False
        f.parry_active = False
        f.parry_recovery = False
        f.clear_grapple()
        attacker.can_execute_ticks = max(attacker.can_execute_ticks, 120)
        self.hitstop_ticks = max(self.hitstop_ticks, PARRY_HITSTOP_TICKS)
        self._record_event(
            events,
            EventType.AEGIS_BROKEN,
            attacker.fighter_id,
            target_id=f.fighter_id,
            x=f.x,
            y=f.y,
        )

    def _enter_charging(self, f: Fighter, opp: Fighter, cmd: ActionCommand, events: List[CombatEvent]) -> None:
        if f.is_unarmed:
            # Bare-handed fighters cannot generate Blue Focus super-armor!
            self._enter_attack(f, opp, cmd, FighterState.WHITE_1, get_weapon_spec("unarmed").white_1, 1, events)
            return
        f.facing = self._desired_facing(f, opp, cmd)
        f.state = FighterState.CHARGING
        f.state_tick = 1
        f.state_duration = CHARGE_MAX_HOLD_TICKS
        f.charge_ticks = 1
        f.charge_tier = 0
        f.combo_step = 0
        f.heal_ticks = 0
        f.blue_armor = f.charge_ticks >= CHARGE_ARMOR_TICKS
        f.parry_active = False
        f.parry_recovery = False
        f.has_hit_current_swing = False
        f.attack_variant = "v" if cmd.attack_variant == "v" else "h"
        self._record_event(events, EventType.CHARGE_START, f.fighter_id, x=f.x, y=f.y)

    def _enter_attack(
        self,
        f: Fighter,
        opp: Fighter,
        cmd: ActionCommand,
        new_state: FighterState,
        spec: AttackSpec,
        combo_step: int,
        events: List[CombatEvent],
    ) -> None:
        f.facing = self._desired_facing(f, opp, cmd)
        f.state = new_state
        f.state_tick = 0
        f.state_duration = spec.total
        f.combo_step = combo_step
        f.charge_ticks = 0
        f.charge_tier = 0
        f.heal_ticks = 0
        f.parry_active = False
        f.parry_recovery = False
        f.has_hit_current_swing = False
        f.attack_variant = "v" if cmd.attack_variant == "v" else "h"

        if spec.stamina_cost > 0.0:
            f.stamina = max(0.0, f.stamina - spec.stamina_cost)
            f.stamina_regen_pause_ticks = max(f.stamina_regen_pause_ticks, 14)

        # True Blue Armor + +25% damage on the single strike triggered after Feisuo grapple!
        force_blue = f.post_grapple_blue_ticks > 0
        f.post_grapple_buff_active = force_blue
        f.blue_armor = spec.is_blue or force_blue
        f.multi_hits_done = 0
        if force_blue:
            f.post_grapple_blue_ticks = 0

        if new_state in (FighterState.WHITE_1, FighterState.WHITE_2):
            self._record_event(
                events, EventType.WHITE_SWING, f.fighter_id, x=f.x, y=f.y,
                detail=f"white_{combo_step}:feisuo" if force_blue else f"white_{combo_step}",
            )
        elif new_state == FighterState.WHITE_3:
            self._record_event(
                events, EventType.BLUE_RELEASE, f.fighter_id, value=0.5, x=f.x, y=f.y,
                detail="white_3_blue:feisuo" if force_blue else "white_3_blue",
            )
        elif new_state == FighterState.BLUE_RELEASE_1:
            self._record_event(
                events, EventType.BLUE_RELEASE, f.fighter_id, value=1.0, x=f.x, y=f.y,
                detail="feisuo_blue" if force_blue else "",
            )
        elif new_state == FighterState.BLUE_RELEASE_2:
            if f.has_jade("shihun"):
                # 噬魂斩: launch a fast flying indigo crescent blade wave extending reach!
                self._spawn_projectile(
                    f, "blade_wave", speed=760.0, radius=30.0, life_ticks=18,
                    damage=68.0, knockback_px=125.0,
                )
                self._record_event(
                    events, EventType.BLUE_RELEASE, f.fighter_id, value=2.0, x=f.x, y=f.y,
                    detail="shihun_feisuo" if force_blue else "shihun",
                )
            else:
                self._record_event(
                    events, EventType.BLUE_RELEASE, f.fighter_id, value=2.0, x=f.x, y=f.y,
                    detail="feisuo_blue" if force_blue else "",
                )

    def _enter_dodge(
        self,
        f: Fighter,
        opp: Fighter,
        cmd: ActionCommand,
        events: List[CombatEvent],
        is_charge_cancel: bool = False,
    ) -> None:
        f.stamina = max(0.0, f.stamina - f.dodge_cost)
        f.stamina_regen_pause_ticks = STAMINA_REGEN_PAUSE_TICKS
        f.state = FighterState.DODGE
        f.state_tick = 0
        f.state_duration = DODGE_TOTAL_TICKS
        f.iframe_ticks = max(f.iframe_ticks, f.dodge_iframes)
        f.charge_ticks = 0
        f.charge_tier = 0
        f.combo_step = 0
        f.heal_ticks = 0
        f.blue_armor = False
        f.parry_active = False
        f.parry_recovery = False

        mvx, mvy = self._compute_move_vec(f, opp, cmd)
        if mvx * mvx + mvy * mvy < 1e-4:
            ang = f.facing + math.pi
            mvx, mvy = math.cos(ang), math.sin(ang)
        f.dodge_dir_x = mvx
        f.dodge_dir_y = mvy
        f.facing = math.atan2(mvy, mvx)

        if is_charge_cancel:
            f.last_cancel_tick = self.tick
            f.last_cancel_bait_awarded = False
            self._record_event(events, EventType.CHARGE_DODGE_CANCEL, f.fighter_id, x=f.x, y=f.y)
            if (
                f.floor == opp.floor
                and not opp.last_parry_bait_awarded
                and (opp.state == FighterState.PARRY or 0 <= self.tick - opp.last_parry_start_tick <= FEINT_BAIT_WINDOW_TICKS)
            ):
                f.last_cancel_bait_awarded = True
                opp.last_parry_bait_awarded = True
                self._record_event(
                    events, EventType.FEINT_BAIT_SUCCESS, f.fighter_id, target_id=opp.fighter_id, x=f.x, y=f.y
                )
        else:
            self._record_event(events, EventType.DODGE_START, f.fighter_id, x=f.x, y=f.y)

    def _enter_parry(self, f: Fighter, opp: Fighter, cmd: ActionCommand, events: List[CombatEvent]) -> None:
        f.stamina = max(0.0, f.stamina - PARRY_STAMINA_COST)
        f.stamina_regen_pause_ticks = max(f.stamina_regen_pause_ticks, 16)
        f.facing = self._desired_facing(f, opp, cmd)
        f.state = FighterState.PARRY
        f.state_tick = 0
        f.state_duration = PARRY_TOTAL_TICKS
        f.parry_active = False
        f.parry_recovery = False
        f.parry_succeeded = False
        f.blue_armor = False
        f.combo_step = 0
        f.heal_ticks = 0
        f.last_parry_start_tick = self.tick
        f.last_parry_bait_awarded = False
        self._record_event(events, EventType.PARRY_START, f.fighter_id, x=f.x, y=f.y)

        if (
            f.floor == opp.floor
            and not opp.last_cancel_bait_awarded
            and 0 <= self.tick - opp.last_cancel_tick <= FEINT_BAIT_WINDOW_TICKS
        ):
            opp.last_cancel_bait_awarded = True
            f.last_parry_bait_awarded = True
            self._record_event(
                events, EventType.FEINT_BAIT_SUCCESS, opp.fighter_id, target_id=f.fighter_id, x=opp.x, y=opp.y
            )

    def _enter_grapple(
        self,
        f: Fighter,
        opp: Fighter,
        cmd: ActionCommand,
        to_pillar: bool,
        events: List[CombatEvent],
    ) -> None:
        if f.grapple_charges <= 0 or f.grapple_cd > 0:
            return
        max_dist = GRAPPLE_MAX_RANGE
        if cmd.grapple_target is not None:
            tx, ty = cmd.grapple_target
            dx, dy = tx - f.x, ty - f.y
            d = math.hypot(dx, dy)
            if d < 12.0:
                return
            angle = math.atan2(dy, dx)
            max_dist = min(GRAPPLE_MAX_RANGE, d + 12.0)
        elif to_pillar:
            if cmd.aim_angle is not None:
                angle = cmd.aim_angle
            else:
                p_idx, angle = select_best_escape_pillar(f.snapshot(), opp.snapshot(), get_floor_layout(f.floor).pillars)
                if p_idx < 0:
                    return
        else:
            angle = self._desired_facing(f, opp, cmd)

        f.grapple_charges = max(0, f.grapple_charges - 1)
        f.facing = angle
        f.state = FighterState.GRAPPLE_CAST
        f.state_tick = 0
        f.state_duration = 40
        f.blue_armor = False
        f.parry_active = False
        f.parry_recovery = False
        f.combo_step = 0
        f.heal_ticks = 0

        f.grapple_active = True
        f.grapple_kind = "flying"
        f.grapple_dir_x = math.cos(angle)
        f.grapple_dir_y = math.sin(angle)
        f.grapple_tip_x = f.x
        f.grapple_tip_y = f.y
        f.grapple_origin_x = f.x
        f.grapple_origin_y = f.y
        f.grapple_max_dist = max_dist
        f.grapple_pillar_idx = -1

        self._record_event(
            events, EventType.GRAPPLE_LAUNCH, f.fighter_id, x=f.x, y=f.y, detail="pillar" if to_pillar else "enemy"
        )

    def _enter_break_f(self, f: Fighter) -> None:
        hs = get_hero_spec(f.hero_id)
        if f.hero_id == "gu_qinghan" and f.awakened_ticks > 0 and f.ice_dash_charges > 0:
            # 顾清寒「飞影剑」2-charge rapid frost-blade blink dash during awakening!
            f.ice_dash_charges -= 1
            f.break_cd = 18
        elif f.hero_id == "ji_canghai" and f.awakened_ticks > 0:
            # 季沧海「迅烈如火」slashed fireball cooldown!
            f.break_cd = 108
        else:
            f.break_cd = hs.f_cooldown_ticks
        f.hitstun_ticks = 0
        f.heal_ticks = 0
        f.state = FighterState.BREAK_F
        f.state_tick = 0
        f.state_duration = BREAK_STARTUP_TICKS + BREAK_ACTIVE_TICKS + BREAK_RECOVERY_TICKS
        f.iframe_ticks = max(f.iframe_ticks, BREAK_STARTUP_TICKS + BREAK_ACTIVE_TICKS + 8)
        f.aoe_triggered = False
        f.charge_ticks = 0
        f.charge_tier = 0
        f.combo_step = 0
        f.blue_armor = False
        f.parry_active = False
        f.parry_recovery = False
        f.clear_grapple()

    def _enter_ultimate_v(self, f: Fighter) -> None:
        hs = get_hero_spec(f.hero_id)
        f.rage = 0.0
        f.hitstun_ticks = 0
        f.heal_ticks = 0
        f.awakened_ticks = hs.v_duration_ticks + (240 if f.has_jade("fentian") else 0)
        if f.hero_id == "gu_qinghan":
            f.ice_dash_charges = 2
            f.break_cd = 12
        elif f.hero_id == "ji_canghai":
            f.break_cd = 0
        f.state = FighterState.ULTIMATE_V
        f.state_tick = 0
        f.state_duration = ULT_STARTUP_TICKS + ULT_ACTIVE_TICKS + ULT_RECOVERY_TICKS
        f.iframe_ticks = max(f.iframe_ticks, ULT_STARTUP_TICKS + ULT_ACTIVE_TICKS + 4)
        f.aoe_triggered = False
        f.charge_ticks = 0
        f.charge_tier = 0
        f.combo_step = 0
        f.blue_armor = False
        f.parry_active = False
        f.parry_recovery = False
        f.clear_grapple()

    def _enter_healing(self, f: Fighter, events: List[CombatEvent]) -> None:
        f.state = FighterState.HEALING
        f.state_tick = 0
        f.state_duration = f.heal_duration
        f.heal_ticks = 0
        f.charge_ticks = 0
        f.charge_tier = 0
        f.combo_step = 0
        f.blue_armor = False
        f.parry_active = False
        f.parry_recovery = False
        self._record_event(events, EventType.HEAL_START, f.fighter_id, x=f.x, y=f.y)

    def _enter_execution(self, f: Fighter, opp: Fighter, events: List[CombatEvent]) -> None:
        ex_spec = get_weapon_spec(f.weapon_id).execution
        dx = opp.x - f.x
        dy = opp.y - f.y
        if dx * dx + dy * dy > 1e-6:
            f.facing = math.atan2(dy, dx)
        f.can_execute_ticks = 0
        f.state = FighterState.EXECUTION
        f.state_tick = 0
        f.state_duration = ex_spec.total
        f.has_hit_current_swing = False
        f.blue_armor = False
        f.parry_active = False
        f.parry_recovery = False
        f.combo_step = 0
        f.heal_ticks = 0
        f.iframe_ticks = max(f.iframe_ticks, ex_spec.startup + ex_spec.active)
        self._record_event(events, EventType.WHITE_SWING, f.fighter_id, x=f.x, y=f.y, detail="execution")

    def _can_trigger_execution(self, f: Fighter, opp: Fighter) -> bool:
        return (
            f.floor == opp.floor
            and f.can_execute_ticks > 0
            and opp.state in (FighterState.DISARMED, FighterState.AEGIS_BROKEN)
            and math.hypot(opp.x - f.x, opp.y - f.y) <= EXECUTION_TRIGGER_RANGE
        )

    def _do_chuangbu(self, f: Fighter, opp: Fighter, cmd: ActionCommand, events: List[CombatEvent], was_charging: bool = False) -> bool:
        """拳刃「闯步」: silky 10-tick kinetic directional slide (NO teleport, NO heavy end-lag!)."""
        ws = get_weapon_spec(f.weapon_id)
        if not ws.has_chuangbu or f.chuangbu_cd > 0 or f.stamina < ws.chuangbu_stamina:
            return False
        mvx, mvy = self._compute_move_vec(f, opp, cmd)
        if mvx * mvx + mvy * mvy < 1e-4:
            return False
        f.stamina = max(0.0, f.stamina - ws.chuangbu_stamina)
        f.stamina_regen_pause_ticks = max(f.stamina_regen_pause_ticks, 6)
        f.chuangbu_cd = ws.chuangbu_cd_ticks
        f.dodge_dir_x = mvx
        f.dodge_dir_y = mvy
        f.facing = self._desired_facing(f, opp, cmd) if was_charging else math.atan2(mvy, mvx)
        f.state = FighterState.CHUANG_BU
        f.state_tick = 0
        f.state_duration = ws.chuangbu_ticks
        f.chuangbu_was_charging = was_charging
        f.iframe_ticks = max(f.iframe_ticks, 6)
        f.blue_armor = was_charging
        self._record_event(events, EventType.CHUANG_BU, f.fighter_id, x=f.x, y=f.y, detail="chuangbu")
        return True

    def _advance_state_and_apply_command(
        self, f: Fighter, opp: Fighter, cmd: ActionCommand, events: List[CombatEvent]
    ) -> None:
        ws = get_weapon_spec(f.weapon_id)
        st = f.state
        if st == FighterState.KO:
            return
        if f.frozen_ticks > 0:
            # Frozen solid by 顾清寒「飞影剑」— completely locked in crystal ice!
            f.vx = 0.0
            f.vy = 0.0
            return
        if f.ice_block_ticks > 0:
            # 顾清寒「冰心诀」ice cocoon: shatter early after 0.33s on Dodge / LMB / F!
            if f.ice_block_ticks <= 52 and cmd.combat in (CombatAction.DODGE, CombatAction.WHITE_ATTACK, CombatAction.BREAK_F):
                self._shatter_ice_block(f, opp, events)
                f.ice_block_ticks = 0
            else:
                f.vx = 0.0
                f.vy = 0.0
                return

        if st == FighterState.DISARMED:
            f.state_tick += 1
            f.disarm_ticks = max(0, f.disarm_ticks - 1)
            if f.disarm_ticks <= 0 or f.state_tick >= f.state_duration:
                f.disarm_ticks = 0
                self._enter_idle(f)
            return

        if st == FighterState.AEGIS_BROKEN:
            f.state_tick += 1
            f.aegis_broken_ticks = max(0, f.aegis_broken_ticks - 1)
            if f.aegis_broken_ticks <= 0 or f.state_tick >= f.state_duration:
                f.aegis_broken_ticks = 0
                f.aegis = f.max_aegis
                self._enter_idle(f)
            return

        if st == FighterState.HITSTUN:
            if cmd.combat == CombatAction.ULTIMATE_V and f.rage >= MAX_RAGE - 1e-4 and f.silence_ticks <= 0:
                self._enter_ultimate_v(f)
                return
            if cmd.combat == CombatAction.BREAK_F and f.break_cd <= 0 and f.silence_ticks <= 0:
                self._enter_break_f(f)
                return
            f.state_tick += 1
            f.hitstun_ticks = max(0, f.hitstun_ticks - 1)
            if f.hitstun_ticks <= 0 or f.state_tick >= f.state_duration:
                f.hitstun_ticks = 0
                self._enter_idle(f)
            return

        if st == FighterState.HEALING:
            c = cmd.combat
            if c == CombatAction.ULTIMATE_V and f.rage >= MAX_RAGE - 1e-4 and f.silence_ticks <= 0:
                self._enter_ultimate_v(f)
                return
            if c == CombatAction.DODGE and f.stamina >= f.dodge_cost - 1e-4:
                self._enter_dodge(f, opp, cmd, events, is_charge_cancel=False)
                return
            if c == CombatAction.PARRY and (not self.is_in_water(f.fighter_id)) and f.stamina >= PARRY_STAMINA_COST - 1e-4:
                self._enter_parry(f, opp, cmd, events)
                return
            if c == CombatAction.WHITE_ATTACK:
                self._enter_attack(f, opp, cmd, FighterState.WHITE_1, ws.white_1, 1, events)
                return
            if c == CombatAction.HOLD_CHARGE and not self.is_in_water(f.fighter_id):
                self._enter_charging(f, opp, cmd, events)
                return
            f.heal_ticks += 1
            f.state_tick = f.heal_ticks
            if f.heal_ticks >= f.heal_duration:
                f.heal_charges = max(0, f.heal_charges - 1)
                healed = f.heal(HEAL_AMOUNT)
                self._record_event(events, EventType.HEAL_COMPLETE, f.fighter_id, value=healed, x=f.x, y=f.y)
                self._enter_idle(f)
            return

        if st == FighterState.CHUANG_BU:
            f.state_tick += 1
            if f.chuangbu_was_charging:
                # Keep building charge & True Blue Armor continuously throughout the slide!
                f.charge_ticks += 1
                f.blue_armor = f.charge_ticks >= CHARGE_ARMOR_TICKS
                f.facing = self._desired_facing(f, opp, cmd)
                if f.charge_ticks == CHARGE_TIER1_TICKS:
                    f.charge_tier = 1
                    self._record_event(events, EventType.CHARGE_TIER1, f.fighter_id, value=1.0, x=f.x, y=f.y)
                elif f.charge_ticks == CHARGE_TIER2_TICKS:
                    f.charge_tier = 2
                    self._record_event(events, EventType.CHARGE_TIER2, f.fighter_id, value=2.0, x=f.x, y=f.y)
                if cmd.combat == CombatAction.RELEASE_BLUE:
                    if f.charge_ticks < CHARGE_TIER1_TICKS:
                        self._enter_attack(f, opp, cmd, FighterState.WHITE_1, ws.white_1, 1, events)
                    elif f.charge_ticks < CHARGE_TIER2_TICKS:
                        self._enter_attack(f, opp, cmd, FighterState.BLUE_RELEASE_1, ws.blue_1, 0, events)
                    else:
                        self._enter_attack(f, opp, cmd, FighterState.BLUE_RELEASE_2, ws.blue_2, 0, events)
                    return
                if cmd.combat == CombatAction.DODGE and f.state_tick >= 6:
                    if self._do_chuangbu(f, opp, cmd, events, was_charging=True):
                        return
                if f.state_tick >= f.state_duration:
                    # Issue #9 P1: Chuangbu slide momentum advances charge (+8 ticks toward next blue tier!)
                    f.charge_ticks = min(CHARGE_MAX_HOLD_TICKS, f.charge_ticks + 8)
                    if f.charge_ticks >= CHARGE_TIER2_TICKS and f.charge_tier < 2:
                        f.charge_tier = 2
                        self._record_event(events, EventType.CHARGE_TIER2, f.fighter_id, value=2.0, x=f.x, y=f.y)
                    elif f.charge_ticks >= CHARGE_TIER1_TICKS and f.charge_tier < 1:
                        f.charge_tier = 1
                        self._record_event(events, EventType.CHARGE_TIER1, f.fighter_id, value=1.0, x=f.x, y=f.y)
                    # Seamless return to CHARGING with zero dead end-lag!
                    f.state = FighterState.CHARGING
                    f.state_tick = f.charge_ticks
                    f.state_duration = CHARGE_MAX_HOLD_TICKS
                    f.chuangbu_was_charging = False
                    return
            else:
                # Combo Chuangbu: cancel cleanly into next combo step / charge / parry starting tick 4!
                if f.state_tick >= 4:
                    if cmd.combat == CombatAction.ULTIMATE_V and f.rage >= MAX_RAGE - 1e-4 and f.silence_ticks <= 0:
                        self._enter_ultimate_v(f)
                        return
                    if cmd.combat == CombatAction.WHITE_ATTACK:
                        nxt = f.combo_step
                        if nxt == 1:
                            self._enter_attack(f, opp, cmd, FighterState.WHITE_2, ws.white_2, 2, events)
                        elif nxt == 2:
                            self._enter_attack(f, opp, cmd, FighterState.WHITE_3, ws.white_3, 3, events)
                        else:
                            self._enter_attack(f, opp, cmd, FighterState.WHITE_1, ws.white_1, 1, events)
                        return
                    if cmd.combat == CombatAction.HOLD_CHARGE:
                        self._enter_charging(f, opp, cmd, events)
                        return
                    if cmd.combat == CombatAction.PARRY and f.stamina >= PARRY_STAMINA_COST - 1e-4:
                        self._enter_parry(f, opp, cmd, events)
                        return
                if cmd.combat == CombatAction.DODGE and f.state_tick >= 6:
                    if self._do_chuangbu(f, opp, cmd, events, was_charging=False):
                        return
                if f.state_tick >= f.state_duration:
                    self._enter_idle(f)
            return

        if st in (
            FighterState.EXECUTION,
            FighterState.BREAK_F,
            FighterState.ULTIMATE_V,
            FighterState.DODGE,
            FighterState.WHITE_3,
            FighterState.BLUE_RELEASE_1,
            FighterState.BLUE_RELEASE_2,
        ):
            f.state_tick += 1
            spec = f.current_attack_spec()
            if spec is not None and spec.is_blue:
                f.blue_armor = f.state_tick < spec.startup + spec.active
            # 横刀「曲步」: crisp post-blue dodge cancel after active frames!
            if (
                ws.weapon_id == "hengdao"
                and st in (FighterState.BLUE_RELEASE_1, FighterState.BLUE_RELEASE_2)
                and spec is not None
                and f.state_tick >= spec.startup + spec.active + 6
                and cmd.combat == CombatAction.DODGE
                and f.stamina >= f.dodge_cost - 1e-4
            ):
                self._enter_dodge(f, opp, cmd, events, is_charge_cancel=False)
                return
            if f.state_tick >= f.state_duration:
                self._enter_idle(f)
            return

        if st == FighterState.PARRY:
            f.state_tick += 1
            if f.state_tick < PARRY_STARTUP_TICKS:
                f.parry_active = False
                f.parry_recovery = False
            elif f.state_tick < PARRY_STARTUP_TICKS + PARRY_ACTIVE_TICKS:
                f.parry_active = True
                f.parry_recovery = False
            elif f.state_tick < PARRY_TOTAL_TICKS:
                f.parry_active = False
                f.parry_recovery = True
            else:
                if not f.parry_succeeded:
                    self._record_event(events, EventType.PARRY_WHIFF, f.fighter_id, x=f.x, y=f.y)
                self._enter_idle(f)
            return

        if st in (FighterState.GRAPPLE_CAST, FighterState.GRAPPLE_PULL_ENEMY, FighterState.GRAPPLE_PULL_PILLAR):
            f.state_tick += 1
            return

        if st in (FighterState.WHITE_1, FighterState.WHITE_2):
            f.state_tick += 1
            spec = ws.white_1 if st == FighterState.WHITE_1 else ws.white_2
            if cmd.combat == CombatAction.ULTIMATE_V and f.rage >= MAX_RAGE - 1e-4 and f.silence_ticks <= 0:
                self._enter_ultimate_v(f)
                return
            if spec.cancel_start <= f.state_tick <= spec.cancel_end:
                if cmd.combat == CombatAction.WHITE_ATTACK:
                    if st == FighterState.WHITE_1:
                        self._enter_attack(f, opp, cmd, FighterState.WHITE_2, ws.white_2, 2, events)
                    else:
                        self._enter_attack(f, opp, cmd, FighterState.WHITE_3, ws.white_3, 3, events)
                    return
                if cmd.combat == CombatAction.HOLD_CHARGE and not self.is_in_water(f.fighter_id):
                    self._enter_charging(f, opp, cmd, events)
                    return
                if cmd.combat == CombatAction.DODGE:
                    if ws.has_chuangbu and self._do_chuangbu(f, opp, cmd, events, was_charging=False):
                        return
                    if f.stamina >= f.dodge_cost - 1e-4:
                        self._enter_dodge(f, opp, cmd, events, is_charge_cancel=False)
                        return
            if f.state_tick >= f.state_duration:
                self._enter_idle(f)
            return

        if st == FighterState.CHARGING:
            if self.is_in_water(f.fighter_id):
                # Entering deep water cancels active charge cleanly with feedback (no stuck slow-charge!)
                f.charge_ticks = 0
                f.charge_tier = 0
                f.blue_armor = False
                self._record_event(events, EventType.CHARGE_START, f.fighter_id, x=f.x, y=f.y, detail="water_block")
                self._enter_idle(f)
                return
            if cmd.combat == CombatAction.ULTIMATE_V and f.rage >= MAX_RAGE - 1e-4 and f.silence_ticks <= 0:
                self._enter_ultimate_v(f)
                return
            if cmd.combat == CombatAction.DODGE:
                # 拳刃「闯步」 preserves charge progress & True Blue Armor seamlessly!
                if ws.has_chuangbu and self._do_chuangbu(f, opp, cmd, events, was_charging=True):
                    return
                if f.stamina >= f.dodge_cost - 1e-4:
                    self._enter_dodge(f, opp, cmd, events, is_charge_cancel=True)
                    return
            if cmd.combat == CombatAction.RELEASE_BLUE:
                if f.charge_ticks < CHARGE_TIER1_TICKS:
                    self._enter_attack(f, opp, cmd, FighterState.WHITE_1, ws.white_1, 1, events)
                elif f.charge_ticks < CHARGE_TIER2_TICKS:
                    self._enter_attack(f, opp, cmd, FighterState.BLUE_RELEASE_1, ws.blue_1, 0, events)
                else:
                    self._enter_attack(f, opp, cmd, FighterState.BLUE_RELEASE_2, ws.blue_2, 0, events)
                return

            f.charge_ticks += 1
            f.state_tick = f.charge_ticks
            f.facing = self._desired_facing(f, opp, cmd)
            # True Blue Armor activates almost immediately (5 ticks = 83ms)!
            f.blue_armor = f.charge_ticks >= CHARGE_ARMOR_TICKS
            if f.charge_ticks == CHARGE_TIER1_TICKS:
                f.charge_tier = 1
                self._record_event(events, EventType.CHARGE_TIER1, f.fighter_id, value=1.0, x=f.x, y=f.y)
            elif f.charge_ticks == CHARGE_TIER2_TICKS:
                f.charge_tier = 2
                self._record_event(events, EventType.CHARGE_TIER2, f.fighter_id, value=2.0, x=f.x, y=f.y)
            elif f.charge_ticks >= CHARGE_MAX_HOLD_TICKS:
                self._enter_attack(f, opp, cmd, FighterState.BLUE_RELEASE_2, ws.blue_2, 0, events)
            return

        # Neutral (IDLE / MOVE)
        c = cmd.combat
        in_water = self.is_in_water(f.fighter_id)
        # Issue #9 P2: 季沧海 V「迅烈如火」manual early cancel preserves proportional rage!
        if c == CombatAction.ULTIMATE_V and f.hero_id == "ji_canghai" and f.awakened_ticks > 60:
            hs = get_hero_spec(f.hero_id)
            tot = max(1, hs.v_duration_ticks + (240 if f.has_jade("fentian") else 0))
            refund = MAX_RAGE * 0.80 * min(1.0, f.awakened_ticks / tot)
            f.awakened_ticks = 0
            f.rage = min(MAX_RAGE, max(f.rage, refund))
            self._record_event(events, EventType.DODGE_START, f.fighter_id, x=f.x, y=f.y, detail="cancel_ult")
            return
        if c == CombatAction.ULTIMATE_V and f.rage >= MAX_RAGE - 1e-4 and f.silence_ticks <= 0:
            self._enter_ultimate_v(f)
            return
        if c == CombatAction.BREAK_F and f.break_cd <= 0 and f.silence_ticks <= 0:
            self._enter_break_f(f)
            return
        if c in (CombatAction.WHITE_ATTACK, CombatAction.RELEASE_BLUE) and self._can_trigger_execution(f, opp):
            self._enter_execution(f, opp, events)
            return
        if c == CombatAction.DODGE and f.stamina >= f.dodge_cost - 1e-4:
            self._enter_dodge(f, opp, cmd, events, is_charge_cancel=False)
            return
        if (not in_water) and c == CombatAction.PARRY and f.stamina >= PARRY_STAMINA_COST - 1e-4:
            self._enter_parry(f, opp, cmd, events)
            return
        if c == CombatAction.GRAPPLE_PILLAR and f.grapple_cd <= 0 and f.grapple_charges > 0:
            self._enter_grapple(f, opp, cmd, to_pillar=True, events=events)
            return
        if c == CombatAction.GRAPPLE_ENEMY and f.grapple_cd <= 0 and f.grapple_charges > 0:
            self._enter_grapple(f, opp, cmd, to_pillar=False, events=events)
            return
        if (not in_water) and c == CombatAction.HEAL_C and f.heal_charges > 0 and f.hp < f.max_hp - 15.0:
            self._enter_healing(f, events)
            return
        if (not in_water) and c == CombatAction.HOLD_CHARGE:
            self._enter_charging(f, opp, cmd, events)
            return
        if in_water and c in (CombatAction.HOLD_CHARGE, CombatAction.PARRY, CombatAction.HEAL_C):
            if f.state_tick % 24 == 0:
                self._record_event(events, EventType.CHARGE_START, f.fighter_id, x=f.x, y=f.y, detail="water_block")
        if in_water and c == CombatAction.RELEASE_BLUE:
            # Tapping/releasing LMB in water executes crisp white slash instead of dropping input!
            self._enter_attack(f, opp, cmd, FighterState.WHITE_1, ws.white_1, 1, events)
            return
        if c == CombatAction.WHITE_ATTACK:
            self._enter_attack(f, opp, cmd, FighterState.WHITE_1, ws.white_1, 1, events)
            return

        mvx, mvy = self._compute_move_vec(f, opp, cmd)
        if mvx * mvx + mvy * mvy > 1e-4:
            f.state = FighterState.MOVE
            f.state_tick += 1
        else:
            f.state = FighterState.IDLE
            f.state_tick = 0
        f.facing = self._desired_facing(f, opp, cmd)

    # ------------------------------------------------------------------
    # Motion & Grapple Physics
    # ------------------------------------------------------------------
    def _integrate_motion(
        self, f: Fighter, opp: Fighter, cmd: ActionCommand, events: List[CombatEvent]
    ) -> None:
        st = f.state
        if st in (FighterState.KO, FighterState.HITSTUN, FighterState.DISARMED, FighterState.AEGIS_BROKEN):
            return
        if f.frozen_ticks > 0 or f.ice_block_ticks > 0:
            f.vx = 0.0
            f.vy = 0.0
            return

        w_mult = 0.55 if self.is_in_water(f.fighter_id) else 1.0
        if st in (FighterState.IDLE, FighterState.MOVE):
            mvx, mvy = self._compute_move_vec(f, opp, cmd)
            spd = MOVE_SPEED * f.speed_mult * w_mult
            f.vx, f.vy = mvx * spd, mvy * spd
            f.x += f.vx * DT
            f.y += f.vy * DT
            return

        if st == FighterState.HEALING:
            mvx, mvy = self._compute_move_vec(f, opp, cmd)
            spd = HEAL_MOVE_SPEED * f.speed_mult * w_mult
            f.vx, f.vy = mvx * spd, mvy * spd
            f.x += f.vx * DT
            f.y += f.vy * DT
            return

        if st == FighterState.CHARGING:
            mvx, mvy = self._compute_move_vec(f, opp, cmd)
            spd = CHARGE_MOVE_SPEED * f.speed_mult * w_mult
            f.vx, f.vy = mvx * spd, mvy * spd
            f.x += f.vx * DT
            f.y += f.vy * DT
            return

        if st == FighterState.CHUANG_BU:
            ws = get_weapon_spec(f.weapon_id)
            u = f.state_tick / max(1, f.state_duration)
            # Silky Naraka slide burst: snappy front acceleration easing into crisp control
            spd = ws.chuangbu_speed * (1.18 - 0.55 * u) * f.speed_mult * w_mult
            f.vx, f.vy = f.dodge_dir_x * spd, f.dodge_dir_y * spd
            f.x += f.vx * DT
            f.y += f.vy * DT
            return

        if st == FighterState.DODGE:
            spd = DODGE_SPEED * f.speed_mult * w_mult
            f.vx, f.vy = f.dodge_dir_x * spd, f.dodge_dir_y * spd
            f.x += f.vx * DT
            f.y += f.vy * DT
            # Issue #9 P2: 季沧海「火男顶人」— awakened dodge shoulder-bump ignites enemy!
            if (
                f.hero_id == "ji_canghai"
                and f.awakened_ticks > 0
                and f.state_tick == 4
                and f.floor == opp.floor
                and opp.state != FighterState.KO
                and opp.iframe_ticks <= 0
                and math.hypot(opp.x - f.x, opp.y - f.y) <= 62.0
            ):
                dealt = opp.apply_damage(24.0 * f.dmg_mult)
                opp.burn_ticks = max(opp.burn_ticks, 120)
                self._apply_knockback(opp, f.x, f.y, 78.0)
                if opp.state not in (FighterState.EXECUTION, FighterState.ULTIMATE_V, FighterState.DISARMED):
                    self._enter_hitstun(opp, 14, events)
                self._record_event(events, EventType.FIREBALL_HIT, f.fighter_id, target_id=opp.fighter_id, value=dealt, x=opp.x, y=opp.y, detail="tackle")
            return

        spec = f.current_attack_spec()
        if spec is not None and f.state_tick < spec.startup + spec.active:
            frac = 0.65 if f.state_tick < spec.startup else 1.0
            qubu = get_weapon_spec(f.weapon_id).qubu_lunge_bonus if f.state in (FighterState.BLUE_RELEASE_1, FighterState.BLUE_RELEASE_2) else 1.0
            spd = spec.lunge_speed * f.speed_mult * frac * qubu
            f.vx = math.cos(f.facing) * spd
            f.vy = math.sin(f.facing) * spd
            f.x += f.vx * DT
            f.y += f.vy * DT
            return

        if st == FighterState.GRAPPLE_CAST:
            self._step_grapple_cast(f, opp, events)
        elif st == FighterState.GRAPPLE_PULL_PILLAR:
            self._step_grapple_pull_pillar(f)
        elif st == FighterState.GRAPPLE_PULL_ENEMY:
            self._step_grapple_pull_enemy(f, opp, events)

    def _step_grapple_cast(self, f: Fighter, opp: Fighter, events: List[CombatEvent]) -> None:
        if f.grapple_kind == "retract":
            f.grapple_retract_ticks -= 1
            frac = max(0.0, f.grapple_retract_ticks / max(1, GRAPPLE_RETRACT_TICKS))
            f.grapple_tip_x = f.x + (f.grapple_tip_x - f.x) * frac
            f.grapple_tip_y = f.y + (f.grapple_tip_y - f.y) * frac
            if f.grapple_retract_ticks <= 0:
                f.clear_grapple()
                self._enter_idle(f)
            return

        prev_x, prev_y = f.grapple_tip_x, f.grapple_tip_y
        step = GRAPPLE_PROJECTILE_SPEED * DT
        new_x = prev_x + f.grapple_dir_x * step
        new_y = prev_y + f.grapple_dir_y * step
        layout = get_floor_layout(f.floor)

        # 1. Check collision with stone pillars FIRST
        best_p = -1
        best_d = 1e9
        for idx, (px, py, pr) in enumerate(layout.pillars):
            if segment_circle_intersects(prev_x, prev_y, new_x, new_y, px, py, pr + 6.0):
                d = math.hypot(px - f.x, py - f.y)
                if d < best_d:
                    best_d = d
                    best_p = idx
        if best_p >= 0:
            px, py, pr = layout.pillars[best_p]
            ang = math.atan2(f.y - py, f.x - px)
            safe_r = pr + FIGHTER_RADIUS + 8.0
            f.grapple_kind = "pillar"
            f.grapple_pillar_idx = best_p
            f.grapple_tip_x = px + math.cos(ang) * pr
            f.grapple_tip_y = py + math.sin(ang) * pr
            f.grapple_target_x = px + math.cos(ang) * safe_r
            f.grapple_target_y = py + math.sin(ang) * safe_r
            f.grapple_cd = GRAPPLE_COOLDOWN_TICKS
            f.state = FighterState.GRAPPLE_PULL_PILLAR
            f.state_tick = 0
            f.state_duration = 40
            if f.has_jade("feisuo"):
                f.post_grapple_blue_ticks = 180
            self._record_event(events, EventType.GRAPPLE_HIT_PILLAR, f.fighter_id, value=float(best_p), x=px, y=py)
            return

        # 2. Check collision with architectural screen walls (also valid grapple anchor!)
        for w in layout.walls:
            if segment_intersects_rect(prev_x, prev_y, new_x, new_y, w, pad=4.0):
                tx, ty = push_circle_out_of_rect(prev_x, prev_y, FIGHTER_RADIUS + 6.0, w)
                f.grapple_kind = "pillar"
                f.grapple_tip_x = max(w.x, min(new_x, w.x + w.w))
                f.grapple_tip_y = max(w.y, min(new_y, w.y + w.h))
                f.grapple_target_x = tx
                f.grapple_target_y = ty
                f.grapple_cd = GRAPPLE_COOLDOWN_TICKS
                f.state = FighterState.GRAPPLE_PULL_PILLAR
                f.state_tick = 0
                f.state_duration = 40
                if f.has_jade("feisuo"):
                    f.post_grapple_blue_ticks = 180
                self._record_event(events, EventType.GRAPPLE_HIT_PILLAR, f.fighter_id, x=f.grapple_tip_x, y=f.grapple_tip_y)
                return

        # 3. Check collision with opponent ON THE SAME FLOOR
        if f.floor == opp.floor and opp.state != FighterState.KO and opp.iframe_ticks <= 0:
            if segment_circle_intersects(prev_x, prev_y, new_x, new_y, opp.x, opp.y, FIGHTER_RADIUS + 10.0):
                f.grapple_kind = "enemy"
                f.grapple_tip_x = opp.x
                f.grapple_tip_y = opp.y
                f.grapple_cd = GRAPPLE_COOLDOWN_TICKS
                f.state = FighterState.GRAPPLE_PULL_ENEMY
                f.state_tick = 0
                f.state_duration = 42
                if f.has_jade("feisuo"):
                    f.post_grapple_blue_ticks = 180

                # TRUE NARAKA RULE: Grapple NEVER interrupts Blue Super-Armor!
                if (
                    not opp.blue_armor
                    and opp.state
                    not in (
                        FighterState.EXECUTION,
                        FighterState.ULTIMATE_V,
                        FighterState.BREAK_F,
                        FighterState.DISARMED,
                        FighterState.AEGIS_BROKEN,
                    )
                ):
                    self._enter_hitstun(opp, GRAPPLE_TARGET_STUN_TICKS, events)
                self._record_event(
                    events, EventType.GRAPPLE_HIT_ENEMY, f.fighter_id, target_id=opp.fighter_id, x=opp.x, y=opp.y
                )
                return

        # 4. Advance or stop at exact clicked/max range (hook ground anchor or retract)
        f.grapple_tip_x = new_x
        f.grapple_tip_y = new_y
        travel = math.hypot(new_x - f.grapple_origin_x, new_y - f.grapple_origin_y)
        cx, cy = clamp_to_floor(new_x, new_y, FIGHTER_RADIUS, f.floor)
        hit_boundary = math.hypot(cx - new_x, cy - new_y) > 4.0
        if hit_boundary:
            # Hooking the arena/room wall pulls cleanly to that perimeter point!
            f.grapple_kind = "pillar"
            f.grapple_tip_x = cx
            f.grapple_tip_y = cy
            f.grapple_target_x = cx
            f.grapple_target_y = cy
            f.grapple_cd = GRAPPLE_COOLDOWN_TICKS
            f.state = FighterState.GRAPPLE_PULL_PILLAR
            f.state_tick = 0
            f.state_duration = 40
            if f.has_jade("feisuo"):
                f.post_grapple_blue_ticks = 180
            self._record_event(events, EventType.GRAPPLE_HIT_PILLAR, f.fighter_id, x=cx, y=cy)
            return

        if travel >= f.grapple_max_dist or f.state_tick >= f.state_duration:
            # Official Naraka feature: grapple hooks the FLOOR/GROUND directly!
            if travel >= 28.0:
                tx, ty = clamp_to_floor(new_x, new_y, FIGHTER_RADIUS, f.floor)
                f.grapple_kind = "ground"
                f.grapple_tip_x = tx
                f.grapple_tip_y = ty
                f.grapple_target_x = tx
                f.grapple_target_y = ty
                f.grapple_cd = GRAPPLE_COOLDOWN_TICKS
                f.state = FighterState.GRAPPLE_PULL_PILLAR
                f.state_tick = 0
                f.state_duration = 40
                if f.has_jade("feisuo"):
                    f.post_grapple_blue_ticks = 180
                self._record_event(events, EventType.GROUND_GRAPPLE, f.fighter_id, x=tx, y=ty)
            else:
                f.grapple_kind = "retract"
                f.grapple_retract_ticks = GRAPPLE_RETRACT_TICKS
                f.grapple_cd = GRAPPLE_MISS_COOLDOWN_TICKS
                self._record_event(events, EventType.GRAPPLE_MISS, f.fighter_id, x=new_x, y=new_y)

    def _step_grapple_pull_pillar(self, f: Fighter) -> None:
        dx = f.grapple_target_x - f.x
        dy = f.grapple_target_y - f.y
        dist = math.hypot(dx, dy)
        step = GRAPPLE_PULL_SPEED * DT
        if dist <= max(14.0, step) or f.state_tick >= f.state_duration:
            f.x, f.y = f.grapple_target_x, f.grapple_target_y
            f.clear_grapple()
            self._enter_idle(f)
            return
        f.vx = (dx / dist) * GRAPPLE_PULL_SPEED
        f.vy = (dy / dist) * GRAPPLE_PULL_SPEED
        f.x += f.vx * DT
        f.y += f.vy * DT

    def _step_grapple_pull_enemy(self, f: Fighter, opp: Fighter, events: List[CombatEvent]) -> None:
        if f.floor != opp.floor:
            f.clear_grapple()
            self._enter_idle(f)
            return
        f.grapple_tip_x = opp.x
        f.grapple_tip_y = opp.y
        dx = opp.x - f.x
        dy = opp.y - f.y
        dist = math.hypot(dx, dy)
        if dist > 1e-4:
            f.facing = math.atan2(dy, dx)
        if dist <= FIGHTER_RADIUS * 2.0 + 30.0:
            if opp.iframe_ticks <= 0 and opp.state != FighterState.KO:
                if opp.blue_armor:
                    # Grapple strike into Blue Armor deals chip damage only, NO stagger!
                    chip = GRAPPLE_STRIKE_DAMAGE * f.dmg_mult * opp.blue_armor_chip_ratio
                    dealt = opp.apply_damage(chip)
                    self._record_event(
                        events, EventType.BLUE_ARMOR_ABSORB, opp.fighter_id, target_id=f.fighter_id, value=dealt, x=opp.x, y=opp.y
                    )
                else:
                    dmg = GRAPPLE_STRIKE_DAMAGE * f.dmg_mult * (AEGIS_BROKEN_DMG_MULT if opp.aegis_broken_ticks > 0 else 1.0)
                    dealt = opp.apply_damage(dmg)
                    f.add_rage(dealt * RAGE_ON_DEAL_DMG_RATIO)
                    opp.add_rage(dealt * RAGE_ON_TAKE_DMG_RATIO)
                    if opp.state not in (
                        FighterState.EXECUTION,
                        FighterState.ULTIMATE_V,
                        FighterState.BREAK_F,
                        FighterState.AEGIS_BROKEN,
                    ):
                        self._enter_hitstun(opp, GRAPPLE_STRIKE_HITSTUN, events)
                    self._apply_knockback(opp, f.x, f.y, 44.0)
                    self._record_event(
                        events, EventType.WHITE_HIT, f.fighter_id, target_id=opp.fighter_id, value=dealt, x=opp.x, y=opp.y, detail="grapple_strike"
                    )
            f.clear_grapple()
            self._enter_idle(f)
            return
        if f.state_tick >= f.state_duration:
            f.clear_grapple()
            self._enter_idle(f)
            return
        f.vx = (dx / dist) * GRAPPLE_PULL_SPEED
        f.vy = (dy / dist) * GRAPPLE_PULL_SPEED
        f.x += f.vx * DT
        f.y += f.vy * DT

    # ------------------------------------------------------------------
    # Collisions & Multi-Floor Environment
    # ------------------------------------------------------------------
    def _apply_knockback(self, target: Fighter, src_x: float, src_y: float, distance: float) -> None:
        dx = target.x - src_x
        dy = target.y - src_y
        d = math.hypot(dx, dy)
        ux, uy = (1.0, 0.0) if d < 1e-4 else (dx / d, dy / d)
        target.x += ux * distance
        target.y += uy * distance

    def _resolve_collisions(self) -> None:
        f0, f1 = self.fighters
        for _ in range(2):
            if f0.floor == f1.floor:
                dx = f1.x - f0.x
                dy = f1.y - f0.y
                dist = math.hypot(dx, dy)
                min_sep = FIGHTER_RADIUS * 2.0
                if dist < min_sep:
                    ux, uy = (1.0, 0.0) if dist < 1e-4 else (dx / dist, dy / dist)
                    overlap = (min_sep - dist) * 0.5
                    f0.x -= ux * overlap
                    f0.y -= uy * overlap
                    f1.x += ux * overlap
                    f1.y += uy * overlap

            for f in (f0, f1):
                layout = get_floor_layout(f.floor)
                for px, py, pr in layout.pillars:
                    pdx, pdy = f.x - px, f.y - py
                    pdist = math.hypot(pdx, pdy)
                    min_p = pr + FIGHTER_RADIUS
                    if pdist < min_p:
                        ux, uy = (1.0, 0.0) if pdist < 1e-4 else (pdx / pdist, pdy / pdist)
                        f.x = px + ux * min_p
                        f.y = py + uy * min_p
                for w in layout.walls:
                    f.x, f.y = push_circle_out_of_rect(f.x, f.y, FIGHTER_RADIUS, w)
                f.x, f.y = clamp_to_floor(f.x, f.y, FIGHTER_RADIUS, f.floor)

    def _resolve_environment(self, events: List[CombatEvent], cmds: Tuple[ActionCommand, ActionCommand] = (ActionCommand(), ActionCommand())) -> None:
        for i in (0, 1):
            f = self.fighters[i]
            opp = self.fighters[1 - i]
            if f.state == FighterState.KO:
                continue

            want_interact = bool(cmds[i].interact)
            # 0. Interactive [E] pickup of ground drops (disarmed weapons, boss loot, supplies!)
            picked_drop = False
            if want_interact and f.state in (FighterState.IDLE, FighterState.MOVE, FighterState.DODGE, FighterState.HITSTUN):
                best_idx = -1
                best_d = 1e9
                for idx_d, d in enumerate(self._ground_drops):
                    if d.floor != f.floor or d.kind == "loot_box":
                        continue
                    dist = math.hypot(d.x - f.x, d.y - f.y)
                    if dist <= INTERACT_RADIUS_PX and dist < best_d:
                        best_d = dist
                        best_idx = idx_d
                if best_idx >= 0:
                    d = self._ground_drops.pop(best_idx)
                    picked_drop = True
                    if d.kind == "weapon":
                        prev_w = f.weapon_id if not f.is_unarmed else ""
                        prev_r = f.weapon_rarity
                        f.weapon_id = d.weapon_id
                        f.weapon_rarity = d.rarity
                        f.is_unarmed = False
                        if self.on_pickup_weapon is not None:
                            self.on_pickup_weapon(f.fighter_id, d.weapon_id, d.rarity, (prev_w, prev_r) if prev_w else None)
                    elif d.kind == "heal":
                        f.heal_charges = min(6, f.heal_charges + d.amount)
                    elif d.kind == "grapple":
                        f.grapple_charges = min(f.grapple_max_charges + 2, f.grapple_charges + d.amount)
                    elif d.kind == "medkit":
                        f.heal(float(d.amount))
                    self._record_event(events, EventType.ITEM_PICKUP, f.fighter_id, x=d.x, y=d.y, detail=d.label, floor=f.floor)

            # 1. Floor portals (door / spiral stairs / cloud ladder / window drop)
            # In interactive play (`require_interact_for_portal=True`), requires [E] press!
            portal_trigger_ok = (want_interact and not picked_drop) if self.require_interact_for_portal else True
            if (
                portal_trigger_ok
                and self.multi_floor_enabled
                and f.floor_cd <= 0
                and f.state in (FighterState.IDLE, FighterState.MOVE, FighterState.DODGE)
            ):
                layout = get_floor_layout(f.floor)
                rad_pad = 28.0 if self.require_interact_for_portal else 0.0
                for p in layout.portals:
                    if self.require_interact_for_portal and abs(p.target_floor - f.floor) != 1:
                        continue  # Strictly adjacent floors only (|target - cur| == 1)!
                    if p.target_floor > self._max_unlocked_floor:
                        continue  # Locked higher floor until Boss is cleared!
                    if math.hypot(f.x - p.x, f.y - p.y) <= p.radius + rad_pad:
                        old_floor = f.floor
                        f.floor = p.target_floor
                        f.x, f.y = p.dest_x, p.dest_y
                        f.floor_cd = FLOOR_TRANSITION_COOLDOWN_TICKS
                        f.clear_grapple()
                        self._record_event(
                            events,
                            EventType.FLOOR_CHANGE,
                            f.fighter_id,
                            value=float(f.floor),
                            x=f.x,
                            y=f.y,
                            detail=f"{old_floor}->{f.floor}",
                            floor=f.floor,
                        )
                        break

            # 2. Stealth bamboo grove: charging or readying parry stays hidden quietly!
            # Only releasing swings/skills/grapples or walking within BAMBOO_REVEAL_DIST breaks stealth.
            in_b = is_in_bamboo(f.x, f.y, f.floor)
            near_opp = f.floor == opp.floor and math.hypot(opp.x - f.x, opp.y - f.y) <= BAMBOO_REVEAL_DIST
            noisy = f.state not in (
                FighterState.IDLE,
                FighterState.MOVE,
                FighterState.HEALING,
                FighterState.CHARGING,
                FighterState.PARRY,
            )
            f.in_stealth = bool(in_b and not near_opp and not noisy)

            # 3. Soul Bloom (返魂花) pickup
            for b in self._blooms:
                if b.active and b.floor == f.floor and math.hypot(f.x - b.x, f.y - b.y) <= SOUL_BLOOM_RADIUS + FIGHTER_RADIUS:
                    max_heal_charges = HEAL_MAX_CHARGES + (1 if f.has_jade("qingnang") else 0)
                    if f.hp < f.max_hp - 5.0 or f.heal_charges < max_heal_charges:
                        healed = f.heal(SOUL_BLOOM_HEAL)
                        f.heal_charges = min(max_heal_charges, f.heal_charges + 1)
                        b.active = False
                        b.respawn_ticks = SOUL_BLOOM_RESPAWN_TICKS
                        self._record_event(
                            events, EventType.SOUL_BLOOM_PICKUP, f.fighter_id, value=healed, x=b.x, y=b.y, floor=f.floor
                        )

            # 4. Blade Shrine (剑意碑) pickup — contested spatial buff!
            for sh in self._shrines:
                if sh.active and sh.floor == f.floor and math.hypot(f.x - sh.x, f.y - sh.y) <= BLADE_SHRINE_RADIUS + FIGHTER_RADIUS:
                    f.shrine_ticks = BLADE_SHRINE_DURATION_TICKS
                    sh.active = False
                    sh.respawn_ticks = BLADE_SHRINE_RESPAWN_TICKS
                    self._record_event(
                        events, EventType.SHRINE_PICKUP, f.fighter_id, value=float(BLADE_SHRINE_DURATION_TICKS), x=sh.x, y=sh.y, floor=f.floor
                    )

    # ------------------------------------------------------------------
    # Authentic Naraka Hero Projectiles, Ice Cocoon & Tether Resolution
    # ------------------------------------------------------------------
    def _spawn_projectile(
        self,
        owner: Fighter,
        kind: str,
        speed: float,
        radius: float,
        life_ticks: int,
        damage: float,
        knockback_px: float,
        burn_ticks: int = 0,
        silence_ticks: int = 0,
    ) -> None:
        ux, uy = math.cos(owner.facing), math.sin(owner.facing)
        self._projectiles.append(
            _ProjectileState(
                proj_id=self._next_proj_id,
                owner_id=owner.fighter_id,
                kind=kind,
                floor=owner.floor,
                x=owner.x + ux * 26.0,
                y=owner.y + uy * 26.0,
                vx=ux * speed,
                vy=uy * speed,
                radius=radius,
                life_ticks=life_ticks,
                max_life=life_ticks,
                facing=owner.facing,
                damage=damage,
                knockback_px=knockback_px,
                burn_ticks=burn_ticks,
                silence_ticks=silence_ticks,
            )
        )
        self._next_proj_id += 1

    def _step_projectiles(self, events: List[CombatEvent]) -> None:
        alive: List[_ProjectileState] = []
        for p in self._projectiles:
            p.life_ticks -= 1
            if p.life_ticks <= 0 or p.hit_done:
                continue
            prev_x, prev_y = p.x, p.y
            p.x += p.vx * DT
            p.y += p.vy * DT

            # Stop on pillars / walls / floor edge
            layout = get_floor_layout(p.floor)
            blocked = False
            for px, py, pr in layout.pillars:
                if segment_circle_intersects(prev_x, prev_y, p.x, p.y, px, py, pr + p.radius * 0.5):
                    blocked = True
                    break
            if not blocked:
                for w in layout.walls:
                    if segment_intersects_rect(prev_x, prev_y, p.x, p.y, w, pad=p.radius * 0.3):
                        blocked = True
                        break
            if not blocked:
                cx, cy = clamp_to_floor(p.x, p.y, p.radius * 0.3, p.floor)
                if math.hypot(cx - p.x, cy - p.y) > 4.0:
                    blocked = True
            if blocked:
                if p.kind == "fireball":
                    self._record_event(events, EventType.FIREBALL_HIT, p.owner_id, target_id=-1, x=p.x, y=p.y, detail="wall")
                continue

            owner = self.fighters[p.owner_id]
            opp = self.fighters[1 - p.owner_id]
            if (
                opp.floor == p.floor
                and opp.state != FighterState.KO
                and opp.iframe_ticks <= 0
                and segment_circle_intersects(prev_x, prev_y, p.x, p.y, opp.x, opp.y, FIGHTER_RADIUS + p.radius)
            ):
                dealt = opp.apply_damage(p.damage * owner.dmg_mult)
                owner.add_rage(dealt * RAGE_ON_DEAL_DMG_RATIO)
                opp.add_rage(dealt * RAGE_ON_TAKE_DMG_RATIO)
                opp.blue_armor = False
                if p.burn_ticks > 0:
                    opp.burn_ticks = max(opp.burn_ticks, p.burn_ticks)
                if p.silence_ticks > 0:
                    opp.silence_ticks = max(opp.silence_ticks, p.silence_ticks)
                if opp.max_aegis > 0 and opp.aegis > 0:
                    aegis_dmg = 62.0 if p.kind == "fireball" else (60.0 if p.kind == "blade_wave" else 42.0)
                    opp.aegis = max(0.0, opp.aegis - aegis_dmg)
                    if opp.aegis <= 0.0:
                        self._enter_aegis_broken(opp, owner, events)
                if opp.state not in (
                    FighterState.EXECUTION,
                    FighterState.ULTIMATE_V,
                    FighterState.AEGIS_BROKEN,
                    FighterState.DISARMED,
                ):
                    self._enter_hitstun(opp, 28, events)
                self._apply_knockback(opp, p.x - p.vx * DT, p.y - p.vy * DT, p.knockback_px)
                self._resolve_collisions()
                self.hitstop_ticks = max(self.hitstop_ticks, 5)
                if p.kind == "fireball":
                    ev_type = EventType.FIREBALL_HIT
                    ev_det = f"{owner.hero_id}:fireball"
                elif p.kind == "blade_wave":
                    ev_type = EventType.BLUE_HIT
                    ev_det = "shihun_wave"
                else:
                    ev_type = EventType.BREAK_F_TRIGGER
                    ev_det = f"{owner.hero_id}:{p.kind}"
                self._record_event(
                    events, ev_type, p.owner_id, target_id=opp.fighter_id, value=dealt, x=opp.x, y=opp.y,
                    detail=ev_det,
                )
                continue
            alive.append(p)
        self._projectiles = alive

    def _shatter_ice_block(self, f: Fighter, opp: Fighter, events: List[CombatEvent]) -> None:
        hs = get_hero_spec(f.hero_id)
        rad = 158.0
        if f.floor == opp.floor and math.hypot(opp.x - f.x, opp.y - f.y) <= rad and opp.state != FighterState.KO and opp.iframe_ticks <= 0:
            dealt = opp.apply_damage(hs.f_damage * f.dmg_mult)
            opp.chill_ticks = max(opp.chill_ticks, hs.f_chill_ticks)
            f.add_rage(dealt * RAGE_ON_DEAL_DMG_RATIO)
            self._apply_knockback(opp, f.x, f.y, 130.0)
            self._resolve_collisions()
            self._record_event(events, EventType.ICE_SHATTER, f.fighter_id, target_id=opp.fighter_id, value=dealt, x=f.x, y=f.y, detail="shatter")
        else:
            self._record_event(events, EventType.ICE_SHATTER, f.fighter_id, target_id=-1, x=f.x, y=f.y, detail="shatter")

    def _resolve_tethers(self, events: List[CombatEvent]) -> None:
        """宁红夜「赤练无明」Yin-Yang Serpent Eye tether: break behind pillar/wall OR detonate stun!"""
        for i in (0, 1):
            f = self.fighters[i]
            if f.tether_ticks <= 0:
                continue
            opp = self.fighters[1 - i]
            if f.state == FighterState.KO or opp.state == FighterState.KO or f.floor != opp.floor:
                f.tether_ticks = 0
                f.tether_broken_ticks = 22
                self._record_event(events, EventType.HERO_TETHER_BREAK, f.fighter_id, target_id=opp.fighter_id, x=opp.x, y=opp.y)
                continue
            dist = math.hypot(opp.x - f.x, opp.y - f.y)
            if dist > 560.0 or floor_los_blocked(f.x, f.y, opp.x, opp.y, f.floor):
                f.tether_ticks = 0
                f.tether_broken_ticks = 26
                self._record_event(events, EventType.HERO_TETHER_BREAK, f.fighter_id, target_id=opp.fighter_id, x=opp.x, y=opp.y, detail="los_break")
                continue
            f.tether_ticks -= 1
            if f.tether_ticks <= 0:
                # DETONATE Yin-Yang Eye: heavy stun + 4s silence + Aegis shatter!
                dealt = opp.apply_damage(95.0 * f.dmg_mult)
                opp.silence_ticks = max(opp.silence_ticks, 240)
                opp.blue_armor = False
                if opp.max_aegis > 0 and opp.aegis > 0:
                    opp.aegis = max(0.0, opp.aegis - 140.0)
                    if opp.aegis <= 0.0:
                        self._enter_aegis_broken(opp, f, events)
                if opp.state not in (FighterState.EXECUTION, FighterState.AEGIS_BROKEN):
                    self._enter_hitstun(opp, 108, events)
                self._apply_knockback(opp, f.x, f.y, 120.0)
                self._resolve_collisions()
                self.hitstop_ticks = max(self.hitstop_ticks, HEAVY_HITSTOP_TICKS)
                self._record_event(
                    events, EventType.HERO_TETHER_DETONATE, f.fighter_id, target_id=opp.fighter_id,
                    value=dealt, x=opp.x, y=opp.y, detail="chilian_detonate",
                )

    # ------------------------------------------------------------------
    # AoE & Melee Combat Resolution
    # ------------------------------------------------------------------
    def _resolve_aoe_skills(self, f: Fighter, opp: Fighter, events: List[CombatEvent]) -> None:
        hs = get_hero_spec(f.hero_id)
        if f.state == FighterState.BREAK_F and not f.aoe_triggered:
            if f.state_tick >= BREAK_STARTUP_TICKS:
                f.aoe_triggered = True
                ev_detail = f"{f.hero_id}:{hs.f_name}"

                # 1. 宁红夜「昆仑诀」: close seal wave + forward crimson-violet palm projectile!
                if f.hero_id == "ning_hongye":
                    self._spawn_projectile(
                        f, "kunlun_wave", speed=660.0, radius=24.0, life_ticks=26,
                        damage=hs.f_damage, knockback_px=155.0, silence_ticks=hs.f_silence_ticks,
                    )
                    if f.floor == opp.floor and math.hypot(opp.x - f.x, opp.y - f.y) <= 92.0 and opp.state != FighterState.KO and opp.iframe_ticks <= 0:
                        dealt = opp.apply_damage(26.0 * f.dmg_mult)
                        opp.silence_ticks = max(opp.silence_ticks, hs.f_silence_ticks)
                        opp.blue_armor = False
                        if opp.state not in (FighterState.EXECUTION, FighterState.ULTIMATE_V, FighterState.AEGIS_BROKEN):
                            self._enter_hitstun(opp, BREAK_HITSTUN_TICKS, events)
                        self._apply_knockback(opp, f.x, f.y, 145.0)
                        self._resolve_collisions()
                        self._record_event(events, EventType.BREAK_F_TRIGGER, f.fighter_id, target_id=opp.fighter_id, value=dealt, x=f.x, y=f.y, detail=ev_detail)
                    else:
                        self._record_event(events, EventType.BREAK_F_TRIGGER, f.fighter_id, target_id=-1, x=f.x, y=f.y, detail=ev_detail)
                    return

                # 2. 季沧海「燎原劲」: roaring forward fireball + close defensive knockback pulse!
                if f.hero_id == "ji_canghai":
                    self._spawn_projectile(
                        f, "fireball", speed=600.0, radius=22.0, life_ticks=48,
                        damage=hs.f_damage, knockback_px=210.0, burn_ticks=hs.f_burn_ticks,
                    )
                    if f.floor == opp.floor and math.hypot(opp.x - f.x, opp.y - f.y) <= 84.0 and opp.state != FighterState.KO and opp.iframe_ticks <= 0:
                        opp.blue_armor = False
                        opp.burn_ticks = max(opp.burn_ticks, hs.f_burn_ticks)
                        self._apply_knockback(opp, f.x, f.y, 130.0)
                        self._resolve_collisions()
                    self._record_event(events, EventType.BREAK_F_TRIGGER, f.fighter_id, target_id=-1, x=f.x, y=f.y, detail=ev_detail)
                    return

                # 3. 顾清寒「飞影剑」(while awakened with charges) OR「冰心诀」(hexagonal ice cocoon)!
                if f.hero_id == "gu_qinghan":
                    if f.awakened_ticks > 0 and f.state_duration <= BREAK_STARTUP_TICKS + BREAK_ACTIVE_TICKS + BREAK_RECOVERY_TICKS and f.break_cd <= 24:
                        # High-speed piercing frost-blade dash freezing enemy solid!
                        ox, oy = f.x, f.y
                        dash_dist = 225.0
                        f.x += math.cos(f.facing) * dash_dist
                        f.y += math.sin(f.facing) * dash_dist
                        self._resolve_collisions()
                        f.iframe_ticks = max(f.iframe_ticks, 16)
                        if (
                            f.floor == opp.floor
                            and opp.state != FighterState.KO
                            and segment_circle_intersects(ox, oy, f.x, f.y, opp.x, opp.y, FIGHTER_RADIUS + 26.0)
                        ):
                            dealt = opp.apply_damage(68.0 * f.dmg_mult)
                            opp.frozen_ticks = max(opp.frozen_ticks, 84)  # Solid 1.4s crystal freeze!
                            opp.chill_ticks = max(opp.chill_ticks, 240)
                            opp.blue_armor = False
                            if opp.max_aegis > 0 and opp.aegis > 0:
                                opp.aegis = max(0.0, opp.aegis - 80.0)
                                if opp.aegis <= 0.0:
                                    self._enter_aegis_broken(opp, f, events)
                            self.hitstop_ticks = max(self.hitstop_ticks, 6)
                            self._record_event(events, EventType.FROST_DASH, f.fighter_id, target_id=opp.fighter_id, value=dealt, x=ox, y=oy, detail=f"{f.x:.1f},{f.y:.1f}")
                        else:
                            self._record_event(events, EventType.FROST_DASH, f.fighter_id, target_id=-1, x=ox, y=oy, detail=f"{f.x:.1f},{f.y:.1f}")
                        return
                    # Base F: encase self in literal hexagonal Ice Crystal Cocoon for 1.2s!
                    f.ice_block_ticks = 72
                    f.iframe_ticks = max(f.iframe_ticks, 72)
                    f.burn_ticks = 0
                    f.silence_ticks = 0
                    self._record_event(events, EventType.BREAK_F_TRIGGER, f.fighter_id, target_id=-1, x=f.x, y=f.y, detail=ev_detail)
                    return

                rad = BREAK_RADIUS * hs.f_radius_mult
                if f.floor == opp.floor and math.hypot(opp.x - f.x, opp.y - f.y) <= rad and opp.state != FighterState.KO and opp.iframe_ticks <= 0:
                    dealt = opp.apply_damage(hs.f_damage * f.dmg_mult)
                    f.add_rage(dealt * RAGE_ON_DEAL_DMG_RATIO)
                    opp.add_rage(dealt * RAGE_ON_TAKE_DMG_RATIO)
                    opp.blue_armor = False
                    if opp.state not in (FighterState.EXECUTION, FighterState.ULTIMATE_V, FighterState.AEGIS_BROKEN):
                        self._enter_hitstun(opp, BREAK_HITSTUN_TICKS, events)
                    self._apply_knockback(opp, f.x, f.y, BREAK_KNOCKBACK_PX * hs.f_knockback_mult)
                    self._resolve_collisions()
                    self.hitstop_ticks = max(self.hitstop_ticks, 4)
                    self._record_event(events, EventType.BREAK_F_TRIGGER, f.fighter_id, target_id=opp.fighter_id, value=dealt, x=f.x, y=f.y, detail=ev_detail)
                else:
                    self._record_event(events, EventType.BREAK_F_TRIGGER, f.fighter_id, target_id=-1, x=f.x, y=f.y, detail=ev_detail)
            return

        if f.state == FighterState.ULTIMATE_V and not f.aoe_triggered:
            if f.state_tick >= ULT_STARTUP_TICKS:
                f.aoe_triggered = True
                # 顾清寒「冰寒飞影」: crisp directional frost-blink dash leaving crystal trail!
                if hs.v_dash_px > 0.0:
                    f.x += math.cos(f.facing) * hs.v_dash_px
                    f.y += math.sin(f.facing) * hs.v_dash_px
                    self._resolve_collisions()
                ev_detail = f"{f.hero_id}:{hs.v_name}"
                # 宁红夜「赤练无明」: lock Serpent-Eye Tether onto visible enemy within 520px!
                if (
                    f.hero_id == "ning_hongye"
                    and f.floor == opp.floor
                    and opp.state != FighterState.KO
                    and math.hypot(opp.x - f.x, opp.y - f.y) <= 520.0
                    and not floor_los_blocked(f.x, f.y, opp.x, opp.y, f.floor)
                ):
                    f.tether_ticks = 168  # 2.8s lock-on before stun detonation!
                    self._record_event(events, EventType.HERO_TETHER_LOCK, f.fighter_id, target_id=opp.fighter_id, x=f.x, y=f.y, detail=ev_detail)
                if f.floor == opp.floor and math.hypot(opp.x - f.x, opp.y - f.y) <= ULT_RADIUS and opp.state != FighterState.KO:
                    dealt = opp.apply_damage(hs.v_damage * f.base_dmg_mult)
                    opp.add_rage(dealt * RAGE_ON_TAKE_DMG_RATIO)
                    opp.blue_armor = False
                    if hs.v_chill_ticks > 0:
                        opp.chill_ticks = max(opp.chill_ticks, hs.v_chill_ticks)
                    if hs.v_burn_ticks > 0:
                        opp.burn_ticks = max(opp.burn_ticks, hs.v_burn_ticks)
                    if opp.max_aegis > 0 and opp.aegis > 0:
                        opp.aegis = max(0.0, opp.aegis - 110.0)
                        if opp.aegis <= 0.0:
                            self._enter_aegis_broken(opp, f, events)
                    if opp.state not in (FighterState.EXECUTION, FighterState.AEGIS_BROKEN):
                        self._enter_hitstun(opp, ULT_HITSTUN_TICKS, events)
                    kb_ult = 110.0 if f.hero_id == "gu_qinghan" else ULT_KNOCKBACK_PX
                    self._apply_knockback(opp, f.x, f.y, kb_ult)
                    self._resolve_collisions()
                    self.hitstop_ticks = max(self.hitstop_ticks, HEAVY_HITSTOP_TICKS)
                    self._record_event(events, EventType.ULTIMATE_V_TRIGGER, f.fighter_id, target_id=opp.fighter_id, value=dealt, x=f.x, y=f.y, detail=ev_detail)
                else:
                    self._record_event(events, EventType.ULTIMATE_V_TRIGGER, f.fighter_id, target_id=-1, x=f.x, y=f.y, detail=ev_detail)

    def _in_arc(self, att: Fighter, tgt: Fighter, range_px: float, arc_deg: float) -> bool:
        if att.floor != tgt.floor:
            return False
        dx, dy = tgt.x - att.x, tgt.y - att.y
        dist = math.hypot(dx, dy)
        if dist > range_px + FIGHTER_RADIUS:
            return False
        if dist < 1e-4:
            return True
        return abs(_angle_diff(math.atan2(dy, dx), att.facing)) <= math.radians(arc_deg) * 0.5

    def _can_parry_angle(self, dfn: Fighter, att: Fighter) -> bool:
        dx, dy = att.x - dfn.x, att.y - dfn.y
        if dx * dx + dy * dy < 1e-4:
            return True
        return abs(_angle_diff(math.atan2(dy, dx), dfn.facing)) <= math.radians(PARRY_ARC_DEG) * 0.5

    def _resolve_melee_combat(self, events: List[CombatEvent]) -> None:
        f0, f1 = self.fighters
        if f0.state == FighterState.KO or f1.state == FighterState.KO or f0.floor != f1.floor:
            return

        # 长枪「哪吒闹海」: 3 rapid piercing thrusts inside active window (every 4 ticks)!
        for f in (f0, f1):
            ws = get_weapon_spec(f.weapon_id)
            if f.state == FighterState.BLUE_RELEASE_1 and ws.blue_1_is_thrust and ws.blue_1_hits > 1:
                sp = ws.blue_1
                if f.is_active_attack_frame():
                    hit_slot = (f.state_tick - sp.startup) // 4
                    if hit_slot > f.multi_hits_done and f.multi_hits_done < ws.blue_1_hits:
                        f.has_hit_current_swing = False
                        f.multi_hits_done = hit_slot
                        # Keep defender vulnerable across all 3 rapid thrusts!
                        other = f1 if f is f0 else f0
                        other.iframe_ticks = 0

        spec0 = f0.current_attack_spec() if f0.is_active_attack_frame() and not f0.has_hit_current_swing else None
        spec1 = f1.current_attack_spec() if f1.is_active_attack_frame() and not f1.has_hit_current_swing else None

        hit0 = spec0 is not None and self._in_arc(f0, f1, spec0.range_px, spec0.arc_deg)
        hit1 = spec1 is not None and self._in_arc(f1, f0, spec1.range_px, spec1.arc_deg)

        if hit0 and hit1:
            if f0.is_attacking_white() and f1.is_attacking_white():
                self._trigger_clash(f0, f1, "white_clash", 48.0, events)
                return
            if f0.is_attacking_blue() and f1.is_attacking_blue():
                self._trigger_clash(f0, f1, "blue_clash", 85.0, events)
                return

        # Blue priority: resolve Blue attacks before White if both overlap!
        order = ((f0, f1, spec0, hit0), (f1, f0, spec1, hit1))
        if hit1 and spec1 is not None and spec1.is_blue and not (spec0 is not None and spec0.is_blue):
            order = ((f1, f0, spec1, hit1), (f0, f1, spec0, hit0))

        for att, dfn, spec, did_hit in order:
            if did_hit and spec is not None and att.state not in (FighterState.HITSTUN, FighterState.DISARMED, FighterState.AEGIS_BROKEN):
                self._apply_melee_hit(att, dfn, spec, events)

    def _trigger_clash(self, f0: Fighter, f1: Fighter, detail: str, bounce_px: float, events: List[CombatEvent]) -> None:
        f0.has_hit_current_swing = True
        f1.has_hit_current_swing = True
        f0.add_rage(RAGE_ON_CLASH)
        f1.add_rage(RAGE_ON_CLASH)
        self.hitstop_ticks = max(self.hitstop_ticks, CLASH_HITSTOP_TICKS)
        mid_x, mid_y = (f0.x + f1.x) * 0.5, (f0.y + f1.y) * 0.5
        self._apply_knockback(f0, mid_x, mid_y, bounce_px * 0.5)
        self._apply_knockback(f1, mid_x, mid_y, bounce_px * 0.5)
        self._resolve_collisions()
        self._record_event(events, EventType.CLASH, f0.fighter_id, target_id=f1.fighter_id, x=mid_x, y=mid_y, detail=detail)

    def _apply_melee_hit(self, att: Fighter, dfn: Fighter, spec: AttackSpec, events: List[CombatEvent]) -> None:
        if att.has_hit_current_swing or dfn.state == FighterState.KO or dfn.iframe_ticks > 0:
            return

        # 1. Blue attack (BLUE_1 / BLUE_2 / WHITE_3) vs Active Parry -> PARRY_SUCCESS + TRUE DISARM DROP!
        if spec.is_blue and dfn.state == FighterState.PARRY and dfn.parry_active and self._can_parry_angle(dfn, att):
            att.has_hit_current_swing = True
            dropped_info = ""
            if not att.is_unarmed:
                # Physically drop attacker's weapon onto the floor — bare-handed until picked up with [E]!
                ang_drop = math.atan2(att.y - dfn.y, att.x - dfn.x) + 0.55
                dx_d = att.x + math.cos(ang_drop) * 76.0
                dy_d = att.y + math.sin(ang_drop) * 76.0
                lbl = get_weapon_display_name(att.weapon_id, att.weapon_rarity)
                self.spawn_ground_drop(
                    kind="weapon", floor=att.floor, x=dx_d, y=dy_d,
                    weapon_id=att.weapon_id, rarity=att.weapon_rarity,
                    owner_id=att.fighter_id, label=lbl,
                )
                if self.on_drop_weapon is not None:
                    self.on_drop_weapon(att.fighter_id, att.weapon_id, att.weapon_rarity)
                att.is_unarmed = True
                att.weapon_id = "unarmed"
                dropped_info = lbl
            self._enter_disarmed(att)
            att.add_rage(RAGE_ON_BEING_PARRIED)

            dfn.parry_succeeded = True
            self._enter_idle(dfn)
            dfn.add_rage(RAGE_ON_PARRY_SUCCESS)
            dfn.can_execute_ticks = EXECUTION_WINDOW_TICKS
            jinshi_healed = 0.0
            if dfn.has_jade("jinshi"):
                jinshi_healed = dfn.heal(180.0)

            # Crisp recoil knockback so disarm stagger feels weighty & unmistakable!
            self._apply_knockback(att, dfn.x, dfn.y, 85.0)
            self._resolve_collisions()

            self.hitstop_ticks = max(self.hitstop_ticks, PARRY_HITSTOP_TICKS)
            mid_x, mid_y = (att.x + dfn.x) * 0.5, (att.y + dfn.y) * 0.5
            parry_det = f"jinshi:+{int(round(jinshi_healed))}" if dfn.has_jade("jinshi") else ""
            self._record_event(events, EventType.PARRY_SUCCESS, dfn.fighter_id, target_id=att.fighter_id, x=mid_x, y=mid_y, detail=parry_det)
            if dropped_info:
                self._record_event(events, EventType.WEAPON_DROP, att.fighter_id, x=dx_d, y=dy_d, detail=dropped_info)

            # Showdown Aegis huge shatter on Parry!
            if att.max_aegis > 0 and att.aegis > 0:
                att.aegis = max(0.0, att.aegis - PARRY_AEGIS_SHATTER)
                if att.aegis <= 0.0:
                    self._enter_aegis_broken(att, dfn, events)
            return

        # 2. White attack vs True Blue Super-Armor -> chip damage only, NEVER interrupts!
        if not spec.is_blue and att.state != FighterState.EXECUTION and dfn.blue_armor:
            att.has_hit_current_swing = True
            chip = spec.damage * att.dmg_mult * dfn.blue_armor_chip_ratio
            dealt = dfn.apply_damage(chip)
            att.add_rage(dealt * RAGE_ON_DEAL_DMG_RATIO)
            dfn.add_rage(dealt * RAGE_ON_TAKE_DMG_RATIO)
            self._record_event(
                events, EventType.BLUE_ARMOR_ABSORB, dfn.fighter_id, target_id=att.fighter_id, value=dealt, x=dfn.x, y=dfn.y,
                detail="jingang" if dfn.has_jade("jingang") else "",
            )
            return

        # 3. Clean Hit
        was_parry = dfn.state == FighterState.PARRY
        was_healing = dfn.state == FighterState.HEALING
        att.has_hit_current_swing = True
        aegis_mult = AEGIS_BROKEN_DMG_MULT if dfn.aegis_broken_ticks > 0 else 1.0
        pojun_mult = 1.25 if (att.has_jade("pojun") and dfn.state in (FighterState.DISARMED, FighterState.AEGIS_BROKEN)) else 1.0
        raw_dmg = spec.damage * att.dmg_mult * aegis_mult * pojun_mult
        dealt = dfn.apply_damage(raw_dmg)
        lianhuan_proc = False
        if not spec.is_blue and att.has_jade("lianhuan"):
            att.stamina = min(att.max_stamina, att.stamina + 10.0)
            lianhuan_proc = True
        att.add_rage(dealt * RAGE_ON_DEAL_DMG_RATIO)
        dfn.add_rage(dealt * RAGE_ON_TAKE_DMG_RATIO)

        # Shave Showdown Aegis shield
        if dfn.max_aegis > 0 and dfn.aegis > 0 and att.state != FighterState.EXECUTION:
            dfn.aegis = max(0.0, dfn.aegis - spec.aegis_damage)
            if dfn.aegis <= 0.0:
                self._enter_aegis_broken(dfn, att, events)

        if dfn.state not in (
            FighterState.EXECUTION,
            FighterState.ULTIMATE_V,
            FighterState.BREAK_F,
            FighterState.AEGIS_BROKEN,
            FighterState.DISARMED,
        ):
            self._enter_hitstun(dfn, spec.hitstun, events)
            att_ws = get_weapon_spec(att.weapon_id)
            is_mid_flurry = (
                att.state == FighterState.BLUE_RELEASE_1
                and att_ws.blue_1_is_thrust
                and att.multi_hits_done < att_ws.blue_1_hits - 1
            )
            if not is_mid_flurry and att.state in (
                FighterState.WHITE_3,
                FighterState.BLUE_RELEASE_1,
                FighterState.BLUE_RELEASE_2,
                FighterState.EXECUTION,
            ):
                dfn.iframe_ticks = max(dfn.iframe_ticks, spec.hitstun + 8)

        self._apply_knockback(dfn, att.x, att.y, spec.knockback_px)
        self._resolve_collisions()

        detail_tag = "vs_heal" if was_healing else ("vs_parry" if was_parry else "")
        if lianhuan_proc:
            detail_tag = f"{detail_tag}:lianhuan" if detail_tag else "lianhuan"
        if att.state == FighterState.EXECUTION:
            self.hitstop_ticks = max(self.hitstop_ticks, HEAVY_HITSTOP_TICKS)
            self._record_event(events, EventType.EXECUTION_HIT, att.fighter_id, target_id=dfn.fighter_id, value=dealt, x=dfn.x, y=dfn.y)
        elif spec.is_blue:
            self.hitstop_ticks = max(self.hitstop_ticks, HEAVY_HITSTOP_TICKS)
            self._record_event(events, EventType.BLUE_HIT, att.fighter_id, target_id=dfn.fighter_id, value=dealt, x=dfn.x, y=dfn.y, detail=detail_tag)
        else:
            self._record_event(events, EventType.WHITE_HIT, att.fighter_id, target_id=dfn.fighter_id, value=dealt, x=dfn.x, y=dfn.y, detail=detail_tag)

    def _check_round_end(self, events: List[CombatEvent]) -> None:
        f0, f1 = self.fighters
        winner = -1
        ended = False
        if f0.hp <= 0.0 and f1.hp <= 0.0:
            f0.state = FighterState.KO
            f1.state = FighterState.KO
            ended = True
        elif f0.hp <= 0.0:
            f0.state = FighterState.KO
            winner = 1
            ended = True
        elif f1.hp <= 0.0:
            f1.state = FighterState.KO
            winner = 0
            ended = True
        elif self.time_left_ticks <= 0:
            if f0.hp > f1.hp + 1e-4:
                winner = 0
            elif f1.hp > f0.hp + 1e-4:
                winner = 1
            ended = True

        if not ended:
            return

        self.round_over = True
        self.round_winner = winner
        self.round_banner_ticks = 0
        # Always clear hitstop, pending execute icons, tethers, awakening & projectiles on round/match end
        # so VFX never freeze or stack across post-boss loot_phase!
        self.hitstop_ticks = 0
        self._projectiles.clear()
        for f in (f0, f1):
            f.can_execute_ticks = 0
            f.tether_ticks = 0
            f.ice_block_ticks = 0
            f.awakened_ticks = 0
        if winner in (0, 1):
            self.scores[winner] += 1

        self._record_event(
            events, EventType.ROUND_END, winner, value=float(self.round_index), detail="ko" if (f0.hp <= 0.0 or f1.hp <= 0.0) else "timeout"
        )
        if self.single_round:
            self.match_over = True
            self.match_winner = winner
            self._record_event(events, EventType.MATCH_END, winner)
        elif self.scores[0] >= BO3_WINS_NEEDED:
            self.match_over = True
            self.match_winner = 0
            self._record_event(events, EventType.MATCH_END, 0)
        elif self.scores[1] >= BO3_WINS_NEEDED:
            self.match_over = True
            self.match_winner = 1
            self._record_event(events, EventType.MATCH_END, 1)
