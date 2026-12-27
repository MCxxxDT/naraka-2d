"""Light Xuan-paper & ink-wash renderer for BLADE-MIND (1280x720, pure view layer).

Consumes ONLY ``ArenaSnapshot`` + ``list[CombatEvent]`` + ``TelemetrySnapshot``.
Contains zero simulation logic: every effect is derived from snapshot fields and events.
"""

from __future__ import annotations

import glob
import math
import os
import random
from collections import deque
from typing import Deque, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pygame

from blade_mind.core.config import (
    ARENA_CENTER,
    ARENA_HEIGHT,
    ARENA_RADIUS,
    ARENA_WIDTH,
    BREAK_RADIUS,
    BLUE_1,
    BLUE_2,
    BREAK_COOLDOWN_TICKS,
    CHARGE_TIER1_TICKS,
    CHARGE_TIER2_TICKS,
    COLOR_PALETTE,
    EXECUTION_SPEC,
    GRAPPLE_COOLDOWN_TICKS,
    GRAPPLE_MAX_CHARGES,
    GRAPPLE_MAX_RANGE,
    HEAL_AMOUNT,
    MAX_HP,
    PANEL_WIDTH,
    resolve_project_path,
    PARRY_ARC_DEG,
    PILLAR_POSITIONS,
    PILLAR_RADIUS,
    STYLE_NAMES_CN,
    TICK_RATE,
    ULT_RADIUS,
    WHITE_1,
    WHITE_2,
    WHITE_3,
    WINDOW_HEIGHT,
    WINDOW_WIDTH,
)
from blade_mind.client.input_handler import (
    RESULT_CARD_MENU_BTN,
    RESULT_CARD_REPORT_BTN,
    RESULT_CARD_RESTART_BTN,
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
    TelemetrySnapshot,
)
from blade_mind.core.world_map import FLOOR_LAYOUTS, FloorLayout, get_floor_layout

C = COLOR_PALETTE
Color = Tuple[int, int, int]
TAU = math.tau
Point = Tuple[float, float]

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
# Direct font-file fallbacks for systems where pygame's name matching misses
# installed CJK fonts (e.g. Linux Noto Sans CJK .ttc collections).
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
# Optional bundled calligraphy fonts (OFL-licensed, e.g. Ma Shan Zheng).
# Drop the .ttf files into assets/fonts/ and title/brush text picks them up
# automatically; when absent, system CJK fonts are used as before.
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
# Static background (cached once per process)
# ---------------------------------------------------------------------------
_bg_cache: Dict[str, pygame.Surface] = {}


