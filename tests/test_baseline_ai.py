"""Unit tests for RuleFSMAgent (6 presets), Cheat0msAgent, and DDAController."""

from __future__ import annotations

import pytest

from blade_mind.ai.cheat_agent import AUTO_PARRY_RANGE_PX, Cheat0msAgent
from blade_mind.ai.dda_controller import DDAController, MAX_NOVICE_DELAY_TICKS
from blade_mind.ai.fsm_agent import RuleFSMAgent
from blade_mind.core.config import (
    CHARGE_TIER1_TICKS,
    CHEAT_DELAY_TICKS,
    FAIR_DELAY_TICKS,
    PILLAR_POSITIONS,
    PILLAR_RADIUS,
)
from blade_mind.core.features import compute_action_masks
from blade_mind.core.types import (
    ArenaSnapshot,
    CombatAction,
    CombatEvent,
    EventType,
    FighterSnapshot,
    FighterState,
)


def _make_fighter(
    fid: int,
    x: float = 400.0,
    y: float = 360.0,
    facing: float = 0.0,
    hp: float = 1000.0,
    stamina: float = 100.0,
    rage: float = 0.0,
    state: FighterState = FighterState.IDLE,
    state_tick: int = 0,
    state_duration: int = 0,
    charge_ticks: int = 0,
    charge_tier: int = 0,
    grapple_cd: int = 0,
    break_cd: int = 0,
    can_execute_ticks: int = 0,
    parry_active: bool = False,
    parry_recovery: bool = False,
) -> FighterSnapshot:
    return FighterSnapshot(
        fighter_id=fid,
        x=x,
        y=y,
        vx=0.0,
        vy=0.0,
        facing=facing,
        hp=hp,
        max_hp=1000.0,
        stamina=stamina,
        max_stamina=100.0,
        rage=rage,
        max_rage=100.0,
        state=state,
        state_tick=state_tick,
        state_duration=state_duration,
        charge_ticks=charge_ticks,
        charge_tier=charge_tier,
        combo_step=0,
        grapple_cd=grapple_cd,
        break_cd=break_cd,
        awakened_ticks=0,
        hitstun_ticks=0,
        disarm_ticks=0,
        can_execute_ticks=can_execute_ticks,
        iframe_ticks=0,
        parry_active=parry_active,
        parry_recovery=parry_recovery,
        blue_armor=charge_ticks >= 12,
        has_hit_current_swing=False,
    )


def _make_arena(f0: FighterSnapshot, f1: FighterSnapshot, tick: int = 0) -> ArenaSnapshot:
    pillars = tuple((px, py, PILLAR_RADIUS) for px, py in PILLAR_POSITIONS)
    return ArenaSnapshot(
        tick=tick,
        round_index=1,
        scores=(0, 0),
        time_left_ticks=3600,
        hitstop_ticks=0,
        fighters=(f0, f1),
        pillars=pillars,
    )


