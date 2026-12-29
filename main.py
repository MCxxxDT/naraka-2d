"""太刀论剑 · BLADE-MIND v2.5 — Full real-game 60 FPS entry point with menus, spacious 6-floor Pavilion & adaptive Showdown."""

from __future__ import annotations

import argparse
import datetime
import os
import webbrowser
from pathlib import Path
from typing import Dict, List, Optional

import pygame

from blade_mind.ai import (
    BackgroundBossTrainer,
    Cheat0msAgent,
    Fair200msPPOAgent,
    RuleFSMAgent,
)
from blade_mind.client import GameScreens, InkRenderer, InputHandler, SoundManager
from blade_mind.coach import AsyncLLMCoach
from blade_mind.core.config import (
    INTERACT_RADIUS_PX,
    ROUND_END_BANNER_TICKS,
    STYLE_NAMES_CN,
    TICK_RATE,
    WINDOW_HEIGHT,
    WINDOW_WIDTH,
)
from blade_mind.core.features import BaseAgent
from blade_mind.core.heroes import DEFAULT_HERO_ID, get_hero_spec
from blade_mind.core.types import (
    ActionCommand,
    AIMode,
    ArenaSnapshot,
    CoachReview,
    CombatEvent,
    EventType,
    FighterState,
    GameMode,
    MatchSummary,
    ScreenState,
    TelemetrySnapshot,
)
from blade_mind.core.tower_maps import TowerMapVariant, get_tower_map_for_floor
from blade_mind.core.weapons import (
    DEFAULT_WEAPON_ID,
    RARITY_CATALOG,
    get_armor_max,
    get_weapon_display_name,
    get_weapon_spec,
)
from blade_mind.core.world_map import NUM_FLOORS, get_floor_layout
from blade_mind.engine import (
    CombatEngine,
    DojoTutorial,
    PlayerInventory,
    ShowdownCampaign,
    TowerBossSpec,
    build_tower_floor_boss,
    roll_boss_loot,
)
from blade_mind.engine.showdown import SHOWDOWN_STAGES
from blade_mind.engine.tower import (
    CONSUMABLE_LABELS,
    MAX_ARMOR_POWDERS,
    MAX_EQUIPPED_SOULJADES,
    MAX_GRAPPLE_SPOOLS,
    MAX_HEAL_PILLS,
    roll_boss_extra_loot,
)

_RARITY_RANK: Dict[str, int] = {r.rarity_id: i for i, r in enumerate(RARITY_CATALOG)}

AI_MODE_LABELS: Dict[AIMode, str] = {
    AIMode.RULE_FSM: "传统规则 FSM (200ms)",
    AIMode.CHEAT_0MS: "0ms 读指令作弊 AI",
    AIMode.FAIR_200MS_PPO: "200ms 公平深度 AI (PPO+GRU)",
}

ROUND_READY_GRACE_TICKS: int = 40  # ~0.67s human readiness grace
STAGE_CLEAR_DELAY_TICKS: int = 96  # ~1.6s dramatic slow-mo victory beat before Souljade pick
SOULJADE_LOCK_TICKS: int = 42      # ~0.7s input grace lock inside Souljade screen
DOJO_AI_MODES = (
    ("dojo_dummy", "木桩(关AI)"),
    ("dojo_blue", "慢速蓝斩"),
    ("dojo_parry", "振刀陪练"),
    ("balanced", "实战切磋"),
)


