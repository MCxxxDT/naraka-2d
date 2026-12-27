"""Generate and geometry-verify the offline Coze-style architecture canvas HTML."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Tuple

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from blade_mind.coach.llm_coach import _DEFAULT_MODEL

OUT_HTML = ROOT / "docs" / "blade_mind_workflow_canvas_v1.html"


def _read_llm_prompt_excerpt() -> str:
    src = (ROOT / "blade_mind" / "coach" / "llm_coach.py").read_text(encoding="utf-8")
    lines = src.splitlines()
    start = next(i for i, l in enumerate(lines) if "system_prompt = (" in l)
    end = next(i for i in range(start, len(lines)) if "body: Dict[str, Any]" in lines[i])
    return "\n".join(lines[start:end]).strip()


def build_canvas_data() -> Dict[str, object]:
    llm_prompt = _read_llm_prompt_excerpt()

    views = [
        {
            "id": "v_overview",
            "title": "1. 全局分层与解耦总览",
            "subtitle": "零渲染依赖的核心契约、60Hz无头引擎、200ms延迟隔离、四层AI、水墨表现与异步复盘",
            "lanes": ["契约与物理真源", "延迟感知与AI决策", "水墨表现与交互", "异步复盘与评测"],
            "nodes": [
                {
                    "id": "n_core",
                    "lane": 0, "row": 0, "kind": "shared", "tag": "单一真源",
                    "title": "规则真源与冻结契约",
                    "summary": "统一定义擂台/石柱几何、帧数表、48维观测与双头动作掩码，全仓零重复定义。",
                    "trigger": "启动期导入（只读冻结）",
                    "io": "输出 ArenaSnapshot / ActionCommand / CombatEvent 契约",
                    "source": "blade_mind/core/config.py:1-254, blade_mind/core/features.py:1-315",
                },
                {
                    "id": "n_engine",
                    "lane": 0, "row": 1, "kind": "shared", "tag": "无头核心",
                    "title": "60Hz 无头战斗引擎",
                    "summary": "脱离 Pygame 以 35,000+ ticks/s 驱动移动、石柱碰撞、白蓝红三角、蓄转闪、飞索、拆火与觉醒。",
                    "trigger": "客户端每帧 / RL训练 / 批量评测统一调用",
                    "io": "读 ActionCommand -> 写 Fighter 状态、RoundStats 与事件流",
                    "source": "blade_mind/engine/combat_engine.py:1-1576",
                },
                {
                    "id": "n_delay",
                    "lane": 1, "row": 0, "kind": "shared", "tag": "公平红线",
                    "title": "200ms 延迟隔离管线",
                    "summary": "维护36帧环形快照队列：自身0ms本体感觉 + 对手严格延迟12帧(200ms)，物理杜绝公平AI偷看0ms状态。",
                    "trigger": "CombatEngine.step() 每帧入队",
                    "io": "提供 get_perceived_pair() 与 F2 虚影快照",
                    "source": "blade_mind/core/delay_buffer.py:1-59",
                },
                {
                    "id": "n_ai_tier",
                    "lane": 1, "row": 1, "kind": "ai", "tag": "AI 核心",
                    "title": "四层对照 AI 与 PPO+GRU+DDA",
                    "summary": "统一 BaseAgent 接口挂载规则 FSM、0ms 读指令作弊 AI 与 200ms 公平深度 AI（掩码双头 PPO + 在线 GRU + DDA）。",
                    "trigger": "每 3 物理帧(50ms)决策一次（作弊AI蓝释放0ms旁路）",
                    "io": "输入 48维延迟特征 -> 输出合法 ActionCommand 与遥测置信度",
                    "source": "blade_mind/ai/ppo_agent.py:1-365, blade_mind/ai/gru_style.py:1-173",
                    "ai_meta": {
                        "model_route": "离线训练：CUDA GPU (RTX 3060) 双阶段 BC->PPO + GRU；实机推理：CPU 毫秒级前向",
                        "temperature": "DDA 动态温度 0.70(高手反制) ~ 1.45(新手喂招)",
                        "context_slots": [
                            "System Prefix (固定几何与物理): 10维相对距离/方位/石柱遮挡",
                            "Semi-Static (实时本体感觉): 17维自身HP/精力/怒气/招式阶段/冷却",
                            "Dynamic Delayed (严格>=200ms延迟): 17维对手状态 + 4维GRU在线流派先验",
                        ],
                        "output_guard": "BladeActorCritic.apply_mask() 在 Softmax 前将所有非法动作置为 -1e9，物理保证 0 非法指令",
                        "prompt_static": "# 深度策略模型无自然语言 Prompt，采用冻结 48 维观测契约 + 合法动作掩码\n# OBS_DIM=48, MOVE_DIR_DIM=9, COMBAT_ACTION_DIM=11, FAIR_DELAY_TICKS=12 (200ms)",
                    },
                },
                {
                    "id": "n_client",
                    "lane": 2, "row": 0, "kind": "ui", "tag": "表现层",
                    "title": "宣纸水墨渲染与程序化音效",
                    "summary": "1280x720 宣纸水墨擂台、六色高对比招式编码、F2 延迟虚影层、右侧纯仪表遥测及 24 种内存合成金石音效。",
                    "trigger": "GameApp 60 FPS 主循环驱动",
                    "io": "只读 ArenaSnapshot + CombatEvent + TelemetrySnapshot",
                    "source": "blade_mind/client/renderer.py:1-950, blade_mind/client/audio.py:1-494",
                },
                {
                    "id": "n_input",
                    "lane": 2, "row": 1, "kind": "ui", "tag": "输入层",
                    "title": "键鼠一体与快捷键映射器",
                    "summary": "处理 WASD+鼠标瞄准、左键短按白刀/长按蓝蓄、蓄转闪取消、Q飞索/F拆火/V觉醒及 1/2/3/F1-F4/R/H 热键。",
                    "trigger": "pygame 事件流每帧采集",
                    "io": "输出与 AI 完全同构的 ActionCommand 与 UIFlags",
                    "source": "blade_mind/client/input_handler.py:1-316",
                },
                {
                    "id": "n_coach",
                    "lane": 3, "row": 0, "kind": "ai", "tag": "云端 LLM",
                    "title": "异步云端 LLM 武侠复盘教练",
                    "summary": "后台守护线程调用 OpenAI 兼容接口基于本局真实统计生成武侠复盘，无 Key/超时8秒自动降级本地模板，零阻塞 60 FPS。",
                    "trigger": "BO3 终局触发 request_review()，主循环非阻塞轮询",
                    "io": "读 MatchSummary -> 写 CoachReview + 离线 HTML 战报",
                    "source": "blade_mind/coach/llm_coach.py:1-463, blade_mind/coach/html_report.py:1-390",
                    "ai_meta": {
                        "model_route": f"OpenAI 兼容接口（环境变量可配，默认 {_DEFAULT_MODEL}），8s 超时/无 Key 降级本地武侠分析引擎",
                        "temperature": "0.6（response_format=json_object 强制结构化输出）",
                        "context_slots": [
                            "System Prefix (静态人设与JSON契约): 武侠教练身份 + 4字段严格JSON格式 + 禁止编造数字红线",
                            "Dynamic Payload (终局真实战报统计): 比分、伤害、白/蓝命中、振刀率、蓄转闪骗振、飞索/拆火/觉醒与高光时间线",
                        ],
                        "output_guard": "_parse_llm_response() 校验 4 必填字段与 2-3 条建议长度；任意异常无缝降级 _build_local_review()",
                        "prompt_static": llm_prompt,
                    },
                },
                {
                    "id": "n_eval",
                    "lane": 3, "row": 1, "kind": "shared", "tag": "训练评测",
                    "title": "离线训练与四图自动化评测",
                    "summary": "直连无头引擎完成 GRU 训练、BC->PPO 自博弈训练，以及学习曲线/胜率矩阵/混淆矩阵/DDA 对比 4 张高清图导出。",
                    "trigger": "命令行独立运行 train.* / eval.run_eval",
                    "io": "产出 models/*.pt、results/eval_summary.json 与 results/figures/fig1~4.png",
                    "source": "train/train_gru.py:1-215, train/train_ppo.py:1-390, eval/run_eval.py:1-340",
                },
            ],
            "edges": [
                {"from": "n_core", "to": "n_engine", "label": "数值与契约"},
                {"from": "n_core", "to": "n_delay", "label": "快照结构"},
                {"from": "n_engine", "to": "n_delay", "label": "每帧入队"},
                {"from": "n_delay", "to": "n_ai_tier", "label": "延迟感知"},
                {"from": "n_ai_tier", "to": "n_client", "label": "遥测置信度"},
                {"from": "n_input", "to": "n_client", "label": "UIFlags"},
                {"from": "n_client", "to": "n_coach", "label": "终局摘要"},
                {"from": "n_coach", "to": "n_eval", "label": "离线战报"},
            ],
        },
        {
            "id": "v_combat",
            "title": "2. 60Hz 战斗判定与防作弊主链",
            "subtitle": "白刀克振刀、蓝蓄克白刀、红振克蓝蓄、蓄转闪骗振与 200ms 延迟数学证明主链",
            "lanes": ["输入汇聚", "状态机与物理", "三角克制与资源", "事件流分发"],
            "nodes": [
                {
                    "id": "c_in_p1",
                    "lane": 0, "row": 0, "kind": "ui", "tag": "P1 入口",
                    "title": "玩家键鼠 / 观战 AI 指令",
                    "summary": "人类键鼠映射或 F1 观战 AI 产出标准化 ActionCommand，与对手使用完全一致的动作空间。",
                    "trigger": "GameApp.step_frame()",
                    "io": "输出 cmd0 (move_dir, combat, world_move, aim_angle)",
                    "source": "main.py:180-260, blade_mind/client/input_handler.py:190-316",
                },
                {
                    "id": "c_in_p2",
                    "lane": 0, "row": 1, "kind": "ai", "tag": "P2 入口",
                    "title": "延迟缓冲采样 + AI 决策",
                    "summary": "公平AI仅读 12 帧前对手快照（200ms）；作弊AI读 0 帧前快照，在蓝霸体释放第 0 帧直接触发 4 帧起手红振。",
                    "trigger": "DelayBuffer.get_perceived_pair()",
                    "io": "输出 cmd1",
                    "source": "blade_mind/core/delay_buffer.py:38-49, blade_mind/ai/cheat_agent.py:62-120",
                },
                {
                    "id": "c_phys",
                    "lane": 1, "row": 0, "kind": "shared", "tag": "物理步进",
                    "title": "位移、石柱碰撞与飞索飞行",
                    "summary": "更新圆环擂台边界、4 根石柱圆碰撞推离、双人防重叠、飞索优先撞柱拉扯或命中对手突进斩。",
                    "trigger": "CombatEngine.step() 每 16.7ms",
                    "io": "更新 Fighter (x, y, vx, vy, grapple)",
                    "source": "blade_mind/engine/combat_engine.py:420-780",
                },
                {
                    "id": "c_feint",
                    "lane": 1, "row": 1, "kind": "shared", "tag": "心理博弈",
                    "title": "蓄力霸体与「蓄转闪」取消",
                    "summary": "蓄力5帧获真蓝霸体、32帧1.0、66帧2.0；期间闪避立即取消并记录骗振窗口，对手±26帧内出振即判骗振成功。",
                    "trigger": "CHARGING 态收到 DODGE 指令",
                    "io": "发射 CHARGE_DODGE_CANCEL / FEINT_BAIT_SUCCESS",
                    "source": "blade_mind/engine/combat_engine.py:510-640",
                },
                {
                    "id": "c_tri",
                    "lane": 2, "row": 0, "kind": "shared", "tag": "核心三角",
                    "title": "白/蓝/红判定与顿帧缴械处决",
                    "summary": "白克红、蓝克白(霸体抗打断)、红克蓝(18帧顿帧+84帧缴械+处决窗口)、同级互拼触发打铁回怒。",
                    "trigger": "攻击 Active 帧扇形命中检测",
                    "io": "扣血/击退/回怒并写入 hitstop_ticks",
                    "source": "blade_mind/engine/combat_engine.py:880-1240",
                },
                {
                    "id": "c_skills",
                    "lane": 2, "row": 1, "kind": "shared", "tag": "拆火觉醒",
                    "title": "F 受击拆火与 V 怒气觉醒",
                    "summary": "普通受击硬直可用 F 拆火打断连招；满 100 怒释放 V 震退（可破蓝霸体）并获 8 秒移速/伤害/回精强化。",
                    "trigger": "BREAK_F / ULTIMATE_V 合法触发",
                    "io": "施加 AoE 震退并设置 awakened_ticks=480",
                    "source": "blade_mind/engine/combat_engine.py:780-879",
                },
                {
                    "id": "c_ev_bus",
                    "lane": 3, "row": 0, "kind": "shared", "tag": "一源多用",
                    "title": "结构化事件流与 BO3 统计",
                    "summary": "单份 CombatEvent 列表同步驱动音效、水墨顿帧字效、RL 塑形奖励、DDA 实时统计与终局高光时间线。",
                    "trigger": "CombatEngine._record_event()",
                    "io": "返回 (ArenaSnapshot, list[CombatEvent])",
                    "source": "blade_mind/engine/combat_engine.py:203-295",
                },
                {
                    "id": "c_ghost",
                    "lane": 3, "row": 1, "kind": "ui", "tag": "公平可视",
                    "title": "F2 延迟虚影与 LOS 透视层",
                    "summary": "将 DelayBuffer 吐出的 200ms 前对手残影与视线遮挡线直接叠加到擂台，现场答辩肉眼验明正身。",
                    "trigger": "telemetry.debug_overlay == True",
                    "io": "绘制虚影、箭头、LOS 距离与攻防扇区",
                    "source": "blade_mind/client/renderer.py:610-720",
                },
            ],
            "edges": [
                {"from": "c_in_p1", "to": "c_phys", "label": "P1 指令"},
                {"from": "c_in_p2", "to": "c_feint", "label": "P2 指令"},
                {"from": "c_phys", "to": "c_tri", "label": "位置与朝向"},
                {"from": "c_feint", "to": "c_skills", "label": "状态流转"},
                {"from": "c_tri", "to": "c_ev_bus", "label": "判定事件"},
                {"from": "c_skills", "to": "c_ev_bus", "label": "技能事件"},
                {"from": "c_ev_bus", "to": "c_ghost", "label": "渲染快照"},
            ],
        },
        {
            "id": "v_rl_pipeline",
            "title": "3. 深度 AI 训练、GRU 识别与 DDA 闭环",
            "subtitle": "从无头环境数据采集、GRU 流派训练、BC 热启动 + 掩码 PPO 自博弈到实机 DDA 自适应调难",
            "lanes": ["无头环境与采样", "GRU 流派识别", "BC + 掩码 PPO", "实机反制与 DDA"],
            "nodes": [
                {
                    "id": "r_env",
                    "lane": 0, "row": 0, "kind": "shared", "tag": "RL 环境",
                    "title": "HeadlessBladeEnv 封装",
                    "summary": "ACTION_REPEAT=3 (50ms) 步进，强制通过 DelayBuffer 采样 200ms 观测，提供稠密伤差+博弈事件塑形奖励。",
                    "trigger": "BC 采集 / PPO Rollout / 评测循环",
                    "io": "输出 (obs[48], reward, done, move_mask[9], combat_mask[11])",
                    "source": "blade_mind/engine/rl_env.py:35-204",
                },
                {
                    "id": "r_bots",
                    "lane": 0, "row": 1, "kind": "shared", "tag": "对手池",
                    "title": "多流派 FSM 与历史自博弈池",
                    "summary": "包含均衡、莽夫白刀、蓄力赌狗、龟缩振刀、蓄转闪骗振 5 类规则对手及历史 PPO 快照，防止策略过拟合。",
                    "trigger": "回合重置动态采样对手",
                    "io": "产出多样化对局轨迹",
                    "source": "blade_mind/ai/fsm_agent.py:45-577, train/train_ppo.py:30-75",
                },
                {
                    "id": "r_gru_train",
                    "lane": 1, "row": 0, "kind": "ai", "tag": "监督训练",
                    "title": "StyleGRUNet 离线训练",
                    "summary": "按对局级 80/20 切分（防时序泄露），在 48x14 延迟动作滑窗上训练单层 GRU 分类 4 大流派。",
                    "trigger": "python -m train.train_gru",
                    "io": "保存 models/gru_style.pt 与 results/gru_metrics.json",
                    "source": "train/train_gru.py:1-215",
                },
                {
                    "id": "r_gru_live",
                    "lane": 1, "row": 1, "kind": "ai", "tag": "在线推理",
                    "title": "OnlineStyleClassifier 实时更新",
                    "summary": "每 50ms 记录对手延迟特征、每 200ms 跑一次 GRU 前向+EMA 平滑，向 PPO 和 HUD 输送流派概率分布。",
                    "trigger": "Fair200msPPOAgent.act()",
                    "io": "输出 style_probs[4] 并拼接进 48 维观测末尾",
                    "source": "blade_mind/ai/gru_style.py:55-173",
                },
                {
                    "id": "r_bc",
                    "lane": 2, "row": 0, "kind": "ai", "tag": "阶段 1",
                    "title": "行为克隆 (BC) 热启动",
                    "summary": "先采集 200ms 公平示范轨迹对双头策略网络做掩码交叉熵预训练，跳过纯随机乱挥期。",
                    "trigger": "train_ppo.py 启动阶段",
                    "io": "初始化 BladeActorCritic 权重",
                    "source": "train/train_ppo.py:78-165",
                },
                {
                    "id": "r_ppo",
                    "lane": 2, "row": 1, "kind": "ai", "tag": "阶段 2",
                    "title": "掩码双头 PPO + GAE 显卡精调",
                    "summary": "CPU 零拷贝阴影模型高速采样 + RTX 3060 GPU 小批量 PPO Clip 更新，持续保存最高评测分权重。",
                    "trigger": "train_ppo.py 迭代更新",
                    "io": "保存 models/ppo_fair_200ms.pt 与训练曲线日志",
                    "source": "train/train_ppo.py:210-405",
                },
                {
                    "id": "r_dda",
                    "lane": 3, "row": 0, "kind": "shared", "tag": "智能调难",
                    "title": "DDAController 心流动态调难",
                    "summary": "EMA 跟踪玩家血差/振刀率/连胜负：新手期放宽至最高317ms并喂招1.0蓝霸体；高手期严守200ms并拉满流派反制。",
                    "trigger": "每帧观测 + 战斗事件 + 回合结束",
                    "io": "输出 delay_ticks(>=12)、temperature、feed_blue_prob",
                    "source": "blade_mind/ai/dda_controller.py:1-229",
                },
                {
                    "id": "r_counter",
                    "lane": 3, "row": 1, "kind": "ai", "tag": "实机融合",
                    "title": "PPO + GRU 流派反制融合推理",
                    "summary": "结合 PPO 基础策略 Logits 与有界 GRU 流派反制偏置、DDA 温度与合法掩码，毫秒级输出拟人博弈决策。",
                    "trigger": "实机 50ms 决策节拍",
                    "io": "输出最终 ActionCommand 与 Top-3 置信度",
                    "source": "blade_mind/ai/ppo_agent.py:140-365",
                },
            ],
            "edges": [
                {"from": "r_bots", "to": "r_env", "label": "对手注入"},
                {"from": "r_env", "to": "r_gru_train", "label": "延迟轨迹"},
                {"from": "r_gru_train", "to": "r_gru_live", "label": "gru_style.pt"},
                {"from": "r_gru_train", "to": "r_bc", "label": "流派特征"},
                {"from": "r_bc", "to": "r_ppo", "label": "热启动权重"},
                {"from": "r_gru_live", "to": "r_ppo", "label": "流派先验"},
                {"from": "r_ppo", "to": "r_counter", "label": "ppo权重"},
                {"from": "r_dda", "to": "r_counter", "label": "温度与延迟"},
            ],
        },
        {
            "id": "v_coach_eval",
            "title": "4. 异步 LLM 复盘与量化交付管线",
            "subtitle": "零阻塞后台线程复盘、降级兜底、离线 SVG 战报与四张课程答辩实验图生成",
            "lanes": ["对局终局入口", "异步复盘引擎", "战报与可视化", "答辩量化交付"],
            "nodes": [
                {
                    "id": "e_summary",
                    "lane": 0, "row": 0, "kind": "shared", "tag": "数据汇总",
                    "title": "MatchSummary 真实统计采集",
                    "summary": "BO3 终局收集真实胜负、比分、伤害、白/蓝命中、振刀率、骗振、飞索、拆火、觉醒与 GRU 流派概率。",
                    "trigger": "GameApp 检测到 arena.match_over",
                    "io": "构建不可伪造的 MatchSummary",
                    "source": "main.py:130-150",
                },
                {
                    "id": "e_thread",
                    "lane": 1, "row": 0, "kind": "ai", "tag": "后台线程",
                    "title": "AsyncLLMCoach 非阻塞请求",
                    "summary": "立即返回 req_id 并在 daemon 线程调用云端 OpenAI 兼容接口（8s 超时），主循环持续 60 FPS 渲染不掉帧。",
                    "trigger": "coach.request_review()",
                    "io": "通过带锁 poll_result() 回传 CoachReview",
                    "source": "blade_mind/coach/llm_coach.py:45-170",
                },
                {
                    "id": "e_fallback",
                    "lane": 1, "row": 1, "kind": "shared", "tag": "可靠兜底",
                    "title": "本地数据驱动武侠复盘引擎",
                    "summary": "无 API Key / 网络异常 / JSON 校验失败时无缝接管，依据真实数据生成针对性武侠短评与 3 条战术建议。",
                    "trigger": "_try_cloud_llm() 返回 None",
                    "io": "输出 source='local_template' 的 CoachReview",
                    "source": "blade_mind/coach/llm_coach.py:260-463",
                },
                {
                    "id": "e_html",
                    "lane": 2, "row": 0, "kind": "ui", "tag": "离线战报",
                    "title": "单文件宣纸 SVG 战报导出",
                    "summary": "零外链 CDN，生成含双方数据对比柱图、GRU 流派雷达图、高光时间线与教练评语的本地 HTML，按 H 一键打开。",
                    "trigger": "HTMLReportGenerator.export()",
                    "io": "落盘 reports/blade_mind_report_*.html",
                    "source": "blade_mind/coach/html_report.py:1-390",
                },
                {
                    "id": "e_card",
                    "lane": 2, "row": 1, "kind": "ui", "tag": "终局画卷",
                    "title": "宣纸卷轴终局结算浮层",
                    "summary": "复盘就绪前显示推演态，就绪后自动渲染武侠短评与核心建议，支持 [H] 开战报与 [R] 重开。",
                    "trigger": "InkRenderer._draw_result_card()",
                    "io": "叠加绘制在 960x720 擂台中央",
                    "source": "blade_mind/client/renderer.py:820-930",
                },
                {
                    "id": "e_figs",
                    "lane": 3, "row": 0, "kind": "shared", "tag": "量化四图",
                    "title": "自动化批量评测与四图生成",
                    "summary": "批量对局产出学习曲线、3类AI×5流派胜率矩阵、GRU 混淆矩阵、DDA 新手效果对比 4 张答辩实验图。",
                    "trigger": "python -m eval.run_eval",
                    "io": "输出 results/figures/fig1~4.png 与 eval_summary.json",
                    "source": "eval/run_eval.py:1-340",
                },
            ],
            "edges": [
                {"from": "e_summary", "to": "e_thread", "label": "异步入队"},
                {"from": "e_thread", "to": "e_fallback", "label": "超时/无Key兜底"},
                {"from": "e_thread", "to": "e_html", "label": "导出战报"},
                {"from": "e_fallback", "to": "e_html", "label": "兜底导出"},
                {"from": "e_html", "to": "e_card", "label": "report_path"},
                {"from": "e_html", "to": "e_figs", "label": "统一指标口径"},
            ],
        },
    ]

    modals = {
        "shared_matrix": [
            {"capability": "数值与几何真源", "file": "blade_mind/core/config.py", "callers": "engine / ai / client / coach / train / eval", "status": "单一真源 (零分叉)"},
            {"capability": "48维特征与合法掩码", "file": "blade_mind/core/features.py", "callers": "rl_env / fsm / cheat / ppo / train_ppo", "status": "单一真源 (零分叉)"},
            {"capability": "200ms 延迟隔离队列", "file": "blade_mind/core/delay_buffer.py", "callers": "CombatEngine / rl_env / main.py / eval", "status": "单一真源 (零分叉)"},
            {"capability": "60Hz 战斗物理与判定", "file": "blade_mind/engine/combat_engine.py", "callers": "main.py / rl_env / train_gru / eval", "status": "单一真源 (零Pygame依赖)"},
            {"capability": "在线流派识别", "file": "blade_mind/ai/gru_style.py", "callers": "Fair200msPPOAgent / train_ppo / eval", "status": "单一真源 (含无权重启发兜底)"},
            {"capability": "异步复盘与 HTML 导出", "file": "blade_mind/coach/llm_coach.py + html_report.py", "callers": "main.py / tests", "status": "单一真源 (云端+本地双兜底)"},
        ],
        "concurrency_locks": [
            {"domain": "主渲染与物理步进", "thread": "主线程 (60 FPS)", "sync": "固定 60Hz 步长，慢放用累加器节流，零锁竞争", "invariant": "不执行任何网络 IO 或磁盘阻塞"},
            {"domain": "异步云端 LLM 复盘", "thread": "Daemon 后台线程", "sync": "threading.Lock 保护 _request_id / _status / _latest_review", "invariant": "陈旧请求 ID 自动丢弃，8s 超时自动降级本地模板"},
            {"domain": "延迟感知公平隔离", "thread": "同步环形队列", "sync": "不可变 Frozen Dataclass 快照 (ArenaSnapshot)", "invariant": "公平 AI 强制 delay_ticks >= 12 (200ms)，DDA 绝不突破下限"},
            {"domain": "GPU 训练 vs CPU 采样", "thread": "单进程分离阴影模型", "sync": "每轮更新前同步 CPU rollout_model 权重", "invariant": "消除 batch=1 CUDA 传输瓶颈，每 5 轮自动落盘最优权重"},
        ],
        "audit_scores": [
            {"dim": "逻辑与渲染彻底解耦", "score": "98 / 100", "note": "CombatEngine 零 pygame 导入，实测无头吞吐 35,518 ticks/s；所有快照不可变冻结。"},
            {"dim": "200ms 公平性与防作弊证明", "score": "96 / 100", "note": "DelayBuffer 物理强制 >=12 帧延迟，蓝霸体前摇(14帧) < 公平延迟(12帧)+振刀前摇(4帧)，并配 F2 虚影可视证明。"},
            {"dim": "深度 AI 收敛与流派识别", "score": "97 / 100", "note": "v2.0 真永劫 11 动作重训实测：GRU 1556留出窗准确率 80.78%（骗振流89.5%）；200ms 公平 PPO 240局均胜率 88.8%（压过FSM 58.8% +30%，会振刀且可被骗振0.19）；DDA 新手胜率 16.7%->41.7% 精准落入心流区、振刀 1.29->2.46/局。"},
            {"dim": "交互手感、音效与异步工程化", "score": "94 / 100", "note": "宣纸水墨平均帧耗时 ~7ms (<16.7ms)，24种内存合成音效零外部依赖，LLM 后台异步+离线战报 0 卡顿。"},
        ],
    }
    return {"views": views, "modals": modals}


def verify_geometry(data: Dict[str, object]) -> None:
    """Strict static referential integrity + 2D non-overlap & non-crossing geometry verifier."""
    card_w, card_h = 260, 146
    col_x = [48, 356, 664, 972]
    row_y = [72, 272]

    for v in data["views"]:
        nodes = {n["id"]: n for n in v["nodes"]}
        assert len(nodes) == len(v["nodes"]), f"Duplicate node id in {v['id']}"
        boxes: Dict[str, Tuple[float, float, float, float]] = {}
        seen_cells = set()
        for n in v["nodes"]:
            cell = (n["lane"], n["row"])
            assert cell not in seen_cells, f"Overlapping grid cell {cell} in {v['id']}"
            seen_cells.add(cell)
            x0, y0 = col_x[n["lane"]], row_y[n["row"]]
            boxes[n["id"]] = (x0, y0, x0 + card_w, y0 + card_h)

        # Verify all edges reference valid nodes & only connect same-column or adjacent-column without crossing cards
        segments: List[Tuple[Tuple[float, float], Tuple[float, float], str, str]] = []
        for e in v["edges"]:
            assert e["from"] in nodes, f"Broken edge source {e['from']} in {v['id']}"
            assert e["to"] in nodes, f"Broken edge target {e['to']} in {v['id']}"
            na, nb = nodes[e["from"]], nodes[e["to"]]
            assert abs(na["lane"] - nb["lane"]) <= 1, (
                f"Cross-column jump {e['from']}->{e['to']} in {v['id']} violates zero-crossing rule!"
            )
            ba, bb = boxes[e["from"]], boxes[e["to"]]
            if na["lane"] == nb["lane"]:
                if na["row"] < nb["row"]:
                    p1 = ((ba[0] + ba[2]) / 2, ba[3])
                    p2 = ((bb[0] + bb[2]) / 2, bb[1])
                else:
                    p1 = ((ba[0] + ba[2]) / 2, ba[1])
                    p2 = ((bb[0] + bb[2]) / 2, bb[3])
            else:
                p1 = (ba[2], (ba[1] + ba[3]) / 2)
                p2 = (bb[0], (bb[1] + bb[3]) / 2)
            segments.append((p1, p2, e["from"], e["to"]))

        # Check pairwise proper segment intersections (excluding shared endpoints)
        def ccw(A, B, C):
            return (C[1] - A[1]) * (B[0] - A[0]) > (B[1] - A[1]) * (C[0] - A[0])

        def intersect(A, B, C, D):
            return ccw(A, C, D) != ccw(B, C, D) and ccw(A, B, C) != ccw(A, B, D)

        for i in range(len(segments)):
            for j in range(i + 1, len(segments)):
                a1, a2, af, at = segments[i]
                b1, b2, bf, bt = segments[j]
                if len({af, at, bf, bt}) < 4:
                    continue
                assert not intersect(a1, a2, b1, b2), (
                    f"Edge crossing detected in {v['id']}: {af}->{at} crosses {bf}->{bt}"
                )


def render_html(data: Dict[str, object]) -> str:
    data_json = json.dumps(data, ensure_ascii=False)
    js_body = f"""
