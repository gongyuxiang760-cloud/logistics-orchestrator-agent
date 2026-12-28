# API SPEC · 货源发现

| 方法 | 路径 | 请求参数 | 响应 | 错误 |
|---|---|---|---|---|
| GET | /api/v1/leads | status,region,cargo,page | leads[],total | 200 成功；401 未授权 |
| GET | /api/v1/leads/{id} | - | lead{},source{url,text} | 404 线索不存在 |
| POST | /api/v1/leads/{id}/verify | result,note,operator | status=new_status | 409 状态不允许迁移 |
