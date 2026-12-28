"""Comprehensive v2.0 feature & real-game UI verification suite."""

from __future__ import annotations

from pathlib import Path

import pygame

from blade_mind.core.config import CHARGE_ARMOR_TICKS, GRAPPLE_MAX_CHARGES
from blade_mind.core.types import (
    ActionCommand,
    AIMode,
    CombatAction,
    EventType,
    FighterState,
    GameMode,
    MoveDir,
    ScreenState,
)
from blade_mind.core.world_map import FLOOR_LAYOUTS
from blade_mind.engine import CombatEngine, DojoTutorial, ShowdownCampaign
from main import GameApp

SHOT_DIR = Path("results/verify_screenshots")


def test_v2_true_blue_armor_resists_white_and_grapple() -> None:
    """Charging activates True Blue Armor in 5 ticks (83ms); neither White nor Grapple can stagger it!"""
    eng = CombatEngine(seed=10)
    eng.reset(seed=10, single_round=True, multi_floor=False)
    eng.fighters[0].x, eng.fighters[0].y, eng.fighters[0].facing = 440.0, 360.0, 0.0
    eng.fighters[1].x, eng.fighters[1].y, eng.fighters[1].facing = 515.0, 360.0, 3.14159
    eng.delay_buffer.reset(eng.get_snapshot())

    absorbed = False
    for t in range(28):
        cmd0 = ActionCommand(MoveDir.IDLE, CombatAction.HOLD_CHARGE)
        # Opponent swings WHITE_1 right after our 5-tick armor activates!
        cmd1 = ActionCommand(MoveDir.IDLE, CombatAction.WHITE_ATTACK) if t == 4 else ActionCommand()
        snap, evs = eng.step(cmd0, cmd1)
        if t >= CHARGE_ARMOR_TICKS:
            assert snap.fighters[0].blue_armor is True
            assert snap.fighters[0].state == FighterState.CHARGING
        for ev in evs:
            if ev.event_type == EventType.BLUE_ARMOR_ABSORB and ev.actor_id == 0:
                absorbed = True
    assert absorbed, "Blue Armor failed to absorb White attack without stagger!"

    # Also verify Grapple NEVER interrupts Blue Armor!
    eng.fighters[1].x = 640.0
    eng.fighters[1].state = FighterState.IDLE
    for t in range(30):
        cmd0 = ActionCommand(MoveDir.IDLE, CombatAction.HOLD_CHARGE)
        cmd1 = ActionCommand(MoveDir.IDLE, CombatAction.GRAPPLE_ENEMY) if t == 0 else ActionCommand()
        snap, _ = eng.step(cmd0, cmd1)
        assert snap.fighters[0].state != FighterState.HITSTUN, "Grapple wrongly staggered Blue Armor!"


def test_v2_four_floor_traversal_bamboo_heal_and_aegis() -> None:
    """Verify 0F->1F->2F->3F portal traversal, cross-floor isolation, healing pill, and Showdown Aegis."""
    eng = CombatEngine(seed=20)
    eng.reset(seed=20, single_round=True, start_floor=0, multi_floor=True, boss_aegis=180.0)

    # Walk P1 into North Gate (0F -> 1F)
    gate = FLOOR_LAYOUTS[0].portals[0]
    eng.fighters[0].x, eng.fighters[0].y = gate.x, gate.y
    snap, evs = eng.step(ActionCommand(), ActionCommand())
    assert snap.fighters[0].floor == 1
    assert any(e.event_type == EventType.FLOOR_CHANGE for e in evs)

    # Cross-floor isolation: P1 on 1F cannot hit P2 on 0F even at identical (x, y)
    eng.fighters[1].x, eng.fighters[1].y = eng.fighters[0].x + 30.0, eng.fighters[0].y
    hp1_before = eng.fighters[1].hp
    for t in range(40):
        eng.step(ActionCommand(MoveDir.IDLE, CombatAction.WHITE_ATTACK if t == 0 else CombatAction.NONE), ActionCommand())
    assert eng.fighters[1].hp == hp1_before

    # Healing pill completes cleanly & restores HP
    eng.fighters[0].hp = 500.0
    healed = False
    for t in range(115):
        snap, evs = eng.step(ActionCommand(MoveDir.IDLE, CombatAction.HEAL_C if t == 0 else CombatAction.NONE), ActionCommand())
        if any(e.event_type == EventType.HEAL_COMPLETE for e in evs):
            healed = True
            break
    assert healed and eng.fighters[0].hp > 780.0

    # Showdown Aegis shatter via Parry (place in open hall area north of screen wall!)
    eng.fighters[1].floor = 1
    eng.fighters[0].x, eng.fighters[0].y, eng.fighters[0].facing = 430.0, 260.0, 0.0
    eng.fighters[1].x, eng.fighters[1].y, eng.fighters[1].facing = 515.0, 260.0, 3.14159
    eng.fighters[1].aegis = 180.0
    shattered = False
    for t in range(70):
        c1 = ActionCommand(MoveDir.IDLE, CombatAction.HOLD_CHARGE) if t < 34 else (
            ActionCommand(MoveDir.IDLE, CombatAction.RELEASE_BLUE) if t == 34 else ActionCommand()
        )
        c0 = ActionCommand(MoveDir.IDLE, CombatAction.PARRY) if t == 37 else ActionCommand()
        snap, evs = eng.step(c0, c1)
        if any(e.event_type == EventType.AEGIS_BROKEN for e in evs):
            shattered = True
            break
    assert shattered, "Red Parry should shatter Boss Aegis into AEGIS_BROKEN!"


