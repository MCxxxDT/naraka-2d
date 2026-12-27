"""Showdown (征神之路) campaign progression, 6 Souljades, and 4-step Dojo tutorial."""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from blade_mind.core.types import CombatEvent, EventType, SouljadeSpec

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
        detail="飞索命中目标或石柱后 3 秒内，下次攻击自带真·蓝霸体且伤害 +25%。",
    ),
    SouljadeSpec(
        jade_id="qingnang",
        name="青囊秘术",
        rarity="青",
        summary="极速凝血 · 补给翻倍",
        detail="凝血丸读条时间减半（0.9秒）且每关额外携带 +2 颗凝血丸。",
    ),
    SouljadeSpec(
        jade_id="fentian",
        name="焚天怒意",
        rarity="赤",
        summary="怒气暴涨 · 无双延寿",
        detail="怒气获取效率 +50%，奥义觉醒时长延长至 12 秒。",
    ),
)

SOULJADE_BY_ID = {j.jade_id: j for j in SOULJADE_CATALOG}


@dataclass(frozen=True)
class ShowdownStage:
    stage_index: int        # 1..4
    floor_id: int           # 0..3 climbing Sunset Pavilion!
    boss_name: str
    boss_title: str
    ai_preset: str          # "blue_gamble" / "white_rush" / "parry_turtle" / "ppo"
    boss_hp: float
    boss_aegis: float
    intro_line: str


SHOWDOWN_STAGES: Tuple[ShowdownStage, ...] = (
    ShowdownStage(
        stage_index=1,
        floor_id=0,
        boss_name="铁竹武师",
        boss_title="零层庭院 · 守关武师",
        ai_preset="blue_gamble",
        boss_hp=820.0,
        boss_aegis=240.0,
        intro_line="招式大开大合，善用蓝霸体蓄力——正适合练手「红光振刀破罡」！",
    ),
    ShowdownStage(
        stage_index=2,
        floor_id=1,
        boss_name="白影护法",
        boss_title="一层正厅 · 疾刃护法",
        ai_preset="white_rush",
        boss_hp=940.0,
        boss_aegis=300.0,
        intro_line="狂风骤雨般的白刀连击——用「真·蓝霸体蓄力」顶住平A反斩！",
    ),
    ShowdownStage(
        stage_index=3,
        floor_id=2,
        boss_name="玄冥宗师",
        boss_title="二层雅阁 · 振刀宗师",
        ai_preset="parry_turtle",
        boss_hp=1040.0,
        boss_aegis=350.0,
        intro_line="精于预判红振——善用「蓄转闪」骗出空振，或卡长案凝血回春！",
    ),
    ShowdownStage(
        stage_index=4,
        floor_id=3,
        boss_name="墨刃心魔",
        boss_title="三层飞檐天台 · 200ms 公平深度 AI 终极首领",
        ai_preset="ppo",
        boss_hp=1180.0,
        boss_aegis=420.0,
        intro_line="搭载 200ms 公平 PPO + GRU 流派反制，登顶落日阁的终极论剑！",
    ),
)


class ShowdownCampaign:
    """Manages 4-stage Showdown (征神之路) ascent and Souljade 3-pick rewards."""

    def __init__(self, seed: Optional[int] = None) -> None:
        self._rng = random.Random(seed)
        self.stage_idx: int = 0  # 0..3 -> SHOWDOWN_STAGES[stage_idx]
        self.owned_jades: List[str] = []
        self.current_choices: List[SouljadeSpec] = []
        self.completed: bool = False

    def reset(self) -> ShowdownStage:
        self.stage_idx = 0
        self.owned_jades = []
        self.current_choices = []
        self.completed = False
        return self.current_stage

    @property
    def current_stage(self) -> ShowdownStage:
        idx = max(0, min(len(SHOWDOWN_STAGES) - 1, self.stage_idx))
        return SHOWDOWN_STAGES[idx]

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
            return None
        self.stage_idx += 1
        return self.current_stage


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
        title="试招 1/4 · 真·蓝霸体顶白刀",
        hint="长按【左键 / J】蓄出靛蓝光圈，顶着木人白刀不吃硬直并释放蓝斩命中！",
        bot_preset="white_rush",
        target_count=1,
    ),
    DojoStepSpec(
        step_num=2,
        title="试招 2/4 · 红光振刀 + 处决",
        hint="看木人脚下蓝圈蓄满出斩时按【右键 / K】振刀缴械，再按【左键】处决！",
        bot_preset="dojo_blue",
        target_count=1,
    ),
    DojoStepSpec(
        step_num=3,
        title="试招 3/4 · 蓄转闪骗振",
        hint="长按【左键】引出木人红光，立刻按【空格】闪避取消蓄力（蓄转闪）骗振！",
        bot_preset="dojo_parry",
        target_count=1,
    ),
    DojoStepSpec(
        step_num=4,
        title="试招 4/4 · 二段 Q 飞索 + 进楼/打药",
        hint="按【Q】显出射程圈后【左键】点石柱/木人飞过去，或进北门上 1F / 按【C】凝血回春！",
        bot_preset="novice",
        target_count=1,
    ),
)


class DojoTutorial:
    """Interactive 4-step guided hands-on combat tutorial."""

    def __init__(self) -> None:
        self.step_idx: int = 0
        self.step_hits: int = 0
        self.completed: bool = False

    def reset(self) -> DojoStepSpec:
        self.step_idx = 0
        self.step_hits = 0
        self.completed = False
        return self.current_step

    @property
    def current_step(self) -> DojoStepSpec:
        idx = max(0, min(len(DOJO_STEPS) - 1, self.step_idx))
        return DOJO_STEPS[idx]

    def get_progress_label(self) -> str:
        if self.completed:
            return "全部通关！按 [M] 返回主页挑战征神之路或论剑台"
        s = self.current_step
        return f"进度 {self.step_hits}/{s.target_count}  (按 [Tab] 跳过本步)"

    def skip_step(self) -> bool:
        if self.step_idx + 1 >= len(DOJO_STEPS):
            self.completed = True
            return True
        self.step_idx += 1
        self.step_hits = 0
        return False

    def observe_events(self, events: Sequence[CombatEvent]) -> bool:
        """Process P1 combat events; returns True when advancing to a new step."""
        if self.completed:
            return False
        s = self.current_step
        progressed = False
        for ev in events:
            et = ev.event_type
            if s.step_num == 1:
                if (et == EventType.BLUE_ARMOR_ABSORB and ev.actor_id == 0) or (
                    et == EventType.BLUE_HIT and ev.actor_id == 0
                ):
                    progressed = True
            elif s.step_num == 2:
                if et in (EventType.PARRY_SUCCESS, EventType.EXECUTION_HIT) and ev.actor_id == 0:
                    progressed = True
            elif s.step_num == 3:
                if et in (EventType.FEINT_BAIT_SUCCESS, EventType.CHARGE_DODGE_CANCEL) and ev.actor_id == 0:
                    progressed = True
            elif s.step_num == 4:
                if (
                    et
                    in (
                        EventType.GRAPPLE_HIT_PILLAR,
                        EventType.GRAPPLE_HIT_ENEMY,
                        EventType.FLOOR_CHANGE,
                        EventType.HEAL_COMPLETE,
                    )
                    and ev.actor_id == 0
                ):
                    progressed = True
        if progressed:
            self.step_hits += 1
            if self.step_hits >= s.target_count:
                if self.step_idx + 1 >= len(DOJO_STEPS):
                    self.completed = True
                else:
                    self.step_idx += 1
                    self.step_hits = 0
                return True
        return False
