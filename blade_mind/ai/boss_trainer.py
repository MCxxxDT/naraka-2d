"""Silent background boss counter-training & habit distillation (zero pygame!).

Never pops up intrusive training modals to the player: writes structured adaptation
snapshots silently to ``reports/boss_training_log.json`` so the F2 AI drawer, HTML
report, or offline evaluation scripts can inspect how subsequent bosses adapted.
"""

from __future__ import annotations

import datetime
import json
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from blade_mind.ai.player_profile import PlayerHabitProfile
from blade_mind.core.types import RoundStats


@dataclass
class BossCounterPlan:
    """Actionable counter-strategy applied to subsequent Tower/Showdown bosses."""

    rounds_trained: int = 0
    dominant_style: str = "均衡博弈"
    counter_tag: str = "均衡立回"
    recommended_hero: str = "ning_hongye"
    recommended_weapon: str = "hengdao"
    blue_armor_bias: float = 0.0
    parry_vs_blue_bias: float = 0.0
    parry_caution: float = 0.0
    feint_bias: float = 0.0
    rush_heal_bias: float = 0.0
    player_metrics: Dict[str, float] = field(default_factory=dict)
    updated_at: str = ""


class BackgroundBossTrainer:
    """Asynchronously distills player match film into concrete boss counter-plans."""

    def __init__(self, log_path: Optional[str | Path] = "reports/boss_training_log.json") -> None:
        self._log_path: Optional[Path] = Path(log_path) if log_path is not None else None
        self._lock = threading.Lock()
        self._latest_plan: BossCounterPlan = BossCounterPlan()
        self._history: List[Dict] = []

    @property
    def latest_plan(self) -> BossCounterPlan:
        with self._lock:
            return self._latest_plan

    def compute_plan(
        self,
        profile: PlayerHabitProfile,
        player_hero: str = "ning_hongye",
        player_weapon: str = "hengdao",
    ) -> BossCounterPlan:
        """Deterministically derive an explicit counter-build from observed habits."""
        if profile.rounds_observed <= 0:
            return BossCounterPlan()
        d = profile.get_tactical_deltas()
        n = max(1.0, float(profile.rounds_observed))
        tot_hits = max(1.0, float(profile.white_hits + profile.blue_hits))
        white_ratio = profile.white_hits / tot_hits
        blue_ratio = profile.blue_hits / tot_hits
        parry_rate = profile.parry_attempts / n
        feint_rate = profile.feint_cancels / n
        heal_rate = profile.heals_completed / n

        # Choose the strongest counter-archetype
        scores = {
            "white": d["blue_armor_bias"] * 1.2 + max(0.0, white_ratio - 0.50),
            "blue": d["parry_vs_blue_bias"] * 1.3 + max(0.0, blue_ratio - 0.35),
            "parry": d["feint_bias"] * 1.25 + max(0.0, (parry_rate - 1.2) * 0.25),
            "feint": d["parry_caution"] * 1.35 + max(0.0, feint_rate * 0.14),
            "heal": d["rush_heal_bias"] * 1.25 + max(0.0, heal_rate * 0.25),
        }
        top_key = max(scores, key=lambda k: scores[k])
        if scores[top_key] < 0.08:
            dom = "均衡博弈"
            tag = "均衡压制 · 读节奏反打"
            rec_hero, rec_wp = "ning_hongye", "hengdao"
        elif top_key == "white":
            dom = "莽夫白刀流"
            tag = "针对白刀 · 真蓝霸迎击+长枪控距"
            rec_hero, rec_wp = "ji_canghai", "spear"
        elif top_key == "blue":
            dom = "蓄力赌狗流"
            tag = "针对蓝蓄 · 强化振刀+封印反制"
            rec_hero, rec_wp = "ning_hongye", "hengdao"
        elif top_key == "parry":
            dom = "龟缩振刀流"
            tag = "针对振刀 · 蓄转闪骗振+闯步"
            rec_hero, rec_wp = "gu_qinghan", "fist_blade"
        elif top_key == "feint":
            dom = "蓄转闪骗振流"
            tag = "防骗振 · 收紧预判振+抓闪白刀"
            rec_hero, rec_wp = "ning_hongye", "spear"
        else:
            dom = "游走消耗流"
            tag = "防打药隐匿 · 火球逼位+飞索打断"
            rec_hero, rec_wp = "ji_canghai", "spear"

        return BossCounterPlan(
            rounds_trained=profile.rounds_observed,
            dominant_style=dom,
            counter_tag=tag,
            recommended_hero=rec_hero,
            recommended_weapon=rec_wp,
            blue_armor_bias=min(0.45, d["blue_armor_bias"] * 1.25),
            parry_vs_blue_bias=min(0.45, d["parry_vs_blue_bias"] * 1.25),
            parry_caution=min(0.45, d["parry_caution"] * 1.25),
            feint_bias=min(0.45, d["feint_bias"] * 1.25),
            rush_heal_bias=min(0.45, d["rush_heal_bias"] * 1.25),
            player_metrics={
                "white_ratio": round(white_ratio, 3),
                "blue_ratio": round(blue_ratio, 3),
                "parries_per_round": round(parry_rate, 2),
                "feints_per_round": round(feint_rate, 2),
                "heals_per_round": round(heal_rate, 2),
                "last_hero": player_hero,
                "last_weapon": player_weapon,
            },
            updated_at=datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        )

    def submit_round_async(
        self,
        profile: PlayerHabitProfile,
        stats: RoundStats,
        gru_style_probs: Optional[Sequence[float]] = None,
        player_hero: str = "ning_hongye",
        player_weapon: str = "hengdao",
        sync: bool = False,
    ) -> BossCounterPlan:
        """Fold round stats and silently persist the updated counter-plan in background."""
        profile.ingest_round(stats, gru_style_probs=gru_style_probs, player_id=0)
        plan = self.compute_plan(profile, player_hero=player_hero, player_weapon=player_weapon)
        with self._lock:
            self._latest_plan = plan

        def _persist() -> None:
            entry = asdict(plan)
            with self._lock:
                self._history.append(entry)
                if len(self._history) > 64:
                    self._history = self._history[-64:]
                snapshot = list(self._history)
            if self._log_path is None:
                return
            try:
                self._log_path.parent.mkdir(parents=True, exist_ok=True)
                self._log_path.write_text(
                    json.dumps(
                        {"latest": entry, "history": snapshot},
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
            except OSError:
                pass

        if sync:
            _persist()
        else:
            threading.Thread(target=_persist, name="boss-trainer", daemon=True).start()
        return plan
