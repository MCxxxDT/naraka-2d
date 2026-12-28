"""6-Floor Sunset Pavilion (落日武阁) architectural map topology, stealth bamboo, walls, shrines & portals."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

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
    shrine_spawn: Optional[Tuple[float, float]] = None
    theme_tint: Tuple[int, int, int] = (244, 239, 230)
    pillar_kind: str = "stone"              # "stone", "lacquer", "lion"
    spawn_p0: Tuple[float, float] = (250.0, 390.0)
    spawn_p1: Tuple[float, float] = (710.0, 390.0)


# ---------------------------------------------------------------------------
# 落日武阁 · 6-Floor Spacious Architecture
#   0F 竹林庭院 (circle r=540, 1080px diameter!)
#   1F 阁楼正厅 (1080x800 hall)
#   2F 雕花雅阁 (1000x740 gallery)
#   3F 观澜回廊 (1140x580 long bridge corridor)
#   4F 陨星演武场 (1020x820 spacious duel ground)
#   5F 飞檐天台 (920x720 cloud-sea summit)
# ---------------------------------------------------------------------------
FLOOR_LAYOUTS: Dict[int, FloorLayout] = {
    0: FloorLayout(
        floor_id=0,
        name_cn="零层 · 竹林庭院",
        short_tag="庭院",
        shape="circle",
        bounds=(ARENA_CENTER[0], ARENA_CENTER[1], ARENA_RADIUS, ARENA_RADIUS),
        pillars=(
            (260.0, 160.0, 28.0),
            (700.0, 160.0, 28.0),
            (260.0, 560.0, 28.0),
            (700.0, 560.0, 28.0),
        ),
        walls=(
            # Northern Pavilion Facade flanking the Grand Gate
            WallRect(310.0, -138.0, 114.0, 22.0, "阁墙"),
            WallRect(536.0, -138.0, 114.0, 22.0, "阁墙"),
        ),
        bamboos=(
            BambooZone(95.0, 360.0, 68.0),
            BambooZone(865.0, 360.0, 68.0),
        ),
        portals=(
            FloorPortal(
                portal_id="gate_0_to_1",
                label="落日阁大门 → 1F",
                x=480.0,
                y=-126.0,
                radius=40.0,
                target_floor=1,
                dest_x=480.0,
                dest_y=640.0,
                kind="door",
            ),
        ),
        bloom_spawn=(480.0, 770.0),
        shrine_spawn=(480.0, 115.0),
        theme_tint=(244, 239, 230),
        pillar_kind="stone",
        spawn_p0=(250.0, 390.0),
        spawn_p1=(710.0, 390.0),
    ),
    1: FloorLayout(
        floor_id=1,
        name_cn="一层 · 阁楼正厅",
        short_tag="一层",
        shape="rect",
        bounds=(-60.0, -40.0, 1080.0, 800.0),
        pillars=(
            (180.0, 150.0, 26.0),
            (780.0, 150.0, 26.0),
            (180.0, 570.0, 26.0),
            (780.0, 570.0, 26.0),
        ),
        walls=(
            # Twin ink-painted folding screens leaving wide central & flank dodge lanes
            WallRect(390.0, 195.0, 180.0, 24.0, "山水屏风"),
            WallRect(390.0, 505.0, 180.0, 24.0, "雕花隔断"),
        ),
        bamboos=(),
        portals=(
            FloorPortal(
                portal_id="door_1_to_0",
                label="正门 → 庭院",
                x=480.0,
                y=720.0,
                radius=38.0,
                target_floor=0,
                dest_x=480.0,
                dest_y=-40.0,
                kind="door",
            ),
            FloorPortal(
                portal_id="stairs_1_to_2",
                label="东旋梯 ↑ 2F",
                x=955.0,
                y=40.0,
                radius=38.0,
                target_floor=2,
                dest_x=840.0,
                dest_y=120.0,
                kind="stairs",
            ),
        ),
        bloom_spawn=None,
        shrine_spawn=(480.0, 360.0),
        theme_tint=(238, 231, 218),
        pillar_kind="lacquer",
        spawn_p0=(220.0, 360.0),
        spawn_p1=(740.0, 360.0),
    ),
    2: FloorLayout(
        floor_id=2,
        name_cn="二层 · 雕花雅阁",
        short_tag="二层",
        shape="rect",
        bounds=(-20.0, -10.0, 1000.0, 740.0),
        pillars=(
            (250.0, 190.0, 24.0),
            (710.0, 190.0, 24.0),
            (480.0, 530.0, 24.0),
        ),
        walls=(
            WallRect(140.0, 348.0, 150.0, 24.0, "长案"),
            WallRect(670.0, 348.0, 150.0, 24.0, "长案"),
        ),
        bamboos=(),
        portals=(
            FloorPortal(
                portal_id="stairs_2_to_1",
                label="东旋梯 ↓ 1F",
                x=915.0,
                y=52.0,
                radius=36.0,
                target_floor=1,
                dest_x=860.0,
                dest_y=115.0,
                kind="stairs",
            ),
            FloorPortal(
                portal_id="stairs_2_to_3",
                label="西云梯 ↑ 3F",
                x=45.0,
                y=52.0,
                radius=36.0,
                target_floor=3,
                dest_x=60.0,
                dest_y=180.0,
                kind="stairs",
            ),
            FloorPortal(
                portal_id="window_2_to_0",
                label="南窗跃下 ↓ 庭院",
                x=480.0,
                y=690.0,
                radius=36.0,
                target_floor=0,
                dest_x=480.0,
                dest_y=40.0,
                kind="window_drop",
            ),
        ),
        bloom_spawn=(480.0, 95.0),
        shrine_spawn=None,
        theme_tint=(234, 228, 219),
        pillar_kind="lacquer",
        spawn_p0=(220.0, 400.0),
        spawn_p1=(740.0, 400.0),
    ),
    3: FloorLayout(
        floor_id=3,
        name_cn="三层 · 观澜回廊",
        short_tag="回廊",
        shape="rect",
        bounds=(-90.0, 70.0, 1140.0, 580.0),
        pillars=(
            (190.0, 230.0, 24.0),
            (480.0, 480.0, 24.0),
            (770.0, 230.0, 24.0),
        ),
        walls=(
            WallRect(310.0, 348.0, 110.0, 22.0, "回廊屏风"),
            WallRect(540.0, 348.0, 110.0, 22.0, "回廊屏风"),
        ),
        bamboos=(
            BambooZone(30.0, 490.0, 62.0),
            BambooZone(930.0, 210.0, 62.0),
        ),
        portals=(
            FloorPortal(
                portal_id="stairs_3_to_2",
                label="西云梯 ↓ 2F",
                x=-26.0,
                y=140.0,
                radius=36.0,
                target_floor=2,
                dest_x=130.0,
                dest_y=120.0,
                kind="stairs",
            ),
            FloorPortal(
                portal_id="bridge_3_to_4",
                label="东虹桥 ↑ 4F",
                x=985.0,
                y=575.0,
                radius=36.0,
                target_floor=4,
                dest_x=120.0,
                dest_y=640.0,
                kind="stairs",
            ),
        ),
        bloom_spawn=(480.0, 585.0),
        shrine_spawn=(480.0, 145.0),
        theme_tint=(226, 236, 234),
        pillar_kind="lacquer",
        spawn_p0=(180.0, 360.0),
        spawn_p1=(780.0, 360.0),
    ),
    4: FloorLayout(
        floor_id=4,
        name_cn="四层 · 陨星演武场",
        short_tag="演武",
        shape="rect",
        bounds=(-30.0, -50.0, 1020.0, 820.0),
        pillars=(
            (200.0, 160.0, 28.0),
            (760.0, 160.0, 28.0),
            (200.0, 560.0, 28.0),
            (760.0, 560.0, 28.0),
        ),
        walls=(
            WallRect(410.0, 115.0, 140.0, 22.0, "断壁"),
            WallRect(410.0, 585.0, 140.0, 22.0, "断壁"),
        ),
        bamboos=(),
        portals=(
            FloorPortal(
                portal_id="bridge_4_to_3",
                label="西虹桥 ↓ 3F",
                x=35.0,
                y=705.0,
                radius=36.0,
                target_floor=3,
                dest_x=880.0,
                dest_y=520.0,
                kind="stairs",
            ),
            FloorPortal(
                portal_id="ladder_4_to_5",
                label="北云梯 ↑ 5F",
                x=480.0,
                y=12.0,
                radius=38.0,
                target_floor=5,
                dest_x=180.0,
                dest_y=115.0,
                kind="stairs",
            ),
        ),
        bloom_spawn=None,
        shrine_spawn=(480.0, 360.0),
        theme_tint=(242, 232, 222),
        pillar_kind="stone",
        spawn_p0=(210.0, 360.0),
        spawn_p1=(750.0, 360.0),
    ),
    5: FloorLayout(
        floor_id=5,
        name_cn="五层 · 飞檐天台",
        short_tag="天台",
        shape="rect",
        bounds=(20.0, 0.0, 920.0, 720.0),
        pillars=(
            (270.0, 360.0, 28.0),
            (690.0, 360.0, 28.0),
        ),
        walls=(),
        bamboos=(),
        portals=(
            FloorPortal(
                portal_id="ladder_5_to_4",
                label="西云梯 ↓ 4F",
                x=84.0,
                y=64.0,
                radius=36.0,
                target_floor=4,
                dest_x=480.0,
                dest_y=110.0,
                kind="stairs",
            ),
            FloorPortal(
                portal_id="eave_5_to_0",
                label="飞檐纵跃 ↓ 庭院",
                x=480.0,
                y=680.0,
                radius=36.0,
                target_floor=0,
                dest_x=480.0,
                dest_y=180.0,
                kind="window_drop",
            ),
            FloorPortal(
                portal_id="bridge_5_to_6",
                label="寒渊栈道 ↑ 6F",
                x=890.0,
                y=360.0,
                radius=36.0,
                target_floor=6,
                dest_x=110.0,
                dest_y=360.0,
                kind="stairs",
            ),
        ),
        bloom_spawn=None,
        shrine_spawn=None,
        theme_tint=(238, 242, 248),
        pillar_kind="lion",
        spawn_p0=(160.0, 360.0),
        spawn_p1=(800.0, 360.0),
    ),
    6: FloorLayout(
        floor_id=6,
        name_cn="六层 · 霜渊古台",
        short_tag="霜渊",
        shape="rect",
        bounds=(-50.0, -20.0, 1060.0, 760.0),
        pillars=(
            (240.0, 200.0, 26.0),
            (720.0, 200.0, 26.0),
            (240.0, 520.0, 26.0),
            (720.0, 520.0, 26.0),
        ),
        walls=(
            WallRect(410.0, 270.0, 140.0, 22.0, "玄冰壁"),
            WallRect(410.0, 430.0, 140.0, 22.0, "玄冰壁"),
        ),
        bamboos=(
            BambooZone(90.0, 150.0, 62.0),
            BambooZone(870.0, 570.0, 62.0),
        ),
        portals=(
            FloorPortal(
                portal_id="bridge_6_to_5",
                label="寒渊栈道 ↓ 5F",
                x=30.0,
                y=360.0,
                radius=36.0,
                target_floor=5,
                dest_x=800.0,
                dest_y=360.0,
                kind="stairs",
            ),
            FloorPortal(
                portal_id="gate_6_to_7",
                label="赤火熔门 ↑ 7F",
                x=930.0,
                y=360.0,
                radius=36.0,
                target_floor=7,
                dest_x=110.0,
                dest_y=360.0,
                kind="door",
            ),
        ),
        bloom_spawn=(480.0, 90.0),
        shrine_spawn=(480.0, 635.0),
        theme_tint=(214, 232, 248),
        pillar_kind="stone",
        spawn_p0=(180.0, 360.0),
        spawn_p1=(780.0, 360.0),
    ),
    7: FloorLayout(
        floor_id=7,
        name_cn="七层 · 赤炎熔炉",
        short_tag="熔炉",
        shape="rect",
        bounds=(-40.0, -30.0, 1040.0, 780.0),
        pillars=(
            (310.0, 190.0, 30.0),
            (650.0, 190.0, 30.0),
            (310.0, 530.0, 30.0),
            (650.0, 530.0, 30.0),
        ),
        walls=(
            WallRect(120.0, 350.0, 120.0, 24.0, "熔岩墙"),
            WallRect(720.0, 350.0, 120.0, 24.0, "熔岩墙"),
        ),
        bamboos=(
            BambooZone(480.0, 630.0, 58.0),
        ),
        portals=(
            FloorPortal(
                portal_id="gate_7_to_6",
                label="赤火熔门 ↓ 6F",
                x=30.0,
                y=360.0,
                radius=36.0,
                target_floor=6,
                dest_x=840.0,
                dest_y=360.0,
                kind="door",
            ),
            FloorPortal(
                portal_id="summit_7_to_0",
                label="轮回云梯 → 登顶循环",
                x=480.0,
                y=60.0,
                radius=38.0,
                target_floor=0,
                dest_x=480.0,
                dest_y=360.0,
                kind="stairs",
            ),
        ),
        bloom_spawn=(480.0, 130.0),
        shrine_spawn=(480.0, 360.0),
        theme_tint=(246, 218, 206),
        pillar_kind="lacquer",
        spawn_p0=(180.0, 360.0),
        spawn_p1=(780.0, 360.0),
    ),
}

NUM_FLOORS: int = len(FLOOR_LAYOUTS)
FLOOR_NAMES_CN: Tuple[str, ...] = tuple(FLOOR_LAYOUTS[i].name_cn for i in range(NUM_FLOORS))


def get_floor_layout(floor_id: int) -> FloorLayout:
    return FLOOR_LAYOUTS.get(int(floor_id), FLOOR_LAYOUTS[0])


def get_floor_world_rect(floor_id: int) -> Tuple[float, float, float, float]:
    """Return (min_x, min_y, width, height) enclosing the floor geometry."""
    layout = get_floor_layout(floor_id)
    if layout.shape == "circle":
        cx, cy, r, _ = layout.bounds
        return (cx - r, cy - r, r * 2.0, r * 2.0)
    return layout.bounds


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
    """Return the portal on `cur_floor` that moves closer to `target_floor`."""
    if cur_floor == target_floor:
        return None
    layout = get_floor_layout(cur_floor)
    for p in layout.portals:
        if p.target_floor == target_floor:
            return p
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
