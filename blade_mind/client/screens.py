"""Full real-game Xuan-paper ink UI screens: Main Menu, Duel Setup, Codex, Settings, Pause & Souljade Pick."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pygame

from blade_mind.client.input_handler import resolve_key_with_scancode
from blade_mind.client.renderer import get_font, wrap_cjk_text
from blade_mind.core.config import COLOR_PALETTE, WINDOW_HEIGHT, WINDOW_WIDTH
from blade_mind.core.types import AIMode, GameMode, ScreenState, SouljadeSpec
from blade_mind.core.world_map import FLOOR_LAYOUTS, NUM_FLOORS
from blade_mind.engine.showdown import SHOWDOWN_STAGES, SOULJADE_CATALOG

C = COLOR_PALETTE


@dataclass
class MenuAction:
    """User action emitted by a UI screen (handled cleanly by GameApp)."""

    action: str = "none"
    payload: Dict[str, Any] = field(default_factory=dict)


@dataclass
class _Leaf:
    x: float
    y: float
    vx: float
    vy: float
    angle: float
    spin: float
    size: float


class GameScreens:
    """Renders and processes mouse/keyboard events for all non-combat real-game screens."""

    def __init__(self) -> None:
        self._frame: int = 0
        self._mouse_pos: Tuple[int, int] = (WINDOW_WIDTH // 2, WINDOW_HEIGHT // 2)
        self._bg_cache: Optional[pygame.Surface] = None
        self._dim_cache: Optional[pygame.Surface] = None
        self._leaf_layer: Optional[pygame.Surface] = None
        rng = random.Random(2026)
        self._leaves: List[_Leaf] = [
            _Leaf(
                x=rng.uniform(0, WINDOW_WIDTH),
                y=rng.uniform(0, WINDOW_HEIGHT),
                vx=rng.uniform(-0.7, -0.2),
                vy=rng.uniform(0.35, 0.9),
                angle=rng.uniform(0, math.tau),
                spin=rng.uniform(-0.03, 0.03),
                size=rng.uniform(9, 17),
            )
            for _ in range(18)
        ]

        # Pre-match Duel Setup configuration state
        self.setup_ai_mode: AIMode = AIMode.FAIR_200MS_PPO
        self.setup_floor: int = 0
        self.setup_debug: bool = True
        self.setup_dda: bool = True
        self.setup_spectator: bool = False

        # Settings configuration state
        self.volume: float = 0.80
        self.auto_aim: bool = True
        self.default_slowmo: bool = False

        # Dynamic clickable button registry rebuilt each render frame
        self._buttons: List[Tuple[pygame.Rect, str, Dict[str, Any]]] = []

    def _get_menu_bg(self) -> pygame.Surface:
        if self._bg_cache is not None:
            return self._bg_cache
        surf = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT))
        surf.fill(C["paper_bg"])
        # Procedural xuan-paper texture: fibres, grain and ink-wash blotches
        tex = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT), pygame.SRCALPHA)
        trng = random.Random(7)
        for _ in range(26):
            bx = trng.choice((trng.uniform(0, 260), trng.uniform(WINDOW_WIDTH - 260, WINDOW_WIDTH), trng.uniform(0, WINDOW_WIDTH)))
            by = trng.uniform(0, WINDOW_HEIGHT)
            br = trng.uniform(50, 150)
            for k in range(5, 0, -1):
                pygame.draw.circle(tex, (168, 158, 140, 7), (int(bx), int(by)), int(br * k / 5))
        for _ in range(900):
            fx, fy = trng.uniform(0, WINDOW_WIDTH), trng.uniform(0, WINDOW_HEIGHT)
            fa, fl = trng.uniform(0, math.tau), trng.uniform(5, 22)
            col = (150, 135, 110, trng.randint(10, 26)) if trng.random() < 0.7 else (255, 252, 242, trng.randint(18, 42))
            pygame.draw.line(tex, col, (fx, fy), (fx + math.cos(fa) * fl, fy + math.sin(fa) * fl), 1)
        for _ in range(1600):
            gx, gy = trng.uniform(0, WINDOW_WIDTH), trng.uniform(0, WINDOW_HEIGHT)
            tex.set_at((int(gx), int(gy)), (140, 128, 108, trng.randint(12, 34)))
        surf.blit(tex, (0, 0))

        # Distant ink-wash mountain silhouettes
        mtn = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT), pygame.SRCALPHA)
        pts1 = [(0, 560), (140, 440), (320, 495), (540, 390), (760, 470), (980, 370), (1160, 450), (1280, 410), (1280, 720), (0, 720)]
        pts2 = [(0, 620), (210, 520), (430, 575), (670, 485), (900, 545), (1120, 490), (1280, 540), (1280, 720), (0, 720)]
        pygame.draw.polygon(mtn, (170, 162, 148, 52), pts1)
        mist = pygame.Surface((WINDOW_WIDTH, 90), pygame.SRCALPHA)
        for my in range(90):
            ma = int(46 * math.sin(math.pi * my / 90))
            pygame.draw.line(mist, (249, 246, 240, ma), (0, my), (WINDOW_WIDTH, my))
        mtn.blit(mist, (0, 470))
        pygame.draw.polygon(mtn, (130, 124, 114, 65), pts2)
        for bx in (42, 68, 1212, 1238):
            pygame.draw.line(mtn, (74, 114, 86, 48), (bx, 0), (bx + 12, WINDOW_HEIGHT), 4)
            for ny in range(70, WINDOW_HEIGHT, 96):
                pygame.draw.line(mtn, (52, 86, 64, 64), (bx - 5, ny), (bx + 14, ny), 2)
        pygame.draw.rect(mtn, (*C["ink_light"], 140), (18, 18, WINDOW_WIDTH - 36, WINDOW_HEIGHT - 36), 2, border_radius=8)
        pygame.draw.rect(mtn, (*C["ink_light"], 85), (26, 26, WINDOW_WIDTH - 52, WINDOW_HEIGHT - 52), 1, border_radius=6)
        surf.blit(mtn, (0, 0))
        self._bg_cache = surf
        return surf

    def _draw_leaves(self, screen: pygame.Surface) -> None:
        # Reuse a single small-overhead surface instead of reallocating 1280x720 SRCALPHA every frame.
        if self._leaf_layer is None:
            self._leaf_layer = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT), pygame.SRCALPHA)
        layer = self._leaf_layer
        layer.fill((0, 0, 0, 0))
        for lf in self._leaves:
            lf.x += lf.vx
            lf.y += lf.vy
            lf.angle += lf.spin
            if lf.x < -30:
                lf.x = WINDOW_WIDTH + 20
            if lf.y > WINDOW_HEIGHT + 30:
                lf.y = -20
                lf.x = (lf.x + 217) % WINDOW_WIDTH
            ca, sa = math.cos(lf.angle), math.sin(lf.angle)
            s = lf.size
            pts = [
                (lf.x + ca * s, lf.y + sa * s),
                (lf.x - sa * s * 0.28, lf.y + ca * s * 0.28),
                (lf.x - ca * s, lf.y - sa * s),
                (lf.x + sa * s * 0.28, lf.y - ca * s * 0.28),
            ]
            pygame.draw.polygon(layer, (74, 126, 92, 95), pts)
        screen.blit(layer, (0, 0))

    def _draw_text(
        self,
        surf: pygame.Surface,
        text: str,
        size: int,
        color: Tuple[int, int, int],
        pos: Tuple[int, int],
        anchor: str = "topleft",
        kind: str = "ui",
        bold: bool = False,
    ) -> pygame.Rect:
        font = get_font(size, kind, bold)
        img = font.render(text, True, color)
        r = img.get_rect()
        setattr(r, anchor, pos)
        surf.blit(img, r)
        return r

    def _wrap_text(self, text: str, size: int, max_w: int, kind: str = "ui", max_lines: int = 4) -> List[str]:
        return wrap_cjk_text(text, size, max_w, kind=kind, max_lines=max_lines)

    def _reg_btn(
        self,
        screen: pygame.Surface,
        rect: pygame.Rect,
        label: str,
        action: str,
        payload: Optional[Dict[str, Any]] = None,
        primary: bool = False,
        selected: bool = False,
        accent: Optional[Tuple[int, int, int]] = None,
        font_size: int = 16,
    ) -> None:
        self._buttons.append((rect, action, payload or {}))
        hover = rect.collidepoint(self._mouse_pos)
        if primary:
            bg = C["vermilion"] if not hover else (196, 64, 46)
            fg = C["paper_card"]
            border = C["vermilion"]
        elif selected:
            bg = C["ink_dark"]
            fg = C["paper_card"]
            border = C["ink_dark"]
        else:
            bg = (255, 252, 245) if hover else C["paper_card"]
            fg = C["ink_dark"]
            border = C["vermilion"] if hover else C["ink_light"]
        pygame.draw.rect(screen, bg, rect, border_radius=3)
        pygame.draw.rect(screen, border, rect, 2 if (hover or primary or selected) else 1, border_radius=3)
        if hover and not (primary or selected):
            pygame.draw.line(screen, C["vermilion"], (rect.x + 14, rect.bottom - 5), (rect.right - 14, rect.bottom - 5), 2)
        self._draw_text(screen, label, font_size, fg, rect.center, "center", "ui", bold=(primary or selected or hover))

    # ------------------------------------------------------------------
    # Event Dispatch (IME-proof physical scancode fallback!)
    # ------------------------------------------------------------------
    def handle_events(
        self,
        state: ScreenState,
        events: Sequence[pygame.event.Event],
        souljade_choices: Sequence[SouljadeSpec] = (),
        mouse_pos: Optional[Tuple[int, int]] = None,
    ) -> MenuAction:
        if mouse_pos is not None:
            self._mouse_pos = mouse_pos
        else:
            try:
                self._mouse_pos = pygame.mouse.get_pos()
            except pygame.error:
                pass

        for ev in events:
            if ev.type == pygame.QUIT:
                return MenuAction("quit")
            if ev.type == pygame.MOUSEMOTION and hasattr(ev, "pos"):
                self._mouse_pos = tuple(ev.pos)  # type: ignore[assignment]
            if ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
                pos = tuple(ev.pos) if hasattr(ev, "pos") else self._mouse_pos
                self._mouse_pos = pos  # type: ignore[assignment]
                for rect, act, payload in self._buttons:
                    if rect.collidepoint(pos):
                        return self._apply_internal_or_emit(act, payload)
            if ev.type == pygame.KEYDOWN:
                k = resolve_key_with_scancode(ev)
                if state == ScreenState.MAIN_MENU:
                    if k == pygame.K_1:
                        return MenuAction("start_showdown")
                    if k == pygame.K_2:
                        return MenuAction("open_duel_setup")
                    if k == pygame.K_3:
                        return MenuAction("start_dojo")
                    if k == pygame.K_ESCAPE:
                        return MenuAction("quit")
                elif state == ScreenState.DUEL_SETUP:
                    if k == pygame.K_RETURN:
                        return self._emit_start_duel()
                    if k == pygame.K_ESCAPE:
                        return MenuAction("back_menu")
                elif state in (ScreenState.CODEX, ScreenState.SETTINGS):
                    if k == pygame.K_ESCAPE:
                        return MenuAction("back_prev")
                elif state == ScreenState.PAUSE:
                    if k == pygame.K_ESCAPE:
                        return MenuAction("resume")
                    if k == pygame.K_r:
                        return MenuAction("restart")
                    if k == pygame.K_m:
                        return MenuAction("back_menu")
                elif state == ScreenState.SOULJADE_PICK:
                    idx_map = {pygame.K_1: 0, pygame.K_2: 1, pygame.K_3: 2}
                    if k in idx_map and idx_map[k] < len(souljade_choices):
                        return MenuAction("pick_souljade", {"jade_id": souljade_choices[idx_map[k]].jade_id})

        return MenuAction("none")

    def _emit_start_duel(self) -> MenuAction:
        return MenuAction(
            "start_duel",
            {
                "ai_mode": self.setup_ai_mode,
                "start_floor": self.setup_floor,
                "debug": self.setup_debug,
                "dda": self.setup_dda,
                "spectator": self.setup_spectator,
            },
        )

    def _apply_internal_or_emit(self, act: str, payload: Dict[str, Any]) -> MenuAction:
        if act == "setup_ai":
            self.setup_ai_mode = payload["mode"]
            return MenuAction("ui_click")
        if act == "setup_floor":
            self.setup_floor = int(payload["floor"])
            return MenuAction("ui_click")
        if act == "setup_toggle":
            key = payload["key"]
            if key == "debug":
                self.setup_debug = not self.setup_debug
            elif key == "dda":
                self.setup_dda = not self.setup_dda
            elif key == "spectator":
                self.setup_spectator = not self.setup_spectator
            return MenuAction("ui_click")
        if act == "launch_duel":
            return self._emit_start_duel()
        if act == "set_vol":
            self.volume = float(payload["vol"])
            return MenuAction("set_volume", {"volume": self.volume})
        if act == "toggle_auto_aim":
            self.auto_aim = not self.auto_aim
            return MenuAction("set_auto_aim", {"auto_aim": self.auto_aim})
        if act == "toggle_default_slowmo":
            self.default_slowmo = not self.default_slowmo
            return MenuAction("ui_click")
        return MenuAction(act, payload)

    # ------------------------------------------------------------------
    # Screen Renderers
    # ------------------------------------------------------------------
    def render(
        self,
        screen: pygame.Surface,
        state: ScreenState,
        *,
        souljade_choices: Sequence[SouljadeSpec] = (),
        cleared_stage_title: str = "",
        next_stage_title: str = "",
        owned_jades: Sequence[str] = (),
        sound_enabled: bool = True,
        game_mode: GameMode = GameMode.DUEL_1V1,
        boss_adapt_label: str = "",
    ) -> None:
        self._frame += 1
        self._buttons = []
        if state == ScreenState.MAIN_MENU:
            self._render_main_menu(screen)
        elif state == ScreenState.DUEL_SETUP:
            self._render_duel_setup(screen)
        elif state == ScreenState.CODEX:
            self._render_codex(screen)
        elif state == ScreenState.SETTINGS:
            self._render_settings(screen)
        elif state == ScreenState.PAUSE:
            self._render_pause_overlay(screen, sound_enabled=sound_enabled, game_mode=game_mode)
        elif state == ScreenState.SOULJADE_PICK:
            self._render_souljade_pick(
                screen, souljade_choices, cleared_stage_title, next_stage_title, owned_jades, boss_adapt_label
            )

    def _render_main_menu(self, screen: pygame.Surface) -> None:
        screen.blit(self._get_menu_bg(), (0, 0))
        self._draw_leaves(screen)

        self._draw_text(screen, "永 劫 无 间 2D", 68, C["ink_dark"], (WINDOW_WIDTH // 2 - 28, 82), "center", "brush", True)
        seal = pygame.Rect(WINDOW_WIDTH // 2 + 236, 52, 54, 54)
        pygame.draw.rect(screen, C["red_parry"], seal, border_radius=6)
        pygame.draw.rect(screen, C["paper_card"], seal.inflate(-8, -8), 2, border_radius=4)
        self._draw_text(screen, "刃", 32, C["paper_card"], seal.center, "center", "brush", True)

        self._draw_text(
            screen,
            "NARAKA 2D · BLADE-MIND v2.5  ·  大尺度六层落日武阁 · 200ms 公平延迟 · 跨关习战首领",
            16,
            C["ink_mid"],
            (WINDOW_WIDTH // 2, 146),
            "center",
            "ui",
            True,
        )

        n_stages = len(SHOWDOWN_STAGES)
        cards = [
            (
                "征",
                "征神之路 · 落日武阁",
                f"{NUM_FLOORS} 层 {n_stages} 关 · PVE",
                "从竹林庭院一路登顶飞檐天台。你的出招习惯会被后续首领习得并针对反制，争夺剑意碑与九大魂玉三选一。",
                ("六层大地图 · 闪避空间倍增", "前置操作反哺 · 自适应首领", "破罡处决 · 九大魂玉构筑"),
                "入阁闯关",
                "快捷键 1",
                "start_showdown",
            ),
            (
                "剑",
                "论剑台 · 1v1 博弈",
                "三档 AI 对照",
                "与规则 FSM、0ms 读指令作弊 AI、200ms 公平深度 AI（PPO+GRU）同台过招，按 F2 看 200ms 延迟虚影与战报。",
                ("FSM / 0ms 作弊 / 200ms PPO", "六大地图任选 · 镜头跟随", "GRU 流派识别 · 战报复盘"),
                "配置对手",
                "快捷键 2",
                "open_duel_setup",
            ),
            (
                "试",
                "武道试招 · 极速道场",
                "30 秒上手教学",
                "四步亲手练通核心博弈：真·蓝霸体顶平 A、红光振刀处决、蓄转闪骗振、二段 Q 飞索瞄准与进楼打药。",
                ("蓝霸体顶平 A · 红振处决", "蓄转闪骗振 · 飞索瞄准", "进楼打药 · 零压力练习"),
                "开始试招",
                "快捷键 3",
                "start_dojo",
            ),
        ]
        card_w, card_h, gap = 352, 364, 28
        start_x = (WINDOW_WIDTH - (3 * card_w + 2 * gap)) // 2
        card_y = 204
        for idx, (glyph, title, badge, desc, feats, cta, hotkey, act) in enumerate(cards):
            r = pygame.Rect(start_x + idx * (card_w + gap), card_y, card_w, card_h)
            self._buttons.append((r, act, {}))
            hover = r.collidepoint(self._mouse_pos)
            dr = r.move(0, -4 if hover else 0)
            pygame.draw.rect(screen, C["ink_wash"], dr.move(5, 6), border_radius=4)
            pygame.draw.rect(screen, (255, 253, 248) if hover else C["paper_card"], dr, border_radius=4)
            pygame.draw.rect(screen, C["vermilion"] if hover else C["ink_light"], dr, 2 if hover else 1, border_radius=4)
            pygame.draw.line(screen, C["vermilion"], (dr.x + 20, dr.y + 14), (dr.right - 20, dr.y + 14), 2)
            seal = pygame.Rect(dr.x + 20, dr.y + 30, 40, 40)
            pygame.draw.rect(screen, C["vermilion"], seal, border_radius=3)
            pygame.draw.rect(screen, C["paper_card"], seal.inflate(-7, -7), 1, border_radius=2)
            self._draw_text(screen, glyph, 24, C["paper_card"], seal.center, "center", "brush", True)
            self._draw_text(screen, badge, 13, C["vermilion"], (seal.right + 14, seal.centery), "midleft", "ui", True)
            self._draw_text(screen, hotkey, 12, C["ink_light"], (dr.right - 20, seal.centery), "midright", "ui")
            self._draw_text(screen, title, 27, C["ink_dark"], (dr.x + 20, dr.y + 92), "topleft", "brush", True)
            pygame.draw.line(screen, C["ink_wash"], (dr.x + 20, dr.y + 138), (dr.right - 20, dr.y + 138), 1)
            yy = dr.y + 154
            for ln in self._wrap_text(desc, 15, dr.w - 40, "ui", 3):
                self._draw_text(screen, ln, 15, C["ink_mid"], (dr.x + 20, yy), "topleft")
                yy += 24
            fy = dr.y + 236
            pygame.draw.line(screen, C["ink_wash"], (dr.x + 20, fy - 12), (dr.right - 20, fy - 12), 1)
            for feat in feats:
                pygame.draw.rect(screen, C["vermilion"], (dr.x + 20, fy + 5, 6, 6), border_radius=1)
                self._draw_text(screen, feat, 13, C["ink_mid"], (dr.x + 36, fy), "topleft")
                fy += 23
            cta_y = dr.bottom - 44
            cta_r = self._draw_text(screen, cta, 19, C["vermilion"] if hover else C["ink_dark"], (dr.x + 20, cta_y), "midleft", "brush", True)
            ax = cta_r.right + 12 + (4 if hover else 0)
            pygame.draw.line(screen, C["vermilion"], (ax, cta_y), (ax + 26, cta_y), 2)
            pygame.draw.lines(screen, C["vermilion"], False, [(ax + 18, cta_y - 5), (ax + 27, cta_y), (ax + 18, cta_y + 5)], 2)
            pygame.draw.line(screen, C["vermilion"] if hover else C["ink_wash"], (dr.x + 20, cta_y + 18), (dr.right - 20, cta_y + 18), 2 if hover else 1)

        by = 602
        self._reg_btn(screen, pygame.Rect(310, by, 200, 44), "剑谱图鉴 · 出招表", "open_codex", font_size=15)
        self._reg_btn(screen, pygame.Rect(540, by, 200, 44), "系统设置 · 音量/辅助", "open_settings", font_size=15)
        self._reg_btn(screen, pygame.Rect(770, by, 200, 44), "退出江湖 [ESC]", "quit", font_size=15)

        self._draw_text(
            screen,
            "操作速览：WASD 走位 · 左键白刀三连/长按真蓝霸体 · 右键红振 · 空格蓄转闪 · Q 瞄准飞索再左键发射 · C 凝血丸 · F 拆火 · V 觉醒 · ESC 暂停",
            12,
            C["ink_mid"],
            (WINDOW_WIDTH // 2, 678),
            "center",
        )

    def _render_duel_setup(self, screen: pygame.Surface) -> None:
        screen.blit(self._get_menu_bg(), (0, 0))
        self._draw_leaves(screen)
        panel = pygame.Rect(160, 48, 960, 624)
        pygame.draw.rect(screen, C["ink_wash"], panel.move(5, 6), border_radius=4)
        pygame.draw.rect(screen, C["paper_card"], panel, border_radius=4)
        pygame.draw.rect(screen, C["ink_mid"], panel, 1, border_radius=4)
        pygame.draw.rect(screen, C["ink_wash"], panel.inflate(-10, -10), 1, border_radius=3)

        self._draw_text(screen, "论剑台 · 1v1 备战配置", 36, C["ink_dark"], (panel.centerx, panel.y + 40), "center", "brush", True)
        pygame.draw.line(screen, C["ink_light"], (panel.x + 40, panel.y + 76), (panel.right - 40, panel.y + 76), 1)

        self._draw_text(screen, "一、选择对弈 AI 档位（实战中仍可按 1/2/3 实时切换）", 15, C["ink_dark"], (panel.x + 48, panel.y + 92), "topleft", "ui", True)
        ai_opts = [
            (AIMode.RULE_FSM, "1 传统规则 FSM (200ms)", C["ink_mid"]),
            (AIMode.CHEAT_0MS, "2 0ms 读指令作弊 AI", C["red_parry"]),
            (AIMode.FAIR_200MS_PPO, "3 200ms 公平深度 AI (PPO+GRU)", C["blue_focus"]),
        ]
        for idx, (mode, lab, acc) in enumerate(ai_opts):
            r = pygame.Rect(panel.x + 48 + idx * 294, panel.y + 122, 276, 48)
            self._reg_btn(screen, r, lab, "setup_ai", {"mode": mode}, selected=(self.setup_ai_mode == mode), accent=acc, font_size=14)

        self._draw_text(screen, "二、选择开局地图（六层「落日武阁」可随时进门/上下楼梯跨层拉扯）", 15, C["ink_dark"], (panel.x + 48, panel.y + 188), "topleft", "ui", True)
        for fid in range(NUM_FLOORS):
            fl = FLOOR_LAYOUTS[fid]
            col, row = fid % 3, fid // 3
            r = pygame.Rect(panel.x + 48 + col * 294, panel.y + 218 + row * 54, 276, 44)
            self._reg_btn(screen, r, fl.name_cn, "setup_floor", {"floor": fid}, selected=(self.setup_floor == fid), accent=C["p1_accent"], font_size=14)

        self._draw_text(screen, "三、演示与辅助开关", 15, C["ink_dark"], (panel.x + 48, panel.y + 340), "topleft", "ui", True)
        toggles = [
            ("debug", f"F2 200ms 延迟虚影透视：{'开启' if self.setup_debug else '关闭'}", self.setup_debug, C["blue_focus"]),
            ("dda", f"F4 DDA 智能心流调难：{'开启' if self.setup_dda else '关闭'}", self.setup_dda, C["hp_green"]),
            ("spectator", f"F1 AI vs AI 自动观战：{'开启' if self.setup_spectator else '关闭'}", self.setup_spectator, C["awaken_flame"]),
        ]
        for idx, (key, lab, on, acc) in enumerate(toggles):
            r = pygame.Rect(panel.x + 48 + idx * 294, panel.y + 370, 276, 46)
            self._reg_btn(screen, r, lab, "setup_toggle", {"key": key}, selected=on, accent=acc, font_size=14)

        info = pygame.Rect(panel.x + 48, panel.y + 440, panel.w - 96, 66)
        pygame.draw.rect(screen, C["paper_panel"], info, border_radius=4)
        pygame.draw.rect(screen, C["ink_light"], info, 1, border_radius=4)
        self._draw_text(
            screen,
            "核心公平定理：蓝霸体释放前摇 14 帧(233ms) < 200ms 人类反应延迟 + 4 帧红振前摇(267ms)",
            14,
            C["ink_dark"],
            (info.centerx, info.y + 20),
            "center",
            "ui",
            True,
        )
        self._draw_text(
            screen,
            "0ms 作弊 AI 松手瞬间必振且完全骗不到；200ms 公平 AI 必须预判节奏，能被「蓄转闪」真实骗振！",
            13,
            C["ink_mid"],
            (info.centerx, info.y + 45),
            "center",
        )

        self._reg_btn(screen, pygame.Rect(panel.centerx - 220, panel.bottom - 72, 190, 46), "返回主页 [ESC]", "back_menu")
        self._reg_btn(screen, pygame.Rect(panel.centerx + 30, panel.bottom - 72, 210, 46), "登台论剑 [Enter]", "launch_duel", primary=True, font_size=18)

    def _render_codex(self, screen: pygame.Surface) -> None:
        screen.blit(self._get_menu_bg(), (0, 0))
        panel = pygame.Rect(58, 34, 1164, 652)
        pygame.draw.rect(screen, C["paper_card"], panel, border_radius=4)
        pygame.draw.rect(screen, C["ink_mid"], panel, 1, border_radius=4)
        pygame.draw.rect(screen, C["ink_wash"], panel.inflate(-10, -10), 1, border_radius=3)
        self._draw_text(screen, "太刀剑谱 · 真永劫机制与九大魂玉图鉴", 32, C["ink_dark"], (panel.centerx, panel.y + 32), "center", "brush", True)
        pygame.draw.line(screen, C["ink_light"], (panel.x + 30, panel.y + 62), (panel.right - 30, panel.y + 62), 1)

        lx = panel.x + 30
        self._draw_text(screen, "一、真·永劫太刀核心博弈", 16, C["vermilion"], (lx, panel.y + 76), "topleft", "ui", True)
        rules = [
            ("白刀三连（左键/J）", "白1 → 白2 → 蓝3！前两段克红振，第三段带蓝霸体可被振刀。"),
            ("真·蓝霸体蓄力（长按左键）", "蓄力 0.08s 即刻亮蓝光，免疫白刀与飞索打断！0.53s 叮进 1.0，1.1s 双响进 2.0。"),
            ("红光振刀与处决（右键/K）", "克制所有蓝霸体（含白3/蓝1/蓝2），振中顿帧缴械破罡，左键突进处决！"),
            ("蓄转闪骗振（蓄力中按空格）", "蓝蓄诱导红振后立刻闪避取消，反手白刀重惩空振后摇！"),
            ("二段式 Q 飞索（3 线轴 · 420px）", "按 Q 显射程圆环与激光线 → 左键点目标发射（右键或再按 Q 取消）。"),
            ("凝血丸 (C) · 拆火 (F) · 觉醒 (V)", "C 读条回 320 血；F 无敌震退拆火；满怒 V 震飞破蓝并开启 8s 觉醒。"),
            ("六层落日武阁 · 剑意碑与竹林", "0F 庭院 → 1F 正厅 → 2F 雅阁 → 3F 回廊 → 4F 演武场 → 5F 天台；夺剑意碑享 8s 增伤回精！"),
            ("跨关习战首领（征神之路）", "你在前置关卡的白刀/蓝蓄/红振/骗振/打药习惯，会被后续首领习得并针对反制。"),
        ]
        yy = panel.y + 104
        for head, body in rules:
            self._draw_text(screen, f"◆ {head}", 13, C["ink_dark"], (lx, yy), "topleft", "ui", True)
            yy += 18
            for ln in self._wrap_text(body, 12, 470, "ui", 2):
                self._draw_text(screen, ln, 12, C["ink_mid"], (lx + 12, yy), "topleft")
                yy += 17
            yy += 7

        rx = panel.x + 530
        self._draw_text(screen, f"二、征神之路 · {len(SOULJADE_CATALOG)} 大魂玉图鉴（通关 3 选 1）", 16, C["vermilion"], (rx, panel.y + 76), "topleft", "ui", True)
        rarity_col = {"金": C["dodge_gold"], "靛": C["blue_focus"], "青": C["grapple_cyan"], "赤": C["red_parry"]}
        jy = panel.y + 104
        for jade in SOULJADE_CATALOG:
            jr = pygame.Rect(rx, jy, 600, 50)
            pygame.draw.rect(screen, C["paper_panel"], jr, border_radius=4)
            pygame.draw.rect(screen, C["ink_light"], jr, 1, border_radius=4)
            rc = rarity_col.get(jade.rarity, C["ink_dark"])
            badge = pygame.Rect(jr.x + 10, jr.y + 9, 30, 32)
            pygame.draw.rect(screen, rc, badge, border_radius=4)
            self._draw_text(screen, jade.rarity, 16, C["paper_card"], badge.center, "center", "brush", True)
            self._draw_text(screen, f"{jade.name} · {jade.summary}", 13, C["ink_dark"], (jr.x + 50, jr.y + 8), "topleft", "ui", True)
            self._draw_text(screen, jade.detail, 12, C["ink_mid"], (jr.x + 50, jr.y + 27), "topleft")
            jy += 54

        self._reg_btn(screen, pygame.Rect(panel.centerx - 95, panel.bottom - 52, 190, 38), "返回 [ESC]", "back_prev", primary=True)

    def _render_settings(self, screen: pygame.Surface) -> None:
        screen.blit(self._get_menu_bg(), (0, 0))
        panel = pygame.Rect(300, 120, 680, 480)
        pygame.draw.rect(screen, C["ink_wash"], panel.move(5, 6), border_radius=4)
        pygame.draw.rect(screen, C["paper_card"], panel, border_radius=4)
        pygame.draw.rect(screen, C["ink_mid"], panel, 1, border_radius=4)
        pygame.draw.rect(screen, C["ink_wash"], panel.inflate(-10, -10), 1, border_radius=3)
        self._draw_text(screen, "系统设置", 38, C["ink_dark"], (panel.centerx, panel.y + 44), "center", "brush", True)
        pygame.draw.line(screen, C["ink_light"], (panel.x + 40, panel.y + 84), (panel.right - 40, panel.y + 84), 1)

        self._draw_text(screen, f"音效音量：{int(round(self.volume * 100))}%", 17, C["ink_dark"], (panel.x + 54, panel.y + 114), "topleft", "ui", True)
        for idx, (lab, val) in enumerate((("静音 0%", 0.0), ("柔和 40%", 0.4), ("标准 80%", 0.8), ("激昂 100%", 1.0))):
            r = pygame.Rect(panel.x + 54 + idx * 146, panel.y + 150, 134, 44)
            self._reg_btn(screen, r, lab, "set_vol", {"vol": val}, selected=(abs(self.volume - val) < 0.06), accent=C["p1_accent"], font_size=14)

        self._draw_text(screen, "近战自动锁敌（开启后白刀/蓝蓄/振刀自动朝向对手，仅 Q 飞索随鼠标）", 15, C["ink_dark"], (panel.x + 54, panel.y + 224), "topleft", "ui", True)
        self._reg_btn(
            screen,
            pygame.Rect(panel.x + 54, panel.y + 256, 260, 44),
            f"自动锁敌：{'开启 (推荐)' if self.auto_aim else '关闭 (纯鼠标瞄准)'}",
            "toggle_auto_aim",
            selected=self.auto_aim,
            accent=C["hp_green"],
            font_size=14,
        )

        self._draw_text(screen, "新手慢动作辅助（开局默认开启 0.35x 慢放，实战中可随时按 F3 切换）", 15, C["ink_dark"], (panel.x + 54, panel.y + 324), "topleft", "ui", True)
        self._reg_btn(
            screen,
            pygame.Rect(panel.x + 54, panel.y + 356, 260, 44),
            f"默认慢放教学：{'开启' if self.default_slowmo else '关闭'}",
            "toggle_default_slowmo",
            selected=self.default_slowmo,
            accent=C["blue_focus"],
            font_size=14,
        )

        self._reg_btn(screen, pygame.Rect(panel.centerx - 100, panel.bottom - 64, 200, 44), "保存并返回 [ESC]", "back_prev", primary=True)

    def _render_pause_overlay(
        self, screen: pygame.Surface, sound_enabled: bool = True, game_mode: GameMode = GameMode.DUEL_1V1
    ) -> None:
        if self._dim_cache is None:
            self._dim_cache = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT), pygame.SRCALPHA)
            self._dim_cache.fill((28, 25, 22, 130))
        screen.blit(self._dim_cache, (0, 0))
        box = pygame.Rect(0, 0, 400, 420)
        box.center = (WINDOW_WIDTH // 2, WINDOW_HEIGHT // 2)
        pygame.draw.rect(screen, (40, 36, 32), box.move(4, 6), border_radius=4)
        pygame.draw.rect(screen, C["paper_card"], box, border_radius=4)
        pygame.draw.rect(screen, C["ink_mid"], box, 1, border_radius=4)
        title_map = {
            GameMode.SHOWDOWN_PVE: "闯关暂歇",
            GameMode.DOJO_TUTORIAL: "试招暂歇",
            GameMode.DUEL_1V1: "论剑暂歇",
        }
        resume_map = {
            GameMode.SHOWDOWN_PVE: "继续闯关 [ESC]",
            GameMode.DOJO_TUTORIAL: "继续试招 [ESC]",
            GameMode.DUEL_1V1: "继续论剑 [ESC]",
        }
        restart_lbl = "重新挑战本关 [R]" if game_mode == GameMode.SHOWDOWN_PVE else "重新开始本局 [R]"
        self._draw_text(screen, title_map.get(game_mode, "论剑暂歇"), 38, C["ink_dark"], (box.centerx, box.y + 44), "center", "brush", True)
        pygame.draw.line(screen, C["ink_light"], (box.x + 36, box.y + 82), (box.right - 36, box.y + 82), 1)

        items = [
            (resume_map.get(game_mode, "继续论剑 [ESC]"), "resume", True),
            (restart_lbl, "restart", False),
            ("查看剑谱出招表", "open_codex", False),
            (f"音效：{'开启' if sound_enabled else '已静音'}（点击切换）", "toggle_mute", False),
            ("返回主界面 [M]", "back_menu", False),
        ]
        for idx, (lab, act, pri) in enumerate(items):
            r = pygame.Rect(box.x + 54, box.y + 104 + idx * 58, box.w - 108, 44)
            self._reg_btn(screen, r, lab, act, primary=pri, font_size=15)

    def _render_souljade_pick(
        self,
        screen: pygame.Surface,
        choices: Sequence[SouljadeSpec],
        cleared_title: str,
        next_title: str,
        owned_jades: Sequence[str],
        boss_adapt_label: str = "",
    ) -> None:
        screen.blit(self._get_menu_bg(), (0, 0))
        self._draw_leaves(screen)
        self._draw_text(screen, f"破关功成 · {cleared_title}", 42, C["ink_dark"], (WINDOW_WIDTH // 2, 66), "center", "brush", True)
        self._draw_text(
            screen,
            f"择一魂玉淬炼太刀，随后登楼迎战：{next_title}",
            17,
            C["ink_dark"],
            (WINDOW_WIDTH // 2, 114),
            "center",
            "ui",
            True,
        )
        if boss_adapt_label:
            bw = min(900, get_font(13, "ui", True).size(f"下关首领已研读本局录像 · {boss_adapt_label}")[0] + 32)
            br = pygame.Rect(WINDOW_WIDTH // 2 - bw // 2, 138, bw, 28)
            pygame.draw.rect(screen, C["vermilion_wash"], br, border_radius=3)
            pygame.draw.rect(screen, C["vermilion"], br, 1, border_radius=3)
            self._draw_text(
                screen, f"下关首领已研读本局录像 · {boss_adapt_label}", 13, C["vermilion"], br.center, "center", "ui", True
            )

        rarity_col = {"金": C["dodge_gold"], "靛": C["blue_focus"], "青": C["grapple_cyan"], "赤": C["red_parry"]}
        cw, ch, gap = 330, 360, 32
        sx = (WINDOW_WIDTH - (len(choices) * cw + max(0, len(choices) - 1) * gap)) // 2
        cy = 186
        for idx, jade in enumerate(choices):
            r = pygame.Rect(sx + idx * (cw + gap), cy, cw, ch)
            self._buttons.append((r, "pick_souljade", {"jade_id": jade.jade_id}))
            hover = r.collidepoint(self._mouse_pos)
            dr = r.move(0, -8 if hover else 0)
            rc = rarity_col.get(jade.rarity, C["ink_dark"])
            pygame.draw.rect(screen, C["ink_wash"], dr.move(5, 6), border_radius=4)
            pygame.draw.rect(screen, (255, 253, 246) if hover else C["paper_card"], dr, border_radius=4)
            pygame.draw.rect(screen, rc if hover else C["ink_light"], dr, 3 if hover else 1, border_radius=4)

            mc = (dr.centerx, dr.y + 76)
            pygame.draw.circle(screen, rc, mc, 42)
            pygame.draw.circle(screen, C["paper_card"], mc, 35, 2)
            self._draw_text(screen, jade.rarity, 34, C["paper_card"], mc, "center", "brush", True)

            self._draw_text(screen, jade.name, 28, C["ink_dark"], (dr.centerx, dr.y + 144), "center", "brush", True)
            self._draw_text(screen, jade.summary, 15, rc, (dr.centerx, dr.y + 180), "center", "ui", True)
            pygame.draw.line(screen, C["ink_wash"], (dr.x + 24, dr.y + 204), (dr.right - 24, dr.y + 204), 1)
            yy = dr.y + 220
            for ln in self._wrap_text(jade.detail, 14, dr.w - 48, "ui", 4):
                self._draw_text(screen, ln, 14, C["ink_mid"], (dr.x + 24, yy), "topleft")
                yy += 22

            cta = pygame.Rect(dr.x + 36, dr.bottom - 56, dr.w - 72, 38)
            pygame.draw.rect(screen, C["vermilion"] if hover else C["paper_card"], cta, border_radius=3)
            pygame.draw.rect(screen, C["vermilion"] if hover else C["ink_light"], cta, 1, border_radius=3)
            self._draw_text(screen, f"装备魂玉  [按键 {idx + 1}]", 15, C["paper_card"] if hover else C["ink_dark"], cta.center, "center", "ui", True)

        if owned_jades:
            names = " · ".join(j.name for j in SOULJADE_CATALOG if j.jade_id in owned_jades)
            self._draw_text(screen, f"已装备魂玉：{names}", 14, C["ink_mid"], (WINDOW_WIDTH // 2, 588), "center", "ui", True)
        self._reg_btn(screen, pygame.Rect(WINDOW_WIDTH // 2 - 100, 628, 200, 40), "放弃并返回主页", "back_menu")
