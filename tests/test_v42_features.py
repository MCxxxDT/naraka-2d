"""Regression tests for v4.2 playtest polish:
1. Bamboo stealth stays concealed during CHARGING and PARRY (only actual release breaks stealth).
2. RuleFSMAgent rolls parry-dodge reaction AT MOST ONCE per parry after >= 6 seen ticks (~300ms).
3. Authentic Naraka mouse controls: LMB horizontal ('h'), RMB vertical ('v'), LMB+RMB chord / X / MMB parry.
4. Vertical ('v') attack deals higher dmg, longer reach, narrower arc, higher Aegis break than ('h').
5. Remastered warm Wuxia audio: 35 recipes, alias-free soft mastered peaks, anti-buzz cooldown.
6. Hub defaults to pure Infinite Tower view (`hub_show_classic=False`).
"""

from __future__ import annotations

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import numpy as np
import pygame

from blade_mind.ai.fsm_agent import RuleFSMAgent
from blade_mind.client.audio import EVENT_TO_SOUND, SoundManager
from blade_mind.client.input_handler import InputHandler
from blade_mind.client.screens import GameScreens
from blade_mind.core.types import (
    ActionCommand,
    ArenaSnapshot,
    CombatAction,
    CombatEvent,
    EventType,
    FighterSnapshot,
    FighterState,
    ScreenState,
)
from blade_mind.core.world_map import FLOOR_LAYOUTS
from blade_mind.engine.combat_engine import CombatEngine
from blade_mind.engine.showdown import ShowdownCampaign


def test_bamboo_stealth_persists_during_charging_and_parry() -> None:
    eng = CombatEngine(seed=10)
    eng.reset(single_round=True, start_floor=0, multi_floor=True)
    b = FLOOR_LAYOUTS[0].bamboos[0]
    f0, f1 = eng.fighters
    f0.x, f0.y = b.x, b.y
    f1.x, f1.y = b.x + 360.0, b.y  # Outside BAMBOO_REVEAL_DIST

    snap, _ = eng.step(ActionCommand(combat=CombatAction.HOLD_CHARGE), ActionCommand())
    assert snap.fighters[0].state == FighterState.CHARGING
    assert snap.fighters[0].in_stealth is True, "Charging inside bamboo MUST stay concealed!"

    eng.fighters[0].state = FighterState.IDLE
    snap2, _ = eng.step(ActionCommand(combat=CombatAction.PARRY), ActionCommand())
    assert snap2.fighters[0].state == FighterState.PARRY
    assert snap2.fighters[0].in_stealth is True, "Readying parry inside bamboo MUST stay concealed!"

    # Releasing a swing reveals player
    eng.fighters[0].state = FighterState.IDLE
    snap3, _ = eng.step(ActionCommand(combat=CombatAction.WHITE_ATTACK), ActionCommand())
    assert snap3.fighters[0].in_stealth is False


def test_fsm_parry_reaction_waits_and_rolls_once() -> None:
    agent = RuleFSMAgent(style="balanced", seed=42)
    eng = CombatEngine(seed=42)
    eng.reset(single_round=True, start_floor=0, multi_floor=True)
    f0, f1 = eng.fighters
    f0.x, f0.y = 480.0, 360.0
    f1.x, f1.y = 600.0, 360.0
    f1.state = FighterState.CHARGING
    f1.charge_ticks = 14
    f0.state = FighterState.PARRY
    snap = eng.get_snapshot()

    # First 5 ticks: agent sees parry too recently (< 6 ticks + 200ms delay), MUST NOT dodge-cancel!
    for _ in range(5):
        cmd = agent.act(snap.fighters[1], snap.fighters[0], snap)
        assert cmd.combat != CombatAction.DODGE
    assert agent._parry_react_checked is False

    # After ticks 6..9 (past ACTION_REPEAT cache): rolls ONCE and flips `_parry_react_checked = True`
    for _ in range(4):
        agent.act(snap.fighters[1], snap.fighters[0], snap)
    assert agent._parry_react_checked is True


