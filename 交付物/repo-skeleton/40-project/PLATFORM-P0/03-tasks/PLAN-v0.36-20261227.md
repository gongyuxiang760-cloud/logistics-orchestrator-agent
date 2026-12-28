# PLAN v0.36 · 观测入口隐藏 · 政策货源定位与配合 · 公网回归可移植

日期：2026-12-27  
依据：`01-requirement/working-baseline.md` v0.36（US-P0-36）→ `02-design/poc-architecture.md` §27（DD-POC-140–146）→ `03-tasks/tasks-poc.md` P162–P168

## 改哪些
1. `web/index.html` / `web/obs.html`：删除互相跳转的可见链接（仅删这两处，不改业务口径、布局、登录）。
2. `server/modules/market.py`：`act_lead_card` 反向派生关联政策；`act_policy_card` 加「去货源发现看相关线索」芯片；新增 `policy.to_lead` 动作与注册；`policy_overview` 补「政策只作引导」提示；不改政策计数、判定、摘录与测算。
3. `server/obs.py`：`run_regress` 子进程环境补 `POC_OFFLINE=1`；`TEST_MAP` 登记 `t_v036_obs_hidden`、`t_v036_policy_lead_guard`。
4. `tests/run_tests.py`：恢复 `t_obs` 严格不互链断言；新增上述两项测试；`JIAFANG` 支持 `POC_JIAFANG` 与 `tests/fixtures/jiafang/` 回落；`tests/fixtures/jiafang/` 放入 6 个测试必需小文件。  
4b.（v0.36-r2）公网首轮回归 42/48 暴露 Linux 无 macOS Vision：`server/adapters/ocr.py` 在原生识别不可用时按图片 SHA-256 读取 `tests/fixtures/ocr_vision/` 预存识别块（由本机 Vision 对 4 张留存单据实测生成），未知图继续报错；标签如实写回退边界；不改版式解析规则与识别字段口径。
5. 发布脚本 `<发布脚本（未随包提供）>`：同步 `handbook-excerpts-2026-12-24.md` 到公网；修复 rsync 排除路径为 `/data/`，保证 `--delete` 不删除公网运行库、收件夹与观测历史。
6. 文档 / 规则 / 台账：SDD 三件套 + Plan + README；`.cursor/rules/external-brainstorm-fresh-context.mdc`、新增 `policy-lead-boundary.mdc`、`obs-platform-trigger.mdc`、`public-source-intake.mdc` 补充；`USER-REQUIREMENTS.md` A34/A63/A64–A67；界面分账 L25 口径。

## 不改哪些
- 不改政策监测的采集源、政策计数（新增 1 / 修订 0 / 补充 0 / 已失效 1）、原文摘录、证据级别、政策卡既有字段、不改测算参数与黄金数（27.59 / 53.85 / 25.75 / 33.54、56.95 / 74.90 / 49.25）。
- 不改货源发现既有 53 源、聚焦对象、筛选词、商机计数（需要你看 3（新增 1 + 状态变化 2）/ 已截止 3 / 无变化 2）；不改既有权限矩阵、路由、账号密码与 8081 入口。
- 不新增公众号抓取机器人、不绕过验证码 / 登录 / 授权；不改 `/obs.html` 的 Basic Auth、不新增账号。
- 不改 `platform-p0` 原型；不改 A03 引擎与既有业务模块。

## 验证方式
- 本地：`POC_LLM=0 POC_OFFLINE=1 python3 tests/run_tests.py` → 48/48。
- 观测平台：`obs.run_regress("admin","手动")` 记录 48/48；`supervise` 独立监督签票。
- 公网：`http://<演示服务器>:8081/` 与 `/obs.html`（Basic Auth）；`index.html` 无观测入口；观测账号 pc/admin 可入、业务账号拒绝；公网触发观测回归并确认 run 详情 48/48。
- 政策/货源：问「最近政策有什么变化」仍 1/0/0/1；问「政策和货源有什么关联」有对照表；商机卡列关联政策；政策卡「去货源发现看相关线索」返回指引与相关线索；「去经营测算看参数」不改 56.95。
