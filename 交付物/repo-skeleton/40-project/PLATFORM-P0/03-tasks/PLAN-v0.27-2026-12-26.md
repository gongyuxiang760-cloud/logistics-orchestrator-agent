# PLAN v0.27 · 三智能体全链推进（对账凭证化 / 维保一期边界 / 经营问数）

日期：2026-12-26
依据：用户 2026-12-26 指示；`working-baseline.md` v0.27（US-P0-27 · POC-85–98）；`poc-architecture.md` 第 19 节（DD-POC-91–101）；三模块一手源 A05 / A11 / A13。

## 改哪些

1. **需求 / 设计 / 任务 / 测试（repo-skeleton 一手源）**
   - A05：`01-requirement/srs.md` 新增 3.2.8 RECON-017–023、REC-T17–T21；`02-design/design.md` 电子凭证表 / 算法 / 接口；`03-tasks/tasks.md` T2-14–T2-18；`04-test/cases.md` 新增 5 条用例。
   - A11：`01-requirement/srs.md` 新增 4.6.1 VEH-009–VEH-013；`02-design/design.md` §3.6 / §4.6；`03-tasks/tasks.md` T3-09–T3-13；`04-test/cases.md` VEH-T11–T15。
   - A13：`01-requirement/srs.md` 升 V2.0（指标注册、8 类问题、FR-A13-09–19、BR-09–16）；`ears.md` V2.0；`02-design/design.md` V2.0；`api.md` V2.0；`03-tasks/tasks.md` V2.0；`04-test/cases.md` V2.0；`README.md` V2.0。
   - PLATFORM-P0：`01-requirement/working-baseline.md` v0.27（US-P0-27）；`02-design/poc-architecture.md` 第 19 节；`03-tasks/tasks-poc.md` P100–P113；本 Plan；`ui-user-requirements.md` L29–L31 + 校对结论。
2. **POC 服务端（`platform-poc/server`）**
   - `db.py`：新增 `recon_vouchers` / `voucher_log` / `maint_data_items` / `maint_records` / `walkaround_checks` 表。
   - `seed.py`：幂等补维保数据到位台账、5 条维保演练样例、4 条绕车检查；不动既有种子与计数。
   - 新增 `modules/recon_voucher.py`；改动 `modules/recon_real.py`（卡口、动作、下钻、导出加凭证清单）。
   - 新增 `modules/maint.py`；改动 `orchestrator.py`（vehicle 维保分支、query 新入口、新动作 / 权限）与 `llm.py` 工具描述。
   - 新增 `modules/query.py`；`calc.py` 仅新增对外路由入口（如有需要），不改 `query_env` 逻辑与黄金数；`engine/` 不动。
   - `corpus.py`：补三模块新说法；`obs.py`：`TEST_MAP` 映射三条新回归，修 `KeyError: 'err'`。
   - `tests/run_tests.py`：更新 `t_real_bill`，新增 `t_recon_voucher` / `t_maint` / `t_query_metrics`。
3. **文档**：`platform-poc/README.md` 加 v0.27 怎么看；交付物 / 桌面 `USER-REQUIREMENTS.md` 入账与对账；交卷包 `.cursor/supervise-pack-POC-v0.27.md` + 监督票。

## 不改哪些

- **不改 HTML / CSS / JS / `render.js`**：新增展示只用现有 `kv / table / note / form` 块类型，无需 HTML 放行票；但按治理仍签 v0.27 放行票（路径前缀 `platform-poc`）。
- 不改 `engine/engine_keyan.py`、`engine/a03.py`、`engine/match_rules.py` 与既有 `calc.query_env` 计算逻辑；四组合黄金数 27.59 / 53.85 / 25.75 / 33.54 万元、保本价 74.90 / 49.25 / 22.35 等不变。
- 不改单据 / 对账样例 / 派车 / 车货匹配既有计数与种子（只新增表与模块）；不改 `platform-p0` / 8787 / 演示服务器。
- 不接真微信 / 真 TMS 司机端 / 真财务；不做维保工单真实性核验模型（二期）；不改绕车检查现有流程与安全管理结论；不做自由 NL2SQL。

## 人审边界

- 本 Plan 与需求 / 设计 / 任务先落盘，签发放行票后再改 `platform-poc/server` 代码。
- 模拟数据（司机确认 / 附件 / 维保样例 / 绕车检查）在结果包、README、设计中明标；不得写成真实数据。
- 二期规划（维保智能体检核、差异归因、真接口）只写文档与待核清单，不在本期实现。
