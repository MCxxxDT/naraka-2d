"""Showdown (征神之路) 6-stage campaign, 9 Souljades, Level/XP Gate & suppression, hero/weapon variety."""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from blade_mind.ai.player_profile import PlayerHabitProfile
from blade_mind.core.config import MAX_HP
from blade_mind.core.heroes import DEFAULT_HERO_ID
from blade_mind.core.types import CombatEvent, EventType, RoundStats, SouljadeSpec
from blade_mind.core.weapons import DEFAULT_WEAPON_ID

MAX_PLAYER_LEVEL: int = 60
LEVEL_SOFT_GAP_MAX: int = 5  # <=5 levels below: soft warning + suppression; >5: hard lock!

SOULJADE_CATALOG: Tuple[SouljadeSpec, ...] = (
    SouljadeSpec(
        jade_id="shihun",
        name="噬魂斩",
        rarity="金",
        summary="蓝 2.0 剑气大幅延伸",
        detail="二段蓄力释放远距靛蓝刀气，射程 +95px 且伤害与破罡 +30%。",
    ),
    SouljadeSpec(
        jade_id="jinshi",
        name="金石振",
        rarity="金",
        summary="振刀回血 · 处决强化",
        detail="红光振刀成功立即回复 180 血量，处决伤害提升 +35%。",
    ),
    SouljadeSpec(
        jade_id="lianhuan",
        name="连环绝影",
        rarity="金",
        summary="白刃回精 · 三段重蓝",
        detail="白刀命中立刻回复 10 精力，第三段蓝刀伤害与破罡 +30%。",
    ),
    SouljadeSpec(
        jade_id="youming",
        name="幽冥步",
        rarity="靛",
        summary="轻灵蓄转闪 · 极低耗精",
        detail="闪避与蓄转闪精力消耗 -40%，无敌帧延长 +4 帧。",
    ),
    SouljadeSpec(
        jade_id="feisuo",
        name="飞索绝影",
        rarity="靛",
        summary="飞索拉扯接必蓝反击",
        detail="飞索命中目标、石柱或墙体后 3 秒内，下次攻击自带真·蓝霸体且伤害 +25%。",
    ),
    SouljadeSpec(
        jade_id="qingnang",
        name="青囊秘术",
        rarity="青",
        summary="极速凝血 · 补给翻倍",
        detail="凝血丸读条时间减半（0.9 秒）且每关额外携带 +2 颗凝血丸。",
    ),
    SouljadeSpec(
        jade_id="jingang",
        name="金刚护体",
        rarity="青",
        summary="霸体减伤 · 韧性抗僵",
        detail="真·蓝霸体吃白刀削血降至 18%，受击硬直缩短 20%。",
    ),
    SouljadeSpec(
        jade_id="fentian",
        name="焚天怒意",
        rarity="赤",
        summary="怒气暴涨 · 无双延寿",
        detail="怒气获取效率 +50%，奥义觉醒时长延长 +4 秒。",
    ),
    SouljadeSpec(
        jade_id="pojun",
        name="破军势",
        rarity="赤",
        summary="处决增伤 · 飞索增槽",
        detail="对破罡或缴械目标伤害 +25%，飞索线轴上限提升至 4 根。",
    ),
)

SOULJADE_BY_ID = {j.jade_id: j for j in SOULJADE_CATALOG}


@dataclass(frozen=True)
class ShowdownStage:
    stage_index: int        # 1..6
    floor_id: int           # 0..5 climbing Sunset Pavilion!
    boss_name: str
    boss_title: str
    ai_preset: str
    boss_hp: float
    boss_aegis: float
    intro_line: str
    req_level: int = 1      # Recommended/gated player level
    boss_hero_id: str = "ji_canghai"
    boss_weapon_id: str = "hengdao"


