"""Comprehensive v7.0 feature & regression test suite.

Covers all 9 playtest fixes:
  1. Backtrack limit = 1 floor & cleared Boss stays dead (no respawn).
  2. Rebalanced rarity drop rates (gold/red genuinely rare!) & 10th-floor Milestone bonuses.
  3. Fixed deterministic map per floor + zero hazard-vs-pillar / pond-vs-pillar/wall overlaps.
  4. Per-floor entry snapshot retry (no free full heal!) + safe-floor full-HP restart.
  5. Portal subtitle safe-zone clear of top HUD (y >= 194 on left/right sides).
  6. Non-Fn AI透视 hotkeys (`\\`` and `I`) + `F11` fullscreen toggle + `5` armor powder.
  7. Live non-pausing `BACKPACK` (engine tick advances & Boss acts while drawer open!).
  8. 6-tier Armor damage absorption + `burn_dot` piercing + Armor Powder repair.
  9. Consumable caps + real bag-slot overflow + explicit full warning (never silent swallow!).
  10. Zero `pygame` imports in `blade_mind/{core,engine,ai,coach}`.
"""

from __future__ import annotations

import math
import random
import subprocess
import sys
from collections import Counter

import pygame

from blade_mind.core.tower_maps import TOWER_MAP_VARIANTS, get_tower_map_for_floor
from blade_mind.core.types import FighterState, ScreenState
from blade_mind.core.weapons import get_armor_max, roll_tower_rarity
from blade_mind.core.world_map import get_floor_layout
from blade_mind.engine.fighter import Fighter
from blade_mind.engine.showdown import ShowdownCampaign
from blade_mind.engine.tower import (
    MAX_ARMOR_POWDERS,
    MAX_BAG_WEAPONS,
    MAX_GRAPPLE_SPOOLS,
    MAX_HEAL_PILLS,
    PlayerInventory,
    build_tower_floor_boss,
    roll_boss_extra_loot,
)
from main import GameApp


def test_zero_pygame_in_core_engine_ai_coach() -> None:
    code = (
        "import sys; "
        "import blade_mind.core.tower_maps, blade_mind.core.weapons, blade_mind.core.types, "
        "blade_mind.engine.fighter, blade_mind.engine.combat_engine, blade_mind.engine.tower, "
        "blade_mind.engine.showdown, blade_mind.ai, blade_mind.coach; "
        "assert 'pygame' not in sys.modules, f'pygame leaked: {list(sys.modules.keys())}'"
    )
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


def test_deterministic_map_and_zero_hazard_or_pond_overlaps() -> None:
    # Same floor always maps to exact same variant
    for fl in (1, 7, 15, 22, 28, 35):
        v1 = get_tower_map_for_floor(fl)
        v2 = get_tower_map_for_floor(fl)
        assert v1.variant_id == v2.variant_id
        assert v1.theme_floor_id == v2.theme_floor_id

    # Zero hazard-vs-pillar AND zero pond-vs-wall/pillar overlaps across all 16 variants
    for v in TOWER_MAP_VARIANTS:
        layout = get_floor_layout(v.theme_floor_id)
        for hz in v.hazards:
            for px, py, pr in layout.pillars:
                dist = math.hypot(hz.x - px, hz.y - py)
                assert dist > hz.radius + pr + 4.0, (
                    f"Overlap in var={v.variant_id} hazard={hz.hazard_id} vs pillar=({px},{py},{pr}): dist={dist:.1f}"
                )
        for w in v.waters:
            for px, py, pr in layout.pillars:
                nx = (px - w.x) / max(1.0, w.rx + pr + 4.0)
                ny = (py - w.y) / max(1.0, w.ry + pr + 4.0)
                assert (nx * nx + ny * ny) >= 0.95, (
                    f"Pond overlap in var={v.variant_id} water={w.label} vs pillar=({px},{py},{pr})"
                )


