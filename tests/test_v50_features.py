"""v5.0 regression tests: PR #11 icons/portraits, Issue #12 Slice 1 terrain/hazards & Issue #9 polish."""

from __future__ import annotations

import os
import sys

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame
import pytest

from blade_mind.core.tower_maps import (
    TOWER_MAP_VARIANTS,
    WATER_SPEED_MULT,
    ArenaHazard,
    TowerMapShuffleBag,
    WaterZone,
)
from blade_mind.core.types import ActionCommand, CombatAction, FighterState, MoveDir
from blade_mind.engine.combat_engine import CombatEngine


def _step(engine: CombatEngine, c0: CombatAction = CombatAction.NONE, m0: MoveDir = MoveDir.IDLE,
          c1: CombatAction = CombatAction.NONE, m1: MoveDir = MoveDir.IDLE, n: int = 1):
    all_ev = []
    for _ in range(n):
        _, ev = engine.step(
            ActionCommand(move_dir=m0, combat=c0),
            ActionCommand(move_dir=m1, combat=c1),
        )
        all_ev.extend(ev)
    return all_ev


def test_tower_map_shuffle_bag_non_repeating_16() -> None:
    bag = TowerMapShuffleBag(seed=42)
    assert len(TOWER_MAP_VARIANTS) == 16
    first_cycle = [bag.draw().variant_id for _ in range(16)]
    assert sorted(first_cycle) == list(range(16))
    # Cross-boundary draw must not repeat immediately
    next_id = bag.draw().variant_id
    assert next_id != first_cycle[-1]
    # Decoupled themes cover all 8 floor layouts
    themes = {v.theme_floor_id for v in TOWER_MAP_VARIANTS}
    assert themes == set(range(8))


def test_water_zone_slows_drains_stamina_and_blocks_charge_parry_heal() -> None:
    # Dry ground baseline
    eng_dry = CombatEngine(seed=1)
    eng_dry.reset(multi_floor=False, p1_hero="ning_hongye", p2_hero="ji_canghai", p1_weapon="hengdao", p2_weapon="hengdao")
    eng_dry.fighters[0].x, eng_dry.fighters[0].y = 480.0, 360.0
    eng_dry.fighters[1].x, eng_dry.fighters[1].y = 820.0, 360.0
    _step(eng_dry, m0=MoveDir.FORWARD, n=10)
    dry_dx = eng_dry.fighters[0].x - 480.0

    # Swimming water zone
    eng_w = CombatEngine(seed=1)
    eng_w.reset(multi_floor=False, p1_hero="ning_hongye", p2_hero="ji_canghai", p1_weapon="hengdao", p2_weapon="hengdao")
    eng_w.set_tower_terrain(waters=(WaterZone(480, 360, 180, 120, "荷塘"),), hazards=())
    eng_w.fighters[0].x, eng_w.fighters[0].y = 480.0, 360.0
    eng_w.fighters[1].x, eng_w.fighters[1].y = 820.0, 360.0
    _step(eng_w, n=1)  # detect water
    assert eng_w.is_in_water(0)

    s0 = eng_w.fighters[0].stamina
    eng_w.fighters[0].hp = 500.0
    x_start = eng_w.fighters[0].x
    _step(eng_w, m0=MoveDir.FORWARD, n=10)
    water_dx = eng_w.fighters[0].x - x_start
    assert water_dx < dry_dx * (WATER_SPEED_MULT + 0.08)
    assert eng_w.fighters[0].stamina < s0

    # Blocks charge, parry, heal while standing in water
    _step(eng_w, c0=CombatAction.HOLD_CHARGE, n=2)
    assert eng_w.fighters[0].state != FighterState.CHARGING
    _step(eng_w, c0=CombatAction.PARRY, n=2)
    assert eng_w.fighters[0].state != FighterState.PARRY
    _step(eng_w, c0=CombatAction.HEAL_C, n=2)
    assert eng_w.fighters[0].state != FighterState.HEALING