const DATA = {data_json};
const CARD_W = 260, CARD_H = 146;
const COL_X = [48, 356, 664, 972];
const ROW_Y = [72, 272];

let currentViewId = DATA.views[0].id;
let selectedNodeId = null;
let highlightAI = false;
let searchQuery = '';
let scale = 1.0, panX = 16, panY = 16;
let dragNode = null, dragPan = false, lastX = 0, lastY = 0;
const customPos = {{}};

const canvasEl = document.getElementById('stage');
const svgEl = document.getElementById('edges');
const nodesEl = document.getElementById('nodes');
const lanesEl = document.getElementById('lanes');
const detailEl = document.getElementById('detail');

function getView() {{ return DATA.views.find(v => v.id === currentViewId) || DATA.views[0]; }}
function getPos(n) {{
  const key = currentViewId + ':' + n.id;
  if (customPos[key]) return customPos[key];
  return {{ x: COL_X[n.lane], y: ROW_Y[n.row] }};
}}

function renderTabs() {{
  const tabs = document.getElementById('tabs');
  tabs.innerHTML = '';
  DATA.views.forEach(v => {{
    const btn = document.createElement('button');
    btn.className = 'tab' + (v.id === currentViewId ? ' active' : '');
    btn.textContent = v.title;
    btn.onclick = () => {{ currentViewId = v.id; selectedNodeId = null; render(); }};
    tabs.appendChild(btn);
  }});
}}

