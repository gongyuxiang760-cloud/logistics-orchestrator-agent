# 改动计划 · POC v0.25 车货匹配 v3.0（2026-12-26）

依据：一手源 `A07-capacity/01-requirement/working-baseline.md` v3.0（MATCH-001–028）、`A07-capacity/02-design/design.md` v3.0；平台需求 `01-requirement/working-baseline.md` US-P0-25（POC-67–74）；设计 `02-design/poc-architecture.md` 第 17 节（DD-POC-73–81）；任务 `03-tasks/tasks-poc.md` P81–P89、`A07-capacity/03-tasks/tasks.md` M9–M15；用例 `A07-capacity/04-test/cases.md` v3.0。

## 改哪些（只在 `platform-poc` 服务端 + 文档）

- `server/db.py`：新表 `fleet_roster(plate PK, carrier, collected, status, loc, note)`
- `server/seed.py`：`seed_match()` 幂等补 55 台车队台账（5 台已按原表建档 + 50 台待收集占位），自营 `fleet_n` 改 55；不向 `vehicles` 插空档车
- `server/engine/match_rules.py`：新增 `funnel()`、`score_vehicles()`、`unit_economics()`、`return_increment()`
- `server/modules/match.py`：`_own_fleet` 改从 `fleet_roster` 读；`compute` 增加车队进度、漏斗、评分、单吨口径、回程增量；结论 / 六环表 / `match.capacity` / `match.walks` / `match.income` 下钻补内容；未接入项写「未接入，待收集」
- `tests/run_tests.py`：`t_match` 改 55 台口径断言并新增漏斗 / 评分 / 单吨 / 回程增量断言
- `README.md`：车货匹配说明补 v0.25（55 台台账、漏斗、评分、阶段边界）
- 文档：A07 需求 / 设计 / 任务 / 用例升 v3.0（v2.0 归档到 `70-archive/2026-12-26-a07-v2.0/`）；平台需求 v0.25、设计第 17 节、tasks-poc P81–P89、本 Plan

## 不改

- 任何 HTML / JS（`web/*`）：新块只用现有 `kv / table / note`，渲染器 `render.js` 与页面不动 → **不需要 HTML 放行票**
- A03 引擎文件与黄金数（27.59 / 53.85 / 25.75 / 33.54；74.90 / 49.25 / 56.95）、单据批次 58 / 4 / 2、对账计数 18 / 17 / 3 / 3 / 29、派车 14 → 11
- 车货匹配既有数字：自有可承接 1737 吨 / 缺口 8263 吨 / 最省走法每车每天 170.25 元 / 本单收益 39599.87 元；五种走法每圈利润 −495.71 / 254.10 / −119.64 / −508.14 / −121.32；承运商分配与委派流程、岗位权限、观测对象（10 个）、语料 6 句
- 共享 `vehicles` 表：不加 50 台空档车，以免影响车辆档案 / 派车 / 单据识别等既有模块与计数
- `platform-p0` 原型、8787、演示服务器

## 人审边界

- 55 台车队台账中 50 台为「待收集」占位（临A60306D–临A60355D 为演练编号），不代表真实车辆；50 台不默认可用、不进推荐名单，逐台写「档案待车队收集」
- 评分六因子权重为头脑风暴方案建议初值，未用真实运营数据校准；接货距离因位置未接入不计分并重新归一
- 岗位权限、审批、审计、委派写操作不变：委派仍须运营负责人审批，审批前零写入
- 车辆位置、空驶 / 转场距离、路网、ETA 未接入：写明待收集，不编造数字
- 全局运筹优化（匈牙利 / MILP / CP-SAT 等）、历史回放验证、效果指标基线只写需求与设计，列二期，不在本轮 POC 实现，不对外承诺降本比例
- v0.23 观测平台监督遗留 C1–C7 不在本轮范围，继续标注待办
