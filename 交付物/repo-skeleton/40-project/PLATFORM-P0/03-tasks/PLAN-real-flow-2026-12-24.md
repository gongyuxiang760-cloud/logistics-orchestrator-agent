# 改动计划 · v0.19 真流程（2026-12-24）

依据：`01-requirement/working-baseline.md` US-P0-19（POC-26–36）；设计 `02-design/poc-architecture.md` 第 11 节；任务 `03-tasks/tasks-poc.md` P35–P45。

## 改哪些（只在 `交付物/platform-poc/`）

| 文件 | 改什么 |
|---|---|
| `server/modules/calc.py` | 测算时生成公式代入 `_trace` 存快照；`calc.item` / `query.item` 展示公式、代入、结果、出处；固定成本再下一层 |
| `server/adapters/ocr.py` + `ocr_box.swift` | 本机识别（新增） |
| `server/adapters/weighbill.py` | 版式切分、字段解析、多联投票、原始分（新增） |
| `server/modules/intake.py` | 两入口收单、建批次、收件夹扫描、小程序推送（新增） |
| `server/modules/doc.py` | 批次参数化（原 64 趟批次保留为规则回归批次）；复核卡带原图与字段框；写入改走磅单信息明细 + 回读回执 |
| `server/engine/rules.py` | 跨天配对（36 小时窗）；黄金数不变 |
| `server/adapters/tms_sim.py` | 磅单信息明细、人核记录、应付账单（导入 / 生成 / 发送 / 确认）（新增表） |
| `server/modules/recon_real.py` + `server/xlsx.py` | 读甲方 Excel、重算、三方比对、差异处理、导入文件、结算材料（新增） |
| `server/llm.py`、`server/orchestrator.py` | 大模型意图与追问；失败退回规则 |
| `server/app.py`、`server/db.py`、`server/seed.py` | 新接口、新表、联调运单 |
| `web/app.js`、`web/render.js`、`web/poc.css` | 上传 / 拖拽、复核卡原图、写入回执、欢迎页去样例芯片 |
| `web/tms.html`、`web/driver.html`（新增） | 模拟运输系统页面；司机小程序手机页 |
| `tests/run_tests.py`、`README.md` | 新用例；说明两入口、TMS 核对、对账联动、真对话 |

## 不改

`platform-p0/` 原型；8787；演示服务器（端口、路径、账号、密码）；A03 两个引擎与黄金数；TMS 测试账号不进任何文件；大模型密钥不复制、不打印。

## 人审边界

- 写入运输系统、通知重拍、差异处理、对账复核、生成导入文件都先出问答卡，跳过不写。
- 运输系统里的导入、生成账单、发送、承运商确认由人在 `tms.html` 点，智能体不代点。

## 验收

按 US-P0-19「POC 验收（补）」九条；浏览器逐条点；`python3 tests/run_tests.py` 全绿。

- [x] 文档与放行票
- [x] 实现
- [x] 测试 + 浏览器（测试 26/26；浏览器见任务 P36–P44 的核对说明）
- [ ] 台账对账 + 独立监督（台账已写；监督票未签）