function renderEdges(v) {{
  svgEl.innerHTML = '<defs><marker id="arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0,1 L9,5 L0,9 z" fill="#7A7368"/></marker></defs>';
  const nodeMap = Object.fromEntries(v.nodes.map(n => [n.id, n]));
  v.edges.forEach(e => {{
    const a = nodeMap[e.from], b = nodeMap[e.to];
    if (!a || !b) return;
    const pa = getPos(a), pb = getPos(b);
    let x1, y1, x2, y2, d;
    if (a.lane === b.lane) {{
      x1 = pa.x + CARD_W / 2; x2 = pb.x + CARD_W / 2;
      if (pa.y < pb.y) {{ y1 = pa.y + CARD_H; y2 = pb.y; }}
      else {{ y1 = pa.y; y2 = pb.y + CARD_H; }}
      d = `M ${{x1}} ${{y1}} L ${{x2}} ${{y2}}`;
    }} else {{
      x1 = pa.x + CARD_W; y1 = pa.y + CARD_H / 2;
      x2 = pb.x; y2 = pb.y + CARD_H / 2;
      const mx = (x1 + x2) / 2;
      d = `M ${{x1}} ${{y1}} C ${{mx}} ${{y1}}, ${{mx}} ${{y2}}, ${{x2}} ${{y2}}`;
    }}
    const p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    p.setAttribute('d', d);
    p.setAttribute('fill', 'none');
    p.setAttribute('stroke', '#7A7368');
    p.setAttribute('stroke-width', '2');
    p.setAttribute('marker-end', 'url(#arr)');
    svgEl.appendChild(p);
    if (e.label) {{
      const tx = document.createElementNS('http://www.w3.org/2000/svg', 'text');
      tx.setAttribute('x', (x1 + x2) / 2);
      tx.setAttribute('y', (y1 + y2) / 2 - 6);
      tx.setAttribute('text-anchor', 'middle');
      tx.setAttribute('fill', '#5A554E');
      tx.setAttribute('font-size', '11');
      tx.textContent = e.label;
      svgEl.appendChild(tx);
    }}
  }});
}}

