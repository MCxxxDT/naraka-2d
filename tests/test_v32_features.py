"""v3.2 test suite: stealth bamboo AI vision, 3F->2F chase hesitation,
authentic Naraka hero skills (fireball / tether LOS break+detonate / ice cocoon+frost dash),
interactive Dojo dummy mode, and 2-step Showdown Hub -> Prep UI flow."""

from __future__ import annotations

import math

import pygame

from blade_mind.ai import Fair200msPPOAgent, RuleFSMAgent
from blade_mind.core.config import BAMBOO_REVEAL_DIST
from blade_mind.core.types import (
    ActionCommand,
    CombatAction,
    EventType,
    FighterState,
    GameMode,
    MoveDir,
    ScreenState,
)
from blade_mind.core.world_map import FLOOR_LAYOUTS
from blade_mind.engine import CombatEngine
from main import GameApp


def test_stealth_bamboo_blinds_fair_fsm_and_ppo_agents() -> None:
    """When player hides inside bamboo beyond reveal dist, FSM & PPO MUST NOT bee-line or attack."""
    eng = CombatEngine(seed=501)
    eng.reset(seed=501, single_round=True, start_floor=0, multi_floor=True)
    # Place P0 deep inside west bamboo grove, P1 far away across the courtyard
    b0 = FLOOR_LAYOUTS[0].bamboos[0]
    eng.fighters[0].x, eng.fighters[0].y = b0.x, b0.y
    eng.fighters[1].x, eng.fighters[1].y = 760.0, 360.0
    snap, _ = eng.step(ActionCommand(), ActionCommand())
    assert snap.fighters[0].in_stealth is True
    assert math.hypot(snap.fighters[1].x - snap.fighters[0].x, snap.fighters[1].y - snap.fighters[0].y) > BAMBOO_REVEAL_DIST

    fsm = RuleFSMAgent(style="white_rush", seed=11)
    for _ in range(10):
        cmd = fsm.act(snap.fighters[1], snap.fighters[0], snap)
        assert cmd.combat in (CombatAction.NONE, CombatAction.HEAL_C)
        assert "失去视野" in fsm.get_counter_tactic_label()

    ppo = Fair200msPPOAgent(model_path="models/ppo_fair_200ms.pt", gru_path="models/gru_style.pt", seed=12)
    cmd_p = ppo.act(snap.fighters[1], snap.fighters[0], snap)
    assert cmd_p.combat in (CombatAction.NONE, CombatAction.HEAL_C)
    assert "失去视野" in ppo.get_counter_tactic_label()

    # Attacking or stepping within BAMBOO_REVEAL_DIST breaks stealth cleanly
    eng.fighters[1].x, eng.fighters[1].y = b0.x + BAMBOO_REVEAL_DIST - 20.0, b0.y
    snap_near, _ = eng.step(ActionCommand(), ActionCommand())
    assert snap_near.fighters[0].in_stealth is False


def test_cross_floor_pursuit_hesitation_prevents_instant_boss_teleport() -> None:
    """When player drops from 3F to 2F, Boss MUST hesitate before heading to the stairs."""
    eng = CombatEngine(seed=502)
    eng.reset(seed=502, single_round=True, start_floor=3, multi_floor=True, max_unlocked_floor=5)
    stairs_3_to_2 = next(p for p in FLOOR_LAYOUTS[3].portals if p.target_floor == 2)
    eng.fighters[0].x, eng.fighters[0].y = stairs_3_to_2.x, stairs_3_to_2.y
    eng.fighters[1].x, eng.fighters[1].y = stairs_3_to_2.x + 120.0, stairs_3_to_2.y
    snap, evs = eng.step(ActionCommand(), ActionCommand())
    assert snap.fighters[0].floor == 2
    assert snap.fighters[1].floor == 3
    assert any(e.event_type == EventType.FLOOR_CHANGE and e.actor_id == 0 for e in evs)

    fsm = RuleFSMAgent(style="balanced", seed=21)
    # Seed AI knowledge on 3F right as player steps near the stairs, then observe player on 2F
    eng.fighters[0].floor = 3
    eng.fighters[0].x, eng.fighters[0].y = stairs_3_to_2.x + 12.0, stairs_3_to_2.y
    snap_same = eng.get_snapshot()
    fsm.act(snap_same.fighters[1], snap_same.fighters[0], snap_same)
    eng.fighters[0].floor = 2
    snap_diff = eng.get_snapshot()

    cmd_wait = fsm.act(snap_diff.fighters[1], snap_diff.fighters[0], snap_diff)
    assert "敌方脱战" in fsm.get_counter_tactic_label()
    assert fsm._cross_floor_wait_ticks > 0
    # After 125 ticks of waiting, AI finally begins chasing down the stairs
    for _ in range(125):
        cmd_wait = fsm.act(snap_diff.fighters[1], snap_diff.fighters[0], snap_diff)
    assert "追击换层" in fsm.get_counter_tactic_label()
    assert cmd_wait.world_move is not None


