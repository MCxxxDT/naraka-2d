"""Mouse + keyboard -> (ActionCommand, UIFlags) mapper with IME-proof scancodes & input buffering (v2.0).

Pure input translation: no simulation logic. Supports:
  - Physical SDL scancode fallback so Windows Chinese IME NEVER swallows WASD / F / Q / V / R / H / J / K / C.
  - 8-tick fighting-game input buffer so one-shot presses (F break, Dodge, Parry, White tap, V, C ...)
    are NEVER dropped during hitstop frames or slow-motion cadence skips.
  - Live keyboard polling merge when ``use_live_state=True`` for crisp responsive movement.
  - Two-step Naraka grapple: ``Q`` enters aim mode, LMB fires at the clicked point, RMB / Q / Space / ESC cancel.
    ``E`` remains the keyboard-only instant pillar grapple.
  - ``C`` / ``4`` healing pill; auto-lock melee facing (``auto_aim``).
  - Clickable end-of-match scroll buttons: [H] HTML report, [R] restart, [M] main menu.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Iterable, Optional, Set, Tuple

import pygame

from blade_mind.core.config import (
    ARENA_HEIGHT,
    ARENA_WIDTH,
    GRAPPLE_MAX_RANGE,
    WHITE_1,
    WHITE_2,
    WINDOW_HEIGHT,
    WINDOW_WIDTH,
)
from blade_mind.core.features import relative_move_to_world, select_best_escape_pillar
from blade_mind.core.types import (
    ActionCommand,
    AIMode,
    ArenaSnapshot,
    CombatAction,
    FighterSnapshot,
    FighterState,
    MoveDir,
)
from blade_mind.core.weapons import get_weapon_spec
from blade_mind.core.world_map import get_floor_layout

CHARGE_HOLD_TICKS: int = 10      # >= 10 ticks (~167ms) held -> blue focus charge
CHORD_PARRY_WINDOW_TICKS: int = 5  # LMB+RMB simultaneous chord window (~83ms) for authentic Naraka Parry
MOUSE_IDLE_TICKS: int = 90       # mouse unmoved this long -> auto-aim at opponent
INPUT_BUFFER_TICKS: int = 8      # 133ms fighting-game input buffer
GRAPPLE_CLICK_SLACK: float = 25.0

_ATTACK_KEYS = {pygame.K_j}
_PARRY_KEYS = {pygame.K_k, pygame.K_x}
_DODGE_KEYS = {pygame.K_SPACE, pygame.K_LSHIFT, pygame.K_RSHIFT}
_HEAL_KEYS = {pygame.K_c, pygame.K_4, pygame.K_KP4}
_MOVE_KEYS = {
    pygame.K_w: (0.0, -1.0), pygame.K_UP: (0.0, -1.0),
    pygame.K_s: (0.0, 1.0), pygame.K_DOWN: (0.0, 1.0),
    pygame.K_a: (-1.0, 0.0), pygame.K_LEFT: (-1.0, 0.0),
    pygame.K_d: (1.0, 0.0), pygame.K_RIGHT: (1.0, 0.0),
}
_AI_KEYS = {
    pygame.K_1: AIMode.RULE_FSM, pygame.K_2: AIMode.CHEAT_0MS, pygame.K_3: AIMode.FAIR_200MS_PPO,
    pygame.K_KP1: AIMode.RULE_FSM, pygame.K_KP2: AIMode.CHEAT_0MS, pygame.K_KP3: AIMode.FAIR_200MS_PPO,
}

# Physical SDL scancode -> canonical pygame key mapping (100% immune to Chinese IME / CapsLock!)
_SCANCODE_TO_KEY: Dict[int, int] = {
    getattr(pygame, "KSCAN_W", 26): pygame.K_w,
    getattr(pygame, "KSCAN_A", 4): pygame.K_a,
    getattr(pygame, "KSCAN_S", 22): pygame.K_s,
    getattr(pygame, "KSCAN_D", 7): pygame.K_d,
    getattr(pygame, "KSCAN_UP", 82): pygame.K_UP,
    getattr(pygame, "KSCAN_DOWN", 81): pygame.K_DOWN,
    getattr(pygame, "KSCAN_LEFT", 80): pygame.K_LEFT,
    getattr(pygame, "KSCAN_RIGHT", 79): pygame.K_RIGHT,
    getattr(pygame, "KSCAN_J", 13): pygame.K_j,
    getattr(pygame, "KSCAN_K", 14): pygame.K_k,
    getattr(pygame, "KSCAN_X", 27): pygame.K_x,
    getattr(pygame, "KSCAN_Q", 20): pygame.K_q,
    getattr(pygame, "KSCAN_E", 8): pygame.K_e,
    getattr(pygame, "KSCAN_F", 9): pygame.K_f,
    getattr(pygame, "KSCAN_G", 10): pygame.K_g,
    getattr(pygame, "KSCAN_T", 23): pygame.K_t,
    getattr(pygame, "KSCAN_V", 25): pygame.K_v,
    getattr(pygame, "KSCAN_C", 6): pygame.K_c,
    getattr(pygame, "KSCAN_M", 16): pygame.K_m,
    getattr(pygame, "KSCAN_R", 21): pygame.K_r,
    getattr(pygame, "KSCAN_H", 11): pygame.K_h,
    getattr(pygame, "KSCAN_SPACE", 44): pygame.K_SPACE,
    getattr(pygame, "KSCAN_LSHIFT", 225): pygame.K_LSHIFT,
    getattr(pygame, "KSCAN_RSHIFT", 229): pygame.K_RSHIFT,
    getattr(pygame, "KSCAN_0", 39): pygame.K_0,
    getattr(pygame, "KSCAN_1", 30): pygame.K_1,
    getattr(pygame, "KSCAN_2", 31): pygame.K_2,
    getattr(pygame, "KSCAN_3", 32): pygame.K_3,
    getattr(pygame, "KSCAN_4", 33): pygame.K_4,
    getattr(pygame, "KSCAN_5", 34): pygame.K_5,
    getattr(pygame, "KSCAN_I", 12): pygame.K_i,
    getattr(pygame, "KSCAN_GRAVE", 53): pygame.K_BACKQUOTE,
    getattr(pygame, "KSCAN_F1", 58): pygame.K_F1,
    getattr(pygame, "KSCAN_F2", 59): pygame.K_F2,
    getattr(pygame, "KSCAN_F3", 60): pygame.K_F3,
    getattr(pygame, "KSCAN_F4", 61): pygame.K_F4,
    getattr(pygame, "KSCAN_F8", 65): pygame.K_F8,
    getattr(pygame, "KSCAN_F11", 68): pygame.K_F11,
    getattr(pygame, "KSCAN_ESCAPE", 41): pygame.K_ESCAPE,
    getattr(pygame, "KSCAN_RETURN", 40): pygame.K_RETURN,
    getattr(pygame, "KSCAN_TAB", 43): pygame.K_TAB,
}

_KNOWN_KEYS = (
    pygame.K_ESCAPE, pygame.K_RETURN, pygame.K_TAB,
    pygame.K_F1, pygame.K_F2, pygame.K_F3, pygame.K_F4, pygame.K_F8, pygame.K_F11,
    pygame.K_0, pygame.K_5, pygame.K_KP5, pygame.K_i, pygame.K_BACKQUOTE,
    pygame.K_r, pygame.K_h, pygame.K_v, pygame.K_f, pygame.K_g, pygame.K_t, pygame.K_q, pygame.K_e, pygame.K_c, pygame.K_m,
)


def resolve_key_with_scancode(ev: pygame.event.Event) -> int:
    """Shared IME-proof key resolver: falls back to physical SDL scancode when IME returns key=0."""
    k = getattr(ev, "key", 0)
    sc = getattr(ev, "scancode", 0)
    mapped = _SCANCODE_TO_KEY.get(sc)
    if mapped is not None and (
        k not in _MOVE_KEYS
        and k not in _AI_KEYS
        and k not in _ATTACK_KEYS
        and k not in _PARRY_KEYS
        and k not in _DODGE_KEYS
        and k not in _HEAL_KEYS
        and k not in _KNOWN_KEYS
    ):
        return mapped
    return k

# Match-over clickable buttons aligned to docs/ui-mockups/12-result.png
RESULT_CARD_RESTART_BTN = pygame.Rect(108, 566, 236, 56)
RESULT_CARD_REPORT_BTN = pygame.Rect(374, 574, 96, 40)
RESULT_CARD_MENU_BTN = pygame.Rect(486, 574, 128, 40)

# Top-right compact clickable pill that toggles the F2/I AI-telemetry drawer + ghost/LOS overlay
AI_DRAWER_TOGGLE_BTN = pygame.Rect(WINDOW_WIDTH - 130, 12, 114, 26)


@dataclass
class UIFlags:
    """One-shot UI hotkey requests for this tick."""

    switch_ai: Optional[AIMode] = None
    toggle_spectator: bool = False
    toggle_debug: bool = False
    toggle_slowmo: bool = False
    toggle_dda: bool = False
    toggle_fullscreen: bool = False
    use_armor_powder: bool = False
    restart: bool = False
    open_report: bool = False
    quit: bool = False
    back_to_menu: bool = False
    toggle_pause: bool = False
    toggle_dojo_ai: bool = False
    dojo_refill: bool = False
    toggle_backpack: bool = False
    drop_weapon: bool = False
    slot_key: Optional[int] = None


class InputHandler:
    """Stateful per-tick input translator with IME-proof scancodes and action buffering."""

    def __init__(self, player_id: int = 0, use_live_state: bool = False, auto_aim: bool = True) -> None:
        self.player_id = player_id
        self.use_live_state = use_live_state
        self.auto_aim: bool = bool(auto_aim)
        self.grapple_aiming: bool = False
        self.reset()

    def reset(self) -> None:
        self._keys: Set[int] = set()
        self._buttons: Set[int] = set()
        self._mouse_pos: Tuple[int, int] = (WINDOW_WIDTH // 2, 360)
        self._camera_offset: Tuple[float, float] = (0.0, 0.0)
        self._panel_open: bool = False
        self._last_mouse_pos: Optional[Tuple[int, int]] = None
        self._mouse_active_tick: int = -10_000
        self._aim_angle: Optional[float] = None
        self._tick: int = 0
        self._atk_held: bool = False
        self._atk_variant: str = "h"     # "h" = LMB Horizontal (平击) | "v" = RMB Vertical (纵击)
        self._atk_ticks: int = 0
        self._charge_sent: bool = False
        self._atk_consumed: bool = False
        self._lmb_press_tick: int = -100
        self._rmb_press_tick: int = -100
        self.grapple_aiming = False
        # Fighting-game input buffer: (CombatAction, expires_at_tick)
        self._buffered_action: CombatAction = CombatAction.NONE
        self._buffer_expire_tick: int = -1
        self._buffered_target: Optional[Tuple[float, float]] = None
        self._buffered_variant: str = "h"

    def set_auto_aim(self, enabled: bool) -> None:
        self.auto_aim = bool(enabled)

    def get_mouse_pos(self) -> Tuple[int, int]:
        """Latest known mouse position in screen coordinates."""
        return (int(self._mouse_pos[0]), int(self._mouse_pos[1]))

    def get_world_mouse_pos(self) -> Tuple[float, float]:
        """Latest known mouse position mapped into world coordinates using camera offset."""
        return (
            float(self._mouse_pos[0]) + self._camera_offset[0],
            float(self._mouse_pos[1]) + self._camera_offset[1],
        )

    def cancel_grapple_aim(self) -> None:
        self.grapple_aiming = False

    def consume_buffered_action(self) -> None:
        """Clear buffered one-shot action once a real simulation tick has consumed it."""
        self._buffered_action = CombatAction.NONE
        self._buffer_expire_tick = -1
        self._buffered_target = None
        self._buffered_variant = "h"

    def get_active_key_labels(self) -> Tuple[str, ...]:
        """Return currently held key labels for optional HUD confirmation."""
        out = []
        if pygame.K_w in self._keys or pygame.K_UP in self._keys:
            out.append("W")
        if pygame.K_a in self._keys or pygame.K_LEFT in self._keys:
            out.append("A")
        if pygame.K_s in self._keys or pygame.K_DOWN in self._keys:
            out.append("S")
        if pygame.K_d in self._keys or pygame.K_RIGHT in self._keys:
            out.append("D")
        if self._atk_held:
            if self._charge_sent:
                out.append("纵蓄" if self._atk_variant == "v" else "平蓄")
            else:
                out.append("纵" if self._atk_variant == "v" else "平")
        if 2 in self._buttons or pygame.K_k in self._keys or pygame.K_x in self._keys:
            out.append("振")
        if pygame.K_SPACE in self._keys or pygame.K_LSHIFT in self._keys:
            out.append("闪")
        if self.grapple_aiming:
            out.append("瞄")
        return tuple(out)

    @staticmethod
    def _resolve_key(ev: pygame.event.Event) -> int:
        """Prefer known key, falling back to physical SDL scancode when IME hijacks key."""
        return resolve_key_with_scancode(ev)

    def _world_move(self) -> Tuple[float, float]:
        mx = my = 0.0
        active_keys = set(self._keys)
        if self.use_live_state:
            try:
                pressed = pygame.key.get_pressed()
                for k in _MOVE_KEYS:
                    if pressed[k]:
                        active_keys.add(k)
            except pygame.error:
                pass
        for k in active_keys:
            v = _MOVE_KEYS.get(k)
            if v:
                mx += v[0]
                my += v[1]
        n = math.hypot(mx, my)
        if n < 1e-6:
            return (0.0, 0.0)
        return (mx / n, my / n)

    def _buffer(
        self,
        action: CombatAction,
        ttl: int = INPUT_BUFFER_TICKS,
        target: Optional[Tuple[float, float]] = None,
        variant: str = "h",
    ) -> None:
        if action != CombatAction.NONE:
            self._buffered_action = action
            self._buffer_expire_tick = self._tick + ttl
            self._buffered_target = target
            self._buffered_variant = variant

    def _in_arena(self, pos: Tuple[float, float]) -> bool:
        limit_w = ARENA_WIDTH if self._panel_open else WINDOW_WIDTH
        return 0 <= pos[0] < limit_w and 0 <= pos[1] < WINDOW_HEIGHT

    def clamp_grapple_target(
        self, me: Optional[FighterSnapshot], pos: Tuple[float, float]
    ) -> Tuple[float, float]:
        """Return the clicked point, cleanly clamped along the aim ray to GRAPPLE_MAX_RANGE."""
        if me is None:
            return (float(pos[0]), float(pos[1]))
        dx, dy = pos[0] - me.x, pos[1] - me.y
        d = math.hypot(dx, dy)
        if d <= GRAPPLE_MAX_RANGE + GRAPPLE_CLICK_SLACK or d < 1e-6:
            return (float(pos[0]), float(pos[1]))
        s = GRAPPLE_MAX_RANGE / d
        return (me.x + dx * s, me.y + dy * s)

    # ------------------------------------------------------------------ main API
    def process(
        self,
        events: Optional[Iterable[pygame.event.Event]] = None,
        arena: Optional[ArenaSnapshot] = None,
        mouse_pos: Optional[Tuple[int, int]] = None,
        will_step_sim: bool = True,
        camera_offset: Tuple[float, float] = (0.0, 0.0),
        panel_open: bool = False,
    ) -> Tuple[ActionCommand, UIFlags]:
        """Consume this tick's pygame events and return (ActionCommand, UIFlags)."""
        if events is None:
            events = pygame.event.get()
        self._tick += 1
        self._camera_offset = (float(camera_offset[0]), float(camera_offset[1]))
        self._panel_open = bool(panel_open)
        flags = UIFlags()
        edge_v = edge_f = edge_dodge = edge_parry = edge_e = edge_c = False
        grapple_fire: Optional[Tuple[float, float]] = None
        attack_pressed = attack_released = False
        attack_press_var: str = self._atk_variant
        mouse_moved = False

        match_over = bool(arena is not None and arena.match_over)

        me: Optional[FighterSnapshot] = None
        opp: Optional[FighterSnapshot] = None
        if arena is not None:
            me = arena.fighters[self.player_id]
            opp = arena.fighters[1 - self.player_id]
            # Aim mode can never survive KO / disarm / end of match.
            if self.grapple_aiming and (
                match_over
                or arena.round_over
                or me.state in (FighterState.KO, FighterState.DISARMED, FighterState.AEGIS_BROKEN)
            ):
                self.grapple_aiming = False

        for ev in events:
            if ev.type == pygame.QUIT:
                flags.quit = True
            elif ev.type == pygame.WINDOWFOCUSLOST:
                self._keys.clear()
                self._buttons.clear()
                if self._atk_held:
                    attack_released = True
            elif ev.type == getattr(pygame, "WINDOWFOCUSGAINED", -1):
                if self.use_live_state:
                    try:
                        pygame.key.stop_text_input()
                    except pygame.error:
                        pass
            elif ev.type == pygame.KEYDOWN:
                k = self._resolve_key(ev)
                self._keys.add(k)
                # While aiming the grapple, Q / Space / ESC only cancel (never dodge / pause).
                if self.grapple_aiming and k in (pygame.K_q, pygame.K_SPACE, pygame.K_ESCAPE):
                    self.grapple_aiming = False
                    continue
                if k == pygame.K_ESCAPE:
                    flags.toggle_pause = True
                elif k in _AI_KEYS:
                    flags.switch_ai = _AI_KEYS[k]
                    if k in (pygame.K_1, pygame.K_KP1):
                        flags.slot_key = 0
                    elif k in (pygame.K_2, pygame.K_KP2):
                        flags.slot_key = 1
                elif k == pygame.K_TAB:
                    flags.toggle_backpack = True
                elif k == pygame.K_0:
                    flags.drop_weapon = True
                elif k == pygame.K_F8:
                    flags.toggle_dojo_ai = True
                elif k == pygame.K_F1:
                    flags.toggle_spectator = True
                elif k in (pygame.K_F2, pygame.K_BACKQUOTE, pygame.K_i):
                    flags.toggle_debug = True
                elif k == pygame.K_F3:
                    flags.toggle_slowmo = True
                elif k == pygame.K_F4:
                    flags.toggle_dda = True
                elif k == pygame.K_F11 or (k == pygame.K_RETURN and (getattr(ev, "mod", 0) & pygame.KMOD_ALT)):
                    flags.toggle_fullscreen = True
                elif k in (pygame.K_5, pygame.K_KP5):
                    flags.use_armor_powder = True
                elif k == pygame.K_r:
                    # Guard against accidental mid-combat [R] restarts right next to [E]/[F]/[T]!
                    if match_over or (arena is not None and arena.round_over):
                        flags.restart = True
                elif k == pygame.K_h:
                    flags.open_report = True
                elif k == pygame.K_m:
                    flags.back_to_menu = True
                elif k == pygame.K_v:
                    edge_v = True
                elif k == pygame.K_f:
                    edge_f = True
                elif k == pygame.K_g:
                    flags.toggle_dojo_ai = True
                    flags.drop_weapon = True
                elif k == pygame.K_t:
                    flags.dojo_refill = True
                elif k == pygame.K_q:
                    # Only enter aim mode when at least 1 spool is available and not on internal CD!
                    if me is None or (me.grapple_charges > 0 and me.grapple_cd <= 0 and not me.grapple.active):
                        self.grapple_aiming = True  # step 1: enter aim mode (never fires immediately)
                elif k == pygame.K_e:
                    edge_e = True  # Official Naraka [E] interact (pick up weapon/loot or enter portal!)
                elif k in _HEAL_KEYS:
                    edge_c = True
                elif k in _DODGE_KEYS:
                    edge_dodge = True
                elif k in _PARRY_KEYS:
                    edge_parry = True
                if k in _ATTACK_KEYS and not self._atk_held:
                    attack_pressed = True
                    attack_press_var = "h"
            elif ev.type == pygame.KEYUP:
                k = self._resolve_key(ev)
                self._keys.discard(k)
                self._keys.discard(ev.key)
                if k in _ATTACK_KEYS or ev.key in _ATTACK_KEYS:
                    attack_released = True
            elif ev.type == pygame.MOUSEBUTTONDOWN:
                pos = tuple(ev.pos) if hasattr(ev, "pos") else self._mouse_pos
                self._mouse_pos = pos  # type: ignore[assignment]
                mouse_moved = True
                # Handle clickable result-card buttons when match is finished!
                if match_over and ev.button == 1:
                    if RESULT_CARD_RESTART_BTN.collidepoint(pos):
                        flags.restart = True
                        continue
                    if RESULT_CARD_REPORT_BTN.collidepoint(pos):
                        flags.open_report = True
                        continue
                    if RESULT_CARD_MENU_BTN.collidepoint(pos):
                        flags.back_to_menu = True
                        continue
                # Top-right clickable [F2] AI透视 drawer toggle pill
                if not match_over and ev.button == 1 and AI_DRAWER_TOGGLE_BTN.collidepoint(pos):
                    flags.toggle_debug = True
                    continue
                # Step 2 of the Q grapple: LMB fires (mapped into world coords), RMB cancels.
                if self.grapple_aiming:
                    if ev.button == 1:
                        if self._in_arena(pos):
                            wpos = (pos[0] + self._camera_offset[0], pos[1] + self._camera_offset[1])
                            grapple_fire = self.clamp_grapple_target(me, wpos)
                            self.grapple_aiming = False
                        continue
                    if ev.button == 3:
                        self.grapple_aiming = False
                        continue
                self._buttons.add(ev.button)
                if ev.button == 2:
                    # Middle mouse button = quick single-key Parry (振刀)!
                    edge_parry = True
                elif ev.button == 1:
                    self._lmb_press_tick = self._tick
                    if 3 in self._buttons or (self._tick - self._rmb_press_tick) <= CHORD_PARRY_WINDOW_TICKS:
                        # Authentic Naraka PC LMB + RMB simultaneous chord = Parry (振刀)!
                        edge_parry = True
                        self._atk_held = False
                        self._atk_consumed = True
                        self._charge_sent = False
                    elif not self._atk_held:
                        attack_pressed = True
                        attack_press_var = "h"
                elif ev.button == 3:
                    self._rmb_press_tick = self._tick
                    if 1 in self._buttons or (self._tick - self._lmb_press_tick) <= CHORD_PARRY_WINDOW_TICKS:
                        # Authentic Naraka PC LMB + RMB simultaneous chord = Parry (振刀)!
                        edge_parry = True
                        self._atk_held = False
                        self._atk_consumed = True
                        self._charge_sent = False
                    elif not self._atk_held:
                        attack_pressed = True
                        attack_press_var = "v"
            elif ev.type == pygame.MOUSEBUTTONUP:
                self._buttons.discard(ev.button)
                if ev.button == 1 and self._atk_held and self._atk_variant == "h":
                    attack_released = True
                elif ev.button == 3 and self._atk_held and self._atk_variant == "v":
                    attack_released = True
            elif ev.type == pygame.MOUSEMOTION:
                self._mouse_pos = tuple(ev.pos)  # type: ignore[assignment]
                mouse_moved = True

        if self.use_live_state:
            try:
                mp = pygame.mouse.get_pos()
                if mp != self._mouse_pos:
                    self._mouse_pos = mp
                    mouse_moved = True
            except pygame.error:
                pass
        if mouse_pos is not None:
            if mouse_pos != self._last_mouse_pos and self._last_mouse_pos is not None:
                mouse_moved = True
            self._mouse_pos = mouse_pos
        if self._last_mouse_pos is None:
            self._last_mouse_pos = self._mouse_pos
        elif self._mouse_pos != self._last_mouse_pos:
            mouse_moved = True
            self._last_mouse_pos = self._mouse_pos
        if mouse_moved:
            self._mouse_active_tick = self._tick

        # ---- attack button state machine (LMB=Horizontal 平击, RMB=Vertical 纵击) ----
        combat = CombatAction.NONE
        combat_variant = self._atk_variant
        combat_target: Optional[Tuple[float, float]] = None
        if attack_pressed:
            self._atk_held = True
            self._atk_variant = attack_press_var
            combat_variant = attack_press_var
            self._atk_ticks = 0
            self._charge_sent = False
            self._atk_consumed = False
            instant = False
            if me is not None and opp is not None:
                ws = get_weapon_spec(me.weapon_id)
                if me.state in (FighterState.WHITE_1, FighterState.WHITE_2):
                    spec = ws.white_1 if me.state == FighterState.WHITE_1 else ws.white_2
                    if spec.cancel_start <= me.state_tick <= spec.cancel_end:
                        instant = True
                elif me.state == FighterState.CHUANG_BU and not me.chuangbu_was_charging and me.state_tick >= 3:
                    instant = True
                if opp.state in (FighterState.DISARMED, FighterState.AEGIS_BROKEN):
                    instant = True
            if instant:
                combat = CombatAction.WHITE_ATTACK
                self._atk_consumed = True
                self._buffer(combat, variant=combat_variant)
        if self._atk_held:
            combat_variant = self._atk_variant
            if attack_released:
                self._atk_held = False
                if self._atk_consumed:
                    pass
                elif self._charge_sent or (me is not None and me.state in (FighterState.CHARGING, FighterState.CHUANG_BU)):
                    combat = CombatAction.RELEASE_BLUE
                    self._buffer(combat, variant=combat_variant)
                else:
                    combat = CombatAction.WHITE_ATTACK
                    self._buffer(combat, variant=combat_variant)
                self._charge_sent = False
                self._atk_ticks = 0
            else:
                self._atk_ticks += 1
                if not self._atk_consumed and self._atk_ticks >= CHARGE_HOLD_TICKS:
                    combat = CombatAction.HOLD_CHARGE
                    self._charge_sent = True
        elif attack_released:
            self._atk_ticks = 0

        # ---- one-shot actions override attack-derived intent (priority order) ----
        # CRITICAL NARAKA FIX: 拳刃「闯步」 preserves held charge LMB so player slides & releases Blue cleanly!
        keep_charge_for_chuangbu = bool(
            me is not None
            and me.weapon_id == "fist_blade"
            and (
                me.state in (FighterState.CHARGING, FighterState.CHUANG_BU)
                or self._charge_sent
            )
            and any(k in _MOVE_KEYS for k in self._keys)
        )
        if edge_dodge and self._atk_held and not self._atk_consumed and not keep_charge_for_chuangbu:
            self._atk_consumed = True
            self._charge_sent = False
        if edge_v:
            combat = CombatAction.ULTIMATE_V
            self._buffer(combat, ttl=12)
        elif edge_f:
            combat = CombatAction.BREAK_F
            self._buffer(combat, ttl=14)
        elif edge_dodge:
            combat = CombatAction.DODGE
            self._buffer(combat, ttl=10)
        elif edge_parry:
            combat = CombatAction.PARRY
            self._buffer(combat, ttl=10)
        elif grapple_fire is not None:
            combat = CombatAction.GRAPPLE_ENEMY
            combat_target = grapple_fire
            self._buffer(combat, ttl=10, target=grapple_fire)
        elif edge_c:
            combat = CombatAction.HEAL_C
            self._buffer(combat, ttl=10)

        # ---- Replay buffered one-shot command if nothing newer fired this tick ----
        if combat == CombatAction.NONE and self._buffered_action != CombatAction.NONE:
            if self._tick <= self._buffer_expire_tick:
                combat = self._buffered_action
                combat_target = self._buffered_target
                combat_variant = self._buffered_variant
            else:
                self.consume_buffered_action()

        # Clear buffer if we are advancing a live (non-hitstop) tick and the action can execute now
        if (
            will_step_sim
            and combat == self._buffered_action
            and combat != CombatAction.NONE
            and arena is not None
            and arena.hitstop_ticks == 0
        ):
            # Keep buffer alive ONLY while fighter is in an uninterruptible recovery/hitstop where action isn't legal yet
            if me is None or self._is_likely_accepted_now(me, combat):
                self.consume_buffered_action()

        # ---- movement ----
        wm = self._world_move()
        move_dir = MoveDir.IDLE
        if me is not None and opp is not None and (wm[0] != 0.0 or wm[1] != 0.0):
            best, best_dot = MoveDir.IDLE, -2.0
            for md in MoveDir:
                if md == MoveDir.IDLE:
                    continue
                bx, by = relative_move_to_world(md, me, opp)
                d = bx * wm[0] + by * wm[1]
                if d > best_dot:
                    best, best_dot = md, d
            move_dir = best

        aim = self._compute_aim(me, opp, combat, arena, combat_target)
        cmd = ActionCommand(
            move_dir=move_dir,
            combat=combat,
            world_move=wm,
            aim_angle=aim,
            grapple_target=combat_target if combat == CombatAction.GRAPPLE_ENEMY else None,
            interact=edge_e,
            attack_variant=combat_variant if combat_variant in ("h", "v") else "h",
        )
        return cmd, flags

    @staticmethod
    def _is_likely_accepted_now(me: FighterSnapshot, combat: CombatAction) -> bool:
        st = me.state
        if combat == CombatAction.BREAK_F:
            return st in (FighterState.IDLE, FighterState.MOVE, FighterState.HITSTUN)
        if combat == CombatAction.ULTIMATE_V:
            return st not in (FighterState.DISARMED, FighterState.KO)
        if combat == CombatAction.RELEASE_BLUE:
            return st in (FighterState.CHARGING, FighterState.CHUANG_BU)
        if combat == CombatAction.DODGE:
            return st in (
                FighterState.IDLE, FighterState.MOVE, FighterState.CHARGING,
                FighterState.WHITE_1, FighterState.WHITE_2, FighterState.CHUANG_BU,
            )
        if combat == CombatAction.HEAL_C:
            return st in (FighterState.IDLE, FighterState.MOVE, FighterState.HEALING)
        return st in (FighterState.IDLE, FighterState.MOVE, FighterState.WHITE_1, FighterState.WHITE_2)

    def _compute_aim(
        self,
        me: Optional[FighterSnapshot],
        opp: Optional[FighterSnapshot],
        combat: CombatAction,
        arena: Optional[ArenaSnapshot],
        target: Optional[Tuple[float, float]] = None,
    ) -> Optional[float]:
        if me is None:
            return self._aim_angle
        mx, my = self._mouse_pos
        wx, wy = mx + self._camera_offset[0], my + self._camera_offset[1]
        # Explicit two-step grapple fire: aim exactly at the clicked world point.
        if combat == CombatAction.GRAPPLE_ENEMY and target is not None:
            dx, dy = target[0] - me.x, target[1] - me.y
            if dx * dx + dy * dy > 1.0:
                self._aim_angle = math.atan2(dy, dx)
                return self._aim_angle
        if combat == CombatAction.GRAPPLE_PILLAR and opp is not None:
            pillars = arena.pillars if arena else ()
            if arena is not None and arena.multi_floor_enabled:
                pillars = get_floor_layout(me.floor).pillars
            idx, ang = select_best_escape_pillar(me, opp, pillars)
            if idx >= 0:
                self._aim_angle = ang
                return ang
        # While the grapple reticle is open, aim strictly follows the mouse cursor in world space.
        if self.grapple_aiming:
            dx, dy = wx - me.x, wy - me.y
            if dx * dx + dy * dy > 4.0:
                self._aim_angle = math.atan2(dy, dx)
            return self._aim_angle
        # Auto-lock: face the opponent on the same floor so melee never whiffs because of cursor drift.
        if self.auto_aim and opp is not None and opp.floor == me.floor:
            self._aim_angle = math.atan2(opp.y - me.y, opp.x - me.x)
            return self._aim_angle
        mouse_recent = (self._tick - self._mouse_active_tick) <= MOUSE_IDLE_TICKS
        limit_w = ARENA_WIDTH if self._panel_open else WINDOW_WIDTH
        if mouse_recent and 0 <= mx < limit_w:
            dx, dy = wx - me.x, wy - me.y
            if dx * dx + dy * dy > 4.0:
                self._aim_angle = math.atan2(dy, dx)
                return self._aim_angle
        if opp is not None:
            self._aim_angle = math.atan2(opp.y - me.y, opp.x - me.x)
            return self._aim_angle
        return self._aim_angle
