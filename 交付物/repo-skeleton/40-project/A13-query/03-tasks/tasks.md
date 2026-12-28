# A13 实施任务清单 V2.0

> 依据：SRS **V2.0 · 2026-12-26** / design.md **V2.0**（头脑风暴后全链推进）

## 既有任务（V1.x）

- [x] T-A13-00 公开源试采与语义层种子
  - 关联需求：FR-A13-01/02
  - 关联设计：§2
  - 影响文件：过程文件/A13经营问数专项/*
  - 验证方式：sources.jsonl 16/16 HTTP 200；metrics=15 facts=10；黄金集 20/20
  - 状态：completed

- [x] T-A13-01 问数页接 /api/a13（query.html）
  - 关联需求：FR-A13-01 · EARS-A13-01/02 · AC1
  - 关联设计：§4 / DD-01
  - 影响文件：platform/query.html, 过程文件/server.py, a13_engine 封装
  - blockedBy：T-A13-00
  - 验证方式：浏览器实测十问；未命中出可问清单；控制台零报错
  - 状态：completed

- [x] T-A13-02 口径字段强制校验
  - 关联需求：FR-A13-02 · AC2
  - 关联设计：§3 MetricResult
  - 影响文件：a13_engine.py, genui Spec
  - 验证方式：黄金集 G11；成功态缺口径则失败
  - 状态：completed

- [x] T-A13-03 下钻抽屉（公开链 + 构造角标）
  - 关联需求：FR-A13-03 · AC3
  - 关联设计：§8 rows · DD-04
  - 影响文件：query.html, /metrics/{id}/rows
  - 验证方式：G12/G13；构造行可见「构造样本」
  - 状态：completed

- [x] T-A13-04 角色权限过滤
  - 关联需求：FR-A13-04 · AC4
  - 关联设计：§1
  - 影响文件：权限矩阵, ask API
  - 验证方式：经营分析只读；越权 403；抽查零越权
  - 状态：completed

- [ ] T-A13-05 周报模板导出
  - 关联需求：~~FR-A13-05~~（**V1.2 降级非 P0**）
  - 状态：cancelled（2026-12-14 · 不做周报/月报 P0）

- [x] T-A13-HTML-01 query.html Chat 主面（无周报月报入口）
  - 关联需求：SRS V1.2
  - 关联设计：§1 双面
  - 影响文件：`platform/query.html`
  - 验证方式：首屏为问数 Chat；无周报/月报主 CTA
  - 状态：completed（2026-12-14 批次 1）；**V1.3 起首屏改为看板，见 T-A13-HTML-02**

- [x] T-A13-HTML-02 query.html 看板主面四能力
  - 关联需求：FR-A13-08 · EARS-A13-11～15 · AC8–AC11
  - 关联设计：§1 双面 · §3 BoardCard · §5 · DD-07/08/09
  - 影响文件：`platform/query.html`；同步 `60-delivery/02-原型/query.html`
  - Plan：`PLAN-A13-board-2026-12-17.md`
  - 验证方式：默认看板；卡含刷新/口径/条件；异常条「处理」→ 引用追问；钉回新卡不改原卡；原会话 `?sid=`；无周报月报主 CTA；控制台零报错
  - 状态：completed（2026-12-17）

- [x] T-A13-06 财务授权卡口
  - 关联需求：FR-A13-06 · AC6
  - 关联设计：DD-02
  - 影响文件：ask finance_authorized
  - 验证方式：G06–G08；423
  - 状态：completed

- [x] T-A13-07 TMS/结算前置检测
  - 关联需求：FR-A13-07 · AC7
  - 关联设计：DD-06
  - 影响文件：前置检查器
  - 验证方式：G09/G10；424；接入后替换构造集
  - 状态：completed

- [x] T-A13-08 九智能体只读协同契约单测
  - 关联需求：SRS §4
  - 关联设计：§1
  - 影响文件：协同适配器
  - 验证方式：G14–G16；A05 未确认不进结算指标
  - 状态：completed

## V2.0 新增任务（2026-12-26 · 头脑风暴全链推进）

- [x] T-A13-09 指标注册表与可答白名单
  - 关联需求：FR-A13-09 / BR-14
  - 关联设计：§2 / DD-10
  - 影响文件：`platform-poc/server/modules/query.py`（METRICS 注册表）
  - 验证方式：注册表 11 项含 ID / 口径 / 公式 / 数据源 / 类型 / 可用状态；未注册问题返回可问清单；`t_query_metrics`
  - 状态：completed（POC v0.27）：`METRICS` 11 项 + 未注册拒答 + 可问清单；`t_query_metrics`

- [x] T-A13-10 一期可算指标计算器
  - 关联需求：FR-A13-10 / 13 / 15 / 16
  - 关联设计：§5
  - 影响文件：`query.py`（Q-REC-01 / Q-DOC-01 / Q-FLT-01 / Q-OPS-01 / Q-MNT-01 / Q-META-01），可研四组合沿用 `calc.query_env`
  - 验证方式：各指标数字与来源模块现算一致；四组合黄金数 27.59 / 53.85 / 25.75 / 33.54 不变；模拟 TMS 明标；`t_query_metrics`
  - 状态：completed（POC v0.27）：可算 6 项 + 4 项拒答指标；可研四组合仍走 `calc.query_env`，黄金数 27.59 / 53.85 / 25.75 / 33.54 不变；`t_query_metrics`

- [x] T-A13-11 拒答与待核清单
  - 关联需求：FR-A13-11 / BR-12 / 13 / 15
  - 关联设计：§6 / DD-12
  - 影响文件：`query.py`（Q-FIN-01 / Q-UNIT-01 / Q-OPS-02）+ 结果包
  - 验证方式：财务口径问题返回 refused + 待核表（缺项 / 责任方 / 前置条件 / 补后能答）；无编造数字
  - 状态：completed（POC v0.27）：Q-FIN-01 / Q-UNIT-01 / Q-OPS-02 拒答 + 待核清单，无编造数字；`t_query_metrics`

- [x] T-A13-12 权限与审计留痕
  - 关联需求：FR-A13-14
  - 关联设计：§3 QueryAnswer / §6
  - 影响文件：`query.py`（记录 audit `query.metric` / 拒答）、编排器 `PERM`
  - 验证方式：无 query 权限被拒；拒答与问数均可在审计查到
  - 状态：completed（POC v0.27）：`query` 权限校验；问数与拒答均写审计 `query.answer`（带 metric_id / refused / 原因 / 时间）；`t_query_metrics`

- [x] T-A13-13 下钻动作与公式代入
  - 关联需求：FR-A13-13
  - 关联设计：§5 / §8 API
  - 影响文件：`query.py::act_metric`，`orchestrator` 注册 `query.metric`
  - 验证方式：点开每个可算指标见公式、代入、结果、来源、刷新时间；下钻不新增轮次
  - 状态：completed（POC v0.27）：`query.metric` 下钻返回公式 / 代入 / 来源 / 数据时间，不新增轮次；`t_query_metrics`

- [ ] T-A13-14 多轮上下文 / 追问沿用
  - 关联需求：FR-A13-17
  - 关联设计：§4
  - 影响文件：`query.py` / `orchestrator` 会话参数
  - 验证方式：同任务追问沿用上一指标 / 条件（POC 至少验证可研四组合按路线追问）；不重说完整问题
  - 状态：后续工程化（POC 保留上下文能力，验收以既有会话机制为准）

- [x] T-A13-15 二期归因框架与阶段边界文档
  - 关联需求：FR-A13-12 / FR-A13-19
  - 关联设计：§7
  - 影响文件：需求 SRS §7–§11、设计 §7、README / 交接材料
  - 验证方式：文档写明二期归因框架、前置数据、一期不实现；结果包不出现未验证归因或「最终成交价」
  - 状态：文档完成（2026-12-26）：SRS / 设计 / README / 头脑风暴稿写明二期归因框架与数据前置，一期不实现

- [x] T-A13-16 POC 回归与语料
  - 关联需求：FR-A13-01/10/11
  - 关联设计：§4 / §5
  - 影响文件：`tests/run_tests.py`（`t_query_metrics`）、`corpus.py`、`llm.py` 工具描述
  - 验证方式：新增问法逐句路由命中；回归全过；黄金数不变
  - 状态：completed（POC v0.27）：`t_corpus` 逐句通过、`t_query_metrics` 通过、`llm.TOOLS` 描述同步；全量 39/39