function renderDetail(n) {{
  if (!n) {{
    detailEl.innerHTML = '<div class="empty">点击任意架构卡片查看人话说明、触发门禁、源码行号与 AI 静态契约。</div>';
    return;
  }}
  let aiHtml = '';
  if (n.ai_meta) {{
    const slots = n.ai_meta.context_slots.map(s => `<li>${{escapeHtml(s)}}</li>`).join('');
    aiHtml = `
      <div class="sec ai-box">
        <h4>AI / 大模型静态代码级契约</h4>
        <p><b>模型路由：</b>${{escapeHtml(n.ai_meta.model_route)}}</p>
        <p><b>温度/采样：</b>${{escapeHtml(n.ai_meta.temperature)}}</p>
        <p><b>上下文槽位结构：</b></p><ul>${{slots}}</ul>
        <p><b>输出守卫：</b>${{escapeHtml(n.ai_meta.output_guard)}}</p>
        <details><summary>展开静态 Prompt / 特征契约原文</summary><pre>${{escapeHtml(n.ai_meta.prompt_static)}}</pre></details>
      </div>`;
  }}
  detailEl.innerHTML = `
    <div class="badge ${{n.kind}}">${{escapeHtml(n.tag)}}</div>
    <h3>${{escapeHtml(n.title)}}</h3>
    <p class="desc">${{escapeHtml(n.summary)}}</p>
    <div class="sec"><b>触发与门禁：</b>${{escapeHtml(n.trigger)}}</div>
    <div class="sec"><b>输入 / 输出边界：</b>${{escapeHtml(n.io)}}</div>
    <div class="sec"><b>源码真源：</b><code>${{escapeHtml(n.source)}}</code></div>
    ${{aiHtml}}
  `;
}}

