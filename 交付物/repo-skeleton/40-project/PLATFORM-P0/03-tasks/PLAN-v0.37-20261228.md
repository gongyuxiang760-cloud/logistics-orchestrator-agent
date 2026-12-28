# PLAN v0.37 · 三个会议场景示意进本地 POC（应急发单抢单 · 对账单微信司机确认 · 微信群巡检提图）

日期：2026-12-28  
依据：`01-requirement/working-baseline.md` v0.37（US-P0-37 · POC-147–154）→ `02-design/poc-architecture.md` §28（DD-POC-147–155）→ `03-tasks/tasks-poc.md` P169–P176  
会议一手源：`会议记录/星港物流 二次三轮 周五 pm 维保 tms/`（AI 纪要 + 转写结果）  
外部头脑风暴：`.planner/requests/three-scenes-poc-20261228.md` → `.planner/plans/three-scenes-poc-20261228-chatgpt.md`

## 改哪些

1. 新增 `server/modules/scenes.py`：三场景服务端逻辑（车货快抢发单 / 抢单 / 报价 / 成交确认、司机对账单确认 / 有异议与凭证、群巡检提取图片 / 初标 / 缺图 / 车牌不一致 / 预警 / 人工确认）；草稿类型与 executor 注册。
2. `server/db.py`：`SCHEMA` 追加 `spot_orders`、`spot_offers`、`driver_confirms`、`patrol_photos` 四张表（只加不删，老库启动自动建表）。
3. `server/writes.py`：`KIND_PERM` 增加 `scene.spot / scene.grab / scene.wechat / scene.patrol_warn / scene.patrol_confirm`。
4. `server/app.py`：`route` 增加 `/api/scenes/*` 分支（overview / draft / confirm / cancel / driver/grab / driver/reply / patrol/extract）；`ACTION_TEXT` / `KIND_TEXT` 补场景文案；导入 `scenes` 确保 executor 注册。
5. `server/seed.py`：新增幂等 `seed_scenes()`（1 条演示历史发单）；`seed_integration()` 调用。
6. `server/fixtures/patrol_wechat.json`：微信群消息与图片初标样本（4 车 22 张，含异常 / 模糊 / 缺图 / 车牌不一致）。
7. `web/assets/patrol/*.svg`：巡检示意图片（图上标「示意图片 · 演练」）。
8. 新增 `web/scenes.html`、`web/scenes.js`、`web/scenes.css`：三个 Tab 场景页（业务页，不出现观测入口）。
9. `web/index.html`：入口增加「场景示意」按钮。
10. `web/poc-shell.js`：侧栏 `nav-mini` 增加「场景示意」导航（`scenes.html`），`active === "scenes"` 高亮。
11. `server/obs.py`：`TEST_MAP` 登记 `t_v037_three_scenes`。
12. `tests/run_tests.py`：新增 `t_v037_three_scenes`。
13. 文档：`working-baseline.md` v0.37（已写）、`ui-user-requirements.md` L46 与 v0.37 校对结论、`poc-architecture.md` §28、`tasks-poc.md` v0.37、本 Plan、README v0.37、`USER-REQUIREMENTS.md` A71 与 12-28 校对记录、`会议记录/一手资料/ChatGPT头脑风暴_三场景示意_20261228.md`。

## 不改哪些

- 不改既有 9 个智能体的意图识别、路由、结果包、政策 / 货源计数与采集源、经营测算 / 可研黄金数、回单 / 对账计数与差异、车辆档案 / 维保既有演练数据与 `walkaround_checks`、`recon_vouchers` 既有台账。
- 不改既有权限矩阵、账号与登录；不新增用户账号。
- 不改观测平台的页面 / 接口隔离；业务页不出现 `obs.html` / `/api/obs`。
- 不改 `platform-p0` 原型；不新增外部依赖、不加载外网资源；不改部署脚本。
- **不推公网**：用户明确「我确认好以后推到公网」，本轮只改本地 POC、提交并打本地 Git 标签，等用户确认后再发布。

## 怎么验证

- 离线回归：`POC_LLM=0 POC_OFFLINE=1 python3 tests/run_tests.py`（预期 49/49，含新增 `t_v037_three_scenes`）。
- 静态检查：`node --check web/scenes.js`、`node --check web/poc-shell.js`；业务页 `grep` 无 `obs.html` / `/api/obs`。
- 本机服务：重启 `python3 -m server.main --no-scheduler`（端口 8790），打开入口页点「场景示意」；三个 Tab 各走完整主路径并截图：发单确认卡 → 抢单（另一司机手慢提示）→ 确认成交；发微信确认卡 → 司机异议必填理由 → 确认无误生成凭证；群提取图片（幂等）→ 初标 / 缺图 / 车牌不一致 → 群预警 / 人工确认。
- 观测平台：本机 `obs.run_regress("admin", "手动")`（或 pc）留回归记录；走查真实问题按需 `obs.mark` Badcase。
- 独立监督：`.cursor/supervise-pack-POC-v0.37.md` → `supervise-issue-pending.py` → Task 监督 → pass 票 → `supervise-check-pass.py` exit 0。
