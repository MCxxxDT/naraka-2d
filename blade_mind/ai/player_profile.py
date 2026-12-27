"""Cross-stage player habit memory for adaptive Showdown bosses (strictly >=200ms fair)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from blade_mind.core.config import NUM_STYLES, STYLE_NAMES_CN
from blade_mind.core.types import RoundStats


@dataclass
class PlayerHabitProfile:
    """Accumulates a player's observed combat habits across preceding stages/rounds.

    All boss adaptations driven by this profile remain strictly constrained to
    >=200ms fair delayed observations — the profile acts as a *strategic scouting
    prior* (like a human tournament player studying previous match film), never
    as 0ms input reading.
    """

    rounds_observed: int = 0
    white_hits: int = 0
    blue_hits: int = 0
    parry_attempts: int = 0
    parry_successes: int = 0
    parry_whiffs: int = 0
    feint_cancels: int = 0
    feint_baits: int = 0
    grapple_uses: int = 0
    heals_completed: int = 0
    floor_transitions: int = 0
    style_prior: List[float] = field(default_factory=lambda: [0.25, 0.25, 0.25, 0.25])

    def reset(self) -> None:
        self.rounds_observed = 0
        self.white_hits = 0
        self.blue_hits = 0
        self.parry_attempts = 0
        self.parry_successes = 0
        self.parry_whiffs = 0
        self.feint_cancels = 0
        self.feint_baits = 0
        self.grapple_uses = 0
        self.heals_completed = 0
        self.floor_transitions = 0
        self.style_prior = [0.25, 0.25, 0.25, 0.25]

    def ingest_round(
        self,
        stats: RoundStats,
        gru_style_probs: Optional[Sequence[float]] = None,
        player_id: int = 0,
    ) -> None:
        """Fold one completed stage/round's player telemetry into the running profile."""
        pid = 0 if player_id == 0 else 1
        w = int(stats.white_hits[pid])
        b = int(stats.blue_hits[pid])
        pa = int(stats.parry_attempts[pid])
        ps = int(stats.parry_successes[pid])
        pw = int(stats.parry_whiffs[pid])
        fc = int(stats.feint_cancels[pid])
        fb = int(stats.feint_baits[pid])
        gu = int(stats.grapple_enemy_hits[pid] + stats.grapple_pillar_pulls[pid])
        hc = int(stats.heals_completed[pid])
        ft = int(stats.floor_transitions[pid])

        self.rounds_observed += 1
        self.white_hits += w
        self.blue_hits += b
        self.parry_attempts += pa
        self.parry_successes += ps
        self.parry_whiffs += pw
        self.feint_cancels += fc
        self.feint_baits += fb
        self.grapple_uses += gu
        self.heals_completed += hc
        self.floor_transitions += ft

        # Empirical 4-style evidence vector
        emp = [
            0.35 + w * 0.45,                                  # WHITE_RUSH
            0.35 + b * 0.90 - fc * 0.25,                      # BLUE_GAMBLE
            0.35 + pa * 0.70 + ps * 0.55,                     # PARRY_TURTLE
            0.35 + fc * 0.95 + fb * 1.10 + gu * 0.25,         # FEINT_MASTER
        ]
        emp = [max(0.05, v) for v in emp]
        s_emp = sum(emp)
        emp = [v / s_emp for v in emp]

        if gru_style_probs is not None and len(gru_style_probs) == NUM_STYLES:
            g_raw = [max(0.0, float(p)) for p in gru_style_probs]
            g_sum = sum(g_raw)
            if g_sum > 1e-6:
                g_norm = [v / g_sum for v in g_raw]
                obs_vec = [0.55 * e + 0.45 * g for e, g in zip(emp, g_norm)]
            else:
                obs_vec = emp
        else:
            obs_vec = emp

        # Smooth EMA update (first observed round jumps sharply from uniform)
        alpha = 0.70 if self.rounds_observed == 1 else 0.45
        blended = [(1.0 - alpha) * old + alpha * new for old, new in zip(self.style_prior, obs_vec)]
        tot = max(1e-6, sum(blended))
        self.style_prior = [v / tot for v in blended]

    def get_style_probs(self) -> Tuple[float, float, float, float]:
        return (
            float(self.style_prior[0]),
            float(self.style_prior[1]),
            float(self.style_prior[2]),
            float(self.style_prior[3]),
        )

    def get_tactical_deltas(self) -> Dict[str, float]:
        """Compute bounded boss adaptation multipliers/biases from accumulated habits."""
        if self.rounds_observed <= 0:
            return {
                "blue_armor_bias": 0.0,
                "parry_vs_blue_bias": 0.0,
                "parry_caution": 0.0,
                "feint_bias": 0.0,
                "rush_heal_bias": 0.0,
            }

        n = float(self.rounds_observed)
        total_hits = max(1.0, float(self.white_hits + self.blue_hits))
        white_ratio = self.white_hits / total_hits
        blue_ratio = self.blue_hits / total_hits
        parries_per_rd = self.parry_attempts / n
        feints_per_rd = self.feint_cancels / n
        baits_per_rd = self.feint_baits / n
        heals_per_rd = self.heals_completed / n

        blue_armor_bias = max(0.0, min(0.35, (white_ratio - 0.55) * 0.85))
        parry_vs_blue_bias = max(
            0.0,
            min(0.35, (blue_ratio - 0.30) * 0.75 - baits_per_rd * 0.10),
        )
        parry_caution = max(0.0, min(0.35, baits_per_rd * 0.16 + feints_per_rd * 0.06))
        feint_bias = max(0.0, min(0.38, (parries_per_rd - 1.2) * 0.10 + (self.parry_successes / n) * 0.08))
        rush_heal_bias = max(0.0, min(0.40, heals_per_rd * 0.22))

        return {
            "blue_armor_bias": round(blue_armor_bias, 3),
            "parry_vs_blue_bias": round(parry_vs_blue_bias, 3),
            "parry_caution": round(parry_caution, 3),
            "feint_bias": round(feint_bias, 3),
            "rush_heal_bias": round(rush_heal_bias, 3),
        }

    def get_primary_adaptation_tags(self) -> List[str]:
        """Short Chinese counter-tags describing what subsequent bosses learned."""
        if self.rounds_observed <= 0:
            return []
        d = self.get_tactical_deltas()
        tags: List[str] = []
        if d["blue_armor_bias"] >= 0.08:
            tags.append("白刀偏多→强化蓝霸迎击")
        if d["feint_bias"] >= 0.08:
            tags.append("爱出红振→增设蓄转闪骗振")
        if d["parry_caution"] >= 0.08:
            tags.append("善用骗振→收紧早期预判振")
        if d["parry_vs_blue_bias"] >= 0.08:
            tags.append("蓝蓄直放多→强化振刀防反")
        if d["rush_heal_bias"] >= 0.10:
            tags.append("常退后打药→飞索紧逼打断")
        if not tags:
            top_idx = max(range(NUM_STYLES), key=lambda i: self.style_prior[i])
            tags.append(f"均衡型→重点防「{STYLE_NAMES_CN[top_idx]}」")
        return tags

    def get_adaptation_summary(self) -> str:
        if self.rounds_observed <= 0:
            return "初战 · 暂无前置习惯画像"
        tags = self.get_primary_adaptation_tags()
        return f"习得({self.rounds_observed}关)：" + " · ".join(tags[:2])
