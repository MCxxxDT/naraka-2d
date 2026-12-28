"""Asynchronous cloud LLM post-match coach with zero-dependency local Wuxia fallback."""

from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from blade_mind.coach.html_report import HTMLReportGenerator
from blade_mind.core.config import EXECUTION_SPEC, TICK_RATE
from blade_mind.core.types import CoachReview, MatchSummary

_DEFAULT_BASE_URL = "https://api.openai.com/v1"
_DEFAULT_MODEL = "gpt-4o-mini"
_DEFAULT_TIMEOUT = 8.0


class AsyncLLMCoach:
    """Non-blocking post-match martial-arts coach suitable for 60 FPS game loops.

    Calls an OpenAI-compatible cloud chat completion endpoint using Python's
    standard library ``urllib.request``. Automatically falls back to a rich,
    data-driven local Chinese Wuxia analyzer whenever no API key is configured,
    the network times out, or the returned JSON is invalid.
    """

    def __init__(
        self,
        timeout: float = _DEFAULT_TIMEOUT,
        report_dir: Union[str, Path] = "reports",
    ) -> None:
        self.timeout = float(timeout)
        self.report_dir = Path(report_dir)
        self._lock = threading.Lock()
        self._request_id: int = 0
        self._status: str = "idle"  # "idle" | "pending" | "ready"
        self._latest_review: Optional[CoachReview] = None
        self._thread: Optional[threading.Thread] = None

    def request_review(self, summary: MatchSummary, auto_export_html: bool = True) -> int:
        """Schedule an asynchronous review generation on a daemon thread.

        Returns immediately with a monotonically increasing ``request_id``.
        """
        with self._lock:
            self._request_id += 1
            req_id = self._request_id
            self._status = "pending"
            self._latest_review = None

        worker = threading.Thread(
            target=self._run_worker,
            args=(req_id, summary, auto_export_html),
            daemon=True,
            name=f"blade-mind-coach-{req_id}",
        )
        self._thread = worker
        worker.start()
        return req_id

    def poll_result(self) -> Optional[CoachReview]:
        """Thread-safe non-blocking poll returning the latest completed review."""
        with self._lock:
            return self._latest_review

    def get_status(self) -> str:
        """Return current coach state: ``'idle'``, ``'pending'``, or ``'ready'``."""
        with self._lock:
            return self._status

    def generate_sync(self, summary: MatchSummary, auto_export_html: bool = True) -> CoachReview:
        """Synchronously generate a review (and optionally export the HTML report)."""
        return self._build_review(summary, auto_export_html=auto_export_html)

    def _run_worker(self, req_id: int, summary: MatchSummary, auto_export_html: bool) -> None:
        review = self._build_review(summary, auto_export_html=auto_export_html)
        with self._lock:
            if req_id == self._request_id:
                self._latest_review = review
                self._status = "ready"

    def _build_review(self, summary: MatchSummary, auto_export_html: bool) -> CoachReview:
        start = time.perf_counter()
        review = self._try_cloud_llm(summary)
        if review is None:
            review = _build_local_review(summary)
        review.latency_ms = round((time.perf_counter() - start) * 1000.0, 2)

        if auto_export_html:
            try:
                review.report_path = HTMLReportGenerator.export(
                    summary,
                    review,
                    output_dir=self.report_dir,
                )
            except OSError:
                review.report_path = ""
        return review

    def _try_cloud_llm(self, summary: MatchSummary) -> Optional[CoachReview]:
        api_key = (
            os.environ.get("BLADE_MIND_LLM_API_KEY", "").strip()
            or os.environ.get("OPENAI_API_KEY", "").strip()
        )
        if not api_key:
            return None

        base_url = (
            os.environ.get("BLADE_MIND_LLM_BASE_URL", _DEFAULT_BASE_URL).strip()
            or _DEFAULT_BASE_URL
        ).rstrip("/")
        model = os.environ.get("BLADE_MIND_LLM_MODEL", _DEFAULT_MODEL).strip() or _DEFAULT_MODEL
        endpoint = f"{base_url}/chat/completions"

        payload_stats = _serialize_match_payload(summary)
        system_prompt = (
            "你是《永劫无间2D · BLADE-MIND》的武侠博弈教练。"
            "请根据真实的对局统计数据，用凝练典雅的武侠口吻给出复盘。"
            "必须严格输出合法 JSON 对象，字段如下："
            '{"title": "《论剑复盘 · 四字短题》", '
            '"wuxia_comment": "1到2句引用真实数据的武侠总评", '
            '"tactical_tips": ["具体建议1", "具体建议2", "具体建议3"], '
            '"highlight_tag": "4到8字徽章"}。'
            "禁止编造未出现在统计中的数字，tactical_tips 必须为 2 到 3 条字符串。"
        )

        body: Dict[str, Any] = {
            "model": model,
            "temperature": 0.6,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(payload_stats, ensure_ascii=False)},
            ],
        }

        req = urllib.request.Request(
            endpoint,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw_text = resp.read().decode("utf-8", errors="replace")
            return _parse_llm_response(raw_text)
        except (
            urllib.error.URLError,
            urllib.error.HTTPError,
            TimeoutError,
            OSError,
            json.JSONDecodeError,
            ValueError,
            KeyError,
            TypeError,
        ):
            return None


def _serialize_match_payload(summary: MatchSummary) -> Dict[str, Any]:
    s = summary.stats
    return {
        "ai_mode_name": summary.ai_mode_name,
        "ai_delay_ms": summary.ai_delay_ms,
        "dda_enabled": summary.dda_enabled,
        "dda_level": round(summary.dda_level, 2),
        "detected_style": summary.detected_style,
        "style_probs": [round(float(p), 3) for p in summary.style_probs],
        "winner_id": s.winner_id,
        "scores_p1_vs_p2": list(s.scores),
        "rounds_played": s.rounds_played,
        "duration_sec": round(s.total_ticks / float(TICK_RATE), 1),
        "damage_dealt_p1_vs_p2": [round(s.damage_dealt[0], 1), round(s.damage_dealt[1], 1)],
        "white_hits": list(s.white_hits),
        "blue_hits": list(s.blue_hits),
        "parry_attempts": list(s.parry_attempts),
        "parry_successes": list(s.parry_successes),
        "parry_whiffs": list(s.parry_whiffs),
        "execution_hits": list(s.execution_hits),
        "clashes": s.clashes,
        "dodges": list(s.dodges),
        "feint_cancels": list(s.feint_cancels),
        "feint_baits": list(s.feint_baits),
        "grapple_enemy_hits": list(s.grapple_enemy_hits),
        "grapple_pillar_pulls": list(s.grapple_pillar_pulls),
        "break_f_uses": list(s.break_f_uses),
        "ult_v_uses": list(s.ult_v_uses),
        "heals_completed": list(s.heals_completed),
        "floor_transitions": list(s.floor_transitions),
        "aegis_breaks": list(s.aegis_breaks),
        "shrines_claimed": list(s.shrines_claimed),
        "key_moments": s.key_moments[:6],
    }


def _parse_llm_response(raw_text: str) -> Optional[CoachReview]:
    envelope = json.loads(raw_text)
    content = envelope["choices"][0]["message"]["content"]
    if not isinstance(content, str):
        return None

    cleaned = content.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1)

    data = json.loads(cleaned)
    if not isinstance(data, dict):
        return None

    title = str(data.get("title", "")).strip()
    comment = str(data.get("wuxia_comment", "")).strip()
    highlight = str(data.get("highlight_tag", "")).strip()
    raw_tips = data.get("tactical_tips")

    if not title or not comment or not highlight or not isinstance(raw_tips, list):
        return None

    tips = [str(t).strip() for t in raw_tips if str(t).strip()][:3]
    if len(tips) < 2:
        return None

    return CoachReview(
        source="cloud_llm",
        title=title,
        wuxia_comment=comment,
        tactical_tips=tips,
        highlight_tag=highlight,
    )


