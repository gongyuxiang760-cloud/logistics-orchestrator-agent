# 平台与统一入口 · 意图识别语料库（一期）

> **一手源**：本文件是一期 SRS（V2.5 · 2026-12-23）中「7.3」的权威内容，章节编号沿用整合版。
> **改稿规则**：只改本文件（及同对象的需求 / 设计 / 任务 / 测试文件），不改整合版 SRS；改完运行 `50-assets/scripts/srs/build_srs.py` 重新生成整合版与 Word。
> **标记**：`<!-- SRS:BEGIN … -->` 与 `<!-- SRS:END … -->` 之间是拼装进整合版的内容，标记行本身请勿删改。

<!-- SRS:BEGIN B027 skip=0 -->
### 7.3 意图识别语料库

#### 7.3.1 目的与范围

意图识别将用户自然语言或快捷入口映射到一期三模块工具及平台动作。语料库用于：训练/评测路由、回归防漂移、UAT 话术对齐。

**一期意图域（可路由）**

| 意图 ID | 名称 | 目标模块/动作 |
|---|---|---|
| INTENT_DOC | 单据处理 | 单据（含对账入口） |
| INTENT_VEH | 车辆档案 | 档案（含维保） |
| INTENT_CALC | 经营测算 | 测算 |
| INTENT_DOC_BACKFILL | 补录已完成运输 | 单据·补录子流程 |
| INTENT_DOC_DISPATCH | 开单派车 | 单据·派车草稿子流程（DOC-016；确认前不调度） |
| INTENT_LEAD | 货源发现（扩充） | 货源·商机清单与商机卡（第 10.1 节；核实前不报价不派车） |
| INTENT_POLICY | 政策监测（扩充） | 政策·变化结论与政策卡（第 10.2 节；不改测算参数） |
| INTENT_PIN_QUERY | 查询已钉结论 | 看板/历史 |
| INTENT_CLARIFY | 需澄清 | 不落域，反问 |
| INTENT_OOS | 非本期 | 明确拒绝并提示范围 |

**默认置信策略**：最高分意图 ≥ 阈值（建议 0.70，可配置）则路由；否则 INTENT_CLARIFY。禁止静默落入错误模块。

#### 7.3.2 语料条目结构

每条语料至少包含：

| 字段 | 说明 |
|---|---|
| corpus_id | 唯一编号，如 IC-DOC-001 |
| text | 用户原话（可含口语、错别字、简称） |
| intent_id | 期望意图 |
| slots（可选） | 槽位：车牌、线路、磅单号等 |
| channel | 工作台 / 群助手 / 快捷芯片 |
| difficulty | 易 / 中 / 难（歧义、多意图、口语） |
| notes | 备注 |

集合划分：训练（可选）/ 开发调参 / **回归锁定集**（属开发集；改模型或提示词必须跑，用于防止改坏，不作验收结论）/ **留出集**（只在发布闸门与验收时运行，验收结论只认留出集，见 7.5.1）/ UAT 演示集。

#### 7.3.3 单据意图语料（样例，可扩展）

| corpus_id | text | intent_id |
|---|---|---|
| IC-DOC-001 | 帮我处理一下这张磅单 | INTENT_DOC |
| IC-DOC-002 | 上传过磅单，识别一下毛皮净 | INTENT_DOC |
| IC-DOC-003 | 这单要复核，车牌看不清 | INTENT_DOC |
| IC-DOC-004 | 磅单、系统应付和承运商报的数三方对一下 | INTENT_DOC |
| IC-DOC-005 | 确认后写入运单 | INTENT_DOC |
| IC-DOC-006 | 通知司机重拍磅单 | INTENT_DOC |
| IC-DOC-007 | 回单审核一下 | INTENT_DOC |
| IC-DOC-008 | 建一单合同物流 | INTENT_OOS（智能体不建单） |
| IC-DOC-009 | 委派给承运商 | INTENT_OOS（智能体不派单） |
| IC-DOC-010 | 派车临A12345D 司机张三 | INTENT_DOC_DISPATCH（生成单车派车草稿，确认前不调度） |
| IC-DOC-011 | 这单运到哪了 | INTENT_OOS（轨迹查询不在一期范围） |
| IC-DOC-012 | 合同物流收尾 | INTENT_CLARIFY（先问是补录、回单还是对账） |
| IC-BF-001 | 补录一趟已经跑完的运输 | INTENT_DOC_BACKFILL |
| IC-BF-002 | 补一趟已完成的，补时间窗和车 | INTENT_DOC_BACKFILL |
| IC-BF-003 | 事后补单，挂上磅单生成已完成运单 | INTENT_DOC_BACKFILL |
| IC-DSP-001 | 把 12:30 这批开单排进系统 | INTENT_DOC_DISPATCH |
| IC-DSP-002 | 群里刚开的单帮我派一下车 | INTENT_DOC_DISPATCH |
| IC-DSP-003 | 这 11 台车一次派到 6000 吨那个订单上 | INTENT_DOC_DISPATCH |
| IC-DSP-004 | 这批回单一起传上去 | INTENT_DOC（批量回单，不是派车） |

