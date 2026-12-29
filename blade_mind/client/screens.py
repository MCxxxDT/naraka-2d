"""Approved v6.0 UI Screens — Monochrome Frosted Glass & Full-Bleed Photoreal Art.

Implements all 11 non-combat screens 1-to-1 against ``docs/ui-mockups/`` and
``docs/frontend-spec.md``:
  - Pure black/white/gray translucent frosted glass (1/6 blur x2 + white gradient sheen + 1px white rim + r=18)
  - De-texted minimalism: title + underline, option names, key numbers (hover >= 0.4s shows detail tooltip!)
  - Primary CTA: pill-shaped frosted white glass with crisp black text & vector keycap badges (zero tofu glyphs!)
  - Weapon art seamlessly alpha-blended onto the left half of glass cards; color belongs ONLY to game content.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pygame

from blade_mind.client.input_handler import resolve_key_with_scancode
from blade_mind.client.renderer import (
    draw_hero_portrait,
    get_feathered_hero,
    get_font,
    get_weapon_art_fade,
    wrap_cjk_text,
)
from blade_mind.core.config import COLOR_PALETTE, WINDOW_HEIGHT, WINDOW_WIDTH, resolve_project_path
from blade_mind.core.heroes import DEFAULT_HERO_ID, HERO_CATALOG, get_hero_spec
from blade_mind.core.types import AIMode, GameMode, ScreenState, SouljadeSpec
from blade_mind.core.weapons import (
    DEFAULT_WEAPON_ID,
    WEAPON_CATALOG,
    get_armor_max,
    get_rarity_spec,
    get_weapon_display_name,
    get_weapon_spec,
)
from blade_mind.core.world_map import FLOOR_LAYOUTS, NUM_FLOORS
from blade_mind.engine.showdown import SHOWDOWN_STAGES, SOULJADE_BY_ID, SOULJADE_CATALOG, ShowdownCampaign
from blade_mind.engine.tower import (
    CONSUMABLE_LABELS,
    MAX_ARMOR_POWDERS,
    MAX_BAG_WEAPONS,
    MAX_EQUIPPED_SOULJADES,
    MAX_GRAPPLE_SPOOLS,
    MAX_HEAL_PILLS,
    PlayerInventory,
    build_tower_floor_boss,
)

C = COLOR_PALETTE
Color = Tuple[int, int, int]

WHITE = (246, 246, 248)
SILVER = (182, 184, 190)
MUTED = (128, 130, 138)
BLACK = (14, 15, 18)
SHADOW = (6, 7, 10)
RARITY_JADE_COL = {
    "金": (236, 192, 86),
    "靛": (118, 186, 248),
    "青": (96, 212, 168),
    "赤": (234, 88, 84),
}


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


class GameScreens:
    """Renders and processes mouse/keyboard events for all non-combat screens."""

    def __init__(self) -> None:
        self._frame: int = 0
        self._mouse_pos: Tuple[int, int] = (WINDOW_WIDTH // 2, WINDOW_HEIGHT // 2)
        self._menu_bg: Optional[pygame.Surface] = None
        self._sub_bg: Optional[pygame.Surface] = None
        self._codex_bg: Optional[pygame.Surface] = None
        self._dim_blur: Optional[pygame.Surface] = None
        self._dim_heavy: Optional[pygame.Surface] = None
        self._fx_layer: Optional[pygame.Surface] = None
        self._text_cache: Dict[Tuple, pygame.Surface] = {}
        self._glass_overlay_cache: Dict[Tuple[int, int, int, int, int, int], pygame.Surface] = {}
        self._pill_cache: Dict[Tuple[int, int, int], pygame.Surface] = {}
        self._hover_anim: Dict[str, float] = {}
        self._hover_key: str = ""
        self._hover_frames: int = 0

        rng = random.Random(2026)
        self._embers: List[_Ember] = [
            _Ember(
                x=rng.uniform(0, WINDOW_WIDTH),
                y=rng.uniform(0, WINDOW_HEIGHT),
                vx=rng.uniform(-0.35, 0.2),
                vy=rng.uniform(-0.7, -0.22),
                size=rng.uniform(1.2, 2.5),
                phase=rng.uniform(0, math.tau),
            )
            for _ in range(18)
        ]

        # Pre-match Duel Setup & Hero/Weapon selection state (preserved contract!)
        self.setup_ai_mode: AIMode = AIMode.FAIR_200MS_PPO
        self.setup_floor: int = 0
        self.setup_debug: bool = False
        self.setup_dda: bool = True
        self.setup_spectator: bool = False
        self.setup_hero_id: str = DEFAULT_HERO_ID
        self.setup_weapon_id: str = DEFAULT_WEAPON_ID
        self.selected_stage_idx: int = 0
        self.hub_show_classic: bool = False

        # Interactive UI sub-state
        self._codex_tab: str = "heroes"  # "heroes" | "weapons" | "jades"
        self._codex_sel: int = 0
        self._bag_sel_idx: int = 0
        self._bag_show_jades: bool = False
        self._souljade_focus: int = 1
        self._menu_focus: int = 0
        self._pause_focus: int = 0
        self._sfx_volume: float = 0.65

        # Anti-misclick lock timer upon entering SOULJADE_PICK
        self._souljade_lock_ticks: int = 0
        self._souljade_lock_total: int = 42

        # Settings configuration state (preserved contract!)
        self.volume: float = 0.80
        self.auto_aim: bool = True
        self.default_slowmo: bool = False

        self._buttons: List[Tuple[pygame.Rect, str, Dict[str, Any]]] = []
        self._pending_tooltip: Optional[Tuple[str, str]] = None

    def begin_souljade_pick(self, lock_ticks: int = 42) -> None:
        self._souljade_lock_total = max(1, int(lock_ticks))
        self._souljade_lock_ticks = max(0, int(lock_ticks))

    @property
    def souljade_locked(self) -> bool:
        return self._souljade_lock_ticks > 0

    # ------------------------------------------------------------------
    # Offline Key Art & Atmospheric Layers
    # ------------------------------------------------------------------
    def _load_art(self, rel_path: str, fallback: Color) -> pygame.Surface:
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
            base = self._load_art("assets/images/menu_bg.jpg", (16, 17, 20)).copy()
            # Clean moody dusk fade on left so white brush titles pop crisply
            grad = pygame.Surface((760, WINDOW_HEIGHT), pygame.SRCALPHA)
            for x in range(760):
                t = 1.0 - x / 760.0
                pygame.draw.line(grad, (10, 11, 14, int(190 * (t ** 1.35))), (x, 0), (x, WINDOW_HEIGHT))
            base.blit(grad, (0, 0))
            bot = pygame.Surface((WINDOW_WIDTH, 130), pygame.SRCALPHA)
            for y in range(130):
                pygame.draw.line(bot, (8, 9, 12, int(165 * (y / 130.0) ** 1.5)), (0, y), (WINDOW_WIDTH, y))
            base.blit(bot, (0, WINDOW_HEIGHT - 130))
            self._menu_bg = base
        return self._menu_bg

    def _get_sub_bg(self) -> pygame.Surface:
        if self._sub_bg is None:
            bg = self._load_art("assets/images/menu_bg.jpg", (16, 17, 20)).copy()
            veil = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT), pygame.SRCALPHA)
            veil.fill((10, 11, 14, 138))
            bg.blit(veil, (0, 0))
            self._sub_bg = bg
        return self._sub_bg

    def _get_codex_bg(self) -> pygame.Surface:
        if self._codex_bg is None:
            art = self._load_art("assets/images/codex_ink.jpg", (24, 25, 28)).copy()
            # Atmospheric silver-charcoal wash matching 03-codex.png
            veil = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT), pygame.SRCALPHA)
            veil.fill((38, 40, 44, 168))
            art.blit(veil, (0, 0))
            self._codex_bg = art
        return self._codex_bg

    def _draw_embers(self, screen: pygame.Surface) -> None:
        if self._fx_layer is None:
            self._fx_layer = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT), pygame.SRCALPHA)
        layer = self._fx_layer
        layer.fill((0, 0, 0, 0))
        for p in self._embers:
            p.x = (p.x + p.vx + math.sin(self._frame * 0.02 + p.phase) * 0.2) % WINDOW_WIDTH
            p.y = (p.y + p.vy) % WINDOW_HEIGHT
            a = max(0, min(255, int(110 * (0.50 + 0.50 * math.sin(self._frame * 0.06 + p.phase)))))
            pygame.draw.circle(layer, (240, 146, 86, a), (int(p.x), int(p.y)), max(1, int(p.size)))
        screen.blit(layer, (0, 0))

    # ------------------------------------------------------------------
    # Shared Monochrome Glass Primitives (docs/frontend-spec.md v1)
    # ------------------------------------------------------------------
    def _txt(
        self,
        surf: pygame.Surface,
        text: str,
        size: int,
        color: Color,
        pos: Tuple[float, float],
        anchor: str = "topleft",
        kind: str = "ui",
        bold: bool = False,
        shadow: bool = False,
        alpha: int = 255,
    ) -> pygame.Rect:
        sz = max(12, int(size))
        key = (text, sz, tuple(color), kind, bold)
        img = self._text_cache.get(key)
        if img is None:
            if len(self._text_cache) > 700:
                self._text_cache.clear()
            img = get_font(sz, kind, bold).render(text, True, color)
            if pygame.display.get_surface() is not None:
                img = img.convert_alpha()
            self._text_cache[key] = img
        if shadow:
            sh_key = (text, sz, SHADOW, kind, bold)
            sh = self._text_cache.get(sh_key)
            if sh is None:
                sh = get_font(sz, kind, bold).render(text, True, SHADOW)
                if pygame.display.get_surface() is not None:
                    sh = sh.convert_alpha()
                self._text_cache[sh_key] = sh
            sr = sh.get_rect()
            setattr(sr, anchor, (int(pos[0]) + 2, int(pos[1]) + 2))
            if alpha < 255:
                sc = sh.copy()
                sc.set_alpha(int(alpha * 0.72))
                surf.blit(sc, sr)
            else:
                surf.blit(sh, sr)
        if alpha < 255:
            img = img.copy()
            img.set_alpha(alpha)
        r = img.get_rect()
        setattr(r, anchor, (int(pos[0]), int(pos[1])))
        surf.blit(img, r)
        return r

    def _draw_vertical_watermark(self, screen: pygame.Surface, text: str, x: int, y: int, size: int = 20, alpha: int = 195) -> None:
        cy = y
        for ch in text:
            self._txt(screen, ch, size, WHITE, (x, cy), "midtop", "brush", False, shadow=True, alpha=alpha)
            cy += int(size * 1.48)

    def _draw_underline_title(
        self,
        screen: pygame.Surface,
        text: str,
        x: int,
        y: int,
        size: int = 50,
        rule_w: int = 86,
        suffix: str = "",
    ) -> pygame.Rect:
        r = self._txt(screen, text, size, WHITE, (x, y), "topleft", "brush", True, shadow=True)
        if suffix:
            self._txt(screen, suffix, 22, SILVER, (r.right + 16, r.centery + 2), "midleft", "ui", False, shadow=True)
        ry = r.bottom + 8
        if rule_w > 0:
            pygame.draw.line(screen, WHITE, (x, ry), (x + rule_w, ry), 3)
        return r

    def _draw_frosted_glass(
        self,
        screen: pygame.Surface,
        rect: pygame.Rect,
        radius: int = 18,
        tint_top: int = 44,
        tint_bot: int = 18,
        dark_wash: int = 62,
        rim_alpha: int = 148,
        rim_w: int = 1,
    ) -> None:
        """True Apple-style frosted glass: 1/6 blur x2 + dark wash + white sheen + white rim."""
        clip = rect.clip(screen.get_rect())
        if clip.w >= 12 and clip.h >= 12:
            try:
                sub = screen.subsurface(clip).copy()
                sw1, sh1 = max(2, clip.w // 6), max(2, clip.h // 6)
                blur = pygame.transform.smoothscale(sub, (sw1, sh1))
                blur = pygame.transform.smoothscale(blur, (clip.w, clip.h))
                sw2, sh2 = max(2, clip.w // 5), max(2, clip.h // 5)
                blur = pygame.transform.smoothscale(pygame.transform.smoothscale(blur, (sw2, sh2)), (clip.w, clip.h))
                # Round-clip blurred background cleanly via SRCALPHA mask
                mask = pygame.Surface(clip.size, pygame.SRCALPHA)
                pygame.draw.rect(mask, (255, 255, 255, 255), mask.get_rect(), border_radius=radius)
                blur_a = blur.convert_alpha()
                blur_a.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
                screen.blit(blur_a, clip.topleft)
            except (ValueError, pygame.error):
                pass
        key = (rect.w, rect.h, radius, tint_top, dark_wash, rim_alpha)
        ov = self._glass_overlay_cache.get(key)
        if ov is None:
            if len(self._glass_overlay_cache) > 96:
                self._glass_overlay_cache.clear()
            ov = pygame.Surface(rect.size, pygame.SRCALPHA)
            # Subtle dark readability wash
            if dark_wash > 0:
                pygame.draw.rect(ov, (14, 15, 18, dark_wash), ov.get_rect(), border_radius=radius)
            # Vertical translucent white gradient sheen
            grad = pygame.Surface(rect.size, pygame.SRCALPHA)
            for py in range(rect.h):
                u = py / max(1, rect.h - 1)
                a = int(tint_top + (tint_bot - tint_top) * u)
                pygame.draw.line(grad, (245, 246, 250, max(0, a)), (0, py), (rect.w, py))
            gmask = pygame.Surface(rect.size, pygame.SRCALPHA)
            pygame.draw.rect(gmask, (255, 255, 255, 255), gmask.get_rect(), border_radius=radius)
            grad.blit(gmask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
            ov.blit(grad, (0, 0))
            # Crisp top specular highlight edge
            if rect.w > radius * 2 + 6:
                pygame.draw.line(ov, (255, 255, 255, min(220, rim_alpha + 40)), (radius, 1), (rect.w - radius, 1), 1)
            if rim_alpha > 0:
                pygame.draw.rect(ov, (248, 248, 252, rim_alpha), ov.get_rect(), rim_w, border_radius=radius)
            self._glass_overlay_cache[key] = ov
        screen.blit(ov, rect.topleft)

    def _draw_keycap(
        self,
        screen: pygame.Surface,
        text: str,
        pos: Tuple[int, int],
        anchor: str = "center",
        dark_on_light: bool = False,
        size: int = 14,
        min_w: int = 28,
    ) -> pygame.Rect:
        """Crisp vector keycap chip (also draws clean Return arrow when text == 'RET'!)."""
        fg = BLACK if dark_on_light else WHITE
        bg = (242, 243, 246, 0) if dark_on_light else (14, 15, 18, 178)
        border = (52, 54, 60) if dark_on_light else (228, 230, 236)
        is_ret = text == "RET"
        tw = 18 if is_ret else get_font(size, "ui", True).size(text)[0]
        w = max(min_w, tw + 16)
        h = max(24, size + 10)
        r = pygame.Rect(0, 0, w, h)
        setattr(r, anchor, pos)
        if not dark_on_light:
            s = pygame.Surface(r.size, pygame.SRCALPHA)
            pygame.draw.rect(s, bg, s.get_rect(), border_radius=6)
            screen.blit(s, r.topleft)
        pygame.draw.rect(screen, border, r, 1, border_radius=6)
        if is_ret:
            cx, cy = r.center
            pygame.draw.lines(screen, fg, False, [(cx + 6, cy - 5), (cx + 6, cy + 2), (cx - 6, cy + 2)], 2)
            pygame.draw.lines(screen, fg, False, [(cx - 2, cy - 2), (cx - 6, cy + 2), (cx - 2, cy + 6)], 2)
        else:
            self._txt(screen, text, size, fg, r.center, "center", "ui", True)
        return r

    def _draw_white_pill_btn(
        self,
        screen: pygame.Surface,
        rect: pygame.Rect,
        label: str,
        action: str,
        payload: Optional[Dict[str, Any]] = None,
        keycap: str = "",
        font_size: int = 20,
    ) -> None:
        self._buttons.append((rect, action, payload or {}))
        hov = rect.collidepoint(self._mouse_pos)
        rad = rect.h // 2
        key = (rect.w, rect.h, int(hov))
        pill = self._pill_cache.get(key)
        if pill is None:
            pill = pygame.Surface(rect.size, pygame.SRCALPHA)
            fill = (242, 243, 246, 242) if hov else (206, 208, 214, 232)
            pygame.draw.rect(pill, fill, pill.get_rect(), border_radius=rad)
            pygame.draw.rect(pill, (255, 255, 255, 230 if hov else 180), pill.get_rect(), 1, border_radius=rad)
            self._pill_cache[key] = pill
        screen.blit(pill, rect.topleft)
        if keycap:
            self._txt(screen, label, font_size, BLACK, (rect.centerx - 16, rect.centery), "center", "ui", True)
            self._draw_keycap(screen, keycap, (rect.right - 28, rect.centery), "center", dark_on_light=True, size=14, min_w=26)
        else:
            self._txt(screen, label, font_size, BLACK, rect.center, "center", "ui", True)

    def _draw_stat_bar(
        self,
        screen: pygame.Surface,
        x: int,
        y: int,
        w: int,
        label: str,
        frac: float,
    ) -> None:
        self._txt(screen, label, 13, SILVER, (x, y), "topleft", "ui", False)
        bar = pygame.Rect(x, y + 20, w, 4)
        pygame.draw.rect(screen, (92, 94, 102), bar, border_radius=2)
        fw = max(2, int(round(bar.w * max(0.0, min(1.0, frac)))))
        pygame.draw.rect(screen, WHITE, (bar.x, bar.y, fw, bar.h), border_radius=2)

    def _weapon_stats_norm(self, weapon_id: str) -> Tuple[float, float, float]:
        ws = get_weapon_spec(weapon_id)
        rng_v = max(0.2, min(1.0, ws.blue_2.range_px / 200.0))
        spd_v = max(0.2, min(1.0, 1.0 - (ws.white_1.startup + ws.white_1.recovery - 18.0) / 30.0))
        aeg_v = max(0.2, min(1.0, ws.blue_2.aegis_damage / 175.0))
        return rng_v, spd_v, aeg_v

    def _draw_check(self, screen: pygame.Surface, center: Tuple[int, int], size: int = 8) -> None:
        cx, cy = center
        pts = [(cx - size, cy), (cx - size // 3, cy + size * 0.65), (cx + size, cy - size * 0.7)]
        pygame.draw.lines(screen, WHITE, False, pts, 3)

    def _draw_diamond(self, screen: pygame.Surface, center: Tuple[int, int], r: int, color: Optional[Color] = None, filled: bool = False) -> None:
        cx, cy = center
        pts = [(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)]
        if filled and color is not None:
            pygame.draw.polygon(screen, color, pts)
        else:
            pygame.draw.polygon(screen, color or SILVER, pts, 1)

    def _draw_weapon_card_art(self, screen: pygame.Surface, weapon_id: str, rect: pygame.Rect, art_w: int = 190, radius: int = 18) -> None:
        art = get_weapon_art_fade(weapon_id, art_w, rect.h, mode="card_left")
        if art is None:
            return
        # Round-clip left corners so weapon art never pokes outside glass card radius
        tmp = pygame.Surface((art_w, rect.h), pygame.SRCALPHA)
        tmp.blit(art, (0, 0))
        mask = pygame.Surface((art_w, rect.h), pygame.SRCALPHA)
        pygame.draw.rect(mask, (255, 255, 255, 255), (0, 0, art_w + radius, rect.h), border_radius=radius)
        tmp.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
        screen.blit(tmp, rect.topleft)

    def _queue_tooltip(self, key: str, title: str, body: str) -> None:
        if self._hover_key == key:
            self._hover_frames += 1
        else:
            self._hover_key = key
            self._hover_frames = 1
        if self._hover_frames >= 24:  # ~0.4s @ 60 FPS (docs/frontend-spec.md §1)
            self._pending_tooltip = (title, body)

    def _draw_tooltip(self, screen: pygame.Surface) -> None:
        if self._pending_tooltip is None:
            return
        title, body = self._pending_tooltip
        lines = wrap_cjk_text(body, 14, 320, kind="ui", max_lines=4)
        w = 352
        h = 46 + len(lines) * 20
        tx = min(WINDOW_WIDTH - w - 20, max(20, self._mouse_pos[0] + 18))
        ty = min(WINDOW_HEIGHT - h - 20, max(20, self._mouse_pos[1] - h - 14))
        box = pygame.Rect(tx, ty, w, h)
        self._draw_frosted_glass(screen, box, radius=14, tint_top=36, tint_bot=20, dark_wash=165, rim_alpha=180)
        self._txt(screen, title, 15, WHITE, (box.x + 16, box.y + 12), "topleft", "ui", True)
        for i, ln in enumerate(lines):
            self._txt(screen, ln, 14, SILVER, (box.x + 16, box.y + 34 + i * 20), "topleft", "ui")

    def _blit_feathered_hero(
        self,
        screen: pygame.Surface,
        hero_id: str,
        side: str = "right",
        height: int = 720,
        alpha: int = 236,
        x_offset: int = 0,
    ) -> None:
        img = get_feathered_hero(hero_id, side=side, height=height, alpha=alpha)
        if side == "right":
            x = WINDOW_WIDTH - img.get_width() + x_offset
        elif side == "left":
            x = x_offset
        else:
            x = (WINDOW_WIDTH - img.get_width()) // 2 + x_offset
        y = WINDOW_HEIGHT - img.get_height()
        screen.blit(img, (x, y))

    # ------------------------------------------------------------------
    # Event Dispatch (IME-proof physical scancodes!)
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
                elif state == ScreenState.LOOT_BOX:
                    if k == pygame.K_e:
                        return MenuAction("loot_take_all")
                    if k == pygame.K_TAB:
                        return MenuAction("loot_open_bag")
                    if k in (pygame.K_RETURN, pygame.K_ESCAPE):
                        return MenuAction("resume")
                elif state == ScreenState.PORTAL_CONFIRM:
                    if k in (pygame.K_RETURN, pygame.K_e):
                        return MenuAction("portal_confirm_next")
                    if k == pygame.K_ESCAPE:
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
        if act == "toggle_hub_classic":
            self.hub_show_classic = not self.hub_show_classic
            return MenuAction("ui_click")
        if act == "codex_tab":
            self._codex_tab = str(payload["tab"])
            self._codex_sel = 0
            return MenuAction("ui_click")
        if act == "codex_sel":
            self._codex_sel = int(payload["idx"])
            return MenuAction("ui_click")
        if act == "bag_sel":
            self._bag_sel_idx = int(payload["idx"])
            return MenuAction("ui_click")
        if act == "bag_toggle_jades":
            self._bag_show_jades = not self._bag_show_jades
            return MenuAction("ui_click")
        if act == "setup_ai":
            self.setup_ai_mode = payload["mode"]
            return MenuAction("ui_click")
        if act == "setup_floor":
            self.setup_floor = int(payload["floor"])
            return MenuAction("ui_click")
        if act == "setup_floor_next":
            self.setup_floor = (self.setup_floor + 1) % NUM_FLOORS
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
        if act == "set_sfx_vol":
            self._sfx_volume = float(payload["vol"])
            return MenuAction("ui_click")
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
        tower_mode: bool = False,
        loot_data: Optional[Dict[str, Any]] = None,
        armor_cur: float = 0.0,
        armor_max: float = 0.0,
        armor_powders: int = 0,
        live_combat: bool = False,
        backpack_notice: str = "",
    ) -> None:
        self._frame += 1
        self._buttons = []
        self._pending_tooltip = None
        prev_key = self._hover_key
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
            self._render_pause_overlay(screen, sound_enabled=sound_enabled, game_mode=game_mode, tower_mode=tower_mode, tower_floor=tower_floor)
        elif state == ScreenState.BACKPACK:
            self._render_backpack(
                screen, inventory, owned_jades,
                heal_charges=heal_charges, grapple_charges=grapple_charges,
                tower_floor=tower_floor, armor_cur=armor_cur, armor_max=armor_max,
                armor_powders=armor_powders, live_combat=live_combat,
                backpack_notice=backpack_notice,
            )
        elif state == ScreenState.LOOT_BOX:
            self._render_loot_box(screen, loot_data, tower_floor=tower_floor, inventory=inventory)
        elif state == ScreenState.PORTAL_CONFIRM:
            self._render_portal_confirm(screen, tower_floor=tower_floor, loot_data=loot_data)
        elif state == ScreenState.SOULJADE_PICK:
            self._render_souljade_pick(
                screen, souljade_choices, cleared_stage_title, next_stage_title, owned_jades,
                boss_adapt_label, xp_gained=xp_gained, leveled_up=leveled_up,
            )
        if self._pending_tooltip is None and self._hover_key == prev_key:
            self._hover_key = ""
            self._hover_frames = 0
        else:
            self._draw_tooltip(screen)

    # ------------------------------------------------------------------
    # 01 MAIN MENU (docs/ui-mockups/01-main-menu.png)
    # ------------------------------------------------------------------
    def _render_main_menu(self, screen: pygame.Surface) -> None:
        screen.blit(self._get_menu_bg(), (0, 0))
        self._blit_feathered_hero(screen, "ning_hongye", side="right", height=720, alpha=232, x_offset=60)
        self._draw_embers(screen)

        # Monumental monochrome calligraphy title + thin white rule
        x0 = 64
        r_t = self._draw_underline_title(screen, "永劫无间", x0, 88, size=82, rule_w=236)
        self._txt(screen, "2D", 28, SILVER, (r_t.right + 18, r_t.centery + 4), "midleft", "ui", False, shadow=True)
        self._draw_vertical_watermark(screen, "聚窟洲", WINDOW_WIDTH - 42, 128, size=20, alpha=205)

        items = (
            ("01", "无尽征神塔", "open_showdown_hub"),
            ("02", "论剑台", "open_duel_setup"),
            ("03", "武道试招", "start_dojo"),
        )
        y = 310
        for idx, (num, lab, act) in enumerate(items):
            hit = pygame.Rect(x0 - 8, y - 6, 400, 62)
            self._buttons.append((hit, act, {}))
            hov = hit.collidepoint(self._mouse_pos)
            active = hov or (idx == self._menu_focus and not any(pygame.Rect(x0 - 8, 304 + j * 86, 400, 62).collidepoint(self._mouse_pos) for j in range(3)))
            if hov:
                self._menu_focus = idx
            cur = self._hover_anim.get(act, 0.0)
            cur += ((1.0 if active else 0.0) - cur) * 0.25
            self._hover_anim[act] = cur
            self._txt(screen, num, 15, WHITE if active else MUTED, (x0 + 2, y + 20), "midleft", "ui", True)
            tx = x0 + 52 + int(cur * 26)
            if cur > 0.08:
                pygame.draw.line(screen, WHITE, (x0 + 42, y + 22), (x0 + 42 + int(24 * cur), y + 22), 3)
            self._txt(screen, lab, 42 if active else 38, WHITE if active else (196, 198, 204), (tx, y + 20), "midleft", "brush", True, shadow=True)
            y += 86

        # Quiet bottom navigation row
        sec_items = (("剑谱图鉴", "open_codex"), ("系统设置", "open_settings"), ("退出江湖", "quit"))
        sx = x0
        for lab, act in sec_items:
            tw = get_font(18, "ui", False).size(lab)[0]
            hit = pygame.Rect(sx - 4, WINDOW_HEIGHT - 68, tw + 12, 34)
            self._buttons.append((hit, act, {}))
            hov = hit.collidepoint(self._mouse_pos)
            self._txt(screen, lab, 18, WHITE if hov else SILVER, (sx, WINDOW_HEIGHT - 51), "midleft", "ui", hov, shadow=True)
            if hov:
                pygame.draw.line(screen, WHITE, (sx, WINDOW_HEIGHT - 36), (sx + tw, WINDOW_HEIGHT - 36), 2)
            sx += tw + 44

        self._txt(screen, "v6.0", 14, MUTED, (WINDOW_WIDTH - 48, WINDOW_HEIGHT - 48), "midright", "ui", False)

    # ------------------------------------------------------------------
    # 08 SHOWDOWN HUB (docs/ui-mockups/08-showdown-hub.png)
    # ------------------------------------------------------------------
    def _render_showdown_hub(
        self,
        screen: pygame.Surface,
        camp: Optional[ShowdownCampaign],
        sel_hero: str,
        sel_weapon: str,
    ) -> None:
        screen.blit(self._get_sub_bg(), (0, 0))
        if camp is None:
            camp = ShowdownCampaign()
        t_next = max(1, camp.tower_next_floor)
        bs0 = build_tower_floor_boss(t_next)
        self._blit_feathered_hero(screen, bs0.boss_hero_id, side="right", height=720, alpha=236, x_offset=60)
        self._draw_embers(screen)

        # Top-right minimal level + thin white XP bar
        self._txt(screen, f"Lv.{camp.player_level}", 20, WHITE, (WINDOW_WIDTH - 64, 52), "topright", "ui", True, shadow=True)
        xp_bar = pygame.Rect(WINDOW_WIDTH - 264, 82, 200, 4)
        pygame.draw.rect(screen, (92, 94, 102), xp_bar, border_radius=2)
        xf = min(1.0, camp.player_xp / max(1, camp.next_level_xp))
        pygame.draw.rect(screen, WHITE, (xp_bar.x, xp_bar.y, max(6, int(xp_bar.w * xf)), xp_bar.h), border_radius=2)

        if not self.hub_show_classic:
            self._draw_underline_title(screen, "无尽征神塔", 64, 58, size=56, rule_w=92)
            # Clean vertical timeline (08-showdown-hub.png!)
            line_x = 118
            pygame.draw.line(screen, (148, 150, 158), (line_x, 168), (line_x, 608), 1)
            pygame.draw.circle(screen, (18, 19, 22), (line_x, 174), 10)
            pygame.draw.circle(screen, WHITE, (line_x, 174), 10, 4)

            st0, gap0, _, _ = camp.check_tower_floor_access(t_next)
            lv_badge = (
                f"推荐 Lv.{bs0.req_level}"
                if st0 == "ok"
                else (f"推荐 Lv.{bs0.req_level} · 越级 -{gap0}" if st0 == "suppressed" else f"等级锁 · 需 Lv.{max(1, bs0.req_level - 5)}")
            )
            self._txt(screen, f"第 {t_next} 层", 16, SILVER, (line_x + 42, 158), "topleft", "ui", True)
            self._txt(screen, lv_badge, 14, WHITE if st0 == "ok" else (244, 196, 118) if st0 == "suppressed" else (238, 108, 104), (line_x + 120, 159), "topleft", "ui", True)
            self._txt(screen, bs0.boss_name, 52, WHITE, (line_x + 42, 184), "topleft", "brush", True, shadow=True)
            self._txt(screen, FLOOR_LAYOUTS[bs0.theme_floor_id].name_cn, 16, SILVER, (line_x + 42, 248), "topleft", "ui")

            if st0 == "hard_locked":
                self._draw_white_pill_btn(screen, pygame.Rect(line_x + 42, 286, 276, 56), "等级不足", "noop_locked", font_size=22)
            else:
                cta_lbl = "踏入无尽塔" if camp.tower_last_status != "dead" else f"再战第 {t_next} 层"
                self._draw_white_pill_btn(screen, pygame.Rect(line_x + 42, 286, 276, 56), cta_lbl, "start_tower_resume", keycap="RET", font_size=22)

            # Secondary inline text links (切换英雄/神兵 + 安全层满状态重开 + 从第1层重开)
            sw_r = pygame.Rect(line_x + 344, 288, 160, 28)
            self._buttons.append((sw_r, "open_showdown_prep", {"stage_idx": -1}))
            hov_sw = sw_r.collidepoint(self._mouse_pos)
            self._txt(screen, "切换英雄 / 神兵", 16, WHITE if hov_sw else SILVER, sw_r.midleft, "midleft", "ui", hov_sw, shadow=True)
            safe_fl, safe_req = camp.safe_restart_floor()
            if t_next > 1 and safe_fl > 1:
                sf_r = pygame.Rect(line_x + 344, 316, 250, 24)
                self._buttons.append((sf_r, "start_tower_safe", {"floor": safe_fl}))
                hov_sf = sf_r.collidepoint(self._mouse_pos)
                self._txt(screen, f"从安全层满状态重开 (第{safe_fl}层·Lv.{safe_req})", 13, WHITE if hov_sf else (218, 224, 232), sf_r.midleft, "midleft", "ui", hov_sf, shadow=True)
                fr_r = pygame.Rect(line_x + 344, 340, 148, 22)
                self._buttons.append((fr_r, "start_tower_fresh", {}))
                hov_fr = fr_r.collidepoint(self._mouse_pos)
                self._txt(screen, "从第 1 层重开", 12, WHITE if hov_fr else MUTED, fr_r.midleft, "midleft", "ui", hov_fr, shadow=True)
            elif t_next > 1:
                fr_r = pygame.Rect(line_x + 344, 320, 148, 26)
                self._buttons.append((fr_r, "start_tower_fresh", {}))
                hov_fr = fr_r.collidepoint(self._mouse_pos)
                self._txt(screen, "从第 1 层重开", 14, WHITE if hov_fr else MUTED, fr_r.midleft, "midleft", "ui", hov_fr, shadow=True)

            # Upcoming 5 floors along vertical timeline (dynamic x prevents `· 4重` overlapping `仙品+`!)
            for offset in range(1, 6):
                fl = t_next + offset
                bs = build_tower_floor_boss(fl)
                rs = get_rarity_spec(bs.boss_rarity)
                fy = 342 + offset * 48
                self._draw_diamond(screen, (line_x, fy), 9 if bs.is_milestone else 7, color=C["ochre_gold"] if bs.is_milestone else rs.color, filled=True)
                self._txt(screen, f"第 {fl} 层", 15, (255, 226, 152) if bs.is_milestone else MUTED, (line_x + 42, fy), "midleft", "ui", bs.is_milestone)
                nr = self._txt(screen, bs.boss_name, 26, (248, 232, 186) if bs.is_milestone else (214, 216, 222), (line_x + 122, fy), "midleft", "brush", bs.is_milestone, shadow=True)
                ms_tag = " · 十层大关" if bs.is_milestone else ""
                self._txt(screen, f"Lv.{bs.req_level} · {rs.label_cn}品+{ms_tag}", 14, (248, 214, 134) if bs.is_milestone else MUTED, (max(line_x + 318, nr.right + 18), fy), "midleft", "ui")

            # Bottom keys
            self._draw_keycap(screen, "Esc", (86, WINDOW_HEIGHT - 44), "center", size=14, min_w=42)
            esc_hit = pygame.Rect(58, WINDOW_HEIGHT - 64, 118, 40)
            self._buttons.append((esc_hit, "back_menu", {}))
            self._txt(screen, "返回", 16, WHITE if esc_hit.collidepoint(self._mouse_pos) else SILVER, (122, WINDOW_HEIGHT - 44), "midleft", "ui")

            cl_hit = pygame.Rect(WINDOW_WIDTH - 168, WINDOW_HEIGHT - 64, 116, 40)
            self._buttons.append((cl_hit, "toggle_hub_classic", {}))
            self._txt(screen, "经典六关", 16, WHITE if cl_hit.collidepoint(self._mouse_pos) else SILVER, cl_hit.center, "center", "ui", shadow=True)
            return

        # Secondary Classic 6-Stage monochrome view (for course defense!)
        self._draw_underline_title(screen, "经典六关", 64, 58, size=50, rule_w=86)
        cols, cw, ch, gx, gy = 3, 366, 178, 28, 24
        x0 = (WINDOW_WIDTH - (cols * cw + (cols - 1) * gx)) // 2
        y0 = 176
        for idx, st in enumerate(SHOWDOWN_STAGES):
            row, col = divmod(idx, cols)
            r = pygame.Rect(x0 + col * (cw + gx), y0 + row * (ch + gy), cw, ch)
            status, gap, _p1m, _bm = camp.check_stage_access(idx)
            playable = status in ("ok", "suppressed")
            hov = r.collidepoint(self._mouse_pos) and playable
            self._buttons.append((r, "open_showdown_prep" if playable else "noop_locked", {"stage_idx": idx}))
            self._draw_frosted_glass(screen, r, radius=18, tint_top=48 if hov else 28, dark_wash=96 if playable else 156, rim_alpha=215 if hov else 96, rim_w=2 if hov else 1)
            draw_hero_portrait(screen, st.boss_hero_id, (r.x + 56, r.y + 62), size=62, ring_color=WHITE if playable else (96, 98, 104))
            self._txt(screen, f"第 {st.stage_index} 关 · {st.boss_name}", 24, WHITE if playable else MUTED, (r.x + 104, r.y + 34), "topleft", "brush", True)
            self._txt(screen, f"{FLOOR_LAYOUTS[st.floor_id].name_cn} · Lv.{st.req_level}", 14, SILVER if playable else MUTED, (r.x + 104, r.y + 70), "topleft", "ui")
            st_tag = "可迎战" if status == "ok" else (f"越级 -{gap}" if status == "suppressed" else (f"需 Lv.{max(1, st.req_level - 5)}" if status == "hard_locked" else "未解锁"))
            self._txt(screen, st_tag, 14, WHITE if status == "ok" else SILVER, (r.x + 28, r.bottom - 30), "midleft", "ui", True)
            if playable:
                self._txt(screen, "整备 →", 15, WHITE if hov else SILVER, (r.right - 26, r.bottom - 30), "midright", "ui", hov)

        self._draw_white_pill_btn(screen, pygame.Rect(64, 622, 208, 48), "返回无尽塔", "toggle_hub_classic", font_size=18)
        esc_hit = pygame.Rect(WINDOW_WIDTH - 196, 628, 132, 38)
        self._buttons.append((esc_hit, "back_menu", {}))
        self._txt(screen, "返回主页", 16, WHITE if esc_hit.collidepoint(self._mouse_pos) else SILVER, esc_hit.center, "center", "ui")

    # ------------------------------------------------------------------
    # SAMPLE-PREP-V5 SHOWDOWN PREP (docs/ui-mockups/sample-prep-v5.png)
    # ------------------------------------------------------------------
    def _render_showdown_prep(
        self,
        screen: pygame.Surface,
        camp: Optional[ShowdownCampaign],
        sel_hero: str,
        sel_weapon: str,
    ) -> None:
        screen.blit(self._get_sub_bg(), (0, 0))
        self._draw_embers(screen)
        if camp is None:
            camp = ShowdownCampaign()

        s_idx = max(0, min(len(SHOWDOWN_STAGES) - 1, self.selected_stage_idx))
        st = SHOWDOWN_STAGES[s_idx]
        hs_sel = get_hero_spec(sel_hero)

        # Clean black bottom tray band like sample-prep-v5.png
        pygame.draw.rect(screen, (8, 9, 12), (0, 504, WINDOW_WIDTH, WINDOW_HEIGHT - 504))
        pygame.draw.line(screen, (48, 50, 56), (0, 504), (WINDOW_WIDTH, 504), 1)

        # Top-left Boss mini-avatar + name + crisp white bar
        draw_hero_portrait(screen, st.boss_hero_id, (82, 54), size=50, ring_color=WHITE)
        self._txt(screen, f"第 {st.stage_index} 关 · {st.boss_name}", 24, WHITE, (124, 34), "topleft", "brush", True, shadow=True)
        b_bar = pygame.Rect(124, 68, 224, 6)
        pygame.draw.rect(screen, (52, 56, 66), b_bar, border_radius=3)
        pygame.draw.rect(screen, WHITE, (b_bar.x, b_bar.y, int(b_bar.w * 0.56), b_bar.h), border_radius=3)

        # Top-right minimal level + thin white bar
        self._txt(screen, f"Lv.{camp.player_level}", 20, WHITE, (WINDOW_WIDTH - 64, 36), "topright", "ui", True, shadow=True)
        xp_bar = pygame.Rect(WINDOW_WIDTH - 252, 68, 188, 4)
        pygame.draw.rect(screen, (58, 60, 68), xp_bar, border_radius=2)
        xf = min(1.0, camp.player_xp / max(1, camp.next_level_xp))
        pygame.draw.rect(screen, WHITE, (xp_bar.x, xp_bar.y, max(8, int(xp_bar.w * xf)), xp_bar.h), border_radius=2)

        # LEFT: Monumental white-rimmed circular portrait + hero name + [F] / [V] keycaps!
        pc = (272, 266)
        draw_hero_portrait(screen, sel_hero, pc, size=188, ring_color=WHITE)
        self._txt(screen, hs_sel.name, 48, WHITE, (pc[0], 392), "center", "brush", True, shadow=True)
        self._txt(screen, hs_sel.role, 15, SILVER, (pc[0], 438), "center", "ui")

        # [F] skill & [V] ult minimal keycap row (hover >= 0.4s shows detail!)
        f_box = pygame.Rect(138, 466, 128, 30)
        self._draw_keycap(screen, "F", (f_box.x + 14, f_box.centery), "center", size=14, min_w=24)
        self._txt(screen, hs_sel.f_name, 16, WHITE, (f_box.x + 36, f_box.centery), "midleft", "ui", True)
        if f_box.collidepoint(self._mouse_pos):
            self._queue_tooltip(f"prep_f_{sel_hero}", f"F · {hs_sel.f_name}", hs_sel.f_desc)
        v_box = pygame.Rect(286, 466, 146, 30)
        self._draw_keycap(screen, "V", (v_box.x + 14, v_box.centery), "center", size=14, min_w=24)
        self._txt(screen, hs_sel.v_name, 16, WHITE, (v_box.x + 36, v_box.centery), "midleft", "ui", True)
        if v_box.collidepoint(self._mouse_pos):
            self._queue_tooltip(f"prep_v_{sel_hero}", f"V · {hs_sel.v_name}", hs_sel.v_desc)

        # Bottom-left circular back button + 3 hero mini-portraits
        back_r = pygame.Rect(52, 608, 52, 52)
        self._buttons.append((back_r, "open_showdown_hub", {}))
        pygame.draw.circle(screen, (28, 30, 36) if back_r.collidepoint(self._mouse_pos) else (12, 13, 16), back_r.center, 26)
        pygame.draw.circle(screen, WHITE, back_r.center, 26, 2)
        cx_b, cy_b = back_r.center
        pygame.draw.lines(screen, WHITE, False, [(cx_b + 9, cy_b), (cx_b - 9, cy_b)], 2)
        pygame.draw.lines(screen, WHITE, False, [(cx_b - 3, cy_b - 6), (cx_b - 9, cy_b), (cx_b - 3, cy_b + 6)], 2)

        hx = 148
        for hs in HERO_CATALOG:
            sel = hs.hero_id == sel_hero
            sz = 68 if sel else 56
            pr = pygame.Rect(hx - sz // 2, 598 - sz // 2, sz, sz + 34)
            self._buttons.append((pr, "select_hero", {"hero_id": hs.hero_id}))
            draw_hero_portrait(screen, hs.hero_id, (hx, 598), size=sz, ring_color=WHITE if sel else (82, 84, 92))
            self._txt(screen, hs.name, 14, WHITE if sel else SILVER, (hx, 646), "center", "ui", sel)
            if sel:
                pygame.draw.line(screen, WHITE, (hx - 24, 662), (hx + 24, 662), 3)
            if pr.collidepoint(self._mouse_pos):
                self._queue_tooltip(f"prep_hero_{hs.hero_id}", f"{hs.name} · {hs.role}", f"F {hs.f_name}：{hs.f_desc}\nV {hs.v_name}：{hs.v_desc}")
            hx += 108

        # RIGHT: 3 Stacked translucent white-frosted weapon cards with left-blended weapon art!
        wy = 128
        cw, ch = 492, 128
        wx = WINDOW_WIDTH - 54 - cw
        for ws in WEAPON_CATALOG:
            r = pygame.Rect(wx, wy, cw, ch)
            sel = ws.weapon_id == sel_weapon
            hov = r.collidepoint(self._mouse_pos)
            self._buttons.append((r, "select_weapon", {"weapon_id": ws.weapon_id}))
            self._draw_frosted_glass(
                screen, r, radius=18,
                tint_top=82 if sel else (54 if hov else 36),
                tint_bot=36 if sel else 18,
                dark_wash=42 if sel else 72,
                rim_alpha=240 if sel else (180 if hov else 118),
                rim_w=2 if sel else 1,
            )
            self._draw_weapon_card_art(screen, ws.weapon_id, r, art_w=172, radius=18)
            tx = r.x + 152
            self._txt(screen, ws.name, 30, WHITE, (tx, r.y + 18), "topleft", "brush", True, shadow=True)
            self._txt(screen, ws.trait_name, 14, SILVER, (tx + 82, r.y + 30), "topleft", "ui", False)
            if sel:
                self._draw_check(screen, (r.right - 28, r.y + 28), size=8)
            rv, sv, av = self._weapon_stats_norm(ws.weapon_id)
            self._draw_stat_bar(screen, tx, r.y + 72, 96, "距离", rv)
            self._draw_stat_bar(screen, tx + 112, r.y + 72, 96, "攻速", sv)
            self._draw_stat_bar(screen, tx + 224, r.y + 72, 96, "破罡", av)
            if hov:
                self._queue_tooltip(f"prep_wpn_{ws.weapon_id}", f"{ws.name} · {ws.trait_name}", ws.trait_desc)
            wy += ch + 6

        # Bottom-right Souljade monochrome 9-diamond bar + white pill CTA
        jy = 540
        jx = wx + 46
        self._txt(screen, "魂玉", 14, SILVER, (jx, jy), "midleft", "ui")
        for ji in range(len(SOULJADE_CATALOG)):
            owned = ji < len(camp.owned_jades)
            self._draw_diamond(screen, (jx + 58 + ji * 34, jy), 8, color=WHITE if owned else (112, 114, 122), filled=owned)
        self._txt(screen, f"{len(camp.owned_jades)}/{len(SOULJADE_CATALOG)}", 14, WHITE if camp.owned_jades else SILVER, (r.right - 22, jy), "midright", "ui", True)

        self._draw_white_pill_btn(
            screen, pygame.Rect(WINDOW_WIDTH - 54 - 278, 598, 278, 56),
            f"踏入第 {st.stage_index} 关", "launch_showdown_stage", {"stage_idx": s_idx},
            keycap="RET", font_size=22,
        )

    # ------------------------------------------------------------------
    # 02 DUEL SETUP (docs/ui-mockups/02-duel-setup.png)
    # ------------------------------------------------------------------
    def _render_duel_setup(self, screen: pygame.Surface) -> None:
        screen.blit(self._get_sub_bg(), (0, 0))
        # Dual-hero VS face-off (feathered P1 left + P2 right!)
        self._blit_feathered_hero(screen, self.setup_hero_id, side="left", height=720, alpha=232, x_offset=-40)
        p2_hero = "ji_canghai" if self.setup_hero_id != "ji_canghai" else "ning_hongye"
        self._blit_feathered_hero(screen, p2_hero, side="right", height=720, alpha=232, x_offset=40)
        # Soft bottom dark tray fade for crystal-clear weapon strip & tabs
        bot = pygame.Surface((WINDOW_WIDTH, 280), pygame.SRCALPHA)
        for y in range(280):
            u = y / 279.0
            pygame.draw.line(bot, (8, 9, 12, int(225 * (u ** 1.3))), (0, y), (WINDOW_WIDTH, y))
        screen.blit(bot, (0, WINDOW_HEIGHT - 280))
        self._draw_embers(screen)

        # Center header & VS
        self._txt(screen, "论剑台", 42, WHITE, (WINDOW_WIDTH // 2, 42), "center", "brush", True, shadow=True)
        self._txt(screen, "1 v 1", 16, SILVER, (WINDOW_WIDTH // 2, 86), "center", "ui")
        self._txt(screen, "VS", 72, WHITE, (WINDOW_WIDTH // 2, 268), "center", "ui", True, shadow=True)
        pygame.draw.line(screen, WHITE, (WINDOW_WIDTH // 2 - 66, 332), (WINDOW_WIDTH // 2 + 66, 332), 2)

        # Left P1 hero name + underline selector tabs
        hs1 = get_hero_spec(self.setup_hero_id)
        self._txt(screen, hs1.name, 42, WHITE, (94, 446), "topleft", "brush", True, shadow=True)
        self._txt(screen, hs1.role.split("·")[0].strip(), 15, SILVER, (96, 494), "topleft", "ui")
        hx = 94
        for hs in HERO_CATALOG:
            sel = hs.hero_id == self.setup_hero_id
            tw = get_font(18, "ui", sel).size(hs.name)[0]
            hr = pygame.Rect(hx, 524, tw + 8, 32)
            self._buttons.append((hr, "setup_hero", {"hero_id": hs.hero_id}))
            self._txt(screen, hs.name, 18, WHITE if sel else SILVER, (hx, 538), "midleft", "ui", sel, shadow=True)
            if sel:
                pygame.draw.line(screen, WHITE, (hx, 556), (hx + tw, 556), 3)
            hx += tw + 34

        # Right P2 AI tier selector tabs
        ai_labels = {
            AIMode.RULE_FSM: "规则 AI",
            AIMode.CHEAT_0MS: "读指令 AI",
            AIMode.FAIR_200MS_PPO: "公平 AI",
        }
        hs2 = get_hero_spec(p2_hero)
        self._txt(screen, hs2.name, 42, WHITE, (WINDOW_WIDTH - 94, 446), "topright", "brush", True, shadow=True)
        self._txt(screen, ai_labels[self.setup_ai_mode], 15, SILVER, (WINDOW_WIDTH - 94, 494), "topright", "ui")
        ax = WINDOW_WIDTH - 94
        for mode in (AIMode.FAIR_200MS_PPO, AIMode.CHEAT_0MS, AIMode.RULE_FSM):
            lab = ai_labels[mode]
            sel = self.setup_ai_mode == mode
            tw = get_font(18, "ui", sel).size(lab)[0]
            ar = pygame.Rect(ax - tw - 4, 524, tw + 8, 32)
            self._buttons.append((ar, "setup_ai", {"mode": mode}))
            self._txt(screen, lab, 18, WHITE if sel else SILVER, (ax, 538), "midright", "ui", sel, shadow=True)
            if sel:
                pygame.draw.line(screen, WHITE, (ax - tw, 556), (ax, 556), 3)
            ax -= tw + 34

        pygame.draw.line(screen, (96, 98, 106), (64, 566), (WINDOW_WIDTH - 64, 566), 1)

        # Bottom 3 compact weapon-art strips (`距离 / 攻速 / 破罡`!)
        wx = 64
        for ws in WEAPON_CATALOG:
            wr = pygame.Rect(wx, 582, 276, 86)
            sel = ws.weapon_id == self.setup_weapon_id
            self._buttons.append((wr, "setup_weapon", {"weapon_id": ws.weapon_id}))
            self._draw_weapon_card_art(screen, ws.weapon_id, wr, art_w=132, radius=10)
            tx = wr.x + 114
            self._txt(screen, ws.name, 22, WHITE if sel else SILVER, (tx, wr.y + 8), "topleft", "brush", True, shadow=True)
            self._txt(screen, ws.trait_name.split("/")[0].strip(), 13, SILVER if sel else MUTED, (tx, wr.y + 34), "topleft", "ui")
            rv, sv, av = self._weapon_stats_norm(ws.weapon_id)
            self._draw_stat_bar(screen, tx, wr.y + 52, 46, "距离", rv)
            self._draw_stat_bar(screen, tx + 54, wr.y + 52, 46, "攻速", sv)
            self._draw_stat_bar(screen, tx + 108, wr.y + 52, 46, "破罡", av)
            if sel:
                pygame.draw.line(screen, WHITE, (wr.x, wr.bottom + 8), (wr.right, wr.bottom + 8), 3)
            wx += 296

        # Subtle compact floor cycle + F2/F4 chips top corners (preserving full features cleanly!)
        fl_btn = pygame.Rect(42, 30, 168, 34)
        self._buttons.append((fl_btn, "setup_floor_next", {}))
        self._draw_frosted_glass(screen, fl_btn, radius=17, tint_top=28, dark_wash=110, rim_alpha=110)
        self._txt(screen, FLOOR_LAYOUTS[self.setup_floor].name_cn, 14, WHITE, fl_btn.center, "center", "ui")

        for ci, (ck, clab, cval) in enumerate((("dda", "DDA", self.setup_dda), ("debug", "F2", self.setup_debug))):
            cr = pygame.Rect(WINDOW_WIDTH - 42 - (ci + 1) * 76 - ci * 10, 30, 76, 34)
            self._buttons.append((cr, "setup_toggle", {"key": ck}))
            self._draw_frosted_glass(screen, cr, radius=17, tint_top=68 if cval else 20, dark_wash=110, rim_alpha=190 if cval else 90)
            self._txt(screen, clab, 14, WHITE if cval else MUTED, cr.center, "center", "ui", cval)

        # Primary white pill CTA bottom-right
        self._draw_white_pill_btn(screen, pygame.Rect(WINDOW_WIDTH - 58 - 252, 594, 252, 56), "登台论剑", "launch_duel", keycap="RET", font_size=22)

    # ------------------------------------------------------------------
    # 03 CODEX (docs/ui-mockups/03-codex.png)
    # ------------------------------------------------------------------
    def _render_codex(self, screen: pygame.Surface) -> None:
        screen.blit(self._get_codex_bg(), (0, 0))
        self._draw_underline_title(screen, "剑谱图鉴", 64, 52, size=50, rule_w=72)

        # Underline tabs: 英雄 / 神兵 / 魂玉
        tabs = (("heroes", "英雄"), ("weapons", "神兵"), ("jades", "魂玉"))
        tx = 68
        for tid, tlab in tabs:
            sel = self._codex_tab == tid
            tw = get_font(19, "ui", sel).size(tlab)[0]
            tr = pygame.Rect(tx, 140, tw + 10, 36)
            self._buttons.append((tr, "codex_tab", {"tab": tid}))
            self._txt(screen, tlab, 19, WHITE if sel else SILVER, (tx, 156), "midleft", "ui", sel)
            if sel:
                pygame.draw.line(screen, WHITE, (tx, 174), (tx + tw, 174), 3)
            tx += tw + 42

        if self._codex_tab == "heroes":
            idx = max(0, min(len(HERO_CATALOG) - 1, self._codex_sel))
            sel_h = HERO_CATALOG[idx]
            self._blit_feathered_hero(screen, sel_h.hero_id, side="right", height=720, alpha=240, x_offset=60)
            y = 228
            for i, hs in enumerate(HERO_CATALOG):
                sel = i == idx
                hr = pygame.Rect(64, y - 6, 396, 68)
                self._buttons.append((hr, "codex_sel", {"idx": i}))
                self._txt(screen, f"{i + 1:02d}", 15, WHITE if sel else MUTED, (70, y + 18), "midleft", "ui", True)
                self._txt(screen, hs.name, 40 if sel else 34, WHITE if sel else SILVER, (124, y + 16), "midleft", "brush", sel, shadow=True)
                if sel:
                    self._txt(screen, hs.role, 15, SILVER, (124, y + 52), "topleft", "ui")
                    pygame.draw.line(screen, WHITE, (124, y + 78), (452, y + 78), 1)
                    y += 40
                y += 66
            # Right detail overlay (clean minimal keycaps + white bars!)
            self._txt(screen, sel_h.name, 38, WHITE, (880, 422), "topleft", "brush", True, shadow=True)
            self._draw_keycap(screen, "F", (898, 492), "center", size=14, min_w=26)
            self._txt(screen, sel_h.f_name, 18, WHITE, (928, 492), "midleft", "ui", True, shadow=True)
            self._txt(screen, f"{int(sel_h.f_cooldown_ticks / 60)}s", 14, SILVER, (1216, 492), "midright", "ui")
            self._draw_keycap(screen, "V", (898, 536), "center", size=14, min_w=26)
            self._txt(screen, sel_h.v_name, 18, WHITE, (928, 536), "midleft", "ui", True, shadow=True)
            self._txt(screen, f"{int(sel_h.v_duration_ticks / 60)}s", 14, SILVER, (1216, 536), "midright", "ui")
            self._draw_stat_bar(screen, 882, 582, 92, "生命", 0.72)
            self._draw_stat_bar(screen, 996, 582, 92, "攻速", 0.80 if sel_h.hero_id == "ji_canghai" else 0.68)
            self._draw_stat_bar(screen, 1110, 582, 92, "移速", 0.86 if sel_h.hero_id == "gu_qinghan" else 0.72)
        elif self._codex_tab == "weapons":
            idx = max(0, min(len(WEAPON_CATALOG) - 1, self._codex_sel))
            sel_w = WEAPON_CATALOG[idx]
            art = get_weapon_art_fade(sel_w.weapon_id, 620, 420, mode="hero_left")
            if art is not None:
                screen.blit(art, (600, 120))
            y = 228
            for i, ws in enumerate(WEAPON_CATALOG):
                sel = i == idx
                wr = pygame.Rect(64, y - 6, 396, 68)
                self._buttons.append((wr, "codex_sel", {"idx": i}))
                self._txt(screen, f"{i + 1:02d}", 15, WHITE if sel else MUTED, (70, y + 18), "midleft", "ui", True)
                self._txt(screen, ws.name, 40 if sel else 34, WHITE if sel else SILVER, (124, y + 16), "midleft", "brush", sel, shadow=True)
                if sel:
                    self._txt(screen, ws.trait_name, 15, SILVER, (124, y + 52), "topleft", "ui")
                    y += 32
                y += 66
            self._txt(screen, sel_w.name, 40, WHITE, (760, 444), "topleft", "brush", True, shadow=True)
            for li, ln in enumerate(wrap_cjk_text(sel_w.trait_desc, 15, 440, "ui", 3)):
                self._txt(screen, ln, 15, SILVER, (760, 502 + li * 24), "topleft", "ui")
            rv, sv, av = self._weapon_stats_norm(sel_w.weapon_id)
            self._draw_stat_bar(screen, 760, 586, 120, "距离", rv)
            self._draw_stat_bar(screen, 908, 586, 120, "攻速", sv)
            self._draw_stat_bar(screen, 1056, 586, 120, "破罡", av)
        else:  # Souljades monochrome glass grid
            cols, cw, ch, gx, gy = 3, 360, 118, 28, 20
            x0 = 68
            for i, jade in enumerate(SOULJADE_CATALOG):
                row, col = divmod(i, cols)
                jr = pygame.Rect(x0 + col * (cw + gx), 214 + row * (ch + gy), cw, ch)
                self._draw_frosted_glass(screen, jr, radius=18, tint_top=36, dark_wash=96, rim_alpha=128)
                rc = RARITY_JADE_COL.get(jade.rarity, SILVER)
                self._draw_diamond(screen, (jr.x + 34, jr.y + 38), 11, color=rc, filled=True)
                self._txt(screen, jade.name, 26, WHITE, (jr.x + 60, jr.y + 20), "topleft", "brush", True)
                self._txt(screen, jade.summary, 14, SILVER, (jr.x + 60, jr.y + 56), "topleft", "ui")
                if jr.collidepoint(self._mouse_pos):
                    self._queue_tooltip(f"codex_j_{jade.jade_id}", f"{jade.rarity} · {jade.name}", jade.detail)

        # Bottom quick weapon strip when in heroes tab (03-codex.png!)
        if self._codex_tab == "heroes":
            wx = 68
            for i, ws in enumerate(WEAPON_CATALOG):
                wr = pygame.Rect(wx, 578, 178, 86)
                self._buttons.append((wr, "codex_tab", {"tab": "weapons"}))
                self._draw_weapon_card_art(screen, ws.weapon_id, wr, art_w=108, radius=10)
                self._txt(screen, ws.name, 20, WHITE, (wr.x + 88, wr.y + 20), "topleft", "brush", True, shadow=True)
                self._txt(screen, ws.trait_name.split("/")[0].strip(), 13, SILVER, (wr.x + 88, wr.y + 48), "topleft", "ui")
                wx += 192

        self._draw_keycap(screen, "Esc", (WINDOW_WIDTH - 114, 58), "center", size=14, min_w=42)
        back_hit = pygame.Rect(WINDOW_WIDTH - 140, 38, 108, 40)
        self._buttons.append((back_hit, "back_prev", {}))
        self._txt(screen, "返回", 16, WHITE if back_hit.collidepoint(self._mouse_pos) else SILVER, (WINDOW_WIDTH - 80, 58), "midleft", "ui")

    # ------------------------------------------------------------------
    # 04 SETTINGS (docs/ui-mockups/04-settings.png)
    # ------------------------------------------------------------------
    def _render_settings(self, screen: pygame.Surface) -> None:
        screen.blit(self._get_sub_bg(), (0, 0))
        self._blit_feathered_hero(screen, "gu_qinghan", side="left", height=720, alpha=240, x_offset=-20)
        self._draw_embers(screen)

        # Right full-height frosted glass panel
        panel = pygame.Rect(742, 0, WINDOW_WIDTH - 742, WINDOW_HEIGHT)
        self._draw_frosted_glass(screen, panel, radius=0, tint_top=48, tint_bot=28, dark_wash=78, rim_alpha=110)
        self._draw_underline_title(screen, "系统设置", panel.x + 48, 56, size=48, rule_w=72)

        lx = panel.x + 48
        rx = panel.right - 48

        # Slider helper (clickable white track + knob!)
        for label, val, act, sy in (
            ("主音量", self.volume, "set_vol", 156),
            ("音效", self._sfx_volume, "set_sfx_vol", 216),
        ):
            self._txt(screen, label, 18, WHITE, (lx, sy), "midleft", "ui", True)
            tx0, tw = lx + 150, rx - 66 - (lx + 150)
            pygame.draw.line(screen, (112, 114, 122), (tx0, sy), (tx0 + tw, sy), 5)
            kx = tx0 + int(tw * max(0.0, min(1.0, val)))
            pygame.draw.line(screen, WHITE, (tx0, sy), (kx, sy), 5)
            pygame.draw.circle(screen, WHITE, (kx, sy), 11)
            for step in range(5):
                sv = step / 4.0
                hit = pygame.Rect(tx0 + int(sv * tw) - 22, sy - 18, 44, 36)
                self._buttons.append((hit, act, {"vol": sv}))
            self._txt(screen, f"{int(round(val * 100))}%", 15, SILVER, (rx, sy), "midright", "ui")

        # Pill toggles
        for label, on, act, ty in (
            ("自动索敌", self.auto_aim, "toggle_auto_aim", 278),
            ("AI 遥测", self.setup_debug, "setup_toggle", 336),
            ("慢动作演示", self.default_slowmo, "toggle_default_slowmo", 394),
        ):
            self._txt(screen, label, 18, WHITE, (lx, ty), "midleft", "ui", True)
            tr = pygame.Rect(rx - 66, ty - 17, 66, 34)
            self._buttons.append((tr, act, {"key": "debug"} if act == "setup_toggle" else {}))
            pygame.draw.rect(screen, (28, 30, 36), tr, border_radius=17)
            pygame.draw.rect(screen, WHITE if on else (138, 140, 148), tr, 1, border_radius=17)
            knob_x = tr.right - 17 if on else tr.x + 17
            pygame.draw.circle(screen, WHITE if on else (138, 140, 148), (knob_x, tr.centery), 12)
            pygame.draw.line(screen, (88, 90, 98), (lx, ty + 28), (rx, ty + 28), 1)

        # Clean Keycap Reference Grid (Space primary to avoid Windows Shift Sticky Keys!)
        self._txt(screen, "键位", 18, WHITE, (lx, 466), "midleft", "ui", True)
        self._draw_keycap(screen, "WASD", (lx + 28, 514), "center", size=14, min_w=58)
        self._txt(screen, "走位", 15, SILVER, (lx + 70, 514), "midleft", "ui")
        self._draw_keycap(screen, "Space", (lx + 244, 514), "center", size=14, min_w=64)
        self._txt(screen, "闪避", 15, SILVER, (lx + 290, 514), "midleft", "ui")
        self._draw_keycap(screen, "F / V", (lx + 24, 558), "center", size=13, min_w=50)
        self._txt(screen, "技能/奥义", 14, SILVER, (lx + 58, 558), "midleft", "ui")
        self._draw_keycap(screen, "I / `", (lx + 244, 558), "center", size=13, min_w=52)
        self._txt(screen, "AI透视", 14, SILVER, (lx + 280, 558), "midleft", "ui")
        self._txt(screen, "[5] 护甲粉末 · [F11] 切换全屏/窗口 · 开背包不暂停战斗", 12, MUTED, (lx, 592), "midleft", "ui")

        self._draw_white_pill_btn(screen, pygame.Rect(lx, 614, rx - lx, 56), "保存", "back_prev", keycap="RET", font_size=22)

    # ------------------------------------------------------------------
    # 05 SOULJADE PICK (docs/ui-mockups/05-souljade-pick.png)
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
    ) -> None:
        screen.blit(self._get_sub_bg(), (0, 0))
        self._draw_embers(screen)
        self._draw_underline_title(screen, "破关成功", 64, 50, size=50, rule_w=82)
        sub_line = cleared_title + (f"  ·  +{xp_gained} XP" if xp_gained > 0 else "")
        self._txt(screen, sub_line, 16, SILVER, (66, 128), "topleft", "ui")

        locked = self._souljade_lock_ticks > 0
        lock_frac = self._souljade_lock_ticks / max(1, self._souljade_lock_total)
        cw, ch, gap = 296, 488, 36
        total_w = len(choices) * cw + max(0, len(choices) - 1) * gap
        sx = (WINDOW_WIDTH - total_w) // 2
        for idx, jade in enumerate(choices):
            hov = pygame.Rect(sx + idx * (cw + gap), 164, cw, ch).collidepoint(self._mouse_pos)
            if hov:
                self._souljade_focus = idx
            sel = (idx == self._souljade_focus) and not locked
            r = pygame.Rect(sx + idx * (cw + gap), 146 if sel else 188, cw, ch if not sel else ch + 22)
            self._buttons.append((r, "pick_souljade", {"jade_id": jade.jade_id}))
            self._draw_frosted_glass(
                screen, r, radius=20,
                tint_top=92 if sel else 42,
                tint_bot=42 if sel else 18,
                dark_wash=48 if sel else 78,
                rim_alpha=245 if sel else 148,
                rim_w=2 if sel else 1,
            )
            if sel:
                self._draw_check(screen, (r.right - 28, r.y + 30), size=9)
            rc = RARITY_JADE_COL.get(jade.rarity, (236, 192, 86))
            # Crisp concentric diamond gem emblem!
            gc = (r.centerx, r.y + 112)
            self._draw_diamond(screen, gc, 48, color=rc, filled=False)
            self._draw_diamond(screen, gc, 26, color=rc, filled=True)
            # Vertical brush Souljade name (compact spacing for 4-char names like 连环绝影!)
            is_long = len(jade.name) >= 4
            ny = r.y + (186 if is_long else 206)
            pitch = 40 if is_long else 48
            fsz = 34 if is_long else 38
            for ch_name in jade.name:
                self._txt(screen, ch_name, fsz, WHITE, (r.centerx, ny), "center", "brush", True, shadow=True)
                ny += pitch
            self._txt(screen, jade.summary, 16, SILVER, (r.centerx, r.bottom - 118), "center", "ui", True)
            self._draw_diamond(screen, (r.centerx - 28, r.bottom - 80), 6, color=rc, filled=True)
            self._txt(screen, f"{jade.rarity}品", 14, SILVER, (r.centerx + 4, r.bottom - 80), "center", "ui")
            if locked:
                bar = pygame.Rect(r.x + 48, r.bottom - 42, r.w - 96, 8)
                pygame.draw.rect(screen, (64, 66, 72), bar, border_radius=4)
                pygame.draw.rect(screen, WHITE, (bar.x, bar.y, int(bar.w * (1.0 - lock_frac)), bar.h), border_radius=4)
            else:
                self._draw_keycap(screen, str(idx + 1), (r.centerx, r.bottom - 38), "center", size=14, min_w=28)
            if hov:
                self._queue_tooltip(f"sj_{jade.jade_id}", f"{jade.rarity} · {jade.name}", jade.detail)

        if boss_adapt_label:
            self._txt(screen, boss_adapt_label, 14, SILVER, (WINDOW_WIDTH - 64, 64), "topright", "ui")

    # ------------------------------------------------------------------
    # 07 PAUSE OVERLAY (docs/ui-mockups/07-pause.png)
    # ------------------------------------------------------------------
    def _render_pause_overlay(
        self,
        screen: pygame.Surface,
        sound_enabled: bool,
        game_mode: GameMode = GameMode.DUEL_1V1,
        tower_mode: bool = False,
        tower_floor: int = 1,
    ) -> None:
        # True full-screen heavy blur + darken of the live combat frame!
        try:
            sw, sh = WINDOW_WIDTH // 10, WINDOW_HEIGHT // 10
            blurred = pygame.transform.smoothscale(screen.copy(), (sw, sh))
            blurred = pygame.transform.smoothscale(blurred, (WINDOW_WIDTH, WINDOW_HEIGHT))
            screen.blit(blurred, (0, 0))
        except pygame.error:
            pass
        if self._dim_heavy is None:
            self._dim_heavy = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT), pygame.SRCALPHA)
            self._dim_heavy.fill((8, 9, 12, 168))
        screen.blit(self._dim_heavy, (0, 0))

        title = f"第 {tower_floor} 层暂歇" if tower_mode else ("试招暂歇" if game_mode == GameMode.DOJO_TUTORIAL else "论剑暂歇")
        self._draw_underline_title(screen, title, 64, 68, size=50, rule_w=64)
        self._draw_vertical_watermark(screen, "暂歇", WINDOW_WIDTH - 48, 152, size=20, alpha=210)

        items = [
            ("继续登塔" if tower_mode else "继续论剑", "resume"),
            ("重新开始", "restart"),
            ("剑谱图鉴", "open_codex"),
            (f"音效：{'开' if sound_enabled else '关'}", "toggle_mute"),
        ]
        if tower_mode:
            items.append(("保存并退出", "save_exit_tower"))
        items.append(("返回主页", "back_menu"))

        y = 228
        for idx, (lab, act) in enumerate(items):
            hit = pygame.Rect(60, y - 6, 360, 56)
            self._buttons.append((hit, act, {}))
            hov = hit.collidepoint(self._mouse_pos)
            active = hov or (idx == self._pause_focus and not any(pygame.Rect(60, 222 + j * 70, 360, 56).collidepoint(self._mouse_pos) for j in range(len(items))))
            if hov:
                self._pause_focus = idx
            self._txt(screen, f"{idx + 1:02d}", 14, WHITE if active else MUTED, (72, y + 20), "midleft", "ui", True)
            if active:
                pygame.draw.line(screen, WHITE, (108, y + 20), (132, y + 20), 3)
            self._txt(screen, lab, 36 if active else 32, WHITE if active else SILVER, (148 if active else 128, y + 20), "midleft", "brush", active, shadow=True)
            y += 70

        self._draw_keycap(screen, "Esc", (86, WINDOW_HEIGHT - 48), "center", size=14, min_w=42)
        self._txt(screen, "继续", 16, SILVER, (118, WINDOW_HEIGHT - 48), "midleft", "ui")

    # ------------------------------------------------------------------
    # 09 BACKPACK (docs/ui-mockups/09-backpack.png)
    # ------------------------------------------------------------------
    def _render_backpack(
        self,
        screen: pygame.Surface,
        inv: Optional[PlayerInventory],
        owned_jades: Sequence[str],
        heal_charges: int = 0,
        grapple_charges: int = 0,
        tower_floor: int = 1,
        armor_cur: float = 0.0,
        armor_max: float = 0.0,
        armor_powders: int = 0,
        live_combat: bool = False,
        backpack_notice: str = "",
    ) -> None:
        dim = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT), pygame.SRCALPHA)
        dim.fill((8, 9, 12, 92 if live_combat else 198))
        screen.blit(dim, (0, 0))
        if not live_combat:
            self._blit_feathered_hero(screen, "ning_hongye", side="left", height=720, alpha=236, x_offset=-20)

        if inv is None:
            inv = PlayerInventory()

        # Right full-height translucent monochrome frosted drawer (live combat stays visible on left!)
        panel = pygame.Rect(654, 0, WINDOW_WIDTH - 654, WINDOW_HEIGHT)
        self._draw_frosted_glass(screen, panel, radius=0, tint_top=38, tint_bot=18, dark_wash=108 if live_combat else 124, rim_alpha=120)
        lx, rx = panel.x + 42, panel.right - 42

        self._draw_underline_title(screen, "行囊", lx, 34, size=46, rule_w=48)
        fl_txt = f"第 {tower_floor} 层" + (" · 战斗实时中" if live_combat else "")
        self._txt(screen, fl_txt, 14, (255, 206, 152) if live_combat else SILVER, (lx + 118, 60), "midleft", "ui", live_combat)
        self._draw_keycap(screen, "Tab", (rx - 22, 58), "center", size=14, min_w=48)
        tab_hit = pygame.Rect(rx - 50, 38, 56, 40)
        self._buttons.append((tab_hit, "resume", {}))

        # Compact Armor status strip
        arm_rar = inv.armor_rarity or "white"
        ars = get_rarity_spec(arm_rar if arm_rar != "none" else "white")
        amax = armor_max if armor_max > 0 else get_armor_max(arm_rar)
        acur = armor_cur if armor_max > 0 else amax
        arm_r = pygame.Rect(lx, 96, rx - lx, 30)
        pygame.draw.rect(screen, (20, 22, 28, 220), arm_r, border_radius=8)
        pygame.draw.rect(screen, ars.color, arm_r, 1, border_radius=8)
        self._draw_diamond(screen, (arm_r.x + 16, arm_r.centery), 6, color=ars.color, filled=True)
        self._txt(screen, f"{ars.label_cn}品护甲  {int(acur)}/{int(amax)}", 13, WHITE, (arm_r.x + 30, arm_r.centery), "midleft", "ui", True)
        if amax > 0:
            ab = pygame.Rect(arm_r.right - 220, arm_r.centery - 4, 204, 8)
            pygame.draw.rect(screen, (42, 46, 56), ab, border_radius=4)
            pygame.draw.rect(screen, ars.color, (ab.x, ab.y, int(ab.w * min(1.0, max(0.0, acur / amax))), ab.h), border_radius=4)

        # Top 2 Equipped Weapon Slots (clean blended art cards!)
        sy = 138
        for s_idx in (0, 1):
            sr = pygame.Rect(lx, sy, rx - lx, 90)
            item = inv.slots[s_idx]
            active = inv.active_slot == s_idx
            self._draw_weapon_card_art(screen, item.weapon_id if item else "hengdao", sr, art_w=186, radius=10) if item else None
            if item is not None:
                rs = get_rarity_spec(item.rarity)
                ws = get_weapon_spec(item.weapon_id)
                self._buttons.append((pygame.Rect(sr.x, sr.y, sr.w - 86, sr.h), "bag_swap_slot" if not active else "noop_locked", {"slot_idx": s_idx}))
                self._txt(screen, ws.name, 28, WHITE, (sr.x + 200, sr.y + 18), "topleft", "brush", True, shadow=True)
                self._draw_diamond(screen, (sr.x + 208, sr.y + 62), 6, color=rs.color, filled=True)
                self._txt(screen, f"{rs.label_cn}品", 14, SILVER, (sr.x + 222, sr.y + 62), "midleft", "ui")
                if active:
                    self._draw_check(screen, (sr.right - 26, sr.y + 24), size=8)
                drop_r = pygame.Rect(sr.right - 56, sr.bottom - 32, 48, 24)
                self._buttons.append((drop_r, "bag_drop_slot", {"slot_idx": s_idx}))
                self._txt(screen, "丢弃", 13, WHITE if drop_r.collidepoint(self._mouse_pos) else MUTED, drop_r.center, "center", "ui")
            else:
                self._txt(screen, f"[{s_idx + 1}] 空", 18, MUTED, sr.center, "center", "ui")
            pygame.draw.line(screen, WHITE if active else (112, 114, 122), (sr.x, sr.bottom + 8), (sr.right, sr.bottom + 8), 2 if active else 1)
            sy += 110

        # Middle Toggle Header: 行囊 X/8 (weapons + consumable stacks!)  |  魂玉 X/6
        t_y = 364
        w_tab_r = pygame.Rect(lx, t_y - 4, 196, 30)
        j_tab_r = pygame.Rect(lx + 210, t_y - 4, 152, 30)
        self._buttons.append((w_tab_r, "bag_toggle_jades", {}))
        self._buttons.append((j_tab_r, "bag_toggle_jades", {}))
        self._txt(screen, f"行囊格  {inv.used_bag_slots}/{MAX_BAG_WEAPONS}", 15, WHITE if not self._bag_show_jades else MUTED, (lx, t_y + 10), "midleft", "ui", not self._bag_show_jades)
        self._txt(screen, f"魂玉  {len(inv.equipped_jades)}/{MAX_EQUIPPED_SOULJADES}", 15, WHITE if self._bag_show_jades else MUTED, (lx + 214, t_y + 10), "midleft", "ui", self._bag_show_jades)

        if not self._bag_show_jades:
            # 4x2 combined grid: weapons first, then reserve consumable stacks!
            cols, cw, ch, gx, gy = 4, 128, 94, 10, 10
            total_cells = len(inv.bag) + len(inv.bag_consumables)
            sel_i = max(0, min(max(0, total_cells - 1), self._bag_sel_idx))
            for bi in range(8):
                row, col = divmod(bi, cols)
                br = pygame.Rect(lx + col * (cw + gx), 402 + row * (ch + gy), cw, ch)
                pygame.draw.rect(screen, (64, 66, 74), br, 1, border_radius=8)
                if bi < len(inv.bag):
                    it = inv.bag[bi]
                    rs = get_rarity_spec(it.rarity)
                    ws = get_weapon_spec(it.weapon_id)
                    self._buttons.append((br, "bag_sel", {"idx": bi}))
                    art = get_weapon_art_fade(it.weapon_id, cw - 2, ch - 2, mode="card_left")
                    if art is not None:
                        screen.blit(art, (br.x + 1, br.y + 1))
                    if bi == sel_i:
                        pygame.draw.rect(screen, WHITE, br, 2, border_radius=8)
                    self._txt(screen, ws.name, 16, WHITE, (br.x + 10, br.bottom - 18), "midleft", "brush", True, shadow=True)
                    self._draw_diamond(screen, (br.right - 16, br.bottom - 18), 5, color=rs.color, filled=True)
                elif bi < total_cells:
                    ci = bi - len(inv.bag)
                    st = inv.bag_consumables[ci]
                    kind = str(st.get("kind", "heal"))
                    cnt = int(st.get("count", 1) or 1)
                    lbl = CONSUMABLE_LABELS.get(kind, kind)
                    ccol = C["heal_jade"] if kind == "heal" else (C["grapple_cyan"] if kind == "grapple" else C["blue_focus"])
                    pygame.draw.rect(screen, (26, 30, 38, 224), br.inflate(-2, -2), border_radius=7)
                    self._buttons.append((br, "bag_sel", {"idx": bi}))
                    if bi == sel_i:
                        pygame.draw.rect(screen, WHITE, br, 2, border_radius=8)
                    self._draw_diamond(screen, (br.centerx, br.centery - 12), 11, color=ccol, filled=True)
                    self._txt(screen, lbl, 13, WHITE, (br.centerx, br.centery + 12), "center", "ui", True)
                    self._txt(screen, f"×{cnt}", 12, ccol, (br.right - 10, br.y + 14), "topright", "ui", True)
            if total_cells > 0:
                ay = 604
                if sel_i < len(inv.bag):
                    self._draw_white_pill_btn(screen, pygame.Rect(lx, ay, 118, 32), "装主位[1]", "bag_equip", {"bag_idx": sel_i, "slot_idx": 0}, font_size=14)
                    self._draw_white_pill_btn(screen, pygame.Rect(lx + 128, ay, 118, 32), "装副位[2]", "bag_equip", {"bag_idx": sel_i, "slot_idx": 1}, font_size=14)
                    dr = pygame.Rect(lx + 260, ay, 82, 32)
                    self._buttons.append((dr, "bag_drop", {"bag_idx": sel_i}))
                    self._txt(screen, "丢弃", 14, WHITE if dr.collidepoint(self._mouse_pos) else SILVER, dr.center, "center", "ui")
                else:
                    ci = sel_i - len(inv.bag)
                    self._draw_white_pill_btn(screen, pygame.Rect(lx, ay, 152, 32), "补入快捷栏", "bag_use_consumable", {"idx": ci}, font_size=14)
                    dr = pygame.Rect(lx + 166, ay, 82, 32)
                    self._buttons.append((dr, "bag_drop_consumable", {"idx": ci}))
                    self._txt(screen, "丢弃", 14, WHITE if dr.collidepoint(self._mouse_pos) else SILVER, dr.center, "center", "ui")
            if backpack_notice:
                self._txt(screen, backpack_notice, 12, (255, 214, 152), (rx, 620), "midright", "ui", True)
        else:
            # Clean 6-slot Souljade loadout + spare list
            for ji in range(MAX_EQUIPPED_SOULJADES):
                row, col = divmod(ji, 3)
                jr = pygame.Rect(lx + col * 182, 404 + row * 68, 174, 58)
                pygame.draw.rect(screen, (72, 74, 82), jr, 1, border_radius=12)
                if ji < len(inv.equipped_jades):
                    jid = inv.equipped_jades[ji]
                    js = SOULJADE_BY_ID.get(jid)
                    if js is not None:
                        self._buttons.append((jr, "jade_unequip", {"jade_id": jid}))
                        self._draw_diamond(screen, (jr.x + 20, jr.centery), 6, color=RARITY_JADE_COL.get(js.rarity, WHITE), filled=True)
                        self._txt(screen, js.name, 18, WHITE, (jr.x + 36, jr.centery), "midleft", "brush", True)
            if inv.spare_jades:
                can_eq = len(inv.equipped_jades) < MAX_EQUIPPED_SOULJADES
                for si, jid in enumerate(inv.spare_jades[:3]):
                    js = SOULJADE_BY_ID.get(jid)
                    if js is None:
                        continue
                    sr = pygame.Rect(lx + si * 182, 554, 174, 48)
                    self._buttons.append((sr, "jade_equip" if can_eq else "noop_locked", {"jade_id": jid}))
                    pygame.draw.rect(screen, WHITE if can_eq else (88, 90, 98), sr, 1, border_radius=12)
                    self._txt(screen, f"+ {js.name}", 16, WHITE if can_eq else MUTED, sr.center, "center", "ui")

        # Bottom supplies row with explicit caps (09-backpack.png!)
        pygame.draw.line(screen, (78, 80, 88), (lx, 650), (rx, 650), 1)
        sup_x = lx
        for lab, cnt, cap in (
            ("凝血丸", heal_charges, MAX_HEAL_PILLS),
            ("飞索", grapple_charges, MAX_GRAPPLE_SPOOLS),
            ("护甲粉", armor_powders, MAX_ARMOR_POWDERS),
        ):
            full = cnt >= cap
            self._draw_diamond(screen, (sup_x + 8, 682), 7, color=C["ochre_gold"] if full else SILVER, filled=full)
            self._txt(screen, f"{lab} {cnt}/{cap}" + ("(满)" if full else ""), 14, (255, 214, 152) if full else WHITE, (sup_x + 22, 682), "midleft", "ui", full)
            sup_x += 178

    # ------------------------------------------------------------------
    # 10 LOOT BOX (docs/ui-mockups/10-loot-box.png)
    # ------------------------------------------------------------------
    def _render_loot_box(
        self,
        screen: pygame.Surface,
        loot_data: Optional[Dict[str, Any]],
        tower_floor: int = 1,
        inventory: Optional[PlayerInventory] = None,
    ) -> None:
        screen.blit(self._get_sub_bg(), (0, 0))
        ld = loot_data or {}
        taken = bool(ld.get("taken", False))
        weapon_taken = bool(ld.get("weapon_taken", taken))
        overflow_msg = str(ld.get("overflow_msg", ""))
        w_id = str(ld.get("weapon_id", DEFAULT_WEAPON_ID))
        w_rar = str(ld.get("rarity", "white"))
        jade_spec: Optional[SouljadeSpec] = ld.get("jade_spec")
        pills = int(ld.get("pills", 1))
        spools = int(ld.get("spools", 2))
        powders = int(ld.get("armor_powders", 0))
        armor_rarity = ld.get("armor_rarity")
        armor_taken = bool(ld.get("armor_taken", False))
        is_ms = bool(ld.get("is_milestone", False))
        medkit_hp = int(ld.get("medkit_hp", 220))
        xp_gained = int(ld.get("xp_gained", 0))
        bag_full = (
            inventory is not None
            and all(s is not None for s in inventory.slots)
            and inventory.used_bag_slots >= MAX_BAG_WEAPONS
        )

        # Oversized dark-blended weapon art filling the left half (10-loot-box.png!)
        art = get_weapon_art_fade(w_id, 660, 720, mode="hero_left")
        if art is not None:
            screen.blit(art, (0, 0))
        self._draw_embers(screen)

        self._draw_underline_title(screen, "十层大关魂冢" if is_ms else "首领魂冢", 58, 48, size=48, rule_w=82)
        self._txt(screen, f"+{xp_gained} XP" + (" (2.5×大关加成)" if is_ms else ""), 16, (255, 224, 142) if is_ms else SILVER, (62, 124), "topleft", "ui")

        # Bottom-left weapon name + rarity diamond
        rs = get_rarity_spec(w_rar)
        ws = get_weapon_spec(w_id)
        self._txt(screen, ws.name, 56, WHITE, (58, 562), "topleft", "brush", True, shadow=True)
        self._draw_diamond(screen, (70, 646), 8, color=rs.color, filled=True)
        self._txt(screen, f"{rs.label_cn}品   {ws.trait_name.split('/')[0].strip()}", 16, SILVER, (90, 646), "midleft", "ui")

        # Subtle right-side dark gradient behind supply rows so +1 / +2 / +220 HP pop cleanly!
        rshade = pygame.Surface((620, WINDOW_HEIGHT), pygame.SRCALPHA)
        for xx in range(620):
            u = xx / 619.0
            pygame.draw.line(rshade, (8, 9, 12, int(148 * (u ** 1.15))), (xx, 0), (xx, WINDOW_HEIGHT))
        screen.blit(rshade, (WINDOW_WIDTH - 620, 0))
        # Right minimalist supply list
        rx0, rx1 = 748, WINDOW_WIDTH - 64
        self._txt(screen, "补给与防具", 15, SILVER, (rx0, 146), "topleft", "ui")
        rows: List[Tuple[str, str, Color]] = [
            ("凝血丸", f"+{pills}", SILVER),
            ("飞索线轴", f"+{spools}", SILVER),
            ("护甲粉末", f"+{powders}", C["blue_focus"]),
            ("返魂药包", f"+{medkit_hp} HP", SILVER),
        ]
        if armor_rarity:
            ars = get_rarity_spec(str(armor_rarity))
            amax = int(get_armor_max(str(armor_rarity)))
            rows.append((f"{ars.label_cn}品护甲", "已穿戴" if armor_taken else f"甲 {amax}", ars.color))
        if jade_spec is not None:
            rows.append((jade_spec.name, f"{jade_spec.rarity}品魂玉", RARITY_JADE_COL.get(jade_spec.rarity, WHITE)))
        ry = 192
        row_step = 58 if len(rows) >= 5 else 66
        for rlab, rval, dcol in rows:
            self._draw_diamond(screen, (rx0 + 10, ry), 9, color=dcol, filled=(dcol != SILVER))
            self._txt(screen, rlab, 25, WHITE, (rx0 + 36, ry), "midleft", "brush", True, shadow=True)
            self._txt(screen, rval, 15, (255, 226, 152) if dcol != SILVER else SILVER, (rx1, ry), "midright", "ui")
            pygame.draw.line(screen, (112, 114, 122), (rx0, ry + 29), (rx1, ry + 29), 1)
            ry += row_step

        # Optional one-click armor equip button if armor dropped and not auto-equipped
        if armor_rarity and not armor_taken:
            ae_r = pygame.Rect(rx0, max(ry - 8, 480), 146, 32)
            self._draw_white_pill_btn(screen, ae_r, "穿戴/换甲", "loot_equip_armor", font_size=14)

        # Bag-full warning or overflow notice (loud explicit message — never silent swallow!)
        if overflow_msg or (bag_full and not weapon_taken):
            msg = overflow_msg or f"【已达上限】行囊已满 ({inventory.used_bag_slots if inventory else MAX_BAG_WEAPONS}/{MAX_BAG_WEAPONS})"
            wb = pygame.Rect(rx0, 524, rx1 - rx0, 48)
            pygame.draw.rect(screen, (72, 24, 22, 232), wb, border_radius=10)
            pygame.draw.rect(screen, C["ochre_gold"], wb, 1, border_radius=10)
            pad_r = 152 if (bag_full and not weapon_taken) else 44
            lines = wrap_cjk_text(msg, 12, wb.w - pad_r, "ui", max_lines=2)
            start_y = wb.centery if len(lines) == 1 else wb.y + 15
            for li, ln in enumerate(lines):
                self._txt(screen, ln, 12, (255, 226, 168), (wb.x + 14, start_y + li * 17), "midleft", "ui", False)
            if bag_full and not weapon_taken:
                sw_r = pygame.Rect(wb.right - 134, wb.y + 10, 124, 28)
                self._buttons.append((sw_r, "loot_swap_weapon", {}))
                self._txt(screen, "替换当前手持", 13, WHITE, sw_r.center, "center", "ui", True)

        # Bottom-right pure looting CTAs (NO continue/exit button inside Loot Box!)
        take_hit = pygame.Rect(rx0 - 20, 608, 168, 48)
        self._buttons.append((take_hit, "noop_locked" if taken else "loot_take_all", {}))
        self._txt(screen, "已全部舔包" if taken else "一键舔包", 18, MUTED if taken else WHITE, (rx0 + 62, 632), "midright", "ui", not taken)
        if not taken:
            self._draw_keycap(screen, "E", (rx0 + 96, 632), "center", size=14, min_w=28)

        self._draw_white_pill_btn(screen, pygame.Rect(rx1 - 266, 604, 266, 56), "关闭魂冢", "resume", keycap="RET", font_size=22)

    # ------------------------------------------------------------------
    # 11 PORTAL CONFIRM (docs/ui-mockups/11-portal-confirm.png)
    # ------------------------------------------------------------------
    def _render_portal_confirm(
        self,
        screen: pygame.Surface,
        tower_floor: int = 1,
        loot_data: Optional[Dict[str, Any]] = None,
    ) -> None:
        screen.blit(self._get_sub_bg(), (0, 0))
        delta = int((loot_data or {}).get("portal_delta", 1))
        nxt_fl = max(1, tower_floor + delta)
        bs = build_tower_floor_boss(nxt_fl)
        rs = get_rarity_spec(bs.boss_rarity)
        self._blit_feathered_hero(screen, bs.boss_hero_id, side="right", height=720, alpha=238, x_offset=60)
        self._draw_embers(screen)

        self._draw_vertical_watermark(screen, "传送门", 52, 118, size=20, alpha=205)
        self._draw_underline_title(screen, "踏入传送门" if delta > 0 else "返回上一层", 112, 108, size=50, rule_w=0)

        # Wide bottom rounded frosted-glass pill bar (11-portal-confirm.png!)
        bar = pygame.Rect(190, 562, 900, 102)
        self._draw_frosted_glass(screen, bar, radius=30, tint_top=68, tint_bot=28, dark_wash=72, rim_alpha=185)
        draw_hero_portrait(screen, bs.boss_hero_id, (bar.x + 62, bar.centery), size=68, ring_color=WHITE)
        self._txt(screen, f"第 {nxt_fl} 层 · {bs.boss_name}", 28, WHITE, (bar.x + 116, bar.centery - 14), "midleft", "brush", True, shadow=True)
        self._draw_diamond(screen, (bar.x + 124, bar.centery + 20), 6, color=rs.color, filled=True)
        self._txt(screen, f"推荐 Lv.{bs.req_level} · 掉落 {rs.label_cn}品+", 14, SILVER, (bar.x + 140, bar.centery + 20), "midleft", "ui")

        # Stay button + Esc keycap
        stay_hit = pygame.Rect(bar.right - 418, bar.centery - 22, 146, 44)
        self._buttons.append((stay_hit, "resume", {}))
        self._txt(screen, "暂留本层", 18, WHITE if stay_hit.collidepoint(self._mouse_pos) else SILVER, (stay_hit.x + 8, bar.centery), "midleft", "ui")
        self._draw_keycap(screen, "Esc", (stay_hit.right - 22, bar.centery), "center", size=14, min_w=42)

        self._draw_white_pill_btn(
            screen, pygame.Rect(bar.right - 252, bar.centery - 28, 224, 56),
            "确认登层" if delta > 0 else "确认返层", "portal_confirm_next", keycap="RET", font_size=22,
        )
