# PLAN v0.32 · 公网统一入口 · 真地图全岗位场景 · 模糊语料库

日期：2026-12-26  
依据：`01-requirement/working-baseline.md` v0.32（US-P0-32）→ `02-design/poc-architecture.md` DD-POC-118–121 → `03-tasks/tasks-poc.md` P139–P144

## 改哪些

1. 公网运维：Nginx 8081 根路径直连 8791，htpasswd 文件仅保留演示账号，旧原型/子路径归档；`<发布脚本（未随包提供）>` 根入口直传、上一版版本信息留存 `<部署目录>/VERSION.previous.txt`，不再生成新链接或账号。
2. 后端真实场景修复：
   - `server/adapters/amap.py`：华南边境口岸 / 县市 / 周边城市节点；`parse_route` 长名优先去重叠；OSRM HTTP 回退；联网刷新内置缓存；货类尾词。
   - `server/modules/calc.py` / `match.py` / `engine/match_rules.py`：同点与未识别友好提示；货类白名单 20 类；煤归一；动态回程标签去内部词。
   - `server/modules/doc.py` / `orchestrator.py`：默认样本批次；未匹配提示；排行问数、单车档案、监测范围 36 源、关注词。
   - `server/modules/query.py` / `vehicle.py` / `seed.py`：排行句与第一名结论；单车档案与双台账；监测范围同步。
   - `server/corpus.py`：模糊语料 50 → 187 句。
3. 测试与文档：`tests/run_tests.py` 新增 `t_v032_scenarios`；README / 需求 / 设计 / 任务 / 台账同步。

## 不改哪些

- 不改黄金数（74.90 / 49.25 / 22.35 / 56.95；27.59 / 53.85 / 25.75 / 33.54；4632 / 5368 / 62587.98）。
- 不改权限矩阵、写操作确认与审批流程、模块命名。
- 不改 `platform-p0` 旧原型，不动 `web/*.html` 页面结构与业务口径。
- 不接入真运输系统 / 真 TMS / 真财务系统，不编造真账数字。

## 验证方式

- `POC_LLM=0 POC_OFFLINE=1 python3 tests/run_tests.py`（43/43）。
- `POC_LLM=0 python3 /tmp/sim_v032.py` 离线 79 场景 0 失败；`LIVE=1` 联网 79 场景 0 失败。
- 公网 `http://<演示服务器>:8081/`：未鉴权 401、演示账号鉴权 200、`/poc/` 不再提供服务；服务器 `VERSION.txt=platform-poc-v0.32`。
