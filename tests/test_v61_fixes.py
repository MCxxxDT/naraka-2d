"""v6.1 regression tests for playtest fixes: Tower level gates, pond passability, water charge, strict portals & damage numbers."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame
import pytest

from blade_mind.core.tower_maps import TOWER_MAP_VARIANTS, WaterZone
from blade_mind.core.types import (
    ActionCommand,
    CombatAction,
    CombatEvent,
    EventType,
    FighterState,
    MoveDir,
    RoundStats,
    ScreenState,
)
from blade_mind.core.world_map import FLOOR_LAYOUTS, get_floor_layout
from blade_mind.engine.combat_engine import CombatEngine
from blade_mind.engine.showdown import MAX_PLAYER_LEVEL, ShowdownCampaign
from blade_mind.engine.tower import build_tower_floor_boss


def test_tower_uncapped_level_recommended_level_and_rebalanced_boss() -> None:
    assert MAX_PLAYER_LEVEL >= 60
    camp = ShowdownCampaign()
    camp.player_level = 20
    camp.player_xp = 0
    gained, leveled = camp.award_battle_xp(RoundStats(), won=True, stage_idx=5)
    assert gained > 0
    camp.grant_bonus_xp(2500)
    assert camp.player_level > 20

    # Floor 26 boss is fair & exposes recommended level
    b26 = build_tower_floor_boss(26)
    assert b26.req_level == 22
    assert b26.boss_hp < 2600.0
    assert b26.boss_dmg_mult < 2.25

    camp.player_level = 20
    st, gap, p1m, bm = camp.check_tower_floor_access(26)
    assert st == "suppressed" and gap == 2 and p1m < 1.0 and bm > 1.0

    camp.player_level = 10
    st_lock, gap_lock, _, _ = camp.check_tower_floor_access(26)
    assert st_lock == "hard_locked" and gap_lock == 12

    camp.player_level = 24
    st_ok, gap_ok, p1_ok, b_ok = camp.check_tower_floor_access(26)
    assert st_ok == "ok" and gap_ok == 0 and p1_ok == 1.0 and b_ok == 1.0


def test_all_16_tower_map_ponds_have_zero_wall_or_pillar_overlap() -> None:
    for v in TOWER_MAP_VARIANTS:
        layout = FLOOR_LAYOUTS[v.theme_floor_id]
        for wz in v.waters:
            # Check center & inner cardinal points against walls
            for w in layout.walls:
                # Expand wall rect slightly for fighter clearance
                closest_x = max(w.x, min(wz.x, w.x + w.w))
                closest_y = max(w.y, min(wz.y, w.y + w.h))
                assert not wz.contains(closest_x, closest_y), (
                    f"Variant {v.variant_id} ({v.title_cn}) water {wz.label} overlaps wall {w}"
                )
            for px, py, pr in layout.pillars:
                dx, dy = px - wz.x, py - wz.y
                # Ensure pillar center + radius doesn't sit inside pond ellipse
                norm = ((max(0.0, abs(dx) - pr) / wz.rx) ** 2) + ((max(0.0, abs(dy) - pr) / wz.ry) ** 2)
                assert norm > 1.0, (
                    f"Variant {v.variant_id} ({v.title_cn}) water {wz.label} overlaps pillar ({px},{py},{pr})"
                )


def test_water_cancels_active_charge_and_gives_feedback_and_allows_tap_slash() -> None:
    eng = CombatEngine(seed=21)
    eng.reset(multi_floor=False)
    eng.set_tower_terrain(waters=(WaterZone(480, 360, 180, 120, "荷塘"),))
    eng.fighters[0].x, eng.fighters[0].y = 200.0, 360.0  # Dry
    eng.fighters[1].x, eng.fighters[1].y = 850.0, 360.0
    for _ in range(10):
        eng.step(ActionCommand(MoveDir.IDLE, CombatAction.HOLD_CHARGE), ActionCommand())
    assert eng.fighters[0].state == FighterState.CHARGING

    # Step fighter directly into pond -> charge cancels cleanly with water_block event!
    eng.fighters[0].x, eng.fighters[0].y = 480.0, 360.0
    _, ev1 = eng.step(ActionCommand(MoveDir.IDLE, CombatAction.HOLD_CHARGE), ActionCommand())
    _, ev2 = eng.step(ActionCommand(MoveDir.IDLE, CombatAction.HOLD_CHARGE), ActionCommand())
    all_ev = ev1 + ev2
    assert eng.fighters[0].state != FighterState.CHARGING
    assert eng.fighters[0].charge_ticks == 0
    assert any(e.detail == "water_block" for e in all_ev)

    # Tapping/releasing LMB in water triggers crisp WHITE_1 instead of swallowing input!
    eng.step(ActionCommand(MoveDir.IDLE, CombatAction.RELEASE_BLUE), ActionCommand())
    assert eng.fighters[0].state == FighterState.WHITE_1


def test_tower_strict_adjacent_portals_and_downward_goes_minus_one() -> None:
    from main import GameApp

    app = GameApp(headless=True, seed=7)
    app.showdown.player_level = 24
    app.start_tower_mode(start_floor=26, resume=False)
    app._tower_cleared_awaiting_exit = False
    f0 = app.engine.fighters[0]
    layout = get_floor_layout(f0.floor)
    up_portals = [p for p in layout.portals if p.target_floor > f0.floor]
    dn_portals = [p for p in layout.portals if p.target_floor < f0.floor]

    # UP portal must be STRICTLY locked while Boss is alive!
    if up_portals:
        up = up_portals[0]
        f0.x, f0.y = up.x, up.y
        app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_e, scancode=pygame.KSCAN_E)])
        assert app.screen_state == ScreenState.IN_GAME
        assert app.tower_floor == 26

    # DOWN portal goes to Floor 25 (-1), NEVER Floor 27 (+1)!
    if dn_portals:
        dn = dn_portals[0]
        f0.x, f0.y = dn.x, dn.y
        app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_e, scancode=pygame.KSCAN_E)])
        assert app.screen_state == ScreenState.PORTAL_CONFIRM
        assert app._portal_target_delta == -1
        app._handle_menu_action("portal_confirm_next", {})
        assert app.tower_floor == 25


def test_floating_damage_numbers_spawn_on_all_hits_and_burn_dot_has_no_blast() -> None:
    pygame.init()
    surf = pygame.display.set_mode((1280, 720))
    from blade_mind.client.renderer import InkRenderer

    eng = CombatEngine(seed=1)
    snap = eng.reset(multi_floor=False)
    rend = InkRenderer(screen=surf)
    events = [
        CombatEvent(1, EventType.WHITE_HIT, 0, target_id=1, value=48.0, x=600, y=360),
        CombatEvent(2, EventType.BLUE_HIT, 0, target_id=1, value=165.0, x=600, y=360),
        CombatEvent(3, EventType.EXECUTION_HIT, 0, target_id=1, value=210.0, x=600, y=360),
        CombatEvent(4, EventType.FIREBALL_HIT, 0, target_id=1, value=12.0, x=600, y=360, detail="burn_dot"),
    ]
    rings_before = len(rend.rings)
    for ev in events:
        rend._on_event(ev, snap)
    texts = [c.text for c in rend.callouts]
    assert "-48" in texts
    assert "-165!" in texts
    assert "-210!" in texts
    assert "-12" in texts
    # burn_dot must not add an extra blast ring! (Only EXECUTION_HIT adds 1 ring)
    assert len(rend.rings) - rings_before == 1
    pygame.quit()


def test_no_legacy_floor_numbers_in_biome_names_or_portals() -> None:
    banned = ("零层", "一层", "二层", "三层", "四层", "五层", "六层", "七层", "1F", "2F", "3F", "4F", "5F", "6F", "7F")
    for fl in FLOOR_LAYOUTS.values():
        for tok in banned:
            assert tok not in fl.name_cn, f"Stale floor label {tok} in {fl.name_cn}"
            assert tok not in fl.short_tag, f"Stale floor tag {tok} in {fl.short_tag}"
            for p in fl.portals:
                assert tok not in p.label, f"Stale portal label {tok} in {p.label}"