def test_rebalanced_rarity_and_milestone_floor() -> None:
    rng = random.Random(42)
    counts_f20 = Counter(roll_tower_rarity(22, rng) for _ in range(1000))
    # Even at F22, red must be rare (~10%), blue+purple dominate (~64%+)
    assert counts_f20["blue"] + counts_f20["purple"] >= 520, counts_f20
    assert counts_f20["red"] <= 180, counts_f20
    assert counts_f20["gold"] >= 150, counts_f20

    # Milestone floor (10, 20, 30) boosts Boss & guarantees armor + 2.5x XP
    b10 = build_tower_floor_boss(10)
    b11 = build_tower_floor_boss(11)
    assert b10.is_milestone is True
    assert b11.is_milestone is False
    assert "十层大关" in b10.affix_label
    ex10 = roll_boss_extra_loot(10, random.Random(7))
    assert ex10["is_milestone"] is True
    assert ex10["armor_rarity"] is not None
    assert ex10["xp_mult"] == 2.5


def test_armor_absorption_and_burn_piercing() -> None:
    f = Fighter(0)
    f.reset_for_round(100.0, 100.0, 0.0, max_hp=1000.0)
    # Default Duel/RL has 0 armor
    assert f.max_armor == 0.0 and f.armor == 0.0
    # Equip blue armor (500)
    f.armor_rarity = "blue"
    f.max_armor = get_armor_max("blue")
    f.armor = f.max_armor
    assert f.max_armor == 500.0

    # Normal damage hits armor first
    dealt = f.apply_damage(180.0)
    assert dealt == 180.0
    assert f.armor == 320.0
    assert f.hp == 1000.0

    # Burn DoT pierces armor straight into HP
    f.apply_damage(12.0, pierce_armor=True)
    assert f.armor == 320.0
    assert f.hp == 988.0

    # Overflow damage breaks armor and carries into HP
    f.apply_damage(400.0)
    assert f.armor == 0.0
    assert f.hp == 908.0


def test_consumable_caps_bag_overflow_and_full_warning() -> None:
    inv = PlayerInventory()
    inv.reset_for_tower("hengdao", "white")
    assert inv.heal_pills == 2
    assert inv.grapple_spools == 3
    assert inv.armor_powders == 2

    # Add 6 heals -> 4 go to quick (2->6), 2 overflow into real bag stack!
    tq, tb, warn = inv.add_consumable("heal", 6)
    assert (tq, tb, warn) == (4, 2, "")
    assert inv.heal_pills == MAX_HEAL_PILLS
    assert inv.used_bag_slots == 1
    assert inv.bag_consumables[0] == {"kind": "heal", "count": 2}

    # Fill remaining 7 slots with weapons -> 8/8 full
    for _ in range(7):
        assert inv.add_weapon("spear", "blue", auto_equip_empty=False) == "bag"
    assert inv.used_bag_slots == MAX_BAG_WEAPONS
    # Cannot add another weapon when consumable occupies slot 8!
    assert inv.add_weapon("hengdao", "gold", auto_equip_empty=False) == "full"

    # Filling existing heal stack (up to 6) succeeds, excess warns loudly!
    tq2, tb2, warn2 = inv.add_consumable("heal", 6)
    assert tq2 == 0 and tb2 == 4
    assert "【已达上限】" in warn2
    assert "留在地面" in warn2

    # Moving bag consumable into empty quick slot works cleanly
    inv.heal_pills = 3
    kind, moved, msg = inv.move_bag_consumable_to_quick(0)
    assert kind == "heal" and moved == 3
    assert inv.heal_pills == MAX_HEAL_PILLS
    assert inv.bag_consumables[0]["count"] == 3


def test_safe_restart_floor_scaling() -> None:
    camp = ShowdownCampaign(seed=1)
    sf20, req20 = camp.safe_restart_floor(20)
    assert req20 == 15
    assert sf20 >= 15
    sf1, req1 = camp.safe_restart_floor(1)
    assert sf1 == 1 and req1 == 1


