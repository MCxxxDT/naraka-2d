"""Comprehensive v2.5 test suite: spacious 6-floor Pavilion, Blade Shrines, 9 Souljades,
adaptive cross-stage boss memory, camera/input/IME polish, and fairness invariants."""

from __future__ import annotations

import math
import subprocess
import sys

import pygame

from blade_mind.ai import Fair200msPPOAgent, PlayerHabitProfile, RuleFSMAgent
from blade_mind.client.input_handler import InputHandler
from blade_mind.client.renderer import InkRenderer, wrap_cjk_text
from blade_mind.core.config import (
    ARENA_RADIUS,
    BLADE_SHRINE_DURATION_TICKS,
    BLADE_SHRINE_RESPAWN_TICKS,
    BLUE_1,
    FAIR_DELAY_TICKS,
    GRAPPLE_MAX_CHARGES,
    WHITE_1,
)
from blade_mind.core.features import line_intersects_any_pillar
from blade_mind.core.types import (
    ActionCommand,
    AIMode,
    CombatAction,
    EventType,
    FighterState,
    GameMode,
    MoveDir,
    RoundStats,
    ScreenState,
)
from blade_mind.core.world_map import FLOOR_LAYOUTS, NUM_FLOORS, find_portal_toward_floor
from blade_mind.engine import CombatEngine, ShowdownCampaign
from blade_mind.engine.showdown import SHOWDOWN_STAGES, SOULJADE_CATALOG
from main import GameApp


def test_spacious_arena_and_six_floor_topology() -> None:
    """Arena diameter must offer real dodge/spacing room and all 6 floors must be reachable."""
    assert ARENA_RADIUS >= 500.0
    assert (ARENA_RADIUS * 2.0) / WHITE_1.range_px >= 10.0
    assert NUM_FLOORS == 8
    assert len(SHOWDOWN_STAGES) == 6
    assert len(SOULJADE_CATALOG) == 9

    # Walk full chain 0 -> 1 -> 2 -> 3 -> 4 -> 5 -> 6 -> 7 -> 0 via CombatEngine
    eng = CombatEngine(seed=101)
    eng.reset(seed=101, single_round=True, start_floor=0, multi_floor=True)
    for cur in range(7):
        nxt = cur + 1
        portal = find_portal_toward_floor(cur, nxt)
        assert portal is not None and portal.target_floor == nxt
        eng.fighters[0].floor = cur
        eng.fighters[0].floor_cd = 0
        eng.fighters[0].x, eng.fighters[0].y = portal.x, portal.y
        snap, evs = eng.step(ActionCommand(), ActionCommand())
        assert snap.fighters[0].floor == nxt
        assert any(e.event_type == EventType.FLOOR_CHANGE for e in evs)

    # Strict adjacent-floor invariant (v4.1): NO multi-floor jumps anywhere!
    for fid in range(NUM_FLOORS):
        for p in FLOOR_LAYOUTS[fid].portals:
            assert abs(p.target_floor - fid) == 1, f"Non-adjacent portal {p.portal_id}: {fid} -> {p.target_floor}"
    # Walk back down 7 -> 6 -> ... -> 0
    for cur in range(NUM_FLOORS - 1, 0, -1):
        nxt = cur - 1
        portal = find_portal_toward_floor(cur, nxt)
        assert portal is not None and portal.target_floor == nxt
        eng.fighters[0].floor = cur
        eng.fighters[0].floor_cd = 0
        eng.fighters[0].x, eng.fighters[0].y = portal.x, portal.y
        snap, _ = eng.step(ActionCommand(), ActionCommand())
        assert snap.fighters[0].floor == nxt

    # F2 LOS helper MUST respect indoor walls (1F folding screen, 2F tea table)
    assert line_intersects_any_pillar(480.0, 120.0, 480.0, 280.0, floor_id=1) is True
    assert line_intersects_any_pillar(215.0, 280.0, 215.0, 420.0, floor_id=2) is True


