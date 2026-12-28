# PLATFORM-P0 · 可运行 POC 任务清单

版本：v0.30 · 2026-12-26 · 依据 `01-requirement/working-baseline.md` US-P0-16 / 17 / 18 / 23 / 24 / 25 / 26 / 27 / 28、`02-design/poc-architecture.md` 第 15 / 16 / 17 / 18 / 19 / 20 节

| ID | 任务 | 验证方式 | 状态 |
|---|---|---|---|
| P1 | 需求 v0.16（US-P0-16 · POC-01–12）、用户要求 L 组、总账 A12 | 文档 diff 可见 | ✅ |
| P2 | 架构设计 `poc-architecture.md`，design.md 指路 | 文件存在 | ✅ |
| P3 | 本任务清单 + Plan MD + 放行票 | `.cursor/sdd-html-gate.json` 路径前缀含 `platform-poc` | ✅ |
| P4 | 数据层：建表、审计触发器、种子（模拟运输系统、东辰车队、64 趟识别结果、历史周确认记录、承运商对账表、车辆档案、货源政策快照） | `tests`：审计 UPDATE/DELETE 抛错；种子可重复执行 | ✅ 测试「审计只追加」通过；每个测试用例都重灌一次种子 |
| P5 | 规则引擎：拆组配对、运单匹配、字段分修正、记录分、R01/R03/R07/R08/R09/R10/R11/R19/R20、定档 | `tests`：64 = 58/4/2；改一趟净重分 0.85 → 57/5/2；R08、R19 档位符合 DD-POC-3/4 | ✅ 三条测试通过 |
| P6 | 结果包与校验器：白名单、首块、金额快照、档位、待办；重试一次、降级 | `tests`：注入坏包 → 重试 → 降级无 actions；审计有 retry/degrade | ✅ |
| P7 | 编排器：规则意图分类 + 置信度 + 澄清 + 测算缺项补问 | `tests`：「把 12:30 这批开单排进系统」→ dispatch；「封签」→ 澄清；缺吨数 → 问答卡 | ✅ 冒烟 12 问全部进对模块；浏览器：线路不在原表 → 选线路 → 回程 → 出价 |
| P8 | 子模块 doc（结论、例外、配对复核、抽检、周报）、recon（台账、差异）、dispatch、vehicle、calc、query、lead、policy | `tests`：黄金数一致；对账差异按类型现算；派车 11/3；缺件到期现算；货源 3/2/3、政策 1/0/0/1 由快照比对得出 | ✅ |
| P9 | 写操作层：草稿指纹、本岗确认、申请 + 审批、作废、模拟运输系统写入、审计 | `tests`：确认前零写入；自批被拒；改草稿 → 审批单作废；对账复核人 = 回单确认人被拒 | ✅ 另加：复核改值后毛 − 皮 ≠ 净被拒 |
| P10 | HTTP 接入层 + 静态页服务；一条命令启动 | `python3 -m server.main` 后 `curl /api/me` 返回 200 | ✅ |
| P11 | 前端工作台：玻璃壳、侧栏（任务历史读库）、欢迎页、多轮、执行步骤（真轨迹）、白名单块渲染、原位展开、引用、问答卡、轮次条、脚注（真用时）、C 栏条件与已钉 | 浏览器逐条点 | ✅ 见 `ui-user-requirements.md` v0.16 校对结论 |
| P12 | 前端看板、管理中心（待批、过程回放、审计、规则版本、数据来源） | 浏览器：自批被拒提示；他人批准后执行；回放与工作台一致 | ✅ |
| P13 | README（怎么启动、怎么演练、哪些是适配层样本） | 文件存在 | ✅ `platform-poc/README.md` |
| P14 | 对照 `ui-user-requirements.md` A–L 组逐条核对；台账对账 | 校对结论写入清单文末 | ✅ |
| P15 | 独立监督 | 监督票 PASS-conditional（指纹 efb93aa21c66b5fd）。条件项同日修复：① 任务 / 回放 / 按任务审计只给本人或有审计权限的岗位，演练改分 / 单据明细 / 重置限规则管理权限，审批列表普通岗只看自己的，补测试用例（15/15）；② 改动计划措辞与自证勾选补齐；③ 管理中心审计与回放改中文人名、中文动作、中文草稿类型。未修：识别样本、关键词意图、模拟运输系统、看板不共享（本期范围）；DD-POC-3/4 回灌整合版 SRS、补 Handbook 依据另走一轮 | ✅ |

## v0.17 补链（US-P0-17 · POC-13–20 · 设计第 9 节）

| ID | 任务 | 验证方式 | 状态 |
|---|---|---|---|
| P16 | 需求 v0.17、设计第 9 节、本清单、Plan、放行票 | 文档 diff；放行票版本 v0.17 | ✅ 需求 v0.17、设计第 9 节 + DD-POC-18–21、Plan、放行票 v0.17 |
| P17 | 管理员全部权限；职责分离按人不变 | `tests`：admin 能问回单、派车、测算；admin 确认回单后复核对账被拒 | ✅ tests `t_admin` |
| P18 | 采集适配层：政策（政府网最新政策 JSON + 详情）、货源（华南公共资源交易平台）；robots、白名单、限速、单源失败隔离 | `tests`：用保存的真实页面样本离线解析；源失败时上次快照不变；本机联网实采一次，管理中心可见各源结果 | ✅ tests `t_collect`/`t_collect_fail`；12-24 10:05 本机实采 5 源全部成功 |
| P19 | market.ingest：快照滚动、比对、变化事件；结论窗口由数据算出 | `tests`：样本采集后货源出现新增 / 补充公告 / 已截止；政策出现新增；种子金数（3/0/3/2、1/0/0/1）在未采集时不变 | ✅ tests `t_collect`；实采后货源新增 13、政策新增 2 |
| P20 | 报告：日报 / 周报 / 月报，内容指纹，无变化跳过 | `tests`：同数据连生两期日报 → 第二期标跳过；周报窗口 7 天 | ✅ tests `t_collect_fail`（同窗口第二期标不重复推送） |
| P21 | 定时任务线程 + 启动补跑 + 管理中心立即运行 | 浏览器：管理中心「定时任务」页点立即运行，批次与报告出现；`tests`：到点判断函数 | ✅ 浏览器管理中心「定时任务」点周报立即运行成功；启动补跑见日志 |
| P22 | 关注词与推送；看板角标 | `tests`：设关注词 → 生成报告 → 命中者有推送、未关注者没有；标已读后未读数减少 | ✅ tests `t_board`；浏览器标已读后角标 4→3 |
| P23 | 看板：固定报告区、推送给我的、我钉住的（测试卡标「测试」）；打开报告进工作台 | 浏览器逐区点 | ✅ 浏览器三区逐个点过；打开报告进工作台成一轮 |
| P24 | 种子测试卡：按岗位真走编排器提问 → 钉住，8 个模块各 ≥ 1 张 | `tests`：各岗位 pins 数与模块覆盖 | ✅ tests `t_board`（8 个模块全覆盖） |
| P25 | Handbook / Anthropic FDE 按步骤查漏补缺表（`02-design/poc-handbook-fde-gap.md`），能补的本轮补，补不了的写明 | 文件存在；每行有出处或「未读」 | ✅ `02-design/poc-handbook-fde-gap.md` |
| P26 | 浏览器按 `ui-user-requirements.md` A–L 逐条核对；台账对账 | 校对结论写入清单文末 | ✅ 清单文末 v0.17 校对结论 |
| P27 | 独立监督 | 监督票 | ✅ PASS-conditional（指纹 1df84743c2625cab）；条件 C1、C5、C6 已当场修 |

## v0.18 测算分层下钻（US-P0-18 · POC-21–25 · 设计第 10 节）

| ID | 任务 | 验证方式 | 状态 |
|---|---|---|---|
| P28 | 需求 v0.18、设计第 10 节、本清单、Plan、放行票 | 文档 diff；放行票版本 v0.18 | ✅ |
| P29 | 测算四格可点；点开本轮展开一圈成本分项；再点一行出该项说明；轮数不增加 | `tests` + 浏览器 | ✅ 测试 20/20；浏览器点空返保本→通行费，会话仍 1 轮 |
| P30 | 问数四格同样下钻；利润总额能看到收入成本合成；27.59 不变 | `tests` + 浏览器 | ✅ 利润总额 / 净利润 / 单趟变动成本 / 年趟数均可点；27.59 不变 |
| P31 | 图表与依据默认收起；重算仍新开一轮；黄金数不变 | 浏览器 | ✅ 首屏收起；点「图表与构成」「依据与明细」才展开；「实载改 30 吨」到 2 轮，56.95 仍在 |
| P32 | 每轮「钉到看板」可点，看板出现该卡 | 浏览器 | ✅ 提示第 1 版；看板与右侧栏出现该卡 |
| P33 | 对照 A–L（含 L10 L11）核对；台账对账 | 清单文末 | ✅ 界面分账 v0.18 校对结论；总账 A18 A19 |
| P34 | 独立监督 | 监督票 | ✅ PASS，指纹 1696e52101bb7a08 |