class GameApp:
    """Top-level real-game orchestrator managing all menus, modes, 4-floor combat, AI, SFX & Coach."""

    def __init__(
        self,
        ai_mode: AIMode = AIMode.FAIR_200MS_PPO,
        spectator: bool = False,
        debug_overlay: bool = False,
        slow_motion: bool = False,
        dda_enabled: bool = True,
        headless: bool = False,
        seed: Optional[int] = None,
        start_screen: Optional[ScreenState] = None,
        game_mode: GameMode = GameMode.DUEL_1V1,
        start_floor: int = 0,
    ) -> None:
        # Disable Windows Chinese IME interception so WASD/Q/F/C/V/R/H/M/ESC always respond!
        os.environ.setdefault("SDL_IME_SHOW_UI", "0")
        if headless:
            os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
            os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

        pygame.init()
        self.headless = headless
        self._is_fullscreen: bool = False
        if not headless:
            try:
                self.screen = pygame.display.set_mode((WINDOW_WIDTH, WINDOW_HEIGHT), pygame.FULLSCREEN | pygame.SCALED)
                self._is_fullscreen = True
            except pygame.error:
                self.screen = pygame.display.set_mode((WINDOW_WIDTH, WINDOW_HEIGHT))
            pygame.display.set_caption("永劫无间2D · BLADE-MIND v7.0  (200ms 公平武侠博弈 AI)")
            try:
                pygame.key.stop_text_input()
            except pygame.error:
                pass
        else:
            self.screen = pygame.display.set_mode((WINDOW_WIDTH, WINDOW_HEIGHT))

        self.clock = pygame.time.Clock()

        # Core decoupled subsystems
        self.engine = CombatEngine(seed=seed)
        self.renderer = InkRenderer(screen=self.screen)
        self.screens = GameScreens()
        self.sound = SoundManager(volume=0.80, enabled=not headless)
        self.input_handler = InputHandler(player_id=0, use_live_state=not headless, auto_aim=True)
        self.coach = AsyncLLMCoach(report_dir="reports")

        # Mode & UI state machine (interactive launches start on MAIN_MENU by default!)
        self.screen_state: ScreenState = (
            start_screen if start_screen is not None else (ScreenState.IN_GAME if headless else ScreenState.MAIN_MENU)
        )
        self._prev_screen: ScreenState = ScreenState.MAIN_MENU
        self.game_mode: GameMode = game_mode
        self.ai_mode: AIMode = ai_mode
        self.spectator_mode: bool = spectator
        self.debug_overlay: bool = debug_overlay
        self.slow_motion: bool = slow_motion
        self.dda_enabled: bool = dda_enabled
        self._start_floor: int = max(0, min(NUM_FLOORS - 1, int(start_floor)))

        # Sync pre-match setup screen defaults
        self.screens.setup_ai_mode = ai_mode
        self.screens.setup_floor = self._start_floor
        self.screens.setup_debug = debug_overlay
        self.screens.setup_dda = dda_enabled
        self.screens.setup_spectator = spectator

        # Showdown campaign & Dojo tutorial controllers (save locally when interactive!)
        self.showdown = ShowdownCampaign(seed=seed or 2026, save_path=None if headless else "reports/showdown_save.json")
        self.dojo = DojoTutorial()
        self.dojo_ai_mode_idx: int = 0  # Default to dummy (AI OFF) for free skill/weapon testing!
        self.player_hero_id: str = self.showdown.selected_hero_id or DEFAULT_HERO_ID
        self.player_weapon_id: str = self.showdown.selected_weapon_id or DEFAULT_WEAPON_ID
        # v4.0 Infinite Tower, Inventory/Backpack & Silent Background Boss Trainer
        self.inventory: PlayerInventory = (
            PlayerInventory.from_dict(self.showdown.tower_inventory_data)
            if self.showdown.tower_inventory_data
            else PlayerInventory()
        )
        self.inventory.sync_jades_from_owned(self.showdown.owned_jades)
        self.boss_trainer: BackgroundBossTrainer = BackgroundBossTrainer(
            log_path=None if headless else "reports/boss_training_log.json"
        )
        self.tower_mode: bool = False
        self.tower_floor: int = max(1, self.showdown.tower_next_floor)
        self._tower_frontier_floor: int = max(self.tower_floor, self.showdown.tower_frontier_floor)
        self._tower_cleared_floors: set[int] = set(self.showdown.tower_cleared_floors)
        self._tower_hp: float = (
            self.showdown.tower_saved_hp
            if self.showdown.tower_saved_hp > 0
            else self.showdown.player_level_max_hp
        )
        self._tower_heals: int = min(MAX_HEAL_PILLS, self.showdown.tower_saved_heals)
        self._tower_grapples: int = min(MAX_GRAPPLE_SPOOLS, self.showdown.tower_saved_grapples)
        self._tower_armor_powders: int = min(MAX_ARMOR_POWDERS, self.inventory.armor_powders)
        init_max_arm = get_armor_max(self.inventory.armor_rarity)
        self._tower_armor: float = (
            init_max_arm
            if self.showdown.tower_saved_armor < 0
            else min(init_max_arm, self.showdown.tower_saved_armor)
        )
        self._tower_entry_snapshot: dict = dict(self.showdown.tower_entry_snapshot or {})
        self._tower_cleared_awaiting_exit: bool = False
        self._tower_loot_data: Optional[Dict[str, object]] = None
        self._tower_loot_drop_id: int = -1
        self._return_to_loot_box: bool = False
        self._portal_target_delta: int = 1
        self._current_tower_boss: Optional[TowerBossSpec] = None
        self._current_map_variant: Optional[TowerMapVariant] = None
        self._tower_notice_msg: str = ""
        self._tower_notice_ticks: int = 0
        self._last_grab_state: Optional[bool] = None
        self.engine.on_pickup_weapon = self._handle_weapon_pickup
        self.engine.on_drop_weapon = self._handle_weapon_drop
        self.screens.setup_hero_id = self.player_hero_id
        self.screens.setup_weapon_id = self.player_weapon_id
        self._cleared_stage_title: str = ""
        self._next_stage_title: str = ""
        self._stage_clear_delay: int = 0
        self._defeat_xp_awarded: bool = False
        self._current_suppression_gap: int = 0

        # Opponent agent instances
        self._opponents: Dict[AIMode, BaseAgent] = {
            AIMode.RULE_FSM: RuleFSMAgent(style="balanced", seed=101),
            AIMode.CHEAT_0MS: Cheat0msAgent(seed=202),
            AIMode.FAIR_200MS_PPO: Fair200msPPOAgent(
                model_path="models/ppo_fair_200ms.pt",
                gru_path="models/gru_style.pt",
                dda_enabled=dda_enabled,
                deterministic=False,
                seed=303,
            ),
        }
        self._custom_opponent: Optional[BaseAgent] = None
        self._spectator_p1: BaseAgent = RuleFSMAgent(style="feint_master", seed=404)

        self._arena: ArenaSnapshot = self.engine.reset(seed=seed, single_round=False, start_floor=self._start_floor)
        self._round_pause_ticks: int = 0
        self._ready_ticks: int = 0 if (headless or spectator) else ROUND_READY_GRACE_TICKS
        self._review_requested_for_match: bool = False
        self._latest_review: Optional[CoachReview] = None
        self._latest_report_path: str = ""
        self._sim_accumulator: float = 0.0
        self._running: bool = True

        self._reset_agents_for_round()

    @property
    def current_opponent(self) -> BaseAgent:
        if self._custom_opponent is not None:
            return self._custom_opponent
        return self._opponents[self.ai_mode]

    def _reset_agents_for_round(self) -> None:
        self.current_opponent.reset()
        self._spectator_p1.reset()
        self.input_handler.reset()

    # ------------------------------------------------------------------
    # Mode Starters
    # ------------------------------------------------------------------
    def start_duel_mode(
        self,
        ai_mode: Optional[AIMode] = None,
        start_floor: Optional[int] = None,
        debug: Optional[bool] = None,
        dda: Optional[bool] = None,
        spectator: Optional[bool] = None,
        hero_id: Optional[str] = None,
        weapon_id: Optional[str] = None,
    ) -> None:
        self.game_mode = GameMode.DUEL_1V1
        self.tower_mode = False
        self._tower_cleared_awaiting_exit = False
        self._tower_loot_data = None
        self._tower_loot_drop_id = -1
        self._return_to_loot_box = False
        self._current_map_variant = None
        self.engine.clear_tower_terrain()
        self._custom_opponent = None
        if hero_id is not None:
            self.player_hero_id = hero_id
            self.screens.setup_hero_id = hero_id
        if weapon_id is not None:
            self.player_weapon_id = weapon_id
            self.screens.setup_weapon_id = weapon_id
        if ai_mode is not None:
            self.ai_mode = ai_mode
        if start_floor is not None:
            self._start_floor = max(0, min(NUM_FLOORS - 1, int(start_floor)))
        if debug is not None:
            self.debug_overlay = debug
        if dda is not None:
            self.dda_enabled = dda
            fair = self._opponents[AIMode.FAIR_200MS_PPO]
            if isinstance(fair, Fair200msPPOAgent):
                fair.set_dda_enabled(dda)
        fair = self._opponents[AIMode.FAIR_200MS_PPO]
        if isinstance(fair, Fair200msPPOAgent):
            fair.set_habit_profile(None)
            fair.reset_match()
        if spectator is not None:
            self.spectator_mode = spectator
        self.slow_motion = self.screens.default_slowmo
        self.screen_state = ScreenState.IN_GAME
        self.restart_match()

    def _handle_weapon_drop(self, fighter_id: int, weapon_id: str, rarity: str) -> None:
        if fighter_id != 0 or self.game_mode == GameMode.DOJO_TUTORIAL:
            return
        # Remove the parried-out weapon from the active inventory slot immediately!
        slot_idx = self.inventory.active_slot
        if 0 <= slot_idx < 2:
            self.inventory.slots[slot_idx] = None
        if self.tower_mode:
            self.showdown.tower_inventory_data = self.inventory.to_dict()
            self.showdown.save_progress()

    def _handle_weapon_pickup(self, fighter_id: int, weapon_id: str, rarity: str, replaced: Optional[tuple]) -> None:
        if fighter_id != 0:
            return
        from blade_mind.engine.tower import WeaponItem
        slot_idx = self.inventory.active_slot
        cur = self.inventory.slots[slot_idx]
        if cur is not None and (cur.weapon_id, cur.rarity) != (weapon_id, rarity) and replaced is not None:
            res = self.inventory.add_weapon(replaced[0], replaced[1], auto_equip_empty=True)
            if res == "full":
                f0 = self.engine.fighters[0]
                self.engine.spawn_ground_drop(
                    kind="weapon", floor=f0.floor, x=f0.x + 36.0, y=f0.y,
                    weapon_id=replaced[0], rarity=replaced[1], owner_id=0,
                    label=get_weapon_display_name(replaced[0], replaced[1]),
                )
        self.inventory.slots[slot_idx] = WeaponItem(weapon_id, rarity)
        self.player_weapon_id = weapon_id
        if self.tower_mode:
            self.showdown.tower_inventory_data = self.inventory.to_dict()
            self.showdown.save_progress()

    def swap_weapon_slot(self, slot_idx: int) -> bool:
        item = self.inventory.swap_slot(slot_idx)
        if item is None:
            return False
        f0 = self.engine.fighters[0]
        f0.weapon_id = item.weapon_id
        f0.weapon_rarity = item.rarity
        f0.is_unarmed = False
        f0.active_slot = slot_idx
        self.player_weapon_id = item.weapon_id
        self._arena = self.engine.get_snapshot()
        self.sound.play("ui_click")
        return True

    def drop_active_player_weapon(self) -> bool:
        f0 = self.engine.fighters[0]
        if f0.is_unarmed:
            return False
        dropped = self.inventory.drop_active_weapon()
        wid = dropped.weapon_id if dropped is not None else f0.weapon_id
        rar = dropped.rarity if dropped is not None else f0.weapon_rarity
        self.engine.spawn_ground_drop(
            kind="weapon", floor=f0.floor, x=f0.x + 38.0, y=f0.y,
            weapon_id=wid, rarity=rar, owner_id=0,
            label=get_weapon_display_name(wid, rar),
        )
        f0.is_unarmed = True
        f0.weapon_id = "unarmed"
        self._arena = self.engine.get_snapshot()
        return True

    @property
    def _tower_min_backtrack_floor(self) -> int:
        return max(1, self._tower_frontier_floor - 1)

    def _set_tower_notice(self, msg: str, ticks: int = 210) -> None:
        self._tower_notice_msg = msg
        self._tower_notice_ticks = max(0, int(ticks)) if msg else 0

    def _sync_mouse_grab(self) -> None:
        if self.headless:
            return
        want = self.screen_state == ScreenState.IN_GAME
        if want != self._last_grab_state:
            self._last_grab_state = want
            try:
                pygame.event.set_grab(want)
            except pygame.error:
                pass

    def _toggle_fullscreen(self) -> None:
        if self.headless:
            self._is_fullscreen = not self._is_fullscreen
            return
        try:
            if self._is_fullscreen:
                self.screen = pygame.display.set_mode((WINDOW_WIDTH, WINDOW_HEIGHT))
                self._is_fullscreen = False
                self._set_tower_notice("已切换为窗口模式 (F11 全屏)", 120)
            else:
                self.screen = pygame.display.set_mode((WINDOW_WIDTH, WINDOW_HEIGHT), pygame.FULLSCREEN | pygame.SCALED)
                self._is_fullscreen = True
                self._set_tower_notice("已切换为全屏模式 (F11 窗口)", 120)
        except pygame.error:
            pass

    def _sync_quick_supplies_from_fighter(self) -> None:
        if not self.tower_mode:
            return
        f0 = self.engine.fighters[0]
        self.inventory.heal_pills = max(0, min(MAX_HEAL_PILLS, int(f0.heal_charges)))
        self.inventory.grapple_spools = max(0, min(MAX_GRAPPLE_SPOOLS, int(f0.grapple_charges)))
        self._tower_hp = max(1.0, float(f0.hp))
        self._tower_heals = self.inventory.heal_pills
        self._tower_grapples = self.inventory.grapple_spools
        self._tower_armor = max(0.0, float(f0.armor))
        self._tower_armor_powders = self.inventory.armor_powders

    def _capture_tower_entry_snapshot(self, floor: int) -> dict:
        snap = {
            "floor": int(floor),
            "hp": max(1.0, float(self._tower_hp)),
            "armor": max(0.0, float(self._tower_armor)),
            "heals": max(0, min(MAX_HEAL_PILLS, int(self._tower_heals))),
            "grapples": max(0, min(MAX_GRAPPLE_SPOOLS, int(self._tower_grapples))),
            "armor_powders": max(0, min(MAX_ARMOR_POWDERS, int(self.inventory.armor_powders))),
            "inventory": self.inventory.to_dict(),
        }
        self._tower_entry_snapshot = snap
        return snap

    def _restore_tower_entry_snapshot(self, floor: int) -> bool:
        snap = self._tower_entry_snapshot
        if not isinstance(snap, dict) or int(snap.get("floor", -1)) != int(floor):
            return False
        inv_d = snap.get("inventory")
        if isinstance(inv_d, dict) and inv_d:
            self.inventory = PlayerInventory.from_dict(inv_d)
        self._tower_hp = max(1.0, float(snap.get("hp", self._tower_hp)))
        max_a = get_armor_max(self.inventory.armor_rarity)
        self._tower_armor = max(0.0, min(max_a, float(snap.get("armor", max_a))))
        self._tower_heals = max(0, min(MAX_HEAL_PILLS, int(snap.get("heals", self._tower_heals))))
        self._tower_grapples = max(0, min(MAX_GRAPPLE_SPOOLS, int(snap.get("grapples", self._tower_grapples))))
        self._tower_armor_powders = max(0, min(MAX_ARMOR_POWDERS, int(snap.get("armor_powders", self.inventory.armor_powders))))
        self.inventory.heal_pills = self._tower_heals
        self.inventory.grapple_spools = self._tower_grapples
        self.inventory.armor_powders = self._tower_armor_powders
        return True

    def _apply_armor_to_fighter(self) -> None:
        f0 = self.engine.fighters[0]
        ar = self.inventory.armor_rarity or "white"
        amax = get_armor_max(ar)
        f0.armor_rarity = ar
        f0.max_armor = amax
        f0.armor = max(0.0, min(amax, float(self._tower_armor)))

    def _equip_armor_rarity(self, rarity_id: str) -> str:
        ar = str(rarity_id or "white")
        amax = get_armor_max(ar)
        self.inventory.armor_rarity = ar
        self._tower_armor = amax
        self._apply_armor_to_fighter()
        self._arena = self.engine.get_snapshot()
        if self.tower_mode:
            self.showdown.save_tower_checkpoint(
                next_floor=self.tower_floor,
                status="cleared" if self._tower_cleared_awaiting_exit else "new",
                hp=max(1.0, self.engine.fighters[0].hp),
                heals=self.inventory.heal_pills,
                grapples=self.inventory.grapple_spools,
                inventory_dict=self.inventory.to_dict(),
                frontier_floor=self._tower_frontier_floor,
                cleared_floors=sorted(self._tower_cleared_floors),
                armor=self._tower_armor,
                armor_powders=self.inventory.armor_powders,
                entry_snapshot=self._tower_entry_snapshot,
            )
        return ar

    def _use_armor_powder(self) -> bool:
        if not self.tower_mode:
            return False
        f0 = self.engine.fighters[0]
        if f0.state == FighterState.KO:
            return False
        if self.inventory.armor_powders <= 0:
            self._set_tower_notice("护甲粉末已耗尽！(0/4)", 150)
            return False
        if f0.max_armor <= 0.0 or f0.armor >= f0.max_armor - 0.5:
            self._set_tower_notice("护甲已满，无需使用粉末！", 120)
            return False
        self.inventory.armor_powders -= 1
        self._tower_armor_powders = self.inventory.armor_powders
        repaired = min(250.0, f0.max_armor - f0.armor)
        f0.armor = min(f0.max_armor, f0.armor + repaired)
        self._tower_armor = f0.armor
        self._arena = self.engine.get_snapshot()
        self.sound.play("heal_complete")
        self._set_tower_notice(f"护甲粉末修复 +{int(repaired)} 甲 (余 {self.inventory.armor_powders}/4)", 135)
        return True

    def start_tower_mode(
        self,
        start_floor: Optional[int] = None,
        keep_inventory: bool = False,
        resume: bool = True,
    ) -> None:
        self.game_mode = GameMode.SHOWDOWN_PVE
        self.tower_mode = True
        self.spectator_mode = False
        self.slow_motion = self.screens.default_slowmo
        self._set_tower_notice("", 0)
        if start_floor is not None:
            self.tower_floor = max(1, int(start_floor))
            self._tower_frontier_floor = self.tower_floor
            self._tower_cleared_floors = set()
            self._tower_entry_snapshot = {}
            if not keep_inventory:
                self.inventory.reset_for_tower(self.player_weapon_id, "white", keep_jades=True)
                self._tower_hp = self.showdown.player_level_max_hp
                self._tower_heals = 2
                self._tower_grapples = 3
                self._tower_armor_powders = 2
                self._tower_armor = get_armor_max("white")
            self.showdown.reset_tower_progress(full_hp=self._tower_hp, start_floor=self.tower_floor)
        elif resume:
            if self.showdown.tower_inventory_data:
                self.inventory = PlayerInventory.from_dict(self.showdown.tower_inventory_data)
            self.tower_floor = max(1, self.showdown.tower_next_floor)
            self._tower_frontier_floor = max(self.tower_floor, self.showdown.tower_frontier_floor)
            self._tower_cleared_floors = set(self.showdown.tower_cleared_floors)
            self._tower_entry_snapshot = dict(self.showdown.tower_entry_snapshot or {})
            if self.showdown.tower_last_status == "dead" and self._restore_tower_entry_snapshot(self.tower_floor):
                # Retry restores exact per-floor entry snapshot (NO free full heal on death!)
                pass
            else:
                self._tower_hp = (
                    self.showdown.tower_saved_hp
                    if self.showdown.tower_saved_hp > 0
                    else self.showdown.player_level_max_hp
                )
                self._tower_heals = min(MAX_HEAL_PILLS, self.showdown.tower_saved_heals)
                self._tower_grapples = min(MAX_GRAPPLE_SPOOLS, self.showdown.tower_saved_grapples)
                self._tower_armor_powders = min(MAX_ARMOR_POWDERS, self.inventory.armor_powders)
                amax = get_armor_max(self.inventory.armor_rarity)
                self._tower_armor = amax if self.showdown.tower_saved_armor < 0 else min(amax, self.showdown.tower_saved_armor)
        else:
            # Fresh Tower run from Floor 1 (preserves Player Level, Best Floor & Souljade collection!)
            self.showdown.reset_tower_progress(full_hp=self.showdown.player_level_max_hp, start_floor=1)
            self.inventory.reset_for_tower(self.player_weapon_id, "white", keep_jades=True)
            self.tower_floor = 1
            self._tower_frontier_floor = 1
            self._tower_cleared_floors = set()
            self._tower_entry_snapshot = {}
            self._tower_hp = self.showdown.player_level_max_hp
            self._tower_heals = 2
            self._tower_grapples = 3
            self._tower_armor_powders = 2
            self._tower_armor = get_armor_max("white")
        self.inventory.sync_jades_from_owned(self.showdown.owned_jades)
        self._load_tower_floor()
        self.screen_state = ScreenState.IN_GAME

    def _claim_tower_loot(self) -> None:
        if not self._tower_loot_data or self._tower_loot_data.get("taken", False):
            return
        self._tower_loot_data["taken"] = True
        self._sync_quick_supplies_from_fighter()
        w_id = str(self._tower_loot_data.get("weapon_id", DEFAULT_WEAPON_ID))
        w_rar = str(self._tower_loot_data.get("rarity", "white"))
        f0 = self.engine.fighters[0]
        warnings: List[str] = []
        if not self._tower_loot_data.get("weapon_taken", False):
            self._tower_loot_data["weapon_taken"] = True
            res = self.inventory.add_weapon(w_id, w_rar)
            if res == "full":
                lbl = get_weapon_display_name(w_id, w_rar)
                self.engine.spawn_ground_drop(
                    kind="weapon", floor=f0.floor, x=f0.x + 44.0, y=f0.y,
                    weapon_id=w_id, rarity=w_rar, owner_id=-1, label=lbl,
                )
                warnings.append(f"【已达上限】行囊 {self.inventory.used_bag_slots}/8 已满，{lbl} 已掉落地面！")
        # Optional armor drop: auto-equip if strictly higher tier
        arm_drop = self._tower_loot_data.get("armor_rarity")
        if arm_drop and not self._tower_loot_data.get("armor_taken", False):
            if _RARITY_RANK.get(str(arm_drop), 0) >= _RARITY_RANK.get(self.inventory.armor_rarity or "white", 0):
                self._tower_loot_data["armor_taken"] = True
                self.inventory.armor_rarity = str(arm_drop)
                self._tower_armor = get_armor_max(str(arm_drop))
                self._apply_armor_to_fighter()
        jade_spec = self._tower_loot_data.get("jade_spec")
        if jade_spec is not None:
            jid = jade_spec.jade_id
            if jid not in self.showdown.owned_jades:
                self.showdown.owned_jades.append(jid)
            self.inventory.add_jade(jid)
        else:
            self.showdown.grant_bonus_xp(120)

        # Consumables respect quick-slot caps, overflow into real bag slots, else warn LOUDLY!
        dp = int(self._tower_loot_data.get("pills", 1))
        ds = int(self._tower_loot_data.get("spools", 2))
        dpwd = int(self._tower_loot_data.get("armor_powders", 0))
        for kind, amt in (("heal", dp), ("grapple", ds), ("armor_powder", dpwd)):
            if amt > 0:
                _tq, _tb, wmsg = self.inventory.add_consumable(kind, amt)
                if wmsg:
                    warnings.append(wmsg)
        if warnings:
            full_warn = " ".join(warnings)
            self._tower_loot_data["overflow_msg"] = full_warn
            self._set_tower_notice(full_warn, 300)

        f0.heal_charges = self.inventory.heal_pills
        f0.grapple_charges = self.inventory.grapple_spools
        f0.heal(float(self._tower_loot_data.get("medkit_hp", 220)))
        f0.souljades = tuple(self.inventory.equipped_jades[:MAX_EQUIPPED_SOULJADES])
        self._tower_hp = max(1.0, f0.hp)
        self._tower_heals = f0.heal_charges
        self._tower_grapples = f0.grapple_charges
        self._tower_armor = max(0.0, f0.armor)
        self._tower_armor_powders = self.inventory.armor_powders
        # Remove the opened loot_box tomb from the floor!
        if self._tower_loot_drop_id >= 0:
            self.engine._ground_drops = [
                d for d in self.engine._ground_drops if d.drop_id != self._tower_loot_drop_id
            ]
        self._arena = self.engine.get_snapshot()
        self._tower_cleared_floors.add(self.tower_floor)
        self._tower_frontier_floor = max(self._tower_frontier_floor, self.tower_floor + 1)
        self.showdown.save_tower_checkpoint(
            next_floor=max(self.tower_floor + 1, self._tower_frontier_floor),
            status="cleared",
            hp=self._tower_hp,
            heals=self._tower_heals,
            grapples=self._tower_grapples,
            inventory_dict=self.inventory.to_dict(),
            frontier_floor=self._tower_frontier_floor,
            cleared_floors=sorted(self._tower_cleared_floors),
            armor=self._tower_armor,
            armor_powders=self._tower_armor_powders,
            entry_snapshot=self._tower_entry_snapshot,
        )

    def _swap_loot_weapon_into_active(self) -> None:
        if not self._tower_loot_data or self._tower_loot_data.get("weapon_taken", False):
            return
        from blade_mind.engine.tower import WeaponItem
        w_id = str(self._tower_loot_data.get("weapon_id", DEFAULT_WEAPON_ID))
        w_rar = str(self._tower_loot_data.get("rarity", "white"))
        slot_idx = self.inventory.active_slot
        old = self.inventory.slots[slot_idx]
        self.inventory.slots[slot_idx] = WeaponItem(w_id, w_rar)
        self._tower_loot_data["weapon_taken"] = True
        f0 = self.engine.fighters[0]
        f0.weapon_id = w_id
        f0.weapon_rarity = w_rar
        f0.is_unarmed = False
        self.player_weapon_id = w_id
        if old is not None:
            res = self.inventory.add_weapon(old.weapon_id, old.rarity, auto_equip_empty=True)
            if res == "full":
                self.engine.spawn_ground_drop(
                    kind="weapon", floor=f0.floor, x=f0.x + 42.0, y=f0.y,
                    weapon_id=old.weapon_id, rarity=old.rarity, owner_id=0,
                    label=old.display_name,
                )
                self._tower_loot_data["overflow_msg"] = f"已换上 {get_weapon_display_name(w_id, w_rar)}，原 {old.display_name} 已掉落地面！"
        self._arena = self.engine.get_snapshot()
        self.showdown.tower_inventory_data = self.inventory.to_dict()
        self.showdown.save_progress()

    def _save_tower_state_on_exit(self) -> None:
        if not self.tower_mode:
            return
        self._sync_quick_supplies_from_fighter()
        if self._tower_cleared_awaiting_exit:
            self._claim_tower_loot()
            self._tower_cleared_floors.add(self.tower_floor)
            self._tower_frontier_floor = max(self._tower_frontier_floor, self.tower_floor + 1)
            self.showdown.save_tower_checkpoint(
                next_floor=max(self.tower_floor + 1, self._tower_frontier_floor),
                status="cleared",
                hp=max(1.0, self.engine.fighters[0].hp),
                heals=self.inventory.heal_pills,
                grapples=self.inventory.grapple_spools,
                inventory_dict=self.inventory.to_dict(),
                frontier_floor=self._tower_frontier_floor,
                cleared_floors=sorted(self._tower_cleared_floors),
                armor=self._tower_armor,
                armor_powders=self.inventory.armor_powders,
                entry_snapshot=self._tower_entry_snapshot,
            )
        elif self._arena.match_over and self._arena.match_winner != 0:
            self._restore_tower_entry_snapshot(self.tower_floor)
            self.showdown.save_tower_checkpoint(
                next_floor=self.tower_floor,
                status="dead",
                hp=self._tower_hp,
                heals=self._tower_heals,
                grapples=self._tower_grapples,
                inventory_dict=self.inventory.to_dict(),
                frontier_floor=self._tower_frontier_floor,
                cleared_floors=sorted(self._tower_cleared_floors),
                armor=self._tower_armor,
                armor_powders=self._tower_armor_powders,
                entry_snapshot=self._tower_entry_snapshot,
            )
        else:
            self.showdown.save_tower_checkpoint(
                next_floor=self.tower_floor,
                status="cleared",
                hp=max(1.0, self.engine.fighters[0].hp),
                heals=self.inventory.heal_pills,
                grapples=self.inventory.grapple_spools,
                inventory_dict=self.inventory.to_dict(),
                frontier_floor=self._tower_frontier_floor,
                cleared_floors=sorted(self._tower_cleared_floors),
                armor=self._tower_armor,
                armor_powders=self.inventory.armor_powders,
                entry_snapshot=self._tower_entry_snapshot,
            )

    def _load_tower_floor(self) -> None:
        plan = self.boss_trainer.latest_plan
        spec = build_tower_floor_boss(self.tower_floor, counter_plan=plan)
        self._current_tower_boss = spec
        # Fixed deterministic map per floor (same floor ALWAYS gets the exact same layout, traps & Boss!)
        mv = get_tower_map_for_floor(self.tower_floor)
        self._current_map_variant = mv
        self._start_floor = mv.theme_floor_id
        already_cleared = self.tower_floor in self._tower_cleared_floors
        self._tower_cleared_awaiting_exit = already_cleared
        self._tower_loot_data = None
        self._tower_loot_drop_id = -1
        self._current_suppression_gap = 0
        self.inventory.sync_jades_from_owned(self.showdown.owned_jades)
        self.inventory.heal_pills = max(0, min(MAX_HEAL_PILLS, int(self._tower_heals)))
        self.inventory.grapple_spools = max(0, min(MAX_GRAPPLE_SPOOLS, int(self._tower_grapples)))
        self.inventory.armor_powders = max(0, min(MAX_ARMOR_POWDERS, int(self._tower_armor_powders)))
        # Save exact entry snapshot ONLY when entering a live uncleared floor (for honest retry!)
        if not already_cleared:
            if int(self._tower_entry_snapshot.get("floor", -1)) != self.tower_floor:
                self._capture_tower_entry_snapshot(self.tower_floor)
        if spec.ai_preset == "ppo":
            self.ai_mode = AIMode.FAIR_200MS_PPO
            self._custom_opponent = None
            fair = self._opponents[AIMode.FAIR_200MS_PPO]
            if isinstance(fair, Fair200msPPOAgent):
                fair.set_habit_profile(self.showdown.habit_profile)
                fair.vision_range = spec.vision_range
                fair.reset_match()
        else:
            self.ai_mode = AIMode.RULE_FSM
            self._custom_opponent = RuleFSMAgent(
                style=spec.ai_preset,
                seed=900 + spec.tower_floor,
                habit_profile=self.showdown.habit_profile,
                vision_range=spec.vision_range,
            )
        active = self.inventory.active_weapon
        p1_w = active.weapon_id if active is not None else "unarmed"
        p1_r = active.rarity if active is not None else "white"
        t_status, t_gap, p1_supp, boss_supp = self.showdown.check_tower_floor_access(self.tower_floor)
        self._current_suppression_gap = t_gap if t_status in ("suppressed", "hard_locked") else 0
        self._arena = self.engine.reset(
            single_round=True,
            start_floor=mv.theme_floor_id,
            multi_floor=True,
            p1_souljades=self.inventory.equipped_jades[:MAX_EQUIPPED_SOULJADES],
            boss_aegis=spec.boss_aegis,
            boss_hp=spec.boss_hp,
            max_unlocked_floor=min(NUM_FLOORS - 1, mv.theme_floor_id + 1) if already_cleared else mv.theme_floor_id,
            p1_hero=self.player_hero_id,
            p1_weapon=p1_w,
            p1_weapon_rarity=p1_r,
            p2_hero=spec.boss_hero_id,
            p2_weapon=spec.boss_weapon_id,
            p2_weapon_rarity=spec.boss_rarity,
            p1_max_hp=self.showdown.player_level_max_hp,
            p1_start_hp=self._tower_hp,
            p1_start_heals=self._tower_heals,
            p1_start_grapples=self._tower_grapples,
            p1_dmg_mult=round(self.showdown.player_level_dmg_mult * p1_supp, 3),
            p2_dmg_mult=round(spec.boss_dmg_mult * boss_supp, 3),
            p2_name=spec.boss_name,
            require_interact_for_portal=True,
        )
        self.engine.set_tower_terrain(mv.waters, mv.hazards)
        self._apply_armor_to_fighter()
        if already_cleared:
            # Cleared Boss stays dead when backtracking 1 floor!
            b = self.engine.fighters[1]
            b.hp = 0.0
            b.aegis = 0.0
            b.state = FighterState.KO
            self.engine.match_over = True
            self.engine.match_winner = 0
            self.engine.loot_phase = True
        self._arena = self.engine.get_snapshot()
        self._round_pause_ticks = 0
        self._stage_clear_delay = 0
        self._defeat_xp_awarded = already_cleared
        self._ready_ticks = 0 if (self.headless or already_cleared) else ROUND_READY_GRACE_TICKS
        self._review_requested_for_match = already_cleared
        self._latest_review = None
        self._sim_accumulator = 0.0
        self._reset_agents_for_round()

    def start_showdown_mode(self, keep_level: bool = False) -> None:
        self.tower_mode = False
        self.game_mode = GameMode.SHOWDOWN_PVE
        self.spectator_mode = False
        self.slow_motion = self.screens.default_slowmo
        self.showdown.reset(keep_level=keep_level)
        self.showdown.selected_hero_id = self.player_hero_id
        self.showdown.selected_weapon_id = self.player_weapon_id
        fair = self._opponents[AIMode.FAIR_200MS_PPO]
        if isinstance(fair, Fair200msPPOAgent):
            fair.set_habit_profile(self.showdown.habit_profile)
            fair.reset_match()
        self._load_showdown_stage()
        self.screen_state = ScreenState.IN_GAME

    def start_showdown_stage(self, stage_idx: int) -> bool:
        target = self.showdown.stage_idx if stage_idx < 0 else stage_idx
        if not self.showdown.can_enter_stage(target):
            return False
        self.tower_mode = False
        self.game_mode = GameMode.SHOWDOWN_PVE
        self.spectator_mode = False
        self.slow_motion = self.screens.default_slowmo
        self.showdown.stage_idx = target
        self.showdown.selected_hero_id = self.player_hero_id
        self.showdown.selected_weapon_id = self.player_weapon_id
        self._load_showdown_stage()
        self.screen_state = ScreenState.IN_GAME
        return True

    def _load_showdown_stage(self) -> None:
        st = self.showdown.current_stage
        self._start_floor = st.floor_id
        _status, gap, p1_supp, boss_supp = self.showdown.check_stage_access(self.showdown.stage_idx)
        self._current_suppression_gap = gap if _status == "suppressed" else 0
        if st.ai_preset == "ppo":
            self.ai_mode = AIMode.FAIR_200MS_PPO
            self._custom_opponent = None
            fair = self._opponents[AIMode.FAIR_200MS_PPO]
            if isinstance(fair, Fair200msPPOAgent):
                fair.set_habit_profile(self.showdown.habit_profile)
                fair.reset_match()
        else:
            self.ai_mode = AIMode.RULE_FSM
            self._custom_opponent = RuleFSMAgent(
                style=st.ai_preset,
                seed=600 + st.stage_index,
                habit_profile=self.showdown.habit_profile,
            )
        self.inventory.sync_jades_from_owned(self.showdown.owned_jades)
        self._arena = self.engine.reset(
            single_round=True,
            start_floor=st.floor_id,
            multi_floor=True,
            p1_souljades=self.inventory.equipped_jades[:MAX_EQUIPPED_SOULJADES],
            boss_aegis=st.boss_aegis,
            boss_hp=st.boss_hp,
            max_unlocked_floor=self.showdown.max_unlocked_floor,
            p1_hero=self.player_hero_id,
            p1_weapon=self.player_weapon_id,
            p2_hero=st.boss_hero_id,
            p2_weapon=st.boss_weapon_id,
            p1_max_hp=self.showdown.player_level_max_hp,
            p1_dmg_mult=self.showdown.player_level_dmg_mult * p1_supp,
            p2_dmg_mult=boss_supp,
            p2_name=st.boss_name,
            require_interact_for_portal=not self.headless,
        )
        self._round_pause_ticks = 0
        self._stage_clear_delay = 0
        self._defeat_xp_awarded = False
        self._ready_ticks = 0 if self.headless else ROUND_READY_GRACE_TICKS
        self._review_requested_for_match = False
        self._latest_review = None
        self._sim_accumulator = 0.0
        self._reset_agents_for_round()

    def start_dojo_mode(self) -> None:
        self.game_mode = GameMode.DOJO_TUTORIAL
        self.tower_mode = False
        self._tower_cleared_awaiting_exit = False
        self._tower_loot_data = None
        self._tower_loot_drop_id = -1
        self._return_to_loot_box = False
        self._current_tower_boss = None
        self.dojo_ai_mode_idx = 0  # ALWAYS start Dojo with stationary dummy (AI OFF)!
        self._current_map_variant = None
        self.engine.clear_tower_terrain()
        self.spectator_mode = False
        self.slow_motion = False
        self.dojo.reset()
        self._load_dojo_step()
        self.screen_state = ScreenState.IN_GAME

    def cycle_dojo_ai_mode(self) -> None:
        self.dojo_ai_mode_idx = (self.dojo_ai_mode_idx + 1) % len(DOJO_AI_MODES)
        preset, _lbl = DOJO_AI_MODES[self.dojo_ai_mode_idx]
        self._custom_opponent = RuleFSMAgent(style=preset, seed=850 + self.dojo_ai_mode_idx)
        self._custom_opponent.reset()

    def refill_dojo_resources(self) -> None:
        for f in self.engine.fighters:
            f.hp = f.max_hp
            f.stamina = f.max_stamina
            f.rage = f.max_rage
            f.break_cd = 0
            f.grapple_charges = f.grapple_max_charges
            f.grapple_cd = 0
            f.heal_charges = 3
            f.chill_ticks = 0
            f.burn_ticks = 0
            f.silence_ticks = 0
            f.frozen_ticks = 0
            f.ice_block_ticks = 0
            f.tether_ticks = 0
        self._arena = self.engine.get_snapshot()

    def _load_dojo_step(self) -> None:
        step = self.dojo.current_step
        self._start_floor = 0
        self.ai_mode = AIMode.RULE_FSM
        preset, _lbl = DOJO_AI_MODES[self.dojo_ai_mode_idx]
        self._custom_opponent = RuleFSMAgent(style=preset, seed=800 + step.step_num + self.dojo_ai_mode_idx * 10)
        self._arena = self.engine.reset(
            single_round=True,
            start_floor=0,
            multi_floor=True,
            boss_aegis=200.0 if (step.step_num == 2 or preset == "dojo_dummy") else 0.0,
            p1_hero=self.player_hero_id,
            p1_weapon=self.player_weapon_id,
            p2_hero="ning_hongye",
            p2_weapon="hengdao",
            p2_name="训练木桩" if preset == "dojo_dummy" else "道场陪练",
        )
        if preset == "dojo_dummy":
            # Start Dojo dummy mode with full rage so user can test V ultimates & F skills immediately!
            self.refill_dojo_resources()
        self._ready_ticks = 0 if (self.headless or preset == "dojo_dummy") else 20
        self._stage_clear_delay = 0
        self._defeat_xp_awarded = False
        self._review_requested_for_match = False
        self._latest_review = None
        self._reset_agents_for_round()

    def restart_match(self) -> None:
        if self.game_mode == GameMode.SHOWDOWN_PVE:
            if self.tower_mode:
                # Retry restores exact per-floor entry snapshot (no free full heal on retry!)
                if self.tower_floor not in self._tower_cleared_floors:
                    self._restore_tower_entry_snapshot(self.tower_floor)
                self._load_tower_floor()
                return
            is_final_clear = (
                self._arena.match_over
                and self._arena.match_winner == 0
                and self.showdown.stage_idx + 1 >= self.showdown.total_stages
            )
            if is_final_clear:
                # Preserve earned Level/XP when restarting Showdown after clearing Stage 6!
                self.start_showdown_mode(keep_level=True)
                return
            self._load_showdown_stage()
            return
        if self.game_mode == GameMode.DOJO_TUTORIAL:
            self._load_dojo_step()
            return
        fair = self._opponents[AIMode.FAIR_200MS_PPO]
        if isinstance(fair, Fair200msPPOAgent):
            fair.reset_match()
        self._arena = self.engine.reset(
            single_round=False,
            start_floor=self._start_floor,
            multi_floor=True,
            p1_hero=self.player_hero_id,
            p1_weapon=self.player_weapon_id,
            require_interact_for_portal=not self.headless,
        )
        self._current_suppression_gap = 0
        self._round_pause_ticks = 0
        self._stage_clear_delay = 0
        self._defeat_xp_awarded = False
        self._ready_ticks = 0 if (self.headless or self.spectator_mode) else ROUND_READY_GRACE_TICKS
        self._review_requested_for_match = False
        self._latest_review = None
        self._sim_accumulator = 0.0
        self._reset_agents_for_round()

    def switch_ai_mode(self, mode: AIMode) -> None:
        if self.game_mode != GameMode.DUEL_1V1:
            return
        if mode != self.ai_mode:
            self.ai_mode = mode
            self._custom_opponent = None
            self.current_opponent.reset()

    def _estimate_style_probs_from_stats(self) -> tuple[float, float, float, float]:
        s = self.engine.stats
        w = max(0.0, float(s.white_hits[0]))
        b = max(0.0, float(s.blue_hits[0]))
        p = max(0.0, float(s.parry_attempts[0]) * 0.9 + float(s.parry_successes[0]) * 1.4)
        f = max(0.0, float(s.feint_cancels[0]) * 1.2 + float(s.feint_baits[0]) * 2.2)
        scores = [w + 0.4, b * 1.35 + 0.4, p + 0.4, f + 0.4]
        tot = sum(scores)
        return (scores[0] / tot, scores[1] / tot, scores[2] / tot, scores[3] / tot)

    def _trigger_post_match_review(self, is_match_final: bool) -> None:
        opp = self.current_opponent
        is_deep = isinstance(opp, Fair200msPPOAgent)
        if is_deep:
            style_probs = opp.get_style_probs()
            style_source = "gru"
        else:
            style_probs = self._estimate_style_probs_from_stats()
            style_source = "stats"
        top_idx = int(max(range(4), key=lambda i: style_probs[i]))
        dda_lvl, _dda_lbl, delay_ms = opp.get_dda_info()
        label = (
            f"征神之路 · {self.showdown.current_stage.boss_name}"
            if self.game_mode == GameMode.SHOWDOWN_PVE
            else AI_MODE_LABELS[self.ai_mode]
        )
        p1_hero = get_hero_spec(self.player_hero_id).name
        p1_wp = get_weapon_spec(self.player_weapon_id).name
        p2_hero = (
            self.showdown.current_stage.boss_name
            if self.game_mode == GameMode.SHOWDOWN_PVE
            else get_hero_spec(self.engine.fighters[1].hero_id).name
        )
        p2_wp = get_weapon_spec(self.engine.fighters[1].weapon_id).name
        summary = MatchSummary(
            ai_mode_name=label,
            ai_delay_ms=delay_ms,
            dda_enabled=self.dda_enabled and is_deep,
            dda_level=dda_lvl,
            detected_style=STYLE_NAMES_CN[top_idx],
            style_probs=style_probs,
            stats=self.engine.stats,
            is_match_final=is_match_final,
            timestamp=datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            style_source=style_source,
            p1_label=f"{p1_hero} · {p1_wp}",
            p2_label=f"{p2_hero} · {p2_wp}",
        )
        self.coach.request_review(summary, auto_export_html=True)

    def _build_telemetry(self) -> TelemetrySnapshot:
        opp = self.current_opponent
        style_probs = opp.get_style_probs()
        top_idx = int(max(range(4), key=lambda i: style_probs[i]))
        dda_lvl, dda_label, delay_ms = opp.get_dda_info()
        ghost = self.engine.delay_buffer.get_ghost_opponent(
            observer_id=1, delay_ticks=opp.delay_ticks
        )

        polled = self.coach.poll_result()
        if polled is not None:
            self._latest_review = polled
            if polled.report_path:
                self._latest_report_path = polled.report_path

        deep_ai_active = isinstance(opp, Fair200msPPOAgent)
        ai_label = (
            (
                f"无尽塔 {self.tower_floor}F · {self._current_tower_boss.boss_name}({self._current_tower_boss.archetype_tag})"
                if (self.tower_mode and self._current_tower_boss is not None)
                else f"征神首领 · {self.showdown.current_stage.boss_name}"
            )
            if self.game_mode == GameMode.SHOWDOWN_PVE
            else (
                f"道场陪练 · {self.dojo.current_step.title}"
                if self.game_mode == GameMode.DOJO_TUTORIAL
                else AI_MODE_LABELS[self.ai_mode]
            )
        )
        if deep_ai_active and not opp.model_loaded:
            ai_label += " · 模型未加载(启发式)"
        return TelemetrySnapshot(
            ai_mode=self.ai_mode,
            ai_label=ai_label,
            effective_delay_ms=delay_ms,
            style_probs=style_probs,
            detected_style_idx=top_idx,
            counter_tactic_label=opp.get_counter_tactic_label(),
            action_probs=opp.get_action_probs(),
            dda_enabled=self.dda_enabled and deep_ai_active,
            deep_ai_active=deep_ai_active,
            dda_level=dda_lvl,
            dda_label=dda_label,
            spectator_mode=self.spectator_mode,
            debug_overlay=self.debug_overlay,
            slow_motion=self.slow_motion,
            fps=max(1.0, self.clock.get_fps()) if not self.headless else 60.0,
            ghost_fighter=ghost,
            coach_status=self.coach.get_status(),
            latest_review=self._latest_review,
            game_mode=self.game_mode,
            grapple_aiming=self.input_handler.grapple_aiming,
            grapple_aim_pos=self.input_handler.get_world_mouse_pos(),
            showdown_stage=self.showdown.current_stage.stage_index if self.game_mode == GameMode.SHOWDOWN_PVE else 0,
            showdown_total_stages=self.showdown.total_stages,
            showdown_boss_name=(
                self._current_tower_boss.boss_name
                if (self.tower_mode and self._current_tower_boss is not None)
                else (self.showdown.current_stage.boss_name if self.game_mode == GameMode.SHOWDOWN_PVE else "")
            ),
            boss_adapt_label=(
                self.showdown.habit_profile.get_adaptation_summary()
                if self.game_mode == GameMode.SHOWDOWN_PVE and self.showdown.habit_profile.rounds_observed > 0
                else ""
            ),
            boss_habit_probs=(
                self.showdown.habit_profile.get_style_probs()
                if self.game_mode == GameMode.SHOWDOWN_PVE and self.showdown.habit_profile.rounds_observed > 0
                else (0.25, 0.25, 0.25, 0.25)
            ),
            boss_habit_rounds=(
                self.showdown.habit_profile.rounds_observed
                if self.game_mode == GameMode.SHOWDOWN_PVE
                else 0
            ),
            dojo_step_title=self.dojo.current_step.title if self.game_mode == GameMode.DOJO_TUTORIAL else "",
            dojo_step_hint=self.dojo.current_step.hint if self.game_mode == GameMode.DOJO_TUTORIAL else "",
            dojo_progress=self.dojo.get_progress_label() if self.game_mode == GameMode.DOJO_TUTORIAL else "",
            active_keys=self.input_handler.get_active_key_labels(),
            ready_ticks=self._ready_ticks,
            hero_name=get_hero_spec(self.player_hero_id).name,
            weapon_name=get_weapon_spec(self.player_weapon_id).name,
            player_level=self.showdown.player_level,
            player_xp=self.showdown.player_xp,
            next_level_xp=self.showdown.next_level_xp,
            stage_req_level=self.showdown.current_stage.req_level if self.game_mode == GameMode.SHOWDOWN_PVE else 1,
            level_suppression_gap=self._current_suppression_gap if self.game_mode == GameMode.SHOWDOWN_PVE else 0,
            stage_clear_delay=self._stage_clear_delay,
            dojo_ai_mode_idx=self.dojo_ai_mode_idx,
            dojo_ai_mode_label=DOJO_AI_MODES[self.dojo_ai_mode_idx][1],
            dojo_hero_id=self.player_hero_id,
            dojo_weapon_id=self.player_weapon_id,
            tower_mode=self.tower_mode,
            tower_floor=self.tower_floor,
            tower_cleared_awaiting_exit=self._tower_cleared_awaiting_exit,
            boss_vision_range=self._current_tower_boss.vision_range if (self.tower_mode and self._current_tower_boss is not None) else 430.0,
            boss_counter_tag=self.boss_trainer.latest_plan.counter_tag if self.boss_trainer.latest_plan.rounds_trained > 0 else "",
            tower_affix_label=self._current_tower_boss.affix_label if (self.tower_mode and self._current_tower_boss is not None) else "",
            inventory_count=self.inventory.total_items,
            interact_prompt=self._arena.interact_prompt,
            equipped_jade_ids=tuple(self.inventory.equipped_jades[:MAX_EQUIPPED_SOULJADES]),
            tower_next_floor=self.showdown.tower_next_floor,
            tower_last_status=self.showdown.tower_last_status,
            armor_powders=self.inventory.armor_powders if self.tower_mode else 0,
            tower_min_backtrack_floor=self._tower_min_backtrack_floor if self.tower_mode else 1,
            tower_is_milestone=bool(self.tower_mode and self._current_tower_boss is not None and self._current_tower_boss.is_milestone),
            tower_notice_msg=self._tower_notice_msg if self._tower_notice_ticks > 0 else "",
        )

    # ------------------------------------------------------------------
    # Per-Frame Update
    # ------------------------------------------------------------------
    def _handle_menu_action(self, act_name: str, payload: dict) -> None:
        if act_name != "none":
            self.sound.play("ui_click")
        if act_name == "quit":
            self._running = False
        elif act_name == "open_showdown_hub":
            self._prev_screen = self.screen_state
            self.screens.selected_stage_idx = self.showdown.stage_idx
            self.screen_state = ScreenState.SHOWDOWN_HUB
        elif act_name == "open_showdown_prep":
            idx = int(payload.get("stage_idx", -1))
            target = self.showdown.stage_idx if idx < 0 else idx
            if self.showdown.can_enter_stage(target):
                self.showdown.stage_idx = target
                self.screens.selected_stage_idx = target
                self.screen_state = ScreenState.SHOWDOWN_PREP
            else:
                self.screen_state = ScreenState.SHOWDOWN_HUB
        elif act_name == "select_hero":
            hid = str(payload.get("hero_id", DEFAULT_HERO_ID))
            self.player_hero_id = hid
            self.showdown.selected_hero_id = hid
            self.screens.setup_hero_id = hid
            self.showdown.save_progress()
        elif act_name == "select_weapon":
            wid = str(payload.get("weapon_id", DEFAULT_WEAPON_ID))
            self.player_weapon_id = wid
            self.showdown.selected_weapon_id = wid
            self.screens.setup_weapon_id = wid
            self.showdown.save_progress()
        elif act_name == "launch_showdown_stage":
            idx = int(payload.get("stage_idx", -1))
            if not self.start_showdown_stage(idx):
                self.screen_state = ScreenState.SHOWDOWN_HUB
        elif act_name == "start_tower_resume":
            self.start_tower_mode(resume=True)
        elif act_name == "start_tower_safe":
            safe_fl = max(1, int(payload.get("floor", self.showdown.safe_restart_floor()[0])))
            self.start_tower_mode(start_floor=safe_fl, keep_inventory=False, resume=False)
        elif act_name == "start_tower_fresh":
            self.start_tower_mode(resume=False)
        elif act_name == "start_tower":
            self.start_tower_mode(start_floor=max(1, int(payload.get("floor", 1))), resume=False)
        elif act_name == "loot_take_all":
            self._claim_tower_loot()
        elif act_name == "loot_equip_armor":
            if self._tower_loot_data and self._tower_loot_data.get("armor_rarity") and not self._tower_loot_data.get("armor_taken", False):
                ar = str(self._tower_loot_data["armor_rarity"])
                self._tower_loot_data["armor_taken"] = True
                self._equip_armor_rarity(ar)
                self._set_tower_notice(f"已穿戴 {ar} 品护甲，护甲已满！", 150)
        elif act_name == "loot_swap_weapon":
            self._swap_loot_weapon_into_active()
        elif act_name == "loot_open_bag":
            self._return_to_loot_box = True
            self.screen_state = ScreenState.BACKPACK
        elif act_name in ("loot_continue_next", "portal_confirm_next"):
            self._return_to_loot_box = False
            delta = 1 if act_name == "loot_continue_next" else getattr(self, "_portal_target_delta", 1)
            if delta > 0 and not self._tower_cleared_awaiting_exit:
                self.screen_state = ScreenState.IN_GAME
                return
            if delta < 0 and self.tower_floor <= self._tower_min_backtrack_floor:
                self._set_tower_notice("最多只可向前回退 1 层！", 150)
                self.screen_state = ScreenState.IN_GAME
                return
            target_fl = max(1, self.tower_floor + delta)
            if delta > 0:
                t_st, _gap, _, _ = self.showdown.check_tower_floor_access(target_fl)
                if t_st == "hard_locked":
                    self.screen_state = ScreenState.SHOWDOWN_HUB
                    return
            self._claim_tower_loot()
            self._sync_quick_supplies_from_fighter()
            self.tower_floor = target_fl
            if delta > 0:
                self._tower_frontier_floor = max(self._tower_frontier_floor, target_fl)
            self._portal_target_delta = 1
            self._load_tower_floor()
            self.screen_state = ScreenState.IN_GAME
        elif act_name == "loot_save_exit":
            self._return_to_loot_box = False
            self._save_tower_state_on_exit()
            self.screen_state = ScreenState.SHOWDOWN_HUB
        elif act_name == "save_exit_tower":
            self._save_tower_state_on_exit()
            self.screen_state = ScreenState.SHOWDOWN_HUB
        elif act_name == "jade_equip":
            if self.inventory.equip_jade(str(payload.get("jade_id", ""))):
                self.engine.fighters[0].souljades = tuple(self.inventory.equipped_jades[:MAX_EQUIPPED_SOULJADES])
                self._arena = self.engine.get_snapshot()
                self.showdown.tower_inventory_data = self.inventory.to_dict()
                self.showdown.save_progress()
        elif act_name == "jade_unequip":
            if self.inventory.unequip_jade(str(payload.get("jade_id", ""))):
                self.engine.fighters[0].souljades = tuple(self.inventory.equipped_jades[:MAX_EQUIPPED_SOULJADES])
                self._arena = self.engine.get_snapshot()
                self.showdown.tower_inventory_data = self.inventory.to_dict()
                self.showdown.save_progress()
        elif act_name == "bag_swap_slot":
            self.swap_weapon_slot(int(payload.get("slot_idx", 0)))
            if self.tower_mode:
                self.showdown.tower_inventory_data = self.inventory.to_dict()
                self.showdown.save_progress()
        elif act_name == "bag_equip":
            s_idx = int(payload.get("slot_idx", 0))
            if self.inventory.equip_from_bag(int(payload["bag_idx"]), s_idx):
                if s_idx == self.inventory.active_slot:
                    it = self.inventory.active_weapon
                    if it is not None:
                        f0 = self.engine.fighters[0]
                        f0.weapon_id = it.weapon_id
                        f0.weapon_rarity = it.rarity
                        f0.is_unarmed = False
                        self.player_weapon_id = it.weapon_id
                        self._arena = self.engine.get_snapshot()
                if self.tower_mode:
                    self.showdown.tower_inventory_data = self.inventory.to_dict()
                    self.showdown.save_progress()
        elif act_name == "bag_drop_slot":
            s_idx = int(payload.get("slot_idx", 0))
            if s_idx in (0, 1) and self.inventory.slots[s_idx] is not None:
                it = self.inventory.slots[s_idx]
                self.inventory.slots[s_idx] = None
                f0 = self.engine.fighters[0]
                self.engine.spawn_ground_drop(
                    kind="weapon", floor=f0.floor, x=f0.x + 36.0, y=f0.y,
                    weapon_id=it.weapon_id, rarity=it.rarity, owner_id=0,
                    label=it.display_name,
                )
                if s_idx == self.inventory.active_slot:
                    f0.is_unarmed = True
                    f0.weapon_id = "unarmed"
                self._arena = self.engine.get_snapshot()
                if self.tower_mode:
                    self.showdown.tower_inventory_data = self.inventory.to_dict()
                    self.showdown.save_progress()
        elif act_name == "bag_drop":
            it = self.inventory.drop_from_bag(int(payload["bag_idx"]))
            if it is not None:
                f0 = self.engine.fighters[0]
                self.engine.spawn_ground_drop(
                    kind="weapon", floor=f0.floor, x=f0.x + 36.0, y=f0.y,
                    weapon_id=it.weapon_id, rarity=it.rarity, owner_id=0,
                    label=it.display_name,
                )
                self._arena = self.engine.get_snapshot()
                if self.tower_mode:
                    self.showdown.tower_inventory_data = self.inventory.to_dict()
                    self.showdown.save_progress()
        elif act_name == "bag_use_consumable":
            self._sync_quick_supplies_from_fighter()
            kind, moved, msg = self.inventory.move_bag_consumable_to_quick(int(payload.get("idx", -1)))
            if moved > 0:
                f0 = self.engine.fighters[0]
                f0.heal_charges = self.inventory.heal_pills
                f0.grapple_charges = self.inventory.grapple_spools
                self._tower_heals = self.inventory.heal_pills
                self._tower_grapples = self.inventory.grapple_spools
                self._tower_armor_powders = self.inventory.armor_powders
                self._arena = self.engine.get_snapshot()
                if self.tower_mode:
                    self.showdown.tower_inventory_data = self.inventory.to_dict()
                    self.showdown.save_progress()
            if msg:
                self._set_tower_notice(msg, 180)
        elif act_name == "bag_drop_consumable":
            st = self.inventory.drop_consumable_from_bag(int(payload.get("idx", -1)))
            if st is not None:
                kind = str(st.get("kind", "heal"))
                cnt = int(st.get("count", 1) or 1)
                lbl = CONSUMABLE_LABELS.get(kind, kind)
                f0 = self.engine.fighters[0]
                if kind in ("heal", "grapple"):
                    self.engine.spawn_ground_drop(
                        kind=kind, floor=f0.floor, x=f0.x + 34.0, y=f0.y,
                        amount=cnt, label=f"{lbl}×{cnt}",
                    )
                self._set_tower_notice(f"已丢弃 {lbl} ×{cnt}", 150)
                self._arena = self.engine.get_snapshot()
                if self.tower_mode:
                    self.showdown.tower_inventory_data = self.inventory.to_dict()
                    self.showdown.save_progress()
        elif act_name == "start_showdown":
            self.start_showdown_mode()
        elif act_name == "open_duel_setup":
            self._prev_screen = self.screen_state
            self.screen_state = ScreenState.DUEL_SETUP
        elif act_name == "start_duel":
            self.start_duel_mode(
                ai_mode=payload.get("ai_mode"),
                start_floor=payload.get("start_floor"),
                debug=payload.get("debug"),
                dda=payload.get("dda"),
                spectator=payload.get("spectator"),
                hero_id=payload.get("hero_id"),
                weapon_id=payload.get("weapon_id"),
            )
        elif act_name == "start_dojo":
            self.start_dojo_mode()
        elif act_name == "open_codex":
            self._prev_screen = self.screen_state
            self.screen_state = ScreenState.CODEX
        elif act_name == "open_settings":
            self._prev_screen = self.screen_state
            self.screen_state = ScreenState.SETTINGS
        elif act_name == "back_prev":
            self.screen_state = self._prev_screen
        elif act_name == "back_menu":
            self.screen_state = ScreenState.MAIN_MENU
        elif act_name == "resume":
            if self._return_to_loot_box and self.screen_state == ScreenState.BACKPACK:
                self._return_to_loot_box = False
                self.screen_state = ScreenState.LOOT_BOX
            else:
                self.screen_state = ScreenState.IN_GAME
        elif act_name == "restart":
            self.screen_state = ScreenState.IN_GAME
            self.restart_match()
        elif act_name == "toggle_mute":
            if self.sound.enabled and self.screens.volume > 0.01:
                self.sound.set_volume(0.0)
                self.screens.volume = 0.0
            else:
                self.screens.volume = 0.80
                self.sound.set_volume(0.80)
        elif act_name == "set_volume":
            self.sound.set_volume(float(payload.get("volume", 0.8)))
        elif act_name == "set_auto_aim":
            self.input_handler.auto_aim = bool(payload.get("auto_aim", True))
        elif act_name == "pick_souljade":
            nxt = self.showdown.pick_souljade_and_advance(str(payload.get("jade_id", "")))
            if nxt is not None:
                self._load_showdown_stage()
                self.screen_state = ScreenState.IN_GAME
            elif self.showdown.completed:
                self.screen_state = ScreenState.MAIN_MENU
            else:
                # Hard-locked by level gate (>5 levels short): return to Showdown Hub to grind XP!
                self.screen_state = ScreenState.SHOWDOWN_HUB

    def step_frame(self, events: Optional[List[pygame.event.Event]] = None) -> ArenaSnapshot:
        if events is None:
            events = pygame.event.get()
        if self._tower_notice_ticks > 0:
            self._tower_notice_ticks -= 1
            if self._tower_notice_ticks == 0:
                self._tower_notice_msg = ""
        self._sync_mouse_grab()

        # Non-combat menu / pause / backpack / Souljade screens
        if self.screen_state != ScreenState.IN_GAME:
            # v7.0: Opening BACKPACK during LIVE combat does NOT pause — Boss keeps fighting!
            live_bag = (
                self.screen_state == ScreenState.BACKPACK
                and (not self._arena.match_over)
                and (not self.engine.loot_phase)
                and (not self._tower_cleared_awaiting_exit)
            )
            bag_tick_events: List[CombatEvent] = []
            if live_bag:
                opp = self.current_opponent
                ai_self, ai_seen, cur_a = self.engine.delay_buffer.get_perceived_pair(1, opp.delay_ticks)
                cmd1_live = opp.act(ai_self, ai_seen, cur_a) if self._ready_ticks <= 0 else ActionCommand()
                if self._ready_ticks > 0:
                    self._ready_ticks -= 1
                self._arena, bag_tick_events = self.engine.step(ActionCommand(), cmd1_live)
                if bag_tick_events:
                    self.sound.play_events(bag_tick_events)
                    if isinstance(opp, Fair200msPPOAgent):
                        opp.record_events(bag_tick_events, opp_id=0, ai_id=1)
                self._sync_quick_supplies_from_fighter()
                if self._arena.match_over:
                    self.screen_state = ScreenState.IN_GAME
                    self._sync_mouse_grab()
                    waters, hazards = self.engine.get_active_terrain()
                    self.renderer.render(self._arena, bag_tick_events, self._build_telemetry(), screen=self.screen, waters=waters, hazards=hazards)
                    if not self.headless:
                        pygame.display.flip()
                    return self._arena

            if self.screen_state in (ScreenState.PAUSE, ScreenState.BACKPACK, ScreenState.LOOT_BOX, ScreenState.PORTAL_CONFIRM):
                # Render live/paused arena underneath the translucent overlay
                waters, hazards = self.engine.get_active_terrain()
                self.renderer.render(self._arena, bag_tick_events, self._build_telemetry(), screen=self.screen, waters=waters, hazards=hazards)
            self.screens.render(
                self.screen,
                self.screen_state,
                souljade_choices=self.showdown.current_choices,
                cleared_stage_title=self._cleared_stage_title,
                next_stage_title=self._next_stage_title,
                owned_jades=self.showdown.owned_jades,
                sound_enabled=(self.sound.enabled and self.screens.volume > 0.01),
                game_mode=self.game_mode,
                boss_adapt_label=(
                    self.showdown.habit_profile.get_adaptation_summary()
                    if self.game_mode == GameMode.SHOWDOWN_PVE and self.showdown.habit_profile.rounds_observed > 0
                    else ""
                ),
                showdown_campaign=self.showdown,
                selected_hero_id=self.player_hero_id,
                selected_weapon_id=self.player_weapon_id,
                xp_gained=self.showdown.last_xp_gained,
                leveled_up=self.showdown.last_leveled_up,
                inventory=self.inventory,
                heal_charges=self.engine.fighters[0].heal_charges,
                grapple_charges=self.engine.fighters[0].grapple_charges,
                tower_floor=self.tower_floor,
                tower_mode=self.tower_mode,
                loot_data=(
                    {**(self._tower_loot_data or {}), "portal_delta": getattr(self, "_portal_target_delta", 1)}
                    if self.screen_state == ScreenState.PORTAL_CONFIRM
                    else self._tower_loot_data
                ),
                armor_cur=self.engine.fighters[0].armor,
                armor_max=self.engine.fighters[0].max_armor,
                armor_powders=self.inventory.armor_powders if self.tower_mode else 0,
                live_combat=live_bag,
                backpack_notice=self._tower_notice_msg if self._tower_notice_ticks > 0 else "",
            )
            # F11 fullscreen toggle also works inside menus!
            for ev in events:
                if ev.type == pygame.KEYDOWN and ev.key == pygame.K_F11:
                    self._toggle_fullscreen()
            ma = self.screens.handle_events(
                self.screen_state,
                events,
                souljade_choices=self.showdown.current_choices,
                mouse_pos=None if not self.headless else None,
            )
            self._handle_menu_action(ma.action, ma.payload)
            self._sync_mouse_grab()
            if not self.headless:
                pygame.display.flip()
            return self._arena

        # Active IN_GAME mode
        # Dojo interactive bar clicks + Tab skip shortcut
        if self.game_mode == GameMode.DOJO_TUTORIAL:
            filtered_events = []
            for ev in events:
                if ev.type == pygame.KEYDOWN and ev.key == pygame.K_n:
                    self.dojo.skip_step()
                    if not self.dojo.completed:
                        self._load_dojo_step()
                    continue
                if ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
                    pos = tuple(ev.pos) if hasattr(ev, "pos") else self.input_handler.get_mouse_pos()
                    clicked_dojo = False
                    for rect, act, payload in self.renderer.dojo_buttons:
                        if rect.collidepoint(pos):
                            self.sound.play("ui_click")
                            if act == "dojo_cycle_ai":
                                self.cycle_dojo_ai_mode()
                            elif act == "dojo_hero":
                                self.player_hero_id = str(payload["hero_id"])
                                self.screens.setup_hero_id = self.player_hero_id
                                self._load_dojo_step()
                            elif act == "dojo_weapon":
                                self.player_weapon_id = str(payload["weapon_id"])
                                self.screens.setup_weapon_id = self.player_weapon_id
                                self._load_dojo_step()
                            elif act == "dojo_refill":
                                self.refill_dojo_resources()
                            clicked_dojo = True
                            break
                    if clicked_dojo:
                        continue
                filtered_events.append(ev)
            events = filtered_events

        step_inc = 0.35 if self.slow_motion else 1.0
        will_step_sim = (self._sim_accumulator + step_inc) >= 1.0
        mouse_pos = pygame.mouse.get_pos() if not self.headless else None
        cmd0_human, flags = self.input_handler.process(
            events=events,
            arena=self._arena,
            mouse_pos=mouse_pos,
            will_step_sim=will_step_sim,
            camera_offset=self.renderer.get_camera_offset(),
            panel_open=self.debug_overlay,
        )

        if flags.quit:
            self._running = False
            return self._arena
        if flags.toggle_fullscreen:
            self._toggle_fullscreen()
        if flags.use_armor_powder:
            self._use_armor_powder()
        if flags.toggle_pause:
            self.screen_state = ScreenState.PAUSE
            self._sync_mouse_grab()
            return self._arena
        if flags.toggle_backpack:
            self.screen_state = ScreenState.BACKPACK
            self._sync_mouse_grab()
            return self._arena
        if flags.slot_key is not None and self.game_mode != GameMode.DUEL_1V1:
            self.swap_weapon_slot(flags.slot_key)
        if flags.drop_weapon and self.game_mode != GameMode.DOJO_TUTORIAL:
            self.drop_active_player_weapon()
        if flags.back_to_menu:
            self.screen_state = ScreenState.MAIN_MENU
            return self._arena
        if flags.switch_ai is not None:
            self.switch_ai_mode(flags.switch_ai)
        if flags.toggle_spectator:
            self.spectator_mode = not self.spectator_mode
            self._ready_ticks = 0
            self._spectator_p1.reset()
        if flags.toggle_debug:
            self.debug_overlay = not self.debug_overlay
        if flags.toggle_slowmo:
            self.slow_motion = not self.slow_motion
        if flags.toggle_dda:
            self.dda_enabled = not self.dda_enabled
            fair_agent = self._opponents[AIMode.FAIR_200MS_PPO]
            if isinstance(fair_agent, Fair200msPPOAgent):
                fair_agent.set_dda_enabled(self.dda_enabled)
        if flags.toggle_dojo_ai and self.game_mode == GameMode.DOJO_TUTORIAL:
            self.sound.play("ui_click")
            self.cycle_dojo_ai_mode()
        if flags.dojo_refill and self.game_mode == GameMode.DOJO_TUTORIAL:
            self.sound.play("heal_complete")
            self.refill_dojo_resources()
        if flags.restart:
            self.restart_match()
            self.renderer.render(self._arena, [], self._build_telemetry(), screen=self.screen)
            if not self.headless:
                pygame.display.flip()
            return self._arena
        if flags.open_report and self._latest_report_path:
            report_p = Path(self._latest_report_path).resolve()
            if report_p.is_file() and not self.headless:
                webbrowser.open(report_p.as_uri())

        self._sim_accumulator += step_inc
        tick_events: List[CombatEvent] = []

        if self._sim_accumulator >= 1.0:
            self._sim_accumulator -= 1.0

            if self._arena.match_over:
                # v4.1 Infinite Tower: Boss death spawns glowing 魂冢 (`loot_box`) -> [E] opens LOOT_BOX!
                # Saves checkpoint (`next_floor = tower_floor + 1, status = "cleared"`) immediately & trains Boss silently!
                if self.tower_mode and self._arena.match_winner == 0:
                    if not self._tower_cleared_awaiting_exit:
                        self._tower_cleared_awaiting_exit = True
                        self.engine.loot_phase = True
                        cur_fl = self.engine.fighters[0].floor
                        self.engine._max_unlocked_floor = min(NUM_FLOORS - 1, cur_fl + 1)
                        b = self.engine.fighters[1]
                        dw, dr, dp, ds = roll_boss_loot(self.tower_floor)
                        extra = roll_boss_extra_loot(self.tower_floor)
                        gained, leveled = self.showdown.award_battle_xp(
                            self.engine.stats, won=True, stage_idx=min(5, self.tower_floor - 1)
                        )
                        xp_mult = float(extra.get("xp_mult", 1.0))
                        if xp_mult > 1.0:
                            bonus = int(gained * (xp_mult - 1.0))
                            leveled += self.showdown.grant_bonus_xp(bonus)
                            gained += bonus
                        jade_drop = self.showdown.roll_tower_jade_drop()
                        lb_snap = self.engine.spawn_ground_drop(
                            kind="loot_box", floor=b.floor, x=b.x, y=b.y,
                            weapon_id=dw, rarity=dr, label="十层大关魂冢" if extra["is_milestone"] else "首领魂冢 · 舔包",
                        )
                        self._tower_loot_drop_id = lb_snap.drop_id
                        self._tower_loot_data = {
                            "boss_name": self._current_tower_boss.boss_name if self._current_tower_boss else "首领",
                            "weapon_id": dw,
                            "rarity": dr,
                            "armor_rarity": extra["armor_rarity"],
                            "armor_taken": False,
                            "armor_powders": int(extra["armor_powders"]),
                            "is_milestone": bool(extra["is_milestone"]),
                            "jade_spec": jade_drop,
                            "pills": dp,
                            "spools": ds,
                            "medkit_hp": 320 if extra["is_milestone"] else 220,
                            "xp_gained": gained,
                            "leveled_up": leveled,
                            "taken": False,
                        }
                        # Mark cleared immediately so backtracking NEVER respawns this Boss!
                        self._sync_quick_supplies_from_fighter()
                        self._tower_cleared_floors.add(self.tower_floor)
                        self._tower_frontier_floor = max(self._tower_frontier_floor, self.tower_floor + 1)
                        self.showdown.save_tower_checkpoint(
                            next_floor=max(self.tower_floor + 1, self._tower_frontier_floor),
                            status="cleared",
                            hp=self._tower_hp,
                            heals=self._tower_heals,
                            grapples=self._tower_grapples,
                            inventory_dict=self.inventory.to_dict(),
                            frontier_floor=self._tower_frontier_floor,
                            cleared_floors=sorted(self._tower_cleared_floors),
                            armor=self._tower_armor,
                            armor_powders=self._tower_armor_powders,
                            entry_snapshot=self._tower_entry_snapshot,
                        )
                        # Silent background boss counter-training (NO popup modal!)
                        opp = self.current_opponent
                        self.boss_trainer.submit_round_async(
                            self.showdown.habit_profile,
                            self.engine.stats,
                            gru_style_probs=opp.get_style_probs() if isinstance(opp, Fair200msPPOAgent) else None,
                            player_hero=self.player_hero_id,
                            player_weapon=self.player_weapon_id,
                            sync=self.headless,
                        )
                        self._arena = self.engine.get_snapshot()

                    # Pressing [E] near the Boss tomb opens ScreenState.LOOT_BOX (`舔包`)!
                    if cmd0_human.interact and self._tower_loot_data is not None and not self._tower_loot_data.get("taken", False):
                        f0 = self.engine.fighters[0]
                        for d in self.engine._ground_drops:
                            if d.drop_id == self._tower_loot_drop_id and d.floor == f0.floor:
                                if (d.x - f0.x) ** 2 + (d.y - f0.y) ** 2 <= (INTERACT_RADIUS_PX + 12.0) ** 2:
                                    self.screen_state = ScreenState.LOOT_BOX
                                    self.input_handler.reset()
                                    return self._arena

                    # Pressing [E] near an unlocked ADJACENT portal opens confirmation modal (`PORTAL_CONFIRM`)!
                    # Next floor (+1) is strictly sealed until Boss defeated; lower floor (-1) goes DOWN (-1, never +1!).
                    if cmd0_human.interact:
                        f0 = self.engine.fighters[0]
                        near_drop = any(
                            d.floor == f0.floor
                            and d.kind != "loot_box"
                            and (d.x - f0.x) ** 2 + (d.y - f0.y) ** 2 <= INTERACT_RADIUS_PX ** 2
                            for d in self.engine._ground_drops
                        )
                        if not near_drop:
                            layout = get_floor_layout(f0.floor)
                            for pt in layout.portals:
                                if abs(pt.target_floor - f0.floor) != 1:
                                    continue
                                going_up = (pt.target_floor > f0.floor) or (f0.floor == 7 and self._tower_cleared_awaiting_exit)
                                if going_up and not self._tower_cleared_awaiting_exit:
                                    continue
                                if (not going_up) and self.tower_floor <= self._tower_min_backtrack_floor:
                                    self._set_tower_notice("最多只可向前回退 1 层！", 150)
                                    continue
                                if (pt.x - f0.x) ** 2 + (pt.y - f0.y) ** 2 <= (pt.radius + 28.0) ** 2:
                                    self._portal_target_delta = 1 if going_up else -1
                                    self.screen_state = ScreenState.PORTAL_CONFIRM
                                    self.input_handler.reset()
                                    return self._arena

                    self._arena, tick_events = self.engine.step(cmd0_human, ActionCommand())
                    if tick_events:
                        self.sound.play_events(tick_events)
                        # In Tower mode, FLOOR_CHANGE is strictly mediated via PORTAL_CONFIRM (+1/-1);
                        # ignore raw engine jumps so players can NEVER skip a Boss or backtrack > 1 floor!
                        if any(e.event_type == EventType.FLOOR_CHANGE and e.actor_id == 0 for e in tick_events):
                            f0 = self.engine.fighters[0]
                            parts = next(
                                (e.detail.split("->") for e in tick_events if e.event_type == EventType.FLOOR_CHANGE and e.actor_id == 0 and "->" in e.detail),
                                None,
                            )
                            old_fl = int(parts[0]) if parts else f0.floor
                            delta = 1 if f0.floor > old_fl else -1
                            if (delta > 0 and self._tower_cleared_awaiting_exit) or (delta < 0 and self.tower_floor > self._tower_min_backtrack_floor):
                                self._portal_target_delta = delta
                                self._claim_tower_loot()
                                self._sync_quick_supplies_from_fighter()
                                self.tower_floor = max(1, self.tower_floor + delta)
                                if delta > 0:
                                    self._tower_frontier_floor = max(self._tower_frontier_floor, self.tower_floor)
                                self._load_tower_floor()
                                return self._arena
                    telemetry = self._build_telemetry()
                    waters, hazards = self.engine.get_active_terrain()
                    self.renderer.render(self._arena, tick_events, telemetry, screen=self.screen, waters=waters, hazards=hazards)
                    if not self.headless:
                        pygame.display.flip()
                    return self._arena

                # Classic Showdown progression: dramatic settle delay (~1.6s) before Souljade 3-pick screen!
                if (
                    self.game_mode == GameMode.SHOWDOWN_PVE
                    and self._arena.match_winner == 0
                    and self.showdown.stage_idx + 1 < self.showdown.total_stages
                ):
                    if self._stage_clear_delay <= 0:
                        self._stage_clear_delay = STAGE_CLEAR_DELAY_TICKS
                        # Render first victory settle frame immediately
                        telemetry = self._build_telemetry()
                        self.renderer.render(self._arena, tick_events, telemetry, screen=self.screen)
                        if not self.headless:
                            pygame.display.flip()
                        return self._arena
                    self._stage_clear_delay -= 1
                    if self._stage_clear_delay > 0:
                        telemetry = self._build_telemetry()
                        self.renderer.render(self._arena, tick_events, telemetry, screen=self.screen)
                        if not self.headless:
                            pygame.display.flip()
                        return self._arena

                    st = self.showdown.current_stage
                    nxt_stage = self.showdown.stage_idx + 1
                    opp = self.current_opponent
                    self.showdown.record_stage_clear(
                        self.engine.stats,
                        gru_style_probs=opp.get_style_probs() if isinstance(opp, Fair200msPPOAgent) else None,
                    )
                    self._cleared_stage_title = f"第 {st.stage_index}/{self.showdown.total_stages} 关 · {st.boss_name}"
                    self._next_stage_title = (
                        f"第 {SHOWDOWN_STAGES[nxt_stage].stage_index}/{self.showdown.total_stages} 关 · "
                        f"{SHOWDOWN_STAGES[nxt_stage].boss_name}"
                    )
                    choices = self.showdown.roll_souljade_choices(3)
                    if not choices:
                        # All 9 unique Souljades already owned -> avoid empty picker screen & grant bonus XP!
                        self.showdown.grant_bonus_xp(120)
                        nxt = self.showdown.stage_idx + 1
                        if self.showdown.can_enter_stage(nxt):
                            self.showdown.stage_idx = nxt
                            self.showdown.save_progress()
                            self._load_showdown_stage()
                            self.screen_state = ScreenState.IN_GAME
                        else:
                            self.screen_state = ScreenState.SHOWDOWN_HUB
                        return self._arena
                    self.screens.begin_souljade_pick(SOULJADE_LOCK_TICKS)
                    self.input_handler.reset()
                    self.screen_state = ScreenState.SOULJADE_PICK
                    return self._arena

                if self.game_mode == GameMode.SHOWDOWN_PVE and self._arena.match_winner != 0 and not self._defeat_xp_awarded:
                    self._defeat_xp_awarded = True
                    self.showdown.award_battle_xp(self.engine.stats, won=False, stage_idx=min(5, self.tower_floor - 1) if self.tower_mode else self.showdown.stage_idx)
                    if self.tower_mode:
                        # Died on Floor X -> retry restores EXACT per-floor entry snapshot (NO free full heal!)
                        self._restore_tower_entry_snapshot(self.tower_floor)
                        self.showdown.save_tower_checkpoint(
                            next_floor=self.tower_floor,
                            status="dead",
                            hp=self._tower_hp,
                            heals=self._tower_heals,
                            grapples=self._tower_grapples,
                            inventory_dict=self.inventory.to_dict(),
                            frontier_floor=self._tower_frontier_floor,
                            cleared_floors=sorted(self._tower_cleared_floors),
                            armor=self._tower_armor,
                            armor_powders=self._tower_armor_powders,
                            entry_snapshot=self._tower_entry_snapshot,
                        )
                elif self.game_mode == GameMode.SHOWDOWN_PVE and self._arena.match_winner == 0 and not self._defeat_xp_awarded:
                    # Final Stage 6 victory XP & save
                    self._defeat_xp_awarded = True
                    self.showdown.record_stage_clear(
                        self.engine.stats,
                        gru_style_probs=self.current_opponent.get_style_probs() if isinstance(self.current_opponent, Fair200msPPOAgent) else None,
                    )

                if not self._review_requested_for_match:
                    self._review_requested_for_match = True
                    self._trigger_post_match_review(is_match_final=True)
            elif self._arena.round_over:
                if self._round_pause_ticks <= 0:
                    self._round_pause_ticks = ROUND_END_BANNER_TICKS
                    opp = self.current_opponent
                    if isinstance(opp, Fair200msPPOAgent):
                        opp.on_round_end(ai_won=(self._arena.round_winner == 1))
                else:
                    self._round_pause_ticks -= 1
                    if self._round_pause_ticks == 0:
                        self._arena = self.engine.start_next_round()
                        self._ready_ticks = 0 if (self.headless or self.spectator_mode) else ROUND_READY_GRACE_TICKS
                        self._reset_agents_for_round()
            else:
                opp = self.current_opponent
                if self.spectator_mode:
                    p1_self, p1_seen, cur_a = self.engine.delay_buffer.get_perceived_pair(
                        0, self._spectator_p1.delay_ticks
                    )
                    cmd0 = self._spectator_p1.act(p1_self, p1_seen, cur_a)
                else:
                    cmd0 = cmd0_human

                if self._ready_ticks > 0:
                    self._ready_ticks -= 1
                    cmd1 = ActionCommand()
                else:
                    ai_self, ai_seen, cur_a = self.engine.delay_buffer.get_perceived_pair(
                        1, opp.delay_ticks
                    )
                    cmd1 = opp.act(ai_self, ai_seen, cur_a)

                # Live-combat Tower portal guard: NEVER teleport out mid-fight to orphan the Boss!
                # UP (+1) is strictly locked while Boss is alive; DOWN (-1) opens PORTAL_CONFIRM -> floor - 1.
                if self.tower_mode and not self.spectator_mode and cmd0_human.interact:
                    f0 = self.engine.fighters[0]
                    near_drop = any(
                        d.floor == f0.floor
                        and d.kind != "loot_box"
                        and (d.x - f0.x) ** 2 + (d.y - f0.y) ** 2 <= INTERACT_RADIUS_PX ** 2
                        for d in self.engine._ground_drops
                    )
                    if not near_drop:
                        for pt in get_floor_layout(f0.floor).portals:
                            if abs(pt.target_floor - f0.floor) != 1:
                                continue
                            going_up = pt.target_floor > f0.floor
                            if going_up and not self._tower_cleared_awaiting_exit:
                                continue
                            if (not going_up) and self.tower_floor <= self._tower_min_backtrack_floor:
                                self._set_tower_notice("最多只可向前回退 1 层！", 150)
                                continue
                            if (pt.x - f0.x) ** 2 + (pt.y - f0.y) ** 2 <= (pt.radius + 28.0) ** 2:
                                self._portal_target_delta = 1 if going_up else -1
                                self.screen_state = ScreenState.PORTAL_CONFIRM
                                self.input_handler.reset()
                                return self._arena

                # In Tower mode, suppress raw engine portal teleport inside live combat (mediated by PORTAL_CONFIRM!)
                if self.tower_mode and cmd0.interact:
                    f0 = self.engine.fighters[0]
                    on_portal = any(
                        (pt.x - f0.x) ** 2 + (pt.y - f0.y) ** 2 <= (pt.radius + 28.0) ** 2
                        for pt in get_floor_layout(f0.floor).portals
                    )
                    if on_portal:
                        cmd0 = ActionCommand(
                            move_dir=cmd0.move_dir, combat=cmd0.combat, world_move=cmd0.world_move,
                            aim_angle=cmd0.aim_angle, grapple_target=cmd0.grapple_target,
                            interact=False, attack_variant=cmd0.attack_variant,
                        )

                self._arena, tick_events = self.engine.step(cmd0, cmd1)
                if self.tower_mode:
                    self._sync_quick_supplies_from_fighter()
                if tick_events:
                    self.sound.play_events(tick_events)
                    if isinstance(opp, Fair200msPPOAgent):
                        opp.record_events(tick_events, opp_id=0, ai_id=1)

                # Dojo tutorial: keep player immortal; only auto-advance steps when AI drill active!
                if self.game_mode == GameMode.DOJO_TUTORIAL:
                    if self.engine.fighters[0].hp < 400.0:
                        self.engine.fighters[0].hp = 900.0
                    if self.engine.fighters[1].hp < 250.0:
                        self.engine.fighters[1].hp = 850.0
                    if self.dojo_ai_mode_idx != 0 and tick_events and self.dojo.observe_events(tick_events):
                        self.sound.play("heal_complete")
                        if not self.dojo.completed:
                            self._load_dojo_step()

        telemetry = self._build_telemetry()
        waters, hazards = self.engine.get_active_terrain()
        self.renderer.render(self._arena, tick_events, telemetry, screen=self.screen, waters=waters, hazards=hazards)
        if not self.headless:
            pygame.display.flip()
        return self._arena

    def run(self) -> None:
        try:
            while self._running:
                self.step_frame()
                self.clock.tick(TICK_RATE)
        finally:
            try:
                pygame.event.set_grab(False)
            except pygame.error:
                pass
            pygame.quit()


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="永劫无间2D · BLADE-MIND v4.0")
    parser.add_argument("--mode", choices=("menu", "duel", "showdown", "tower", "dojo"), default="menu")
    parser.add_argument("--ai", choices=("fsm", "cheat", "ppo"), default="ppo")
    parser.add_argument("--floor", type=int, choices=tuple(range(NUM_FLOORS)), default=0)
    parser.add_argument("--spectator", action="store_true")
    parser.add_argument("--debug", action="store_true")
    parser.add_argument("--slowmo", action="store_true")
    parser.add_argument("--no-dda", action="store_true")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> None:
    args = parse_args(argv)
    mode_map = {"fsm": AIMode.RULE_FSM, "cheat": AIMode.CHEAT_0MS, "ppo": AIMode.FAIR_200MS_PPO}
    start_screen = ScreenState.MAIN_MENU if args.mode == "menu" else ScreenState.IN_GAME
    gm = {
        "menu": GameMode.DUEL_1V1,
        "duel": GameMode.DUEL_1V1,
        "showdown": GameMode.SHOWDOWN_PVE,
        "tower": GameMode.SHOWDOWN_PVE,
        "dojo": GameMode.DOJO_TUTORIAL,
    }[args.mode]
    app = GameApp(
        ai_mode=mode_map[args.ai],
        spectator=args.spectator,
        debug_overlay=args.debug,
        slow_motion=args.slowmo,
        dda_enabled=not args.no_dda,
        start_screen=start_screen,
        game_mode=gm,
        start_floor=args.floor,
    )
    if args.mode == "tower":
        app.start_tower_mode(resume=True)
    elif args.mode == "showdown":
        app.start_showdown_mode()
    elif args.mode == "dojo":
        app.start_dojo_mode()
    app.run()


if __name__ == "__main__":
    main()
