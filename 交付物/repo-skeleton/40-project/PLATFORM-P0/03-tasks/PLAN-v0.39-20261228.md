# PLAN v0.39 · 业务模块归位 + 真实地图与真实车辆

日期：2026-12-28
依据：`01-requirement/working-baseline.md` v0.39（US-P0-39 · POC-159–162）→ `02-design/poc-architecture.md` §30（DD-POC-160–163）→ `03-tasks/tasks-poc.md` P181–P185
用户原话：「这三个功能是在一个模块里头吗？……车货调度你在车货调度，对账确认你在对账确认里，你放一块儿干什么？……地图上那是小孩过家家呢？画几条小线，模拟真实地图、真实车辆。不是让你模拟呢，是让你就做出一个真的来……什么叫回到入口？……怎么又把它跟真实的 POC 切割开了呢？」

## 改哪些

1. 删除 `web/scenes.html`；新增 `web/match.html`（车货匹配）、`web/recon.html`（对账报账）、`web/vehicle.html`（车辆运行与维保），各只含本模块；去除「← 回到入口」与 Tab。
2. `web/scenes.js`：按 `body[data-page]` 只初始化本页；接入真实地图组件；去掉 tab 切换与相关文案。
3. 新增 `web/map-widget.js`：真实瓦片地图（本地 `assets/map/tiles/`，Esri World Street Map，带署名），Web Mercator 投影、缩放 9–11、拖动、比例尺、路线 / 起终点 / 车辆标记。
4. 新增 `web/assets/map/tiles/**` 本地真实底图瓦片；新增 `web/assets/map/ATTRIBUTION.txt` 署名说明。
5. 新增 `server/fixtures/routes_guangxi.json`：OSRM 实路网路线（默认 海港市码头→新宁市江南 139.61 km）与沿路真实运力坐标。
6. `server/modules/scenes.py`：`NEARBY` 增经纬度；`_spot_view()` 返回 `map`（起终点、路线几何、km、时长、来源）；新增 `_route_shape`。
7. `web/poc-shell.js`：侧栏导航改为「看板 / 车货匹配 / 对账报账 / 车辆运行与维保 / 能问什么 / 管理中心」。
8. `web/index.html`：入口页三个模块直达按钮（去旧合并入口）。
9. `web/app.js`：欢迎页能力说明补应急调度 / 司机对账确认 / 出车巡检，并加模块工作台直达链接。
10. `tests/run_tests.py`：`t_v037_three_scenes`、`t_v038_delivery_grade` 改指三模块页；新增 `t_v039_module_grade`；`server/obs.py` 登记。
11. 文档：README v0.39、`USER-REQUIREMENTS.md` A73 与校对记录、交卷包 v0.39、SDD 升版（需求 / 设计 / 任务 / 本 Plan）、放行票 v0.39。

## 不改哪些

- 不改三场景数据表结构、权限矩阵、确认卡与审计机制、`/api/scenes/*` 路由路径（前端仍调用）。
- 不改既有政策 / 货源计数、测算黄金数、回单 / 对账计数、维保既有数据。
- 不改观测平台与业务页隔离（业务页仍无 `obs.html` / `/api/obs`）。
- 不改 `platform-p0` 原型，不改部署脚本，不推公网（等用户确认）。


## 监督补正（2026-12-28）
- 监督 C1：删去 `web/poc-shell.js` 个人中心残留的 `index.html`「回到入口」链接；`t_v039_module_grade` 扫描范围扩到 `poc-shell.js / app.js / scenes.js / map-widget.js`。
- 监督 C2：已补建 `web/assets/map/ATTRIBUTION.txt`（Esri / HERE / Garmin / OpenStreetMap contributors 署名与使用边界）。
- 监督 C3：未推公网事实仅本机可证（远端 401 不可外部核验），已在交卷包如实写明。