## v0.19 真流程（US-P0-19 · POC-26–36 · 设计第 11 节）

| ID | 任务 | 验证方式 | 状态 |
|---|---|---|---|
| P35 | 需求 v0.19、设计第 11 节、本清单、Plan、放行票；台账 A20–A23 / L12–L15 入账 | 文档 diff；放行票 v0.19 | ✅ |
| P36 | 公式代入：测算一圈 9 项 + 固定成本 7 项、问数利润链与单趟变动成本逐项「公式 / 代入 / 结果 / 出处」，与引擎逐项一致 | `tests`：展开值 == 引擎值；浏览器点到第三层 | ✅ 浏览器：空返保本出公式表，充电 630.00，固定成本再下一层见折旧、电池租金；问数年收入代入 3392.00 × 217.1 × 5 ÷ 10000 = 368.20；黄金数未变 |
| P37 | 本机识别 + 版式解析 + 多联投票 + 字段原始分 | `tests`：甲方 4 张图识别出车牌 / 毛皮净 / 时间；南海湾左右两张拆开 | ✅ 测试；浏览器 4 张图认出 5 张单 |
| P38 | 入口一：上传与收件夹导入；入口二：driver.html + /api/intake/miniapp + 推送 | `tests` + 浏览器 | ✅ 收件夹导入已在浏览器走通；司机上传与推送由测试覆盖，本轮浏览器未再传一次 |
| P39 | 规则跨天配对；原批次 58 / 4 / 2 不变；真批次：配对、取小、合并、拦截 | `tests` | ✅ 测试 26/26；浏览器 3 趟：需复核 2、拦截 1，合并 1 |
| P40 | 复核卡原图 + 字段框；改值必选原因；写入磅单信息明细 + 回读回执 | `tests` + 浏览器 | ✅ 写回后回执「回读核对逐项一致」，净重 33.04 |
| P41 | tms.html：磅单信息明细核对 / 退回；应付账单导入 / 生成 / 发送；承运商确认 / 驳回 | 浏览器逐步点 | ✅ 本轮浏览器：写入人看到「待他人核对」，单证岗点「有出入」后回单员看板收到通知，这一趟回到待处理并可再写回。账单导入到承运商确认由测试覆盖，本轮重置后未再点一遍 |
| P42 | 对账：读甲方 Excel → 重算 → 三方比对 → 差异处理 → 复核 → 导入文件 + 结算材料 → 读回账单状态 | `tests`：差异计数 18 / 17 / 3 / 3 / 29 | ✅ 测试计数与账单流转；本轮浏览器未重走对账全路径 |
| P43 | 对话层：大模型意图 + 条件 + 追问回答；数字守卫；失败退回规则；用量真实 | `tests`（规则路径）+ 浏览器真对话 | ✅ 打字「群里刚把这两天的磅单导出来了，帮我录进系统」用量 443 tok；问数 428 tok。测试环境关大模型走规则 |
| P44 | 欢迎页去样例芯片，改能办事说明 + 上传 | 浏览器 | ✅ 欢迎页无样例句子，有说明、传单据、收件夹张数 |
| P45 | 对照 A–L（含 L12–L15）核对；台账对账；独立监督 | 清单文末；监督票 | ✅ PASS-conditional，指纹 adf3121c943f7803。K1 再写回后的待再核对只由测试覆盖；K2 司机上传与对账全路径本轮浏览器未重走，台账 ⚠️ 保留；K4 未上线，运输系统是模拟页 |

## v0.20 体验修正（US-P0-20 · POC-37–42 · 设计第 12 节）

| ID | 任务 | 验证方式 | 状态 |
|---|---|---|---|
| P46 | 需求 v0.20、设计第 12 节、本清单、Plan、放行票；台账 A24–A29 / L16–L21 入账 | 文档 diff；放行票 v0.20 | ☑ |
| P47 | 过程记录：`common.step` + 单据 / 对账 / 测算 / 问数 / 货源 / 政策 / 档案 / 派车写实际步骤；大模型 `why`；规则命中词 | `tests`：两批数据过程不同、含批次号与计数；浏览器展开 | ☑ |
| P48 | 看板固定报告按模块合并、日周月切换 | 浏览器 | ☑ |
| P49 | 明细同宽、列宽一致、空分档写「没有」 | 浏览器截图 | ☑ |
| P50 | 手动补录：`doc_fixes`、读批次覆盖、复核卡红格输入、确认卡、重新机审；毛皮净不平拒收 | `tests` + 浏览器 | ☑ |
| P51 | 对账差异「看源数据」：对账表行号、台账行号与原值、重算代入、系统值；差异计数不变 | `tests` + 浏览器 | ☑ |
| P52 | 长卡不倾斜、节流、不重复绑定、表格去磨砂 | 浏览器展开 37 行滚动 | ☑ |
| P53 | 对照 A–L 核对；台账对账；独立监督 | 清单文末；监督票 | ☑ 监督 PASS-conditional 1fe437cb |
| P54 | 需求 v0.21、设计第 13 节、本清单、Plan、放行票；台账 A30–A31 / L22–L23 入账 | 文档 diff；放行票 v0.21 | ☑ |
| P55 | 测算参数覆盖：`BASE_PARAMS`、锁内覆盖与恢复、空返日趟数覆盖；默认黄金数不变 | `tests`：改电耗 / 里程数字变；恢复后黄金数 | ☑ |
| P56 | 公式代入读当轮值、出处标「已改」；结论下方列改过的参数；取条件步骤写改动 | `tests` + 浏览器下钻 | ☑ |
| P57 | 右侧栏分组、原表值提示、已改标记、恢复原表值 | 浏览器 | ☑ |
| P58 | 语料库 `corpus.py`、`/api/corpus`、`ask.html`、侧栏入口、欢迎页一句话指路、点说法只填输入框 | 浏览器 | ☑ |
| P59 | 语料逐句路由回归 | `tests`：每句落到标的意图 | ☑ |
| P60 | 对照 A–L 核对；台账对账；独立监督 | 清单文末；监督票 | ☑ 监督 PASS-conditional 2b2f45c0 |
| P61 | 需求 v0.22、设计第 14 节、本清单、Plan、放行票；台账 A32 / L24 入账 | 文档 diff；放行票 v0.22 | ☑ |
| P62 | `calc.py` 固定成本 10 项 + 回程吨工资覆盖与恢复；`formula.py` 固定成本行读当轮值、出处标改过 | `tests`：改车价 / 保险 / 回程吨工资数字变且 trace 全 ok；恢复后黄金数；引擎常数事后恢复 | ☑ |
| P63 | 右侧栏第四组「固定成本」+ 不可改说明 | 浏览器 | ☑ |
| P64 | 对照 A–L 核对；台账对账；独立监督 | 清单文末；监督票 | ☑ 监督 PASS-conditional 4c9b8642 |
| P65 | 需求 v0.23、设计第 15 节、本清单、Plan、放行票；台账 A33–A36 / L25 入账；Handbook 第 18–20、23 章摘录补进摘录文件 | 文档 diff；放行票 v0.23 |☑ |
| P66 | `obs.py`：维度目录 16 项（带出处与数据来源）、对象归属、状态规则、指标计算、优化方向规则 | `tests`：维度 16 项每项有出处链接；状态只取 ok/gap/none/na；样本 < 5 标不足 |☑ |
| P67 | 回归评测：`run_tests.py --json`、`TEST_MAP` 覆盖全部用例、子进程跑、存 `obs_runs`；规则语料路由；大模型语料路由（手动） | `tests` + 浏览器：结果与命令行一致；业务库轮次数不变 |☑ |
| P68 | 定时任务 `eval` 每日 07:10 + 启动补跑 | 浏览器 / 接口：任务列表与上次运行 |☑ |
| P69 | Badcase 标注与撤销；改动建议弹窗；管理员同意才生成改动包、驳回须理由；审计 | `tests`：开发评测岗同意被拒；同意后文件存在；驳回无理由被拒 |☑ |
| P70 | 隔离与权限：`obs.html` 独立、无互链；业务岗进不去；业务登录页无开发评测岗 | `tests` + 搜源码互链 |☑ |
| P71 | 页面：对象切换、大盘、维度覆盖矩阵、轨迹与 Badcase、优化方向、评测记录 | 浏览器逐页 |☑ |
| P72 | 对照 A–L 核对；台账对账；独立监督 | 清单文末；监督票 | ☑ 监督 PASS-conditional f62f7526（条件 C1–C7 待 v0.24） |

