"""Cinematic Dark-Dusk Sumi-e renderer for BLADE-MIND v2.5 (1280x720, pure view layer).

Default mode renders a FULL-SCREEN 1280x720 battlefield with zero clutter or AI spoilers.
Pressing ``F2`` (or clicking the top-right ``AI透视`` pill) slides out the translucent
obsidian-ink AI telemetry drawer while illuminating the -200ms ghost & LOS rays.
"""

from __future__ import annotations

import dataclasses
import glob
import math
import os
import random
import re
from collections import deque
from dataclasses import dataclass
from typing import Any, Deque, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pygame

from blade_mind.client.input_handler import (
    AI_DRAWER_TOGGLE_BTN,
    GRAPPLE_CLICK_SLACK,
    RESULT_CARD_MENU_BTN,
    RESULT_CARD_REPORT_BTN,
    RESULT_CARD_RESTART_BTN,
)
from blade_mind.core.config import (
    ARENA_CENTER,
    ARENA_HEIGHT,
    ARENA_RADIUS,
    ARENA_WIDTH,
    BAMBOO_REVEAL_DIST,
    BLADE_SHRINE_RADIUS,
    BLUE_1,
    BLUE_2,
    BREAK_COOLDOWN_TICKS,
    BREAK_RADIUS,
    CHARGE_TIER1_TICKS,
    CHARGE_TIER2_TICKS,
    COLOR_PALETTE,
    DISARM_DURATION_TICKS,
    EXECUTION_SPEC,
    GRAPPLE_COOLDOWN_TICKS,
    GRAPPLE_MAX_CHARGES,
    GRAPPLE_MAX_RANGE,
    GRAPPLE_RECHARGE_TICKS,
    MAX_HP,
    PANEL_WIDTH,
    PARRY_ARC_DEG,
    STYLE_NAMES_CN,
    TICK_RATE,
    ULT_RADIUS,
    WHITE_1,
    WHITE_2,
    WHITE_3,
    WINDOW_HEIGHT,
    WINDOW_WIDTH,
    resolve_project_path,
)
from blade_mind.core.features import line_intersects_any_pillar
from blade_mind.core.heroes import DEFAULT_HERO_ID, HERO_CATALOG, get_hero_spec
from blade_mind.core.weapons import (
    DEFAULT_WEAPON_ID,
    WEAPON_CATALOG,
    get_rarity_spec,
    get_weapon_display_name,
    get_weapon_spec,
)
from blade_mind.core.types import (
    AIMode,
    ArenaSnapshot,
    CombatEvent,
    EventType,
    FighterSnapshot,
    FighterState,
    GameMode,
    GrappleSnapshot,
    TelemetrySnapshot,
)
from blade_mind.core.world_map import (
    FLOOR_LAYOUTS,
    NUM_FLOORS,
    FloorLayout,
    get_floor_layout,
    get_floor_world_rect,
)
from blade_mind.engine.showdown import SOULJADE_BY_ID

C = COLOR_PALETTE
Color = Tuple[int, int, int]
TAU = math.tau
Point = Tuple[float, float]

WORLD_PAD: int = 240
WORLD_TOP_EXTRA: int = 90

# ---------------------------------------------------------------------------
# Fonts & CJK kinsoku wrapping
# ---------------------------------------------------------------------------
_UI_FONT_NAMES = (
    "microsoftyahei", "microsoftyaheiui", "simhei", "dengxian", "notosanssc", "notosanscjksc",
    "notosanscjk", "sourcehansanssc", "wenquanyimicrohei", "pingfangsc", "heitisc",
    "arialunicodems", "simsun",
)
_BRUSH_FONT_NAMES = (
    "kaiti", "simkai", "stkaiti", "fangsong", "stfangsong", "notoserifsc", "notoserifcjksc",
    "notoserifcjk", "microsoftyahei", "simhei", "simsun",
)
_FONT_FILE_GLOBS = {
    "ui": (
        "/usr/share/fonts/**/NotoSansCJK*.ttc",
        "/usr/share/fonts/**/NotoSansSC*.otf",
        "/usr/share/fonts/**/wqy-*.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
    ),
    "brush": (
        "/usr/share/fonts/**/NotoSerifCJK*.ttc",
        "/usr/share/fonts/**/NotoSansCJK*.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        "C:/Windows/Fonts/simkai.ttf",
        "C:/Windows/Fonts/msyh.ttc",
    ),
}
_BUNDLED_FONT_FILES = {
    "brush": (
        "assets/fonts/MaShanZheng-Regular.ttf",
        "assets/fonts/MaShanZheng.ttf",
        "assets/fonts/ZhiMangXing-Regular.ttf",
        "assets/fonts/ZhiMangXing.ttf",
    ),
}
_font_path_cache: Dict[str, Optional[str]] = {}
_font_cache: Dict[Tuple[str, int, bool], pygame.font.Font] = {}

_KINSOKU_START = frozenset("。，；：、！？）》」】”’,.!?;:)]}%…—")
_KINSOKU_END = frozenset("（《「【“‘([")
_TOKEN_RE = re.compile(r"\n|[A-Za-z0-9._:/+\-%]+(?:\s*(?:秒|次|层|关|根|颗|帧|折))?|\s+|.")


def find_cjk_font_path(kind: str = "ui") -> Optional[str]:
    if kind in _font_path_cache:
        return _font_path_cache[kind]
    for rel in _BUNDLED_FONT_FILES.get(kind, ()):
        bundled = resolve_project_path(rel)
        if bundled.is_file():
            _font_path_cache[kind] = str(bundled)
            return str(bundled)
    names = _BRUSH_FONT_NAMES if kind == "brush" else _UI_FONT_NAMES
    path: Optional[str] = None
    for n in names:
        try:
            path = pygame.font.match_font(n)
        except Exception:
            path = None
        if path:
            break
    if not path:
        for pattern in _FONT_FILE_GLOBS.get(kind, _FONT_FILE_GLOBS["ui"]):
            hits = sorted(glob.glob(pattern, recursive=True))
            hits = [h for h in hits if os.path.isfile(h)]
            if hits:
                path = hits[0]
                break
    _font_path_cache[kind] = path
    return path


def get_font(size: int, kind: str = "ui", bold: bool = False) -> pygame.font.Font:
    if not pygame.font.get_init():
        _font_cache.clear()
        pygame.font.init()
    key = (kind, int(size), bool(bold))
    f = _font_cache.get(key)
    if f is not None:
        try:
            f.get_height()
        except pygame.error:
            _font_cache.clear()
            f = None
    if f is None:
        path = find_cjk_font_path(kind)
        try:
            f = pygame.font.Font(path, int(size)) if path else pygame.font.SysFont(
                ",".join(_UI_FONT_NAMES), int(size)
            )
        except Exception:
            f = pygame.font.Font(None, int(size))
        if bold:
            f.set_bold(True)
        _font_cache[key] = f
    return f


def wrap_cjk_text(text: str, size: int, max_w: int, kind: str = "ui", max_lines: int = 99) -> List[str]:
    if not text:
        return []
    f = get_font(size, kind)
    tokens = _TOKEN_RE.findall(text)
    lines: List[str] = []
    cur = ""
    for tok in tokens:
        if tok == "\n":
            lines.append(cur.rstrip())
            cur = ""
            continue
        if not cur and tok.isspace():
            continue
        trial = cur + tok
        if f.size(trial)[0] <= max_w or not cur:
            cur = trial
            continue
        if tok in _KINSOKU_START:
            lines.append(cur + tok)
            cur = ""
            continue
        carry = ""
        if cur and cur[-1] in _KINSOKU_END and len(cur) > 1:
            carry = cur[-1]
            cur = cur[:-1]
        lines.append(cur.rstrip())
        cur = (carry + tok).lstrip()
    if cur:
        lines.append(cur.rstrip())
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and f.size(last + "…")[0] > max_w:
            last = last[:-1]
        lines[-1] = last + "…"
    return lines


# ---------------------------------------------------------------------------
# Small math / drawing helpers
# ---------------------------------------------------------------------------
def clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if v < lo else hi if v > hi else v


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def ease_out(u: float) -> float:
    u = clamp(u)
    return 1.0 - (1.0 - u) ** 3


def mix(c1: Color, c2: Color, t: float) -> Color:
    t = clamp(t)
    return (int(c1[0] + (c2[0] - c1[0]) * t), int(c1[1] + (c2[1] - c1[1]) * t), int(c1[2] + (c2[2] - c1[2]) * t))


def pol(cx: float, cy: float, ang: float, r: float) -> Point:
    return (cx + math.cos(ang) * r, cy + math.sin(ang) * r)


def arc_pts(cx: float, cy: float, r: float, a0: float, a1: float, steps: int = 18) -> List[Point]:
    return [pol(cx, cy, a0 + (a1 - a0) * i / steps, r) for i in range(steps + 1)]


def wrap_angle(a: float) -> float:
    return (a + math.pi) % TAU - math.pi


def dashed_line(surf: pygame.Surface, color, p0: Point, p1: Point, dash: float = 9.0, gap: float = 6.0, width: int = 2) -> None:
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    dist = math.hypot(dx, dy)
    if dist < 1e-3:
        return
    ux, uy = dx / dist, dy / dist
    d = 0.0
    while d < dist:
        e = min(d + dash, dist)
        pygame.draw.line(surf, color, (p0[0] + ux * d, p0[1] + uy * d), (p0[0] + ux * e, p0[1] + uy * e), width)
        d += dash + gap


def dotted_line(surf: pygame.Surface, color, p0: Point, p1: Point, spacing: float = 10.0, radius: int = 2) -> None:
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    dist = math.hypot(dx, dy)
    if dist < 1e-3:
        return
    n = max(1, int(dist / spacing))
    for i in range(n + 1):
        t = i / n
        pygame.draw.circle(surf, color, (int(p0[0] + dx * t), int(p0[1] + dy * t)), radius)


def dashed_circle(surf: pygame.Surface, color, center: Point, r: float, width: int = 2, segs: int = 20, phase: float = 0.0) -> None:
    for i in range(segs):
        if i % 2:
            continue
        a0 = phase + TAU * i / segs
        a1 = phase + TAU * (i + 1) / segs
        pygame.draw.lines(surf, color, False, arc_pts(center[0], center[1], r, a0, a1, 5), width)


def arrow_head(surf: pygame.Surface, color, tip: Point, ang: float, size: float = 10.0) -> None:
    p1 = pol(tip[0], tip[1], ang + math.pi - 0.45, size)
    p2 = pol(tip[0], tip[1], ang + math.pi + 0.45, size)
    pygame.draw.polygon(surf, color, [tip, p1, p2])


