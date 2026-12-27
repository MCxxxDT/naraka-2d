# GEMINI.md — 永劫无间2D（BLADE-MIND）协作指引

本项目为高校《人工智能与游戏》期末课程作品。**课程作业底线与协作指引统一维护在根目录 [AGENTS.md](./AGENTS.md)**，动手前请先快速阅读。

### 30 秒速览
- **核心底线**：保留 Python/`pygame-ce` 60 FPS 离线可玩、核心逻辑与渲染解耦（`core/engine/ai/coach` 不导入 `pygame`）、四层 AI 对照体系（规则 FSM / 0ms 作弊 / ≥200ms 公平深度 AI + GRU + DDA / 异步离线可降级复盘）、答辩可演示性与 `docs/`、`eval/`、`results/` 课程交付物。
- **鼓励自由发挥**：UI 视觉、水墨质感、战斗手感、地图玩法与 AI 算法升级等全部欢迎协作者自由创新；若改到模型输入输出结构，记得同步重训更新 `models/` 权重并跑一遍无头 `pytest` 回归测试。
