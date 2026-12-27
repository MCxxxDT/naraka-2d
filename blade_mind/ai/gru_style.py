"""Lightweight online GRU opponent playstyle classifier (runs on 200ms delayed obs)."""

from __future__ import annotations

import math
import sys
from collections import deque
from pathlib import Path
from typing import Deque, Optional, Tuple

import numpy as np
import torch
import torch.nn as nn

from blade_mind.core.config import GRU_FEAT_DIM, GRU_SEQ_LEN, NUM_STYLES, resolve_project_path
from blade_mind.core.features import extract_gru_step_features
from blade_mind.core.types import FighterSnapshot, FighterState


class StyleGRUNet(nn.Module):
    """Compact 1-layer GRU classifying opponent fighting style into 4 archetypes.

    Archetypes (PlayerStyle):
      0: 莽夫白刀流 (WHITE_RUSH)
      1: 蓄力赌狗流 (BLUE_GAMBLE)
      2: 龟缩振刀流 (PARRY_TURTLE)
      3: 蓄转闪骗振流 (FEINT_MASTER)
    """

    def __init__(
        self,
        input_dim: int = GRU_FEAT_DIM,
        hidden_dim: int = 48,
        num_classes: int = NUM_STYLES,
    ) -> None:
        super().__init__()
        self.input_norm = nn.LayerNorm(input_dim)
        self.gru = nn.GRU(
            input_size=input_dim,
            hidden_size=hidden_dim,
            num_layers=1,
            batch_first=True,
        )
        self.head = nn.Sequential(
            nn.Linear(hidden_dim * 2, 48),
            nn.GELU(),
            nn.Dropout(0.1),
            nn.Linear(48, num_classes),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """Forward pass: x shape (B, T, GRU_FEAT_DIM) -> logits (B, NUM_STYLES)."""
        x_norm = self.input_norm(x)
        out, h_n = self.gru(x_norm)
        mean_pool = out.mean(dim=1)
        last_hidden = h_n[-1]
        combined = torch.cat([mean_pool, last_hidden], dim=-1)
        return self.head(combined)


class OnlineStyleClassifier:
    """Real-time sliding-window playstyle recognizer strictly fed 200ms delayed snapshots."""

    def __init__(
        self,
        model_path: Optional[str | Path] = "models/gru_style.pt",
        device: str = "cpu",
        ema_alpha: float = 0.25,
        infer_every: int = 4,
    ) -> None:
        self._device = torch.device(device)
        self._ema_alpha = ema_alpha
        self._infer_every = max(1, int(infer_every))
        self._model: Optional[StyleGRUNet] = None
        self.model_loaded: bool = False

        self._window: Deque[np.ndarray] = deque(maxlen=GRU_SEQ_LEN)
        self._prev_opp_state: FighterState = FighterState.IDLE
        self._prev_dist: Optional[float] = None
        self._probs: np.ndarray = np.full(NUM_STYLES, 1.0 / NUM_STYLES, dtype=np.float32)
        self._last_raw: np.ndarray = np.full(NUM_STYLES, 1.0 / NUM_STYLES, dtype=np.float32)
        self._steps: int = 0

        if model_path is not None:
            self.load(model_path)

    def load(self, model_path: str | Path) -> bool:
        path = resolve_project_path(model_path)
        if not path.is_file():
            print(f"[naraka-2d] WARNING: GRU model not found: {path}", file=sys.stderr)
            self._model = None
            self.model_loaded = False
            return False
        ckpt = torch.load(path, map_location=self._device, weights_only=True)
        hidden_dim = int(ckpt.get("hidden_dim", 48)) if isinstance(ckpt, dict) else 48
        state_dict = ckpt["state_dict"] if isinstance(ckpt, dict) and "state_dict" in ckpt else ckpt
        model = StyleGRUNet(GRU_FEAT_DIM, hidden_dim, NUM_STYLES).to(self._device)
        model.load_state_dict(state_dict)
        model.eval()
        self._model = model
        self.model_loaded = True
        return True

    def reset(self, prior_probs: Optional[Tuple[float, float, float, float]] = None) -> None:
        self._window.clear()
        self._prev_opp_state = FighterState.IDLE
        self._prev_dist = None
        if prior_probs is not None and len(prior_probs) == NUM_STYLES:
            arr = np.asarray([max(0.0, float(p)) for p in prior_probs], dtype=np.float32)
            tot = float(arr.sum())
            self._prior = (arr / tot) if tot > 1e-6 else np.full(NUM_STYLES, 0.25, dtype=np.float32)
        else:
            self._prior = np.full(NUM_STYLES, 0.25, dtype=np.float32)
        self._probs = self._prior.copy()
        self._last_raw = self._prior.copy()
        self._steps = 0

    def seed_prior(self, prior_probs: Tuple[float, float, float, float]) -> None:
        """Seed the initial belief from cross-stage player scouting data (still >=200ms fair)."""
        arr = np.asarray([max(0.0, float(p)) for p in prior_probs], dtype=np.float32)
        tot = float(arr.sum())
        if tot > 1e-6:
            self._prior = arr / tot
            if self._steps < 6:
                self._probs = self._prior.copy()
                self._last_raw = self._prior.copy()

    def update(
        self, opp_delayed: FighterSnapshot, self_realtime: FighterSnapshot
    ) -> Tuple[float, float, float, float]:
        """Push one 50ms decision step and return smoothed 4-class playstyle probabilities."""
        feat = extract_gru_step_features(
            opp_f=opp_delayed,
            self_f=self_realtime,
            prev_opp_state=self._prev_opp_state,
            prev_dist=self._prev_dist,
        )
        self._prev_opp_state = opp_delayed.state
        self._prev_dist = math.hypot(
            opp_delayed.x - self_realtime.x, opp_delayed.y - self_realtime.y
        )
        self._window.append(feat)
        self._steps += 1

        if self._steps <= 6 or (self._steps % self._infer_every == 0):
            self._last_raw = self._infer_raw()
        raw_probs = self._last_raw
        # Smoothly blend from initial prior (uniform or cross-stage scouting prior) during first ~0.5 s
        confidence = min(1.0, self._steps / 10.0)
        base_prior = getattr(self, "_prior", np.full(NUM_STYLES, 0.25, dtype=np.float32))
        blended = (1.0 - confidence) * base_prior + confidence * raw_probs
        self._probs = (1.0 - self._ema_alpha) * self._probs + self._ema_alpha * blended
        total = float(self._probs.sum())
        if total > 1e-6:
            self._probs /= total
        return self.get_probs()

    def _infer_raw(self) -> np.ndarray:
        seq = np.stack(list(self._window), axis=0)  # (T, 14)
        if self._model is not None and len(self._window) >= 6:
            with torch.no_grad():
                x = torch.from_numpy(seq).unsqueeze(0).to(self._device)
                logits = self._model(x)[0]
                probs = torch.softmax(logits, dim=-1).cpu().numpy()
                return probs.astype(np.float32)

        # Interpretable fallback estimator when checkpoint is not yet trained
        white_rate = float(seq[:, 2].mean())
        charge_rate = float(seq[:, 3].mean())
        blue_rate = float(seq[:, 5].mean())
        parry_rate = float(seq[:, 6].mean())
        dodge_rate = float(seq[:, 7].mean())
        feint_rate = float(seq[:, 8].mean())
        grapple_rate = float(seq[:, 9].mean())
        dist_mean = float(seq[:, 0].mean())

        scores = np.array(
            [
                3.2 * white_rate + 0.8 * max(0.0, 0.4 - dist_mean),  # WHITE_RUSH
                2.5 * charge_rate + 4.5 * blue_rate - 2.5 * feint_rate,  # BLUE_GAMBLE
                4.2 * parry_rate + 1.8 * dodge_rate + 0.6 * dist_mean,  # PARRY_TURTLE
                7.5 * feint_rate + 2.0 * grapple_rate + 1.4 * charge_rate + 1.2 * dodge_rate,  # FEINT_MASTER
            ],
            dtype=np.float32,
        )
        scores -= float(scores.max())
        exp_s = np.exp(scores * 2.5)
        return (exp_s / exp_s.sum()).astype(np.float32)

    def get_probs(self) -> Tuple[float, float, float, float]:
        return (
            float(self._probs[0]),
            float(self._probs[1]),
            float(self._probs[2]),
            float(self._probs[3]),
        )

    def get_predicted_style(self) -> int:
        return int(np.argmax(self._probs))