def test_authentic_hero_skills_fireball_tether_and_frost_dash() -> None:
    """Verify 季沧海 fireball projectile, 宁红夜 tether LOS break & detonation, 顾清寒 frost dash freeze."""
    # 1. 季沧海「燎原劲」launches real fireball projectile hitting enemy at 240px!
    eng = CombatEngine(seed=601)
    eng.reset(seed=601, single_round=True, multi_floor=False, p1_hero="ji_canghai")
    eng.fighters[0].x, eng.fighters[0].y, eng.fighters[0].facing = 360.0, 360.0, 0.0
    eng.fighters[1].x, eng.fighters[1].y, eng.fighters[1].facing = 600.0, 360.0, math.pi
    hit_fb = False
    saw_proj = False
    for t in range(45):
        snap, evs = eng.step(ActionCommand(MoveDir.IDLE, CombatAction.BREAK_F if t == 0 else CombatAction.NONE), ActionCommand())
        if any(p.kind == "fireball" for p in snap.projectiles):
            saw_proj = True
        if any(e.event_type == EventType.FIREBALL_HIT and e.target_id == 1 for e in evs):
            hit_fb = True
            break
    assert saw_proj and hit_fb
    assert eng.fighters[1].burn_ticks > 0

    # Also verify 季沧海 V reduces F cooldown to 108 ticks (1.8s)
    for _ in range(8):  # Let fireball hitstop finish cleanly
        eng.step(ActionCommand(), ActionCommand())
    eng.fighters[0].rage = 100.0
    eng.step(ActionCommand(MoveDir.IDLE, CombatAction.ULTIMATE_V), ActionCommand())
    assert eng.fighters[0].break_cd == 0
    for _ in range(22):  # Let V state conclude back to neutral
        eng.step(ActionCommand(), ActionCommand())
    eng.step(ActionCommand(MoveDir.IDLE, CombatAction.BREAK_F), ActionCommand())
    assert eng.fighters[0].break_cd <= 108

    # 2. 宁红夜「赤练无明」tether detonates stun if unbroken, breaks behind pillar!
    eng.reset(seed=602, single_round=True, start_floor=0, multi_floor=False, p1_hero="ning_hongye")
    eng.fighters[0].x, eng.fighters[0].y, eng.fighters[0].facing = 360.0, 360.0, 0.0
    eng.fighters[1].x, eng.fighters[1].y, eng.fighters[1].facing = 640.0, 360.0, math.pi
    eng.fighters[0].rage = 100.0
    for t in range(10):
        eng.step(ActionCommand(MoveDir.IDLE, CombatAction.ULTIMATE_V if t == 0 else CombatAction.NONE), ActionCommand())
    assert eng.fighters[0].tether_ticks > 120
    detonated = False
    for _ in range(175):
        _, evs = eng.step(ActionCommand(), ActionCommand())
        if any(e.event_type == EventType.HERO_TETHER_DETONATE for e in evs):
            detonated = True
            break
    assert detonated and eng.fighters[1].hitstun_ticks > 60 and eng.fighters[1].silence_ticks > 120

    # Pillar breaks tether
    eng.reset(seed=603, single_round=True, start_floor=0, multi_floor=False, p1_hero="ning_hongye")
    eng.fighters[0].x, eng.fighters[0].y, eng.fighters[0].facing = 260.0, 360.0, 0.0
    eng.fighters[1].x, eng.fighters[1].y, eng.fighters[1].facing = 420.0, 360.0, math.pi
    eng.fighters[0].rage = 100.0
    for t in range(8):
        eng.step(ActionCommand(MoveDir.IDLE, CombatAction.ULTIMATE_V if t == 0 else CombatAction.NONE), ActionCommand())
    assert eng.fighters[0].tether_ticks > 0
    # Duck behind pillar (260, 160, r=28)
    eng.fighters[0].x, eng.fighters[0].y = 260.0, 80.0
    eng.fighters[1].x, eng.fighters[1].y = 260.0, 260.0
    _, evs_br = eng.step(ActionCommand(), ActionCommand())
    assert any(e.event_type == EventType.HERO_TETHER_BREAK for e in evs_br)
    assert eng.fighters[0].tether_ticks == 0

    # 3. 顾清寒「冰寒飞影」grants 2 charges of 飞影剑 piercing frost dash freezing target!
    eng.reset(seed=604, single_round=True, multi_floor=False, p1_hero="gu_qinghan")
    eng.fighters[0].x, eng.fighters[0].y, eng.fighters[0].facing = 360.0, 360.0, 0.0
    eng.fighters[1].x, eng.fighters[1].y, eng.fighters[1].facing = 520.0, 360.0, math.pi
    eng.fighters[0].rage = 100.0
    for t in range(30):  # V duration (20) + heavy hitstop (7) + margin
        eng.step(ActionCommand(MoveDir.IDLE, CombatAction.ULTIMATE_V if t == 0 else CombatAction.NONE), ActionCommand())
    assert eng.fighters[0].ice_dash_charges == 2
    froze = False
    for t in range(12):
        _, evs_f = eng.step(ActionCommand(MoveDir.IDLE, CombatAction.BREAK_F if t == 0 else CombatAction.NONE), ActionCommand())
        if any(e.event_type == EventType.FROST_DASH and e.target_id == 1 for e in evs_f):
            froze = True
            break
    assert froze and eng.fighters[0].ice_dash_charges == 1 and eng.fighters[1].frozen_ticks > 40


