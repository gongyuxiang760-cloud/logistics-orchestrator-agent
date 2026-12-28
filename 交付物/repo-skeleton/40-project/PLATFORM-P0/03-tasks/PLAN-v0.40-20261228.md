# PLAN v0.40 · 岗位工作台布局：中间主业务 · 右侧设置栏 · 手机端独立界面

日期：2026-12-28
依据：`01-requirement/working-baseline.md` v0.40（US-P0-40 · POC-163–167）→ `02-design/poc-architecture.md` §31（DD-POC-164–168）→ `03-tasks/tasks-poc.md` P186–P190
用户原话：「你这布局对吗？发起应急发单这种填写东西，不都一直在设置栏嘛？就在右侧栏呢。你那地图显示在中间啊。而且司机端小程序他妈不在手机上吗？你给一个入口换手切手机界面，你怎么把它们三个并排到一块儿啊？其他两个，对账报账、运行维保也是一个道理啊。这布局不对呀」

## 改哪些

1. `web/match.html`：改 `main.abc` 两栏——中间 `section.panel-b`（页头 + 司机端小程序入口 + 地图卡 `#spotMap` 主位 + 附近运力 `#spotNearby` + 我的发单 `#spotOrders`）；右侧 `aside.panel-c`「发单设置」（`#spotForm` 发起应急发单 + `#spotPermNote` + `#spotDraftHost` + `#btnCSettings`）；新增 `#phoneView` 手机外壳承载 `#driverPick` + `#spotPhone`。
2. `web/recon.html`：中间 `section.panel-b`（页头 + 司机微信入口 + KPI `#confirmStats` + 对账行表 `#confirmRows` + `#confirmDraftHost`）；右侧 `aside.panel-c`「对账设置」（`#confirmSource`、所选司机 `#confirmSel`、微信确认说明、`#confirmPermNote`、`#btnCSettings`）；`#phoneView` 手机（微信）承载 `#wxRowPick` + `#wxPhone`。
3. `web/vehicle.html`：中间 `section.panel-b`（页头 + 巡检群微信入口 + `#patrolDraftHost` + 巡检提取结果 `#patrolBatches`）；右侧 `aside.panel-c`「巡检设置」（`#patrolGroup`、`#patrolMeta`、`#btnExtract`、`#patrolPermNote`、6 位置说明、`#btnCSettings`）；`#phoneView` 手机（微信群）承载 `#patrolMsgs`。
4. `web/scenes.css`：删除旧 `.spot-grid / .confirm-grid / .patrol-grid / .phone-panel` 三栏布局；新增两栏工作台适配、页头 `.work-head`、地图主位高度、右侧设置栏内白色卡片、`.phone-view` 遮罩 / `.phone-shell` 手机外壳 / 状态栏 / 顶栏 / 关闭。
5. `web/scenes.js`：手机开关 `openPhone / closePhone`、入口按钮绑定、遮罩 / Esc / 关闭按钮；对账手机内 `#wxRowPick` 切换 `SEL.rowKey`；对账设置栏回显所选司机；其余业务逻辑（发单、抢单、微信、巡检）不变。
6. `tests/run_tests.py`：新增 `t_v040_layout_grade` 并登记 `server/obs.py::TEST_MAP`。
7. 文档：需求 / 设计 / 任务 / 本 Plan v0.40；README v0.40；`USER-REQUIREMENTS.md` A74 与校对记录；交卷包 v0.40；放行票 v0.40；本地提交打标，不推公网。

## 不改哪些

- 不改 `/api/scenes/*` 接口路径与返回口径、数据表结构、权限矩阵、确认卡与审计机制。
- 不改真实地图引擎与瓦片、实路网路线、附近运力坐标与距离。
- 不改既有政策 / 货源 / 测算 / 回单 / 维保口径与观测隔离。
- 不改 `platform-p0` 原型与部署脚本，不推公网（等用户确认）。


## 实测补记（2026-12-28）
- 主区变宽后 z11 可见范围超出原缓存（325 张），出现左侧 3 张空白瓦片；已补下载至 581 张（z10：x814–828 / y438–452；z11：x1635–1646 / y886–901），`match.html` 可见 15/15 张全部加载。
- `body.glass > * { position: relative }` 会压过 `.phone-view { position: fixed }` 与 `[hidden]`，已在 `scenes.css` 用 `body.glass > .phone-view` / `body.glass > .phone-view[hidden]` 显式覆盖并通过 DOM 实测。
- 浏览器走查：1440×900 三页桌面两栏（主区 1016px + 右栏 330px）；右栏收起 44px / 展开 330px；手机外壳 390×780 固定居中；对账手机下拉切换 67 行；巡检提取 4 组 22 张。
