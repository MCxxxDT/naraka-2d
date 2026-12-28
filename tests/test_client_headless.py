"""Headless verification of the BLADE-MIND client layer (audio, input, ink renderer)."""

from __future__ import annotations

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

import dataclasses
import math
import time
from pathlib import Path

import numpy as np
import pygame
import pytest

from blade_mind.client import InkRenderer, InputHandler, SoundManager
from blade_mind.client.input_handler import UIFlags
from blade_mind.core.config import PILLAR_POSITIONS, PILLAR_RADIUS, SPAWN_POSITIONS
from blade_mind.core.types import (
    ActionCommand,
    AIMode,
    ArenaSnapshot,
    CoachReview,
    CombatAction,
    CombatEvent,
    EventType,
    FighterSnapshot,
    FighterState,
    GrappleSnapshot,
    TelemetrySnapshot,
)

SHOT_DIR = Path(os.environ.get(
    "BLADE_SHOT_DIR",
    str(Path(__file__).resolve().parents[1] / "results" / "verify_screenshots"),
))


@pytest.fixture(scope="module", autouse=True)
def _pygame_session():
    pygame.init()
    pygame.display.set_mode((1280, 720))
    yield
    pygame.quit()


def make_fighter(fid, x, y, facing, **kw) -> FighterSnapshot:
    base = dict(
        fighter_id=fid, x=x, y=y, vx=0.0, vy=0.0, facing=facing, hp=1000.0, max_hp=1000.0,
        stamina=100.0, max_stamina=100.0, rage=30.0, max_rage=100.0, state=FighterState.IDLE,
        state_tick=0, state_duration=0, charge_ticks=0, charge_tier=0, combo_step=0, grapple_cd=0,
        break_cd=0, awakened_ticks=0, hitstun_ticks=0, disarm_ticks=0, can_execute_ticks=0,
        iframe_ticks=0, parry_active=False, parry_recovery=False, blue_armor=False,
        has_hit_current_swing=False,
    )
    base.update(kw)
    return FighterSnapshot(**base)


def make_arena(f0=None, f1=None, **kw) -> ArenaSnapshot:
    f0 = f0 or make_fighter(0, *SPAWN_POSITIONS[0], 0.0)
    f1 = f1 or make_fighter(1, *SPAWN_POSITIONS[1], math.pi)
    base = dict(
        tick=100, round_index=0, scores=(1, 0), time_left_ticks=37 * 60, hitstop_ticks=0,
        fighters=(f0, f1), pillars=tuple((px, py, PILLAR_RADIUS) for px, py in PILLAR_POSITIONS),
    )
    base.update(kw)
    return ArenaSnapshot(**base)


def make_telemetry(**kw) -> TelemetrySnapshot:
    base = dict(
        style_probs=(0.12, 0.18, 0.2, 0.5), detected_style_idx=3,
        action_probs=(("格挡/振刀", 0.46), ("白刀连击", 0.31), ("蓄力", 0.14), ("闪避", 0.05)),
        dda_level=0.62, dda_label="流派反制·偏强",
    )
    base.update(kw)
    return TelemetrySnapshot(**base)


def key(down, k):
    return pygame.event.Event(pygame.KEYDOWN if down else pygame.KEYUP, key=k, mod=0, unicode="")


def mouse(down, button, pos=(500, 300)):
    return pygame.event.Event(pygame.MOUSEBUTTONDOWN if down else pygame.MOUSEBUTTONUP, button=button, pos=pos)


# ---------------------------------------------------------------------------
# 1. Audio
# ---------------------------------------------------------------------------
def test_sound_manager_synthesizes_everything():
    sm = SoundManager()
    assert len(sm.waveforms) >= 20
    for name, arr in sm.waveforms.items():
        assert arr.dtype == np.int16 and arr.ndim == 2 and arr.shape[1] == 2, name
        assert arr.shape[0] > 2000, name
        assert np.isfinite(arr).all()
        peak = int(np.abs(arr).max())
        assert 3000 < peak <= 32767, f"{name} peak {peak}"
    # every EventType has a sound
    from blade_mind.client.audio import EVENT_TO_SOUND
    for et in EventType:
        assert et in EVENT_TO_SOUND and EVENT_TO_SOUND[et] in sm.waveforms, et
    # distinct waveforms for the headline events
    assert not np.array_equal(sm.waveforms["clash"], sm.waveforms["parry_success"])
    # play is safe whether or not the dummy audio device initialised
    evs = [CombatEvent(0, et, 0, 1) for et in EventType]
    sm.play_events(evs)
    sm.stop_all()


