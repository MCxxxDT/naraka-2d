"""Comprehensive unit tests for the headless 60Hz combat engine and RL environment."""

from __future__ import annotations

import math
import sys
import time

import numpy as np

from blade_mind.core.config import (
    ARENA_CENTER,
    ARENA_RADIUS,
    AWAKEN_DURATION_TICKS,
    BLUE_1,
    BLUE_ARMOR_CHIP_RATIO,
    BO3_WINS_NEEDED,
    CHARGE_ARMOR_TICKS,
    CHARGE_MAX_HOLD_TICKS,
    CHARGE_TIER1_TICKS,
    CHARGE_TIER2_TICKS,
    DISARM_DURATION_TICKS,
    DODGE_IFRAME_TICKS,
    EXECUTION_SPEC,
    FAIR_DELAY_TICKS,
    FIGHTER_RADIUS,
    GRAPPLE_STRIKE_DAMAGE,
    MAX_HP,
    MAX_RAGE,
    OBS_DIM,
    PARRY_HITSTOP_TICKS,
    PARRY_STARTUP_TICKS,
    PARRY_TOTAL_TICKS,
    PILLAR_POSITIONS,
    PILLAR_RADIUS,
    RAGE_ON_CLASH,
    RAGE_ON_PARRY_SUCCESS,
    ROUND_TIME_LIMIT_TICKS,
    WHITE_1,
    WHITE_2,
    WHITE_3,
)
from blade_mind.core.types import (
    ActionCommand,
    CombatAction,
    EventType,
    FighterState,
    MoveDir,
)
from blade_mind.engine import CombatEngine, HeadlessBladeEnv

IDLE = ActionCommand()


def _place_fighters(engine: CombatEngine, x0: float, y0: float, x1: float, y1: float) -> None:
    engine.fighters[0].x = x0
    engine.fighters[0].y = y0
    engine.fighters[0].facing = math.atan2(y1 - y0, x1 - x0)
    engine.fighters[1].x = x1
    engine.fighters[1].y = y1
    engine.fighters[1].facing = math.atan2(y0 - y1, x0 - x1)
    engine.delay_buffer.reset(engine.get_snapshot())


def test_zero_pygame_import() -> None:
    """Verify in a clean Python subprocess that core + engine import ZERO pygame modules."""
    import subprocess

    code = (
        "import sys; "
        "from blade_mind.engine import CombatEngine, HeadlessBladeEnv; "
        "from blade_mind.core import ActionCommand; "
        "e = CombatEngine(seed=42); env = HeadlessBladeEnv(seed=42); "
        "env.reset(seed=42); e.step(ActionCommand(), ActionCommand()); "
        "assert 'pygame' not in sys.modules, 'pygame was unexpectedly imported!'"
    )
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert res.returncode == 0, f"Subprocess failed: {res.stderr}"


def test_deterministic_seed_repeatability() -> None:
    seq = [
        (ActionCommand(MoveDir.FORWARD, CombatAction.HOLD_CHARGE), ActionCommand(MoveDir.FORWARD, CombatAction.NONE))
        for _ in range(30)
    ] + [
        (ActionCommand(MoveDir.IDLE, CombatAction.RELEASE_BLUE), ActionCommand(MoveDir.IDLE, CombatAction.PARRY))
    ] + [(IDLE, IDLE) for _ in range(50)]

    e1 = CombatEngine(seed=12345)
    e2 = CombatEngine(seed=12345)
    for c0, c1 in seq:
        s1, ev1 = e1.step(c0, c1)
        s2, ev2 = e2.step(c0, c1)
        assert s1 == s2
        assert ev1 == ev2


def test_delay_buffer_exact_200ms_lag() -> None:
    engine = CombatEngine(seed=1)
    # Move fighter 1 for 20 ticks
    history_x = [engine.fighters[1].x]
    for _ in range(25):
        snap, _ = engine.step(IDLE, ActionCommand(MoveDir.FORWARD, CombatAction.NONE))
        history_x.append(snap.fighters[1].x)

    self_rt, opp_delayed, arena = engine.delay_buffer.get_perceived_pair(0, FAIR_DELAY_TICKS)
    # Latest snapshot is history_x[-1]; 12 ticks ago is history_x[-(1 + 12)]
    assert opp_delayed.x == history_x[-(1 + FAIR_DELAY_TICKS)]
    assert self_rt.x == arena.fighters[0].x
    assert opp_delayed.x != arena.fighters[1].x


