# 改动计划 · POC v0.23 开发评测观测平台（2026-12-24）

依据：需求 `01-requirement/working-baseline.md` US-P0-23（POC-47–56）；设计 `02-design/poc-architecture.md` 第 15 节（DD-POC-52–61）；任务 `03-tasks/tasks-poc.md` P65–P72；原文 `02-design/handbook-excerpts-2026-12-24.md`。

## 改哪些（只在 `platform-poc`）

- 新增 `server/obs.py`：维度目录、对象归属、状态规则、指标、优化方向、回归 / 语料评测、Badcase、改动建议与审批
- `server/db.py`：新表 `obs_runs`、`obs_marks`、`obs_proposals`
- `server/seed.py`：新用户「开发评测-测试」；管理员加 `obs.*` 权限（已有库幂等补）
- `server/app.py`：`/api/obs/*` 接口；`/api/users` 默认不返回只有观测权限的用户；审计动作中文名
- `server/scheduler.py`：定时任务「回归评测」每日 07:10 + 启动补跑
- `tests/run_tests.py`：`--json` 输出；新增观测平台用例
- 新增 `web/obs.html`、`web/obs.js`、`web/obs.css`（独立页面，不加载业务导航）
- `README.md`

## 不改

`platform-p0` 原型、8787 旧观测平台、演示服务器（端口、路径、账号、密码）、A03 引擎文件与黄金数（56.95 / 74.90 / 49.25 / 22.35 / 27.59）、对账计数（18 / 17 / 3 / 3 / 29）、业务页面（工作台、看板、管理中心、能问什么、运输系统页、司机页）——业务页面里**不加**任何指向观测平台的链接；欢迎页。

## 人审边界

- 观测平台只读业务数据；它自己写的只有评测记录、Badcase 标注、改动建议三张表和审计
- 回归评测在独立临时库里跑，不碰业务库
- 改动建议同意后只生成一份给开发的改动包文件，**不自动改**需求、设计、任务或代码；真要改，仍走 SDD 顺序
- 大模型语料评测只手动触发（每次约 47 次调用），不进定时
