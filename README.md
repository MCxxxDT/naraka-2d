<p align="center">
  <img src="docs/assets/banner.svg" alt="永劫无间2D · BLADE-MIND" width="100%">
</p>

<p align="center">
  <strong>拒绝 0ms 读指令作弊 —— 一个只用 200ms 人类反应延迟跟你打心理战的太刀 AI。</strong>
</p>

<p align="center">
  <img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-1c1c1e?style=flat-square">
  <img alt="pygame-ce" src="https://img.shields.io/badge/pygame--ce-2.x-b23426?style=flat-square">
  <img alt="PyTorch" src="https://img.shields.io/badge/PyTorch-CPU-2c4a6e?style=flat-square">
  <img alt="Tests 64 passed" src="https://img.shields.io/badge/tests-64%20passed-4a7256?style=flat-square">
</p>

**永劫无间2D（BLADE-MIND）** 是一款 2D 太刀博弈游戏，把《永劫无间》的核心心理战——白刀、蓝霸体、红振刀、蓄转闪骗振——完整搬进四层「落日武阁」。对手 AI 不读你的指令：它看到的画面永远比真实战况晚 **200ms**，和人类玩家的反应延迟一致，所以它必须预判你的节奏，也真的能被你的蓄转闪骗到出振。

## 快速开始

```powershell
git clone https://github.com/MCxxxDT/naraka-2d.git
cd naraka-2d
uv venv .venv --python 3.12
uv pip install --python .venv\Scripts\python.exe pygame-ce numpy matplotlib pytest
# 推理只需 CPU 版 torch（体积小、装得快；默认 torch 是数 GB 的 CUDA 版）：
uv pip install --python .venv\Scripts\python.exe torch --index-url https://download.pytorch.org/whl/cpu
.venv\Scripts\python.exe main.py
```

仓库已附带训练好的 `models/ppo_fair_200ms.pt` 与 `models/gru_style.pt`，装完依赖即可直接开玩。

```powershell
.venv\Scripts\python.exe main.py --mode showdown   # 直入征神之路闯关
.venv\Scripts\python.exe main.py --mode dojo       # 直入武道试招道场
.venv\Scripts\python.exe main.py --mode duel --ai ppo --debug --spectator  # AI 观战 + 延迟虚影
```

## 三种玩法

| 模式 | 玩什么 |
| :--- | :--- |
| **征神之路 · 落日武阁** | PVE 四层闯关：从竹林庭院一路打上三层飞檐天台，破除首领「罡气盾」触发绝命处决，每层通关三选一魂玉强化，终战 200ms 墨刃心魔 |
| **论剑台 · 1v1 博弈** | 选对手、选楼层开打；局内按 `1/2/3` 实时切换三档 AI，`F2` 打开 200ms 延迟虚影，赛后有复盘战报 |
| **武道试招 · 极速道场** | 30 秒四步教学：蓝霸体顶平 A → 红振处决 → 蓄转闪骗振 → 飞索瞄准与进楼打药 |

外加剑谱图鉴、系统设置、暂停菜单；四层楼阁可进门、上旋梯、跳南窗跨层拉扯，AI 同样会跨层追击。

## 核心机制

- **真·蓝霸体**：蓄力 0.08 秒（5 帧）即激活，免疫一切白刀与飞索打断，脚下亮起靛蓝进度环。
- **白白蓝三连**：左键连击为 `白1 → 白2 → 蓝3`，第三段自动带蓝霸体、可被振刀——无脑平 A 灌不死人。
- **红振与骗振**：振刀克制所有蓝霸体；蓄力中按空格蓄转闪，专骗对手的预判振刀。
- **二段式飞索**：按 `Q` 亮出 360px 射程圆环与准星，左键点选目标发射，3 根线轴。
- **凝血丸 / 拆火 / 觉醒**：`C` 读条回血，`F` 受击无敌震退，满怒 `V` 觉醒震飞破蓝。
- **公平定理**：蓝霸体前摇 14 帧（233ms）< 200ms 延迟 + 4 帧红振前摇（267ms）——公平 AI 振得到真蓄力，却必然被蓄转闪骗振，这正是博弈成立的数学根基。

