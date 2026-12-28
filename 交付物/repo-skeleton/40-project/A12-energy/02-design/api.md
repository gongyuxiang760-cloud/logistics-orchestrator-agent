# API SPEC · 能耗与充电

| 方法 | 路径 | 请求参数 | 响应 | 错误 |
|---|---|---|---|---|
| POST | /api/v1/energy/plan | origin,dest,load,battery | range_kwh,stations[],cost | 200 |

实现（试点）：`20-platform/match-pipeline/gxmatch/a12_energy.py` 的 `plan()`：满载去程 + 空驶回程电量区间、可用电量、起讫城市已投运重卡站、补能时长与电费（均标“估”）。临界/需补能且两端无站时，编排层不推荐自有电车。