def test_telegraphed_spikes_cycle_and_damage_once() -> None:
    eng = CombatEngine(seed=2)
    eng.reset(multi_floor=False)
    hz = ArenaHazard("sp_test", "spikes", 480, 360, 62, cycle_ticks=180, telegraph_ticks=40, active_ticks=20, damage=48.0, knockback_px=10.0)
    eng.set_tower_terrain(hazards=(hz,))
    eng.fighters[0].x, eng.fighters[0].y = 480.0, 360.0
    eng.fighters[1].x, eng.fighters[1].y = 840.0, 360.0
    hp0 = eng.fighters[0].hp

    states_seen = set()
    hits = 0
    for _ in range(182):
        ev = _step(eng, n=1)
        _, h_snaps = eng.get_active_terrain()
        states_seen.add(h_snaps[0]["state"])
        hits += sum(1 for e in ev if e.detail == "hazard_spikes")

    assert {"idle", "telegraph", "active"}.issubset(states_seen)
    assert hits == 1
    assert eng.fighters[0].hp == pytest.approx(hp0 - 48.0)


def test_explosive_barrel_lights_telegraphs_and_explodes() -> None:
    eng = CombatEngine(seed=3)
    eng.reset(multi_floor=False, p1_hero="ning_hongye", p2_hero="ji_canghai", p1_weapon="hengdao", p2_weapon="hengdao")
    hz = ArenaHazard("br_test", "barrel", 520, 360, 28, cycle_ticks=0, telegraph_ticks=20, active_ticks=1, damage=95.0, knockback_px=80.0)
    eng.set_tower_terrain(hazards=(hz,))
    eng.fighters[0].x, eng.fighters[0].y = 470.0, 360.0
    eng.fighters[1].x, eng.fighters[1].y = 560.0, 360.0
    hp1 = eng.fighters[1].hp

    # White attack near barrel ignites fuse -> telegraph
    _step(eng, c0=CombatAction.WHITE_ATTACK, n=15)
    _, h_snaps = eng.get_active_terrain()
    assert h_snaps[0]["state"] in ("telegraph", "exploded")

    # Wait out fuse
    boom_events = _step(eng, n=30)
    _, h_snaps = eng.get_active_terrain()
    assert h_snaps[0]["state"] == "exploded"
    assert any(e.detail == "barrel_boom" for e in boom_events)
    assert eng.fighters[1].hp < hp1
    assert eng.fighters[1].burn_ticks > 0


def test_issue9_ji_canghai_ult_cancel_and_tackle_and_chuangbu_momentum() -> None:
    # 1. Ji Canghai V manual early cancel refunds proportional rage
    eng = CombatEngine(seed=4)
    eng.reset(multi_floor=False, p1_hero="ji_canghai", p2_hero="ning_hongye", p1_weapon="hengdao", p2_weapon="hengdao")
    p0 = eng.fighters[0]
    p0.awakened_ticks = 360
    p0.rage = 0.0
    ev = _step(eng, c0=CombatAction.ULTIMATE_V, n=1)
    assert p0.awakened_ticks == 0
    assert p0.rage > 40.0
    assert any(e.detail == "cancel_ult" for e in ev)

    # 2. Awakened dodge shoulder-bump ("火男顶人")
    eng2 = CombatEngine(seed=5)
    eng2.reset(multi_floor=False, p1_hero="ji_canghai", p2_hero="ning_hongye", p1_weapon="hengdao", p2_weapon="hengdao")
    eng2.fighters[0].x, eng2.fighters[0].y = 460.0, 360.0
    eng2.fighters[1].x, eng2.fighters[1].y = 505.0, 360.0
    eng2.fighters[0].awakened_ticks = 300
    hp1 = eng2.fighters[1].hp
    ev2 = _step(eng2, c0=CombatAction.DODGE, m0=MoveDir.FORWARD, n=8)
    assert any(e.detail == "tackle" for e in ev2)
    assert eng2.fighters[1].hp < hp1
    assert eng2.fighters[1].burn_ticks > 0

    # 3. Fist-blade Chuangbu completion retains +8 charge momentum
    eng3 = CombatEngine(seed=6)
    eng3.reset(multi_floor=False, p1_hero="ning_hongye", p2_hero="ji_canghai", p1_weapon="fist_blade", p2_weapon="hengdao")
    eng3.fighters[0].x, eng3.fighters[0].y = 400.0, 360.0
    eng3.fighters[1].x, eng3.fighters[1].y = 750.0, 360.0
    _step(eng3, c0=CombatAction.HOLD_CHARGE, n=10)
    pre_charge = eng3.fighters[0].charge_ticks
    assert pre_charge >= 8
    _step(eng3, c0=CombatAction.DODGE, m0=MoveDir.FORWARD, n=1)
    assert eng3.fighters[0].state == FighterState.CHUANG_BU
    _step(eng3, c0=CombatAction.HOLD_CHARGE, n=14)
    assert eng3.fighters[0].charge_ticks >= pre_charge + 8


