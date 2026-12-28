# Plan：空返保本抽屉顶部加计算过程（AC-A03-08）

关联：`A03-calc/01-requirement/srs.md` **v4.2** · FR-A03-12 · DD-A03-12 · TASK-A03-08  
Handbook FDE §6.2 变更回灌 / §8.2 Plan MD

## 改哪些

| 文件 | 改什么 | 不改什么 |
|---|---|---|
| `A03-calc/01-requirement/srs.md` | v4.1→v4.2；FR-12 / AC-08 / EARS-09 | 引擎公式口径、回测 AC |
| `A03-calc/02-design/design.md` | DD-A03-12 抽屉 process 布局 | API 路径、数据表 |
| `A03-calc/03-tasks/tasks.md` | TASK-A03-08 | 其它 TASK 状态臆改 |
| `过程文件/a03_calc.py` | `drill.process` 逐步算式（引擎回填） | `cost_model` 公式本身 |
| `platform/design-system/genui-spec.js/css` | `renderCostDrill` 在 hint 上方渲 process | MetricCard 其它字段、报价 Action |
| `功能基线清单` / `check.py` | O-25 + process 检查 | 无关 live 用例 |

## 明确不改

- 首屏「计算过程」大表结构（已有 sf/ft）
- 分项数字下拉 origins（O-22 保留）
- 控制价含义、龙卷风图
- HTML 业务文案直改（经本 Plan 后只动 Spec 渲染层）

## 验收

1. 平果主例 `m1.drill.process.steps` 末步结果含 `85.01`
2. 抽屉 DOM：`.src-process` 出现在 `.src-hint` 之前
3. 浏览器点「查看分项」可见过程卡