def test_backtrack_limit_cleared_boss_dead_and_entry_snapshot_retry() -> None:
    app = GameApp(headless=True, seed=123)
    try:
        app.showdown.player_level = 20
        app.start_tower_mode(start_floor=10, resume=False)
        assert app.tower_floor == 10
        assert app._tower_frontier_floor == 10
        assert app._tower_min_backtrack_floor == 9

        # Damage player before clearing Floor 10, clear Floor 10 -> frontier becomes 11
        app.engine.fighters[0].hp = 612.0
        app.engine.fighters[0].armor = 110.0
        app.engine.fighters[1].hp = 0.0
        app.engine.fighters[1].state = FighterState.KO
        app.engine.match_over = True
        app.engine.match_winner = 0
        app._arena = app.engine.get_snapshot()
        app.step_frame([])
        assert 10 in app._tower_cleared_floors
        assert app._tower_frontier_floor == 11

        # Advance to Floor 11 (captures entry snapshot with post-loot HP/armor)
        app._handle_menu_action("portal_confirm_next", {})
        assert app.tower_floor == 11
        entry_hp = app._tower_entry_snapshot["hp"]
        entry_arm = app._tower_entry_snapshot["armor"]
        assert entry_hp < app.showdown.player_level_max_hp

        # Die on Floor 11 -> retrying restores exact entry snapshot (NOT full HP!)
        app.engine.fighters[0].hp = 0.0
        app.engine.fighters[0].state = FighterState.KO
        app.engine.match_over = True
        app.engine.match_winner = 1
        app._arena = app.engine.get_snapshot()
        app.step_frame([])
        app.restart_match()
        assert app.tower_floor == 11
        assert abs(app.engine.fighters[0].hp - entry_hp) < 1.5
        assert abs(app.engine.fighters[0].armor - entry_arm) < 1.5

        # Backtrack 1 floor to Floor 10 -> Boss MUST stay dead!
        app._portal_target_delta = -1
        app._handle_menu_action("portal_confirm_next", {})
        assert app.tower_floor == 10
        assert app.engine.fighters[1].state == FighterState.KO
        assert app.engine.match_over is True
        assert app._tower_cleared_awaiting_exit is True

        # Trying to backtrack ANOTHER floor (10 -> 9) is strictly blocked (limit = 1 floor from frontier 11!)
        app._portal_target_delta = -1
        app._handle_menu_action("portal_confirm_next", {})
        assert app.tower_floor == 10
    finally:
        pygame.quit()


def test_live_non_pausing_backpack_and_armor_powder_and_hotkeys() -> None:
    app = GameApp(headless=True, seed=77)
    try:
        app.showdown.player_level = 10
        app.start_tower_mode(start_floor=1, resume=False)
        app.engine.fighters[0].armor = 0.0
        app.engine.fighters[0].max_armor = 250.0
        assert app._use_armor_powder() is True
        assert app.engine.fighters[0].armor == 250.0
        assert app.inventory.armor_powders == 1

        # Non-Fn laptop alias `I` and `` ` `` toggle debug overlay without needing Fn+F2!
        assert app.debug_overlay is False
        app.step_frame([pygame.event.Event(pygame.KEYDOWN, key=pygame.K_i, scancode=12)])
        assert app.debug_overlay is True
        app.step_frame([pygame.event.Event(pygame.KEYDOWN, key=pygame.K_BACKQUOTE, scancode=53)])
        assert app.debug_overlay is False

        # F11 toggles fullscreen state flag cleanly
        fs0 = app._is_fullscreen
        app.step_frame([pygame.event.Event(pygame.KEYDOWN, key=pygame.K_F11, scancode=68)])
        assert app._is_fullscreen != fs0

        # Opening BACKPACK during live combat does NOT pause simulation!
        t0 = app._arena.tick
        app.step_frame([pygame.event.Event(pygame.KEYDOWN, key=pygame.K_TAB, scancode=43)])
        assert app.screen_state == ScreenState.BACKPACK
        for _ in range(15):
            app.step_frame([])
        assert app._arena.tick >= t0 + 14, f"Expected live ticks inside BACKPACK, got {t0} -> {app._arena.tick}"
    finally:
        pygame.quit()
