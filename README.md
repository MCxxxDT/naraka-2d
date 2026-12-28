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
  <img alt="Tests 92 passed" src="https://img.shields.io/badge/tests-92%20passed-4a7256?style=flat-square">
</p>

**永劫无间2D（BLADE-MIND v4.0）** 是一款 2D 武侠心理博弈游戏（高校《人工智能与游戏》期末课程项目），新增 **无尽征神塔（8 套建筑主题无限轮换、持久化血量与补给、Boss 视野范围与不跨层透视、战后地面掉落与后台静默针对训练）**、**官方《永劫无间》PC 键位**（`E` 交互拾取/传送、`Tab` 背包、`1/2` 切兵、`4` 凝血丸、`Q+左键` 飞索可钩地面、`0/G` 丢弃武器）、**白绿蓝紫金红六阶武器品质**与**真·振刀掉落赤手空拳**机制，同时完整保留 200ms 公平延迟隔离与三档 AI 对照体系。

## 快速开始

```powershell
git clone https://github.com/MCxxxDT/naraka-2d.git
cd naraka-2d
uv venv .venv --python 3.12
# Windows 11 若智能应用控制拦截 pygame-ce 2.5.9，建议固定安装已验证签名友好的 2.5.5：
uv pip install --python .venv\Scripts\python.exe pygame-ce==2.5.5 numpy matplotlib pytest
# 推理只需 CPU 版 torch（体积小、装得快；默认 torch 是数 GB 的 CUDA 版）：
uv pip install --python .venv\Scripts\python.exe torch --index-url https://download.pytorch.org/whl/cpu
.venv\Scripts\python.exe main.py
```

仓库已附带训练好的 `models/ppo_fair_200ms.pt` 与 `models/gru_style.pt`，装完依赖即可直接开玩。

```powershell
.venv\Scripts\python.exe main.py --mode tower      # 直入无尽征神塔（八境无限轮换）
.venv\Scripts\python.exe main.py --mode showdown   # 直入剧情征神之路六关闯关
.venv\Scripts\python.exe main.py --mode dojo       # 直入武道试招道场
.venv\Scripts\python.exe main.py --mode duel --ai ppo --floor 3 --debug --spectator  # 观澜回廊 AI 观战 + 延迟虚影
```

## 三种玩法

| 模式 | 玩什么 |
| :--- | :--- |
| **征神之路 · 落日武阁** | PVE **六层六关 + 两步式选关整备 + 等级养成**：先在 2×3 选关页择关，再进入战前整备页择英雄/神兵；从 `0F 竹林庭院` 登顶 `5F 飞檐天台`；**未通关楼层封印不可跨入**；引入 `Lv.1→20` 经验等级与混合门槛（落后 1–5 级软压制，>5 级硬锁需重刷升级）；**通关后设 1.6s 破关结算与 0.7s 魂玉防误触锁**；前置与重刷操作均反哺后续首领（≥200ms） |
| **论剑台 · 1v1 博弈** | 自由选英雄、兵器、六大地图与三档 AI；局内按 `1/2/3` 实时切换三档 AI，`F2` 打开 200ms 延迟虚影与墙体/石柱遮挡射线，赛后有复盘战报 |
| **武道试招 · 极速道场** | 自由训练场 + 四步教学：默认**木桩模式（关闭 AI）**，底部栏随时切换**英雄 / 神兵 / AI 模式（木桩/慢速蓝斩/振刀陪练/实战切磋，快捷键 `G`）**与 **`T` 满怒满血** |

外加剑谱图鉴、系统设置、暂停菜单（全中文输入法扫描码兜底）；六层楼阁（庭院 / 正厅 / 雅阁 / **观澜回廊** / **陨星演武场** / 飞檐天台）配备平滑跟拍镜头与右下角半透明小地图，可进门、上旋梯、过虹桥、跳南窗/飞檐跨层拉扯，AI 同样会跨层追击。

## 核心机制

