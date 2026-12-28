# PLAN v0.28-r2 · 开单派车并回「单据录入」卡

日期：2026-12-26
依据：用户 2026-12-26 追问「为什么还有开单派车这个智能体，是从哪里来的」并选择「并回单据录入一张卡」；`working-baseline.md` v0.28-r2（US-P0-28 修订 · POC-99–100）；`poc-architecture.md` 第 20 节（DD-POC-102–103 修订）；`ui-user-requirements.md` L32。

## 事实依据

- 开单派车源自 12-23 承运商单据业务流程与痛点调研（北湾港务开单员在群内发车牌 / 证件 → 承运商调度人工筛自家车、一车一操作派单，系统派单晚 2–3 小时）。
- 在需求里写为 A04 运输单据处理下的场景 DOC-SC-05 与条款 DOC-016（A04-doc/01-requirement/srs.md），不是十个智能体里的独立一个（十个为 A04 / A05 / A10 / A11 / A12 / A03 / A13 / A01 / A02 / A07）。
- POC 内部把它做成独立意图 `dispatch` 与独立模块，欢迎页因此单列成一张卡，造成「多了个智能体」的观感。

## 改哪些

1. **需求 / 设计 / 任务（repo-skeleton 一手源）**
   - `01-requirement/working-baseline.md`：版本头 v0.28-r2；变更记录加 v0.28-r2；US-P0-28（POC-99–100）改为 8 张卡，注明开单派车属 A04 场景并回「单据录入」。
   - `01-requirement/ui-user-requirements.md`：L32 与 v0.28 校对结论同步为 8 张卡。
   - `02-design/poc-architecture.md`：第 20 节 DD-POC-102–103 改为 8 项，注明 `dispatch` 意图 / 路由 / 观测对象不改。
   - `03-tasks/tasks-poc.md`：P115–P117 同步；本 Plan。
2. **前端（`platform-poc/web/app.js`）**
   - 欢迎页 `CAPS` 由 9 张改为 8 张：删去独立的「开单派车」卡，在「单据录入」卡说明里补上「开单群信息筛自家车出派车草稿、确认后指派车辆」。
3. **服务端（`platform-poc/server/orchestrator.py`）**
   - `CAPS` 同步为 8 项：删去独立的「开单派车」项，在「单据录入」项说明里补开单派车；不改意图识别、路由、权限、结果包与计算。
4. **验证与台账**：回归 `tests/run_tests.py`；浏览器重载欢迎页核对 8 张卡；说「开单群这批车帮我派一下」仍进派车；更新 `USER-REQUIREMENTS.md`；独立监督另签 v0.28-r2 票。

## 不改哪些

- 不改 `app.html`、CSS、`render.js`、`poc-shell.js`、看板 / 管理中心 / 运输系统 / 观测平台 / 能问什么。
- 不改 POC 内部 `dispatch` 意图、路由、权限、模块、观测对象（`obs.py` 仍把开单派车作为评测对象）；不改黄金数、既有种子与计数。
- 不改并行会话的 v0.29 内容；不改 `platform-p0`、8787、演示服务器、A03 引擎。

## 人审边界

- 本 Plan 与需求 / 设计 / 任务先落盘，签发放行票后再改 `app.js` 与 `orchestrator.py`。
- 只在欢迎页能力卡与「我能帮你办的事」清单上合并展示；不删开单派车功能与数据。