def test_arena_pillar_and_fighter_collisions() -> None:
    engine = CombatEngine(seed=2)
    # Try walking straight out of the arena boundary
    for _ in range(200):
        engine.step(
            ActionCommand(world_move=(-1.0, 0.0)),
            ActionCommand(world_move=(1.0, 0.0)),
        )
    cx, cy = ARENA_CENTER
    for f in engine.fighters:
        assert math.hypot(f.x - cx, f.y - cy) <= ARENA_RADIUS - FIGHTER_RADIUS + 1e-4

    # Try walking into pillar 0
    px, py = PILLAR_POSITIONS[0]
    engine.fighters[0].x = px - 80.0
    engine.fighters[0].y = py
    for _ in range(80):
        engine.step(ActionCommand(world_move=(1.0, 0.0)), IDLE)
    assert math.hypot(engine.fighters[0].x - px, engine.fighters[0].y - py) >= PILLAR_RADIUS + FIGHTER_RADIUS - 1e-4

    # Fighter-fighter separation
    engine.fighters[0].x = 480.0
    engine.fighters[0].y = 360.0
    engine.fighters[1].x = 485.0
    engine.fighters[1].y = 360.0
    engine.step(IDLE, IDLE)
    dist = math.hypot(
        engine.fighters[1].x - engine.fighters[0].x,
        engine.fighters[1].y - engine.fighters[0].y,
    )
    assert dist >= FIGHTER_RADIUS * 2.0 - 1e-4


def test_white_3_hit_combo_and_beats_parry() -> None:
    engine = CombatEngine(seed=3)
    _place_fighters(engine, 440.0, 360.0, 510.0, 360.0)

    seen_states = set()
    white_hits = 0
    blue3_hits = 0
    for t in range(115):
        cmd0 = ActionCommand(MoveDir.IDLE, CombatAction.WHITE_ATTACK)
        # Send PARRY right on tick 0 so P1 is actively parrying when WHITE_1 connects
        cmd1 = ActionCommand(MoveDir.IDLE, CombatAction.PARRY) if t == 0 else IDLE
        snap, evs = engine.step(cmd0, cmd1)
        seen_states.add(snap.fighters[0].state)
        for ev in evs:
            if ev.event_type == EventType.WHITE_HIT and ev.actor_id == 0:
                white_hits += 1
                if white_hits == 1:
                    assert ev.detail == "vs_parry"
                    assert ev.value == WHITE_1.damage
            if ev.event_type == EventType.BLUE_HIT and ev.actor_id == 0:
                blue3_hits += 1

    assert FighterState.WHITE_1 in seen_states
    assert FighterState.WHITE_2 in seen_states
    assert FighterState.WHITE_3 in seen_states
    # Authentic Naraka combo: White 1 -> White 2 -> Blue 3!
    assert white_hits >= 2
    assert blue3_hits >= 1
    assert engine.fighters[1].hp <= MAX_HP - (WHITE_1.damage + WHITE_2.damage + WHITE_3.damage) + 1e-4


def test_white_vs_white_clash() -> None:
    engine = CombatEngine(seed=4)
    _place_fighters(engine, 445.0, 360.0, 515.0, 360.0)
    clashed = False
    for t in range(25):
        cmd = ActionCommand(MoveDir.IDLE, CombatAction.WHITE_ATTACK) if t == 0 else IDLE
        _, evs = engine.step(cmd, cmd)
        if any(e.event_type == EventType.CLASH for e in evs):
            clashed = True
            break
    assert clashed
    assert engine.fighters[0].hp == MAX_HP
    assert engine.fighters[1].hp == MAX_HP
    assert engine.fighters[0].rage >= RAGE_ON_CLASH
    assert engine.fighters[1].rage >= RAGE_ON_CLASH
    assert engine.stats.clashes == 1


