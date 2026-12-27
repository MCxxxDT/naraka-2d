# 永劫无间2D (NARAKA-2D · BLADE-MIND v2.0)

> **《人工智能与游戏》期末课程项目（真·永劫内核 + 四层落日武阁 + 征神之路）**  
> **核心答辩卖点**：拒绝 0ms 读指令作弊 —— 用 **200ms 公平人类反应延迟** 的深度 AI（BC + 掩码 PPO + 在线 GRU + DDA），打出《永劫无间》式太刀的真实心理博弈。  
> *说明：本项目为高校课程学习与非商业 AI 技术研究致敬作品，与网易《永劫无间》官方无关。*

### 🤝 协作者 1 分钟拉取与运行
```powershell
git clone https://github.com/MCxxxDT/naraka-2d.git
cd naraka-2d
uv venv .venv --python 3.12
uv pip install --python .venv\Scripts\python.exe pygame-ce numpy matplotlib pytest
# 推理只需 CPU 版 torch（体积小、装得快；默认 torch 是数 GB 的 CUDA 版，教室电脑慎装）：
uv pip install --python .venv\Scripts\python.exe torch --index-url https://download.pytorch.org/whl/cpu
.venv\Scripts\python.exe main.py
```
*(仓库已附带训练好的 `models/ppo_fair_200ms.pt` 与 `models/gru_style.pt`，拉取安装依赖后即可直接开玩！)*

---

## ✨ v2.0 核心特性一览

- **完整独立游戏界面与三大模式**：启动即见水墨主界面（飘落竹叶 + 远山晕染），支持鼠标点选或快捷键进入：
  1. **征神之路 · 落日武阁（PVE 四层闯关）**：从零层庭院一路杀上三层飞檐天台连战 4 关首领（破除银白「罡气盾」触发破罡处决，每层通关 3 选 1 魂玉强化：`噬魂斩 / 金石振 / 幽冥步 / 飞索绝影 / 青囊秘术 / 焚天怒意`，关底挑战 200ms 公平深度 AI 驱动的「墨刃心魔」）。
  2. **论剑台 · 1v1 公平博弈（答辩主舞台）**：备战配置页可选对手 AI、开局楼层与透视开关，局内随时按 `1/2/3` 实时对比 **传统规则 FSM / 0ms 作弊 AI / 200ms 公平深度 AI**。
  3. **武道试招 · 极速道场**：4 步交互式上手教学（真蓝霸体顶平 A → 红振破罡处决 → 蓄转闪骗振 → 二段 `Q` 飞索与进楼打药）。
  - 配套 **剑谱图鉴页、系统设置页（音量/近战自动锁敌/默认慢放）、局内 `ESC` 暂停菜单**，全面杜绝 Windows 中文输入法吞键。
- **真·永劫太刀规则与慢节奏高可读手感**：
  - **真·蓝霸体**：进入蓄力仅 **0.08 秒（5 帧）** 即刻激活全程真·蓝霸体（脚下亮靛蓝进度环），**免疫所有白刀平 A 与飞索打断**；
  - **白白蓝三段**：左键连击为 `白1 → 白2 → 蓝3`（第 3 段自动带蓝霸体可被振刀），彻底堵死无脑平 A 灌死人的退化套路；
  - **二段式 `Q` 飞索（3 根线轴 + 360px 射程限制）**：按 `Q` 亮出深青 360px 最大射程圆环与激光准星 → 左键点击目标发射（右键或再按 `Q` 取消）；
  - **凝血丸打药 (`C`) + 定时返魂花 + 隐身竹林**：四层「落日武阁」（0F 竹林庭院 / 1F 阁楼正厅 / 2F 雕花雅阁 / 3F 飞檐天台）可自由进门、上旋梯、跳南窗跨层拉扯，AI 同样会跨层追击、追打凝血丸。
- **200ms 公平延迟硬隔离与可视证明**：蓝霸体前摇 `14 帧 (233ms) < 200ms 延迟 (12 帧) + 红振前摇 4 帧 (267ms)`；按 `F2` 直接在擂台画出 `AI视角 (-200ms)` 延迟虚影；右侧面板明文播报 `当前反制战术`。
- **异步云端 LLM 复盘教练与离线 SVG 战报**：BO3 终局在后台守护线程异步生成武侠复盘（OpenAI 兼容接口 + 无 Key/超时自动降级本地模板），一键按 `H` 浏览离线宣纸 HTML 战报。

---

## 🚀 快速运行

```powershell
# 默认启动完整水墨主界面（推荐）
.venv\Scripts\python.exe main.py

# 命令行快捷直达特定模式（可选）
.venv\Scripts\python.exe main.py --mode showdown            # 直入征神之路闯关
.venv\Scripts\python.exe main.py --mode dojo                # 直入 4 步武道试招道场
.venv\Scripts\python.exe main.py --mode duel --ai ppo --debug --spectator  # 答辩 AI 观战+虚影演示
```

**常用操控**：`WASD` 走位 · 左键/`J` 白白蓝三连与长按真蓝霸体 · 右键/`K` 红光振刀 · `Space/Shift` 闪避/蓄转闪 · **`Q` 瞄准飞索 + 左键发射（右键取消）** · `C` 凝血丸打药 · `F` 受击无敌拆火 · `V` 怒气觉醒 · `ESC` 暂停菜单 · `[1/2/3]` 切 AI · `[F1]` 观战 · `[F2]` 200ms 虚影 · `[F3]` 慢放 · `[F4]` DDA · `[R]` 重开 · `[H]` HTML 战报 · `[M]` 返回主页。

---

## 📊 v2.0 量化实验结果（RTX 3060 + 240 局无头实测）

| 实验模块 | 核心实测指标 | 产物路径 |
| :--- | :--- | :--- |
| **PPO 强化学习收敛 (RTX 3060)** | 318.6 秒完成 71,680 决策步，200ms 公平评测胜率 `35.0% → 100.0%`（血差 `+562.1`） | [fig1_ppo_learning_curve.png](results/figures/fig1_ppo_learning_curve.png) |
| **三类 AI × 五流派胜率矩阵 (240 局)** | 规则 FSM `58.8%` vs **200ms 公平 PPO `88.8%`**（+30%，会主动振刀且可被蓄转闪骗振 `0.2`） vs 0ms 作弊 AI `100.0%`（场均必振 `3.06`、被骗振 `0.00`） | [fig2_winrate_matrix.png](results/figures/fig2_winrate_matrix.png) |
| **在线 GRU 流派识别 (200ms 延迟特征)** | 留出测试集（1,556 窗口，对局级零泄露切分）总体准确率 **80.78%**（骗振流 89.5%、振刀流 85.6%） | [fig3_gru_confusion_matrix.png](results/figures/fig3_gru_confusion_matrix.png) |
| **DDA 新手体验对比 (24 局连续)** | 新手胜率 `16.7% → 41.7%`（**精准命中 35%~55% 心流区**），局均存活 `26.7s → 37.3s`，局均振刀 `1.29 → 2.46 次/局`（AI 延迟 `200ms → 263ms`） | [fig4_dda_novice_comparison.png](results/figures/fig4_dda_novice_comparison.png) |

---

## 📚 课程文档与离线交互架构画布

- [课程项目报告](docs/课程项目报告.md)
- [系统使用手册](docs/系统使用手册.md)
- [答辩 PPT 大纲](docs/答辩PPT大纲.md)
- [组员分工](docs/组员分工.md)（答辩前填写）
- [全景交互架构画布（离线单文件 HTML）](docs/blade_mind_workflow_canvas_v1.html)