def test_blade_shrine_pickup_buff_expiry_and_respawn() -> None:
    """Claiming a Blade Shrine grants damage + stamina buff, expires, and respawns cleanly."""
    eng = CombatEngine(seed=202)
    eng.reset(seed=202, single_round=True, start_floor=0, multi_floor=True)
    shrine = next(s for s in eng._shrines if s.floor == 0)
    eng.fighters[0].x, eng.fighters[0].y = shrine.x, shrine.y
    snap, evs = eng.step(ActionCommand(), ActionCommand())
    assert any(e.event_type == EventType.SHRINE_PICKUP and e.actor_id == 0 for e in evs)
    assert snap.fighters[0].shrine_ticks == BLADE_SHRINE_DURATION_TICKS
    assert eng.stats.shrines_claimed[0] == 1
    assert eng.fighters[0].dmg_mult > 1.15
    assert eng.fighters[0].stamina_regen_mult > 1.30
    assert not shrine.active
    assert shrine.respawn_ticks == BLADE_SHRINE_RESPAWN_TICKS

    # Move player away so shrine doesn't immediately re-trigger, then step through expiry & respawn
    eng.fighters[0].x, eng.fighters[0].y = 480.0, 360.0
    eng.fighters[1].x, eng.fighters[1].y = 740.0, 360.0
    for _ in range(BLADE_SHRINE_DURATION_TICKS + 5):
        eng.step(ActionCommand(), ActionCommand())
    assert eng.fighters[0].shrine_ticks == 0
    for _ in range(BLADE_SHRINE_RESPAWN_TICKS):
        eng.step(ActionCommand(), ActionCommand())
    assert shrine.active is True


def test_new_souljades_and_feisuo_perimeter_wall() -> None:
    """Verify feisuo perimeter hook buff + lianhuan, jingang, pojun effects."""
    # pojun: 4 grapple spools + +25% vs disarmed/aegis_broken
    eng = CombatEngine(seed=303)
    eng.reset(seed=303, single_round=True, start_floor=0, p1_souljades=("pojun", "jingang", "lianhuan", "feisuo"))
    assert eng.fighters[0].grapple_max_charges == GRAPPLE_MAX_CHARGES + 1
    assert eng.fighters[0].grapple_charges == GRAPPLE_MAX_CHARGES + 1
    assert math.isclose(eng.fighters[0].blue_armor_chip_ratio, 0.18, rel_tol=1e-4)

    # feisuo perimeter wall hook grants 180 ticks post_grapple_blue_ticks
    eng.fighters[0].x, eng.fighters[0].y, eng.fighters[0].facing = 960.0, 360.0, 0.0
    eng.fighters[1].x, eng.fighters[1].y = 180.0, 360.0
    eng.fighters[0].grapple_cd = 0
    got_pillar_ev = False
    for t in range(40):
        cmd0 = ActionCommand(
            MoveDir.IDLE,
            CombatAction.GRAPPLE_ENEMY if t == 0 else CombatAction.NONE,
            grapple_target=(1010.0, 360.0) if t == 0 else None,
        )
        snap, evs = eng.step(cmd0, ActionCommand())
        if any(e.event_type == EventType.GRAPPLE_HIT_PILLAR and e.actor_id == 0 for e in evs):
            got_pillar_ev = True
            assert snap.fighters[0].post_grapple_blue_ticks > 0
            break
    assert got_pillar_ev, "feisuo grapple hitting perimeter wall should emit GRAPPLE_HIT_PILLAR and grant blue buff!"

    # lianhuan: white hit restores stamina
    eng.fighters[0].x, eng.fighters[0].y, eng.fighters[0].facing = 440.0, 360.0, 0.0
    eng.fighters[1].x, eng.fighters[1].y, eng.fighters[1].facing = 500.0, 360.0, math.pi
    eng.fighters[0].state = FighterState.IDLE
    eng.fighters[1].state = FighterState.IDLE
    eng.fighters[0].stamina = 40.0
    eng.fighters[0].post_grapple_blue_ticks = 0
    eng.fighters[0].post_grapple_buff_active = False
    hit_white = False
    for t in range(25):
        snap, evs = eng.step(ActionCommand(MoveDir.IDLE, CombatAction.WHITE_ATTACK if t == 0 else CombatAction.NONE), ActionCommand())
        if any(e.event_type == EventType.WHITE_HIT and e.actor_id == 0 for e in evs):
            hit_white = True
            assert snap.fighters[0].stamina > 42.0  # -6 cost + 10 lianhuan refund
            break
    assert hit_white