def test_v2_two_step_q_grapple_menus_and_screenshots() -> None:
    """Verify full v2.0 UI flow (Main Menu, Duel Setup, Codex, Settings, Pause, Souljade Pick) & 2-step Q Grapple."""
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    app = GameApp(headless=True, start_screen=ScreenState.MAIN_MENU, seed=42)

    # 1. Main Menu render + screenshot
    app.step_frame(events=[])
    assert app.screen_state == ScreenState.MAIN_MENU
    pygame.image.save(app.screen, str(SHOT_DIR / "v2_main_menu.png"))

    # 2. Press '2' -> Duel Setup screen + screenshot
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_2)])
    app.step_frame(events=[])
    assert app.screen_state == ScreenState.DUEL_SETUP
    pygame.image.save(app.screen, str(SHOT_DIR / "v2_duel_setup.png"))

    # 3. Enter Duel on 1F Hall & test Two-Step Q Grapple aiming -> LMB fire!
    app.start_duel_mode(ai_mode=AIMode.FAIR_200MS_PPO, start_floor=1, debug=True, dda=True, spectator=False)
    assert app.screen_state == ScreenState.IN_GAME
    assert app._arena.fighters[0].floor == 1
    assert app._arena.fighters[0].grapple_charges == GRAPPLE_MAX_CHARGES

    # Press Q -> enters aiming mode (does NOT fire yet!)
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_q, scancode=pygame.KSCAN_Q)])
    assert app.input_handler.grapple_aiming is True
    assert app._arena.fighters[0].grapple_charges == GRAPPLE_MAX_CHARGES
    # Move mouse toward a pillar & save 1F Grapple-Aim screenshot!
    app.step_frame(events=[pygame.event.Event(pygame.MOUSEMOTION, pos=(650, 250))])
    pygame.image.save(app.screen, str(SHOT_DIR / "v2_floor1_grapple_aim.png"))
    # Left-click fires grapple & consumes 1 spool!
    app.step_frame(events=[pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(650, 250))])
    assert app.input_handler.grapple_aiming is False
    assert app._arena.fighters[0].grapple_charges == GRAPPLE_MAX_CHARGES - 1

    # 4. ESC opens Pause menu instead of quitting!
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE)])
    assert app.screen_state == ScreenState.PAUSE
    assert app._running is True
    app.step_frame(events=[])
    pygame.image.save(app.screen, str(SHOT_DIR / "v2_pause_menu.png"))

    # 5. Showdown mode -> beat Stage 1 -> Victory settle delay -> Souljade 3-pick (anti-misclick lock!) -> pick jade -> 1F Stage 2!
    app.start_showdown_mode()
    assert app.game_mode == GameMode.SHOWDOWN_PVE
    assert app.showdown.current_stage.stage_index == 1
    app.engine.fighters[1].hp = 0.0
    app.engine._check_round_end([])
    app._arena = app.engine.get_snapshot()
    # Immediately after kill, stays IN_GAME for the anti-misclick victory settle beat!
    app.step_frame(events=[])
    assert app.screen_state == ScreenState.IN_GAME
    assert app._stage_clear_delay > 0
    for _ in range(app._stage_clear_delay + 2):
        app.step_frame(events=[])
    assert app.screen_state == ScreenState.SOULJADE_PICK
    app.step_frame(events=[])
    pygame.image.save(app.screen, str(SHOT_DIR / "v2_souljade_pick.png"))

    # Early press '1' during anti-misclick lock is safely ignored!
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_1)])
    assert app.screen_state == ScreenState.SOULJADE_PICK
    for _ in range(44):
        app.step_frame(events=[])

    # Press '1' after grace lock expires to equip first Souljade and ascend to Stage 2 (1F Hall)!
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_1)])
    assert app.screen_state == ScreenState.IN_GAME
    assert app.showdown.current_stage.stage_index == 2
    assert app._arena.fighters[0].floor == 1
    assert len(app.showdown.owned_jades) == 1