## v0.24 车货匹配（US-P0-24 · POC-57–66 · 设计第 16 节）

| ID | 任务 | 验证方式 | 状态 |
|---|---|---|---|
| P73 | A07 一手源 v2.0（需求、EARS、设计、接口、任务、用例）；平台需求 v0.24、设计第 16 节、本清单、Plan、放行票；台账 A37 / L26 入账 | 文档 diff；放行票 v0.24 | ☑ |
| P74 | `engine/a03.py` 共享入口 + `calc.py` 改导入；`engine/match_rules.py` 纯算法 | `tests`：测算 / 问数黄金数不变；五种走法与引擎直调一致 | ☑ |
| P75 | `carriers` / `tms_delegations` 表；`seed_match()` 幂等；`yy` 运营负责人-测试；`sc` 加权限 | `tests`：单据 58 / 4 / 2、对账计数不变；重启已有库补齐 | ☑ |
| P76 | `modules/match.py`：取条件、追问、六环、快照、6 个下钻 | `tests` `t_match` / `t_match_parse` + 浏览器 | ☑ |
| P77 | 委派草稿 → 审批 → 幂等执行 → 读回核对；`/api/tms/orders` | `tests` `t_match_delegate` + 浏览器 | ☑ |
| P78 | 编排器 / 大模型工具 / 语料 6 句 / 观测对象 / 名称映射 | `tests` `t_corpus` / `t_perm` / `t_obs` | ☑ |
| P79 | 界面：`poc-shell.js`、`app.html`、`index.html`、`app.js`、`admin.html`、`tms.html` | 浏览器逐页 | ☑ |
| P80 | 对照 A–L 核对；台账对账；独立监督 | 清单文末；监督票 | ☑ 监督 PASS-conditional 51a34896e33ab669 |
| P81 | A07 一手源 v3.0（需求 MATCH-016–028、设计 §2 / §5.7–5.10、任务 M9–M15、用例 C1 / C6–C9 / Q7）；平台需求 v0.25（US-P0-25 · POC-67–74）、设计第 17 节（DD-POC-73–81）、本清单、Plan v0.25；归档 A07 v2.0 | 文档 diff；不需要 HTML 放行票（不改界面文件） || ✅ |
| P82 | `fleet_roster` 表；`seed_match()` 幂等补 55 台（5 已建档 + 50 待收集）+ 自营 `fleet_n=55`；不向 `vehicles` 插空档车 | 重建库与已有库启动 `fleet_roster` 55；单据 58 / 4 / 2、对账 18 / 17 / 3 / 3 / 29、派车 14 → 11 与黄金数不变 || ✅ `fleet_roster` 55 / collected 5；`t_match` 通过 |
| P83 | `engine/match_rules.py`：`funnel`、`score_vehicles`、`unit_economics`、`return_increment` | 回归：漏斗 55→5→5→4→3→3→3；评分缺距离重新归一；单吨 7.94、回程增量 749.81 与手算一致 || ✅ 回归通过（漏斗 55→5→5→4→3→3→3；单吨 7.94；回程增量 749.81） |
| P84 | `modules/match.py`：读 `fleet_roster`、结论 / 链条写 55 台进度、`capacity` 下钻加台账进度 / 漏斗 / 评分 / 55 台逐台、`walks` 加回程增量、`income` 加单吨口径、未接入项写明 | 回归 `t_match`；浏览器点开 4 个下钻 || ✅ 回归 `t_match` 通过；浏览器点开 ②③④ 下钻 |
| P85 | 回归更新：`t_match` 断言 55 台 / 漏斗 / 评分 / 单吨 / 增量；`t_match_parse`、`t_match_delegate` 保持通过 | `python3 tests/run_tests.py` 全通过 || ✅ 车货匹配 3 项全过；全量 27/36（其余 9 项因 macOS 权限读不到桌面原图与对账表） |
| P86 | 未接入项与阶段边界检查：无编造空驶公里 / ETA；无「最终成交价」；不宣称全局优化 / 历史回放已实现 | grep 结果与结果包检查 || ✅ 未见编造距离 / ETA / 成交价 / 已实现声明 |
| P87 | README 与台账更新（A37 / L26 补 v0.25；若桌面目录可写则更新总台账；不可写时在交付说明里列明未决项） | 文件 diff || ✅ README 与 L27 已更新；桌面总台账 USER-REQUIREMENTS.md 已补记 A38 / A39 与 12-26 校对记录 |
| P88 | 浏览器验收：结论 55 台进度、漏斗、评分、单吨、回程增量、既有六环与委派不回归 | 浏览器截图 / 步骤记录 || ✅ 浏览器逐项核对（v0.25 校对结论） |
| P89 | 独立监督（PASS / PASS-conditional / FAIL） | 监督票；`supervise-check-pass.py` exit 0 才可称可交差 || ☑ 监督 PASS-conditional e80d0080073848c2（12-26 17:05 签票，`supervise-check-pass.py` exit 0；收尾条件已办） |

**不在本期**：真 TMS API、真企业微信、小程序两面、部署演示服务器；企业微信 / 短信推送；采集商用授权；把 8787 的平果线口径搬进 POC。
| P90 | 需求 v0.26（US-P0-26 · POC-75–84）、设计第 18 节（DD-POC-82–90）、本清单 P90–P99、Plan v0.26、放行票；台账入账 | 文档 diff；放行票 v0.26 | ☑ |
| P91 | C1：`handbook-excerpts-2026-12-24.md` 补 3 条原文（19.3 / 19.4「耗时或 Tokens 偏高」/ 23.5）；`obs.py` 开头说明与事实一致 | `tests`：obs 引用的每条引文原句都能在摘录文件找到 | ☑ |
| P92 | C5 + C4：`obs.DIMS` 16 → 25 项（R5、R6、P4、C3、G4、G5、L5、L6、L7）；`cell()` 加 9 个新维度规则（P4 用 `t_chat`；C3 人工介入率 > 30% 为缺口；L6 与上一次完整回归逐条对比；其余 6 项 none）；L1 / L2 / L3 标 `structural` 且 why 以「流程未建（结构性缺口）」开头 | `tests`：25 项均带出处；矩阵 25 × 10；6 个新维度为 none；L1–L3 structural；L6 对比上次回归 | ☑ |
| P93 | C2：`findings('entry')` 加 go/no-go 签核人条目；L2 维度 standard / source / why / cites 补 FDE 第四阶段 11 | `tests`：entry 优化方向含 go-only 条目；L2 引用含 FDE 第四阶段 11 | ☑ |
| P94 | C3：G1 / L1 / L2 / L3 挂上 §14.2.3 / §22.3 / §21.3.4 / 23.4 引文；设计第 15 节改 `/api/obs/users`、用例数 36、维度数指第 18 节 | `tests`：四处引用含对应章节；设计第 15 节 grep | ☑ |
| P95 | C6：`app.obs_route` 校验 `agent ∈ obs.AK`，不在则抛 Denied（403「没有这个评测对象」） | `tests`：`/api/obs/findings?agent=nope` 抛 Denied；`/api/obs/overview?agent=nope` 同 | ☑ |
| P96 | C4 / C3：`obs.js` 维度数 / 对象数从接口读（不写死 16 / 9）；维度行与详情显示「流程未建」标签；覆盖页图例补说明；`obs.css` 加 `.tag.struct`；`obs.html` 不改结构 | 浏览器：大盘写「25 个维度」；覆盖页副标题「25 个维度 × 10 个评测对象」；L1–L3 带标记 | ☑ |
| P97 | `tests/run_tests.py` 的 `t_obs` 按 v0.26 更新（25 项、25×10、新维度状态、structural、go/no-go、引文挂接、非法对象 403、摘录可查），另补 `t_obs_v026` 规则断言 | `python3 tests/run_tests.py` 全过 | ☑ |
| P98 | README v0.26 节；`ui-user-requirements.md` 加 L28 与 v0.26 校对结论；桌面总台账 A33–A39 / L25 对账与 v0.26 校对记录；US-P0-26 验收勾选 | 文档 diff；`check_ledger.py` 0 ERROR | ☑ |
| P99 | 独立监督（另起交卷包与 pending / pass 票） | `supervise-check-pass.py` exit 0 | ☑（PASS-conditional `ab4654cf6ab02925`；收尾条件 C-a / C-b / C-c 已办） |

