"""4-Floor Sunset Pavilion (落日武阁) architectural map topology, stealth bamboo, walls & portals."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Optional, Sequence, Tuple

from blade_mind.core.config import ARENA_CENTER, ARENA_RADIUS


@dataclass(frozen=True)
class WallRect:
    """Axis-aligned screen wall / balustrade blocking movement, LOS, and grapples."""

    x: float
    y: float
    w: float
    h: float
    label: str = "断墙"

    @property
    def cx(self) -> float:
        return self.x + self.w * 0.5

    @property
    def cy(self) -> float:
        return self.y + self.h * 0.5


@dataclass(frozen=True)
class BambooZone:
    """Stealth bamboo grove hiding a fighter from distant opponents."""

    x: float
    y: float
    radius: float


@dataclass(frozen=True)
class FloorPortal:
    """Doorway, spiral staircase, cloud ladder, or window drop connecting two floors."""

    portal_id: str
    label: str
    x: float
    y: float
    radius: float
    target_floor: int
    dest_x: float
    dest_y: float
    kind: str = "stairs"  # "door", "stairs", "window_drop"


@dataclass(frozen=True)
class FloorLayout:
    """Complete physical layout of one architectural floor in Sunset Pavilion."""

    floor_id: int
    name_cn: str
    short_tag: str
    shape: str                              # "circle" (courtyard) or "rect" (indoor floors)
    bounds: Tuple[float, float, float, float]  # (x, y, w, h) for rect, or (cx, cy, r, r) for circle
    pillars: Tuple[Tuple[float, float, float], ...]
    walls: Tuple[WallRect, ...]
    bamboos: Tuple[BambooZone, ...]
    portals: Tuple[FloorPortal, ...]
    bloom_spawn: Optional[Tuple[float, float]] = None
    theme_tint: Tuple[int, int, int] = (244, 239, 230)


# ---------------------------------------------------------------------------
# 落日武阁 · 4-Floor Architecture (0F Courtyard -> 1F Hall -> 2F Gallery -> 3F Cloud Terrace)
# ---------------------------------------------------------------------------
FLOOR_LAYOUTS: Dict[int, FloorLayout] = {
    0: FloorLayout(
        floor_id=0,
        name_cn="零层 · 竹林庭院",
        short_tag="庭院",
        shape="circle",
        bounds=(ARENA_CENTER[0], ARENA_CENTER[1], ARENA_RADIUS, ARENA_RADIUS),
        pillars=(
            (336.0, 260.0, 26.0),
            (624.0, 260.0, 26.0),
            (336.0, 494.0, 26.0),
            (624.0, 494.0, 26.0),
        ),
        walls=(
            # Northern Pavilion Facade flanking the Grand Gate
            WallRect(340.0, 118.0, 92.0, 20.0, "阁墙"),
            WallRect(528.0, 118.0, 92.0, 20.0, "阁墙"),
        ),
        bamboos=(
            BambooZone(242.0, 382.0, 56.0),
            BambooZone(718.0, 382.0, 56.0),
        ),
        portals=(
            FloorPortal(
                portal_id="gate_0_to_1",
                label="落日阁大门 → 1F",
                x=480.0,
                y=126.0,
                radius=34.0,
                target_floor=1,
                dest_x=480.0,
                dest_y=528.0,
                kind="door",
            ),
        ),
        bloom_spawn=(480.0, 588.0),
        theme_tint=(244, 239, 230),
    ),
    1: FloorLayout(
        floor_id=1,
        name_cn="一层 · 阁楼正厅",
        short_tag="一层",
        shape="rect",
        bounds=(160.0, 125.0, 640.0, 485.0),
        pillars=(
            (310.0, 250.0, 24.0),
            (650.0, 250.0, 24.0),
            (310.0, 480.0, 24.0),
            (650.0, 480.0, 24.0),
        ),
        walls=(
            # Central ink-painted folding screen & side partition
            WallRect(410.0, 344.0, 140.0, 24.0, "山水屏风"),
            WallRect(218.0, 344.0, 74.0, 22.0, "雕花隔断"),
        ),
        bamboos=(),
        portals=(
            FloorPortal(
                portal_id="door_1_to_0",
                label="正门 → 庭院",
                x=480.0,
                y=588.0,
                radius=34.0,
                target_floor=0,
                dest_x=480.0,
                dest_y=188.0,
                kind="door",
            ),
            FloorPortal(
                portal_id="stairs_1_to_2",
                label="东旋梯 ↑ 2F",
                x=748.0,
                y=182.0,
                radius=34.0,
                target_floor=2,
                dest_x=662.0,
                dest_y=236.0,
                kind="stairs",
            ),
        ),
        bloom_spawn=None,
        theme_tint=(238, 231, 218),
    ),
    2: FloorLayout(
        floor_id=2,
        name_cn="二层 · 雕花雅阁",
        short_tag="二层",
        shape="rect",
        bounds=(190.0, 145.0, 580.0, 440.0),
        pillars=(
            (360.0, 275.0, 22.0),
            (600.0, 275.0, 22.0),
            (480.0, 465.0, 22.0),
        ),
        walls=(
            WallRect(320.0, 355.0, 110.0, 22.0, "长案"),
            WallRect(530.0, 355.0, 110.0, 22.0, "长案"),
        ),
        bamboos=(),
        portals=(
            FloorPortal(
                portal_id="stairs_2_to_1",
                label="东旋梯 ↓ 1F",
                x=724.0,
                y=198.0,
                radius=32.0,
                target_floor=1,
                dest_x=676.0,
                dest_y=232.0,
                kind="stairs",
            ),
            FloorPortal(
                portal_id="stairs_2_to_3",
                label="西云梯 ↑ 3F",
                x=236.0,
                y=198.0,
                radius=32.0,
                target_floor=3,
                dest_x=312.0,
                dest_y=252.0,
                kind="stairs",
            ),
            FloorPortal(
                portal_id="window_2_to_0",
                label="南窗跃下 ↓ 庭院",
                x=480.0,
                y=564.0,
                radius=30.0,
                target_floor=0,
                dest_x=480.0,
                dest_y=230.0,
                kind="window_drop",
            ),
        ),
        bloom_spawn=(480.0, 215.0),
        theme_tint=(234, 228, 219),
    ),
    3: FloorLayout(
        floor_id=3,
        name_cn="三层 · 飞檐天台",
        short_tag="天台",
        shape="rect",
        bounds=(210.0, 155.0, 540.0, 410.0),
        pillars=(
            (370.0, 360.0, 25.0),
            (590.0, 360.0, 25.0),
        ),
        walls=(),
        bamboos=(),
        portals=(
            FloorPortal(
                portal_id="stairs_3_to_2",
                label="西云梯 ↓ 2F",
                x=254.0,
                y=205.0,
                radius=32.0,
                target_floor=2,
                dest_x=302.0,
                dest_y=244.0,
                kind="stairs",
            ),
            FloorPortal(
                portal_id="eave_3_to_0",
                label="飞檐纵跃 ↓ 庭院",
                x=480.0,
                y=544.0,
                radius=30.0,
                target_floor=0,
                dest_x=480.0,
                dest_y=280.0,
                kind="window_drop",
            ),
        ),
        bloom_spawn=None,
        theme_tint=(240, 242, 245),
    ),
}

FLOOR_NAMES_CN: Tuple[str, ...] = tuple(FLOOR_LAYOUTS[i].name_cn for i in range(4))


def get_floor_layout(floor_id: int) -> FloorLayout:
    return FLOOR_LAYOUTS.get(int(floor_id), FLOOR_LAYOUTS[0])


def segment_intersects_rect(
    x1: float, y1: float, x2: float, y2: float, rect: WallRect, pad: float = 0.0
) -> bool:
    """Liang-Barsky segment-AABB intersection test."""
    min_x = rect.x - pad
    max_x = rect.x + rect.w + pad
    min_y = rect.y - pad
    max_y = rect.y + rect.h + pad
    dx = x2 - x1
    dy = y2 - y1
    t0, t1 = 0.0, 1.0
    for p, q in (
        (-dx, x1 - min_x),
        (dx, max_x - x1),
        (-dy, y1 - min_y),
        (dy, max_y - y1),
    ):
        if abs(p) < 1e-9:
            if q < 0.0:
                return False
        else:
            r = q / p
            if p < 0.0:
                if r > t1:
                    return False
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return False
                if r < t1:
                    t1 = r
    return t0 <= t1


def push_circle_out_of_rect(
    x: float, y: float, radius: float, rect: WallRect
) -> Tuple[float, float]:
    """Resolve circle vs AABB penetration cleanly."""
    closest_x = max(rect.x, min(x, rect.x + rect.w))
    closest_y = max(rect.y, min(y, rect.y + rect.h))
    dx = x - closest_x
    dy = y - closest_y
    dist_sq = dx * dx + dy * dy
    if dist_sq >= radius * radius:
        return x, y
    if dist_sq < 1e-8:
        # Center inside rect -> push out nearest side
        left_pen = x - rect.x
        right_pen = rect.x + rect.w - x
        top_pen = y - rect.y
        bot_pen = rect.y + rect.h - y
        m = min(left_pen, right_pen, top_pen, bot_pen)
        if m == left_pen:
            return rect.x - radius, y
        if m == right_pen:
            return rect.x + rect.w + radius, y
        if m == top_pen:
            return x, rect.y - radius
        return x, rect.y + rect.h + radius
    dist = math.sqrt(dist_sq)
    overlap = radius - dist
    return x + (dx / dist) * overlap, y + (dy / dist) * overlap


def clamp_to_floor(x: float, y: float, radius: float, floor_id: int) -> Tuple[float, float]:
    """Clamp fighter position inside the active floor's geometric boundary."""
    layout = get_floor_layout(floor_id)
    if layout.shape == "circle":
        cx, cy, r, _ = layout.bounds
        max_r = r - radius
        dx, dy = x - cx, y - cy
        d = math.hypot(dx, dy)
        if d > max_r and d > 1e-6:
            s = max_r / d
            return cx + dx * s, cy + dy * s
        return x, y
    bx, by, bw, bh = layout.bounds
    nx = max(bx + radius, min(bx + bw - radius, x))
    ny = max(by + radius, min(by + bh - radius, y))
    return nx, ny


