"""v3.0 test suite: authentic Chinese weapons (横刀/长枪/拳刃 + 闯步), Naraka heroes
(宁红夜/季沧海/顾清寒), progressive floor locking, hybrid level gates & anti-misclick UX."""

from __future__ import annotations

import math
from pathlib import Path

import pygame

from blade_mind.client.renderer import InkRenderer, get_hero_portrait_raw
from blade_mind.core.config import FAIR_DELAY_TICKS, PARRY_STARTUP_TICKS
from blade_mind.core.heroes import HERO_CATALOG, get_hero_spec
from blade_mind.core.types import (
    ActionCommand,
    CombatAction,
    EventType,
    FighterState,
    GameMode,
    MoveDir,
    RoundStats,
    ScreenState,
    TelemetrySnapshot,
)
from blade_mind.core.weapons import WEAPON_CATALOG, get_weapon_spec
from blade_mind.core.world_map import FLOOR_LAYOUTS
from blade_mind.engine import CombatEngine, ShowdownCampaign
from blade_mind.engine.showdown import SHOWDOWN_STAGES, xp_needed_for_level
from main import GameApp


def test_all_chinese_weapons_preserve_200ms_fairness_theorem() -> None:
    """横刀 / 长枪 / 拳刃 must ALL satisfy blue startup < FAIR_DELAY (12) + PARRY_STARTUP (4)."""
    names = {w.name for w in WEAPON_CATALOG}
    assert names == {"横刀", "长枪", "拳刃"}
    limit = FAIR_DELAY_TICKS + PARRY_STARTUP_TICKS  # 16 ticks = 267ms
    for ws in WEAPON_CATALOG:
        assert ws.white_3.startup < limit, f"{ws.name} white_3 violates fairness theorem"
        assert ws.blue_1.startup < limit, f"{ws.name} blue_1 violates fairness theorem"
        assert ws.blue_2.startup < limit, f"{ws.name} blue_2 violates fairness theorem"
    # Verify authentic distinct reach & traits
    assert get_weapon_spec("spear").blue_1.range_px > get_weapon_spec("hengdao").blue_1.range_px
    assert get_weapon_spec("fist_blade").has_chuangbu is True
    assert get_weapon_spec("hengdao").trait_name == "曲步"
    assert "哪吒闹海" in get_weapon_spec("spear").trait_name


def test_fist_blade_chuangbu_preserves_charge_and_dashes() -> None:
    """拳刃「闯步」 during charging dashes directionally while keeping charge_ticks & blue_armor."""
    eng = CombatEngine(seed=301)
    eng.reset(seed=301, single_round=True, multi_floor=False, p1_weapon="fist_blade")
    eng.fighters[0].x, eng.fighters[0].y, eng.fighters[0].facing = 400.0, 360.0, 0.0
    eng.fighters[1].x, eng.fighters[1].y, eng.fighters[1].facing = 680.0, 360.0, math.pi

    for _ in range(16):
        eng.step(ActionCommand(MoveDir.IDLE, CombatAction.HOLD_CHARGE), ActionCommand())
    x_before = eng.fighters[0].x
    c_before = eng.fighters[0].charge_ticks
    assert eng.fighters[0].state == FighterState.CHARGING
    assert eng.fighters[0].blue_armor is True

    snap, evs = eng.step(
        ActionCommand(MoveDir.FORWARD, CombatAction.DODGE, world_move=(1.0, 0.0)),
        ActionCommand(),
    )
    assert any(e.event_type == EventType.CHUANG_BU and e.actor_id == 0 for e in evs)
    assert snap.fighters[0].x > x_before + 40.0
    assert snap.fighters[0].state == FighterState.CHARGING
    assert snap.fighters[0].charge_ticks > c_before
    assert snap.fighters[0].blue_armor is True


def test_all_three_heroes_unique_f_and_v_skills() -> None:
    """宁红夜 (silence), 季沧海 (burn), 顾清寒 (heal + stamina + chill) apply authentic status effects."""
    assert {h.name for h in HERO_CATALOG} == {"宁红夜", "季沧海", "顾清寒"}

    # 1. 宁红夜 F 昆仑诀 -> silence_ticks
    eng = CombatEngine(seed=302)
    eng.reset(seed=302, single_round=True, multi_floor=False, p1_hero="ning_hongye")
    eng.fighters[0].x, eng.fighters[1].x = 460.0, 520.0
    for t in range(16):
        eng.step(ActionCommand(MoveDir.IDLE, CombatAction.BREAK_F if t == 0 else CombatAction.NONE), ActionCommand())
    assert eng.fighters[1].silence_ticks > 0

    # 2. 季沧海 F 燎原劲 -> burn_ticks
    eng.reset(seed=303, single_round=True, multi_floor=False, p1_hero="ji_canghai")
    eng.fighters[0].x, eng.fighters[1].x = 460.0, 520.0
    for t in range(16):
        eng.step(ActionCommand(MoveDir.IDLE, CombatAction.BREAK_F if t == 0 else CombatAction.NONE), ActionCommand())
    assert eng.fighters[1].burn_ticks > 0

    # 3. 顾清寒 F 冰心诀 -> heal HP + restore stamina + chill_ticks
    eng.reset(seed=304, single_round=True, multi_floor=False, p1_hero="gu_qinghan")
    eng.fighters[0].x, eng.fighters[1].x = 460.0, 520.0
    eng.fighters[0].hp = 600.0
    eng.fighters[0].stamina = 40.0
    for t in range(16):
        eng.step(ActionCommand(MoveDir.IDLE, CombatAction.BREAK_F if t == 0 else CombatAction.NONE), ActionCommand())
    assert eng.fighters[0].hp > 680.0
    assert eng.fighters[0].stamina > 60.0
    assert eng.fighters[1].chill_ticks > 0
    assert eng.fighters[1].speed_mult < 0.80


