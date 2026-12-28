# 改动计划 · POC v0.21 测算参数可改 + 能问什么（2026-12-24）

依据：需求 `01-requirement/working-baseline.md` US-P0-21（POC-43–45）；设计 `02-design/poc-architecture.md` 第 13 节；任务 `03-tasks/tasks-poc.md` P54–P60。

## 改哪些（只在 `platform-poc`）

- `server/modules/calc.py`：基础参数表、锁内覆盖与恢复、条件字段分组与原表值、结论下方「本轮改过的参数」、取条件步骤
- `server/modules/formula.py`：公式代入里的常数读当轮值，出处按是否改过标注
- `server/corpus.py`（新）、`server/app.py`：语料与 `/api/corpus`
- `server/orchestrator.py`：仅在语料回归发现听不懂时补规则词
- `web/app.js`、`web/poc.css`：右侧栏分组、已改标记、恢复原表值；`?draft=` 填输入框；欢迎页一句话指路
- `web/ask.html`（新）、`web/poc-shell.js`：能问什么页与侧栏入口
- `tests/run_tests.py`、`README.md`

## 不改

`platform-p0` 原型、8787、演示服务器（端口、路径、账号、密码）、A03 引擎文件与黄金数（默认参数下 56.95 / 74.90 / 49.25 / 22.35 / 27.59 不变）、固定成本里车价 / 保险 / 电池租金等常数、欢迎页不放样例句子、单据与对账逻辑。

## 人审边界

改参数只影响本轮估算，不写任何业务系统；结果仍标「估算」。