def test_sound_manager_never_raises_without_mixer(monkeypatch):
    pygame.mixer.quit()

    def boom(*a, **k):
        raise pygame.error("no audio device")

    monkeypatch.setattr(pygame.mixer, "init", boom)
    monkeypatch.setattr(pygame.mixer, "pre_init", boom)
    sm = SoundManager()
    assert sm.enabled is False
    assert sm.play("clash") is False
    assert sm.play_events([CombatEvent(0, EventType.CLASH, 0)]) == 0
    monkeypatch.undo()


# ---------------------------------------------------------------------------
# 2. Input
# ---------------------------------------------------------------------------
def _ticks(h, n, arena=None, first_events=(), **kw):
    out = []
    for i in range(n):
        out.append(h.process(list(first_events) if i == 0 else [], arena, **kw))
    return out


def test_input_white_tap_vs_blue_charge_release():
    arena = make_arena()
    h = InputHandler()
    # tap: press, hold 4 ticks, release -> single WHITE_ATTACK on release
    res = _ticks(h, 1, arena, [key(True, pygame.K_j)])
    assert res[0][0].combat == CombatAction.NONE
    res = _ticks(h, 3, arena)
    assert all(c.combat == CombatAction.NONE for c, _ in res)
    cmd, _ = h.process([key(False, pygame.K_j)], arena)
    assert cmd.combat == CombatAction.WHITE_ATTACK
    # LMB tap also works
    h2 = InputHandler()
    h2.process([mouse(True, 1)], arena)
    cmd, _ = h2.process([mouse(False, 1)], arena)
    assert cmd.combat == CombatAction.WHITE_ATTACK

    # hold -> HOLD_CHARGE after >= 10 ticks, release while charging -> RELEASE_BLUE
    h3 = InputHandler()
    seq = [h3.process([key(True, pygame.K_j)], arena)[0].combat]
    seq += [h3.process([], arena)[0].combat for _ in range(14)]
    assert seq[0] == CombatAction.NONE and seq[5] == CombatAction.NONE
    assert seq[-1] == CombatAction.HOLD_CHARGE
    assert seq.index(CombatAction.HOLD_CHARGE) == 9
    charging = make_fighter(0, 300, 360, 0.0, state=FighterState.CHARGING, charge_ticks=20, charge_tier=0)
    arena_c = make_arena(f0=charging)
    cmd, _ = h3.process([key(False, pygame.K_j)], arena_c)
    assert cmd.combat == CombatAction.RELEASE_BLUE
    # afterwards idle
    assert h3.process([], arena_c)[0].combat == CombatAction.NONE


def test_input_charge_dodge_cancel_and_instant_actions():
    arena = make_arena()
    h = InputHandler()
    h.process([key(True, pygame.K_j)], arena)
    for _ in range(14):
        h.process([], arena)
    cmd, _ = h.process([key(True, pygame.K_SPACE)], arena)
    assert cmd.combat == CombatAction.DODGE  # engine turns this into 蓄转闪 while CHARGING
    # releasing J after the dodge-cancel must NOT release a blue slash
    cmd, _ = h.process([key(False, pygame.K_j), key(False, pygame.K_SPACE)], arena)
    assert cmd.combat == CombatAction.NONE

    # instant WHITE_ATTACK in combo-cancel window
    w1 = make_fighter(0, 300, 360, 0.0, state=FighterState.WHITE_1, state_tick=14, combo_step=1)
    h = InputHandler()
    cmd, _ = h.process([key(True, pygame.K_j)], make_arena(f0=w1))
    assert cmd.combat == CombatAction.WHITE_ATTACK
    cmd, _ = h.process([key(False, pygame.K_j)], make_arena(f0=w1))
    assert cmd.combat == CombatAction.NONE  # not double-fired

    # instant execution vs disarmed opponent
    dis = make_fighter(1, 400, 360, math.pi, state=FighterState.DISARMED)
    h = InputHandler()
    cmd, _ = h.process([key(True, pygame.K_j)], make_arena(f1=dis))
    assert cmd.combat == CombatAction.WHITE_ATTACK

    # outside cancel window: no instant
    w1_early = make_fighter(0, 300, 360, 0.0, state=FighterState.WHITE_1, state_tick=3)
    h = InputHandler()
    cmd, _ = h.process([key(True, pygame.K_j)], make_arena(f0=w1_early))
    assert cmd.combat == CombatAction.NONE


