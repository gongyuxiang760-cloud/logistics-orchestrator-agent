# 改动计划 · POC v0.24 车货匹配（2026-12-25）

依据：一手源 `A07-capacity/01-requirement/working-baseline.md` v2.0（MATCH-001–015）、`A07-capacity/02-design/design.md` v2.0；平台需求 `01-requirement/working-baseline.md` US-P0-24（POC-57–66）；设计 `02-design/poc-architecture.md` 第 16 节（DD-POC-62–72）；任务 `03-tasks/tasks-poc.md` P73–P80、`A07-capacity/03-tasks/tasks.md` M1–M8；用例 `A07-capacity/04-test/cases.md`。

## 改哪些（只在 `platform-poc`）

- 新增 `server/engine/a03.py`（原表引擎共享入口与锁）、`server/engine/match_rules.py`（纯算法）、`server/modules/match.py`（车货匹配子模块）
- `server/modules/calc.py`：只把引擎导入与锁改为从 `engine/a03.py` 取，计算逻辑不动
- `server/db.py`：新表 `carriers`、`tms_delegations`
- `server/seed.py`：`seed_match()`（幂等）；用户「运营负责人-测试」；经营岗加 `match match.apply`
- `server/adapters/tms_sim.py`：线路运单查询、在手订单、委派建单与读回、订单列表
- `server/orchestrator.py`、`server/llm.py`、`server/corpus.py`、`server/obs.py`、`server/writes.py`、`server/app.py`：路由、工具描述、说法、观测对象、写权限与审批人、名称映射、`GET /api/tms/orders`
- 界面：`web/poc-shell.js`（模块名、权限名）、`web/app.html` / `web/index.html` / `web/app.js`（能办事说明加车货匹配）、`web/admin.html`（审批卡显示委派内容、审批人按单）、`web/tms.html`（订单与委派表）
- `tests/run_tests.py`：新增 `t_match`、`t_match_parse`、`t_match_delegate`；改 `t_perm`、`t_obs`
- `README.md`

## 不改

`platform-p0` 原型、8787、演示服务器（端口、路径、账号、密码）、A03 引擎文件与黄金数（27.59 / 53.85 / 25.75 / 33.54；74.90 / 49.25 / 56.95）、单据批次 58 / 4 / 2、对账计数 18 / 17 / 3 / 3 / 29、观测平台页面（只在服务端加一个评测对象）、渲染器 `render.js`、欢迎页结构（只加一句能办事说明）。

## 人审边界

- 车货匹配六环只读；唯一写操作是承运商委派，必须经运营负责人审批，审批前不写运输系统；执行后读回核对
- 不替承运商派司机、不给自有车派车（只列建议名单）
- 承运商历史是模拟运输系统里的种子运单（三家标「-测试」），不是甲方真实数据；结论写「估算」
- 用例期望值未经业务签认，不对外称黄金集
