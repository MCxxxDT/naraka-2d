"""Regression tests for v4.1 playtest fixes:
1. Mid-combat accidental [R] restart blocked; allowed after round/match end.
2. DISARMED stagger is NEVER overwritten/shortened by follow-up white hits, plus parry recoil.
3. Silence (`silence_ticks > 0`) blocks ULTIMATE_V inside WHITE_1, CHARGING, and HEALING (Issue #9 P0).
4. Strict adjacent-floor portals (`abs(target - cur) == 1`) across all 8 floors.
5. Souljade 6-slot loadout cap, spare bag swap, save/load persistence, and `shihun` blade_wave projectile.
6. Boss death `loot_box` (`魂冢`) -> `[E]` opens LOOT_BOX -> claim & save resume (`cleared 11 -> 12`, `dead 11 -> 11`).
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame

from blade_mind.client.input_handler import InputHandler
from blade_mind.core.config import DISARM_DURATION_TICKS, MAX_RAGE
from blade_mind.core.types import (
    ActionCommand,
    CombatAction,
    EventType,
    FighterState,
    ScreenState,
)
from blade_mind.core.world_map import FLOOR_LAYOUTS, NUM_FLOORS
from blade_mind.engine.combat_engine import CombatEngine
from blade_mind.engine.showdown import ShowdownCampaign
from blade_mind.engine.tower import MAX_EQUIPPED_SOULJADES, PlayerInventory, build_tower_floor_boss
from main import GameApp


def test_mid_combat_r_key_does_not_restart() -> None:
    pygame.init()
    eng = CombatEngine(seed=1)
    snap = eng.reset(single_round=True, start_floor=0, multi_floor=True)
    ih = InputHandler()
    r_ev = [pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_r, "scancode": pygame.KSCAN_R})]

    _, flags_live = ih.process(r_ev, snap, mouse_pos=(640, 360), will_step_sim=True)
    assert flags_live.restart is False

    eng.round_over = True
    snap_over = eng.get_snapshot()
    _, flags_over = ih.process(r_ev, snap_over, mouse_pos=(640, 360), will_step_sim=True)
    assert flags_over.restart is True


def test_disarmed_stagger_not_overwritten_by_white_hit() -> None:
    eng = CombatEngine(seed=7)
    eng.reset(single_round=True, start_floor=0, multi_floor=True, p1_weapon="hengdao", p2_weapon="hengdao")
    f0, f1 = eng.fighters
    f0.x, f0.y = 480.0, 360.0
    f0.facing = 0.0
    f1.x, f1.y = 540.0, 360.0
    f1.facing = 3.14159

    # Force f1 into DISARMED (84 ticks) and strike with f0 white hit
    eng._enter_disarmed(f1)
    assert f1.state == FighterState.DISARMED
    assert f1.disarm_ticks == DISARM_DURATION_TICKS

    hit_seen = False
    for _ in range(18):
        snap, evs = eng.step(ActionCommand(combat=CombatAction.WHITE_ATTACK), ActionCommand())
        if any(e.event_type == EventType.WHITE_HIT and e.actor_id == 0 for e in evs):
            hit_seen = True
            assert snap.fighters[1].state == FighterState.DISARMED
            assert snap.fighters[1].disarm_ticks >= DISARM_DURATION_TICKS - 22
            break
    assert hit_seen


def test_parry_success_applies_recoil_and_jinshi_detail() -> None:
    eng = CombatEngine(seed=9)
    eng.reset(
        single_round=True, start_floor=0, multi_floor=True,
        p1_souljades=("jinshi",), p1_weapon="hengdao", p2_weapon="hengdao",
    )
    f0, f1 = eng.fighters
    f0.x, f0.y = 480.0, 360.0
    f0.facing = 0.0
    f0.hp = 600.0
    f1.x, f1.y = 555.0, 360.0
    f1.facing = 3.14159

    # Charge f1 past CHARGE_TIER1_TICKS (32) into blue release and parry with f0
    for _ in range(36):
        eng.step(ActionCommand(), ActionCommand(combat=CombatAction.HOLD_CHARGE))
    eng.step(ActionCommand(combat=CombatAction.PARRY), ActionCommand(combat=CombatAction.RELEASE_BLUE))

    parried = False
    for _ in range(20):
        snap, evs = eng.step(ActionCommand(), ActionCommand())
        for e in evs:
            if e.event_type == EventType.PARRY_SUCCESS and e.actor_id == 0:
                parried = True
                assert "jinshi:" in e.detail
                assert snap.fighters[1].state == FighterState.DISARMED
                assert snap.fighters[1].x > 580.0  # Knocked back crisply!
                assert snap.fighters[0].hp > 700.0  # Jinshi +180 heal!
                break
        if parried:
            break
    assert parried


def test_silence_blocks_ultimate_v_in_white_charging_and_healing() -> None:
    for mode in ("white_1", "charging", "healing"):
        eng = CombatEngine(seed=13)
        eng.reset(single_round=True, start_floor=0, multi_floor=True)
        f0 = eng.fighters[0]
        f0.rage = MAX_RAGE
        f0.silence_ticks = 90
        if mode == "white_1":
            eng.step(ActionCommand(combat=CombatAction.WHITE_ATTACK), ActionCommand())
            assert f0.state == FighterState.WHITE_1
        elif mode == "charging":
            eng.step(ActionCommand(combat=CombatAction.HOLD_CHARGE), ActionCommand())
            assert f0.state == FighterState.CHARGING
        else:
            f0.hp = 500.0
            eng.step(ActionCommand(combat=CombatAction.HEAL_C), ActionCommand())
            assert f0.state == FighterState.HEALING
        snap, _ = eng.step(ActionCommand(combat=CombatAction.ULTIMATE_V), ActionCommand())
        assert snap.fighters[0].state != FighterState.ULTIMATE_V, f"Silence leaked V in {mode}"


def test_adjacent_only_portals_and_infinite_tower_resume_save(tmp_path: Path) -> None:
    # 1. Strict adjacent-only portals across all 8 floors
    for fid in range(NUM_FLOORS):
        for p in FLOOR_LAYOUTS[fid].portals:
            assert abs(p.target_floor - fid) == 1

    # 2. Tower scales infinitely past floor 11/12/25
    b12 = build_tower_floor_boss(12)
    b25 = build_tower_floor_boss(25)
    assert b12.tower_floor == 12 and b25.tower_floor == 25
    assert b25.boss_hp > b12.boss_hp

    # 3. Cleared Floor 11 -> resume defaults to Floor 12; Died on Floor 11 -> retry Floor 11
    save_file = tmp_path / "showdown_save.json"
    c1 = ShowdownCampaign(seed=1, save_path=save_file)
    c1.player_level = 12
    inv = PlayerInventory()
    inv.add_weapon("spear", "gold")
    for jid in ("shihun", "jinshi", "lianhuan", "youming", "feisuo", "qingnang", "jingang"):
        inv.add_jade(jid)
    assert len(inv.equipped_jades) == MAX_EQUIPPED_SOULJADES == 6
    assert inv.spare_jades == ["jingang"]

    c1.save_tower_checkpoint(next_floor=12, status="cleared", hp=640.0, heals=4, grapples=5, inventory_dict=inv.to_dict())
    c2 = ShowdownCampaign(seed=2, save_path=save_file)
    assert c2.player_level == 12
    assert c2.tower_next_floor == 12
    assert c2.tower_last_status == "cleared"
    assert c2.tower_saved_hp == 640.0
    inv2 = PlayerInventory.from_dict(c2.tower_inventory_data)
    assert len(inv2.equipped_jades) == 6 and inv2.spare_jades == ["jingang"]
    # Equip spare jade requires unequipping one first
    assert inv2.equip_jade("jingang") is False
    assert inv2.unequip_jade("qingnang") is True
    assert inv2.equip_jade("jingang") is True
    assert "jingang" in inv2.equipped_jades and "qingnang" in inv2.spare_jades

    # Died on Floor 11 -> retry Floor 11
    c2.save_tower_checkpoint(next_floor=11, status="dead", hp=c2.player_level_max_hp, heals=2, grapples=3, inventory_dict=inv2.to_dict())
    c3 = ShowdownCampaign(seed=3, save_path=save_file)
    assert c3.tower_next_floor == 11 and c3.tower_last_status == "dead"

    # Fresh reset preserves player level & best floor (12)
    c3.reset_tower_progress(full_hp=c3.player_level_max_hp)
    assert c3.tower_next_floor == 1 and c3.tower_best_floor == 12 and c3.player_level == 12


def test_shihun_spawns_blade_wave_and_tower_loot_box_flow(tmp_path: Path) -> None:
    # 1. Shihun launches flying blade_wave on BLUE_RELEASE_2 (CHARGE_TIER2_TICKS = 66)
    eng = CombatEngine(seed=21)
    eng.reset(single_round=True, start_floor=0, multi_floor=True, p1_souljades=("shihun",))
    for _ in range(72):
        eng.step(ActionCommand(combat=CombatAction.HOLD_CHARGE), ActionCommand())
    snap, evs = eng.step(ActionCommand(combat=CombatAction.RELEASE_BLUE), ActionCommand())
    assert any(p.kind == "blade_wave" for p in snap.projectiles)
    assert any(e.event_type == EventType.BLUE_RELEASE and "shihun" in e.detail for e in evs)

    # 2. Tower Boss death spawns glowing `loot_box` -> [E] opens ScreenState.LOOT_BOX -> take & continue
    app = GameApp(headless=True, seed=33)
    app.showdown._save_path = tmp_path / "tower_save.json"
    app.start_tower_mode(start_floor=3, keep_inventory=False)
    app.engine.fighters[1].hp = 0.0
    app.engine._check_round_end([])
    app._arena = app.engine.get_snapshot()

    # Step once so Tower Boss death handler spawns loot_box & saves checkpoint (`next_floor = 4`)
    app.step_frame([])
    assert any(d.kind == "loot_box" for d in app._arena.ground_drops)
    assert app.showdown.tower_next_floor == 4
    assert app.showdown.tower_last_status == "cleared"

    # Walk next to loot_box & press [E]
    lb = next(d for d in app._arena.ground_drops if d.kind == "loot_box")
    app.engine.fighters[0].x, app.engine.fighters[0].y = lb.x, lb.y
    app._arena = app.engine.get_snapshot()
    e_ev = [pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_e, "scancode": pygame.KSCAN_E})]
    app.step_frame(e_ev)
    assert app.screen_state == ScreenState.LOOT_BOX

    # Claim all loot & continue straight to Floor 4
    app._handle_menu_action("loot_continue_next", {})
    assert app.screen_state == ScreenState.IN_GAME
    assert app.tower_floor == 4
    assert len(app.inventory.bag) >= 1 or app.inventory.slots[1] is not None
