# PLAN v0.33 · 公开信息源手动维护 · 关注板块 / 业务 · ChatGPT 头脑风暴 · Badcase 观测闭环

日期：2026-12-26  
依据：`01-requirement/working-baseline.md` v0.33（US-P0-33）→ `02-design/poc-architecture.md` DD-POC-122–127 → `03-tasks/tasks-poc.md` P145–P150

## 改哪些

1. `server/adapters/public_sources.py`：`collect` 接收运行时源清单、动态域名只读白名单、政策标题筛选词；新增 11 个行业 / 招采 / 指数 / 协会 / 上市公司公告源（P15–P16、S23–S31）；新增 8 板块 / 12 业务默认值与关键词映射。
2. `server/modules/market.py`：`active_sources()`、信息源新增 / 修改 / 删除动作与确认草稿执行器；`act_scope` 表格行「改 / 删」与新增表单；关注板块 / 业务写入范围并参与商机与政策筛选；`run_collect` 使用动态源清单。
3. `server/seed.py` / `server/fixtures/lead_source.json`：默认板块业务字段；`_sync_scope()` 只补缺不覆盖用户增删改并保留删除记录。
4. `server/writes.py` / `server/app.py` / `server/orchestrator.py`：`lead.source` 写权限与中文动作 / 草稿名；管理端公开源列表取运行时生效清单；显式 `lead` 意图下监测范围句直达范围页。
5. `tests/run_tests.py` / `tests/fixtures/obs_badcase_v031.json` / `tests/record_obs_badcases_v033.py` / `server/obs.py`：新增 `t_v033_sources` 并登记 `TEST_MAP`；补录 v0.31 真实坏答 14 条 Badcase，验证 14/14、回归 44/44、生成改动包。
6. 文档与台账：README v0.33、interface 分账 v0.33、`USER-REQUIREMENTS.md` A51–A53 与校对记录、头脑风暴稿补 ChatGPT 段；版本提交打标签 `platform-poc-v0.33`，公网替换部署。

## 不改哪些

- 不改黄金数与既有业务计算（74.90 / 49.25 / 22.35 / 56.95；27.59 / 53.85 / 25.75 / 33.54；4632 / 5368 / 62587.98）。
- 不改权限矩阵、写操作确认 / 审批机制、模块命名与路由（除监测范围句在显式 intent 下直达外）。
- 不改 `platform-p0` 旧原型、不改 `web/*.html` / CSS / JS 结构；复用现有 `form` / `table` 组件。
- 不接入真 TMS / 真财务系统；不绕过登录、验证码、CA、付费墙抓取。

## 验证方式

- `python3 tests/run_tests.py` → 44/44 通过（含 `t_v033_sources`）。
- `python3 tests/record_obs_badcases_v033.py` → Badcase 14 条归档、当前代码 14/14 已修复、观测平台回归 44/44、改动包生成。
- 公网 `http://<演示服务器>:8081/`：根入口 200、`/poc/` 404、`VERSION.txt=platform-poc-v0.33`、监测范围 47 源（45 自动 + 2 授权）、新增 / 修改 / 删除信息源走确认。