class TestRuleFSMAgent:
    @pytest.mark.parametrize(
        "style",
        ["balanced", "white_rush", "blue_gamble", "parry_turtle", "feint_master", "novice"],
    )
    def test_all_presets_legal_and_telemetry(self, style: str) -> None:
        agent = RuleFSMAgent(style=style, seed=42)
        assert agent.delay_ticks == FAIR_DELAY_TICKS
        f0 = _make_fighter(0, x=400.0, y=360.0)
        f1 = _make_fighter(1, x=520.0, y=360.0)
        arena = _make_arena(f0, f1)

        for t in range(30):
            cmd = agent.act(f0, f1, arena)
            move_mask, combat_mask = compute_action_masks(f0, f1)
            assert move_mask[int(cmd.move_dir)], f"{style} illegal move {cmd.move_dir} at tick {t}"
            assert combat_mask[int(cmd.combat)], f"{style} illegal combat {cmd.combat} at tick {t}"

        probs = agent.get_action_probs()
        assert len(probs) >= 1 and len(probs) <= 3
        for label, p in probs:
            assert isinstance(label, str) and len(label) > 0
            assert 0.0 <= p <= 1.0

    def test_executes_disarmed_target(self) -> None:
        agent = RuleFSMAgent(style="balanced", seed=1)
        f0 = _make_fighter(0, x=400.0, y=360.0, can_execute_ticks=40)
        f1 = _make_fighter(1, x=540.0, y=360.0, state=FighterState.DISARMED)
        cmd = agent.act(f0, f1, _make_arena(f0, f1))
        assert cmd.combat == CombatAction.WHITE_ATTACK

    def test_hitstun_break_f_when_low_hp(self) -> None:
        agent = RuleFSMAgent(style="balanced", seed=7)
        f0 = _make_fighter(0, x=400.0, y=360.0, hp=250.0, state=FighterState.HITSTUN, break_cd=0)
        f1 = _make_fighter(1, x=460.0, y=360.0)
        arena = _make_arena(f0, f1)
        breaks = sum(
            agent.act(f0, f1, arena).combat == CombatAction.BREAK_F for _ in range(60)
        )
        assert breaks > 0

    def test_ultimate_v_when_full_rage(self) -> None:
        agent = RuleFSMAgent(style="balanced", seed=3)
        f0 = _make_fighter(0, x=400.0, y=360.0, hp=500.0, rage=100.0)
        f1 = _make_fighter(1, x=500.0, y=360.0)
        cmd = agent.act(f0, f1, _make_arena(f0, f1))
        assert cmd.combat == CombatAction.ULTIMATE_V

    def test_four_styles_have_distinct_signatures(self) -> None:
        counts = {}
        for style in ("white_rush", "blue_gamble", "parry_turtle", "feint_master"):
            agent = RuleFSMAgent(style=style, seed=123)
            c = {"white": 0, "charge": 0, "parry": 0, "feint_dodge": 0}
            f0 = _make_fighter(0, x=400.0, y=360.0, hp=800.0)
            f1_neutral = _make_fighter(1, x=505.0, y=360.0, state=FighterState.IDLE)
            f1_blue = _make_fighter(1, x=540.0, y=360.0, state=FighterState.BLUE_RELEASE_1, state_duration=39)
            f0_charge = _make_fighter(
                0, x=400.0, y=360.0, state=FighterState.CHARGING, charge_ticks=22
            )
            f1_parry = _make_fighter(1, x=520.0, y=360.0, state=FighterState.PARRY, parry_active=True)

            for _ in range(180):
                agent.reset()
                cmd_n = agent.act(f0, f1_neutral, _make_arena(f0, f1_neutral))
                if cmd_n.combat == CombatAction.WHITE_ATTACK:
                    c["white"] += 1
                elif cmd_n.combat == CombatAction.HOLD_CHARGE:
                    c["charge"] += 1

                agent.reset()
                cmd_b = agent.act(f0, f1_blue, _make_arena(f0, f1_blue))
                if cmd_b.combat == CombatAction.PARRY:
                    c["parry"] += 1

                agent.reset()
                cmd_c = agent.act(f0_charge, f1_parry, _make_arena(f0_charge, f1_parry))
                if cmd_c.combat == CombatAction.DODGE:
                    c["feint_dodge"] += 1
            counts[style] = c

        assert counts["white_rush"]["white"] > counts["parry_turtle"]["white"]
        assert counts["blue_gamble"]["charge"] > counts["white_rush"]["charge"]
        assert counts["parry_turtle"]["parry"] > counts["white_rush"]["parry"]
        assert counts["feint_master"]["feint_dodge"] > counts["blue_gamble"]["feint_dodge"]


class TestCheat0msAgent:
    def test_metadata_and_delay(self) -> None:
        agent = Cheat0msAgent()
        assert agent.delay_ticks == CHEAT_DELAY_TICKS == 0
        assert agent.get_dda_info() == (1.0, "作弊锁帧", 0)

    def test_never_parries_during_charging(self) -> None:
        agent = Cheat0msAgent()
        f0 = _make_fighter(0, x=400.0, y=360.0)
        for ct in (1, 12, 24, 54, 70):
            f1 = _make_fighter(
                1,
                x=520.0,
                y=360.0,
                state=FighterState.CHARGING,
                charge_ticks=ct,
                charge_tier=2 if ct >= 54 else (1 if ct >= 24 else 0),
            )
            cmd = agent.act(f0, f1, _make_arena(f0, f1))
            assert cmd.combat != CombatAction.PARRY, f"Cheat AI got baited at charge_ticks={ct}!"

    @pytest.mark.parametrize("release_state", [FighterState.BLUE_RELEASE_1, FighterState.BLUE_RELEASE_2])
    def test_auto_parries_on_tick_0_within_range(self, release_state: FighterState) -> None:
        agent = Cheat0msAgent()
        f0 = _make_fighter(0, x=400.0, y=360.0)
        # Prime ACTION_REPEAT cache with a neutral action first
        neutral_f1 = _make_fighter(1, x=550.0, y=360.0, state=FighterState.IDLE)
        agent.act(f0, neutral_f1, _make_arena(f0, neutral_f1))

        # Now tick-0 of BLUE_RELEASE at 200 px (<= 215 px) must bypass ACTION_REPEAT!
        release_f1 = _make_fighter(
            1, x=400.0 + 200.0, y=360.0, state=release_state, state_tick=0, state_duration=40
        )
        cmd = agent.act(f0, release_f1, _make_arena(f0, release_f1))
        assert cmd.combat == CombatAction.PARRY
        assert agent.get_action_probs()[0][0] == "0ms 读指令必振"

    def test_does_not_parry_out_of_range(self) -> None:
        agent = Cheat0msAgent()
        f0 = _make_fighter(0, x=400.0, y=360.0)
        far_f1 = _make_fighter(
            1,
            x=400.0 + AUTO_PARRY_RANGE_PX + 40.0,
            y=360.0,
            state=FighterState.BLUE_RELEASE_1,
            state_tick=0,
        )
        cmd = agent.act(f0, far_f1, _make_arena(f0, far_f1))
        assert cmd.combat != CombatAction.PARRY

    def test_instant_execution_on_disarmed(self) -> None:
        agent = Cheat0msAgent()
        f0 = _make_fighter(0, x=400.0, y=360.0, can_execute_ticks=30)
        f1 = _make_fighter(1, x=560.0, y=360.0, state=FighterState.DISARMED)
        cmd = agent.act(f0, f1, _make_arena(f0, f1))
        assert cmd.combat == CombatAction.WHITE_ATTACK


