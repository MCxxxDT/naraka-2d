"""Cinematic Dark-Dusk Sumi-e UI screens for BLADE-MIND v2.5 (cardless indie-game feel).

Uses bundled offline key art (`assets/images/menu_bg.jpg` Style A & `codex_ink.jpg` Style C),
real-time ambient embers/leaves, drifting twilight mist, and wild-cursive crimson slash hovers.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pygame

from blade_mind.client.input_handler import resolve_key_with_scancode
from blade_mind.client.renderer import get_font, wrap_cjk_text
from blade_mind.core.config import COLOR_PALETTE, WINDOW_HEIGHT, WINDOW_WIDTH, resolve_project_path
from blade_mind.core.types import AIMode, GameMode, ScreenState, SouljadeSpec
from blade_mind.core.world_map import FLOOR_LAYOUTS, NUM_FLOORS
from blade_mind.engine.showdown import SHOWDOWN_STAGES, SOULJADE_CATALOG

C = COLOR_PALETTE


@dataclass
class MenuAction:
    """User action emitted by a UI screen (handled cleanly by GameApp)."""

    action: str = "none"
    payload: Dict[str, Any] = field(default_factory=dict)


@dataclass
class _Ember:
    x: float
    y: float
    vx: float
    vy: float
    size: float
    phase: float
    kind: str  # "ember" | "leaf"
    angle: float = 0.0
    spin: float = 0.0


class GameScreens:
    """Renders and processes mouse/keyboard events for all non-combat screens."""

    def __init__(self) -> None:
        self._frame: int = 0
        self._mouse_pos: Tuple[int, int] = (WINDOW_WIDTH // 2, WINDOW_HEIGHT // 2)
        self._menu_bg: Optional[pygame.Surface] = None
        self._sub_bg: Optional[pygame.Surface] = None
        self._codex_bg: Optional[pygame.Surface] = None
        self._dim_cache: Optional[pygame.Surface] = None
        self._fx_layer: Optional[pygame.Surface] = None
        self._sun_glow: Optional[pygame.Surface] = None
        self._codex_static: Optional[pygame.Surface] = None
        self._text_cache: Dict[Tuple, pygame.Surface] = {}
        self._hover_anim: Dict[str, float] = {}

        rng = random.Random(2026)
        self._particles: List[_Ember] = []
        for _ in range(24):
            kind = "ember" if rng.random() < 0.62 else "leaf"
            self._particles.append(
                _Ember(
                    x=rng.uniform(0, WINDOW_WIDTH),
                    y=rng.uniform(0, WINDOW_HEIGHT),
                    vx=rng.uniform(-0.85, -0.25) if kind == "leaf" else rng.uniform(-0.45, 0.25),
                    vy=rng.uniform(0.35, 0.9) if kind == "leaf" else rng.uniform(-0.95, -0.30),
                    size=rng.uniform(7, 13) if kind == "leaf" else rng.uniform(1.6, 3.2),
                    phase=rng.uniform(0, math.tau),
                    kind=kind,
                    angle=rng.uniform(0, math.tau),
                    spin=rng.uniform(-0.04, 0.04),
                )
            )

        # Pre-match Duel Setup configuration state
        self.setup_ai_mode: AIMode = AIMode.FAIR_200MS_PPO
        self.setup_floor: int = 0
        self.setup_debug: bool = False  # Default clean fullscreen combat!
        self.setup_dda: bool = True
        self.setup_spectator: bool = False

        # Settings configuration state
        self.volume: float = 0.80
        self.auto_aim: bool = True
        self.default_slowmo: bool = False

        self._buttons: List[Tuple[pygame.Rect, str, Dict[str, Any]]] = []

    # ------------------------------------------------------------------
    # Offline Key Art Loaders & Atmospheric Overlays (cached once)
    # ------------------------------------------------------------------
    def _load_art(self, rel_path: str, fallback: Tuple[int, int, int]) -> pygame.Surface:
        p = resolve_project_path(rel_path)
        if p.is_file():
            try:
                img = pygame.image.load(str(p))
                if img.get_size() != (WINDOW_WIDTH, WINDOW_HEIGHT):
                    img = pygame.transform.smoothscale(img, (WINDOW_WIDTH, WINDOW_HEIGHT))
                return img.convert() if pygame.display.get_surface() is not None else img
            except pygame.error:
                pass
        s = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT))
        s.fill(fallback)
        return s

    def _get_menu_bg(self) -> pygame.Surface:
        if self._menu_bg is None:
            base = self._load_art("assets/images/menu_bg.jpg", C["paper_bg"]).copy()
            # Subtle left-third smoky vignette for effortless ivory calligraphy readability
            grad = pygame.Surface((580, WINDOW_HEIGHT), pygame.SRCALPHA)
            for x in range(580):
                t = 1.0 - x / 580.0
                a = int(140 * (t ** 1.6))
                pygame.draw.line(grad, (10, 12, 17, a), (x, 0), (x, WINDOW_HEIGHT))
            base.blit(grad, (0, 0))
            # Soft bottom edge vignette
            bot = pygame.Surface((WINDOW_WIDTH, 110), pygame.SRCALPHA)
            for y in range(110):
                a = int(135 * (y / 110.0) ** 1.8)
                pygame.draw.line(bot, (10, 12, 17, a), (0, y), (WINDOW_WIDTH, y))
            base.blit(bot, (0, WINDOW_HEIGHT - 110))
            self._menu_bg = base
        return self._menu_bg

    def _get_sub_bg(self) -> pygame.Surface:
        if self._sub_bg is None:
            bg = self._get_menu_bg().copy()
            veil = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT), pygame.SRCALPHA)
            veil.fill((12, 14, 20, 168))
            bg.blit(veil, (0, 0))
            self._sub_bg = bg
        return self._sub_bg

    def _get_codex_bg(self) -> pygame.Surface:
        if self._codex_bg is None:
            art = self._load_art("assets/images/codex_ink.jpg", C["paper_bg"]).copy()
            # Invert/dark-tint Style C ink art into moody obsidian sumi-e so Codex harmonizes with Style A
            veil = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT), pygame.SRCALPHA)
            veil.fill((16, 18, 25, 198))
            art.blit(veil, (0, 0))
            self._codex_bg = art
        return self._codex_bg

    def _draw_ambient_fx(self, screen: pygame.Surface, with_sun_glow: bool = False) -> None:
        if with_sun_glow:
            if self._sun_glow is None:
                sg = pygame.Surface((380, 380), pygame.SRCALPHA)
                for r in range(180, 10, -14):
                    t = 1.0 - r / 180.0
                    pygame.draw.circle(sg, (226, 68, 44, int(14 * (t ** 1.5))), (190, 190), r)
                self._sun_glow = sg
            pulse = 0.72 + 0.28 * math.sin(self._frame * 0.035)
            self._sun_glow.set_alpha(int(210 * pulse))
            screen.blit(self._sun_glow, (525, 68))

        if self._fx_layer is None:
            self._fx_layer = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT), pygame.SRCALPHA)
        layer = self._fx_layer
        layer.fill((0, 0, 0, 0))
        for p in self._particles:
            p.x += p.vx + (math.sin(self._frame * 0.025 + p.phase) * 0.25 if p.kind == "ember" else 0.0)
            p.y += p.vy
            p.angle += p.spin
            if p.x < -30:
                p.x = WINDOW_WIDTH + 20
            elif p.x > WINDOW_WIDTH + 30:
                p.x = -20
            if p.y < -30:
                p.y = WINDOW_HEIGHT + 20
            elif p.y > WINDOW_HEIGHT + 30:
                p.y = -20
            if p.kind == "ember":
                flick = 0.55 + 0.45 * math.sin(self._frame * 0.08 + p.phase)
                col = (248, 138, 62, int(175 * flick))
                pygame.draw.circle(layer, col, (int(p.x), int(p.y)), max(1, int(p.size)))
                pygame.draw.circle(layer, (255, 224, 160, int(120 * flick)), (int(p.x), int(p.y)), max(1, int(p.size * 0.45)))
            else:
                ca, sa = math.cos(p.angle), math.sin(p.angle)
                s = p.size
                pts = [
                    (p.x + ca * s, p.y + sa * s),
                    (p.x - sa * s * 0.28, p.y + ca * s * 0.28),
                    (p.x - ca * s, p.y - sa * s),
                    (p.x + sa * s * 0.28, p.y - ca * s * 0.28),
                ]
                pygame.draw.polygon(layer, (182, 54, 42, 120), pts)
        screen.blit(layer, (0, 0))

    def _draw_text(
        self,
        surf: pygame.Surface,
        text: str,
        size: int,
        color: Tuple[int, int, int],
        pos: Tuple[int, int],
        anchor: str = "topleft",
        kind: str = "ui",
        bold: bool = False,
        alpha: int = 255,
    ) -> pygame.Rect:
        key = (text, size, tuple(color), kind, bold)
        img = self._text_cache.get(key)
        if img is None:
            if len(self._text_cache) > 600:
                self._text_cache.clear()
            img = get_font(size, kind, bold).render(text, True, color)
            if pygame.display.get_surface() is not None:
                img = img.convert_alpha()
            self._text_cache[key] = img
        if alpha < 255:
            img = img.copy()
            img.set_alpha(alpha)
        r = img.get_rect()
        setattr(r, anchor, (int(pos[0]), int(pos[1])))
        surf.blit(img, r)
        return r

    def _wrap_text(self, text: str, size: int, max_w: int, kind: str = "ui", max_lines: int = 4) -> List[str]:
        return wrap_cjk_text(text, size, max_w, kind=kind, max_lines=max_lines)

    def _draw_glass_panel(self, screen: pygame.Surface, rect: pygame.Rect, alpha: int = 212) -> None:
        panel = pygame.Surface(rect.size, pygame.SRCALPHA)
        pygame.draw.rect(panel, (15, 18, 25, alpha), panel.get_rect(), border_radius=4)
        pygame.draw.rect(panel, (92, 96, 108, 175), panel.get_rect(), 1, border_radius=4)
        pygame.draw.rect(panel, (50, 54, 66, 95), panel.get_rect().inflate(-10, -10), 1, border_radius=2)
        screen.blit(panel, rect.topleft)
        # Signature antique-vermilion corner ticks
        tk = 14
        for cx, cy, sx, sy in (
            (rect.x, rect.y, 1, 1),
            (rect.right - 1, rect.y, -1, 1),
            (rect.x, rect.bottom - 1, 1, -1),
            (rect.right - 1, rect.bottom - 1, -1, -1),
        ):
            pygame.draw.line(screen, C["vermilion"], (cx, cy), (cx + sx * tk, cy), 2)
            pygame.draw.line(screen, C["vermilion"], (cx, cy), (cx, cy + sy * tk), 2)

    def _reg_btn(
        self,
        screen: pygame.Surface,
        rect: pygame.Rect,
        label: str,
        action: str,
        payload: Optional[Dict[str, Any]] = None,
        primary: bool = False,
        selected: bool = False,
        accent: Optional[Tuple[int, int, int]] = None,
        font_size: int = 16,
    ) -> None:
        self._buttons.append((rect, action, payload or {}))
        hover = rect.collidepoint(self._mouse_pos)
        acc = accent or C["vermilion"]
        if primary:
            bg = (218, 66, 48) if hover else C["vermilion"]
            fg = (252, 246, 236)
            border = (248, 180, 128) if hover else acc
        elif selected:
            bg = (58, 32, 34) if acc == C["vermilion"] else (36, 52, 74)
            fg = C["ink_dark"]
            border = acc
        else:
            bg = (42, 46, 58) if hover else (28, 32, 42)
            fg = C["ink_dark"] if hover else C["ink_mid"]
            border = C["vermilion"] if hover else C["ink_light"]
        pygame.draw.rect(screen, bg, rect, border_radius=3)
        pygame.draw.rect(screen, border, rect, 2 if (hover or primary or selected) else 1, border_radius=3)
        if selected and not primary:
            pygame.draw.rect(screen, acc, (rect.x, rect.y + 4, 4, rect.h - 8), border_radius=1)
        elif hover and not primary:
            pygame.draw.line(screen, C["vermilion"], (rect.x + 14, rect.bottom - 4), (rect.right - 14, rect.bottom - 4), 2)
        self._draw_text(screen, label, font_size, fg, rect.center, "center", "ui", bold=(primary or selected or hover))

    # ------------------------------------------------------------------
    # Event Dispatch (IME-proof physical scancode fallback!)
    # ------------------------------------------------------------------
    def handle_events(
        self,
        state: ScreenState,
        events: Sequence[pygame.event.Event],
        souljade_choices: Sequence[SouljadeSpec] = (),
        mouse_pos: Optional[Tuple[int, int]] = None,
    ) -> MenuAction:
        if mouse_pos is not None:
            self._mouse_pos = mouse_pos
        else:
            try:
                self._mouse_pos = pygame.mouse.get_pos()
            except pygame.error:
                pass

        for ev in events:
            if ev.type == pygame.QUIT:
                return MenuAction("quit")
            if ev.type == pygame.MOUSEMOTION and hasattr(ev, "pos"):
                self._mouse_pos = tuple(ev.pos)  # type: ignore[assignment]
            if ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
                pos = tuple(ev.pos) if hasattr(ev, "pos") else self._mouse_pos
                self._mouse_pos = pos  # type: ignore[assignment]
                for rect, act, payload in self._buttons:
                    if rect.collidepoint(pos):
                        return self._apply_internal_or_emit(act, payload)
            if ev.type == pygame.KEYDOWN:
                k = resolve_key_with_scancode(ev)
                if state == ScreenState.MAIN_MENU:
                    if k == pygame.K_1:
                        return MenuAction("start_showdown")
                    if k == pygame.K_2:
                        return MenuAction("open_duel_setup")
                    if k == pygame.K_3:
                        return MenuAction("start_dojo")
                    if k == pygame.K_ESCAPE:
                        return MenuAction("quit")
                elif state == ScreenState.DUEL_SETUP:
                    if k == pygame.K_RETURN:
                        return self._emit_start_duel()
                    if k == pygame.K_ESCAPE:
                        return MenuAction("back_menu")
                elif state in (ScreenState.CODEX, ScreenState.SETTINGS):
                    if k == pygame.K_ESCAPE:
                        return MenuAction("back_prev")
                elif state == ScreenState.PAUSE:
                    if k == pygame.K_ESCAPE:
                        return MenuAction("resume")
                    if k == pygame.K_r:
                        return MenuAction("restart")
                    if k == pygame.K_m:
                        return MenuAction("back_menu")
                elif state == ScreenState.SOULJADE_PICK:
                    idx_map = {pygame.K_1: 0, pygame.K_2: 1, pygame.K_3: 2}
                    if k in idx_map and idx_map[k] < len(souljade_choices):
                        return MenuAction("pick_souljade", {"jade_id": souljade_choices[idx_map[k]].jade_id})

        return MenuAction("none")

    def _emit_start_duel(self) -> MenuAction:
        return MenuAction(
            "start_duel",
            {
                "ai_mode": self.setup_ai_mode,
                "start_floor": self.setup_floor,
                "debug": self.setup_debug,
                "dda": self.setup_dda,
                "spectator": self.setup_spectator,
            },
        )

    def _apply_internal_or_emit(self, act: str, payload: Dict[str, Any]) -> MenuAction:
        if act == "setup_ai":
            self.setup_ai_mode = payload["mode"]
            return MenuAction("ui_click")
        if act == "setup_floor":
            self.setup_floor = int(payload["floor"])
            return MenuAction("ui_click")
        if act == "setup_toggle":
            key = payload["key"]
            if key == "debug":
                self.setup_debug = not self.setup_debug
            elif key == "dda":
                self.setup_dda = not self.setup_dda
            elif key == "spectator":
                self.setup_spectator = not self.setup_spectator
            return MenuAction("ui_click")
        if act == "launch_duel":
            return self._emit_start_duel()
        if act == "set_vol":
            self.volume = float(payload["vol"])
            return MenuAction("set_volume", {"volume": self.volume})
        if act == "toggle_auto_aim":
            self.auto_aim = not self.auto_aim
            return MenuAction("set_auto_aim", {"auto_aim": self.auto_aim})
        if act == "toggle_default_slowmo":
            self.default_slowmo = not self.default_slowmo
            return MenuAction("ui_click")
        return MenuAction(act, payload)

    # ------------------------------------------------------------------
    # Screen Dispatcher
    # ------------------------------------------------------------------
    def render(
        self,
        screen: pygame.Surface,
        state: ScreenState,
        *,
        souljade_choices: Sequence[SouljadeSpec] = (),
        cleared_stage_title: str = "",
        next_stage_title: str = "",
        owned_jades: Sequence[str] = (),
        sound_enabled: bool = True,
        game_mode: GameMode = GameMode.DUEL_1V1,
        boss_adapt_label: str = "",
    ) -> None:
        self._frame += 1
        self._buttons = []
        if state == ScreenState.MAIN_MENU:
            self._render_main_menu(screen)
        elif state == ScreenState.DUEL_SETUP:
            self._render_duel_setup(screen)
        elif state == ScreenState.CODEX:
            self._render_codex(screen)
        elif state == ScreenState.SETTINGS:
            self._render_settings(screen)
        elif state == ScreenState.PAUSE:
            self._render_pause_overlay(screen, sound_enabled=sound_enabled, game_mode=game_mode)
        elif state == ScreenState.SOULJADE_PICK:
            self._render_souljade_pick(
                screen, souljade_choices, cleared_stage_title, next_stage_title, owned_jades, boss_adapt_label
            )

    # ------------------------------------------------------------------
    # MAIN MENU — Pure Cinematic Key Art + Cardless Vertical Calligraphy
    # ------------------------------------------------------------------
    def _render_main_menu(self, screen: pygame.Surface) -> None:
        screen.blit(self._get_menu_bg(), (0, 0))
        self._draw_ambient_fx(screen, with_sun_glow=True)

        x0 = 84
        # Drop-shadowed monumental title
        self._draw_text(screen, "永劫无间", 74, (8, 10, 14), (x0 + 3, 99), "topleft", "brush", True)
        title_r = self._draw_text(screen, "永劫无间", 74, (248, 240, 224), (x0, 96), "topleft", "brush", True)

        # Signature vermilion seal stamp
        seal = pygame.Rect(title_r.right + 14, 106, 52, 52)
        pygame.draw.rect(screen, C["vermilion"], seal, border_radius=4)
        pygame.draw.rect(screen, (248, 236, 218), seal.inflate(-8, -8), 1, border_radius=2)
        self._draw_text(screen, "刃", 31, (252, 244, 232), seal.center, "center", "brush", True)
        self._draw_text(screen, "2D", 15, C["ochre_gold"], (seal.centerx, seal.bottom + 14), "center", "ui", True)

        # Wild-cursive scarlet slash divider (Style C nod!)
        slash_pts = [
            (x0 - 4, 198), (x0 + 180, 195), (x0 + 340, 197), (x0 + 408, 200),
            (x0 + 340, 201), (x0 + 160, 200), (x0 - 4, 202),
        ]
        pygame.draw.polygon(screen, C["vermilion"], slash_pts)
        self._draw_text(
            screen, "落 日 武 阁   ·   200ms 公 平 太 刀 博 弈", 15, (206, 198, 184), (x0 + 2, 216), "topleft", "ui", True
        )

        # Primary unboxed calligraphy menu items
        primary_items = (
            ("征神之路", "六层闯关 · 跨关习战首领", "1", "start_showdown"),
            ("论剑台", "三档 AI 对照 · 自由选图", "2", "open_duel_setup"),
            ("武道试招", "四步太刀核心教学", "3", "start_dojo"),
        )
        y = 278
        for idx, (label, sub, hk, act) in enumerate(primary_items):
            hit = pygame.Rect(x0 - 14, y - 6, 368, 60)
            self._buttons.append((hit, act, {}))
            hovered = hit.collidepoint(self._mouse_pos)
            # Smooth animated hover slide
            cur = self._hover_anim.get(act, 0.0)
            tgt = 1.0 if hovered else 0.0
            cur += (tgt - cur) * 0.25
            self._hover_anim[act] = cur

            shift = int(cur * 14)
            if cur > 0.02:
                # Translucent crimson brush-sweep highlight (NOT a white card!)
                sw = pygame.Surface((int(350 * (0.4 + 0.6 * cur)), 56), pygame.SRCALPHA)
                for px in range(sw.get_width()):
                    u = px / max(1, sw.get_width() - 1)
                    a = int(128 * cur * (1.0 - u ** 1.4))
                    pygame.draw.line(sw, (186, 46, 36, a), (px, 0), (px, 55))
                screen.blit(sw, (x0 - 14, y - 4))
                pygame.draw.rect(screen, C["vermilion"], (x0 - 14, y + 6, 4, 36), border_radius=1)
            elif idx == 0:
                # Subtle vermilion dot anchoring the main mode
                pygame.draw.rect(screen, C["vermilion"], (x0 - 14, y + 19, 4, 14), border_radius=1)

            fg = (255, 248, 232) if hovered else (238, 230, 214)
            sub_col = (232, 186, 128) if hovered else (164, 156, 144)
            self._draw_text(screen, label, 36, (8, 10, 14), (x0 + shift + 2, y + 2), "topleft", "brush", True)
            self._draw_text(screen, label, 36, fg, (x0 + shift, y), "topleft", "brush", True)
            self._draw_text(screen, sub, 13, sub_col, (x0 + shift + 166, y + 16), "topleft", "ui", hovered)
            self._draw_text(screen, f"[{hk}]", 12, C["vermilion"] if hovered else (112, 108, 102), (x0 + 340, y + 17), "topright", "ui", True)
            y += 76

        # Quiet hairline separator
        pygame.draw.line(screen, (76, 78, 86), (x0, y + 4), (x0 + 280, y + 4), 1)
        y += 24

        # Secondary unboxed items
        secondary_items = (
            ("剑谱图鉴", "open_codex"),
            ("系统设置", "open_settings"),
            ("退出江湖", "quit"),
        )
        for label, act in secondary_items:
            hit = pygame.Rect(x0 - 10, y - 4, 210, 34)
            self._buttons.append((hit, act, {}))
            hovered = hit.collidepoint(self._mouse_pos)
            cur = self._hover_anim.get(act, 0.0)
            cur += ((1.0 if hovered else 0.0) - cur) * 0.25
            self._hover_anim[act] = cur
            shift = int(cur * 10)
            if cur > 0.05:
                pygame.draw.line(
                    screen, C["vermilion"],
                    (x0 + shift, y + 26), (x0 + shift + int(96 * cur), y + 26), 2,
                )
            fg = (252, 244, 228) if hovered else (188, 180, 168)
            self._draw_text(screen, label, 20, fg, (x0 + shift, y), "topleft", "ui", hovered)
            if act == "quit":
                self._draw_text(screen, "ESC", 11, (124, 118, 110), (x0 + shift + 94, y + 7), "topleft", "ui", True)
            y += 40

        # Quiet bottom whisper bar
        self._draw_text(
            screen,
            "WASD 走位   ·   左键 连斩/蓝蓄   ·   右键 红振   ·   空格 蓄转闪   ·   Q+左键 飞索   ·   F2 AI透视抽屉",
            12, (152, 146, 136), (x0, WINDOW_HEIGHT - 34), "topleft", "ui", False,
        )
        self._draw_text(
            screen,
            "BLADE-MIND v2.5",
            12, (118, 114, 108), (WINDOW_WIDTH - 28, WINDOW_HEIGHT - 34), "topright", "ui", True,
        )

    # ------------------------------------------------------------------
    # DUEL SETUP (dark obsidian glass over atmospheric key art)
    # ------------------------------------------------------------------
    def _render_duel_setup(self, screen: pygame.Surface) -> None:
        screen.blit(self._get_sub_bg(), (0, 0))
        self._draw_ambient_fx(screen)

        card = pygame.Rect(0, 0, 960, 560)
        card.center = (WINDOW_WIDTH // 2, WINDOW_HEIGHT // 2)
        self._draw_glass_panel(screen, card)

        self._draw_text(screen, "论 剑 台  ·  1v1 备 战", 42, C["ink_dark"], (card.centerx, card.y + 44), "center", "brush", True)
        pygame.draw.line(screen, C["ink_light"], (card.x + 56, card.y + 82), (card.right - 56, card.y + 82), 1)

        lx = card.x + 56
        col_w = card.w - 112

        self._draw_text(screen, "一、对弈 AI 档位（实战按 1 / 2 / 3 实时切换）", 16, C["ochre_gold"], (lx, card.y + 100), "topleft", "ui", True)
        ai_opts = (
            (AIMode.RULE_FSM, "1  传统规则 FSM (200ms)"),
            (AIMode.CHEAT_0MS, "2  0ms 读指令作弊 AI"),
            (AIMode.FAIR_200MS_PPO, "3  200ms 公平深度 AI (PPO+GRU)"),
        )
        bw = (col_w - 32) // 3
        for idx, (mode, lab) in enumerate(ai_opts):
            r = pygame.Rect(lx + idx * (bw + 16), card.y + 130, bw, 46)
            acc = C["vermilion"] if mode == AIMode.CHEAT_0MS else C["indigo"]
            self._reg_btn(screen, r, lab, "setup_ai", {"mode": mode}, selected=(self.setup_ai_mode == mode), accent=acc, font_size=14)

        self._draw_text(screen, "二、开局楼层（六层「落日武阁」可跨层追击）", 16, C["ochre_gold"], (lx, card.y + 196), "topleft", "ui", True)
        cols = 3
        fbw = (col_w - (cols - 1) * 16) // cols
        for fid in range(NUM_FLOORS):
            row, col = divmod(fid, cols)
            r = pygame.Rect(lx + col * (fbw + 16), card.y + 226 + row * 52, fbw, 42)
            self._reg_btn(screen, r, FLOOR_LAYOUTS[fid].name_cn, "setup_floor", {"floor": fid}, selected=(self.setup_floor == fid), font_size=14)

        self._draw_text(screen, "三、演示与辅助（默认全屏纯净战斗，F2 随时展开 AI 抽屉）", 16, C["ochre_gold"], (lx, card.y + 344), "topleft", "ui", True)
        toggles = (
            ("debug", f"F2 透视抽屉与延迟虚影：{'开' if self.setup_debug else '关'}"),
            ("dda", f"F4 DDA 心流调难：{'开' if self.setup_dda else '关'}"),
            ("spectator", f"F1 AI vs AI 观战：{'开' if self.setup_spectator else '关'}"),
        )
        for idx, (k, lab) in enumerate(toggles):
            on = getattr(self, f"setup_{k}")
            r = pygame.Rect(lx + idx * (bw + 16), card.y + 374, bw, 42)
            self._reg_btn(screen, r, lab, "setup_toggle", {"key": k}, selected=on, accent=C["indigo"], font_size=13)

        note = pygame.Rect(lx, card.y + 432, col_w, 50)
        pygame.draw.rect(screen, (38, 28, 30), note, border_radius=3)
        pygame.draw.rect(screen, C["vermilion"], (note.x, note.y, 4, note.h), border_radius=1)
        self._draw_text(
            screen,
            "公平定理：蓝霸体前摇 14 帧(233ms) < 200ms 延迟 + 4 帧红振前摇(267ms)",
            14, C["ink_dark"], (note.centerx, note.y + 16), "center", "ui", True,
        )
        self._draw_text(
            screen,
            "0ms 作弊 AI 必振且无法被骗；200ms 公平 AI 必须预判节奏，会被「蓄转闪」真实骗振",
            12, C["ink_mid"], (note.centerx, note.y + 36), "center", "ui",
        )

        self._reg_btn(screen, pygame.Rect(card.centerx - 224, card.bottom - 62, 196, 44), "返回主页 [ESC]", "back_menu", font_size=15)
        self._reg_btn(screen, pygame.Rect(card.centerx + 28, card.bottom - 62, 196, 44), "登台论剑 [Enter]", "launch_duel", primary=True, font_size=16)

    # ------------------------------------------------------------------
    # CODEX (cached static content over dark-tinted Style C ink art!)
    # ------------------------------------------------------------------
    def _get_codex_static(self) -> pygame.Surface:
        if self._codex_static is not None:
            return self._codex_static
        surf = self._get_codex_bg().copy()
        card = pygame.Rect(0, 0, 1140, 636)
        card.center = (WINDOW_WIDTH // 2, WINDOW_HEIGHT // 2)
        self._draw_glass_panel(surf, card, alpha=208)

        self._draw_text(surf, "太 刀 剑 谱  ·  核心机制与九大魂玉", 38, C["ink_dark"], (card.centerx, card.y + 38), "center", "brush", True)
        pygame.draw.line(surf, C["ink_light"], (card.x + 48, card.y + 72), (card.right - 48, card.y + 72), 1)

        lx = card.x + 46
        self._draw_text(surf, "一、真·永劫太刀核心博弈", 17, C["vermilion"], (lx, card.y + 88), "topleft", "ui", True)
        rules = [
            ("白刀三连（左键/J）", "白1 → 白2 → 蓝3，前两段克红振，第三段带蓝霸体可被振刀。"),
            ("真·蓝霸体蓄力（长按左键）", "蓄力 0.08s 亮蓝光免疫白刀与飞索，0.53s 叮进 1.0，1.1s 进 2.0。"),
            ("红光振刀与处决（右键/K）", "克制一切蓝霸体（白3/蓝1/蓝2），振中缴械破罡后左键突进处决。"),
            ("蓄转闪骗振（蓄力中按空格）", "蓝光诱敌红振后瞬间闪避取消，反手白刀重惩空振后摇。"),
            ("二段式 Q 飞索（3 线轴 · 420px）", "Q 亮射程圆环后左键发射；右键/空格/Q 取消；0 线轴禁开瞄准。"),
            ("凝血丸 (C) · 拆火 (F) · 觉醒 (V)", "C 读条回 320 血；F 无敌震退拆火；满怒 V 震飞破蓝并开启 8s 觉醒。"),
            ("六层落日武阁 · 剑意碑与竹林", "0F 庭院 → 5F 天台；夺剑意碑享 8s 增伤回精，入竹林远距真隐匿。"),
            ("跨关习战首领（征神之路）", "前关白刀/蓝蓄/红振/骗振习惯将被后续首领研读反制（严守 ≥200ms）。"),
        ]
        yy = card.y + 118
        for title, desc in rules:
            self._draw_text(surf, f"◆ {title}", 14, C["ink_dark"], (lx, yy), "topleft", "ui", True)
            yy += 20
            for ln in self._wrap_text(desc, 12, 466, "ui", 2):
                self._draw_text(surf, ln, 12, C["ink_mid"], (lx + 14, yy), "topleft")
                yy += 17
            yy += 12

        rx = card.x + 566
        self._draw_text(surf, "二、征神之路 · 九大魂玉图鉴（通关三选一）", 17, C["vermilion"], (rx, card.y + 88), "topleft", "ui", True)
        rarity_col = {"金": C["blue_tier2"], "靛": C["blue_focus"], "青": C["heal_jade"], "赤": C["red_parry"]}
        yy = card.y + 118
        for jade in SOULJADE_CATALOG:
            rc = rarity_col.get(jade.rarity, C["ink_dark"])
            row_r = pygame.Rect(rx, yy, 528, 46)
            pygame.draw.rect(surf, (36, 40, 52), row_r, border_radius=3)
            pygame.draw.rect(surf, (70, 74, 86), row_r, 1, border_radius=3)
            pygame.draw.rect(surf, rc, (row_r.x + 7, row_r.y + 7, 32, 32), border_radius=3)
            self._draw_text(surf, jade.rarity, 16, (16, 18, 22), (row_r.x + 23, row_r.centery), "center", "brush", True)
            self._draw_text(surf, f"{jade.name} · {jade.summary}", 13, C["ink_dark"], (row_r.x + 48, row_r.y + 7), "topleft", "ui", True)
            self._draw_text(surf, jade.detail, 11, C["ink_mid"], (row_r.x + 48, row_r.y + 26), "topleft", "ui")
            yy += 51

        self._codex_static = surf
        return surf

    def _render_codex(self, screen: pygame.Surface) -> None:
        screen.blit(self._get_codex_static(), (0, 0))
        self._reg_btn(screen, pygame.Rect(WINDOW_WIDTH // 2 - 108, 636, 216, 40), "返回 [ESC]", "back_prev", primary=True)

    # ------------------------------------------------------------------
    # SETTINGS
    # ------------------------------------------------------------------
    def _render_settings(self, screen: pygame.Surface) -> None:
        screen.blit(self._get_sub_bg(), (0, 0))
        self._draw_ambient_fx(screen)

        card = pygame.Rect(0, 0, 720, 440)
        card.center = (WINDOW_WIDTH // 2, WINDOW_HEIGHT // 2)
        self._draw_glass_panel(screen, card)

        self._draw_text(screen, "系 统 设 置", 40, C["ink_dark"], (card.centerx, card.y + 44), "center", "brush", True)
        pygame.draw.line(screen, C["ink_light"], (card.x + 54, card.y + 82), (card.right - 54, card.y + 82), 1)

        lx = card.x + 56
        self._draw_text(screen, "主音量（31 项程序化刀鸣/振刀音效）", 16, C["ink_dark"], (lx, card.y + 114), "topleft", "ui", True)
        for idx, (lab, val) in enumerate((("静音", 0.0), ("柔和 40%", 0.4), ("标准 80%", 0.8), ("澎湃 100%", 1.0))):
            r = pygame.Rect(lx + idx * 154, card.y + 148, 144, 42)
            self._reg_btn(screen, r, lab, "set_vol", {"vol": val}, selected=(abs(self.volume - val) < 0.05), font_size=14)

        self._draw_text(screen, "近战朝向辅助（推荐开启，避免鼠标微偏挥空）", 16, C["ink_dark"], (lx, card.y + 216), "topleft", "ui", True)
        self._reg_btn(
            screen, pygame.Rect(lx, card.y + 248, 290, 42),
            f"自动索敌朝向：{'已开启' if self.auto_aim else '纯鼠标'}",
            "toggle_auto_aim", selected=self.auto_aim, accent=C["indigo"], font_size=14,
        )
        self._reg_btn(
            screen, pygame.Rect(lx + 314, card.y + 248, 290, 42),
            f"开局慢放演示：{'已开启' if self.default_slowmo else '正常 60FPS'}",
            "toggle_default_slowmo", selected=self.default_slowmo, accent=C["indigo"], font_size=14,
        )

        self._reg_btn(screen, pygame.Rect(card.centerx - 108, card.bottom - 66, 216, 44), "保存并返回 [ESC]", "back_prev", primary=True)

    # ------------------------------------------------------------------
    # PAUSE OVERLAY
    # ------------------------------------------------------------------
    def _render_pause_overlay(
        self, screen: pygame.Surface, sound_enabled: bool, game_mode: GameMode = GameMode.DUEL_1V1
    ) -> None:
        if self._dim_cache is None:
            self._dim_cache = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT), pygame.SRCALPHA)
            self._dim_cache.fill((10, 12, 18, 165))
        screen.blit(self._dim_cache, (0, 0))
        box = pygame.Rect(0, 0, 396, 422)
        box.center = (WINDOW_WIDTH // 2, WINDOW_HEIGHT // 2)
        self._draw_glass_panel(screen, box, alpha=232)

        title_map = {
            GameMode.SHOWDOWN_PVE: "闯 关 暂 歇",
            GameMode.DOJO_TUTORIAL: "试 招 暂 歇",
            GameMode.DUEL_1V1: "论 剑 暂 歇",
        }
        resume_map = {
            GameMode.SHOWDOWN_PVE: "继续闯关 [ESC]",
            GameMode.DOJO_TUTORIAL: "继续试招 [ESC]",
            GameMode.DUEL_1V1: "继续论剑 [ESC]",
        }
        restart_lbl = "重新挑战本关 [R]" if game_mode == GameMode.SHOWDOWN_PVE else "重新开始本局 [R]"
        self._draw_text(screen, title_map.get(game_mode, "论 剑 暂 歇"), 38, C["ink_dark"], (box.centerx, box.y + 44), "center", "brush", True)
        pygame.draw.line(screen, C["ink_light"], (box.x + 42, box.y + 82), (box.right - 42, box.y + 82), 1)

        items = (
            (resume_map.get(game_mode, "继续论剑 [ESC]"), "resume", True),
            (restart_lbl, "restart", False),
            ("查看剑谱出招表", "open_codex", False),
            (f"音效：{'开启' if sound_enabled else '已静音'}（点击切换）", "toggle_mute", False),
            ("返回主界面 [M]", "back_menu", False),
        )
        for idx, (lab, act, pri) in enumerate(items):
            r = pygame.Rect(box.x + 52, box.y + 104 + idx * 58, box.w - 104, 44)
            self._reg_btn(screen, r, lab, act, primary=pri, font_size=15)

    # ------------------------------------------------------------------
    # SOULJADE PICK (dark lacquered relic talismans!)
    # ------------------------------------------------------------------
    def _render_souljade_pick(
        self,
        screen: pygame.Surface,
        choices: Sequence[SouljadeSpec],
        cleared_title: str,
        next_title: str,
        owned_jades: Sequence[str],
        boss_adapt_label: str = "",
    ) -> None:
        screen.blit(self._get_sub_bg(), (0, 0))
        self._draw_ambient_fx(screen)
        self._draw_text(screen, f"破 关 功 成  ·  {cleared_title}", 42, C["ink_dark"], (WINDOW_WIDTH // 2, 66), "center", "brush", True)
        self._draw_text(
            screen,
            f"择一魂玉淬炼太刀，随后登楼迎战：{next_title}",
            16, C["ink_mid"], (WINDOW_WIDTH // 2, 114), "center", "ui", True,
        )
        if boss_adapt_label:
            btxt = f"下关首领已研读本局录像 · {boss_adapt_label}"
            bw = min(980, get_font(13, "ui", True).size(btxt)[0] + 36)
            br = pygame.Rect(WINDOW_WIDTH // 2 - bw // 2, 139, bw, 28)
            pygame.draw.rect(screen, (62, 24, 24), br, border_radius=3)
            pygame.draw.rect(screen, C["vermilion"], br, 1, border_radius=3)
            self._draw_text(screen, btxt, 13, (252, 210, 198), br.center, "center", "ui", True)

        rarity_col = {"金": C["blue_tier2"], "靛": C["blue_focus"], "青": C["heal_jade"], "赤": C["red_parry"]}
        cw, ch, gap = 330, 360, 32
        sx = (WINDOW_WIDTH - (len(choices) * cw + max(0, len(choices) - 1) * gap)) // 2
        cy = 188
        for idx, jade in enumerate(choices):
            r = pygame.Rect(sx + idx * (cw + gap), cy, cw, ch)
            self._buttons.append((r, "pick_souljade", {"jade_id": jade.jade_id}))
            hover = r.collidepoint(self._mouse_pos)
            dr = r.move(0, -10 if hover else 0)
            rc = rarity_col.get(jade.rarity, C["ink_dark"])
            self._draw_glass_panel(screen, dr, alpha=230 if hover else 206)
            if hover:
                pygame.draw.rect(screen, rc, dr, 2, border_radius=4)

            mc = (dr.centerx, dr.y + 76)
            # Soft rarity halo
            halo = pygame.Surface((116, 116), pygame.SRCALPHA)
            pygame.draw.circle(halo, (*rc, 55 if hover else 32), (58, 58), 54)
            pygame.draw.circle(halo, (*rc, 220), (58, 58), 38)
            pygame.draw.circle(halo, (18, 20, 26, 220), (58, 58), 32, 2)
            screen.blit(halo, (mc[0] - 58, mc[1] - 58))
            self._draw_text(screen, jade.rarity, 34, (18, 20, 24), mc, "center", "brush", True)

            self._draw_text(screen, jade.name, 28, C["ink_dark"], (dr.centerx, dr.y + 146), "center", "brush", True)
            self._draw_text(screen, jade.summary, 15, rc, (dr.centerx, dr.y + 182), "center", "ui", True)
            pygame.draw.line(screen, C["ink_light"], (dr.x + 28, dr.y + 206), (dr.right - 28, dr.y + 206), 1)
            yy = dr.y + 222
            for ln in self._wrap_text(jade.detail, 14, dr.w - 52, "ui", 4):
                self._draw_text(screen, ln, 14, C["ink_mid"], (dr.x + 26, yy), "topleft")
                yy += 22

            cta = pygame.Rect(dr.x + 36, dr.bottom - 56, dr.w - 72, 38)
            pygame.draw.rect(screen, C["vermilion"] if hover else (38, 42, 54), cta, border_radius=3)
            pygame.draw.rect(screen, rc if hover else C["ink_light"], cta, 1, border_radius=3)
            self._draw_text(screen, f"装备魂玉  [按键 {idx + 1}]", 15, (252, 246, 236) if hover else C["ink_dark"], cta.center, "center", "ui", True)

        if owned_jades:
            names = " · ".join(j.name for j in SOULJADE_CATALOG if j.jade_id in owned_jades)
            self._draw_text(screen, f"已装备魂玉：{names}", 14, C["ochre_gold"], (WINDOW_WIDTH // 2, 590), "center", "ui", True)
        self._reg_btn(screen, pygame.Rect(WINDOW_WIDTH // 2 - 104, 628, 208, 40), "放弃并返回主页", "back_menu")
