"""16-biome Infinite Tower Shuffle Bag, Swimming Water Zones & Telegraphed Hazards (zero pygame!).

Implements Issue #12 Slice 1 cleanly without breaking classic FLOOR_LAYOUTS[0..7] or RL contracts:
  - 16 distinct pure-2D top-down Tower map variants drawn via a non-repeating shuffle bag.
  - Boss archetype & difficulty are completely decoupled from map layout/theme.
  - Swimming WaterZones (`WATER_SPEED_MULT = 0.55`, stamina drain, blocks charge/parry/heal).
  - Telegraphed ArenaHazards (`spikes` warning -> erupt -> cooldown; `barrel` fuse -> blast).
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import List, Optional, Tuple

WATER_SPEED_MULT: float = 0.55
WATER_STAMINA_DRAIN_PER_TICK: float = 0.16


@dataclass(frozen=True)
class WaterZone:
    x: float
    y: float
    rx: float
    ry: float
    label: str = "水域"

    def contains(self, px: float, py: float) -> bool:
        dx = (px - self.x) / max(1.0, self.rx)
        dy = (py - self.y) / max(1.0, self.ry)
        return (dx * dx + dy * dy) <= 1.0


@dataclass(frozen=True)
class ArenaHazard:
    hazard_id: str
    kind: str               # "spikes" | "barrel"
    x: float
    y: float
    radius: float
    cycle_ticks: int = 360  # For spikes: full period
    telegraph_ticks: int = 66
    active_ticks: int = 24
    damage: float = 48.0
    knockback_px: float = 75.0


@dataclass(frozen=True)
class TowerMapVariant:
    variant_id: int
    theme_floor_id: int     # 0..7 underlying architecture layout
    title_cn: str
    weather_tag: str
    waters: Tuple[WaterZone, ...] = ()
    hazards: Tuple[ArenaHazard, ...] = ()


# 16 decoupled Tower map variants with swimming pools & telegraphed traps!
TOWER_MAP_VARIANTS: Tuple[TowerMapVariant, ...] = (
    TowerMapVariant(0, 0, "荷花水榭·晨露", "晴朗", (WaterZone(480, 360, 128, 72, "荷塘"),), ()),
    TowerMapVariant(1, 0, "枯竹庭院·惊雷", "微雨", (), (ArenaHazard("sp0", "spikes", 480, 360, 62, 340, 66, 24, 46), ArenaHazard("br0", "barrel", 310, 260, 28, 0, 36, 1, 95, 130))),
    TowerMapVariant(2, 1, "正厅机括·伏刺", "昏暮", (), (ArenaHazard("sp1", "spikes", 360, 360, 56, 320, 66, 24, 48), ArenaHazard("sp2", "spikes", 600, 360, 56, 360, 66, 24, 48))),
    TowerMapVariant(3, 1, "酒窖厅堂·烈焰", "暖灯", (), (ArenaHazard("br1", "barrel", 340, 300, 28, 0, 36, 1, 105, 140), ArenaHazard("br2", "barrel", 620, 420, 28, 0, 36, 1, 105, 140))),
    TowerMapVariant(4, 2, "雕花雅阁·曲池", "薄雾", (WaterZone(480, 220, 118, 56, "玉池"),), (ArenaHazard("br3", "barrel", 340, 500, 28, 0, 36, 1, 95, 125),)),
    TowerMapVariant(5, 2, "寒阁暗井·机弩", "夜风", (), (ArenaHazard("sp3", "spikes", 320, 440, 56, 300, 64, 24, 52),)),
    TowerMapVariant(6, 3, "观澜回廊·浅滩", "烟雨", (WaterZone(280, 480, 84, 48, "浅滩"), WaterZone(680, 480, 84, 48, "浅滩")), ()),
    TowerMapVariant(7, 3, "长廊烽火·连桶", "残阳", (), (ArenaHazard("br4", "barrel", 420, 220, 28, 0, 34, 1, 100, 135), ArenaHazard("br5", "barrel", 640, 500, 28, 0, 34, 1, 100, 135))),
    TowerMapVariant(8, 4, "陨星演武·铁刺阵", "暮风", (), (ArenaHazard("sp4", "spikes", 320, 260, 54, 320, 66, 24, 50), ArenaHazard("sp5", "spikes", 640, 460, 54, 340, 66, 24, 50))),
    TowerMapVariant(9, 4, "涉水演武·莲池", "清风", (WaterZone(480, 500, 150, 66, "演武池"),), (ArenaHazard("br6", "barrel", 280, 360, 28, 0, 36, 1, 100, 135),)),
    TowerMapVariant(10, 5, "飞檐天台·雷池", "雷云", (WaterZone(480, 360, 105, 62, "积水"),), (ArenaHazard("sp6", "spikes", 480, 190, 54, 330, 64, 24, 54),)),
    TowerMapVariant(11, 5, "云巅栈道·爆桶", "烈风", (), (ArenaHazard("br7", "barrel", 360, 360, 28, 0, 34, 1, 110, 145), ArenaHazard("br8", "barrel", 600, 360, 28, 0, 34, 1, 110, 145))),
    TowerMapVariant(12, 6, "霜渊寒潭·芦苇", "飞雪", (WaterZone(280, 360, 96, 84, "寒潭"), WaterZone(680, 360, 96, 84, "寒潭")), ()),
    TowerMapVariant(13, 6, "冰渊祭坛·玄刺", "霜雾", (), (ArenaHazard("sp7", "spikes", 480, 230, 58, 300, 66, 24, 56), ArenaHazard("sp8", "spikes", 480, 490, 58, 350, 66, 24, 56))),
    TowerMapVariant(14, 7, "赤炎熔炉·火药库", "余烬", (), (ArenaHazard("br9", "barrel", 330, 270, 28, 0, 32, 1, 115, 150), ArenaHazard("br10", "barrel", 630, 270, 28, 0, 32, 1, 115, 150), ArenaHazard("br11", "barrel", 480, 510, 28, 0, 32, 1, 115, 150))),
    TowerMapVariant(15, 7, "熔核渡口·沸池", "热浪", (WaterZone(480, 360, 112, 68, "温泉"),), (ArenaHazard("sp9", "spikes", 480, 540, 54, 310, 64, 24, 56), ArenaHazard("br12", "barrel", 760, 240, 28, 0, 34, 1, 110, 145))),
)


# Fixed deterministic shuffle order over all 16 variants so Floor N ALWAYS loads the same map!
_FIXED_TOWER_ORDER: Tuple[int, ...] = (0, 2, 4, 6, 8, 10, 12, 14, 1, 3, 5, 7, 9, 11, 13, 15)


def get_tower_map_for_floor(tower_floor: int) -> TowerMapVariant:
    """Return the deterministic fixed map variant for ``tower_floor`` (1..∞)."""
    fl = max(1, int(tower_floor))
    vid = _FIXED_TOWER_ORDER[(fl - 1) % len(_FIXED_TOWER_ORDER)]
    return TOWER_MAP_VARIANTS[vid]


class TowerMapShuffleBag:
    """Non-repeating shuffle bag over all 16 Tower map variants."""

    def __init__(self, seed: Optional[int] = None) -> None:
        self._rng = random.Random(seed)
        self._bag: List[int] = []
        self._last_id: int = -1

    def draw(self) -> TowerMapVariant:
        if not self._bag:
            self._bag = list(range(len(TOWER_MAP_VARIANTS)))
            self._rng.shuffle(self._bag)
            if len(self._bag) > 1 and self._bag[-1] == self._last_id:
                self._bag[0], self._bag[-1] = self._bag[-1], self._bag[0]
        vid = self._bag.pop()
        self._last_id = vid
        return TOWER_MAP_VARIANTS[vid]