SHOWDOWN_STAGES: Tuple[ShowdownStage, ...] = (
    ShowdownStage(
        stage_index=1,
        floor_id=0,
        boss_name="铁竹武师",
        boss_title="零层庭院 · 守关武师",
        ai_preset="blue_gamble",
        boss_hp=820.0,
        boss_aegis=240.0,
        intro_line="招式大开大合，善用蓝蓄——适合练手「红光振刀破罡」！",
        req_level=1,
        boss_hero_id="ji_canghai",
        boss_weapon_id="hengdao",
    ),
    ShowdownStage(
        stage_index=2,
        floor_id=1,
        boss_name="白影护法",
        boss_title="一层正厅 · 疾刃护法",
        ai_preset="white_rush",
        boss_hp=920.0,
        boss_aegis=280.0,
        intro_line="持拳刃贴身闯步连压——善用「真·蓝霸体蓄力」顶住平 A 反斩！",
        req_level=3,
        boss_hero_id="ning_hongye",
        boss_weapon_id="fist_blade",
    ),
    ShowdownStage(
        stage_index=3,
        floor_id=2,
        boss_name="玄冥宗师",
        boss_title="二层雅阁 · 振刀宗师",
        ai_preset="parry_turtle",
        boss_hp=1000.0,
        boss_aegis=320.0,
        intro_line="精于预判红振——用长枪「哪吒闹海」或蓄转闪骗出空振！",
        req_level=6,
        boss_hero_id="gu_qinghan",
        boss_weapon_id="spear",
    ),
    ShowdownStage(
        stage_index=4,
        floor_id=3,
        boss_name="青霜刺客",
        boss_title="三层回廊 · 蓄转闪影",
        ai_preset="feint_master",
        boss_hp=1060.0,
        boss_aegis=360.0,
        intro_line="狭长回廊游走骗振——善用屏风、竹林与剑意碑争先！",
        req_level=10,
        boss_hero_id="gu_qinghan",
        boss_weapon_id="hengdao",
    ),
    ShowdownStage(
        stage_index=5,
        floor_id=4,
        boss_name="苍雷剑魁",
        boss_title="四层演武场 · 习战剑魁",
        ai_preset="balanced",
        boss_hp=1140.0,
        boss_aegis=400.0,
        intro_line="已研读你前四关的战斗录像——针对你的习惯调整蓝霸、骗振与飞索策略！",
        req_level=14,
        boss_hero_id="ji_canghai",
        boss_weapon_id="spear",
    ),
    ShowdownStage(
        stage_index=6,
        floor_id=5,
        boss_name="墨刃心魔",
        boss_title="五层飞檐天台 · 200ms 公平深度 AI 终极首领",
        ai_preset="ppo",
        boss_hp=1260.0,
        boss_aegis=460.0,
        intro_line="搭载 200ms 公平 PPO + GRU 跨关记忆反制，登顶落日武阁的终极论剑！",
        req_level=18,
        boss_hero_id="ning_hongye",
        boss_weapon_id="hengdao",
    ),
)


def xp_needed_for_level(level: int) -> int:
    lvl = max(1, int(level))
    return 110 + (lvl - 1) * 55