def test_pr11_assets_portraits_and_frosted_screens() -> None:
    pygame.init()
    surf = pygame.display.set_mode((1280, 720))
    from blade_mind.client.renderer import (
        InkRenderer,
        draw_weapon_icon,
        get_hero_portrait_raw,
        get_weapon_icon_raw,
    )
    from blade_mind.client.screens import GameScreens
    from blade_mind.core.types import GameMode, ScreenState, TelemetrySnapshot
    from blade_mind.core.weapons import WEAPON_CATALOG

    # All 3 PR #11 weapon icons load cleanly and spear preserves wide 2:1 ratio!
    for ws in WEAPON_CATALOG:
        wid = ws.weapon_id
        raw = get_weapon_icon_raw(wid)
        assert raw is not None, f"Missing weapon icon for {wid}"
        assert draw_weapon_icon(surf, wid, pygame.Rect(40, 40, 96, 56), (200, 200, 200))
    spear_raw = get_weapon_icon_raw("spear")
    assert spear_raw is not None
    assert spear_raw.get_width() > spear_raw.get_height() * 1.6

    # All 3 photoreal portraits load (not small 256x256 procedural Gu Qinghan fallback!)
    for hid in ("ning_hongye", "ji_canghai", "gu_qinghan"):
        p_raw = get_hero_portrait_raw(hid)
        assert p_raw is not None
        assert p_raw.get_width() > 256

    # Terrain & hazards render smoothly inside InkRenderer
    eng = CombatEngine(seed=7)
    snap = eng.reset(multi_floor=True)
    mv = TOWER_MAP_VARIANTS[0]
    eng.set_tower_terrain(mv.waters, TOWER_MAP_VARIANTS[1].hazards)
    waters, hazards = eng.get_active_terrain()
    rend = InkRenderer(screen=surf)
    tel = TelemetrySnapshot(game_mode=GameMode.SHOWDOWN_PVE, tower_mode=True, tower_floor=1)
    rend.render(snap, [], tel, screen=surf, waters=waters, hazards=hazards)

    # Frosted-glass screens render without error
    from blade_mind.engine.showdown import ShowdownCampaign
    from blade_mind.engine.tower import PlayerInventory
    camp = ShowdownCampaign()
    inv = PlayerInventory()
    scr = GameScreens()
    scr._render_showdown_prep(surf, camp, "ning_hongye", "spear")
    scr._render_backpack(surf, inv, [], heal_charges=2, grapple_charges=3, tower_floor=1)
    scr._render_loot_box(surf, {"weapon_id": "spear", "rarity": "gold", "heal": 1, "grapple": 1, "xp": 120}, tower_floor=1, inventory=inv)
    pygame.quit()


def test_zero_pygame_in_core_engine_ai_coach() -> None:
    import subprocess
    code = (
        "import sys; "
        "import blade_mind.core, blade_mind.engine, blade_mind.ai, blade_mind.coach; "
        "import blade_mind.core.tower_maps; "
        "assert 'pygame' not in sys.modules, 'pygame leaked!'"
    )
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