## 三档 AI

| 对手 | 延迟 | 打法 | 240 局胜率 |
| :--- | :--- | :--- | :--- |
| 传统规则 FSM | 200ms | 手写状态机，节奏可预测 | 58.8% |
| 0ms 作弊 AI | 0ms | 实时读指令，松手瞬间必振、永不被骗 | 100% |
| **200ms 公平深度 AI** | **200ms** | BC + 掩码 PPO + 在线 GRU 流派识别 + DDA 调难 | **88.8%** |

公平 AI 会实时识别你的流派（莽夫白刀 / 蓄力赌狗 / 龟缩振刀 / 蓄转闪骗振），并在右侧面板明文播报它正在用的反制战术；DDA 会把新手胜率稳在 35%–55% 的心流区。局内按 `F1` 观战、`F2` 透视延迟虚影、`F3` 慢放、`F4` 开关 DDA。

## 实验结果

| 实验 | 结果 | 图 |
| :--- | :--- | :--- |
| PPO 训练收敛（RTX 3060） | 318.6 秒 / 71,680 决策步，公平评测胜率 35.0% → 100.0% | [fig1](results/figures/fig1_ppo_learning_curve.png) |
| 三档 AI × 五流派（240 局） | FSM 58.8% / 200ms PPO 88.8% / 0ms 作弊 100% | [fig2](results/figures/fig2_winrate_matrix.png) |
| GRU 流派识别（1,556 窗口留出集） | 总体准确率 80.78%（骗振流 89.5%、振刀流 85.6%） | [fig3](results/figures/fig3_gru_confusion_matrix.png) |
| DDA 新手体验（24 局） | 新手胜率 16.7% → 41.7%，局均振刀 1.29 → 2.46 次 | [fig4](results/figures/fig4_dda_novice_comparison.png) |

<p align="center">
  <img src="results/figures/fig2_winrate_matrix.png" alt="三档 AI × 五流派胜率矩阵" width="72%">
</p>

## 操作

| 按键 | 动作 | 按键 | 动作 |
| :--- | :--- | :--- | :--- |
| `WASD` | 走位 | `Q` + 左键 | 瞄准并发射飞索（右键取消） |
| 左键 / `J` | 白白蓝三连，长按蓝霸体蓄力 | `C` | 凝血丸打药 |
| 右键 / `K` | 红光振刀 | `F` | 受击拆火 |
| `Space` / `Shift` | 闪避 / 蓄转闪 | `V` | 怒气觉醒 |
| `1/2/3` | 切换 AI 档位 | `ESC` | 暂停 |

## 架构

```
blade_mind/
├── core/      # 帧数据与配置（单一事实源）、类型、世界地图
├── engine/    # 固定步长战斗引擎、征神之路、LLM 复盘教练
├── ai/        # 规则 FSM / 0ms 作弊 / 掩码 PPO + GRU 流派识别 + DDA
└── client/    # 水墨渲染、菜单界面、输入与音效
main.py        # 入口：菜单 / 闯关 / 论剑 / 道场
models/        # 训练好的 PPO 与 GRU 权重
tests/         # 64 项无头测试
```

终局后有异步 LLM 复盘教练生成武侠风战报（OpenAI 兼容接口，无 Key 时自动降级本地模板），按 `H` 查看离线 HTML 战报。

## 文档

- [系统使用手册](docs/系统使用手册.md)
- [全景交互架构画布（离线单文件 HTML）](docs/blade_mind_workflow_canvas_v1.html)

---

<p align="center"><sub>非商业致敬作品，与网易《永劫无间》官方无关。</sub></p>