class ShowdownCampaign:
    """Manages 6-stage Showdown ascent, 9 Souljades, XP/Level gates, Hero/Weapon & scouting."""

    def __init__(self, seed: Optional[int] = None, save_path: Optional[Path | str] = None) -> None:
        self._rng = random.Random(seed)
        self._save_path: Optional[Path] = Path(save_path) if save_path is not None else None
        self.stage_idx: int = 0
        self.max_unlocked_stage_idx: int = 0
        self.owned_jades: List[str] = []
        self.current_choices: List[SouljadeSpec] = []
        self.completed: bool = False
        self.habit_profile: PlayerHabitProfile = PlayerHabitProfile()

        # v3.0 progression & loadout
        self.player_level: int = 1
        self.player_xp: int = 0
        self.selected_hero_id: str = DEFAULT_HERO_ID
        self.selected_weapon_id: str = DEFAULT_WEAPON_ID
        self.last_xp_gained: int = 0
        self.last_leveled_up: int = 0

        # v4.1 / v7.0 persistent Infinite Tower progress & per-floor entry snapshot save
        self.tower_next_floor: int = 1
        self.tower_best_floor: int = 1
        self.tower_frontier_floor: int = 1
        self.tower_cleared_floors: List[int] = []
        self.tower_last_status: str = "new"  # "new" | "cleared" | "dead"
        self.tower_saved_hp: float = 0.0
        self.tower_saved_heals: int = 2
        self.tower_saved_grapples: int = 3
        self.tower_saved_armor: float = -1.0
        self.tower_saved_armor_powders: int = 2
        self.tower_inventory_data: dict = {}
        self.tower_entry_snapshot: dict = {}

        if self._save_path is not None and self._save_path.is_file():
            self.load_progress()

    def reset(self, keep_level: bool = False) -> ShowdownStage:
        self.stage_idx = 0
        self.max_unlocked_stage_idx = 0
        self.owned_jades = []
        self.current_choices = []
        self.completed = False
        self.last_xp_gained = 0
        self.last_leveled_up = 0
        self.habit_profile.reset()
        if not keep_level:
            self.player_level = 1
            self.player_xp = 0
        return self.current_stage

    def save_progress(self) -> None:
        if self._save_path is None:
            return
        try:
            self._save_path.parent.mkdir(parents=True, exist_ok=True)
            data = {
                "player_level": self.player_level,
                "player_xp": self.player_xp,
                "max_unlocked_stage_idx": self.max_unlocked_stage_idx,
                "owned_jades": self.owned_jades,
                "selected_hero_id": self.selected_hero_id,
                "selected_weapon_id": self.selected_weapon_id,
                "rounds_observed": self.habit_profile.rounds_observed,
                "style_prior": list(self.habit_profile.style_prior),
                "tower_next_floor": self.tower_next_floor,
                "tower_best_floor": self.tower_best_floor,
                "tower_frontier_floor": self.tower_frontier_floor,
                "tower_cleared_floors": sorted(set(int(x) for x in self.tower_cleared_floors if int(x) >= 1)),
                "tower_last_status": self.tower_last_status,
                "tower_saved_hp": self.tower_saved_hp,
                "tower_saved_heals": self.tower_saved_heals,
                "tower_saved_grapples": self.tower_saved_grapples,
                "tower_saved_armor": self.tower_saved_armor,
                "tower_saved_armor_powders": self.tower_saved_armor_powders,
                "tower_inventory_data": self.tower_inventory_data,
                "tower_entry_snapshot": self.tower_entry_snapshot,
            }
            self._save_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass

    def load_progress(self) -> None:
        if self._save_path is None or not self._save_path.is_file():
            return
        try:
            data = json.loads(self._save_path.read_text(encoding="utf-8"))
            self.player_level = max(1, min(MAX_PLAYER_LEVEL, int(data.get("player_level", 1))))
            self.player_xp = max(0, int(data.get("player_xp", 0)))
            self.max_unlocked_stage_idx = max(0, min(len(SHOWDOWN_STAGES) - 1, int(data.get("max_unlocked_stage_idx", 0))))
            self.owned_jades = [j for j in data.get("owned_jades", []) if j in SOULJADE_BY_ID]
            self.selected_hero_id = str(data.get("selected_hero_id", DEFAULT_HERO_ID))
            self.selected_weapon_id = str(data.get("selected_weapon_id", DEFAULT_WEAPON_ID))
            rounds = int(data.get("rounds_observed", 0))
            prior = data.get("style_prior")
            if rounds > 0:
                self.habit_profile.rounds_observed = rounds
            if isinstance(prior, list) and len(prior) == 4:
                vals = [max(0.0, float(v)) for v in prior]
                s = sum(vals)
                if s > 1e-6:
                    self.habit_profile.style_prior = [v / s for v in vals]
            self.tower_next_floor = max(1, int(data.get("tower_next_floor", 1) or 1))
            self.tower_best_floor = max(self.tower_next_floor, int(data.get("tower_best_floor", 1) or 1))
            self.tower_frontier_floor = max(
                self.tower_next_floor,
                int(data.get("tower_frontier_floor", self.tower_next_floor) or self.tower_next_floor),
            )
            raw_cf = data.get("tower_cleared_floors")
            if isinstance(raw_cf, list):
                self.tower_cleared_floors = sorted({int(x) for x in raw_cf if int(x) >= 1})
            raw_st = str(data.get("tower_last_status", "new"))
            self.tower_last_status = raw_st if raw_st in ("new", "cleared", "dead") else "new"
            self.tower_saved_hp = max(0.0, float(data.get("tower_saved_hp", 0.0) or 0.0))
            self.tower_saved_heals = max(0, int(data.get("tower_saved_heals", 2) or 0))
            self.tower_saved_grapples = max(0, int(data.get("tower_saved_grapples", 3) or 0))
            self.tower_saved_armor = float(data.get("tower_saved_armor", -1.0) if data.get("tower_saved_armor") is not None else -1.0)
            self.tower_saved_armor_powders = max(0, int(data.get("tower_saved_armor_powders", 2) or 0))
            inv_d = data.get("tower_inventory_data")
            self.tower_inventory_data = inv_d if isinstance(inv_d, dict) else {}
            es_d = data.get("tower_entry_snapshot")
            self.tower_entry_snapshot = es_d if isinstance(es_d, dict) else {}
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def save_tower_checkpoint(
        self,
        next_floor: int,
        status: str,
        hp: float,
        heals: int,
        grapples: int,
        inventory_dict: Optional[dict] = None,
        *,
        frontier_floor: Optional[int] = None,
        cleared_floors: Optional[Sequence[int]] = None,
        armor: Optional[float] = None,
        armor_powders: Optional[int] = None,
        entry_snapshot: Optional[dict] = None,
    ) -> None:
        self.tower_next_floor = max(1, int(next_floor))
        self.tower_best_floor = max(self.tower_best_floor, self.tower_next_floor)
        if frontier_floor is not None:
            self.tower_frontier_floor = max(self.tower_frontier_floor, int(frontier_floor))
        else:
            self.tower_frontier_floor = max(self.tower_frontier_floor, self.tower_next_floor)
        if cleared_floors is not None:
            self.tower_cleared_floors = sorted({int(x) for x in cleared_floors if int(x) >= 1})
        self.tower_last_status = status if status in ("new", "cleared", "dead") else "cleared"
        self.tower_saved_hp = max(0.0, float(hp))
        self.tower_saved_heals = max(0, int(heals))
        self.tower_saved_grapples = max(0, int(grapples))
        if armor is not None:
            self.tower_saved_armor = float(armor)
        if armor_powders is not None:
            self.tower_saved_armor_powders = max(0, int(armor_powders))
        if inventory_dict is not None:
            self.tower_inventory_data = inventory_dict
        if entry_snapshot is not None:
            self.tower_entry_snapshot = entry_snapshot
        self.save_progress()

    def reset_tower_progress(self, full_hp: float = 0.0, start_floor: int = 1) -> None:
        sf = max(1, int(start_floor))
        self.tower_next_floor = sf
        self.tower_frontier_floor = sf
        self.tower_cleared_floors = []
        self.tower_last_status = "new"
        self.tower_saved_hp = max(0.0, float(full_hp))
        self.tower_saved_heals = 2
        self.tower_saved_grapples = 3
        self.tower_saved_armor = -1.0
        self.tower_saved_armor_powders = 2
        self.tower_inventory_data = {}
        self.tower_entry_snapshot = {}
        self.save_progress()

    def safe_restart_floor(self, level: Optional[int] = None) -> Tuple[int, int]:
        """Return (safe_floor, req_level) matching ~max(1, player_level - 5) for full-HP restart."""
        from blade_mind.engine.tower import build_tower_floor_boss

        lvl = self.player_level if level is None else max(1, int(level))
        if lvl <= 5:
            return (1, 1)
        target_req = max(1, lvl - 5)
        best_fl = 1
        best_req = 1
        for fl in range(1, 120):
            req = build_tower_floor_boss(fl).req_level
            if req <= target_req:
                best_fl = fl
                best_req = req
            else:
                break
        return (best_fl, best_req)

    def roll_tower_jade_drop(self) -> Optional[SouljadeSpec]:
        pool = [j for j in SOULJADE_CATALOG if j.jade_id not in self.owned_jades]
        return self._rng.choice(pool) if pool else None

    @property
    def total_stages(self) -> int:
        return len(SHOWDOWN_STAGES)

    @property
    def current_stage(self) -> ShowdownStage:
        idx = max(0, min(len(SHOWDOWN_STAGES) - 1, self.stage_idx))
        return SHOWDOWN_STAGES[idx]

    @property
    def max_unlocked_floor(self) -> int:
        return SHOWDOWN_STAGES[max(0, min(len(SHOWDOWN_STAGES) - 1, self.max_unlocked_stage_idx))].floor_id

    @property
    def next_level_xp(self) -> int:
        return xp_needed_for_level(self.player_level)

    @property
    def player_level_max_hp(self) -> float:
        return MAX_HP + (self.player_level - 1) * 32.0

    @property
    def player_level_dmg_mult(self) -> float:
        return 1.0 + (self.player_level - 1) * 0.03

    def check_tower_floor_access(self, tower_floor: int) -> Tuple[str, int, float, float]:
        """Return (status, gap, p1_dmg_mult, boss_dmg_mult) for Infinite Tower recommended level."""
        from blade_mind.engine.tower import build_tower_floor_boss

        bs = build_tower_floor_boss(tower_floor)
        gap = bs.req_level - self.player_level
        if gap <= 0:
            return ("ok", 0, 1.0, 1.0)
        if gap <= LEVEL_SOFT_GAP_MAX:
            p1_m = max(0.65, 1.0 - 0.06 * gap)
            boss_m = 1.0 + 0.07 * gap
            return ("suppressed", gap, round(p1_m, 3), round(boss_m, 3))
        return ("hard_locked", gap, 0.55, 1.45)

    def check_stage_access(self, stage_idx: int) -> Tuple[str, int, float, float]:
        """Return (status, gap, p1_dmg_mult, boss_dmg_mult) for hybrid level gating.

        status:
          - "floor_locked": previous stage not yet cleared
          - "ok": player_level >= req_level (no suppression)
          - "suppressed": 1 <= gap <= 5 (soft warning, player deals less / boss deals more)
          - "hard_locked": gap > 5 (must replay unlocked stages to level up first!)
        """
        idx = max(0, min(len(SHOWDOWN_STAGES) - 1, int(stage_idx)))
        if idx > self.max_unlocked_stage_idx:
            st = SHOWDOWN_STAGES[idx]
            return ("floor_locked", max(0, st.req_level - self.player_level), 1.0, 1.0)
        req = SHOWDOWN_STAGES[idx].req_level
        gap = req - self.player_level
        if gap <= 0:
            return ("ok", 0, 1.0, 1.0)
        if gap <= LEVEL_SOFT_GAP_MAX:
            p1_m = max(0.60, 1.0 - 0.07 * gap)
            boss_m = 1.0 + 0.09 * gap
            return ("suppressed", gap, round(p1_m, 3), round(boss_m, 3))
        return ("hard_locked", gap, 0.55, 1.55)

    def can_enter_stage(self, stage_idx: int) -> bool:
        status, _, _, _ = self.check_stage_access(stage_idx)
        return status in ("ok", "suppressed")

    def unlock_next_stage(self) -> None:
        if self.stage_idx + 1 < len(SHOWDOWN_STAGES):
            self.max_unlocked_stage_idx = max(self.max_unlocked_stage_idx, self.stage_idx + 1)

    def award_battle_xp(self, stats: RoundStats, won: bool, stage_idx: Optional[int] = None) -> Tuple[int, int]:
        """Compute and grant combat XP (rewarding skill & replay grind even on losses!)."""
        s_idx = self.stage_idx if stage_idx is None else stage_idx
        base = (135 + s_idx * 45) if won else (55 + s_idx * 18)
        skill_xp = (
            stats.parry_successes[0] * 28
            + stats.feint_baits[0] * 26
            + stats.execution_hits[0] * 35
            + stats.aegis_breaks[0] * 30
            + stats.shrines_claimed[0] * 18
            + int(stats.damage_dealt[0] * 0.08)
        )
        gained = max(35, int(base + skill_xp))
        self.last_xp_gained = gained
        leveled = 0
        self.player_xp += gained
        while self.player_level < MAX_PLAYER_LEVEL and self.player_xp >= xp_needed_for_level(self.player_level):
            self.player_xp -= xp_needed_for_level(self.player_level)
            self.player_level += 1
            leveled += 1
        if self.player_level >= MAX_PLAYER_LEVEL:
            self.player_xp = 0
        self.last_leveled_up = leveled
        self.save_progress()
        return gained, leveled

    def record_stage_clear(
        self,
        stats: RoundStats,
        gru_style_probs: Optional[Sequence[float]] = None,
    ) -> None:
        """Fold cleared stage telemetry into boss scouting memory, unlock next stage & award XP."""
        self.habit_profile.ingest_round(stats, gru_style_probs=gru_style_probs, player_id=0)
        self.unlock_next_stage()
        self.award_battle_xp(stats, won=True, stage_idx=self.stage_idx)

    @property
    def has_unowned_jades(self) -> bool:
        return len(self.owned_jades) < len(SOULJADE_CATALOG)

    def grant_bonus_xp(self, bonus_xp: int = 120) -> int:
        """Grant bonus XP when all 9 unique Souljades have already been collected."""
        amt = max(0, int(bonus_xp))
        self.last_xp_gained += amt
        leveled = 0
        self.player_xp += amt
        while self.player_level < MAX_PLAYER_LEVEL and self.player_xp >= xp_needed_for_level(self.player_level):
            self.player_xp -= xp_needed_for_level(self.player_level)
            self.player_level += 1
            leveled += 1
        if self.player_level >= MAX_PLAYER_LEVEL:
            self.player_xp = 0
        self.last_leveled_up += leveled
        self.save_progress()
        return leveled

    def roll_souljade_choices(self, k: int = 3) -> List[SouljadeSpec]:
        pool = [j for j in SOULJADE_CATALOG if j.jade_id not in self.owned_jades]
        if len(pool) <= k:
            self.current_choices = list(pool)
        else:
            self.current_choices = self._rng.sample(pool, k)
        return list(self.current_choices)

    def pick_souljade_and_advance(self, jade_id: str) -> Optional[ShowdownStage]:
        if jade_id in SOULJADE_BY_ID and jade_id not in self.owned_jades:
            self.owned_jades.append(jade_id)
        self.current_choices = []
        if self.stage_idx + 1 >= len(SHOWDOWN_STAGES):
            self.completed = True
            self.save_progress()
            return None
        nxt = self.stage_idx + 1
        if self.can_enter_stage(nxt):
            self.stage_idx = nxt
            self.save_progress()
            return self.current_stage
        # Hard-locked by level gate (>5 levels short): stay on Showdown Hub to grind!
        self.save_progress()
        return None


