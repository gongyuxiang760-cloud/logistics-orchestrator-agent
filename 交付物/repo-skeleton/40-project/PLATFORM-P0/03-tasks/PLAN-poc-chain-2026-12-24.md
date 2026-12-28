# Plan：POC 补链（公开源真采集 · 固定报告 · 关注推送 · 管理员全权限 · 看板测试卡）

关联：working-baseline v0.17 · US-P0-17（POC-13–20）· `02-design/poc-architecture.md` 第 9 节（DD-POC-10–17）· `03-tasks/tasks-poc.md` P16–P27  
改前已对照：`01-requirement/ui-user-requirements.md` A–L 组（含 12-24 新增 C7）；总账 `USER-REQUIREMENTS.md`。

## 改哪些

| 路径 | 改动 |
| --- | --- |
| `platform-poc/server/adapters/public_sources.py`（新） | 公开源采集器：政府网最新政策、华南公共资源交易平台；robots、白名单、限速、单源失败隔离 |
| `platform-poc/server/scheduler.py`（新） | 服务内定时线程；启动补跑；立即运行入口 |
| `platform-poc/server/modules/market.py` | ingest（快照滚动、比对、变化事件）、report（日 / 周 / 月）、关注推送、关注词动作；结论窗口由数据算出 |
| `platform-poc/server/db.py`、`seed.py` | 新表；管理员全权限；关注词种子；测试卡种子 |
| `platform-poc/server/orchestrator.py`、`app.py`、`main.py` | 打开报告意图；看板、报告、推送、关注词、定时任务接口；启动定时线程 |
| `platform-poc/web/board.html`、`admin.html`、`app.js`、`poc-shell.js`、`poc.css` | 看板三区与测试标；管理中心「定时任务」页；打开报告；侧栏看板角标 |
| `platform-poc/tests/` | 采集解析（真实页面样本）、比对、报告、推送、测试卡、管理员权限用例 |
| `platform-poc/README.md` | 采集与定时任务说明、运维手册（停源、恢复、回滚） |

## 明确不改

- 原型 `交付物/platform-p0/`、演示服务器链接 / 端口 / 账号 / 密码（F6）
- A03 两个引擎文件；A01 / A02 过程文件夹里的 `collect.py`（只借鉴挑句与采集纪律，不改原文件）
- 单据、对账、派车、车辆、测算、问数的规则与黄金数
- 侧栏菜单项（C3：不加新菜单，推送只用看板区 + 角标）

## 不做

- 企业微信 / 短信推送；常驻云部署；采集商用授权；大模型条款理解
- 界面不显示规则编号、账号代码、英文动作名；不写「演示数据 / 非验收 / 【假】」。看板测试卡的「测试」标是用户 12-24 明确要求

## 执行后自证

- [ ] `tests/run_tests.py` 全绿
- [ ] 本机联网「立即采集」：各源成败可见，政策、货源有真实新增
- [ ] 看板：固定报告（日 / 周 / 月）、推送给我的、测试卡三区可见可点
- [ ] 关注词命中推送、角标、已读
- [ ] 管理员逐模块走查；职责分离仍拦
- [ ] 对照 A–L 组逐条
