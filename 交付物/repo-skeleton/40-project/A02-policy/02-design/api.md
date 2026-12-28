# API SPEC · 政策监测

| 方法 | 路径 | 请求参数 | 响应 | 错误 |
|---|---|---|---|---|
| GET | /api/v1/policies | days,scope | policies[] | 200 |
| GET | /api/v1/policies/{id} | - | policy{points,impact,source_url} | 404 |
