"""Live playability regression suite verifying every user-reported gameplay & UI issue."""

from __future__ import annotations

import time
from pathlib import Path

import pygame

from blade_mind.client.input_handler import RESULT_CARD_RESTART_BTN
from blade_mind.coach.llm_coach import _detect_opponent_kind
from blade_mind.core.types import (
    AIMode,
    CombatAction,
    EventType,
    FighterState,
    MatchSummary,
    RoundStats,
)
from main import GameApp

VERIFY_DIR = Path("results/verify_screenshots")


def test_coach_does_not_misclassify_200ms_as_0ms() -> None:
    """Regression: '0ms' substring inside '200ms' MUST NEVER trigger cheat_0ms!"""
    s = MatchSummary(
        ai_mode_name="200ms 公平深度 AI (PPO+GRU)",
        ai_delay_ms=317,
        dda_enabled=True,
        dda_level=0.05,
        detected_style="龟缩振刀流",
        style_probs=(0.42, 0.06, 0.44, 0.08),
        stats=RoundStats(rounds_played=2, scores=[0, 2], winner_id=1),
    )
    assert _detect_opponent_kind(s) == "fair_200ms"

    s_cheat = MatchSummary(
        ai_mode_name="0ms 读指令作弊 AI",
        ai_delay_ms=0,
        dda_enabled=False,
        dda_level=1.0,
        detected_style="莽夫白刀流",
        style_probs=(0.7, 0.1, 0.1, 0.1),
        stats=RoundStats(rounds_played=2, scores=[0, 2], winner_id=1),
    )
    assert _detect_opponent_kind(s_cheat) == "cheat_0ms"


def test_ime_scancode_movement_attack_f_break_and_restart() -> None:
    """Verify Chinese IME (key=0 + physical scancode) still moves, breaks combos, and restarts!"""
    VERIFY_DIR.mkdir(parents=True, exist_ok=True)
    app = GameApp(
        ai_mode=AIMode.FAIR_200MS_PPO,
        spectator=False,
        debug_overlay=True,
        dda_enabled=True,
        headless=True,
        seed=777,
    )

    # 1. Test IME-mangled WASD movement (key=0, scancode=KSCAN_D)
    start_x = app._arena.fighters[0].x
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=0, scancode=pygame.KSCAN_D)])
    for _ in range(15):
        app.step_frame(events=[])
    assert app._arena.fighters[0].x > start_x + 25.0, "Player failed to move right under IME scancode!"
    app.step_frame(events=[pygame.event.Event(pygame.KEYUP, key=0, scancode=pygame.KSCAN_D)])

    # 2. Test F Combo-Breaker DURING hitstun & hitstop while AI is mid-swing right next to player!
    app.engine.fighters[0].x = 460.0
    app.engine.fighters[0].y = 360.0
    app.engine.fighters[1].x = 520.0
    app.engine.fighters[1].y = 360.0
    app.engine._enter_hitstun(app.engine.fighters[0], 24)
    app.engine.hitstop_ticks = 4  # Simulate pressing F during hitstop!
    app._arena = app.engine.get_snapshot()

    # Player presses F (with IME key=0, scancode=KSCAN_F) during hitstop!
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=0, scancode=pygame.KSCAN_F)])
    app.step_frame(events=[pygame.event.Event(pygame.KEYUP, key=0, scancode=pygame.KSCAN_F)])

    # Advance 10 ticks: buffered F MUST fire right after hitstop ends, blow AI away, and NOT get interrupted!
    ai_start_x = app.engine.fighters[1].x
    for step_i in range(10):
        app.step_frame(events=[])
        if step_i == 5:
            pygame.image.save(app.screen, str(VERIFY_DIR / "live_f_break_combat.png"))

    assert app.engine.stats.break_f_uses[0] >= 1, "F Combo-Breaker failed to trigger from hitstun/hitstop!"
    assert app.engine.fighters[1].x > ai_start_x + 90.0, "F Combo-Breaker failed to knock AI back!"
    assert app.engine.fighters[0].state != FighterState.HITSTUN, "Player stayed stuck in hitstun after F-break!"

    # 3. Verify player can attack with mouse LMB tap and deal damage cleanly
    app.engine._enter_idle(app.engine.fighters[0])
    app.engine._enter_idle(app.engine.fighters[1])
    app.engine.fighters[0].x = 460.0
    app.engine.fighters[0].y = 360.0
    app.engine.fighters[1].x = 525.0
    app.engine.fighters[1].y = 360.0
    app.engine.fighters[1].iframe_ticks = 0
    app._ready_ticks = 25  # Hold AI neutral briefly to isolate pure LMB white-attack registration
    app._arena = app.engine.get_snapshot()
    app.step_frame(events=[pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(540, 360))])
    app.step_frame(events=[])
    app.step_frame(events=[pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=(540, 360))])
    for _ in range(18):
        app.step_frame(events=[])
    assert app.engine.stats.white_hits[0] >= 1, "Player LMB white attack failed to connect!"
    assert app.engine.stats.damage_dealt[0] >= 75.0, "Expected 40 (F-break) + 38 (White 1) = 78 dmg!"

    # 4. Force BO3 match over (0:2 on Round 2) -> verify review text, layout screenshot, and BOTH R & Click restart!
    app.engine.round_index = 2
    app.engine.scores = [0, 2]
    app.engine.round_over = True
    app.engine.match_over = True
    app.engine.match_winner = 1
    app.engine.stats.rounds_played = 2
    app.engine.stats.scores = [0, 2]
    app.engine.stats.winner_id = 1
    app._arena = app.engine.get_snapshot()

    # Step frames until async coach finishes
    deadline = time.time() + 4.0
    while app._latest_review is None and time.time() < deadline:
        app.step_frame(events=[])
        time.sleep(0.03)
    app.step_frame(events=[])

    assert app._latest_review is not None
    assert "200ms 公平深度 AI" in app._latest_review.wuxia_comment
    assert "0ms 读帧" not in app._latest_review.wuxia_comment, (
        f"200ms Fair AI review wrongly said 0ms cheat: {app._latest_review.wuxia_comment}"
    )
    pygame.image.save(app.screen, str(VERIFY_DIR / "live_match_over_card_fixed.png"))

    # 4a. Test restarting with IME-mangled R key (key=0, scancode=KSCAN_R)
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=0, scancode=pygame.KSCAN_R)])
    assert not app._arena.match_over
    assert app._arena.round_index == 1
    assert app._arena.scores == (0, 0)
    assert app._arena.fighters[0].hp == 1000.0

    # 4b. Test restarting by CLICKING the [R] 再来一局 button on the end card!
    app.engine.match_over = True
    app.engine.round_over = True
    app._arena = app.engine.get_snapshot()
    click_pos = RESULT_CARD_RESTART_BTN.center
    app.step_frame(events=[pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=click_pos)])
    assert not app._arena.match_over, "Clicking [R] 再来一局 button on result card failed to restart!"
    assert app._arena.scores == (0, 0)
    assert app._arena.fighters[0].hp == 1000.0