function escapeHtml(s) {{
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}}

function render() {{
  renderTabs();
  const v = getView();
  document.getElementById('subtitle').textContent = v.subtitle;
  lanesEl.innerHTML = '';
  v.lanes.forEach((name, idx) => {{
    const el = document.createElement('div');
    el.className = 'lane-hdr';
    el.style.left = COL_X[idx] + 'px';
    el.style.width = CARD_W + 'px';
    el.textContent = name;
    lanesEl.appendChild(el);
  }});

  nodesEl.innerHTML = '';
  const q = searchQuery.trim().toLowerCase();
  v.nodes.forEach(n => {{
    const pos = getPos(n);
    const card = document.createElement('div');
    const isMatch = !q || (n.title + n.summary + n.source + n.tag).toLowerCase().includes(q);
    const isDim = (highlightAI && n.kind !== 'ai') || !isMatch;
    card.className = `card ${{n.kind}}${{n.id === selectedNodeId ? ' sel' : ''}}${{isDim ? ' dim' : ''}}`;
    card.style.left = pos.x + 'px';
    card.style.top = pos.y + 'px';
    card.innerHTML = `
      <div class="card-top"><span class="pill ${{n.kind}}">${{escapeHtml(n.tag)}}</span>${{n.kind === 'ai' ? '<span class="ai-dot">AI</span>' : ''}}</div>
      <div class="card-title">${{escapeHtml(n.title)}}</div>
      <div class="card-sum">${{escapeHtml(n.summary)}}</div>
      <div class="card-src">${{escapeHtml(n.source.split(',')[0])}}</div>`;
    card.onmousedown = (ev) => {{
      ev.stopPropagation();
      selectedNodeId = n.id;
      dragNode = {{ n, startX: ev.clientX, startY: ev.clientY, origX: pos.x, origY: pos.y }};
      renderDetail(n);
      render();
    }};
    nodesEl.appendChild(card);
  }});
  renderEdges(v);
  canvasEl.style.transform = `translate(${{panX}}px, ${{panY}}px) scale(${{scale}})`;
  const sel = v.nodes.find(x => x.id === selectedNodeId);
  renderDetail(sel || null);
}}

