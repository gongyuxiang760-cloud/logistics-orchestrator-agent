# 实施任务清单 · A01（含 V2.3 HTML 衍生）

> 依据：`02-design/design.md`（含 §7）

- [x] T-A01-HTML-01 对话式货源发现主面（v2.2）
  - 关联需求：working-baseline v2.2 对话查询 / 消费 A02
  - 影响文件：`leads.html` / `lead.html` / `ingest.html`
  - 验证方式：浏览器对话空态非宏观报告；可带 A02 参数进入
  - 状态：completed（2026-12-14 批次 1）

- [x] T-A01-HTML-02 板块隔离：果蔬不串矿
  - 关联需求：v2.3 板块隔离
  - 关联设计：§7 DD-A01-10
  - 影响文件：`a01-specs.js`、`a01-data.js`、`leads.html`
  - 验证方式：从 A02 果蔬信号进入，首屏对象属果蔬冷链，不出现矿业/砂石种子为主结论
  - 状态：completed（2026-12-14 ✅）
