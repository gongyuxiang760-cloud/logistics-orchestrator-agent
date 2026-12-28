# PLAN v0.35 · 货源信息源聚焦具体公司 / 项目

日期：2026-12-26  
依据：`01-requirement/working-baseline.md` v0.35（US-P0-35）→ `02-design/poc-architecture.md` DD-POC-133–139 → `03-tasks/tasks-poc.md` P156–P161

## 改哪些
1. `server/adapters/public_sources.py`：`FOCUS_PRESETS`（FT1–FT7）、`FOCUS_CHANNEL_GUIDE`（6 类）、`AUTH_HINT_HOSTS`、`probe_url` 商业平台零请求判定。
2. `server/seed.py`：`lead_scope.focus` 初始化与老库补齐（不覆盖用户增删改）。
3. `server/modules/market.py`：聚焦对象解析 / 渠道摘要 / 一句话识别 / 反问 / 确认卡 / 编辑 / 删除；`act_scope` 聚焦表 / 表单 / 口径表；`act_source_auto` 聚焦路由与天眼查说明。
4. `server/writes.py`：注册写类型 `lead.focus`（权限 `lead.edit`）。
5. `tests/run_tests.py` + `server/obs.py::TEST_MAP`：新增 `t_v035_focus_targets`。
6. 规则 `external-brainstorm-fresh-context.mdc` 补边界与 Claude CLI 说明；台账 A60–A63；SDD 文档与 README；本地标签与公网替换。
7. `web/index.html` / `web/obs.html` 仅加互链入口，不改业务口径、不改 A34 分开登录。

## 不改哪些
- 不改既有 53 个信息源清单、黄金数、权限矩阵、既有业务计算；不改 `platform-p0` 原型；除上述两处互链文字外不改 `web/*.html` / CSS / JS。
- 不对需登录 / 验证码 / 会员 / 付费墙（含天眼查 / 企查查登录后内容）做绕过；公众号零请求。
- 不在本期新建 ChatGPT 建议的 7 张业务表；POC 继续用 `lead_scope` KV 存聚焦档案，四层匹配 / 证据表列为后续开发。

## 验证方式
- `POC_LLM=0 POC_OFFLINE=1 python3 tests/run_tests.py` → 46/46（含 `t_v035_focus_targets`）。
- 观测平台全量回归 `obs.run_regress("admin","手动")` → r1=EV-20261226-0004 46/46；r2 入口互链后 EV-20261226-0005 46/46。
- 公网 `http://<演示服务器>:8081/`：未认证 401（Basic Auth），带既有 演示账号凭据根路径与 `/obs.html` 200；`VERSION.txt=platform-poc-v0.35-r2`，监测范围含聚焦表 / 表单。