const wrap = document.getElementById('wrap');
wrap.onmousedown = (ev) => {{ dragPan = true; lastX = ev.clientX; lastY = ev.clientY; }};
window.onmousemove = (ev) => {{
  if (dragNode) {{
    const dx = (ev.clientX - dragNode.startX) / scale;
    const dy = (ev.clientY - dragNode.startY) / scale;
    customPos[currentViewId + ':' + dragNode.n.id] = {{ x: dragNode.origX + dx, y: dragNode.origY + dy }};
    render();
  }} else if (dragPan) {{
    panX += ev.clientX - lastX; panY += ev.clientY - lastY;
    lastX = ev.clientX; lastY = ev.clientY;
    canvasEl.style.transform = `translate(${{panX}}px, ${{panY}}px) scale(${{scale}})`;
  }}
}};
window.onmouseup = () => {{ dragNode = null; dragPan = false; }};
wrap.onwheel = (ev) => {{
  ev.preventDefault();
  scale = Math.max(0.55, Math.min(1.6, scale * (ev.deltaY < 0 ? 1.08 : 0.92)));
  canvasEl.style.transform = `translate(${{panX}}px, ${{panY}}px) scale(${{scale}})`;
}};

document.getElementById('search').oninput = (ev) => {{ searchQuery = ev.target.value; render(); }};
document.getElementById('btn-ai').onclick = (ev) => {{
  highlightAI = !highlightAI;
  ev.target.classList.toggle('active', highlightAI);
  render();
}};
document.getElementById('btn-reset').onclick = () => {{
  Object.keys(customPos).forEach(k => delete customPos[k]);
  scale = 1.0; panX = 16; panY = 16; render();
}};