@pytest.mark.parametrize(
    "ev,expected",
    [
        (lambda: key(True, pygame.K_k), CombatAction.PARRY),
        (lambda: key(True, pygame.K_x), CombatAction.PARRY),
        (lambda: mouse(True, 2), CombatAction.PARRY),
        (lambda: key(True, pygame.K_LSHIFT), CombatAction.DODGE),
        (lambda: key(True, pygame.K_SPACE), CombatAction.DODGE),
        (lambda: key(True, pygame.K_f), CombatAction.BREAK_F),
        (lambda: key(True, pygame.K_v), CombatAction.ULTIMATE_V),
        (lambda: key(True, pygame.K_c), CombatAction.HEAL_C),
    ],
)
def test_input_one_shot_combat_keys(ev, expected):
    h = InputHandler()
    cmd, _ = h.process([ev()], make_arena())
    assert cmd.combat == expected
    cmd, _ = h.process([], make_arena())
    assert cmd.combat == CombatAction.NONE


def test_input_hotkeys_movement_and_aim():
    arena = make_arena()
    h = InputHandler(auto_aim=False)
    _, fl = h.process([key(True, pygame.K_2)], arena)
    assert fl.switch_ai == AIMode.CHEAT_0MS
    assert h.process([key(True, pygame.K_3)], arena)[1].switch_ai == AIMode.FAIR_200MS_PPO
    assert h.process([key(True, pygame.K_1)], arena)[1].switch_ai == AIMode.RULE_FSM
    for k, attr in [(pygame.K_F1, "toggle_spectator"), (pygame.K_F2, "toggle_debug"),
                    (pygame.K_F3, "toggle_slowmo"), (pygame.K_F4, "toggle_dda"),
                    (pygame.K_h, "open_report"), (pygame.K_ESCAPE, "toggle_pause")]:
        _, fl = h.process([key(True, k)], arena)
        assert getattr(fl, attr) is True, attr
    # v4.1: [R] is guarded mid-combat to prevent accidental restarts; allowed on round/match end
    assert h.process([key(True, pygame.K_r)], arena)[1].restart is False
    assert h.process([key(True, pygame.K_r)], make_arena(round_over=True))[1].restart is True
    assert h.process([key(True, pygame.K_r)], make_arena(match_over=True))[1].restart is True
    assert h.process([], arena)[1] == UIFlags()
    assert h.process([pygame.event.Event(pygame.QUIT)], arena)[1].quit is True

    # movement: W + D -> normalized up-right; arrows too
    h = InputHandler(auto_aim=False)
    cmd, _ = h.process([key(True, pygame.K_w), key(True, pygame.K_d)], arena)
    assert cmd.world_move == pytest.approx((math.sqrt(0.5), -math.sqrt(0.5)))
    cmd, _ = h.process([key(False, pygame.K_w), key(False, pygame.K_d), key(True, pygame.K_LEFT)], arena)
    assert cmd.world_move == pytest.approx((-1.0, 0.0))
    cmd, _ = h.process([key(False, pygame.K_LEFT)], arena)
    assert cmd.world_move == (0.0, 0.0)

    # keyboard-only -> auto-aim at opponent (opponent on +x axis => angle 0)
    h = InputHandler(auto_aim=False)
    cmd, _ = h.process([], arena)
    assert cmd.aim_angle == pytest.approx(0.0)
    # mouse moved inside arena -> aim at mouse (straight down from P1)
    p1x = int(arena.fighters[0].x)
    cmd, _ = h.process([pygame.event.Event(pygame.MOUSEMOTION, pos=(p1x, 560), rel=(1, 1), buttons=(0, 0, 0))], arena)
    assert cmd.aim_angle == pytest.approx(math.pi / 2)
    # mouse over the right panel -> falls back to opponent aim
    for _ in range(100):  # mouse idle -> auto aim again
        cmd, _ = h.process([], arena)
    assert cmd.aim_angle == pytest.approx(0.0)
    cmd, _ = h.process(
        [pygame.event.Event(pygame.MOUSEMOTION, pos=(1100, 300), rel=(1, 1), buttons=(0, 0, 0))],
        arena,
        panel_open=True,
    )
    assert cmd.aim_angle == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# 3. Renderer
