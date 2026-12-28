# PLAN v0.28 · 欢迎页与能力清单按智能体模块分列

日期：2026-12-26
依据：用户 2026-12-26 截图指示「这个按智能体模块分开，不要粘连合并到一起」；`working-baseline.md` v0.28（US-P0-28 · POC-99–100）；`poc-architecture.md` 第 20 节（DD-POC-102–103）；`ui-user-requirements.md` L32。

## 改哪些

1. **需求 / 设计 / 任务（repo-skeleton 一手源）**
   - `01-requirement/working-baseline.md`：升 v0.28，加 US-P0-28（POC-99–100）与验收。
   - `01-requirement/ui-user-requirements.md`：加 L32 与 v0.28 校对结论。
   - `02-design/poc-architecture.md`：加第 20 节（DD-POC-102–103）。
   - `03-tasks/tasks-poc.md`：加 P114–P117；本 Plan。
2. **前端（`platform-poc/web/app.js`）**
   - 欢迎页 `CAPS` 由 6 张（含 3 张合并卡）拆为 9 张，一个智能体一张卡：单据录入、对账报账、开单派车、车辆档案、经营测算、经营问数、车货匹配、货源发现、政策监测；每张写自己的说明，标题不合并。
3. **服务端（`platform-poc/server/orchestrator.py`）**
   - `CAPS`（「我能帮你办的事」）同步拆为 9 项、顺序与文案口径一致；不改路由、权限、结果包结构与计算。
4. **验证与台账**：`tests/run_tests.py` 全量回归；浏览器重载欢迎页核对 9 张卡；更新 `ui-user-requirements.md` 与桌面总台账 `USER-REQUIREMENTS.md`；独立监督。

## 不改哪些

- 不改 `app.html` 结构、CSS、`render.js`、`poc-shell.js` 与其他页面（看板、管理中心、运输系统、观测平台、能问什么）。
- 不改意图识别、路由规则、权限、业务计算、黄金数、既有种子与计数（单据 58 / 4 / 2、对账 18 / 17 / 3 / 3 / 29、派车 14 → 11、车货匹配数字、可研四组合 27.59 / 53.85 / 25.75 / 33.54）。
- 不新增智能体、不改模块边界；`能耗分析、充电桩布局` 仍为未上线项。
- 不改 `platform-p0`、8787、演示服务器、A03 引擎。

## 人审边界

- 本 Plan 与需求 / 设计 / 任务先落盘，签发放行票后再改 `app.js` 与 `orchestrator.py`。
- 9 张卡只用既有口径描述，不承诺未实现功能；不把「能问什么」里未上线项写进能力卡。
