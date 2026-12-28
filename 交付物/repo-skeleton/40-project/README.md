# 40-project · 星联交通一期对象规格（权威）

> 改需求只改本目录。过程修订稿与专项 Word 不是源头。见 `../00-governance/baseline.md`。
>
> **一期 SRS（V2.2）**：内容已拆回各对象一手源（A03 / A04 / A05 / A10 / A11 / PLATFORM-P0 / `_shared`）；整合版与 Word 由 `../50-assets/scripts/srs/build_srs.py` 生成到 `../60-delivery/04-一期SRS/`，**只改一手源，不改整合版**。A01 / A02 / A07 / A12 / A13 不在一期范围，保持原基线。
>
> **最近回灌**：[`CHANGELOG-2026-12-19.md`](CHANGELOG-2026-12-19.md)（一期 SRS V2.1 拆回一手源）· [`CHANGELOG-2026-12-17.md`](CHANGELOG-2026-12-17.md)（模块并入 + 统一看板）· 此前 [`CHANGELOG-2026-12-14.md`](CHANGELOG-2026-12-14.md)

| 对象 | 目录 | 权威需求文件 | 版本 | G1 状态 |
|---|---|---|---|---|
| A01 货源匹配 | A01-lead | `01-requirement/working-baseline.md` | 修订 v2.2 · 2026-12-14 | 未过 G1 |
| A02 政策监测 | A02-policy | `01-requirement/working-baseline.md` | **修订 v1.2 · 2026-12-17**（定时报告钉看板） | 未过 G1 |
| A03 经营测算 | A03-calc | `01-requirement/srs.md` + 02/03/04 | **一期 SRS V2.2 · 2026-12-19** | 一期交付 |
| A04 单据处理（含对账结算） | A04-doc | `01-requirement/srs.md` + 02/03/04 | **一期 SRS V2.2 · 2026-12-19** | 一期交付（与 A05 合并验收） |
| A07 车货匹配 | A07-capacity | `01-requirement/working-baseline.md` | 修订 v1.1 · 2026-12-14 | 未过 G1 |
| A10 车辆档案（含运行维保） | A10-vehicle | `01-requirement/srs.md` + 02/03/04 | **一期 SRS V2.2 · 2026-12-19** | 一期交付（与 A11 合并验收） |
| A12 能耗与充电 | A12-energy | `01-requirement/working-baseline.md` | 修订 v1 · 2026-12-13 | 未过 G1 |
| A13 经营问数 | A13-query | `01-requirement/srs.md` | **V1.4 · 2026-12-17**（统一看板分区） | 未过 G1 |

### 并入废止

| 原对象 | 声明 |
|---|---|
| A05 对账报账 | `A05-recon/01-requirement/RETIRED-MERGED.md`（交付并入 A04；一期对账子域一手源仍在 `A05-recon/`） |
| A11 运行与维保 | `A11-maint/01-requirement/RETIRED-MERGED.md`（交付并入 A10；一期维保子域一手源仍在 `A11-maint/`） |
| X1 协同 | `X1-orchestration/01-requirement/RETIRED.md` |

共性：`_shared/`（一期 SRS 总则、共性设计、实施计划、验收与评测）。平台与统一入口：`PLATFORM-P0/`。平台 Plan：`PLAN-platform-agent-ia-2026-12-17.md`。