@dataclass(frozen=True)
class DojoStepSpec:
    step_num: int
    title: str
    hint: str
    bot_preset: str
    target_count: int


DOJO_STEPS: Tuple[DojoStepSpec, ...] = (
    DojoStepSpec(
        step_num=1,
        title="第一步 · 真蓝霸体顶平 A",
        hint="长按【左键】蓄力 0.08s 亮起蓝光，顶住对手白刀后松手释放蓝斩！（可按 Tab 跳过）",
        bot_preset="white_rush",
        target_count=1,
    ),
    DojoStepSpec(
        step_num=2,
        title="第二步 · 红光振刀破罡处决",
        hint="等对手蓄力亮蓝释放瞬间按【右键】振刀破罡，出现提示后立刻按【左键】处决！",
        bot_preset="dojo_blue",
        target_count=1,
    ),
    DojoStepSpec(
        step_num=3,
        title="第三步 · 蓄转闪骗振",
        hint="长按【左键】蓄力引诱对手出红振，立刻按【空格】取消蓄力（蓄转闪）骗出空振！",
        bot_preset="dojo_parry",
        target_count=1,
    ),
    DojoStepSpec(
        step_num=4,
        title="第四步 · 二段飞索瞄准与打药",
        hint="按【Q】亮起射程圆环后【左键】发射飞索，或按【C】完成一次凝血回春！",
        bot_preset="novice",
        target_count=1,
    ),
)


