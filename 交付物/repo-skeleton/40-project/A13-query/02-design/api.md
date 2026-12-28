# API SPEC · 经营问数（V2.0 · 2026-12-26）

| 方法 | 路径 | 请求参数 | 响应 | 错误 |
|---|---|---|---|---|
| POST | /api/v1/ask | question, role, finance_authorized | answer, metric_id, drill_url, as_of, truth_type, refused, refusal_reason, pending[] | 422 未命中；403 无权限 |
| GET | /api/v1/metrics | category（可选） | registry[]：metric_id, name, caliber, formula, sources, perm, stat_type, available, note | — |
| GET | /api/v1/metrics/{id}/rows | filters | rows[] 或 formula, substitutions, source, as_of | 403 无权限；404 未注册 |
| POST | /api/v1/metrics/{id}/drill | filters | blocks[]（公式 / 代入 / 结果 / 来源） | 403；404 |
| GET | /api/v1/questions | — | 固定问题 + 8 类示例问法 | — |
| POST | /api/v1/reports/weekly | as_of, metric_ids | report_url | 422 缺口径版本（非 P0，V1.2 已降级） |

## POC 对应

- 编排器内置问句接口：`POST /api/ask`（{text, params, task_id}，登录态）→ 结果包 envelope；`query` 意图进入 `server/modules/query.py`。
- 下钻动作：`query.metric`（{metric_id}，仅本人任务、需 query 权限）。
- 拒答：返回 `status: {refused: true}`，`blocks` 含说明 + 待核清单表；不返回任何编造数字。
- 可研四组合：仍由 `calc.query_env` 计算与快照校验，A13 不重写公式；API 契约与既有 `calc` 问数一致。