## v0.27 对账电子凭证 · 维保一期边界 · 经营问数（US-P0-27 · POC-85–98 · 设计第 19 节）

| ID | 任务 | 验证方式 | 状态 |
|---|---|---|---|
| P100 | 三智能体一手源：A05 RECON-017–023（设计/任务/用例）、A11 VEH-009–013（设计/任务/用例）、A13 V2.0（需求/EARS/设计/API/任务/用例/README）；平台需求 v0.27（US-P0-27 · POC-85–98）、设计第 19 节（DD-POC-91–101）、本清单、Plan v0.27、放行票 | 文档 diff；放行票 v0.27 | ☑ |
| P101 | `db.py` 建表 `recon_vouchers` / `voucher_log`；`modules/recon_voucher.py` 幂等初始化（模拟司机确认 / 附件 / 群截图 / 缺失）、覆盖统计、校验就绪、指纹、日志与审计 | `tests`：本期 64 个结算行全部有凭证记录（退补证 3 行不进本期门禁）；覆盖/待转/缺失统计和一致；重复初始化幂等 | ☑ |
| P102 | 对账凭证动作：`recon.voucher_sync`、`recon.voucher_convert`、`recon.voucher_form` / `recon.voucher_upload`、`recon.voucher_void`、`recon.vouchers` 下钻；`writes.KIND_PERM['recon.voucher']='recon.review'` | `tests`：待转→确认后生效；缺失补登记后生效；指纹重复拒；作废保留记录与理由；审计可查 | ☑ |
| P103 | 凭证卡口接入 `recon_real`：`overview` / `act_review_draft` 未就绪不提供锁定与导出动作；`exec_lock` / `exec_bill_file` 再次校验并拒；锁定人不得为凭证补录 / 转凭证人；`act_vouchers` 覆盖下钻 | `tests`：未补齐时动作缺失 / 直接调用被拒；补齐后锁定与导出成功；SoD 拦截 | ☑ |
| P104 | 导出附「电子凭证清单」：`exec_bill_file` 生成的导入 xlsx 加工作表（凭证号、发货编号、车牌、来源、状态、附件索引、确认人、确认时间），行数 = 本期结算行数（退补证 3 行不进本期，实为 64 行）；结算材料附说明 | `tests`：读回 xlsx 含清单页且 64 行、状态全部已生效、含群截图转凭证来源；列名齐全；`t_real_bill` 更新通过 | ☑ |
| P105 | `db.py` 建表 `maint_data_items` / `maint_records` / `walkaround_checks`；`seed.py` 幂等补 5 类数据到位（待下月提供）、5 条演练样例、4 条绕车检查；`modules/maint.py` 事实校验（缺项/里程倒退/日期异常/疑似重复）与初标辅助 | `tests`：到位 0/5；样例命中异常；无「合理/不合理/真伪」判断词；绕车初标不改安全结论 | ☑ |
| P106 | 维保动作与路由：`maint.record_form`/`maint.record_save`（确认卡 `maint.record`）、`maint.walkaround_label`（确认卡 `maint.walkaround`）、`maint.readiness/records/walkaround/boundary` 下钻；`vehicle` 意图按维保关键词路由 `maint.overview` | `tests`：登记缺项记录 + 确认后写入并留痕；初标确认后更新且仍写「辅助初标，待人工确认」；维保问句走 maint、档案问句仍走 vehicle | ☑ |
| P107 | `modules/query.py`：指标注册表 11 项；可算指标 Q-REC-01 / Q-DOC-01 / Q-FLT-01 / Q-OPS-01 / Q-MNT-01 / Q-META-01；可研四组合仍转 `calc.query_env`；拒答 Q-FIN-01 / Q-UNIT-01 / Q-OPS-02 + 待核清单；`query.metric` 下钻；`status` 标 truth_type / source / data_time / refused | `tests`：四组合黄金数不变；各指标与来源模块现算一致；模拟 TMS 明标；拒答无编造数字且含待核清单；下钻含公式代入 | ☑ |
| P108 | 编排 / 权限 / 审计 / 语料 / LLM 描述 / 观测映射：`INTENTS['query']` 新词不抢 calc/doc/vehicle/recon；`ACT_PERM['query.metric']='query'`；`audit` 记问数与拒答；`corpus.AGENTS` 补三模块新说法；`llm.TOOLS` 描述更新；`obs.TEST_MAP` 映射三条新回归 | `tests`：`t_corpus` 逐句命中；越权调 `query.metric` 被拒；`obs.TEST_MAP` 覆盖全用例；`t_obs` 通过 | ☑ |
| P109 | 回归更新与新增：更新 `t_real_bill` 先补齐凭证再锁定 / 导出；新增 `t_recon_voucher`、`t_maint`、`t_query_metrics`；修 `obs.py` 的 `KeyError: 'err'` | `python3 tests/run_tests.py` 全过（原 36 + 新 3 = 39） | ☑ |
| P110 | 既有黄金数 / 计数不漂检查：单据 58 / 4 / 2、对账样例 18 / 17 / 3 / 3 / 29、派车 14 → 11、车货匹配 1737 / 8263 / 170.25 / 39959.87、可研四组合 27.59 / 53.85 / 25.75 / 33.54、保本价 74.90 / 49.25 / 22.35、A03 引擎未改 | 回归断言 + git diff 确认 `engine/` 未改（除新增无） | ☑ |
| P111 | 浏览器验收：对账问「宏润荔玉路这期的账帮我对一下」看电子凭证覆盖 / 待处理 / 下钻；转凭证或补登记后看锁定；维保问「维保数据到了吗」「绕车检查情况」看边界与初标；经营问数问「指标口径 / 车队建档进度 / 本期对账怎么样 / 自有车队最近运行 / 本月车队毛利多少」看结论、下钻与拒答；DOM 无「出错了」、表格无横向溢出 | 浏览器步骤记录 + 截图 | ☑ 127.0.0.1:8790 登录单证岗；看经营问数「能看什么」结果无「出错了」、表格无横向溢出（截图 page-2026-12-26T09-23-10-859Z.png）；同日接口冒烟 9 条问句（含对账 / 凭证 / 维保 / 绕车 / 拒答）；全量回归 39/39 |
| P112 | 文档与台账：README v0.27；`ui-user-requirements.md` 加 L30–L31 与 v0.27 校对结论；项目根总台账 `USER-REQUIREMENTS.md` 补 A40–A42 与校对记录；handbook 无需改 | 文件 diff；`check_ledger.py` 共 61 条 ERROR 0 WARN 0 | ☑ |
| P113 | 独立监督交卷包 v0.27、pending / pass 票、`supervise-check-pass.py` exit 0 | 监督票 | ⚠️ v0.27 监督已签 PASS-conditional（fp 943397087f0ba224，条件 C1–C5 已修，C6 并行 v0.28 协调）；当前全局闸门被并行 v0.28 的待审票（fp a3cf9c5a3fbb3cb7）阻断，按规则不宣称全局可交差 |

## v0.28 欢迎页按智能体模块分列（US-P0-28 · POC-99–100 · 设计第 20 节）

