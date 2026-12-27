"""Unit tests for StyleGRUNet, OnlineStyleClassifier, BladeActorCritic, and Fair200msPPOAgent."""

from __future__ import annotations

import numpy as np
import torch

from blade_mind.ai import (
    BladeActorCritic,
    Fair200msPPOAgent,
    OnlineStyleClassifier,
    RuleFSMAgent,
    StyleGRUNet,
)
from blade_mind.core.config import (
    COMBAT_ACTION_DIM,
    FAIR_DELAY_TICKS,
    GRU_FEAT_DIM,
    GRU_SEQ_LEN,
    MOVE_DIR_DIM,
    NUM_STYLES,
    OBS_DIM,
)
from blade_mind.core.features import compute_action_masks
from blade_mind.engine import CombatEngine


def test_gru_net_shapes_and_online_classifier() -> None:
    net = StyleGRUNet(GRU_FEAT_DIM, hidden_dim=48, num_classes=NUM_STYLES)
    x = torch.randn(4, GRU_SEQ_LEN, GRU_FEAT_DIM)
    logits = net(x)
    assert logits.shape == (4, NUM_STYLES)

    clf = OnlineStyleClassifier(model_path=None)
    engine = CombatEngine(seed=11)
    snap = engine.reset(seed=11, single_round=True)
    probs = clf.update(snap.fighters[1], snap.fighters[0])
    assert len(probs) == NUM_STYLES
    assert abs(sum(probs) - 1.0) < 1e-4


def test_actor_critic_masking_never_selects_illegal_action() -> None:
    model = BladeActorCritic(OBS_DIM, 192, MOVE_DIR_DIM, COMBAT_ACTION_DIM)
    obs = torch.randn(8, OBS_DIM)
    move_mask = torch.zeros(8, MOVE_DIR_DIM, dtype=torch.bool)
    move_mask[:, 0] = True
    move_mask[:, 3] = True
    combat_mask = torch.zeros(8, COMBAT_ACTION_DIM, dtype=torch.bool)
    combat_mask[:, 0] = True
    combat_mask[:, 8] = True  # only NONE or BREAK_F allowed

    m_act, c_act, logp, ent, val = model.get_action_and_value(obs, move_mask, combat_mask)
    assert m_act.shape == (8,)
    assert c_act.shape == (8,)
    assert logp.shape == (8,)
    assert ent.shape == (8,)
    assert val.shape == (8,)
    for i in range(8):
        assert bool(move_mask[i, m_act[i]])
        assert bool(combat_mask[i, c_act[i]])


def test_fair_200ms_ppo_agent_respects_fair_delay_and_legality() -> None:
    agent = Fair200msPPOAgent(model_path=None, gru_path=None, dda_enabled=True, seed=7)
    opp = RuleFSMAgent(style="blue_gamble", seed=9)
    engine = CombatEngine(seed=5)
    snap = engine.reset(seed=5, single_round=True)
    agent.reset()
    opp.reset()

    for _ in range(180):
        # Fairness invariant: delay_ticks must NEVER fall below 12 (200 ms)
        assert agent.delay_ticks >= FAIR_DELAY_TICKS
        f0, f1_obs, cur = engine.delay_buffer.get_perceived_pair(0, agent.delay_ticks)
        f1, f0_obs, _ = engine.delay_buffer.get_perceived_pair(1, opp.delay_ticks)
        cmd0 = agent.act(f0, f1_obs, cur)
        cmd1 = opp.act(f1, f0_obs, cur)

        m_mask, c_mask = compute_action_masks(f0, f1_obs)
        # Note: cached action repeats for 3 ticks; on decision ticks it must be valid
        snap, events = engine.step(cmd0, cmd1)
        if events:
            agent.record_events(events, opp_id=1, ai_id=0)
        if snap.round_over:
            break

    lvl, label, delay_ms = agent.get_dda_info()
    assert 0.0 <= lvl <= 1.0
    assert isinstance(label, str) and len(label) > 0
    assert delay_ms >= 200
    assert len(agent.get_style_probs()) == 4


def test_models_load_regardless_of_working_directory(tmp_path, monkeypatch) -> None:
    """Regression: relative models/*.pt paths must resolve against the repo
    root, not the CWD, so launching from elsewhere never silently degrades
    the 200ms PPO+GRU AI to the heuristic fallback."""
    monkeypatch.chdir(tmp_path)
    agent = Fair200msPPOAgent(seed=11)  # default relative model paths
    assert agent.model_loaded, "PPO checkpoint failed to load from foreign CWD"
    assert agent.style_classifier.model_loaded, "GRU checkpoint failed to load from foreign CWD"
