# PLAN v0.41 · 对外交付缺陷修正 · 真实场景化 · 监督补强

日期：2026-12-28
依据：`01-requirement/working-baseline.md` v0.41（US-P0-41 · POC-168–175）→ `02-design/poc-architecture.md` §32（DD-POC-169–176）→ `03-tasks/tasks-poc.md` P191–P196
用户原话：「对账报账的状态要有未发送、已发送、已确认三种状态，旁边那个操作，你要有相应的对应匹配上。如截图所示，对账报账的页面出错了，什么也点不了。另外，对账报账也不需要设置，不需要设置的东西你就把它去掉……车辆运行维保出车巡检的微信端不符合真实场景……一张一张照片传群里的……各个司机传的图片可能是乱的……你还要匹配司机的名称，然后对应他的照片……巡检设置的提取，再次提取，这个是人工点吗？不应该是自动爬取吗？实时监测自动爬取吗？……出车巡检这个有什么需要设置？没有需要设置的，你就把设置那一栏取消掉。车货匹配的应急调度司机端小程序内容太空了，你增加一些模拟的真实内容。然后右侧边栏那些条都伸出屏幕了，组件布局出错了。以上你输出的内容真的过了监测审核的审核票了吗？怎么这么多错呢？」

## 改哪些

1. `web/scenes.css`：修 `body.glass > .modal[hidden] { display:none !important; }` 与 `body.glass > .phone-view[hidden]`；`main.abc.single` 单栏；右栏表单单列 + `minmax(0,1fr)` + 输入框 `width:100%;min-width:0`；手机端司机首页、巡检监测条、单张 / 打包群聊图片样式；KPI 与异议标签样式。
2. `web/recon.html`：去掉右侧 `aside.panel-c` /「对账设置」；`main.abc.single`；对账元信息 `#confirmSource` / `#confirmPermNote` 并入主区。
3. `web/vehicle.html`：去掉右侧 `aside.panel-c` /「巡检设置」与 `#btnExtract`；`main.abc.single`；新增自动监测条 `#patrolMonitor`，群名 / 元信息 / 权限说明在主区顶部。
4. `web/match.html`：保持工作台两栏；手机端不动结构（内容由 `scenes.js` 渲染进 `#spotPhone`）；右侧表单样式修溢出在 `scenes.css`。
5. `web/scenes.js`：对账三态渲染与操作按钮（未发送发微信 / 已发送查看对账单、异议看异议记录与重新发微信 / 已确认查看凭证）及手机端同步；巡检自动同步 + 5 秒轮询 + 监测状态、交错群消息渲染（单张大图 / 打包九宫格）、批次司机匹配与来源信息；司机端小程序完整首页（档案、今日数据、本周柱图、应急推送、今日任务、我的报名）；全局浮层关闭。
6. `server/modules/scenes.py`：对账状态三态与异议判定、`driver_reply` / `scene.wechat` 流转调整、`stats` 三态 + 异议计数；`DRIVER_APP` 与 `_spot_view().driverApp`；巡检 fixture 版本迁移清空旧照片、批次补 `msg_count` / `sender_match`。
7. `server/fixtures/patrol_wechat.json`：重写为 17 条真实交错群消息（16 条逐张 + 1 条代发打包 6 张），`version: 2`，总 22 张照片。
8. `tests/run_tests.py`：更新 `t_v037_three_scenes`（对账状态与群消息条数）、`t_v040_layout_grade`（对账 / 巡检单栏、无人工提取按钮、监测节点）；新增 `t_v041_fix_grade` 并登记 `server/obs.py::TEST_MAP`。
9. `tests/record_obs_badcases_v041.py`：7 条 UI 走查 Badcase（4 类问题拆为 7 条）归档观测平台并逐条验证修复。
10. 监督清单 `~/.cursor/skills/agent-delivery-supervise/references/review-checklist.md`：新增 UI 交付「真实浏览器交互走查」硬项（不得只静态断言）。
11. 文档：需求 / 设计 / 任务 / 本 Plan；README v0.41；`USER-REQUIREMENTS.md` A75 与校对记录；交卷包 v0.41；放行票 v0.41；本地提交打标，不推公网。

## 不改哪些

- 不改 `/api/scenes/*` 路由路径；不改权限矩阵、审计机制、确认卡机制。
- 不改真实地图引擎 / 瓦片 / 路网；不改既有政策 / 货源 / 测算 / 回单 / 维保口径。
- 不改观测平台隔离与业务页隐藏规则；不推公网。


## 12. 同提交前序未提交改动的变更说明（监督条件 2）

提交 `a481745` 一并纳入了工作区中原有的 3 处 `40-project` 未提交清理，现补说明依据：
- `01-requirement/srs.md`：删去承运商交单页的「【假设】」内部标记（依据 A72 对外去内部标记、去提示化）。
- `03-tasks/tasks-phase1.md`：SRS 拼装表删除「人天（角色）」列与角色人天数字（依据 2026-12-27 SRS V2.6 对内对外通用版 G2「不写建设优先级、不写时间节点」与对外不带内部估算口径）。
- `04-test/intent-corpus.md`：删除「2/28 前建成」时间节点，改「按评测计划建成」（同上 G2 不写时间节点）。
- 以上 3 处不改业务功能、不改权限与口径数字，仅文档口径与 A72/G2 对齐；如甲方要求恢复内部版本，另走需求升版。