| ID | 任务 | 验证方式 | 状态 |
|---|---|---|---|
| P114 | 需求 v0.28（US-P0-28 · POC-99–100）、设计第 20 节（DD-POC-102–103）、本清单、Plan v0.28、放行票 | 文档 diff；放行票 v0.28 | ☑ |
| P115 | `web/app.js`：欢迎页 `CAPS` 为 8 张卡（单据录入含开单派车、对账报账、车辆档案、经营测算、经营问数、车货匹配、货源发现、政策监测）；v0.28-r2：开单派车并回「单据录入」卡说明，不单列 | 浏览器重载欢迎页：8 张卡全部显示，标题无「·」合并 | ☑ |
| P116 | `server/orchestrator.py`：`CAPS` 同步为 8 项、顺序一致；`dispatch` 意图、路由、权限、结果包不改 | 接口「你能做什么」返回 8 项清单；「开单群这批车帮我派一下」仍进派车；`t_chat` 通过 | ☑ |
| P117 | 回归与台账：`tests/run_tests.py` 复跑 39/39 全过；`ui-user-requirements.md` 加 L32 与 v0.28 校对结论；总台账入账；独立监督 | 测试输出；文件 diff；监督票 | ☑ 监督 PASS-conditional a3cf9c5a3fbb3cb7；v0.28-r2 另签票 |
| P118 | 需求 v0.29（US-P0-29 · POC-101–105）、设计第 21 节（DD-POC-104–108）、A07 v3.1 文档、本清单、Plan v0.29 | 文档 diff；v3.0 归档 `70-archive/2026-12-26-a07-v3.0/` | ☑ |
| P119 | `db.py`：`fleet_roster` 扩 `model / driver / cap_t / license_exp / transport_exp / source` 并 `_migrate()` 自动补列；`seed.py`：50 台演示假数据固定分布重灌，5 台原表抄明细；不向 `vehicles` 插 50 台 | 回归：新建库与升级旧库均 55 行；车辆档案 / 派车计数不变 | ☑ |
| P120 | `engine/match_rules.py`：`funnel` 第 1 层写原表 / 演示假数据 / 待收集；`score_vehicles` 输出 `source`；`modules/match.py`：`_own_fleet` 读台账明细并判车型 / 载重 / 在途 / 证照，`compute` 返回 `real / mock / pending` | `t_match`：可用 8、漏斗 55 → 49 → 43 → 34 → 8 → 8 → 8、评分 3×100 / 5×73.3 | ☑ |
| P121 | `modules/match.py`：结论 / 链条 / 台账进度 / 漏斗 / 评分 / 逐台（新增来源列）/ 依据与明细写演示假数据与替换说明，车牌带（假）；`modules/query.py`：Q-FLT-01 分原表 / 演示假数据 / 待收集（55 / 5 / 50 / 0 / 可用 14） | `t_match`、`t_query_metrics` | ☑ |
| P122 | 回归更新：`t_match` / `t_match_parse` / `t_query_metrics` 期望值随演示假数据重算（4632 / 5368 / 36780.98 / 25807.00 / 62587.98）；原表走法与其他计数不变 | `python3 tests/run_tests.py` 全过 | ☑ |
| P123 | 浏览器验收（**系统管理员管理岗**）：登录系统管理员问匹配、看 4 卡与三下钻截图，确认无「出错了」、表格无横向溢出、演示假数据标注可见；同时核对经营岗一致 | 截图存 `platform-poc/screenshots/v0.29/`；DOM 检查 | ☑ |
| P124 | 文档与台账：`README.md` v0.29；`ui-user-requirements.md` 加 L28 与 v0.29 校对结论；项目根 `USER-REQUIREMENTS.md` 入账；独立监督交卷包 v0.29 + pass 票 + `supervise-check-pass.py` exit 0 | 文件 diff；监督票 | ☐ |

## v0.30 车辆档案管理与车辆运行与维保分列（US-P0-30 · POC-106–107 · 设计第 22 节）

| ID | 任务 | 验证方式 | 状态 |
|---|---|---|---|
| P125 | 需求 v0.30（US-P0-30 · POC-106–107）、A10 / A11 需求设计任务用例（A11 §4.6.2 · VEH-014 · T3-14 · VEH-T16）、设计第 22 节（DD-POC-109–110）、Plan v0.30、放行票 | 文档 diff；SRS 重建；放行票 v0.30 | ☑ |
| P126 | `web/app.js` 欢迎页 `CAPS` 9 张卡（车辆档案管理 / 车辆运行与维保（一期 · 维保））；`server/orchestrator.py` `CAPS` 同步 9 项；不改意图 / 路由 / 权限 / 计算 | `node --check`；`t_corpus`；接口「你能做什么」9 项 | ☑ |
| P127 | `server/corpus.py` / `server/llm.py` 车辆文案标明两个智能体名称与一期边界（仅文案）；`tests/run_tests.py` 断言 9 项含两名称；全量回归 | `python3 tests/run_tests.py` 全过（39/39） | ☑ |
| P128 | 重启 8790 浏览器 / 接口核验 9 张卡与「你能做什么」；`README.md` 补 v0.30；`ui-user-requirements.md` L30 / L33 与 v0.30 校对结论；`USER-REQUIREMENTS.md` A44 与校对记录；独立监督交卷包 v0.30 | 浏览器截图 / 接口输出；文件 diff；监督票 | ☑ 监督 PASS-conditional 528348007f513b10（条件 P128 勾选已办） |

## v0.31 地图泛化线路 · 经营问数全量拟真 · 公开源全覆盖 · 公网发布（US-P0-31 · POC-108–114）

| ID | 任务 | 验证方式 | 状态 |
|---|---|---|---|
| P129 | 需求 v0.31（US-P0-31 · POC-108–114）、设计第 23 节（DD-POC-111–117）、本清单、Plan v0.31、放行票 | 文档 diff；放行票 v0.31 | ☑ |
| P130 | `server/adapters/amap.py`：高德 Web API（地理编码 + 货车路径 v4/truck，回退 v3/driving）+ OSRM 开放路网回退 + 内置华南节点路网估算；`map_routes` 缓存表；`AMAP_KEY` 从环境 / `.env` 读取 | 单测：内置节点 海港市→都安 / 临海市港→百山市 / 海港市→龙城市 / 新宁市→龙城市 返回 km / toll / duration / source；断网/无 key 不报错 | ☑ |
| P131 | `modules/calc.py`：任意起终点解析、动态线路登记与恢复、`missing` 支持输入起终点、`conditions` 增加自定义起点 / 终点字段与选项、结果与展开标地图来源；原表 lane1 / lane2 与黄金数不变 | `t_calc` 原断言；新增 `t_calc_route`：临海市港→百山市 / 新宁市→龙城市 出保本价、快照可下钻、改线重算、条件栏含 lane_from / lane_to | ☑ |
| P132 | `modules/match.py`：任意起终点解析、动态线路登记、同货类承运商代理、无历史在手订单、补能按地图里程，展开注明代理口径；原表 lane1 / lane2 六环数字不变 | `t_match` 原断言；新增 `t_match_route`：临海市港→百山市 1 万吨、海港市→龙城市 2 万吨出承载 / 缺口 / 走法 / 承运商 / 补能 | ☑ |
| P133 | `server/simdata.py` + `db.py` 建表 `sim_vehicle_month` + `seed.py` 强制 / 增量补种：55 台车 2026-12-01 至 12-24 月度模拟经营账，所有合计 = 分项之和，确定性可复现 | 单测：55 行、收入−成本=毛利、Σ分项=总成本、两条线路都有车、存在正负毛利、出勤率/空驶率/百公里能耗可复算 | ☑ |
| P134 | `modules/query.py`：METRICS 中 Q-FIN-01 / Q-UNIT-01 / Q-OPS-02 改为模拟测算可答；新增 `_sim_summary`、`_fin_envelope`、`_unit_envelope`、`_ops2_envelope`；`pick_metric` 支持车牌 / 线路 / 成本 / 毛利 / 出勤 / 空驶 / 能耗 / 维保 / 结算 / 应收问句；注册表 / 元信息 / 拒答清单文案同步；可研四组合不变 | 更新 `t_query_metrics`：原拒答断言改为模拟测算可答断言 + 保留未注册拒答断言；新增单车 / 线路 / 出勤 / 空驶 / 百公里能耗 / 维保成本 / 结算率 / 应收问句 | ☑ |
| P135 | `adapters/public_sources.py` + `fixtures/lead_source.json`：补齐调研全部网站（政府厅局 / 交易平台 / 国企 / 园区 / 物流行业）到来源表与白名单；新增通用解析；采集逐源记录状态，需授权来源单列登记不抓取；`market.act_scope` 显示全部来源与接入方式 | 单测：来源数 ≥ 25、覆盖调研 16 类；离线注入 fetch 验证各解析器出条目；真实采集一次记录每源状态（正常 / 失败 / 被拦截 / 需授权） | ☑ |
| P136 | 文档与台账：`README.md` v0.31；`ui-user-requirements.md` 加 L34–L37 与 v0.31 校对结论；`USER-REQUIREMENTS.md` A45–A47 与校对记录；`process` 部署脚本；全量回归通过 | 文件 diff；`python3 tests/run_tests.py` 全过 | ☑ |
| P137 | 版本管理：logistics 仓库提交并打标签 `platform-poc-v0.31`；根仓库提交（台账 / 规则等） | `git log` / `git tag` | ☑ |
| P138 | 公网部署：同步 `platform-poc` + A03 assets 到 `<演示服务器>`，systemd 8791 + nginx 公网入口（Basic Auth），实测登录 / 问线路 / 问数 / 货源政策；独立监督交卷包 v0.31 与 pass 票 | 已部署并核服务器本机 `/api/ask`、nginx 临时鉴权 200、公网未带凭据 401；监督 PASS-conditional（878669c8741fa39b）；公网根入口带演示账号密码登录已在 v0.32 核验 HTTP 200 | ☑（v0.32 根入口登录补核） |

## v0.32 公网统一入口 · 真地图全岗位场景 · 模糊语料库（US-P0-32 · POC-115–120）

