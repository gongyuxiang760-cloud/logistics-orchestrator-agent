# A07 车货匹配

- **权威需求**：`01-requirement/working-baseline.md`（修订 **v3.1 · 2026-12-26**：「匹配试算链」+ 业务本体 / 适配漏斗 / 多因子评分 / 单吨与回程增量口径 / **自有车队 55 台（5 台原表建档 + 50 台演示假数据，真实信息到位后替换）** MATCH-001–028）
- **同目录**：`01-requirement/ears.md`、`srs.md`；`02-design/design.md`（v3.1）、`api.md`；`03-tasks/tasks.md`（M1–M19）；`04-test/cases.md`（走法 / 追问 / 承运商 / 委派 / 漏斗 / 评分 / 单吨 / 回程增量 / 未接入边界用例，期望值未经业务签认）
- **G1 状态**：未过 G1（工作基线）；用例期望值未经甲方签认
- **平台落点**：`PLATFORM-P0/01-requirement/working-baseline.md` US-P0-24（POC-57–66）与 US-P0-25（POC-67–74）；设计 `PLATFORM-P0/02-design/poc-architecture.md` 第 16 / 17 节（DD-POC-62–81）；任务 `PLATFORM-P0/03-tasks/tasks-poc.md` P73–P89；可运行 POC `platform-poc/`（`server/modules/match.py`、`server/engine/match_rules.py`、`fleet_roster` 表）
- **改稿**：只改本目录 Markdown；Word / 过程修订稿不是源头（见 `../../00-governance/baseline.md`）
- **归档**：v2.0（12-25）归档于 `../../70-archive/2026-12-26-a07-v2.0/`；v1.2（12-14）归档于 `../../70-archive/2026-12-25-a07-v1.2/`
- **口径要点**：A07 是「匹配的试算」链路而不是自动指派车；数字由规则与原表引擎算出，结论写「估算」；唯一写操作是向承运商委派，须审批、批准后写运输系统并读回核对。**车队按 55 台（用户 12-26 确认）**：5 台原表建档 + 50 台演示假数据（用户 12-26「先补假数据，真实信息到位后再替换」），真实档案到位后整表替换并重算；位置 / 空驶距离 / 路网 / ETA 未接入写「待收集」不编造；全局运筹优化与历史回放验证列二期
- 源：过程文件 A07修订稿 + 12-25 规划沟通会 + 12-23 李经理三层匹配
