"""Online Dynamic Difficulty Adjustment (DDA) controller for 《太刀论剑 · BLADE-MIND》."""

from __future__ import annotations

from typing import Sequence, Tuple

from blade_mind.core.config import FAIR_DELAY_TICKS
from blade_mind.core.types import CombatEvent, EventType, FighterSnapshot, FighterState

MAX_NOVICE_DELAY_TICKS: int = 19  # ~317 ms maximum relaxation for struggling beginners


class DDAController:
    """Smooth EMA-driven online difficulty adapter that NEVER cheats below 200 ms.

    Outputs adapted parameters consumed by the 200ms Fair AI:
      - `dda_level`: float in [0.0, 1.0] (starts at 0.50).
      - `effective_delay_ticks`: strictly >= FAIR_DELAY_TICKS (12 = 200 ms) always;
        relaxes smoothly up to 19 ticks (~317 ms) when `dda_level < 0.45`.
      - `policy_temperature`: 1.45 (soft/explorative) for novices -> 0.70 (sharp) for experts.
      - `feed_blue_prob`: > 0 when `dda_level < 0.38` so beginners can experience landing
        a satisfying Red Parry + Execution ("新手喂招打出振刀爽感").
      - `style_counter_strength`: 0.0 (novice) -> 1.0 (expert).
    """

    def __init__(self, enabled: bool = True, ema_alpha: float = 0.08) -> None:
        self.enabled: bool = bool(enabled)
        self._ema_alpha: float = float(max(0.01, min(0.5, ema_alpha)))

        self._dda_level: float = 0.50
        self._round_wins_opp: int = 0
        self._round_wins_ai: int = 0

        # Rolling combat telemetry for the human / novice opponent
        self._parry_attempts: int = 0
        self._parry_successes: int = 0
        self._times_hit_blue: int = 0
        self._times_hit_white: int = 0
        self._damage_taken_streak: float = 0.0
        self._last_opp_hp: float = 1000.0
        self._last_ai_hp: float = 1000.0
        self._last_opp_max_hp: float = 1000.0
        self._last_ai_max_hp: float = 1000.0
        self._last_opp_state: FighterState = FighterState.IDLE
        self._tick_counter: int = 0

        # v2.0 resource / Showdown telemetry
        self._opp_heals_completed: int = 0
        self._ai_heals_completed: int = 0
        self._aegis_breaks_by_opp: int = 0
        self._aegis_breaks_on_opp: int = 0

    def reset(self) -> None:
        """Reset all match-level and round-level DDA state to neutral defaults."""
        self._opp_heals_completed = 0
        self._ai_heals_completed = 0
        self._aegis_breaks_by_opp = 0
        self._aegis_breaks_on_opp = 0
        self._dda_level = 0.50
        self._round_wins_opp = 0
        self._round_wins_ai = 0
        self._parry_attempts = 0
        self._parry_successes = 0
        self._times_hit_blue = 0
        self._times_hit_white = 0
        self._damage_taken_streak = 0.0
        self._last_opp_hp = 1000.0
        self._last_ai_hp = 1000.0
        self._last_opp_max_hp = 1000.0
        self._last_ai_max_hp = 1000.0
        self._last_opp_state = FighterState.IDLE
        self._tick_counter = 0

    def reset_round(self) -> None:
        """Clear per-round streaks while preserving cross-round adaptation."""
        self._damage_taken_streak = 0.0
        self._last_opp_hp = 1000.0
        self._last_ai_hp = 1000.0
        self._last_opp_max_hp = 1000.0
        self._last_ai_max_hp = 1000.0
        self._last_opp_state = FighterState.IDLE
        self._tick_counter = 0

    @property
    def dda_level(self) -> float:
        if not self.enabled:
            return 0.50
        return float(max(0.0, min(1.0, self._dda_level)))

    @property
    def effective_delay_ticks(self) -> int:
        if not self.enabled:
            return FAIR_DELAY_TICKS
        lvl = self.dda_level
        # STRICT FAIRNESS INVARIANT: Never drop below FAIR_DELAY_TICKS (12 = 200ms)!
        if lvl >= 0.45:
            return FAIR_DELAY_TICKS
        frac = (0.45 - lvl) / 0.45  # 0.0 at lvl=0.45 -> 1.0 at lvl=0.0
        extra = int(round(frac * (MAX_NOVICE_DELAY_TICKS - FAIR_DELAY_TICKS)))
        return max(FAIR_DELAY_TICKS, min(MAX_NOVICE_DELAY_TICKS, FAIR_DELAY_TICKS + extra))

    @property
    def policy_temperature(self) -> float:
        if not self.enabled:
            return 0.85
        lvl = self.dda_level
        return float(1.45 - lvl * (1.45 - 0.70))

    @property
    def feed_blue_prob(self) -> float:
        if not self.enabled:
            return 0.0
        lvl = self.dda_level
        if lvl >= 0.38:
            return 0.0
        frac = (0.38 - lvl) / 0.38  # 0.0 at lvl=0.38 -> 1.0 at lvl=0.0
        return float(min(0.48, frac * 0.48))

    @property
    def style_counter_strength(self) -> float:
        if not self.enabled:
            return 0.60
        return float(self.dda_level)

    def get_label(self) -> str:
        if not self.enabled:
            return "均衡对弈"
        lvl = self.dda_level
        if lvl < 0.30:
            return "新手喂招"
        if lvl < 0.45:
            return "循序渐进"
        if lvl < 0.70:
            return "均衡对弈"
        return "流派反制"

    def get_info(self) -> Tuple[float, str, int]:
        delay_ms = int(round(self.effective_delay_ticks * 1000 / 60))
        return (self.dda_level, self.get_label(), delay_ms)

    def _compute_target_level(self, opp_hp_ratio: float, ai_hp_ratio: float) -> float:
        # 1. HP differential (-1.0 when opp losing badly .. +1.0 when opp dominating)
        hp_diff = opp_hp_ratio - ai_hp_ratio

        # 2. Parry competence
        if self._parry_attempts >= 2:
            parry_rate = self._parry_successes / max(1, self._parry_attempts)
            parry_signal = (parry_rate - 0.30) * 0.65
        else:
            parry_signal = 0.0

        # 3. Taking heavy blue/white hits & damage streak
        hit_penalty = min(0.32, 0.045 * self._times_hit_blue + 0.012 * self._times_hit_white)
        streak_penalty = min(0.28, self._damage_taken_streak / 600.0)

        # 4. Round W/L balance
        round_diff = self._round_wins_opp - self._round_wins_ai
        round_signal = max(-0.28, min(0.28, round_diff * 0.14))

        raw_target = 0.50 + 0.48 * hp_diff + parry_signal + round_signal - hit_penalty - streak_penalty
        return float(max(0.0, min(1.0, raw_target)))

    def _ema_update(self, target: float, alpha_scale: float = 1.0) -> None:
        alpha = min(0.5, self._ema_alpha * alpha_scale)
        self._dda_level = float(
            max(0.0, min(1.0, (1.0 - alpha) * self._dda_level + alpha * target))
        )

    def update_tick(self, opp_f: FighterSnapshot, ai_f: FighterSnapshot) -> None:
        """Lightweight per-tick state tracker (safe to call every frame at 60 Hz)."""
        self._tick_counter += 1

        opp_dmg = max(0.0, self._last_opp_hp - opp_f.hp)
        ai_dmg = max(0.0, self._last_ai_hp - ai_f.hp)

        if opp_dmg > 0.5:
            self._damage_taken_streak += opp_dmg
            # Heuristic hit classification when events are not passed
            if ai_f.state == FighterState.BLUE_RELEASE_1 or ai_f.state == FighterState.BLUE_RELEASE_2:
                self._times_hit_blue += 1
            elif ai_f.state in (FighterState.WHITE_1, FighterState.WHITE_2, FighterState.WHITE_3):
                self._times_hit_white += 1
        if ai_dmg > 0.5:
            self._damage_taken_streak = max(0.0, self._damage_taken_streak - ai_dmg * 1.4)

        if opp_f.state == FighterState.PARRY and self._last_opp_state != FighterState.PARRY:
            self._parry_attempts += 1

        self._last_opp_hp = opp_f.hp
        self._last_ai_hp = ai_f.hp
        self._last_opp_max_hp = max(1.0, opp_f.max_hp)
        self._last_ai_max_hp = max(1.0, ai_f.max_hp)
        self._last_opp_state = opp_f.state

        if self.enabled and (self._tick_counter % 15 == 0):
            opp_ratio = opp_f.hp / max(1.0, opp_f.max_hp)
            ai_ratio = ai_f.hp / max(1.0, ai_f.max_hp)
            target = self._compute_target_level(opp_ratio, ai_ratio)
            # Adapt faster when player is falling behind rapidly in Round 1 so DDA helps in-round
            alpha_scale = 2.0 if (opp_ratio - ai_ratio) < -0.22 else 1.0
            self._ema_update(target, alpha_scale=alpha_scale)

    def record_events(
        self,
        events: Sequence[CombatEvent],
        opp_id: int = 0,
        ai_id: int = 1,
    ) -> None:
        """Consume discrete CombatEvents for exact parry/hit/bait tracking."""
        changed = False
        for ev in events:
            et = ev.event_type
            if et == EventType.PARRY_SUCCESS and ev.actor_id == opp_id:
                self._parry_successes += 1
                self._damage_taken_streak = 0.0
                changed = True
            elif et == EventType.BLUE_HIT and ev.target_id == opp_id:
                self._times_hit_blue += 1
                self._damage_taken_streak += max(0.0, ev.value)
                changed = True
            elif et == EventType.WHITE_HIT and ev.target_id == opp_id:
                self._times_hit_white += 1
                self._damage_taken_streak += max(0.0, ev.value)
                changed = True
            elif et == EventType.FEINT_BAIT_SUCCESS and ev.actor_id == opp_id:
                self._dda_level = float(min(1.0, self._dda_level + 0.03))
            elif et == EventType.EXECUTION_HIT and ev.actor_id == opp_id:
                self._damage_taken_streak = 0.0
                self._dda_level = float(min(1.0, self._dda_level + 0.05))
            elif et == EventType.EXECUTION_HIT and ev.target_id == opp_id:
                self._damage_taken_streak += max(0.0, ev.value)
                changed = True
            elif et == EventType.AEGIS_BROKEN:
                if ev.actor_id == opp_id:
                    # Player shattered the AI's Aegis -> they are competent; ramp difficulty a bit
                    self._aegis_breaks_by_opp += 1
                    self._dda_level = float(min(1.0, self._dda_level + 0.04))
                elif ev.target_id == opp_id:
                    # Player's own Aegis got shattered -> they are struggling; ease off
                    self._aegis_breaks_on_opp += 1
                    self._dda_level = float(max(0.0, self._dda_level - 0.04))
                    changed = True
            elif et == EventType.HEAL_COMPLETE:
                if ev.actor_id == opp_id:
                    # Player recovered with a pill: pressure streak is wiped
                    self._opp_heals_completed += 1
                    self._damage_taken_streak = 0.0
                elif ev.actor_id == ai_id:
                    self._ai_heals_completed += 1

        if self.enabled and changed:
            opp_ratio = self._last_opp_hp / max(1.0, self._last_opp_max_hp)
            ai_ratio = self._last_ai_hp / max(1.0, self._last_ai_max_hp)
            target = self._compute_target_level(opp_ratio, ai_ratio)
            self._ema_update(target, alpha_scale=0.6)

    def record_round_end(self, opp_won: bool) -> None:
        """Update round W/L balance and nudge DDA level smoothly for the next round."""
        if opp_won:
            self._round_wins_opp += 1
            if self.enabled:
                self._ema_update(min(1.0, self._dda_level + 0.18), alpha_scale=2.2)
        else:
            self._round_wins_ai += 1
            if self.enabled:
                self._ema_update(max(0.0, self._dda_level - 0.18), alpha_scale=2.2)
