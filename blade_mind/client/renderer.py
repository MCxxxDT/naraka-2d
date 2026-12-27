"""Light Xuan-paper & ink-wash renderer for BLADE-MIND (1280x720, pure view layer).

Consumes ONLY ``ArenaSnapshot`` + ``list[CombatEvent]`` + ``TelemetrySnapshot``.
Contains zero simulation logic: every effect is derived from snapshot fields and events.
Supports spacious 6-floor world canvases with smooth follow camera, corner minimap,
Blade Shrines, true bamboo stealth concealment, CJK kinsoku wrapping, and cached surfaces.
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
from typing import Deque, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pygame

from blade_mind.client.input_handler import (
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
    BLADE_SHRINE_RADIUS,
    BLUE_1,
    BLUE_2,
    BREAK_COOLDOWN_TICKS,
    BREAK_RADIUS,
    CHARGE_TIER1_TICKS,
    CHARGE_TIER2_TICKS,
    COLOR_PALETTE,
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

C = COLOR_PALETTE
Color = Tuple[int, int, int]
TAU = math.tau
Point = Tuple[float, float]

# Padding around each floor's playable bounds inside its cached world canvas
WORLD_PAD: int = 180
WORLD_TOP_EXTRA: int = 60  # extra north space for roofs/scrolls/title plaques

# ---------------------------------------------------------------------------
# Fonts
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
    """Locate a CJK-capable system font (Microsoft YaHei / SimHei / KaiTi / FangSong / Noto)."""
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
    """Cached CJK font; automatically invalidates stale handles if pygame.font was re-initialized."""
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
    """CJK-aware line wrapping with kinsoku punctuation rules and unbroken number/ASCII runs."""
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
        # Keep closing punctuation glued to previous line (kinsoku start)
        if tok in _KINSOKU_START:
            lines.append(cur + tok)
            cur = ""
            continue
        # Keep opening punctuation attached to next line (kinsoku end)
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
# Textures, pillars, architectural layers & cached world canvases
# ---------------------------------------------------------------------------
_bg_cache: Dict[str, pygame.Surface] = {}


def _paper_texture(w: int, h: int, base: Color, seed: int) -> pygame.Surface:
    rng = np.random.default_rng(seed)
    grain = rng.normal(0.0, 2.0, (w, h))
    low_small = rng.normal(0.0, 1.0, (max(2, w // 24 + 2), max(2, h // 24 + 2)))
    low_surf = pygame.surfarray.make_surface(np.clip(128 + low_small * 40, 0, 255).astype(np.uint8)[:, :, None].repeat(3, 2))
    low = pygame.transform.smoothscale(low_surf, (w, h))
    low_arr = (pygame.surfarray.array3d(low)[:, :, 0].astype(np.float64) - 128.0) / 40.0
    lum = grain + low_arr * 2.4
    arr = np.empty((w, h, 3), dtype=np.float64)
    for ch in range(3):
        arr[:, :, ch] = base[ch] + lum
    surf = pygame.surfarray.make_surface(np.clip(arr, 0, 255).astype(np.uint8))
    fib = pygame.Surface((w, h), pygame.SRCALPHA)
    r = random.Random(seed)
    for _ in range(int(w * h / 2200)):
        x, y = r.uniform(0, w), r.uniform(0, h)
        a = r.uniform(0, TAU)
        ln = r.uniform(6, 26)
        col = (150, 135, 110, r.randint(10, 24)) if r.random() < 0.7 else (255, 252, 242, r.randint(16, 36))
        pygame.draw.line(fib, col, (x, y), pol(x, y, a, ln), 1)
    surf.blit(fib, (0, 0))
    return surf.convert() if pygame.display.get_surface() is not None else surf


def _mountain_layer(w: int, h: int, seed: int, base_y: float, amp: float, color: Color, alpha: int, flip: bool = False) -> pygame.Surface:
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
    if kind != "stone":
        return _make_floor_pillar_sprite(radius, kind)
    s = int(radius * 2 + 60)
    spr = pygame.Surface((s, s), pygame.SRCALPHA)
    c = s // 2
    shadow = pygame.Surface((s, s), pygame.SRCALPHA)
    pygame.draw.ellipse(shadow, (30, 26, 22, 120), (c - radius + 8, c - radius * 0.7 + 12, radius * 2, radius * 1.7))
    spr.blit(soft_blur(shadow, 4), (0, 0))
    pygame.draw.circle(spr, C["pillar_rim"], (c, c), int(radius) + 2)
    pygame.draw.circle(spr, C["pillar_fill"], (c, c), int(radius))
    pygame.draw.circle(spr, mix(C["pillar_fill"], C["paper_bg"], 0.35), (c - 4, c - 5), int(radius * 0.62))
    pygame.draw.circle(spr, mix(C["pillar_fill"], C["ink_dark"], 0.4), (c, c), int(radius * 0.8), 2)
    pygame.draw.circle(spr, C["pillar_rim"], (c, c), int(radius * 0.34), 2)
    r = random.Random(int(radius * 7))
    for _ in range(10):
        a = r.uniform(0, TAU)
        pygame.draw.line(spr, (*C["ink_dark"], 70), pol(c, c, a, radius * 0.45), pol(c, c, a + 0.2, radius * 0.9), 1)
    return spr


def _make_floor_pillar_sprite(radius: float, kind: str) -> pygame.Surface:
    """Red-lacquer hall column (1F/2F/3F) or carved stone-lion pillar (5F)."""
    s = int(radius * 2 + 60)
    spr = pygame.Surface((s, s), pygame.SRCALPHA)
    c = s // 2
    shadow = pygame.Surface((s, s), pygame.SRCALPHA)
    pygame.draw.ellipse(shadow, (30, 26, 22, 120), (c - radius + 8, c - radius * 0.7 + 12, radius * 2, radius * 1.7))
    spr.blit(soft_blur(shadow, 4), (0, 0))
    if kind == "lacquer":
        fill, rim = (150, 44, 38), (70, 22, 20)
    else:  # lion
        fill, rim = (196, 196, 192), (92, 92, 90)
    pygame.draw.circle(spr, rim, (c, c), int(radius) + 2)
    pygame.draw.circle(spr, fill, (c, c), int(radius))
    pygame.draw.circle(spr, mix(fill, (255, 255, 255), 0.35), (c - 4, c - 5), int(radius * 0.58))
    pygame.draw.circle(spr, rim, (c, c), int(radius * 0.8), 2)
    if kind == "lacquer":
        pygame.draw.circle(spr, (214, 168, 74), (c, c), int(radius * 0.34), 2)
        pygame.draw.circle(spr, (214, 168, 74), (c, c), 3)
    else:
        for k in range(10):
            a = TAU * k / 10
            px, py = pol(c, c, a, radius * 0.62)
            pygame.draw.circle(spr, mix(fill, rim, 0.35), (int(px), int(py)), int(radius * 0.2))
        pygame.draw.circle(spr, mix(fill, (255, 255, 255), 0.2), (c, c), int(radius * 0.42))
        pygame.draw.circle(spr, rim, (c - 4, c - 2), 2)
        pygame.draw.circle(spr, rim, (c + 4, c - 2), 2)
        pygame.draw.line(spr, rim, (c - 4, c + 5), (c + 4, c + 5), 2)
        pygame.draw.circle(spr, rim, (c, c), int(radius * 0.42), 1)
    return spr


def _get_panel_bg() -> pygame.Surface:
    pb = _bg_cache.get("panel")
    if pb is None:
        pb = _paper_texture(PANEL_WIDTH, WINDOW_HEIGHT, C["paper_panel"], 23).copy()
        edge = pygame.Surface((26, WINDOW_HEIGHT), pygame.SRCALPHA)
        for x in range(26):
            pygame.draw.line(edge, (60, 50, 40, int(48 * (1 - x / 26) ** 2)), (x, 0), (x, WINDOW_HEIGHT))
        pb.blit(edge, (0, 0))
        pygame.draw.line(pb, C["ink_dark"], (0, 0), (0, WINDOW_HEIGHT), 3)
        pygame.draw.line(pb, C["ink_light"], (5, 0), (5, WINDOW_HEIGHT), 1)
        _bg_cache["panel"] = pb
    return pb


def _shadow(surf: pygame.Surface, rect: pygame.Rect, off: Tuple[int, int] = (7, 10), alpha: int = 90, radius: int = 6) -> None:
    sh = pygame.Surface((rect.w + 40, rect.h + 40), pygame.SRCALPHA)
    pygame.draw.rect(sh, (28, 22, 16, alpha), (20, 20, rect.w, rect.h), border_radius=radius)
    sh = soft_blur(sh, 4)
    surf.blit(sh, (rect.x - 20 + off[0], rect.y - 20 + off[1]))


def _paint_planks(surf, rect: pygame.Rect, base: Color, dark: Color, seed: int, plank: int = 24) -> None:
    r = random.Random(seed)
    pygame.draw.rect(surf, base, rect)
    y = rect.y
    while y < rect.bottom:
        h = min(plank, rect.bottom - y)
        shade = mix(base, dark, r.uniform(0.0, 0.22))
        pygame.draw.rect(surf, shade, (rect.x, y, rect.w, h))
        pygame.draw.line(surf, mix(base, dark, 0.7), (rect.x, y), (rect.right, y), 1)
        jx = rect.x + r.randint(40, 220)
        while jx < rect.right:
            pygame.draw.line(surf, mix(base, dark, 0.65), (jx, y), (jx, y + h), 1)
            jx += r.randint(180, 330)
        if h > 6:
            for _ in range(5):
                gx = r.randint(rect.x, rect.right - 40)
                gy = y + r.randint(3, h - 3)
                pygame.draw.line(surf, mix(base, dark, 0.35), (gx, gy), (gx + r.randint(20, 80), gy), 1)
        y += plank


def _paint_tiles(surf, rect: pygame.Rect, c1: Color, c2: Color, line: Color, tile: int = 44) -> None:
    for iy, y in enumerate(range(rect.y, rect.bottom, tile)):
        for ix, x in enumerate(range(rect.x, rect.right, tile)):
            r = pygame.Rect(x, y, min(tile, rect.right - x), min(tile, rect.bottom - y))
            pygame.draw.rect(surf, c1 if (ix + iy) % 2 == 0 else c2, r)
            pygame.draw.rect(surf, line, r, 1)
            if (ix + iy) % 3 == 0 and r.w == tile and r.h == tile:
                pygame.draw.circle(surf, mix(line, c1, 0.5), r.center, 6, 1)


def _paint_beam_border(surf, rect: pygame.Rect, width: int = 12, tone: Color = (86, 62, 44)) -> None:
    outer = rect.inflate(width * 2, width * 2)
    pygame.draw.rect(surf, tone, outer, width, border_radius=4)
    pygame.draw.rect(surf, mix(tone, (0, 0, 0), 0.35), outer, 2, border_radius=4)
    pygame.draw.rect(surf, mix(tone, (255, 240, 200), 0.25), rect.inflate(2, 2), 1)


def _lbl(surf, s: str, size: int, color: Color, pos, anchor: str = "center", kind: str = "brush") -> None:
    img = get_font(size, kind, True).render(s, True, color)
    r = img.get_rect()
    setattr(r, anchor, (int(pos[0]), int(pos[1])))
    surf.blit(img, r)


def _paint_wall_rect(surf, rect: pygame.Rect, label: str, kind: str) -> None:
    _shadow(surf, rect, (4, 6), 100, 3)
    if kind == "facade":
        pygame.draw.rect(surf, C["wall_fill"], rect, border_radius=3)
        for k in range(rect.x + 6, rect.right - 4, 14):
            pygame.draw.line(surf, mix(C["wall_fill"], C["wall_rim"], 0.5), (k, rect.y + 2), (k, rect.bottom - 3), 1)
        pygame.draw.rect(surf, C["wall_rim"], rect, 2, border_radius=3)
    elif kind == "screen":
        pygame.draw.rect(surf, (232, 224, 202), rect, border_radius=3)
        n = max(2, rect.w // 36)
        for k in range(1, n):
            x = rect.x + rect.w * k // n
            pygame.draw.line(surf, (150, 130, 100), (x, rect.y + 1), (x, rect.bottom - 2), 1)
        r = random.Random(int(rect.x))
        for k in range(5):
            bx = rect.x + 10 + k * rect.w / 5
            pygame.draw.polygon(
                surf, (110, 112, 112),
                [(bx, rect.bottom - 4), (bx + 16, rect.y + 6 + r.randint(0, 6)), (bx + 32, rect.bottom - 4)],
            )
        pygame.draw.rect(surf, C["wall_rim"], rect, 3, border_radius=3)
    elif kind == "lattice":
        pygame.draw.rect(surf, mix(C["wall_fill"], (230, 200, 150), 0.25), rect, border_radius=3)
        for k in range(rect.x + 6, rect.right, 10):
            pygame.draw.line(surf, C["wall_rim"], (k, rect.y), (k, rect.bottom), 1)
        for k in range(rect.y + 5, rect.bottom, 8):
            pygame.draw.line(surf, C["wall_rim"], (rect.x, k), (rect.right, k), 1)
        pygame.draw.rect(surf, C["wall_rim"], rect, 3, border_radius=3)
    elif kind == "parapet":
        pygame.draw.rect(surf, (140, 132, 122), rect, border_radius=3)
        for k in range(rect.x + 10, rect.right - 6, 22):
            pygame.draw.line(surf, (96, 90, 82), (k, rect.y + 2), (k, rect.bottom - 2), 2)
        pygame.draw.rect(surf, (68, 62, 56), rect, 3, border_radius=3)
    else:  # long table
        pygame.draw.rect(surf, (148, 104, 66), rect, border_radius=4)
        pygame.draw.rect(surf, (176, 130, 86), rect.inflate(-6, -6), border_radius=3)
        pygame.draw.rect(surf, (74, 50, 32), rect, 2, border_radius=4)
        for k in range(3):
            cx = rect.x + 22 + k * (rect.w - 44) // 2
            pygame.draw.circle(surf, (236, 232, 222), (cx, rect.centery), 5)
            pygame.draw.circle(surf, (60, 60, 60), (cx, rect.centery), 5, 1)
    _lbl(surf, label, 11, (246, 238, 220), rect.center, "center", "ui")


def _clouds(surf, rect_area: pygame.Rect, n: int, seed: int, alpha: int = 120) -> None:
    layer = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
    r = random.Random(seed)
    for _ in range(n):
        cx = r.randint(rect_area.x, max(rect_area.x + 1, rect_area.right))
        cy = r.randint(rect_area.y, max(rect_area.y + 1, rect_area.bottom))
        for _k in range(4):
            ex = cx + r.randint(-70, 70)
            ey = cy + r.randint(-16, 16)
            pygame.draw.ellipse(layer, (255, 255, 255, alpha), (ex - r.randint(45, 95), ey - r.randint(12, 28), r.randint(90, 190), r.randint(28, 56)))
    surf.blit(soft_blur(layer, 3), (0, 0))


@dataclass
class _FloorWorldCanvas:
    surface: pygame.Surface
    ox: int  # world_x + ox == canvas_x
    oy: int  # world_y + oy == canvas_y
    bamboo_overlay: Optional[pygame.Surface] = None


_floor_canvas_cache: Dict[int, _FloorWorldCanvas] = {}


def _build_bamboo_overlay(layout: FloorLayout, cw: int, ch: int, ox: int, oy: int) -> Optional[pygame.Surface]:
    if not layout.bamboos:
        return None
    surf = pygame.Surface((cw, ch), pygame.SRCALPHA)
    r = random.Random(77 + layout.floor_id * 17)
    for b in layout.bamboos:
        bx, by = b.x + ox, b.y + oy
        pygame.draw.circle(surf, (*C["bamboo_fill"], 52), (int(bx), int(by)), int(b.radius))
        pygame.draw.circle(surf, (*C["bamboo_rim"], 125), (int(bx), int(by)), int(b.radius), 2)
        for _ in range(28):
            a = r.uniform(0, TAU)
            d = b.radius * math.sqrt(r.uniform(0, 1)) * 0.94
            sx, sy = bx + math.cos(a) * d, by + math.sin(a) * d
            h = r.uniform(26, 48)
            col = (*mix(C["bamboo_fill"], C["bamboo_rim"], r.uniform(0, 1)), r.randint(125, 178))
            pygame.draw.line(surf, col, (sx, sy + h * 0.5), (sx + r.uniform(-3, 3), sy - h * 0.5), 3)
            for j in range(1, 3):
                ny = sy - h * 0.5 + h * j / 3
                pygame.draw.line(surf, (*C["bamboo_rim"], 190), (sx - 3, ny), (sx + 3, ny), 1)
            for _l in range(3):
                la = r.uniform(-2.8, -0.3)
                lx, ly = sx + math.cos(la) * 16, sy - h * 0.5 + math.sin(la) * 12
                pygame.draw.line(surf, (*C["bamboo_fill"], 165), (sx, sy - h * 0.5), (lx, ly), 2)
        _lbl(surf, "竹林·隐匿", 12, C["bamboo_rim"], (bx, by + b.radius + 12), "center", "ui")
    return surf


def _build_floor_canvas(floor: int) -> _FloorWorldCanvas:
    layout = get_floor_layout(floor)
    fx, fy, fw, fh = get_floor_world_rect(floor)
    cw = int(math.ceil(fw + WORLD_PAD * 2))
    ch = int(math.ceil(fh + WORLD_PAD * 2 + WORLD_TOP_EXTRA))
    ox = int(round(WORLD_PAD - fx))
    oy = int(round(WORLD_PAD + WORLD_TOP_EXTRA - fy))

    surf = _paper_texture(cw, ch, C["paper_bg"], 11 + floor * 13).copy()
    for i, (base, amp, col, al) in enumerate(
        [(120, 150, (150, 148, 142), 105), (190, 110, (120, 118, 114), 95), (255, 85, (90, 90, 90), 80)]
    ):
        surf.blit(_mountain_layer(cw, ch, 31 + floor * 5 + i, base, amp, col, al), (0, 0))
    for i, (base, amp, col, al) in enumerate([(140, 110, (140, 138, 132), 95), (210, 85, (100, 100, 100), 75)]):
        surf.blit(_mountain_layer(cw, ch, 71 + floor * 5 + i, base, amp, col, al, flip=True), (0, 0))

    if floor > 0:
        tint = pygame.Surface((cw, ch), pygame.SRCALPHA)
        tint.fill((*layout.theme_tint, 65))
        surf.blit(tint, (0, 0))

    def to_c(wx: float, wy: float) -> Tuple[int, int]:
        return (int(round(wx + ox)), int(round(wy + oy)))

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
        else:
            _paint_terrace_world(surf, layout, rect, ox, oy)

    # Red seal stamp placed cleanly outside bottom-right arena edge
    rx, ry = to_c(fx + fw - 44, fy + fh - 44)
    seal = pygame.Surface((42, 42), pygame.SRCALPHA)
    pygame.draw.rect(seal, (*C["red_parry"], 205), (0, 0, 42, 42), border_radius=5)
    pygame.draw.rect(seal, (*C["paper_card"], 195), (4, 4, 34, 34), 2, border_radius=3)
    glyph = get_font(24, "brush", True).render("武", True, C["paper_card"])
    seal.blit(glyph, glyph.get_rect(center=(21, 22)))
    surf.blit(seal, (rx - 21, ry - 21))

    bamboo = _build_bamboo_overlay(layout, cw, ch, ox, oy)
    return _FloorWorldCanvas(surface=surf, ox=ox, oy=oy, bamboo_overlay=bamboo)


def _paint_courtyard_world(surf: pygame.Surface, layout: FloorLayout, ox: int, oy: int) -> None:
    cw, ch = surf.get_size()
    cx, cy = int(ARENA_CENTER[0] + ox), int(ARENA_CENTER[1] + oy)
    R = int(ARENA_RADIUS)

    disc = pygame.Surface((cw, ch), pygame.SRCALPHA)
    pygame.draw.circle(disc, (*C["paper_card"], 234), (cx, cy), R)
    for k in range(16):
        t = k / 15
        pygame.draw.circle(disc, (*C["ink_wash"], int(15 * t)), (cx, cy), int(R - 48 * (1 - t)), 18)
    surf.blit(disc, (0, 0))

    # Scaled inner geometric floor markings for spacious courtyard
    deco = pygame.Surface((cw, ch), pygame.SRCALPHA)
    oct_pts = [pol(cx, cy, TAU * i / 8 + math.pi / 8, int(R * 0.72)) for i in range(8)]
    pygame.draw.polygon(deco, (*C["ink_light"], 88), oct_pts, 2)
    oct_pts2 = [pol(cx, cy, TAU * i / 8, int(R * 0.34)) for i in range(8)]
    pygame.draw.polygon(deco, (*C["ink_light"], 68), oct_pts2, 1)
    pygame.draw.circle(deco, (*C["ink_light"], 72), (cx, cy), int(R * 0.90), 1)
    pygame.draw.circle(deco, (*C["ink_light"], 62), (cx, cy), 90, 1)
    for i in range(8):
        a = TAU * i / 8 + math.pi / 8
        pygame.draw.line(deco, (*C["ink_light"], 38), pol(cx, cy, a, 92), pol(cx, cy, a, R * 0.72), 1)
    for sx, sy in (layout.spawn_p0, layout.spawn_p1):
        pygame.draw.circle(deco, (*C["ink_mid"], 70), (int(sx + ox), int(sy + oy)), 32, 1)
        pygame.draw.circle(deco, (*C["ink_mid"], 70), (int(sx + ox), int(sy + oy)), 4)
    surf.blit(deco, (0, 0))

    # Dry-brush enso perimeter
    ring = pygame.Surface((cw, ch), pygame.SRCALPHA)
    rr = random.Random(5)
    for pas in range(4):
        jitter = rr.uniform(-2.0, 2.0)
        start = rr.uniform(0, TAU)
        span = TAU * (0.97 if pas == 0 else rr.uniform(0.7, 0.95))
        steps = 260
        prev = None
        for i in range(steps + 1):
            u = i / steps
            a = start + span * u
            rad = R + jitter + math.sin(a * 5 + pas) * 1.6
            w = max(1, int((7.0 - pas * 1.4) * (1.0 - 0.85 * u ** 3) * (0.8 + 0.2 * math.sin(a * 9))))
            alpha = int((168 - pas * 28) * (1.0 - 0.7 * u))
            p = pol(cx, cy, a, rad)
            if prev is not None:
                pygame.draw.line(ring, (*C["ink_dark"], max(20, alpha)), prev, p, w)
            prev = p
    for _ in range(90):
        a = rr.uniform(0, TAU)
        p = pol(cx, cy, a, R + rr.uniform(-10, 14))
        pygame.draw.circle(ring, (*C["ink_dark"], rr.randint(40, 110)), (int(p[0]), int(p[1])), rr.randint(1, 2))
    surf.blit(ring, (0, 0))

    # Sunset Pavilion silhouette above the grand gate at (480, -126)
    gx, gy = int(480 + ox), int(-126 + oy)
    _shadow(surf, pygame.Rect(gx - 180, gy - 58, 360, 58), (6, 10), 80)
    body = pygame.Rect(gx - 162, gy - 30, 324, 34)
    pygame.draw.rect(surf, (112, 92, 74), body)
    for k in range(7):
        x = gx - 150 + k * 48
        pygame.draw.rect(surf, (150, 38, 34), (x, gy - 28, 8, 32))
    pygame.draw.rect(surf, C["wall_rim"], body, 2)
    roof = [(gx - 188, gy - 26), (gx - 150, gy - 62), (gx + 150, gy - 62), (gx + 188, gy - 26), (gx + 162, gy - 30), (gx - 162, gy - 30)]
    pygame.draw.polygon(surf, (52, 50, 54), roof)
    for k in range(10):
        x = gx - 140 + k * 29
        pygame.draw.line(surf, (86, 84, 90), (x, gy - 60), (x - 12, gy - 30), 1)
    pygame.draw.polygon(surf, C["ink_dark"], roof, 2)
    _lbl(surf, "落日阁", 22, (232, 190, 96), (gx, gy - 45), "center", "brush")

    for w in layout.walls:
        _paint_wall_rect(surf, pygame.Rect(int(w.x + ox), int(w.y + oy), int(w.w), int(w.h)), w.label, "facade")
    gate = pygame.Rect(gx - 34, gy - 12, 68, 34)
    pygame.draw.rect(surf, (122, 34, 30), gate, border_radius=3)
    pygame.draw.line(surf, (210, 160, 70), (gx, gate.y), (gx, gate.bottom), 2)
    for dx in (-16, 16):
        pygame.draw.circle(surf, (214, 168, 74), (gx + dx, gate.centery), 3)
    pygame.draw.rect(surf, C["ink_dark"], gate, 2, border_radius=3)
    # Stepping stones leading south toward courtyard center
    for k in range(10):
        pygame.draw.ellipse(surf, (172, 166, 154), (gx + (k % 2) * 10 - 19, gy + 36 + k * 30, 32, 18))


def _paint_hall_world(surf: pygame.Surface, layout: FloorLayout, rect: pygame.Rect, ox: int, oy: int) -> None:
    _shadow(surf, rect.inflate(24, 24), (8, 12), 110)
    _paint_planks(surf, rect, (188, 150, 108), (128, 92, 60), 7, 26)
    carpet = pygame.Rect(rect.centerx - 54, rect.y + 8, 108, rect.h - 16)
    s = pygame.Surface(carpet.size, pygame.SRCALPHA)
    s.fill((96, 34, 34, 68))
    surf.blit(s, carpet)
    pygame.draw.rect(surf, (150, 70, 60), carpet, 2)
    _paint_beam_border(surf, rect, 14)
    door = pygame.Rect(int(480 + ox) - 46, rect.bottom + 2, 92, 16)
    pygame.draw.rect(surf, (120, 34, 30), door, border_radius=3)
    pygame.draw.rect(surf, (214, 168, 74), door, 2, border_radius=3)
    for w in layout.walls:
        _paint_wall_rect(surf, pygame.Rect(int(w.x + ox), int(w.y + oy), int(w.w), int(w.h)), w.label, "screen" if "屏风" in w.label else "lattice")
    for k in range(4):
        sx = rect.x + 120 + k * 260
        pygame.draw.rect(surf, (236, 226, 200), (sx, rect.y - 26, 26, 34))
        pygame.draw.rect(surf, C["ink_dark"], (sx, rect.y - 26, 26, 34), 1)
        pygame.draw.line(surf, C["ink_mid"], (sx + 6, rect.y - 16), (sx + 19, rect.y - 4), 2)


def _paint_gallery_world(surf: pygame.Surface, layout: FloorLayout, rect: pygame.Rect, ox: int, oy: int) -> None:
    _shadow(surf, rect.inflate(24, 24), (8, 12), 110)
    _paint_tiles(surf, rect, (218, 212, 198), (206, 199, 184), (160, 150, 132), 44)
    pygame.draw.rect(surf, (150, 122, 84), rect.inflate(-24, -24), 3)
    _paint_beam_border(surf, rect, 14, (92, 58, 42))
    win = pygame.Rect(int(480 + ox) - 48, rect.bottom + 1, 96, 15)
    pygame.draw.rect(surf, (178, 204, 214), win)
    for k in range(win.x + 12, win.right, 12):
        pygame.draw.line(surf, (92, 58, 42), (k, win.y), (k, win.bottom), 2)
    pygame.draw.rect(surf, (92, 58, 42), win, 2)
    for w in layout.walls:
        _paint_wall_rect(surf, pygame.Rect(int(w.x + ox), int(w.y + oy), int(w.w), int(w.h)), w.label, "table")
    for k in range(6):
        pygame.draw.rect(surf, (120, 88, 60), (rect.x + 90 + k * 145, rect.y - 24, 88, 22), border_radius=3)
        pygame.draw.rect(surf, (74, 50, 32), (rect.x + 90 + k * 145, rect.y - 24, 88, 22), 2, border_radius=3)
        pygame.draw.circle(surf, (214, 168, 74), (rect.x + 134 + k * 145, rect.y - 13), 5, 1)


def _paint_corridor_world(surf: pygame.Surface, layout: FloorLayout, rect: pygame.Rect, ox: int, oy: int) -> None:
    mist = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
    mist.fill((214, 228, 224, 90))
    surf.blit(mist, (0, 0))
    _clouds(surf, pygame.Rect(40, 40, surf.get_width() - 80, surf.get_height() - 80), 10, 17, 105)
    _shadow(surf, rect.inflate(24, 24), (8, 12), 110)
    _paint_tiles(surf, rect, (206, 218, 214), (192, 206, 202), (128, 152, 146), 46)
    # Long axial ink carpet echoing the corridor lane
    lane = pygame.Rect(rect.x + 28, rect.centery - 40, rect.w - 56, 80)
    s = pygame.Surface(lane.size, pygame.SRCALPHA)
    s.fill((54, 98, 92, 46))
    surf.blit(s, lane)
    pygame.draw.rect(surf, (74, 124, 114), lane, 2)
    _paint_beam_border(surf, rect, 14, (64, 84, 78))
    # Bridge balusters along top and bottom rails
    for px in range(rect.x, rect.right + 1, 60):
        for py_ in (rect.y - 7, rect.bottom + 7):
            pygame.draw.circle(surf, (226, 232, 228), (px, py_), 5)
            pygame.draw.circle(surf, (64, 84, 78), (px, py_), 5, 1)
    for w in layout.walls:
        _paint_wall_rect(surf, pygame.Rect(int(w.x + ox), int(w.y + oy), int(w.w), int(w.h)), w.label, "screen")


def _paint_yard_world(surf: pygame.Surface, layout: FloorLayout, rect: pygame.Rect, ox: int, oy: int) -> None:
    _shadow(surf, rect.inflate(24, 24), (10, 14), 120)
    _paint_tiles(surf, rect, (222, 210, 194), (210, 196, 178), (158, 142, 122), 54)
    # Grand martial duel ring inscribed inside the courtyard yard
    cx, cy = rect.center
    pygame.draw.circle(surf, (158, 134, 108), (cx, cy), 255, 3)
    pygame.draw.circle(surf, (158, 134, 108), (cx, cy), 120, 2)
    for k in range(8):
        a = TAU * k / 8
        pygame.draw.line(surf, (158, 134, 108), pol(cx, cy, a, 120), pol(cx, cy, a, 255), 1)
    _paint_beam_border(surf, rect, 14, (108, 86, 66))
    for w in layout.walls:
        _paint_wall_rect(surf, pygame.Rect(int(w.x + ox), int(w.y + oy), int(w.w), int(w.h)), w.label, "parapet")


def _paint_terrace_world(surf: pygame.Surface, layout: FloorLayout, rect: pygame.Rect, ox: int, oy: int) -> None:
    mist = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
    for y in range(0, surf.get_height(), 2):
        t = y / max(1, surf.get_height())
        col = mix((202, 218, 236), (242, 245, 249), t)
        pygame.draw.line(mist, (*col, 175), (0, y), (surf.get_width(), y), 2)
    surf.blit(mist, (0, 0))
    _clouds(surf, pygame.Rect(40, 40, surf.get_width() - 80, surf.get_height() - 80), 16, 5, 120)
    _shadow(surf, rect.inflate(20, 20), (10, 16), 130)
    _paint_tiles(surf, rect, (204, 204, 200), (192, 192, 188), (150, 150, 146), 54)
    pygame.draw.rect(surf, (226, 226, 222), rect.inflate(20, 20), 10, border_radius=4)
    pygame.draw.rect(surf, (120, 120, 118), rect.inflate(30, 30), 2, border_radius=4)
    for px in range(rect.x - 4, rect.right + 8, 54):
        for py_ in (rect.y - 10, rect.bottom + 10):
            pygame.draw.circle(surf, (240, 240, 236), (px, py_), 6)
            pygame.draw.circle(surf, (120, 120, 118), (px, py_), 6, 1)
    ex0 = int(480 + ox)
    for k in range(7):
        ex = ex0 - 3 * 26 + k * 26
        pygame.draw.arc(surf, (60, 60, 66), (ex - 14, rect.bottom + 8, 28, 24), math.pi, TAU, 5)
    pygame.draw.line(surf, (60, 60, 66), (ex0 - 96, rect.bottom + 20), (ex0 + 96, rect.bottom + 20), 3)
    _clouds(surf, pygame.Rect(0, rect.bottom - 10, surf.get_width(), 140), 5, 9, 145)


def _get_floor_canvas(floor: int) -> _FloorWorldCanvas:
    fl = int(floor) if int(floor) in FLOOR_LAYOUTS else 0
    cv = _floor_canvas_cache.get(fl)
    if cv is None:
        cv = _build_floor_canvas(fl)
        _floor_canvas_cache[fl] = cv
    return cv


def get_floor_background(floor: int) -> pygame.Surface:
    """Return a centered 1280x720 preview surface (arena slice + right panel) for a floor."""
    cv = _get_floor_canvas(floor)
    out = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT))
    sx = max(0, (cv.surface.get_width() - ARENA_WIDTH) // 2)
    sy = max(0, (cv.surface.get_height() - ARENA_HEIGHT) // 2)
    out.blit(cv.surface, (0, 0), (sx, sy, ARENA_WIDTH, ARENA_HEIGHT))
    out.blit(_get_panel_bg(), (ARENA_WIDTH, 0))
    return out


def get_background() -> pygame.Surface:
    bg = _bg_cache.get("bg")
    if bg is None:
        bg = get_floor_background(0)
        _bg_cache["bg"] = bg
    return bg


# ---------------------------------------------------------------------------
# VFX primitives (stored strictly in world coordinates!)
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
        self.outline = outline or C["paper_card"]


class Slash:
    __slots__ = ("p0", "p1", "life", "max_life", "color", "width")

    def __init__(self, p0, p1, life, color, width):
        self.p0, self.p1 = p0, p1
        self.life = self.max_life = life
        self.color, self.width = color, width


class Prop:
    """Spinning disarmed katana lying on the ground."""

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
SPR = 200  # fighter sprite size
SPC = SPR // 2
MINIMAP_W = 136
MINIMAP_H = 100


class InkRenderer:
    """Draws one full 1280x720 frame per ``render()`` call."""

    NAMES = ("左侠 · 玩家", "右敌 · AI")

    def __init__(self, screen: Optional[pygame.Surface] = None) -> None:
        if not pygame.font.get_init():
            pygame.font.init()
        self.screen: pygame.Surface = screen if screen is not None else pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT))
        self.bg = get_background()
        self._panel_bg = _get_panel_bg()
        self.world = pygame.Surface((ARENA_WIDTH, ARENA_HEIGHT))
        self.under = pygame.Surface((ARENA_WIDTH, ARENA_HEIGHT), pygame.SRCALPHA)
        self.over = pygame.Surface((ARENA_WIDTH, ARENA_HEIGHT), pygame.SRCALPHA)
        # Reused per-frame temporary SRCALPHA buffers (reduces GC/alloc jitter on CPU)
        self._sprite_surf = pygame.Surface((SPR, SPR), pygame.SRCALPHA)
        self._prop_surf = pygame.Surface((120, 120), pygame.SRCALPHA)
        self._flash_surf = pygame.Surface((ARENA_WIDTH, ARENA_HEIGHT), pygame.SRCALPHA)
        self._hud_plate_surf = pygame.Surface((316, 108), pygame.SRCALPHA)
        pygame.draw.rect(self._hud_plate_surf, (*C["paper_card"], 184), self._hud_plate_surf.get_rect(), border_radius=4)
        pygame.draw.rect(self._hud_plate_surf, (*C["ink_light"], 175), self._hud_plate_surf.get_rect(), 1, border_radius=4)
        self._dim_match_surf = pygame.Surface((ARENA_WIDTH, ARENA_HEIGHT), pygame.SRCALPHA)
        self._dim_match_surf.fill((30, 26, 22, 74))
        self._dim_round_surf = pygame.Surface((ARENA_WIDTH, ARENA_HEIGHT), pygame.SRCALPHA)
        self._dim_round_surf.fill((30, 26, 22, 34))
        self._glow_surf = pygame.Surface((72, 72), pygame.SRCALPHA)
        self._minimap_surf = pygame.Surface((MINIMAP_W, MINIMAP_H), pygame.SRCALPHA)

        self._pillar_sprites: Dict[Tuple[int, str], pygame.Surface] = {}
        self._text_cache: Dict[Tuple, pygame.Surface] = {}
        self._rng = random.Random(1)
        self.frame = 0
        self._last_tick = -1
        # Smooth follow camera offset (world_x - screen_x)
        self._cam_x: float = 0.0
        self._cam_y: float = 0.0
        self._cam_floor: int = -1
        self._reset_effects()

    def get_camera_offset(self) -> Tuple[float, float]:
        """Current world-to-viewport camera offset (subtracted from world coordinates)."""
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
        self.pos_hist: List[Deque[Tuple[float, float, float]]] = [deque(maxlen=10), deque(maxlen=10)]
        self.trail_fade: List[float] = [0.0, 0.0]
        self._cam_floor = -1

    def _update_camera(self, arena: ArenaSnapshot, cur_floor: int, snap: bool = False) -> None:
        fx, fy, fw, fh = get_floor_world_rect(cur_floor)
        floor_cx = fx + fw * 0.5
        floor_cy = fy + fh * 0.5

        f0, f1 = arena.fighters
        if f0.floor == f1.floor:
            target_wx = f0.x * 0.62 + f1.x * 0.38
            target_wy = f0.y * 0.62 + f1.y * 0.38
        else:
            target_wx, target_wy = f0.x, f0.y

        pad_x = 68.0
        pad_top = 104.0 if cur_floor == 0 else 72.0
        pad_bot = 68.0
        min_cam_x = min(fx - pad_x, floor_cx - ARENA_WIDTH * 0.5)
        max_cam_x = max(fx + fw + pad_x - ARENA_WIDTH, floor_cx - ARENA_WIDTH * 0.5)
        min_cam_y = min(fy - pad_top, floor_cy - ARENA_HEIGHT * 0.5)
        max_cam_y = max(fy + fh + pad_bot - ARENA_HEIGHT, floor_cy - ARENA_HEIGHT * 0.5)

        tx = clamp(target_wx - ARENA_WIDTH * 0.5, min_cam_x, max_cam_x)
        ty = clamp(target_wy - ARENA_HEIGHT * 0.5, min_cam_y, max_cam_y)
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
    ) -> pygame.Surface:
        out = screen if screen is not None else self.screen
        self.frame += 1
        snap_cam = arena.tick + 5 < self._last_tick
        if snap_cam:
            self._reset_effects()
        self._last_tick = arena.tick
        frozen = arena.hitstop_ticks > 0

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
        self._update_camera(arena, cur_floor, snap=snap_cam)
        cx, cy = self._cam_x, self._cam_y

        floor_cv = _get_floor_canvas(cur_floor)
        floor_layout = get_floor_layout(cur_floor)
        src_rect = pygame.Rect(int(round(cx + floor_cv.ox)), int(round(cy + floor_cv.oy)), ARENA_WIDTH, ARENA_HEIGHT)
        self.world.fill(C["paper_bg"])
        self.world.blit(floor_cv.surface, (0, 0), src_rect)
        self.under.fill((0, 0, 0, 0))
        self.over.fill((0, 0, 0, 0))

        self._draw_decals(cx, cy)
        self._draw_props(self.world, cx, cy)
        self._draw_floor_portals(self.world, floor_layout, arena, cx, cy)
        self._draw_soul_blooms(self.world, arena, cur_floor, cx, cy)
        self._draw_blade_shrines(self.world, arena, cur_floor, cx, cy)

        # Floor-specific pillar sprites (stone / red-lacquer / stone-lion)
        pkind = floor_layout.pillar_kind
        for px, py, pr in floor_layout.pillars:
            key = (int(pr), pkind)
            spr = self._pillar_sprites.get(key)
            if spr is None:
                spr = _make_pillar_sprite(pr, pkind)
                self._pillar_sprites[key] = spr
            self.world.blit(spr, (px - cx - spr.get_width() // 2, py - cy - spr.get_height() // 2))

        view_fighters = (_shift_fighter(arena.fighters[0], cx, cy), _shift_fighter(arena.fighters[1], cx, cy))
        visible_ids = [i for i in range(2) if arena.fighters[i].floor == cur_floor]
        for i in visible_ids:
            hide_foe = i == 1 and arena.fighters[1].in_stealth and not telemetry.debug_overlay
            if not hide_foe:
                self._draw_fighter_under(view_fighters[i], i, cx, cy)

        if telemetry.debug_overlay and arena.fighters[0].floor == arena.fighters[1].floor:
            self._draw_debug_under(view_fighters)
        if telemetry.grapple_aiming:
            self._draw_grapple_aim_overlay(self.under, view_fighters[0], telemetry, cx, cy)
        self.world.blit(self.under, (0, 0))

        for i in sorted(visible_ids, key=lambda k: arena.fighters[k].y):
            self._draw_fighter_sprite(view_fighters[i], i, debug_overlay=telemetry.debug_overlay)
        for i in visible_ids:
            hide_foe = i == 1 and arena.fighters[1].in_stealth and not telemetry.debug_overlay
            if not hide_foe:
                self._draw_fighter_over(view_fighters[i], i)
                self._draw_v2_fighter_telegraphs(self.over, view_fighters[i], i, debug_overlay=telemetry.debug_overlay)

        if floor_cv.bamboo_overlay is not None:
            self.world.blit(floor_cv.bamboo_overlay, (0, 0), src_rect)

        self._draw_rings(cx, cy)
        self._draw_particles(cx, cy)
        if telemetry.debug_overlay and arena.fighters[0].floor == arena.fighters[1].floor:
            self._draw_debug_over(arena, view_fighters, telemetry, cx, cy)
        self._draw_slashes(cx, cy)
        if frozen and self.focus is not None:
            self._draw_focus_lines(arena, cx, cy)
        self.world.blit(self.over, (0, 0))
        self._draw_callouts(self.world, cx, cy)

        # --- compose final 1280x720 ---
        ox = oy = 0
        if self.shake > 0.3:
            ox = int(self._rng.uniform(-self.shake, self.shake))
            oy = int(self._rng.uniform(-self.shake, self.shake))
        if ox or oy:
            out.fill(C["paper_bg"], pygame.Rect(0, 0, ARENA_WIDTH, ARENA_HEIGHT))
        out.set_clip(pygame.Rect(0, 0, ARENA_WIDTH, ARENA_HEIGHT))
        out.blit(self.world, (ox, oy))
        if self.flash is not None:
            col, a = self.flash
            self._flash_surf.fill((*col, int(a)))
            out.blit(self._flash_surf, (0, 0))
        out.set_clip(None)

        out.blit(self._panel_bg, (ARENA_WIDTH, 0))
        self._draw_arena_hud(out, arena, telemetry)
        self._draw_minimap(out, arena, floor_layout, telemetry, cx, cy)
        self._draw_panel(out, arena, telemetry)
        if arena.match_over or arena.round_over:
            self._draw_result_card(out, arena, telemetry)
        return out

    def _draw_floor_portals(self, surf: pygame.Surface, layout: FloorLayout, arena: ArenaSnapshot, cx: float, cy: float) -> None:
        if not arena.multi_floor_enabled:
            return
        opp_floor = arena.fighters[1].floor
        p1_floor = arena.fighters[0].floor
        pulse = 0.5 + 0.5 * math.sin(self.frame * 0.12)
        for p in layout.portals:
            sx, sy = p.x - cx, p.y - cy
            if sx < -80 or sx > ARENA_WIDTH + 80 or sy < -80 or sy > ARENA_HEIGHT + 80:
                continue
            leads_to_opp = (opp_floor != p1_floor) and (
                p.target_floor == opp_floor
                or (opp_floor > p1_floor and p.target_floor > p1_floor)
                or (opp_floor < p1_floor and p.target_floor < p1_floor)
            )
            col = C["red_parry"] if leads_to_opp else C["portal_gold"]
            rad = int(p.radius)
            pygame.draw.circle(self.under, (*col, int(44 + 28 * pulse)), (int(sx), int(sy)), rad)
            pygame.draw.circle(self.under, (*col, 215), (int(sx), int(sy)), rad, 2)
            tag = f"敌方在此 · {p.label}" if leads_to_opp else p.label
            self.text_outlined(surf, tag, 12, C["ink_dark"], C["paper_card"], (sx, sy - rad - 10), "center", "ui")

    def _draw_soul_blooms(self, surf: pygame.Surface, arena: ArenaSnapshot, cur_floor: int, cx: float, cy: float) -> None:
        pulse = 0.5 + 0.5 * math.sin(self.frame * 0.14)
        for b in arena.blooms:
            if b.floor != cur_floor:
                continue
            bx, by = int(b.x - cx), int(b.y - cy)
            if bx < -48 or bx > ARENA_WIDTH + 48 or by < -48 or by > ARENA_HEIGHT + 48:
                continue
            if b.active:
                self._glow_surf.fill((0, 0, 0, 0))
                pygame.draw.circle(self._glow_surf, (*C["bloom_jade"], int(55 + 35 * pulse)), (36, 36), int(22 + 4 * pulse))
                surf.blit(self._glow_surf, (bx - 36, by - 36))
                for k in range(6):
                    a = self.frame * 0.03 + k * math.pi / 3.0
                    pygame.draw.circle(surf, C["bloom_jade"], (bx + int(math.cos(a) * 10), by + int(math.sin(a) * 10)), 6)
                pygame.draw.circle(surf, C["blue_tier2"], (bx, by), 5)
                pygame.draw.circle(surf, C["ink_dark"], (bx, by), 15, 1)
                self.text_outlined(surf, "返魂花", 11, C["bloom_jade"], C["paper_card"], (bx, by + 22), "center", "ui")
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
            if sx < -56 or sx > ARENA_WIDTH + 56 or sy < -56 or sy > ARENA_HEIGHT + 56:
                continue
            if sh.active:
                self._glow_surf.fill((0, 0, 0, 0))
                pygame.draw.circle(self._glow_surf, (*C["ochre_gold"], int(52 + 34 * pulse)), (36, 36), int(24 + 5 * pulse))
                surf.blit(self._glow_surf, (sx - 36, sy - 36))
                # Diamond stele altar
                pts = [(sx, sy - 18), (sx + 13, sy), (sx, sy + 16), (sx - 13, sy)]
                pygame.draw.polygon(surf, C["paper_card"], pts)
                pygame.draw.polygon(surf, C["ochre_gold"], pts, 2)
                pygame.draw.line(surf, C["vermilion"], (sx, sy - 10), (sx, sy + 8), 2)
                pygame.draw.circle(surf, C["blue_tier2"], (sx, sy - 2), 3)
                self.text_outlined(surf, "剑意碑", 11, C["ochre_gold"], C["paper_card"], (sx, sy + 24), "center", "ui")
            else:
                secs = max(1, math.ceil(sh.respawn_ticks / TICK_RATE))
                rad = int(BLADE_SHRINE_RADIUS * 0.5)
                pygame.draw.polygon(surf, C["ink_light"], [(sx, sy - rad), (sx + rad, sy), (sx, sy + rad), (sx - rad, sy)], 1)
                self.text(surf, f"{secs}s", 11, C["ink_mid"], (sx, sy + 18), "center", "ui")

    def _draw_grapple_aim_overlay(
        self, surf: pygame.Surface, me: FighterSnapshot, tel: TelemetrySnapshot, cx: float, cy: float
    ) -> None:
        mx = tel.grapple_aim_pos[0] - cx
        my = tel.grapple_aim_pos[1] - cy
        r = int(GRAPPLE_MAX_RANGE)
        pygame.draw.circle(surf, (*C["grapple_cyan"], 22), (int(me.x), int(me.y)), r)
        pygame.draw.circle(surf, (*C["grapple_cyan"], 175), (int(me.x), int(me.y)), r, 2)
        dist = math.hypot(mx - me.x, my - me.y)
        in_range = dist <= GRAPPLE_MAX_RANGE + GRAPPLE_CLICK_SLACK and 0 <= mx < ARENA_WIDTH
        line_col = (*C["grapple_cyan"], 220) if in_range else (*C["ink_light"], 160)
        steps = max(4, int(min(dist, GRAPPLE_MAX_RANGE + 140) / 14))
        for k in range(0, steps, 2):
            t0, t1 = k / steps, min(1.0, (k + 1) / steps)
            p0 = (me.x + (mx - me.x) * t0, me.y + (my - me.y) * t0)
            p1 = (me.x + (mx - me.x) * t1, me.y + (my - me.y) * t1)
            pygame.draw.line(surf, line_col, p0, p1, 3 if in_range else 2)
        tx, ty = int(clamp(mx, 8, ARENA_WIDTH - 8)), int(clamp(my, 8, ARENA_HEIGHT - 8))
        rc = C["grapple_cyan"] if in_range else C["ink_mid"]
        pygame.draw.circle(surf, (*rc, 230), (tx, ty), 14, 2)
        pygame.draw.line(surf, (*rc, 230), (tx - 20, ty), (tx + 20, ty), 2)
        pygame.draw.line(surf, (*rc, 230), (tx, ty - 20), (tx, ty + 20), 2)
        tip = f"可勾 ({int(dist)}px) · 左键发射 / 右键取消" if in_range else f"超出飞索 ({int(dist)}/{r}px)"
        tip_x = clamp(tx, 128, ARENA_WIDTH - 128)
        tip_y = clamp(ty - 28, 122, ARENA_HEIGHT - 48)
        self.text_outlined(surf, tip, 13, rc, C["paper_card"], (tip_x, tip_y), "center", "ui")

    def _draw_v2_fighter_telegraphs(
        self, surf: pygame.Surface, f: FighterSnapshot, idx: int, debug_overlay: bool = False
    ) -> None:
        if f.state == FighterState.CHARGING:
            p1 = min(1.0, f.charge_ticks / max(1, CHARGE_TIER1_TICKS))
            p2 = max(0.0, min(1.0, (f.charge_ticks - CHARGE_TIER1_TICKS) / max(1, CHARGE_TIER2_TICKS - CHARGE_TIER1_TICKS)))
            rad = int(32 + p1 * 12)
            col = C["blue_tier2"] if f.charge_tier >= 2 else C["blue_focus"]
            pygame.draw.circle(surf, (*col, 55), (int(f.x), int(f.y)), rad)
            pygame.draw.arc(
                surf, (*col, 240), (int(f.x) - rad, int(f.y) - rad, rad * 2, rad * 2),
                -math.pi / 2, -math.pi / 2 + TAU * (p2 if f.charge_tier >= 1 else p1), 4,
            )
            if f.blue_armor:
                lbl = "蓝霸体 2.0!" if f.charge_tier >= 2 else ("蓝霸体 1.0!" if f.charge_tier >= 1 else "真·蓝霸体")
                self.text_outlined(surf, lbl, 13, col, C["paper_card"], (f.x, f.y - 50), "center", "ui")
        elif f.state == FighterState.WHITE_3:
            self.text_outlined(surf, "蓝三段!", 13, C["blue_focus"], C["paper_card"], (f.x, f.y - 50), "center", "ui")

        if f.state in (FighterState.DISARMED, FighterState.AEGIS_BROKEN):
            pulse = (self.frame // 8) % 2 == 0
            msg = "[左键] 破罡处决!" if f.state == FighterState.AEGIS_BROKEN else "[左键] 振刀处决!"
            col = C["red_parry"] if pulse else C["awaken_flame"]
            self.text_outlined(surf, msg, 16, col, C["paper_card"], (f.x, f.y - 52), "center", "brush")

        if f.state == FighterState.HEALING:
            rad = 34
            pygame.draw.circle(surf, (*C["heal_jade"], 45), (int(f.x), int(f.y)), rad)
            pygame.draw.arc(
                surf, (*C["heal_jade"], 240), (int(f.x) - rad, int(f.y) - rad, rad * 2, rad * 2),
                -math.pi / 2, -math.pi / 2 + TAU * clamp(f.heal_progress), 4,
            )
            self.text_outlined(surf, "凝血回春…", 13, C["heal_jade"], C["paper_card"], (f.x, f.y - 50), "center", "ui")

        if f.in_stealth and (idx == 0 or debug_overlay):
            self.text_outlined(surf, "隐匿中", 12, C["bamboo_rim"], C["paper_card"], (f.x, f.y + 34), "center", "ui")
        elif f.shrine_ticks > 0:
            self.text_outlined(surf, f"剑意 {f.shrine_ticks // TICK_RATE + 1}s", 11, C["ochre_gold"], C["paper_card"], (f.x, f.y + 34), "center", "ui")

    draw = render

    def save(self, path: str, surface: Optional[pygame.Surface] = None) -> None:
        pygame.image.save(surface if surface is not None else self.screen, path)

    # ----------------------------------------------------------- event -> VFX (world coords)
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

    def _splat(self, x, y, ang, n, color, speed=(2.0, 7.5), spread=0.9, size=(2.0, 6.5), life=(22, 46)) -> None:
        r = self._rng
        for _ in range(n):
            a = ang + r.uniform(-spread, spread)
            v = r.uniform(*speed)
            self.particles.append(Particle(x, y, math.cos(a) * v, math.sin(a) * v, r.randint(*life), r.uniform(*size), color, "ink", 0.88))
        for _ in range(max(2, n // 4)):
            a = ang + r.uniform(-spread, spread)
            d = r.uniform(10, 60)
            self.decals.append(Particle(x + math.cos(a) * d, y + math.sin(a) * d, 0, 0, r.randint(160, 300),
                                        r.uniform(2.5, 7.0), color, "blot"))
        if len(self.decals) > 140:
            del self.decals[: len(self.decals) - 140]

    def _sparks(self, x, y, n, colors: Sequence[Color], speed=(3.0, 11.0), life=(10, 24)) -> None:
        r = self._rng
        for _ in range(n):
            a = r.uniform(0, TAU)
            v = r.uniform(*speed)
            self.particles.append(Particle(x, y, math.cos(a) * v, math.sin(a) * v, r.randint(*life),
                                           r.uniform(1.5, 3.0), r.choice(list(colors)), "spark", 0.9))

    def _ring(self, x, y, r0, r1, life, color, width=4, fill=0) -> None:
        self.rings.append(Ring(x, y, r0, r1, life, color, width, fill))

    def _call(self, text, x, y, color, size, outline=None, life=62) -> None:
        # Store in world coordinates; screen-space collision avoidance & clamping happen in _draw_callouts
        self.callouts.append(Callout(text, x, y - 28, color, size, life, outline))

    def _on_event(self, ev: CombatEvent, arena: ArenaSnapshot) -> None:
        et = ev.event_type
        actor, target = ev.actor_id, ev.target_id
        if et == EventType.WHITE_HIT:
            x, y = self._evpos(ev, arena, True)
            ax, ay = self._fpos(arena, actor)
            self._splat(x, y, math.atan2(y - ay, x - ax), 12, C["ink_dark"])
            self.shake = max(self.shake, 2.5)
        elif et == EventType.CLASH:
            x, y = self._evpos(ev, arena)
            self._sparks(x, y, 30, [C["blue_tier2"], (255, 236, 160), (255, 255, 255)])
            self._ring(x, y, 8, 80, 16, C["blue_tier2"], 4)
            self._call("打铁!", x, y - 30, C["blue_tier2"], 48, C["ink_dark"])
            self.shake = max(self.shake, 5.0)
            self.focus = (x, y, C["blue_tier2"])
        elif et == EventType.CHARGE_START:
            x, y = self._fpos(arena, actor)
            self._ring(x, y, 50, 18, 16, C["blue_focus"], 3)
        elif et == EventType.CHARGE_TIER1:
            x, y = self._fpos(arena, actor)
            self._ring(x, y, 16, 62, 16, C["blue_focus"], 4)
            self._call("蓄一段", x, y - 50, C["blue_focus"], 26, life=40)
        elif et == EventType.CHARGE_TIER2:
            x, y = self._fpos(arena, actor)
            self._ring(x, y, 16, 78, 20, C["blue_tier2"], 5)
            self._sparks(x, y, 14, [C["blue_tier2"], (255, 240, 180)], (2, 6))
            self._call("蓄满!", x, y - 56, C["blue_tier2"], 32, C["ink_dark"], 46)
        elif et == EventType.BLUE_RELEASE:
            x, y = self._fpos(arena, actor)
            self._ring(x, y, 20, 90, 14, C["blue_focus"], 5)
        elif et == EventType.BLUE_HIT:
            x, y = self._evpos(ev, arena, True)
            ax, ay = self._fpos(arena, actor)
            a = math.atan2(y - ay, x - ax)
            self._splat(x, y, a, 20, C["blue_focus"], (3, 10))
            self._splat(x, y, a, 12, C["ink_dark"], (2, 8))
            self._call("重斩!", x, y - 38, C["blue_focus"], 50, C["paper_card"])
            self.shake = max(self.shake, 7.0)
        elif et == EventType.BLUE_ARMOR_ABSORB:
            x, y = self._evpos(ev, arena, True)
            self._sparks(x, y, 12, [C["blue_focus"], (180, 205, 255)], (2, 7))
            self._call("霸体", x, y - 40, C["blue_focus"], 28, life=40)
        elif et == EventType.PARRY_START:
            x, y = self._fpos(arena, actor)
            self._ring(x, y, 30, 52, 10, C["red_parry"], 3)
        elif et == EventType.PARRY_SUCCESS:
            x, y = self._evpos(ev, arena)
            self._ring(x, y, 8, 190, 26, C["red_parry"], 9, 40)
            self._ring(x, y, 4, 120, 20, (255, 232, 200), 4)
            self._sparks(x, y, 34, [C["red_parry"], C["blue_tier2"], (255, 255, 255)], (4, 13))
            self._splat(x, y, self._rng.uniform(0, TAU), 18, C["red_parry"], (2, 9), spread=math.pi)
            self._call("振刀!", x, y - 44, C["red_parry"], 64, C["paper_card"], 76)
            self.shake = max(self.shake, 12.0)
            self.flash = (C["red_parry"], 95.0)
            self.focus = (x, y, C["red_parry"])
            victim = target if target in (0, 1) else 1 - actor if actor in (0, 1) else 1
            vx, vy = self._fpos(arena, victim)
            dirn = math.atan2(vy - y, vx - x) if (vx != x or vy != y) else self._rng.uniform(0, TAU)
            self.props.append(Prop(vx, vy, math.cos(dirn + 0.4) * 5.5, math.sin(dirn + 0.4) * 5.5,
                                   self._rng.uniform(0, TAU), self._rng.choice((-0.42, 0.42)), 150))
        elif et == EventType.PARRY_WHIFF:
            x, y = self._fpos(arena, actor)
            self._call("振空", x, y - 40, C["ink_mid"], 26, life=36)
        elif et == EventType.EXECUTION_HIT:
            x, y = self._evpos(ev, arena, True)
            self.slashes.append(Slash((x - 110, y - 95), (x + 110, y + 95), 22, C["red_parry"], 12))
            self.slashes.append(Slash((x + 110, y - 95), (x - 110, y + 95), 22, C["ink_dark"], 10))
            self._splat(x, y, 0, 30, C["red_parry"], (3, 12), spread=math.pi)
            self._splat(x, y, 0, 24, C["ink_dark"], (2, 10), spread=math.pi)
            self._ring(x, y, 10, 150, 22, C["ink_dark"], 6)
            self._call("处决!", x, y - 50, C["red_parry"], 72, C["paper_card"], 84)
            self.shake = max(self.shake, 14.0)
            self.flash = ((255, 252, 245), 130.0)
            self.focus = (x, y, C["ink_dark"])
        elif et == EventType.DODGE_START:
            x, y = self._fpos(arena, actor)
            self._ring(x, y, 12, 44, 12, C["dodge_gold"], 3)
        elif et == EventType.CHARGE_DODGE_CANCEL:
            x, y = self._fpos(arena, actor)
            self._ring(x, y, 12, 70, 16, C["dodge_gold"], 5)
            self._sparks(x, y, 14, [C["dodge_gold"], (255, 214, 120)], (2, 8))
            self._call("蓄转闪!", x, y - 52, C["dodge_gold"], 44, C["ink_dark"], 60)
        elif et == EventType.FEINT_BAIT_SUCCESS:
            x, y = self._fpos(arena, actor)
            self._ring(x, y, 12, 110, 22, C["dodge_gold"], 6)
            self._call("骗振成功!", x, y - 64, C["dodge_gold"], 50, C["red_parry"], 76)
            self.shake = max(self.shake, 4.0)
        elif et == EventType.GRAPPLE_LAUNCH:
            x, y = self._fpos(arena, actor)
            self._ring(x, y, 10, 36, 10, C["grapple_cyan"], 3)
        elif et == EventType.GRAPPLE_HIT_ENEMY:
            x, y = self._evpos(ev, arena, True)
            self._sparks(x, y, 18, [C["grapple_cyan"], (150, 230, 220)], (3, 9))
            self._ring(x, y, 8, 66, 14, C["grapple_cyan"], 4)
            self._call("飞索!", x, y - 40, C["grapple_cyan"], 42, C["paper_card"])
            self.shake = max(self.shake, 4.0)
        elif et == EventType.GRAPPLE_HIT_PILLAR:
            x, y = self._evpos(ev, arena)
            for _ in range(14):
                a = self._rng.uniform(0, TAU)
                v = self._rng.uniform(1.0, 4.5)
                self.particles.append(Particle(x, y, math.cos(a) * v, math.sin(a) * v, 28,
                                               self._rng.uniform(2, 4.5), C["pillar_fill"], "ink", 0.9))
            self._ring(x, y, 6, 50, 12, C["grapple_cyan"], 4)
            self._call("借力!", x, y - 38, C["grapple_cyan"], 36, C["paper_card"], 50)
        elif et == EventType.GRAPPLE_MISS:
            x, y = self._fpos(arena, actor)
            self._call("落空", x, y - 36, C["ink_mid"], 24, life=34)
        elif et == EventType.BREAK_F_TRIGGER:
            x, y = self._fpos(arena, actor)
            self._ring(x, y, 12, BREAK_RADIUS, 18, C["awaken_flame"], 8, 36)
            self._ring(x, y, 6, BREAK_RADIUS * 0.7, 14, (255, 244, 220), 4)
            self._sparks(x, y, 28, [C["awaken_flame"], C["blue_tier2"], (255, 255, 255)], (4, 11))
            self._call("拆火!", x, y - 56, C["awaken_flame"], 52, C["paper_card"], 66)
            self.shake = max(self.shake, 6.0)
        elif et == EventType.ULTIMATE_V_TRIGGER:
            x, y = self._fpos(arena, actor)
            self._ring(x, y, 12, ULT_RADIUS, 28, C["awaken_flame"], 10, 44)
            self._ring(x, y, 6, ULT_RADIUS * 0.6, 20, C["blue_tier2"], 6)
            for _ in range(46):
                a = self._rng.uniform(0, TAU)
                v = self._rng.uniform(1.5, 8.0)
                self.particles.append(Particle(x, y, math.cos(a) * v, math.sin(a) * v - 0.5,
                                               self._rng.randint(26, 56), self._rng.uniform(3, 7),
                                               self._rng.choice((C["awaken_flame"], C["blue_tier2"], (255, 120, 40))),
                                               "flame", 0.93))
            self._call("奥义觉醒!", x, y - 70, C["awaken_flame"], 60, C["paper_card"], 88)
            self.shake = max(self.shake, 9.0)
            self.flash = (C["awaken_flame"], 85.0)
        elif et == EventType.AEGIS_BROKEN:
            x, y = self._evpos(ev, arena, True)
            self._ring(x, y, 14, 155, 24, C["aegis_silver"], 8, 38)
            self._sparks(x, y, 36, [C["aegis_silver"], C["blue_tier2"], (255, 255, 255)], (4, 12))
            self._call("破罡!", x, y - 54, C["aegis_rim"], 62, C["paper_card"], 78)
            self.shake = max(self.shake, 10.0)
            self.flash = (C["aegis_silver"], 85.0)
        elif et == EventType.HEAL_START:
            x, y = self._fpos(arena, actor)
            self._ring(x, y, 48, 22, 16, C["heal_jade"], 3)
        elif et == EventType.HEAL_COMPLETE:
            x, y = self._fpos(arena, actor)
            self._ring(x, y, 12, 82, 20, C["heal_jade"], 5, 28)
            for _ in range(18):
                a = self._rng.uniform(0, TAU)
                self.particles.append(Particle(x + math.cos(a) * 18, y + math.sin(a) * 12,
                                               self._rng.uniform(-0.8, 0.8), self._rng.uniform(-3.6, -1.2),
                                               self._rng.randint(22, 40), self._rng.uniform(2.5, 4.5), C["heal_jade"], "mote", 0.96))
            amt = int(round(ev.value)) if ev.value > 0 else 320
            self._call(f"+{amt}", x, y - 48, C["heal_jade"], 38, C["paper_card"], 56)
        elif et == EventType.HEAL_INTERRUPTED:
            x, y = self._fpos(arena, actor)
            self._call("回春打断", x, y - 44, C["ink_mid"], 26, life=40)
        elif et == EventType.FLOOR_CHANGE:
            x, y = self._evpos(ev, arena)
            self._ring(x, y, 8, 96, 18, C["portal_gold"], 5, 28)
            if actor == 0:
                short = get_floor_layout(arena.fighters[0].floor).name_cn
                self._call(short, x, y - 48, C["portal_gold"], 30, C["ink_dark"], 52)
        elif et == EventType.SOUL_BLOOM_PICKUP:
            x, y = self._evpos(ev, arena)
            self._ring(x, y, 10, 76, 18, C["bloom_jade"], 4, 30)
            self._sparks(x, y, 18, [C["bloom_jade"], C["blue_tier2"]], (2, 7))
            amt = int(round(ev.value)) if ev.value > 0 else 150
            self._call(f"返魂 +{amt}", x, y - 44, C["bloom_jade"], 32, C["paper_card"], 54)
        elif et == EventType.SHRINE_PICKUP:
            x, y = self._evpos(ev, arena)
            self._ring(x, y, 10, 96, 22, C["ochre_gold"], 6, 36)
            self._ring(x, y, 4, 58, 16, C["blue_tier2"], 3)
            self._sparks(x, y, 22, [C["ochre_gold"], C["blue_tier2"], (255, 248, 220)], (2.5, 8.5))
            self._call("剑意加持!", x, y - 48, C["ochre_gold"], 40, C["ink_dark"], 62)

    # ----------------------------------------------------------- ambient VFX / update
    def _ambient(self, arena: ArenaSnapshot) -> None:
        r = self._rng
        for f in arena.fighters:
            if f.awakened_ticks > 0 and self.frame % 2 == 0:
                a = r.uniform(0, TAU)
                d = r.uniform(10, 26)
                x, y = pol(f.x, f.y, a, d)
                self.particles.append(Particle(x, y, math.cos(a) * 0.8 + r.uniform(-0.4, 0.4), math.sin(a) * 0.8 - 0.7,
                                               r.randint(18, 34), r.uniform(2.5, 5.0),
                                               r.choice((C["awaken_flame"], (255, 140, 50), C["blue_tier2"])), "flame", 0.96))
            elif f.shrine_ticks > 0 and self.frame % 4 == 0:
                a = r.uniform(0, TAU)
                x, y = pol(f.x, f.y, a, r.uniform(12, 24))
                self.particles.append(Particle(x, y, 0.0, -r.uniform(0.8, 1.8), 20, 2.4, C["ochre_gold"], "mote", 0.97))
            if f.state == FighterState.CHARGING and self.frame % 2 == 0:
                a = r.uniform(0, TAU)
                x, y = pol(f.x, f.y, a, 62)
                col = C["blue_tier2"] if f.charge_tier >= 2 else C["blue_focus"]
                self.particles.append(Particle(x, y, -math.cos(a) * 2.6, -math.sin(a) * 2.6, 20, 2.6, col, "mote", 0.98))
            if f.state == FighterState.DODGE and self.frame % 2 == 0:
                self.particles.append(Particle(f.x, f.y, -f.vx * 0.01, -f.vy * 0.01, 14, 5.0, C["dodge_gold"], "mote", 0.9))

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
            c.y -= 0.45 if not frozen else 0.1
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
            if -20 <= sx <= ARENA_WIDTH + 20 and -20 <= sy <= ARENA_HEIGHT + 20:
                a = int(clamp(d.life / 120.0) * 95)
                pygame.draw.circle(self.under, (*d.color, a), (sx, sy), max(1, int(d.size)))

    def _draw_props(self, surf: pygame.Surface, cx: float, cy: float) -> None:
        tmp = self._prop_surf
        for p in self.props:
            px, py = p.x - cx, p.y - cy
            if px < -80 or px > ARENA_WIDTH + 80 or py < -80 or py > ARENA_HEIGHT + 80:
                continue
            tmp.fill((0, 0, 0, 0))
            fade = clamp(p.life / 40.0)
            a = int(255 * fade)
            tip = pol(60, 60, p.ang, 40)
            tail = pol(60, 60, p.ang + math.pi, 40)
            pygame.draw.line(tmp, (*C["ink_dark"], a), tail, (60, 60), 6)
            pygame.draw.line(tmp, (205, 208, 214, a), (60, 60), tip, 5)
            pygame.draw.line(tmp, (*C["ink_dark"], a), (60, 60), tip, 1)
            pygame.draw.circle(tmp, (190, 150, 60, a), (60, 60), 5)
            surf.blit(tmp, (px - 60, py - 60))

    def _spec_for(self, f: FighterSnapshot):
        st = f.state
        if st == FighterState.WHITE_1:
            return WHITE_1, 1, C["white_blade"]
        if st == FighterState.WHITE_2:
            return WHITE_2, -1, C["white_blade"]
        if st == FighterState.WHITE_3:
            return WHITE_3, 1, C["white_blade"]
        if st == FighterState.BLUE_RELEASE_1:
            return BLUE_1, 1, C["blue_focus"]
        if st == FighterState.BLUE_RELEASE_2:
            return BLUE_2, -1, C["blue_focus"]
        if st == FighterState.EXECUTION:
            return EXECUTION_SPEC, 1, C["red_parry"]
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
            u = ease_out(t / max(1, spec.startup))
            ang = lerp(f.facing, a0 - side * 0.4, u)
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

    # ---- fighter layers
    def _draw_fighter_under(self, f: FighterSnapshot, idx: int, cx: float, cy: float) -> None:
        u = self.under
        x, y = f.x, f.y
        st = f.state
        face = f.facing
        if st == FighterState.KO:
            return
        if st == FighterState.DODGE or f.iframe_ticks > 0:
            hist = list(self.pos_hist[idx])
            for k, (hx, hy, _hf) in enumerate(hist[:-1]):
                t = (k + 1) / len(hist)
                pygame.draw.circle(u, (*C["dodge_gold"], int(95 * t)), (int(hx - cx), int(hy - cy)), int(18 * (0.6 + 0.4 * t)))
                pygame.draw.circle(u, (*C["dodge_gold"], int(150 * t)), (int(hx - cx), int(hy - cy)), int(18 * (0.6 + 0.4 * t)), 2)
        if f.shrine_ticks > 0:
            pulse = 1.0 + 0.06 * math.sin(self.frame * 0.2)
            r_s = 34 * pulse
            pygame.draw.circle(u, (*C["ochre_gold"], 34), (int(x), int(y)), int(r_s))
            dashed_circle(u, (*C["ochre_gold"], 210), (x, y), r_s + 5, 2, 16, self.frame * 0.06)
        if f.awakened_ticks > 0:
            pulse = 1.0 + 0.08 * math.sin(self.frame * 0.3)
            pygame.draw.circle(u, (*C["awaken_flame"], 46), (int(x), int(y)), int(40 * pulse))
            pygame.draw.circle(u, (*C["awaken_flame"], 190), (int(x), int(y)), int(36 * pulse), 3)
            dashed_circle(u, (*C["blue_tier2"], 210), (x, y), 46 * pulse, 2, 24, self.frame * 0.08)
        if st == FighterState.CHARGING:
            frac = clamp(f.charge_ticks / CHARGE_TIER2_TICKS)
            base_r = 34 + 6 * math.sin(self.frame * 0.4) * (1 if f.charge_tier else 0.4)
            pygame.draw.circle(u, (*C["blue_focus"], 38 + int(40 * frac)), (int(x), int(y)), int(base_r))
            prog = clamp(f.charge_ticks / CHARGE_TIER1_TICKS)
            if f.charge_tier == 0:
                pts = arc_pts(x, y, base_r, -math.pi / 2, -math.pi / 2 + TAU * prog, 28)
                if len(pts) > 1:
                    pygame.draw.lines(u, (*C["blue_focus"], 230), False, pts, 5)
                pygame.draw.circle(u, (*C["blue_focus"], 90), (int(x), int(y)), int(base_r), 1)
            else:
                pygame.draw.circle(u, (*C["blue_focus"], 235), (int(x), int(y)), int(base_r), 5)
            if f.charge_tier >= 2:
                pygame.draw.circle(u, (*C["blue_tier2"], 240), (int(x), int(y)), int(base_r + 10), 4)
                dashed_circle(u, (*C["blue_tier2"], 220), (x, y), base_r + 20, 2, 28, -self.frame * 0.12)
            elif f.charge_tier == 1:
                t2 = clamp((f.charge_ticks - CHARGE_TIER1_TICKS) / max(1, CHARGE_TIER2_TICKS - CHARGE_TIER1_TICKS))
                pts = arc_pts(x, y, base_r + 10, -math.pi / 2, -math.pi / 2 + TAU * t2, 28)
                if len(pts) > 1:
                    pygame.draw.lines(u, (*C["blue_tier2"], 215), False, pts, 3)
        if st == FighterState.PARRY or f.parry_active or f.parry_recovery:
            half = math.radians(PARRY_ARC_DEG) / 2
            alpha_f, alpha_l = (84, 245) if f.parry_active else ((22, 90) if f.parry_recovery else (44, 150))
            pts = [(x, y)] + arc_pts(x, y, 56, face - half, face + half, 24)
            pygame.draw.polygon(u, (*C["red_parry"], alpha_f), pts)
            pygame.draw.lines(u, (*C["red_parry"], alpha_l), False, arc_pts(x, y, 56, face - half, face + half, 24), 6 if f.parry_active else 4)
            if f.parry_active:
                pygame.draw.lines(u, (255, 225, 200, 230), False, arc_pts(x, y, 50, face - half * 0.5, face + half * 0.5, 14), 2)
        if st == FighterState.BREAK_F:
            r = ease_out(f.state_tick / 8.0) * BREAK_RADIUS
            pygame.draw.circle(u, (*C["awaken_flame"], 40), (int(x), int(y)), int(r))
            pygame.draw.circle(u, (*C["awaken_flame"], 210), (int(x), int(y)), int(r), 5)
        if st == FighterState.ULTIMATE_V:
            r = ease_out(f.state_tick / 10.0) * ULT_RADIUS
            pygame.draw.circle(u, (*C["awaken_flame"], 46), (int(x), int(y)), int(r))
            pygame.draw.circle(u, (*C["awaken_flame"], 220), (int(x), int(y)), int(r), 7)
        if st == FighterState.DISARMED:
            pulse = 0.5 + 0.5 * math.sin(self.frame * 0.35)
            pygame.draw.circle(u, (*C["red_parry"], int(70 + 90 * pulse)), (int(x), int(y)), 34, 3)
            for k in range(4):
                a = k * math.pi / 2 + math.pi / 4
                pygame.draw.line(u, (*C["red_parry"], 200), pol(x, y, a, 30), pol(x, y, a, 44), 3)

    def _draw_fighter_sprite(self, f: FighterSnapshot, idx: int, debug_overlay: bool = False) -> None:
        spr = self._sprite_surf
        spr.fill((0, 0, 0, 0))
        face = f.facing
        st = f.state
        acc = C["p1_accent"] if idx == 0 else C["p2_accent"]
        ink = C["ink_dark"]
        ko = st == FighterState.KO
        hidden_enemy = idx == 1 and f.in_stealth and not debug_overlay
        if ko:
            acc = mix(acc, (150, 148, 142), 0.7)
        if st == FighterState.HITSTUN and (self.frame // 2) % 2 == 0:
            acc = mix(acc, (255, 255, 255), 0.45)
        cx = cy = SPC
        pygame.draw.ellipse(spr, (0, 0, 0, 58), (cx - 24 + 3, cy - 17 + 7, 48, 34))

        speed = math.hypot(f.vx, f.vy)
        back = face + math.pi
        perp = face + math.pi / 2
        for i in range(10):
            d = 12 + i * 4.2
            amp = (2.0 + i * 0.9) * (0.5 + clamp(speed / 260.0))
            wave = math.sin(self.frame * 0.32 - i * 0.65 + idx * 2) * amp
            px, py = pol(cx, cy, back, d)
            px += math.cos(perp) * wave
            py += math.sin(perp) * wave
            rad = max(1.5, 5.4 - i * 0.42)
            pygame.draw.circle(spr, mix(acc, ink, 0.35 + i * 0.05), (int(px), int(py)), int(rad))
        sh = []
        for k in range(20):
            a = TAU * k / 20
            ex, ey = 12.5 * math.cos(a), 24.0 * math.sin(a)
            sh.append((cx + ex * math.cos(face) - ey * math.sin(face), cy + ex * math.sin(face) + ey * math.cos(face)))
        pygame.draw.polygon(spr, mix(acc, ink, 0.25), sh)
        pygame.draw.polygon(spr, ink, sh, 2)
        pygame.draw.circle(spr, acc, (cx, cy), 18)
        pygame.draw.circle(spr, mix(acc, (255, 255, 255), 0.18), (cx - 3, cy - 3), 11)
        pygame.draw.circle(spr, ink, (cx, cy), 18, 2)
        s0 = pol(cx, cy, face + 1.9, 17)
        s1 = pol(cx, cy, face - 1.9, 17)
        pygame.draw.line(spr, mix(C["paper_card"], acc, 0.15), s0, s1, 3)
        robe_col = mix(acc, C["paper_card"], 0.38)
        for rr, a0, a1 in ((14.5, face + 2.25, face + 4.05), (11.0, face + 2.45, face + 3.85)):
            pts = [pol(cx, cy, a0 + (a1 - a0) * k / 10, rr) for k in range(11)]
            pygame.draw.lines(spr, robe_col, False, pts, 1)
        c0 = pol(cx, cy, face - 0.62, 13)
        c1 = pol(cx, cy, face, 6)
        c2 = pol(cx, cy, face + 0.62, 13)
        pygame.draw.lines(spr, robe_col, False, [c0, c1, c2], 2)
        pygame.draw.circle(spr, ink, (cx, cy), 8)
        if idx == 1 and not ko:
            hat = pygame.Rect(cx - 13, cy - 13, 26, 26)
            pygame.draw.ellipse(spr, C["ochre_gold"], hat)
            pygame.draw.ellipse(spr, mix(C["ochre_gold"], ink, 0.45), hat, 2)
            pygame.draw.ellipse(spr, mix(C["ochre_gold"], C["paper_card"], 0.25), hat.inflate(-10, -10))
            pygame.draw.ellipse(spr, mix(C["ochre_gold"], ink, 0.35), hat.inflate(-10, -10), 1)
            pygame.draw.circle(spr, mix(C["ochre_gold"], ink, 0.3), (cx, cy), 3)
        else:
            bx, by = pol(cx, cy, back, 6.5)
            pygame.draw.circle(spr, ink, (int(bx), int(by)), 4)
            tx, ty = pol(cx, cy, back, 9.5)
            pygame.draw.circle(spr, C["vermilion"], (int(tx), int(ty)), 2)
        fx, fy = pol(cx, cy, face, 5.5)
        pygame.draw.circle(spr, mix(C["paper_card"], ink, 0.25), (int(fx), int(fy)), 3)

        ang, show = self._rest_blade(f)
        aura: Optional[Color] = None
        glow_w = 0
        trail = self._swing(f)
        if trail is not None:
            ang = trail[0]
            aura = trail[4] if trail[4] != C["white_blade"] else None
        if st == FighterState.CHARGING:
            aura = C["blue_tier2"] if f.charge_tier >= 2 else C["blue_focus"]
            glow_w = 5
        if f.awakened_ticks > 0:
            aura = C["awaken_flame"]
        elif f.shrine_ticks > 0 and aura is None:
            aura = C["ochre_gold"]
            glow_w = 3
        if st == FighterState.DISARMED or ko:
            show = 0.0
        if st == FighterState.PARRY or f.parry_active or f.parry_recovery:
            hx, hy = pol(cx, cy, face, 21)
            gx, gy = pol(hx, hy, face - math.pi / 2, 27)
            tx2, ty2 = pol(hx, hy, face + math.pi / 2, 27)
            self._blade(spr, (gx, gy), (tx2, ty2), C["red_parry"] if f.parry_active else None, 3 if f.parry_active else 0)
            pygame.draw.line(spr, acc, pol(cx, cy, face - 1.2, 13), (hx, hy), 5)
            pygame.draw.line(spr, acc, pol(cx, cy, face + 1.2, 13), (hx, hy), 5)
        elif show > 0:
            hx, hy = pol(cx, cy, ang, 15)
            tip = pol(hx, hy, ang, 54)
            pygame.draw.line(spr, acc, pol(cx, cy, face - 1.35, 14), (hx, hy), 5)
            pygame.draw.line(spr, acc, pol(cx, cy, face + 1.35, 14), (hx, hy), 5)
            self._blade(spr, (hx, hy), tip, aura, glow_w or (3 if aura else 0))
        else:
            hx, hy = pol(cx, cy, face + 0.6, 17)
            pygame.draw.line(spr, acc, pol(cx, cy, face - 1.35, 14), (hx, hy), 5)
            pygame.draw.line(spr, acc, pol(cx, cy, face + 1.35, 14), (hx, hy), 5)
        if st == FighterState.DISARMED:
            for k in range(3):
                a = self.frame * 0.15 + k * TAU / 3
                px, py = pol(cx, cy, a, 24)
                pygame.draw.circle(spr, C["blue_tier2"], (int(px), int(py - 14)), 3)
        if ko:
            pygame.draw.line(spr, ink, (cx - 10, cy - 10), (cx + 10, cy + 10), 3)
            pygame.draw.line(spr, ink, (cx - 10, cy + 10), (cx + 10, cy - 10), 3)

        alpha = 255
        if hidden_enemy:
            alpha = 36
        elif f.iframe_ticks > 0 or st == FighterState.DODGE:
            alpha = 150
        elif f.in_stealth and idx == 0:
            alpha = 185
        if ko:
            alpha = 170
        spr.set_alpha(alpha)
        jitter = (self._rng.uniform(-2.5, 2.5), self._rng.uniform(-2.5, 2.5)) if st == FighterState.HITSTUN else (0, 0)
        self.world.blit(spr, (f.x - SPC + jitter[0], f.y - SPC + jitter[1]))
        if not hidden_enemy:
            tag = "你" if idx == 0 else "敌"
            tcol = C["p1_accent"] if idx == 0 else C["p2_accent"]
            pygame.draw.circle(self.world, C["paper_card"], (int(f.x), int(f.y - 34)), 9)
            pygame.draw.circle(self.world, tcol, (int(f.x), int(f.y - 34)), 9, 2)
            self.text(self.world, tag, 12, tcol, (f.x, f.y - 34), "center", "brush", True)

    def _blade(self, spr: pygame.Surface, p0: Point, p1: Point, aura: Optional[Color], glow_w: int) -> None:
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        ln = math.hypot(dx, dy) or 1.0
        ux, uy = dx / ln, dy / ln
        hilt = (p0[0] + ux * 9, p0[1] + uy * 9)
        if aura is not None and glow_w:
            pygame.draw.line(spr, (*aura, 90), hilt, p1, glow_w * 3)
            pygame.draw.line(spr, (*aura, 170), hilt, p1, glow_w + 1)
        pygame.draw.line(spr, C["ink_dark"], p0, hilt, 5)
        gx, gy = hilt
        nx, ny = -uy, ux
        pygame.draw.line(spr, (196, 156, 62), (gx - nx * 5, gy - ny * 5), (gx + nx * 5, gy + ny * 5), 3)
        pygame.draw.line(spr, C["ink_dark"], hilt, p1, 5)
        pygame.draw.line(spr, (222, 226, 232), hilt, p1, 3)
        pygame.draw.line(spr, (255, 255, 255), (gx + ux * 4, gy + uy * 4), (p1[0] - ux * 3, p1[1] - uy * 3), 1)

    def _draw_fighter_over(self, f: FighterSnapshot, idx: int) -> None:
        o = self.over
        x, y = f.x, f.y
        sw = self._swing(f)
        if sw is not None:
            ang, a0, spec, side, col, prog = sw
            if prog >= 0.0 and prog < 0.55:
                fade = 1.0 if prog == 0.0 else clamp(1.0 - prog / 0.55)
                r_out = spec.range_px * 0.92
                r_in = 24.0
                span = wrap_angle(ang - a0)
                if abs(span) > 0.05:
                    for frac, base_a in ((1.0, 55), (0.62, 105), (0.3, 175)):
                        a_start = ang - span * frac
                        outer = arc_pts(x, y, r_out, a_start, ang, 16)
                        inner = arc_pts(x, y, r_in + 22 * (1 - frac), ang, a_start, 16)
                        pygame.draw.polygon(o, (*col, int(base_a * fade)), outer + inner)
                    pygame.draw.lines(o, (*col, int(235 * fade)), False, arc_pts(x, y, r_out, ang - span * 0.5, ang, 12), 3)
                    if f.state == FighterState.BLUE_RELEASE_2:
                        pygame.draw.lines(o, (*C["blue_tier2"], int(230 * fade)), False, arc_pts(x, y, r_out + 6, ang - span * 0.7, ang, 12), 3)
                    if f.state == FighterState.EXECUTION:
                        pygame.draw.lines(o, (*C["ink_dark"], int(220 * fade)), False, arc_pts(x, y, r_out + 6, ang - span * 0.8, ang, 12), 4)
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
                    pygame.draw.circle(o, (*C["grapple_cyan"], 235), (int(sx + dx * t), int(sy + dy * t)), 4, 2 if k % 2 else 0)
                pygame.draw.line(o, (*C["ink_dark"], 150), (sx, sy), (tx, ty), 1)
                arrow_head(o, C["grapple_cyan"], (tx, ty), math.atan2(dy, dx), 14)
                if g.kind == "pillar":
                    pygame.draw.circle(o, (*C["grapple_cyan"], 220), (int(tx), int(ty)), 14, 3)
        if f.can_execute_ticks > 0:
            self.text_outlined(o, "可处决!", 20, C["red_parry"], C["paper_card"], (x, y - 58), "center", "brush")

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
            if sx < -20 or sx > ARENA_WIDTH + 20 or sy < -20 or sy > ARENA_HEIGHT + 20:
                continue
            u = p.life / p.max_life
            if p.kind == "spark":
                pygame.draw.line(o, (*p.color, int(255 * clamp(u * 1.6))), (sx, sy), (sx - p.vx * 1.6, sy - p.vy * 1.6), max(1, int(p.size)))
            elif p.kind == "ink":
                pygame.draw.circle(o, (*p.color, int(230 * clamp(u * 1.5))), (int(sx), int(sy)), max(1, int(p.size * (0.5 + 0.5 * u))))
            elif p.kind == "flame":
                pygame.draw.circle(o, (*p.color, int(220 * u)), (int(sx), int(sy)), max(1, int(p.size * u + 1)))
            else:
                pygame.draw.circle(o, (*p.color, int(200 * u)), (int(sx), int(sy)), max(1, int(p.size * (0.6 + 0.4 * u))))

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
            for off, frac in ((7, 0.30), (13, 0.16), (-6, 0.22)):
                pygame.draw.line(self.over, (*s.color, int(a * frac)),
                                 (p0[0] + nx * off, p0[1] + ny * off), (end[0] + nx * off, end[1] + ny * off), max(1, w // 3))
            pygame.draw.line(self.over, (*s.color, a), p0, end, w)
            pygame.draw.line(self.over, (255, 255, 255, int(a * 0.8)), p0, end, max(1, w // 4))

    def _draw_focus_lines(self, arena: ArenaSnapshot, cx: float, cy: float) -> None:
        if self.focus is None:
            return
        fx, fy, col = self.focus[0] - cx, self.focus[1] - cy, self.focus[2]
        r = random.Random(arena.tick // 2)
        for _ in range(26):
            a = r.uniform(0, TAU)
            d0 = r.uniform(70, 150)
            d1 = d0 + r.uniform(90, 330)
            pygame.draw.line(self.over, (*col, r.randint(60, 130)), pol(fx, fy, a, d0), pol(fx, fy, a, d1), r.choice((1, 2, 2, 3)))

    def _draw_callouts(self, surf: pygame.Surface, cx: float, cy: float) -> None:
        placed: List[pygame.Rect] = []
        for c in self.callouts:
            age = c.max_life - c.life
            pop = 1.0 + 0.22 * clamp(1 - age / 7.0)
            size = min(40, max(14, int(c.size * 0.80 * pop) // 2 * 2))
            a = int(255 * clamp(c.life / 18.0))
            sx = clamp(c.x - cx, 92, ARENA_WIDTH - 92)
            sy = clamp(c.y - cy, 122, ARENA_HEIGHT - 58)
            f = get_font(size, "brush", True)
            tw, th = f.size(c.text)
            rect = pygame.Rect(0, 0, tw + 12, th + 6)
            rect.center = (int(sx), int(sy))
            # Stagger vertically if colliding with an existing callout rect
            for _attempt in range(5):
                hit = next((pr for pr in placed if rect.colliderect(pr)), None)
                if hit is None:
                    break
                if hit.top - rect.height - 4 >= 116:
                    rect.bottom = hit.top - 4
                else:
                    rect.top = min(ARENA_HEIGHT - 50 - rect.height, hit.bottom + 4)
            rect.clamp_ip(pygame.Rect(16, 114, ARENA_WIDTH - 32, ARENA_HEIGHT - 166))
            placed.append(rect)
            self.text_outlined(surf, c.text, size, c.color, c.outline, rect.center, "center", "brush", True, a)

    # ----------------------------------------------------------- F2 debug layer
    def _ai_delay_label(self, telemetry: TelemetrySnapshot) -> str:
        ms = int(telemetry.effective_delay_ms)
        return "-0ms 实时作弊" if ms <= 0 else f"AI视角 (-{ms}ms)"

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
            pygame.draw.polygon(u, (*base, 46 if active else 20), pts)
            pygame.draw.lines(u, (*base, 150 if active else 80), True, pts, 1)

    def _draw_debug_over(
        self, arena: ArenaSnapshot, view_fighters: Tuple[FighterSnapshot, FighterSnapshot],
        telemetry: TelemetrySnapshot, cx: float, cy: float,
    ) -> None:
        o = self.over
        a_w, b_w = arena.fighters
        a, b = view_fighters
        blocked = line_intersects_any_pillar(a_w.x, a_w.y, b_w.x, b_w.y, floor_id=a_w.floor)
        lcol = C["red_parry"] if blocked else C["hp_green"]
        dashed_line(o, (*lcol, 200), (a.x, a.y), (b.x, b.y), 10, 7, 2)
        mx, my = (a.x + b.x) / 2, (a.y + b.y) / 2
        dist = math.hypot(a_w.x - b_w.x, a_w.y - b_w.y)
        label = f"{'LOS 被障碍遮挡' if blocked else 'LOS 通畅'} · {int(dist)}px"
        los_pos = [clamp(mx, 90, ARENA_WIDTH - 90), clamp(my - 18, 120, ARENA_HEIGHT - 56)]

        layout = get_floor_layout(a_w.floor)
        for px, py, pr in layout.pillars:
            pygame.draw.circle(o, (*lcol, 70), (int(px - cx), int(py - cy)), int(pr + 6), 1)
        for w in layout.walls:
            pygame.draw.rect(o, (*lcol, 95), (int(w.x - cx - 2), int(w.y - cy - 2), int(w.w + 4), int(w.h + 4)), 1)

        g_w = telemetry.ghost_fighter
        if g_w is None:
            self._debug_tag(o, label, (los_pos[0], los_pos[1]), lcol)
            return
        g = _shift_fighter(g_w, cx, cy)
        ghost_col = C["red_parry"] if telemetry.effective_delay_ms <= 0 else C["ghost_tint"]
        gx, gy = g.x, g.y
        pygame.draw.circle(o, (*ghost_col, 44), (int(gx), int(gy)), 22)
        dashed_circle(o, (*ghost_col, 235), (gx, gy), 22, 2, 18, self.frame * 0.02)
        dashed_circle(o, (*ghost_col, 150), (gx, gy), 30, 1, 22, -self.frame * 0.02)
        hx, hy = pol(gx, gy, g.facing, 24)
        tip = pol(gx, gy, g.facing, 70)
        dashed_line(o, (*ghost_col, 230), (hx, hy), tip, 6, 4, 3)
        arrow_head(o, (*ghost_col, 240), tip, g.facing, 8)
        real = view_fighters[g.fighter_id] if g.fighter_id in (0, 1) else a
        d = math.hypot(real.x - gx, real.y - gy)
        if d > 50:
            ang = math.atan2(real.y - gy, real.x - gx)
            p0 = pol(gx, gy, ang, 24)
            p1 = pol(real.x, real.y, ang + math.pi, 24)
            dotted_line(o, (*ghost_col, 230), p0, p1, 10, 2)
            arrow_head(o, (*ghost_col, 240), p1, ang, 11)
        g_pos = (clamp(gx, 80, ARENA_WIDTH - 80), clamp(gy - 40, 120, ARENA_HEIGHT - 56))
        if abs(los_pos[0] - g_pos[0]) < 150 and abs(los_pos[1] - g_pos[1]) < 28:
            los_pos[1] = clamp(g_pos[1] - 28 if g_pos[1] > 152 else g_pos[1] + 28, 120, ARENA_HEIGHT - 56)
        self._debug_tag(o, label, (los_pos[0], los_pos[1]), lcol)
        self._debug_tag(o, self._ai_delay_label(telemetry), g_pos, ghost_col)
        spec = WHITE_1
        half = math.radians(spec.arc_deg) / 2
        pts = [(gx, gy)] + arc_pts(gx, gy, spec.range_px, g.facing - half, g.facing + half, 16)
        pygame.draw.lines(o, (*ghost_col, 120), True, pts, 1)

    def _debug_tag(self, surf: pygame.Surface, s: str, pos: Point, color: Color) -> None:
        f = get_font(13, "ui", True)
        w, h = f.size(s)
        rect = pygame.Rect(0, 0, w + 14, h + 6)
        rect.center = (int(pos[0]), int(pos[1]))
        pygame.draw.rect(surf, (*C["paper_card"], 235), rect, border_radius=3)
        pygame.draw.rect(surf, (*C["ink_light"], 255), rect, 1, border_radius=3)
        pygame.draw.rect(surf, (*color, 255), (rect.x, rect.y, 4, rect.h), border_radius=2)
        self.text(surf, s, 13, C["ink_dark"], rect.center, "center", "ui", True)

    # ----------------------------------------------------------- Minimap
    def _draw_minimap(
        self, out: pygame.Surface, arena: ArenaSnapshot, layout: FloorLayout,
        telemetry: TelemetrySnapshot, cx: float, cy: float,
    ) -> None:
        mm = self._minimap_surf
        mm.fill((0, 0, 0, 0))
        pygame.draw.rect(mm, (*C["paper_card"], 212), (0, 0, MINIMAP_W, MINIMAP_H), border_radius=4)
        pygame.draw.rect(mm, (*C["ink_mid"], 190), (0, 0, MINIMAP_W, MINIMAP_H), 1, border_radius=4)

        fx, fy, fw, fh = get_floor_world_rect(layout.floor_id)
        pad = 10
        sc = min((MINIMAP_W - pad * 2) / max(1.0, fw), (MINIMAP_H - pad * 2) / max(1.0, fh))
        ox = (MINIMAP_W - fw * sc) * 0.5 - fx * sc
        oy = (MINIMAP_H - fh * sc) * 0.5 - fy * sc

        def mp(wx: float, wy: float) -> Tuple[int, int]:
            return (int(round(wx * sc + ox)), int(round(wy * sc + oy)))

        if layout.shape == "circle":
            mcx, mcy = mp(ARENA_CENTER[0], ARENA_CENTER[1])
            pygame.draw.circle(mm, (*C["ink_wash"], 200), (mcx, mcy), max(2, int(ARENA_RADIUS * sc)))
            pygame.draw.circle(mm, C["ink_mid"], (mcx, mcy), max(2, int(ARENA_RADIUS * sc)), 1)
        else:
            bx, by, bw, bh = layout.bounds
            mr = pygame.Rect(int(bx * sc + ox), int(by * sc + oy), max(2, int(bw * sc)), max(2, int(bh * sc)))
            pygame.draw.rect(mm, (*C["ink_wash"], 200), mr, border_radius=2)
            pygame.draw.rect(mm, C["ink_mid"], mr, 1, border_radius=2)

        for b in layout.bamboos:
            pygame.draw.circle(mm, (*C["bamboo_fill"], 150), mp(b.x, b.y), max(3, int(b.radius * sc)))
        for px, py, pr in layout.pillars:
            pygame.draw.circle(mm, C["pillar_rim"], mp(px, py), max(2, int(pr * sc)))
        for w in layout.walls:
            pygame.draw.rect(mm, C["wall_fill"], (int(w.x * sc + ox), int(w.y * sc + oy), max(2, int(w.w * sc)), max(2, int(w.h * sc))))

        # Portals
        p1_fl, p2_fl = arena.fighters[0].floor, arena.fighters[1].floor
        for pt in layout.portals:
            leads = p1_fl != p2_fl and (
                pt.target_floor == p2_fl
                or (p2_fl > p1_fl and pt.target_floor > p1_fl)
                or (p2_fl < p1_fl and pt.target_floor < p1_fl)
            )
            pygame.draw.circle(mm, C["red_parry"] if leads else C["portal_gold"], mp(pt.x, pt.y), 4)

        # Active Soul Blooms & Blade Shrines
        for bl in arena.blooms:
            if bl.floor == layout.floor_id and bl.active:
                pygame.draw.circle(mm, C["bloom_jade"], mp(bl.x, bl.y), 3)
        for sh in arena.shrines:
            if sh.floor == layout.floor_id and sh.active:
                sx, sy = mp(sh.x, sh.y)
                pygame.draw.polygon(mm, C["ochre_gold"], [(sx, sy - 4), (sx + 4, sy), (sx, sy + 4), (sx - 4, sy)])

        # Camera viewport box
        vr = pygame.Rect(int(cx * sc + ox), int(cy * sc + oy), int(ARENA_WIDTH * sc), int(ARENA_HEIGHT * sc))
        pygame.draw.rect(mm, (*C["ink_dark"], 110), vr, 1)

        # Fighters (enemy hidden when in stealth!)
        f0, f1 = arena.fighters
        if f1.floor == layout.floor_id and (not f1.in_stealth or telemetry.debug_overlay):
            p2 = mp(f1.x, f1.y)
            pygame.draw.circle(mm, C["paper_card"], p2, 5)
            pygame.draw.circle(mm, C["p2_accent"], p2, 4)
        p1 = mp(f0.x, f0.y)
        pygame.draw.circle(mm, C["paper_card"], p1, 5)
        pygame.draw.circle(mm, C["p1_accent"], p1, 4)

        mx0 = ARENA_WIDTH - MINIMAP_W - 12
        my0 = ARENA_HEIGHT - MINIMAP_H - 12
        out.blit(mm, (mx0, my0))
        self.text_outlined(out, layout.name_cn, 11, C["ink_dark"], C["paper_card"], (mx0 + MINIMAP_W // 2, my0 - 9), "center", "ui", True)

    # ----------------------------------------------------------- HUD
    def _hbar(self, surf, rect, frac, fill, back=None, border=None, trail=None, trail_color=(235, 225, 210)) -> None:
        rect = pygame.Rect(rect)
        back = back or C["ink_wash"]
        pygame.draw.rect(surf, back, rect, border_radius=rect.height // 2)
        if trail is not None and trail > frac:
            tw = int(rect.width * clamp(trail))
            pygame.draw.rect(surf, trail_color, (rect.x, rect.y, tw, rect.height), border_radius=rect.height // 2)
        w = int(rect.width * clamp(frac))
        if w > 0:
            pygame.draw.rect(surf, fill, (rect.x, rect.y, w, rect.height), border_radius=rect.height // 2)
            hl = pygame.Rect(rect.x + 2, rect.y + 1, max(0, w - 4), max(1, rect.height // 3))
            if hl.width > 0:
                pygame.draw.rect(surf, mix(fill, (255, 255, 255), 0.35), hl, border_radius=max(1, hl.height // 2))
        pygame.draw.rect(surf, border or C["ink_dark"], rect, 2 if rect.height >= 12 else 1, border_radius=rect.height // 2)

    def _card(self, surf, rect, title: Optional[str] = None, accent: Optional[Color] = None) -> None:
        rect = pygame.Rect(rect)
        pygame.draw.rect(surf, C["paper_card"], rect, border_radius=3)
        pygame.draw.rect(surf, C["ink_wash"], rect, 1, border_radius=3)
        if title:
            pygame.draw.rect(surf, accent or C["vermilion"], (rect.x + 10, rect.y + 9, 7, 7), border_radius=1)
            self.text(surf, title, 13, C["ink_mid"], (rect.x + 24, rect.y + 5), "topleft", "ui", True)

    def _draw_arena_hud(self, out: pygame.Surface, arena: ArenaSnapshot, tel: TelemetrySnapshot) -> None:
        for idx in (0, 1):
            f = arena.fighters[idx]
            left = idx == 0
            x0 = 20 if left else ARENA_WIDTH - 20 - 300
            w = 300
            out.blit(self._hud_plate_surf, (x0 - 8, 8))
            acc = C["ink_dark"] if left else C["vermilion"]
            self.text(out, self.NAMES[idx], 17, acc, (x0 + (0 if left else w), 12), "topleft" if left else "topright", "brush", True)
            if tel.game_mode == GameMode.DUEL_1V1:
                for k in range(2):
                    sx = x0 + (130 + k * 24 if left else w - 130 - k * 24 - 18)
                    won = arena.scores[idx] > k
                    r = pygame.Rect(sx, 14, 18, 18)
                    pygame.draw.rect(out, C["red_parry"] if won else C["ink_wash"], r, border_radius=3)
                    pygame.draw.rect(out, C["ink_dark"], r, 2, border_radius=3)
                    if won:
                        self.text(out, "胜", 12, C["paper_card"], r.center, "center", "brush", True)
            bar = pygame.Rect(x0, 38, w, 18)
            hpf = f.hp / max(1.0, f.max_hp)
            hcol = mix(C["hp_red"], C["hp_green"], clamp((hpf - 0.15) / 0.5))
            self._draw_bar_dir(out, bar, hpf, hcol, left, trail=self.hp_trail[idx] / max(1.0, f.max_hp))
            self.text(out, f"{int(max(0, f.hp))}", 12, C["paper_card"],
                      (bar.x + 8, bar.centery) if left else (bar.right - 8, bar.centery),
                      "midleft" if left else "midright", "ui", True)
            self._draw_bar_dir(out, pygame.Rect(x0, 60, w, 9), f.stamina / max(1.0, f.max_stamina), C["stamina_gold"], left)
            rage_full = f.rage >= f.max_rage - 1e-3
            rcol = C["rage_flame"] if not rage_full else mix(C["rage_flame"], C["blue_tier2"], 0.5 + 0.5 * math.sin(self.frame * 0.3))
            self._draw_bar_dir(out, pygame.Rect(x0, 72, w, 9), f.rage / max(1.0, f.max_rage), rcol, left)
            if f.max_aegis > 0.0:
                af = f.aegis / max(1.0, f.max_aegis)
                acol = C["red_parry"] if f.aegis_broken_ticks > 0 else C["aegis_silver"]
                aplate = pygame.Rect(x0 - 8, 118, w + 16, 30)
                pygame.draw.rect(out, C["paper_card"], aplate, border_radius=3)
                pygame.draw.rect(out, C["ink_light"], aplate, 1, border_radius=3)
                self._draw_bar_dir(out, pygame.Rect(x0, 122, w, 10), af, acol, left)
                albl = "罡气已破 · 易伤!" if f.aegis_broken_ticks > 0 else f"征神罡气 {int(f.aegis)}/{int(f.max_aegis)}"
                self.text(out, albl, 11, C["aegis_rim"], (x0 + w // 2, 140), "center", "ui", True)

            # Skill badges with real recharge/CD feedback on Q grapple!
            max_g = 4 if "pojun" in f.souljades else GRAPPLE_MAX_CHARGES
            badges = (
                (f"Q索{f.grapple_charges}", f.grapple_charges <= 0 or f.grapple_cd > 0, f.grapple_cd, GRAPPLE_COOLDOWN_TICKS, C["grapple_cyan"],
                 (1.0 - f.grapple_recharge_ticks / max(1, GRAPPLE_RECHARGE_TICKS)) if f.grapple_charges < max_g else 0.0),
                ("F 拆火", f.break_cd > 0, f.break_cd, BREAK_COOLDOWN_TICKS, C["awaken_flame"], 0.0),
                (f"C药x{f.heal_charges}", f.heal_charges <= 0, 1 if f.heal_charges <= 0 else 0, 1, C["heal_jade"], 0.0),
                ("V 觉醒", not rage_full, 1 if not rage_full else 0, 1, C["awaken_flame"], 0.0),
            )
            for k, (lab, on_cd, cd, tot, col, fill_frac) in enumerate(badges):
                bx = x0 + (k * 75 if left else w - 70 - k * 75)
                r = pygame.Rect(bx, 86, 70, 22)
                if lab.startswith("V") and f.awakened_ticks > 0:
                    pygame.draw.rect(out, C["vermilion"], r, border_radius=3)
                    self.text(out, f"觉醒{f.awakened_ticks // TICK_RATE + 1}s", 11, C["paper_card"], r.center, "center", "ui", True)
                    continue
                pygame.draw.rect(out, C["ink_wash"] if on_cd else C["paper_card"], r, border_radius=3)
                if lab.startswith("Q"):
                    if f.grapple_charges <= 0 and fill_frac > 0:
                        pygame.draw.rect(out, mix(col, C["paper_card"], 0.65), (r.x, r.y, int(r.w * clamp(fill_frac)), r.h), border_radius=3)
                    elif on_cd and tot > 1:
                        cw = int(r.w * (1 - clamp(cd / tot)))
                        pygame.draw.rect(out, mix(col, C["paper_card"], 0.72), (r.x, r.y, cw, r.h), border_radius=3)
                    elif f.grapple_charges < max_g and fill_frac > 0:
                        pygame.draw.rect(out, mix(col, C["paper_card"], 0.72), (r.x, r.bottom - 3, int(r.w * clamp(fill_frac)), 3))
                elif on_cd and tot > 1:
                    cw = int(r.w * (1 - clamp(cd / tot)))
                    pygame.draw.rect(out, mix(col, C["paper_card"], 0.72), (r.x, r.y, cw, r.h), border_radius=3)
                pygame.draw.rect(out, C["ink_light"] if on_cd else C["ink_mid"], r, 1, border_radius=3)
                if not on_cd:
                    pygame.draw.circle(out, C["vermilion"], (r.x + 7, r.y + 7), 2)
                self.text(out, lab, 11, C["ink_mid"] if on_cd else C["ink_dark"], r.center, "center", "ui", True)

        # Center timer seal + 6-floor Sunset Pavilion strip (fits strictly between HUD plates!)
        secs = max(0, math.ceil(arena.time_left_ticks / TICK_RATE))
        cx, cy = ARENA_WIDTH // 2, 32
        pygame.draw.circle(out, C["paper_card"], (cx, cy), 24)
        pygame.draw.circle(out, C["ink_mid"], (cx, cy), 24, 1)
        pygame.draw.circle(out, C["vermilion"], (cx, cy), 20, 1)
        self.text(out, f"{secs}", 24, C["red_parry"] if secs <= 10 else C["ink_dark"], (cx, cy - 1), "center", "brush", True)
        if tel.game_mode == GameMode.SHOWDOWN_PVE:
            hdr_sub = f"征神第 {tel.showdown_stage}/{tel.showdown_total_stages} 关 · {tel.showdown_boss_name}"
        elif tel.game_mode == GameMode.DOJO_TUTORIAL:
            hdr_sub = "武道试招 · 极速道场"
        else:
            hdr_sub = f"第 {arena.round_index} 回合 · BO3"
        self.text_outlined(out, hdr_sub, 12, C["ink_dark"], C["paper_card"], (cx, 64), "center", "ui", True)

        p1_fl, p2_fl = arena.fighters[0].floor, arena.fighters[1].floor
        fw, fgap = 42, 3
        fx0 = cx - (NUM_FLOORS * fw + (NUM_FLOORS - 1) * fgap) // 2
        for fid in range(NUM_FLOORS):
            fr = pygame.Rect(fx0 + fid * (fw + fgap), 76, fw, 20)
            is_p1 = fid == p1_fl
            pygame.draw.rect(out, C["ink_dark"] if is_p1 else C["paper_card"], fr, border_radius=3)
            pygame.draw.rect(out, C["ink_dark"] if is_p1 else C["ink_light"], fr, 1, border_radius=3)
            self.text(out, FLOOR_LAYOUTS[fid].short_tag, 11, C["paper_card"] if is_p1 else C["ink_mid"], fr.center, "center", "ui", is_p1)
            if fid == p2_fl:
                pygame.draw.circle(out, C["red_parry"], (fr.right - 5, fr.y + 5), 4)

        # Dojo banner or ready banner (never shown behind round/match end cards!)
        if not (arena.round_over or arena.match_over):
            if tel.game_mode == GameMode.DOJO_TUTORIAL and tel.dojo_step_title:
                ban = pygame.Rect(ARENA_WIDTH // 2 - 270, 106, 540, 62)
                pygame.draw.rect(out, C["paper_card"], ban, border_radius=4)
                pygame.draw.rect(out, C["ink_light"], ban, 1, border_radius=4)
                pygame.draw.line(out, C["vermilion"], (ban.x + 18, ban.y + 8), (ban.right - 18, ban.y + 8), 2)
                self.text(out, f"{tel.dojo_step_title}   |   {tel.dojo_progress}", 14, C["ink_dark"], (ban.centerx, ban.y + 20), "center", "ui", True)
                self.text(out, tel.dojo_step_hint, 13, C["ink_dark"], (ban.centerx, ban.y + 42), "center", "ui")
            elif tel.ready_ticks > 0:
                ban = pygame.Rect(ARENA_WIDTH // 2 - 140, 116, 280, 44)
                pygame.draw.rect(out, C["paper_card"], ban, border_radius=4)
                pygame.draw.rect(out, C["ink_light"], ban, 1, border_radius=4)
                self.text(out, "比武开始 · 请接招", 24, C["ink_dark"], ban.center, "center", "brush", True)

        if tel.slow_motion:
            self.text_outlined(out, "慢放", 18, C["blue_focus"], C["paper_card"], (cx, 114), "center", "brush")
        if tel.spectator_mode:
            sy = 136 if tel.slow_motion else 114
            sw = get_font(13, "ui", True).size("观战模式 AI vs AI")[0] + 22
            srect = pygame.Rect(cx - sw // 2, sy - 11, sw, 22)
            pygame.draw.rect(out, C["paper_card"], srect, border_radius=3)
            pygame.draw.rect(out, C["ink_light"], srect, 1, border_radius=3)
            self.text(out, "观战模式 AI vs AI", 13, C["vermilion"], (cx, sy), "center", "ui", True)

        # Bottom-left live input pill (width bounded so it never touches the corner minimap!)
        if not tel.spectator_mode and not arena.match_over:
            act_txt = "输入响应: " + (" ".join(tel.active_keys) if tel.active_keys else "就绪 (WASD/左/右/空格/Q+左/C/F/V · ESC暂停)")
            max_pw = ARENA_WIDTH - MINIMAP_W - 42
            act_txt = wrap_cjk_text(act_txt, 12, max_pw - 18, "ui", 1)[0]
            tw = get_font(12, "ui", True).size(act_txt)[0]
            pb = pygame.Rect(14, ARENA_HEIGHT - 32, min(max_pw, tw + 16), 24)
            pygame.draw.rect(out, C["ink_dark"] if tel.active_keys else C["paper_card"], pb, border_radius=3)
            pygame.draw.rect(out, C["ink_light"], pb, 1, border_radius=3)
            self.text(out, act_txt, 12, C["paper_card"] if tel.active_keys else C["ink_mid"], pb.center, "center", "ui", True)

    def _draw_bar_dir(self, out, rect, frac, color, left, trail=None) -> None:
        if left:
            self._hbar(out, rect, frac, color, trail=trail)
        else:
            tmp = pygame.Surface(rect.size, pygame.SRCALPHA)
            self._hbar(tmp, pygame.Rect(0, 0, rect.w, rect.h), frac, color, trail=trail)
            out.blit(pygame.transform.flip(tmp, True, False), rect.topleft)

    # ----------------------------------------------------------- right panel
    def _draw_panel(self, out: pygame.Surface, arena: ArenaSnapshot, tel: TelemetrySnapshot) -> None:
        X = ARENA_WIDTH + 12
        W = PANEL_WIDTH - 22

        r = pygame.Rect(X, 10, W, 58)
        self._card(out, r, accent=C["vermilion"])
        self.text(out, "永劫无间2D", 28, C["ink_dark"], (X + 14, 13), "topleft", "brush", True)
        self.text(out, "· NARAKA 2D ·", 13, C["ink_mid"], (X + 16, 47), "topleft", "ui", True)
        seal = pygame.Rect(r.right - 48, r.y + 9, 40, 40)
        pygame.draw.rect(out, C["vermilion"], seal, border_radius=3)
        pygame.draw.rect(out, C["paper_card"], seal.inflate(-8, -8), 2, border_radius=3)
        self.text(out, "剑", 26, C["paper_card"], seal.center, "center", "brush", True)

        r = pygame.Rect(X, 76, W, 108)
        self._card(out, r, accent=C["indigo"])
        chips = ((AIMode.RULE_FSM, "1 FSM"), (AIMode.CHEAT_0MS, "2 0ms作弊"), (AIMode.FAIR_200MS_PPO, "3 200ms公平PPO"))
        cx = r.x + 10
        for mode, lab in chips:
            w = get_font(12, "ui", True).size(lab)[0] + 14
            cr = pygame.Rect(cx, r.y + 8, w, 22)
            on = tel.ai_mode == mode
            if on:
                col = C["vermilion"] if mode == AIMode.CHEAT_0MS else C["ink_dark"]
                pygame.draw.rect(out, col, cr, border_radius=3)
                self.text(out, lab, 12, C["paper_card"], cr.center, "center", "ui", True)
            else:
                pygame.draw.rect(out, C["ink_wash"], cr, 1, border_radius=3)
                self.text(out, lab, 12, C["ink_mid"], cr.center, "center", "ui", False)
            cx += w + 4
        ms = int(tel.effective_delay_ms)
        badge = pygame.Rect(r.x + 10, r.y + 36, r.w - 20, 48)
        pygame.draw.rect(out, C["paper_panel"], badge, border_radius=3)
        pygame.draw.rect(out, C["ink_wash"], badge, 1, border_radius=3)
        if ms <= 0:
            pulse = 0.5 + 0.5 * math.sin(self.frame * 0.18)
            pygame.draw.rect(out, mix(C["vermilion"], (255, 90, 70), pulse * 0.35), (badge.x, badge.y, 5, badge.h), border_radius=2)
            self.text(out, "0 ms", 32, C["vermilion"], (badge.x + 16, badge.centery), "midleft", "ui", True)
            self.text(out, "读指令作弊", 14, C["vermilion"], (badge.right - 12, badge.centery), "midright", "ui", True)
        else:
            pygame.draw.rect(out, C["indigo"], (badge.x, badge.y, 5, badge.h), border_radius=2)
            self.text(out, f"{ms} ms", 32, C["ink_dark"], (badge.x + 16, badge.centery), "midleft", "ui", True)
            self.text(out, "人类级反应延迟", 14, C["ink_mid"], (badge.right - 12, badge.centery), "midright", "ui", True)
        lbl_txt = wrap_cjk_text(tel.ai_label or "", 12, r.w - 24, "ui", 1)[0] if tel.ai_label else ""
        self.text(out, lbl_txt, 12, C["ink_mid"], (r.x + 12, r.bottom - 18), "topleft", "ui")

        # GRU / Cross-Stage Boss Scouting style readout
        r = pygame.Rect(X, 192, W, 148)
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
            gru_title = "GRU 流派识别（PPO 对手时启用）"
            probs = list(tel.style_probs) + [0.0] * 4
            top = int(clamp(tel.detected_style_idx, 0, 3))
            gru_acc = C["ink_light"]
        self._card(out, r, gru_title, gru_acc)
        for k in range(4):
            y = r.y + 34 + k * 27
            is_top = k == top
            if is_top:
                pygame.draw.rect(out, C["vermilion_wash"], (r.x + 6, y - 3, r.w - 12, 25), border_radius=3)
                pygame.draw.polygon(out, C["vermilion"], [(r.x + 12, y + 9), (r.x + 18, y + 3), (r.x + 24, y + 9), (r.x + 18, y + 15)])
            self.text(out, STYLE_NAMES_CN[k], 13, C["ink_dark"] if is_top else C["ink_mid"], (r.x + 28, y + 9), "midleft", "ui", is_top)
            self._hbar(out, pygame.Rect(r.x + 130, y + 4, 112, 10), probs[k], C["ink_dark"] if is_top else C["ink_light"], border=C["ink_light"])
            self.text(out, f"{int(round(probs[k] * 100))}%", 12, C["ink_dark"], (r.right - 8, y + 9), "midright", "ui", True)

        # AI real-time strategy + cross-stage adaptation banner
        r = pygame.Rect(X, 348, W, 116)
        self._card(out, r, "AI 实时策略 · 反制战术", C["indigo"])
        raw_tactic = tel.counter_tactic_label or "均衡立回观察"
        tactic = wrap_cjk_text(raw_tactic, 12, r.w - 38, "ui", 1)[0]
        tb = pygame.Rect(r.x + 10, r.y + 27, r.w - 20, 21)
        t_col = C["vermilion"] if ("0ms" in raw_tactic or "习战" in raw_tactic or "习得" in raw_tactic) else C["indigo"]
        pygame.draw.rect(out, C["paper_panel"], tb, border_radius=3)
        pygame.draw.rect(out, t_col, (tb.x, tb.y, 5, tb.h), border_radius=2)
        self.text(out, tactic, 12, C["ink_dark"], (tb.x + 10, tb.centery), "midleft", "ui", True)

        has_adapt = bool(
            tel.boss_adapt_label
            and tel.boss_habit_rounds > 0
            and not raw_tactic.startswith("习得(")
        )
        if has_adapt:
            ad_txt = wrap_cjk_text(f"习战: {tel.boss_adapt_label}", 11, r.w - 24, "ui", 1)[0]
            self.text(out, ad_txt, 11, C["vermilion"], (r.x + 12, r.y + 52), "topleft", "ui", True)
            ay0 = r.y + 70
        else:
            ay0 = r.y + 59
        ap = sorted(tel.action_probs, key=lambda p: -p[1])[:2]
        palette = [C["indigo"], C["ink_light"]]
        for k in range(2):
            y = ay0 + k * 21
            if k < len(ap):
                lab, pv = ap[k]
                self.text(out, str(lab), 12, C["ink_dark"], (r.x + 14, y + 7), "midleft", "ui", k == 0)
                self._hbar(out, pygame.Rect(r.x + 116, y + 2, 126, 11), pv, palette[k], border=C["ink_light"])
                self.text(out, f"{int(round(pv * 100))}%", 12, C["ink_dark"], (r.right - 8, y + 7), "midright", "ui", True)
            else:
                self.text(out, "等待决策…" if k == 0 else "—", 12, C["ink_light"], (r.x + 14, y + 7), "midleft")
                self._hbar(out, pygame.Rect(r.x + 116, y + 2, 126, 11), 0.0, C["ink_light"], border=C["ink_light"])

        # DDA slider
        r = pygame.Rect(X, 472, W, 88)
        dda_title = "DDA 智能调难" if tel.deep_ai_active else "DDA 调难（PPO 对手时启用）"
        self._card(out, r, dda_title, C["ochre_gold"] if tel.deep_ai_active else C["ink_light"])
        ob = pygame.Rect(r.right - 62, r.y + 6, 52, 20)
        pygame.draw.rect(out, C["ink_dark"] if tel.dda_enabled else C["paper_card"], ob, border_radius=3)
        pygame.draw.rect(out, C["ink_dark"] if tel.dda_enabled else C["ink_light"], ob, 1, border_radius=3)
        self.text(out, "ON" if tel.dda_enabled else "OFF", 12, C["paper_card"] if tel.dda_enabled else C["ink_mid"], ob.center, "center", "ui", True)
        track = pygame.Rect(r.x + 16, r.y + 42, r.w - 32, 10)
        for xi in range(track.w):
            t = xi / max(1, track.w - 1)
            col = mix(C["hp_green"], C["hp_red"], t)
            if not tel.dda_enabled:
                col = mix(col, C["ink_wash"], 0.7)
            pygame.draw.line(out, col, (track.x + xi, track.y + 1), (track.x + xi, track.bottom - 2))
        pygame.draw.rect(out, C["ink_dark"], track, 2, border_radius=5)
        mx = track.x + int(track.w * clamp(tel.dda_level))
        pygame.draw.polygon(out, C["ink_dark"], [(mx, track.y - 2), (mx - 7, track.y - 12), (mx + 7, track.y - 12)])
        pygame.draw.circle(out, C["paper_card"], (mx, track.centery), 7)
        pygame.draw.circle(out, C["ink_dark"], (mx, track.centery), 7, 3)
        self.text(out, "新手喂招", 12, C["ink_mid"], (track.x, track.bottom + 6), "topleft", "ui", True)
        self.text(out, "流派反制", 12, C["ink_mid"], (track.right, track.bottom + 6), "topright", "ui", True)
        self.text(out, tel.dda_label or "", 13, C["ink_dark"], (r.centerx, track.bottom + 6), "midtop", "ui", True)

        y = 568
        chips2 = (("F1 观战", tel.spectator_mode), ("F2 透视", tel.debug_overlay), ("F3 慢放", tel.slow_motion))
        cx = X
        for lab, on in chips2:
            w = (W - 8 - 62) // 3
            cr = pygame.Rect(cx, y, w, 24)
            pygame.draw.rect(out, C["ink_dark"] if on else C["paper_card"], cr, border_radius=3)
            pygame.draw.rect(out, C["ink_dark"] if on else C["ink_wash"], cr, 1, border_radius=3)
            self.text(out, lab, 12, C["paper_card"] if on else C["ink_mid"], cr.center, "center", "ui", on)
            cx += w + 4
        fps_r = pygame.Rect(cx, y, 58, 24)
        fcol = C["hp_green"] if tel.fps >= 55 else C["dodge_gold"] if tel.fps >= 40 else C["hp_red"]
        pygame.draw.rect(out, C["paper_card"], fps_r, border_radius=3)
        pygame.draw.rect(out, fcol, fps_r, 1, border_radius=3)
        self.text(out, f"{int(round(tel.fps))} FPS", 12, C["ink_dark"], fps_r.center, "center", "ui", True)

        r = pygame.Rect(X, 600, W, 112)
        self._card(out, r, "操作 · 热键", C["ink_mid"])
        yy = r.y + 28
        for ln in ("左键 白白蓝三连/长按蓝蓄  右键 振刀", "空格 蓄转闪  Q+左键 飞索  C 凝血  F 拆火"):
            self.text(out, ln, 12, C["ink_mid"], (r.x + 12, yy), "topleft")
            yy += 17
        legend = "[1/2/3]AI [F1]观战 [F2]透视 [F3]慢放 [F4]DDA [R]重开 [ESC]暂停 [M]主页"
        lf = get_font(12, "ui", True)
        cur = ""
        rows: List[str] = []
        for tok in legend.split(" "):
            trial = (cur + " " + tok).strip()
            if lf.size(trial)[0] > r.w - 24 and cur:
                rows.append(cur)
                cur = tok
            else:
                cur = trial
        rows.append(cur)
        for ln in rows[:3]:
            self.text(out, ln, 12, C["ink_dark"], (r.x + 12, yy + 3), "topleft", "ui", True)
            yy += 17

    # ----------------------------------------------------------- result overlay
    def _draw_result_card(self, out: pygame.Surface, arena: ArenaSnapshot, tel: TelemetrySnapshot) -> None:
        match = arena.match_over
        winner = arena.match_winner if match else arena.round_winner
        wname = "平局" if winner not in (0, 1) else self.NAMES[winner].split(" · ")[0] + " 胜"
        out.blit(self._dim_match_surf if match else self._dim_round_surf, (0, 0))
        w, h = (610, 434) if match else (460, 150)
        card = pygame.Rect(0, 0, w, h)
        card.center = (ARENA_WIDTH // 2, ARENA_HEIGHT // 2)
        pygame.draw.rect(out, (60, 50, 40), card.move(4, 6), border_radius=6)
        pygame.draw.rect(out, C["paper_card"], card, border_radius=6)
        pygame.draw.rect(out, C["ink_light"], card.inflate(-16, -16), 1)
        for ry in (card.y - 8, card.bottom - 6):
            rod = pygame.Rect(card.x - 14, ry, card.w + 28, 14)
            pygame.draw.rect(out, C["ink_dark"], rod, border_radius=7)
            pygame.draw.rect(out, C["blue_tier2"], (rod.x, rod.y, 16, 14), border_radius=7)
            pygame.draw.rect(out, C["blue_tier2"], (rod.right - 16, rod.y, 16, 14), border_radius=7)

        s0, s1 = arena.scores
        wcol = C["p1_accent"] if winner == 0 else C["p2_accent"] if winner == 1 else C["ink_mid"]
        if not match:
            self.text(out, f"第 {arena.round_index} 回合 · {wname}", 36, wcol, (card.centerx, card.y + 42), "center", "brush", True)
            self.text(out, f"BO3 比分  {s0} : {s1}", 24, C["ink_dark"], (card.centerx, card.y + 90), "center", "ui", True)
            self.text(out, "下一回合即将开始…", 14, C["ink_mid"], (card.centerx, card.y + 124), "center")
            return

        is_showdown = tel.game_mode == GameMode.SHOWDOWN_PVE
        is_dojo = tel.game_mode == GameMode.DOJO_TUTORIAL
        is_campaign_clear = is_showdown and winner == 0 and tel.showdown_stage >= tel.showdown_total_stages
        if is_showdown:
            top_sub = "征神终章" if is_campaign_clear else f"征神第 {tel.showdown_stage}/{tel.showdown_total_stages} 关"
            headline = "登顶落日武阁 · 通关!" if is_campaign_clear else ("折戟落日武阁" if winner != 0 else wname)
            pill_txt = (
                f"全破 {tel.showdown_total_stages}/{tel.showdown_total_stages} 关"
                if is_campaign_clear
                else f"首领 · {tel.showdown_boss_name}"
            )
            restart_lbl = "[R] 重开征神" if is_campaign_clear else "[R] 再战本关"
        elif is_dojo:
            top_sub = "武道试招"
            headline = "四步试招已成"
            pill_txt = "道场通关"
            restart_lbl = "[R] 再练一遍"
        else:
            top_sub = "决战终局"
            headline = wname
            pill_txt = f"BO3  {s0} : {s1}"
            restart_lbl = "[R] 再来一局"

        self.text(out, top_sub, 17, C["ink_mid"], (card.centerx, card.y + 26), "center", "brush", True)
        self.text(out, headline, 40 if is_campaign_clear else 44, wcol, (card.centerx, card.y + 68), "center", "brush", True)
        pill_w = max(168, get_font(20, "ui", True).size(pill_txt)[0] + 40)
        sc = pygame.Rect(0, 0, pill_w, 40)
        sc.center = (card.centerx, card.y + 122)
        pygame.draw.rect(out, C["ink_dark"], sc, border_radius=20)
        self.text(out, pill_txt, 20, C["paper_card"], sc.center, "center", "ui", True)
        pygame.draw.line(out, C["ink_light"], (card.x + 36, card.y + 152), (card.right - 36, card.y + 152), 1)

        rv = tel.latest_review
        y = card.y + 162
        footer_top = card.bottom - 62
        if tel.coach_status == "ready" and rv is not None:
            self.text(out, f"【{rv.title}】" if rv.title else "【武评】", 17, C["red_parry"], (card.x + 32, y), "topleft", "brush", True)
            y += 26
            for ln in self.wrap(rv.wuxia_comment, 15, card.w - 64, "brush", 3):
                if y + 22 > footer_top - 44:
                    break
                self.text(out, ln, 15, C["ink_dark"], (card.x + 32, y), "topleft", "brush")
                y += 22
            y += 6
            for tip in list(rv.tactical_tips)[:3]:
                if y + 18 > footer_top - 4:
                    break
                wrapped = self.wrap(tip, 13, card.w - 92, "ui", max_lines=2)
                pygame.draw.circle(out, C["red_parry"], (card.x + 40, y + 8), 3)
                for ln in wrapped:
                    if y + 18 > footer_top - 2:
                        break
                    self.text(out, ln, 13, C["ink_mid"], (card.x + 52, y), "topleft")
                    y += 18
                y += 3
        else:
            dots = "." * (1 + (self.frame // 14) % 3)
            self.text(out, f"复盘推演中{dots}", 22, C["ink_mid"], (card.centerx, card.y + 238), "center", "brush", True)
            self.text(out, "教练正在回看你的每一次出刀", 14, C["ink_light"], (card.centerx, card.y + 270), "center")

        pygame.draw.line(out, C["ink_light"], (card.x + 36, footer_top), (card.right - 36, footer_top), 1)
        pygame.draw.rect(out, C["paper_panel"], RESULT_CARD_REPORT_BTN, border_radius=18)
        pygame.draw.rect(out, C["ink_dark"], RESULT_CARD_REPORT_BTN, 2, border_radius=18)
        self.text(out, "[H] 打开HTML战报", 13, C["ink_dark"], RESULT_CARD_REPORT_BTN.center, "center", "ui", True)
        pygame.draw.rect(out, C["p1_accent"], RESULT_CARD_RESTART_BTN, border_radius=18)
        pygame.draw.rect(out, C["ink_dark"], RESULT_CARD_RESTART_BTN, 2, border_radius=18)
        self.text(out, restart_lbl, 13, C["paper_card"], RESULT_CARD_RESTART_BTN.center, "center", "ui", True)
        pygame.draw.rect(out, C["paper_panel"], RESULT_CARD_MENU_BTN, border_radius=18)
        pygame.draw.rect(out, C["ink_dark"], RESULT_CARD_MENU_BTN, 2, border_radius=18)
        self.text(out, "[M] 返回主页", 13, C["ink_dark"], RESULT_CARD_MENU_BTN.center, "center", "ui", True)
