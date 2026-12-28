# A12 详细设计 V1.1

> 依据 SRS V1.1。变更若触及需求必须回灌 SRS。

## 1. 形态

半自动：规则引擎出续航/选站/费用/账单异常；大模型只写方案说明；调度确认后执行。Harness（编排与运行时外壳｜②编排层：把模型包在工具、权限与闸门里；协调：上游接意图，下游调③层工具）固定步骤，禁止模型改阈值。

## 2. 组件

| 组件 | 职责 | 技术 |
| --- | --- | --- |
| energy_model | 耗电与余量 | 物理/统计规则 + 实测校准系数 |
| station_ranker | 总成本排序 | 规则 |
| rate_card | 峰谷时段 + 费率 | 609 号 + 签认表 |
| bill_checker | 异常清单 | 规则比对 |
| narrator | 方案说明 | LLM，必须挂数值字段 |
| a10_client / a11_bus | 档案与风险因子 | 只读/事件 |

## 3. 数据模型（摘要）

- `EnergyPlan`：plan_id, plate, origin, dest, load_t, start_soc, battery_kwh, energy_kwh, estimate, arrive_soc, stations[], status
- `Station`：station_id, name, corridor, power_kw, detour_km, availability, source_keys[]
- `RateCard`：version, tou_def, unit_peak/flat/valley, service_fee, signed
- `BillCheck`：order_id, issues[], auto_dispute=false

## 4. API

| 方法 | 路径 | 说明 | 错误 |
| POST | /api/v1/energy/plan | 生成补能方案 | 422 依据不足 |
| GET | /api/v1/energy/stations | 站点库（含 evidence） | 200 |
| GET | /api/v1/energy/rates/tou | 峰谷定义 | 200 |
| POST | /api/v1/energy/bills/check | 账单核查 | 200 |
| POST | /api/v1/energy/plans/{id}/confirm | 调度确认 | 409 已确认 |
| GET | /api/v1/energy/plans/{id} | 回放 | 404 |

## 5. 设计决策 DD

| ID | 决策 | 理由 |
| DD-01 | 估算角标与待确认优先 | 1203 原文边界 |
| DD-02 | 媒体不得进 production 电耗 | 证据级别 |
| DD-03 | 三维总成本排序 | 避免只比电价 |
| DD-04 | 不自动争议账单 | 商务沟通属人 |
| DD-05 | 黄金集阻断违规措辞 | Handbook §21.4 |

## 6. 与原型

交互沿用 GenUI：意图 → 结论卡 → 四格 KPI → 证据表 → 轨迹 → 底部确认。原型路径：`platform/a12.html`。