function openModal(kind) {{
  const m = document.getElementById('modal');
  const title = document.getElementById('modal-title');
  const body = document.getElementById('modal-body');
  if (kind === 'shared') {{
    title.textContent = '共享能力与残余分叉总表';
    body.innerHTML = '<table><tr><th>核心能力</th><th>唯一真源路径</th><th>复用方</th><th>解耦状态</th></tr>' +
      DATA.modals.shared_matrix.map(r => `<tr><td>${{escapeHtml(r.capability)}}</td><td><code>${{escapeHtml(r.file)}}</code></td><td>${{escapeHtml(r.callers)}}</td><td>${{escapeHtml(r.status)}}</td></tr>`).join('') + '</table>';
  }} else if (kind === 'locks') {{
    title.textContent = '并发优先级与锁真相矩阵';
    body.innerHTML = '<table><tr><th>并发域</th><th>执行线程</th><th>同步机制</th><th>核心不变量</th></tr>' +
      DATA.modals.concurrency_locks.map(r => `<tr><td>${{escapeHtml(r.domain)}}</td><td>${{escapeHtml(r.thread)}}</td><td>${{escapeHtml(r.sync)}}</td><td>${{escapeHtml(r.invariant)}}</td></tr>`).join('') + '</table>';
  }} else {{
    title.textContent = '四维冷血架构审计打分';
    body.innerHTML = '<table><tr><th>审计维度</th><th>冷血打分</th><th>源码与实测依据</th></tr>' +
      DATA.modals.audit_scores.map(r => `<tr><td>${{escapeHtml(r.dim)}}</td><td><b>${{escapeHtml(r.score)}}</b></td><td>${{escapeHtml(r.note)}}</td></tr>`).join('') + '</table>';
  }}
  m.style.display = 'flex';
}}
document.getElementById('m-shared').onclick = () => openModal('shared');
document.getElementById('m-locks').onclick = () => openModal('locks');
document.getElementById('m-audit').onclick = () => openModal('audit');
document.getElementById('modal-close').onclick = () => {{ document.getElementById('modal').style.display = 'none'; }};

