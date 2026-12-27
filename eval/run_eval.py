"""Automated quantitative evaluation suite generating all 4 defense figures + JSON metrics."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Dict, List, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from blade_mind.ai.cheat_agent import Cheat0msAgent
from blade_mind.ai.fsm_agent import RuleFSMAgent
from blade_mind.ai.ppo_agent import Fair200msPPOAgent
from blade_mind.core.config import FAIR_DELAY_TICKS, STYLE_NAMES_CN, TICK_RATE
from blade_mind.core.features import BaseAgent
from blade_mind.engine.combat_engine import CombatEngine

# Configure clean Chinese font stack on Windows (no missing glyph boxes)
plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "Noto Sans SC", "WenQuanYi Micro Hei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

FIG_DIR = Path("results/figures")
RESULTS_DIR = Path("results")


def _run_single_duel(
    agent0: BaseAgent,
    agent1: BaseAgent,
    seed: int,
    max_ticks: int = 3600,
) -> Dict[str, float]:
    """Run one deterministic headless round between agent0 (P0) and agent1 (P1)."""
    engine = CombatEngine(seed=seed)
    snap = engine.reset(seed=seed, single_round=True)
    agent0.reset()
    agent1.reset()

    tick = 0
    while not snap.round_over and tick < max_ticks:
        f0_self, f1_obs, cur = engine.delay_buffer.get_perceived_pair(0, agent0.delay_ticks)
        f1_self, f0_obs, _ = engine.delay_buffer.get_perceived_pair(1, agent1.delay_ticks)
        cmd0 = agent0.act(f0_self, f1_obs, cur)
        cmd1 = agent1.act(f1_self, f0_obs, cur)
        snap, events = engine.step(cmd0, cmd1)
        if events:
            if hasattr(agent0, "record_events"):
                agent0.record_events(events, opp_id=1, ai_id=0)
            if hasattr(agent1, "record_events"):
                agent1.record_events(events, opp_id=0, ai_id=1)
        tick += 1

    st = engine.stats
    return {
        "winner": int(snap.round_winner),
        "ticks": tick,
        "p0_hp": float(snap.fighters[0].hp),
        "p1_hp": float(snap.fighters[1].hp),
        "p0_parries": int(st.parry_successes[0]),
        "p1_parries": int(st.parry_successes[1]),
        "p0_feint_baits": int(st.feint_baits[0]),
        "p1_feint_baits": int(st.feint_baits[1]),
        "p0_dmg": float(st.damage_dealt[0]),
        "p1_dmg": float(st.damage_dealt[1]),
    }


def evaluate_winrate_matrix(
    episodes_per_cell: int = 16,
    ppo_path: str = "models/ppo_fair_200ms.pt",
    gru_path: str = "models/gru_style.pt",
    seed: int = 2026,
) -> Dict[str, object]:
    """Evaluate 3 AI tiers vs 5 distinct opponent styles."""
    ai_rows = [
        ("传统规则 FSM (200ms)", lambda s: RuleFSMAgent(style="balanced", seed=s)),
        ("0ms 读指令作弊 AI", lambda s: Cheat0msAgent(seed=s)),
        (
            "200ms 公平深度 AI (PPO+GRU)",
            lambda s: Fair200msPPOAgent(
                model_path=ppo_path, gru_path=gru_path, dda_enabled=False, deterministic=False, seed=s
            ),
        ),
    ]
    opp_cols = [
        ("均衡规则", "balanced"),
        ("莽夫白刀流", "white_rush"),
        ("蓄力赌狗流", "blue_gamble"),
        ("龟缩振刀流", "parry_turtle"),
        ("蓄转闪骗振流", "feint_master"),
    ]

    matrix = np.zeros((len(ai_rows), len(opp_cols)), dtype=np.float64)
    parry_matrix = np.zeros_like(matrix)
    feint_baited_matrix = np.zeros_like(matrix)

    for r_idx, (ai_name, ai_factory) in enumerate(ai_rows):
        for c_idx, (opp_label, opp_style) in enumerate(opp_cols):
            wins = 0
            parries = 0
            baited = 0
            for k in range(episodes_per_cell):
                ep_seed = seed + r_idx * 1000 + c_idx * 100 + k
                ai_agent = ai_factory(ep_seed)
                opp_agent = RuleFSMAgent(style=opp_style, seed=ep_seed + 50000)
                res = _run_single_duel(ai_agent, opp_agent, seed=ep_seed)
                if res["winner"] == 0:
                    wins += 1
                parries += res["p0_parries"]
                baited += res["p1_feint_baits"]
            matrix[r_idx, c_idx] = wins / episodes_per_cell
            parry_matrix[r_idx, c_idx] = parries / episodes_per_cell
            feint_baited_matrix[r_idx, c_idx] = baited / episodes_per_cell
            print(
                f"[Matrix] {ai_name} vs {opp_label}: WR={matrix[r_idx, c_idx]*100:5.1f}% "
                f"| AI Parries={parry_matrix[r_idx, c_idx]:.2f} | BaitedByFeint={feint_baited_matrix[r_idx, c_idx]:.2f}"
            )

    return {
        "ai_names": [r[0] for r in ai_rows],
        "opp_names": [c[0] for c in opp_cols],
        "win_rates": matrix.tolist(),
        "avg_win_rates": matrix.mean(axis=1).tolist(),
        "ai_parries_per_round": parry_matrix.tolist(),
        "baited_by_feint_per_round": feint_baited_matrix.tolist(),
        "episodes_per_cell": episodes_per_cell,
    }


def evaluate_dda_novice(
    num_matches: int = 24,
    ppo_path: str = "models/ppo_fair_200ms.pt",
    gru_path: str = "models/gru_style.pt",
    seed: int = 9001,
) -> Dict[str, object]:
    """Compare Novice Bot experience against 200ms Fair AI with DDA OFF vs DDA ON."""
    out: Dict[str, Dict[str, float]] = {}

    for mode_key, dda_on in (("dda_off", False), ("dda_on", True)):
        novice_wins = 0
        survivals: List[float] = []
        novice_parries: List[int] = []
        novice_dmg_ratios: List[float] = []
        effective_delays: List[float] = []

        # Persist DDA controller across sequential rounds (simulating a real player session!)
        ai_agent = Fair200msPPOAgent(
            model_path=ppo_path,
            gru_path=gru_path,
            dda_enabled=dda_on,
            deterministic=False,
            seed=seed + (100 if dda_on else 0),
        )
        for m in range(num_matches):
            ep_seed = seed + m * 31
            novice = RuleFSMAgent(style="novice", seed=ep_seed + 7)
            # Fighter 0 = Novice player, Fighter 1 = Fair AI
            res = _run_single_duel(novice, ai_agent, seed=ep_seed)
            ai_won = res["winner"] == 1
            ai_agent.on_round_end(ai_won=ai_won)

            if res["winner"] == 0:
                novice_wins += 1
            survivals.append(res["ticks"] / float(TICK_RATE))
            novice_parries.append(res["p0_parries"])
            total_dmg = max(1.0, res["p0_dmg"] + res["p1_dmg"])
            novice_dmg_ratios.append(res["p0_dmg"] / total_dmg)
            effective_delays.append(ai_agent.get_dda_info()[2])

        out[mode_key] = {
            "novice_win_rate": novice_wins / num_matches,
            "avg_survival_sec": float(np.mean(survivals)),
            "novice_parries_per_round": float(np.mean(novice_parries)),
            "novice_dmg_share": float(np.mean(novice_dmg_ratios)),
            "avg_ai_delay_ms": float(np.mean(effective_delays)),
        }
        print(
            f"[DDA {mode_key.upper()}] Novice WR={out[mode_key]['novice_win_rate']*100:.1f}% "
            f"| Survival={out[mode_key]['avg_survival_sec']:.1f}s "
            f"| Novice Parries={out[mode_key]['novice_parries_per_round']:.2f}/rd "
            f"| AI Delay={out[mode_key]['avg_ai_delay_ms']:.0f}ms"
        )
    return out


def plot_fig1_learning_curve(ppo_log_path: Path, out_path: Path) -> None:
    data = json.loads(ppo_log_path.read_text(encoding="utf-8"))
    logs = data["logs"]
    updates = [row["update"] for row in logs]
    # Plot held-out evaluations strictly at actual evaluation checkpoints (every 5 updates)
    eval_rows = [row for row in logs if row["update"] % 5 == 0 or row["update"] == logs[-1]["update"]]
    eval_x = [row["update"] for row in eval_rows]
    eval_wr = [row["eval_win_rate"] * 100.0 for row in eval_rows]
    train_ret = [row["train_ep_return"] for row in logs]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 4.8), dpi=160)
    fig.patch.set_facecolor("#F4EFE6")
    for ax in (ax1, ax2):
        ax.set_facecolor("#F9F6F0")
        ax.grid(True, linestyle="--", alpha=0.35, color="#8C8478")

    # Left: Held-out win rate vs Rule FSM suite
    ax1.plot(eval_x, eval_wr, color="#1D5FD6", linewidth=2.5, marker="o", markersize=6.0, label="200ms 公平 PPO 评测胜率")
    ax1.axhline(50.0, color="#D92B2B", linestyle="--", linewidth=1.4, label="50% 规则 FSM 持平线")
    ax1.scatter([0], [eval_wr[0]], color="#E69B00", s=80, zorder=5, label=f"BC 行为克隆热启动 ({eval_wr[0]:.1f}%)")
    ax1.set_title("200ms 公平 PPO 对阵多流派 FSM 胜率曲线", fontsize=12, fontweight="bold", color="#1C1C1E")
    ax1.set_xlabel("PPO 更新轮次 (Update)", fontsize=10)
    ax1.set_ylabel("评测胜率 (%)", fontsize=10)
    ax1.set_ylim(-3, 105)
    ax1.legend(loc="lower right", frameon=True, facecolor="#F9F6F0")

    # Right: Causal moving average (zero-artifact edges)
    ret_arr = np.array(train_ret, dtype=np.float64)
    win = 5
    smooth_ret = np.array([ret_arr[max(0, i - win + 1) : i + 1].mean() for i in range(len(ret_arr))])
    ax2.plot(updates, ret_arr, color="#0F766E", alpha=0.28, linewidth=1.2, label="单轮滑动平均回报")
    ax2.plot(updates, smooth_ret, color="#0F766E", linewidth=2.4, label="5轮因果滑动均值")
    ax2.set_title("无头训练单局累计回报变化 (BC -> PPO 自博弈)", fontsize=12, fontweight="bold", color="#1C1C1E")
    ax2.set_xlabel("PPO 更新轮次 (Update)", fontsize=10)
    ax2.set_ylabel("单局平均塑形回报", fontsize=10)
    ax2.legend(loc="lower right", frameon=True, facecolor="#F9F6F0")

    fig.suptitle("太刀论剑 · BLADE-MIND — 强化学习收敛曲线 (RTX 3060)", fontsize=14, fontweight="bold", color="#1C1C1E")
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=160)
    plt.close(fig)


def plot_fig2_winrate_matrix(matrix_data: Dict[str, object], out_path: Path) -> None:
    ai_names = matrix_data["ai_names"]
    opp_names = matrix_data["opp_names"]
    wr = np.array(matrix_data["win_rates"], dtype=np.float64) * 100.0
    baited = np.array(matrix_data["baited_by_feint_per_round"], dtype=np.float64)

    fig, ax = plt.subplots(figsize=(10.5, 5.2), dpi=160)
    fig.patch.set_facecolor("#F4EFE6")
    ax.set_facecolor("#F9F6F0")

    im = ax.imshow(wr, cmap="YlGnBu", vmin=0.0, vmax=100.0, aspect="auto")
    cbar = fig.colorbar(im, ax=ax, fraction=0.04, pad=0.03)
    cbar.set_label("胜率 (%)", fontsize=10)

    ax.set_xticks(np.arange(len(opp_names)))
    ax.set_yticks(np.arange(len(ai_names)))
    ax.set_xticklabels(opp_names, fontsize=10.5, fontweight="bold")
    ax.set_yticklabels(ai_names, fontsize=10.5, fontweight="bold")

    for i in range(len(ai_names)):
        for j in range(len(opp_names)):
            val = wr[i, j]
            text_color = "#FFFFFF" if val >= 62.0 else "#1C1C1E"
            sub = f"\n(被骗振 {baited[i, j]:.1f})" if j == 4 else ""
            ax.text(
                j,
                i,
                f"{val:.1f}%{sub}",
                ha="center",
                va="center",
                color=text_color,
                fontsize=10,
                fontweight="bold",
            )

    avg_wrs = [np.mean(wr[i]) for i in range(len(ai_names))]
    subtitle = "  |  ".join(f"{name.split(' ')[0]} 均胜率 {avg:.1f}%" for name, avg in zip(ai_names, avg_wrs))
    ax.set_title(
        f"三类 AI 对阵五种太刀流派胜率矩阵 (每格 {matrix_data['episodes_per_cell']} 局)\n{subtitle}",
        fontsize=12.5,
        fontweight="bold",
        color="#1C1C1E",
        pad=12,
    )
    ax.set_xlabel("对手流派预设", fontsize=10.5)
    fig.tight_layout()
    fig.savefig(out_path, dpi=160)
    plt.close(fig)


def plot_fig3_gru_confusion(gru_metrics_path: Path, out_path: Path) -> None:
    data = json.loads(gru_metrics_path.read_text(encoding="utf-8"))
    cm = np.array(data["confusion_matrix"], dtype=np.float64)
    classes = data["classes"]
    acc = float(data["val_accuracy"]) * 100.0

    row_sums = np.maximum(1.0, cm.sum(axis=1, keepdims=True))
    cm_norm = cm / row_sums * 100.0

    fig, ax = plt.subplots(figsize=(7.6, 6.2), dpi=160)
    fig.patch.set_facecolor("#F4EFE6")
    ax.set_facecolor("#F9F6F0")

    im = ax.imshow(cm_norm, cmap="Blues", vmin=0.0, vmax=100.0)
    cbar = fig.colorbar(im, ax=ax, fraction=0.045, pad=0.04)
    cbar.set_label("行归一化召回率 (%)", fontsize=10)

    ax.set_xticks(np.arange(len(classes)))
    ax.set_yticks(np.arange(len(classes)))
    ax.set_xticklabels(classes, fontsize=10, rotation=15, ha="right")
    ax.set_yticklabels(classes, fontsize=10)

    for i in range(len(classes)):
        for j in range(len(classes)):
            pct = cm_norm[i, j]
            cnt = int(cm[i, j])
            color = "#FFFFFF" if pct >= 55.0 else "#1C1C1E"
            ax.text(j, i, f"{pct:.1f}%\n({cnt})", ha="center", va="center", color=color, fontsize=10, fontweight="bold")

    ax.set_title(
        f"在线 GRU 玩家流派识别混淆矩阵 (200ms 延迟特征)\n留出测试集总体准确率: {acc:.2f}%",
        fontsize=12,
        fontweight="bold",
        color="#1C1C1E",
        pad=12,
    )
    ax.set_xlabel("GRU 预测流派", fontsize=10.5)
    ax.set_ylabel("真实玩家流派", fontsize=10.5)
    fig.tight_layout()
    fig.savefig(out_path, dpi=160)
    plt.close(fig)


def plot_fig4_dda_comparison(dda_data: Dict[str, Dict[str, float]], out_path: Path) -> None:
    off = dda_data["dda_off"]
    on = dda_data["dda_on"]

    fig, axes = plt.subplots(1, 3, figsize=(12.2, 4.6), dpi=160)
    fig.patch.set_facecolor("#F4EFE6")
    labels = ["关闭 DDA\n(固定200ms强对抗)", "开启 DDA\n(智能喂招/放宽反应)"]
    colors = ["#827E78", "#1D5FD6"]

    metrics_cfg = [
        ("新手胜率 (%)", [off["novice_win_rate"] * 100.0, on["novice_win_rate"] * 100.0], (0, 85), True),
        ("新手局均存活时长 (秒)", [off["avg_survival_sec"], on["avg_survival_sec"]], (0, max(25.0, on["avg_survival_sec"] * 1.3)), False),
        ("新手局均成功振刀次数", [off["novice_parries_per_round"], on["novice_parries_per_round"]], (0, max(1.5, on["novice_parries_per_round"] * 1.4)), False),
    ]

    for ax, (title, vals, ylim, show_flow) in zip(axes, metrics_cfg):
        ax.set_facecolor("#F9F6F0")
        ax.grid(True, axis="y", linestyle="--", alpha=0.35, color="#8C8478")
        bars = ax.bar(labels, vals, color=colors, width=0.52, edgecolor="#1C1C1E", linewidth=1.1)
        if show_flow:
            ax.axhspan(35.0, 55.0, color="#2E8555", alpha=0.14, label="心流舒适区 (35%~55%)")
            ax.legend(loc="upper left", fontsize=8.5, frameon=True, facecolor="#F9F6F0")
        for bar, v in zip(bars, vals):
            ax.text(
                bar.get_x() + bar.get_width() / 2.0,
                v + ylim[1] * 0.03,
                f"{v:.2f}" if "次数" in title else f"{v:.1f}",
                ha="center",
                va="bottom",
                fontsize=10.5,
                fontweight="bold",
                color="#1C1C1E",
            )
        ax.set_title(title, fontsize=11, fontweight="bold", color="#1C1C1E")
        ax.set_ylim(*ylim)

    fig.suptitle(
        f"DDA 动态难度调节对新手玩家体验改善对比 (AI 反应延迟: {off['avg_ai_delay_ms']:.0f}ms -> {on['avg_ai_delay_ms']:.0f}ms)",
        fontsize=13,
        fontweight="bold",
        color="#1C1C1E",
    )
    fig.tight_layout(rect=[0, 0, 1, 0.92])
    fig.savefig(out_path, dpi=160)
    plt.close(fig)


def run_all_evaluations(episodes_per_cell: int = 16, dda_matches: int = 24) -> Dict[str, object]:
    t0 = time.perf_counter()
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    print("=== [1/4] Generating PPO Learning Curve ===")
    plot_fig1_learning_curve(RESULTS_DIR / "ppo_training_log.json", FIG_DIR / "fig1_ppo_learning_curve.png")

    print("=== [2/4] Evaluating 3-AI vs 5-Style Win-Rate Matrix ===")
    matrix_data = evaluate_winrate_matrix(episodes_per_cell=episodes_per_cell)
    plot_fig2_winrate_matrix(matrix_data, FIG_DIR / "fig2_winrate_matrix.png")

    print("=== [3/4] Generating GRU Style Confusion Matrix ===")
    plot_fig3_gru_confusion(RESULTS_DIR / "gru_metrics.json", FIG_DIR / "fig3_gru_confusion_matrix.png")

    print("=== [4/4] Evaluating DDA Novice Experience Comparison ===")
    dda_data = evaluate_dda_novice(num_matches=dda_matches)
    plot_fig4_dda_comparison(dda_data, FIG_DIR / "fig4_dda_novice_comparison.png")

    summary = {
        "matrix": matrix_data,
        "dda_novice": dda_data,
        "gru_metrics": json.loads((RESULTS_DIR / "gru_metrics.json").read_text(encoding="utf-8")),
        "ppo_summary": {
            k: v
            for k, v in json.loads((RESULTS_DIR / "ppo_training_log.json").read_text(encoding="utf-8")).items()
            if k != "logs"
        },
        "figures": [
            str(FIG_DIR / "fig1_ppo_learning_curve.png"),
            str(FIG_DIR / "fig2_winrate_matrix.png"),
            str(FIG_DIR / "fig3_gru_confusion_matrix.png"),
            str(FIG_DIR / "fig4_dda_novice_comparison.png"),
        ],
        "elapsed_sec": round(time.perf_counter() - t0, 2),
    }
    (RESULTS_DIR / "eval_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"=== All 4 figures & eval_summary.json saved in {summary['elapsed_sec']}s ===")
    return summary


if __name__ == "__main__":
    run_all_evaluations()
