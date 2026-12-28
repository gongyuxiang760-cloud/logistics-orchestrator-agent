# Plan：HTML 入口层 SDD 补链入 git（事后）

关联：`HTML-SDD-AUDIT-2026-12-14.md` · Handbook FDE §6.2 变更回灌 / §8.2 Plan MD

> **性质**：补链 Plan（HTML 已先于规格改过，本 Plan 固化边界并入版本库）。自本 Plan 起，新增 HTML 改动必须事前走同一顺序。

## 改哪些文件

| 文件 | 改什么 | 为什么 |
|---|---|---|
| `A02-policy/01..03` | v1.2 需求已有；重写 design/tasks | 匹配 policy.html 8 板块/每日链路 |
| `A01-lead/01..03` | v2.3 板块隔离 + design§7 + tasks | 匹配 leads/a01-specs |
| `A07-capacity/01..03` | v1.2 抽取 + design/tasks | 匹配 capacity/a07_match/golden utterances |
| `A04-doc` / `A10-vehicle` 01..03 | v1.2 企微示意 + design/tasks | 匹配 wecom-proto |
| `A13-query/02-design` | 升 V1.2 | 对齐 SRS 砍周报月报 |
| `CHANGELOG` / `HTML-SDD-AUDIT` / 本 Plan | 对账与追溯 | 可回放 |
| `交付物/platform/**` | 已有原型入 git | 入口层衍生落库 |
| `过程文件/a0*.py` 等 | 引擎与 HTML 同源改动入 git | 可运行 |

## 明确不改

- A05 `recon.html` 与 A05 规格（本期不动）
- 正式企微 API / 会话存档生产接通
- 甲方 TMS 直连
- `备份/`、`*.~*.docx` 临时锁文件
- 未过 G1 的「生产覆盖率」宣称

## 不做

- 不重构目录、不改依赖版本、不扩 A05 范围

## 执行后自证

- [ ] git diff 不含 A05 业务改动、不含备份与临时 docx
- [ ] 40-project 自检矩阵三列 requirement/design/tasks 对已改主 HTML 已填
- [ ] 星联交通仓 SPEC-INDEX + `.cursor/rules` 与闸门规则入 git