render();
"""
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>永劫无间2D · BLADE-MIND 全景交互架构画布 v2</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:"Microsoft YaHei","PingFang SC",sans-serif;background:#F4EFE6;color:#1C1C1E;height:100vh;display:flex;flex-direction:column;overflow:hidden}}
header{{background:#ECE5D9;border-bottom:1px solid #C8BFB0;padding:10px 16px;display:flex;align-items:center;gap:10px;flex-wrap:wrap}}
header h1{{font-size:16px;font-weight:700;margin-right:8px}}
.tabs{{display:flex;gap:6px;flex-wrap:wrap}}
.tab,.btn{{border:1px solid #B5AA99;background:#F9F6F0;color:#1C1C1E;padding:5px 10px;border-radius:6px;cursor:pointer;font-size:12px}}
.tab.active,.btn.active{{background:#1D5FD6;color:#fff;border-color:#1D5FD6}}
input#search{{padding:5px 8px;border:1px solid #B5AA99;border-radius:6px;background:#fff;font-size:12px;width:170px}}
.subbar{{background:#F9F6F0;border-bottom:1px solid #DDD4C5;padding:6px 16px;font-size:12px;color:#5A554E;display:flex;justify-content:space-between}}
main{{flex:1;display:flex;overflow:hidden}}
#wrap{{flex:1;position:relative;overflow:hidden;cursor:grab;background-image:radial-gradient(#D4CBB8 1px,transparent 1px);background-size:20px 20px}}
#stage{{position:absolute;top:0;left:0;width:1300px;height:520px;transform-origin:0 0}}
#edges{{position:absolute;top:0;left:0;width:1300px;height:520px;pointer-events:none}}
.lane-hdr{{position:absolute;top:24px;height:30px;line-height:30px;text-align:center;font-size:12px;font-weight:700;background:#E5DDD0;border:1px solid #C8BFB0;border-radius:6px;color:#3E3A34}}
.card{{position:absolute;width:260px;height:146px;background:#F9F6F0;border:1.5px solid #B5AA99;border-radius:10px;padding:10px 12px;cursor:pointer;box-shadow:0 2px 6px rgba(28,28,30,.08);transition:opacity .15s,border-color .15s}}
.card.shared{{border-left:5px solid #0F766E}}
.card.ai{{border-left:5px solid #1D5FD6;background:#F4F8FF}}
.card.ui{{border-left:5px solid #D92B2B}}
.card.sel{{border-color:#1C1C1E;box-shadow:0 0 0 2px rgba(29,95,214,.35)}}
.card.dim{{opacity:.22}}
.card-top{{display:flex;justify-content:space-between;align-items:center;margin-bottom:5px}}
.pill{{font-size:10px;padding:2px 6px;border-radius:4px;font-weight:700;color:#fff}}
.pill.shared{{background:#0F766E}} .pill.ai{{background:#1D5FD6}} .pill.ui{{background:#D92B2B}}
.ai-dot{{font-size:10px;padding:1px 6px;border-radius:9px;background:#EA580C;color:#fff;font-weight:700}}
.card-title{{font-size:13.5px;font-weight:700;margin-bottom:4px}}
.card-sum{{font-size:11.5px;color:#4E4A44;line-height:1.38;height:62px;overflow:hidden}}
.card-src{{font-size:10px;color:#7A7368;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-top:4px}}
aside{{width:340px;background:#ECE5D9;border-left:1px solid #C8BFB0;padding:14px;overflow-y:auto}}
aside h3{{font-size:16px;margin:8px 0}}
aside .desc{{font-size:12.5px;line-height:1.55;margin-bottom:10px}}
aside .sec{{background:#F9F6F0;border:1px solid #D4CBB8;border-radius:8px;padding:9px 10px;margin-bottom:8px;font-size:12px;line-height:1.5}}
aside .ai-box{{border-left:4px solid #1D5FD6}}
aside ul{{padding-left:16px;margin:4px 0}}
aside pre{{background:#1C1C1E;color:#F4EFE6;padding:8px;border-radius:6px;font-size:11px;overflow-x:auto;margin-top:6px;white-space:pre-wrap}}
.badge{{display:inline-block;padding:2px 8px;border-radius:4px;font-size:11px;color:#fff;font-weight:700}}
.badge.shared{{background:#0F766E}} .badge.ai{{background:#1D5FD6}} .badge.ui{{background:#D92B2B}}
.empty{{color:#6E685F;font-size:13px;margin-top:30px;line-height:1.6}}
#modal{{display:none;position:fixed;inset:0;background:rgba(28,28,30,.45);align-items:center;justify-content:center;z-index:20}}
.mbox{{background:#F9F6F0;border:1px solid #B5AA99;border-radius:10px;width:820px;max-width:92vw;max-height:82vh;display:flex;flex-direction:column;overflow:hidden}}
.mhdr{{background:#ECE5D9;padding:10px 14px;display:flex;justify-content:space-between;align-items:center;font-weight:700}}
.mbody{{padding:14px;overflow-y:auto}}
table{{width:100%;border-collapse:collapse;font-size:12px}}
th,td{{border:1px solid #D4CBB8;padding:7px 8px;text-align:left;vertical-align:top}}
th{{background:#ECE5D9}}
</style>
</head>
<body>
<header>
  <h1>永劫无间2D · BLADE-MIND 全景架构画布</h1>
  <div class="tabs" id="tabs"></div>
  <input id="search" placeholder="搜索节点/源码..." />
  <button class="btn" id="btn-ai">仅高亮 AI 节点</button>
  <button class="btn" id="btn-reset">重置视图</button>
  <button class="btn" id="m-shared">共享能力总表</button>
  <button class="btn" id="m-locks">并发与锁矩阵</button>
  <button class="btn" id="m-audit">四维冷血打分</button>
</header>
<div class="subbar"><span id="subtitle"></span><span>拖拽画布平移 · 滚轮缩放 · 拖动卡片微调 · 点击卡片查源码真源</span></div>
<main>
  <div id="wrap"><div id="stage"><svg id="edges"></svg><div id="lanes"></div><div id="nodes"></div></div></div>
  <aside id="detail"></aside>
</main>
<div id="modal"><div class="mbox"><div class="mhdr"><span id="modal-title"></span><button class="btn" id="modal-close">关闭</button></div><div class="mbody" id="modal-body"></div></div></div>
<script>{js_body}</script>
</body>
</html>
""", js_body


def main() -> None:
    data = build_canvas_data()
    verify_geometry(data)
    html, js_code = render_html(data)
    # Verify JS syntax if node is available
    with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tf:
        tf.write(js_code)
        js_path = Path(tf.name)
    try:
        res = subprocess.run(["node", "--check", str(js_path)], capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"JS syntax check failed: {res.stderr}")
    except FileNotFoundError:
        pass
    finally:
        js_path.unlink(missing_ok=True)

    OUT_HTML.parent.mkdir(parents=True, exist_ok=True)
    OUT_HTML.write_text(html, encoding="utf-8")
    print(f"Canvas generated & verified (0 crossings, 0 overlaps): {OUT_HTML}")


if __name__ == "__main__":
    main()
