# API SPEC · 多智能体协同

| 方法 | 路径 | 请求参数 | 响应 | 错误 |
|---|---|---|---|---|
| GET | /api/v1/tasks/pending | gate | tasks[] | 200 |
| POST | /api/v1/tasks/{id}/confirm | decision,note | next_state | 409 卡口未通过 |
| GET | /api/v1/trace/{waybill_id} | - | events[] | 404 |