def _paper_texture(w: int, h: int, base: Color, seed: int) -> pygame.Surface:
    rng = np.random.default_rng(seed)
    grain = rng.normal(0.0, 2.0, (w, h))
    low_small = rng.normal(0.0, 1.0, (w // 20 + 2, h // 20 + 2))
    low_surf = pygame.surfarray.make_surface(np.clip(128 + low_small * 40, 0, 255).astype(np.uint8)[:, :, None].repeat(3, 2))
    low = pygame.transform.smoothscale(low_surf, (w, h))
    low_arr = (pygame.surfarray.array3d(low)[:, :, 0].astype(np.float64) - 128.0) / 40.0
    lum = grain + low_arr * 2.4
    arr = np.empty((w, h, 3), dtype=np.float64)
    for ch in range(3):
        arr[:, :, ch] = base[ch] + lum
    surf = pygame.surfarray.make_surface(np.clip(arr, 0, 255).astype(np.uint8))
    # long paper fibers
    fib = pygame.Surface((w, h), pygame.SRCALPHA)
    r = random.Random(seed)
    for _ in range(int(w * h / 1600)):
        x, y = r.uniform(0, w), r.uniform(0, h)
        a = r.uniform(0, TAU)
        ln = r.uniform(6, 26)
        col = (150, 135, 110, r.randint(10, 26)) if r.random() < 0.7 else (255, 252, 242, r.randint(18, 40))
        pygame.draw.line(fib, col, (x, y), pol(x, y, a, ln), 1)
    surf.blit(fib, (0, 0))
    return surf.convert()


def _mountain_layer(w: int, h: int, seed: int, base_y: float, amp: float, color: Color, alpha: int, flip: bool = False) -> pygame.Surface:
    r = random.Random(seed)
    ph = [r.uniform(0, TAU) for _ in range(4)]
    layer = pygame.Surface((w // 4, h // 4), pygame.SRCALPHA)
    lw, lh = layer.get_size()
    for x in range(lw):
        xx = x / lw
        ridge = base_y / 4 - amp / 4 * (
            0.55 * math.sin(xx * 5.0 + ph[0]) + 0.3 * math.sin(xx * 11.0 + ph[1]) + 0.18 * math.sin(xx * 23.0 + ph[2]) + 0.6
        )
        top = int(ridge)
        for y in range(max(top, 0), lh):
            fade = clamp(1.0 - (y - top) / (lh * 0.55 if lh else 1))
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
    """Red-lacquer hall column (1F/2F) or stone-lion pillar (3F)."""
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
    else:  # stone lion: mane petals + face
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


def _build_background() -> pygame.Surface:
    W, H = WINDOW_WIDTH, WINDOW_HEIGHT
    bg = pygame.Surface((W, H))
    arena_tex = _paper_texture(ARENA_WIDTH, ARENA_HEIGHT, C["paper_bg"], 11)
    bg.blit(arena_tex, (0, 0))

    # distant ink-wash mountains (top + bottom corners)
    for i, (base, amp, col, al) in enumerate(
        [(80, 110, (150, 148, 142), 120), (130, 90, (120, 118, 114), 110), (175, 70, (90, 90, 90), 95)]
    ):
        bg.blit(_mountain_layer(ARENA_WIDTH, ARENA_HEIGHT, 31 + i, base, amp, col, al), (0, 0))
    for i, (base, amp, col, al) in enumerate([(100, 90, (140, 138, 132), 110), (150, 70, (100, 100, 100), 85)]):
        bg.blit(_mountain_layer(ARENA_WIDTH, ARENA_HEIGHT, 71 + i, base, amp, col, al, flip=True), (0, 0))

    # arena disc: rice-paper pool with ink-wash vignette
    cx, cy = int(ARENA_CENTER[0]), int(ARENA_CENTER[1])
    disc = pygame.Surface((ARENA_WIDTH, ARENA_HEIGHT), pygame.SRCALPHA)
    R = int(ARENA_RADIUS)
    for k in range(24):
        t = k / 23
        col = mix(C["paper_card"], C["ink_wash"], t ** 2.2)
        pygame.draw.circle(disc, (*col, 238), (cx, cy), int(R * (1 - t * 0.0) - (23 - k) * 0), 0) if False else None
    pygame.draw.circle(disc, (*C["paper_card"], 232), (cx, cy), R)
    for k in range(14):
        t = k / 13
        pygame.draw.circle(disc, (*C["ink_wash"], int(14 * t)), (cx, cy), int(R - 38 * (1 - t)), 14)
    bg.blit(disc, (0, 0))

    # decorative inner geometry (octagon, concentric rings, faint cross)
    deco = pygame.Surface((ARENA_WIDTH, ARENA_HEIGHT), pygame.SRCALPHA)
    oct_pts = [pol(cx, cy, TAU * i / 8 + math.pi / 8, 235) for i in range(8)]
    pygame.draw.polygon(deco, (*C["ink_light"], 90), oct_pts, 2)
    oct_pts2 = [pol(cx, cy, TAU * i / 8, 110) for i in range(8)]
    pygame.draw.polygon(deco, (*C["ink_light"], 70), oct_pts2, 1)
    pygame.draw.circle(deco, (*C["ink_light"], 70), (cx, cy), 300, 1)
    pygame.draw.circle(deco, (*C["ink_light"], 60), (cx, cy), 70, 1)
    for i in range(8):
        a = TAU * i / 8 + math.pi / 8
        pygame.draw.line(deco, (*C["ink_light"], 40), pol(cx, cy, a, 72), pol(cx, cy, a, 235), 1)
    # spawn markers (ink dots)
    for sx, sy in ((300, 360), (660, 360)):
        pygame.draw.circle(deco, (*C["ink_mid"], 70), (sx, sy), 30, 1)
        pygame.draw.circle(deco, (*C["ink_mid"], 70), (sx, sy), 4)
    bg.blit(deco, (0, 0))

    # brush-stroke ring (enso) with dry-brush tapering
    ring = pygame.Surface((ARENA_WIDTH, ARENA_HEIGHT), pygame.SRCALPHA)
    rr = random.Random(5)
    for pas in range(4):
        jitter = rr.uniform(-1.8, 1.8)
        start = rr.uniform(0, TAU)
        span = TAU * (0.97 if pas == 0 else rr.uniform(0.7, 0.95))
        steps = 220
        prev = None
        for i in range(steps + 1):
            u = i / steps
            a = start + span * u
            rad = R + jitter + math.sin(a * 5 + pas) * 1.4
            w = max(1, int((6.5 - pas * 1.3) * (1.0 - 0.85 * u ** 3) * (0.8 + 0.2 * math.sin(a * 9))))
            alpha = int((165 - pas * 28) * (1.0 - 0.7 * u))
            p = pol(cx, cy, a, rad)
            if prev is not None:
                pygame.draw.line(ring, (*C["ink_dark"], max(20, alpha)), prev, p, w)
            prev = p
    for _ in range(60):  # splatter dots near ring start
        a = rr.uniform(0, TAU)
        p = pol(cx, cy, a, R + rr.uniform(-8, 12))
        pygame.draw.circle(ring, (*C["ink_dark"], rr.randint(40, 110)), (int(p[0]), int(p[1])), rr.randint(1, 2))
    bg.blit(ring, (0, 0))

    # red seal stamp in arena corner
    seal = pygame.Surface((46, 46), pygame.SRCALPHA)
    pygame.draw.rect(seal, (*C["red_parry"], 215), (0, 0, 46, 46), border_radius=5)
    pygame.draw.rect(seal, (*C["paper_card"], 200), (4, 4, 38, 38), 2, border_radius=3)
    f = get_font(26, "brush", True)
    glyph = f.render("武", True, C["paper_card"])
    seal.blit(glyph, glyph.get_rect(center=(23, 24)))
    bg.blit(seal, (ARENA_WIDTH - 70, ARENA_HEIGHT - 74))

    # right telemetry panel
    panel_tex = _paper_texture(PANEL_WIDTH, WINDOW_HEIGHT, C["paper_panel"], 23)
    bg.blit(panel_tex, (ARENA_WIDTH, 0))
    edge = pygame.Surface((26, WINDOW_HEIGHT), pygame.SRCALPHA)
    for x in range(26):
        pygame.draw.line(edge, (60, 50, 40, int(48 * (1 - x / 26) ** 2)), (x, 0), (x, WINDOW_HEIGHT))
    bg.blit(edge, (ARENA_WIDTH, 0))
    pygame.draw.line(bg, C["ink_dark"], (ARENA_WIDTH, 0), (ARENA_WIDTH, WINDOW_HEIGHT), 3)
    pygame.draw.line(bg, C["ink_light"], (ARENA_WIDTH + 5, 0), (ARENA_WIDTH + 5, WINDOW_HEIGHT), 1)
    return bg


def get_background() -> pygame.Surface:
    bg = _bg_cache.get("bg")
    if bg is None:
        bg = _build_background()
        _bg_cache["bg"] = bg
    return bg


# ---------------------------------------------------------------------------
# v2.0 four-floor Sunset Pavilion architectural backgrounds (cached per floor)
# ---------------------------------------------------------------------------
def _get_backdrop() -> pygame.Surface:
    """Arena-sized rice paper + distant ink mountains (no courtyard disc)."""
    bd = _bg_cache.get("backdrop")
    if bd is None:
        bd = _paper_texture(ARENA_WIDTH, ARENA_HEIGHT, C["paper_bg"], 11).copy()
        for i, (base, amp, col, al) in enumerate(
            [(80, 110, (150, 148, 142), 120), (130, 90, (120, 118, 114), 110), (175, 70, (90, 90, 90), 95)]
        ):
            bd.blit(_mountain_layer(ARENA_WIDTH, ARENA_HEIGHT, 31 + i, base, amp, col, al), (0, 0))
        for i, (base, amp, col, al) in enumerate([(100, 90, (140, 138, 132), 110), (150, 70, (100, 100, 100), 85)]):
            bd.blit(_mountain_layer(ARENA_WIDTH, ARENA_HEIGHT, 71 + i, base, amp, col, al, flip=True), (0, 0))
        _bg_cache["backdrop"] = bd
    return bd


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
        # staggered plank joints + grain
        jx = rect.x + r.randint(40, 220)
        while jx < rect.right:
            pygame.draw.line(surf, mix(base, dark, 0.65), (jx, y), (jx, y + h), 1)
            jx += r.randint(180, 330)
        if h > 6:
            for _ in range(4):
                gx = r.randint(rect.x, rect.right - 40)
                pygame.draw.line(surf, mix(base, dark, 0.35), (gx, y + r.randint(3, h - 3)), (gx + r.randint(20, 80), y + r.randint(3, h - 3)), 1)
        y += plank


def _paint_tiles(surf, rect: pygame.Rect, c1: Color, c2: Color, line: Color, tile: int = 40) -> None:
    for iy, y in enumerate(range(rect.y, rect.bottom, tile)):
        for ix, x in enumerate(range(rect.x, rect.right, tile)):
            r = pygame.Rect(x, y, min(tile, rect.right - x), min(tile, rect.bottom - y))
            pygame.draw.rect(surf, c1 if (ix + iy) % 2 == 0 else c2, r)
            pygame.draw.rect(surf, line, r, 1)
            if (ix + iy) % 3 == 0 and r.w == tile and r.h == tile:  # ink flower motif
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


def _paint_wall_rect(surf, w, kind: str) -> None:
    rect = pygame.Rect(int(w.x), int(w.y), int(w.w), int(w.h))
    _shadow(surf, rect, (4, 6), 100, 3)
    if kind == "facade":
        pygame.draw.rect(surf, C["wall_fill"], rect, border_radius=3)
        for k in range(rect.x + 6, rect.right - 4, 14):
            pygame.draw.line(surf, mix(C["wall_fill"], C["wall_rim"], 0.5), (k, rect.y + 2), (k, rect.bottom - 3), 1)
        pygame.draw.rect(surf, C["wall_rim"], rect, 2, border_radius=3)
    elif kind == "screen":  # ink-landscape folding screen
        pygame.draw.rect(surf, (232, 224, 202), rect, border_radius=3)
        n = max(2, rect.w // 36)
        for k in range(1, n):
            x = rect.x + rect.w * k // n
            pygame.draw.line(surf, (150, 130, 100), (x, rect.y + 1), (x, rect.bottom - 2), 1)
        r = random.Random(int(w.x))
        for k in range(5):
            bx = rect.x + 10 + k * rect.w / 5
            pygame.draw.polygon(surf, (110, 112, 112), [(bx, rect.bottom - 4), (bx + 16, rect.y + 6 + r.randint(0, 6)), (bx + 32, rect.bottom - 4)])
        pygame.draw.rect(surf, C["wall_rim"], rect, 3, border_radius=3)
    elif kind == "lattice":  # carved wooden partition
        pygame.draw.rect(surf, mix(C["wall_fill"], (230, 200, 150), 0.25), rect, border_radius=3)
        for k in range(rect.x + 6, rect.right, 10):
            pygame.draw.line(surf, C["wall_rim"], (k, rect.y), (k, rect.bottom), 1)
        for k in range(rect.y + 5, rect.bottom, 8):
            pygame.draw.line(surf, C["wall_rim"], (rect.x, k), (rect.right, k), 1)
        pygame.draw.rect(surf, C["wall_rim"], rect, 3, border_radius=3)
    else:  # long table
        pygame.draw.rect(surf, (148, 104, 66), rect, border_radius=4)
        pygame.draw.rect(surf, (176, 130, 86), rect.inflate(-6, -6), border_radius=3)
        pygame.draw.rect(surf, (74, 50, 32), rect, 2, border_radius=4)
        for k in range(3):  # tea set
            cx = rect.x + 22 + k * (rect.w - 44) // 2
            pygame.draw.circle(surf, (236, 232, 222), (cx, rect.centery), 5)
            pygame.draw.circle(surf, (60, 60, 60), (cx, rect.centery), 5, 1)
    _lbl(surf, w.label, 11, (246, 238, 220), rect.center, "center", "ui")


def _clouds(surf, rect_area: pygame.Rect, n: int, seed: int, alpha: int = 120) -> None:
    layer = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
    r = random.Random(seed)
    for _ in range(n):
        cx = r.randint(rect_area.x, rect_area.right)
        cy = r.randint(rect_area.y, rect_area.bottom)
        for _k in range(5):
            ex = cx + r.randint(-60, 60)
            ey = cy + r.randint(-14, 14)
            pygame.draw.ellipse(layer, (255, 255, 255, alpha), (ex - r.randint(40, 90), ey - r.randint(12, 26), r.randint(80, 180), r.randint(26, 52)))
    surf.blit(soft_blur(layer, 3), (0, 0))


def _build_floor_bg(floor: int) -> pygame.Surface:
    base = get_background()
    layout = get_floor_layout(floor)
    if floor == 0:
        bg = base.copy()
        arena = bg
        _paint_courtyard(arena, layout)
        return bg
    bg = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT))
    bg.blit(base, (ARENA_WIDTH, 0), (ARENA_WIDTH, 0, PANEL_WIDTH, WINDOW_HEIGHT))
    bg.blit(_get_backdrop(), (0, 0))
    tint = pygame.Surface((ARENA_WIDTH, ARENA_HEIGHT), pygame.SRCALPHA)
    tint.fill((*layout.theme_tint, 70))
    bg.blit(tint, (0, 0))
    bx, by, bw, bh = (int(v) for v in layout.bounds)
    rect = pygame.Rect(bx, by, bw, bh)
    if floor == 1:
        _paint_hall(bg, layout, rect)
    elif floor == 2:
        _paint_gallery(bg, layout, rect)
    else:
        _paint_terrace(bg, layout, rect)
    # re-frame the right panel edge (drawn arena content never bleeds over it)
    bg.blit(base, (ARENA_WIDTH, 0), (ARENA_WIDTH, 0, PANEL_WIDTH, WINDOW_HEIGHT))
    return bg


def _paint_courtyard(bg: pygame.Surface, layout: FloorLayout) -> None:
    # northern Sunset Pavilion silhouette above the grand gate
    gx, gy = 480, 126
    _shadow(bg, pygame.Rect(300, 70, 360, 58), (6, 10), 80)
    body = pygame.Rect(318, 96, 324, 34)
    pygame.draw.rect(bg, (112, 92, 74), body)
    for k in range(7):
        x = 330 + k * 48
        pygame.draw.rect(bg, (150, 38, 34), (x, 98, 8, 32))
    pygame.draw.rect(bg, C["wall_rim"], body, 2)
    # tiled roof with up-turned eaves
    roof = [(292, 100), (330, 66), (630, 66), (668, 100), (642, 96), (318, 96)]
    pygame.draw.polygon(bg, (52, 50, 54), roof)
    for k in range(10):
        x = 340 + k * 29
        pygame.draw.line(bg, (86, 84, 90), (x, 68), (x - 12, 96), 1)
    pygame.draw.polygon(bg, C["ink_dark"], roof, 2)
    _lbl(bg, "落日阁", 22, (232, 190, 96), (480, 82), "center", "brush")
    # facade walls
    for w in layout.walls:
        _paint_wall_rect(bg, w, "facade")
    # grand gate
    gate = pygame.Rect(gx - 34, gy - 12, 68, 34)
    pygame.draw.rect(bg, (122, 34, 30), gate, border_radius=3)
    pygame.draw.line(bg, (210, 160, 70), (gx, gate.y), (gx, gate.bottom), 2)
    for dx in (-16, 16):
        pygame.draw.circle(bg, (214, 168, 74), (gx + dx, gate.centery), 3)
    pygame.draw.rect(bg, C["ink_dark"], gate, 2, border_radius=3)
    # stepping stones south of the gate
    for k in range(5):
        pygame.draw.ellipse(bg, (172, 166, 154), (468 + (k % 2) * 8 - 14, 162 + k * 26, 30, 17))


def _paint_hall(bg: pygame.Surface, layout: FloorLayout, rect: pygame.Rect) -> None:
    _shadow(bg, rect.inflate(24, 24), (8, 12), 110)
    _paint_planks(bg, rect, (188, 150, 108), (128, 92, 60), 7, 24)
    # central carpet runner (ink-dyed)
    carpet = pygame.Rect(rect.centerx - 46, rect.y + 6, 92, rect.h - 12)
    s = pygame.Surface(carpet.size, pygame.SRCALPHA)
    s.fill((96, 34, 34, 70))
    bg.blit(s, carpet)
    pygame.draw.rect(bg, (150, 70, 60), carpet, 2)
    _paint_beam_border(bg, rect, 12)
    # south door
    door = pygame.Rect(480 - 44, rect.bottom + 2, 88, 14)
    pygame.draw.rect(bg, (120, 34, 30), door, border_radius=3)
    pygame.draw.rect(bg, (214, 168, 74), door, 2, border_radius=3)
    for w in layout.walls:
        _paint_wall_rect(bg, w, "screen" if "屏风" in w.label else "lattice")
    # hanging scrolls on north wall
    for k in range(3):
        sx = rect.x + 90 + k * 230
        pygame.draw.rect(bg, (236, 226, 200), (sx, rect.y - 22, 22, 30))
        pygame.draw.rect(bg, C["ink_dark"], (sx, rect.y - 22, 22, 30), 1)
        pygame.draw.line(bg, C["ink_mid"], (sx + 6, rect.y - 14), (sx + 16, rect.y - 4), 2)
    _lbl(bg, layout.name_cn, 16, (96, 66, 44), (rect.centerx, rect.y - 30), "center", "brush")


def _paint_gallery(bg: pygame.Surface, layout: FloorLayout, rect: pygame.Rect) -> None:
    _shadow(bg, rect.inflate(24, 24), (8, 12), 110)
    _paint_tiles(bg, rect, (218, 212, 198), (206, 199, 184), (160, 150, 132), 40)
    border = pygame.Rect(rect.x + 10, rect.y + 10, rect.w - 20, rect.h - 20)
    pygame.draw.rect(bg, (150, 122, 84), border, 3)
    _paint_beam_border(bg, rect, 12, (92, 58, 42))
    # south window (drop point) lattice
    win = pygame.Rect(480 - 46, rect.bottom + 1, 92, 14)
    pygame.draw.rect(bg, (178, 204, 214), win)
    for k in range(win.x + 12, win.right, 12):
        pygame.draw.line(bg, (92, 58, 42), (k, win.y), (k, win.bottom), 2)
    pygame.draw.rect(bg, (92, 58, 42), win, 2)
    for w in layout.walls:
        _paint_wall_rect(bg, w, "table")
    # carved screen backdrop on north wall
    for k in range(4):
        pygame.draw.rect(bg, (120, 88, 60), (rect.x + 70 + k * 120, rect.y - 20, 80, 20), border_radius=3)
        pygame.draw.rect(bg, (74, 50, 32), (rect.x + 70 + k * 120, rect.y - 20, 80, 20), 2, border_radius=3)
        pygame.draw.circle(bg, (214, 168, 74), (rect.x + 110 + k * 120, rect.y - 10), 5, 1)
    _lbl(bg, layout.name_cn, 16, (92, 58, 42), (rect.centerx, rect.y - 30), "center", "brush")


def _paint_terrace(bg: pygame.Surface, layout: FloorLayout, rect: pygame.Rect) -> None:
    mist = pygame.Surface((ARENA_WIDTH, ARENA_HEIGHT), pygame.SRCALPHA)
    for y in range(ARENA_HEIGHT):
        t = y / ARENA_HEIGHT
        col = mix((206, 220, 236), (240, 243, 247), t)
        pygame.draw.line(mist, (*col, 170), (0, y), (ARENA_WIDTH, y))
    bg.blit(mist, (0, 0))
    _clouds(bg, pygame.Rect(0, 40, ARENA_WIDTH, ARENA_HEIGHT - 80), 14, 5, 120)
    _shadow(bg, rect.inflate(20, 20), (10, 16), 130)
    _paint_tiles(bg, rect, (204, 204, 200), (192, 192, 188), (150, 150, 146), 54)
    # pale stone balustrade with posts
    pygame.draw.rect(bg, (226, 226, 222), rect.inflate(20, 20), 10, border_radius=4)
    pygame.draw.rect(bg, (120, 120, 118), rect.inflate(30, 30), 2, border_radius=4)
    for px in range(rect.x - 4, rect.right + 8, 54):
        for py_ in (rect.y - 10, rect.bottom + 10):
            pygame.draw.circle(bg, (240, 240, 236), (px, py_), 6)
            pygame.draw.circle(bg, (120, 120, 118), (px, py_), 6, 1)
    # south flying eave (drop point)
    for k in range(7):
        ex = 480 - 3 * 26 + k * 26
        pygame.draw.arc(bg, (60, 60, 66), (ex - 14, rect.bottom + 8, 28, 24), math.pi, TAU, 5)
    pygame.draw.line(bg, (60, 60, 66), (480 - 96, rect.bottom + 20), (480 + 96, rect.bottom + 20), 3)
    # drifting cloud veil in front of terrace edges
    _clouds(bg, pygame.Rect(0, rect.bottom - 10, ARENA_WIDTH, 120), 5, 9, 150)
    _lbl(bg, layout.name_cn, 16, (70, 82, 100), (rect.centerx, rect.y - 28), "center", "brush")


_floor_bg_cache: Dict[int, pygame.Surface] = {}


def get_floor_background(floor: int) -> pygame.Surface:
    """Cached 1280x720 background (arena + right panel) for one architectural floor."""
    fl = int(floor) if int(floor) in FLOOR_LAYOUTS else 0
    bg = _floor_bg_cache.get(fl)
    if bg is None:
        bg = _build_floor_bg(fl)
        _floor_bg_cache[fl] = bg
    return bg


def _make_bamboo_overlay() -> pygame.Surface:
    """Translucent green-ink stealth bamboo groves (drawn ABOVE fighters on the courtyard)."""
    surf = pygame.Surface((ARENA_WIDTH, ARENA_HEIGHT), pygame.SRCALPHA)
    r = random.Random(77)
    for b in FLOOR_LAYOUTS[0].bamboos:
        pygame.draw.circle(surf, (*C["bamboo_fill"], 52), (int(b.x), int(b.y)), int(b.radius))
        pygame.draw.circle(surf, (*C["bamboo_rim"], 120), (int(b.x), int(b.y)), int(b.radius), 2)
        for _ in range(26):
            a = r.uniform(0, TAU)
            d = b.radius * math.sqrt(r.uniform(0, 1)) * 0.95
            sx, sy = b.x + math.cos(a) * d, b.y + math.sin(a) * d
            h = r.uniform(26, 48)
            col = (*mix(C["bamboo_fill"], C["bamboo_rim"], r.uniform(0, 1)), r.randint(120, 175))
            pygame.draw.line(surf, col, (sx, sy + h * 0.5), (sx + r.uniform(-3, 3), sy - h * 0.5), 3)
            for j in range(1, 3):  # nodes
                ny = sy - h * 0.5 + h * j / 3
                pygame.draw.line(surf, (*C["bamboo_rim"], 190), (sx - 3, ny), (sx + 3, ny), 1)
            for _l in range(3):  # leaves
                la = r.uniform(-2.8, -0.3)
                lx, ly = sx + math.cos(la) * 16, sy - h * 0.5 + math.sin(la) * 12
                pygame.draw.line(surf, (*C["bamboo_fill"], 165), (sx, sy - h * 0.5), (lx, ly), 2)
        _lbl(surf, "竹林·隐匿", 12, C["bamboo_rim"], (b.x, b.y + b.radius + 12), "center", "ui")
    return surf


# ---------------------------------------------------------------------------
# VFX primitives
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


# ---------------------------------------------------------------------------
# Renderer
# ---------------------------------------------------------------------------
SPR = 200  # fighter sprite size
SPC = SPR // 2


class InkRenderer:
    """Draws one full 1280x720 frame per ``render()`` call."""

    NAMES = ("左侠 · 玩家", "右敌 · AI")

    def __init__(self, screen: Optional[pygame.Surface] = None) -> None:
        if not pygame.font.get_init():
            pygame.font.init()
        self.screen: pygame.Surface = screen if screen is not None else pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT))
        self.bg = get_background()
        self.world = pygame.Surface((ARENA_WIDTH, ARENA_HEIGHT))
        self.under = pygame.Surface((ARENA_WIDTH, ARENA_HEIGHT), pygame.SRCALPHA)
        self.over = pygame.Surface((ARENA_WIDTH, ARENA_HEIGHT), pygame.SRCALPHA)
        self._pillar_sprites: Dict[int, pygame.Surface] = {}
        self._text_cache: Dict[Tuple, pygame.Surface] = {}
        self._rng = random.Random(1)
        self.frame = 0
        self._last_tick = -1
        self._reset_effects()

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

    # ----------------------------------------------------------- text helpers
    def text(self, surf: pygame.Surface, s: str, size: int, color, pos, anchor: str = "topleft",
             kind: str = "ui", bold: bool = False, alpha: int = 255) -> pygame.Rect:
        key = (s, size, tuple(color), kind, bold)
        img = self._text_cache.get(key)
        if img is None:
            if len(self._text_cache) > 900:
                self._text_cache.clear()
            img = get_font(size, kind, bold).render(s, True, color).convert_alpha()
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
        f = get_font(size, kind)
        lines: List[str] = []
        cur = ""
        for ch in s:
            if ch == "\n":
                lines.append(cur)
                cur = ""
                continue
            if f.size(cur + ch)[0] > width and cur:
                lines.append(cur)
                cur = ch
            else:
                cur += ch
        if cur:
            lines.append(cur)
        if len(lines) > max_lines:
            lines = lines[:max_lines]
            lines[-1] = lines[-1][:-1] + "…"
        return lines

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
        if arena.tick + 5 < self._last_tick:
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

        # --- arena world layer (active floor camera tracks P1's architectural floor!) ---
        cur_floor = int(arena.fighters[0].floor)
        floor_bg = get_floor_background(cur_floor)
        floor_layout = get_floor_layout(cur_floor)
        self.world.blit(floor_bg, (0, 0), (0, 0, ARENA_WIDTH, ARENA_HEIGHT))
        self.under.fill((0, 0, 0, 0))
        self.over.fill((0, 0, 0, 0))
        self._draw_decals()
        self._draw_props(self.world)
        self._draw_floor_portals(self.world, floor_layout, arena)
        self._draw_soul_blooms(self.world, arena, cur_floor)
        for px, py, pr in floor_layout.pillars:
            spr = self._pillar_sprites.get(int(pr))
            if spr is None:
                spr = _make_pillar_sprite(pr)
                self._pillar_sprites[int(pr)] = spr
            self.world.blit(spr, (px - spr.get_width() // 2, py - spr.get_height() // 2))
        for i, f in enumerate(arena.fighters):
            if f.floor == cur_floor:
                self._draw_fighter_under(f, i)
        if telemetry.debug_overlay and arena.fighters[0].floor == arena.fighters[1].floor:
            self._draw_debug_under(arena, telemetry)
        if telemetry.grapple_aiming:
            self._draw_grapple_aim_overlay(self.under, arena, floor_layout, telemetry)
        self.world.blit(self.under, (0, 0))
        visible_ids = [i for i in range(2) if arena.fighters[i].floor == cur_floor]
        for i in sorted(visible_ids, key=lambda k: arena.fighters[k].y):
            self._draw_fighter_sprite(arena.fighters[i], i)
        for i in visible_ids:
            self._draw_fighter_over(arena.fighters[i], i)
            self._draw_v2_fighter_telegraphs(self.over, arena.fighters[i], i)
        if cur_floor == 0 and floor_layout.bamboos:
            if not hasattr(self, "_bamboo_overlay"):
                self._bamboo_overlay = _make_bamboo_overlay()
            self.world.blit(self._bamboo_overlay, (0, 0))
        self._draw_rings()
        self._draw_particles()
        if telemetry.debug_overlay and arena.fighters[0].floor == arena.fighters[1].floor:
            self._draw_debug_over(arena, telemetry)
        self._draw_slashes()
        if frozen and self.focus is not None:
            self._draw_focus_lines(arena)
        self.world.blit(self.over, (0, 0))
        self._draw_callouts(self.world)

        # --- compose ---
        out.blit(floor_bg, (0, 0))
        ox = oy = 0
        if self.shake > 0.3:
            ox = int(self._rng.uniform(-self.shake, self.shake))
            oy = int(self._rng.uniform(-self.shake, self.shake))
        out.set_clip(pygame.Rect(0, 0, ARENA_WIDTH, ARENA_HEIGHT))
        out.blit(self.world, (ox, oy))
        if self.flash is not None:
            col, a = self.flash
            fl = pygame.Surface((ARENA_WIDTH, ARENA_HEIGHT), pygame.SRCALPHA)
            fl.fill((*col, int(a)))
            out.blit(fl, (0, 0))
        out.set_clip(None)

        self._draw_arena_hud(out, arena, telemetry)
        self._draw_panel(out, arena, telemetry)
        if arena.match_over or arena.round_over:
            self._draw_result_card(out, arena, telemetry)
        return out

    def _draw_floor_portals(self, surf: pygame.Surface, layout: FloorLayout, arena: ArenaSnapshot) -> None:
        if not arena.multi_floor_enabled:
            return
        opp_floor = arena.fighters[1].floor
        p1_floor = arena.fighters[0].floor
        pulse = 0.5 + 0.5 * math.sin(self.frame * 0.12)
        for p in layout.portals:
            leads_to_opp = (opp_floor != p1_floor) and (
                p.target_floor == opp_floor
                or (opp_floor > p1_floor and p.target_floor > p1_floor)
                or (opp_floor < p1_floor and p.target_floor < p1_floor)
            )
            col = C["red_parry"] if leads_to_opp else C["portal_gold"]
            ring_s = pygame.Surface((int(p.radius * 2 + 20), int(p.radius * 2 + 20)), pygame.SRCALPHA)
            rc = (ring_s.get_width() // 2, ring_s.get_height() // 2)
            pygame.draw.circle(ring_s, (*col, int(42 + 28 * pulse)), rc, int(p.radius))
            pygame.draw.circle(ring_s, (*col, 210), rc, int(p.radius), 2)
            surf.blit(ring_s, (p.x - rc[0], p.y - rc[1]))
            tag = f"敌方在此 · {p.label}" if leads_to_opp else p.label
            self.text_outlined(surf, tag, 12, C["ink_dark"], C["paper_card"], (p.x, p.y - p.radius - 10), "center", "ui")

    def _draw_soul_blooms(self, surf: pygame.Surface, arena: ArenaSnapshot, cur_floor: int) -> None:
        pulse = 0.5 + 0.5 * math.sin(self.frame * 0.14)
        for b in arena.blooms:
            if b.floor != cur_floor:
                continue
            bx, by = int(b.x), int(b.y)
            if b.active:
                glow = pygame.Surface((64, 64), pygame.SRCALPHA)
                pygame.draw.circle(glow, (*C["bloom_jade"], int(55 + 35 * pulse)), (32, 32), int(22 + 4 * pulse))
                surf.blit(glow, (bx - 32, by - 32))
                for k in range(6):
                    a = self.frame * 0.03 + k * math.pi / 3.0
                    px = bx + int(math.cos(a) * 10)
                    py = by + int(math.sin(a) * 10)
                    pygame.draw.circle(surf, C["bloom_jade"], (px, py), 6)
                pygame.draw.circle(surf, C["blue_tier2"], (bx, by), 5)
                pygame.draw.circle(surf, C["ink_dark"], (bx, by), 15, 1)
                self.text_outlined(surf, "返魂花", 11, C["bloom_jade"], C["paper_card"], (bx, by + 22), "center", "ui")
            else:
                secs = max(1, math.ceil(b.respawn_ticks / TICK_RATE))
                pygame.draw.circle(surf, C["ink_light"], (bx, by), 10, 1)
                self.text(surf, f"{secs}s", 11, C["ink_mid"], (bx, by + 16), "center", "ui")

    def _draw_grapple_aim_overlay(
        self, surf: pygame.Surface, arena: ArenaSnapshot, layout: FloorLayout, tel: TelemetrySnapshot
    ) -> None:
        from blade_mind.core.config import GRAPPLE_MAX_RANGE
        me = arena.fighters[0]
        mx, my = tel.grapple_aim_pos
        r = int(GRAPPLE_MAX_RANGE)
        # 360px translucent maximum grapple range circle
        pygame.draw.circle(surf, (*C["grapple_cyan"], 24), (int(me.x), int(me.y)), r)
        pygame.draw.circle(surf, (*C["grapple_cyan"], 175), (int(me.x), int(me.y)), r, 2)
        dist = math.hypot(mx - me.x, my - me.y)
        in_range = dist <= GRAPPLE_MAX_RANGE and mx < ARENA_WIDTH
        line_col = (*C["grapple_cyan"], 220) if in_range else (*C["ink_light"], 160)
        # Dashed laser sight
        steps = max(4, int(min(dist, GRAPPLE_MAX_RANGE + 140) / 14))
        for k in range(0, steps, 2):
            t0, t1 = k / steps, min(1.0, (k + 1) / steps)
            p0 = (me.x + (mx - me.x) * t0, me.y + (my - me.y) * t0)
            p1 = (me.x + (mx - me.x) * t1, me.y + (my - me.y) * t1)
            pygame.draw.line(surf, line_col, p0, p1, 3 if in_range else 2)
        # Highlight hovered lock target
        cx, cy = int(mx), int(my)
        rc = C["grapple_cyan"] if in_range else C["ink_mid"]
        pygame.draw.circle(surf, (*rc, 230), (cx, cy), 14, 2)
        pygame.draw.line(surf, (*rc, 230), (cx - 20, cy), (cx + 20, cy), 2)
        pygame.draw.line(surf, (*rc, 230), (cx, cy - 20), (cx, cy + 20), 2)
        tip = f"可勾 ({int(dist)}px) · 左键发射 / 右键取消" if in_range else f"超出飞索长度 ({int(dist)}/{r}px)"
        self.text_outlined(surf, tip, 13, rc, C["paper_card"], (cx, max(24, cy - 26)), "center", "ui")

    def _draw_v2_fighter_telegraphs(self, surf: pygame.Surface, f: FighterSnapshot, idx: int) -> None:
        # 1. Clear Blue Armor / Gold Tier-2 expanding progress ring during CHARGING
        if f.state == FighterState.CHARGING:
            p1 = min(1.0, f.charge_ticks / max(1, CHARGE_TIER1_TICKS))
            p2 = max(0.0, min(1.0, (f.charge_ticks - CHARGE_TIER1_TICKS) / max(1, CHARGE_TIER2_TICKS - CHARGE_TIER1_TICKS)))
            rad = int(32 + p1 * 12)
            col = C["blue_tier2"] if f.charge_tier >= 2 else C["blue_focus"]
            pygame.draw.circle(surf, (*col, 55), (int(f.x), int(f.y)), rad)
            pygame.draw.arc(
                surf, (*col, 240), (int(f.x) - rad, int(f.y) - rad, rad * 2, rad * 2),
                -math.pi / 2, -math.pi / 2 + TAU * (p2 if f.charge_tier >= 1 else p1), 4
            )
            if f.blue_armor:
                lbl = "蓝霸体 2.0!" if f.charge_tier >= 2 else ("蓝霸体 1.0!" if f.charge_tier >= 1 else "真·蓝霸体")
                self.text_outlined(surf, lbl, 13, col, C["paper_card"], (f.x, f.y - 50), "center", "ui")
        elif f.state == FighterState.WHITE_3:
            self.text_outlined(surf, "蓝三段!", 13, C["blue_focus"], C["paper_card"], (f.x, f.y - 50), "center", "ui")

        # 2. Flashing Execution prompt over Disarmed or Aegis-Broken foe
        if f.state in (FighterState.DISARMED, FighterState.AEGIS_BROKEN):
            pulse = (self.frame // 8) % 2 == 0
            msg = "[左键] 破罡处决!" if f.state == FighterState.AEGIS_BROKEN else "[左键] 振刀处决!"
            col = C["red_parry"] if pulse else C["awaken_flame"]
            self.text_outlined(surf, msg, 16, col, C["paper_card"], (f.x, f.y - 52), "center", "brush")

        # 3. Healing pill circular progress ring
        if f.state == FighterState.HEALING:
            rad = 34
            pygame.draw.circle(surf, (*C["heal_jade"], 45), (int(f.x), int(f.y)), rad)
            pygame.draw.arc(
                surf, (*C["heal_jade"], 240), (int(f.x) - rad, int(f.y) - rad, rad * 2, rad * 2),
                -math.pi / 2, -math.pi / 2 + TAU * clamp(f.heal_progress), 4
            )
            self.text_outlined(surf, "凝血回春…", 13, C["heal_jade"], C["paper_card"], (f.x, f.y - 50), "center", "ui")

        # 4. Stealth bamboo badge
        if f.in_stealth:
            self.text_outlined(surf, "隐匿中", 12, C["bamboo_rim"], C["paper_card"], (f.x, f.y + 34), "center", "ui")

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

    def _splat(self, x, y, ang, n, color, speed=(2.0, 7.5), spread=0.9, size=(2.0, 6.5), life=(22, 46)) -> None:
        r = self._rng
        for _ in range(n):
            a = ang + r.uniform(-spread, spread)
            v = r.uniform(*speed)
            p = Particle(x, y, math.cos(a) * v, math.sin(a) * v, r.randint(*life), r.uniform(*size), color, "ink", 0.88)
            self.particles.append(p)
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
        x = clamp(x, 80, ARENA_WIDTH - 80)
        y = clamp(y, 70, ARENA_HEIGHT - 40)
        for c in self.callouts:
            if abs(c.x - x) < 90 and abs(c.y - y) < 40:
                y -= 38
        # Re-clamp after stacking so big pop-in text never clips off the top.
        y = clamp(y, 110, ARENA_HEIGHT - 40)
        self.callouts.append(Callout(text, x, y - 30, color, size, life, outline))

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
            self._call("打铁!", x, y - 30, C["blue_tier2"], 50, C["ink_dark"])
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
            self._call("重斩!", x, y - 38, C["blue_focus"], 52, C["paper_card"])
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
            self._call("振刀!", x, y - 44, C["red_parry"], 68, C["paper_card"], 76)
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
            self._call("处决!", x, y - 50, C["red_parry"], 78, C["paper_card"], 84)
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
            self._call("蓄转闪!", x, y - 52, C["dodge_gold"], 46, C["ink_dark"], 60)
        elif et == EventType.FEINT_BAIT_SUCCESS:
            x, y = self._fpos(arena, actor)
            self._ring(x, y, 12, 110, 22, C["dodge_gold"], 6)
            self._call("骗振成功!", x, y - 64, C["dodge_gold"], 54, C["red_parry"], 76)
            self.shake = max(self.shake, 4.0)
        elif et == EventType.GRAPPLE_LAUNCH:
            x, y = self._fpos(arena, actor)
            self._ring(x, y, 10, 36, 10, C["grapple_cyan"], 3)
        elif et == EventType.GRAPPLE_HIT_ENEMY:
            x, y = self._evpos(ev, arena, True)
            self._sparks(x, y, 18, [C["grapple_cyan"], (150, 230, 220)], (3, 9))
            self._ring(x, y, 8, 66, 14, C["grapple_cyan"], 4)
            self._call("飞索!", x, y - 40, C["grapple_cyan"], 44, C["paper_card"])
            self.shake = max(self.shake, 4.0)
        elif et == EventType.GRAPPLE_HIT_PILLAR:
            x, y = self._evpos(ev, arena)
            for _ in range(14):
                a = self._rng.uniform(0, TAU)
                v = self._rng.uniform(1.0, 4.5)
                self.particles.append(Particle(x, y, math.cos(a) * v, math.sin(a) * v, 28,
                                               self._rng.uniform(2, 4.5), C["pillar_fill"], "ink", 0.9))
            self._ring(x, y, 6, 50, 12, C["grapple_cyan"], 4)
            self._call("借力!", x, y - 38, C["grapple_cyan"], 38, C["paper_card"], 50)
        elif et == EventType.GRAPPLE_MISS:
            x, y = self._fpos(arena, actor)
            self._call("落空", x, y - 36, C["ink_mid"], 24, life=34)
        elif et == EventType.BREAK_F_TRIGGER:
            x, y = self._fpos(arena, actor)
            self._ring(x, y, 12, BREAK_RADIUS, 18, C["awaken_flame"], 8, 36)
            self._ring(x, y, 6, BREAK_RADIUS * 0.7, 14, (255, 244, 220), 4)
            self._sparks(x, y, 28, [C["awaken_flame"], C["blue_tier2"], (255, 255, 255)], (4, 11))
            self._call("拆火!", x, y - 56, C["awaken_flame"], 56, C["paper_card"], 66)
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
            self._call("奥义觉醒!", x, y - 70, C["awaken_flame"], 64, C["paper_card"], 88)
            self.shake = max(self.shake, 9.0)
            self.flash = (C["awaken_flame"], 85.0)

    # ----------------------------------------------------------- ambient VFX / update
    def _ambient(self, arena: ArenaSnapshot) -> None:
        r = self._rng
        for i, f in enumerate(arena.fighters):
            if f.awakened_ticks > 0 and self.frame % 2 == 0:
                a = r.uniform(0, TAU)
                d = r.uniform(10, 26)
                x, y = pol(f.x, f.y, a, d)
                self.particles.append(Particle(x, y, math.cos(a) * 0.8 + r.uniform(-0.4, 0.4), math.sin(a) * 0.8 - 0.7,
                                               r.randint(18, 34), r.uniform(2.5, 5.0),
                                               r.choice((C["awaken_flame"], (255, 140, 50), C["blue_tier2"])), "flame", 0.96))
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
            c.y -= 0.5 if not frozen else 0.1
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
    def _draw_decals(self) -> None:
        for d in self.decals:
            a = int(clamp(d.life / 120.0) * 95)
            pygame.draw.circle(self.under, (*d.color, a), (int(d.x), int(d.y)), max(1, int(d.size)))

    def _draw_props(self, surf: pygame.Surface) -> None:
        for p in self.props:
            fade = clamp(p.life / 40.0)
            a = int(255 * fade)
            tip = pol(p.x, p.y, p.ang, 40)
            tail = pol(p.x, p.y, p.ang + math.pi, 40)
            tmp = pygame.Surface((120, 120), pygame.SRCALPHA)
            o = (60, 60)
            t0 = (tail[0] - p.x + 60, tail[1] - p.y + 60)
            t1 = (tip[0] - p.x + 60, tip[1] - p.y + 60)
            pygame.draw.line(tmp, (*C["ink_dark"], a), t0, o, 6)
            pygame.draw.line(tmp, (205, 208, 214, a), o, t1, 5)
            pygame.draw.line(tmp, (*C["ink_dark"], a), o, t1, 1)
            pygame.draw.circle(tmp, (190, 150, 60, a), (int(o[0]), int(o[1])), 5)
            surf.blit(tmp, (p.x - 60, p.y - 60))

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
        """Return (blade_angle, a0, spec, side, since_active_ratio) for attacking states."""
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
    def _draw_fighter_under(self, f: FighterSnapshot, idx: int) -> None:
        u = self.under
        x, y = f.x, f.y
        st = f.state
        face = f.facing
        if st == FighterState.KO:
            return
        # dodge / iframe afterimages
        if st == FighterState.DODGE or f.iframe_ticks > 0:
            hist = list(self.pos_hist[idx])
            for k, (hx, hy, hf) in enumerate(hist[:-1]):
                t = (k + 1) / len(hist)
                pygame.draw.circle(u, (*C["dodge_gold"], int(95 * t)), (int(hx), int(hy)), int(18 * (0.6 + 0.4 * t)))
                pygame.draw.circle(u, (*C["dodge_gold"], int(150 * t)), (int(hx), int(hy)), int(18 * (0.6 + 0.4 * t)), 2)
        # awakening aura
        if f.awakened_ticks > 0:
            pulse = 1.0 + 0.08 * math.sin(self.frame * 0.3)
            pygame.draw.circle(u, (*C["awaken_flame"], 46), (int(x), int(y)), int(40 * pulse))
            pygame.draw.circle(u, (*C["awaken_flame"], 190), (int(x), int(y)), int(36 * pulse), 3)
            dashed_circle(u, (*C["blue_tier2"], 210), (x, y), 46 * pulse, 2, 24, self.frame * 0.08)
        # charge ring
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
        # parry fan
        if st == FighterState.PARRY or f.parry_active or f.parry_recovery:
            half = math.radians(PARRY_ARC_DEG) / 2
            if f.parry_active:
                alpha_f, alpha_l = 84, 245
            elif f.parry_recovery:
                alpha_f, alpha_l = 22, 90
            else:
                alpha_f, alpha_l = 44, 150
            pts = [(x, y)] + arc_pts(x, y, 56, face - half, face + half, 24)
            pygame.draw.polygon(u, (*C["red_parry"], alpha_f), pts)
            pygame.draw.lines(u, (*C["red_parry"], alpha_l), False, arc_pts(x, y, 56, face - half, face + half, 24), 6 if f.parry_active else 4)
            if f.parry_active:
                pygame.draw.lines(u, (255, 225, 200, 230), False, arc_pts(x, y, 50, face - half * 0.5, face + half * 0.5, 14), 2)
        # break / ultimate expanding rings
        if st == FighterState.BREAK_F:
            r = ease_out(f.state_tick / 8.0) * BREAK_RADIUS
            pygame.draw.circle(u, (*C["awaken_flame"], 40), (int(x), int(y)), int(r))
            pygame.draw.circle(u, (*C["awaken_flame"], 210), (int(x), int(y)), int(r), 5)
        if st == FighterState.ULTIMATE_V:
            r = ease_out(f.state_tick / 10.0) * ULT_RADIUS
            pygame.draw.circle(u, (*C["awaken_flame"], 46), (int(x), int(y)), int(r))
            pygame.draw.circle(u, (*C["awaken_flame"], 220), (int(x), int(y)), int(r), 7)
        # execution target marker
        if st == FighterState.DISARMED:
            pulse = 0.5 + 0.5 * math.sin(self.frame * 0.35)
            pygame.draw.circle(u, (*C["red_parry"], int(70 + 90 * pulse)), (int(x), int(y)), 34, 3)
            for k in range(4):
                a = k * math.pi / 2 + math.pi / 4
                pygame.draw.line(u, (*C["red_parry"], 200), pol(x, y, a, 30), pol(x, y, a, 44), 3)

    def _draw_fighter_sprite(self, f: FighterSnapshot, idx: int) -> None:
        spr = pygame.Surface((SPR, SPR), pygame.SRCALPHA)
        face = f.facing
        st = f.state
        acc = C["p1_accent"] if idx == 0 else C["p2_accent"]
        ink = C["ink_dark"]
        ko = st == FighterState.KO
        if ko:
            acc = mix(acc, (150, 148, 142), 0.7)
        if st == FighterState.HITSTUN and (self.frame // 2) % 2 == 0:
            acc = mix(acc, (255, 255, 255), 0.45)
        cx = cy = SPC
        pygame.draw.ellipse(spr, (0, 0, 0, 58), (cx - 24 + 3, cy - 17 + 7, 48, 34))

        speed = math.hypot(f.vx, f.vy)
        # scarf / hair tail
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
        # shoulders + robe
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
        # sash across the robe
        s0 = pol(cx, cy, face + 1.9, 17)
        s1 = pol(cx, cy, face - 1.9, 17)
        pygame.draw.line(spr, mix(C["paper_card"], acc, 0.15), s0, s1, 3)
        # robe pattern: two ink arcs + collar V, drawn in facing space
        robe_col = mix(acc, C["paper_card"], 0.38)
        for rr, a0, a1 in ((14.5, face + 2.25, face + 4.05), (11.0, face + 2.45, face + 3.85)):
            pts = [pol(cx, cy, a0 + (a1 - a0) * k / 10, rr) for k in range(11)]
            pygame.draw.lines(spr, robe_col, False, pts, 1)
        c0 = pol(cx, cy, face - 0.62, 13)
        c1 = pol(cx, cy, face, 6)
        c2 = pol(cx, cy, face + 0.62, 13)
        pygame.draw.lines(spr, robe_col, False, [c0, c1, c2], 2)
        # head: player wears a topknot with vermilion tie, enemy a straw hat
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

        # weapon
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
        # state glyphs
        if st == FighterState.DISARMED:
            for k in range(3):
                a = self.frame * 0.15 + k * TAU / 3
                px, py = pol(cx, cy, a, 24)
                pygame.draw.circle(spr, C["blue_tier2"], (int(px), int(py - 14)), 3)
        if ko:
            pygame.draw.line(spr, ink, (cx - 10, cy - 10), (cx + 10, cy + 10), 3)
            pygame.draw.line(spr, ink, (cx - 10, cy + 10), (cx + 10, cy - 10), 3)

        alpha = 255
        if f.iframe_ticks > 0 or st == FighterState.DODGE:
            alpha = 150
        if ko:
            alpha = 170
        if alpha < 255:
            spr.set_alpha(alpha)
        jitter = (self._rng.uniform(-2.5, 2.5), self._rng.uniform(-2.5, 2.5)) if st == FighterState.HITSTUN else (0, 0)
        self.world.blit(spr, (f.x - SPC + jitter[0], f.y - SPC + jitter[1]))
        # name tag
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
            if prog >= 0.0 and (prog < 0.55):
                fade = 1.0 if prog == 0.0 else clamp(1.0 - prog / 0.55)
                r_out = spec.range_px * 0.92
                r_in = 26.0
                span = wrap_angle(ang - a0)
                if abs(span) > 0.05:
                    for frac, base_a in ((1.0, 55), (0.62, 105), (0.3, 175)):
                        a_start = ang - span * frac
                        outer = arc_pts(x, y, r_out, a_start, ang, 16)
                        inner = arc_pts(x, y, r_in + 24 * (1 - frac), ang, a_start, 16)
                        poly = outer + inner
                        pygame.draw.polygon(o, (*col, int(base_a * fade)), poly)
                    pygame.draw.lines(o, (*col, int(235 * fade)), False, arc_pts(x, y, r_out, ang - span * 0.5, ang, 12), 3)
                    if f.state in (FighterState.BLUE_RELEASE_2,):
                        pygame.draw.lines(o, (*C["blue_tier2"], int(230 * fade)), False, arc_pts(x, y, r_out + 6, ang - span * 0.7, ang, 12), 3)
                    if f.state == FighterState.EXECUTION:
                        pygame.draw.lines(o, (*C["ink_dark"], int(220 * fade)), False, arc_pts(x, y, r_out + 6, ang - span * 0.8, ang, 12), 4)
        # grapple rope
        g = f.grapple
        if g.active:
            sx, sy = (g.start_x, g.start_y) if (g.start_x or g.start_y) else (x, y)
            # rope origin follows fighter for a taut look
            sx, sy = (x, y)
            tx, ty = g.tip_x, g.tip_y
            dx, dy = tx - sx, ty - sy
            ln = math.hypot(dx, dy)
            if ln > 2:
                n = max(2, int(ln / 11))
                for k in range(n + 1):
                    t = k / n
                    px, py = sx + dx * t, sy + dy * t
                    link = (int(px), int(py))
                    pygame.draw.circle(o, (*C["grapple_cyan"], 235), link, 4, 2 if k % 2 else 0)
                pygame.draw.line(o, (*C["ink_dark"], 150), (sx, sy), (tx, ty), 1)
                ang = math.atan2(dy, dx)
                arrow_head(o, C["grapple_cyan"], (tx, ty), ang, 14)
                arrow_head(o, C["ink_dark"], (tx, ty), ang, 14) if False else None
                if g.kind == "pillar":
                    pygame.draw.circle(o, (*C["grapple_cyan"], 220), (int(tx), int(ty)), 14, 3)
        # fighter status chips above head (execute window)
        if f.can_execute_ticks > 0:
            self.text_outlined(o, "可处决!", 20, C["red_parry"], C["paper_card"], (x, y - 58), "center", "brush")

    def _draw_rings(self) -> None:
        for rg in self.rings:
            u = 1.0 - rg.life / rg.max_life
            r = lerp(rg.r0, rg.r1, ease_out(u))
            a = int(255 * (1 - u) ** 1.2)
            if rg.fill:
                pygame.draw.circle(self.over, (*rg.color, int(rg.fill * (1 - u))), (int(rg.x), int(rg.y)), int(r))
            pygame.draw.circle(self.over, (*rg.color, a), (int(rg.x), int(rg.y)), max(1, int(r)), max(1, int(rg.width * (1 - u * 0.6))))

    def _draw_particles(self) -> None:
        o = self.over
        for p in self.particles:
            u = p.life / p.max_life
            if p.kind == "spark":
                x2, y2 = p.x - p.vx * 1.6, p.y - p.vy * 1.6
                pygame.draw.line(o, (*p.color, int(255 * clamp(u * 1.6))), (p.x, p.y), (x2, y2), max(1, int(p.size)))
            elif p.kind == "ink":
                rad = max(1, int(p.size * (0.5 + 0.5 * u)))
                pygame.draw.circle(o, (*p.color, int(230 * clamp(u * 1.5))), (int(p.x), int(p.y)), rad)
            elif p.kind == "flame":
                rad = max(1, int(p.size * u + 1))
                pygame.draw.circle(o, (*p.color, int(220 * u)), (int(p.x), int(p.y)), rad)
            else:  # mote
                rad = max(1, int(p.size * (0.6 + 0.4 * u)))
                pygame.draw.circle(o, (*p.color, int(200 * u)), (int(p.x), int(p.y)), rad)

    def _draw_slashes(self) -> None:
        for s in self.slashes:
            u = 1.0 - s.life / s.max_life
            e = ease_out(min(1.0, u * 2.5))
            end = (lerp(s.p0[0], s.p1[0], e), lerp(s.p0[1], s.p1[1], e))
            a = int(255 * clamp(1 - u ** 2))
            w = max(2, int(s.width * (1 - u * 0.7)))
            dx, dy = end[0] - s.p0[0], end[1] - s.p0[1]
            ln = math.hypot(dx, dy) or 1.0
            nx, ny = -dy / ln, dx / ln
            for off, frac in ((7, 0.30), (13, 0.16), (-6, 0.22)):
                pygame.draw.line(
                    self.over, (*s.color, int(a * frac)),
                    (s.p0[0] + nx * off, s.p0[1] + ny * off),
                    (end[0] + nx * off, end[1] + ny * off),
                    max(1, w // 3),
                )
            pygame.draw.line(self.over, (*s.color, a), s.p0, end, w)
            pygame.draw.line(self.over, (255, 255, 255, int(a * 0.8)), s.p0, end, max(1, w // 4))

    def _draw_focus_lines(self, arena: ArenaSnapshot) -> None:
        if self.focus is None:
            return
        fx, fy, col = self.focus
        r = random.Random(arena.tick // 2)
        for _ in range(26):
            a = r.uniform(0, TAU)
            d0 = r.uniform(70, 150)
            d1 = d0 + r.uniform(90, 330)
            pygame.draw.line(self.over, (*col, r.randint(60, 130)), pol(fx, fy, a, d0), pol(fx, fy, a, d1), r.choice((1, 2, 2, 3)))

    def _draw_callouts(self, surf: pygame.Surface) -> None:
        for c in self.callouts:
            age = c.max_life - c.life
            pop = 1.0 + 0.22 * clamp(1 - age / 7.0)
            size = min(42, max(14, int(c.size * 0.82 * pop) // 2 * 2))
            a = int(255 * clamp(c.life / 18.0))
            self.text_outlined(surf, c.text, size, c.color, c.outline, (c.x, c.y), "center", "brush", True, a)

    # ----------------------------------------------------------- F2 debug layer
    def _ai_delay_label(self, telemetry: TelemetrySnapshot) -> str:
        ms = int(telemetry.effective_delay_ms)
        return "-0ms 实时作弊" if ms <= 0 else f"AI视角 (-{ms}ms)"

    def _draw_debug_under(self, arena: ArenaSnapshot, telemetry: TelemetrySnapshot) -> None:
        u = self.under
        for i, f in enumerate(arena.fighters):
            if f.state == FighterState.KO:
                continue
            spec, _side, col = self._spec_for(f)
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

    def _draw_debug_over(self, arena: ArenaSnapshot, telemetry: TelemetrySnapshot) -> None:
        o = self.over
        a, b = arena.fighters
        blocked = line_intersects_any_pillar(a.x, a.y, b.x, b.y, arena.pillars)
        lcol = C["red_parry"] if blocked else C["hp_green"]
        dashed_line(o, (*lcol, 200), (a.x, a.y), (b.x, b.y), 10, 7, 2)
        mx, my = (a.x + b.x) / 2, (a.y + b.y) / 2
        dist = math.hypot(a.x - b.x, a.y - b.y)
        label = f"{'LOS 被石柱遮挡' if blocked else 'LOS 通畅'} · {int(dist)}px"
        self._debug_tag(o, label, (mx, my - 18), lcol)
        for px, py, pr in arena.pillars:
            pygame.draw.circle(o, (*lcol, 70), (int(px), int(py)), int(pr + 6), 1)
        g = telemetry.ghost_fighter
        if g is None:
            return
        tint = C["ghost_tint"]
        ghost_col = C["red_parry"] if telemetry.effective_delay_ms <= 0 else tint
        gx, gy = g.x, g.y
        pygame.draw.circle(o, (*ghost_col, 44), (int(gx), int(gy)), 22)
        dashed_circle(o, (*ghost_col, 235), (gx, gy), 22, 2, 18, self.frame * 0.02)
        dashed_circle(o, (*ghost_col, 150), (gx, gy), 30, 1, 22, -self.frame * 0.02)
        hx, hy = pol(gx, gy, g.facing, 24)
        tip = pol(gx, gy, g.facing, 70)
        dashed_line(o, (*ghost_col, 230), (hx, hy), tip, 6, 4, 3)
        arrow_head(o, (*ghost_col, 240), tip, g.facing, 8)
        # dotted arrow ghost -> real position of the same fighter
        real = arena.fighters[g.fighter_id] if g.fighter_id in (0, 1) else a
        d = math.hypot(real.x - gx, real.y - gy)
        if d > 6:
            ang = math.atan2(real.y - gy, real.x - gx)
            p0 = pol(gx, gy, ang, 24)
            p1 = pol(real.x, real.y, ang + math.pi, 24)
            if d > 50:
                dotted_line(o, (*ghost_col, 230), p0, p1, 10, 2)
                arrow_head(o, (*ghost_col, 240), p1, ang, 11)
        self._debug_tag(o, self._ai_delay_label(telemetry), (gx, gy - 40), ghost_col)
        spec = WHITE_1
        half = math.radians(spec.arc_deg) / 2
        pts = [(gx, gy)] + arc_pts(gx, gy, spec.range_px, g.facing - half, g.facing + half, 16)
        pygame.draw.lines(o, (*ghost_col, 120), True, pts, 1)

    def _debug_tag(self, surf: pygame.Surface, s: str, pos: Point, color: Color) -> None:
        f = get_font(14, "ui", True)
        w, h = f.size(s)
        rect = pygame.Rect(0, 0, w + 14, h + 6)
        rect.center = (int(pos[0]), int(pos[1]))
        pygame.draw.rect(surf, (*C["paper_card"], 235), rect, border_radius=3)
        pygame.draw.rect(surf, (*C["ink_light"], 255), rect, 1, border_radius=3)
        pygame.draw.rect(surf, (*color, 255), (rect.x, rect.y, 4, rect.h), border_radius=2)
        self.text(surf, s, 13, C["ink_dark"], rect.center, "center", "ui", True)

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
                s = pygame.Surface(hl.size, pygame.SRCALPHA)
                pygame.draw.rect(s, (255, 255, 255, 55), s.get_rect(), border_radius=hl.height // 2)
                surf.blit(s, hl)
        pygame.draw.rect(surf, border or C["ink_dark"], rect, 2 if rect.height >= 12 else 1, border_radius=rect.height // 2)

    def _card(self, surf, rect, title: Optional[str] = None, accent: Optional[Color] = None) -> None:
        # Flat ink card: hairline frame, small seal square, quiet title.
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
            # backing plate
            plate = pygame.Surface((w + 16, 108), pygame.SRCALPHA)
            pygame.draw.rect(plate, (*C["paper_card"], 178), plate.get_rect(), border_radius=4)
            pygame.draw.rect(plate, (*C["ink_light"], 170), plate.get_rect(), 1, border_radius=4)
            out.blit(plate, (x0 - 8, 8))
            acc = C["ink_dark"] if left else C["vermilion"]
            name = self.NAMES[idx]
            self.text(out, name, 17, acc, (x0 + (0 if left else w), 12), "topleft" if left else "topright", "brush", True)
            # BO3 round seals
            for k in range(2):
                sx = x0 + (130 + k * 24 if left else w - 130 - k * 24 - 18)
                won = arena.scores[idx] > k
                r = pygame.Rect(sx, 14, 18, 18)
                pygame.draw.rect(out, C["red_parry"] if won else C["ink_wash"], r, border_radius=3)
                pygame.draw.rect(out, C["ink_dark"], r, 2, border_radius=3)
                if won:
                    self.text(out, "胜", 12, C["paper_card"], r.center, "center", "brush", True)
            bar = pygame.Rect(x0, 38, w, 18)
            if not left:
                pass
            hpf = f.hp / max(1.0, f.max_hp)
            hcol = mix(C["hp_red"], C["hp_green"], clamp((hpf - 0.15) / 0.5))
            self._draw_bar_dir(out, bar, hpf, hcol, left, trail=self.hp_trail[idx] / max(1.0, f.max_hp))
            self.text(out, f"{int(max(0, f.hp))}", 12, C["paper_card"], (bar.x + 8, bar.centery) if left else (bar.right - 8, bar.centery),
                      "midleft" if left else "midright", "ui", True)
            self._draw_bar_dir(out, pygame.Rect(x0, 60, w, 9), f.stamina / max(1.0, f.max_stamina), C["stamina_gold"], left)
            rage_full = f.rage >= f.max_rage - 1e-3
            rcol = C["rage_flame"] if not rage_full else mix(C["rage_flame"], C["blue_tier2"], 0.5 + 0.5 * math.sin(self.frame * 0.3))
            self._draw_bar_dir(out, pygame.Rect(x0, 72, w, 9), f.rage / max(1.0, f.max_rage), rcol, left)
            # Showdown Boss Silver-White Aegis Shield bar when max_aegis > 0!
            if f.max_aegis > 0.0:
                af = f.aegis / max(1.0, f.max_aegis)
                acol = C["red_parry"] if f.aegis_broken_ticks > 0 else C["aegis_silver"]
                self._draw_bar_dir(out, pygame.Rect(x0, 112, w, 10), af, acol, left)
                albl = "罡气已破 · 易伤!" if f.aegis_broken_ticks > 0 else f"征神罡气 {int(f.aegis)}/{int(f.max_aegis)}"
                self.text(out, albl, 11, C["aegis_rim"], (x0 + w // 2, 128), "center", "ui", True)
            # skill badges (4 compact pills: Q spools, F break, C heal, V ult)
            badges = (
                (f"Q索{f.grapple_charges}", 0 if f.grapple_charges > 0 else 1, 1, C["grapple_cyan"]),
                ("F 拆火", f.break_cd, BREAK_COOLDOWN_TICKS, C["awaken_flame"]),
                (f"C药x{f.heal_charges}", 0 if f.heal_charges > 0 else 1, 1, C["heal_jade"]),
                ("V 觉醒", 0 if rage_full else 1, 1, C["awaken_flame"]),
            )
            for k, (lab, cd, tot, col) in enumerate(badges):
                bx = x0 + (k * 75 if left else w - 70 - k * 75)
                r = pygame.Rect(bx, 86, 70, 22)
                ready = cd <= 0
                if lab.startswith("V") and f.awakened_ticks > 0:
                    pygame.draw.rect(out, C["vermilion"], r, border_radius=3)
                    pygame.draw.rect(out, C["vermilion"], r, 1, border_radius=3)
                    self.text(out, f"觉醒{f.awakened_ticks // TICK_RATE + 1}s", 11, C["paper_card"], r.center, "center", "ui", True)
                    continue
                pygame.draw.rect(out, C["paper_card"] if ready else C["ink_wash"], r, border_radius=3)
                if not ready and tot > 1:
                    cw = int(r.width * (1 - clamp(cd / tot)))
                    pygame.draw.rect(out, mix(col, C["paper_card"], 0.72), (r.x, r.y, cw, r.height), border_radius=3)
                pygame.draw.rect(out, C["ink_mid"] if ready else C["ink_light"], r, 1, border_radius=3)
                if ready:
                    pygame.draw.circle(out, C["vermilion"], (r.x + 7, r.y + 7), 2)
                self.text(out, lab, 11, C["ink_dark"] if ready else C["ink_mid"], r.center, "center", "ui", True)
        # center timer seal + 4-floor Sunset Pavilion navigator strip
        secs = max(0, math.ceil(arena.time_left_ticks / TICK_RATE))
        cx, cy = ARENA_WIDTH // 2, 34
        pygame.draw.circle(out, (*C["paper_card"],), (cx, cy), 27)
        pygame.draw.circle(out, C["ink_mid"], (cx, cy), 27, 1)
        pygame.draw.circle(out, C["vermilion"], (cx, cy), 23, 1)
        tcol = C["red_parry"] if secs <= 10 else C["ink_dark"]
        self.text(out, f"{secs}", 26, tcol, (cx, cy - 1), "center", "brush", True)
        if tel.game_mode == GameMode.SHOWDOWN_PVE:
            hdr_sub = f"征神第 {tel.showdown_stage} 关 · {tel.showdown_boss_name}"
        elif tel.game_mode == GameMode.DOJO_TUTORIAL:
            hdr_sub = "武道试招 · 极速道场"
        else:
            hdr_sub = f"第 {arena.round_index} 回合 · BO3"
        self.text(out, hdr_sub, 12, C["ink_mid"], (cx, 68), "center", "ui", True)
        # 4-floor indicator pills (院 / 一层 / 二层 / 天台)
        p1_fl, p2_fl = arena.fighters[0].floor, arena.fighters[1].floor
        fw, fgap = 46, 4
        fx0 = cx - (4 * fw + 3 * fgap) // 2
        for fid in range(4):
            fr = pygame.Rect(fx0 + fid * (fw + fgap), 80, fw, 20)
            is_p1 = fid == p1_fl
            pygame.draw.rect(out, C["ink_dark"] if is_p1 else C["paper_card"], fr, border_radius=3)
            pygame.draw.rect(out, C["ink_dark"] if is_p1 else C["ink_wash"], fr, 1, border_radius=3)
            self.text(out, FLOOR_LAYOUTS[fid].short_tag, 11, C["paper_card"] if is_p1 else C["ink_mid"], fr.center, "center", "ui", is_p1)
            if fid == p2_fl:
                pygame.draw.circle(out, C["red_parry"], (fr.right - 5, fr.y + 5), 4)
        # Dojo Tutorial banner
        if tel.game_mode == GameMode.DOJO_TUTORIAL and tel.dojo_step_title:
            ban = pygame.Rect(ARENA_WIDTH // 2 - 280, 108, 560, 62)
            pygame.draw.rect(out, C["paper_card"], ban, border_radius=4)
            pygame.draw.rect(out, C["ink_light"], ban, 1, border_radius=4)
            pygame.draw.line(out, C["vermilion"], (ban.x + 18, ban.y + 8), (ban.right - 18, ban.y + 8), 2)
            self.text(out, f"{tel.dojo_step_title}   |   {tel.dojo_progress}", 14, C["ink_dark"], (ban.centerx, ban.y + 20), "center", "ui", True)
            self.text(out, tel.dojo_step_hint, 13, C["ink_dark"], (ban.centerx, ban.y + 42), "center", "ui")
        elif tel.ready_ticks > 0:
            ban = pygame.Rect(ARENA_WIDTH // 2 - 140, 118, 280, 44)
            pygame.draw.rect(out, C["paper_card"], ban, border_radius=4)
            pygame.draw.rect(out, C["ink_light"], ban, 1, border_radius=4)
            self.text(out, "比武开始 · 请接招", 24, C["ink_dark"], ban.center, "center", "brush", True)
        if tel.slow_motion:
            self.text_outlined(out, "慢放", 20, C["blue_focus"], C["paper_card"], (cx, 118), "center", "brush")
        if tel.spectator_mode:
            sy = 142 if tel.slow_motion else 120
            sw = get_font(15, "ui", True).size("观战模式 AI vs AI")[0] + 24
            srect = pygame.Rect(cx - sw // 2, sy - 12, sw, 24)
            pygame.draw.rect(out, C["paper_card"], srect, border_radius=3)
            pygame.draw.rect(out, C["ink_wash"], srect, 1, border_radius=3)
            self.text(out, "观战模式 AI vs AI", 15, C["vermilion"], (cx, sy), "center", "ui", True)
        # Bottom-left live input pill
        if not tel.spectator_mode and not arena.match_over:
            act_txt = "输入响应: " + (" ".join(tel.active_keys) if tel.active_keys else "就绪 (WASD/左键/右键/空格/Q+左键/C/F/V · ESC暂停)")
            tw = get_font(12, "ui", True).size(act_txt)[0]
            pb = pygame.Rect(14, ARENA_HEIGHT - 32, tw + 16, 24)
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
        # --- title seal ---
        r = pygame.Rect(X, 10, W, 58)
        self._card(out, r, accent=C["vermilion"])
        self.text(out, "永劫无间2D", 28, C["ink_dark"], (X + 14, 13), "topleft", "brush", True)
        self.text(out, "· NARAKA 2D ·", 13, C["ink_mid"], (X + 16, 47), "topleft", "ui", True)
        seal = pygame.Rect(r.right - 48, r.y + 9, 40, 40)
        pygame.draw.rect(out, C["vermilion"], seal, border_radius=3)
        pygame.draw.rect(out, C["paper_card"], seal.inflate(-8, -8), 2, border_radius=3)
        self.text(out, "剑", 26, C["paper_card"], seal.center, "center", "brush", True)

        # --- AI mode + latency badge ---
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
        self.text(out, tel.ai_label or "", 12, C["ink_mid"], (r.x + 12, r.bottom - 18), "topleft", "ui")

        # --- GRU playstyle ---
        r = pygame.Rect(X, 192, W, 148)
        gru_title = "GRU 玩家流派实时识别" if tel.deep_ai_active else "GRU 流派识别（PPO 对手时启用）"
        self._card(out, r, gru_title, C["p1_accent"] if tel.deep_ai_active else C["ink_light"])
        probs = list(tel.style_probs) + [0.0] * 4
        top = int(clamp(tel.detected_style_idx, 0, 3))
        for k in range(4):
            y = r.y + 34 + k * 27
            is_top = k == top
            if is_top:
                pygame.draw.rect(out, C["vermilion_wash"], (r.x + 6, y - 3, r.w - 12, 25), border_radius=3)
                pygame.draw.polygon(out, C["vermilion"], [(r.x + 12, y + 9), (r.x + 18, y + 3), (r.x + 24, y + 9), (r.x + 18, y + 15)])
            self.text(out, STYLE_NAMES_CN[k], 13, C["ink_dark"] if is_top else C["ink_mid"], (r.x + 28, y + 9), "midleft", "ui", is_top)
            bar = pygame.Rect(r.x + 130, y + 4, 112, 10)
            self._hbar(out, bar, probs[k], C["ink_dark"] if is_top else C["ink_light"], border=C["ink_light"])
            self.text(out, f"{int(round(probs[k] * 100))}%", 12, C["ink_dark"], (r.right - 8, y + 9), "midright", "ui", True)

        # --- PPO intent top-3 + visible Counter-Tactic readout ---
        r = pygame.Rect(X, 348, W, 112)
        self._card(out, r, "AI 实时策略 · 反制战术", C["indigo"])
        tactic = tel.counter_tactic_label or "均衡立回观察"
        tb = pygame.Rect(r.x + 10, r.y + 28, r.w - 20, 22)
        t_col = C["vermilion"] if "0ms" in tactic else C["indigo"]
        pygame.draw.rect(out, C["paper_panel"], tb, border_radius=3)
        pygame.draw.rect(out, t_col, (tb.x, tb.y, 5, tb.h), border_radius=2)
        self.text(out, tactic, 12, C["ink_dark"], tb.center, "center", "ui", True)
        ap = sorted(tel.action_probs, key=lambda p: -p[1])[:2]
        palette = [C["indigo"], C["ink_light"]]
        for k in range(2):
            y = r.y + 58 + k * 24
            if k < len(ap):
                lab, pv = ap[k]
                self.text(out, str(lab), 12, C["ink_dark"], (r.x + 14, y + 7), "midleft", "ui", k == 0)
                self._hbar(out, pygame.Rect(r.x + 116, y + 2, 126, 12), pv, palette[k], border=C["ink_light"])
                self.text(out, f"{int(round(pv * 100))}%", 12, C["ink_dark"], (r.right - 8, y + 7), "midright", "ui", True)
            else:
                self.text(out, "等待决策…" if k == 0 else "—", 12, C["ink_light"], (r.x + 14, y + 7), "midleft")
                self._hbar(out, pygame.Rect(r.x + 116, y + 2, 126, 12), 0.0, C["ink_light"], border=C["ink_light"])

        # --- DDA slider ---
        r = pygame.Rect(X, 468, W, 92)
        dda_title = "DDA 智能调难" if tel.deep_ai_active else "DDA 调难（PPO 对手时启用）"
        self._card(out, r, dda_title, C["ochre_gold"] if tel.deep_ai_active else C["ink_light"])
        ob = pygame.Rect(r.right - 62, r.y + 6, 52, 20)
        pygame.draw.rect(out, C["ink_dark"] if tel.dda_enabled else C["paper_card"], ob, border_radius=3)
        pygame.draw.rect(out, C["ink_dark"] if tel.dda_enabled else C["ink_light"], ob, 1, border_radius=3)
        self.text(out, "ON" if tel.dda_enabled else "OFF", 12, C["paper_card"] if tel.dda_enabled else C["ink_mid"], ob.center, "center", "ui", True)
        track = pygame.Rect(r.x + 16, r.y + 44, r.w - 32, 10)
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

        # --- status chips ---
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
        pygame.draw.rect(out, C["ink_wash"], fps_r, 1, border_radius=3)
        self.text(out, f"{int(round(tel.fps))} FPS", 12, C["ink_mid"], fps_r.center, "center", "ui", True)

        # --- hotkey legend ---
        r = pygame.Rect(X, 600, W, 112)
        self._card(out, r, "操作 · 热键", C["ink_mid"])
        lines = [
            "左键 白白蓝三连/长按蓝蓄  右键 振刀",
            "空格 蓄转闪  Q+左键 飞索  C 凝血  F 拆火",
        ]
        yy = r.y + 28
        for ln in lines:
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
        dim = pygame.Surface((ARENA_WIDTH, ARENA_HEIGHT), pygame.SRCALPHA)
        dim.fill((30, 26, 22, 70 if match else 34))
        out.blit(dim, (0, 0))
        w, h = (600, 424) if match else (460, 150)
        card = pygame.Rect(0, 0, w, h)
        card.center = (ARENA_WIDTH // 2, ARENA_HEIGHT // 2)
        # shadow, paper, scroll rods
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
        self.text(out, "决战终局", 18, C["ink_mid"], (card.centerx, card.y + 26), "center", "brush", True)
        self.text(out, wname, 46, wcol, (card.centerx, card.y + 68), "center", "brush", True)
        sc = pygame.Rect(0, 0, 160, 42)
        sc.center = (card.centerx, card.y + 122)
        pygame.draw.rect(out, C["ink_dark"], sc, border_radius=21)
        self.text(out, f"BO3  {s0} : {s1}", 23, C["paper_card"], sc.center, "center", "ui", True)
        pygame.draw.line(out, C["ink_light"], (card.x + 36, card.y + 154), (card.right - 36, card.y + 154), 1)
        rv = tel.latest_review
        y = card.y + 164
        footer_top = card.bottom - 62
        if tel.coach_status == "ready" and rv is not None:
            self.text(out, f"【{rv.title}】" if rv.title else "【武评】", 17, C["red_parry"], (card.x + 32, y), "topleft", "brush", True)
            y += 26
            for ln in self.wrap(rv.wuxia_comment, 15, card.w - 64, "brush", 3):
                if y + 20 > footer_top - 44:
                    break
                self.text(out, ln, 15, C["ink_dark"], (card.x + 32, y), "topleft", "brush")
                y += 22
            y += 6
            for tip in list(rv.tactical_tips)[:3]:
                if y + 18 > footer_top - 4:
                    break
                ln = self.wrap(tip, 13, card.w - 92, max_lines=1)[0]
                pygame.draw.circle(out, C["red_parry"], (card.x + 40, y + 8), 3)
                self.text(out, ln, 13, C["ink_mid"], (card.x + 52, y), "topleft")
                y += 21
        else:
            dots = "." * (1 + (self.frame // 14) % 3)
            self.text(out, f"复盘推演中{dots}", 22, C["ink_mid"], (card.centerx, card.y + 236), "center", "brush", True)
            self.text(out, "教练正在回看你的每一次出刀", 14, C["ink_light"], (card.centerx, card.y + 268), "center")

        # Dedicated bottom action bar with 3 clickable pill buttons (ZERO overlap!)
        pygame.draw.line(out, C["ink_light"], (card.x + 36, footer_top), (card.right - 36, footer_top), 1)
        pygame.draw.rect(out, C["paper_panel"], RESULT_CARD_REPORT_BTN, border_radius=18)
        pygame.draw.rect(out, C["ink_dark"], RESULT_CARD_REPORT_BTN, 2, border_radius=18)
        self.text(out, "[H] 打开HTML战报", 13, C["ink_dark"], RESULT_CARD_REPORT_BTN.center, "center", "ui", True)
        pygame.draw.rect(out, C["p1_accent"], RESULT_CARD_RESTART_BTN, border_radius=18)
        pygame.draw.rect(out, C["ink_dark"], RESULT_CARD_RESTART_BTN, 2, border_radius=18)
        self.text(out, "[R] 再来一局", 13, C["paper_card"], RESULT_CARD_RESTART_BTN.center, "center", "ui", True)
        pygame.draw.rect(out, C["paper_panel"], RESULT_CARD_MENU_BTN, border_radius=18)
        pygame.draw.rect(out, C["ink_dark"], RESULT_CARD_MENU_BTN, 2, border_radius=18)
        self.text(out, "[M] 返回主页", 13, C["ink_dark"], RESULT_CARD_MENU_BTN.center, "center", "ui", True)
