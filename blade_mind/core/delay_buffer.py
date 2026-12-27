"""Strict human visual-motor reaction delay pipeline (200ms fair vs 0ms cheat)."""

from __future__ import annotations

from collections import deque
from typing import Deque, Optional

from blade_mind.core.config import MAX_DELAY_BUFFER_TICKS
from blade_mind.core.types import ArenaSnapshot, FighterSnapshot


class DelayBuffer:
    """Maintains a fixed-capacity ring buffer of ArenaSnapshots.

    Core fairness guarantee:
      - An agent always observes its *own* real-time FighterSnapshot (proprioception, 0 ms).
      - An agent observes the *opponent's* FighterSnapshot strictly from `delay_ticks` ago
        (e.g., 12 ticks = 200 ms for Fair AI; 0 ticks = 0 ms for Cheat AI).
      - The same delayed snapshot is exposed to the client F2 debug overlay to render the
        exact 200 ms "ghost silhouette" the Fair AI is reacting to.
    """

    def __init__(self, max_ticks: int = MAX_DELAY_BUFFER_TICKS) -> None:
        self._max_ticks = max(1, max_ticks)
        self._history: Deque[ArenaSnapshot] = deque(maxlen=self._max_ticks + 1)

    def reset(self, initial_snapshot: Optional[ArenaSnapshot] = None) -> None:
        self._history.clear()
        if initial_snapshot is not None:
            self._history.append(initial_snapshot)

    def push(self, snapshot: ArenaSnapshot) -> None:
        self._history.append(snapshot)

    def __len__(self) -> int:
        return len(self._history)

    def get_snapshot_ago(self, delay_ticks: int) -> ArenaSnapshot:
        """Return the ArenaSnapshot recorded `delay_ticks` ticks ago (clamped to oldest)."""
        if not self._history:
            raise RuntimeError("DelayBuffer is empty; call reset() or push() first.")
        delay = max(0, min(int(delay_ticks), len(self._history) - 1))
        # deque index -1 is current (0 ticks ago), -(1 + delay) is delay ticks ago
        return self._history[-(1 + delay)]

    def get_perceived_pair(
        self, observer_id: int, delay_ticks: int
    ) -> tuple[FighterSnapshot, FighterSnapshot, ArenaSnapshot]:
        """Return (self_realtime, opponent_delayed, current_arena_snapshot)."""
        current = self._history[-1]
        delayed = self.get_snapshot_ago(delay_ticks)
        opp_id = 1 - observer_id
        return current.fighters[observer_id], delayed.fighters[opp_id], current

    def get_ghost_opponent(
        self, observer_id: int, delay_ticks: int
    ) -> Optional[FighterSnapshot]:
        """Return the delayed opponent snapshot for visual F2 debug overlay rendering."""
        if not self._history:
            return None
        delayed = self.get_snapshot_ago(delay_ticks)
        return delayed.fighters[1 - observer_id]