# ---------------------------------------------------------------------------
def _frame_has_content(surf: pygame.Surface) -> bool:
    arr = pygame.surfarray.array3d(surf)
    return arr.std() > 10 and surf.get_size() == (1280, 720)


def _combat_scene():
    f0 = make_fighter(0, 380, 330, 0.25, state=FighterState.BLUE_RELEASE_2, state_tick=14, charge_tier=2,
                      awakened_ticks=200, rage=100.0, grapple_cd=90)
    f1 = make_fighter(1, 560, 380, math.pi + 0.2, state=FighterState.PARRY, state_tick=6, parry_active=True,
                      hp=640.0, stamina=58.0, rage=64.0, break_cd=200,
                      grapple=GrappleSnapshot(True, "pillar", 560, 380, 604, 484, 3))
    return make_arena(f0, f1, hitstop_ticks=0)


def test_renderer_frames_and_screenshots():
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    r = InkRenderer()
    assert r.screen.get_size() == (1280, 720)
    tel = make_telemetry()

    # warm-up neutral frame
    surf = r.render(make_arena(), [], tel)
    assert _frame_has_content(surf)

    # normal combat frame with VFX events
    events = [
        CombatEvent(100, EventType.CLASH, 0, 1, x=470, y=355),
        CombatEvent(100, EventType.BLUE_HIT, 0, 1, x=560, y=380),
        CombatEvent(100, EventType.CHARGE_DODGE_CANCEL, 0, 1),
        CombatEvent(100, EventType.ULTIMATE_V_TRIGGER, 0, 1),
        CombatEvent(100, EventType.GRAPPLE_HIT_PILLAR, 1, 0, x=604, y=484),
    ]
    arena = _combat_scene()
    r_norm = InkRenderer()
    r_norm.render(arena, events[:2] + events[4:], tel)
    for _ in range(5):
        surf = r_norm.render(arena, [], tel)
    r.render(arena, events, tel)
    assert _frame_has_content(surf)
    normal_path = SHOT_DIR / "normal_frame.png"
    pygame.image.save(surf, str(normal_path))

    # parry hitstop frame
    parry_ev = [CombatEvent(120, EventType.PARRY_SUCCESS, 1, 0, x=470, y=360)]
    stop_arena = make_arena(
        make_fighter(0, 400, 360, 0.0, state=FighterState.DISARMED, hp=820.0, state_tick=2),
        make_fighter(1, 500, 360, math.pi, state=FighterState.PARRY, parry_active=True, state_tick=5),
        hitstop_ticks=16, tick=120,
    )
    s = r.render(stop_arena, parry_ev, tel)
    assert _frame_has_content(s)
    for _ in range(4):
        s = r.render(stop_arena, [], tel)
    pygame.image.save(s, str(SHOT_DIR / "parry_hitstop_frame.png"))
    assert r.shake >= 0
    r.render(make_arena(make_fighter(0, 400, 360, 0.0, state=FighterState.EXECUTION, state_tick=12,
                                     can_execute_ticks=30),
                        make_fighter(1, 470, 360, math.pi, state=FighterState.DISARMED)),
             [CombatEvent(130, EventType.EXECUTION_HIT, 0, 1, x=470, y=360),
              CombatEvent(130, EventType.PARRY_WHIFF, 1, 0), CombatEvent(130, EventType.BREAK_F_TRIGGER, 1, 0),
              CombatEvent(130, EventType.FEINT_BAIT_SUCCESS, 0, 1)], tel)

    # F2 debug frame: delayed ghost of P1 as seen by 200 ms AI, LOS blocked by pillar
    ghost = make_fighter(0, 262, 205, 0.6, state=FighterState.CHARGING, charge_ticks=30, charge_tier=1)
    p1 = make_fighter(0, 300, 262, 0.4, state=FighterState.CHARGING, charge_ticks=42, charge_tier=1,
                      vx=-10.0, vy=60.0)
    p2 = make_fighter(1, 660, 480, 2.5, state=FighterState.WHITE_1, state_tick=9, combo_step=1, vx=-80, vy=0)
    dbg_arena = make_arena(p1, p2)
    dbg_tel = make_telemetry(debug_overlay=True, ghost_fighter=ghost, effective_delay_ms=200)
    r_dbg = InkRenderer()  # clean renderer: no leftover VFX in the showcase shot
    for _ in range(3):
        s = r_dbg.render(dbg_arena, [], dbg_tel)
    assert _frame_has_content(s)
    debug_path = SHOT_DIR / "debug_f2_frame.png"
    pygame.image.save(s, str(debug_path))
    # 0ms cheat label variant
    r.render(dbg_arena, [], make_telemetry(debug_overlay=True, ghost_fighter=p1, effective_delay_ms=0,
                                           ai_mode=AIMode.CHEAT_0MS, ai_label="0ms 作弊 AI"))

    # match-over review card: pending then ready
    over = make_arena(
        make_fighter(0, 400, 360, 0.0, hp=300.0), make_fighter(1, 560, 360, math.pi, state=FighterState.KO, hp=0.0),
        scores=(2, 1), match_over=True, match_winner=0, round_over=True, round_winner=0,
    )
    pend = r.render(over, [CombatEvent(200, EventType.MATCH_END, 0)], make_telemetry(coach_status="pending"))
    assert _frame_has_content(pend)
    review = CoachReview(
        source="local_template", title="见招拆招", highlight_tag="蓄转闪",
        wuxia_comment="少侠以一招蓄转闪骗得敌手振刀落空，随后白刀连环，刀锋过处尽是宣纸般的寂静。",
        tactical_tips=["蓄力到第一段铃响后再转闪，成功率更高", "对手振刀偏多时，多用白刀连段压制", "拆火留给被连招压制的瞬间"],
    )
    ready = r.render(over, [], make_telemetry(coach_status="ready", latest_review=review))
    pygame.image.save(ready, str(SHOT_DIR / "match_over_card_frame.png"))
    # round-over banner (non-final)
    rb = make_arena(scores=(1, 0), round_over=True, round_winner=0)
    r.render(rb, [], tel)
    assert normal_path.exists() and debug_path.exists()
    print(f"Screenshot: {normal_path} | normal combat frame (blue-2 slash vs parry, awakened aura, VFX)")
    print(f"Screenshot: {debug_path} | F2 AI-perspective 200ms ghost overlay, LOS ray, fan sectors")


def test_renderer_fps_budget_and_cjk_font():
    r = InkRenderer()
    arena, tel = _combat_scene(), make_telemetry(debug_overlay=True, ghost_fighter=make_fighter(0, 330, 300, 0.0))
    for _ in range(10):
        r.render(arena, [], tel)
    t0 = time.perf_counter()
    n = 60
    for _ in range(n):
        r.render(arena, [], tel)
    per = (time.perf_counter() - t0) / n
    print(f"avg frame time: {per * 1000:.1f} ms")
    assert per < 0.050  # generous CI bound; target is < 16 ms
    from blade_mind.client.renderer import get_font
    f = get_font(20)
    assert f.size("太刀论剑")[0] > 40
    # glyphs for CJK must be distinct from the missing-glyph tofu box
    a = pygame.image.tobytes(f.render("剑", True, (0, 0, 0)), "RGBA")
    b = pygame.image.tobytes(f.render("\uffff", True, (0, 0, 0)), "RGBA")
    assert a != b
