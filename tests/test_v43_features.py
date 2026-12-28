"""Regression tests for v4.3 inventory, disarm sync, full-bag loot & Dojo isolation."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame

from blade_mind.core.types import ActionCommand, CombatAction, GameMode, ScreenState
from blade_mind.engine.tower import MAX_BAG_WEAPONS, WeaponItem
from main import GameApp


def test_backpack_slot2_equip_and_drop_slot(tmp_path: Path) -> None:
    app = GameApp(headless=True, seed=11)
    app.showdown._save_path = tmp_path / "save.json"
    app.start_tower_mode(start_floor=2, keep_inventory=False)
    app.inventory.slots = [WeaponItem("hengdao", "gold"), WeaponItem("spear", "white")]
    app.inventory.active_slot = 0
    app.inventory.bag = [WeaponItem("fist_blade", "red")]

    # Equip bag[0] into SLOT 2 (slot_idx=1) while holding SLOT 1!
    app._handle_menu_action("bag_equip", {"bag_idx": 0, "slot_idx": 1})
    assert app.inventory.slots[0] is not None and app.inventory.slots[0].weapon_id == "hengdao"
    assert app.inventory.slots[1] is not None and app.inventory.slots[1].weapon_id == "fist_blade"
    assert app.inventory.slots[1].rarity == "red"
    assert app.inventory.bag[0].weapon_id == "spear"

    # Drop SLOT 2 cleanly to floor
    app._handle_menu_action("bag_drop_slot", {"slot_idx": 1})
    assert app.inventory.slots[1] is None
    assert any(d.kind == "weapon" and d.weapon_id == "fist_blade" for d in app._arena.ground_drops)


def test_parry_disarm_removes_weapon_from_inventory(tmp_path: Path) -> None:
    app = GameApp(headless=True, seed=17)
    app.showdown._save_path = tmp_path / "save.json"
    app.start_tower_mode(start_floor=1, keep_inventory=False)
    assert app.inventory.slots[0] is not None
    f0, f1 = app.engine.fighters
    f0.x, f0.y = 480.0, 360.0
    f0.facing = 0.0
    f1.x, f1.y = 555.0, 360.0
    f1.facing = 3.14159

    # P0 charges past tier 1 and P1 parries P0 -> P0 disarmed & weapon removed from inventory slot!
    for _ in range(36):
        app.engine.step(ActionCommand(combat=CombatAction.HOLD_CHARGE), ActionCommand())
    app.engine.step(ActionCommand(combat=CombatAction.RELEASE_BLUE), ActionCommand(combat=CombatAction.PARRY))
    dropped = False
    for _ in range(20):
        _, evs = app.engine.step(ActionCommand(), ActionCommand())
        if any(e.actor_id == 0 and e.event_type.name == "WEAPON_DROP" for e in evs):
            dropped = True
            break
    assert dropped is True
    assert app.engine.fighters[0].is_unarmed is True
    assert app.inventory.slots[0] is None, "Disarmed weapon MUST be removed from inventory!"


def test_full_bag_loot_box_never_deletes_weapon(tmp_path: Path) -> None:
    app = GameApp(headless=True, seed=23)
    app.showdown._save_path = tmp_path / "save.json"
    app.start_tower_mode(start_floor=5, keep_inventory=False)
    app.inventory.slots = [WeaponItem("fist_blade", "gold"), WeaponItem("spear", "white")]
    app.inventory.active_slot = 0
    app.inventory.bag = [WeaponItem("hengdao", "white") for _ in range(MAX_BAG_WEAPONS)]
    app._tower_loot_data = {
        "boss_name": "测试首领",
        "weapon_id": "hengdao",
        "rarity": "red",
        "jade_spec": None,
        "pills": 2,
        "spools": 2,
        "medkit_hp": 120,
        "xp_gained": 200,
        "leveled_up": 0,
        "taken": False,
        "weapon_taken": False,
    }
    app.screen_state = ScreenState.LOOT_BOX

    # Open backpack from loot box -> resume returns straight back to LOOT_BOX!
    app._handle_menu_action("loot_open_bag", {})
    assert app.screen_state == ScreenState.BACKPACK
    app._handle_menu_action("resume", {})
    assert app.screen_state == ScreenState.LOOT_BOX

    # Take all while full -> drops red hengdao on floor + sets overflow warning!
    app._handle_menu_action("loot_take_all", {})
    assert "overflow_msg" in app._tower_loot_data and "已掉落地面" in str(app._tower_loot_data["overflow_msg"])
    assert any(d.kind == "weapon" and d.weapon_id == "hengdao" and d.rarity == "red" for d in app._arena.ground_drops)


def test_dojo_and_duel_isolated_from_tower_mode(tmp_path: Path) -> None:
    app = GameApp(headless=True, seed=29)
    app.showdown._save_path = tmp_path / "save.json"
    app.start_tower_mode(start_floor=15, keep_inventory=False)
    assert app.tower_mode is True

    # Enter Dojo -> MUST clear tower_mode and start with stationary Training Dummy (AI OFF)!
    app.start_dojo_mode()
    assert app.tower_mode is False
    assert app.game_mode == GameMode.DOJO_TUTORIAL
    assert app.dojo_ai_mode_idx == 0
    assert app.engine.fighters[1].state.name == "IDLE"
    tel = app._build_telemetry()
    assert tel.tower_mode is False and tel.dojo_ai_mode_idx == 0
    for _ in range(30):
        app.step_frame([])
    # Dummy stays peacefully idle without attacking player
    assert app.engine.fighters[1].hp == app.engine.fighters[1].max_hp

    # Enter Tower again, then Duel -> MUST clear tower_mode!
    app.start_tower_mode(start_floor=10, keep_inventory=False)
    app.start_duel_mode()
    assert app.tower_mode is False and app.game_mode == GameMode.DUEL_1V1


def test_loot_phase_clears_hitstop_execute_and_steps_projectiles(tmp_path: Path) -> None:
    """Fix for frozen rings / blade_wave / focus_lines / stale 可处决! after Boss KO."""
    app = GameApp(headless=True, seed=31)
    app.showdown._save_path = tmp_path / "save.json"
    app.start_tower_mode(start_floor=6, keep_inventory=False)
    eng = app.engine
    eng.hitstop_ticks = 7
    eng.fighters[0].can_execute_ticks = 90
    eng.fighters[1].awakened_ticks = 300
    eng._spawn_projectile(eng.fighters[0], "blade_wave", 760.0, 30.0, 18, 68.0, 125.0)
    eng.fighters[1].hp = 0.0
    eng._check_round_end([])

    assert eng.hitstop_ticks == 0
    assert eng.fighters[0].can_execute_ticks == 0
    assert eng.fighters[1].awakened_ticks == 0
    assert len(eng._projectiles) == 0

    # Enter loot_phase and fire a new blade_wave -> it moves & expires instead of freezing!
    app._arena = eng.get_snapshot()
    app.step_frame([])
    assert eng.loot_phase is True
    eng._spawn_projectile(eng.fighters[0], "blade_wave", 760.0, 30.0, 6, 68.0, 125.0)
    start_x = eng._projectiles[0].x
    eng.step(ActionCommand(), ActionCommand())
    assert eng._projectiles[0].x > start_x
    for _ in range(8):
        eng.step(ActionCommand(), ActionCommand())
    assert len(eng._projectiles) == 0

