# 实施任务清单 · A02 V1.3

> 依据：`02-design/design.md` V1.3

- [x] T-A02-HTML-01 监测报告主面：8 板块地图 + 本批增量 + 业务结论首卡
  - 关联需求：working-baseline v1.2（板块词表 / 日报 / skip）
  - 关联设计：§3 监测报告主面 / DD-A02-01
  - 影响文件：`交付物/platform/policy.html`（A02_BOARDS / A02_SIGNALS / `_reportHome`）
  - 验证方式：浏览器打开 `policy.html?v=`；可见 8 板块行；有变更/skip 分列；首卡为业务结论
  - 状态：completed（2026-12-14 浏览器实测 ✅）

- [x] T-A02-HTML-02 货源发现作业规程：每日五步全链路 + 甲方文案
  - 关联需求：v1.2 每日全链路 / 禁口语化
  - 关联设计：§3 作业规程面 / DD-A02-02
  - 影响文件：`policy.html`（`_methodHome`、按钮「货源发现作业规程」）
  - 验证方式：点「货源发现作业规程」；无周一～周五拆分；无「拖业务」等口语
  - 状态：completed（2026-12-14 ✅）

- [x] T-A02-HTML-03 信号按板块交接 A01
  - 关联需求：下推 A01；板块隔离
  - 关联设计：§3 / DD-A02-03
  - 影响文件：`policy.html`（`_goDiscover`）、`leads.html`（from=a02）
  - 验证方式：点有变更行进入 leads 且带 board/signal/as_of；果蔬不串矿类种子
  - 状态：completed（2026-12-14 ✅；果蔬隔离另见 A01 T-A01-HTML-02）

- [x] T-A02-HTML-04 入口交互：KPI 下钻、作业步骤思维链+链接、源链接、Word 导出
  - 关联需求：working-baseline v1.3 入口交互补齐
  - 关联设计：§2–3 / DD-A02-04
  - 影响文件：`policy.html`、`design-system/genui.js`（plan 可点 / table headLinks）、`tokens.css`（可选）
  - 验证方式：浏览器 `policy.html?v=` — KPI 开抽屉；规程五步开思维链含外链；增量/板块头有源链接；导出下载 .doc
  - 状态：completed（2026-12-14 浏览器实测 ✅：KPI 抽屉、源链接抽屉、pstep 思维链外链、下载 板块监测报告_20261214.doc）

- [x] T-A02-HTML-05 去掉表头源链快捷；增量行进源文件正文（非栏目首页）
  - 关联需求：working-baseline v1.3.1
  - 关联设计：§2 Signal.source_doc
  - 影响文件：`policy.html`（去 headLinks；A02_SIGNALS.source_doc；抽屉正文）
  - 验证方式：无「源链接/货源公开入口」按钮；点 S-SAND-01 抽屉见标题+摘录+详情 URL（非 gxzf 首页）
  - 状态：completed（2026-12-14 ✅ 抽屉「临海市两项填海工程…公示」+ sthjt 详情 URL）
