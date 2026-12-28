"""Offline single-file Xuan-paper & ink HTML battle report generator."""

from __future__ import annotations

import datetime as _dt
import html
import math
import re
from pathlib import Path
from typing import List, Sequence, Tuple, Union

from blade_mind.core.config import STYLE_NAMES_CN, TICK_RATE
from blade_mind.core.types import CoachReview, MatchSummary


class HTMLReportGenerator:
    """Renders a self-contained, zero-CDN Xuan-paper HTML report for a completed match."""

    @staticmethod
    def export(
        summary: MatchSummary,
        review: CoachReview,
        output_dir: Union[str, Path] = "reports",
    ) -> str:
        """Write an offline single-file HTML report and return its absolute file path."""
        out_path = Path(output_dir)
        out_path.mkdir(parents=True, exist_ok=True)

        stamp = _sanitize_timestamp(summary.timestamp)
        file_path = out_path / f"blade_mind_report_{stamp}.html"

        doc = HTMLReportGenerator.render_html(summary, review)
        file_path.write_text(doc, encoding="utf-8")
        return str(file_path.resolve())

    @staticmethod
    def render_html(summary: MatchSummary, review: CoachReview) -> str:
        """Return the complete self-contained HTML string without writing to disk."""
        stats = summary.stats
        p1_score, p2_score = stats.scores[0], stats.scores[1]

        if stats.winner_id == 0:
            winner_title = "少侠胜出"
            winner_sub = "锋芒所指，金石为开"
            winner_class = "win-p1"
        elif stats.winner_id == 1:
            winner_title = "AI 胜出"
            winner_sub = "暂避其锋，悟道再战"
            winner_class = "win-p2"
        else:
            winner_title = "势均力敌"
            winner_sub = "双刃交鸣，未分高下"
            winner_class = "win-draw"

        if summary.ai_delay_ms <= 0:
            delay_badge = "0ms 作弊读指令"
            delay_class = "badge-cheat"
        elif summary.ai_delay_ms <= 220:
            delay_badge = f"{summary.ai_delay_ms}ms 公平延迟"
            delay_class = "badge-fair"
        else:
            delay_badge = f"{summary.ai_delay_ms}ms 教学缓冲"
            delay_class = "badge-novice"

        dda_state = (
            f"DDA 开启 · 强度 {int(round(summary.dda_level * 100))}%"
            if summary.dda_enabled
            else "DDA 关闭 · 恒定强度"
        )
        duration_sec = stats.total_ticks / float(TICK_RATE) if stats.total_ticks > 0 else 0.0
        ts_display = html.escape(summary.timestamp or _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        ai_mode_safe = html.escape(summary.ai_mode_name)
        style_safe = html.escape(summary.detected_style)

        source_label = "云端大模型复盘" if review.source == "cloud_llm" else "本地武侠复盘引擎"
        source_class = "source-cloud" if review.source == "cloud_llm" else "source-local"

        metrics_svg = _build_metrics_comparison_svg(stats)
        style_bars_svg = _build_style_bars_svg(summary.style_probs, summary.detected_style)
        style_radar_svg = _build_style_radar_svg(summary.style_probs)
        timeline_html = _build_key_moments_html(stats.key_moments)
        tips_html = "".join(
            f'<li><span class="tip-idx">{idx + 1}</span><span>{html.escape(tip)}</span></li>'
            for idx, tip in enumerate(review.tactical_tips)
        )

        p1_parry_rate = (
            f"{(stats.parry_successes[0] / stats.parry_attempts[0]) * 100:.0f}%"
            if stats.parry_attempts[0] > 0
            else "—"
        )
        p2_parry_rate = (
            f"{(stats.parry_successes[1] / stats.parry_attempts[1]) * 100:.0f}%"
            if stats.parry_attempts[1] > 0
            else "—"
        )

        score_label = (
            f"战果：{p1_score} : {p2_score}"
            if ("征神" in summary.ai_mode_name or "道场" in summary.ai_mode_name)
            else f"BO3 比分：{p1_score} : {p2_score}"
        )
        p1_lbl = html.escape(getattr(summary, "p1_label", "少侠 (P1)"))
        p2_lbl = html.escape(getattr(summary, "p2_label", "对手 (P2)"))
        style_source = getattr(summary, "style_source", "gru")
        style_sec_title = "GRU 在线流派识别画像" if style_source == "gru" else "本局行为流派画像（离线统计）"
        style_sec_sub = "ONLINE GRU CLASSIFICATION" if style_source == "gru" else "EMPIRICAL PLAYSTYLE PROFILE"
        return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>永劫无间2D · 战局复盘卷 · {html.escape(review.title)}</title>
<style>
  :root {{
    --paper-bg: #F4EFE6;
    --paper-panel: #ECE5D9;
    --paper-card: #F9F6F0;
    --ink-dark: #1C1C1E;
    --ink-mid: #524E48;
    --ink-light: #A8A094;
    --ink-wash: #DED7CB;
    --vermilion: #D92B2B;
    --blue-focus: #1D5FD6;
    --dodge-gold: #E69B00;
    --grapple-cyan: #0F766E;
    --awaken-flame: #EA580C;
    --p1-accent: #244E7E;
    --p2-accent: #942A2A;
  }}

  * {{ box-sizing: border-box; margin: 0; padding: 0; }}

  body {{
    background-color: var(--paper-bg);
    background-image:
      radial-gradient(rgba(82, 78, 72, 0.05) 1px, transparent 0),
      linear-gradient(180deg, rgba(222, 215, 203, 0.35) 0%, rgba(244, 239, 230, 0) 220px);
    background-size: 20px 20px, 100% 100%;
    color: var(--ink-dark);
    font-family: "Songti SC", "STSong", "Noto Serif SC", "Microsoft YaHei", "PingFang SC", Georgia, serif;
    line-height: 1.65;
    padding: 28px 18px 48px;
  }}

  .scroll-wrap {{
    max-width: 980px;
    margin: 0 auto;
    background: var(--paper-card);
    border: 1.5px solid var(--ink-light);
    box-shadow: 0 12px 32px rgba(28, 28, 30, 0.08);
    padding: 32px 34px 28px;
    position: relative;
  }}

  .scroll-wrap::before,
  .scroll-wrap::after {{
    content: "";
    position: absolute;
    left: 10px;
    right: 10px;
    height: 1px;
    background: linear-gradient(90deg, transparent, var(--ink-light), transparent);
  }}
  .scroll-wrap::before {{ top: 10px; }}
  .scroll-wrap::after {{ bottom: 10px; }}

  .header {{
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 20px;
    border-bottom: 2px solid var(--ink-dark);
    padding-bottom: 18px;
    margin-bottom: 24px;
    flex-wrap: wrap;
  }}

  .brand-kicker {{
    font-size: 12px;
    letter-spacing: 0.24em;
    color: var(--ink-mid);
    margin-bottom: 6px;
  }}

  .title-row {{
    display: flex;
    align-items: center;
    gap: 14px;
  }}

  h1 {{
    font-size: 30px;
    letter-spacing: 0.08em;
    font-weight: 700;
    color: var(--ink-dark);
  }}

  .seal {{
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 42px;
    height: 42px;
    border: 2.5px solid var(--vermilion);
    color: var(--vermilion);
    font-size: 13px;
    font-weight: 700;
    line-height: 1.05;
    text-align: center;
    border-radius: 3px;
    transform: rotate(-4deg);
    background: rgba(217, 43, 43, 0.04);
    flex-shrink: 0;
  }}

  .winner-box {{
    text-align: right;
    min-width: 220px;
  }}

  .winner-label {{
    font-size: 24px;
    font-weight: 700;
    letter-spacing: 0.08em;
  }}
  .win-p1 {{ color: var(--p1-accent); }}
  .win-p2 {{ color: var(--p2-accent); }}
  .win-draw {{ color: var(--ink-mid); }}

  .bo3-score {{
    font-size: 18px;
    font-weight: 700;
    color: var(--ink-dark);
    margin: 2px 0;
  }}

  .winner-sub {{
    font-size: 12px;
    color: var(--ink-mid);
    letter-spacing: 0.12em;
  }}

  .badges {{
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 22px;
  }}

  .badge {{
    font-size: 12px;
    padding: 3px 10px;
    border: 1px solid var(--ink-light);
    background: var(--paper-panel);
    color: var(--ink-dark);
    border-radius: 2px;
    font-family: "Microsoft YaHei", "PingFang SC", sans-serif;
  }}
  .badge-fair {{ border-color: var(--grapple-cyan); color: var(--grapple-cyan); background: rgba(15, 118, 110, 0.07); }}
  .badge-cheat {{ border-color: var(--vermilion); color: var(--vermilion); background: rgba(217, 43, 43, 0.07); }}
  .badge-novice {{ border-color: var(--dodge-gold); color: #9A6700; background: rgba(230, 155, 0, 0.09); }}

  .kpi-strip {{
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 12px;
    margin-bottom: 24px;
  }}

  .kpi {{
    background: var(--paper-panel);
    border: 1px solid var(--ink-wash);
    padding: 12px 14px;
    border-left: 3px solid var(--ink-dark);
  }}
  .kpi.kpi-blue {{ border-left-color: var(--blue-focus); }}
  .kpi.kpi-red {{ border-left-color: var(--vermilion); }}
  .kpi.kpi-gold {{ border-left-color: var(--dodge-gold); }}

  .kpi-label {{
    font-size: 12px;
    color: var(--ink-mid);
    font-family: "Microsoft YaHei", "PingFang SC", sans-serif;
  }}
  .kpi-value {{
    font-size: 20px;
    font-weight: 700;
    margin-top: 2px;
    color: var(--ink-dark);
  }}
  .kpi-sub {{
    font-size: 11px;
    color: var(--ink-mid);
    font-family: "Microsoft YaHei", "PingFang SC", sans-serif;
  }}

  .section {{
    margin-bottom: 24px;
    padding: 18px 20px;
    background: var(--paper-bg);
    border: 1px solid var(--ink-wash);
  }}

  .section-title {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-size: 16px;
    font-weight: 700;
    letter-spacing: 0.08em;
    border-bottom: 1px solid var(--ink-light);
    padding-bottom: 8px;
    margin-bottom: 14px;
  }}

  .section-title .en-sub {{
    font-size: 11px;
    font-weight: 400;
    color: var(--ink-mid);
    letter-spacing: 0.14em;
    font-family: "Microsoft YaHei", "PingFang SC", sans-serif;
  }}

  .grid-two {{
    display: grid;
    grid-template-columns: 1.15fr 0.85fr;
    gap: 18px;
    align-items: center;
  }}

  .svg-wrap {{
    width: 100%;
    overflow-x: auto;
  }}

  .legend-row {{
    display: flex;
    justify-content: center;
    gap: 24px;
    margin-top: 8px;
    font-size: 12px;
    color: var(--ink-mid);
    font-family: "Microsoft YaHei", "PingFang SC", sans-serif;
  }}
  .legend-dot {{
    display: inline-block;
    width: 10px;
    height: 10px;
    margin-right: 6px;
    vertical-align: middle;
  }}

  .coach-card {{
    background: #FBF8F3;
    border: 1.5px solid var(--ink-dark);
    border-left: 6px solid var(--vermilion);
    padding: 20px 22px;
    margin-bottom: 24px;
  }}

  .coach-meta {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 10px;
    font-family: "Microsoft YaHei", "PingFang SC", sans-serif;
    font-size: 12px;
  }}

  .source-badge {{
    padding: 2px 9px;
    border-radius: 2px;
    font-weight: 700;
  }}
  .source-cloud {{
    background: rgba(29, 95, 214, 0.1);
    color: var(--blue-focus);
    border: 1px solid var(--blue-focus);
  }}
  .source-local {{
    background: rgba(28, 28, 30, 0.08);
    color: var(--ink-dark);
    border: 1px solid var(--ink-light);
  }}

  .highlight-tag {{
    padding: 2px 10px;
    background: var(--vermilion);
    color: #FFFFFF;
    font-weight: 700;
    border-radius: 2px;
  }}

  .coach-title {{
    font-size: 20px;
    font-weight: 700;
    color: var(--ink-dark);
    margin-bottom: 8px;
    letter-spacing: 0.04em;
  }}

  .coach-comment {{
    font-size: 15px;
    color: var(--ink-dark);
    margin-bottom: 14px;
    padding: 10px 14px;
    background: var(--paper-panel);
    border-left: 3px solid var(--ink-light);
  }}

  .tips-list {{
    list-style: none;
    display: grid;
    gap: 8px;
  }}
  .tips-list li {{
    display: flex;
    align-items: flex-start;
    gap: 10px;
    font-size: 14px;
    font-family: "Microsoft YaHei", "PingFang SC", sans-serif;
    color: var(--ink-dark);
  }}
  .tip-idx {{
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 20px;
    height: 20px;
    background: var(--ink-dark);
    color: var(--paper-card);
    font-size: 11px;
    font-weight: 700;
    border-radius: 50%;
    flex-shrink: 0;
    margin-top: 2px;
  }}

  .timeline {{
    list-style: none;
    border-left: 2px solid var(--ink-light);
    padding-left: 16px;
    margin-left: 6px;
    display: grid;
    gap: 8px;
  }}
  .timeline li {{
    position: relative;
    font-size: 13.5px;
    font-family: "Microsoft YaHei", "PingFang SC", sans-serif;
    color: var(--ink-dark);
  }}
  .timeline li::before {{
    content: "";
    position: absolute;
    left: -21px;
    top: 7px;
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: var(--vermilion);
    border: 1.5px solid var(--paper-card);
  }}

  .empty-note {{
    font-size: 13px;
    color: var(--ink-mid);
    font-style: italic;
  }}

  .footer {{
    margin-top: 18px;
    padding-top: 12px;
    border-top: 1px solid var(--ink-wash);
    display: flex;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 8px;
    font-size: 11.5px;
    color: var(--ink-mid);
    font-family: "Microsoft YaHei", "PingFang SC", sans-serif;
  }}

  @media (max-width: 720px) {{
    .scroll-wrap {{ padding: 20px 16px; }}
    .kpi-strip {{ grid-template-columns: repeat(2, 1fr); }}
    .grid-two {{ grid-template-columns: 1fr; }}
    .winner-box {{ text-align: left; }}
  }}
</style>
</head>
<body>
  <div class="scroll-wrap">
    <header class="header">
      <div>
        <div class="brand-kicker">BLADE-MIND · 武侠公平博弈实验室</div>
        <div class="title-row">
          <h1>永劫无间2D · 战局复盘卷</h1>
          <div class="seal">论剑<br/>复盘</div>
        </div>
      </div>
      <div class="winner-box">
        <div class="winner-label {winner_class}">{winner_title}</div>
        <div class="bo3-score">{score_label}</div>
        <div class="winner-sub">{winner_sub}</div>
      </div>
    </header>

    <div class="badges">
      <span class="badge">对阵：{p1_lbl} vs {p2_lbl}</span>
      <span class="badge">对手模式：{ai_mode_safe}</span>
      <span class="badge {delay_class}">感知延迟：{delay_badge}</span>
      <span class="badge">{dda_state}</span>
      <span class="badge">识别流派：{style_safe}</span>
      <span class="badge">回合数：{stats.rounds_played} · 时长 {duration_sec:.1f}s</span>
      <span class="badge">记录时间：{ts_display}</span>
    </div>

    <div class="kpi-strip">
      <div class="kpi">
        <div class="kpi-label">总伤害 (少侠 / 对手)</div>
        <div class="kpi-value">{stats.damage_dealt[0]:.0f} / {stats.damage_dealt[1]:.0f}</div>
        <div class="kpi-sub">拼刀 {stats.clashes} 次</div>
      </div>
      <div class="kpi kpi-red">
        <div class="kpi-label">振刀成功率</div>
        <div class="kpi-value">{p1_parry_rate} / {p2_parry_rate}</div>
        <div class="kpi-sub">少侠 {stats.parry_successes[0]}/{stats.parry_attempts[0]} · 处决 {stats.execution_hits[0]}</div>
      </div>
      <div class="kpi kpi-blue">
        <div class="kpi-label">白刀 / 蓝蓄命中</div>
        <div class="kpi-value">{stats.white_hits[0]} / {stats.blue_hits[0]}</div>
        <div class="kpi-sub">对手 {stats.white_hits[1]} / {stats.blue_hits[1]}</div>
      </div>
      <div class="kpi kpi-gold">
        <div class="kpi-label">蓄转闪骗振</div>
        <div class="kpi-value">{stats.feint_baits[0]} 次</div>
        <div class="kpi-sub">取消蓄力 {stats.feint_cancels[0]} 次 · 飞索命中 {stats.grapple_enemy_hits[0]}</div>
      </div>
    </div>

    <section class="coach-card">
      <div class="coach-meta">
        <div>
          <span class="source-badge {source_class}">{source_label}</span>
          <span style="color: var(--ink-mid); margin-left: 8px;">耗时 {review.latency_ms:.1f} ms</span>
        </div>
        <span class="highlight-tag">{html.escape(review.highlight_tag)}</span>
      </div>
      <div class="coach-title">{html.escape(review.title)}</div>
      <div class="coach-comment">{html.escape(review.wuxia_comment)}</div>
      <ul class="tips-list">
        {tips_html}
      </ul>
    </section>

    <section class="section">
      <div class="section-title">
        <span>交锋数据对比</span>
        <span class="en-sub">COMBAT TELEMETRY COMPARISON</span>
      </div>
      <div class="svg-wrap">
        {metrics_svg}
      </div>
      <div class="legend-row">
        <span><span class="legend-dot" style="background: var(--p1-accent);"></span>{p1_lbl}</span>
        <span><span class="legend-dot" style="background: var(--p2-accent);"></span>{p2_lbl}</span>
      </div>
    </section>

    <section class="section">
      <div class="section-title">
        <span>{style_sec_title}</span>
        <span class="en-sub">{style_sec_sub}</span>
      </div>
      <div class="grid-two">
        <div class="svg-wrap">{style_bars_svg}</div>
        <div class="svg-wrap" style="text-align: center;">{style_radar_svg}</div>
      </div>
    </section>

    <section class="section">
      <div class="section-title">
        <span>关键时刻录</span>
        <span class="en-sub">KEY MOMENTS TIMELINE</span>
      </div>
      {timeline_html}
    </section>

    <footer class="footer">
      <span>《永劫无间2D · BLADE-MIND》离线单文件宣纸战报（零外部 CDN 依赖）</span>
      <span>横刀 · 长枪 · 拳刃 · 英雄奥义 · 飞索</span>
    </footer>
  </div>
</body>
</html>
"""


def _sanitize_timestamp(raw_ts: str) -> str:
    if raw_ts:
        cleaned = re.sub(r"[^0-9A-Za-z_-]+", "_", raw_ts).strip("_")
        if cleaned:
            return cleaned
    return _dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f")


def _build_metrics_comparison_svg(stats) -> str:
    rows: List[Tuple[str, float, float, str]] = [
        ("总伤害", stats.damage_dealt[0], stats.damage_dealt[1], "#1C1C1E"),
        ("白刀命中", float(stats.white_hits[0]), float(stats.white_hits[1]), "#1C1C1E"),
        ("蓝蓄命中", float(stats.blue_hits[0]), float(stats.blue_hits[1]), "#1D5FD6"),
        ("振刀成功", float(stats.parry_successes[0]), float(stats.parry_successes[1]), "#D92B2B"),
        ("蓄转闪骗振", float(stats.feint_baits[0]), float(stats.feint_baits[1]), "#E69B00"),
        (
            "飞索运用",
            float(stats.grapple_enemy_hits[0] + stats.grapple_pillar_pulls[0]),
            float(stats.grapple_enemy_hits[1] + stats.grapple_pillar_pulls[1]),
            "#0F766E",
        ),
        (
            "拆火F/觉醒V",
            float(stats.break_f_uses[0] + stats.ult_v_uses[0]),
            float(stats.break_f_uses[1] + stats.ult_v_uses[1]),
            "#EA580C",
        ),
        ("凝血回春", float(stats.heals_completed[0]), float(stats.heals_completed[1]), "#269E66"),
        ("跨层换楼", float(stats.floor_transitions[0]), float(stats.floor_transitions[1]), "#C49236"),
        ("破罡次数", float(stats.aegis_breaks[0]), float(stats.aegis_breaks[1]), "#7C3AED"),
        ("剑意碑争夺", float(stats.shrines_claimed[0]), float(stats.shrines_claimed[1]), "#5A7698"),
    ]

    width = 860
    row_h = 38
    top_pad = 16
    height = top_pad + len(rows) * row_h + 10
    center_x = width / 2.0
    label_half = 58.0
    max_bar_w = center_x - label_half - 72.0

    parts = [
        f'<svg viewBox="0 0 {width} {height}" '
        f'width="100%" role="img" aria-label="交锋数据对比柱状图">',
        f'<line x1="{center_x - label_half:.1f}" y1="{top_pad - 6}" '
        f'x2="{center_x - label_half:.1f}" y2="{height - 12}" stroke="#A8A094" stroke-width="1"/>',
        f'<line x1="{center_x + label_half:.1f}" y1="{top_pad - 6}" '
        f'x2="{center_x + label_half:.1f}" y2="{height - 12}" stroke="#A8A094" stroke-width="1"/>',
    ]

    for i, (label, v1, v2, accent) in enumerate(rows):
        y = top_pad + i * row_h
        cy = y + 18
        denom = max(v1, v2, 1.0)
        w1 = (v1 / denom) * max_bar_w
        w2 = (v2 / denom) * max_bar_w

        v1_txt = f"{v1:.0f}" if i == 0 else f"{int(round(v1))}"
        v2_txt = f"{v2:.0f}" if i == 0 else f"{int(round(v2))}"

        parts.append(
            f'<rect x="{center_x - label_half - max_bar_w:.1f}" y="{y + 6}" '
            f'width="{max_bar_w:.1f}" height="20" fill="#ECE5D9" rx="2"/>'
        )
        parts.append(
            f'<rect x="{center_x + label_half:.1f}" y="{y + 6}" '
            f'width="{max_bar_w:.1f}" height="20" fill="#ECE5D9" rx="2"/>'
        )
        if w1 > 0:
            parts.append(
                f'<rect x="{center_x - label_half - w1:.1f}" y="{y + 6}" '
                f'width="{w1:.1f}" height="20" fill="#244E7E" rx="2"/>'
            )
        if w2 > 0:
            parts.append(
                f'<rect x="{center_x + label_half:.1f}" y="{y + 6}" '
                f'width="{w2:.1f}" height="20" fill="#942A2A" rx="2"/>'
            )

        parts.append(
            f'<text x="{center_x - label_half - w1 - 8:.1f}" y="{cy + 2}" '
            f'text-anchor="end" font-size="13" font-weight="700" fill="#1C1C1E" '
            f'font-family="Microsoft YaHei, PingFang SC, sans-serif">{v1_txt}</text>'
        )
        parts.append(
            f'<text x="{center_x + label_half + w2 + 8:.1f}" y="{cy + 2}" '
            f'text-anchor="start" font-size="13" font-weight="700" fill="#1C1C1E" '
            f'font-family="Microsoft YaHei, PingFang SC, sans-serif">{v2_txt}</text>'
        )
        parts.append(
            f'<rect x="{center_x - 4:.1f}" y="{y + 10}" width="8" height="12" fill="{accent}" opacity="0.0"/>'
        )
        parts.append(
            f'<text x="{center_x:.1f}" y="{cy + 2}" text-anchor="middle" '
            f'font-size="12.5" font-weight="700" fill="{accent}" '
            f'font-family="Microsoft YaHei, PingFang SC, sans-serif">{html.escape(label)}</text>'
        )

    parts.append("</svg>")
    return "".join(parts)


def _normalize_probs(style_probs: Sequence[float]) -> Tuple[float, float, float, float]:
    vals = [max(0.0, float(p)) for p in list(style_probs)[:4]]
    while len(vals) < 4:
        vals.append(0.0)
    total = sum(vals)
    if total <= 1e-8:
        return (0.25, 0.25, 0.25, 0.25)
    return (vals[0] / total, vals[1] / total, vals[2] / total, vals[3] / total)


def _build_style_bars_svg(style_probs: Sequence[float], detected_style: str) -> str:
    probs = _normalize_probs(style_probs)
    colors = ["#1C1C1E", "#1D5FD6", "#D92B2B", "#E69B00"]
    width = 460
    row_h = 46
    height = 24 + len(STYLE_NAMES_CN) * row_h

    parts = [
        f'<svg viewBox="0 0 {width} {height}" '
        f'width="100%" role="img" aria-label="GRU 流派概率分布">',
    ]
    bar_x = 128
    bar_max = 250

    for i, name in enumerate(STYLE_NAMES_CN):
        p = probs[i]
        y = 14 + i * row_h
        is_top = name == detected_style
        text_color = colors[i] if is_top else "#1C1C1E"
        weight = "700" if is_top else "400"
        pct = f"{p * 100:.1f}%"

        parts.append(
            f'<text x="4" y="{y + 20}" font-size="13.5" font-weight="{weight}" '
            f'fill="{text_color}" font-family="Microsoft YaHei, PingFang SC, sans-serif">'
            f'{html.escape(name)}</text>'
        )
        parts.append(
            f'<rect x="{bar_x}" y="{y + 6}" width="{bar_max}" height="20" '
            f'fill="#ECE5D9" stroke="#DED7CB" stroke-width="1" rx="2"/>'
        )
        fill_w = max(2.0, bar_max * p)
        parts.append(
            f'<rect x="{bar_x}" y="{y + 6}" width="{fill_w:.1f}" height="20" '
            f'fill="{colors[i]}" opacity="{0.92 if is_top else 0.72}" rx="2"/>'
        )
        parts.append(
            f'<text x="{bar_x + bar_max + 12}" y="{y + 21}" font-size="13" '
            f'font-weight="{weight}" fill="{text_color}" '
            f'font-family="Microsoft YaHei, PingFang SC, sans-serif">{pct}</text>'
        )

    parts.append("</svg>")
    return "".join(parts)


def _build_style_radar_svg(style_probs: Sequence[float]) -> str:
    probs = _normalize_probs(style_probs)
    size = 240
    cx = cy = size / 2.0
    max_r = 74.0
    # Top, Right, Bottom, Left axes
    angles = [-math.pi / 2, 0.0, math.pi / 2, math.pi]
    short_labels = ["白刀流", "蓄力流", "振刀流", "骗振流"]

    parts = [
        f'<svg viewBox="0 0 {size} {size}" '
        f'width="220" height="220" role="img" aria-label="四维流派雷达图">',
    ]

    for ring in (0.33, 0.66, 1.0):
        pts = " ".join(
            f"{cx + math.cos(a) * max_r * ring:.1f},{cy + math.sin(a) * max_r * ring:.1f}"
            for a in angles
        )
        parts.append(
            f'<polygon points="{pts}" fill="none" stroke="#DED7CB" stroke-width="1"/>'
        )

    for a in angles:
        x2 = cx + math.cos(a) * max_r
        y2 = cy + math.sin(a) * max_r
        parts.append(
            f'<line x1="{cx:.1f}" y1="{cy:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="#A8A094" stroke-width="1" stroke-dasharray="3,3"/>'
        )

    data_pts = []
    for a, p in zip(angles, probs):
        r = max(8.0, min(1.0, p * 1.15) * max_r)
        data_pts.append((cx + math.cos(a) * r, cy + math.sin(a) * r))
    poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in data_pts)
    parts.append(
        f'<polygon points="{poly}" fill="rgba(217, 43, 43, 0.22)" '
        f'stroke="#D92B2B" stroke-width="2"/>'
    )
    for x, y in data_pts:
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.5" fill="#D92B2B"/>')

    label_offsets = [(0, -max_r - 14), (max_r + 12, 4), (0, max_r + 20), (-max_r - 12, 4)]
    anchors = ["middle", "start", "middle", "end"]
    for label, (dx, dy), anchor in zip(short_labels, label_offsets, anchors):
        parts.append(
            f'<text x="{cx + dx:.1f}" y="{cy + dy:.1f}" text-anchor="{anchor}" '
            f'font-size="11.5" font-weight="700" fill="#524E48" '
            f'font-family="Microsoft YaHei, PingFang SC, sans-serif">{label}</text>'
        )

    parts.append("</svg>")
    return "".join(parts)


def _build_key_moments_html(moments: Sequence[str]) -> str:
    if not moments:
        return '<p class="empty-note">本局暂无特殊高光记录，再战一局以留墨痕。</p>'
    items = "".join(f"<li>{html.escape(m)}</li>" for m in moments)
    return f'<ul class="timeline">{items}</ul>'
