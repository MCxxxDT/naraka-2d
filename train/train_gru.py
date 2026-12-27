"""Train the lightweight online GRU opponent playstyle classifier on 200ms delayed obs."""

from __future__ import annotations

import json
import math
import time
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import DataLoader, TensorDataset

from blade_mind.ai.fsm_agent import RuleFSMAgent
from blade_mind.ai.gru_style import StyleGRUNet
from blade_mind.core.config import (
    ACTION_REPEAT,
    FAIR_DELAY_TICKS,
    GRU_FEAT_DIM,
    GRU_SEQ_LEN,
    NUM_STYLES,
    STYLE_NAMES_CN,
)
from blade_mind.core.features import extract_gru_step_features
from blade_mind.core.types import FighterState, PlayerStyle
from blade_mind.engine.combat_engine import CombatEngine

STYLE_KEYS: Tuple[Tuple[str, int], ...] = (
    ("white_rush", int(PlayerStyle.WHITE_RUSH)),
    ("blue_gamble", int(PlayerStyle.BLUE_GAMBLE)),
    ("parry_turtle", int(PlayerStyle.PARRY_TURTLE)),
    ("feint_master", int(PlayerStyle.FEINT_MASTER)),
)


def collect_style_dataset(
    episodes_per_style: int = 28,
    stride: int = 8,
    seed: int = 42,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Simulate headless matches and extract 200ms-delayed opponent behavior windows.

    Returns:
      X: (N, GRU_SEQ_LEN, GRU_FEAT_DIM) float32
      y: (N,) int64 class label
      ep_ids: (N,) int64 episode identifier for leakage-free train/val split
    """
    rng = np.random.default_rng(seed)
    opponent_pool = ["balanced", "white_rush", "blue_gamble", "parry_turtle", "feint_master"]

    windows: List[np.ndarray] = []
    labels: List[int] = []
    ep_ids: List[int] = []
    ep_counter = 0

    for style_key, label in STYLE_KEYS:
        for ep in range(episodes_per_style):
            ep_seed = int(rng.integers(0, 1_000_000))
            opp_style = opponent_pool[ep % len(opponent_pool)]

            engine = CombatEngine(seed=ep_seed)
            snap = engine.reset(seed=ep_seed, single_round=True)

            # Fighter 0 is observer (200ms fair), Fighter 1 is the labeled playstyle subject
            observer = RuleFSMAgent(style=opp_style, seed=ep_seed + 11)
            subject = RuleFSMAgent(style=style_key, seed=ep_seed + 29)
            observer.reset()
            subject.reset()

            step_feats: List[np.ndarray] = []
            prev_opp_state = FighterState.IDLE
            prev_dist = None

            tick = 0
            while not snap.round_over and tick < 2400:
                f0_self, f1_delayed, cur_arena = engine.delay_buffer.get_perceived_pair(
                    0, FAIR_DELAY_TICKS
                )
                f1_self, f0_delayed, _ = engine.delay_buffer.get_perceived_pair(
                    1, FAIR_DELAY_TICKS
                )

                if tick % ACTION_REPEAT == 0:
                    feat = extract_gru_step_features(
                        opp_f=f1_delayed,
                        self_f=f0_self,
                        prev_opp_state=prev_opp_state,
                        prev_dist=prev_dist,
                    )
                    prev_opp_state = f1_delayed.state
                    prev_dist = math.hypot(f1_delayed.x - f0_self.x, f1_delayed.y - f0_self.y)
                    step_feats.append(feat)

                cmd0 = observer.act(f0_self, f1_delayed, cur_arena)
                cmd1 = subject.act(f1_self, f0_delayed, cur_arena)
                snap, _ = engine.step(cmd0, cmd1)
                tick += 1

            # Slice overlapping fixed-length windows from this episode
            n_steps = len(step_feats)
            if n_steps >= 18:
                arr = np.stack(step_feats, axis=0)
                if n_steps < GRU_SEQ_LEN:
                    pad = np.repeat(arr[:1], GRU_SEQ_LEN - n_steps, axis=0)
                    windows.append(np.concatenate([pad, arr], axis=0))
                    labels.append(label)
                    ep_ids.append(ep_counter)
                else:
                    for start in range(0, n_steps - GRU_SEQ_LEN + 1, stride):
                        windows.append(arr[start : start + GRU_SEQ_LEN])
                        labels.append(label)
                        ep_ids.append(ep_counter)
            ep_counter += 1

    X = np.stack(windows, axis=0).astype(np.float32)
    y = np.array(labels, dtype=np.int64)
    ep_arr = np.array(ep_ids, dtype=np.int64)
    return X, y, ep_arr


def train_gru(
    episodes_per_style: int = 32,
    epochs: int = 40,
    batch_size: int = 128,
    hidden_dim: int = 48,
    seed: int = 42,
    save_path: str = "models/gru_style.pt",
    metrics_path: str = "results/gru_metrics.json",
) -> Dict[str, object]:
    t0 = time.perf_counter()
    torch.manual_seed(seed)
    np.random.seed(seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"[GRU] Collecting 200ms-delayed style sequences ({episodes_per_style} eps/style)...")

    X, y, ep_ids = collect_style_dataset(episodes_per_style=episodes_per_style, seed=seed)
    print(f"[GRU] Collected {len(X)} windows of shape {X.shape[1:]}. Device: {device}")

    # Episode-level stratified 80/20 split (zero temporal leakage)
    rng = np.random.default_rng(seed)
    train_mask = np.zeros(len(X), dtype=bool)
    for cls in range(NUM_STYLES):
        cls_eps = np.unique(ep_ids[y == cls])
        rng.shuffle(cls_eps)
        n_train = max(1, int(round(0.8 * len(cls_eps))))
        train_eps = set(cls_eps[:n_train].tolist())
        for idx in np.where(y == cls)[0]:
            if int(ep_ids[idx]) in train_eps:
                train_mask[idx] = True

    val_mask = ~train_mask
    X_train, y_train = X[train_mask], y[train_mask]
    X_val, y_val = X[val_mask], y[val_mask]
    print(f"[GRU] Train windows: {len(X_train)} | Held-out val windows: {len(X_val)}")

    train_loader = DataLoader(
        TensorDataset(torch.from_numpy(X_train), torch.from_numpy(y_train)),
        batch_size=batch_size,
        shuffle=True,
    )
    val_x_t = torch.from_numpy(X_val).to(device)
    val_y_t = torch.from_numpy(y_val).to(device)

    model = StyleGRUNet(GRU_FEAT_DIM, hidden_dim, NUM_STYLES).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=2.5e-3, weight_decay=1e-4)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs)
    criterion = nn.CrossEntropyLoss(label_smoothing=0.05)

    best_val_acc = 0.0
    best_state = None
    best_cm = np.zeros((NUM_STYLES, NUM_STYLES), dtype=np.int64)
    history: List[Dict[str, float]] = []

    for epoch in range(1, epochs + 1):
        model.train()
        total_loss = 0.0
        total_n = 0
        for bx, by in train_loader:
            bx, by = bx.to(device), by.to(device)
            optimizer.zero_grad()
            logits = model(bx)
            loss = criterion(logits, by)
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            total_loss += float(loss.item()) * len(bx)
            total_n += len(bx)
        scheduler.step()

        model.eval()
        with torch.no_grad():
            val_logits = model(val_x_t)
            val_loss = float(criterion(val_logits, val_y_t).item())
            preds = torch.argmax(val_logits, dim=-1).cpu().numpy()
            val_acc = float((preds == y_val).mean())

        history.append(
            {
                "epoch": epoch,
                "train_loss": total_loss / max(1, total_n),
                "val_loss": val_loss,
                "val_acc": val_acc,
            }
        )
        if val_acc >= best_val_acc:
            best_val_acc = val_acc
            best_state = {k: v.detach().cpu() for k, v in model.state_dict().items()}
            cm = np.zeros((NUM_STYLES, NUM_STYLES), dtype=np.int64)
            for t, p in zip(y_val, preds):
                cm[int(t), int(p)] += 1
            best_cm = cm

        if epoch % 10 == 0 or epoch == epochs:
            print(
                f"[GRU] Epoch {epoch:02d}/{epochs} | train_loss={total_loss/max(1,total_n):.4f} "
                f"| val_loss={val_loss:.4f} | val_acc={val_acc*100:.2f}%"
            )

    Path(save_path).parent.mkdir(parents=True, exist_ok=True)
    torch.save(
        {
            "state_dict": best_state,
            "hidden_dim": hidden_dim,
            "val_acc": best_val_acc,
            "classes": list(STYLE_NAMES_CN),
        },
        save_path,
    )

    elapsed = time.perf_counter() - t0
    metrics = {
        "val_accuracy": best_val_acc,
        "train_samples": int(len(X_train)),
        "val_samples": int(len(X_val)),
        "classes": list(STYLE_NAMES_CN),
        "confusion_matrix": best_cm.tolist(),
        "elapsed_sec": round(elapsed, 2),
        "history": history,
    }
    Path(metrics_path).parent.mkdir(parents=True, exist_ok=True)
    Path(metrics_path).write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[GRU] Saved best model to {save_path} (val_acc={best_val_acc*100:.2f}%, {elapsed:.1f}s)")
    return metrics


if __name__ == "__main__":
    train_gru()