class TestDDAController:
    def test_neutral_start_and_disabled_defaults(self) -> None:
        dda = DDAController(enabled=True)
        assert dda.dda_level == pytest.approx(0.50)
        assert dda.effective_delay_ticks == FAIR_DELAY_TICKS
        assert dda.feed_blue_prob == pytest.approx(0.0)
        assert dda.get_label() == "均衡对弈"

        # Disable (F4 toggle) returns exact neutral defaults
        dda.enabled = False
        dda._dda_level = 0.12
        assert dda.dda_level == pytest.approx(0.50)
        assert dda.effective_delay_ticks == FAIR_DELAY_TICKS
        assert dda.policy_temperature == pytest.approx(0.85)
        assert dda.feed_blue_prob == pytest.approx(0.0)
        assert dda.style_counter_strength == pytest.approx(0.60)
        assert dda.get_label() == "均衡对弈"

    def test_novice_struggle_relaxes_delay_and_feeds_blue(self) -> None:
        dda = DDAController(enabled=True)
        ai_full = _make_fighter(1, hp=1000.0, state=FighterState.BLUE_RELEASE_1)
        for _ in range(18):
            opp_low = _make_fighter(0, hp=150.0, state=FighterState.HITSTUN)
            dda.record_events(
                [CombatEvent(tick=1, event_type=EventType.BLUE_HIT, actor_id=1, target_id=0, value=175.0)],
                opp_id=0,
                ai_id=1,
            )
            for _ in range(15):
                dda.update_tick(opp_low, ai_full)
        dda.record_round_end(opp_won=False)

        assert dda.dda_level < 0.30
        assert FAIR_DELAY_TICKS < dda.effective_delay_ticks <= MAX_NOVICE_DELAY_TICKS
        assert dda.feed_blue_prob > 0.0
        assert dda.policy_temperature > 1.15
        assert dda.style_counter_strength < 0.30
        assert dda.get_label() == "新手喂招"

    def test_expert_dominance_never_cheats_below_200ms(self) -> None:
        dda = DDAController(enabled=True)
        for _ in range(20):
            opp_dom = _make_fighter(0, hp=980.0, state=FighterState.PARRY)
            ai_low = _make_fighter(1, hp=120.0, state=FighterState.DISARMED)
            dda.record_events(
                [
                    CombatEvent(tick=1, event_type=EventType.PARRY_SUCCESS, actor_id=0, target_id=1),
                    CombatEvent(tick=2, event_type=EventType.EXECUTION_HIT, actor_id=0, target_id=1, value=240.0),
                ],
                opp_id=0,
                ai_id=1,
            )
            for _ in range(15):
                dda.update_tick(opp_dom, ai_low)
        dda.record_round_end(opp_won=True)

        assert dda.dda_level >= 0.70
        # STRICT FAIRNESS CLAMP: Never below 12 ticks (200 ms)
        assert dda.effective_delay_ticks == FAIR_DELAY_TICKS
        assert dda.feed_blue_prob == pytest.approx(0.0)
        assert dda.policy_temperature < 0.95
        assert dda.style_counter_strength >= 0.70
        assert dda.get_label() == "流派反制"

    def test_record_events_uses_actual_max_hp_for_showdown_boss(self) -> None:
        from dataclasses import replace

        dda = DDAController(enabled=True)
        p1 = _make_fighter(0, hp=1000.0)
        boss = replace(_make_fighter(1, hp=1000.0), hp=1180.0, max_hp=1180.0)
        dda.update_tick(p1, boss)
        assert dda._last_ai_max_hp == pytest.approx(1180.0)
        # With equal full HP ratios (1.0 vs 1.0) and a single non-skewing parry event,
        # ratio must NOT exceed 1.0 as it did with hardcoded /1000.0.
        dda_ref = DDAController(enabled=True)
        boss_1000 = _make_fighter(1, hp=1000.0)
        dda_ref.update_tick(p1, boss_1000)
        ev = [CombatEvent(tick=1, event_type=EventType.PARRY_SUCCESS, actor_id=0, target_id=1)]
        dda.record_events(ev, opp_id=0, ai_id=1)
        dda_ref.record_events(ev, opp_id=0, ai_id=1)
        assert dda.dda_level == pytest.approx(dda_ref.dda_level, abs=1e-6)