| ID | 任务 | 验证方式 | 状态 |
|---|---|---|---|
| P139 | 需求 v0.32（US-P0-32 · POC-115–120）、设计 DD-POC-118–121、本清单、Plan v0.32、放行票 | 文档 diff；放行票 v0.32 | ☑ |
| P140 | 公网整理：Nginx 8081 `location /` 反代 8791，移除 `/poc/` 与旧静态站点（归档 `<归档目录>/`），htpasswd 只保留演示账号；更新 `deploy-platform-poc.sh` 为根入口直传、旧版本信息留存、不再新增子路径 | 浏览器 / curl：未鉴权 401、演示账号 200、根页面 200；脚本 dry 检查 | ☑ |
| P141 | `amap.py` 真地图修复：华南边境 / 县市 / 周边节点；长地名优先；OSRM HTTP 回退；联网跳过内置估算缓存；货类尾词扩展 | 联网单测：临海市港→百山市、凭祥→新宁市、临港市→广州 返回开放路网(OSRM)；「临海市港发百山市」解析正确 | ☑ |
| P142 | 模块容错与口语：`calc.py` / `match.py` 同点与未识别提示、货类白名单、煤归一；`match_rules.py` 动态回程标签；`doc.py` 默认样本 + 未匹配提示；`query.py` 排行句；`vehicle.py` 单车档案与双台账；`orchestrator.py` / `seed.py` 监测范围 / 关注词 / 政策关联 | `t_v032_scenarios` + 全量回归；`tests/scenarios_v032.py` 归档 10 岗位 79 场景，离线与 `LIVE=1` 联网各跑一次 0 失败 | ☑ |
| P143 | `server/corpus.py` 扩到 187 句；`tests/run_tests.py` 加 `t_v032_scenarios` | 语料全量分类 bad 0；`python3 tests/run_tests.py` 全过（43/43） | ☑ |
| P144 | 文档与台账：`README.md` v0.32；`USER-REQUIREMENTS.md` A49–A50 对账；版本提交并打标签 `platform-poc-v0.32`；公网替换部署；交卷包独立监督签票 | 文件 diff；公网验证（根入口 200、`/poc/` 404、`VERSION.txt=v0.32`、实时问答开放路网(OSRM)）；独立监督 PASS-conditional（指纹 7fe4202476481421，条件 I1–I3 已办） | ☑ |


## v0.33 公开信息源手动维护 · 关注板块与业务 · ChatGPT 头脑风暴 · Badcase 观测闭环（US-P0-33 · POC-122–127）

| ID | 任务 | 验证方式 | 状态 |
|---|---|---|---|
| P145 | 需求 v0.33（US-P0-33 · POC-122–127）、设计 DD-POC-122–127、本清单、Plan v0.33 | 文档 diff | ☑ |
| P146 | `public_sources.py` 动态源清单 + 额外域名只读白名单 + 11 个行业 / 招采 / 指数 / 协会源（47 源：45 自动 + 2 授权）；`market.py` 信息源新增 / 修改 / 停用 / 删除（确认草稿 `lead.source`）、`active_sources()`、`seed._sync_scope` 保留用户增删改 | `t_v033_sources`：确认前不写入；新增域名进入采集请求并成功解析；改内置链接后用新链接；删除不被启动同步加回；本机地址拒绝；授权域名自动只登记 | ☑ |
| P147 | 关注板块 8 项 / 关注业务 12 项：默认值、`_scope_extra` 映射到商机筛选词与政策标题筛选词、监测范围表单与回显 | `t_v033_sources` 断言保存后板块 / 业务进入 `_lead_words()` 与 `_policy_extra()`；监测范围表单含 sectors / business 字段 | ☑ |
| P148 | 经营问数 ChatGPT 头脑风暴：`planner-bridge` 请求与结果归档 `.planner/`；摘要并入 `经营问数智能体头脑风暴_2026-12-26.md`；核对 Claude Code 登录状态 | ChatGPT 网页桥实测退出码 0、结果 24KB；`claude auth status` 记录 `loggedIn=false` | ☑ |
| P149 | Badcase 观测闭环：归档 v0.31 真实坏答 14 条为 `tests/fixtures/obs_badcase_v031.json`；脚本补录演示库 `obs_marks`、当前代码 14/14 验证、观测平台回归 44/44、管理员同意本轮 7 个改动包（连同 12-24 旧包共 8 个） | `python3 tests/record_obs_badcases_v033.py`：Badcase 14、验证 14/14、回归 44/44、改动包 OP 生成 | ☑ |
| P150 | README / 台账 / 界面分账 v0.33 文档；提交并打标签 `platform-poc-v0.33`；公网替换部署并远程补录 Badcase；独立监督交卷包 v0.33 与 pass 票 | 文件 diff；公网根入口 200、`/poc/` 404、`VERSION.txt=v0.33`、监测范围 47 源；`supervise-check-pass.py` exit 0 | ☑ |

## v0.34 信息源 AI 接入助手 · 公众号与 RSS · 定时观测 · 方法论规则（US-P0-34 · POC-128–132）

| ID | 任务 | 验证方式 | 状态 |
|---|---|---|---|
| P151 | `public_sources.probe_url` + RSS/Atom 解析 + 6 个微信公众号源（公开源 53：45 自动 + 8 授权） | `t_v034_source_auto` 探测函数断言（feed/html/blocked/wechat/unreachable/内网拒绝）；RSS 解析断言 | ☑ |
| P152 | `market.act_source_auto` / `lead.source_pick` 与监测范围页 AI 接入表单；模糊匹配 / 候选 / 反问 / 试抓草稿 | `t_v034_source_auto` 10 步流程全部断言 | ☑ |
| P153 | 定时观测加密：`scheduler` 每日 07:10 / 19:10；obs L4 文案 | `scheduler._due` 单测覆盖俩时段（在 `t_v034_source_auto` 或手工验证） | ☑ |
| P154 | 规则 4 条写入 `.cursor/rules/`；台账 / 需求 / 设计 / 任务 / Plan / README 同步 | 文件 diff | ☑ |
| P155 | 回归 `tests/run_tests.py` 45/45；打标签 `platform-poc-v0.34`；公网替换部署；独立监督交卷 | 回归输出；公网 VERSION 与问句实测；supervise pass | ☑ |

## v0.35 货源信息源聚焦具体公司 / 项目（US-P0-35 · POC-133–139）

| ID | 任务 | 验证方式 | 状态 |
|---|---|---|---|
| P156 | `public_sources.FOCUS_PRESETS`（FT1–FT7）+ `FOCUS_CHANNEL_GUIDE` + `AUTH_HINT_HOSTS`；`seed` 同步 focus；`probe_url` 商业平台零请求判 auth | `t_v035_focus_targets` 断言预置清单、渠道解析、天眼查 auth；`t_public_sources` / `t_v034_source_auto` 仍通过 | ☑ |
| P157 | `market` 聚焦动作：`lead.focus_auto/draft/edit/delete` + `exec_focus`；监测范围页聚焦表 / 表单 / 6 类口径；`act_source_auto` 路由聚焦与天眼查说明 | `t_v035_focus_targets` 7 步断言；`t_v034_source_auto` 不回归 | ☑ |
| P158 | 外部头脑风暴（ChatGPT 网页桥）请求 / 原文落盘；采纳摘要写入一手资料；规则补头脑风暴 vs 工程实施边界与 Claude CLI 说明 | `.planner/requests|plans/ask-focused-cargo-sources-20261226*.md`；`external-brainstorm-fresh-context.mdc` diff；台账 A60–A63 | ☑ |
| P159 | 观测平台全量回归与 TEST_MAP 登记；README v0.35；本地提交打标签 `platform-poc-v0.35`；公网固定入口替换发布 | obs 回归 r1=EV-20261226-0004、r2=EV-20261226-0005 均 46/46；git tag；公网 VERSION 实测 | ☑ |
| P160 | 独立监督交卷包 v0.35，按监督意见修订并签 pass 票 | 监督子代理输出 + `supervise-issue-pass.py` | ☐ |
| P161 | 公网业务入口 `index.html` 与观测平台 `obs.html` 互加入口链接；保持分开登录；回归与公网实测 | grep / curl 200；`t_v035_focus_targets` / 全量回归仍 46/46；公网两页含互链 | ☑ |


## v0.36 观测入口隐藏与真观测 · 政策货源定位与配合 · 方法论规则（US-P0-36 · POC-140–146）

