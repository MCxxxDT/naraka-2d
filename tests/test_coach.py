"""Unit tests for AsyncLLMCoach and HTMLReportGenerator."""

from __future__ import annotations

import json
import time
import urllib.error
from pathlib import Path
from unittest.mock import patch

import pytest

from blade_mind.coach import AsyncLLMCoach, HTMLReportGenerator
from blade_mind.core.types import MatchSummary, RoundStats


def _make_high_parry_win() -> MatchSummary:
    stats = RoundStats(
        rounds_played=2,
        scores=[2, 0],
        winner_id=0,
        total_ticks=2400,
        damage_dealt=[2000.0, 920.0],
        white_hits=[8, 6],
        blue_hits=[4, 1],
        parry_attempts=[4, 3],
        parry_successes=[3, 0],
        parry_whiffs=[1, 3],
        execution_hits=[3, 0],
        clashes=2,
        dodges=[6, 5],
        feint_cancels=[2, 1],
        feint_baits=[1, 0],
        grapple_enemy_hits=[2, 1],
        grapple_pillar_pulls=[1, 0],
        break_f_uses=[1, 1],
        ult_v_uses=[1, 0],
        key_moments=[
            "第 1 局 12.4s：少侠金石振刀，缴械对手！",
            "第 1 局 13.0s：少侠接突进处决斩，暴扣 240 伤！",
            "第 2 局 28.5s：少侠觉醒 V 逆转收官！",
        ],
    )
    return MatchSummary(
        ai_mode_name="200ms 公平深度 AI",
        ai_delay_ms=200,
        dda_enabled=True,
        dda_level=0.65,
        detected_style="龟缩振刀流",
        style_probs=(0.18, 0.12, 0.52, 0.18),
        stats=stats,
        is_match_final=True,
        timestamp="2026-12-26_22-15-00",
    )


def _make_whiff_parry_loss_vs_cheat() -> MatchSummary:
    stats = RoundStats(
        rounds_played=2,
        scores=[0, 2],
        winner_id=1,
        total_ticks=1950,
        damage_dealt=[640.0, 2000.0],
        white_hits=[4, 10],
        blue_hits=[0, 3],
        parry_attempts=[6, 2],
        parry_successes=[0, 2],
        parry_whiffs=[6, 0],
        execution_hits=[0, 2],
        clashes=1,
        dodges=[4, 7],
        feint_cancels=[0, 0],
        feint_baits=[0, 0],
        grapple_enemy_hits=[0, 2],
        grapple_pillar_pulls=[0, 0],
        break_f_uses=[0, 0],
        ult_v_uses=[0, 1],
        key_moments=[
            "第 1 局 09.2s：0ms 作弊 AI 瞬振少侠蓝蓄！",
            "第 2 局 15.8s：少侠空振露绽，惨遭三连白刀终结。",
        ],
    )
    return MatchSummary(
        ai_mode_name="0ms 作弊基线 AI",
        ai_delay_ms=0,
        dda_enabled=False,
        dda_level=1.0,
        detected_style="蓄力赌狗流",
        style_probs=(0.20, 0.56, 0.19, 0.05),
        stats=stats,
        is_match_final=True,
        timestamp="2026-12-26_22-16-00",
    )


def _make_feint_master_duel() -> MatchSummary:
    stats = RoundStats(
        rounds_played=3,
        scores=[2, 1],
        winner_id=0,
        total_ticks=4100,
        damage_dealt=[2650.0, 2180.0],
        white_hits=[16, 12],
        blue_hits=[5, 6],
        parry_attempts=[3, 7],
        parry_successes=[1, 1],
        parry_whiffs=[2, 6],
        execution_hits=[1, 1],
        clashes=5,
        dodges=[14, 9],
        feint_cancels=[8, 1],
        feint_baits=[4, 0],
        grapple_enemy_hits=[3, 2],
        grapple_pillar_pulls=[2, 1],
        break_f_uses=[2, 1],
        ult_v_uses=[1, 1],
        key_moments=[
            "第 2 局 18.0s：少侠蓄转闪骗振成功！",
            "第 3 局 36.2s：双刃连拼五刀，少侠险胜夺魁！",
        ],
    )
    return MatchSummary(
        ai_mode_name="200ms 公平深度 AI",
        ai_delay_ms=200,
        dda_enabled=True,
        dda_level=0.80,
        detected_style="蓄转闪骗振流",
        style_probs=(0.14, 0.11, 0.10, 0.65),
        stats=stats,
        is_match_final=True,
        timestamp="2026-12-26_22-17-00",
    )


