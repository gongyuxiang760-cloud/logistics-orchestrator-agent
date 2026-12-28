# PLAN v0.31 · 高德地图泛化线路 · 经营问数全量拟真 · 公开源全覆盖 · 公网发布

日期：2026-12-26
依据：用户 12-26 原始指令「你接入高德地图，不要只基于给你的两个案例来做车货匹配，经营测算也是同理，经营问数也按前期调研内容以及头脑风暴倒推假数据，我希望测试的时候是能全方位拟真的，政策监测与货源发现爬取的网站根据调研 是甲方业务人员给的网站都爬取，确保没有遗漏，做完这些以后你直接做好版本管理推到公网，我要出门啦，你有需要确认的直接按推荐执行就行」；`working-baseline.md` v0.31（US-P0-31 · POC-108–114）；`poc-architecture.md` 第 23 节（DD-POC-111–117）；`经营问数智能体头脑风暴_2026-12-26.md`；12-16 二次调研纪要；A03 `engine_breakeven.py`（不改）；A07 `match_rules.py`（不改）。

## 事实依据

- 当前 `calc.py` / `match.py` 只认原表两条线路（海港市码头→都安、海港市→田东锦鑫），问其他线路一律被要求「先选一条原表线路」；用户要求不要只基于两个案例。
- 本地未配置高德 API key（已检查环境变量 / `.env` / 项目文件）。方案：配 key 时走真实高德 Web API；未配 key 或调用失败自动回退 OSRM 开放路网 + 内置华南节点路网，保证随时可用、测试可跑通；在地图来源里如实写明。
- `query.py` 的 Q-FIN-01 / Q-UNIT-01 / Q-OPS-02 原为拒答 + 待核清单；用户要求按调研与头脑风暴倒推假数据、全方位拟真，因此改为可答并明标「模拟测算（非真账）」，真实缺口在待核清单保留。
- 当前 `public_sources.py` 只有 5 个源（P1–P4、S15），调研提到的诸多厅局 / 平台 / 国企网站尚未接入；需要补齐并逐源记录状态；星投集团电子采购平台等站方法律声明禁止自动抓取的只登记不抓取。
- 公网演示服务器 `<演示服务器>` 现有 nginx 8081 提供旧 `platform-p0` 静态站（Basic Auth）；本次需要部署可运行的 `platform-poc` 并验证公网可访问。

## 改哪些

1. **需求 / 设计 / 任务 / 台账**：`working-baseline.md` v0.31（US-P0-31 · POC-108–114）；`poc-architecture.md` 第 23 节（DD-POC-111–117）；`tasks-poc.md` P129–P138；本 Plan；`ui-user-requirements.md` 增 L34–L37 与 v0.31 校对结论；项目根 `USER-REQUIREMENTS.md` 增 A45–A47 与校对记录。
2. **地图适配层**：新增 `platform-poc/server/adapters/amap.py`；`db.py` 增 `map_routes` 表；接口缓存 30 天。
3. **经营测算（A03）**：`server/modules/calc.py` 解析任意起终点、动态构造线路并沿用原表引擎；条件栏允许改自定义起终点与线路参数；原表两条线路与黄金数不变。
4. **车货匹配（A07）**：`server/modules/match.py` 支持任意起终点 + 货类 / 总量 / 工期 / 运价；新线路按同货类承运商表现代理并明标；原表两条线路数字不变。
5. **经营问数（A13）**：新增 `server/simdata.py` 与 `sim_vehicle_month` 表；`seed.py` 补种；`query.py` 三指标改为模拟测算可答 + 扩展问句路由 + 元信息 / 待核清单更新；可研四黄金数不变。
6. **公开源采集（A01 / A02）**：`server/adapters/public_sources.py` 扩充白名单、来源列表、通用解析、robots 处理与授权登记；`server/fixtures/lead_source.json` 同步来源清单；`market.act_scope` 展示全部来源与接入方式。
7. **测试**：更新 `tests/run_tests.py` 中 `t_query_metrics` 拒答断言为模拟测算断言；新增 `t_amap_route`、`t_calc_route`、`t_match_route`、`t_simdata`、`t_sources`。
8. **部署与版本管理**：新增 `<发布脚本（未随包提供）>`；logistics 仓库提交并打标签；部署到 `<演示服务器>`（systemd + nginx + Basic Auth）并实测访问。
9. **README**：`platform-poc/README.md` 补 v0.31 启动说明、AMAP_KEY 配置、模拟数据说明、部署说明。

## 不改哪些

- 不改 `engine_breakeven.py` / `engine_keyan.py` / `match_rules.py` 规则逻辑；可研四组合 27.59 / 53.85 / 25.75 / 33.54 与保本价 74.90 / 49.25 / 22.35 / 56.95、车货匹配原表路线 4632 / 5368 / 62587.98 不变。
- 不改欢迎页 9 张卡、工作台基础布局、CSS、`render.js`、看板 / 管理中心 / 运输系统 / 观测平台主结构。
- 不改变写操作确认 / 审批 / 审计机制；不放开未注册问题的自由 SQL。
- 不自动抓取站方明确禁止抓取的平台（星投集团电子采购平台 gigeps、北湾港务旧站 bbwgw 等），只登记与说明。
- 不动旧 `platform-p0` 静态站与 `8787`。

## 依赖与回退

- 无 `AMAP_KEY` 时自动回退 OSRM / 内置路网，不影响演示；部署时把 `AMAP_KEY` 写入服务环境变量即可切换高德。
- 公开源抓取受网络 / 站方 WAF 影响：单源失败不拖累其他源，结果如实记入采集运行记录；离线测试注入 fetch。
- 公网端口若被安全组拦截：复用现有 8081 / 80 的 nginx 反代入口，保证可访问。