def test_progressive_floor_lock_blocks_higher_floors() -> None:
    """In Showdown Stage 1 (max_unlocked_floor=0), walking onto 0F->1F portal MUST stay on 0F."""
    eng = CombatEngine(seed=305)
    eng.reset(seed=305, single_round=True, start_floor=0, multi_floor=True, max_unlocked_floor=0)
    gate_to_1f = FLOOR_LAYOUTS[0].portals[0]
    eng.fighters[0].x, eng.fighters[0].y = gate_to_1f.x, gate_to_1f.y
    snap, evs = eng.step(ActionCommand(), ActionCommand())
    assert snap.fighters[0].floor == 0
    assert snap.max_unlocked_floor == 0
    assert not any(e.event_type == EventType.FLOOR_CHANGE for e in evs)

    # Once Stage 2 is unlocked (max_unlocked_floor=1), the exact same portal works!
    eng.reset(seed=305, single_round=True, start_floor=0, multi_floor=True, max_unlocked_floor=1)
    eng.fighters[0].x, eng.fighters[0].y = gate_to_1f.x, gate_to_1f.y
    snap2, evs2 = eng.step(ActionCommand(), ActionCommand())
    assert snap2.fighters[0].floor == 1
    assert any(e.event_type == EventType.FLOOR_CHANGE for e in evs2)


def test_hybrid_level_gate_xp_award_and_save_load(tmp_path: Path) -> None:
    """Verify ok / suppressed (1..5 gap) / hard_locked (>5 gap), XP gain on win/loss, and JSON persistence."""
    save_file = tmp_path / "showdown_save.json"
    camp = ShowdownCampaign(seed=12, save_path=save_file)
    assert camp.player_level == 1
    assert SHOWDOWN_STAGES[0].req_level == 1

    # Stage 1 unlocked, Stage 2 floor_locked initially
    assert camp.check_stage_access(0)[0] == "ok"
    assert camp.check_stage_access(1)[0] == "floor_locked"

    # Unlock up to Stage 4 (req_level=10) at Lv.1 -> gap=9 > 5 -> hard_locked!
    camp.max_unlocked_stage_idx = 3
    assert camp.check_stage_access(3)[0] == "hard_locked"
    assert camp.can_enter_stage(3) is False

    # Level up to Lv.6 -> gap=4 <= 5 -> soft suppressed!
    camp.player_level = 6
    st, gap, p1_m, boss_m = camp.check_stage_access(3)
    assert st == "suppressed" and gap == 4
    assert p1_m < 0.80 and boss_m > 1.30
    assert camp.can_enter_stage(3) is True

    # XP award works on loss too and persists across reload
    camp.player_level = 1
    camp.player_xp = xp_needed_for_level(1) - 10
    gained, lvl_up = camp.award_battle_xp(RoundStats(damage_dealt=[200.0, 400.0]), won=False, stage_idx=0)
    assert gained >= 35 and lvl_up >= 1
    camp.selected_hero_id = "gu_qinghan"
    camp.selected_weapon_id = "spear"
    camp.save_progress()

    reloaded = ShowdownCampaign(seed=12, save_path=save_file)
    assert reloaded.player_level == camp.player_level
    assert reloaded.selected_hero_id == "gu_qinghan"
    assert reloaded.selected_weapon_id == "spear"


def test_showdown_hub_ui_portraits_and_anti_misclick_lock() -> None:
    """Verify SHOWDOWN_HUB opens from menu, portraits load/fallback cleanly, and Souljade lock blocks clicks."""
    for hid in ("ning_hongye", "ji_canghai", "gu_qinghan"):
        img = get_hero_portrait_raw(hid)
        assert img.get_width() >= 128

    app = GameApp(headless=True, start_screen=ScreenState.MAIN_MENU, seed=99)
    # Press '1' on MAIN_MENU opens SHOWDOWN_HUB (Hero + Weapon + Level/Stage screen)
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_1)])
    assert app.screen_state == ScreenState.SHOWDOWN_HUB
    app.step_frame(events=[])

    # Render all 3 heroes & weapons in combat cleanly without errors
    rend = InkRenderer()
    eng = CombatEngine(seed=1)
    for hid, wid in (("ning_hongye", "hengdao"), ("ji_canghai", "spear"), ("gu_qinghan", "fist_blade")):
        snap = eng.reset(seed=1, single_round=True, p1_hero=hid, p1_weapon=wid, max_unlocked_floor=0)
        tel = TelemetrySnapshot(
            game_mode=GameMode.SHOWDOWN_PVE,
            hero_name=get_hero_spec(hid).name,
            weapon_name=get_weapon_spec(wid).name,
            player_level=2,
            player_xp=55,
            next_level_xp=165,
            level_suppression_gap=2,
        )
        surf = rend.render(snap, [], tel)
        assert surf.get_size() == (1280, 720)

    # Anti-misclick lock blocks Souljade card mouse clicks during grace ticks
    app.start_showdown_mode()
    app.showdown.unlock_next_stage()
    app.showdown.roll_souljade_choices(3)
    app.screens.begin_souljade_pick(lock_ticks=20)
    app.screen_state = ScreenState.SOULJADE_PICK
    app.step_frame(events=[])
    assert app.screens.souljade_locked is True
    app.step_frame(events=[pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(300, 360))])
    assert app.screen_state == ScreenState.SOULJADE_PICK
    for _ in range(21):
        app.step_frame(events=[])
    assert app.screens.souljade_locked is False
    app.step_frame(events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_1)])
    assert app.screen_state == ScreenState.IN_GAME