def is_in_bamboo(x: float, y: float, floor_id: int) -> bool:
    layout = get_floor_layout(floor_id)
    for b in layout.bamboos:
        if math.hypot(x - b.x, y - b.y) <= b.radius:
            return True
    return False


def find_portal_toward_floor(cur_floor: int, target_floor: int) -> Optional[FloorPortal]:
    """Return the portal on `cur_floor` that moves closer to `target_floor` (BFS 1-step)."""
    if cur_floor == target_floor:
        return None
    layout = get_floor_layout(cur_floor)
    # Direct link first
    for p in layout.portals:
        if p.target_floor == target_floor:
            return p
    # Otherwise step up (+1) or down (-1)
    want_step = cur_floor + 1 if target_floor > cur_floor else cur_floor - 1
    for p in layout.portals:
        if p.target_floor == want_step:
            return p
    return layout.portals[0] if layout.portals else None


def floor_los_blocked(
    x1: float, y1: float, x2: float, y2: float, floor_id: int
) -> bool:
    """Check if pillars or walls on `floor_id` occlude line of sight."""
    layout = get_floor_layout(floor_id)
    for px, py, pr in layout.pillars:
        vx, vy = x2 - x1, y2 - y1
        seg_sq = vx * vx + vy * vy
        if seg_sq < 1e-9:
            continue
        t = max(0.0, min(1.0, ((px - x1) * vx + (py - y1) * vy) / seg_sq))
        cx, cy = x1 + t * vx, y1 + t * vy
        if (cx - px) ** 2 + (cy - py) ** 2 <= pr * pr:
            return True
    for w in layout.walls:
        if segment_intersects_rect(x1, y1, x2, y2, w):
            return True
    return False