#### 7.3.4 档案意图语料（样例）

| corpus_id | text | intent_id |
|---|---|---|
| IC-VEH-001 | 查一下临A开头缺行驶证的车 | INTENT_VEH |
| IC-VEH-002 | 新建一车一档 | INTENT_VEH |
| IC-VEH-003 | 上传行驶证识别进档案 | INTENT_VEH |
| IC-VEH-004 | 哪些车证照七天内到期 | INTENT_VEH |
| IC-VEH-005 | 维保到期提醒列表 | INTENT_VEH |
| IC-VEH-006 | 这台车能不能派 | INTENT_VEH |
| IC-VEH-007 | 导出迎检缺件清单 | INTENT_VEH |
| IC-VEH-008 | 登记一次保养 | INTENT_VEH |
| IC-VEH-009 | 交强险快到期的有几台 | INTENT_VEH |
| IC-VEH-010 | 档案完整率多少 | INTENT_VEH |

#### 7.3.5 测算意图语料（样例）

| corpus_id | text | intent_id |
|---|---|---|
| IC-CALC-001 | 算一下新宁市到龙城市的参考价 | INTENT_CALC |
| IC-CALC-002 | 平果到临海市港空返保本多少 | INTENT_CALC |
| IC-CALC-003 | 加上两小时排队重新算 | INTENT_CALC |
| IC-CALC-004 | 对比自营和社会承运商成本 | INTENT_CALC |
| IC-CALC-005 | 有回货率 0.7 的期望保本 | INTENT_CALC |
| IC-CALC-006 | 生成估算报价单 | INTENT_CALC |
| IC-CALC-007 | 看看公式是怎么算出来的 | INTENT_CALC |
| IC-CALC-008 | 这条线回程最低多少能接 | INTENT_CALC |
| IC-CALC-009 | 目标毛利改成 8% 再算 | INTENT_CALC |
| IC-CALC-010 | 政策到期后通行费怎么变 | INTENT_CALC |

#### 7.3.5A 扩充模块意图语料（样例）

| corpus_id | text | intent_id |
|---|---|---|
| IC-LEAD-001 | 近期有什么新货源 | INTENT_LEAD |
| IC-LEAD-002 | 临海市的砂石最近有什么招标 | INTENT_LEAD |
| IC-LEAD-003 | 把星投集团电子采购平台加进监测 | INTENT_LEAD（只能登记为需授权） |
| IC-POL-001 | 最近政策有什么变化 | INTENT_POLICY |
| IC-POL-002 | 新能源货车有什么新补贴政策 | INTENT_POLICY |
| IC-POL-003 | 这份政策对测算有没有影响 | INTENT_POLICY（只提示，不改参数） |

「帮我匹配一下货源车」（IC-OOS-001）仍属车货匹配，为非本期；「近期有什么新货源」属货源发现，二者为歧义对。

#### 7.3.6 平台 / 澄清 / 非本期（样例）

| corpus_id | text | intent_id |
|---|---|---|
| IC-PIN-001 | 看看我钉过的结论 | INTENT_PIN_QUERY |
| IC-PIN-002 | 上次测算结果在哪 | INTENT_PIN_QUERY |
| IC-CLR-001 | 那个单 | INTENT_CLARIFY |
| IC-CLR-002 | 帮我弄一下车 | INTENT_CLARIFY |
| IC-CLR-003 | 算一下（无起讫无对象） | INTENT_CLARIFY |
| IC-OOS-001 | 帮我匹配一下货源车 | INTENT_OOS |
| IC-OOS-002 | 经营问数：上月毛利多少 | INTENT_OOS |
| IC-OOS-003 | 找最优公桩协议价路径 | INTENT_OOS |

#### 7.3.7 规模与维护

| 项 | 要求 |
|---|---|
| 一期最低量 | 每可路由意图 ≥ 30 条；回归锁定集 ≥ 80 条；留出集每个意图（含澄清、非本期）≥ 15 条、共 ≥ 120 条，按评测计划建成；含难例 ≥ 20% |
| 歧义对 | 至少 10 对「近义不同意图」对照（如「弄一下车」澄清 vs 「新建档案」） |
| 变更 | 增删改语料须升版本号；回归集变更要双人确认 |
| 评测指标 | 意图准确率、混淆矩阵、澄清率、误路由率（误路由进写路径为红线） |

#### 7.3.8 验收（意图）

1. 意图留出集整体准确率 ≥ 90% 且每个意图 ≥ 80%（验收结论）；回归锁定集准确率 ≥ 90% 用于日常回归，不作验收结论。  
2. 误路由到可写路径（确认写）次数 = 0（抽测）。  
3. INTENT_OOS 不进入三模块主写流程。  
4. 低置信 100% 走澄清，不静默执行。

<!-- SRS:END B027 -->
