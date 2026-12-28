# 详细设计 · A02 政策监测 V1.3

> 依据：`01-requirement/working-baseline.md` **修订 v1.3 · 2026-12-14**  
> 入口层衍生：`交付物/platform/policy.html`

## 1. 架构与责任域

- 形态：夜间采集 Workflow + 日报告入口（非宏观研判 Chat）
- 责任：公开源增量 → 板块映射 → 指纹变更检测 → 日报/待核信号 → 下推 A01
- 非责任：报价、测算（A03）、派车、宏观「值不值得跟」

## 2. 数据模型（原型层）

| 对象 | 关键字段 | 说明 |
|---|---|---|
| Board | id, name, why, where, policy, regions, hot, entries[] | entries={label,url,note?} 公开入口链接 |
| Signal | id, board, change, region, signal, evidence, skip, where, policy_hint, q, source_doc | source_doc={title,agency,date,url,excerpt,level}；点行进正文层，禁栏目首页 |
| Run | as_of, run_id | 批次可回查 |
| PlanStep | t, d, thought[], links[] | 作业链路步骤：思维链 + 公告/栏目链接 |

## 3. 入口层设计（policy.html）

| 面 | 职责 |
|---|---|
| 监测报告主面 | 业务结论首卡 → KPI（可下钻）→ 本批增量（源链接）→ 折叠板块地图 → 动作（含 Word 导出）→ 折叠后续步骤 |
| 货源发现作业规程 | 每日五步可点开思维链+链接；板块表头链到货源公开入口汇总 |
| 检索坞 | 按板块/文号/区域检索；非自由 Chat 研判 |

硬口径：甲方平台文案；禁口语化作战话术；信号按板块隔离交接 A01；外链仅公开栏目/已登记锚点。

## 4. 关键决策 DD

| 编号 | 决策 | 备选 | 理由 | 下游 |
|---|---|---|---|---|
| DD-A02-01 | 粗「大宗/水果」→ 8 板块词表 | 保持两粗类 | 找货入口与政策指引必须落到可扫栏目 | tasks T-A02-HTML-01 |
| DD-A02-02 | 每日完整走同一作业链路 | 按周一～五拆节奏 | 夜间批次每日都有；作业不得周历化 | T-A02-HTML-02 |
| DD-A02-03 | 政策仅作优先级指路，不当订单 | 政策卡直接成单 | 与 v1.1「只服务测货源」一致 | A01 交接 |
| DD-A02-04 | 入口交互用抽屉下钻 + 真实外链；Word 导出为可下载 HTML-Word 稿 | 仅 toast / 假按钮 | v1.3 交互补齐；演示可验收 | T-A02-HTML-04 |

## 5. FR → 设计落点

| FR（基线） | 设计 | 任务 |
|---|---|---|
| 板块夜爬日报 + 指纹 skip | §2 Signal.skip | T-A02-HTML-01 |
| 8 板块词表 + 每日全链路 | §3 作业规程面 | T-A02-HTML-02 |
| 下推 A01 | Signal.q + leads handoff | T-A02-HTML-03 |
| KPI/步骤/源链接/Word 导出可点 | §2–3 / DD-A02-04 | T-A02-HTML-04 |