def _detect_opponent_kind(summary: MatchSummary) -> str:
    mode_lower = summary.ai_mode_name.lower()
    has_zero_ms = bool(re.search(r"(?<![0-9])0\s*ms", mode_lower))
    if summary.ai_delay_ms <= 0 or "作弊" in summary.ai_mode_name or "cheat" in mode_lower or has_zero_ms:
        return "cheat_0ms"
    if "fsm" in mode_lower or "规则" in summary.ai_mode_name or "木人" in summary.ai_mode_name:
        return "fsm"
    if "公平深度" in summary.ai_mode_name or "ppo" in mode_lower:
        return "fair_200ms"
    if "征神" in summary.ai_mode_name or "首领" in summary.ai_mode_name:
        return "showdown_boss"
    if "道场" in summary.ai_mode_name:
        return "dojo"
    return "fsm"


def _build_local_review(summary: MatchSummary) -> CoachReview:
    s = summary.stats
    p1_dmg, p2_dmg = s.damage_dealt[0], s.damage_dealt[1]
    p1_white, p1_blue = s.white_hits[0], s.blue_hits[0]
    p1_parry_att, p1_parry_ok, p1_parry_whiff = (
        s.parry_attempts[0],
        s.parry_successes[0],
        s.parry_whiffs[0],
    )
    p1_exec = s.execution_hits[0]
    p1_feint_cancel, p1_feint_bait = s.feint_cancels[0], s.feint_baits[0]
    p1_grap_enemy, p1_grap_pillar = s.grapple_enemy_hits[0], s.grapple_pillar_pulls[0]
    p1_break, p1_ult = s.break_f_uses[0], s.ult_v_uses[0]

    total_hits = p1_white + p1_blue
    parry_acc = (p1_parry_ok / p1_parry_att) if p1_parry_att > 0 else 0.0
    white_ratio = (p1_white / total_hits) if total_hits > 0 else 0.0
    opp_kind = _detect_opponent_kind(summary)
    won = s.winner_id == 0
    lost = s.winner_id == 1

    # 1. Select title & highlight tag grounded in dominant match signature
    if p1_feint_bait >= 2:
        title = "《论剑复盘 · 虚实幻影》"
        highlight_tag = f"骗振大师 · {p1_feint_bait}次"
    elif p1_parry_ok >= 2 and parry_acc >= 0.5:
        title = "《论剑复盘 · 金石破蓝》"
        highlight_tag = f"金石振刀 · {p1_parry_ok}/{p1_parry_att}"
    elif opp_kind == "cheat_0ms" and lost:
        title = "《论剑复盘 · 破妄试炼》"
        highlight_tag = "0ms 读帧试炼"
    elif p1_parry_whiff >= 3 and parry_acc < 0.35:
        title = "《论剑复盘 · 振刀戒躁》"
        highlight_tag = f"空振偏多 · {p1_parry_whiff}次"
    elif won and p1_ult >= 1 and p1_dmg >= p2_dmg:
        title = "《论剑复盘 · 烈焰逆转》"
        highlight_tag = f"觉醒破局 · {p1_ult}次"
    elif won:
        title = "《论剑复盘 · 锋芒独绝》"
        highlight_tag = f"白刃破军 · {p1_dmg:.0f}伤"
    elif lost:
        title = "《论剑复盘 · 韬光再战》"
        highlight_tag = f"败中悟道 · {s.scores[0]}:{s.scores[1]}"
    else:
        title = "《论剑复盘 · 双刃和鸣》"
        highlight_tag = f"势均力敌 · {s.clashes}拼刀"

    # 2. Craft classical Wuxia critique citing exact numbers
    opp_phrase = {
        "cheat_0ms": "面对 0ms 读帧作弊之敌",
        "fair_200ms": f"与 {summary.ai_delay_ms}ms 公平深度 AI 过招",
        "showdown_boss": f"迎战「{summary.ai_mode_name}」（{summary.ai_delay_ms}ms 延迟）",
        "dojo": "在武道道场演练",
        "fsm": f"与传统规则 FSM（{summary.ai_delay_ms}ms 延迟）交锋",
    }[opp_kind]

    if won:
        outcome_clause = (
            f"少侠{opp_phrase}，以 {s.scores[0]}:{s.scores[1]} 夺魁，"
            f"倾泻 {p1_dmg:.0f} 点伤害（白刀 {p1_white} / 蓝蓄 {p1_blue}）。"
        )
    elif lost:
        outcome_clause = (
            f"少侠{opp_phrase}，暂以 {s.scores[0]}:{s.scores[1]} 惜败，"
            f"打出 {p1_dmg:.0f} 点伤害却受创 {p2_dmg:.0f} 点。"
        )
    else:
        outcome_clause = (
            f"少侠{opp_phrase}战成 {s.scores[0]}:{s.scores[1]}，"
            f"双方共拼刀 {s.clashes} 次，伤害 {p1_dmg:.0f} 对 {p2_dmg:.0f}。"
        )

    if p1_feint_bait >= 1:
        style_clause = (
            f"期间以「{summary.detected_style}」施展蓄转闪 {p1_feint_cancel} 次，"
            f"成功诱骗红振 {p1_feint_bait} 次，颇具虚实莫测之韵。"
        )
    elif p1_parry_ok >= 1:
        style_clause = (
            f"此战振刀 {p1_parry_att} 次中 {p1_parry_ok} 次"
            f"（命中率 {parry_acc * 100:.0f}%），接处决斩 {p1_exec} 次，气韵凌厉。"
        )
    elif p1_parry_whiff >= 2:
        style_clause = (
            f"然起手红振 {p1_parry_att} 次空振 {p1_parry_whiff} 次，"
            f"露绽偏多，反令对手借白刃乘虚而入。"
        )
    else:
        src_lbl = "GRU 在线识别" if getattr(summary, "style_source", "gru") == "gru" else "离线行为统计"
        style_clause = (
            f"{src_lbl}判少侠偏向「{summary.detected_style}」，"
            f"全场有效交锋 {s.total_ticks / float(TICK_RATE):.1f} 秒，招式尚有打磨空间。"
        )

    wuxia_comment = f"{outcome_clause}{style_clause}"

    # 3. Build 3 prioritized, data-grounded tactical tips
    scored_tips: List[Tuple[int, str]] = []

    if opp_kind == "cheat_0ms":
        scored_tips.append(
            (
                100,
                f"对手为 0ms 作弊读指令 AI，蓝蓄释放极易被瞬振；本局蓝蓄命中仅 {p1_blue} 次，"
                "建议多用白刀三连（1-2 段取消接闪）压制其红振空隙，或切回「200ms 公平 AI」体验真实博弈。",
            )
        )

    if p1_parry_whiff >= 2 and (p1_parry_att >= 3 and parry_acc < 0.45):
        scored_tips.append(
            (
                95,
                f"振刀空振偏高（{p1_parry_ok}/{p1_parry_att}，空振 {p1_parry_whiff} 次）："
                "未见对方蓝光蓄力至一段阈值前切忌盲目按振，防被白刀反打。",
            )
        )
    elif p1_parry_ok >= 2 and p1_exec < p1_parry_ok:
        scored_tips.append(
            (
                82,
                f"振刀手感极佳（成功 {p1_parry_ok} 次），但处决仅落实 {p1_exec} 次："
                f"振中瞬间切记衔接左/右键触发突进处决斩，把 {int(EXECUTION_SPEC.damage)} 伤爆发吃满。",
            )
        )
    elif p1_parry_ok >= 2 and p1_exec >= p1_parry_ok:
        scored_tips.append(
            (
                75,
                f"金石振刀与处决衔接流畅（{p1_parry_ok} 振 {p1_exec} 处决）："
                "下局可在振中后视情况留怒气，把 V 觉醒留作逆风拆火底牌。",
            )
        )

    if p1_feint_bait >= 2:
        scored_tips.append(
            (
                88,
                f"蓄转闪骗振已成杀招（取消 {p1_feint_cancel} 次、骗振 {p1_feint_bait} 次）："
                "在对手被骗出红振后的 20 帧硬直内，立刻跟进白刀起手打满连段。",
            )
        )
    elif p1_feint_cancel == 0 and p1_blue >= 1:
        scored_tips.append(
            (
                80,
                f"本局蓄力直放蓝刀命中 {p1_blue} 次但蓄转闪为 0 次："
                "面对高阶 AI 时可在蓝蓄 0.4s 左右按 Shift 闪避取消，诱导对方空振。",
            )
        )

    if total_hits >= 3 and white_ratio >= 0.78:
        scored_tips.append(
            (
                76,
                f"白刀占比高达 {white_ratio * 100:.0f}%（白 {p1_white} / 蓝 {p1_blue}）："
                "纯白刀易被对方蓝蓄霸体硬吃，适时穿插 1.0 段蓝刀可逼出对方防守心态。",
            )
        )
    elif total_hits >= 3 and white_ratio <= 0.25:
        scored_tips.append(
            (
                78,
                f"蓝蓄出手占比极高（蓝 {p1_blue} / 白 {p1_white}）："
                "节奏过于单一容易被抓振刀，建议用白刀平 A 起手试探并衔接蓄转闪。",
            )
        )

    if p1_grap_enemy + p1_grap_pillar == 0:
        scored_tips.append(
            (
                70,
                "整场未使用飞索（Q）：中远距离可钩敌抢先手，残血或被压墙角时也可钩石柱快速拉扯。",
            )
        )
    elif p1_grap_pillar == 0 and p1_grap_enemy >= 1:
        scored_tips.append(
            (
                62,
                f"飞索追击得心应手（钩敌 {p1_grap_enemy} 次），但未借石柱脱身（0 次）："
                "被逼至劣势或体力告急时，可善用石柱飞索重置距离。",
            )
        )
    else:
        scored_tips.append(
            (
                60,
                f"飞索调度灵动（钩敌 {p1_grap_enemy} 次 / 借柱 {p1_grap_pillar} 次）："
                "继续保持立体拉扯，避免在开阔地带与对手硬拼体力。",
            )
        )

    if p1_break == 0 and p2_dmg >= 400:
        scored_tips.append(
            (
                74,
                f"本局承受 {p2_dmg:.0f} 点伤害却未触发受击拆火（F）："
                "在白刀连段受击硬直中可果断按 F 震开对手，止损并重夺先手。",
            )
        )
    elif p1_ult >= 1:
        scored_tips.append(
            (
                68,
                f"觉醒（V）开启 {p1_ult} 次已打出威慑：觉醒期间移速与伤害显著提升，"
                "宜主动逼迫对手进入蓝/白猜拳节奏。",
            )
        )

    scored_tips.sort(key=lambda item: item[0], reverse=True)
    tips = [tip for _, tip in scored_tips[:3]]
    if len(tips) < 2:
        tips.append("多利用 1.0/2.0 段蓄力节奏变化与红振心理博弈，观察对手起手习惯。")

    return CoachReview(
        source="local_template",
        title=title,
        wuxia_comment=wuxia_comment,
        tactical_tips=tips,
        highlight_tag=highlight_tag,
    )