def soft_blur(surf: pygame.Surface, factor: int = 4) -> pygame.Surface:
    w, h = surf.get_size()
    small = pygame.transform.smoothscale(surf, (max(1, w // factor), max(1, h // factor)))
    return pygame.transform.smoothscale(small, (w, h))


# ---------------------------------------------------------------------------
# Painterly Dark-Dusk Textures & Architectural Props (cached once per floor)
# ---------------------------------------------------------------------------
_bg_cache: Dict[str, pygame.Surface] = {}


def _dark_stone_texture(w: int, h: int, base: Color, seed: int, contrast: float = 5.5) -> pygame.Surface:
    """Multi-octave atmospheric dark ink-slate / stone base with mottled dusk washes."""
    rng = np.random.default_rng(seed)
    grain = rng.normal(0.0, 2.2, (w, h))
    # Mid-frequency wash
    mid_s = rng.normal(0.0, 1.0, (max(2, w // 36 + 2), max(2, h // 36 + 2)))
    mid_surf = pygame.surfarray.make_surface(np.clip(128 + mid_s * 42, 0, 255).astype(np.uint8)[:, :, None].repeat(3, 2))
    mid_arr = (pygame.surfarray.array3d(pygame.transform.smoothscale(mid_surf, (w, h)))[:, :, 0].astype(np.float64) - 128.0) / 42.0
    # Low-frequency cloud shadow
    low_s = rng.normal(0.0, 1.0, (max(2, w // 120 + 2), max(2, h // 120 + 2)))
    low_surf = pygame.surfarray.make_surface(np.clip(128 + low_s * 48, 0, 255).astype(np.uint8)[:, :, None].repeat(3, 2))
    low_arr = (pygame.surfarray.array3d(pygame.transform.smoothscale(low_surf, (w, h)))[:, :, 0].astype(np.float64) - 128.0) / 48.0

    lum = grain + mid_arr * contrast + low_arr * (contrast * 1.45)
    arr = np.empty((w, h, 3), dtype=np.float64)
    for ch in range(3):
        arr[:, :, ch] = base[ch] + lum * (1.0 + (0.08 if ch == 0 else 0.0))
    surf = pygame.surfarray.make_surface(np.clip(arr, 0, 255).astype(np.uint8))

    # Subtle weathered stone scratches & ink flecks
    fib = pygame.Surface((w, h), pygame.SRCALPHA)
    r = random.Random(seed)
    for _ in range(int(w * h / 3200)):
        x, y = r.uniform(0, w), r.uniform(0, h)
        a = r.uniform(0, TAU)
        ln = r.uniform(8, 30)
        col = (10, 12, 16, r.randint(24, 52)) if r.random() < 0.72 else (112, 108, 102, r.randint(14, 30))
        pygame.draw.line(fib, col, (x, y), pol(x, y, a, ln), 1)
    surf.blit(fib, (0, 0))
    return surf.convert() if pygame.display.get_surface() is not None else surf


def _lantern_pool(surf: pygame.Surface, pos: Tuple[int, int], radius: int = 120, color: Color = (224, 98, 48), peak_a: int = 44) -> None:
    s = pygame.Surface((radius * 2, radius * 2), pygame.SRCALPHA)
    for r in range(radius, 8, -10):
        t = 1.0 - r / radius
        pygame.draw.circle(s, (*color, int(peak_a * (t ** 1.7))), (radius, radius), r)
    surf.blit(s, (pos[0] - radius, pos[1] - radius))


def _mountain_mist_layer(w: int, h: int, seed: int, base_y: float, amp: float, color: Color, alpha: int, flip: bool = False) -> pygame.Surface:
    r = random.Random(seed)
    ph = [r.uniform(0, TAU) for _ in range(4)]
    layer = pygame.Surface((max(2, w // 6), max(2, h // 6)), pygame.SRCALPHA)
    lw, lh = layer.get_size()
    for x in range(lw):
        xx = x / lw
        ridge = base_y / 6 - amp / 6 * (
            0.55 * math.sin(xx * 5.0 + ph[0]) + 0.3 * math.sin(xx * 11.0 + ph[1]) + 0.18 * math.sin(xx * 23.0 + ph[2]) + 0.6
        )
        top = int(ridge)
        for y in range(max(top, 0), lh):
            fade = clamp(1.0 - (y - top) / max(1.0, lh * 0.55))
            layer.set_at((x, y), (*color, int(alpha * fade)))
    layer = pygame.transform.smoothscale(layer, (w, h))
    if flip:
        layer = pygame.transform.flip(layer, False, True)
    return layer


def _make_pillar_sprite(radius: float, kind: str = "stone") -> pygame.Surface:
    s = int(radius * 2 + 64)
    spr = pygame.Surface((s, s), pygame.SRCALPHA)
    c = s // 2
    shadow = pygame.Surface((s, s), pygame.SRCALPHA)
    pygame.draw.ellipse(shadow, (4, 5, 8, 175), (c - radius + 7, c - radius * 0.72 + 11, radius * 2 + 4, radius * 1.75))
    spr.blit(soft_blur(shadow, 4), (0, 0))
    if kind == "lacquer":
        fill, rim, accent = (128, 34, 30), (36, 12, 14), (218, 168, 76)
    elif kind == "lion":
        fill, rim, accent = (128, 134, 146), (34, 38, 48), (192, 198, 212)
    else:  # dark weathered basalt stone
        fill, rim, accent = (74, 76, 84), (24, 24, 30), (146, 126, 98)

    pygame.draw.circle(spr, rim, (c, c), int(radius) + 3)
    pygame.draw.circle(spr, fill, (c, c), int(radius))
    # Dusk crimson-amber directional rim-light kiss on upper-left
    pygame.draw.circle(spr, mix(fill, (238, 184, 142), 0.24), (c - 4, c - 5), int(radius * 0.62))
    pygame.draw.circle(spr, rim, (c, c), int(radius * 0.8), 2)
    if kind == "lacquer":
        pygame.draw.circle(spr, accent, (c, c), int(radius * 0.36), 2)
        pygame.draw.circle(spr, accent, (c, c), 3)
    elif kind == "lion":
        for k in range(10):
            a = TAU * k / 10
            px, py = pol(c, c, a, radius * 0.64)
            pygame.draw.circle(spr, mix(fill, rim, 0.35), (int(px), int(py)), int(radius * 0.19))
        pygame.draw.circle(spr, mix(fill, accent, 0.28), (c, c), int(radius * 0.44))
        pygame.draw.circle(spr, rim, (c - 4, c - 2), 2)
        pygame.draw.circle(spr, rim, (c + 4, c - 2), 2)
        pygame.draw.line(spr, rim, (c - 4, c + 5), (c + 4, c + 5), 2)
        pygame.draw.circle(spr, rim, (c, c), int(radius * 0.44), 1)
    else:
        pygame.draw.circle(spr, accent, (c, c), int(radius * 0.34), 1)
        r = random.Random(int(radius * 7))
        for _ in range(10):
            a = r.uniform(0, TAU)
            pygame.draw.line(spr, (18, 20, 26, 95), pol(c, c, a, radius * 0.42), pol(c, c, a + 0.18, radius * 0.92), 1)
    return spr


def _shadow(surf: pygame.Surface, rect: pygame.Rect, off: Tuple[int, int] = (7, 11), alpha: int = 165, radius: int = 6) -> None:
    sh = pygame.Surface((rect.w + 40, rect.h + 40), pygame.SRCALPHA)
    pygame.draw.rect(sh, (5, 6, 10, alpha), (20, 20, rect.w, rect.h), border_radius=radius)
    surf.blit(soft_blur(sh, 4), (rect.x - 20 + off[0], rect.y - 20 + off[1]))


def _paint_planks(surf, rect: pygame.Rect, base: Color, dark: Color, seed: int, plank: int = 26) -> None:
    r = random.Random(seed)
    pygame.draw.rect(surf, base, rect)
    y = rect.y
    while y < rect.bottom:
        h = min(plank, rect.bottom - y)
        shade = mix(base, dark, r.uniform(0.0, 0.32))
        pygame.draw.rect(surf, shade, (rect.x, y, rect.w, h))
        pygame.draw.line(surf, mix(dark, (8, 6, 6), 0.5), (rect.x, y), (rect.right, y), 1)
        jx = rect.x + r.randint(40, 220)
        while jx < rect.right:
            pygame.draw.line(surf, mix(dark, (8, 6, 6), 0.45), (jx, y), (jx, y + h), 1)
            jx += r.randint(180, 340)
        if h > 6:
            for _ in range(5):
                gx = r.randint(rect.x, rect.right - 40)
                gy = y + r.randint(3, h - 3)
                pygame.draw.line(surf, mix(base, (255, 200, 150), 0.08), (gx, gy), (gx + r.randint(24, 90), gy), 1)
        y += plank


def _paint_tiles(surf, rect: pygame.Rect, c1: Color, c2: Color, line: Color, seed: int = 1, tile: int = 48) -> None:
    r = random.Random(seed)
    for iy, y in enumerate(range(rect.y, rect.bottom, tile)):
        for ix, x in enumerate(range(rect.x, rect.right, tile)):
            tr = pygame.Rect(x, y, min(tile, rect.right - x), min(tile, rect.bottom - y))
            base = c1 if (ix + iy) % 2 == 0 else c2
            shade = mix(base, (10, 12, 16), r.uniform(0.0, 0.16))
            pygame.draw.rect(surf, shade, tr)
            pygame.draw.rect(surf, line, tr, 1)
            if (ix + iy) % 4 == 0 and tr.w == tile and tr.h == tile:
                pygame.draw.circle(surf, mix(line, base, 0.35), tr.center, 7, 1)


def _paint_beam_border(surf, rect: pygame.Rect, width: int = 14, tone: Color = (62, 42, 34)) -> None:
    outer = rect.inflate(width * 2, width * 2)
    pygame.draw.rect(surf, tone, outer, width, border_radius=4)
    pygame.draw.rect(surf, (14, 12, 14), outer, 2, border_radius=4)
    pygame.draw.rect(surf, mix(tone, (226, 178, 108), 0.32), rect.inflate(2, 2), 1)


def _lbl(surf, s: str, size: int, color: Color, pos, anchor: str = "center", kind: str = "brush") -> None:
    img = get_font(size, kind, True).render(s, True, color)
    r = img.get_rect()
    setattr(r, anchor, (int(pos[0]), int(pos[1])))
    surf.blit(img, r)


def _paint_wall_rect(surf, rect: pygame.Rect, label: str, kind: str) -> None:
    _shadow(surf, rect, (5, 8), 165, 3)
    if kind == "facade":
        pygame.draw.rect(surf, (58, 46, 42), rect, border_radius=3)
        for k in range(rect.x + 6, rect.right - 4, 14):
            pygame.draw.line(surf, (34, 26, 24), (k, rect.y + 2), (k, rect.bottom - 3), 1)
        pygame.draw.rect(surf, (18, 14, 14), rect, 2, border_radius=3)
        pygame.draw.line(surf, (148, 96, 68), (rect.x + 2, rect.y + 1), (rect.right - 2, rect.y + 1), 1)
    elif kind == "screen":
        pygame.draw.rect(surf, (56, 52, 48), rect, border_radius=3)
        n = max(2, rect.w // 36)
        for k in range(1, n):
            x = rect.x + rect.w * k // n
            pygame.draw.line(surf, (132, 104, 72), (x, rect.y + 1), (x, rect.bottom - 2), 1)
        r = random.Random(int(rect.x))
        for k in range(5):
            bx = rect.x + 10 + k * rect.w / 5
            pygame.draw.polygon(
                surf, (34, 38, 44),
                [(bx, rect.bottom - 4), (bx + 16, rect.y + 5 + r.randint(0, 6)), (bx + 32, rect.bottom - 4)],
            )
        pygame.draw.rect(surf, (148, 114, 72), rect, 2, border_radius=3)
    elif kind == "lattice":
        pygame.draw.rect(surf, (68, 44, 36), rect, border_radius=3)
        for k in range(rect.x + 6, rect.right, 10):
            pygame.draw.line(surf, (32, 20, 18), (k, rect.y), (k, rect.bottom), 1)
        for k in range(rect.y + 5, rect.bottom, 8):
            pygame.draw.line(surf, (32, 20, 18), (rect.x, k), (rect.right, k), 1)
        pygame.draw.rect(surf, (142, 92, 62), rect, 2, border_radius=3)
    elif kind == "parapet":
        pygame.draw.rect(surf, (76, 70, 68), rect, border_radius=3)
        for k in range(rect.x + 10, rect.right - 6, 22):
            pygame.draw.line(surf, (42, 38, 36), (k, rect.y + 2), (k, rect.bottom - 2), 2)
        pygame.draw.rect(surf, (24, 22, 22), rect, 2, border_radius=3)
    else:  # tea table
        pygame.draw.rect(surf, (72, 46, 32), rect, border_radius=4)
        pygame.draw.rect(surf, (92, 62, 42), rect.inflate(-6, -6), border_radius=3)
        pygame.draw.rect(surf, (148, 108, 66), rect, 2, border_radius=4)
        for k in range(3):
            cx = rect.x + 24 + k * (rect.w - 48) // 2
            pygame.draw.circle(surf, (214, 208, 196), (cx, rect.centery), 5)
            pygame.draw.circle(surf, (36, 32, 28), (cx, rect.centery), 5, 1)
    _lbl(surf, label, 11, (226, 214, 194), rect.center, "center", "ui")


def _clouds(surf, rect_area: pygame.Rect, n: int, seed: int, color: Color = (44, 52, 68), alpha: int = 85) -> None:
    layer = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
    r = random.Random(seed)
    for _ in range(n):
        cx = r.randint(rect_area.x, max(rect_area.x + 1, rect_area.right))
        cy = r.randint(rect_area.y, max(rect_area.y + 1, rect_area.bottom))
        for _k in range(4):
            ex = cx + r.randint(-70, 70)
            ey = cy + r.randint(-16, 16)
            pygame.draw.ellipse(layer, (*color, alpha), (ex - r.randint(45, 95), ey - r.randint(12, 28), r.randint(90, 190), r.randint(28, 56)))
    surf.blit(soft_blur(layer, 3), (0, 0))


@dataclass
class _FloorWorldCanvas:
    surface: pygame.Surface
    ox: int
    oy: int
    bamboo_overlay: Optional[pygame.Surface] = None


_floor_canvas_cache: Dict[int, _FloorWorldCanvas] = {}


def _build_bamboo_overlay(layout: FloorLayout, cw: int, ch: int, ox: int, oy: int) -> Optional[pygame.Surface]:
    if not layout.bamboos:
        return None
    surf = pygame.Surface((cw, ch), pygame.SRCALPHA)
    r = random.Random(77 + layout.floor_id * 17)
    for b in layout.bamboos:
        bx, by = b.x + ox, b.y + oy
        # Layered moody shadow canopy
        pygame.draw.circle(surf, (18, 42, 30, 118), (int(bx), int(by)), int(b.radius))
        pygame.draw.circle(surf, (46, 118, 82, 138), (int(bx), int(by)), int(b.radius), 2)
        for _ in range(30):
            a = r.uniform(0, TAU)
            d = b.radius * math.sqrt(r.uniform(0, 1)) * 0.90
            sx, sy = bx + math.cos(a) * d, by + math.sin(a) * d
            h = r.uniform(24, 46)
            col = (*mix((32, 86, 62), (76, 152, 106), r.uniform(0, 1)), r.randint(135, 195))
            pygame.draw.line(surf, col, (sx, sy + h * 0.5), (sx + r.uniform(-3, 3), sy - h * 0.5), 3)
            for j in range(1, 3):
                ny = sy - h * 0.5 + h * j / 3
                pygame.draw.line(surf, (118, 198, 146, 185), (sx - 3, ny), (sx + 3, ny), 1)
            for _l in range(3):
                la = r.uniform(-2.8, -0.3)
                lx, ly = sx + math.cos(la) * 16, sy - h * 0.5 + math.sin(la) * 12
                pygame.draw.line(surf, (58, 136, 94, 170), (sx, sy - h * 0.5), (lx, ly), 2)
        # Subtle label tucked cleanly below the bamboo grove rim
        tag_img = get_font(11, "ui", True).render("竹林·隐匿", True, (152, 226, 178))
        tr = tag_img.get_rect(center=(int(bx), int(by + b.radius + 14)))
        bg_r = tr.inflate(10, 4)
        pygame.draw.rect(surf, (14, 24, 20, 185), bg_r, border_radius=3)
        surf.blit(tag_img, tr)
    return surf


def _build_floor_canvas(floor: int) -> _FloorWorldCanvas:
    layout = get_floor_layout(floor)
    fx, fy, fw, fh = get_floor_world_rect(floor)
    cw = int(math.ceil(fw + WORLD_PAD * 2))
    ch = int(math.ceil(fh + WORLD_PAD * 2 + WORLD_TOP_EXTRA))
    ox = int(round(WORLD_PAD - fx))
    oy = int(round(WORLD_PAD + WORLD_TOP_EXTRA - fy))

    # Deep dusk obsidian abyss background
    surf = _dark_stone_texture(cw, ch, (15, 17, 23), 11 + floor * 17, contrast=4.8).copy()
    surf.blit(_mountain_mist_layer(cw, ch, 31 + floor * 5, 140, 160, (42, 46, 58), 95), (0, 0))
    surf.blit(_mountain_mist_layer(cw, ch, 71 + floor * 5, 160, 120, (56, 30, 32), 70, flip=True), (0, 0))

    if floor == 0:
        _paint_courtyard_world(surf, layout, ox, oy)
    else:
        bx, by, bw, bh = (int(round(v)) for v in layout.bounds)
        rect = pygame.Rect(bx + ox, by + oy, bw, bh)
        if floor == 1:
            _paint_hall_world(surf, layout, rect, ox, oy)
        elif floor == 2:
            _paint_gallery_world(surf, layout, rect, ox, oy)
        elif floor == 3:
            _paint_corridor_world(surf, layout, rect, ox, oy)
        elif floor == 4:
            _paint_yard_world(surf, layout, rect, ox, oy)
        elif floor == 5:
            _paint_terrace_world(surf, layout, rect, ox, oy)
        elif floor == 6:
            _paint_frost_world(surf, layout, rect, ox, oy)
        else:
            _paint_foundry_world(surf, layout, rect, ox, oy)

    # Small antique vermilion seal outside bottom-right arena boundary
    rx, ry = int(round(fx + fw - 44 + ox)), int(round(fy + fh - 44 + oy))
    seal = pygame.Surface((40, 40), pygame.SRCALPHA)
    pygame.draw.rect(seal, (*C["vermilion"], 190), (0, 0, 40, 40), border_radius=4)
    pygame.draw.rect(seal, (248, 236, 218, 170), (4, 4, 32, 32), 1, border_radius=2)
    glyph = get_font(22, "brush", True).render("武", True, (250, 240, 224))
    seal.blit(glyph, glyph.get_rect(center=(20, 21)))
    surf.blit(seal, (rx - 20, ry - 20))

    bamboo = _build_bamboo_overlay(layout, cw, ch, ox, oy)
    return _FloorWorldCanvas(surface=surf, ox=ox, oy=oy, bamboo_overlay=bamboo)


def _paint_courtyard_world(surf: pygame.Surface, layout: FloorLayout, ox: int, oy: int) -> None:
    cw, ch = surf.get_size()
    cx, cy = int(ARENA_CENTER[0] + ox), int(ARENA_CENTER[1] + oy)
    R = int(ARENA_RADIUS)

    # Painterly basalt stone disc masked cleanly over dusk abyss
    stone = _dark_stone_texture(R * 2 + 8, R * 2 + 8, (40, 43, 52), 901, contrast=6.5)
    mask = pygame.Surface((R * 2 + 8, R * 2 + 8), pygame.SRCALPHA)
    pygame.draw.circle(mask, (255, 255, 255, 255), (R + 4, R + 4), R)
    stone_a = stone.convert_alpha()
    stone_a.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    surf.blit(stone_a, (cx - R - 4, cy - R - 4))

    # Concentric flagstone shadows & warm sunset kiss on northern rim
    _lantern_pool(surf, (cx, cy - R + 120), radius=310, color=(204, 62, 44), peak_a=40)
    deco = pygame.Surface((cw, ch), pygame.SRCALPHA)
    oct_pts = [pol(cx, cy, TAU * i / 8 + math.pi / 8, int(R * 0.72)) for i in range(8)]
    pygame.draw.polygon(deco, (164, 134, 88, 72), oct_pts, 2)
    oct_pts2 = [pol(cx, cy, TAU * i / 8, int(R * 0.34)) for i in range(8)]
    pygame.draw.polygon(deco, (164, 134, 88, 56), oct_pts2, 1)
    pygame.draw.circle(deco, (130, 126, 118, 54), (cx, cy), int(R * 0.90), 1)
    pygame.draw.circle(deco, (168, 134, 86, 62), (cx, cy), 96, 2)
    for i in range(8):
        a = TAU * i / 8 + math.pi / 8
        pygame.draw.line(deco, (124, 118, 108, 34), pol(cx, cy, a, 96), pol(cx, cy, a, R * 0.72), 1)
    for sx, sy in (layout.spawn_p0, layout.spawn_p1):
        pygame.draw.circle(deco, (164, 136, 92, 68), (int(sx + ox), int(sy + oy)), 32, 1)
        pygame.draw.circle(deco, (164, 136, 92, 68), (int(sx + ox), int(sy + oy)), 4)
    # Scattered fallen crimson leaves along courtyard perimeter
    rr = random.Random(2025)
    for _ in range(52):
        a = rr.uniform(0, TAU)
        d = R * rr.uniform(0.76, 0.97)
        px, py = pol(cx, cy, a, d)
        pygame.draw.ellipse(deco, (172, 48, 42, rr.randint(90, 155)), (int(px), int(py), rr.randint(5, 9), rr.randint(2, 5)))
    surf.blit(deco, (0, 0))

    # Wild-cursive dry-brush enso ring framing courtyard (Style C touch!)
    ring = pygame.Surface((cw, ch), pygame.SRCALPHA)
    r2 = random.Random(5)
    for pas in range(4):
        jitter = r2.uniform(-2.0, 2.0)
        start = r2.uniform(0, TAU)
        span = TAU * (0.97 if pas == 0 else r2.uniform(0.7, 0.95))
        prev = None
        for i in range(261):
            u = i / 260
            a = start + span * u
            rad = R + jitter + math.sin(a * 5 + pas) * 1.6
            w = max(1, int((7.0 - pas * 1.3) * (1.0 - 0.85 * u ** 3) * (0.8 + 0.2 * math.sin(a * 9))))
            col = (206, 62, 46) if pas == 3 else (12, 13, 18)
            alpha = int(((95 if pas == 3 else 185) - pas * 20) * (1.0 - 0.65 * u))
            p = pol(cx, cy, a, rad)
            if prev is not None:
                pygame.draw.line(ring, (*col, max(20, alpha)), prev, p, w)
            prev = p
    surf.blit(ring, (0, 0))

    # Northern Sunset Pavilion facade above Grand Gate
    gx, gy = int(480 + ox), int(-126 + oy)
    _shadow(surf, pygame.Rect(gx - 180, gy - 58, 360, 58), (6, 12), 145)
    body = pygame.Rect(gx - 162, gy - 30, 324, 34)
    pygame.draw.rect(surf, (46, 34, 32), body)
    for k in range(7):
        pygame.draw.rect(surf, (132, 34, 32), (gx - 150 + k * 48, gy - 28, 8, 32))
    pygame.draw.rect(surf, (24, 18, 18), body, 2)
    roof = [(gx - 190, gy - 26), (gx - 150, gy - 64), (gx + 150, gy - 64), (gx + 190, gy - 26), (gx + 162, gy - 30), (gx - 162, gy - 30)]
    pygame.draw.polygon(surf, (24, 24, 30), roof)
    for k in range(10):
        x = gx - 140 + k * 29
        pygame.draw.line(surf, (58, 56, 64), (x, gy - 62), (x - 12, gy - 30), 1)
    pygame.draw.polygon(surf, (186, 132, 74), roof, 2)
    _lbl(surf, "落日阁", 22, (246, 206, 118), (gx, gy - 45), "center", "brush")

    for w in layout.walls:
        _paint_wall_rect(surf, pygame.Rect(int(w.x + ox), int(w.y + oy), int(w.w), int(w.h)), w.label, "facade")
    gate = pygame.Rect(gx - 34, gy - 12, 68, 34)
    pygame.draw.rect(surf, (128, 32, 30), gate, border_radius=3)
    pygame.draw.line(surf, (222, 168, 76), (gx, gate.y), (gx, gate.bottom), 2)
    for dx in (-16, 16):
        pygame.draw.circle(surf, (222, 168, 76), (gx + dx, gate.centery), 3)
    pygame.draw.rect(surf, (20, 14, 14), gate, 2, border_radius=3)
    for k in range(10):
        pygame.draw.ellipse(surf, (58, 60, 68), (gx + (k % 2) * 10 - 19, gy + 36 + k * 30, 32, 18))


def _paint_hall_world(surf: pygame.Surface, layout: FloorLayout, rect: pygame.Rect, ox: int, oy: int) -> None:
    _shadow(surf, rect.inflate(24, 24), (8, 14), 175)
    _paint_planks(surf, rect, (48, 36, 30), (26, 20, 18), 7, 26)
    carpet = pygame.Rect(rect.centerx - 54, rect.y + 8, 108, rect.h - 16)
    s = pygame.Surface(carpet.size, pygame.SRCALPHA)
    s.fill((118, 28, 30, 95))
    surf.blit(s, carpet)
    pygame.draw.rect(surf, (186, 132, 68), carpet, 2)
    for lp in ((rect.x + 120, rect.y + 110), (rect.right - 120, rect.y + 110), (rect.x + 120, rect.bottom - 110), (rect.right - 120, rect.bottom - 110)):
        _lantern_pool(surf, lp, radius=165, color=(232, 118, 52), peak_a=38)
    _paint_beam_border(surf, rect, 14, (54, 34, 28))
    door = pygame.Rect(int(480 + ox) - 46, rect.bottom + 2, 92, 16)
    pygame.draw.rect(surf, (128, 34, 32), door, border_radius=3)
    pygame.draw.rect(surf, (222, 168, 76), door, 2, border_radius=3)
    for w in layout.walls:
        _paint_wall_rect(surf, pygame.Rect(int(w.x + ox), int(w.y + oy), int(w.w), int(w.h)), w.label, "screen" if "屏风" in w.label else "lattice")
    for k in range(4):
        sx = rect.x + 120 + k * 260
        pygame.draw.rect(surf, (62, 56, 48), (sx, rect.y - 26, 26, 34))
        pygame.draw.rect(surf, (164, 128, 76), (sx, rect.y - 26, 26, 34), 1)
        pygame.draw.line(surf, (214, 198, 174), (sx + 6, rect.y - 16), (sx + 19, rect.y - 4), 2)


def _paint_gallery_world(surf: pygame.Surface, layout: FloorLayout, rect: pygame.Rect, ox: int, oy: int) -> None:
    _shadow(surf, rect.inflate(24, 24), (8, 14), 175)
    _paint_tiles(surf, rect, (42, 46, 52), (34, 38, 44), (20, 22, 28), seed=3, tile=48)
    pygame.draw.rect(surf, (148, 118, 72), rect.inflate(-24, -24), 2)
    for w in layout.walls:
        _lantern_pool(surf, (int(w.x + w.w * 0.5 + ox), int(w.y + w.h * 0.5 + oy)), radius=140, color=(224, 142, 68), peak_a=34)
    _paint_beam_border(surf, rect, 14, (58, 38, 32))
    win = pygame.Rect(int(480 + ox) - 48, rect.bottom + 1, 96, 15)
    pygame.draw.rect(surf, (64, 96, 122), win)
    for k in range(win.x + 12, win.right, 12):
        pygame.draw.line(surf, (38, 26, 22), (k, win.y), (k, win.bottom), 2)
    pygame.draw.rect(surf, (148, 112, 72), win, 2)
    for w in layout.walls:
        _paint_wall_rect(surf, pygame.Rect(int(w.x + ox), int(w.y + oy), int(w.w), int(w.h)), w.label, "table")
    for k in range(6):
        pygame.draw.rect(surf, (62, 42, 34), (rect.x + 90 + k * 145, rect.y - 24, 88, 22), border_radius=3)
        pygame.draw.rect(surf, (164, 124, 68), (rect.x + 90 + k * 145, rect.y - 24, 88, 22), 1, border_radius=3)


def _paint_corridor_world(surf: pygame.Surface, layout: FloorLayout, rect: pygame.Rect, ox: int, oy: int) -> None:
    _clouds(surf, pygame.Rect(30, 30, surf.get_width() - 60, surf.get_height() - 60), 12, 17, (34, 52, 58), 95)
    _shadow(surf, rect.inflate(24, 24), (8, 14), 175)
    _paint_tiles(surf, rect, (34, 46, 50), (28, 38, 42), (18, 26, 28), seed=11, tile=46)
    lane = pygame.Rect(rect.x + 28, rect.centery - 42, rect.w - 56, 84)
    s = pygame.Surface(lane.size, pygame.SRCALPHA)
    s.fill((36, 82, 82, 68))
    surf.blit(s, lane)
    pygame.draw.rect(surf, (92, 152, 142), lane, 2)
    _lantern_pool(surf, (rect.x + 220, rect.centery), radius=170, color=(212, 86, 58), peak_a=28)
    _lantern_pool(surf, (rect.right - 220, rect.centery), radius=170, color=(212, 86, 58), peak_a=28)
    _paint_beam_border(surf, rect, 14, (36, 48, 48))
    for px in range(rect.x, rect.right + 1, 68):
        for py_ in (rect.y - 7, rect.bottom + 7):
            pygame.draw.circle(surf, (218, 166, 78), (px, py_), 4)
    for w in layout.walls:
        _paint_wall_rect(surf, pygame.Rect(int(w.x + ox), int(w.y + oy), int(w.w), int(w.h)), w.label, "screen")


def _paint_yard_world(surf: pygame.Surface, layout: FloorLayout, rect: pygame.Rect, ox: int, oy: int) -> None:
    _shadow(surf, rect.inflate(24, 24), (10, 14), 175)
    _paint_tiles(surf, rect, (46, 42, 42), (38, 34, 34), (22, 19, 20), seed=19, tile=54)
    cx, cy = rect.center
    _lantern_pool(surf, (cx, cy), radius=290, color=(214, 92, 46), peak_a=32)
    pygame.draw.circle(surf, (164, 126, 78), (cx, cy), 255, 3)
    pygame.draw.circle(surf, (164, 126, 78), (cx, cy), 120, 2)
    for k in range(8):
        a = TAU * k / 8
        pygame.draw.line(surf, (132, 104, 68), pol(cx, cy, a, 120), pol(cx, cy, a, 255), 1)
    _paint_beam_border(surf, rect, 14, (64, 48, 40))
    for w in layout.walls:
        _paint_wall_rect(surf, pygame.Rect(int(w.x + ox), int(w.y + oy), int(w.w), int(w.h)), w.label, "parapet")


def _paint_terrace_world(surf: pygame.Surface, layout: FloorLayout, rect: pygame.Rect, ox: int, oy: int) -> None:
    _clouds(surf, pygame.Rect(20, 20, surf.get_width() - 40, surf.get_height() - 40), 16, 5, (48, 56, 76), 95)
    _lantern_pool(surf, (rect.centerx, rect.y + 80), radius=340, color=(216, 72, 48), peak_a=34)
    _shadow(surf, rect.inflate(20, 20), (10, 16), 185)
    _paint_tiles(surf, rect, (42, 48, 62), (35, 40, 52), (20, 24, 34), seed=29, tile=54)
    pygame.draw.circle(surf, (148, 166, 202), rect.center, 185, 2)
    pygame.draw.circle(surf, (196, 86, 62), rect.center, 86, 2)
    pygame.draw.rect(surf, (92, 98, 114), rect.inflate(20, 20), 10, border_radius=4)
    pygame.draw.rect(surf, (196, 152, 92), rect.inflate(30, 30), 2, border_radius=4)
    for px in range(rect.x - 4, rect.right + 8, 54):
        for py_ in (rect.y - 10, rect.bottom + 10):
            pygame.draw.circle(surf, (192, 198, 212), (px, py_), 6)
            pygame.draw.circle(surf, (38, 42, 54), (px, py_), 6, 1)
    ex0 = int(480 + ox)
    for k in range(7):
        ex = ex0 - 3 * 26 + k * 26
        pygame.draw.arc(surf, (186, 134, 78), (ex - 14, rect.bottom + 8, 28, 24), math.pi, TAU, 4)
    pygame.draw.line(surf, (186, 134, 78), (ex0 - 96, rect.bottom + 20), (ex0 + 96, rect.bottom + 20), 3)
    _clouds(surf, pygame.Rect(0, rect.bottom - 10, surf.get_width(), 160), 6, 9, (62, 44, 52), 75)


def _paint_frost_world(surf: pygame.Surface, layout: FloorLayout, rect: pygame.Rect, ox: int, oy: int) -> None:
    """6F 霜渊古台 — glacial obsidian floor with frost-blue diamond sigil & icy screens."""
    _lantern_pool(surf, rect.center, radius=420, color=(86, 178, 232), peak_a=38)
    _shadow(surf, rect.inflate(16, 16), (10, 14), 175)
    _paint_tiles(surf, rect, (32, 44, 62), (26, 36, 52), (16, 22, 34), seed=43, tile=56)
    cx, cy = rect.center
    dpts = [(cx, cy - 210), (cx + 250, cy), (cx, cy + 210), (cx - 250, cy)]
    pygame.draw.polygon(surf, (118, 206, 242), dpts, 3)
    pygame.draw.circle(surf, (164, 228, 252), (cx, cy), 110, 2)
    _paint_beam_border(surf, rect, 14, (58, 92, 124))
    for w in layout.walls:
        _paint_wall_rect(surf, pygame.Rect(int(w.x + ox), int(w.y + oy), int(w.w), int(w.h)), w.label, "screen")


def _paint_foundry_world(surf: pygame.Surface, layout: FloorLayout, rect: pygame.Rect, ox: int, oy: int) -> None:
    """7F 赤炎熔炉 — dark basalt forge hall with glowing magma rings & ember light pools."""
    _lantern_pool(surf, rect.center, radius=440, color=(238, 96, 32), peak_a=44)
    _shadow(surf, rect.inflate(18, 18), (12, 16), 190)
    _paint_tiles(surf, rect, (46, 32, 30), (38, 26, 24), (20, 14, 14), seed=61, tile=52)
    cx, cy = rect.center
    pygame.draw.circle(surf, (226, 112, 38), (cx, cy), 220, 4)
    pygame.draw.circle(surf, (255, 168, 56), (cx, cy), 108, 2)
    for k in range(6):
        a = TAU * k / 6
        pygame.draw.line(surf, (196, 78, 32), pol(cx, cy, a, 108), pol(cx, cy, a, 220), 2)
    _paint_beam_border(surf, rect, 16, (92, 42, 32))
    for w in layout.walls:
        _paint_wall_rect(surf, pygame.Rect(int(w.x + ox), int(w.y + oy), int(w.w), int(w.h)), w.label, "parapet")


def _get_floor_canvas(floor: int) -> _FloorWorldCanvas:
    fl = int(floor) if int(floor) in FLOOR_LAYOUTS else 0
    cv = _floor_canvas_cache.get(fl)
    if cv is None:
        cv = _build_floor_canvas(fl)
        _floor_canvas_cache[fl] = cv
    return cv


def get_floor_background(floor: int) -> pygame.Surface:
    cv = _get_floor_canvas(floor)
    out = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT))
    sx = max(0, (cv.surface.get_width() - WINDOW_WIDTH) // 2)
    sy = max(0, (cv.surface.get_height() - WINDOW_HEIGHT) // 2)
    out.blit(cv.surface, (0, 0), (sx, sy, WINDOW_WIDTH, WINDOW_HEIGHT))
    return out


def get_background() -> pygame.Surface:
    bg = _bg_cache.get("bg")
    if bg is None:
        bg = get_floor_background(0)
        _bg_cache["bg"] = bg
    return bg


# ---------------------------------------------------------------------------
# VFX primitives (world coordinates)
# ---------------------------------------------------------------------------
class Particle:
    __slots__ = ("x", "y", "vx", "vy", "life", "max_life", "size", "color", "kind", "drag", "grav")

    def __init__(self, x, y, vx, vy, life, size, color, kind="ink", drag=0.9, grav=0.0):
        self.x, self.y, self.vx, self.vy = x, y, vx, vy
        self.life = self.max_life = life
        self.size = size
        self.color = color
        self.kind = kind
        self.drag = drag
        self.grav = grav


class Ring:
    __slots__ = ("x", "y", "r0", "r1", "life", "max_life", "color", "width", "fill")

    def __init__(self, x, y, r0, r1, life, color, width=4, fill=0):
        self.x, self.y, self.r0, self.r1 = x, y, r0, r1
        self.life = self.max_life = life
        self.color = color
        self.width = width
        self.fill = fill


class Callout:
    __slots__ = ("text", "x", "y", "life", "max_life", "color", "size", "outline")

    def __init__(self, text, x, y, color, size, life=62, outline=None):
        self.text, self.x, self.y = text, x, y
        self.color, self.size = color, size
        self.life = self.max_life = life
        self.outline = outline or C["obsidian"]


class Slash:
    __slots__ = ("p0", "p1", "life", "max_life", "color", "width")

    def __init__(self, p0, p1, life, color, width):
        self.p0, self.p1 = p0, p1
        self.life = self.max_life = life
        self.color, self.width = color, width


class Prop:
    __slots__ = ("x", "y", "vx", "vy", "ang", "spin", "life", "max_life")

    def __init__(self, x, y, vx, vy, ang, spin, life):
        self.x, self.y, self.vx, self.vy, self.ang, self.spin = x, y, vx, vy, ang, spin
        self.life = self.max_life = life


def _shift_fighter(f: FighterSnapshot, cx: float, cy: float) -> FighterSnapshot:
    g = f.grapple
    sg = GrappleSnapshot(
        active=g.active,
        kind=g.kind,
        start_x=g.start_x - cx,
        start_y=g.start_y - cy,
        tip_x=g.tip_x - cx,
        tip_y=g.tip_y - cy,
        pillar_idx=g.pillar_idx,
    ) if g.active else g
    return dataclasses.replace(f, x=f.x - cx, y=f.y - cy, grapple=sg)


# ---------------------------------------------------------------------------
# Renderer
# ---------------------------------------------------------------------------
SPR = 384
SPC = SPR // 2
MINIMAP_W = 144
MINIMAP_H = 104
DRAWER_W = PANEL_WIDTH  # 320px translucent sliding AI-telemetry drawer

_PORTRAIT_RAW_CACHE: Dict[str, pygame.Surface] = {}
_PORTRAIT_CIRCLE_CACHE: Dict[Tuple[str, int, Tuple[int, int, int]], pygame.Surface] = {}
_WEAPON_ICON_CACHE: Dict[str, Optional[pygame.Surface]] = {}
_FEATHERED_HERO_CACHE: Dict[Tuple[str, str, int, int], pygame.Surface] = {}
_WEAPON_FADE_CACHE: Dict[Tuple[str, int, int, str], Optional[pygame.Surface]] = {}


def _build_gu_qinghan_portrait(size: int = 256) -> pygame.Surface:
    """Cohesive painted obsidian-and-frost emblem portrait for 顾清寒 (offline fallback)."""
    s = pygame.Surface((size, size))
    hs = get_hero_spec("gu_qinghan")
    # Glacial twilight vertical gradient
    for y in range(size):
        t = y / max(1, size - 1)
        r = int(12 + 18 * t)
        g = int(24 + 42 * t)
        b = int(46 + 56 * t)
        pygame.draw.line(s, (r, g, b), (0, y), (size, y))
    cx, cy = size // 2, size // 2
    # Soft moonlit frost halo
    halo = pygame.Surface((size, size), pygame.SRCALPHA)
    for rad in range(112, 16, -8):
        u = 1.0 - rad / 112.0
        pygame.draw.circle(halo, (132, 224, 248, int(20 * (u ** 1.4))), (cx, cy - 10), rad)
    s.blit(halo, (0, 0))
    # Subtle snowflake / glacial lotus geometry behind figure
    for k in range(6):
        a = k * math.pi / 3.0 - math.pi / 2.0
        p1 = (cx + math.cos(a) * 96, cy - 6 + math.sin(a) * 96)
        pygame.draw.line(s, (112, 198, 228), (cx, cy - 6), p1, 2)
        for off in (-0.32, 0.32):
            bx = cx + math.cos(a) * 58
            by = cy - 6 + math.sin(a) * 58
            pygame.draw.line(s, (148, 226, 248), (bx, by), (bx + math.cos(a + off) * 24, by + math.sin(a + off) * 24), 2)
    # Stylized wuxia bust silhouette in glacial silk
    shoulders = [
        (cx - 88, size), (cx - 64, cy + 40), (cx - 26, cy + 20),
        (cx + 26, cy + 20), (cx + 64, cy + 40), (cx + 88, size),
    ]
    pygame.draw.polygon(s, (196, 218, 234), shoulders)
    pygame.draw.polygon(s, (68, 152, 188), [(cx - 56, size), (cx - 22, cy + 28), (cx, cy + 68), (cx + 22, cy + 28), (cx + 56, size)])
    pygame.draw.line(s, (238, 248, 255), (cx - 26, cy + 24), (cx, cy + 72), 4)
    pygame.draw.line(s, (238, 248, 255), (cx + 26, cy + 24), (cx, cy + 72), 4)
    # Dark indigo hair sweep + face + crescent ice tiara
    pygame.draw.ellipse(s, (18, 24, 38), (cx - 46, cy - 68, 92, 120))
    pygame.draw.polygon(s, (18, 24, 38), [(cx - 44, cy - 10), (cx - 58, cy + 56), (cx - 26, cy + 36)])
    pygame.draw.polygon(s, (18, 24, 38), [(cx + 44, cy - 10), (cx + 58, cy + 56), (cx + 26, cy + 36)])
    pygame.draw.ellipse(s, hs.skin_color, (cx - 25, cy - 42, 50, 62))
    # Subtle serene brows/eyes + cool blue silk collar shimmer
    pygame.draw.line(s, (24, 32, 48), (cx - 15, cy - 14), (cx - 5, cy - 12), 2)
    pygame.draw.line(s, (24, 32, 48), (cx + 5, cy - 12), (cx + 15, cy - 14), 2)
    pygame.draw.circle(s, (78, 178, 214), (cx - 10, cy - 9), 2)
    pygame.draw.circle(s, (78, 178, 214), (cx + 10, cy - 9), 2)
    pygame.draw.line(s, (186, 86, 92), (cx - 6, cy + 8), (cx + 6, cy + 8), 2)
    # Crescent ice-jade crown
    crown = [(cx - 22, cy - 44), (cx - 12, cy - 64), (cx, cy - 52), (cx + 12, cy - 64), (cx + 22, cy - 44)]
    pygame.draw.lines(s, (164, 242, 255), False, crown, 3)
    pygame.draw.polygon(s, (206, 250, 255), [(cx, cy - 72), (cx + 6, cy - 58), (cx, cy - 46), (cx - 6, cy - 58)])
    return s


def get_hero_portrait_raw(hero_id: str) -> pygame.Surface:
    img = _PORTRAIT_RAW_CACHE.get(hero_id)
    if img is not None:
        return img
    hs = get_hero_spec(hero_id)
    base_p = resolve_project_path(hs.portrait_rel)
    candidates = [base_p] + [base_p.with_suffix(ext) for ext in (".png", ".jpg", ".jpeg", ".webp")]
    for p in candidates:
        if p.is_file():
            try:
                loaded = pygame.image.load(str(p))
                if pygame.display.get_surface() is not None:
                    loaded = loaded.convert()
                _PORTRAIT_RAW_CACHE[hero_id] = loaded
                return loaded
            except pygame.error:
                pass
    built = _build_gu_qinghan_portrait(256)
    _PORTRAIT_RAW_CACHE[hero_id] = built
    return built


def draw_hero_portrait(
    surf: pygame.Surface,
    hero_id: str,
    center: Tuple[int, int],
    size: int = 44,
    ring_color: Optional[Color] = None,
) -> pygame.Rect:
    hs = get_hero_spec(hero_id)
    rc = tuple(ring_color or hs.accent_color)
    key = (hero_id, int(size), rc)
    badge = _PORTRAIT_CIRCLE_CACHE.get(key)
    if badge is None:
        sz = int(size)
        badge = pygame.Surface((sz + 4, sz + 4), pygame.SRCALPHA)
        raw = get_hero_portrait_raw(hero_id)
        scaled = pygame.transform.smoothscale(raw, (sz, sz))
        mask = pygame.Surface((sz, sz), pygame.SRCALPHA)
        pygame.draw.circle(mask, (255, 255, 255, 255), (sz // 2, sz // 2), sz // 2)
        scaled_a = scaled.convert_alpha()
        scaled_a.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
        pygame.draw.circle(badge, (10, 12, 18, 220), (sz // 2 + 2, sz // 2 + 2), sz // 2 + 2)
        badge.blit(scaled_a, (2, 2))
        pygame.draw.circle(badge, (*rc, 235), (sz // 2 + 2, sz // 2 + 2), sz // 2 + 1, 2)
        _PORTRAIT_CIRCLE_CACHE[key] = badge
    r = badge.get_rect(center=(int(center[0]), int(center[1])))
    surf.blit(badge, r)
    return r


def get_weapon_icon_raw(weapon_id: str) -> Optional[pygame.Surface]:
    """Load authentic Chinese weapon art icon (cached; None if file absent)."""
    if weapon_id in _WEAPON_ICON_CACHE:
        return _WEAPON_ICON_CACHE[weapon_id]
    fname = f"assets/images/weapon_{weapon_id}.jpg"
    p = resolve_project_path(fname)
    candidates = [p, p.with_suffix(".png"), p.with_suffix(".webp")]
    loaded: Optional[pygame.Surface] = None
    for cp in candidates:
        if cp.is_file():
            try:
                img = pygame.image.load(str(cp))
                if pygame.display.get_surface() is not None:
                    img = img.convert()
                loaded = img
                break
            except pygame.error:
                pass
    _WEAPON_ICON_CACHE[weapon_id] = loaded
    return loaded


def draw_weapon_icon(
    surf: pygame.Surface,
    weapon_id: str,
    rect: pygame.Rect,
    border_color: Optional[Color] = None,
) -> bool:
    """Draw a weapon icon inside ``rect`` preserving aspect ratio (wide 768x384 spear safe)."""
    raw = get_weapon_icon_raw(weapon_id)
    pygame.draw.rect(surf, (16, 18, 22), rect, border_radius=8)
    if raw is None:
        if border_color is not None:
            pygame.draw.rect(surf, border_color, rect, 1, border_radius=8)
        return False
    pad = 4
    avail_w = max(8, rect.w - pad * 2)
    avail_h = max(8, rect.h - pad * 2)
    iw, ih = raw.get_size()
    scale = min(avail_w / max(1, iw), avail_h / max(1, ih))
    tw = max(1, int(round(iw * scale)))
    th = max(1, int(round(ih * scale)))
    scaled = pygame.transform.smoothscale(raw, (tw, th))
    dest = scaled.get_rect(center=rect.center)
    surf.blit(scaled, dest)
    if border_color is not None:
        pygame.draw.rect(surf, border_color, rect, 1, border_radius=8)
    return True


def get_feathered_hero(
    hero_id: str,
    side: str = "right",
    height: int = 720,
    alpha: int = 238,
) -> pygame.Surface:
    """Oversized photoreal hero portrait feathered seamlessly onto dusk key art (cached!)."""
    key = (hero_id, side, int(height), int(alpha))
    cached = _FEATHERED_HERO_CACHE.get(key)
    if cached is not None:
        return cached
    raw = get_hero_portrait_raw(hero_id)
    h = max(64, int(height))
    iw, ih = raw.get_size()
    w = max(64, int(round(iw * (h / max(1, ih)))))
    scaled = pygame.transform.smoothscale(raw, (w, h)).convert_alpha()
    try:
        arr_a = pygame.surfarray.pixels_alpha(scaled)
        xs = np.linspace(0.0, 1.0, w, dtype=np.float32)
        if side == "right":
            # Soft left-edge fade so hero melts into left text area + gentle top/bottom edge melt
            hx = np.clip((xs - 0.04) / 0.42, 0.0, 1.0) ** 1.45
            hx *= np.clip((1.0 - xs) / 0.06, 0.0, 1.0)
        elif side == "left":
            hx = np.clip((0.96 - xs) / 0.42, 0.0, 1.0) ** 1.45
            hx *= np.clip(xs / 0.06, 0.0, 1.0)
        else:  # center / both
            hx = np.clip(xs / 0.25, 0.0, 1.0) * np.clip((1.0 - xs) / 0.25, 0.0, 1.0)
        ys = np.linspace(0.0, 1.0, h, dtype=np.float32)
        hy = np.clip(ys / 0.08, 0.0, 1.0) * np.clip((1.0 - ys) / 0.14, 0.0, 1.0)
        mask = np.outer(hx, hy) * float(alpha)
        arr_a[:, :] = np.clip(mask, 0, 255).astype(np.uint8)
        del arr_a
    except Exception:
        scaled.set_alpha(int(alpha))
    if len(_FEATHERED_HERO_CACHE) > 24:
        _FEATHERED_HERO_CACHE.clear()
    _FEATHERED_HERO_CACHE[key] = scaled
    return scaled


def get_weapon_art_fade(
    weapon_id: str,
    width: int,
    height: int,
    mode: str = "card_left",
) -> Optional[pygame.Surface]:
    """Blend black-bg weapon art seamlessly with horizontal alpha fade & optional rounded crop."""
    key = (weapon_id, int(width), int(height), mode)
    if key in _WEAPON_FADE_CACHE:
        return _WEAPON_FADE_CACHE[key]
    raw = get_weapon_icon_raw(weapon_id)
    if raw is None:
        _WEAPON_FADE_CACHE[key] = None
        return None
    w, h = max(8, int(width)), max(8, int(height))
    iw, ih = raw.get_size()
    # Frame spear head + fluttering crimson tassel dramatically inside narrow card crops!
    if weapon_id == "spear" and mode == "card_left":
        scale = max(w / max(1, iw), h / max(1, ih)) * 1.12
        tw = max(1, int(round(iw * scale)))
        th = max(1, int(round(ih * scale)))
        sc = pygame.transform.smoothscale(raw, (tw, th))
        out = pygame.Surface((w, h), pygame.SRCALPHA)
        # Shift slightly right-anchored so gleaming leaf head & red tassel dominate!
        out.blit(sc, (int((w - tw) * 0.88), int((h - th) * 0.22)))
    else:
        scale = max(w / max(1, iw), h / max(1, ih)) if mode != "contain" else min(w / max(1, iw), h / max(1, ih))
        tw = max(1, int(round(iw * scale)))
        th = max(1, int(round(ih * scale)))
        sc = pygame.transform.smoothscale(raw, (tw, th))
        out = pygame.Surface((w, h), pygame.SRCALPHA)
        out.blit(sc, ((w - tw) // 2, (h - th) // 2))
    try:
        arr_a = pygame.surfarray.pixels_alpha(out)
        xs = np.linspace(0.0, 1.0, w, dtype=np.float32)
        ys = np.linspace(0.0, 1.0, h, dtype=np.float32)
        if mode == "card_left":
            hx = np.clip((1.0 - xs) / 0.45, 0.0, 1.0) ** 1.35
            hy = np.ones(h, dtype=np.float32)
        elif mode == "hero_left":
            hx = np.clip((1.0 - xs) / 0.42, 0.0, 1.0) ** 1.35
            hy = np.clip(ys / 0.14, 0.0, 1.0) * np.clip((1.0 - ys) / 0.14, 0.0, 1.0)
        else:
            hx = np.ones(w, dtype=np.float32)
            hy = np.ones(h, dtype=np.float32)
        arr_a[:, :] = np.clip(np.outer(hx, hy) * 255.0, 0, 255).astype(np.uint8)
        del arr_a
    except Exception:
        pass
    if len(_WEAPON_FADE_CACHE) > 48:
        _WEAPON_FADE_CACHE.clear()
    _WEAPON_FADE_CACHE[key] = out
    return out


class InkRenderer:
    """Draws one full 1280x720 dark-dusk cinematic frame per ``render()`` call."""

    NAMES = ("青衫 · 玩家", "赤笠 · 对手")

    def __init__(self, screen: Optional[pygame.Surface] = None) -> None:
        if not pygame.font.get_init():
            pygame.font.init()
        self.screen: pygame.Surface = screen if screen is not None else pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT))
        self.bg = get_background()
        self.world = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT))
        self.under = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT), pygame.SRCALPHA)
        self.over = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT), pygame.SRCALPHA)
        # Reused per-frame buffers
        self._sprite_surf = pygame.Surface((SPR, SPR), pygame.SRCALPHA)
        self._prop_surf = pygame.Surface((120, 120), pygame.SRCALPHA)
        self._flash_surf = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT), pygame.SRCALPHA)
        self._drawer_surf = pygame.Surface((DRAWER_W, WINDOW_HEIGHT), pygame.SRCALPHA)
        self._hud_plate_surf = pygame.Surface((316, 102), pygame.SRCALPHA)
        pygame.draw.rect(self._hud_plate_surf, (14, 16, 22, 188), self._hud_plate_surf.get_rect(), border_radius=4)
        pygame.draw.rect(self._hud_plate_surf, (92, 96, 110, 145), self._hud_plate_surf.get_rect(), 1, border_radius=4)
        self._dim_match_surf = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT), pygame.SRCALPHA)
        self._dim_match_surf.fill((8, 10, 14, 132))
        self._dim_round_surf = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT), pygame.SRCALPHA)
        self._dim_round_surf.fill((8, 10, 14, 62))
        self._glow_surf = pygame.Surface((76, 76), pygame.SRCALPHA)
        self._minimap_surf = pygame.Surface((MINIMAP_W, MINIMAP_H), pygame.SRCALPHA)
        self._vignette_surf = self._build_vignette()

        self._pillar_sprites: Dict[Tuple[int, str], pygame.Surface] = {}
        self._text_cache: Dict[Tuple, pygame.Surface] = {}
        self._rng = random.Random(1)
        self.frame = 0
        self._last_tick = -1
        self._cam_x: float = 0.0
        self._cam_y: float = 0.0
        self._cam_floor: int = -1
        self._drawer_slide: float = 0.0  # 0=closed (full 1280), 1=open (320px drawer)
        self.dojo_buttons: List[Tuple[pygame.Rect, str, Dict[str, Any]]] = []
        # Subtle screen-space dusk embers
        er = random.Random(99)
        self._dusk_embers = [
            [er.uniform(0, WINDOW_WIDTH), er.uniform(0, WINDOW_HEIGHT), er.uniform(-0.3, 0.25), er.uniform(-0.7, -0.25), er.uniform(1.2, 2.6), er.uniform(0, TAU)]
            for _ in range(16)
        ]
        self._reset_effects()

    def _build_vignette(self) -> pygame.Surface:
        v = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT), pygame.SRCALPHA)
        edge = 120
        for i in range(edge):
            a = int(95 * (1.0 - i / edge) ** 2.1)
            pygame.draw.line(v, (6, 8, 12, a), (0, i), (WINDOW_WIDTH, i))
            pygame.draw.line(v, (6, 8, 12, a), (0, WINDOW_HEIGHT - 1 - i), (WINDOW_WIDTH, WINDOW_HEIGHT - 1 - i))
        for i in range(edge):
            a = int(75 * (1.0 - i / edge) ** 2.1)
            pygame.draw.line(v, (6, 8, 12, a), (i, 0), (i, WINDOW_HEIGHT))
            pygame.draw.line(v, (6, 8, 12, a), (WINDOW_WIDTH - 1 - i, 0), (WINDOW_WIDTH - 1 - i, WINDOW_HEIGHT))
        return v

    def get_camera_offset(self) -> Tuple[float, float]:
        return (self._cam_x, self._cam_y)

    # ----------------------------------------------------------- effect state
    def _reset_effects(self) -> None:
        self.particles: List[Particle] = []
        self.rings: List[Ring] = []
        self.callouts: List[Callout] = []
        self.slashes: List[Slash] = []
        self.props: List[Prop] = []
        self.decals: List[Particle] = []
        self.shake = 0.0
        self.flash: Optional[Tuple[Color, float]] = None
        self.focus: Optional[Tuple[float, float, Color]] = None
        self.hp_trail = [MAX_HP, MAX_HP]
        self.pos_hist: List[Deque[Tuple[float, float, float]]] = [deque(maxlen=12), deque(maxlen=12)]
        self._cam_floor = -1

    def _update_camera(self, arena: ArenaSnapshot, cur_floor: int, view_w: int, snap: bool = False) -> None:
        fx, fy, fw, fh = get_floor_world_rect(cur_floor)
        floor_cx = fx + fw * 0.5
        floor_cy = fy + fh * 0.5

        f0, f1 = arena.fighters
        if f0.floor == f1.floor:
            target_wx = f0.x * 0.60 + f1.x * 0.40
            target_wy = f0.y * 0.60 + f1.y * 0.40
        else:
            target_wx, target_wy = f0.x, f0.y

        pad_x = 120.0
        pad_top = 135.0 if cur_floor == 0 else 95.0
        pad_bot = 85.0
        min_cam_x = min(fx - pad_x, floor_cx - view_w * 0.5)
        max_cam_x = max(fx + fw + pad_x - view_w, floor_cx - view_w * 0.5)
        min_cam_y = min(fy - pad_top, floor_cy - WINDOW_HEIGHT * 0.5)
        max_cam_y = max(fy + fh + pad_bot - WINDOW_HEIGHT, floor_cy - WINDOW_HEIGHT * 0.5)

        tx = clamp(target_wx - view_w * 0.5, min_cam_x, max_cam_x)
        ty = clamp(target_wy - WINDOW_HEIGHT * 0.5, min_cam_y, max_cam_y)
        if snap or self._cam_floor != cur_floor:
            self._cam_x = tx
            self._cam_y = ty
            self._cam_floor = cur_floor
        else:
            self._cam_x = lerp(self._cam_x, tx, 0.16)
            self._cam_y = lerp(self._cam_y, ty, 0.16)

    # ----------------------------------------------------------- text helpers
    def text(self, surf: pygame.Surface, s: str, size: int, color, pos, anchor: str = "topleft",
             kind: str = "ui", bold: bool = False, alpha: int = 255) -> pygame.Rect:
        key = (s, size, tuple(color), kind, bold)
        img = self._text_cache.get(key)
        if img is None:
            if len(self._text_cache) > 900:
                self._text_cache.clear()
            img = get_font(size, kind, bold).render(s, True, color)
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

    def text_outlined(self, surf, s, size, color, outline, pos, anchor="center", kind="brush", bold=True, alpha=255):
        key = ("o", s, size, tuple(color), tuple(outline), kind, bold)
        img = self._text_cache.get(key)
        if img is None:
            if len(self._text_cache) > 900:
                self._text_cache.clear()
            f = get_font(size, kind, bold)
            base = f.render(s, True, color)
            edge = f.render(s, True, outline)
            w, h = base.get_size()
            img = pygame.Surface((w + 6, h + 6), pygame.SRCALPHA)
            for dx in (-2, 0, 2):
                for dy in (-2, 0, 2):
                    if dx or dy:
                        img.blit(edge, (3 + dx, 3 + dy))
            img.blit(base, (3, 3))
            self._text_cache[key] = img
        if alpha < 255:
            img = img.copy()
            img.set_alpha(alpha)
        r = img.get_rect()
        setattr(r, anchor, (int(pos[0]), int(pos[1])))
        surf.blit(img, r)
        return r

    def wrap(self, s: str, size: int, width: int, kind: str = "ui", max_lines: int = 99) -> List[str]:
        return wrap_cjk_text(s, size, width, kind=kind, max_lines=max_lines)

    # ----------------------------------------------------------- main entry
    def render(
        self,
        arena: ArenaSnapshot,
        events: Sequence[CombatEvent],
        telemetry: TelemetrySnapshot,
        screen: Optional[pygame.Surface] = None,
        waters: Sequence[Any] = (),
        hazards: Sequence[dict] = (),
    ) -> pygame.Surface:
        out = screen if screen is not None else self.screen
        self.frame += 1
        snap_cam = arena.tick + 5 < self._last_tick
        if snap_cam:
            self._reset_effects()
        self._last_tick = arena.tick
        frozen = (arena.hitstop_ticks > 0) and (not arena.match_over)
        if arena.match_over or telemetry.tower_cleared_awaiting_exit:
            self.focus = None

        # Smoothly animate the F2 AI-telemetry drawer (closed by default!)
        drawer_target = 1.0 if telemetry.debug_overlay else 0.0
        self._drawer_slide += (drawer_target - self._drawer_slide) * (1.0 if snap_cam else 0.30)
        if abs(self._drawer_slide - drawer_target) < 0.01:
            self._drawer_slide = drawer_target
        view_w = int(WINDOW_WIDTH - DRAWER_W * self._drawer_slide)

        for ev in events:
            self._on_event(ev, arena)
        for i, f in enumerate(arena.fighters):
            self.pos_hist[i].append((f.x, f.y, f.facing))
            if f.hp < self.hp_trail[i] - 1e-6:
                self.hp_trail[i] = max(f.hp, self.hp_trail[i] - 6.0 if not frozen else self.hp_trail[i])
            else:
                self.hp_trail[i] = f.hp
        if not frozen:
            self._ambient(arena)
        self._update_fx(frozen)

        cur_floor = int(arena.fighters[0].floor)
        self._update_camera(arena, cur_floor, view_w=max(ARENA_WIDTH, view_w), snap=snap_cam)
        cx, cy = self._cam_x, self._cam_y

        floor_cv = _get_floor_canvas(cur_floor)
        floor_layout = get_floor_layout(cur_floor)
        src_rect = pygame.Rect(int(round(cx + floor_cv.ox)), int(round(cy + floor_cv.oy)), WINDOW_WIDTH, WINDOW_HEIGHT)
        self.world.fill(C["paper_bg"])
        self.world.blit(floor_cv.surface, (0, 0), src_rect)
        self.under.fill((0, 0, 0, 0))
        self.over.fill((0, 0, 0, 0))

        self._draw_decals(cx, cy)
        self._draw_props(self.world, cx, cy)
        self._draw_floor_portals(
            self.world, floor_layout, arena, cx, cy,
            tower_mode=telemetry.tower_mode,
            tower_floor=telemetry.tower_floor,
            tower_cleared=telemetry.tower_cleared_awaiting_exit,
            min_backtrack_floor=telemetry.tower_min_backtrack_floor,
        )
        if waters or hazards:
            self._draw_terrain_and_hazards(self.world, waters, hazards, cx, cy)
            # Subtle diegetic swim indicator on the player when wading in water
            p0 = arena.fighters[0]
            if p0.floor == cur_floor and p0.state != FighterState.KO and any(w.contains(p0.x, p0.y) for w in waters):
                self.text_outlined(self.over, "涉水 · 禁蓄振", 11, (164, 232, 248), C["obsidian"], (p0.x - cx, p0.y - cy + 38), "center", "ui")
        self._draw_soul_blooms(self.world, arena, cur_floor, cx, cy)
        self._draw_blade_shrines(self.world, arena, cur_floor, cx, cy)
        self._draw_ground_drops(self.world, arena, cur_floor, cx, cy)

        pkind = floor_layout.pillar_kind
        for px, py, pr in floor_layout.pillars:
            key = (int(pr), pkind)
            spr = self._pillar_sprites.get(key)
            if spr is None:
                spr = _make_pillar_sprite(pr, pkind)
                self._pillar_sprites[key] = spr
            self.world.blit(spr, (px - cx - spr.get_width() // 2, py - cy - spr.get_height() // 2))

        view_fighters = (_shift_fighter(arena.fighters[0], cx, cy), _shift_fighter(arena.fighters[1], cx, cy))
        visible_ids = [
            i for i in range(2)
            if arena.fighters[i].floor == cur_floor
            and not (telemetry.tower_cleared_awaiting_exit and i == 1 and arena.fighters[1].state == FighterState.KO)
        ]
        for i in visible_ids:
            hide_foe = i == 1 and arena.fighters[1].in_stealth and not telemetry.debug_overlay
            if not hide_foe:
                self._draw_fighter_under(view_fighters[i], i, cx, cy)

        if telemetry.debug_overlay and arena.fighters[0].floor == arena.fighters[1].floor:
            self._draw_debug_under(view_fighters)
        # Live diegetic Boss vision & weapon attack reach rings (visible in PVE/Tower without F2!)
        if (
            (telemetry.game_mode == GameMode.SHOWDOWN_PVE or telemetry.tower_mode)
            and not arena.match_over
            and arena.fighters[1].floor == cur_floor
            and arena.fighters[1].state != FighterState.KO
        ):
            self._draw_boss_range_rings(arena, view_fighters[1], telemetry)
        if telemetry.grapple_aiming:
            self._draw_grapple_aim_overlay(self.under, view_fighters[0], telemetry, cx, cy, view_w)
        self.world.blit(self.under, (0, 0))

        for i in sorted(visible_ids, key=lambda k: arena.fighters[k].y):
            in_w = bool(waters) and any(w.contains(arena.fighters[i].x, arena.fighters[i].y) for w in waters)
            self._draw_fighter_sprite(view_fighters[i], i, debug_overlay=telemetry.debug_overlay, in_water=in_w)
        for i in visible_ids:
            hide_foe = i == 1 and arena.fighters[1].in_stealth and not telemetry.debug_overlay
            if not hide_foe:
                self._draw_fighter_over(view_fighters[i], i)
                self._draw_v2_fighter_telegraphs(self.over, view_fighters[i], i, debug_overlay=telemetry.debug_overlay)

        if floor_cv.bamboo_overlay is not None:
            self.world.blit(floor_cv.bamboo_overlay, (0, 0), src_rect)
            # Subtle stealth proximity halo when player hides inside bamboo!
            p0 = arena.fighters[0]
            if p0.floor == cur_floor and p0.in_stealth:
                psx, psy = int(p0.x - cx), int(p0.y - cy)
                dashed_circle(self.over, (132, 232, 178, 130), (psx, psy), BAMBOO_REVEAL_DIST, 1, 28, self.frame * 0.025)

        self._draw_rings(cx, cy)
        self._draw_particles(cx, cy)
        if telemetry.debug_overlay and arena.fighters[0].floor == arena.fighters[1].floor:
            self._draw_debug_over(arena, view_fighters, telemetry, cx, cy, view_w)
        self._draw_slashes(cx, cy)
        self._draw_projectiles(self.over, arena, cur_floor, cx, cy)
        self._draw_tether_links(self.over, arena, cur_floor, cx, cy)
        if frozen and self.focus is not None:
            self._draw_focus_lines(arena, cx, cy)
        self.world.blit(self.over, (0, 0))
        self._draw_callouts(self.world, cx, cy, view_w)
        self._draw_dusk_embers(self.world)

        # --- compose final 1280x720 ---
        ox = oy = 0
        if self.shake > 0.3:
            ox = int(self._rng.uniform(-self.shake, self.shake))
            oy = int(self._rng.uniform(-self.shake, self.shake))
        if ox or oy:
            out.fill(C["obsidian"])
        out.blit(self.world, (ox, oy))
        out.blit(self._vignette_surf, (0, 0))
        if self.flash is not None:
            col, a = self.flash
            self._flash_surf.fill((*col, int(a)))
            out.blit(self._flash_surf, (0, 0))
        if arena.fighters[0].state == FighterState.DISARMED and not arena.match_over:
            # Pulsing crimson border vignette so player unmistakably feels parry disarm stagger!
            pulse_a = int(115 + 75 * math.sin(self.frame * 0.35))
            pygame.draw.rect(out, (228, 36, 52, pulse_a), (0, 0, WINDOW_WIDTH, WINDOW_HEIGHT), 10)
            warn_w = 276
            wb = pygame.Rect((view_w - warn_w) // 2, WINDOW_HEIGHT - 122, warn_w, 34)
            pygame.draw.rect(out, (68, 16, 20, 232), wb, border_radius=5)
            pygame.draw.rect(out, C["red_parry"], wb, 2, border_radius=5)
            rem_s = max(0.0, arena.fighters[0].disarm_ticks / TICK_RATE)
            self.text(out, f"被振刀缴械 · 僵直 {rem_s:.1f}s!", 15, (255, 214, 204), wb.center, "center", "brush", True)

        self._draw_arena_hud(out, arena, telemetry, view_w)
        self.dojo_buttons = []
        if telemetry.game_mode == GameMode.DOJO_TUTORIAL and not arena.match_over:
            self._draw_dojo_bar(out, telemetry, view_w)
        self._draw_minimap(out, arena, floor_layout, telemetry, cx, cy, view_w)
        if self._drawer_slide > 0.01:
            dx = int(WINDOW_WIDTH - DRAWER_W * self._drawer_slide)
            self._draw_ai_drawer(out, arena, telemetry, dx)
        self._draw_ai_toggle_pill(out, telemetry)
        if arena.interact_prompt:
            ipx, ipy = arena.interact_prompt_pos
            sx = clamp(ipx - cx, 120, view_w - 120)
            sy = clamp(ipy - cy - 42, 118, WINDOW_HEIGHT - 86)
            tw = get_font(13, "ui", True).size(arena.interact_prompt)[0] + 22
            pr = pygame.Rect(int(sx - tw // 2), int(sy - 13), tw, 26)
            pygame.draw.rect(out, (16, 20, 28, 236), pr, border_radius=4)
            pygame.draw.rect(out, C["blue_tier2"], pr, 2, border_radius=4)
            self.text(out, arena.interact_prompt, 13, (255, 240, 198), pr.center, "center", "ui", True)
        if (arena.match_over or arena.round_over) and not telemetry.tower_cleared_awaiting_exit:
            self._draw_result_card(out, arena, telemetry)
        return out

    def _draw_dusk_embers(self, surf: pygame.Surface) -> None:
        for e in self._dusk_embers:
            e[0] = (e[0] + e[2] + math.sin(self.frame * 0.02 + e[5]) * 0.2) % WINDOW_WIDTH
            e[1] = (e[1] + e[3]) % WINDOW_HEIGHT
            flick = 0.5 + 0.5 * math.sin(self.frame * 0.07 + e[5])
            col = (244, 134, 62, int(135 * flick))
            pygame.draw.circle(self.over, col, (int(e[0]), int(e[1])), max(1, int(e[4])))

    def _draw_floor_portals(
        self,
        surf: pygame.Surface,
        layout: FloorLayout,
        arena: ArenaSnapshot,
        cx: float,
        cy: float,
        tower_mode: bool = False,
        tower_floor: int = 1,
        tower_cleared: bool = False,
        min_backtrack_floor: int = 1,
    ) -> None:
        if not arena.multi_floor_enabled:
            return
        opp_floor = arena.fighters[1].floor
        p1_floor = arena.fighters[0].floor
        pulse = 0.5 + 0.5 * math.sin(self.frame * 0.12)
        for p in layout.portals:
            sx, sy = p.x - cx, p.y - cy
            if sx < -80 or sx > WINDOW_WIDTH + 80 or sy < -80 or sy > WINDOW_HEIGHT + 80:
                continue
            rad = int(p.radius)
            non_adj = tower_mode and abs(p.target_floor - p1_floor) != 1
            treat_as_up = (p.target_floor > p1_floor) or (tower_mode and p1_floor == 7 and tower_cleared)
            up_locked = tower_mode and treat_as_up and (not tower_cleared)
            down_locked = tower_mode and (not treat_as_up) and (tower_floor <= max(1, min_backtrack_floor))
            is_locked = (p.target_floor > arena.max_unlocked_floor and not (tower_mode and p1_floor == 7 and tower_cleared)) or non_adj or up_locked or down_locked

            def _portal_pill_rect(label: str, fsz: int = 11) -> pygame.Rect:
                tw_local = get_font(fsz, "ui", True).size(label)[0] + 16
                # Keep labels clear of the left HP/XP/Souljade HUD (y<=176) & right Boss Aegis HUD (y<=154)!
                py_local = sy + rad + 16 if sy < 190 else sy - rad - 14
                if sx < 410 or sx > WINDOW_WIDTH - 410:
                    if py_local < 194:
                        py_local = max(196, sy + rad + 18)
                px_local = max(12, min(WINDOW_WIDTH - tw_local - 12, int(sx - tw_local // 2)))
                return pygame.Rect(px_local, int(py_local - 10), tw_local, 21)

            if is_locked:
                # Sealed bronze-iron gate for progressive Showdown/Tower floor locking
                pygame.draw.circle(self.under, (26, 22, 24, 186), (int(sx), int(sy)), rad)
                pygame.draw.circle(self.under, (156, 114, 78, 235), (int(sx), int(sy)), rad, 3)
                d = int(rad * 0.56)
                pygame.draw.line(self.under, (164, 114, 78, 220), (int(sx - d), int(sy - d)), (int(sx + d), int(sy + d)), 3)
                pygame.draw.line(self.under, (164, 114, 78, 220), (int(sx - d), int(sy + d)), (int(sx + d), int(sy - d)), 3)
                # Center padlock emblem
                pygame.draw.rect(self.under, (218, 168, 96, 245), (int(sx - 6), int(sy - 2), 12, 10), border_radius=2)
                pygame.draw.arc(self.under, (218, 168, 96, 245), (int(sx - 5), int(sy - 9), 10, 10), 0, math.pi, 2)
                if tower_mode:
                    if down_locked:
                        tag = "已是最底层" if tower_floor <= 1 else "限退1层 · 不可再退"
                    else:
                        tag = "不可跨层跳转" if non_adj else f"击破首领开启 第{tower_floor + 1}层"
                else:
                    tag = f"未解锁 · 第 {p.target_floor + 1} 关开启"
                pr = _portal_pill_rect(tag, 11)
                pygame.draw.rect(surf, (18, 16, 20, 232), pr, border_radius=3)
                pygame.draw.rect(surf, (164, 118, 76), pr, 1, border_radius=3)
                self.text(surf, tag, 11, (238, 194, 138), pr.center, "center", "ui", True)
                continue
            leads_to_opp = (not tower_mode) and (opp_floor != p1_floor) and (
                p.target_floor == opp_floor
                or (opp_floor > p1_floor and p.target_floor > p1_floor)
                or (opp_floor < p1_floor and p.target_floor < p1_floor)
            )
            col = C["red_parry"] if leads_to_opp else C["portal_gold"]
            pygame.draw.circle(self.under, (*col, int(36 + 26 * pulse)), (int(sx), int(sy)), rad)
            pygame.draw.circle(self.under, (*col, 220), (int(sx), int(sy)), rad, 2)
            if tower_mode:
                tag = f"[E] ↑ 前往第 {tower_floor + 1} 层" if treat_as_up else f"[E] ↓ 返回第 {max(1, tower_floor - 1)} 层"
            else:
                tag = f"敌方在此 · {p.label}" if leads_to_opp else p.label
            pr = _portal_pill_rect(tag, 12)
            pygame.draw.rect(surf, (16, 18, 26, 228), pr, border_radius=4)
            pygame.draw.rect(surf, col, pr, 1, border_radius=4)
            self.text(surf, tag, 12, (250, 240, 214) if not leads_to_opp else (255, 206, 196), pr.center, "center", "ui", True)

    def _draw_terrain_and_hazards(
        self,
        surf: pygame.Surface,
        waters: Sequence[Any],
        hazards: Sequence[dict],
        cx: float,
        cy: float,
    ) -> None:
        """Render pure-2D swimming ponds and telegraphed Tower arena traps (spikes / barrels)."""
        t_anim = self.frame * 0.045
        for w in waters:
            sx, sy = int(w.x - cx), int(w.y - cy)
            rx, ry = int(w.rx), int(w.ry)
            if sx + rx < -40 or sx - rx > WINDOW_WIDTH + 40 or sy + ry < -40 or sy - ry > WINDOW_HEIGHT + 40:
                continue
            is_spring = "温泉" in w.label
            is_frost = "寒潭" in w.label
            outer_col = (146, 126, 98) if is_spring else ((112, 178, 214) if is_frost else (76, 118, 112))
            body_col = (68, 134, 148, 146) if is_spring else ((48, 108, 152, 156) if is_frost else (44, 102, 108, 152))
            inner_col = (118, 198, 206, 82) if is_spring else ((136, 214, 246, 78) if is_frost else (92, 172, 168, 76))
            # Stone basin bank + layered translucent water ellipse
            pygame.draw.ellipse(surf, outer_col, (sx - rx - 6, sy - ry - 5, rx * 2 + 12, ry * 2 + 10))
            w_rect = pygame.Rect(sx - rx, sy - ry, rx * 2, ry * 2)
            w_surf = pygame.Surface((w_rect.w, w_rect.h), pygame.SRCALPHA)
            pygame.draw.ellipse(w_surf, body_col, (0, 0, w_rect.w, w_rect.h))
            pygame.draw.ellipse(w_surf, inner_col, (int(w_rect.w * 0.12), int(w_rect.h * 0.12), int(w_rect.w * 0.76), int(w_rect.h * 0.76)))
            # Soft animated ripples
            for k in range(3):
                phase = (t_anim + k * 0.37) % 1.0
                rr_x = int(w_rect.w * (0.16 + 0.28 * phase))
                rr_y = int(w_rect.h * (0.16 + 0.28 * phase))
                ra = int((1.0 - phase) * 110)
                if ra > 8:
                    pygame.draw.ellipse(w_surf, (218, 246, 252, ra), (w_rect.w // 2 - rr_x, w_rect.h // 2 - rr_y, rr_x * 2, rr_y * 2), 1)
            surf.blit(w_surf, w_rect.topleft)
            # Subtle lotus pads on lotus ponds
            if "荷" in w.label or "莲" in w.label or "玉" in w.label:
                for lx_off, ly_off, lr in ((-0.42, -0.18, 10), (0.36, 0.22, 12), (-0.18, 0.34, 8)):
                    lx, ly = int(sx + rx * lx_off), int(sy + ry * ly_off)
                    pygame.draw.circle(surf, (58, 118, 72), (lx, ly), lr)
                    pygame.draw.circle(surf, (92, 154, 96), (lx - 1, ly - 1), max(2, lr - 2), 1)
                pygame.draw.circle(surf, (238, 182, 194), (int(sx + rx * 0.36), int(sy + ry * 0.22)), 4)
            pygame.draw.ellipse(surf, (186, 232, 236), w_rect, 1)
            self.text_outlined(surf, f"{w.label} · 涉水慢/禁蓄振", 11, (206, 240, 246), C["obsidian"], (sx, sy + ry + 12), "center", "ui")

        for h in hazards:
            sx, sy = int(h["x"] - cx), int(h["y"] - cy)
            rad = int(h["radius"])
            if sx + 140 < 0 or sx - 140 > WINDOW_WIDTH or sy + 140 < 0 or sy - 140 > WINDOW_HEIGHT:
                continue
            kind = h["kind"]
            st = h["state"]
            if kind == "spikes":
                if st == "idle":
                    pygame.draw.circle(surf, (42, 42, 46), (sx, sy), rad)
                    pygame.draw.circle(surf, (96, 98, 106), (sx, sy), rad, 2)
                    for k in range(6):
                        a = k * TAU / 6
                        px_h, py_h = int(sx + math.cos(a) * rad * 0.56), int(sy + math.sin(a) * rad * 0.56)
                        pygame.draw.circle(surf, (18, 18, 22), (px_h, py_h), 5)
                        pygame.draw.circle(surf, (84, 86, 92), (px_h, py_h), 5, 1)
                elif st == "telegraph":
                    pulse = 0.55 + 0.45 * math.sin(self.frame * 0.42)
                    pygame.draw.circle(self.under, (242, 174, 52, int(48 + 44 * pulse)), (sx, sy), rad)
                    dashed_circle(self.under, (252, 198, 64, 245), (sx, sy), rad + 4, 3, 20, self.frame * 0.08)
                    pygame.draw.circle(surf, (56, 48, 38), (sx, sy), rad, 2)
                    self.text_outlined(self.over, "地刺预警!", 11, (255, 222, 128), C["obsidian"], (sx, sy - rad - 10), "center", "ui")
                else:  # active
                    pygame.draw.circle(surf, (78, 26, 26), (sx, sy), rad)
                    pygame.draw.circle(surf, (238, 74, 62), (sx, sy), rad, 3)
                    for k in range(7):
                        a = k * TAU / 6 if k < 6 else 0.0
                        dist = rad * 0.56 if k < 6 else 0.0
                        px_h, py_h = int(sx + math.cos(a) * dist), int(sy + math.sin(a) * dist)
                        pygame.draw.polygon(surf, (226, 232, 242), [(px_h - 6, py_h + 6), (px_h, py_h - 18), (px_h + 6, py_h + 6)])
                        pygame.draw.polygon(surf, (226, 62, 54), [(px_h - 2, py_h - 6), (px_h, py_h - 18), (px_h + 2, py_h - 6)])
            elif kind == "barrel":
                if st == "exploded":
                    pygame.draw.circle(self.under, (22, 18, 18, 165), (sx, sy), rad + 18)
                    pygame.draw.circle(self.under, (64, 42, 32, 110), (sx, sy), rad + 8, 2)
                elif st == "idle":
                    pygame.draw.ellipse(surf, (12, 10, 12), (sx - rad + 2, sy - rad + 8, rad * 2 - 4, rad * 2 - 6))
                    pygame.draw.circle(surf, (132, 42, 34), (sx, sy), rad - 3)
                    pygame.draw.circle(surf, (46, 36, 34), (sx, sy), rad - 3, 3)
                    pygame.draw.circle(surf, (192, 146, 68), (sx, sy), rad - 9, 2)
                    self.text_outlined(surf, "火", 13, (255, 224, 152), (92, 24, 18), (sx, sy), "center", "brush")
                else:  # telegraph countdown fuse before blast!
                    pulse = 0.5 + 0.5 * math.sin(self.frame * 0.55)
                    tele_max = max(1, h.get("telegraph_ticks", 36))
                    frac = clamp(h.get("timer", 0) / tele_max)
                    pygame.draw.circle(self.under, (238, 66, 38, int(36 + 52 * pulse)), (sx, sy), 120)
                    dashed_circle(self.under, (255, 112, 62, 240), (sx, sy), 120, 2, 28, -self.frame * 0.1)
                    pygame.draw.circle(surf, (236, 86, 42), (sx, sy), rad - 2)
                    pygame.draw.circle(surf, (255, 226, 132), (sx, sy), rad - 2, 3)
                    pts = arc_pts(sx, sy, rad + 8, -math.pi / 2, -math.pi / 2 + TAU * frac, 24)
                    if len(pts) > 1:
                        pygame.draw.lines(self.over, (255, 214, 96, 250), False, pts, 3)
                    self.text_outlined(self.over, "即将引爆!", 11, (255, 218, 128), C["obsidian"], (sx, sy - rad - 12), "center", "ui")

    def _draw_soul_blooms(self, surf: pygame.Surface, arena: ArenaSnapshot, cur_floor: int, cx: float, cy: float) -> None:
        pulse = 0.5 + 0.5 * math.sin(self.frame * 0.14)
        for b in arena.blooms:
            if b.floor != cur_floor:
                continue
            bx, by = int(b.x - cx), int(b.y - cy)
            if bx < -48 or bx > WINDOW_WIDTH + 48 or by < -48 or by > WINDOW_HEIGHT + 48:
                continue
            if b.active:
                self._glow_surf.fill((0, 0, 0, 0))
                pygame.draw.circle(self._glow_surf, (*C["bloom_jade"], int(62 + 38 * pulse)), (38, 38), int(24 + 4 * pulse))
                surf.blit(self._glow_surf, (bx - 38, by - 38))
                for k in range(6):
                    a = self.frame * 0.03 + k * math.pi / 3.0
                    pygame.draw.circle(surf, C["bloom_jade"], (bx + int(math.cos(a) * 10), by + int(math.sin(a) * 10)), 6)
                pygame.draw.circle(surf, C["blue_tier2"], (bx, by), 5)
                pygame.draw.circle(surf, (18, 30, 26), (bx, by), 15, 1)
                self.text_outlined(surf, "返魂花", 11, C["bloom_jade"], C["obsidian"], (bx, by + 22), "center", "ui")
            else:
                secs = max(1, math.ceil(b.respawn_ticks / TICK_RATE))
                pygame.draw.circle(surf, C["ink_light"], (bx, by), 10, 1)
                self.text(surf, f"{secs}s", 11, C["ink_mid"], (bx, by + 16), "center", "ui")

    def _draw_blade_shrines(self, surf: pygame.Surface, arena: ArenaSnapshot, cur_floor: int, cx: float, cy: float) -> None:
        pulse = 0.5 + 0.5 * math.sin(self.frame * 0.11)
        for sh in arena.shrines:
            if sh.floor != cur_floor:
                continue
            sx, sy = int(sh.x - cx), int(sh.y - cy)
            if sx < -56 or sx > WINDOW_WIDTH + 56 or sy < -56 or sy > WINDOW_HEIGHT + 56:
                continue
            if sh.active:
                self._glow_surf.fill((0, 0, 0, 0))
                pygame.draw.circle(self._glow_surf, (*C["ochre_gold"], int(58 + 38 * pulse)), (38, 38), int(26 + 5 * pulse))
                surf.blit(self._glow_surf, (sx - 38, sy - 38))
                pts = [(sx, sy - 18), (sx + 13, sy), (sx, sy + 16), (sx - 13, sy)]
                pygame.draw.polygon(surf, (38, 32, 26), pts)
                pygame.draw.polygon(surf, C["ochre_gold"], pts, 2)
                pygame.draw.line(surf, C["vermilion"], (sx, sy - 10), (sx, sy + 8), 2)
                pygame.draw.circle(surf, C["blue_tier2"], (sx, sy - 2), 3)
                self.text_outlined(surf, "剑意碑", 11, C["blue_tier2"], C["obsidian"], (sx, sy + 24), "center", "ui")
            else:
                secs = max(1, math.ceil(sh.respawn_ticks / TICK_RATE))
                rad = int(BLADE_SHRINE_RADIUS * 0.5)
                pygame.draw.polygon(surf, C["ink_light"], [(sx, sy - rad), (sx + rad, sy), (sx, sy + rad), (sx - rad, sy)], 1)
                self.text(surf, f"{secs}s", 11, C["ink_mid"], (sx, sy + 18), "center", "ui")

    def _draw_grapple_aim_overlay(
        self, surf: pygame.Surface, me: FighterSnapshot, tel: TelemetrySnapshot, cx: float, cy: float, view_w: int
    ) -> None:
        mx = tel.grapple_aim_pos[0] - cx
        my = tel.grapple_aim_pos[1] - cy
        r = int(GRAPPLE_MAX_RANGE)
        pygame.draw.circle(surf, (*C["grapple_cyan"], 22), (int(me.x), int(me.y)), r)
        pygame.draw.circle(surf, (*C["grapple_cyan"], 185), (int(me.x), int(me.y)), r, 2)
        dist = math.hypot(mx - me.x, my - me.y)
        in_range = dist <= GRAPPLE_MAX_RANGE + GRAPPLE_CLICK_SLACK and 0 <= mx < view_w
        line_col = (*C["grapple_cyan"], 230) if in_range else (*C["ink_light"], 160)
        steps = max(4, int(min(dist, GRAPPLE_MAX_RANGE + 140) / 14))
        for k in range(0, steps, 2):
            t0, t1 = k / steps, min(1.0, (k + 1) / steps)
            p0 = (me.x + (mx - me.x) * t0, me.y + (my - me.y) * t0)
            p1 = (me.x + (mx - me.x) * t1, me.y + (my - me.y) * t1)
            pygame.draw.line(surf, line_col, p0, p1, 3 if in_range else 2)
        tx, ty = int(clamp(mx, 8, view_w - 8)), int(clamp(my, 8, WINDOW_HEIGHT - 8))
        rc = C["grapple_cyan"] if in_range else C["ink_mid"]
        pygame.draw.circle(surf, (*rc, 235), (tx, ty), 14, 2)
        pygame.draw.line(surf, (*rc, 235), (tx - 20, ty), (tx + 20, ty), 2)
        pygame.draw.line(surf, (*rc, 235), (tx, ty - 20), (tx, ty + 20), 2)
        tip = f"可勾 ({int(dist)}px) · 左键发射 / 右键取消" if in_range else f"超出飞索 ({int(dist)}/{r}px)"
        tip_x = clamp(tx, 130, view_w - 130)
        tip_y = clamp(ty - 30, 124, WINDOW_HEIGHT - 50)
        self.text_outlined(surf, tip, 13, rc, C["obsidian"], (tip_x, tip_y), "center", "ui")

    def _draw_v2_fighter_telegraphs(
        self, surf: pygame.Surface, f: FighterSnapshot, idx: int, debug_overlay: bool = False
    ) -> None:
        if f.state == FighterState.CHUANG_BU:
            self.text_outlined(surf, "闯步·保蓄!" if f.chuangbu_was_charging else "闯步!", 13, (112, 240, 248), C["obsidian"], (f.x, f.y - 58), "center", "ui")
        elif f.state == FighterState.CHARGING:
            p1 = min(1.0, f.charge_ticks / max(1, CHARGE_TIER1_TICKS))
            p2 = max(0.0, min(1.0, (f.charge_ticks - CHARGE_TIER1_TICKS) / max(1, CHARGE_TIER2_TICKS - CHARGE_TIER1_TICKS)))
            rad = int(34 + p1 * 12)
            col = C["blue_tier2"] if f.charge_tier >= 2 else C["blue_focus"]
            pygame.draw.circle(surf, (*col, 55), (int(f.x), int(f.y)), rad)
            pygame.draw.arc(
                surf, (*col, 245), (int(f.x) - rad, int(f.y) - rad, rad * 2, rad * 2),
                -math.pi / 2, -math.pi / 2 + TAU * (p2 if f.charge_tier >= 1 else p1), 4,
            )
            if f.blue_armor:
                lbl = "蓝霸体 2.0!" if f.charge_tier >= 2 else ("蓝霸体 1.0!" if f.charge_tier >= 1 else "真·蓝霸体")
                self.text_outlined(surf, lbl, 13, col, C["obsidian"], (f.x, f.y - 54), "center", "ui")
        elif f.state == FighterState.WHITE_3:
            self.text_outlined(surf, "蓝三段!", 13, C["blue_focus"], C["obsidian"], (f.x, f.y - 54), "center", "ui")

        if f.state in (FighterState.DISARMED, FighterState.AEGIS_BROKEN):
            pulse = (self.frame // 8) % 2 == 0
            if f.state == FighterState.DISARMED:
                rem_s = max(0.0, f.disarm_ticks / TICK_RATE)
                frac = clamp(f.disarm_ticks / max(1, DISARM_DURATION_TICKS))
                msg = f"缴械僵直 {rem_s:.1f}s" if idx == 0 else f"[左键] 振刀处决! {rem_s:.1f}s"
                col = C["red_parry"] if pulse else C["awaken_flame"]
                self.text_outlined(surf, msg, 16, col, C["obsidian"], (f.x, f.y - 72), "center", "brush")
                bar_r = pygame.Rect(int(f.x - 38), int(f.y + 34), 76, 8)
                pygame.draw.rect(surf, (24, 12, 14, 228), bar_r, border_radius=3)
                pygame.draw.rect(surf, (238, 42, 58), (bar_r.x + 1, bar_r.y + 1, int((bar_r.w - 2) * frac), bar_r.h - 2), border_radius=2)
                pygame.draw.rect(surf, (255, 214, 198), bar_r, 1, border_radius=3)
            else:
                msg = "[左键] 破罡处决!"
                col = C["red_parry"] if pulse else C["awaken_flame"]
                self.text_outlined(surf, msg, 16, col, C["obsidian"], (f.x, f.y - 56), "center", "brush")

        if f.post_grapple_blue_ticks > 0 and f.state != FighterState.DISARMED:
            # 飞索绝影 electric-cyan guaranteed blue focus aura!
            rad_fg = 34 + int(3 * math.sin(self.frame * 0.25))
            pygame.draw.circle(surf, (76, 214, 255, 200), (int(f.x), int(f.y)), rad_fg, 2)
            self.text_outlined(surf, "飞索必蓝!", 12, (148, 236, 255), C["obsidian"], (f.x, f.y - 44), "center", "ui", True)

        if f.state == FighterState.HEALING:
            rad = 34
            pygame.draw.circle(surf, (*C["heal_jade"], 45), (int(f.x), int(f.y)), rad)
            pygame.draw.arc(
                surf, (*C["heal_jade"], 245), (int(f.x) - rad, int(f.y) - rad, rad * 2, rad * 2),
                -math.pi / 2, -math.pi / 2 + TAU * clamp(f.heal_progress), 4,
            )
            self.text_outlined(surf, "凝血回春…", 13, C["heal_jade"], C["obsidian"], (f.x, f.y - 54), "center", "ui")

        if f.in_stealth and (idx == 0 or debug_overlay):
            lbl = "隐匿 · 敌方丢失视野" if idx == 0 else "隐匿中"
            self.text_outlined(surf, lbl, 12, (152, 238, 186), C["obsidian"], (f.x, f.y + 38), "center", "ui")
        elif f.is_unarmed and f.state != FighterState.DISARMED:
            self.text_outlined(surf, "赤手空拳 · [E]拾兵", 11, (255, 162, 146), C["obsidian"], (f.x, f.y + 38), "center", "ui")
        elif f.frozen_ticks > 0:
            self.text_outlined(surf, f"冰封! {f.frozen_ticks / TICK_RATE:.1f}s", 13, (176, 246, 255), (10, 32, 54), (f.x, f.y - 72), "center", "brush")
        elif f.ice_block_ticks > 0:
            self.text_outlined(surf, "玄冰护茧 · 免伤回血", 12, (164, 242, 255), (10, 32, 54), (f.x, f.y - 58), "center", "ui")
        elif f.silence_ticks > 0:
            self.text_outlined(surf, f"封印 {f.silence_ticks // TICK_RATE + 1}s", 11, (248, 108, 132), C["obsidian"], (f.x, f.y + 38), "center", "ui")
        elif f.chill_ticks > 0:
            self.text_outlined(surf, f"冰缓 {f.chill_ticks // TICK_RATE + 1}s", 11, (152, 234, 255), C["obsidian"], (f.x, f.y + 38), "center", "ui")
        elif f.burn_ticks > 0:
            self.text_outlined(surf, f"灼烧 {f.burn_ticks // TICK_RATE + 1}s", 11, (255, 168, 62), C["obsidian"], (f.x, f.y + 38), "center", "ui")
        elif f.shrine_ticks > 0:
            self.text_outlined(surf, f"剑意 {f.shrine_ticks // TICK_RATE + 1}s", 11, C["blue_tier2"], C["obsidian"], (f.x, f.y + 38), "center", "ui")
        # 顾清寒「冰寒飞影」remaining frost-dash diamond pips
        if f.awakened_ticks > 0 and f.hero_id == "gu_qinghan":
            for k in range(2):
                px = int(f.x - 10 + k * 20)
                py = int(f.y + 40)
                pts = [(px, py - 6), (px + 6, py), (px, py + 6), (px - 6, py)]
                col = (148, 238, 255) if k < f.ice_dash_charges else (48, 62, 74)
                pygame.draw.polygon(surf, col, pts)
                pygame.draw.polygon(surf, (16, 28, 38), pts, 1)

    draw = render

    def save(self, path: str, surface: Optional[pygame.Surface] = None) -> None:
        pygame.image.save(surface if surface is not None else self.screen, path)

    # ----------------------------------------------------------- event -> VFX
    def _fpos(self, arena: ArenaSnapshot, idx: int) -> Point:
        if 0 <= idx < 2:
            return (arena.fighters[idx].x, arena.fighters[idx].y)
        return (ARENA_CENTER[0], ARENA_CENTER[1])

    def _evpos(self, ev: CombatEvent, arena: ArenaSnapshot, prefer_target: bool = False) -> Point:
        if ev.x or ev.y:
            return (ev.x, ev.y)
        if prefer_target and ev.target_id in (0, 1):
            return self._fpos(arena, ev.target_id)
        return self._fpos(arena, ev.actor_id)

    def _splat(self, x, y, ang, n, color, speed=(2.2, 8.2), spread=0.95, size=(2.0, 6.2), life=(22, 46)) -> None:
        r = self._rng
        for _ in range(n):
            a = ang + r.uniform(-spread, spread)
            v = r.uniform(*speed)
            self.particles.append(Particle(x, y, math.cos(a) * v, math.sin(a) * v, r.randint(*life), r.uniform(*size), color, "ink", 0.88))
        for _ in range(max(2, n // 4)):
            a = ang + r.uniform(-spread, spread)
            d = r.uniform(10, 62)
            self.decals.append(Particle(x + math.cos(a) * d, y + math.sin(a) * d, 0, 0, r.randint(160, 300),
                                        r.uniform(2.5, 6.5), (10, 11, 15) if color == C["white_blade"] else color, "blot"))
        if len(self.decals) > 140:
            del self.decals[: len(self.decals) - 140]

    def _sparks(self, x, y, n, colors: Sequence[Color], speed=(3.5, 12.0), life=(10, 24)) -> None:
        r = self._rng
        for _ in range(n):
            a = r.uniform(0, TAU)
            v = r.uniform(*speed)
            self.particles.append(Particle(x, y, math.cos(a) * v, math.sin(a) * v, r.randint(*life),
                                           r.uniform(1.6, 3.2), r.choice(list(colors)), "spark", 0.9))

    def _ring(self, x, y, r0, r1, life, color, width=4, fill=0) -> None:
        self.rings.append(Ring(x, y, r0, r1, life, color, width, fill))

    def _call(self, text, x, y, color, size, outline=None, life=62) -> None:
        self.callouts.append(Callout(text, x, y - 36, color, size, life, outline or C["obsidian"]))

    def _dmg_num(self, value: float, x: float, y: float, color: Color, size: int = 24, suffix: str = "", life: int = 44) -> None:
        amt = int(round(value))
        if amt <= 0:
            return
        jx = self._rng.uniform(-16.0, 16.0)
        jy = self._rng.uniform(-8.0, 6.0)
        self.callouts.append(Callout(f"-{amt}{suffix}", x + jx, y - 42 + jy, color, size, life, C["obsidian"]))

    def _on_event(self, ev: CombatEvent, arena: ArenaSnapshot) -> None:
        et = ev.event_type
        actor, target = ev.actor_id, ev.target_id
        if et == EventType.WHITE_HIT:
            x, y = self._evpos(ev, arena, True)
            ax, ay = self._fpos(arena, actor)
            self._splat(x, y, math.atan2(y - ay, x - ax), 12, C["white_blade"])
            self._sparks(x, y, 8, [C["white_blade"], (255, 224, 178)], (2.5, 7.0), (8, 16))
            if ev.detail == "hazard_spikes":
                self._dmg_num(ev.value, x, y, (255, 206, 92), 28)
            elif target == 0:
                self._dmg_num(ev.value, x, y, (255, 134, 122), 26)
            else:
                self._dmg_num(ev.value, x, y, (248, 248, 252), 24)
            if "lianhuan" in ev.detail:
                self._sparks(ax, ay, 8, [C["dodge_gold"], (255, 244, 180)], (2.0, 6.0), (10, 18))
                self._call("连环+10精", ax, ay - 52, C["dodge_gold"], 19, C["obsidian"], 34)
            self.shake = max(self.shake, 2.8)
        elif et == EventType.CLASH:
            x, y = self._evpos(ev, arena)
            self._sparks(x, y, 34, [C["blue_tier2"], (255, 244, 190), (255, 255, 255)])
            self._ring(x, y, 8, 86, 16, C["blue_tier2"], 4)
            self._call("打铁!", x, y - 30, C["blue_tier2"], 48, C["obsidian"])
            self.shake = max(self.shake, 5.5)
            self.focus = (x, y, C["blue_tier2"])
        elif et == EventType.CHARGE_START:
            x, y = self._fpos(arena, actor)
            if ev.detail == "water_block":
                self._call("水中禁蓄振!", x, y - 56, (164, 232, 248), 20, C["obsidian"], 36)
            else:
                self._ring(x, y, 50, 18, 16, C["blue_focus"], 3)
        elif et == EventType.CHARGE_TIER1:
            x, y = self._fpos(arena, actor)
            self._ring(x, y, 16, 66, 16, C["blue_focus"], 4)
            self._call("蓄一段", x, y - 62, C["blue_focus"], 24, life=36)
        elif et == EventType.CHARGE_TIER2:
            x, y = self._fpos(arena, actor)
            self._ring(x, y, 16, 84, 20, C["blue_tier2"], 5)
            self._sparks(x, y, 16, [C["blue_tier2"], (255, 244, 196)], (2.5, 7))
            self._call("蓄满!", x, y - 66, C["blue_tier2"], 32, C["obsidian"], 44)
        elif et == EventType.BLUE_RELEASE:
            x, y = self._fpos(arena, actor)
            self._ring(x, y, 20, 96, 14, C["blue_focus"], 5)
            if "shihun" in ev.detail:
                self._ring(x, y, 16, 118, 18, (112, 168, 255), 6)
                self._call("噬魂斩!", x, y - 62, (156, 212, 255), 34, (14, 24, 48), 46)
            elif "feisuo" in ev.detail:
                self._call("飞索必蓝!", x, y - 60, (148, 236, 255), 28, C["obsidian"], 42)
        elif et == EventType.BLUE_HIT:
            x, y = self._evpos(ev, arena, True)
            ax, ay = self._fpos(arena, actor)
            a = math.atan2(y - ay, x - ax)
            if ev.detail == "shihun_wave":
                self._splat(x, y, a, 18, (112, 168, 255), (3, 11))
                self._sparks(x, y, 22, [(138, 198, 255), (228, 246, 255)], (3, 10))
                self._dmg_num(ev.value, x, y, (156, 218, 255), 32, "!")
                self._call("噬魂刀气!", x, y - 74, (156, 218, 255), 30, (12, 20, 44), 48)
            else:
                self._splat(x, y, a, 22, C["blue_focus"], (3, 10))
                self._splat(x, y, a, 10, (12, 14, 20), (2, 8))
                self._dmg_num(ev.value, x, y, (255, 112, 98) if target == 0 else C["blue_focus"], 34, "!")
                self._call("重斩!", x, y - 74, C["blue_focus"], 42, C["obsidian"])
            self.shake = max(self.shake, 7.5)
        elif et == EventType.BLUE_ARMOR_ABSORB:
            x, y = self._evpos(ev, arena, True)
            self._sparks(x, y, 14, [C["blue_focus"], (190, 222, 255)], (2, 7.5))
            if ev.detail == "jingang":
                self._call("金刚减伤!", x, y - 46, C["heal_jade"], 26, C["obsidian"], 42)
            else:
                self._call("霸体", x, y - 44, C["blue_focus"], 26, life=36)
        elif et == EventType.PARRY_START:
            x, y = self._fpos(arena, actor)
            self._ring(x, y, 30, 56, 10, C["red_parry"], 3)
        elif et == EventType.PARRY_SUCCESS:
            x, y = self._evpos(ev, arena)
            self._ring(x, y, 8, 200, 26, C["red_parry"], 9, 50)
            self._ring(x, y, 4, 130, 20, (255, 232, 200), 4)
            self._sparks(x, y, 40, [C["red_parry"], C["blue_tier2"], (255, 255, 255)], (4, 14))
            self._splat(x, y, self._rng.uniform(0, TAU), 20, C["red_parry"], (2, 9), spread=math.pi)
            self._call("振刀!", x, y - 44, C["red_parry"], 66, C["obsidian"], 76)
            if "jinshi:" in ev.detail:
                ax, ay = self._fpos(arena, actor)
                self._ring(ax, ay, 12, 92, 22, C["blue_tier2"], 5, 36)
                self._call(f"金石振 {ev.detail.split(':')[1]}!", ax, ay - 78, C["blue_tier2"], 30, C["obsidian"], 62)
            self.shake = max(self.shake, 12.5)
            self.flash = (C["red_parry"], 90.0)
            self.focus = (x, y, C["red_parry"])
            victim = target if target in (0, 1) else 1 - actor if actor in (0, 1) else 1
            vx, vy = self._fpos(arena, victim)
            dirn = math.atan2(vy - y, vx - x) if (vx != x or vy != y) else self._rng.uniform(0, TAU)
            self.props.append(Prop(vx, vy, math.cos(dirn + 0.4) * 5.5, math.sin(dirn + 0.4) * 5.5,
                                   self._rng.uniform(0, TAU), self._rng.choice((-0.42, 0.42)), 150))
        elif et == EventType.PARRY_WHIFF:
            x, y = self._fpos(arena, actor)
            self._call("振空", x, y - 44, C["ink_mid"], 24, life=34)
        elif et == EventType.EXECUTION_HIT:
            x, y = self._evpos(ev, arena, True)
            self.slashes.append(Slash((x - 125, y - 102), (x + 125, y + 102), 24, C["red_parry"], 13))
            self.slashes.append(Slash((x + 125, y - 102), (x - 125, y + 102), 24, (255, 240, 224), 9))
            self._splat(x, y, 0, 32, C["red_parry"], (3, 12), spread=math.pi)
            self._ring(x, y, 10, 162, 22, C["red_parry"], 6)
            self._call("处决!", x, y - 82, C["red_parry"], 58, C["obsidian"], 76)
            self._dmg_num(ev.value, x, y, (255, 92, 86), 42, "!", life=64)
            self.shake = max(self.shake, 14.0)
            self.flash = ((255, 220, 206), 115.0)
            self.focus = (x, y, C["red_parry"])
        elif et == EventType.DODGE_START:
            x, y = self._fpos(arena, actor)
            self._ring(x, y, 12, 46, 12, C["dodge_gold"], 3)
        elif et == EventType.CHARGE_DODGE_CANCEL:
            x, y = self._fpos(arena, actor)
            self._ring(x, y, 12, 74, 16, C["dodge_gold"], 5)
            self._sparks(x, y, 16, [C["dodge_gold"], (255, 224, 130)], (2, 8.5))
            self._call("蓄转闪!", x, y - 56, C["dodge_gold"], 44, C["obsidian"], 60)
        elif et == EventType.FEINT_BAIT_SUCCESS:
            x, y = self._fpos(arena, actor)
            self._ring(x, y, 12, 114, 22, C["dodge_gold"], 6)
            self._call("骗振成功!", x, y - 66, C["dodge_gold"], 50, C["red_parry"], 76)
            self.shake = max(self.shake, 4.5)
        elif et == EventType.GRAPPLE_LAUNCH:
            x, y = self._fpos(arena, actor)
            self._ring(x, y, 10, 38, 10, C["grapple_cyan"], 3)
        elif et == EventType.GRAPPLE_HIT_ENEMY:
            x, y = self._evpos(ev, arena, True)
            self._sparks(x, y, 20, [C["grapple_cyan"], (170, 248, 240)], (3, 9))
            self._ring(x, y, 8, 68, 14, C["grapple_cyan"], 4)
            self._call("飞索!", x, y - 42, C["grapple_cyan"], 42, C["obsidian"])
            self.shake = max(self.shake, 4.0)
        elif et == EventType.GRAPPLE_HIT_PILLAR:
            x, y = self._evpos(ev, arena)
            for _ in range(14):
                a = self._rng.uniform(0, TAU)
                v = self._rng.uniform(1.0, 4.5)
                self.particles.append(Particle(x, y, math.cos(a) * v, math.sin(a) * v, 28,
                                               self._rng.uniform(2, 4.5), (140, 148, 160), "ink", 0.9))
            self._ring(x, y, 6, 52, 12, C["grapple_cyan"], 4)
            self._call("借力!", x, y - 38, C["grapple_cyan"], 36, C["obsidian"], 50)
        elif et == EventType.GRAPPLE_MISS:
            x, y = self._fpos(arena, actor)
            self._call("落空", x, y - 36, C["ink_mid"], 24, life=34)
        elif et == EventType.BREAK_F_TRIGGER:
            x, y = self._fpos(arena, actor)
            hero_id = arena.fighters[actor].hero_id if actor in (0, 1) else ev.detail.split(":")[0]
            if hero_id == "ning_hongye":
                # 宁红夜「昆仑诀」: crimson-violet seal shockwave + cross slash sigil!
                self._ring(x, y, 12, BREAK_RADIUS * 1.22, 22, (196, 48, 86), 8, 48)
                self._ring(x, y, 8, BREAK_RADIUS * 0.85, 18, (242, 112, 138), 4)
                for k in range(4):
                    a = k * math.pi / 4.0
                    self.slashes.append(Slash(pol(x, y, a, -64), pol(x, y, a, 64), 16, (218, 52, 86), 5))
                self._sparks(x, y, 28, [(236, 68, 92), (168, 58, 178), (255, 220, 228)], (4, 11))
                self._call("昆仑诀 · 封印!", x, y - 58, (248, 108, 132), 46, (38, 12, 24), 72)
                self.shake = max(self.shake, 7.0)
            elif hero_id == "ji_canghai":
                # 季沧海「燎原劲」: tight palm flare + roaring ember burst (keeps fireball crisp!)
                self._ring(x, y, 10, 74, 14, (255, 112, 32), 6, 26)
                self._ring(x, y, 4, 48, 10, (255, 224, 108), 3)
                for _ in range(26):
                    a = self._rng.uniform(0, TAU)
                    v = self._rng.uniform(2.5, 9.0)
                    self.particles.append(Particle(x, y, math.cos(a) * v, math.sin(a) * v,
                                                   self._rng.randint(16, 34), self._rng.uniform(3.0, 6.2),
                                                   self._rng.choice(((255, 92, 24), (255, 178, 48), (255, 240, 168))),
                                                   "flame", 0.92))
                self._call("燎原劲!", x, y - 58, (255, 168, 58), 44, (48, 14, 8), 54)
                self.shake = max(self.shake, 5.5)
            elif hero_id == "gu_qinghan":
                # 顾清寒「冰心诀」: glacial lotus frost bloom + healing mist!
                self._ring(x, y, 12, BREAK_RADIUS * 1.08, 22, (118, 224, 255), 8, 46)
                self._ring(x, y, 6, BREAK_RADIUS * 0.72, 16, (226, 248, 255), 4)
                for k in range(6):
                    a = k * math.pi / 3.0
                    self.slashes.append(Slash((x, y), pol(x, y, a, 76), 18, (148, 236, 255), 6))
                self._sparks(x, y, 28, [(128, 226, 255), (226, 250, 255), (86, 178, 226)], (3, 9))
                self._call("冰心诀 · 回春!", x, y - 58, (158, 238, 255), 46, (12, 34, 52), 72)
                self.shake = max(self.shake, 5.5)
            else:
                self._ring(x, y, 12, BREAK_RADIUS, 18, C["awaken_flame"], 8, 42)
                self._sparks(x, y, 30, [C["awaken_flame"], C["blue_tier2"], (255, 255, 255)], (4, 12))
                self._call("拆火!", x, y - 56, C["awaken_flame"], 52, C["obsidian"], 66)
                self.shake = max(self.shake, 6.5)
        elif et == EventType.ULTIMATE_V_TRIGGER:
            x, y = self._fpos(arena, actor)
            hero_id = arena.fighters[actor].hero_id if actor in (0, 1) else ev.detail.split(":")[0]
            if hero_id == "ning_hongye":
                # 宁红夜「赤练无明」: translucent crimson array (keeps Serpent Eye & tether crisp!)
                self._ring(x, y, 16, ULT_RADIUS * 1.05, 24, (228, 36, 56), 8, 22)
                self._ring(x, y, 8, ULT_RADIUS * 0.62, 18, (132, 24, 98), 5)
                for k in range(8):
                    a = k * math.pi / 4.0
                    self.slashes.append(Slash(pol(x, y, a, 24), pol(x, y, a, ULT_RADIUS * 0.9), 20, (238, 48, 72), 6))
                self._sparks(x, y, 36, [(248, 62, 86), (178, 44, 138), (255, 224, 228)], (4, 13))
                self._call("赤练无明!", x, y - 96, (255, 92, 108), 54, (28, 8, 18), 76)
                self.flash = ((218, 36, 62), 68.0)
            elif hero_id == "ji_canghai":
                # 季沧海「迅烈如火」: towering blazing inferno eruption!
                self._ring(x, y, 18, ULT_RADIUS * 1.18, 30, (255, 96, 24), 13, 66)
                self._ring(x, y, 8, ULT_RADIUS * 0.72, 22, (255, 224, 96), 8)
                for _ in range(64):
                    a = self._rng.uniform(0, TAU)
                    v = self._rng.uniform(2.0, 11.5)
                    self.particles.append(Particle(x, y, math.cos(a) * v, math.sin(a) * v - 0.8,
                                                   self._rng.randint(28, 62), self._rng.uniform(4.0, 8.5),
                                                   self._rng.choice(((255, 78, 20), (255, 168, 42), (255, 238, 128))),
                                                   "flame", 0.93))
                self._call("迅烈如火!", x, y - 72, (255, 182, 58), 64, (48, 12, 6), 92)
                self.flash = ((255, 128, 42), 92.0)
            elif hero_id == "gu_qinghan":
                # 顾清寒「冰寒飞影」: dazzling glacial blink array & ice shards!
                self._ring(x, y, 14, ULT_RADIUS * 1.12, 32, (112, 224, 255), 11, 58)
                self._ring(x, y, 6, ULT_RADIUS * 0.65, 24, (238, 252, 255), 6)
                for k in range(6):
                    a = k * math.pi / 3.0
                    self.slashes.append(Slash(pol(x, y, a, -12), pol(x, y, a, ULT_RADIUS * 0.95), 24, (164, 240, 255), 8))
                self._sparks(x, y, 54, [(118, 222, 255), (232, 252, 255), (68, 164, 218)], (3.5, 13))
                self._call("冰寒飞影!", x, y - 72, (172, 244, 255), 64, (10, 28, 46), 92)
                self.flash = ((128, 224, 255), 84.0)
            else:
                self._ring(x, y, 12, ULT_RADIUS, 28, C["awaken_flame"], 10, 48)
                self._call("奥义觉醒!", x, y - 70, C["awaken_flame"], 60, C["obsidian"], 88)
                self.flash = (C["awaken_flame"], 80.0)
            self.shake = max(self.shake, 10.5)
        elif et == EventType.AEGIS_BROKEN:
            x, y = self._evpos(ev, arena, True)
            self._ring(x, y, 14, 160, 24, C["aegis_silver"], 8, 42)
            self._sparks(x, y, 38, [C["aegis_silver"], C["blue_tier2"], (255, 255, 255)], (4, 12))
            self._call("破罡!", x, y - 56, C["aegis_silver"], 62, C["obsidian"], 78)
            self.shake = max(self.shake, 10.5)
            self.flash = (C["aegis_silver"], 72.0)
        elif et == EventType.HEAL_START:
            x, y = self._fpos(arena, actor)
            self._ring(x, y, 48, 22, 16, C["heal_jade"], 3)
        elif et == EventType.HEAL_COMPLETE:
            x, y = self._fpos(arena, actor)
            self._ring(x, y, 12, 86, 20, C["heal_jade"], 5, 32)
            for _ in range(18):
                a = self._rng.uniform(0, TAU)
                self.particles.append(Particle(x + math.cos(a) * 18, y + math.sin(a) * 12,
                                               self._rng.uniform(-0.8, 0.8), self._rng.uniform(-3.6, -1.2),
                                               self._rng.randint(22, 40), self._rng.uniform(2.5, 4.5), C["heal_jade"], "mote", 0.96))
            amt = int(round(ev.value)) if ev.value > 0 else 320
            self._call(f"+{amt}", x, y - 50, C["heal_jade"], 38, C["obsidian"], 56)
        elif et == EventType.HEAL_INTERRUPTED:
            x, y = self._fpos(arena, actor)
            self._call("回春打断", x, y - 44, C["ink_mid"], 24, life=38)
        elif et == EventType.FLOOR_CHANGE:
            x, y = self._evpos(ev, arena)
            self._ring(x, y, 8, 96, 18, C["portal_gold"], 5, 30)
            if actor == 0:
                short = get_floor_layout(arena.fighters[0].floor).name_cn
                self._call(short, x, y - 48, C["portal_gold"], 28, C["obsidian"], 52)
        elif et == EventType.SOUL_BLOOM_PICKUP:
            x, y = self._evpos(ev, arena)
            self._ring(x, y, 10, 76, 18, C["bloom_jade"], 4, 34)
            self._sparks(x, y, 18, [C["bloom_jade"], C["blue_tier2"]], (2, 7))
            amt = int(round(ev.value)) if ev.value > 0 else 150
            self._call(f"返魂 +{amt}", x, y - 44, C["bloom_jade"], 32, C["obsidian"], 54)
        elif et == EventType.SHRINE_PICKUP:
            x, y = self._evpos(ev, arena)
            self._ring(x, y, 10, 96, 22, C["blue_tier2"], 6, 38)
            self._sparks(x, y, 22, [C["ochre_gold"], C["blue_tier2"], (255, 248, 220)], (2.5, 8.5))
            self._call("剑意加持!", x, y - 48, C["blue_tier2"], 40, C["obsidian"], 62)
        elif et == EventType.CHUANG_BU:
            x, y = self._evpos(ev, arena)
            self._ring(x, y, 10, 66, 14, C["grapple_cyan"], 4, 28)
            self._sparks(x, y, 16, [C["grapple_cyan"], (220, 255, 255)], (3.0, 9.5), (10, 20))
            self._call("闯步!", x, y - 54, C["grapple_cyan"], 34, C["obsidian"], 44)
            self.shake = max(self.shake, 2.2)
        elif et == EventType.HERO_TETHER_LOCK:
            x, y = self._evpos(ev, arena)
            self._ring(x, y, 18, 140, 24, (226, 36, 58), 5, 32)
            self._call("阴神锁定!", x, y - 78, (255, 92, 114), 38, (28, 6, 16), 60)
        elif et == EventType.HERO_TETHER_DETONATE:
            x, y = self._evpos(ev, arena, True)
            self._ring(x, y, 12, 182, 28, (238, 32, 56), 11, 74)
            self._ring(x, y, 6, 112, 20, (255, 224, 226), 5)
            for k in range(6):
                a = k * math.pi / 3.0
                self.slashes.append(Slash(pol(x, y, a, -92), pol(x, y, a, 92), 20, (242, 46, 72), 8))
            self._sparks(x, y, 48, [(255, 62, 86), (178, 38, 122), (255, 232, 236)], (4, 14))
            self._call("赤练引爆 · 眩晕!", x, y - 88, (255, 96, 118), 44, (32, 6, 16), 82)
            self._dmg_num(ev.value, x, y, (255, 108, 128), 36, "!", life=60)
            self.flash = ((226, 36, 62), 96.0)
            self.shake = max(self.shake, 11.5)
        elif et == EventType.HERO_TETHER_BREAK:
            x, y = self._evpos(ev, arena, True)
            self._ring(x, y, 10, 62, 14, (224, 214, 198), 3)
            self._call("遮挡挣脱!", x, y - 56, (232, 226, 214), 30, C["obsidian"], 48)
        elif et == EventType.FIREBALL_HIT:
            x, y = self._evpos(ev, arena, True)
            if ev.detail == "burn_dot":
                self._dmg_num(ev.value, x, y, (255, 158, 56), 20, "", life=34)
                return
            self._ring(x, y, 10, 116, 20, (255, 118, 28), 9, 54)
            self._ring(x, y, 4, 68, 14, (255, 232, 122), 4)
            for _ in range(32):
                a = self._rng.uniform(0, TAU)
                v = self._rng.uniform(2.5, 10.5)
                self.particles.append(Particle(x, y, math.cos(a) * v, math.sin(a) * v,
                                               self._rng.randint(18, 40), self._rng.uniform(3.5, 7.8),
                                               self._rng.choice(((255, 86, 22), (255, 178, 42), (255, 240, 164))),
                                               "flame", 0.92))
            self.decals.append(Particle(x, y, 0, 0, 190, self._rng.uniform(12, 20), (146, 52, 20), "blot"))
            if ev.target_id in (0, 1):
                self._dmg_num(ev.value, x, y, (255, 172, 62), 30, "!", life=50)
                lbl = "爆燃!" if ev.detail == "hazard_barrel" else ("顶撞!" if ev.detail == "tackle" else "巨焰轰击!")
                self._call(lbl, x, y - 78, (255, 178, 62), 36, (46, 12, 6), 54)
                self.shake = max(self.shake, 8.8)
        elif et == EventType.ICE_SHATTER:
            x, y = self._evpos(ev, arena)
            self._ring(x, y, 16, 158, 24, (132, 230, 255), 8, 44)
            for k in range(8):
                a = k * math.pi / 4.0
                self.slashes.append(Slash(pol(x, y, a, 12), pol(x, y, a, 116), 16, (186, 246, 255), 6))
            self._sparks(x, y, 36, [(128, 228, 255), (236, 252, 255), (72, 168, 226)], (4, 12))
            if ev.value > 0:
                self._dmg_num(ev.value, x, y, (176, 246, 255), 30, "!")
            self._call("碎冰寒爆!", x, y - 78, (176, 246, 255), 36, (12, 34, 54), 56)
            self.shake = max(self.shake, 5.2)
        elif et == EventType.FROST_DASH:
            ox, oy = ev.x, ev.y
            try:
                tx, ty = map(float, ev.detail.split(","))
            except ValueError:
                tx, ty = self._fpos(arena, actor)
            self.slashes.append(Slash((ox, oy), (tx, ty), 22, (148, 238, 255), 14))
            self.slashes.append(Slash((ox, oy), (tx, ty), 18, (240, 254, 255), 6))
            self._sparks((ox + tx) * 0.5, (oy + ty) * 0.5, 28, [(136, 232, 255), (238, 254, 255)], (3, 10))
            self._call("飞影冰封!", tx, ty - 60, (176, 248, 255), 48, (10, 30, 52), 72)
            self.flash = ((124, 224, 255), 76.0)
            self.shake = max(self.shake, 7.6)
        elif et == EventType.GROUND_GRAPPLE:
            x, y = self._evpos(ev, arena)
            self._ring(x, y, 6, 46, 12, C["grapple_cyan"], 3)
            self._call("钩地!", x, y - 34, C["grapple_cyan"], 28, C["obsidian"], 36)
        elif et == EventType.WEAPON_DROP:
            x, y = self._evpos(ev, arena)
            self._ring(x, y, 8, 72, 18, C["red_parry"], 5)
            self._call(f"失刃! {ev.detail}", x, y - 52, (255, 138, 122), 34, C["obsidian"], 64)
        elif et == EventType.ITEM_PICKUP:
            x, y = self._evpos(ev, arena)
            self._ring(x, y, 8, 56, 16, C["blue_tier2"], 4)
            self._call(f"获得 {ev.detail}", x, y - 46, C["blue_tier2"], 30, C["obsidian"], 50)
        elif et == EventType.WEAPON_SWAP:
            x, y = self._fpos(arena, actor)
            self._call(f"换兵 · {ev.detail}", x, y - 46, C["ink_dark"], 26, C["obsidian"], 36)

    # ----------------------------------------------------------- ambient & FX
    def _ambient(self, arena: ArenaSnapshot) -> None:
        r = self._rng
        for f in arena.fighters:
            if f.awakened_ticks > 0 and self.frame % 2 == 0:
                a = r.uniform(0, TAU)
                x, y = pol(f.x, f.y, a, r.uniform(10, 26))
                if f.hero_id == "gu_qinghan":
                    self.particles.append(Particle(x, y, math.cos(a) * 0.6, -r.uniform(0.6, 1.5),
                                                   r.randint(18, 34), r.uniform(2.5, 4.5),
                                                   r.choice(((142, 232, 255), (226, 250, 255))), "mote", 0.96))
                elif f.hero_id == "ning_hongye":
                    self.particles.append(Particle(x, y, math.cos(a) * 0.9, -r.uniform(0.5, 1.4),
                                                   r.randint(18, 34), r.uniform(2.5, 4.8),
                                                   r.choice(((236, 48, 72), (168, 42, 128))), "flame", 0.96))
                else:
                    self.particles.append(Particle(x, y, math.cos(a) * 0.8 + r.uniform(-0.4, 0.4), math.sin(a) * 0.8 - 0.7,
                                                   r.randint(18, 34), r.uniform(2.5, 5.0),
                                                   r.choice((C["awaken_flame"], (255, 96, 48), C["blue_tier2"])), "flame", 0.96))
                    # 季沧海「迅烈如火」blazing ember footprints while moving!
                    if f.hero_id == "ji_canghai" and math.hypot(f.vx, f.vy) > 40.0 and self.frame % 4 == 0:
                        self.decals.append(Particle(f.x, f.y + 12, 0, 0, 90, r.uniform(6, 11), r.choice(((238, 92, 24), (255, 168, 42))), "blot"))
            elif f.shrine_ticks > 0 and self.frame % 4 == 0:
                a = r.uniform(0, TAU)
                x, y = pol(f.x, f.y, a, r.uniform(12, 24))
                self.particles.append(Particle(x, y, 0.0, -r.uniform(0.8, 1.8), 20, 2.4, C["blue_tier2"], "mote", 0.97))
            if f.state == FighterState.CHUANG_BU:
                self.particles.append(Particle(f.x, f.y, -f.vx * 0.012, -f.vy * 0.012, 12, 4.4, (112, 238, 246), "mote", 0.88))
            if f.state == FighterState.CHARGING and self.frame % 2 == 0:
                a = r.uniform(0, TAU)
                x, y = pol(f.x, f.y, a, 62)
                col = C["blue_tier2"] if f.charge_tier >= 2 else C["blue_focus"]
                self.particles.append(Particle(x, y, -math.cos(a) * 2.6, -math.sin(a) * 2.6, 20, 2.6, col, "mote", 0.98))
            if f.state == FighterState.DODGE and self.frame % 2 == 0:
                self.particles.append(Particle(f.x, f.y, -f.vx * 0.01, -f.vy * 0.01, 14, 5.0, C["dodge_gold"], "mote", 0.9))
            if f.chill_ticks > 0 and self.frame % 5 == 0:
                a = r.uniform(0, TAU)
                self.particles.append(Particle(f.x + math.cos(a) * 18, f.y + math.sin(a) * 14 - 8, 0.0, -0.7, 22, 3.0, (148, 232, 255), "mote", 0.96))
            if f.burn_ticks > 0 and self.frame % 3 == 0:
                self.particles.append(Particle(f.x + r.uniform(-12, 12), f.y + r.uniform(-18, 6), r.uniform(-0.5, 0.5), -r.uniform(1.4, 2.8), 18, r.uniform(2.5, 4.8), r.choice(((255, 118, 42), (255, 196, 68))), "flame", 0.95))

    def _update_fx(self, frozen: bool) -> None:
        k = 0.12 if frozen else 1.0
        for p in self.particles:
            p.x += p.vx * k
            p.y += p.vy * k
            if not frozen:
                p.vx *= p.drag
                p.vy *= p.drag
                p.vy += p.grav
                p.life -= 1
        self.particles = [p for p in self.particles if p.life > 0][-700:]
        for d in self.decals:
            if not frozen:
                d.life -= 1
        self.decals = [d for d in self.decals if d.life > 0]
        if not frozen:
            for rg in self.rings:
                rg.life -= 1
            self.rings = [r for r in self.rings if r.life > 0]
            for sl in self.slashes:
                sl.life -= 1
            self.slashes = [s for s in self.slashes if s.life > 0]
        for c in self.callouts:
            c.life -= 1 if not frozen else 0.25
            c.y -= 0.42 if not frozen else 0.1
        self.callouts = [c for c in self.callouts if c.life > 0]
        for pr in self.props:
            pr.x += pr.vx * k
            pr.y += pr.vy * k
            if not frozen:
                pr.vx *= 0.93
                pr.vy *= 0.93
                pr.spin *= 0.955
                pr.ang += pr.spin
                pr.life -= 1
            else:
                pr.ang += pr.spin * 0.1
        self.props = [p for p in self.props if p.life > 0]
        self.shake *= 0.86 if not frozen else 0.97
        if self.flash is not None:
            col, a = self.flash
            a *= 0.84
            self.flash = (col, a) if a > 3 else None
        if self.focus is not None and not frozen and self.frame % 40 == 0:
            self.focus = None

    # ----------------------------------------------------------- world drawing
    def _draw_decals(self, cx: float, cy: float) -> None:
        for d in self.decals:
            sx, sy = int(d.x - cx), int(d.y - cy)
            if -20 <= sx <= WINDOW_WIDTH + 20 and -20 <= sy <= WINDOW_HEIGHT + 20:
                a = int(clamp(d.life / 120.0) * 115)
                pygame.draw.circle(self.under, (*d.color, a), (sx, sy), max(1, int(d.size)))

    def _draw_props(self, surf: pygame.Surface, cx: float, cy: float) -> None:
        tmp = self._prop_surf
        for p in self.props:
            px, py = p.x - cx, p.y - cy
            if px < -80 or px > WINDOW_WIDTH + 80 or py < -80 or py > WINDOW_HEIGHT + 80:
                continue
            tmp.fill((0, 0, 0, 0))
            a = int(255 * clamp(p.life / 40.0))
            tip = pol(60, 60, p.ang, 40)
            tail = pol(60, 60, p.ang + math.pi, 40)
            pygame.draw.line(tmp, (14, 14, 18, a), tail, (60, 60), 6)
            pygame.draw.line(tmp, (226, 232, 240, a), (60, 60), tip, 5)
            pygame.draw.circle(tmp, (218, 170, 74, a), (60, 60), 5)
            surf.blit(tmp, (px - 60, py - 60))

    def _spec_for(self, f: FighterSnapshot):
        ws = get_weapon_spec(f.weapon_id)
        st = f.state
        if st == FighterState.WHITE_1:
            return ws.white_1, 1, C["white_blade"]
        if st == FighterState.WHITE_2:
            return ws.white_2, -1, C["white_blade"]
        if st == FighterState.WHITE_3:
            return ws.white_3, 1, C["blue_focus"]
        if st == FighterState.BLUE_RELEASE_1:
            return ws.blue_1, 1, C["blue_focus"]
        if st == FighterState.BLUE_RELEASE_2:
            return ws.blue_2, -1, C["blue_tier2"]
        if st == FighterState.EXECUTION:
            return ws.execution, 1, C["red_parry"]
        return None, 1, C["white_blade"]

    def _swing(self, f: FighterSnapshot):
        spec, side, col = self._spec_for(f)
        if spec is None:
            return None
        half = math.radians(spec.arc_deg) / 2.0
        a0 = f.facing - side * half
        a1 = f.facing + side * half
        t = f.state_tick
        if t < spec.startup:
            ang = lerp(f.facing, a0 - side * 0.4, ease_out(t / max(1, spec.startup)))
            prog = -1.0
        elif t < spec.startup + spec.active:
            u = (t - spec.startup + 1) / max(1, spec.active)
            ang = lerp(a0 - side * 0.4, a1, ease_out(u))
            prog = 0.0
        else:
            rec = (t - spec.startup - spec.active) / max(1, spec.recovery)
            ang = lerp(a1, f.facing + side * 0.4, ease_out(rec * 1.3))
            prog = rec
        return ang, a0, spec, side, col, prog

    def _rest_blade(self, f: FighterSnapshot):
        face = f.facing
        st = f.state
        bob = math.sin(self.frame * 0.12 + f.fighter_id) * 0.05
        if st == FighterState.CHARGING:
            return face + 2.35, 1.0
        if st == FighterState.DODGE:
            return face + 2.7, 1.0
        if st in (FighterState.GRAPPLE_CAST, FighterState.GRAPPLE_PULL_ENEMY, FighterState.GRAPPLE_PULL_PILLAR):
            return face + 1.4, 1.0
        if st == FighterState.BREAK_F:
            return self.frame * 0.9, 1.0
        if st == FighterState.ULTIMATE_V:
            return face + f.state_tick * 0.55, 1.0
        if st == FighterState.HITSTUN:
            return face + 0.9 + math.sin(self.frame) * 0.3, 1.0
        if st == FighterState.KO:
            return face + 1.6, 0.0
        return face + 0.5 + bob, 1.0

    # ---- fighter layers (upgraded wuxia silhouettes + rim glow!)
    def _draw_fighter_under(self, f: FighterSnapshot, idx: int, cx: float, cy: float) -> None:
        u = self.under
        x, y = f.x, f.y
        st = f.state
        face = f.facing
        if st == FighterState.KO:
            return
        # Subtle identity foot halo so fighters pop against dark stone
        id_col = C["p1_accent"] if idx == 0 else C["p2_accent"]
        pygame.draw.circle(u, (*id_col, 42), (int(x), int(y)), 26)
        pygame.draw.circle(u, (*id_col, 145), (int(x), int(y)), 26, 2)

        if st in (FighterState.DODGE, FighterState.CHUANG_BU) or f.iframe_ticks > 0:
            hist = list(self.pos_hist[idx])
            trail_col = (96, 228, 236) if st == FighterState.CHUANG_BU else C["dodge_gold"]
            for k, (hx, hy, _hf) in enumerate(hist[:-1]):
                t = (k + 1) / len(hist)
                pygame.draw.circle(u, (*trail_col, int(98 * t)), (int(hx - cx), int(hy - cy)), int(20 * (0.6 + 0.4 * t)))
                pygame.draw.circle(u, (*trail_col, int(180 * t)), (int(hx - cx), int(hy - cy)), int(20 * (0.6 + 0.4 * t)), 2)
        if f.shrine_ticks > 0:
            pulse = 1.0 + 0.06 * math.sin(self.frame * 0.2)
            r_s = 36 * pulse
            pygame.draw.circle(u, (*C["ochre_gold"], 40), (int(x), int(y)), int(r_s))
            dashed_circle(u, (*C["blue_tier2"], 220), (x, y), r_s + 5, 2, 16, self.frame * 0.06)
        if f.awakened_ticks > 0:
            pulse = 1.0 + 0.08 * math.sin(self.frame * 0.3)
            pygame.draw.circle(u, (*C["awaken_flame"], 54), (int(x), int(y)), int(44 * pulse))
            pygame.draw.circle(u, (*C["awaken_flame"], 210), (int(x), int(y)), int(38 * pulse), 3)
            dashed_circle(u, (*C["blue_tier2"], 220), (x, y), 48 * pulse, 2, 24, self.frame * 0.08)
        if st == FighterState.CHARGING:
            frac = clamp(f.charge_ticks / CHARGE_TIER2_TICKS)
            base_r = 35 + 6 * math.sin(self.frame * 0.4) * (1 if f.charge_tier else 0.4)
            pygame.draw.circle(u, (*C["blue_focus"], 42 + int(45 * frac)), (int(x), int(y)), int(base_r))
            prog = clamp(f.charge_ticks / CHARGE_TIER1_TICKS)
            if f.charge_tier == 0:
                pts = arc_pts(x, y, base_r, -math.pi / 2, -math.pi / 2 + TAU * prog, 28)
                if len(pts) > 1:
                    pygame.draw.lines(u, (*C["blue_focus"], 245), False, pts, 5)
            else:
                pygame.draw.circle(u, (*C["blue_focus"], 245), (int(x), int(y)), int(base_r), 5)
            if f.charge_tier >= 2:
                pygame.draw.circle(u, (*C["blue_tier2"], 250), (int(x), int(y)), int(base_r + 10), 4)
                dashed_circle(u, (*C["blue_tier2"], 230), (x, y), base_r + 20, 2, 28, -self.frame * 0.12)
            elif f.charge_tier == 1:
                t2 = clamp((f.charge_ticks - CHARGE_TIER1_TICKS) / max(1, CHARGE_TIER2_TICKS - CHARGE_TIER1_TICKS))
                pts = arc_pts(x, y, base_r + 10, -math.pi / 2, -math.pi / 2 + TAU * t2, 28)
                if len(pts) > 1:
                    pygame.draw.lines(u, (*C["blue_tier2"], 225), False, pts, 3)
        if st == FighterState.PARRY or f.parry_active or f.parry_recovery:
            half = math.radians(PARRY_ARC_DEG) / 2
            alpha_f, alpha_l = (92, 255) if f.parry_active else ((24, 105) if f.parry_recovery else (50, 175))
            pts = [(x, y)] + arc_pts(x, y, 58, face - half, face + half, 24)
            pygame.draw.polygon(u, (*C["red_parry"], alpha_f), pts)
            pygame.draw.lines(u, (*C["red_parry"], alpha_l), False, arc_pts(x, y, 58, face - half, face + half, 24), 6 if f.parry_active else 4)
            if f.parry_active:
                pygame.draw.lines(u, (255, 232, 214, 240), False, arc_pts(x, y, 51, face - half * 0.5, face + half * 0.5, 14), 2)
        if st == FighterState.BREAK_F:
            hs_f = get_hero_spec(f.hero_id)
            r = ease_out(f.state_tick / 8.0) * BREAK_RADIUS * hs_f.f_radius_mult
            pygame.draw.circle(u, (*hs_f.accent_color, 52), (int(x), int(y)), int(r))
            pygame.draw.circle(u, (*hs_f.accent_color, 230), (int(x), int(y)), int(r), 5)
        if st == FighterState.ULTIMATE_V:
            hs_f = get_hero_spec(f.hero_id)
            r = ease_out(f.state_tick / 10.0) * ULT_RADIUS
            pygame.draw.circle(u, (*hs_f.accent_color, 58), (int(x), int(y)), int(r))
            pygame.draw.circle(u, (*hs_f.accent_color, 240), (int(x), int(y)), int(r), 7)
        if st == FighterState.DISARMED:
            pulse = 0.5 + 0.5 * math.sin(self.frame * 0.35)
            pygame.draw.circle(u, (*C["red_parry"], int(85 + 100 * pulse)), (int(x), int(y)), 35, 3)
            for k in range(4):
                a = k * math.pi / 2 + math.pi / 4
                pygame.draw.line(u, (*C["red_parry"], 220), pol(x, y, a, 31), pol(x, y, a, 46), 3)
        if f.silence_ticks > 0:
            dashed_circle(u, (226, 62, 74, 210), (x, y), 32, 2, 16, self.frame * 0.08)
        if f.chill_ticks > 0:
            pygame.draw.circle(u, (124, 218, 250, 56), (int(x), int(y)), 30)
            dashed_circle(u, (164, 236, 255, 220), (x, y), 30, 2, 12, -self.frame * 0.05)

    def _draw_fighter_sprite(self, f: FighterSnapshot, idx: int, debug_overlay: bool = False, in_water: bool = False) -> None:
        """Articulated 2.5D oblique wuxia character sprite tailored per hero & Chinese weapon."""
        spr = self._sprite_surf
        spr.fill((0, 0, 0, 0))
        face = f.facing
        st = f.state
        hs = get_hero_spec(f.hero_id)
        ws = get_weapon_spec(f.weapon_id)
        id_col = C["p1_accent"] if idx == 0 else C["p2_accent"]
        ko = st == FighterState.KO
        hidden_enemy = idx == 1 and f.in_stealth and not debug_overlay

        primary = hs.primary_color
        secondary = hs.secondary_color
        accent = hs.accent_color
        skin = hs.skin_color
        if f.chill_ticks > 0:
            primary = mix(primary, (124, 212, 248), 0.35)
        if f.burn_ticks > 0 and (self.frame // 4) % 2 == 0:
            primary = mix(primary, (255, 132, 46), 0.32)
        if ko:
            primary = mix(primary, (64, 68, 76), 0.72)
            accent = mix(accent, (92, 96, 108), 0.72)
        if st == FighterState.HITSTUN and (self.frame // 2) % 2 == 0:
            primary = mix(primary, (255, 255, 255), 0.58)
            secondary = mix(secondary, (255, 255, 255), 0.40)

        cx, cy = SPC, SPC
        dir_x = 1.0 if math.cos(face) >= 0 else -1.0
        speed = math.hypot(f.vx, f.vy)
        running = speed > 28.0 and st in (FighterState.MOVE, FighterState.DODGE, FighterState.GRAPPLE_PULL_ENEMY, FighterState.GRAPPLE_PULL_PILLAR)
        crouching = st in (FighterState.CHARGING, FighterState.PARRY, FighterState.DODGE, FighterState.HEALING)
        stride = math.sin(self.frame * 0.36 + idx * 1.4) * (10.0 if running else 1.5)
        bob = abs(math.cos(self.frame * 0.36 + idx * 1.4)) * (2.6 if running else 0.8) if not ko else 0.0
        crouch_y = 6.0 if crouching else (16.0 if ko else 0.0)
        lean = dir_x * (6.0 if running or st in (FighterState.BLUE_RELEASE_1, FighterState.BLUE_RELEASE_2, FighterState.EXECUTION) else (3.0 if crouching else 0.0))

        # Grounded contact shadow ellipse under boots
        pygame.draw.ellipse(spr, (4, 6, 10, 145), (cx - 26, cy + 16, 52, 18))

        # Blue / Awakened rim glow behind figure
        aura_col: Optional[Color] = None
        if f.awakened_ticks > 0:
            aura_col = C["awaken_flame"]
        elif f.blue_armor or st == FighterState.CHARGING:
            aura_col = C["blue_tier2"] if f.charge_tier >= 2 else C["blue_focus"]
        elif f.shrine_ticks > 0:
            aura_col = C["ochre_gold"]
        if aura_col is not None and not ko:
            pygame.draw.ellipse(spr, (*aura_col, 72), (cx - 26, cy - 38 + crouch_y * 0.5, 52, 68))

        # Anchor joints
        hip_x, hip_y = cx + lean * 0.2, cy + 4 + crouch_y - bob * 0.6
        sh_x, sh_y = cx + lean * 0.85, cy - 18 + crouch_y - bob
        head_x, head_y = cx + lean * 1.0, cy - 31 + crouch_y - bob

        # Back wind-blown cloak / flowing silk ribbons
        wind = math.sin(self.frame * 0.22 + idx * 2.1) * 6.0
        rib_col = accent if f.hero_id != "gu_qinghan" else (162, 232, 248)
        for off_y, rlen in ((0, 32), (7, 26)):
            p0 = (sh_x - dir_x * 6, sh_y + off_y)
            p1 = (sh_x - dir_x * (18 + clamp(speed / 240.0) * 14), sh_y + off_y + 10 + wind * 0.4)
            p2 = (sh_x - dir_x * (rlen + clamp(speed / 200.0) * 18), sh_y + off_y + 18 + wind)
            pygame.draw.lines(spr, rib_col, False, [p0, p1, p2], 4 if off_y == 0 else 2)

        # Articulated legs & martial boots
        boot_col = (24, 24, 30) if not ko else (54, 54, 62)
        if ko:
            pygame.draw.line(spr, secondary, (hip_x - dir_x * 6, hip_y + 2), (hip_x - dir_x * 24, hip_y + 8), 8)
            pygame.draw.line(spr, secondary, (hip_x + dir_x * 6, hip_y + 4), (hip_x + dir_x * 22, hip_y + 10), 8)
        else:
            l_foot = (cx - 8 - stride * 0.85, cy + 25)
            r_foot = (cx + 8 + stride * 0.85, cy + 25)
            pygame.draw.line(spr, secondary, (hip_x - 5, hip_y), (l_foot[0], l_foot[1] - 3), 7)
            pygame.draw.line(spr, secondary, (hip_x + 5, hip_y), (r_foot[0], r_foot[1] - 3), 7)
            # Boots with ankle wrap highlights
            pygame.draw.ellipse(spr, boot_col, (l_foot[0] - 6, l_foot[1] - 4, 13, 8))
            pygame.draw.ellipse(spr, boot_col, (r_foot[0] - 6, r_foot[1] - 4, 13, 8))

        # Flowing layered hanfu lower skirt / coat tail
        hem_pts = [
            (hip_x - 12, hip_y - 2),
            (hip_x + 12, hip_y - 2),
            (hip_x + 17 - dir_x * (4 if running else 0), hip_y + 17 - crouch_y * 0.35),
            (hip_x + dir_x * -18 - wind * 0.25, hip_y + 18 - crouch_y * 0.35),
        ]
        if f.hero_id == "gu_qinghan":
            pygame.draw.polygon(spr, (206, 224, 240), hem_pts)
            pygame.draw.polygon(spr, primary, [(hip_x - 8, hip_y), (hip_x + 8, hip_y), (hip_x + 5, hip_y + 16), (hip_x - 5, hip_y + 16)])
            pygame.draw.polygon(spr, accent, hem_pts, 1)
        else:
            pygame.draw.polygon(spr, secondary, hem_pts)
            pygame.draw.polygon(spr, primary, [(hip_x - 9, hip_y), (hip_x + 9, hip_y), (hip_x + 12, hip_y + 15), (hip_x - 12, hip_y + 15)])
            pygame.draw.line(spr, accent, (hip_x, hip_y), (hip_x - dir_x * 3, hip_y + 16), 2)

        # Torso & hero-specific upper armor/garments
        torso = [
            (sh_x - 13, sh_y),
            (sh_x + 13, sh_y),
            (hip_x + 11, hip_y + 2),
            (hip_x - 11, hip_y + 2),
        ]
        pygame.draw.polygon(spr, primary, torso)
        pygame.draw.polygon(spr, (14, 16, 22), torso, 2)
        # Crossed hanfu V-collar + waist sash
        pygame.draw.line(spr, (240, 232, 218), (sh_x - 6, sh_y + 1), (sh_x + dir_x * 2, sh_y + 13), 2)
        pygame.draw.line(spr, (240, 232, 218), (sh_x + 6, sh_y + 1), (sh_x + dir_x * 2, sh_y + 13), 2)
        pygame.draw.line(spr, accent, (hip_x - 11, hip_y - 1), (hip_x + 11, hip_y - 1), 4)
        # Rim highlight along front shoulder
        pygame.draw.line(spr, mix(primary, (255, 250, 240), 0.45), (sh_x + dir_x * 11, sh_y + 1), (hip_x + dir_x * 9, hip_y - 2), 2)

        # Shoulder pauldrons per hero
        if f.hero_id == "ji_canghai":
            for sx_off in (-12, 12):
                pygame.draw.ellipse(spr, (192, 138, 68), (sh_x + sx_off - 7, sh_y - 3, 14, 10))
                pygame.draw.ellipse(spr, (54, 34, 22), (sh_x + sx_off - 7, sh_y - 3, 14, 10), 1)
        elif f.hero_id == "ning_hongye":
            for sx_off in (-11, 11):
                pygame.draw.circle(spr, (186, 192, 206), (int(sh_x + sx_off), int(sh_y + 2)), 5)
        elif f.hero_id == "gu_qinghan":
            # Flowing pale-cyan sleeves
            pygame.draw.polygon(spr, (218, 232, 246), [(sh_x - dir_x * 10, sh_y + 2), (sh_x - dir_x * 21, sh_y + 15), (sh_x - dir_x * 8, sh_y + 14)])

        # Hair back mass + Head + Iconic hero features
        pygame.draw.circle(spr, (20, 20, 28), (int(head_x - dir_x * 2), int(head_y + 1)), 11)
        if f.hero_id == "ji_canghai":
            # High fiery ponytail with gold tie
            px_t = head_x - dir_x * 14
            py_t = head_y - 6
            pygame.draw.line(spr, (226, 178, 72), (head_x - dir_x * 6, head_y - 8), (head_x - dir_x * 9, head_y - 10), 4)
            pygame.draw.polygon(spr, (30, 22, 22), [(head_x - dir_x * 7, head_y - 9), (px_t - dir_x * 8, py_t + 16), (px_t, py_t + 4)])
        else:
            # Long silky trailing dark hair
            pygame.draw.polygon(
                spr,
                (18, 22, 34) if f.hero_id == "gu_qinghan" else (22, 18, 24),
                [(head_x - dir_x * 6, head_y - 4), (head_x - dir_x * 17, head_y + 18 + wind * 0.3), (head_x - dir_x * 5, head_y + 16)],
            )

        # Face oval
        pygame.draw.ellipse(spr, skin, (head_x - 8, head_y - 8, 16, 17))
        pygame.draw.ellipse(spr, (32, 26, 26), (head_x - 8, head_y - 8, 16, 17), 1)
        # Bangs
        pygame.draw.arc(spr, (20, 20, 28), (head_x - 9, head_y - 10, 18, 12), 0.15, math.pi - 0.15, 5)
        if f.hero_id == "ning_hongye":
            # Iconic crimson silk blindfold + trailing ribbon + silver hairpin!
            pygame.draw.rect(spr, (226, 46, 48), (head_x - 8, head_y - 3, 16, 5), border_radius=1)
            pygame.draw.lines(spr, (226, 46, 48), False, [(head_x - dir_x * 7, head_y), (head_x - dir_x * 18, head_y + 3 + wind * 0.4), (head_x - dir_x * 26, head_y + 9 + wind * 0.6)], 2)
            pygame.draw.line(spr, (218, 226, 240), (head_x - 10, head_y - 9), (head_x + 10, head_y - 12), 2)
        elif f.hero_id == "gu_qinghan":
            # Ice-jade tiara + clear eyes
            pygame.draw.polygon(spr, (158, 240, 255), [(head_x, head_y - 15), (head_x + 4, head_y - 8), (head_x - 4, head_y - 8)])
            pygame.draw.line(spr, (124, 218, 246), (head_x - 8, head_y - 8), (head_x + 8, head_y - 8), 2)
            pygame.draw.circle(spr, (42, 92, 126), (int(head_x + dir_x * 3), int(head_y)), 1)
        else:
            # Fierce eyes for 季沧海
            pygame.draw.line(spr, (26, 18, 18), (head_x + dir_x * 1, head_y - 2), (head_x + dir_x * 6, head_y - 4), 2)
            pygame.draw.circle(spr, (32, 20, 16), (int(head_x + dir_x * 4), int(head_y + 1)), 1)

        # Articulated weapon arm & distinct Chinese weapon rendering!
        ang, show = self._rest_blade(f)
        w_aura: Optional[Color] = None
        glow_w = 0
        trail = self._swing(f)
        if trail is not None:
            ang = trail[0]
            w_aura = trail[4] if trail[4] != C["white_blade"] else None
        if st == FighterState.CHARGING:
            w_aura = C["blue_tier2"] if f.charge_tier >= 2 else C["blue_focus"]
            glow_w = 4
        if f.awakened_ticks > 0:
            w_aura = C["awaken_flame"]
            glow_w = 4
        elif f.shrine_ticks > 0 and w_aura is None:
            w_aura = C["blue_tier2"]
            glow_w = 3
        if st == FighterState.DISARMED or ko or f.is_unarmed:
            show = 0.0

        arm_col = skin if f.hero_id == "ji_canghai" else primary
        hand_x, hand_y = sh_x + dir_x * 12, sh_y + 9
        if st == FighterState.PARRY or f.parry_active or f.parry_recovery:
            px_h, py_h = sh_x + dir_x * 18, sh_y + 4
            pygame.draw.line(spr, arm_col, (sh_x, sh_y + 3), (px_h, py_h), 5)
            p_top = (px_h + dir_x * 4, py_h - 26)
            p_bot = (px_h - dir_x * 4, py_h + 26)
            self._draw_chinese_weapon(spr, ws.weapon_id, p_bot, p_top, C["red_parry"] if f.parry_active else None, 4 if f.parry_active else 0, face)
        elif show > 0:
            hx, hy = pol(sh_x + dir_x * 4, sh_y + 7, ang, 12)
            pygame.draw.line(spr, arm_col, (sh_x + dir_x * 4, sh_y + 3), (hx, hy), 5)
            pygame.draw.circle(spr, skin, (int(hx), int(hy)), 3)
            if ws.weapon_id == "fist_blade":
                # Twin 3-claw gauntlets strapped over both arms (~25px exact spec!)
                f_hand1 = (hx, hy)
                f_hand2 = pol(sh_x - dir_x * 6, sh_y + 10, ang + 0.35 * dir_x, 14)
                pygame.draw.line(spr, arm_col, (sh_x - dir_x * 6, sh_y + 4), f_hand2, 5)
                pygame.draw.circle(spr, skin, (int(f_hand2[0]), int(f_hand2[1])), 3)
                self._draw_chinese_weapon(spr, "fist_blade", f_hand1, pol(f_hand1[0], f_hand1[1], ang, 25), w_aura, glow_w, ang)
                self._draw_chinese_weapon(spr, "fist_blade", f_hand2, pol(f_hand2[0], f_hand2[1], ang + 0.25 * dir_x, 23), w_aura, glow_w, ang + 0.25 * dir_x)
            else:
                # Exact weapon-scale-sheet.png proportions: spear ~160px (132+28), hengdao ~55px!
                wlen = 132 if ws.weapon_id == "spear" else 55
                base_pt = pol(hx, hy, ang + math.pi, 28) if ws.weapon_id == "spear" else (hx, hy)
                tip_pt = pol(hx, hy, ang, wlen)
                self._draw_chinese_weapon(spr, ws.weapon_id, base_pt, tip_pt, w_aura, glow_w or (3 if w_aura else 0), ang)
        else:
            pygame.draw.line(spr, arm_col, (sh_x + dir_x * 4, sh_y + 3), (hand_x, hand_y), 5)

        if st == FighterState.DISARMED:
            for k in range(3):
                a = self.frame * 0.16 + k * TAU / 3
                pygame.draw.circle(spr, C["blue_tier2"], (int(head_x + math.cos(a) * 18), int(head_y - 16 + math.sin(a) * 6)), 3)
        if f.chill_ticks > 0:
            for k in range(2):
                a = self.frame * 0.08 + k * math.pi
                ix, iy = int(cx + math.cos(a) * 20), int(cy - 6 + math.sin(a) * 8)
                pygame.draw.polygon(spr, (164, 240, 255), [(ix, iy - 6), (ix + 4, iy), (ix, iy + 6), (ix - 4, iy)])
        # 顾清寒「冰心诀」translucent hexagonal crystal cocoon OR「飞影剑」solid frozen ice statue!
        if f.ice_block_ticks > 0 or f.frozen_ticks > 0:
            ice_r = 34 if f.ice_block_ticks > 0 else 28
            hex_pts = [
                (cx + math.cos(k * math.pi / 3.0 - math.pi / 2.0) * ice_r * 0.86,
                 cy - 4 + math.sin(k * math.pi / 3.0 - math.pi / 2.0) * ice_r * 1.12)
                for k in range(6)
            ]
            fill_col = (128, 224, 255, 128) if f.ice_block_ticks > 0 else (152, 236, 255, 162)
            pygame.draw.polygon(spr, fill_col, hex_pts)
            # Specular crystal facet ribs
            top_c = (cx - 4, cy - 12)
            for k in (0, 2, 4):
                pygame.draw.line(spr, (236, 252, 255, 185), top_c, hex_pts[k], 2)
            pygame.draw.polygon(spr, (224, 250, 255, 240), hex_pts, 3 if f.ice_block_ticks > 0 else 2)
            if f.ice_block_ticks > 0:
                p_ice = clamp(f.ice_block_ticks / 72.0)
                pygame.draw.arc(spr, (255, 255, 255, 240), (cx - 40, cy - 44, 80, 80), -math.pi / 2, -math.pi / 2 + TAU * p_ice, 3)
        if ko:
            pygame.draw.line(spr, (236, 82, 72), (cx - 10, cy - 10), (cx + 10, cy + 10), 3)
            pygame.draw.line(spr, (236, 82, 72), (cx - 10, cy + 10), (cx + 10, cy - 10), 3)

        # 00-character-sheet.png swimming pose: submerge lower body + draw wake ripple rings!
        if in_water and not ko:
            pygame.draw.rect(spr, (0, 0, 0, 0), (0, cy - 2, SPR, SPR - (cy - 2)))
            for k in range(2):
                phase = (self.frame * 0.04 + k * 0.5) % 1.0
                rx_w = int(20 + 26 * phase)
                ry_w = int(8 + 9 * phase)
                wa = int((1.0 - phase) * 210)
                if wa > 10:
                    pygame.draw.ellipse(spr, (218, 246, 255, wa), (cx - rx_w, cy - ry_w, rx_w * 2, ry_w * 2), 2)
            pygame.draw.ellipse(spr, (186, 238, 252, 225), (cx - 22, cy - 7, 44, 14), 2)

        alpha = 255
        if hidden_enemy:
            alpha = 34
        elif f.iframe_ticks > 0 or st == FighterState.DODGE:
            alpha = 160
        elif f.in_stealth and idx == 0:
            alpha = 185
        if ko:
            alpha = 170
        spr.set_alpha(alpha)
        jitter = (self._rng.uniform(-2.5, 2.5), self._rng.uniform(-2.5, 2.5)) if st == FighterState.HITSTUN else (0, 0)
        self.world.blit(spr, (f.x - SPC + jitter[0], f.y - SPC + jitter[1]))

        if not hidden_enemy:
            tag = "你" if idx == 0 else "敌"
            pygame.draw.circle(self.world, (16, 18, 26), (int(f.x), int(f.y - 50)), 9)
            pygame.draw.circle(self.world, id_col, (int(f.x), int(f.y - 50)), 9, 2)
            self.text(self.world, tag, 10, C["ink_dark"], (f.x, f.y - 50), "center", "brush", True)

    def _draw_chinese_weapon(
        self,
        spr: pygame.Surface,
        weapon_id: str,
        p0: Point,
        p1: Point,
        aura: Optional[Color],
        glow_w: int,
        ang: float,
    ) -> None:
        """Render authentic Chinese Hengdao (横刀), Spear (长枪), or Fist Blades (拳刃)."""
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        ln = math.hypot(dx, dy) or 1.0
        ux, uy = dx / ln, dy / ln
        nx, ny = -uy, ux

        if weapon_id == "spear":
            # Long ash-wood shaft + bronze collar + crimson horsetail tassel (红缨) + leaf spearhead!
            head_base = (p1[0] - ux * 18, p1[1] - uy * 18)
            if aura is not None and glow_w:
                pygame.draw.line(spr, (*aura, 72), head_base, p1, glow_w * 4)
                pygame.draw.line(spr, (*aura, 175), head_base, p1, glow_w + 2)
            pygame.draw.line(spr, (24, 16, 14), p0, head_base, 5)
            pygame.draw.line(spr, (148, 102, 60), p0, head_base, 3)
            # Fluttering crimson tassel (红缨)
            tassel_w = math.sin(self.frame * 0.35) * 4.0
            for k in (-1, 0, 1):
                tx = head_base[0] - ux * 8 + nx * (k * 4 + tassel_w * 0.5)
                ty = head_base[1] - uy * 8 + ny * (k * 4 + tassel_w * 0.5)
                pygame.draw.line(spr, (226, 46, 46), head_base, (tx, ty), 3 if k == 0 else 2)
            pygame.draw.circle(spr, (222, 178, 76), (int(head_base[0]), int(head_base[1])), 3)
            leaf = [head_base, (head_base[0] + ux * 7 + nx * 4.5, head_base[1] + uy * 7 + ny * 4.5), p1, (head_base[0] + ux * 7 - nx * 4.5, head_base[1] + uy * 7 - ny * 4.5)]
            pygame.draw.polygon(spr, (228, 236, 246), leaf)
            pygame.draw.polygon(spr, (20, 24, 32), leaf, 1)
            return

        if weapon_id == "fist_blade":
            # Authentic twin 3-claw fanned steel short-blade gauntlet (~25px, weapon-scale-sheet.png!)
            if aura is not None and glow_w:
                pygame.draw.line(spr, (*aura, 72), p0, p1, glow_w * 4)
            # Round bronze knuckle disk guard
            pygame.draw.circle(spr, (184, 148, 72), (int(p0[0]), int(p0[1])), 5)
            pygame.draw.circle(spr, (42, 34, 24), (int(p0[0]), int(p0[1])), 5, 1)
            for off_deg in (-16.0, 0.0, 16.0):
                ra = math.radians(off_deg)
                ca, sa = math.cos(ra), math.sin(ra)
                dx_c = ux * ca - uy * sa
                dy_c = ux * sa + uy * ca
                tip_c = (p0[0] + dx_c * ln, p0[1] + dy_c * ln)
                base_c = (p0[0] + dx_c * 4, p0[1] + dy_c * 4)
                pygame.draw.line(spr, (26, 32, 42), base_c, tip_c, 4)
                pygame.draw.line(spr, (226, 242, 252), base_c, tip_c, 2)
            return

        # Default: authentic Tang Hengdao (直脊单刃唐横刀 + 切刃斜切尖 + 圆盘镡 + 环首!)
        hilt = (p0[0] + ux * 12, p0[1] + uy * 12)
        if aura is not None and glow_w:
            pygame.draw.line(spr, (*aura, 76), hilt, p1, glow_w * 4)
            pygame.draw.line(spr, (*aura, 175), hilt, p1, glow_w + 2)
        # Ring pommel (环首)
        pygame.draw.circle(spr, (214, 174, 82), (int(p0[0]), int(p0[1])), 4, 2)
        # Wrapped grip
        pygame.draw.line(spr, (28, 24, 22), p0, hilt, 5)
        # Straight single-edge Tang blade (直脊单刃 + 切刃斜切尖: NO center ridge, NO sword tip!)
        gx, gy = hilt
        s_sign = -1.0 if (ux >= 0) else 1.0  # Keep flat dull spine visually on top side!
        snx, sny = nx * s_sign, ny * s_sign
        spine_base = (gx + snx * 2.8, gy + sny * 2.8)
        spine_clip = (p1[0] - ux * 10.0 + snx * 2.8, p1[1] - uy * 10.0 + sny * 2.8)
        edge_tip = (p1[0] - snx * 2.4, p1[1] - sny * 2.4)
        edge_base = (gx - snx * 2.4, gy - sny * 2.4)
        blade_poly = [spine_base, spine_clip, edge_tip, edge_base]
        pygame.draw.polygon(spr, (206, 214, 226), blade_poly)
        # Thick dull iron spine along back + diagonal clipped chisel bevel + single razor edge!
        pygame.draw.line(spr, (42, 46, 54), spine_base, spine_clip, 2)
        pygame.draw.line(spr, (255, 255, 255), edge_base, edge_tip, 2)
        pygame.draw.line(spr, (242, 246, 252), spine_clip, edge_tip, 2)
        # Small round bronze disk guard (圆盘镡) seated cleanly at blade root
        pygame.draw.ellipse(spr, (214, 172, 78), (gx - 5, gy - 5, 10, 10))
        pygame.draw.ellipse(spr, (54, 38, 20), (gx - 5, gy - 5, 10, 10), 1)

    def _blade(self, spr: pygame.Surface, p0: Point, p1: Point, aura: Optional[Color], glow_w: int) -> None:
        self._draw_chinese_weapon(spr, "hengdao", p0, p1, aura, glow_w, 0.0)

    def _draw_fighter_over(self, f: FighterSnapshot, idx: int) -> None:
        o = self.over
        x, y = f.x, f.y
        ws = get_weapon_spec(f.weapon_id)
        sw = self._swing(f)
        if sw is not None:
            ang, a0, spec, side, col, prog = sw
            if prog >= 0.0 and prog < 0.65:
                fade = 1.0 if prog == 0.0 else clamp(1.0 - prog / 0.65)
                r_out = spec.range_px * 0.96
                is_spear_thrust = (
                    ws.weapon_id == "spear"
                    and f.state in (FighterState.WHITE_1, FighterState.WHITE_2, FighterState.WHITE_3, FighterState.BLUE_RELEASE_1)
                )
                if f.attack_variant == "v" and not f.is_unarmed:
                    # Distinct RMB Vertical Heavy (`纵击`): narrow piercing golden-amber overhead cleave!
                    fa = f.facing
                    nx, ny = -math.sin(fa), math.cos(fa)
                    r_v = r_out * 1.18
                    tip = (x + math.cos(fa) * r_v, y + math.sin(fa) * r_v)
                    vcol = (255, 198, 92) if not spec.is_blue else (112, 224, 255)
                    blade_pts = [
                        (x + nx * 8, y + ny * 8),
                        (x + math.cos(fa) * (r_v * 0.72) + nx * 16, y + math.sin(fa) * (r_v * 0.72) + ny * 16),
                        tip,
                        (x + math.cos(fa) * (r_v * 0.72) - nx * 16, y + math.sin(fa) * (r_v * 0.72) - ny * 16),
                        (x - nx * 8, y - ny * 8),
                    ]
                    pygame.draw.polygon(o, (*vcol, int(138 * fade)), blade_pts)
                    pygame.draw.line(o, (255, 252, 238, int(252 * fade)), (x, y), tip, 6 if spec.is_blue else 4)
                    pygame.draw.circle(o, (*vcol, int(185 * fade)), (int(tip[0]), int(tip[1])), 12 if spec.is_blue else 7, 2)
                elif is_spear_thrust:
                    # Authentic 长枪「哪吒闹海」 blazing straight piercing lance + shockwave rings!
                    fa = f.facing
                    nx, ny = -math.sin(fa), math.cos(fa)
                    pulse_len = r_out * (0.88 + 0.14 * math.sin(f.state_tick * 1.4))
                    tip = (x + math.cos(fa) * pulse_len, y + math.sin(fa) * pulse_len)
                    lcol = (255, 192, 68) if spec.is_blue else (238, 212, 148)
                    half_w = 18 if f.state == FighterState.BLUE_RELEASE_1 else 10
                    lance = [
                        (x + nx * 6, y + ny * 6),
                        (x + math.cos(fa) * (pulse_len * 0.78) + nx * half_w, y + math.sin(fa) * (pulse_len * 0.78) + ny * half_w),
                        tip,
                        (x + math.cos(fa) * (pulse_len * 0.78) - nx * half_w, y + math.sin(fa) * (pulse_len * 0.78) - ny * half_w),
                        (x - nx * 6, y - ny * 6),
                    ]
                    pygame.draw.polygon(o, (*lcol, int(135 * fade)), lance)
                    pygame.draw.line(o, (255, 252, 236, int(250 * fade)), (x, y), tip, 5 if spec.is_blue else 3)
                    # Piercing shockwave ovals along spear shaft (multi-hit visual!)
                    for frac in (0.35, 0.62, 0.88):
                        rx = x + math.cos(fa) * (pulse_len * frac)
                        ry = y + math.sin(fa) * (pulse_len * frac)
                        rw = (20 if f.state == FighterState.BLUE_RELEASE_1 else 11) * (1.15 - frac * 0.4)
                        pygame.draw.line(o, (255, 244, 210, int(210 * fade)), (rx - nx * rw, ry - ny * rw), (rx + nx * rw, ry + ny * rw), 3)
                elif ws.weapon_id == "fist_blade":
                    # Authentic 拳刃 twin razor-claw cross slash marks!
                    r_in = 14.0
                    span = wrap_angle(ang - a0)
                    fcol = (96, 228, 236) if spec.is_blue else (196, 244, 248)
                    for off in (-10.0, 10.0):
                        pts_o = arc_pts(x, y, r_out + off * 0.5, ang - span * 0.85, ang, 12)
                        pygame.draw.lines(o, (*fcol, int(225 * fade)), False, pts_o, 4 if spec.is_blue else 3)
                    if spec.is_blue:
                        cx_p = x + math.cos(f.facing) * (r_out * 0.62)
                        cy_p = y + math.sin(f.facing) * (r_out * 0.62)
                        pygame.draw.line(o, (232, 255, 255, int(245 * fade)), (cx_p - 26, cy_p - 22), (cx_p + 26, cy_p + 22), 4)
                        pygame.draw.line(o, (96, 228, 236, int(235 * fade)), (cx_p + 26, cy_p - 22), (cx_p - 26, cy_p + 22), 4)
                else:
                    # 横刀 crescent moonblade (or 长枪 2.0「横扫千军」 massive 196px golden storm!)
                    r_in = 24.0
                    span = wrap_angle(ang - a0)
                    scol = (255, 168, 62) if (ws.weapon_id == "spear" and f.state == FighterState.BLUE_RELEASE_2) else col
                    if abs(span) > 0.05:
                        outer_ink = arc_pts(x, y, r_out + 6, ang - span * 0.92, ang, 16)
                        inner_ink = arc_pts(x, y, r_in + 4, ang, ang - span * 0.92, 16)
                        pygame.draw.polygon(o, (10, 12, 16, int(110 * fade)), outer_ink + inner_ink)
                        for frac, base_a in ((1.0, 62), (0.65, 126), (0.32, 210)):
                            a_start = ang - span * frac
                            outer = arc_pts(x, y, r_out, a_start, ang, 16)
                            inner = arc_pts(x, y, r_in + 22 * (1 - frac), ang, a_start, 16)
                            pygame.draw.polygon(o, (*scol, int(base_a * fade)), outer + inner)
                        pygame.draw.lines(o, (255, 250, 240, int(245 * fade)), False, arc_pts(x, y, r_out, ang - span * 0.55, ang, 12), 3)
                        if f.state == FighterState.EXECUTION:
                            pygame.draw.lines(o, (*C["red_parry"], int(245 * fade)), False, arc_pts(x, y, r_out + 8, ang - span * 0.85, ang, 12), 5)
        g = f.grapple
        if g.active:
            sx, sy = x, y
            tx, ty = g.tip_x, g.tip_y
            dx, dy = tx - sx, ty - sy
            ln = math.hypot(dx, dy)
            if ln > 2:
                n = max(2, int(ln / 11))
                for k in range(n + 1):
                    t = k / n
                    pygame.draw.circle(o, (*C["grapple_cyan"], 240), (int(sx + dx * t), int(sy + dy * t)), 4, 2 if k % 2 else 0)
                pygame.draw.line(o, (16, 20, 24, 165), (sx, sy), (tx, ty), 1)
                arrow_head(o, C["grapple_cyan"], (tx, ty), math.atan2(dy, dx), 14)
                if g.kind == "pillar":
                    pygame.draw.circle(o, (*C["grapple_cyan"], 230), (int(tx), int(ty)), 14, 3)
        if f.can_execute_ticks > 0:
            self.text_outlined(o, "可处决!", 20, C["red_parry"], C["obsidian"], (x, y - 62), "center", "brush")

    def _draw_rings(self, cx: float, cy: float) -> None:
        for rg in self.rings:
            u = 1.0 - rg.life / rg.max_life
            r = lerp(rg.r0, rg.r1, ease_out(u))
            a = int(255 * (1 - u) ** 1.2)
            sx, sy = int(rg.x - cx), int(rg.y - cy)
            if rg.fill:
                pygame.draw.circle(self.over, (*rg.color, int(rg.fill * (1 - u))), (sx, sy), int(r))
            pygame.draw.circle(self.over, (*rg.color, a), (sx, sy), max(1, int(r)), max(1, int(rg.width * (1 - u * 0.6))))

    def _draw_particles(self, cx: float, cy: float) -> None:
        o = self.over
        for p in self.particles:
            sx, sy = p.x - cx, p.y - cy
            if sx < -20 or sx > WINDOW_WIDTH + 20 or sy < -20 or sy > WINDOW_HEIGHT + 20:
                continue
            u = p.life / p.max_life
            if p.kind == "spark":
                pygame.draw.line(o, (*p.color, int(255 * clamp(u * 1.6))), (sx, sy), (sx - p.vx * 1.7, sy - p.vy * 1.7), max(1, int(p.size)))
            elif p.kind == "ink":
                pygame.draw.circle(o, (*p.color, int(235 * clamp(u * 1.5))), (int(sx), int(sy)), max(1, int(p.size * (0.5 + 0.5 * u))))
            elif p.kind == "flame":
                pygame.draw.circle(o, (*p.color, int(228 * u)), (int(sx), int(sy)), max(1, int(p.size * u + 1)))
            else:
                pygame.draw.circle(o, (*p.color, int(215 * u)), (int(sx), int(sy)), max(1, int(p.size * (0.6 + 0.4 * u))))

    def _draw_slashes(self, cx: float, cy: float) -> None:
        for s in self.slashes:
            u = 1.0 - s.life / s.max_life
            e = ease_out(min(1.0, u * 2.5))
            p0 = (s.p0[0] - cx, s.p0[1] - cy)
            p1 = (s.p1[0] - cx, s.p1[1] - cy)
            end = (lerp(p0[0], p1[0], e), lerp(p0[1], p1[1], e))
            a = int(255 * clamp(1 - u ** 2))
            w = max(2, int(s.width * (1 - u * 0.7)))
            dx, dy = end[0] - p0[0], end[1] - p0[1]
            ln = math.hypot(dx, dy) or 1.0
            nx, ny = -dy / ln, dx / ln
            for off, frac in ((7, 0.34), (14, 0.18), (-6, 0.24)):
                pygame.draw.line(self.over, (*s.color, int(a * frac)),
                                 (p0[0] + nx * off, p0[1] + ny * off), (end[0] + nx * off, end[1] + ny * off), max(1, w // 3))
            pygame.draw.line(self.over, (*s.color, a), p0, end, w)
            pygame.draw.line(self.over, (255, 255, 255, int(a * 0.85)), p0, end, max(1, w // 4))

    def _draw_focus_lines(self, arena: ArenaSnapshot, cx: float, cy: float) -> None:
        if self.focus is None:
            return
        fx, fy, col = self.focus[0] - cx, self.focus[1] - cy, self.focus[2]
        r = random.Random(arena.tick // 2)
        for _ in range(28):
            a = r.uniform(0, TAU)
            d0 = r.uniform(70, 150)
            d1 = d0 + r.uniform(90, 380)
            pygame.draw.line(self.over, (*col, r.randint(65, 145)), pol(fx, fy, a, d0), pol(fx, fy, a, d1), r.choice((1, 2, 2, 3)))

    def _draw_callouts(self, surf: pygame.Surface, cx: float, cy: float, view_w: int) -> None:
        placed: List[pygame.Rect] = []
        for c in self.callouts:
            age = c.max_life - c.life
            pop = 1.0 + 0.22 * clamp(1 - age / 7.0)
            size = min(40, max(14, int(c.size * 0.80 * pop) // 2 * 2))
            a = int(255 * clamp(c.life / 18.0))
            sx = clamp(c.x - cx, 92, view_w - 92)
            sy = clamp(c.y - cy, 128, WINDOW_HEIGHT - 58)
            f = get_font(size, "brush", True)
            tw, th = f.size(c.text)
            rect = pygame.Rect(0, 0, tw + 12, th + 6)
            rect.center = (int(sx), int(sy))
            for _attempt in range(5):
                hit = next((pr for pr in placed if rect.colliderect(pr)), None)
                if hit is None:
                    break
                if hit.top - rect.height - 4 >= 122:
                    rect.bottom = hit.top - 4
                else:
                    rect.top = min(WINDOW_HEIGHT - 54 - rect.height, hit.bottom + 4)
            rect.clamp_ip(pygame.Rect(16, 118, view_w - 32, WINDOW_HEIGHT - 170))
            placed.append(rect)
            self.text_outlined(surf, c.text, size, c.color, c.outline, rect.center, "center", "brush", True, a)

    # ----------------------------------------------------------- F2 debug layer
    def _ai_delay_label(self, telemetry: TelemetrySnapshot) -> str:
        ms = int(telemetry.effective_delay_ms)
        return "-0ms 实时作弊" if ms <= 0 else f"AI视角 (-{ms}ms)"

    def _draw_boss_range_rings(
        self, arena: ArenaSnapshot, boss_view: FighterSnapshot, tel: TelemetrySnapshot
    ) -> None:
        """Subtle diegetic outer vision/aggro ring + inner weapon reach ring around Boss."""
        u = self.under
        bx, by = boss_view.x, boss_view.y
        p0 = arena.fighters[0]
        b_real = arena.fighters[1]
        v_r = max(180.0, float(tel.boss_vision_range))
        dist = math.hypot(p0.x - b_real.x, p0.y - b_real.y)
        detected = (p0.floor == b_real.floor) and (not p0.in_stealth) and (dist <= v_r)
        # Outer dashed vision ring (calm jade-amber when hidden/out of range -> vermilion when locked!)
        v_col = (232, 78, 72, 130) if detected else (142, 206, 178, 108)
        dashed_circle(u, v_col, (bx, by), v_r, 2, 48, self.frame * 0.008)
        lbl_v = f"视野 {int(v_r)}px · 锁定" if detected else f"视野 {int(v_r)}px · 丢失"
        ly = by - v_r + 14 if (by - v_r + 14) >= 112 else min(WINDOW_HEIGHT - 68, by + v_r - 14)
        self.text_outlined(u, lbl_v, 10, (255, 198, 188) if detected else (168, 226, 198), C["obsidian"], (clamp(bx, 110, WINDOW_WIDTH - 110), ly), "center", "ui")
        # Inner weapon attack reach ring (actual Boss weapon reach so spacing & dodging are readable!)
        ws = get_weapon_spec(b_real.weapon_id)
        atk_r = ws.white_1.range_px
        blue_r = ws.blue_1.range_px
        pygame.draw.circle(u, (255, 168, 78, 128), (int(bx), int(by)), int(atk_r), 2)
        dashed_circle(u, (108, 192, 255, 140), (bx, by), blue_r, 1, 24, -self.frame * 0.015)

    def _draw_debug_under(self, view_fighters: Tuple[FighterSnapshot, FighterSnapshot]) -> None:
        u = self.under
        for i, f in enumerate(view_fighters):
            if f.state == FighterState.KO:
                continue
            spec, _side, _col = self._spec_for(f)
            spec = spec or WHITE_1
            r = spec.range_px
            half = math.radians(spec.arc_deg) / 2
            active = f.state in (
                FighterState.WHITE_1, FighterState.WHITE_2, FighterState.WHITE_3,
                FighterState.BLUE_RELEASE_1, FighterState.BLUE_RELEASE_2, FighterState.EXECUTION,
            )
            base = C["p1_accent"] if i == 0 else C["p2_accent"]
            pts = [(f.x, f.y)] + arc_pts(f.x, f.y, r, f.facing - half, f.facing + half, 20)
            pygame.draw.polygon(u, (*base, 54 if active else 22), pts)
            pygame.draw.lines(u, (*base, 175 if active else 95), True, pts, 1)

    def _draw_debug_over(
        self, arena: ArenaSnapshot, view_fighters: Tuple[FighterSnapshot, FighterSnapshot],
        telemetry: TelemetrySnapshot, cx: float, cy: float, view_w: int,
    ) -> None:
        o = self.over
        a_w, b_w = arena.fighters
        a, b = view_fighters
        blocked = line_intersects_any_pillar(a_w.x, a_w.y, b_w.x, b_w.y, floor_id=a_w.floor)
        lcol = C["red_parry"] if blocked else C["hp_green"]
        dashed_line(o, (*lcol, 215), (a.x, a.y), (b.x, b.y), 10, 7, 2)
        mx, my = (a.x + b.x) / 2, (a.y + b.y) / 2
        dist = math.hypot(a_w.x - b_w.x, a_w.y - b_w.y)
        label = f"{'LOS 被障碍遮挡' if blocked else 'LOS 通畅'} · {int(dist)}px"
        los_pos = [clamp(mx, 90, view_w - 90), clamp(my - 18, 126, WINDOW_HEIGHT - 56)]

        layout = get_floor_layout(a_w.floor)
        for px, py, pr in layout.pillars:
            pygame.draw.circle(o, (*lcol, 82), (int(px - cx), int(py - cy)), int(pr + 6), 1)
        for w in layout.walls:
            pygame.draw.rect(o, (*lcol, 110), (int(w.x - cx - 2), int(w.y - cy - 2), int(w.w + 4), int(w.h + 4)), 1)
        # Draw Boss true vision range ring in F2 debug overlay!
        dashed_circle(o, (242, 178, 86, 120), (b.x, b.y), int(telemetry.boss_vision_range), 2, 34, self.frame * 0.015)

        g_w = telemetry.ghost_fighter
        if g_w is None:
            self._debug_tag(o, label, (los_pos[0], los_pos[1]), lcol)
            return
        g = _shift_fighter(g_w, cx, cy)
        ghost_col = C["red_parry"] if telemetry.effective_delay_ms <= 0 else C["ghost_tint"]
        gx, gy = g.x, g.y
        pygame.draw.circle(o, (*ghost_col, 48), (int(gx), int(gy)), 22)
        dashed_circle(o, (*ghost_col, 240), (gx, gy), 22, 2, 18, self.frame * 0.02)
        dashed_circle(o, (*ghost_col, 155), (gx, gy), 30, 1, 22, -self.frame * 0.02)
        hx, hy = pol(gx, gy, g.facing, 24)
        tip = pol(gx, gy, g.facing, 70)
        dashed_line(o, (*ghost_col, 235), (hx, hy), tip, 6, 4, 3)
        arrow_head(o, (*ghost_col, 245), tip, g.facing, 8)
        real = view_fighters[g.fighter_id] if g.fighter_id in (0, 1) else a
        d = math.hypot(real.x - gx, real.y - gy)
        if d > 50:
            ang = math.atan2(real.y - gy, real.x - gx)
            p0 = pol(gx, gy, ang, 24)
            p1 = pol(real.x, real.y, ang + math.pi, 24)
            dotted_line(o, (*ghost_col, 235), p0, p1, 10, 2)
            arrow_head(o, (*ghost_col, 245), p1, ang, 11)
        g_pos = (clamp(gx, 80, view_w - 80), clamp(gy - 42, 126, WINDOW_HEIGHT - 56))
        if abs(los_pos[0] - g_pos[0]) < 156 and abs(los_pos[1] - g_pos[1]) < 34:
            los_pos[1] = clamp(g_pos[1] - 34 if g_pos[1] > 162 else g_pos[1] + 34, 126, WINDOW_HEIGHT - 56)
        self._debug_tag(o, label, (los_pos[0], los_pos[1]), lcol)
        self._debug_tag(o, self._ai_delay_label(telemetry), g_pos, ghost_col)
        spec = WHITE_1
        half = math.radians(spec.arc_deg) / 2
        pts = [(gx, gy)] + arc_pts(gx, gy, spec.range_px, g.facing - half, g.facing + half, 16)
        pygame.draw.lines(o, (*ghost_col, 130), True, pts, 1)

    def _debug_tag(self, surf: pygame.Surface, s: str, pos: Point, color: Color) -> None:
        f = get_font(12, "ui", True)
        w, h = f.size(s)
        rect = pygame.Rect(0, 0, w + 16, h + 6)
        rect.center = (int(pos[0]), int(pos[1]))
        pygame.draw.rect(surf, (16, 18, 26, 230), rect, border_radius=3)
        pygame.draw.rect(surf, (*color, 210), rect, 1, border_radius=3)
        pygame.draw.rect(surf, (*color, 255), (rect.x, rect.y, 4, rect.h), border_radius=2)
        self.text(surf, s, 12, C["ink_dark"], (rect.centerx + 2, rect.centery), "center", "ui", True)

    # ----------------------------------------------------------- Minimap
    def _draw_projectiles(self, surf: pygame.Surface, arena: ArenaSnapshot, cur_floor: int, cx: float, cy: float) -> None:
        """Render hero projectiles: 季沧海「燎原劲」fireballs & 宁红夜「昆仑诀」crimson seal waves."""
        for p in arena.projectiles:
            if p.floor != cur_floor:
                continue
            sx, sy = p.x - cx, p.y - cy
            ang = p.facing
            ux, uy = math.cos(ang), math.sin(ang)
            nx, ny = -uy, ux
            if p.kind == "fireball":
                # Blazing comet fireball with fiery tail & bright core
                tail_len = 56 + 10 * math.sin(self.frame * 0.6 + p.proj_id)
                tail = (sx - ux * tail_len, sy - uy * tail_len)
                pygame.draw.polygon(
                    surf, (255, 86, 16, 185),
                    [(sx + nx * 22, sy + ny * 22), (sx + ux * 20, sy + uy * 20), (sx - nx * 22, sy - ny * 22), tail],
                )
                pygame.draw.circle(surf, (255, 96, 20, 120), (int(sx), int(sy)), int(p.radius + 14))
                pygame.draw.circle(surf, (255, 148, 32, 245), (int(sx), int(sy)), int(p.radius + 4))
                pygame.draw.circle(surf, (255, 238, 138, 255), (int(sx + ux * 4), int(sy + uy * 4)), int(p.radius * 0.62))
                pygame.draw.circle(surf, (255, 255, 248, 255), (int(sx + ux * 6), int(sy + uy * 6)), max(5, int(p.radius * 0.34)))
            elif p.kind == "blade_wave":
                # 噬魂斩 indigo crescent sword-qi projectile!
                pts_outer = arc_pts(sx - ux * 16, sy - uy * 16, p.radius + 20, ang - 1.25, ang + 1.25, 18)
                pts_mid = arc_pts(sx - ux * 14, sy - uy * 14, p.radius + 17, ang - 1.05, ang + 1.05, 16)
                pts_core = arc_pts(sx - ux * 12, sy - uy * 12, p.radius + 21, ang - 0.85, ang + 0.85, 14)
                pygame.draw.lines(surf, (46, 86, 188, 165), False, pts_outer, 18)
                pygame.draw.lines(surf, (92, 182, 255, 245), False, pts_mid, 9)
                pygame.draw.lines(surf, (238, 250, 255, 255), False, pts_core, 3)
            else:
                # 宁红夜「昆仑诀」crimson-violet crescent palm seal wave
                pts = arc_pts(sx - ux * 10, sy - uy * 10, p.radius + 12, ang - 1.15, ang + 1.15, 16)
                pygame.draw.lines(surf, (198, 42, 108, 170), False, pts, 14)
                pygame.draw.lines(surf, (242, 68, 92, 245), False, pts, 7)
                pygame.draw.lines(surf, (255, 224, 236, 245), False, arc_pts(sx - ux * 10, sy - uy * 10, p.radius + 14, ang - 0.72, ang + 0.72, 12), 2)
                pygame.draw.circle(surf, (172, 32, 92, 165), (int(sx), int(sy)), 10, 2)

    def _draw_tether_links(self, surf: pygame.Surface, arena: ArenaSnapshot, cur_floor: int, cx: float, cy: float) -> None:
        """Render 宁红夜「赤练无明」floating Serpent Eye + breakable crimson lock-on tether beam."""
        for i in (0, 1):
            f = arena.fighters[i]
            if f.floor != cur_floor or f.tether_ticks <= 0:
                continue
            opp = arena.fighters[1 - i]
            if opp.floor != cur_floor:
                continue
            fx, fy = f.x - cx, f.y - cy
            ox, oy = opp.x - cx, opp.y - cy
            frac = clamp(f.tether_ticks / 168.0)
            urgent = frac < 0.32
            beam_col = (255, 224, 152) if (urgent and (self.frame // 4) % 2 == 0) else (238, 42, 68)
            # Jagged pulsing crimson lock-on tether
            steps = 12
            jpts = []
            for s in range(steps + 1):
                t = s / steps
                bx = lerp(fx, ox, t)
                by = lerp(fy - 10, oy - 10, t)
                if 0 < s < steps:
                    jit = math.sin(self.frame * 0.45 + s * 1.9) * (6.5 if urgent else 3.5)
                    ang = math.atan2(oy - fy, ox - fx) + math.pi * 0.5
                    bx += math.cos(ang) * jit
                    by += math.sin(ang) * jit
                jpts.append((bx, by))
            pygame.draw.lines(surf, (*beam_col, 95), False, jpts, 9)
            pygame.draw.lines(surf, (*beam_col, 240), False, jpts, 3)
            # Target warning ring & countdown
            pygame.draw.circle(surf, (*beam_col, 220), (int(ox), int(oy)), 36, 3)
            pygame.draw.arc(surf, (255, 240, 224, 245), (int(ox - 42), int(oy - 42), 84, 84), -math.pi / 2, -math.pi / 2 + TAU * (1.0 - frac), 4)
            # Floating Yin-Yang Serpent Eye (阴神之眼) above Ning Hongye!
            ex, ey = int(fx), int(fy - 86)
            eye_pts = [(ex - 30, ey), (ex, ey - 15), (ex + 30, ey), (ex, ey + 15)]
            pygame.draw.polygon(surf, (46, 10, 22, 242), eye_pts)
            pygame.draw.polygon(surf, (255, 86, 108, 255), eye_pts, 3)
            pygame.draw.circle(surf, (242, 42, 68), (ex, ey), 9)
            pupil_w = max(2, int(4 * frac + 1))
            pygame.draw.ellipse(surf, (18, 6, 12), (ex - pupil_w, ey - 8, pupil_w * 2, 16))
            pygame.draw.circle(surf, (255, 238, 232), (ex + 3, ey - 3), 2)
            self.text_outlined(surf, f"躲柱断线! {f.tether_ticks / TICK_RATE:.1f}s", 13, (255, 224, 212), (38, 6, 14), ((fx + ox) * 0.5, (fy + oy) * 0.5 - 26), "center", "ui", True)

    def _draw_dojo_bar(self, out: pygame.Surface, tel: TelemetrySnapshot, view_w: int) -> None:
        """Compact interactive training room strip (AI toggle + Hero/Weapon swap + Instant Refill)."""
        self.dojo_buttons = []
        bar_w = min(view_w - 220, 796)
        bx0 = max(14, (view_w - bar_w) // 2 - 60)
        if view_w < 1100:
            bx0 = 14
        bar = pygame.Rect(bx0, WINDOW_HEIGHT - 46, bar_w, 36)
        pygame.draw.rect(out, (14, 17, 24, 224), bar, border_radius=4)
        pygame.draw.rect(out, (92, 98, 114), bar, 1, border_radius=4)

        x = bar.x + 8
        # 1. AI Mode Toggle pill [G]
        ai_on = tel.dojo_ai_mode_idx != 0
        ai_r = pygame.Rect(x, bar.y + 5, 142, 26)
        pygame.draw.rect(out, C["vermilion"] if ai_on else (36, 78, 64), ai_r, border_radius=3)
        pygame.draw.rect(out, (248, 212, 176) if ai_on else (132, 224, 186), ai_r, 1, border_radius=3)
        self.text(out, f"[G] {tel.dojo_ai_mode_label or '木桩(关AI)'}", 11, (252, 248, 242), ai_r.center, "center", "ui", True)
        self.dojo_buttons.append((ai_r, "dojo_cycle_ai", {}))
        x += 150

        # 2. Hero quick buttons
        for hs in HERO_CATALOG:
            hr = pygame.Rect(x, bar.y + 5, 58, 26)
            sel = hs.hero_id == tel.dojo_hero_id
            pygame.draw.rect(out, hs.accent_color if sel else (28, 32, 42), hr, border_radius=3)
            pygame.draw.rect(out, hs.accent_color if sel else (68, 72, 86), hr, 1, border_radius=3)
            self.text(out, hs.name, 11, (14, 16, 22) if sel else C["ink_mid"], hr.center, "center", "ui", sel)
            self.dojo_buttons.append((hr, "dojo_hero", {"hero_id": hs.hero_id}))
            x += 62
        x += 8

        # 3. Weapon quick buttons
        for ws in WEAPON_CATALOG:
            wr = pygame.Rect(x, bar.y + 5, 48, 26)
            sel = ws.weapon_id == tel.dojo_weapon_id
            pygame.draw.rect(out, ws.accent if sel else (28, 32, 42), wr, border_radius=3)
            pygame.draw.rect(out, ws.accent if sel else (68, 72, 86), wr, 1, border_radius=3)
            self.text(out, ws.name, 11, (14, 16, 22) if sel else C["ink_mid"], wr.center, "center", "ui", sel)
            self.dojo_buttons.append((wr, "dojo_weapon", {"weapon_id": ws.weapon_id}))
            x += 52
        x += 8

        # 4. Instant refill HP / Stamina / Rage=100 / F CD [T]
        rr = pygame.Rect(x, bar.y + 5, max(92, bar.right - x - 8), 26)
        if rr.w >= 72:
            pygame.draw.rect(out, (58, 42, 20), rr, border_radius=3)
            pygame.draw.rect(out, C["ochre_gold"], rr, 1, border_radius=3)
            self.text(out, "[T] 满怒满血", 11, C["blue_tier2"], rr.center, "center", "ui", True)
            self.dojo_buttons.append((rr, "dojo_refill", {}))

    def _draw_ground_drops(self, surf: pygame.Surface, arena: ArenaSnapshot, cur_floor: int, cx: float, cy: float) -> None:
        """Render dropped weapons (6-tier rarity glow!) and supply pickups on the floor."""
        pulse = 0.5 + 0.5 * math.sin(self.frame * 0.14)
        for d in arena.ground_drops:
            if d.floor != cur_floor:
                continue
            sx, sy = int(d.x - cx), int(d.y - cy)
            if sx < -60 or sx > WINDOW_WIDTH + 60 or sy < -60 or sy > WINDOW_HEIGHT + 60:
                continue
            if d.kind == "weapon":
                rs = get_rarity_spec(d.rarity)
                col = rs.color
                pygame.draw.circle(self.under, (*col, int(52 + 40 * pulse)), (sx, sy), int(22 + 4 * pulse))
                pygame.draw.circle(self.under, (*col, 235), (sx, sy), 20, 2)
                # Stylized crossed blade emblem
                pygame.draw.line(surf, col, (sx - 10, sy + 10), (sx + 10, sy - 10), 4)
                pygame.draw.line(surf, (255, 250, 240), (sx - 9, sy + 9), (sx + 9, sy - 9), 1)
                self.text_outlined(surf, d.label, 11, col, C["obsidian"], (sx, sy + 26), "center", "ui", True)
            elif d.kind == "heal":
                pygame.draw.circle(surf, C["heal_jade"], (sx, sy), 11)
                pygame.draw.circle(surf, (240, 255, 246), (sx, sy), 11, 2)
                self.text_outlined(surf, d.label, 11, C["heal_jade"], C["obsidian"], (sx, sy + 22), "center", "ui")
            elif d.kind == "grapple":
                pygame.draw.circle(surf, C["grapple_cyan"], (sx, sy), 11, 3)
                pygame.draw.circle(surf, (220, 255, 252), (sx, sy), 4)
                self.text_outlined(surf, d.label, 11, C["grapple_cyan"], C["obsidian"], (sx, sy + 22), "center", "ui")
            elif d.kind == "loot_box":
                # Boss Death Tomb / Reliquary (首领魂冢 · [E] 舔包)!
                bob = int(3 * math.sin(self.frame * 0.1))
                beam_h = 48 + int(8 * pulse)
                pygame.draw.polygon(
                    self.under, (255, 204, 88, int(38 + 26 * pulse)),
                    [(sx - 18, sy), (sx + 18, sy), (sx + 10, sy - beam_h), (sx - 10, sy - beam_h)],
                )
                pygame.draw.circle(self.under, (242, 178, 62, int(68 + 44 * pulse)), (sx, sy), int(30 + 6 * pulse))
                pygame.draw.circle(self.under, (255, 224, 128, 240), (sx, sy), 26, 2)
                chest = pygame.Rect(sx - 16, sy - 11 + bob, 32, 22)
                pygame.draw.rect(surf, (58, 30, 24), chest, border_radius=4)
                pygame.draw.rect(surf, (248, 202, 92), chest, 2, border_radius=4)
                pygame.draw.line(surf, (255, 228, 148), (chest.x + 2, chest.y + 9), (chest.right - 2, chest.y + 9), 2)
                pygame.draw.circle(surf, (255, 86, 68), (chest.centerx, chest.y + 9), 4)
                self.text_outlined(surf, d.label, 12, (255, 226, 128), C["obsidian"], (sx, sy + 28), "center", "brush", True)
            else:
                pygame.draw.rect(surf, C["bloom_jade"], (sx - 10, sy - 10, 20, 20), border_radius=4)
                pygame.draw.line(surf, (255, 255, 255), (sx - 5, sy), (sx + 5, sy), 2)
                pygame.draw.line(surf, (255, 255, 255), (sx, sy - 5), (sx, sy + 5), 2)
                self.text_outlined(surf, d.label, 11, C["bloom_jade"], C["obsidian"], (sx, sy + 22), "center", "ui")

    def _draw_minimap(
        self, out: pygame.Surface, arena: ArenaSnapshot, layout: FloorLayout,
        telemetry: TelemetrySnapshot, cx: float, cy: float, view_w: int,
    ) -> None:
        mm = self._minimap_surf
        mm.fill((0, 0, 0, 0))
        pygame.draw.rect(mm, (14, 16, 24, 206), (0, 0, MINIMAP_W, MINIMAP_H), border_radius=4)
        pygame.draw.rect(mm, (96, 100, 114, 175), (0, 0, MINIMAP_W, MINIMAP_H), 1, border_radius=4)

        fx, fy, fw, fh = get_floor_world_rect(layout.floor_id)
        pad = 10
        sc = min((MINIMAP_W - pad * 2) / max(1.0, fw), (MINIMAP_H - pad * 2) / max(1.0, fh))
        ox = (MINIMAP_W - fw * sc) * 0.5 - fx * sc
        oy = (MINIMAP_H - fh * sc) * 0.5 - fy * sc

        def mp(wx: float, wy: float) -> Tuple[int, int]:
            return (int(round(wx * sc + ox)), int(round(wy * sc + oy)))

        if layout.shape == "circle":
            mcx, mcy = mp(ARENA_CENTER[0], ARENA_CENTER[1])
            pygame.draw.circle(mm, (44, 48, 58, 220), (mcx, mcy), max(2, int(ARENA_RADIUS * sc)))
            pygame.draw.circle(mm, (132, 128, 122), (mcx, mcy), max(2, int(ARENA_RADIUS * sc)), 1)
        else:
            bx, by, bw, bh = layout.bounds
            mr = pygame.Rect(int(bx * sc + ox), int(by * sc + oy), max(2, int(bw * sc)), max(2, int(bh * sc)))
            pygame.draw.rect(mm, (44, 48, 58, 220), mr, border_radius=2)
            pygame.draw.rect(mm, (132, 128, 122), mr, 1, border_radius=2)

        for b in layout.bamboos:
            pygame.draw.circle(mm, (46, 118, 82, 175), mp(b.x, b.y), max(3, int(b.radius * sc)))
        for px, py, pr in layout.pillars:
            pygame.draw.circle(mm, (148, 144, 138), mp(px, py), max(2, int(pr * sc)))
        for w in layout.walls:
            pygame.draw.rect(mm, (124, 102, 82), (int(w.x * sc + ox), int(w.y * sc + oy), max(2, int(w.w * sc)), max(2, int(w.h * sc))))

        p1_fl, p2_fl = arena.fighters[0].floor, arena.fighters[1].floor
        for pt in layout.portals:
            pm = mp(pt.x, pt.y)
            if pt.target_floor > arena.max_unlocked_floor:
                pygame.draw.circle(mm, (86, 68, 56), pm, 4)
                pygame.draw.line(mm, (206, 152, 92), (pm[0] - 2, pm[1] - 2), (pm[0] + 2, pm[1] + 2), 1)
                pygame.draw.line(mm, (206, 152, 92), (pm[0] - 2, pm[1] + 2), (pm[0] + 2, pm[1] - 2), 1)
                continue
            leads = p1_fl != p2_fl and (
                pt.target_floor == p2_fl
                or (p2_fl > p1_fl and pt.target_floor > p1_fl)
                or (p2_fl < p1_fl and pt.target_floor < p1_fl)
            )
            pygame.draw.circle(mm, C["red_parry"] if leads else C["portal_gold"], pm, 4)

        for bl in arena.blooms:
            if bl.floor == layout.floor_id and bl.active:
                pygame.draw.circle(mm, C["bloom_jade"], mp(bl.x, bl.y), 3)
        for sh in arena.shrines:
            if sh.floor == layout.floor_id and sh.active:
                sx, sy = mp(sh.x, sh.y)
                pygame.draw.polygon(mm, C["blue_tier2"], [(sx, sy - 4), (sx + 4, sy), (sx, sy + 4), (sx - 4, sy)])

        vr = pygame.Rect(int(cx * sc + ox), int(cy * sc + oy), int(view_w * sc), int(WINDOW_HEIGHT * sc))
        pygame.draw.rect(mm, (226, 218, 204, 115), vr, 1)

        f0, f1 = arena.fighters
        if f1.floor == layout.floor_id and (not f1.in_stealth or telemetry.debug_overlay):
            p2 = mp(f1.x, f1.y)
            pygame.draw.circle(mm, C["obsidian"], p2, 5)
            pygame.draw.circle(mm, C["p2_accent"], p2, 4)
        p1 = mp(f0.x, f0.y)
        pygame.draw.circle(mm, C["obsidian"], p1, 5)
        pygame.draw.circle(mm, C["p1_accent"], p1, 4)

        mx0 = view_w - MINIMAP_W - 14
        my0 = WINDOW_HEIGHT - MINIMAP_H - 12
        out.blit(mm, (mx0, my0))
        mm_title = f"第 {telemetry.tower_floor} 层 · {layout.name_cn}" if telemetry.tower_mode else layout.name_cn
        self.text_outlined(out, mm_title, 11, C["ink_dark"], C["obsidian"], (mx0 + MINIMAP_W // 2, my0 - 9), "center", "ui", True)

    # ----------------------------------------------------------- Top HUD (spacious fullscreen!)
    def _hbar(self, surf, rect, frac, fill, back=None, border=None, trail=None, trail_color=(242, 224, 196)) -> None:
        rect = pygame.Rect(rect)
        back = back or (24, 26, 34)
        pygame.draw.rect(surf, back, rect, border_radius=rect.height // 2)
        if trail is not None and trail > frac:
            tw = int(rect.width * clamp(trail))
            pygame.draw.rect(surf, trail_color, (rect.x, rect.y, tw, rect.height), border_radius=rect.height // 2)
        w = int(rect.width * clamp(frac))
        if w > 0:
            pygame.draw.rect(surf, fill, (rect.x, rect.y, w, rect.height), border_radius=rect.height // 2)
            hl = pygame.Rect(rect.x + 2, rect.y + 1, max(0, w - 4), max(1, rect.height // 3))
            if hl.width > 0:
                pygame.draw.rect(surf, mix(fill, (255, 255, 255), 0.30), hl, border_radius=max(1, hl.height // 2))
        pygame.draw.rect(surf, border or (94, 98, 112), rect, 1, border_radius=rect.height // 2)

    def _card(self, surf, rect, title: Optional[str] = None, accent: Optional[Color] = None) -> None:
        rect = pygame.Rect(rect)
        pygame.draw.rect(surf, (24, 28, 38), rect, border_radius=3)
        pygame.draw.rect(surf, (66, 72, 86), rect, 1, border_radius=3)
        if title:
            pygame.draw.rect(surf, accent or C["vermilion"], (rect.x + 10, rect.y + 9, 6, 6), border_radius=1)
            self.text(surf, title, 12, C["ink_mid"], (rect.x + 22, rect.y + 5), "topleft", "ui", True)

    def _draw_ai_toggle_pill(self, out: pygame.Surface, tel: TelemetrySnapshot) -> None:
        on = tel.debug_overlay
        r = AI_DRAWER_TOGGLE_BTN
        pygame.draw.rect(out, C["vermilion"] if on else (18, 22, 30), r, border_radius=3)
        pygame.draw.rect(out, (246, 196, 152) if on else C["ink_light"], r, 1, border_radius=3)
        lab = "[F2/I] 收起" if on else "[F2/I] AI透视"
        self.text(out, lab, 12, (252, 246, 236) if on else C["ink_dark"], r.center, "center", "ui", True)

    def _draw_arena_hud(self, out: pygame.Surface, arena: ArenaSnapshot, tel: TelemetrySnapshot, view_w: int) -> None:
        cx = view_w // 2
        compact = view_w < 1100
        pw = 276 if compact else 284
        left_x = 16
        right_x = view_w - 16 - pw if compact else WINDOW_WIDTH - 142 - pw

        for idx in (0, 1):
            f = arena.fighters[idx]
            left = idx == 0
            x0 = left_x if left else right_x
            w = pw
            plate_x = x0 - 7
            plate_w = w + 14
            plate = pygame.transform.scale(self._hud_plate_surf, (plate_w, 102))
            out.blit(plate, (plate_x, 10))

            # Compact hero portrait avatar inside plate edge!
            hs = get_hero_spec(f.hero_id)
            ws = get_weapon_spec(f.weapon_id)
            av_sz = 40
            av_cx = x0 + 20 if left else x0 + w - 20
            draw_hero_portrait(out, f.hero_id, (av_cx, 35), size=av_sz, ring_color=C["p1_accent"] if left else C["p2_accent"])

            bar_x = x0 + 48 if left else x0
            bar_w = w - 48
            if left:
                wlbl = "赤手" if f.is_unarmed else get_weapon_display_name(f.weapon_id, f.weapon_rarity)
                wcol = C["ink_dark"] if f.is_unarmed else get_rarity_spec(f.weapon_rarity).color
                disp_name = f"{tel.hero_name or hs.name} · {wlbl}"
                self.text(out, disp_name, 14, wcol, (bar_x, 14), "topleft", "brush", True)
            else:
                foe_title = tel.showdown_boss_name if (tel.game_mode == GameMode.SHOWDOWN_PVE and tel.showdown_boss_name) else hs.name
                wlbl = "赤手" if f.is_unarmed else get_weapon_display_name(f.weapon_id, f.weapon_rarity)
                disp_name = f"{foe_title} · {wlbl}"
                self.text(out, disp_name, 14, (246, 152, 142), (x0 + w - 48, 14), "topright", "brush", True)

            if tel.game_mode == GameMode.DUEL_1V1:
                for k in range(2):
                    sx = x0 + (w - 36 + k * 20 if left else k * 20)
                    won = arena.scores[idx] > k
                    r = pygame.Rect(sx, 15, 16, 16)
                    pygame.draw.rect(out, C["vermilion"] if won else (36, 40, 52), r, border_radius=2)
                    pygame.draw.rect(out, (124, 120, 114), r, 1, border_radius=2)
                    if won:
                        self.text(out, "胜", 11, (252, 246, 236), r.center, "center", "brush", True)

            if f.max_armor > 0.0:
                ars = get_rarity_spec(f.armor_rarity if f.armor_rarity != "none" else "white")
                arm_rect = pygame.Rect(bar_x, 32, bar_w, 6)
                pygame.draw.rect(out, (20, 22, 30), arm_rect, border_radius=3)
                af_arm = clamp(f.armor / max(1.0, f.max_armor))
                aw_fill = int(arm_rect.w * af_arm)
                if aw_fill > 0:
                    fill_r = pygame.Rect(arm_rect.x if left else arm_rect.right - aw_fill, arm_rect.y, aw_fill, arm_rect.h)
                    pygame.draw.rect(out, ars.color, fill_r, border_radius=3)
                # Segmented ticks every 250 armor (Naraka-style armor plates!)
                segs = max(1, int(round(f.max_armor / 250.0)))
                for si in range(1, segs):
                    sx_t = arm_rect.x + int(arm_rect.w * si / segs)
                    pygame.draw.line(out, (12, 14, 20), (sx_t, arm_rect.y), (sx_t, arm_rect.bottom), 1)
                pygame.draw.rect(out, (96, 102, 118), arm_rect, 1, border_radius=3)
                bar = pygame.Rect(bar_x, 40, bar_w, 15)
            else:
                bar = pygame.Rect(bar_x, 37, bar_w, 16)
            hpf = f.hp / max(1.0, f.max_hp)
            hcol = mix(C["hp_red"], C["hp_green"], clamp((hpf - 0.15) / 0.5))
            self._draw_bar_dir(out, bar, hpf, hcol, left, trail=self.hp_trail[idx] / max(1.0, f.max_hp))
            hp_txt = f"{int(max(0, f.hp))}" + (f" (+{int(max(0, f.armor))}甲)" if f.max_armor > 0.0 else "")
            self.text(out, hp_txt, 11, (252, 248, 242),
                      (bar.x + 8, bar.centery) if left else (bar.right - 8, bar.centery),
                      "midleft" if left else "midright", "ui", True)
            self._draw_bar_dir(out, pygame.Rect(x0, 58, w, 8), f.stamina / max(1.0, f.max_stamina), C["stamina_gold"], left)
            rage_full = f.rage >= f.max_rage - 1e-3
            rcol = C["rage_flame"] if not rage_full else mix(C["rage_flame"], C["blue_tier2"], 0.5 + 0.5 * math.sin(self.frame * 0.3))
            self._draw_bar_dir(out, pygame.Rect(x0, 69, w, 8), f.rage / max(1.0, f.max_rage), rcol, left)

            # Showdown XP & Level bar + Level Suppression warning beneath P1 plate
            if left and tel.game_mode == GameMode.SHOWDOWN_PVE:
                xp_plate = pygame.Rect(plate_x, 116, plate_w, 24)
                pygame.draw.rect(out, (14, 16, 24, 210), xp_plate, border_radius=3)
                pygame.draw.rect(out, (124, 102, 66), xp_plate, 1, border_radius=3)
                self.text(out, f"Lv.{tel.player_level}", 12, C["blue_tier2"], (xp_plate.x + 8, xp_plate.centery), "midleft", "ui", True)
                xp_frac = tel.player_xp / max(1, tel.next_level_xp)
                self._hbar(out, pygame.Rect(xp_plate.x + 48, xp_plate.y + 8, xp_plate.w - 118, 8), xp_frac, C["ochre_gold"])
                self.text(out, f"{tel.player_xp}/{tel.next_level_xp}", 10, C["ink_mid"], (xp_plate.right - 8, xp_plate.centery), "midright", "ui", True)
                if tel.level_suppression_gap > 0:
                    warn_r = pygame.Rect(plate_x, 144, 148, 22)
                    pygame.draw.rect(out, (96, 26, 24), warn_r, border_radius=3)
                    pygame.draw.rect(out, C["red_parry"], warn_r, 1, border_radius=3)
                    self.text(out, f"等级压制 -{tel.level_suppression_gap}级", 11, (255, 212, 198), warn_r.center, "center", "ui", True)
            # 6 compact equipped Souljade gem sockets under P1 HUD!
            if left and (tel.game_mode == GameMode.SHOWDOWN_PVE or tel.equipped_jade_ids):
                jy = 148 if (tel.game_mode == GameMode.SHOWDOWN_PVE and tel.level_suppression_gap <= 0) else (172 if tel.level_suppression_gap > 0 else 118)
                rarity_col = {"金": C["blue_tier2"], "靛": C["blue_focus"], "青": C["heal_jade"], "赤": C["red_parry"]}
                for ji in range(6):
                    jx = plate_x + ji * 26
                    jr = pygame.Rect(jx, jy, 22, 22)
                    if ji < len(tel.equipped_jade_ids):
                        jspec = SOULJADE_BY_ID.get(tel.equipped_jade_ids[ji])
                        jcol = rarity_col.get(jspec.rarity, C["ochre_gold"]) if jspec else C["ochre_gold"]
                        pygame.draw.rect(out, (26, 28, 38), jr, border_radius=4)
                        pygame.draw.rect(out, jcol, jr, 2, border_radius=4)
                        ch = jspec.name[0] if jspec else "玉"
                        self.text(out, ch, 11, jcol, jr.center, "center", "brush", True)
                    else:
                        pygame.draw.rect(out, (16, 18, 24), jr, border_radius=4)
                        pygame.draw.rect(out, (62, 66, 78), jr, 1, border_radius=4)
                jp = pygame.Rect(plate_x + 156, jy + 2, 56, 18)
                pygame.draw.rect(out, (14, 16, 24, 210), jp, border_radius=3)
                self.text(out, f"魂玉 {len(tel.equipped_jade_ids)}/6", 10, C["ink_dark"], jp.center, "center", "ui", True)
                if tel.tower_mode:
                    ap_r = pygame.Rect(plate_x + 216, jy + 2, 72, 18)
                    pygame.draw.rect(out, (20, 26, 36, 224), ap_r, border_radius=3)
                    pygame.draw.rect(out, C["blue_focus"] if tel.armor_powders > 0 else (72, 76, 86), ap_r, 1, border_radius=3)
                    self.text(out, f"[5] 粉×{tel.armor_powders}/4", 10, C["blue_tier2"] if tel.armor_powders > 0 else C["ink_mid"], ap_r.center, "center", "ui", True)

            if f.max_aegis > 0.0:
                af = f.aegis / max(1.0, f.max_aegis)
                acol = C["red_parry"] if f.aegis_broken_ticks > 0 else C["aegis_silver"]
                aplate = pygame.Rect(plate_x, 118, plate_w, 28)
                pygame.draw.rect(out, (16, 18, 26), aplate, border_radius=3)
                pygame.draw.rect(out, C["aegis_rim"], aplate, 1, border_radius=3)
                self._draw_bar_dir(out, pygame.Rect(x0, 122, w, 9), af, acol, left)
                albl = "罡气已破 · 易伤!" if f.aegis_broken_ticks > 0 else f"征神罡气 {int(f.aegis)}/{int(f.max_aegis)}"
                self.text(out, albl, 11, C["aegis_silver"], (x0 + w // 2, 139), "center", "ui", True)

            max_g = 4 if "pojun" in f.souljades else GRAPPLE_MAX_CHARGES
            if f.hero_id == "gu_qinghan" and f.ice_block_ticks > 0:
                f_label = "冰茧免伤"
            elif f.hero_id == "gu_qinghan" and f.awakened_ticks > 0 and f.ice_dash_charges > 0:
                f_label = f"F 飞影x{f.ice_dash_charges}"
            else:
                f_label = f"F {hs.f_name[:2]}"
            v_label = f"V {hs.v_name[:2]}"
            badges = (
                (f"Q索{f.grapple_charges}", f.grapple_charges <= 0 or f.grapple_cd > 0, f.grapple_cd, GRAPPLE_COOLDOWN_TICKS, C["grapple_cyan"],
                 (1.0 - f.grapple_recharge_ticks / max(1, GRAPPLE_RECHARGE_TICKS)) if f.grapple_charges < max_g else 0.0),
                (f_label, f.break_cd > 0, f.break_cd, hs.f_cooldown_ticks, C["awaken_flame"], 0.0),
                (f"C药x{f.heal_charges}", f.heal_charges <= 0, 1 if f.heal_charges <= 0 else 0, 1, C["heal_jade"], 0.0),
                (v_label, not rage_full, 1 if not rage_full else 0, 1, C["awaken_flame"], 0.0),
            )
            bw = (w - 15) // 4
            for k, (lab, on_cd, cd, tot, col, fill_frac) in enumerate(badges):
                bx = x0 + (k * (bw + 5) if left else w - bw - k * (bw + 5))
                r = pygame.Rect(bx, 83, bw, 22)
                if lab.startswith("V") and f.awakened_ticks > 0:
                    pygame.draw.rect(out, C["vermilion"], r, border_radius=3)
                    self.text(out, f"觉醒{f.awakened_ticks // TICK_RATE + 1}s", 11, (252, 246, 236), r.center, "center", "ui", True)
                    continue
                pygame.draw.rect(out, (20, 22, 30) if on_cd else (34, 38, 50), r, border_radius=3)
                if lab.startswith("Q"):
                    if f.grapple_charges <= 0 and fill_frac > 0:
                        pygame.draw.rect(out, mix(col, (20, 22, 30), 0.52), (r.x, r.y, int(r.w * clamp(fill_frac)), r.h), border_radius=3)
                    elif on_cd and tot > 1:
                        pygame.draw.rect(out, mix(col, (20, 22, 30), 0.45), (r.x, r.y, int(r.w * (1 - clamp(cd / tot))), r.h), border_radius=3)
                    elif f.grapple_charges < max_g and fill_frac > 0:
                        pygame.draw.rect(out, col, (r.x, r.bottom - 3, int(r.w * clamp(fill_frac)), 3))
                elif on_cd and tot > 1:
                    pygame.draw.rect(out, mix(col, (20, 22, 30), 0.45), (r.x, r.y, int(r.w * (1 - clamp(cd / tot))), r.h), border_radius=3)
                pygame.draw.rect(out, (68, 72, 86) if on_cd else mix(col, (140, 146, 160), 0.35), r, 1, border_radius=3)
                if not on_cd:
                    pygame.draw.circle(out, col, (r.x + 7, r.y + 7), 2)
                self.text(out, lab, 11, C["ink_mid"] if on_cd else C["ink_dark"], r.center, "center", "ui", True)

        # Center timer seal + 6-floor indicator with lock icons!
        secs = max(0, math.ceil(arena.time_left_ticks / TICK_RATE))
        pygame.draw.circle(out, (16, 18, 26), (cx, 32), 24)
        pygame.draw.circle(out, C["ink_light"], (cx, 32), 24, 1)
        pygame.draw.circle(out, C["vermilion"], (cx, 32), 20, 2 if secs <= 10 else 1)
        self.text(out, f"{secs}", 23, C["red_parry"] if secs <= 10 else C["ink_dark"], (cx, 31), "center", "brush", True)
        if tel.game_mode == GameMode.SHOWDOWN_PVE:
            if tel.tower_mode:
                hdr_sub = f"无尽塔 第 {tel.tower_floor} 层 · {tel.showdown_boss_name}"
                if tel.tower_cleared_awaiting_exit:
                    hdr_sub += " (已破 · [E]拾宝登层)"
            else:
                hdr_sub = f"征神第 {tel.showdown_stage}/{tel.showdown_total_stages} 关 · {tel.showdown_boss_name}"
        elif tel.game_mode == GameMode.DOJO_TUTORIAL:
            hdr_sub = "武道试招 · 极速道场"
        else:
            hdr_sub = f"第 {arena.round_index} 回合 · BO3"
        self.text_outlined(out, hdr_sub, 12, C["ink_dark"], C["obsidian"], (cx, 64), "center", "ui", True)

        p1_fl, p2_fl = arena.fighters[0].floor, arena.fighters[1].floor
        if tel.tower_mode:
            prev_txt = "底层" if tel.tower_floor <= 1 else f"← F{tel.tower_floor - 1}"
            theme_name = FLOOR_LAYOUTS[p1_fl].short_tag
            crumb = f"{prev_txt}  |  第 {tel.tower_floor} 层 / ∞ ({theme_name})  |  F{tel.tower_floor + 1} →"
            cw_bar = max(258, get_font(11, "ui", True).size(crumb)[0] + 24)
            bar_r = pygame.Rect(cx - cw_bar // 2, 77, cw_bar, 21)
            pygame.draw.rect(out, (20, 22, 32, 232), bar_r, border_radius=4)
            pygame.draw.rect(out, C["ochre_gold"], bar_r, 1, border_radius=4)
            self.text(out, crumb, 11, C["blue_tier2"], bar_r.center, "center", "ui", True)
            if tel.tower_affix_label:
                af_txt = f"词缀: {tel.tower_affix_label}"
                aw = get_font(10, "ui", True).size(af_txt)[0] + 16
                ar = pygame.Rect(cx - aw // 2, 100, aw, 18)
                pygame.draw.rect(out, (92, 54, 18, 232) if tel.tower_is_milestone else (66, 24, 24, 224), ar, border_radius=3)
                pygame.draw.rect(out, C["ochre_gold"] if tel.tower_is_milestone else C["vermilion"], ar, 1, border_radius=3)
                self.text(out, af_txt, 10, (255, 236, 178) if tel.tower_is_milestone else (255, 214, 198), ar.center, "center", "ui", True)
        else:
            fw, fgap = (34, 2) if NUM_FLOORS >= 8 else (42, 3)
            fx0 = cx - (NUM_FLOORS * fw + (NUM_FLOORS - 1) * fgap) // 2
            for fid in range(NUM_FLOORS):
                fr = pygame.Rect(fx0 + fid * (fw + fgap), 77, fw, 20)
                is_p1 = fid == p1_fl
                locked = fid > arena.max_unlocked_floor
                if locked:
                    pygame.draw.rect(out, (20, 18, 22), fr, border_radius=3)
                    pygame.draw.rect(out, (86, 68, 56), fr, 1, border_radius=3)
                    self.text(out, f"{fid}锁", 10, (148, 120, 92), fr.center, "center", "ui", False)
                else:
                    pygame.draw.rect(out, C["vermilion"] if is_p1 else (20, 22, 30), fr, border_radius=3)
                    pygame.draw.rect(out, (238, 178, 134) if is_p1 else (76, 80, 94), fr, 1, border_radius=3)
                    self.text(out, FLOOR_LAYOUTS[fid].short_tag, 11, (252, 246, 236) if is_p1 else C["ink_mid"], fr.center, "center", "ui", is_p1)
                    if fid == p2_fl:
                        pygame.draw.circle(out, C["blue_tier2"] if is_p1 else C["red_parry"], (fr.right - 5, fr.y + 5), 3)
        if p1_fl != p2_fl:
            foe_fl_name = FLOOR_LAYOUTS[p2_fl].short_tag
            f_tip = f"首领在【{foe_fl_name}】层"
            fw_tip = get_font(11, "ui", True).size(f_tip)[0] + 20
            fp = pygame.Rect(cx - fw_tip // 2, 100, fw_tip, 20)
            pygame.draw.rect(out, (68, 22, 24, 228), fp, border_radius=3)
            pygame.draw.rect(out, C["red_parry"], fp, 1, border_radius=3)
            self.text(out, f_tip, 11, (255, 212, 198), fp.center, "center", "ui", True)

        if not (arena.round_over or arena.match_over):
            if tel.game_mode == GameMode.DOJO_TUTORIAL and tel.dojo_step_title:
                ban = pygame.Rect(cx - 285, 108, 570, 54)
                pygame.draw.rect(out, (16, 18, 26), ban, border_radius=4)
                pygame.draw.rect(out, C["ink_light"], ban, 1, border_radius=4)
                pygame.draw.line(out, C["vermilion"], (ban.x + 18, ban.y + 4), (ban.right - 18, ban.y + 4), 2)
                if tel.dojo_ai_mode_idx == 0:
                    self.text(out, "自由试招 · 木桩模式（AI 已关闭）", 14, C["heal_jade"], (ban.centerx, ban.y + 19), "center", "ui", True)
                    self.text(out, "下方栏可切换英雄/神兵/陪练 · 按 [G] 开关 AI · [T] 满怒满血测试 V 大招", 12, C["ink_mid"], (ban.centerx, ban.y + 39), "center", "ui")
                else:
                    self.text(out, f"{tel.dojo_step_title}   |   {tel.dojo_progress}", 14, C["ink_dark"], (ban.centerx, ban.y + 19), "center", "ui", True)
                    self.text(out, tel.dojo_step_hint, 12, C["ink_mid"], (ban.centerx, ban.y + 39), "center", "ui")
            elif tel.ready_ticks > 0:
                ban = pygame.Rect(cx - 142, 118, 284, 44)
                pygame.draw.rect(out, (16, 18, 26), ban, border_radius=4)
                pygame.draw.rect(out, C["vermilion"], ban, 1, border_radius=4)
                self.text(out, "比武开始 · 请接招", 24, C["ink_dark"], ban.center, "center", "brush", True)

        if tel.slow_motion:
            self.text_outlined(out, "慢放", 18, C["blue_focus"], C["obsidian"], (cx, 116), "center", "brush")
        if tel.spectator_mode:
            sy = 138 if tel.slow_motion else 116
            sw = get_font(13, "ui", True).size("观战模式 AI vs AI")[0] + 24
            srect = pygame.Rect(cx - sw // 2, sy - 11, sw, 22)
            pygame.draw.rect(out, (18, 20, 28), srect, border_radius=3)
            pygame.draw.rect(out, C["vermilion"], srect, 1, border_radius=3)
            self.text(out, "观战模式 AI vs AI", 13, (252, 194, 178), (cx, sy), "center", "ui", True)

        # Loud warning/pickup banner (e.g. consumable cap full!)
        if tel.tower_notice_msg and not arena.match_over:
            nw = min(view_w - 80, get_font(13, "ui", True).size(tel.tower_notice_msg)[0] + 28)
            nr = pygame.Rect(cx - nw // 2, WINDOW_HEIGHT - 74, nw, 28)
            pygame.draw.rect(out, (68, 22, 20, 238), nr, border_radius=4)
            pygame.draw.rect(out, C["ochre_gold"], nr, 1, border_radius=4)
            self.text(out, tel.tower_notice_msg, 13, (255, 228, 176), nr.center, "center", "ui", True)

        # Discreet bottom-left live input pill (hidden inside Dojo so the training bar owns bottom!)
        if not tel.spectator_mode and not arena.match_over and tel.game_mode != GameMode.DOJO_TUTORIAL:
            if tel.active_keys:
                act_txt = " ".join(tel.active_keys)
                tw = get_font(12, "ui", True).size(act_txt)[0]
                pb = pygame.Rect(14, WINDOW_HEIGHT - 32, tw + 20, 24)
                pygame.draw.rect(out, C["vermilion"], pb, border_radius=3)
                self.text(out, act_txt, 12, (252, 246, 236), pb.center, "center", "ui", True)
            else:
                hint = "WASD 走位 · 左/右键 平/纵击 · 双键/X/中键 振刀 · 空格 闪避 · Q+左键 飞索 · E 拾取 · Tab 背包 · 4 凝血丸 · 5 护甲粉 · F2/I 透视 · F11 全屏"
                self.text_outlined(out, hint, 11, (164, 158, 148), C["obsidian"], (16, WINDOW_HEIGHT - 20), "midleft", "ui", False)

    def _draw_bar_dir(self, out, rect, frac, color, left, trail=None) -> None:
        if left:
            self._hbar(out, rect, frac, color, trail=trail)
        else:
            tmp = pygame.Surface(rect.size, pygame.SRCALPHA)
            self._hbar(tmp, pygame.Rect(0, 0, rect.w, rect.h), frac, color, trail=trail)
            out.blit(pygame.transform.flip(tmp, True, False), rect.topleft)

    # ----------------------------------------------------------- Sliding F2 AI Drawer
    def _draw_ai_drawer(self, out: pygame.Surface, arena: ArenaSnapshot, tel: TelemetrySnapshot, x_left: int) -> None:
        dr = self._drawer_surf
        dr.fill((0, 0, 0, 0))
        pygame.draw.rect(dr, (14, 17, 24, 224), (0, 0, DRAWER_W, WINDOW_HEIGHT))
        pygame.draw.line(dr, C["vermilion"], (0, 0), (0, WINDOW_HEIGHT), 2)
        pygame.draw.line(dr, (72, 76, 90), (4, 0), (4, WINDOW_HEIGHT), 1)

        X = 14
        W = DRAWER_W - 26

        # Header
        self.text(dr, "AI 透视面板", 20, C["ink_dark"], (X, 13), "topleft", "brush", True)
        self.text(dr, "答辩调试视图", 11, C["ink_mid"], (X + 2, 38), "topleft", "ui")

        # AI mode + latency badge
        r = pygame.Rect(X, 60, W, 110)
        self._card(dr, r, accent=C["indigo"])
        chips = ((AIMode.RULE_FSM, "1 FSM"), (AIMode.CHEAT_0MS, "2 0ms作弊"), (AIMode.FAIR_200MS_PPO, "3 200ms PPO"))
        cx = r.x + 10
        for mode, lab in chips:
            w = get_font(12, "ui", True).size(lab)[0] + 14
            cr = pygame.Rect(cx, r.y + 8, w, 22)
            on = tel.ai_mode == mode
            if on:
                col = C["vermilion"] if mode == AIMode.CHEAT_0MS else C["indigo"]
                pygame.draw.rect(dr, col, cr, border_radius=3)
                self.text(dr, lab, 12, (252, 246, 236), cr.center, "center", "ui", True)
            else:
                pygame.draw.rect(dr, (40, 44, 56), cr, 1, border_radius=3)
                self.text(dr, lab, 12, C["ink_mid"], cr.center, "center", "ui", False)
            cx += w + 4
        ms = int(tel.effective_delay_ms)
        badge = pygame.Rect(r.x + 10, r.y + 38, r.w - 20, 48)
        pygame.draw.rect(dr, (18, 20, 28), badge, border_radius=3)
        pygame.draw.rect(dr, (68, 72, 86), badge, 1, border_radius=3)
        if ms <= 0:
            pulse = 0.5 + 0.5 * math.sin(self.frame * 0.18)
            pygame.draw.rect(dr, mix(C["vermilion"], (255, 110, 90), pulse * 0.4), (badge.x, badge.y, 5, badge.h), border_radius=2)
            self.text(dr, "0 ms", 30, C["red_parry"], (badge.x + 16, badge.centery), "midleft", "ui", True)
            self.text(dr, "读指令作弊", 13, C["red_parry"], (badge.right - 12, badge.centery), "midright", "ui", True)
        else:
            pygame.draw.rect(dr, C["indigo"], (badge.x, badge.y, 5, badge.h), border_radius=2)
            self.text(dr, f"{ms} ms", 30, C["ink_dark"], (badge.x + 16, badge.centery), "midleft", "ui", True)
            self.text(dr, "人类级反应延迟", 13, C["ink_mid"], (badge.right - 12, badge.centery), "midright", "ui", True)
        lbl_txt = wrap_cjk_text(tel.ai_label or "", 11, r.w - 24, "ui", 1)[0] if tel.ai_label else ""
        if tel.boss_counter_tag:
            lbl_txt = wrap_cjk_text(f"后台反制: {tel.boss_counter_tag}", 11, r.w - 24, "ui", 1)[0]
        self.text(dr, lbl_txt, 11, C["ink_mid"], (r.x + 12, r.bottom - 18), "topleft", "ui")

        # GRU / Cross-Stage Scouting
        r = pygame.Rect(X, 178, W, 150)
        show_scout = tel.boss_habit_rounds > 0 and not tel.deep_ai_active
        if show_scout:
            gru_title = f"跨关习战档案（已录 {tel.boss_habit_rounds} 关）"
            probs = list(tel.boss_habit_probs) + [0.0] * 4
            top = int(max(range(4), key=lambda k: probs[k]))
            gru_acc = C["vermilion"]
        elif tel.deep_ai_active:
            gru_title = "GRU 玩家流派实时识别"
            probs = list(tel.style_probs) + [0.0] * 4
            top = int(clamp(tel.detected_style_idx, 0, 3))
            gru_acc = C["p1_accent"]
        else:
            gru_title = "GRU 流派识别（PPO 时启用）"
            probs = list(tel.style_probs) + [0.0] * 4
            top = int(clamp(tel.detected_style_idx, 0, 3))
            gru_acc = C["ink_light"]
        self._card(dr, r, gru_title, gru_acc)
        for k in range(4):
            y = r.y + 34 + k * 27
            is_top = k == top
            if is_top:
                pygame.draw.rect(dr, (56, 30, 32), (r.x + 6, y - 3, r.w - 12, 25), border_radius=3)
                pygame.draw.polygon(dr, C["vermilion"], [(r.x + 12, y + 9), (r.x + 18, y + 3), (r.x + 24, y + 9), (r.x + 18, y + 15)])
            self.text(dr, STYLE_NAMES_CN[k], 12, C["ink_dark"] if is_top else C["ink_mid"], (r.x + 28, y + 9), "midleft", "ui", is_top)
            self._hbar(dr, pygame.Rect(r.x + 128, y + 4, 114, 10), probs[k], C["vermilion"] if is_top else C["ink_light"], border=(68, 72, 86))
            self.text(dr, f"{int(round(probs[k] * 100))}%", 12, C["ink_dark"], (r.right - 8, y + 9), "midright", "ui", True)

        # AI real-time strategy + cross-stage adaptation banner
        r = pygame.Rect(X, 336, W, 118)
        self._card(dr, r, "AI 实时策略 · 反制战术", C["indigo"])
        raw_tactic = tel.counter_tactic_label or "均衡立回观察"
        tactic = wrap_cjk_text(raw_tactic, 12, r.w - 38, "ui", 1)[0]
        tb = pygame.Rect(r.x + 10, r.y + 27, r.w - 20, 22)
        t_col = C["vermilion"] if ("0ms" in raw_tactic or "习战" in raw_tactic or "习得" in raw_tactic) else C["indigo"]
        pygame.draw.rect(dr, (18, 20, 28), tb, border_radius=3)
        pygame.draw.rect(dr, t_col, (tb.x, tb.y, 4, tb.h), border_radius=1)
        self.text(dr, tactic, 12, C["ink_dark"], (tb.x + 10, tb.centery), "midleft", "ui", True)
        has_adapt = bool(tel.boss_adapt_label and tel.boss_habit_rounds > 0 and not raw_tactic.startswith("习得("))
        if has_adapt:
            ad_txt = wrap_cjk_text(f"习战: {tel.boss_adapt_label}", 11, r.w - 24, "ui", 1)[0]
            self.text(dr, ad_txt, 11, (246, 148, 138), (r.x + 12, r.y + 53), "topleft", "ui", True)
            ay0 = r.y + 72
        else:
            ay0 = r.y + 60
        ap = sorted(tel.action_probs, key=lambda p: -p[1])[:2]
        palette = [C["indigo"], C["ink_light"]]
        for k in range(2):
            y = ay0 + k * 22
            if k < len(ap):
                lab, pv = ap[k]
                self.text(dr, str(lab), 12, C["ink_dark"], (r.x + 14, y + 7), "midleft", "ui", k == 0)
                self._hbar(dr, pygame.Rect(r.x + 114, y + 2, 128, 11), pv, palette[k], border=(68, 72, 86))
                self.text(dr, f"{int(round(pv * 100))}%", 12, C["ink_dark"], (r.right - 8, y + 7), "midright", "ui", True)
            else:
                self.text(dr, "等待决策…" if k == 0 else "—", 12, C["ink_mid"], (r.x + 14, y + 7), "midleft")
                self._hbar(dr, pygame.Rect(r.x + 114, y + 2, 128, 11), 0.0, C["ink_light"], border=(68, 72, 86))

        # DDA slider
        r = pygame.Rect(X, 462, W, 92)
        dda_title = "DDA 智能调难" if tel.deep_ai_active else "DDA 调难（PPO 时启用）"
        self._card(dr, r, dda_title, C["ochre_gold"] if tel.deep_ai_active else C["ink_light"])
        ob = pygame.Rect(r.right - 60, r.y + 6, 50, 20)
        pygame.draw.rect(dr, C["vermilion"] if tel.dda_enabled else (36, 40, 52), ob, border_radius=3)
        self.text(dr, "ON" if tel.dda_enabled else "OFF", 11, (252, 246, 236) if tel.dda_enabled else C["ink_mid"], ob.center, "center", "ui", True)
        track = pygame.Rect(r.x + 16, r.y + 44, r.w - 32, 10)
        for xi in range(track.w):
            t = xi / max(1, track.w - 1)
            col = mix(C["hp_green"], C["hp_red"], t) if tel.dda_enabled else mix(mix(C["hp_green"], C["hp_red"], t), (48, 52, 62), 0.72)
            pygame.draw.line(dr, col, (track.x + xi, track.y + 1), (track.x + xi, track.bottom - 2))
        pygame.draw.rect(dr, (112, 116, 128), track, 1, border_radius=5)
        mx = track.x + int(track.w * clamp(tel.dda_level))
        pygame.draw.polygon(dr, C["ink_dark"], [(mx, track.y - 2), (mx - 6, track.y - 11), (mx + 6, track.y - 11)])
        pygame.draw.circle(dr, (20, 24, 34), (mx, track.centery), 7)
        pygame.draw.circle(dr, C["ink_dark"], (mx, track.centery), 7, 2)
        self.text(dr, "新手喂招", 11, C["ink_mid"], (track.x, track.bottom + 6), "topleft", "ui", True)
        self.text(dr, "流派反制", 11, C["ink_mid"], (track.right, track.bottom + 6), "topright", "ui", True)
        self.text(dr, tel.dda_label or "", 12, C["ink_dark"], (r.centerx, track.bottom + 6), "midtop", "ui", True)

        # Status chips + FPS
        y = 562
        chips2 = (("F1 观战", tel.spectator_mode), ("F2 透视", tel.debug_overlay), ("F3 慢放", tel.slow_motion))
        cx = X
        cw_chip = (W - 8 - 64) // 3
        for lab, on in chips2:
            cr = pygame.Rect(cx, y, cw_chip, 24)
            pygame.draw.rect(dr, C["vermilion"] if on else (28, 32, 44), cr, border_radius=3)
            pygame.draw.rect(dr, (238, 178, 134) if on else (72, 76, 90), cr, 1, border_radius=3)
            self.text(dr, lab, 11, (252, 246, 236) if on else C["ink_mid"], cr.center, "center", "ui", on)
            cx += cw_chip + 4
        fps_r = pygame.Rect(cx, y, 60, 24)
        fcol = C["hp_green"] if tel.fps >= 55 else C["dodge_gold"] if tel.fps >= 40 else C["hp_red"]
        pygame.draw.rect(dr, (22, 26, 36), fps_r, border_radius=3)
        pygame.draw.rect(dr, fcol, fps_r, 1, border_radius=3)
        self.text(dr, f"{int(round(tel.fps))} FPS", 11, C["ink_dark"], fps_r.center, "center", "ui", True)

        # Hotkey legend
        r = pygame.Rect(X, 594, W, 114)
        self._card(dr, r, "答辩演示 · 热键", C["ink_mid"])
        yy = r.y + 28
        for ln in ("左键 白白蓝/蓝蓄  右键 红振  空格 蓄转闪", "Q+左键 飞索  C 凝血  F 拆火  V 觉醒"):
            self.text(dr, ln, 11, C["ink_mid"], (r.x + 12, yy), "topleft")
            yy += 17
        for ln in ("[1/2/3] 切AI  [F1] 观战  [F2] 收起透视", "[F3] 慢放  [F4] DDA  [R] 重开", "[ESC] 暂停  [M] 主页  [H] HTML战报"):
            self.text(dr, ln, 11, C["ink_dark"], (r.x + 12, yy + 3), "topleft", "ui", True)
            yy += 17

        out.blit(dr, (x_left, 0))

    # ----------------------------------------------------------- result overlay (centered on 1280x720!)
    def _draw_result_card(self, out: pygame.Surface, arena: ArenaSnapshot, tel: TelemetrySnapshot) -> None:
        match = arena.match_over
        winner = arena.match_winner if match else arena.round_winner
        # Anti-misclick victory settle banner before entering Souljade pick!
        if match and winner == 0 and tel.stage_clear_delay > 0:
            out.blit(self._dim_round_surf, (0, 0))
            ban = pygame.Rect(0, 0, 500, 148)
            ban.center = (WINDOW_WIDTH // 2, WINDOW_HEIGHT // 2)
            panel = pygame.Surface(ban.size, pygame.SRCALPHA)
            pygame.draw.rect(panel, (16, 18, 26, 236), panel.get_rect(), border_radius=6)
            pygame.draw.rect(panel, C["ochre_gold"], panel.get_rect(), 2, border_radius=6)
            out.blit(panel, ban.topleft)
            pygame.draw.line(out, C["vermilion"], (ban.x + 42, ban.y + 8), (ban.right - 42, ban.y + 8), 3)
            self.text(out, "破 关 斩 将 !", 48, C["blue_tier2"], (ban.centerx, ban.y + 52), "center", "brush", True)
            self.text(
                out,
                f"已击破 {tel.showdown_boss_name} · 即将进入魂玉选择（防误触保护）…",
                14, C["ink_dark"], (ban.centerx, ban.y + 100), "center", "ui", True,
            )
            frac = clamp(tel.stage_clear_delay / 96.0)
            self._hbar(out, pygame.Rect(ban.x + 70, ban.bottom - 24, ban.w - 140, 8), frac, C["ochre_gold"])
            return

        p1_lbl = tel.hero_name or get_hero_spec(arena.fighters[0].hero_id).name
        p2_lbl = tel.showdown_boss_name if (tel.game_mode == GameMode.SHOWDOWN_PVE and tel.showdown_boss_name) else get_hero_spec(arena.fighters[1].hero_id).name
        wname = "平局" if winner not in (0, 1) else (f"{p1_lbl} 胜" if winner == 0 else f"{p2_lbl} 胜")
        s0, s1 = arena.scores
        if not match:
            out.blit(self._dim_round_surf, (0, 0))
            card = pygame.Rect(0, 0, 440, 136)
            card.center = (WINDOW_WIDTH // 2, WINDOW_HEIGHT // 2)
            panel = pygame.Surface(card.size, pygame.SRCALPHA)
            pygame.draw.rect(panel, (14, 15, 18, 212), panel.get_rect(), border_radius=18)
            pygame.draw.rect(panel, (240, 242, 246, 150), panel.get_rect(), 1, border_radius=18)
            out.blit(panel, card.topleft)
            self.text(out, f"第 {arena.round_index} 回合 · {wname}", 34, (246, 246, 248), (card.centerx, card.y + 42), "center", "brush", True)
            self.text(out, f"BO3  {s0} : {s1}", 26, (212, 214, 220), (card.centerx, card.y + 92), "center", "ui", True)
            return

        # docs/ui-mockups/12-result.png — Full-bleed dusk art + feathered hero + monochrome `胜/败`!
        bg_path = resolve_project_path("assets/images/menu_bg.jpg")
        if not hasattr(self, "_result_bg"):
            if bg_path.is_file():
                try:
                    raw_bg = pygame.image.load(str(bg_path))
                    raw_bg = pygame.transform.smoothscale(raw_bg, (WINDOW_WIDTH, WINDOW_HEIGHT))
                    self._result_bg = raw_bg.convert() if pygame.display.get_surface() is not None else raw_bg
                except pygame.error:
                    self._result_bg = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT))
                    self._result_bg.fill((12, 13, 16))
            else:
                self._result_bg = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT))
                self._result_bg.fill((12, 13, 16))
            shade = pygame.Surface((760, WINDOW_HEIGHT), pygame.SRCALPHA)
            for xx in range(760):
                t = 1.0 - xx / 760.0
                pygame.draw.line(shade, (8, 9, 12, int(205 * (t ** 1.35))), (xx, 0), (xx, WINDOW_HEIGHT))
            self._result_bg.blit(shade, (0, 0))
        out.blit(self._result_bg, (0, 0))
        hero_show = arena.fighters[0].hero_id if winner != 1 else arena.fighters[1].hero_id
        feathered = get_feathered_hero(hero_show, side="right", height=720, alpha=238)
        out.blit(feathered, (WINDOW_WIDTH - feathered.get_width() + 54, 0))

        # Left vertical tag ("论剑" / "征神" / "试招")
        tag_chars = "论剑" if tel.game_mode == GameMode.DUEL_1V1 else ("无尽" if tel.tower_mode else "征神")
        for ci, ch in enumerate(tag_chars):
            self.text(out, ch, 18, (206, 208, 214), (48, 134 + ci * 28), "center", "brush", False)

        # Monumental `胜` / `败` / `平`
        big_char = "胜" if winner == 0 else ("败" if winner == 1 else "平")
        self.text_outlined(out, big_char, 152, (248, 248, 250), (8, 9, 12), (108, 158), "topleft", "brush", True)
        pygame.draw.line(out, (246, 246, 248), (112, 344), (266, 344), 3)
        self.text(out, p1_lbl if winner == 0 else p2_lbl, 38, (244, 244, 248), (112, 372), "topleft", "brush", True)

        if tel.tower_mode:
            score_lbl = f"第 {tel.tower_floor} 层"
            restart_lbl = "再来一局" if winner != 0 else "下一层"
        elif tel.game_mode == GameMode.SHOWDOWN_PVE:
            score_lbl = f"第 {tel.showdown_stage}/{tel.showdown_total_stages} 关"
            restart_lbl = "再来一局"
        elif tel.game_mode == GameMode.DOJO_TUTORIAL:
            score_lbl = "道场通关"
            restart_lbl = "再练一遍"
        else:
            score_lbl = f"BO3   {s0} : {s1}"
            restart_lbl = "再来一局"
        self.text(out, score_lbl, 28, (238, 238, 242), (112, 434), "topleft", "ui", True)

        rv = tel.latest_review
        if tel.coach_status == "ready" and rv is not None and rv.title:
            self.text(out, rv.title, 15, (186, 188, 196), (112, 488), "topleft", "ui")

        # White pill primary CTA (`RESULT_CARD_RESTART_BTN` = (108, 566, 236, 56))
        rad = RESULT_CARD_RESTART_BTN.h // 2
        pygame.draw.rect(out, (214, 216, 222), RESULT_CARD_RESTART_BTN, border_radius=rad)
        pygame.draw.rect(out, (255, 255, 255), RESULT_CARD_RESTART_BTN, 1, border_radius=rad)
        self.text(out, restart_lbl, 22, (16, 18, 22), (RESULT_CARD_RESTART_BTN.centerx - 16, RESULT_CARD_RESTART_BTN.centery), "center", "ui", True)
        rk = pygame.Rect(RESULT_CARD_RESTART_BTN.right - 44, RESULT_CARD_RESTART_BTN.centery - 13, 26, 26)
        pygame.draw.rect(out, (44, 46, 52), rk, 1, border_radius=6)
        self.text(out, "R", 14, (16, 18, 22), rk.center, "center", "ui", True)

        # Clean monochrome secondary links (`RESULT_CARD_REPORT_BTN`, `RESULT_CARD_MENU_BTN`)
        self.text(out, "复盘", 18, (216, 218, 224), RESULT_CARD_REPORT_BTN.center, "center", "ui")
        self.text(out, "返回主页", 18, (216, 218, 224), RESULT_CARD_MENU_BTN.center, "center", "ui")
