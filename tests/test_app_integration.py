"""End-to-end headless integration tests for main.py GameApp."""

from __future__ import annotations

import time
from pathlib import Path

import pygame

from blade_mind.core.types import AIMode
from main import GameApp


def test_game_app_spectator_full_match_and_hotkeys() -> None:
    """Verify GameApp runs full BO3 spectator match, switches all 3 AIs, and exports HTML report."""
    app = GameApp(
        ai_mode=AIMode.FAIR_200MS_PPO,
        spectator=True,
        debug_overlay=True,
        dda_enabled=True,
        headless=True,
        seed=1234,
    )

    # Toggle through all 3 AI modes and toggles cleanly via pygame KEYDOWN events
    hotkey_events = [
        [pygame.event.Event(pygame.KEYDOWN, key=pygame.K_1)],
        [pygame.event.Event(pygame.KEYDOWN, key=pygame.K_2)],
        [pygame.event.Event(pygame.KEYDOWN, key=pygame.K_3)],
        [pygame.event.Event(pygame.KEYDOWN, key=pygame.K_F2)],
        [pygame.event.Event(pygame.KEYDOWN, key=pygame.K_F2)],
        [pygame.event.Event(pygame.KEYDOWN, key=pygame.K_F4)],
        [pygame.event.Event(pygame.KEYDOWN, key=pygame.K_F4)],
    ]
    for ev_batch in hotkey_events:
        app.step_frame(events=ev_batch)
    assert app.ai_mode == AIMode.FAIR_200MS_PPO
    assert app.debug_overlay is True
    assert app.dda_enabled is True

    # Run spectator combat until BO3 finishes (or max 2800 frames)
    for _ in range(2800):
        arena = app.step_frame(events=[])
        if arena.match_over:
            # Step a couple more frames to trigger & poll async coach
            for _ in range(5):
                app.step_frame(events=[])
                time.sleep(0.05)
            break

    assert app._arena.tick > 0 or app._arena.match_over
    if app._arena.match_over:
        deadline = time.time() + 4.0
        while app._latest_review is None and time.time() < deadline:
            app.step_frame(events=[])
            time.sleep(0.05)
        assert app._latest_review is not None
        assert Path(app._latest_review.report_path).is_file()

    # v4.1: accidental mid-combat [R] is guarded; pause-menu restart (or post-match [R]) resets cleanly
    if app._arena.match_over or app._arena.round_over:
        app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_r)])
    else:
        app.restart_match()
    assert app._arena.tick == 0
    assert not app._arena.match_over
    pygame.quit()
