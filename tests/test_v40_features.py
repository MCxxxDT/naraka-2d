"""v4.0 test suite: floor grapple, [E] interact portals & drops, true disarm bare-handed combat,
6-tier weapon rarity, Boss vision range & cross-floor isolation, 8-theme Infinite Tower,
persistent HP & supplies, [Tab] Backpack, [1/2] weapon swap & silent background boss training."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pygame

from blade_mind.ai import BackgroundBossTrainer, Fair200msPPOAgent, PlayerHabitProfile, RuleFSMAgent
from blade_mind.core.types import (
    ActionCommand,
    CombatAction,
    EventType,
    FighterState,
    GameMode,
    MoveDir,
    RoundStats,
    ScreenState,
)
from blade_mind.core.weapons import (
    RARITY_CATALOG,
    get_rarity_spec,
    get_weapon_display_name,
    roll_tower_rarity,
)
from blade_mind.core.world_map import FLOOR_LAYOUTS, NUM_FLOORS
from blade_mind.engine import (
    CombatEngine,
    PlayerInventory,
    build_tower_floor_boss,
)
from main import GameApp


def test_grapple_hooks_open_floor_and_pulls_fighter() -> None:
    """Q+LMB aiming at open floor MUST hook the ground and zip the player there."""
    eng = CombatEngine(seed=701)
    eng.reset(seed=701, single_round=True, start_floor=0, multi_floor=True)
    eng.fighters[0].x, eng.fighters[0].y, eng.fighters[0].facing = 400.0, 360.0, 0.0
    eng.fighters[1].x, eng.fighters[1].y = 400.0, 120.0  # Well out of the way
    got_ground = False
    for t in range(40):
        cmd0 = ActionCommand(
            MoveDir.IDLE,
            CombatAction.GRAPPLE_ENEMY if t == 0 else CombatAction.NONE,
            aim_angle=0.0,
            grapple_target=(580.0, 360.0) if t == 0 else None,
        )
        _, evs = eng.step(cmd0, ActionCommand())
        if any(e.event_type == EventType.GROUND_GRAPPLE and e.actor_id == 0 for e in evs):
            got_ground = True
            break
    assert got_ground, "Grappling open ground should emit GROUND_GRAPPLE!"
    for _ in range(30):
        eng.step(ActionCommand(), ActionCommand())
    assert eng.fighters[0].x > 520.0


def test_interactive_e_portal_and_true_disarm_drop_pickup() -> None:
    """Portals require [E] when require_interact_for_portal=True; parry drops weapon & makes victim unarmed."""
    eng = CombatEngine(seed=702)
    eng.reset(seed=702, single_round=True, start_floor=0, multi_floor=True, require_interact_for_portal=True)
    gate = FLOOR_LAYOUTS[0].portals[0]
    eng.fighters[0].x, eng.fighters[0].y = gate.x, gate.y
    snap, evs = eng.step(ActionCommand(interact=False), ActionCommand())
    assert snap.fighters[0].floor == 0, "Walking onto portal without [E] MUST NOT auto-teleport!"
    assert "[E]" in snap.interact_prompt
    snap2, evs2 = eng.step(ActionCommand(interact=True), ActionCommand())
    assert snap2.fighters[0].floor == 1
    assert any(e.event_type == EventType.FLOOR_CHANGE for e in evs2)

    # True disarm drop: parry drops P0's weapon -> P0 becomes unarmed (no blue charge!), [E] re-equips!
    eng.reset(seed=703, single_round=True, start_floor=0, multi_floor=False, p1_weapon="hengdao", p1_weapon_rarity="gold")
    eng.fighters[0].x, eng.fighters[0].y, eng.fighters[0].facing = 440.0, 360.0, 0.0
    eng.fighters[1].x, eng.fighters[1].y, eng.fighters[1].facing = 505.0, 360.0, math.pi
    for _ in range(34):
        eng.step(ActionCommand(MoveDir.IDLE, CombatAction.HOLD_CHARGE), ActionCommand())
    dropped = False
    for t in range(25):
        snap, evs = eng.step(
            ActionCommand(MoveDir.IDLE, CombatAction.RELEASE_BLUE if t == 0 else CombatAction.NONE),
            ActionCommand(MoveDir.IDLE, CombatAction.PARRY if t == 8 else CombatAction.NONE),
        )
        if any(e.event_type == EventType.WEAPON_DROP and e.actor_id == 0 for e in evs):
            dropped = True
            break
    assert dropped, "Parrying an armed attacker MUST physically drop their weapon onto the floor!"
    assert eng.fighters[0].is_unarmed is True
    assert eng.fighters[0].weapon_id == "unarmed"
    wdrop = next(d for d in snap.ground_drops if d.kind == "weapon")
    assert wdrop.rarity == "gold"

    # After disarm stun ends, unarmed fighter cannot blue-charge!
    for _ in range(90):
        eng.step(ActionCommand(), ActionCommand())
    snap_u, _ = eng.step(ActionCommand(MoveDir.IDLE, CombatAction.HOLD_CHARGE), ActionCommand())
    assert snap_u.fighters[0].state != FighterState.CHARGING
    # Let the unarmed punch finish cleanly back to IDLE before picking up the dropped weapon
    for _ in range(30):
        eng.step(ActionCommand(), ActionCommand())

    # Walk over dropped blade and press [E] to re-equip gold hengdao!
    eng.fighters[0].x, eng.fighters[0].y = wdrop.x, wdrop.y
    snap_p, evs_p = eng.step(ActionCommand(interact=True), ActionCommand())
    assert any(e.event_type == EventType.ITEM_PICKUP and e.actor_id == 0 for e in evs_p)
    assert snap_p.fighters[0].is_unarmed is False
    assert snap_p.fighters[0].weapon_id == "hengdao"
    assert snap_p.fighters[0].weapon_rarity == "gold"


def test_six_tier_weapon_rarity_and_boss_vision_cross_floor_isolation() -> None:
    """All 6 Naraka rarities scale damage/aegis monotonically; Boss loses sight outside vision or across floors."""
    assert len(RARITY_CATALOG) == 6
    dmg_mults = [r.dmg_mult for r in RARITY_CATALOG]
    assert dmg_mults == sorted(dmg_mults) and dmg_mults[-1] > 1.45
    assert "红" not in get_weapon_display_name("spear", "red")  # Uses authentic tier label 仙·长枪
    assert "仙·长枪" == get_weapon_display_name("spear", "red")
    assert roll_tower_rarity(15) in ("blue", "purple", "gold", "red")
    assert roll_tower_rarity(20, is_milestone=True) in ("purple", "gold", "red")

    # Boss vision range blocks omniscient chase beyond vision_range (430px)
    eng = CombatEngine(seed=704)
    eng.reset(seed=704, single_round=True, start_floor=0, multi_floor=True)
    eng.fighters[0].x, eng.fighters[0].y = 140.0, 360.0
    eng.fighters[1].x, eng.fighters[1].y = 760.0, 360.0  # 620px apart > 430px vision!
    snap = eng.get_snapshot()
    fsm = RuleFSMAgent(style="white_rush", seed=7, vision_range=430.0)
    cmd = fsm.act(snap.fighters[1], snap.fighters[0], snap)
    assert cmd.combat in (CombatAction.NONE, CombatAction.HEAL_C)
    assert "超出视野" in fsm.get_counter_tactic_label()

    # Cross-floor isolation: player escapes out of sight -> Boss stays on its floor!
    eng.fighters[0].floor = 1
    snap_diff = eng.get_snapshot()
    cmd_cf = fsm.act(snap_diff.fighters[1], snap_diff.fighters[0], snap_diff)
    assert "守层警戒" in fsm.get_counter_tactic_label()
    assert cmd_cf.combat in (CombatAction.NONE, CombatAction.HEAL_C)


def test_infinite_tower_eight_themes_persistent_hp_backpack_and_silent_trainer(tmp_path: Path) -> None:
    """8 rotating themes, persistent HP/supplies, Tab backpack + 1/2 swap, and silent background training log."""
    assert NUM_FLOORS == 8
    seen_themes = {build_tower_floor_boss(fl).theme_floor_id for fl in range(1, 9)}
    assert seen_themes == set(range(8))
    b15 = build_tower_floor_boss(15)
    assert b15.boss_rarity == "red" and b15.affix_label != ""

    # Silent background Boss Trainer writes JSON without UI popup
    log_file = tmp_path / "boss_training_log.json"
    trainer = BackgroundBossTrainer(log_path=log_file)
    prof = PlayerHabitProfile()
    plan = trainer.submit_round_async(
        prof,
        RoundStats(white_hits=[20, 2], blue_hits=[1, 3]),
        player_hero="gu_qinghan",
        player_weapon="fist_blade",
        sync=True,
    )
    assert "白刀" in plan.counter_tag and log_file.is_file()
    data = json.loads(log_file.read_text(encoding="utf-8"))
    assert data["latest"]["dominant_style"] == "莽夫白刀流"

    # Full Infinite Tower loop: kill Floor 1 Boss -> loot_phase (NO auto-heal!) -> pick up weapon -> [E] ascend to Floor 2!
    app = GameApp(headless=True, start_screen=ScreenState.MAIN_MENU, seed=705)
    app.start_tower_mode(start_floor=1)
    assert app.tower_mode is True and app.tower_floor == 1
    app.engine.fighters[0].hp = 412.0  # Damaged during fight
    app.engine.fighters[1].hp = 0.0
    app.engine._check_round_end([])
    app._arena = app.engine.get_snapshot()
    app.step_frame(events=[])

    # Must NOT popup modal or auto-heal; stays IN_GAME in peaceful loot_phase with glowing 魂冢 loot_box!
    assert app.screen_state == ScreenState.IN_GAME
    assert app._tower_cleared_awaiting_exit is True
    assert app.engine.loot_phase is True
    assert math.isclose(app.engine.fighters[0].hp, 412.0, abs_tol=1.0)
    assert len(app._arena.ground_drops) == 1 and app._arena.ground_drops[0].kind == "loot_box"

    # Open [Tab] Backpack overlay cleanly
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_TAB, scancode=pygame.KSCAN_TAB)])
    assert app.screen_state == ScreenState.BACKPACK
    app.step_frame(events=[])  # Render backpack cleanly
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_TAB, scancode=pygame.KSCAN_TAB)])
    assert app.screen_state == ScreenState.IN_GAME

    # Equip second weapon slot & swap via [1]/[2]
    inv: PlayerInventory = app.inventory
    inv.add_weapon("spear", "purple", auto_equip_empty=True)
    assert inv.slots[1] is not None
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_2, scancode=pygame.KSCAN_2)])
    assert app.engine.fighters[0].weapon_id == "spear" and app.engine.fighters[0].weapon_rarity == "purple"

    # Walk to UP exit portal and press [E] -> opens PORTAL_CONFIRM modal; confirming enters F2 with persisted HP + medkit!
    cur_fl = app.engine.fighters[0].floor
    ps = FLOOR_LAYOUTS[cur_fl].portals
    portal = next((p for p in ps if p.target_floor > cur_fl), ps[0])
    app.engine.fighters[0].x, app.engine.fighters[0].y = portal.x, portal.y
    app.engine.fighters[0].floor_cd = 0
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_e, scancode=pygame.KSCAN_E)])
    assert app.screen_state == ScreenState.PORTAL_CONFIRM
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, scancode=pygame.KSCAN_RETURN)])
    assert app.screen_state == ScreenState.IN_GAME
    assert app.tower_floor == 2
    assert math.isclose(app.engine.fighters[0].hp, 632.0, abs_tol=3.0), "Tower persists HP + medkit, NOT full auto-heal!"