def test_cross_stage_habit_profile_and_fairness_invariant() -> None:
    """Habit scouting shapes FSM/PPO behavior across stages while keeping >=200ms fair delay."""
    prof = PlayerHabitProfile()
    assert prof.rounds_observed == 0
    st = RoundStats(
        white_hits=[14, 2],
        blue_hits=[1, 3],
        parry_attempts=[7, 1],
        parry_successes=[3, 0],
        feint_cancels=[5, 0],
        feint_baits=[3, 0],
        heals_completed=[2, 0],
    )
    prof.ingest_round(st, gru_style_probs=(0.50, 0.05, 0.20, 0.25), player_id=0)
    assert prof.rounds_observed == 1
    deltas = prof.get_tactical_deltas()
    assert deltas["blue_armor_bias"] > 0.05
    assert deltas["parry_caution"] > 0.10
    assert deltas["feint_bias"] > 0.10
    assert deltas["rush_heal_bias"] > 0.10
    summary = prof.get_adaptation_summary()
    assert summary

    fsm = RuleFSMAgent(style="balanced", seed=1, habit_profile=prof)
    assert fsm.delay_ticks >= FAIR_DELAY_TICKS
    assert fsm._habit_deltas()["blue_armor_bias"] == deltas["blue_armor_bias"]

    fair = Fair200msPPOAgent(
        model_path="models/ppo_fair_200ms.pt",
        gru_path="models/gru_style.pt",
        dda_enabled=True,
        seed=2,
    )
    fair.set_habit_profile(prof)
    assert fair.delay_ticks >= FAIR_DELAY_TICKS
    assert fair.style_classifier.get_probs() != (0.25, 0.25, 0.25, 0.25)
    assert fair.get_counter_tactic_label()


def test_six_stage_showdown_victory_flow_and_dda_reset() -> None:
    """Complete 6-stage Showdown ascent verifies scouting memory, final clear, restart & DDA reset."""
    app = GameApp(headless=True, start_screen=ScreenState.MAIN_MENU, seed=2026)
    app.start_showdown_mode()
    assert app.showdown.total_stages == 6

    # Clear stages 1..5 (stepping victory settle delay & Souljade anti-misclick lock)
    for idx in range(5):
        assert app.showdown.current_stage.stage_index == idx + 1
        app.engine.stats.white_hits[0] = 6
        app.engine.stats.feint_baits[0] = 2
        app.engine.fighters[1].hp = 0.0
        app.engine._check_round_end([])
        app._arena = app.engine.get_snapshot()
        app.step_frame(events=[])
        assert app.screen_state == ScreenState.IN_GAME and app._stage_clear_delay > 0
        for _ in range(app._stage_clear_delay + 2):
            app.step_frame(events=[])
        assert app.screen_state == ScreenState.SOULJADE_PICK
        assert app.showdown.habit_profile.rounds_observed == idx + 1
        # Keep player within soft-gate range to verify full 6-stage ascent
        app.showdown.player_level = max(app.showdown.player_level, SHOWDOWN_STAGES[idx + 1].req_level - 2)
        for _ in range(44):
            app.step_frame(events=[])
        app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_1)])
        assert app.screen_state == ScreenState.IN_GAME

    # Now on Stage 6 (5F Summit, 200ms Fair PPO Final Boss)
    assert app.showdown.current_stage.stage_index == 6
    assert app._arena.fighters[0].floor == 5
    fair = app.current_opponent
    assert isinstance(fair, Fair200msPPOAgent)
    assert fair.delay_ticks >= FAIR_DELAY_TICKS

    # Beat Stage 6 -> stays IN_GAME with match_over=True and shows campaign-clear card
    app.engine.fighters[1].hp = 0.0
    app.engine._check_round_end([])
    app._arena = app.engine.get_snapshot()
    app.step_frame(events=[])
    assert app.screen_state == ScreenState.IN_GAME
    assert app._arena.match_over is True

    # Pressing [R] after Stage 6 victory restarts full Showdown from Stage 1 with reset scouting!
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_r)])
    assert app.showdown.current_stage.stage_index == 1
    assert app.showdown.habit_profile.rounds_observed == 0
    assert len(app.showdown.owned_jades) == 0

    # Verify DDA full reset on duel restart
    duel_fair = app._opponents[AIMode.FAIR_200MS_PPO]
    assert isinstance(duel_fair, Fair200msPPOAgent)
    duel_fair.dda._round_wins_ai = 4
    duel_fair.dda._dda_level = 0.92
    app.start_duel_mode(ai_mode=AIMode.FAIR_200MS_PPO, start_floor=0)
    assert duel_fair.dda._round_wins_ai == 0
    assert math.isclose(duel_fair.dda.dda_level, 0.5, abs_tol=0.05)


