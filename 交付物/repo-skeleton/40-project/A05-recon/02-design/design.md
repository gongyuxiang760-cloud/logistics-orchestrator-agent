# A05 对账结算 · 模块详细设计

> **一手源**：本文件是一期 SRS（V2.5 · 2026-12-23）中「8.2.4」的权威内容，章节编号沿用整合版。
> **改稿规则**：只改本文件（及同对象的需求 / 设计 / 任务 / 测试文件），不改整合版 SRS；改完运行 `50-assets/scripts/srs/build_srs.py` 重新生成整合版与 Word。
> **标记**：`<!-- SRS:BEGIN … -->` 与 `<!-- SRS:END … -->` 之间是拼装进整合版的内容，标记行本身请勿删改。

<!-- SRS:BEGIN B039 skip=0 -->
#### 8.2.4 对账模块

**核心数据**

| 表 | 关键字段 |
| --- | --- |
| recon_batch | batch_id、周期、carrier_id、状态、是否更正批次、原批次 ID |
| recon_line | batch_id、运单号、trip_binding 引用、发/收毛皮净、结算数量、取值来源、单价、含税、税额、不含税、原图引用（装/卸）、复核标记 |
| carrier_statement | batch_id、行号、日期、车牌、吨数、单价、金额（承运商报值） |
| recon_diff | line 或 statement 引用、差异类型、级别、三方原值、证据、处理状态、处理人 |
| settlement_doc | batch_id、材料类型、模板 ID、版本、生成人、确认状态（星港物流章 / 承运商章） |
| recon_batch 补充 | 周期类型（对账周 / 结算月）、上级结算批次 ID、运输系统应付账单号、账单状态、驳回原因 |
| system_value_check | 运单号、计费规则是否匹配、预计运费、实际装货重量、实际签收重量、单车亏吨、读取时间（RECON-011） |
| ledger_line | batch_id、发货编号、车牌、两端净重、填报结算重量（承运商台账；RECON-013 对齐用） |
| recon_line 补充 | 口径重算值、取值是否相符、行一致性结论、是否经人工复核及复核人（RECON-012、014） |

**三方核对算法（RECON-005）**

1. 以 trip_binding 为凭证值主键，左连接运输系统应付（按运单号）。
2. 承运商对账单逐行匹配：有运单号直接对齐；无运单号按「车牌 + 日期 + 吨数 ±0.02」候选，多候选转人选。
3. 逐行比对数量、单价、金额，按 3.2.5 归类；金额复核只由规则引擎按 3.2.2 计算。
4. 汇总阻断差异数；为 0 时批次可进入「待确认」。
5. 结算数量调用 A04 规则引擎同一 project_rule（R20），对账模块不另算净重。
6. 对账表导出时按行嵌入装、卸原图（RECON-009），按项目模板映射列（RECON-010）。
7. 前置检查：建批次时先读运输系统应付费用明细写 system_value_check，命中未匹配计费规则或所需重量为 0 → 系统值缺失阻断（RECON-011）。
8. 取值复核：对每行用 project_rule 重算结算数量，与承运商台账、对账表填报值逐一比对，差值不为 0 即记取值规则不符，并识别「取错端 / 截到 0.1 吨 / 两端都不是」三种原因（RECON-012）。
9. 对账表与台账对齐键依次为发货编号、运单号、车牌 + 日期 + 吨数；车牌比对用 R06 差一位规则（RECON-013）。
10. 差异清零后按运输系统「导入对账数据」模板导出；账单状态定时同步，被驳回时批次回到差异处理（RECON-015）。抽检与审核留痕复用 A04 的 review_log、audit_sample（RECON-016）。

**接口**：`POST /api/v1/recon/batches`（建批次）、`POST /api/v1/recon/batches/{id}/statement`（导入承运商对账单）、`GET /api/v1/recon/batches/{id}/diffs`、`PATCH /api/v1/recon/diffs/{id}`（处理差异）、`POST /api/v1/recon/batches/{id}/documents`（生成材料）、`POST /api/v1/recon/batches/{id}/confirm`（双章确认，409 = 阻断未清）、`POST /api/v1/recon/batches/{id}/ledger`（导入承运商台账）、`GET /api/v1/recon/batches/{id}/tms-export`（运输系统导入文件）、`POST /api/v1/recon/batches/{id}/samples`（锁定前抽检）。

**电子凭证与业财一体化（2026-12-26 · RECON-017–023）**

| 表 | 关键字段 |
| --- | --- |
| recon_vouchers | voucher_id、scope（对账批次 / 周期）、row_key（发货编号 / 运单号）、plate、source（司机确认记录 / 附件上传 / 微信群截图转凭证）、status（已生效 / 待转凭证 / 缺失 / 已作废）、attachment、fingerprint、note、created_by、created_at、confirmed_by、confirmed_at |
| voucher_log | id（自增主键）、voucher_id、scope、action（抓取 / 转凭证 / 补登记 / 作废）、detail、by_user、at（只追加，不覆盖） |
| voucher_gate | 对账批次锁定时校验：本期有效凭证覆盖全部结算行、无待转 / 缺失；不通过则返回缺失明细与计数（409） |

**处理算法**

1. **建台账**：对账表导入后，为本期每个结算行初始化电子凭证记录：抓取司机确认记录（按运单号或车牌 + 日期匹配，模拟接口见适配层）→ 已生效；存在上传附件 → 已生效（附件指纹判重）；仅有线下群截图 / 未确认 → 待转凭证；都无 → 缺失。
2. **转凭证 / 补登记**：对「待转凭证」「缺失」行，对账人可点「转为电子凭证」（群截图转电子凭证，须确认并填说明）或「补登记凭证」（填附件 / 说明）；提交时生成草稿（本岗确认），确认后写状态、操作人、时间与指纹，并追加 voucher_log 与审计。
3. **完整性卡口**：复核锁定与生成运输系统导入文件前统一调用 `voucher_gate`：存在待转或缺失行即拒绝，并在结果包给出「电子凭证覆盖 X/Y 行、待转 N、缺失 M」；补齐后放行。
4. **导出一体化**：运输系统导入文件增加「电子凭证清单」工作表，列：凭证号、发货编号 / 运单号、车牌、来源、状态、附件索引 / 凭证说明、确认人、确认时间；结算材料附同一清单；账单状态回读时可按凭证号追溯。
5. **审计**：每次抓取 / 转凭证 / 补登记 / 作废写 `audit` 与 `voucher_log`；凭证状态不可静默覆盖；作废保留原记录与原因。
6. **权限**：查看凭证需 `recon.view`；转凭证 / 补登记需 `recon.review`；锁定复核人不得与该批次凭证补录 / 转凭证人为同一人（职责分离，沿用 RECON-016）。

**接口**：`GET /api/v1/recon/batches/{id}/vouchers`（凭证台账与覆盖统计）、`POST /api/v1/recon/batches/{id}/vouchers/sync`（抓取司机确认记录）、`POST /api/v1/recon/batches/{id}/vouchers/{key}/convert`（群截图转凭证，须确认）、`POST /api/v1/recon/batches/{id}/vouchers/{key}`（补登记凭证）、`POST /api/v1/recon/batches/{id}/vouchers/{key}/void`（作废，须理由）。

<!-- SRS:END B039 -->
