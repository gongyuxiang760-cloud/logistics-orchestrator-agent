# 实施任务清单 · X1 废止 · 2026-12-14

> 依据：`01-requirement/RETIRED.md` · `PLAN-retire-X1-2026-12-14.md`

- [x] T-X1-RETIRE-01 需求废止声明落盘
  - 影响文件：`01-requirement/RETIRED.md`
  - 状态：completed

- [x] T-X1-RETIRE-02 入口层去掉协同导航与页面下线
  - 影响文件：`shell.js`、`x1.html`、`walkthrough.html`、硬编码协同链、`home.html`、`recon.html`
  - 验证：侧栏无「协同」；直开 x1/walkthrough 见已下线
  - 状态：in_progress → completed（本提交）

- [x] T-X1-RETIRE-03 索引/CHANGELOG/审计去 X1 交付项
  - 影响文件：`CHANGELOG`、`README`、`HTML-SDD-AUDIT`、`SPEC-INDEX`
  - 状态：completed

- [ ] ~~T-X1-01 生产编排运行时~~ → **cancelled（模块废止）**
- [ ] ~~T-X1-HTML-01~~ → **superseded by RETIRE-02**