def test_dojo_dummy_mode_toggle_refill_and_two_step_showdown_flow() -> None:
    """Dojo defaults to dummy (AI OFF), supports G toggle / T refill / hero+weapon swap; Showdown uses 2-step flow."""
    app = GameApp(headless=True, start_screen=ScreenState.MAIN_MENU, seed=90)

    # Two-step Showdown: MAIN_MENU -> SHOWDOWN_HUB (select stage) -> SHOWDOWN_PREP (hero/weapon) -> IN_GAME
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_1)])
    assert app.screen_state == ScreenState.SHOWDOWN_HUB
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)])
    assert app.screen_state == ScreenState.SHOWDOWN_PREP
    app.step_frame(events=[])  # Render prep screen cleanly
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE)])
    assert app.screen_state == ScreenState.SHOWDOWN_HUB
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)])
    assert app.screen_state == ScreenState.SHOWDOWN_PREP
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)])
    assert app.screen_state == ScreenState.IN_GAME and app.game_mode == GameMode.SHOWDOWN_PVE

    # Dojo defaults to AI OFF (木桩(关AI)) with full rage & clickable training bar!
    app.start_dojo_mode()
    assert app.dojo_ai_mode_idx == 0
    assert app.engine.fighters[0].rage == 100.0
    p1_x0, p1_y0 = app.engine.fighters[1].x, app.engine.fighters[1].y
    for _ in range(30):
        app.step_frame(events=[])
    assert app.engine.fighters[1].x == p1_x0 and app.engine.fighters[1].y == p1_y0
    assert len(app.renderer.dojo_buttons) >= 7  # AI toggle + 3 heroes + 3 weapons + refill!

    # Press G cycles Dojo AI mode cleanly
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_g, scancode=pygame.KSCAN_G)])
    assert app.dojo_ai_mode_idx == 1

    # Click hero button inside Dojo bar swaps to 季沧海 immediately
    ji_btn = next(r for r, a, p in app.renderer.dojo_buttons if a == "dojo_hero" and p["hero_id"] == "ji_canghai")
    app.step_frame(events=[pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=ji_btn.center)])
    assert app.player_hero_id == "ji_canghai"
    assert app.engine.fighters[0].hero_id == "ji_canghai"

    # Press T refills HP, stamina, rage & clears F cooldown
    app.engine.fighters[0].hp = 300.0
    app.engine.fighters[0].rage = 0.0
    app.engine.fighters[0].break_cd = 400
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_t, scancode=pygame.KSCAN_T)])
    assert app.engine.fighters[0].hp == app.engine.fighters[0].max_hp
    assert app.engine.fighters[0].rage == 100.0
    assert app.engine.fighters[0].break_cd == 0