| ID | 任务 | 验证方式 | 状态 |
|---|---|---|---|
| P162 | 取消 `web/index.html` 与 `web/obs.html` 的入口互链；清理业务页对观测平台的任何链接/提示 | `t_v036_obs_hidden` 断言业务 web 文件不含 `obs.html` / `/api/obs`，观测文件不含业务页地址；`t_obs` 同步严格隔离断言 | ☑ |
| P163 | 政策/货源配合：`act_lead_card` 关联政策反向派生；`act_policy_card` 加「去货源发现看相关线索」+ `policy.to_lead` 动作；政策概览加「政策只作引导」提示；不改政策计数 / 摘录 / 测算 | `t_v036_policy_lead_guard`：政策计数 1/0/0/1、货源 3/3/2、黄金数 27.59 / 53.85 / 25.75 / 33.54 等不变；政策卡→`policy.to_lead` 返回指引与货源表；商机卡含关联政策（含反向派生用例）；政策不自动改测算 | ☑ |
| P164 | 公网回归可移植：测试夹具 `tests/fixtures/jiafang/`；`POC_JIAFANG` / 自动回落；发布脚本同步 Handbook 摘录；`obs.run_regress` 传 `POC_OFFLINE=1`；无 macOS Vision 时 `ocr.read` 按图 SHA-256 回退预存识别块 `tests/fixtures/ocr_vision/`（未知图仍报错） | 本地回归 48/48；公网发布后触发观测回归并查看 run 详情 48/48（首轮 42/48 已如实记录并修复剩余 6 条） | ☑ |
| P165 | 规则写入：`external-brainstorm-fresh-context.mdc` 补方法论（外部头脑风暴 vs 工程实施、教学式讲解）；新增 `policy-lead-boundary.mdc`；`obs-platform-trigger.mdc` 补观测入口隐藏与公网真观测口径 | 规则 diff；台账 A64–A67 | ☑ |
| P166 | 文档同步：需求 `working-baseline.md` v0.36（US-P0-36）、设计 §27、任务本段、`PLAN-v0.36-20261227.md`、README、界面分账 L25 说明；恢复 `USER-REQUIREMENTS.md` A34/A63 对账并新增 A64–A67 | 文档 diff；sdh-html 放行票 | ☑ |
| P167 | 测试与观测登记：新增两项测试进 `TEST_MAP`；本地全量回归 48/48；观测平台 `obs.run_regress` 48/48 | `python3 tests/run_tests.py`；观测回归 run 详情 | ☑ |
| P168 | 版本管理与公网发布：本地提交打标签 `platform-poc-v0.36` / `v0.36-r2` / `v0.36-r3`；修复发布脚本 `--exclude=/data/` 保留公网运行库；按固定入口发布；公网核验业务页无入口、`/obs.html` 需观测账号、真实业务轮次被观测读到、观测回归 48/48 且历史记录保留；独立监督签票 | git tag；curl / 浏览器核验；公网库观测；`supervise-check-pass.py` exit 0 | ☑ |

## v0.37 三个会议场景示意：应急发单抢单 · 对账单微信司机确认 · 微信群巡检提图（US-P0-37 · POC-147–154）

| ID | 任务 | 验证方式 | 状态 |
|---|---|---|---|
| P169 | 外部头脑风暴（ChatGPT 网页桥，零上下文自包含请求）落盘；核对采纳 / 改造 / 不采纳写摘要进 `会议记录/一手资料/ChatGPT头脑风暴_三场景示意_20261228.md`；SDD：需求 v0.37（US-P0-37 · POC-147–154）、界面分账 L46、设计 §28（DD-POC-147–155）、本清单、`PLAN-v0.37-20261228.md`、放行票 v0.37 | 文档 diff；`.planner/` 文件；放行票 `allow_html_edit=true` || ☑ |
| P170 | 数据层与模块：`db.SCHEMA` 加 `spot_orders` / `spot_offers` / `driver_confirms` / `patrol_photos`；新增 `server/modules/scenes.py`（三场景查询、草稿快照校验、driver/grab / driver/reply 直接落库 + 审计、patrol/extract 幂等提取与初标、executor 注册）；`writes.KIND_PERM` 与 `app.py` 路由 `/api/scenes/*`、`ACTION_TEXT` / `KIND_TEXT` 同步；`seed.seed_scenes()` 幂等种子 | 单测 / 接口调用：overview 结构、确认前不写、权限拒绝、重复动作拒绝、审计记录存在 || ☑ |
| P171 | 巡检 fixture 与示意图片：`server/fixtures/patrol_wechat.json`（4 车 22 张：齐套异常、模糊、缺图、车牌不一致各情形）；`web/assets/patrol/*.svg` 示意图片（标「示意图片 · 演练」）；按 `box` 叠标注 | fixture 自检：22 条、槽位分布、异常 / 模糊 / 缺图 / 车牌不一致计数符合设计 || ☑ |
| P172 | 前端场景页：新增 `web/scenes.html` / `web/scenes.js` / `web/scenes.css`；`web/index.html` 加「场景示意」按钮；`web/poc-shell.js` 侧栏加「场景示意」；三 Tab 全链路交互（发单确认卡、地图示意 + 附近运力、司机手机壳抢单 / 报价、发布方确认成交；对账行发微信确认卡、司机手机壳确认 / 有异议 + 理由必填、凭证详情；群消息 → 提取 → 分组 / 图片初标标注框 → 预警 / 人工确认确认卡）；每页固定边界提示；无外部库、无外网资源、无观测入口 | `node --check`；本机浏览器（8790）逐 Tab 点通并截图；`grep` 业务页无 `obs.html` / `/api/obs` || ☑ |
| P173 | 测试与观测：新增 `t_v037_three_scenes`（覆盖 DD-POC-155 六类断言）并登记 `obs.TEST_MAP`；全量离线回归通过；本机观测平台 `obs.run_regress` 留一条记录 | `POC_LLM=0 POC_OFFLINE=1 python3 tests/run_tests.py`；`/api/obs/runs` 或 run 详情 || ☑ |
| P174 | 评测调优：按三场景走查（浏览器 + 接口）记录真实问题；发现的坏答 / 坏流程归档为观测平台 Badcase（`obs.mark` 归因与期望）并修复后复验；无则如实写明；本轮走查发现「临A60304D 车牌不一致 + 代发仍可确认正常」与装车时间提示不一致两处，已在交付前修复并补测试，属界面走查非问答轮次，未单建线上 Badcase，已在交卷包如实写明 | 走查截图 / 接口输出；Badcase 记录或「本轮未发现」说明 || ☑ |
| P175 | 文档与台账：README v0.37；`ui-user-requirements.md` 加 v0.37 校对结论；`USER-REQUIREMENTS.md` 新增 A71 与 12-28 校对记录；本地 Git 提交打标签 `platform-poc-v0.37`（不改公网） | 文件 diff；git tag；公网未改动核对 || ☑ |
| P176 | 交卷包与独立监督：`.cursor/supervise-pack-POC-v0.37.md`；签 pending 票 → Task 独立监督 → 按意见修订拿 pass 票；`supervise-check-pass.py` exit 0；向用户汇报并等确认后再推公网 | 监督子代理输出；`supervise-check-pass.py`；`/tmp` 外发布记录 | ☐ |
| P177 | 规则：新增 `.cursor/rules/product-grade-delivery-no-placeholder.mdc`（对外交付级去 AI 化 / 去提示化 / 真实可用硬标准 + 禁止词 + 自检命令），并写入 `USER-REQUIREMENTS.md` | 规则文件存在；grep 自检说明 | ☐ |
| P178 | 需求 / 设计 / 任务 / Plan 升版 v0.38（US-P0-38 · POC-155–158；设计 §29 DD-POC-156–159；`PLAN-v0.38-20261228.md`）并签放行票 v0.38 | 文档 diff；放行票 `allow_html_edit=true` v0.38 | ☐ |
| P179 | 业务页与后端去提示化：`web/scenes.html/js/css`、`web/index.html`、`web/poc-shell.js` 清零禁止词并改业务名称（车货调度 / 对账确认 / 车辆巡检）；`server/modules/scenes.py` 草稿 / 司机名 / 兜底期次 / 运力名称 / 预警文案去演练化；`web/assets/patrol/*.svg` 去演练水印；fixture 去演练 note；`server/seed.py` 历史发单 note 去示意 | grep 禁止词 0 命中；`node --check`；本机浏览器走查三 Tab 截图 | ☐ |
| P180 | 评测与交付：新增 `t_v038_delivery_grade` 并登记 `obs.TEST_MAP`；全量离线回归通过；观测回归留记录；README v0.38；台账 A72 与校对记录；本地提交打标（不推公网）；交卷包 v0.38 + pending + Task 独立监督签票 | 测试输出；obs_run；监督票；git log | ☐ |
| P181 | 需求 / 设计 / 任务 / Plan 升版 v0.39（US-P0-39 · POC-159–162；设计 §30 DD-POC-160–163；`PLAN-v0.39-20261228.md`）并签放行票 v0.39 | 文档 diff；放行票 v0.39 | ✅ |
| P182 | 模块归位：拆 `scenes.html` 为 `match.html` / `recon.html` / `vehicle.html`，`scenes.js` 按页初始化，去掉 Tab 与「回到入口」；入口页 / 工作台 / 侧栏直达三模块；删除 `scenes.html` | 浏览器走查三页截图；无合并页残留 | ✅ |
| P183 | 真实地图与真实运力：`web/map-widget.js` + 本地缓存真实底图瓦片 `web/assets/map/tiles/`（带署名）；`routes_guangxi.json` 真实路网路线；`scenes.py` 返回路线几何与车辆经纬度；`match.html` 展示真实地图 / 路线 / 车辆 / 缩放拖动 / 比例尺 / 图例 | 瓦片非空；overview 路线 ≥20 点；浏览器截图 | ✅ |
| P184 | 测试与观测：更新 `t_v037_three_scenes` / `t_v038_delivery_grade` 指向三模块页；新增 `t_v039_module_grade` 并登记 `obs.TEST_MAP`；全量离线回归通过；观测回归留记录 | 测试输出；obs_run | ✅ |
| P185 | 文档与交卷：README v0.39；台账 A73 与校对记录；本地提交打标（不推公网）；交卷包 v0.39 + pending + Task 独立监督签票 | git log；监督票 | ✅ |
| P186 | 需求 / 设计 / 任务 / Plan 升版 v0.40（US-P0-40 · POC-163–167；设计 §31 DD-POC-164–168；`PLAN-v0.40-20261228.md`）并签放行票 v0.40 | 文档 diff；放行票 v0.40 | ✅ |
| P187 | 布局改版：三模块页改 `main.abc` 两栏（中间 `panel-b` 主业务 + 右侧 `panel-c` 设置栏）；车货匹配表单入右侧、地图居中；对账 / 巡检设置入右侧；删除旧三栏网格 | 浏览器走查三页截图；DOM 断言 | ✅ |
| P188 | 手机端独立界面：`#phoneView` 手机外壳（状态栏 + 关闭）承载司机端小程序 / 司机微信 / 巡检群微信；头部入口按钮开关；对账手机内可切换对账行；默认隐藏 | 浏览器截图；手机开关测试 | ✅ |
| P189 | 测试与观测：新增 `t_v040_layout_grade` 并登记 `obs.TEST_MAP`；全量离线回归通过；观测回归留记录 | 测试输出；obs_run | ✅ |
| P190 | 文档与交卷：README v0.40；台账 A74 与校对记录；本地提交打标（不推公网）；交卷包 v0.40 + pending + Task 独立监督签票 | git log；监督票 | ✅ |
| P191 | 需求 / 设计 / 任务 / Plan 升版 v0.41（US-P0-41 · POC-168–175；设计 §32 DD-POC-169–176；`PLAN-v0.41-20261228.md`）并签放行票 v0.41；补 v0.40 监督编号错位项说明 | 文档 diff；放行票 v0.41 | ✅ |
| P192 | 对账报账：修弹窗遮挡（页面可点）、状态三态「未发送 / 已发送 / 已确认」与操作按钮一一匹配、去掉右侧对账设置栏 | 浏览器走查截图 / DOM 点击与边界核验；`t_v041_fix_grade` | ✅ |
| P193 | 巡检真实场景化：17 条交错群消息 + 代发打包、按发送司机 / 车牌 / 司机名匹配归集、取消人工提取按钮、自动实时监测轮询与状态条、去掉右侧巡检设置栏 | 浏览器截图；overview / extract 测试；`t_v041_fix_grade` | ✅ |
| P194 | 车货匹配：司机端小程序补全真实内容（档案 / 今日任务与收入 / 本周 / 应急推送 / 接单记录）；右侧表单不溢出屏幕 | 浏览器宽度/边界核验；截图；`t_v041_fix_grade` | ✅ |
| P195 | 观测与监督补强：归档 7 条 UI 走查 Badcase（4 类问题拆为 7 条）并验证修复；监督清单新增真实浏览器交互走查硬项；新增 `t_v041_fix_grade` 并登记 `obs.TEST_MAP`；全量回归与观测回归 | Badcase 记录；obs_run；测试输出 | ✅ |
| P196 | 文档与交卷：README v0.41；台账 A75 与校对记录；本地提交打标（不推公网）；交卷包 v0.41 + pending + Task 独立监督（含浏览器交互核验）签票 | git log；监督票 | ✅ |