def test_blue_charge_tiers_armor_and_auto_release() -> None:
    # 1. Early release (<24 ticks) degenerates to WHITE_1
    engine = CombatEngine(seed=5)
    for _ in range(10):
        engine.step(ActionCommand(MoveDir.IDLE, CombatAction.HOLD_CHARGE), IDLE)
    snap, _ = engine.step(ActionCommand(MoveDir.IDLE, CombatAction.RELEASE_BLUE), IDLE)
    assert snap.fighters[0].state == FighterState.WHITE_1

    # 2. Blue armor absorbs White hit at 40% chip with no stagger
    engine = CombatEngine(seed=6)
    _place_fighters(engine, 440.0, 360.0, 510.0, 360.0)
    absorbed = False
    for t in range(30):
        c0 = ActionCommand(MoveDir.IDLE, CombatAction.HOLD_CHARGE)
        c1 = ActionCommand(MoveDir.IDLE, CombatAction.WHITE_ATTACK) if t == CHARGE_ARMOR_TICKS else IDLE
        snap, evs = engine.step(c0, c1)
        for ev in evs:
            if ev.event_type == EventType.BLUE_ARMOR_ABSORB:
                absorbed = True
                assert abs(ev.value - WHITE_1.damage * BLUE_ARMOR_CHIP_RATIO) < 1e-4
                assert snap.fighters[0].state == FighterState.CHARGING
    assert absorbed

    # 3. Tier 1, Tier 2, and auto-release at 84 ticks
    engine = CombatEngine(seed=7)
    tier1_tick = tier2_tick = release_tick = -1
    for t in range(CHARGE_MAX_HOLD_TICKS + 5):
        snap, evs = engine.step(ActionCommand(MoveDir.IDLE, CombatAction.HOLD_CHARGE), IDLE)
        for ev in evs:
            if ev.event_type == EventType.CHARGE_TIER1:
                tier1_tick = t + 1
            elif ev.event_type == EventType.CHARGE_TIER2:
                tier2_tick = t + 1
            elif ev.event_type == EventType.BLUE_RELEASE:
                release_tick = t + 1
                assert snap.fighters[0].state == FighterState.BLUE_RELEASE_2
    assert tier1_tick == CHARGE_TIER1_TICKS
    assert tier2_tick == CHARGE_TIER2_TICKS
    assert release_tick == CHARGE_MAX_HOLD_TICKS


def test_blue_vs_blue_clash() -> None:
    engine = CombatEngine(seed=8)
    _place_fighters(engine, 430.0, 360.0, 530.0, 360.0)
    for _ in range(CHARGE_TIER1_TICKS):
        c = ActionCommand(MoveDir.IDLE, CombatAction.HOLD_CHARGE)
        engine.step(c, c)
    clashed = False
    for t in range(30):
        c = ActionCommand(MoveDir.IDLE, CombatAction.RELEASE_BLUE) if t == 0 else IDLE
        _, evs = engine.step(c, c)
        if any(e.event_type == EventType.CLASH and e.detail == "blue_clash" for e in evs):
            clashed = True
            break
    assert clashed
    assert engine.fighters[0].hp == MAX_HP
    assert engine.fighters[1].hp == MAX_HP


def test_parry_success_disarm_and_execution() -> None:
    engine = CombatEngine(seed=9)
    _place_fighters(engine, 430.0, 360.0, 540.0, 360.0)

    # P0 charges Tier 1 Blue
    for _ in range(CHARGE_TIER1_TICKS):
        engine.step(ActionCommand(MoveDir.IDLE, CombatAction.HOLD_CHARGE), IDLE)

    parry_ev = None
    for t in range(30):
        c0 = ActionCommand(MoveDir.IDLE, CombatAction.RELEASE_BLUE) if t == 0 else IDLE
        c1 = ActionCommand(MoveDir.IDLE, CombatAction.PARRY) if t == 2 else IDLE
        snap, evs = engine.step(c0, c1)
        for ev in evs:
            if ev.event_type == EventType.PARRY_SUCCESS:
                parry_ev = ev
                assert ev.actor_id == 1
                assert ev.target_id == 0
                assert snap.hitstop_ticks == PARRY_HITSTOP_TICKS
                assert snap.fighters[0].state == FighterState.DISARMED
                assert snap.fighters[0].disarm_ticks == DISARM_DURATION_TICKS
                assert snap.fighters[1].rage >= RAGE_ON_PARRY_SUCCESS
                assert snap.fighters[1].can_execute_ticks > 0
                break
        if parry_ev is not None:
            break
    assert parry_ev is not None

    # Wait out hitstop, then P1 executes P0
    exec_hit = None
    for _ in range(PARRY_HITSTOP_TICKS + 40):
        c1 = (
            ActionCommand(MoveDir.IDLE, CombatAction.WHITE_ATTACK)
            if engine.fighters[1].can_execute_ticks > 0 and engine.hitstop_ticks == 0
            else IDLE
        )
        _, evs = engine.step(IDLE, c1)
        for ev in evs:
            if ev.event_type == EventType.EXECUTION_HIT:
                exec_hit = ev
                assert ev.actor_id == 1
                assert abs(ev.value - EXECUTION_SPEC.damage) < 1e-4
                break
        if exec_hit is not None:
            break
    assert exec_hit is not None
    assert engine.stats.parry_successes[1] == 1
    assert engine.stats.execution_hits[1] == 1