def test_local_fallback_distinct_and_data_grounded(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.delenv("BLADE_MIND_LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    coach = AsyncLLMCoach(report_dir=tmp_path)
    r_parry = coach.generate_sync(_make_high_parry_win(), auto_export_html=False)
    r_cheat = coach.generate_sync(_make_whiff_parry_loss_vs_cheat(), auto_export_html=False)
    r_feint = coach.generate_sync(_make_feint_master_duel(), auto_export_html=False)

    for r in (r_parry, r_cheat, r_feint):
        assert r.source == "local_template"
        assert r.title
        assert r.wuxia_comment
        assert r.highlight_tag
        assert 2 <= len(r.tactical_tips) <= 3

    # Distinct titles reflecting actual combat signatures
    assert len({r_parry.title, r_cheat.title, r_feint.title}) == 3

    # Exact grounded numbers appear in each review
    parry_blob = r_parry.title + r_parry.wuxia_comment + " ".join(r_parry.tactical_tips)
    assert "3" in parry_blob and "2000" in parry_blob
    assert "金石" in r_parry.title or "振刀" in r_parry.highlight_tag

    cheat_blob = r_cheat.title + r_cheat.wuxia_comment + " ".join(r_cheat.tactical_tips)
    assert "0ms" in cheat_blob
    assert "空振" in cheat_blob or "6" in cheat_blob

    feint_blob = r_feint.title + r_feint.wuxia_comment + " ".join(r_feint.tactical_tips)
    assert "蓄转闪" in feint_blob or "骗振" in feint_blob
    assert "4" in feint_blob and "8" in feint_blob


def test_async_request_non_blocking_and_exports_html(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.delenv("BLADE_MIND_LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    coach = AsyncLLMCoach(report_dir=tmp_path)
    assert coach.get_status() == "idle"
    assert coach.poll_result() is None

    summary = _make_high_parry_win()
    t0 = time.perf_counter()
    req_id = coach.request_review(summary, auto_export_html=True)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    assert req_id == 1
    assert elapsed_ms < 20.0, f"request_review took {elapsed_ms:.2f}ms (expected < 20ms)"

    review = None
    deadline = time.time() + 3.0
    while time.time() < deadline:
        review = coach.poll_result()
        if review is not None:
            break
        time.sleep(0.01)

    assert review is not None
    assert coach.get_status() == "ready"
    assert review.report_path
    report_file = Path(review.report_path)
    assert report_file.exists()
    assert report_file.parent == tmp_path.resolve()


class _FakeHTTPResponse:
    def __init__(self, body: str) -> None:
        self._bytes = body.encode("utf-8")

    def read(self) -> bytes:
        return self._bytes

    def __enter__(self) -> "_FakeHTTPResponse":
        return self

    def __exit__(self, *args) -> None:
        return None


def test_cloud_llm_timeout_and_bad_json_graceful_fallback(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("BLADE_MIND_LLM_API_KEY", "test-key-123")
    monkeypatch.setenv("BLADE_MIND_LLM_BASE_URL", "https://example.invalid/v1")
    coach = AsyncLLMCoach(timeout=0.5, report_dir=tmp_path)
    summary = _make_feint_master_duel()

    # 1. Timeout / network failure falls back cleanly
    with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("timed out")):
        r_timeout = coach.generate_sync(summary, auto_export_html=False)
    assert r_timeout.source == "local_template"
    assert 2 <= len(r_timeout.tactical_tips) <= 3

    # 2. Malformed JSON in LLM content falls back cleanly
    bad_envelope = json.dumps({"choices": [{"message": {"content": "NOT_VALID_JSON{{{"}}]})
    with patch("urllib.request.urlopen", return_value=_FakeHTTPResponse(bad_envelope)):
        r_bad = coach.generate_sync(summary, auto_export_html=False)
    assert r_bad.source == "local_template"
    assert 2 <= len(r_bad.tactical_tips) <= 3

    # 3. Valid cloud JSON response is accepted and tagged cloud_llm
    good_payload = {
        "title": "《论剑复盘 · 云端指点》",
        "wuxia_comment": "少侠蓄转闪四次骗振成功，虚实之间尽显宗师风范。",
        "tactical_tips": [
            "继续保持骗振 4 次的高效节奏。",
            "拼刀 5 次后注意体力控制。",
        ],
        "highlight_tag": "云端宗师评",
    }
    good_envelope = json.dumps(
        {"choices": [{"message": {"content": json.dumps(good_payload, ensure_ascii=False)}}]}
    )
    with patch("urllib.request.urlopen", return_value=_FakeHTTPResponse(good_envelope)):
        r_ok = coach.generate_sync(summary, auto_export_html=False)
    assert r_ok.source == "cloud_llm"
    assert r_ok.title == "《论剑复盘 · 云端指点》"
    assert r_ok.highlight_tag == "云端宗师评"


def test_html_report_offline_svg_and_content(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.delenv("BLADE_MIND_LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    summary = _make_high_parry_win()
    coach = AsyncLLMCoach(report_dir=tmp_path)
    review = coach.generate_sync(summary, auto_export_html=False)

    path_str = HTMLReportGenerator.export(summary, review, output_dir=tmp_path)
    html_text = Path(path_str).read_text(encoding="utf-8")

    # Zero external CDN dependencies
    assert "http://" not in html_text
    assert "https://" not in html_text

    # Xuan-paper palette tokens
    assert "#F4EFE6" in html_text
    assert "#1C1C1E" in html_text
    assert "#D92B2B" in html_text

    # Inline SVG charts (comparison + GRU bar + GRU radar)
    assert html_text.count("<svg ") >= 3

    # Chinese match stats, delay badge, moments, and coach review text
    assert "少侠胜出" in html_text
    assert "200ms 公平延迟" in html_text
    assert "龟缩振刀流" in html_text
    assert "金石振刀，缴械对手" in html_text
    assert review.title in html_text
    assert review.wuxia_comment in html_text
    assert "本地武侠复盘引擎" in html_text


def test_local_review_execution_damage_matches_config() -> None:
    from blade_mind.core.config import EXECUTION_SPEC

    stats = RoundStats(
        rounds_played=2,
        scores=[2, 0],
        winner_id=0,
        parry_attempts=[2, 0],
        parry_successes=[2, 0],
        execution_hits=[0, 0],
    )
    summary = MatchSummary(
        ai_mode_name="200ms 公平深度 AI (PPO+GRU)",
        ai_delay_ms=200,
        dda_enabled=True,
        dda_level=0.5,
        detected_style="龟缩振刀流",
        style_probs=(0.1, 0.1, 0.7, 0.1),
        stats=stats,
    )
    review = AsyncLLMCoach().generate_sync(summary, auto_export_html=False)
    exec_tips = [t for t in review.tactical_tips if "处决" in t]
    assert exec_tips
    assert f"{int(EXECUTION_SPEC.damage)} 伤" in exec_tips[0]
    assert "240 伤" not in exec_tips[0]