## v0.42 交接用静态原型 HTML（US-P0-42 · POC-176–180 · P197–P202）

| ID | 任务 | 验证方式 | 状态 |
|---|---|---|---|
| P197 | 需求 / 设计 / 任务 / Plan 升版 v0.42（US-P0-42 · POC-176–180；设计 §33 DD-POC-177–180；`PLAN-handoff-prototype-20261228.md`）并签放行票 v0.42 | 文档 diff；放行票 `allow_html_edit=true` v0.42 | ☑ |
| P198 | 采集并清洗原型数据：临时 POC（8791、独立临时库、`POC_LLM=0 POC_OFFLINE=1`）采集静态接口、16 条示例问答、6 条重算追问、下钻与确认草稿；生成 `交付物/prototype-v0.41/mock/fixtures.js`；断言无本机绝对路径 / 敏感信息 | 采集脚本输出；`fixtures.js` 大小与结构核对；路径 / 关键词扫描 0 命中 | ☑ |
| P199 | 组装交接原型包：复制 POC v0.41 业务页 / CSS / JS / 本地资产（排除 `obs.*`）；十页按序挂载 `mock/fixtures.js`、`mock/mock-api.js`；不改 `platform-poc/`、`platform-p0/` 原文件 | 目录树与文件 diff；业务页含两脚本、无观测入口 / 外部 CDN | ☑ |
| P200 | 实现 `mock/mock-api.js`：只读 fixtures、登录切岗、示例问法与引导、`/api/act` 下钻、确认草稿确认 / 取消 / 提交、看板钉卡 / 已读、三模块场景状态机与手机界面、管理中心与运输系统本地操作；刷新后状态保留；重置按钮可恢复初始 | 浏览器逐页走查与交互点验（真实浏览器）；控制台无报错 | ☑ |
| P201 | 编写 `README.md`、`AI-HANDOFF.md`、`mock/check_package.py` 并通过静态自检；更新交接清单与用户台账（G2） | `python3 mock/check_package.py`；文件审阅 | ☑ |
| P202 | 验证与交卷：静态服务器真实浏览器逐页走查（入口 / 工作台示例会话与提问 / 下钻 / 确认卡 / 看板 / 管理中心 / 能问什么 / 车货匹配 / 对账报账 / 车辆运行与维保 / 运输系统 / 司机小程序）；不推公网；独立监督签票（如按交卷要求触发） | 浏览器截图 / 走查记录；`supervise-check-pass.py`（若交卷）；`prototype-v0.41` 文件清单 | ☑ |


## v0.43 对账报账微信群真实群聊场景（US-P0-43 · POC-181–184 · P203–P205）

| ID | 任务 | 验证方式 | 状态 |
|---|---|---|---|
| P203 | 需求 / 设计 / 任务 / Plan 升版 v0.43（US-P0-43 · POC-181–184；设计 §34 DD-POC-181–184；`PLAN-v0.43-20261228.md`）并签放行票 v0.43 | 文档 diff；放行票 `allow_html_edit=true` v0.43 | ☑ |
| P204 | 对账报账手机端改微信群：`recon.html` 群头 / 查看司机 / 聊天区 / 输入栏与常用回复；`scenes.js::buildReconChat` 群聊消息流与状态分支、`sendWxMessage` 输入确认 / 异议、`openBill` 详情弹窗、卡片与凭证事件、Esc；`scenes.css` 微信群样式；主区文案改微信群 | 浏览器 1440×900 实测群聊四态、输入发送、卡片详情、弹窗与滚动；`t_v043_recon_group` | ✅ |
| P205 | 观测与交卷：新增 `t_v043_recon_group` 并登记 `obs.TEST_MAP`；归档 Badcase 1 条并验证修复；全量回归与观测回归；浏览器截图；README v0.43；台账 A76 与校对记录；本地提交打标（不推公网）；交卷包 + pending + Task 独立监督 | 测试输出；obs_run；监督票 | ✅ |