def test_parry_whiff_emitted() -> None:
    engine = CombatEngine(seed=10)
    whiffed = False
    for t in range(PARRY_TOTAL_TICKS + 5):
        c0 = ActionCommand(MoveDir.IDLE, CombatAction.PARRY) if t == 0 else IDLE
        _, evs = engine.step(c0, IDLE)
        if any(e.event_type == EventType.PARRY_WHIFF and e.actor_id == 0 for e in evs):
            whiffed = True
    assert whiffed
    assert engine.stats.parry_whiffs[0] == 1


def test_charge_dodge_cancel_and_feint_bait() -> None:
    engine = CombatEngine(seed=11)
    _place_fighters(engine, 400.0, 360.0, 560.0, 360.0)
    for _ in range(15):
        engine.step(ActionCommand(MoveDir.IDLE, CombatAction.HOLD_CHARGE), IDLE)

    cancels = 0
    baits = 0
    # P0 feints via dodge cancel
    _, evs = engine.step(ActionCommand(MoveDir.BACK, CombatAction.DODGE), IDLE)
    for ev in evs:
        if ev.event_type == EventType.CHARGE_DODGE_CANCEL:
            cancels += 1
    assert cancels == 1
    assert engine.fighters[0].iframe_ticks == DODGE_IFRAME_TICKS

    # P1 bites on the feint 5 ticks later with PARRY
    for t in range(15):
        c1 = ActionCommand(MoveDir.IDLE, CombatAction.PARRY) if t == 4 else IDLE
        _, evs = engine.step(IDLE, c1)
        for ev in evs:
            if ev.event_type == EventType.FEINT_BAIT_SUCCESS and ev.actor_id == 0:
                baits += 1
    # Ensure emitted exactly once per feint
    assert baits == 1
    assert engine.stats.feint_cancels[0] == 1
    assert engine.stats.feint_baits[0] == 1


def test_grapple_enemy_and_pillar() -> None:
    # Grapple enemy in open lane
    engine = CombatEngine(seed=12)
    _place_fighters(engine, 360.0, 360.0, 620.0, 360.0)
    hit_enemy = False
    strike = False
    for t in range(60):
        c0 = ActionCommand(MoveDir.IDLE, CombatAction.GRAPPLE_ENEMY) if t == 0 else IDLE
        _, evs = engine.step(c0, IDLE)
        for ev in evs:
            if ev.event_type == EventType.GRAPPLE_HIT_ENEMY:
                hit_enemy = True
            if ev.event_type == EventType.WHITE_HIT and ev.detail == "grapple_strike":
                strike = True
                assert abs(ev.value - GRAPPLE_STRIKE_DAMAGE) < 1e-4
    assert hit_enemy and strike

    # Grapple pillar escape
    engine = CombatEngine(seed=13)
    _place_fighters(engine, 356.0, 360.0, 520.0, 360.0)
    hit_pillar = False
    for t in range(60):
        c0 = ActionCommand(MoveDir.IDLE, CombatAction.GRAPPLE_PILLAR) if t == 0 else IDLE
        _, evs = engine.step(c0, IDLE)
        if any(e.event_type == EventType.GRAPPLE_HIT_PILLAR for e in evs):
            hit_pillar = True
    assert hit_pillar
    assert engine.stats.grapple_pillar_pulls[0] == 1


def test_combo_breaker_f_and_ultimate_v() -> None:
    # Combo breaker escapes HITSTUN
    engine = CombatEngine(seed=14)
    _place_fighters(engine, 450.0, 360.0, 510.0, 360.0)
    engine.fighters[0].state = FighterState.HITSTUN
    engine.fighters[0].hitstun_ticks = 20
    engine.fighters[0].state_duration = 20
    broke = False
    for t in range(12):
        c0 = ActionCommand(MoveDir.IDLE, CombatAction.BREAK_F) if t == 0 else IDLE
        _, evs = engine.step(c0, IDLE)
        if any(e.event_type == EventType.BREAK_F_TRIGGER and e.target_id == 1 for e in evs):
            broke = True
    assert broke
    assert engine.fighters[1].state == FighterState.HITSTUN

    # Ultimate V interrupts even Blue Focus and triggers awakening
    engine = CombatEngine(seed=15)
    _place_fighters(engine, 440.0, 360.0, 520.0, 360.0)
    engine.fighters[0].rage = MAX_RAGE
    engine.fighters[1].state = FighterState.CHARGING
    engine.fighters[1].charge_ticks = 30
    engine.fighters[1].blue_armor = True
    ult_hit = False
    for t in range(15):
        c0 = ActionCommand(MoveDir.IDLE, CombatAction.ULTIMATE_V) if t == 0 else IDLE
        _, evs = engine.step(c0, IDLE)
        if any(e.event_type == EventType.ULTIMATE_V_TRIGGER and e.target_id == 1 for e in evs):
            ult_hit = True
    assert ult_hit
    assert engine.fighters[0].awakened_ticks > AWAKEN_DURATION_TICKS - 20
    assert engine.fighters[1].state == FighterState.HITSTUN


