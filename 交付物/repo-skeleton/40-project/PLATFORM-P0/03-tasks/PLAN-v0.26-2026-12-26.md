# 改动计划 · POC v0.26 观测平台补全（2026-12-26）

依据：`01-requirement/working-baseline.md` US-P0-26（POC-75–84）；设计 `02-design/poc-architecture.md` 第 18 节（DD-POC-82–90）；任务 `03-tasks/tasks-poc.md` P90–P99；台账 A33–A39 / L25、L28（本轮入账）。

## 改哪些（只在 `platform-poc` 的观测平台与文档）

- `server/obs.py`：`DIMS` 16 → 25 项（R5、R6、P4、C3、G4、G5、L5、L6、L7，各带出处与数据来源）；G1 / L1 / L2 / L3 补引文；`cell()` 加 9 个新维度规则；L1 / L2 / L3 标 `structural` 与「流程未建（结构性缺口）」；`_ctx()` 加 `prev_reg`；`findings('entry')` 加 go/no-go 签核人条目；L2 补 FDE 第四阶段 11
- `server/app.py`：`obs_route` 校验 `agent` 必须在 `obs.AK` 里，否则抛 `writes.Denied("没有这个评测对象")`（403）
- `web/obs.js`：维度数、对象数从接口读；维度行 / 详情显示「流程未建」标签；覆盖页图例补一条
- `web/obs.css`：`.tag.struct` 样式
- `tests/run_tests.py`：`t_obs` 更新（25 项、25×10、新维度状态、structural、go/no-go、引文挂接、非法对象 403、引文能在摘录找到）
- 文档：`02-design/handbook-excerpts-2026-12-24.md` 补 3 条原文；`02-design/poc-architecture.md` 第 15 节对齐 + 第 18 节；`01-requirement/working-baseline.md` v0.26；`03-tasks/tasks-poc.md` P90–P99；`README.md` v0.26 节；`ui-user-requirements.md` L28；桌面 `USER-REQUIREMENTS.md`

## 不改

- 业务代码与业务页面：`web/app.html / app.js / board.html / admin.html / tms.html / driver.html / ask.html / index.html / poc-shell.js / render.js`、各业务子模块（`calc.py`、`match.py` 等）全部不动
- 观测平台 `web/obs.html` 结构不动（只改 js / css）
- 两平台仍互不链接；观测登录、`obs.uid` cookie、审批闸门（只有系统管理员能同意 / 驳回、驳回须理由）不变
- `data/eval-packets/OP-20261224-0001.md` 已生成的改动包不动
- `platform-p0`、8787、演示服务器、A03 引擎文件、黄金数 56.95 / 74.90 / 49.25 / 22.35 / 27.59、对账计数 18 / 17 / 3 / 3 / 29、车货匹配数字 1737 / 8263 / 170.25 / 39599.87 一律不动

## 人审边界

- 新增 9 个维度里 6 个目前无数据源，只能标 ➖ 并写原因；不编造数据、不把 ➖ 写成 ✅
- 人工复核强度 30% 是内部目标，界面与文档写明「未经甲方签认」
- 结构性缺口（L1 / L2 / L3）改称「流程未建」，不改状态本身；是否建流程由用户决定
- 观测平台仍是只读业务表，只写 `obs_runs / obs_marks / obs_proposals` 与审计
