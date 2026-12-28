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
from blade_mind.client.renderer import draw_hero_portrait, get_font, wrap_cjk_text
from blade_mind.core.config import COLOR_PALETTE, WINDOW_HEIGHT, WINDOW_WIDTH, resolve_project_path
from blade_mind.core.heroes import DEFAULT_HERO_ID, HERO_CATALOG, get_hero_spec
from blade_mind.core.types import AIMode, GameMode, ScreenState, SouljadeSpec
from blade_mind.core.weapons import (
    DEFAULT_WEAPON_ID,
    RARITY_CATALOG,
    WEAPON_CATALOG,
    get_rarity_spec,
    get_weapon_display_name,
    get_weapon_spec,
)
from blade_mind.core.world_map import FLOOR_LAYOUTS, NUM_FLOORS
from blade_mind.engine.showdown import SHOWDOWN_STAGES, SOULJADE_CATALOG, ShowdownCampaign
from blade_mind.engine.tower import PlayerInventory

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
        self._glass_cache: Dict[Tuple[int, int, int], pygame.Surface] = {}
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

        # Pre-match Duel Setup & Hero/Weapon selection state
        self.setup_ai_mode: AIMode = AIMode.FAIR_200MS_PPO
        self.setup_floor: int = 0
        self.setup_debug: bool = False  # Default clean fullscreen combat!
        self.setup_dda: bool = True
        self.setup_spectator: bool = False
        self.setup_hero_id: str = DEFAULT_HERO_ID
        self.setup_weapon_id: str = DEFAULT_WEAPON_ID
        self.selected_stage_idx: int = 0

        # Anti-misclick lock timer upon entering SOULJADE_PICK
        self._souljade_lock_ticks: int = 0
        self._souljade_lock_total: int = 42

        # Settings configuration state
        self.volume: float = 0.80
        self.auto_aim: bool = True
        self.default_slowmo: bool = False

        self._buttons: List[Tuple[pygame.Rect, str, Dict[str, Any]]] = []

    def begin_souljade_pick(self, lock_ticks: int = 42) -> None:
        """Start anti-misclick grace lock when opening the post-stage Souljade screen."""
        self._souljade_lock_total = max(1, int(lock_ticks))
        self._souljade_lock_ticks = max(0, int(lock_ticks))

    @property
    def souljade_locked(self) -> bool:
        return self._souljade_lock_ticks > 0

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
        key = (rect.w, rect.h, int(alpha))
        panel = self._glass_cache.get(key)
        if panel is None:
            if len(self._glass_cache) > 64:
                self._glass_cache.clear()
            panel = pygame.Surface(rect.size, pygame.SRCALPHA)
            pygame.draw.rect(panel, (15, 18, 25, alpha), panel.get_rect(), border_radius=4)
            pygame.draw.rect(panel, (92, 96, 108, 175), panel.get_rect(), 1, border_radius=4)
            pygame.draw.rect(panel, (50, 54, 66, 95), panel.get_rect().inflate(-10, -10), 1, border_radius=2)
            self._glass_cache[key] = panel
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
                        if state == ScreenState.SOULJADE_PICK and act == "pick_souljade" and self._souljade_lock_ticks > 0:
                            return MenuAction("none")
                        return self._apply_internal_or_emit(act, payload)
            if ev.type == pygame.KEYDOWN:
                k = resolve_key_with_scancode(ev)
                if state == ScreenState.MAIN_MENU:
                    if k == pygame.K_1:
                        return MenuAction("open_showdown_hub")
                    if k == pygame.K_2:
                        return MenuAction("open_duel_setup")
                    if k == pygame.K_3:
                        return MenuAction("start_dojo")
                    if k == pygame.K_ESCAPE:
                        return MenuAction("quit")
                elif state == ScreenState.SHOWDOWN_HUB:
                    if k == pygame.K_RETURN:
                        return MenuAction("open_showdown_prep", {"stage_idx": -1})
                    if k == pygame.K_ESCAPE:
                        return MenuAction("back_menu")
                elif state == ScreenState.SHOWDOWN_PREP:
                    if k == pygame.K_RETURN:
                        return MenuAction("launch_showdown_stage", {"stage_idx": self.selected_stage_idx})
                    if k == pygame.K_ESCAPE:
                        return MenuAction("open_showdown_hub")
                elif state == ScreenState.DUEL_SETUP:
                    if k == pygame.K_RETURN:
                        return self._emit_start_duel()
                    if k == pygame.K_ESCAPE:
                        return MenuAction("back_menu")
                elif state in (ScreenState.CODEX, ScreenState.SETTINGS):
                    if k == pygame.K_ESCAPE:
                        return MenuAction("back_prev")
                elif state == ScreenState.BACKPACK:
                    if k in (pygame.K_TAB, pygame.K_ESCAPE):
                        return MenuAction("resume")
                elif state == ScreenState.PAUSE:
                    if k == pygame.K_ESCAPE:
                        return MenuAction("resume")
                    if k == pygame.K_r:
                        return MenuAction("restart")
                    if k == pygame.K_m:
                        return MenuAction("back_menu")
                elif state == ScreenState.SOULJADE_PICK:
                    if self._souljade_lock_ticks > 0:
                        return MenuAction("none")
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
                "hero_id": self.setup_hero_id,
                "weapon_id": self.setup_weapon_id,
            },
        )

    def _apply_internal_or_emit(self, act: str, payload: Dict[str, Any]) -> MenuAction:
        if act == "setup_ai":
            self.setup_ai_mode = payload["mode"]
            return MenuAction("ui_click")
        if act == "setup_floor":
            self.setup_floor = int(payload["floor"])
            return MenuAction("ui_click")
        if act == "setup_hero":
            self.setup_hero_id = str(payload["hero_id"])
            return MenuAction("select_hero", {"hero_id": self.setup_hero_id})
        if act == "setup_weapon":
            self.setup_weapon_id = str(payload["weapon_id"])
            return MenuAction("select_weapon", {"weapon_id": self.setup_weapon_id})
        if act == "noop_locked":
            return MenuAction("none")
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
        showdown_campaign: Optional[ShowdownCampaign] = None,
        selected_hero_id: str = DEFAULT_HERO_ID,
        selected_weapon_id: str = DEFAULT_WEAPON_ID,
        xp_gained: int = 0,
        leveled_up: int = 0,
        inventory: Optional[PlayerInventory] = None,
        heal_charges: int = 0,
        grapple_charges: int = 0,
        tower_floor: int = 1,
    ) -> None:
        self._frame += 1
        self._buttons = []
        if state == ScreenState.SOULJADE_PICK and self._souljade_lock_ticks > 0:
            self._souljade_lock_ticks -= 1
        if state == ScreenState.MAIN_MENU:
            self._render_main_menu(screen)
        elif state == ScreenState.SHOWDOWN_HUB:
            self._render_showdown_hub(screen, showdown_campaign, selected_hero_id, selected_weapon_id)
        elif state == ScreenState.SHOWDOWN_PREP:
            self._render_showdown_prep(screen, showdown_campaign, selected_hero_id, selected_weapon_id)
        elif state == ScreenState.DUEL_SETUP:
            self._render_duel_setup(screen)
        elif state == ScreenState.CODEX:
            self._render_codex(screen)
        elif state == ScreenState.SETTINGS:
            self._render_settings(screen)
        elif state == ScreenState.PAUSE:
            self._render_pause_overlay(screen, sound_enabled=sound_enabled, game_mode=game_mode)
        elif state == ScreenState.BACKPACK:
            self._render_backpack(screen, inventory, owned_jades, heal_charges=heal_charges, grapple_charges=grapple_charges, tower_floor=tower_floor)
        elif state == ScreenState.SOULJADE_PICK:
            self._render_souljade_pick(
                screen, souljade_choices, cleared_stage_title, next_stage_title, owned_jades,
                boss_adapt_label, xp_gained=xp_gained, leveled_up=leveled_up,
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
            screen, "三 英 雄 · 横刀 / 长枪 / 拳刃   ·   200ms 公 平 博 弈", 14, (206, 198, 184), (x0 + 2, 216), "topleft", "ui", True
        )

        # Primary unboxed calligraphy menu items
        primary_items = (
            ("无尽征神塔", "八境轮回 · 掉落背包 · 首领针对", "1", "open_showdown_hub"),
            ("论剑台", "三档 AI 对照 · 八大地图", "2", "open_duel_setup"),
            ("武道试招", "自由木桩 · 四步教学", "3", "start_dojo"),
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
            "WASD 走位 · 左键/右键 攻防 · Shift/空格 闪避 · Q+左键 飞索钩地 · E 交互拾取 · Tab 背包 · 1/2 切兵 · 4 凝血",
            11, (152, 146, 136), (x0, WINDOW_HEIGHT - 34), "topleft", "ui", False,
        )
        self._draw_text(
            screen,
            "BLADE-MIND v4.0",
            12, (118, 114, 108), (WINDOW_WIDTH - 28, WINDOW_HEIGHT - 34), "topright", "ui", True,
        )

    # ------------------------------------------------------------------
    # SHOWDOWN STEP 1: STAGE SELECT (2x3 Spacious Sunset Pavilion Grid)
    # ------------------------------------------------------------------
    def _draw_showdown_header(self, screen: pygame.Surface, title: str, camp: ShowdownCampaign) -> None:
        self._draw_text(screen, title, 36, C["ink_dark"], (54, 24), "topleft", "brush", True)
        lv_r = pygame.Rect(WINDOW_WIDTH - 404, 24, 350, 48)
        pygame.draw.rect(screen, (18, 22, 30), lv_r, border_radius=4)
        pygame.draw.rect(screen, C["ochre_gold"], lv_r, 1, border_radius=4)
        self._draw_text(screen, f"Lv.{camp.player_level}", 22, C["blue_tier2"], (lv_r.x + 14, lv_r.centery), "midleft", "brush", True)
        xp_f = camp.player_xp / max(1, camp.next_level_xp)
        bar = pygame.Rect(lv_r.x + 76, lv_r.y + 12, 166, 10)
        pygame.draw.rect(screen, (28, 32, 42), bar, border_radius=5)
        if xp_f > 0:
            pygame.draw.rect(screen, C["ochre_gold"], (bar.x, bar.y, int(bar.w * min(1.0, xp_f)), bar.h), border_radius=5)
        pygame.draw.rect(screen, (108, 102, 86), bar, 1, border_radius=5)
        atk_pct = int(round((camp.player_level_dmg_mult - 1.0) * 100))
        self._draw_text(
            screen, f"HP {int(camp.player_level_max_hp)} · 攻 +{atk_pct}% · 魂玉 {len(camp.owned_jades)}/{len(SOULJADE_CATALOG)}",
            11, C["ink_dark"], (lv_r.x + 76, lv_r.y + 34), "midleft", "ui", True,
        )
        self._draw_text(screen, f"{camp.player_xp}/{camp.next_level_xp} XP", 11, C["ink_mid"], (lv_r.right - 12, lv_r.y + 17), "midright", "ui", True)
        pygame.draw.line(screen, C["ink_light"], (52, 82), (WINDOW_WIDTH - 52, 82), 1)

    def _render_showdown_hub(
        self,
        screen: pygame.Surface,
        camp: Optional[ShowdownCampaign],
        sel_hero: str,
        sel_weapon: str,
    ) -> None:
        screen.blit(self._get_sub_bg(), (0, 0))
        self._draw_ambient_fx(screen)
        if camp is None:
            camp = ShowdownCampaign()

        self._draw_showdown_header(screen, "征 神 之 路  ·  择 关 登 阁", camp)
        self._draw_text(
            screen,
            "第一步：先选择挑战关卡，进入战前整备再择英雄与神兵（已解锁关卡可反复重刷升级）",
            14, C["ochre_gold"], (54, 96), "topleft", "ui", True,
        )

        # Spacious 2x3 Stage Grid
        cols, cw, ch, gx, gy = 3, 376, 198, 24, 22
        x0 = (WINDOW_WIDTH - (cols * cw + (cols - 1) * gx)) // 2
        y0 = 132
        for idx, st in enumerate(SHOWDOWN_STAGES):
            row, col = divmod(idx, cols)
            r = pygame.Rect(x0 + col * (cw + gx), y0 + row * (ch + gy), cw, ch)
            status, gap, _p1m, _bm = camp.check_stage_access(idx)
            playable = status in ("ok", "suppressed")
            hov = r.collidepoint(self._mouse_pos) and playable
            self._buttons.append((r, "open_showdown_prep" if playable else "noop_locked", {"stage_idx": idx}))
            is_cur = idx == self.selected_stage_idx
            self._draw_glass_panel(screen, r, alpha=232 if hov else (210 if playable else 138))
            if status == "ok":
                b_col, s_txt = C["hp_green"], f"推荐 Lv.{st.req_level} · 可迎战"
            elif status == "suppressed":
                b_col, s_txt = C["dodge_gold"], f"越级 -{gap}级 · 软压制"
            elif status == "hard_locked":
                b_col, s_txt = C["red_parry"], f"等级锁 · 需 Lv.{max(1, st.req_level - 5)}"
            else:
                b_col, s_txt = (128, 108, 92), f"未解锁 · 先破第 {idx} 关"
            if hov or (is_cur and playable):
                pygame.draw.rect(screen, b_col, r, 2 if hov else 1, border_radius=4)

            bh = get_hero_spec(st.boss_hero_id)
            bw = get_weapon_spec(st.boss_weapon_id)
            draw_hero_portrait(screen, st.boss_hero_id, (r.x + 52, r.y + 56), size=62, ring_color=b_col if playable else (88, 76, 68))
            self._draw_text(
                screen, f"第 {st.stage_index} 关 · {st.boss_name}",
                22, C["ink_dark"] if playable else (136, 130, 126), (r.x + 96, r.y + 22), "topleft", "brush", True,
            )
            self._draw_text(
                screen, f"{FLOOR_LAYOUTS[st.floor_id].name_cn}",
                12, b_col if playable else (112, 104, 98), (r.x + 96, r.y + 54), "topleft", "ui", True,
            )
            self._draw_text(
                screen, f"{bh.name} · {bw.name} · HP {int(st.boss_hp)} · 罡 {int(st.boss_aegis)}",
                11, C["ink_mid"] if playable else (106, 100, 96), (r.x + 96, r.y + 74), "topleft", "ui",
            )
            pygame.draw.line(screen, (62, 66, 80), (r.x + 18, r.y + 102), (r.right - 18, r.y + 102), 1)
            intro_lns = self._wrap_text(st.intro_line, 12, r.w - 36, "ui", 2)
            for li, ln in enumerate(intro_lns):
                self._draw_text(screen, ln, 12, C["ink_mid"] if playable else (108, 102, 98), (r.x + 18, r.y + 114 + li * 18), "topleft", "ui")

            badge = pygame.Rect(r.x + 18, r.bottom - 38, 152, 24)
            pygame.draw.rect(screen, (24, 26, 34), badge, border_radius=3)
            pygame.draw.rect(screen, b_col, badge, 1, border_radius=3)
            self._draw_text(screen, s_txt, 11, b_col, badge.center, "center", "ui", True)
            if playable:
                self._draw_text(screen, "进入整备 →", 12, (246, 206, 152) if hov else C["ink_dark"], (r.right - 18, r.bottom - 26), "midright", "ui", True)

        # Cross-stage boss scouting note + owned Souljades summary
        jade_names = " · ".join(j.name for j in SOULJADE_CATALOG if j.jade_id in camp.owned_jades)
        jade_line = (
            f"已集魂玉({len(camp.owned_jades)}/{len(SOULJADE_CATALOG)})：{jade_names}"
            if jade_names
            else f"已集魂玉(0/{len(SOULJADE_CATALOG)})：通关任意关随机三选一（全模式共 9 颗不重复）"
        )
        if camp.habit_profile.rounds_observed > 0:
            note = self._wrap_text(
                f"首领研读({camp.habit_profile.rounds_observed}局)：{camp.habit_profile.get_adaptation_summary()}  |  {jade_line}",
                11, WINDOW_WIDTH - 104, "ui", 1,
            )[0]
            self._draw_text(screen, note, 11, (246, 166, 148), (52, 588), "topleft", "ui", True)
        else:
            self._draw_text(screen, jade_line, 11, C["ochre_gold"], (52, 588), "topleft", "ui", True)

        self._reg_btn(screen, pygame.Rect(52, 634, 196, 46), "返回主页 [ESC]", "back_menu", font_size=15)
        self._reg_btn(screen, pygame.Rect(WINDOW_WIDTH // 2 - 148, 634, 296, 46), "进入无尽征神塔（八境爬塔）", "start_tower", {"floor": 1}, primary=True, font_size=16)
        sel_cur = max(0, min(len(SHOWDOWN_STAGES) - 1, self.selected_stage_idx))
        btn_lbl = f"剧情第 {sel_cur + 1} 关整备 [Enter]" if camp.can_enter_stage(sel_cur) else "进入当前关整备 [Enter]"
        self._reg_btn(screen, pygame.Rect(WINDOW_WIDTH - 296, 634, 244, 46), btn_lbl, "open_showdown_prep", {"stage_idx": -1}, font_size=15)

    # ------------------------------------------------------------------
    # SHOWDOWN STEP 2: STAGE PREP (Boss Briefing + Hero & Weapon Cards!)
    # ------------------------------------------------------------------
    def _render_showdown_prep(
        self,
        screen: pygame.Surface,
        camp: Optional[ShowdownCampaign],
        sel_hero: str,
        sel_weapon: str,
    ) -> None:
        screen.blit(self._get_sub_bg(), (0, 0))
        self._draw_ambient_fx(screen)
        if camp is None:
            camp = ShowdownCampaign()

        s_idx = max(0, min(len(SHOWDOWN_STAGES) - 1, self.selected_stage_idx))
        st = SHOWDOWN_STAGES[s_idx]
        status, gap, _p1m, _bm = camp.check_stage_access(s_idx)
        bh = get_hero_spec(st.boss_hero_id)
        bw = get_weapon_spec(st.boss_weapon_id)

        self._draw_showdown_header(screen, f"战 前 整 备  ·  第 {st.stage_index} 关 {st.boss_name}", camp)

        # Top Boss Briefing Banner
        brief = pygame.Rect(52, 98, WINDOW_WIDTH - 104, 88)
        self._draw_glass_panel(screen, brief, alpha=216)
        b_col = C["dodge_gold"] if status == "suppressed" else (C["hp_green"] if status == "ok" else C["red_parry"])
        draw_hero_portrait(screen, st.boss_hero_id, (brief.x + 48, brief.centery), size=58, ring_color=b_col)
        self._draw_text(screen, f"迎战首领：{st.boss_name}（{bh.name} · {bw.name}）", 20, C["ink_dark"], (brief.x + 92, brief.y + 18), "topleft", "brush", True)
        self._draw_text(screen, f"{FLOOR_LAYOUTS[st.floor_id].name_cn} · 气血 {int(st.boss_hp)} · 罡气 {int(st.boss_aegis)} · 推荐 Lv.{st.req_level}", 12, b_col, (brief.x + 92, brief.y + 46), "topleft", "ui", True)
        self._draw_text(screen, st.intro_line, 12, C["ink_mid"], (brief.x + 92, brief.y + 64), "topleft", "ui")
        if status == "suppressed":
            wb = pygame.Rect(brief.right - 208, brief.y + 18, 190, 26)
            pygame.draw.rect(screen, (96, 26, 24), wb, border_radius=3)
            pygame.draw.rect(screen, C["dodge_gold"], wb, 1, border_radius=3)
            self._draw_text(screen, f"越级 -{gap} 级 · 存在等级压制", 11, C["blue_tier2"], wb.center, "center", "ui", True)
        if camp.habit_profile.rounds_observed > 0:
            self._draw_text(screen, f"首领习战：{camp.habit_profile.get_adaptation_summary()}", 11, (246, 166, 148), (brief.right - 18, brief.bottom - 20), "midright", "ui", True)

        # Two Spacious Columns: Heroes (left) & Weapons (right)
        col_w = 572
        lx, rx = 52, WINDOW_WIDTH - 52 - col_w
        self._draw_text(screen, "一、择一英雄（独立 F / V 机制）", 15, C["ochre_gold"], (lx, 202), "topleft", "ui", True)
        hy = 230
        for hs in HERO_CATALOG:
            r = pygame.Rect(lx, hy, col_w, 114)
            sel = hs.hero_id == sel_hero
            hov = r.collidepoint(self._mouse_pos)
            self._buttons.append((r, "select_hero", {"hero_id": hs.hero_id}))
            self._draw_glass_panel(screen, r, alpha=234 if sel else (210 if hov else 188))
            if sel or hov:
                pygame.draw.rect(screen, hs.accent_color if sel else C["ink_light"], r, 2 if sel else 1, border_radius=4)
            draw_hero_portrait(screen, hs.hero_id, (r.x + 48, r.centery), size=62, ring_color=hs.accent_color)
            self._draw_text(screen, hs.name, 26, C["ink_dark"], (r.x + 92, r.y + 12), "topleft", "brush", True)
            self._draw_text(screen, hs.role, 12, hs.accent_color, (r.x + 186, r.y + 20), "topleft", "ui", True)
            f_ln = self._wrap_text(f"F {hs.f_name}：{hs.f_desc}", 11, r.w - 114, "ui", 1)[0]
            v_ln = self._wrap_text(f"V {hs.v_name}：{hs.v_desc}", 11, r.w - 114, "ui", 1)[0]
            self._draw_text(screen, f_ln, 11, C["ink_dark"], (r.x + 92, r.y + 52), "topleft", "ui")
            self._draw_text(screen, v_ln, 11, C["ink_mid"], (r.x + 92, r.y + 76), "topleft", "ui")
            if sel:
                tag = pygame.Rect(r.right - 56, r.y + 12, 44, 20)
                pygame.draw.rect(screen, hs.accent_color, tag, border_radius=3)
                self._draw_text(screen, "已选", 11, (14, 16, 22), tag.center, "center", "ui", True)
            hy += 126

        self._draw_text(screen, "二、择一中式神兵（复刻永劫机制）", 15, C["ochre_gold"], (rx, 202), "topleft", "ui", True)
        wy = 230
        stats_map = {
            "hengdao": (0.68, 0.72, 0.68),
            "spear": (0.98, 0.56, 0.94),
            "fist_blade": (0.48, 0.98, 0.72),
        }
        for ws in WEAPON_CATALOG:
            r = pygame.Rect(rx, wy, col_w, 114)
            sel = ws.weapon_id == sel_weapon
            hov = r.collidepoint(self._mouse_pos)
            self._buttons.append((r, "select_weapon", {"weapon_id": ws.weapon_id}))
            self._draw_glass_panel(screen, r, alpha=234 if sel else (210 if hov else 188))
            if sel or hov:
                pygame.draw.rect(screen, ws.accent if sel else C["ink_light"], r, 2 if sel else 1, border_radius=4)
            em = pygame.Rect(r.x + 18, r.y + 24, 62, 62)
            pygame.draw.rect(screen, (32, 36, 48), em, border_radius=4)
            pygame.draw.rect(screen, ws.accent, em, 2, border_radius=4)
            self._draw_text(screen, ws.short_tag, 32, ws.accent, em.center, "center", "brush", True)
            self._draw_text(screen, ws.name, 26, C["ink_dark"], (r.x + 96, r.y + 12), "topleft", "brush", True)
            self._draw_text(screen, f"特性 · {ws.trait_name}", 12, ws.accent, (r.x + 186, r.y + 20), "topleft", "ui", True)
            for li, ln in enumerate(self._wrap_text(ws.trait_desc, 11, r.w - 116, "ui", 2)):
                self._draw_text(screen, ln, 11, C["ink_mid"], (r.x + 96, r.y + 48 + li * 16), "topleft", "ui")
            rng_v, spd_v, aeg_v = stats_map.get(ws.weapon_id, (0.7, 0.7, 0.7))
            for k, (sn, sv) in enumerate((("射程", rng_v), ("攻速", spd_v), ("破罡", aeg_v))):
                bx = r.x + 96 + k * 148
                self._draw_text(screen, sn, 10, C["ink_mid"], (bx, r.y + 88), "topleft", "ui")
                br = pygame.Rect(bx + 30, r.y + 92, 96, 7)
                pygame.draw.rect(screen, (28, 32, 42), br, border_radius=3)
                pygame.draw.rect(screen, ws.accent, (br.x, br.y, int(br.w * sv), br.h), border_radius=3)
            if sel:
                tag = pygame.Rect(r.right - 56, r.y + 12, 44, 20)
                pygame.draw.rect(screen, ws.accent, tag, border_radius=3)
                self._draw_text(screen, "已选", 11, (14, 16, 22), tag.center, "center", "ui", True)
            wy += 126

        jade_names = " · ".join(j.name for j in SOULJADE_CATALOG if j.jade_id in camp.owned_jades)
        jline = f"已装备魂玉({len(camp.owned_jades)}/{len(SOULJADE_CATALOG)})：{jade_names or '暂无（破关后三选一获取）'}"
        self._draw_text(screen, jline, 12, C["ochre_gold"], (52, 608), "topleft", "ui", True)

        self._reg_btn(screen, pygame.Rect(52, 636, 196, 46), "← 返回选关 [ESC]", "open_showdown_hub", font_size=15)
        self._reg_btn(
            screen, pygame.Rect(WINDOW_WIDTH - 280, 636, 228, 46),
            f"踏入第 {st.stage_index} 关 [Enter]", "launch_showdown_stage", {"stage_idx": s_idx},
            primary=True, font_size=16,
        )

    # ------------------------------------------------------------------
    # DUEL SETUP (dark obsidian glass over atmospheric key art)
    # ------------------------------------------------------------------
    def _render_duel_setup(self, screen: pygame.Surface) -> None:
        screen.blit(self._get_sub_bg(), (0, 0))
        self._draw_ambient_fx(screen)

        card = pygame.Rect(0, 0, 996, 628)
        card.center = (WINDOW_WIDTH // 2, WINDOW_HEIGHT // 2)
        self._draw_glass_panel(screen, card)

        self._draw_text(screen, "论 剑 台  ·  1v1 备 战", 40, C["ink_dark"], (card.centerx, card.y + 38), "center", "brush", True)
        pygame.draw.line(screen, C["ink_light"], (card.x + 52, card.y + 72), (card.right - 52, card.y + 72), 1)

        lx = card.x + 52
        col_w = card.w - 104

        # Hero & Weapon quick picker row!
        self._draw_text(screen, "一、出战英雄与中式神兵", 15, C["ochre_gold"], (lx, card.y + 84), "topleft", "ui", True)
        half_w = (col_w - 28) // 2
        hb_w = (half_w - 16) // 3
        for idx, hs in enumerate(HERO_CATALOG):
            r = pygame.Rect(lx + idx * (hb_w + 8), card.y + 110, hb_w, 42)
            self._reg_btn(screen, r, f"{hs.name}", "setup_hero", {"hero_id": hs.hero_id}, selected=(self.setup_hero_id == hs.hero_id), accent=hs.accent_color, font_size=14)
        wx0 = lx + half_w + 28
        for idx, ws in enumerate(WEAPON_CATALOG):
            r = pygame.Rect(wx0 + idx * (hb_w + 8), card.y + 110, hb_w, 42)
            self._reg_btn(screen, r, f"{ws.name}·{ws.trait_name[:2]}", "setup_weapon", {"weapon_id": ws.weapon_id}, selected=(self.setup_weapon_id == ws.weapon_id), accent=ws.accent, font_size=13)

        self._draw_text(screen, "二、对弈 AI 档位（实战按 1 / 2 / 3 实时切换）", 15, C["ochre_gold"], (lx, card.y + 166), "topleft", "ui", True)
        ai_opts = (
            (AIMode.RULE_FSM, "1  传统规则 FSM (200ms)"),
            (AIMode.CHEAT_0MS, "2  0ms 读指令作弊 AI"),
            (AIMode.FAIR_200MS_PPO, "3  200ms 公平深度 AI (PPO+GRU)"),
        )
        bw = (col_w - 32) // 3
        for idx, (mode, lab) in enumerate(ai_opts):
            r = pygame.Rect(lx + idx * (bw + 16), card.y + 194, bw, 44)
            acc = C["vermilion"] if mode == AIMode.CHEAT_0MS else C["indigo"]
            self._reg_btn(screen, r, lab, "setup_ai", {"mode": mode}, selected=(self.setup_ai_mode == mode), accent=acc, font_size=14)

        self._draw_text(screen, "三、开局楼层（论剑台六层全解锁，可跨层追击）", 15, C["ochre_gold"], (lx, card.y + 254), "topleft", "ui", True)
        cols = 3
        fbw = (col_w - (cols - 1) * 16) // cols
        for fid in range(NUM_FLOORS):
            row, col = divmod(fid, cols)
            r = pygame.Rect(lx + col * (fbw + 16), card.y + 282 + row * 48, fbw, 40)
            self._reg_btn(screen, r, FLOOR_LAYOUTS[fid].name_cn, "setup_floor", {"floor": fid}, selected=(self.setup_floor == fid), font_size=14)

        self._draw_text(screen, "四、演示与辅助（默认全屏纯净战斗，F2 随时展开 AI 抽屉）", 15, C["ochre_gold"], (lx, card.y + 390), "topleft", "ui", True)
        toggles = (
            ("debug", f"F2 透视抽屉与延迟虚影：{'开' if self.setup_debug else '关'}"),
            ("dda", f"F4 DDA 心流调难：{'开' if self.setup_dda else '关'}"),
            ("spectator", f"F1 AI vs AI 观战：{'开' if self.setup_spectator else '关'}"),
        )
        for idx, (k, lab) in enumerate(toggles):
            on = getattr(self, f"setup_{k}")
            r = pygame.Rect(lx + idx * (bw + 16), card.y + 418, bw, 40)
            self._reg_btn(screen, r, lab, "setup_toggle", {"key": k}, selected=on, accent=C["indigo"], font_size=13)

        note = pygame.Rect(lx, card.y + 474, col_w, 50)
        pygame.draw.rect(screen, (38, 28, 30), note, border_radius=3)
        pygame.draw.rect(screen, C["vermilion"], (note.x, note.y, 4, note.h), border_radius=1)
        self._draw_text(
            screen,
            "公平定理：全部三把神兵蓝霸体前摇 ≤15 帧(250ms) < 200ms 延迟 + 4 帧红振前摇(267ms)",
            14, C["ink_dark"], (note.centerx, note.y + 16), "center", "ui", True,
        )
        self._draw_text(
            screen,
            "0ms 作弊 AI 必振且无法被骗；200ms 公平 AI 必须预判节奏，会被「蓄转闪 / 闯步」真实骗振",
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

        self._draw_text(surf, "英 雄 神 兵 图 鉴  ·  核心机制与九大魂玉", 36, C["ink_dark"], (card.centerx, card.y + 38), "center", "brush", True)
        pygame.draw.line(surf, C["ink_light"], (card.x + 48, card.y + 72), (card.right - 48, card.y + 72), 1)

        lx = card.x + 46
        self._draw_text(surf, "一、中式三神兵与三英雄", 17, C["vermilion"], (lx, card.y + 88), "topleft", "ui", True)
        rules = [
            ("横刀（曲步）", "直刃中式唐刀，均衡流畅，蓝蓄释放带「曲步」滑步追身。"),
            ("长枪（哪吒闹海 / 横扫千军）", "超远窄弧压制，蓄 1.0 破罡突刺，蓄 2.0 大弧击飞。"),
            ("拳刃（闯步）", "蓄力或白刀期间按方向+空格触发「闯步」，滑步且保留蓄力层数！"),
            ("宁红夜 · 昆仑诀 / 赤练无明", "F 挥赤紫掌波沉默 3.5s；V 阴神之眼锁链红线，未躲柱断线则引爆 1.8s 眩晕。"),
            ("季沧海 · 燎原劲 / 迅烈如火", "F 发射巨焰火球轰击灼烧 4.5s；V 火神移速+32%、F CD 缩至 1.8s 连发。"),
            ("顾清寒 · 冰心诀 / 冰寒飞影", "F 六棱玄冰护茧 1.2s 免伤回血净化；V 获 2 次飞影剑疾冲冻结敌方 1.4s。"),
            ("楼层渐进解锁与等级压制", "征神按关解锁楼层（未破关不可进高层）；落后 1-5 级软压制，>5 级硬锁需重刷升级。"),
            ("公平定理（200ms 延迟隔离）", "三神兵蓝霸体前摇均 ≤15 帧，AI 严守人类级反应延迟，拒绝读指令作弊。"),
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
        self._draw_text(screen, "主音量（32 项程序化兵刃/振刀/闯步音效）", 16, C["ink_dark"], (lx, card.y + 114), "topleft", "ui", True)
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
    # BACKPACK OVERLAY (Official Naraka [Tab] Inventory: 2 Weapon Slots + Bag!)
    # ------------------------------------------------------------------
    def _render_backpack(
        self,
        screen: pygame.Surface,
        inv: Optional[PlayerInventory],
        owned_jades: Sequence[str],
        heal_charges: int = 0,
        grapple_charges: int = 0,
        tower_floor: int = 1,
    ) -> None:
        if self._dim_cache is None:
            self._dim_cache = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT), pygame.SRCALPHA)
            self._dim_cache.fill((10, 12, 18, 180))
        screen.blit(self._dim_cache, (0, 0))
        panel = pygame.Rect(0, 0, 960, 560)
        panel.center = (WINDOW_WIDTH // 2, WINDOW_HEIGHT // 2)
        self._draw_glass_panel(screen, panel, alpha=236)

        self._draw_text(screen, f"行囊背包 · 无尽塔第 {tower_floor} 层", 28, C["ink_dark"], (panel.x + 40, panel.y + 26), "topleft", "brush", True)
        self._draw_text(screen, "[Tab / ESC] 关闭  ·  [1/2] 战中切兵  ·  [E] 拾取地面兵器与补给", 11, C["ink_mid"], (panel.right - 38, panel.y + 44), "midright", "ui")
        pygame.draw.line(screen, C["ink_light"], (panel.x + 36, panel.y + 72), (panel.right - 36, panel.y + 72), 1)

        if inv is None:
            inv = PlayerInventory()

        # Top row: 2 Equipped Weapon Slots
        self._draw_text(screen, "已装备兵刃（按 1 / 2 实时切换）", 14, C["ochre_gold"], (panel.x + 42, panel.y + 88), "topleft", "ui", True)
        for s_idx in (0, 1):
            sr = pygame.Rect(panel.x + 42 + s_idx * 448, panel.y + 114, 428, 92)
            item = inv.slots[s_idx]
            active = inv.active_slot == s_idx
            pygame.draw.rect(screen, (28, 32, 44), sr, border_radius=4)
            if item is not None:
                rs = get_rarity_spec(item.rarity)
                ws = get_weapon_spec(item.weapon_id)
                pygame.draw.rect(screen, rs.color if active else (96, 102, 118), sr, 2 if active else 1, border_radius=4)
                em = pygame.Rect(sr.x + 14, sr.y + 18, 56, 56)
                pygame.draw.rect(screen, (18, 22, 30), em, border_radius=4)
                pygame.draw.rect(screen, rs.color, em, 2, border_radius=4)
                self._draw_text(screen, ws.short_tag, 26, rs.color, em.center, "center", "brush", True)
                self._draw_text(screen, f"[{s_idx + 1}] {item.display_name}", 20, rs.color, (sr.x + 84, sr.y + 16), "topleft", "brush", True)
                self._draw_text(
                    screen,
                    f"攻击 ×{rs.dmg_mult:.2f} · 破罡 ×{rs.aegis_mult:.2f} · {ws.trait_name}",
                    12, C["ink_mid"], (sr.x + 84, sr.y + 52), "topleft", "ui",
                )
                if active:
                    self._reg_btn(screen, pygame.Rect(sr.right - 92, sr.y + 32, 78, 28), "当前手持", "noop_locked", selected=True, accent=rs.color, font_size=11)
                else:
                    self._reg_btn(screen, pygame.Rect(sr.right - 92, sr.y + 32, 78, 28), "切换手持", "bag_swap_slot", {"slot_idx": s_idx}, font_size=11)
            else:
                pygame.draw.rect(screen, (72, 76, 90), sr, 1, border_radius=4)
                self._draw_text(screen, f"[{s_idx + 1}] 空兵器槽（拾取武器自动填充）", 14, C["ink_mid"], sr.center, "center", "ui")

        # Consumables strip
        sup_y = panel.y + 222
        pygame.draw.rect(screen, (22, 26, 36), (panel.x + 42, sup_y, 876, 40), border_radius=4)
        pygame.draw.rect(screen, (72, 78, 92), (panel.x + 42, sup_y, 876, 40), 1, border_radius=4)
        self._draw_text(
            screen,
            f"战备补给：  凝血丸 [4/C] × {heal_charges}     ·     飞索线轴 [Q] × {grapple_charges}     ·     已集魂玉 {len(owned_jades)}/{len(SOULJADE_CATALOG)}",
            13, C["ink_dark"], (panel.x + 62, sup_y + 20), "midleft", "ui", True,
        )

        # Reserve Bag Grid (up to 8 weapons)
        self._draw_text(screen, f"备用行囊（{len(inv.bag)}/8 · 点击直接换装或丢弃至地面）", 14, C["ochre_gold"], (panel.x + 42, panel.y + 278), "topleft", "ui", True)
        cols, bw, bh, gx, gy = 4, 210, 96, 12, 12
        for bi in range(8):
            row, col = divmod(bi, cols)
            br = pygame.Rect(panel.x + 42 + col * (bw + gx), panel.y + 306 + row * (bh + gy), bw, bh)
            pygame.draw.rect(screen, (24, 28, 38), br, border_radius=4)
            if bi < len(inv.bag):
                it = inv.bag[bi]
                rs = get_rarity_spec(it.rarity)
                pygame.draw.rect(screen, rs.color, br, 1, border_radius=4)
                self._draw_text(screen, it.display_name, 16, rs.color, (br.x + 12, br.y + 12), "topleft", "brush", True)
                self._draw_text(screen, f"攻 ×{rs.dmg_mult:.2f} · 罡 ×{rs.aegis_mult:.2f}", 11, C["ink_mid"], (br.x + 12, br.y + 38), "topleft", "ui")
                self._reg_btn(screen, pygame.Rect(br.x + 10, br.bottom - 32, 92, 24), "装至主位", "bag_equip", {"bag_idx": bi, "slot_idx": 0}, accent=rs.color, font_size=11)
                self._reg_btn(screen, pygame.Rect(br.right - 102, br.bottom - 32, 92, 24), "丢弃地面", "bag_drop", {"bag_idx": bi}, font_size=11)
            else:
                pygame.draw.rect(screen, (52, 56, 68), br, 1, border_radius=4)
                self._draw_text(screen, "空位", 12, (88, 92, 106), br.center, "center", "ui")

        # 6-tier rarity legend + close button
        legend_x = panel.x + 42
        for rs in RARITY_CATALOG:
            self._draw_text(screen, f"■{rs.label_cn}×{rs.dmg_mult:.2f}", 11, rs.color, (legend_x, panel.bottom - 36), "midleft", "ui", True)
            legend_x += 78
        self._reg_btn(screen, pygame.Rect(panel.right - 198, panel.bottom - 48, 158, 34), "关闭背包 [Tab]", "resume", primary=True, font_size=14)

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
        xp_gained: int = 0,
        leveled_up: int = 0,
        inventory: Optional[PlayerInventory] = None,
        heal_charges: int = 0,
        grapple_charges: int = 0,
        tower_floor: int = 1,
    ) -> None:
        screen.blit(self._get_sub_bg(), (0, 0))
        self._draw_ambient_fx(screen)
        self._draw_text(screen, f"破 关 功 成  ·  {cleared_title}", 40, C["ink_dark"], (WINDOW_WIDTH // 2, 56), "center", "brush", True)
        self._draw_text(
            screen,
            f"择一魂玉淬炼兵刃，随后继续征战：{next_title}",
            15, C["ink_mid"], (WINDOW_WIDTH // 2, 102), "center", "ui", True,
        )
        # XP gained & Level-up banner + Boss scouting badge
        banner_y = 128
        if xp_gained > 0:
            xp_txt = f"+{xp_gained} XP" + (f" · 连升 {leveled_up} 级!" if leveled_up > 0 else "")
            xw = get_font(13, "ui", True).size(xp_txt)[0] + 28
            x_off = -190 if boss_adapt_label else 0
            xr = pygame.Rect(WINDOW_WIDTH // 2 - xw // 2 + x_off, banner_y, xw, 26)
            pygame.draw.rect(screen, (62, 48, 18), xr, border_radius=3)
            pygame.draw.rect(screen, C["ochre_gold"], xr, 1, border_radius=3)
            self._draw_text(screen, xp_txt, 13, C["blue_tier2"], xr.center, "center", "ui", True)
        if boss_adapt_label:
            btxt = f"下关首领已研读本局录像 · {boss_adapt_label}"
            bw = min(760, get_font(12, "ui", True).size(btxt)[0] + 32)
            x_off = 96 if xp_gained > 0 else 0
            br = pygame.Rect(WINDOW_WIDTH // 2 - bw // 2 + x_off, banner_y, bw, 26)
            pygame.draw.rect(screen, (62, 24, 24), br, border_radius=3)
            pygame.draw.rect(screen, C["vermilion"], br, 1, border_radius=3)
            self._draw_text(screen, btxt, 12, (252, 210, 198), br.center, "center", "ui", True)

        locked = self._souljade_lock_ticks > 0
        lock_frac = self._souljade_lock_ticks / max(1, self._souljade_lock_total)
        rarity_col = {"金": C["blue_tier2"], "靛": C["blue_focus"], "青": C["heal_jade"], "赤": C["red_parry"]}
        cw, ch, gap = 330, 360, 32
        sx = (WINDOW_WIDTH - (len(choices) * cw + max(0, len(choices) - 1) * gap)) // 2
        cy = 180
        for idx, jade in enumerate(choices):
            r = pygame.Rect(sx + idx * (cw + gap), cy, cw, ch)
            self._buttons.append((r, "pick_souljade", {"jade_id": jade.jade_id}))
            hover = r.collidepoint(self._mouse_pos) and not locked
            dr = r.move(0, -10 if hover else 0)
            rc = rarity_col.get(jade.rarity, C["ink_dark"])
            self._draw_glass_panel(screen, dr, alpha=230 if hover else 206)
            if hover:
                pygame.draw.rect(screen, rc, dr, 2, border_radius=4)

            mc = (dr.centerx, dr.y + 76)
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
            if locked:
                pygame.draw.rect(screen, (28, 30, 38), cta, border_radius=3)
                fill_w = int(cta.w * (1.0 - lock_frac))
                if fill_w > 0:
                    pygame.draw.rect(screen, (72, 58, 38), (cta.x, cta.y, fill_w, cta.h), border_radius=3)
                pygame.draw.rect(screen, C["ochre_gold"], cta, 1, border_radius=3)
                self._draw_text(screen, "防误触保护 · 稍候…", 13, C["ink_mid"], cta.center, "center", "ui", True)
            else:
                pygame.draw.rect(screen, C["vermilion"] if hover else (38, 42, 54), cta, border_radius=3)
                pygame.draw.rect(screen, rc if hover else C["ink_light"], cta, 1, border_radius=3)
                self._draw_text(screen, f"装备魂玉  [按键 {idx + 1}]", 15, (252, 246, 236) if hover else C["ink_dark"], cta.center, "center", "ui", True)

        if owned_jades:
            names = " · ".join(j.name for j in SOULJADE_CATALOG if j.jade_id in owned_jades)
            rem = max(0, len(SOULJADE_CATALOG) - len(owned_jades))
            self._draw_text(screen, f"已装备魂玉 ({len(owned_jades)}/{len(SOULJADE_CATALOG)} · 池内余 {rem} 颗)：{names}", 14, C["ochre_gold"], (WINDOW_WIDTH // 2, 586), "center", "ui", True)
        self._reg_btn(screen, pygame.Rect(WINDOW_WIDTH // 2 - 116, 628, 232, 40), "返回征神选关界面", "open_showdown_hub")
