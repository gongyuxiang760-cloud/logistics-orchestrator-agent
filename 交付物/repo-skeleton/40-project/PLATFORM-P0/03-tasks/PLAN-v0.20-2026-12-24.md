# 改动计划 · POC v0.20 体验修正（2026-12-24）

依据：需求 `01-requirement/working-baseline.md` US-P0-20（POC-37–42）；设计 `02-design/poc-architecture.md` 第 12 节；任务 `03-tasks/tasks-poc.md` P46–P53。

## 改哪些（只在 `platform-poc`）

- `server/orchestrator.py`：意图、权限、子模块步骤改为运行时实际记录；写入结果轮、报告轮写实际动作
- `server/llm.py`：路由多要一个判断理由 `why`，过数字闸
- `server/modules/common.py`：`step()`
- `server/modules/doc.py`、`recon_real.py`、`recon.py`（样本对账路径）、`calc.py`、`market.py`、`vehicle.py`、`dispatch.py`：记步骤；单据手动补录；对账「看源数据」；空分档写「没有」
- `server/adapters/recognizer.py`、`server/engine/rules.py`、`server/db.py`：补录覆盖、`doc_fixes` 表
- `web/app.js`、`web/render.js`、`web/poc.css`、`web/p0-fx.js`、`web/p0-fx.css`、`web/board.html`：过程标题、补录输入与按钮、表格列宽、明细同宽、倾斜节流、报告合并
- `tests/run_tests.py`、`README.md`

## 不改

`platform-p0` 原型、8787、演示服务器（端口、路径、账号、密码）、A03 引擎与黄金数、识别评分公式（唯一例外：人工补录的字段记 1.0 并写「人工补录」，见设计 DD-POC-45）、对账差异判定与计数、写操作审批链路。

## 人审边界

补录与写回都走确认卡；补录只改星港物流这边的识别结果，不直接写运输系统。
