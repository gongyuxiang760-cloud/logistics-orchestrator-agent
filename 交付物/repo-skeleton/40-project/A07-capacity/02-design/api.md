# A07 车货匹配 · 接口

版本：v2.0 · 2026-12-25。v1.2 的 `POST /api/v1/capacity/plan` 已归档（`70-archive/2026-12-25-a07-v1.2/api-v1.2.md`）；POC 不单开接口，走平台统一入口。

| 接口 | 用法 |
|---|---|
| `POST /api/ask` `{text}` | 一句话进车货匹配（编排器判意图） |
| `POST /api/ask` `{text, intent:"match", params}` | 芯片 / 右侧栏重算：`params` 键见下表 |
| `POST /api/act` `{name, params:{snapshot}}` | 下钻：`match.source`、`match.capacity`、`match.walks`、`match.income`、`match.carriers`、`match.charge`；委派草稿：`match.delegate_draft` |
| `POST /api/drafts/{id}/submit` | 提交委派审批 |
| `POST /api/approvals/{ap}/decide` `{approve, opinion}` | 运营负责人审批 |
| `GET /api/tms/orders` | 运输系统（模拟）订单与委派记录，供运输系统页核对 |

条件键：`lane`（lane1 / lane2）、`total_t`、`days`、`price`、`tons`、`toll_mode`（0 / 1）、`wait`、`back_t`、`back_price`、`comp`、`own_n`、`range_km`、`wage_day`。