- **三英雄与三神兵（2.5D 立绘人物 + 独立技能）**：重绘 **2.5D 侧身古风侠客**（取代旧版圆盘棋子），实装 **宁红夜**（`昆仑诀` 压制回精 / `赤练无明`）、**季沧海**（`燎原劲` 灼烧 / `迅烈如火`）、**顾清寒**（`冰心诀` 回血冰缓 / `冰寒飞影`），配 **横刀（曲步）**、**长枪（哪吒闹海 / 横扫千军）**、**拳刃（闯步：蓄力与白刀连段按方向+闪避突进且保留蓄力层数）**。
- **楼层渐进封印 + 等级门槛 + 防误触结算**：征神第 1 关仅开放 `0F`，未解锁楼层呈现铜铁封印门不可跨入；战败/重刷/通关均获 XP 升级（本地保存于 `reports/showdown_save.json`）；破关后展示 1.6s **「破关斩将！」** 缓冲与 0.7s 魂玉防误触保护进度条。
- **全屏纯净战斗 + `F2` 滑出 AI 透视抽屉**：默认 **`1280×720` 全屏无遮挡战场**，不常驻剧透 AI 策略概率；按下 **`F2`** 或点击右上角 **`AI透视`** 按钮即可滑出半透明玄墨分析抽屉（切换三档 AI、观察 `-200ms` 延迟虚影、GRU 流派、跨关习战档案与 DDA 调难）。
- **暮色玄墨 + 赤阳朱砂视觉**：主界面采用离线高清原画（`assets/images/`）搭配无卡片竖排书法菜单、动态余烬落叶与赤阳呼吸光；剑谱融合暗调狂草水墨原画；六层战场配灯笼暖光晕、分层披风/斗笠武侠角色与墨边刀光拖尾。
- **宽阔闪避空间与跟拍镜头**：庭院直径扩至 **1080px**（面积约为初版 **2.68 倍**），配平滑跟拍镜头与小地图，留出充裕的游走、拉扯与闪避博弈空间。
- **剑意碑争夺**：庭院、正厅、回廊与演武场定时刷新「剑意碑」，拾取获得 8 秒伤害 `+18%` / 回精 `+35%` 加成（25 秒重生）。
- **真·蓝霸体**：蓄力 0.08 秒（5 帧）即激活，免疫一切白刀与飞索打断，脚下亮起靛蓝进度环。
- **白白蓝三连**：左键连击为 `白1 → 白2 → 蓝3`，第三段自动带蓝霸体、可被振刀——无脑平 A 灌不死人。
- **红振与骗振**：振刀克制所有蓝霸体；蓄力中按空格蓄转闪，专骗对手的预判振刀。
- **二段式飞索**：按 `Q` 亮出 **420px** 射程圆环与准星，左键点选目标发射（3 根线轴，破军势魂玉扩至 4 根；零线轴或冷却期间禁止空开瞄准）。
- **竹林真隐匿**：敌方进入竹林且距离 >135px 时本体、头标与小地图点位同步隐藏。
- **凝血丸 / 拆火 / 觉醒**：`C` 读条回血，`F` 受击无敌震退，满怒 `V` 觉醒震飞破蓝。
- **公平定理**：蓝霸体前摇 14 帧（233ms）< 200ms 延迟 + 4 帧红振前摇（267ms）——公平 AI 振得到真蓄力，却必然被蓄转闪骗振，这正是博弈成立的数学根基。

## 跨关习战与三档 AI

在「征神之路」中，玩家每通关一层，`PlayerHabitProfile` 会汇总该关的白刀/蓝蓄/红振/骗振/打药统计（并融合终战前的 GRU 概率），在 **≥200ms 公平延迟底线不变** 的前提下作为战术先验注入后续首领，并在魂玉选择页与战斗右侧面板明文展示习得标签。

| 对手 | 延迟 | 打法 | 原基准 240 局 | 大场地（r=540px）抽检 |
| :--- | :--- | :--- | :--- | :--- |
| 传统规则 FSM | 200ms | 手写状态机，节奏可预测 | 58.8% | 57.5% |
| 0ms 作弊 AI | 0ms | 实时读指令，松手瞬间必振、永不被骗 | 100% | 100.0% |
| **200ms 公平深度 AI** | **200ms** | BC + 掩码 PPO + 在线 GRU 流派识别 + DDA 调难 | **88.8%** | **87.5%** |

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
├── core/      # 帧数据与配置（单一事实源）、类型、六层落日武阁地图
├── engine/    # 固定步长战斗引擎、剑意碑、六关征神之路与九大魂玉
├── ai/        # 规则 FSM / 0ms 作弊 / 掩码 PPO + GRU + DDA + 跨关习战档案
├── coach/     # 异步复盘教练与离线 HTML 战报（无 Key 自动降级）
└── client/    # 2.5D 武侠渲染、头像缓存、跟拍镜头与小地图、菜单与 32 项程序化音效
main.py        # 入口：菜单 / 征神整备台 / 论剑 / 道场
models/        # 训练好的 PPO 与 GRU 权重
tests/         # 82 项单元、无头与集成测试
```

终局后有异步 LLM 复盘教练生成武侠风战报（OpenAI 兼容接口，无 Key 时自动降级本地模板），按 `H` 查看离线 HTML 战报。

## 文档

- [系统使用手册](docs/系统使用手册.md)
- [协作指引与课程作业基线](AGENTS.md)
- [全景交互架构画布（离线单文件 HTML）](docs/blade_mind_workflow_canvas_v1.html)

---

<p align="center"><sub>非商业致敬作品，与网易《永劫无间》官方无关。</sub></p>
