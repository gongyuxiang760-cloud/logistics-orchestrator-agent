# Plan：测算分层下钻（对照 8787 交互）

关联：working-baseline v0.18 · US-P0-18（POC-21–25）· `02-design/poc-architecture.md` 第 10 节（DD-POC-22–25）· `03-tasks/tasks-poc.md` P28–P34  
改前已对照：`01-requirement/ui-user-requirements.md` A–L 组；总账 `USER-REQUIREMENTS.md` A18、A19。

## 改哪些

| 路径 | 改动 |
| --- | --- |
| `platform-poc/server/modules/calc.py` | 四格带下钻动作；图表与依据改为默认收起；新增 drill / item 动作，只读快照 |
| `platform-poc/server/orchestrator.py` | 登记测算、问数下钻动作与权限 |
| `platform-poc/web/render.js` | 可点数字卡显示「查看分项 ›」 |
| `platform-poc/web/poc.css` | 下钻提示可读 |
| `platform-poc/tests/run_tests.py` | 下钻不新开轮、黄金数不变 |
| `platform-poc/README.md` | 演练补一步：点数字卡看分项；自己钉看板 |

## 明确不改

- 原型 `交付物/platform-p0/`、8787 测算页、演示服务器链接 / 端口 / 账号 / 密码
- A03 两个引擎文件与黄金数
- 单据、派车、对账、车辆、货源、政策的规则
- 侧栏菜单；多轮回看、问答卡、右侧重算

## 不做

- 不把 8787 的平果线、阳极碳块、报价单搬进 POC
- 界面不写「演示数据 / 非验收 / 【假】 / 最终成交价」

## 执行后自证

- [x] `tests/run_tests.py` 全绿（20/20）
- [x] 浏览器：测算点「空返保本」出分项，轮数不增加；再点一行出说明
- [x] 浏览器：问数点「利润总额」出分项；27.59 不变
- [x] 浏览器：点「钉到看板」后，看板「我钉住的」出现这张卡
