# PLAN v0.34 · 信息源 AI 接入助手 · 公众号与 RSS · 定时观测 · 方法论规则

日期：2026-12-26  
依据：`01-requirement/working-baseline.md` v0.34（US-P0-34）→ `02-design/poc-architecture.md` DD-POC-128–132 → `03-tasks/tasks-poc.md` P151–P155

## 改哪些
1. `server/adapters/public_sources.py`：`probe_url`、RSS/Atom 解析、W1–W6 微信公众号源（53 源）。
2. `server/modules/market.py`：`act_source_auto` / `act_source_pick`、监测范围页 AI 接入表单与说明、模糊候选 / 反问逻辑。
3. `server/scheduler.py` / `server/obs.py`：定时回归每日 07:10 / 19:10；L4 文案。
4. `tests/run_tests.py` / `server/obs.py::TEST_MAP`：新增 `t_v034_source_auto`。
5. `.cursor/rules/` 新增 4 条规则；SDD 文档与 README、台账、版本标签、公网替换。

## 不改哪些
- 不改黄金数、权限矩阵、既有业务计算、`platform-p0` 原型、`web/*.html` / CSS / JS。
- 不对需登录 / 验证码 / 授权 / 付费墙站点做绕过；不主动批量抓微信公众号。

## 验证方式
- `POC_LLM=0 POC_OFFLINE=1 python3 tests/run_tests.py` → 45/45（含 `t_v034_source_auto`）。
- 公网 `http://<演示服务器>:8081/`：VERSION=v0.34，监测范围 53 源（45 自动 + 8 授权），AI 帮我接入表单存在。