def test_pause_ime_scancode_q_zero_charges_camera_mouse_and_cjk_wrap() -> None:
    """Pause IME R/M, Q blocked at 0 spools, camera world click, and CJK kinsoku wrapping."""
    app = GameApp(headless=True, start_screen=ScreenState.IN_GAME, seed=77)
    # Q blocked when grapple_charges == 0
    app.engine.fighters[0].grapple_charges = 0
    app._arena = app.engine.get_snapshot()
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_q, scancode=pygame.KSCAN_Q)])
    assert app.input_handler.grapple_aiming is False

    # Camera offset translates screen mouse coords to world coords
    ih = InputHandler(use_live_state=False)
    ih.process(
        events=[pygame.event.Event(pygame.MOUSEMOTION, pos=(200, 150))],
        camera_offset=(120.0, 80.0),
    )
    assert ih.get_world_mouse_pos() == (320.0, 230.0)

    # Pause menu + IME key=0, KSCAN_R restarts back into IN_GAME
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=0, scancode=pygame.KSCAN_ESCAPE)])
    assert app.screen_state == ScreenState.PAUSE
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=0, scancode=pygame.KSCAN_R)])
    assert app.screen_state == ScreenState.IN_GAME

    # Pause menu + IME key=0, KSCAN_M returns to MAIN_MENU
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=0, scancode=pygame.KSCAN_ESCAPE)])
    assert app.screen_state == ScreenState.PAUSE
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=0, scancode=pygame.KSCAN_M)])
    assert app.screen_state == ScreenState.MAIN_MENU

    # CJK wrap keeps '12 秒' together and never starts a line with '。' or '，'
    lines = wrap_cjk_text("持续整整 12 秒，且不会把句号放到下一行开头。", 14, 108, "ui")
    for ln in lines:
        assert not ln.startswith(("。", "，", "；", "、")), f"Bad kinsoku break: {lines}"
    assert any("12 秒" in ln for ln in lines), f"Expected unbroken '12 秒' token in {lines}"

    # Renderer renders floor 3/4/5 cleanly with camera & minimap
    r = InkRenderer()
    eng = CombatEngine(seed=1)
    for fid in range(NUM_FLOORS):
        snap = eng.reset(seed=1, single_round=True, start_floor=fid)
        from blade_mind.core.types import TelemetrySnapshot
        surf = r.render(snap, [], TelemetrySnapshot(game_mode=GameMode.DUEL_1V1, debug_overlay=True))
        assert surf.get_size() == (1280, 720)


def test_zero_pygame_import_in_core_engine_ai_coach_and_lazy_audio() -> None:
    """Subprocess check: core/engine/ai/coach & client.audio import cleanly with zero pygame."""
    code = (
        "import sys; "
        "import blade_mind.core, blade_mind.engine, blade_mind.ai, blade_mind.coach; "
        "from blade_mind.client.audio import _recipes; "
        "assert 'pygame' not in sys.modules, 'pygame leaked!'; "
        "assert len(_recipes()) == 35, f'Expected 35 SFX, got {len(_recipes())}'"
    )
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


def test_fullscreen_default_and_ai_drawer_toggle_pill() -> None:
    """Combat defaults to clean 1280x720 with drawer hidden; clicking top-right pill toggles F2 drawer."""
    from pathlib import Path
    from blade_mind.client.input_handler import AI_DRAWER_TOGGLE_BTN
    assert Path("assets/images/menu_bg.jpg").is_file()
    assert Path("assets/images/codex_ink.jpg").is_file()

    app = GameApp(headless=True, start_screen=ScreenState.IN_GAME, debug_overlay=False, seed=88)
    app.step_frame(events=[])
    assert app.debug_overlay is False
    assert app.renderer._drawer_slide == 0.0

    # Clicking top-right [F2] AI透视 pill opens the drawer + debug overlay
    app.step_frame(events=[pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=AI_DRAWER_TOGGLE_BTN.center)])
    assert app.debug_overlay is True
    for _ in range(18):
        app.step_frame(events=[])
    assert app.renderer._drawer_slide > 0.95

    # Clicking again closes it cleanly
    app.step_frame(events=[pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=AI_DRAWER_TOGGLE_BTN.center)])
    assert app.debug_overlay is False