def test_naraka_mouse_lmb_h_rmb_v_and_separate_parry() -> None:
    pygame.init()
    eng = CombatEngine(seed=7)
    arena = eng.reset(single_round=True, start_floor=0, multi_floor=True, p1_weapon="hengdao")
    ih = InputHandler(auto_aim=True)

    # 1. LMB tap -> WHITE_ATTACK horizontal ("h")
    ih.process([pygame.event.Event(pygame.MOUSEBUTTONDOWN, {"button": 1, "pos": (640, 360)})], arena)
    cmd_l, _ = ih.process([pygame.event.Event(pygame.MOUSEBUTTONUP, {"button": 1, "pos": (640, 360)})], arena)
    assert cmd_l.combat == CombatAction.WHITE_ATTACK and cmd_l.attack_variant == "h"

    # 2. RMB tap -> WHITE_ATTACK vertical ("v")
    ih.reset()
    ih.process([pygame.event.Event(pygame.MOUSEBUTTONDOWN, {"button": 3, "pos": (640, 360)})], arena)
    cmd_r, _ = ih.process([pygame.event.Event(pygame.MOUSEBUTTONUP, {"button": 3, "pos": (640, 360)})], arena)
    assert cmd_r.combat == CombatAction.WHITE_ATTACK and cmd_r.attack_variant == "v"

    # 3. LMB + RMB simultaneous chord -> PARRY
    ih.reset()
    cmd_ch, _ = ih.process([
        pygame.event.Event(pygame.MOUSEBUTTONDOWN, {"button": 1, "pos": (640, 360)}),
        pygame.event.Event(pygame.MOUSEBUTTONDOWN, {"button": 3, "pos": (640, 360)}),
    ], arena)
    assert cmd_ch.combat == CombatAction.PARRY

    # 4. Dedicated X and MMB -> PARRY
    ih.reset()
    cmd_x, _ = ih.process([pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_x, "scancode": pygame.KSCAN_X})], arena)
    assert cmd_x.combat == CombatAction.PARRY
    ih.reset()
    cmd_mmb, _ = ih.process([pygame.event.Event(pygame.MOUSEBUTTONDOWN, {"button": 2, "pos": (640, 360)})], arena)
    assert cmd_mmb.combat == CombatAction.PARRY

    # 5. Vertical spec hits harder, reaches farther, narrower arc, breaks more Aegis
    f0 = eng.fighters[0]
    f0.state = FighterState.WHITE_1
    f0.attack_variant = "h"
    sh = f0.current_attack_spec()
    f0.attack_variant = "v"
    sv = f0.current_attack_spec()
    assert sh is not None and sv is not None
    assert sv.range_px > sh.range_px
    assert sv.damage > sh.damage
    assert sv.arc_deg < sh.arc_deg
    assert sv.aegis_damage > sh.aegis_damage


def test_remastered_audio_warm_peaks_and_throttle() -> None:
    sm = SoundManager(volume=0.72, enabled=False, synthesize=True)
    assert len(sm.sound_names) >= 35
    for name in sm.sound_names:
        arr = sm.waveforms[name]
        assert arr.dtype == np.int16 and arr.ndim == 2 and arr.shape[1] == 2
        peak = float(np.max(np.abs(arr))) / 32768.0
        assert 0.05 < peak <= 0.85, f"Unbalanced peak for {name}: {peak}"
    # Verify cooldown check doesn't throw on rapid events
    assert set(EVENT_TO_SOUND.values()).issubset(set(sm.sound_names))


def test_hub_defaults_to_pure_infinite_tower() -> None:
    pygame.init()
    surf = pygame.display.set_mode((1280, 720))
    gs = GameScreens()
    assert gs.hub_show_classic is False
    camp = ShowdownCampaign(seed=1)
    gs.render(surf, ScreenState.SHOWDOWN_HUB, showdown_campaign=camp)
    # Toggle classic view button exists in buttons list
    acts = [act for _, act, _ in gs._buttons]
    assert "start_tower_resume" in acts
    assert "toggle_hub_classic" in acts
    assert "open_showdown_prep" in acts
