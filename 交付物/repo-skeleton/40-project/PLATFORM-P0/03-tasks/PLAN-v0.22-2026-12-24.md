# 改动计划 · POC v0.22 固定成本常数可改（2026-12-24）

依据：需求 `01-requirement/working-baseline.md` US-P0-22（POC-46）；设计 `02-design/poc-architecture.md` 第 14 节；任务 `03-tasks/tasks-poc.md` P61–P64。

## 改哪些（只在 `platform-poc`）

- `server/modules/calc.py`：`BASE_PARAMS` 加固定成本组与回程吨工资；`_defaults`、`_patched`（备份恢复 back 段与新增常数）、条件分组
- `server/modules/formula.py`：固定成本各行常数读当轮值，出处按是否改过标注；回程吨工资进司机工资出处
- `web/app.js`：第四组渲染与不可改说明
- `tests/run_tests.py`、`README.md`

## 不改

`platform-p0` 原型、8787、演示服务器（端口、路径、账号、密码）、A03 引擎文件与黄金数（默认参数下 56.95 / 74.90 / 49.25 / 22.35 / 27.59 不变）、IoT / 监控外包 / 车队台数、问数（可研四组合）口径、单据与对账逻辑、欢迎页。

## 人审边界

改参数只影响本轮估算，不写任何业务系统；结果仍标「估算」。