def test_bo3_and_timeout_tiebreak() -> None:
    engine = CombatEngine(seed=16)
    engine.reset(seed=16, single_round=False)

    # Force timeout win by HP for P0 in round 1
    engine.fighters[1].hp = 500.0
    engine.time_left_ticks = 1
    snap, evs = engine.step(IDLE, IDLE)
    assert snap.round_over
    assert snap.round_winner == 0
    assert snap.scores == (1, 0)
    assert not snap.match_over

    # Advance to round 2 and force KO win for P0
    engine.start_next_round()
    assert engine.round_index == 2
    engine.fighters[1].hp = 0.0
    snap, evs = engine.step(IDLE, IDLE)
    assert snap.match_over
    assert snap.match_winner == 0
    assert snap.scores == (BO3_WINS_NEEDED, 0)
    assert any(e.event_type == EventType.MATCH_END for e in evs)


def test_rl_env_and_fair_delay_contract() -> None:
    env = HeadlessBladeEnv(agent_delay_ticks=FAIR_DELAY_TICKS, single_round=True, seed=21)
    obs, info = env.reset(seed=21)
    assert obs.shape == (OBS_DIM,)
    assert obs.dtype == np.float32
    assert info["move_mask"].shape == (9,)
    assert info["combat_mask"].shape == (11,)

    total_steps = 0
    terminated = False
    while not terminated and total_steps < 120:
        obs, reward, terminated, truncated, info = env.step(
            MoveDir.FORWARD, CombatAction.WHITE_ATTACK
        )
        assert obs.shape == (OBS_DIM,)
        assert isinstance(reward, float)
        assert not truncated
        assert "events" in info and "stats" in info and "winner" in info
        total_steps += 1
    assert total_steps > 0


def test_headless_throughput_above_2000_ticks_per_sec() -> None:
    engine = CombatEngine(seed=99)
    n_ticks = 6000
    t0 = time.perf_counter()
    for i in range(n_ticks):
        if i % 30 == 0:
            c0 = ActionCommand(MoveDir.FORWARD, CombatAction.WHITE_ATTACK)
            c1 = ActionCommand(MoveDir.BACK, CombatAction.DODGE)
        else:
            c0 = ActionCommand(MoveDir.FORWARD, CombatAction.NONE)
            c1 = ActionCommand(MoveDir.LEFT, CombatAction.NONE)
        engine.step(c0, c1)
        if engine.round_over:
            engine.start_next_round()
        if engine.match_over:
            engine.reset(seed=99)
    elapsed = time.perf_counter() - t0
    tps = n_ticks / max(1e-6, elapsed)
    assert tps > 2000.0, f"Throughput too low: {tps:.1f} ticks/s"


def test_feisuo_souljade_post_grapple_strike_applies_damage_bonus_and_blue_armor() -> None:
    """Feisuo next strike after grapple must keep BOTH blue armor and +25% damage until hit."""
    engine = CombatEngine(seed=101)
    engine.reset(seed=101, single_round=True, p1_souljades=("feisuo",))
    _place_fighters(engine, 440.0, 360.0, 510.0, 360.0)
    engine.fighters[0].post_grapple_blue_ticks = 180
    hp_before = engine.fighters[1].hp
    for t in range(30):
        c0 = ActionCommand(MoveDir.IDLE, CombatAction.WHITE_ATTACK if t == 0 else CombatAction.NONE)
        snap, _ = engine.step(c0, IDLE)
        if t == 0:
            assert snap.fighters[0].blue_armor is True
            assert snap.fighters[0].post_grapple_blue_ticks == 0
    dmg = hp_before - engine.fighters[1].hp
    assert abs(dmg - 38.0 * 1.25) < 0.1


def test_qingnang_souljade_allows_soul_bloom_pickup_at_three_charges() -> None:
    """With Qingnang (max 4 healing pills), full-HP player at 3/4 charges can still pick up Soul Bloom."""
    engine = CombatEngine(seed=102)
    engine.reset(seed=102, single_round=True, p1_souljades=("qingnang",))
    engine.fighters[0].heal_charges = 3
    engine.fighters[0].hp = engine.fighters[0].max_hp
    bloom = engine._blooms[0]
    engine.fighters[0].x, engine.fighters[0].y = bloom.x, bloom.y
    engine.step(IDLE, IDLE)
    assert engine.fighters[0].heal_charges == 4
    assert bloom.active is False