class DojoTutorial:
    """Interactive 4-step speedrun dojo covering core Naraka katana mechanics."""

    def __init__(self) -> None:
        self.step_idx: int = 0
        self.progress: int = 0
        self.completed: bool = False

    def reset(self) -> DojoStepSpec:
        self.step_idx = 0
        self.progress = 0
        self.completed = False
        return self.current_step

    @property
    def current_step(self) -> DojoStepSpec:
        idx = max(0, min(len(DOJO_STEPS) - 1, self.step_idx))
        return DOJO_STEPS[idx]

    def get_progress_label(self) -> str:
        if self.completed:
            return "4/4 全部达成"
        return f"第 {self.step_idx + 1}/4 步 · ({self.progress}/{self.current_step.target_count})"

    def skip_step(self) -> bool:
        if self.step_idx + 1 >= len(DOJO_STEPS):
            self.completed = True
            return True
        self.step_idx += 1
        self.progress = 0
        return False

    def observe_events(self, events: Sequence[CombatEvent]) -> bool:
        if self.completed:
            return False
        hit = False
        s = self.current_step.step_num
        for ev in events:
            if ev.actor_id != 0:
                continue
            if s == 1 and ev.event_type in (EventType.BLUE_ARMOR_ABSORB, EventType.BLUE_HIT):
                hit = True
            elif s == 2 and ev.event_type in (EventType.PARRY_SUCCESS, EventType.EXECUTION_HIT, EventType.AEGIS_BROKEN):
                hit = True
            elif s == 3 and ev.event_type in (EventType.FEINT_BAIT_SUCCESS, EventType.CHARGE_DODGE_CANCEL):
                hit = True
            elif s == 4 and ev.event_type in (EventType.GRAPPLE_HIT_ENEMY, EventType.GRAPPLE_HIT_PILLAR, EventType.HEAL_COMPLETE):
                hit = True
        if not hit:
            return False
        self.progress += 1
        if self.progress >= self.current_step.target_count:
            self.skip_step()
            return True
        return False
