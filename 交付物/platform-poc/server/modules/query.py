"""经营问数（v0.27 · A13 V2.0：指标注册制 + 8 类问题地图 + 拒答 / 待核清单）。

规则：
- 所有可答指标必须先在 METRICS 注册：未注册问题返回可问清单 / 拒答，不自由 NL2SQL。
- 数字由各权威模块确定性计算：可研沿用 A03 `engine_keyan.py`（四组合黄金数不变），对账读 recon_real，
  回单读 doc.compute，车队建档读 fleet_roster / vehicles，自有车运行读模拟 TMS，维保到位读 maint。
- 大模型只做意图识别、槽位提取与措辞；本模块不调用大模型算数。
- 未授权财务口径（收入 / 成本 / 毛利 / 利润）、未沉淀单车 / 线路成本、未接入出勤 / 能耗 / 维保成本：
  统一拒答 + 待核清单（缺什么、谁提供、前置条件、补后能答什么），不编造数字、不用范围外口径替代。
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Optional

from .. import db, seed, simdata, writes
from ..contract import envelope
from ..engine import rules as R
from . import calc, common as C

AS_OF_NOTE = "数据口径与刷新时间以各权威模块当前结果为准；估算 / 实绩 / 状态分标，不混用。"


def _env(module: str, conclusion: str, blocks: list[dict], **kw) -> dict:
    """统一结果包 + 阶段 / 口径标注（FR-A13-15）：truth_type / data_time / source。"""
    env = envelope(module, conclusion, blocks, **kw)
    st = env.setdefault("status", {})
    st["truth_type"] = st.get("stat_type")
    st["data_time"] = st.get("as_of") or db.now()
    st["source"] = (env.get("basis") or {}).get("source")
    return env

METRICS: list[dict] = [
    {"id": "Q-KY-01", "name": "可研四组合利润总额 / 净利润", "category": "可研与测算",
     "caliber": "甲方可研原表公式；沿用 A03 engine_keyan.py，四组合 27.59 / 53.85 / 25.75 / 33.54 万元（不改数）",
     "formula": "利润总额 = 不含税收入 − 不含税成本 − 附加 − 管理费 − 利息；净利润 = 利润总额扣企业所得税（利润≤0 不扣）",
     "sources": ["A03 / 可研引擎 engine_keyan.py"], "perm": "query", "stat_type": "估算", "available": True,
     "note": "可研复算，非正式对外报价；可展开公式与代入（A03 快照）", "keywords": ["可研", "四组合", "五车两路线", "五车两路线利润"]},
    {"id": "Q-KY-02", "name": "保本价 / 报价参考", "category": "可研与测算",
     "caliber": "沿用 A03 保本价测算，不由 A13 重算", "formula": "空返保本 / 有回货保本 / 回程最低可接受价（A03 引擎）",
     "sources": ["A03 测算"], "perm": "calc", "stat_type": "估算", "available": True,
     "note": "转经营测算（A03），本注册表只登记口径", "keywords": ["保本价"]},
    {"id": "Q-REC-01", "name": "本期对账概览", "category": "对账与结算",
     "caliber": "本期对账表行数、差异计数（阻断 / 需复核 / 提示）、有效凭证覆盖、应付合计；有真对账表读真表，否则读规则回归样本并标明",
     "formula": "差异逐行按计量口径重算；应付 = Σ 处理后结算重量 × 含税单价（退补证行不进本期）",
     "sources": ["A04/A05 对账（recon_real / recon）"], "perm": "query", "stat_type": "实绩", "available": True,
     "note": "POC 演示口径；真对账表到位时实时计算", "keywords": ["对账概览", "对账进度", "本期对账", "对账情况", "对账差异"]},
    {"id": "Q-DOC-01", "name": "回单批次处理情况", "category": "单据与回单",
     "caliber": "本批回单总趟数 = 可确认 + 需复核 + 退回重拍；按 A04 规则机审结果",
     "formula": "总趟数 = Σ 各档趟数；比例 = 各档 / 总趟数",
     "sources": ["A04 单据（doc.compute）"], "perm": "query", "stat_type": "实绩", "available": True,
     "note": "样本批次 / 当前最新批次，数字来自 doc.compute", "keywords": ["回单批次", "回单处理", "批次处理", "今天回单", "回单情况", "本批回单"]},
    {"id": "Q-FLT-01", "name": "自有车队建档进度", "category": "车队与运力",
     "caliber": "车队台账总台数 / 已收齐档案台数 / 待收集台数；可用 = 已建档、证照齐全有效且当前空闲（仅档案口径，不代表调度可派）",
     "formula": "待收集 = 总台数 − 已收齐档案；可用 = 已建档且必填齐全未过期且非运输中",
     "sources": ["A10 车队台账 fleet_roster / vehicles"], "perm": "query", "stat_type": "实绩", "available": True,
     "note": "55 台 = 5 台按原表建档 + 50 台待车队收集（2026-12-26 用户确认）", "keywords": ["建档进度", "车队建档", "档案进度", "收齐档案", "车队档案"]},
    {"id": "Q-OPS-01", "name": "自有车队运行概览", "category": "车队与运力",
     "caliber": "近 30 天自有车：有运单车辆数、已完成趟次、在途趟次、异常趟次（按模拟运输系统当前数据）",
     "formula": "按 tms_waybills 中 carrier='星港物流自营' 且 start_at 在近 30 天窗口内统计",
     "sources": ["模拟 TMS（待接真接口）"], "perm": "query", "stat_type": "实绩", "available": True,
     "note": "模拟数据，明确标注「模拟 / 待接真接口」；不代表真实经营结果", "keywords": ["自有车队", "近30天", "近 30 天", "跑了多少趟", "运行概览", "自有车"]},
    {"id": "Q-MNT-01", "name": "维保数据到位与阶段边界", "category": "维保与二期",
     "caliber": "应到位 5 类原始维保资料：已到位 / 待甲方下月提供；一期不做维保合理性模型",
     "formula": "到位率 = 已提供 / 应到位（5 类）",
     "sources": ["A10/A11 维保（maint.readiness）"], "perm": "query", "stat_type": "状态", "available": True,
     "note": "当前 0/5 到位，全部待甲方下月（2027-01）提供；演练样例非真实数据", "keywords": ["维保数据到位", "维保数据", "维保到位", "维保边界", "维保阶段", "维保资料"]},
    {"id": "Q-FIN-01", "name": "财务口径收入 / 成本 / 毛利 / 利润", "category": "财务与经营（模拟测算）",
     "caliber": "按前期调研与头脑风暴倒推 55 台自有车 2026-12-01 至 2026-12-24 台账（sim_vehicle_month），账账相符；标注模拟测算（非真账），真账授权到位后整表替换",
     "formula": "毛利 = 营业收入 −（电费 + 维保 + 司机工资 + 通行费 + 固定成本 + 管理费）；净利 = 毛利 − 25% 模拟所得税；结算率 = 已结 / 收入",
     "sources": ["sim_vehicle_month 模拟台账（55 台车 · 24 天）"], "perm": "query", "stat_type": "模拟测算",
     "available": True, "note": "模拟测算（非真账）；财务系统真账授权到位后替换，待核清单保留", "keywords": ["财务口径", "财务收入", "财务成本", "财务毛利", "财务利润", "为什么不能看利润", "收入", "营收", "成本", "成本结构", "毛利", "利润", "净利", "赚了多少", "应收", "结算率"]},
    {"id": "Q-UNIT-01", "name": "单车 / 线路 / 项目毛利、单公里成本", "category": "财务与经营（模拟测算）",
     "caliber": "按 55 台车模拟月度台账归集：支持按车牌（如临A60301D）或按线路看单车 / 单线路毛利、单公里成本、单吨毛利；标注模拟测算（非真账）",
     "formula": "单公里成本 = 总成本 ÷（重载里程 + 空驶里程）；单吨毛利 = 毛利 ÷ 载重吨数；单公里毛利 = 毛利 ÷ 总里程",
     "sources": ["sim_vehicle_month 模拟台账", "A07 单车运营口径"], "perm": "query", "stat_type": "模拟测算",
     "available": True, "note": "模拟测算（非真账）；可指定车牌或线路下钻，真实成本归集签认后替换", "keywords": ["单车毛利", "线路毛利", "项目毛利", "单公里成本", "单公里毛利", "单趟毛利", "单线毛利", "车型毛利", "单车成本", "线路成本", "单车收入"]},
    {"id": "Q-OPS-02", "name": "出勤率 / 空驶率 / 百公里能耗 / 维保成本", "category": "运营效率（模拟测算）",
     "caliber": "按 55 台车 24 天模拟台账：出勤率 = 出勤车日 ÷（55 台 × 24 天）；空驶率 = 空驶里程 ÷ 总里程；百公里能耗 = 耗电量 ÷ 总里程 × 100；维保成本 = 维保金额及单公里维保",
     "formula": "出勤率 = Σ出勤天数 ÷（车辆数 × 24）；空驶率 = Σ空驶里程 ÷ Σ（重载 + 空驶里程）；百公里能耗 = Σ（电费 ÷ 0.75）÷ Σ总里程 × 100",
     "sources": ["sim_vehicle_month 模拟台账", "A10/A12 运行与维保口径"], "perm": "query", "stat_type": "模拟测算",
     "available": True, "note": "模拟测算（非真账）；GPS / 充电 / 维保真实数据接入后替换", "keywords": ["出勤率", "空驶率", "百公里能耗", "百公里电耗", "百公里油耗", "维保成本", "能耗成本", "单公里维保", "GPS"]},
    {"id": "Q-META-01", "name": "指标注册表 / 口径与数据质量", "category": "口径 / 数据质量 / 拒答",
     "caliber": "列出已注册指标、口径、公式、数据源、权限、类型、可用状态、阶段边界；并给出数据缺口 / 待核清单",
     "formula": "—（元数据）", "sources": ["本模块指标注册表"], "perm": "query", "stat_type": "状态", "available": True,
     "note": "问数只认注册指标，不做自由 SQL", "keywords": ["指标", "口径", "注册表", "能看什么", "经营总览", "经营概览", "经营情况", "哪些数据还没有", "缺什么数据", "数据缺口", "待核"]},
]
BY_ID = {m["id"]: m for m in METRICS}

PENDING_ROWS = [
    {"缺项": "财务系统只读授权（收入 / 成本 / 总账）", "谁提供": "财务 / 信息岗", "前置条件": "甲方授权并接通只读接口（一期未授权；当前财务口径用模拟台账应答）",
     "补后能答什么": "真账口径收入、成本、毛利、利润（替换当前模拟测算）"},
    {"缺项": "成本分摊规则（管理费 / 资金 / 间接成本）", "谁提供": "财务 + 经营部", "前置条件": "口径确认并签认（当前未签认；单车/线路口径暂按模拟台账）",
     "补后能答什么": "签认后的单车 / 线路 / 项目毛利、单公里成本"},
    {"缺项": "单车 / 线路成本归集（能耗 / 维保 / 保险 / 轮胎）", "谁提供": "经营部 + 财务", "前置条件": "TMS 单据 + 财务成本数据沉淀（当前用倒推模拟台账）",
     "补后能答什么": "真实单车毛利、单公里成本、百公里能耗、维保成本"},
    {"缺项": "GPS / 里程 / 出勤 / 排班数据", "谁提供": "信息岗 + 车队", "前置条件": "接入运输系统 / GPS 只读数据（当前出勤/空驶/能耗用模拟台账）",
     "补后能答什么": "真实出勤率、空驶率、运行里程类指标"},
    {"缺项": "维保原始资料（5 类一手数据）", "谁提供": "星港物流业务方", "前置条件": "甲方下月（2027-01）提供整理好的维修表 / 检测表等",
     "补后能答什么": "维保数据到位情况；二期维保合理性模型可行性评估"},
    {"缺项": "经营指标口径签认（V2.0 §7）", "谁提供": "经营部 + 财务", "前置条件": "甲方签认口径",
     "补后能答什么": "正式上线验收口径与对外口径"},
    {"缺项": "真实 TMS 接口（自有车运行）", "谁提供": "信息岗", "前置条件": "TMS 只读接口联调",
     "补后能答什么": "自有车队运行实绩（当前为模拟数据，已标待接真接口）"},
]


def _registry_rows() -> list[dict]:
    return [{"指标ID": m["id"], "指标名称": m["name"], "口径 / 公式": m["formula"], "数据源": "、".join(m["sources"]),
             "权限": m["perm"], "类型": m["stat_type"],
             "一期状态": ("可用" if m["available"] else "拒答 + 待核") + "｜" + m["note"],
             "_tone": "warn" if not m["available"] else ("warn" if m["stat_type"] == "模拟测算" else "")} for m in METRICS]


def _audit(ctx: dict, text: str, metric_id: str, refused: bool, reason: str = "", extra: Optional[dict] = None) -> None:
    db.audit(ctx.get("user", ""), "query.answer", metric_id, ctx.get("task_id", ""),
             {"question": (text or "")[:120], "refused": refused, "reason": reason, "as_of": db.now(),
              **(extra or {})})


def is_keyan(text: str, p: Optional[dict] = None) -> bool:
    """可研四组合问数：保持 A03 黄金数与原有交互（走 calc.query_env）。"""
    p = p or {}
    if any(w in text for w in ("可研", "四组合", "五车两路线", "五车两路线利润")):
        return True
    if "利润" in text and ("五车" in text or "年利润" in text):
        return True
    if (p.get("route") or p.get("toll_mode")) and not any(
            w in text for w in ("对账", "回单", "车队", "建档", "维保", "财务", "单车", "线路", "单公里", "单吨", "毛利",
                                "空驶", "出勤", "能耗", "营收", "回款", "应收")):
        return True
    return False


def pick_metric(text: str, p: Optional[dict] = None) -> Optional[str]:
    t = text or ""
    if is_keyan(t, p):
        return "Q-KY-01"
    if "为什么不能看利润" in t:
        return "Q-FIN-01"
    # 口语排行类问题：先落到单车 / 运营效率，再走泛化的收入成本词
    if any(w in t for w in ("最赚钱", "赚得最多", "哪台车赚钱", "哪个车赚钱", "哪台车最赚", "单车毛利排行", "单车排行",
                            "哪台车最亏", "哪个车最亏", "亏得最多", "最亏", "毛利最高", "毛利最低")):
        return "Q-UNIT-01"
    if any(w in t for w in ("空驶率最高", "空驶率最低", "哪条线路空驶率", "哪个线路空驶率", "出勤率最高", "出车几成")):
        return "Q-OPS-02"
    # 拒答类优先于泛化的收入 / 成本 / 毛利词
    if any(w in t for w in ("单车毛利", "线路毛利", "项目毛利", "单公里成本", "单公里毛利", "单趟毛利", "单线毛利", "车型毛利", "单车成本", "线路成本", "单车收入")):
        return "Q-UNIT-01"
    if any(w in t for w in ("出勤率", "空驶率", "百公里能耗", "百公里电耗", "百公里油耗", "维保成本", "单公里维保", "能耗成本", "GPS", "出车率", "出车几成")):
        return "Q-OPS-02"
    if any(w in t for w in ("指标口径表", "指标注册", "这个指标怎么算", "口径表", "怎么算的", "利润表的口径")):
        return "Q-META-01"
    if any(w in t for w in ("财务口径", "财务收入", "财务成本", "财务毛利", "财务利润", "收入", "营收", "成本", "成本结构", "毛利", "利润", "净利", "赚了多少", "应收", "结算率", "回款", "账款", "多少没结")):
        return "Q-FIN-01"
    if any(w in t for w in ("哪些数据还没有", "缺什么数据", "缺哪些数据", "数据缺口", "待核清单", "真账")):
        return "Q-META-01"
    if any(w in t for w in ("能看什么", "经营总览", "经营概览", "总览", "经营情况", "哪些指标", "指标", "口径")):
        return "Q-META-01"
    if any(w in t for w in ("对账概览", "对账进度", "本期对账", "对账情况", "对账差异", "对账")):
        return "Q-REC-01"
    if any(w in t for w in ("回单批次", "回单处理", "批次处理", "今天回单", "回单情况", "本批回单", "回单")):
        return "Q-DOC-01"
    if any(w in t for w in ("建档进度", "车队建档", "档案进度", "收齐档案", "车队档案", "建档")):
        return "Q-FLT-01"
    if any(w in t for w in ("自有车队", "近30天", "近 30 天", "跑了多少趟", "运行概览", "自有车")):
        return "Q-OPS-01"
    if any(w in t for w in ("维保数据到位", "维保数据", "维保到位", "维保边界", "维保阶段", "维保资料")):
        return "Q-MNT-01"
    return None


def _meta_envelope(ctx: dict, text: str, gap: bool) -> dict:
    m = BY_ID["Q-META-01"]
    avail = [x for x in METRICS if x["available"] and x["id"] not in ("Q-META-01", "Q-KY-02")]
    sim = [x for x in METRICS if x["stat_type"] == "模拟测算"]
    ref = [x for x in METRICS if x["stat_type"] == "拒答"]
    C.step(ctx, "查指标注册表", f"已注册 {len(METRICS)} 个指标：一期可答 {len(avail)} 个（其中模拟测算 {len(sim)} 个：Q-FIN-01 / Q-UNIT-01 / Q-OPS-02）、拒答 {len(ref)} 个；"
                              f"问数只认注册指标，不做自由 SQL、不重算权威模块数字")
    if gap:
        concl = (f"一期真账数据缺口 / 待核清单 {len(PENDING_ROWS)} 项：财务授权与总账、成本分摊规则、单车 / 线路成本归集、"
                 f"GPS / 里程 / 出勤、维保 5 类原始资料（待甲方下月提供）、经营指标口径签认、真实 TMS 接口；"
                 f"财务口径收入/成本/毛利/利润、单车/线路毛利与单公里成本、出勤率/空驶率/百公里能耗/维保成本当前先按"
                 f"前期调研与头脑风暴倒推的 55 台车模拟台账应答（页面显式标注「模拟测算（非真账）」），真数据到位后整表替换。")
    else:
        concl = (f"经营问数一期可看：可研四组合利润（估算，沿用 A03 黄金数 27.59 / 53.85 / 25.75 / 33.54 万元）、"
                 f"财务口径收入 / 成本 / 毛利 / 利润（模拟测算）、单车 / 线路毛利与单公里成本（模拟测算）、"
                 f"出勤率 / 空驶率 / 百公里能耗 / 维保成本（模拟测算）、本期对账概览、回单批次、车队建档进度、"
                 f"自有车队运行（模拟）、维保数据到位与阶段边界；共注册 {len(METRICS)} 个指标，不做自由 SQL。"
                 f"其中 3 个模拟测算指标数字来自 55 台车 2026-12-01 至 12-24 模拟台账，非真账；真账待核清单仍保留。")
    blocks = [
        {"type": "note", "text": "指标注册制：每个指标登记编号、口径、公式、数据源、权限、类型（估算 / 实绩 / 模拟测算 / 状态 / 拒答）与可用状态；"
                                 "展开数字由权威模块确定性计算，大模型不计算数字。"},
        {"type": "table", "title": f"数据缺口 / 待核清单（{len(PENDING_ROWS)} 项，真账待核；模拟测算指标已先应答）",
         "columns": ["缺项", "谁提供", "前置条件", "补后能答什么"], "rows": PENDING_ROWS},
        {"type": "table", "title": f"指标注册表（{len(METRICS)} 个；Q-META-01）",
         "columns": ["指标ID", "指标名称", "口径 / 公式", "数据源", "权限", "类型", "一期状态"],
         "rows": _registry_rows(), "max_rows": 20},
        {"type": "note", "text": AS_OF_NOTE + " 可研四组合为估算；财务 / 单车 / 出勤能耗三类为模拟测算（非真账）；模拟 TMS 数据已标待接真接口；维保真实数据待甲方下月提供。"},
        {"type": "chips", "items": [{"label": "财务口径收入成本毛利", "act": {"name": "query.metric", "params": {"metric_id": "Q-FIN-01", "question": "财务口径收入成本毛利利润"}}},
                                    {"label": "单车与线路毛利", "act": {"name": "query.metric", "params": {"metric_id": "Q-UNIT-01", "question": "单车和线路毛利 单公里成本"}}},
                                    {"label": "出勤率空驶率能耗维保", "act": {"name": "query.metric", "params": {"metric_id": "Q-OPS-02", "question": "出勤率 空驶率 百公里能耗 维保成本"}}},
                                    {"label": "本期对账概览", "act": {"name": "query.metric", "params": {"metric_id": "Q-REC-01", "question": "本期对账概览"}}},
                                    {"label": "维保数据到位", "act": {"name": "query.metric", "params": {"metric_id": "Q-MNT-01", "question": "维保数据到位情况"}}}],
         },
    ]
    _audit(ctx, text, "Q-META-01", False, "", {"gap": gap})
    return _env("query", concl, blocks,
                    data={"metric_id": "Q-META-01", "table": {"columns": ["缺项", "谁提供", "前置条件", "补后能答什么"], "rows": PENDING_ROWS},
                          "params": {"question": text}},
                    basis={"rules": ["FR-A13-09", "FR-A13-11", "FR-A13-14", "FR-A13-15", "BR-09", "BR-14", "POC-94", "POC-101"],
                           "source": ["指标注册表 METRICS", "数据缺口 / 待核清单"], "read_at": db.now()},
                    status={"metric_id": "Q-META-01", "stat_type": m["stat_type"], "available": True,
                            "refused": False, "registered": len(METRICS), "available_count": len(avail),
                            "refused_count": len(ref), "as_of": db.now()})


def _refusal(ctx: dict, text: str, mid: str, reason: str, pending: list[dict]) -> dict:
    m = BY_ID[mid]
    C.step(ctx, "按注册表判定拒答", f"命中 {mid}（{m['name']}）：{reason}；输出拒答 + 待核清单（{len(pending)} 项），不编造数字")
    concl = f"{m['name']}：{reason}。一期不做替代估算、不编造数字；下方列出缺什么数据、谁提供、前置条件、补后能答什么。"
    blocks = [
        {"type": "note", "tone": "warn", "text": f"拒答口径（{mid}）：{reason}。{m['caliber']}"},
        {"type": "table", "title": "待核清单（缺什么 / 谁提供 / 前置条件 / 补后能答什么）",
         "columns": ["缺项", "谁提供", "前置条件", "补后能答什么"], "rows": pending},
        {"type": "note", "text": "一期现在可以问：可研四组合（估算）、本期对账概览、回单批次、车队建档进度、自有车队运行（模拟）、维保数据到位；"
                                 "也可以问「指标口径表」看全部注册指标。"},
        {"type": "chips", "items": [
            {"label": "本期对账概览", "act": {"name": "query.metric", "params": {"metric_id": "Q-REC-01", "question": "本期对账概览"}}},
            {"label": "指标口径表", "act": {"name": "query.metric", "params": {"metric_id": "Q-META-01", "question": "指标口径表"}}},
            {"label": "哪些数据还没有", "act": {"name": "query.metric", "params": {"metric_id": "Q-META-01", "question": "哪些数据还没有"}}},
            {"label": "维保数据到位", "act": {"name": "query.metric", "params": {"metric_id": "Q-MNT-01", "question": "维保数据到位情况"}}}]},
    ]
    _audit(ctx, text, mid, True, reason)
    return _env("query", concl, blocks,
                    data={"metric_id": mid, "table": {"columns": ["缺项", "谁提供", "前置条件", "补后能答什么"], "rows": pending},
                          "params": {"question": text}},
                    basis={"rules": ["FR-A13-06", "FR-A13-07", "FR-A13-11", "FR-A13-15", "BR-12", "POC-96", "POC-97", "POC-98"],
                           "source": [m["name"] + "（注册制拒答）", "财务 / 经营部待确认清单"], "read_at": db.now()},
                    status={"metric_id": mid, "stat_type": "拒答", "available": False, "refused": True,
                            "refusal_reason": reason, "pending_count": len(pending), "as_of": db.now()})


def _rec_envelope(ctx: dict, text: str) -> dict:
    from . import recon, recon_real, recon_voucher
    real = recon_real.compute()
    if real:
        BLOCK, REVIEW, HINT = recon_real.BLOCK, recon_real.REVIEW, recon_real.HINT
        fin = recon_real._final(real)
        keep = [x for x in fin if not x["excluded"]]
        settle_rows = len(keep)
        tons = round(sum(x["final_weight"] for x in keep), 2)
        incl = round(sum(x["final_amount"] for x in keep), 2)
        diffs = real["diffs"]
        cnt = {lv: sum(1 for d in diffs if d["level"] == lv) for lv in (BLOCK, REVIEW, HINT)}
        open_block = sum(1 for d in diffs if d["level"] == BLOCK and d["key"] not in real["marks"])
        vs = recon_voucher.stats(real, {x["ship_no"] for x in keep})
        locked = bool(real["lock"])
        rows_total = len(real["stmt"]["rows"])
        run_id = real["run_id"]
        period = real["stmt"]["period"]
        source_label = "A04/A05 对账（真对账表当前结果）"
        concl = (f"本期对账（{period or '未写周期'}，{run_id}）：对账表 {rows_total} 行，差异 {len(diffs)} 处"
                 f"（阻断 {cnt[BLOCK]}、需复核 {cnt[REVIEW]}、提示 {cnt[HINT]}），阻断待处理 {open_block} 处；"
                 f"本期结算 {settle_rows} 行、{tons:.2f} 吨、含税应付 {incl:,.2f} 元；"
                 f"电子凭证 {vs['active']}/{vs['total']} 行生效（待转 {vs['pending']}、缺失 {vs['missing']}）；"
                 + ("已复核锁定" if locked else "未复核锁定") + "。")
    else:
        BLOCK, REVIEW, HINT = recon.BLOCK, recon.REVIEW, recon.HINT
        s = recon.compute()
        diffs = s["diffs"]
        cnt = {lv: sum(1 for d in diffs if d["level"] == lv) for lv in (BLOCK, REVIEW, HINT)}
        open_block = sum(1 for d in diffs if d["level"] == BLOCK)
        rows_total = len(s["stmt"])
        settle_rows = len(s["ledger"])
        period = f"{s['period'][0]} 至 {s['period'][1]}"
        tons = round(s["tons"], 2)
        # 样本口径不重算应付，只报样本确认记录与差异；金额字段显式标「样本未算」
        incl = None
        vs = {"active": len(s["ledger"]), "total": len(s["ledger"]), "pending": 0, "missing": 0}
        locked = bool(s["reviews"])
        source_label = "规则回归样本（当前未上传真对账表；演示口径）"
        concl = (f"本期对账（规则回归样本 {period}，非真表）：台账 {len(s['ledger'])} 趟、结算 {tons:.2f} 吨；"
                 f"承运商对账表 {rows_total} 行，差异 {len(diffs)} 处（阻断 {cnt[BLOCK]}、需复核 {cnt[REVIEW]}、提示 {cnt[HINT]}）；"
                 f"电子凭证：台账 {vs['active']}/{vs['total']} 趟已绑定确认记录（样本口径）。")
    C.step(ctx, "读对账结果", f"来源：{source_label}；对账表 {rows_total} 行、差异 {len(diffs)} 处（阻断 {cnt[BLOCK]} / 需复核 {cnt[REVIEW]} / 提示 {cnt[HINT]}）；"
                            f"本期结算 {settle_rows} 行、{tons:.2f} 吨；电子凭证 {vs['active']}/{vs['total']} 已生效")
    money_text = f"{incl:,.2f} 元" if incl is not None else "样本未算（仅真表口径计算）"
    blocks = [
        {"type": "kpis", "items": [
            C.kpi("对账表行数", rows_total, "行"),
            C.kpi("差异（阻断 / 需复核 / 提示）", f"{cnt[BLOCK]} / {cnt[REVIEW]} / {cnt[HINT]}", "处"),
            C.kpi("本期应付（含税）", f"{incl:,.2f}" if incl is not None else "—", "元" if incl is not None else ""),
            C.kpi("电子凭证覆盖", f"{vs['active']}/{vs['total']}", "行", "ok" if vs["active"] == vs["total"] else "warn"),
        ]},
        {"type": "kv", "title": "口径与来源", "items": [
            ["指标", "Q-REC-01 本期对账概览（实绩 / 演示口径）"],
            ["数据源", source_label],
            ["差异明细", f"阻断 {cnt[BLOCK]} 处（待处理 {open_block}）、需复核 {cnt[REVIEW]} 处、提示 {cnt[HINT]} 处"],
            ["结算", f"{settle_rows} 行 / {tons:.2f} 吨 / 含税应付 {money_text}；退补证行不进本期"],
            ["状态", "已复核锁定" if locked else "未复核锁定；阻断差异清零且电子凭证补齐后才能锁定"],
            ["说明", "数字来自对账模块确定性结果，不重算、不编造；电子凭证覆盖来自凭证台账。"]]},
        {"type": "note", "text": AS_OF_NOTE + " 想看逐条差异与凭证处理，回到对账话术「宏润第一期对账」。"},
    ]
    _audit(ctx, text, "Q-REC-01", False, "", {"source": source_label, "rows": rows_total})
    return _env("query", concl, blocks,
                    data={"metric_id": "Q-REC-01", "params": {"question": text},
                          "table": {"columns": ["项目", "值"], "rows": [
                              {"项目": "对账表行数", "值": rows_total}, {"项目": "差异合计", "值": len(diffs)},
                              {"项目": "阻断", "值": cnt[BLOCK]}, {"项目": "需复核", "值": cnt[REVIEW]},
                              {"项目": "提示", "值": cnt[HINT]}, {"项目": "本期结算行", "值": settle_rows},
                              {"项目": "结算吨数", "值": tons}, {"项目": "含税应付", "值": money_text}]}},
                    basis={"rules": ["Q-REC-01", "FR-A13-09", "FR-A13-15", "POC-94", "POC-95"],
                           "source": [source_label], "read_at": db.now()},
                    status={"metric_id": "Q-REC-01", "stat_type": "实绩", "available": True, "refused": False,
                            "open_block": open_block, "locked": locked, "as_of": db.now()})


def _doc_envelope(ctx: dict, text: str) -> dict:
    from . import doc
    res = doc.compute()
    tiers = res.get("tiers") or {}
    ok = int(tiers.get(R.TIER_OK, 0))
    rev = int(tiers.get(R.TIER_REVIEW, 0))
    reph = int(tiers.get(R.TIER_REPHOTO, 0))
    total = ok + rev + reph
    pct = lambda n: f"{(n / total * 100):.1f}%" if total else "—"
    C.step(ctx, "读回单批次", f"批次 {doc.SAMPLE}：共 {total} 趟 = 可确认 {ok} + 需复核 {rev} + 退回重拍 {reph}；比例来自 doc.compute")
    concl = (f"回单批次（样本批次 {doc.SAMPLE}）：共 {total} 趟，可确认 {ok} 趟（{pct(ok)}）、需复核 {rev} 趟（{pct(rev)}）、"
             f"退回重拍 {reph} 趟（{pct(reph)}）。")
    rows = [{"档位": "可确认", "趟数": ok, "占比": pct(ok)}, {"档位": "需复核", "趟数": rev, "占比": pct(rev)},
            {"档位": "退回重拍", "趟数": reph, "占比": pct(reph)}, {"档位": "合计", "趟数": total, "占比": "100.0%"}]
    blocks = [
        {"type": "kpis", "items": [C.kpi("本批总趟数", total, "趟"), C.kpi("可确认", ok, "趟", "ok"),
                                   C.kpi("需复核", rev, "趟", "warn" if rev else ""), C.kpi("退回重拍", reph, "趟", "bad" if reph else "")]},
        {"type": "table", "title": "回单批次处理情况（Q-DOC-01 · 实绩）", "columns": ["档位", "趟数", "占比"], "rows": rows},
        {"type": "note", "text": "口径：本批回单总趟数 = 可确认 + 需复核 + 退回重拍；数字来自 A04 单据规则机审，当前为样本批次。"
                                 "要看逐趟明细，问「今天回单批次」。"},
    ]
    _audit(ctx, text, "Q-DOC-01", False, "", {"batch": doc.SAMPLE, "total": total})
    return _env("query", concl, blocks,
                    data={"metric_id": "Q-DOC-01", "params": {"question": text},
                          "table": {"columns": ["档位", "趟数", "占比"], "rows": rows}},
                    basis={"rules": ["Q-DOC-01", "FR-A13-10", "FR-A13-15", "POC-94"], "source": ["A04 单据 doc.compute"], "read_at": db.now()},
                    status={"metric_id": "Q-DOC-01", "stat_type": "实绩", "available": True, "refused": False,
                            "batch": doc.SAMPLE, "as_of": db.now()})


def _flt_envelope(ctx: dict, text: str) -> dict:
    from . import vehicle
    today, days = C.today(), C.cfg()["expire_days"]
    roster = db.q("SELECT * FROM fleet_roster WHERE carrier=? ORDER BY plate", (seed.OWN,))
    vmap = {v["plate"]: v for v in db.q("SELECT * FROM vehicles WHERE carrier=?", (seed.OWN,))}
    total = len(roster)
    mock_rows = [r for r in roster if (r.get("source") or "") == "演示假数据" and r["collected"]]
    real = [r for r in roster if r["collected"] and (r.get("source") or "") != "演示假数据"]
    pending = [r for r in roster if not r["collected"]]
    complete = avail = busy_n = mock_avail = 0
    detail = []
    for r in real:
        v = vmap.get(r["plate"])
        if not v:
            detail.append({"车牌": r["plate"], "车型": "—", "司机": "—", "状态": r["status"], "档案结论": "档案缺失", "_tone": "bad"})
            continue
        a = vehicle.assess(v, today, days)
        is_busy = r["status"] == "运输中"
        can_use = not a["missing"] and not a["expiring"] and not is_busy
        if not a["missing"]:
            complete += 1
        if can_use:
            avail += 1
        if is_busy:
            busy_n += 1
        if can_use:
            why = "可用（档案口径）"
        elif is_busy:
            why = "运输中（不计可用）"
        elif a["missing"]:
            why = "缺 " + "、".join(a["missing"])
        else:
            why = "；".join(a["expiring"])
        detail.append({"车牌": r["plate"], "车型": v["model"] or "—", "司机": v["driver"] or "—",
                       "状态": r["status"], "档案结论": why, "_tone": "ok" if can_use else "warn"})
    for r in mock_rows:
        miss = [n for k, n in (("license_exp", "行驶证"), ("transport_exp", "道路运输证")) if not r.get(k)]
        exp = [n for k, n in (("license_exp", "行驶证"), ("transport_exp", "道路运输证"))
               if r.get(k) and r[k] < today]
        bad_model = "牵引车" not in (r.get("model") or "")
        busy = r["status"] == "运输中"
        can_use = not miss and not exp and not busy and not bad_model
        if can_use:
            mock_avail += 1
            why = "可用（演示假数据口径，待真实信息替换）"
        elif bad_model:
            why = f"车型不符（{r.get('model')}）"
        elif miss:
            why = "缺 " + "、".join(miss)
        elif exp:
            why = "；".join(exp) + "已过期"
        else:
            why = "运输中（不计可用）"
        detail.append({"车牌": r["plate"], "车型": r.get("model") or "—", "司机": r.get("driver") or "—",
                       "状态": r["status"], "档案结论": why, "_tone": "ok" if can_use else "warn"})
    avail_all = avail + mock_avail
    C.step(ctx, "读车队台账", f"自有车队台账 {total} 台：原表建档 {len(real)} 台、演示假数据 {len(mock_rows)} 台（待真实信息替换）、待车队收集 {len(pending)} 台（不默认可用）")
    C.step(ctx, "核对已建档车辆", f"原表建档资料齐全 {complete} 台、档案口径可用 {avail} 台、在途 {busy_n} 台；演示假数据可用 {mock_avail} 台")
    concl = (f"自有车队建档进度（Q-FLT-01）：台账 {total} 台，原表建档 {len(real)} 台、演示假数据 {len(mock_rows)} 台（按用户 12-26 指示先补假数据，真实信息到位后替换）、待收集 {len(pending)} 台；"
             f"档案口径可用（齐全、证照有效且空闲）{avail_all} 台（原表 {avail} 台 + 演示假数据 {mock_avail} 台）。"
             f"「可用」仅为档案口径，不代表调度可派结论。")
    blocks = [
        {"type": "kpis", "items": [C.kpi("车队台账", total, "台"), C.kpi("原表建档", len(real), "台", "ok"),
                                   C.kpi("演示假数据", len(mock_rows), "台", "warn"),
                                   C.kpi("待收集", len(pending), "台", "warn"), C.kpi("档案口径可用", avail_all, "台", "ok")]},
        {"type": "table", "title": f"车队档案明细（原表 {len(real)} 台 + 演示假数据 {len(mock_rows)} 台；其余 {len(pending)} 台待车队收集）",
         "columns": ["车牌", "车型", "司机", "状态", "档案结论"], "rows": detail, "max_rows": 10},
        {"type": "note", "text": f"口径：总台数 = 原表建档 + 演示假数据 + 待收集；可用 = 必填资料齐全、证照在 {today} 起 {days} 天内无到期/过期且不在运输中。"
                                 "演示假数据仅用于演示漏斗与建档进度，真实信息到位后整表替换并重算。仅档案口径，不输出「能派」；调度可派规则待确认。"},
    ]
    _audit(ctx, text, "Q-FLT-01", False, "", {"total": total, "real": len(real), "mock": len(mock_rows),
                                               "pending": len(pending), "available": avail_all})
    return _env("query", concl, blocks,
                    data={"metric_id": "Q-FLT-01", "params": {"question": text},
                          "table": {"columns": ["车牌", "车型", "司机", "状态", "档案结论"], "rows": detail}},
                    basis={"rules": ["Q-FLT-01", "FR-A13-10", "FR-A13-15", "POC-94"],
                           "source": ["A10 车队台账 fleet_roster", "车辆档案 vehicles"], "read_at": db.now()},
                    status={"metric_id": "Q-FLT-01", "stat_type": "实绩", "available": True, "refused": False,
                            "total": total, "collected": len(real), "mock": len(mock_rows), "pending": len(pending),
                            "available": avail_all, "as_of": db.now()})


def _ops_envelope(ctx: dict, text: str) -> dict:
    today = C.today()
    d0 = (date.fromisoformat(today) - timedelta(days=30)).isoformat()
    rows = db.q("SELECT * FROM tms_waybills WHERE carrier=? AND substr(start_at,1,10)>=? AND substr(start_at,1,10)<=? ORDER BY start_at",
                (seed.OWN, d0, today))
    plates = sorted({r["plate"] for r in rows})
    done = sum(1 for r in rows if r["status"] == "已完成")
    transit = sum(1 for r in rows if r["status"] == "运输中")
    bad = sum(1 for r in rows if r["status"] == "异常")
    C.step(ctx, "读模拟运输系统", f"自有车队（{seed.OWN}）近 30 天（{d0} 至 {today}）运单 {len(rows)} 条：有运单车辆 {len(plates)} 台、"
                              f"已完成 {done}、在途 {transit}、异常 {bad}（模拟数据，待接真接口）")
    concl = (f"自有车队运行概览（Q-OPS-01，近 30 天 {d0} 至 {today}，模拟运输系统）：有运单车辆 {len(plates)} 台、"
             f"已完成趟次 {done} 趟、在途 {transit} 趟、异常 {bad} 趟（共 {len(rows)} 条）。"
             f"数据为模拟 TMS 当前数据，待接真接口。")
    by_plate: dict[str, dict] = {}
    for r in rows:
        p = by_plate.setdefault(r["plate"], {"车牌": r["plate"], "运单数": 0, "已完成": 0, "在途": 0, "异常": 0, "_tone": ""})
        p["运单数"] += 1
        if r["status"] == "已完成":
            p["已完成"] += 1
        elif r["status"] == "运输中":
            p["在途"] += 1
        elif r["status"] == "异常":
            p["异常"] += 1
            p["_tone"] = "warn"
    blocks = [
        {"type": "kpis", "items": [C.kpi("有运单车辆", len(plates), "台"), C.kpi("已完成趟次", done, "趟", "ok"),
                                   C.kpi("在途", transit, "趟", "warn" if transit else ""), C.kpi("异常", bad, "趟", "bad" if bad else "")]},
        {"type": "table", "title": "自有车队运行（按车汇总；模拟数据 / 待接真接口）",
         "columns": ["车牌", "运单数", "已完成", "在途", "异常"], "rows": list(by_plate.values()), "max_rows": 10},
        {"type": "note", "tone": "warn", "text": "这是模拟运输系统的当前数据，只用于演示口径与交互；真实 TMS 只读接口接通后再替换为实绩。"},
    ]
    _audit(ctx, text, "Q-OPS-01", False, "", {"plates": len(plates), "done": done, "transit": transit})
    return _env("query", concl, blocks,
                    data={"metric_id": "Q-OPS-01", "params": {"question": text},
                          "table": {"columns": ["车牌", "运单数", "已完成", "在途", "异常"], "rows": list(by_plate.values())}},
                    basis={"rules": ["Q-OPS-01", "FR-A13-10", "FR-A13-15", "POC-94", "POC-100"],
                           "source": ["模拟运输系统 tms_waybills（待接真接口）"], "read_at": db.now()},
                    status={"metric_id": "Q-OPS-01", "stat_type": "实绩（模拟）", "available": True, "refused": False,
                            "window": [d0, today], "as_of": db.now()})


def _mnt_envelope(ctx: dict, text: str) -> dict:
    from . import maint
    rd = maint.readiness()
    C.step(ctx, "读维保到位台账", f"{rd['total']} 类原始资料：已提供 {rd['ready']} 项、待甲方下月提供 {rd['pending']} 项；一期不做维保合理性模型")
    concl = (f"维保数据到位（Q-MNT-01）：应到位 {rd['total']} 类原始维保资料，当前已提供 {rd['ready']} 项、"
             f"待甲方下月（2027-01）提供 {rd['pending']} 项；维保智能体检核（配件是否真坏、价格是否合理）列为二期，"
             f"首期不做深度核验模型，待原始单据 / 照片 / 里程到位后再评估可行性。")
    rows = [{"编号": i["id"], "资料类别": i["name"], "到位状态": i["status"], "责任方": i["owner"],
             "计划到位": i["due"], "是否必需": "是" if i["required"] else "否",
             "_tone": "ok" if i["status"] == "已提供" else "warn"} for i in rd["items"]]
    blocks = [
        {"type": "kpis", "items": [C.kpi("应到位资料", rd["total"], "类"), C.kpi("已提供", rd["ready"], "项", "warn" if not rd["ready"] else "ok"),
                                   C.kpi("待甲方下月提供", rd["pending"], "项", "warn")]},
        {"type": "table", "title": "维保原始资料到位清单（真实数据待甲方下月提供；当前演练样例不混入）",
         "columns": ["编号", "资料类别", "到位状态", "责任方", "计划到位", "是否必需"], "rows": rows},
        {"type": "note", "tone": "warn", "text": "阶段边界：一期只做资料到位跟踪、工单字段 / 结构事实校验与绕车检查辅助初标；"
                                                "维保智能体检核与部件磨损 / 价格模型为二期规划，待下月数据到位后评估可行性。"},
        {"type": "chips", "items": [{"label": "看维保事实校验与绕车检查", "ask": "车辆维保档案和绕车检查", "intent": "vehicle"}]},
    ]
    _audit(ctx, text, "Q-MNT-01", False, "", {"ready": rd["ready"], "total": rd["total"]})
    return _env("query", concl, blocks,
                    data={"metric_id": "Q-MNT-01", "params": {"question": text},
                          "table": {"columns": ["编号", "资料类别", "到位状态", "计划到位"], "rows": rows}},
                    basis={"rules": ["Q-MNT-01", "VEH-009", "VEH-012", "FR-A13-19", "POC-94", "POC-101"],
                           "source": ["A11 维保资料到位台账（待甲方下月提供）"], "read_at": db.now()},
                    status={"metric_id": "Q-MNT-01", "stat_type": "状态", "available": True, "refused": False,
                            "ready": rd["ready"], "total": rd["total"], "as_of": db.now()})


# —— v0.31 全量拟真：财务口径 / 单车线路 / 出勤能耗维保（DD-POC-114/115） ——
SIM_NOTE = ("模拟测算（非真账）：按前期调研与 12-26 经营问数头脑风暴倒推，由 55 台自有车 2026-12-01 至 2026-12-24 "
            "（24 天）确定性台账 sim_vehicle_month 生成；账账相符（毛利 = 收入 − 各项成本），真实财务 / TMS / 能耗数据到位后整表替换。")
SIM_RULES = ["Q-FIN-01", "Q-UNIT-01", "Q-OPS-02", "FR-A13-09", "FR-A13-11", "FR-A13-15", "POC-94", "POC-101"]
SIM_SOURCE = ["sim_vehicle_month 模拟台账（55 台车 · 2026-12-01 至 2026-12-24）", "前期调研 + 经营问数头脑风暴倒推"]


def _sim_where(text: str) -> tuple[str, tuple]:
    m = re.search(r"临[A-Z]\s?[0-9A-Z]{5,6}", text or "")
    if m:
        return "WHERE plate=?", (m.group(0).replace(" ", ""),)
    for w in ("都安", "田东", "锦鑫", "临海市港", "百山市", "海港市", "龙城市", "崇山市", "平果", "铁山港", "新宁市"):
        if w in (text or ""):
            return "WHERE project LIKE ?", (f"%{w}%",)
    return "", ()


def _sim_agg(where: str, args: tuple) -> dict:
    row = db.one(
        "SELECT COUNT(*) AS vehicles, COALESCE(SUM(work_days),0) AS work_days, COALESCE(SUM(trips),0) AS trips, "
        "COALESCE(SUM(loaded_t),0) AS loaded_t, COALESCE(SUM(loaded_km),0) AS loaded_km, "
        "COALESCE(SUM(empty_km),0) AS empty_km, COALESCE(SUM(revenue),0) AS revenue, "
        "COALESCE(SUM(energy_cost),0) AS energy_cost, COALESCE(SUM(maint_cost),0) AS maint_cost, "
        "COALESCE(SUM(wage_cost),0) AS wage_cost, COALESCE(SUM(toll_cost),0) AS toll_cost, "
        "COALESCE(SUM(fixed_cost),0) AS fixed_cost, COALESCE(SUM(mgmt_cost),0) AS mgmt_cost, "
        "COALESCE(SUM(total_cost),0) AS total_cost, COALESCE(SUM(gross_profit),0) AS gross_profit, "
        "COALESCE(SUM(receivable),0) AS receivable, COALESCE(SUM(settled),0) AS settled "
        f"FROM sim_vehicle_month {where}", args) or {}
    return {k: (int(v or 0) if k in ("vehicles", "work_days", "trips") else round(float(v or 0), 2))
            for k, v in row.items()}


def _wan(v: float) -> str:
    return f"{v / 10000:,.2f}"


def _pct(a: float, b: float) -> str:
    return f"{(a / b * 100):.2f}%" if b else "—"


def _fin_envelope(ctx: dict, text: str) -> dict:
    simdata.ensure()
    s = _sim_agg("", ())
    rev, cost, gp = s["revenue"], s["total_cost"], s["gross_profit"]
    margin = gp / rev * 100 if rev else 0.0
    tax = round(max(gp, 0.0) * 0.25, 2)
    net = round(gp - tax, 2)
    items = [("电费（充电）", s["energy_cost"]), ("维保", s["maint_cost"]), ("司机工资", s["wage_cost"]),
             ("通行费", s["toll_cost"]), ("固定成本（折旧 / 电池 / 保险等）", s["fixed_cost"]),
             ("管理费", s["mgmt_cost"])]
    cost_rows = [{"成本项": k, "金额（元）": f"{v:,.2f}", "占收入": _pct(v, rev)} for k, v in items]
    cost_rows.append({"成本项": "营业成本合计", "金额（元）": f"{cost:,.2f}", "占收入": _pct(cost, rev)})
    pl_rows = [{"项目": "营业收入", "金额（元）": f"{rev:,.2f}", "说明": "去程运价 × 载重吨 + 回程配货收入"},
               {"项目": "营业成本", "金额（元）": f"{cost:,.2f}", "说明": "电费 + 维保 + 工资 + 通行费 + 固定成本 + 管理费"},
               {"项目": "毛利", "金额（元）": f"{gp:,.2f}", "说明": f"毛利率 {margin:.2f}% = 毛利 ÷ 收入"},
               {"项目": "模拟所得税（25%）", "金额（元）": f"{tax:,.2f}", "说明": "毛利为正时按 25% 估算，非正式税务口径"},
               {"项目": "净利润", "金额（元）": f"{net:,.2f}", "说明": f"净利率 {_pct(net, rev)}"},
               {"项目": "应收账款", "金额（元）": f"{s['receivable']:,.2f}", "说明": f"占收入 {_pct(s['receivable'], rev)}"},
               {"项目": "已结算金额", "金额（元）": f"{s['settled']:,.2f}", "说明": f"结算率 {_pct(s['settled'], rev)}"}]
    top = db.q("SELECT plate, project, revenue, total_cost, gross_profit FROM sim_vehicle_month "
               "ORDER BY gross_profit DESC LIMIT 10")
    low = db.q("SELECT plate, project, revenue, total_cost, gross_profit FROM sim_vehicle_month "
               "ORDER BY gross_profit ASC LIMIT 3")
    top_rows = [{"车牌": r["plate"], "线路": r["project"], "收入（元）": f"{r['revenue']:,.2f}",
                 "成本（元）": f"{r['total_cost']:,.2f}", "毛利（元）": f"{r['gross_profit']:,.2f}",
                 "_tone": "bad" if r["gross_profit"] < 0 else "ok"} for r in top + low]
    C.step(ctx, "读模拟月度台账", f"55 台车 2026-12-01 至 12-24 共 {s['trips']} 趟、载重 {s['loaded_t']:,.2f} 吨、收入 {_wan(rev)} 万元、"
                              f"成本 {_wan(cost)} 万元、毛利 {_wan(gp)} 万元（{margin:.2f}%）、应收 {_wan(s['receivable'])} 万元")
    concl = (f"财务口径（模拟测算 · 非真账，55 台车 2026-12-01 至 12-24）：营业收入 {_wan(rev)} 万元、营业成本 {_wan(cost)} 万元、"
             f"毛利 {_wan(gp)} 万元（毛利率 {margin:.2f}%）、模拟净利润 {_wan(net)} 万元；应收 {_wan(s['receivable'])} 万元、"
             f"结算率 {_pct(s['settled'], rev)}。成本大头为固定成本、司机工资与电费；真实财务授权到位后整表替换。")
    blocks = [
        {"type": "note", "tone": "warn", "text": SIM_NOTE},
        {"type": "kpis", "items": [C.kpi("营业收入", _wan(rev), "万元"),
                                   C.kpi("营业成本", _wan(cost), "万元"),
                                   C.kpi("毛利", _wan(gp), "万元", "ok" if gp >= 0 else "bad"),
                                   C.kpi("毛利率", f"{margin:.2f}", "%", "ok" if margin >= 0 else "bad"),
                                   C.kpi("模拟净利润", _wan(net), "万元", "ok" if net >= 0 else "bad")]},
        {"type": "table", "title": "利润表式汇总（Q-FIN-01 · 模拟测算）",
         "columns": ["项目", "金额（元）", "说明"], "rows": pl_rows},
        {"type": "table", "title": "成本结构（占收入比）", "columns": ["成本项", "金额（元）", "占收入"], "rows": cost_rows},
        {"type": "fold", "title": "单车毛利排行与真账待核清单", "blocks": [
            {"type": "table", "title": "毛利最高 10 台与最低 3 台（点下方芯片可按车牌下钻 Q-UNIT-01）",
             "columns": ["车牌", "线路", "收入（元）", "成本（元）", "毛利（元）"], "rows": top_rows},
            {"type": "table", "title": f"真账待核清单（{len(PENDING_ROWS)} 项；当前已用模拟测算应答）",
             "columns": ["缺项", "谁提供", "前置条件", "补后能答什么"], "rows": PENDING_ROWS[:4]},
        ]},
        {"type": "chips", "items": [
            {"label": "看单车与线路毛利", "act": {"name": "query.metric", "params": {"metric_id": "Q-UNIT-01", "question": "单车和线路毛利 单公里成本"}}},
            {"label": "看出勤率空驶率能耗维保", "act": {"name": "query.metric", "params": {"metric_id": "Q-OPS-02", "question": "出勤率 空驶率 百公里能耗 维保成本"}}},
            {"label": "指标口径表", "act": {"name": "query.metric", "params": {"metric_id": "Q-META-01", "question": "指标口径表"}}},
        ]},
    ]
    _audit(ctx, text, "Q-FIN-01", False, "模拟测算（非真账）", {"revenue": rev, "gross_profit": gp})
    return _env("query", concl, blocks,
                data={"metric_id": "Q-FIN-01", "params": {"question": text},
                      "table": {"columns": ["项目", "金额（元）", "说明"], "rows": pl_rows},
                      "simulated": True, "period": list(simdata.PERIOD)},
                basis={"rules": SIM_RULES, "source": SIM_SOURCE, "read_at": db.now()},
                status={"metric_id": "Q-FIN-01", "stat_type": "模拟测算", "available": True, "refused": False,
                        "simulated": True, "disclaimer": "模拟测算（非真账）", "period": list(simdata.PERIOD),
                        "as_of": db.now()})


def _unit_envelope(ctx: dict, text: str) -> dict:
    simdata.ensure()
    where, args = _sim_where(text)
    plate_m = re.search(r"临[A-Z]\s?[0-9A-Z]{5,6}", text or "")
    plate = plate_m.group(0).replace(" ", "") if plate_m else None
    s = _sim_agg(where, args)
    if s["vehicles"] == 0:
        raise writes.Denied(f"模拟台账里没有找到「{plate or text[:12]}」，可用车牌如 临A60301D–临A60355D，或按线路问「海港市码头→都安 单公里成本」")
    km = s["loaded_km"] + s["empty_km"]
    unit_km_cost = s["total_cost"] / km if km else 0.0
    unit_km_gp = s["gross_profit"] / km if km else 0.0
    unit_t_cost = s["total_cost"] / s["loaded_t"] if s["loaded_t"] else 0.0
    unit_t_gp = s["gross_profit"] / s["loaded_t"] if s["loaded_t"] else 0.0
    unit_trip_gp = s["gross_profit"] / s["trips"] if s["trips"] else 0.0
    margin = s["gross_profit"] / s["revenue"] * 100 if s["revenue"] else 0.0
    lanes = db.q(
        "SELECT lane, project, COUNT(*) AS vehicles, SUM(trips) AS trips, SUM(loaded_t) AS loaded_t, "
        "SUM(revenue) AS revenue, SUM(total_cost) AS total_cost, SUM(gross_profit) AS gross_profit, "
        f"SUM(loaded_km + empty_km) AS km FROM sim_vehicle_month {where} GROUP BY lane, project ORDER BY revenue DESC", args)
    lane_rows = [{"线路": r["project"], "车辆数": r["vehicles"], "趟次": r["trips"],
                  "载重（吨）": f"{r['loaded_t']:,.1f}", "收入（元）": f"{r['revenue']:,.2f}",
                  "总成本（元）": f"{r['total_cost']:,.2f}", "毛利（元）": f"{r['gross_profit']:,.2f}",
                  "单公里成本": f"{(r['total_cost'] / r['km']):.2f}" if r["km"] else "—",
                  "单吨毛利": f"{(r['gross_profit'] / r['loaded_t']):.2f}" if r["loaded_t"] else "—",
                  "_tone": "bad" if r["gross_profit"] < 0 else "ok"} for r in lanes]
    vrows_raw = db.q(
        "SELECT * FROM sim_vehicle_month " + where + " ORDER BY gross_profit DESC LIMIT 10", args)
    vrows = [{"车牌": r["plate"], "线路": r["project"], "趟次": r["trips"],
              "载重（吨）": f"{r['loaded_t']:,.1f}", "收入（元）": f"{r['revenue']:,.2f}",
              "总成本（元）": f"{r['total_cost']:,.2f}", "毛利（元）": f"{r['gross_profit']:,.2f}",
              "单公里成本": f"{(r['total_cost'] / (r['loaded_km'] + r['empty_km'])):.2f}" if (r["loaded_km"] + r["empty_km"]) else "—",
              "_tone": "bad" if r["gross_profit"] < 0 else "ok"} for r in vrows_raw]
    scope = f"车牌 {plate}" if plate else ("已按话里的线路筛选" if where else "55 台自有车全部")
    C.step(ctx, "按车/线路归集成本", f"{scope}：{s['vehicles']} 台、{s['trips']} 趟、总里程 {km:,.1f} km、载重 {s['loaded_t']:,.1f} 吨；"
                              f"单公里成本 {unit_km_cost:.2f} 元/km、单吨毛利 {unit_t_gp:.2f} 元/吨、毛利率 {margin:.2f}%（模拟测算）")
    concl = (f"单车与线路毛利（模拟测算 · 非真账，{scope}）：单公里成本 {unit_km_cost:.2f} 元/km、单公里毛利 {unit_km_gp:.2f} 元/km；"
             f"单吨成本 {unit_t_cost:.2f} 元/吨、单吨毛利 {unit_t_gp:.2f} 元/吨；单趟毛利 {unit_trip_gp:.2f} 元；"
             f"收入 {_wan(s['revenue'])} 万元、成本 {_wan(s['total_cost'])} 万元、毛利 {_wan(s['gross_profit'])} 万元（毛利率 {margin:.2f}%）。")
    rank_row, rank_label = None, None
    if any(w in (text or "") for w in ("最亏", "亏得最多", "亏损最多", "毛利最低")):
        rank_label = "亏得最多"
        rank_row = db.one("SELECT * FROM sim_vehicle_month " + (where or "") + " ORDER BY gross_profit ASC LIMIT 1", args) if where else db.one("SELECT * FROM sim_vehicle_month ORDER BY gross_profit ASC LIMIT 1")
    elif any(w in (text or "") for w in ("最赚钱", "赚得最多", "赚钱排行", "单车毛利排行", "单车排行", "毛利最高", "哪台车最赚", "哪个车最赚")):
        rank_label = "最赚钱"
        rank_row = db.one("SELECT * FROM sim_vehicle_month " + (where or "") + " ORDER BY gross_profit DESC LIMIT 1", args) if where else db.one("SELECT * FROM sim_vehicle_month ORDER BY gross_profit DESC LIMIT 1")
    if rank_row:
        concl += f"{scope}中{rank_label}的车是 {rank_row['plate']}（{rank_row['project']}）：毛利 {rank_row['gross_profit']:,.2f} 元、收入 {rank_row['revenue']:,.2f} 元、单公里成本 {(rank_row['total_cost'] / (rank_row['loaded_km'] + rank_row['empty_km'])):.2f} 元/km。"
    blocks = [
        {"type": "note", "tone": "warn", "text": SIM_NOTE},
        {"type": "kpis", "items": [C.kpi("单公里成本", f"{unit_km_cost:.2f}", "元/km"),
                                   C.kpi("单吨毛利", f"{unit_t_gp:.2f}", "元/吨", "ok" if unit_t_gp >= 0 else "bad"),
                                   C.kpi("单趟毛利", f"{unit_trip_gp:.2f}", "元", "ok" if unit_trip_gp >= 0 else "bad"),
                                   C.kpi("毛利率", f"{margin:.2f}", "%", "ok" if margin >= 0 else "bad")]},
        {"type": "table", "title": f"分线路单公里成本与毛利（{scope} · Q-UNIT-01 · 模拟测算）",
         "columns": ["线路", "车辆数", "趟次", "载重（吨）", "收入（元）", "总成本（元）", "毛利（元）", "单公里成本", "单吨毛利"],
         "rows": lane_rows},
    ]
    if rank_row:
        rr = rank_row
        blocks.append({"type": "kv", "title": f"{rank_label}的车（{rr['plate']} · {rr['project']} · 模拟测算）", "items": [
            ["车牌 / 线路", f"{rr['plate']} · {rr['project']}"],
            ["收入 / 总成本 / 毛利", f"{rr['revenue']:,.2f} / {rr['total_cost']:,.2f} / {rr['gross_profit']:,.2f} 元"],
            ["趟次 / 载重 / 里程", f"{rr['trips']} 趟 / {rr['loaded_t']:,.1f} 吨 / 重载 {rr['loaded_km']:,.1f} km + 空驶 {rr['empty_km']:,.1f} km"],
            ["单公里成本 / 单吨毛利", f"{(rr['total_cost'] / (rr['loaded_km'] + rr['empty_km'])):.2f} 元/km / {(rr['gross_profit'] / rr['loaded_t']):.2f} 元/吨"],
            ["说明", "52 台模拟台账中按毛利排序取第 1 名（非真账，真实数据到位后重算）"]]})
    if plate:
        r = db.one("SELECT * FROM sim_vehicle_month WHERE plate=?", (plate,))
        vkm = r["loaded_km"] + r["empty_km"]
        blocks.append({"type": "kv", "title": f"{plate} 单车台账（{r['project']} · 模拟测算）", "items": [
            ["车型 / 载重", f"{r['model']} · {r['cap_t']:.0f} 吨"],
            ["出勤 / 趟次", f"{r['work_days']} 天 / {r['trips']} 趟"],
            ["载重 / 里程", f"{r['loaded_t']:,.2f} 吨；重载 {r['loaded_km']:,.1f} km + 空驶 {r['empty_km']:,.1f} km = {vkm:,.1f} km"],
            ["收入 / 成本 / 毛利", f"{r['revenue']:,.2f} / {r['total_cost']:,.2f} / {r['gross_profit']:,.2f} 元"],
            ["成本分项", f"电费 {r['energy_cost']:,.2f}、维保 {r['maint_cost']:,.2f}、工资 {r['wage_cost']:,.2f}、"
                        f"通行费 {r['toll_cost']:,.2f}、固定 {r['fixed_cost']:,.2f}、管理 {r['mgmt_cost']:,.2f} 元"],
            ["单公里成本 / 单吨毛利", f"{(r['total_cost'] / vkm):.2f} 元/km / {(r['gross_profit'] / r['loaded_t']):.2f} 元/吨"],
            ["应收 / 已结", f"{r['receivable']:,.2f} / {r['settled']:,.2f} 元"]]})
    blocks.append({"type": "fold", "title": f"单车明细（毛利前 10 台）", "blocks": [
        {"type": "table", "title": "单车毛利（点下方芯片换单车或看汇总）",
         "columns": ["车牌", "线路", "趟次", "载重（吨）", "收入（元）", "总成本（元）", "毛利（元）", "单公里成本"], "rows": vrows}]})
    chips = []
    if plate:
        chips.append({"label": "看全车队单车线路汇总", "act": {"name": "query.metric", "params": {"metric_id": "Q-UNIT-01", "question": "单车和线路毛利 单公里成本"}}})
    else:
        chips += [{"label": "看 临A60301D 单车", "act": {"name": "query.metric", "params": {"metric_id": "Q-UNIT-01", "question": "临A60301D 单车毛利 单公里成本"}}},
                  {"label": "看 海港市码头→都安 线路", "act": {"name": "query.metric", "params": {"metric_id": "Q-UNIT-01", "question": "海港市码头到都安 线路毛利 单公里成本"}}}]
    chips += [{"label": "财务口径收入成本", "act": {"name": "query.metric", "params": {"metric_id": "Q-FIN-01", "question": "财务口径收入成本毛利利润"}}},
              {"label": "出勤率空驶率能耗维保", "act": {"name": "query.metric", "params": {"metric_id": "Q-OPS-02", "question": "出勤率 空驶率 百公里能耗 维保成本"}}}]
    blocks.append({"type": "chips", "items": chips})
    _audit(ctx, text, "Q-UNIT-01", False, "模拟测算（非真账）", {"plate": plate, "vehicles": s["vehicles"]})
    return _env("query", concl, blocks,
                data={"metric_id": "Q-UNIT-01", "params": {"question": text, "plate": plate},
                      "table": {"columns": ["线路", "车辆数", "趟次", "收入（元）", "总成本（元）", "毛利（元）", "单公里成本"], "rows": lane_rows},
                      "simulated": True},
                basis={"rules": SIM_RULES, "source": SIM_SOURCE, "read_at": db.now()},
                status={"metric_id": "Q-UNIT-01", "stat_type": "模拟测算", "available": True, "refused": False,
                        "simulated": True, "disclaimer": "模拟测算（非真账）", "plate": plate, "vehicles": s["vehicles"],
                        "unit_km_cost": round(unit_km_cost, 2), "unit_t_margin": round(unit_t_gp, 2), "as_of": db.now()})


def _ops2_envelope(ctx: dict, text: str) -> dict:
    simdata.ensure()
    s = _sim_agg("", ())
    vehicles = s["vehicles"] or 55
    attendance = s["work_days"] / (vehicles * simdata.DAYS) * 100 if vehicles else 0.0
    km = s["loaded_km"] + s["empty_km"]
    empty_rate = s["empty_km"] / km * 100 if km else 0.0
    kwh = s["energy_cost"] / simdata.ELEC_PRICE
    kwh100 = kwh / km * 100 if km else 0.0
    maint_km = s["maint_cost"] / km if km else 0.0
    lanes = db.q(
        "SELECT lane, project, COUNT(*) AS vehicles, SUM(work_days) AS work_days, SUM(loaded_km) AS loaded_km, "
        "SUM(empty_km) AS empty_km, SUM(energy_cost) AS energy_cost, SUM(maint_cost) AS maint_cost, SUM(trips) AS trips "
        "FROM sim_vehicle_month GROUP BY lane, project ORDER BY SUM(empty_km) DESC")
    lane_rows, lane_stats = [], []
    for r in lanes:
        lkm = r["loaded_km"] + r["empty_km"]
        er = (r["empty_km"] / lkm * 100) if lkm else 0.0
        lane_stats.append({"project": r["project"], "rate": er, "empty_km": r["empty_km"], "km": lkm,
                           "trips": r["trips"], "vehicles": r["vehicles"]})
        lane_rows.append({
            "线路": r["project"], "车辆数": r["vehicles"],
            "出勤率": f"{(r['work_days'] / (r['vehicles'] * simdata.DAYS) * 100):.2f}%",
            "空驶率": f"{er:.2f}%" if lkm else "—",
            "百公里能耗": f"{(r['energy_cost'] / simdata.ELEC_PRICE / lkm * 100):.1f}" if lkm else "—",
            "维保成本（元）": f"{r['maint_cost']:,.2f}",
            "单公里维保": f"{(r['maint_cost'] / lkm):.4f}" if lkm else "—",
            "趟次": r["trips"]})
    metric_rows = [
        {"指标": "出勤率", "数值": f"{attendance:.2f}%", "口径 / 公式": f"Σ出勤车日 {s['work_days']:,} ÷（{vehicles} 台 × {simdata.DAYS} 天）"},
        {"指标": "空驶率", "数值": f"{empty_rate:.2f}%", "口径 / 公式": f"空驶 {s['empty_km']:,.1f} km ÷ 总里程 {km:,.1f} km"},
        {"指标": "百公里能耗", "数值": f"{kwh100:.1f} kWh/100km", "口径 / 公式": f"耗电 {kwh:,.0f} 度（电费 {_wan(s['energy_cost'])} 万元 ÷ 0.75 元/度）÷ 总里程 {km:,.1f} km × 100"},
        {"指标": "维保成本", "数值": f"{_wan(s['maint_cost'])} 万元", "口径 / 公式": f"Σ维保金额；单公里维保 {maint_km:.4f} 元/km"},
    ]
    C.step(ctx, "按 55 台车 24 天模拟台账算运营效率",
           f"出勤车日 {s['work_days']:,} /（{vehicles}×{simdata.DAYS}）={attendance:.2f}%；空驶率 {empty_rate:.2f}%；"
           f"百公里能耗 {kwh100:.1f} kWh/100km；维保成本 {_wan(s['maint_cost'])} 万元（单公里 {maint_km:.4f} 元/km）")
    top_empty = max(lane_stats, key=lambda x: x["rate"]) if lane_stats else None
    top_txt = ""
    if top_empty:
        top_txt = (f"空驶率最高的线路是 {top_empty['project']}（空驶率 {top_empty['rate']:.2f}%，"
                   f"空驶 {top_empty['empty_km']:,.1f} km ÷ 总里程 {top_empty['km']:,.1f} km，{top_empty['vehicles']} 台 {top_empty['trips']} 趟）")
    concl = (f"车队运营效率（模拟测算 · 非真账，55 台车 2026-12-01 至 12-24）：出勤率 {attendance:.2f}%、空驶率 {empty_rate:.2f}%、"
             f"百公里能耗 {kwh100:.1f} kWh/100km、维保成本 {_wan(s['maint_cost'])} 万元（单公里维保 {maint_km:.4f} 元/km）；"
             + (f"{top_txt}；" if top_txt else "") + "真实 GPS / 充电 / 维保数据接入后替换。")
    blocks = [
        {"type": "note", "tone": "warn", "text": SIM_NOTE},
        *([{"type": "kv", "title": "空驶率最高的线路（模拟测算）", "items": [
            ["线路", top_empty["project"]],
            ["空驶率", f"{top_empty['rate']:.2f}%"],
            ["空驶里程 / 总里程", f"{top_empty['empty_km']:,.1f} km / {top_empty['km']:,.1f} km"],
            ["车辆 / 趟次", f"{top_empty['vehicles']} 台 / {top_empty['trips']} 趟"],
            ["说明", "按分线路空驶里程 ÷（重载 + 空驶里程）降序取第 1 条；真实 GPS 数据接入后重算"]]}] if top_empty and any(w in (text or "") for w in ("空驶率最高", "哪条线路空驶率", "哪个线路空驶率", "空驶率")) else []),
        {"type": "kpis", "items": [C.kpi("出勤率", f"{attendance:.2f}", "%", "ok" if attendance >= 70 else "warn"),
                                   C.kpi("空驶率", f"{empty_rate:.2f}", "%", "warn" if empty_rate > 35 else ""),
                                   C.kpi("百公里能耗", f"{kwh100:.1f}", "kWh/100km"),
                                   C.kpi("维保成本", _wan(s["maint_cost"]), "万元")]},
        {"type": "table", "title": "车队运营效率总表（Q-OPS-02 · 模拟测算）", "columns": ["指标", "数值", "口径 / 公式"], "rows": metric_rows},
        {"type": "table", "title": "分线路运营效率（空驶率从高到低）",
         "columns": ["线路", "车辆数", "出勤率", "空驶率", "百公里能耗", "维保成本（元）", "单公里维保", "趟次"],
         "rows": lane_rows},
        {"type": "chips", "items": [
            {"label": "看单车与线路毛利", "act": {"name": "query.metric", "params": {"metric_id": "Q-UNIT-01", "question": "单车和线路毛利 单公里成本"}}},
            {"label": "财务口径收入成本", "act": {"name": "query.metric", "params": {"metric_id": "Q-FIN-01", "question": "财务口径收入成本毛利利润"}}},
            {"label": "指标口径表", "act": {"name": "query.metric", "params": {"metric_id": "Q-META-01", "question": "指标口径表"}}},
        ]},
    ]
    _audit(ctx, text, "Q-OPS-02", False, "模拟测算（非真账）", {"attendance": round(attendance, 2), "empty_rate": round(empty_rate, 2)})
    return _env("query", concl, blocks,
                data={"metric_id": "Q-OPS-02", "params": {"question": text},
                      "table": {"columns": ["指标", "数值", "口径 / 公式"], "rows": metric_rows},
                      "simulated": True},
                basis={"rules": SIM_RULES, "source": SIM_SOURCE, "read_at": db.now()},
                status={"metric_id": "Q-OPS-02", "stat_type": "模拟测算", "available": True, "refused": False,
                        "simulated": True, "disclaimer": "模拟测算（非真账）", "attendance": round(attendance, 2),
                        "empty_rate": round(empty_rate, 2), "kwh100": round(kwh100, 1),
                        "maint_cost": round(s["maint_cost"], 2), "as_of": db.now()})


def _ky_envelope(ctx: dict, text: str, p: dict) -> dict:
    env = calc.query_env(ctx, p)
    env["blocks"] = list(env.get("blocks") or []) + [
        {"type": "note", "text": "指标 Q-KY-01 可研四组合利润（估算，沿用 A03 可研测算口径；四组合黄金数 27.59 / 53.85 / 25.75 / 33.54 万元不变）；"
                                 "公式与代入在 A03 快照里，下钻不重算；可研复算不是正式对外报价。"}]
    env.setdefault("basis", {})["rules"] = ["Q-KY-01", "FR-A13-09", "FR-A13-10", "FR-A13-13", "FR-A13-15", "POC-94"]
    env.setdefault("status", {}).update({"metric_id": "Q-KY-01", "stat_type": "估算", "available": True, "refused": False,
                                         "as_of": db.now(), "truth_type": "估算", "data_time": db.now(),
                                         "source": ["A03 / 可研引擎 engine_keyan.py"]})
    _audit(ctx, text, "Q-KY-01", False, "", {"snapshot": (env.get("data") or {}).get("snapshot")})
    return env


def answer(ctx: dict, text: str, p: Optional[dict] = None, metric_id: Optional[str] = None) -> dict:
    p = dict(p or {})
    mid = metric_id or pick_metric(text, p)
    if mid == "Q-KY-01":
        return _ky_envelope(ctx, text, p)
    if mid == "Q-KY-02":
        return calc.calc_env(ctx, p)
    if mid == "Q-META-01":
        gap = any(w in (text or "") for w in ("哪些数据还没有", "缺什么数据", "缺哪些数据", "数据缺口", "待核清单", "真账"))
        return _meta_envelope(ctx, text, gap)
    if mid == "Q-REC-01":
        return _rec_envelope(ctx, text)
    if mid == "Q-DOC-01":
        return _doc_envelope(ctx, text)
    if mid == "Q-FLT-01":
        return _flt_envelope(ctx, text)
    if mid == "Q-OPS-01":
        return _ops_envelope(ctx, text)
    if mid == "Q-MNT-01":
        return _mnt_envelope(ctx, text)
    if mid == "Q-UNIT-01":
        return _unit_envelope(ctx, text)
    if mid == "Q-OPS-02":
        return _ops2_envelope(ctx, text)
    if mid == "Q-FIN-01":
        return _fin_envelope(ctx, text)
    # 未注册问题：给可问清单与注册表
    C.step(ctx, "查指标注册表", "这个问题没有命中任何已注册指标；按注册制返回可问清单 / 拒答 + 待核清单，不做自由 SQL")
    concl = "这个问题没有对应的已注册指标，经营问数不做自由 SQL、也不编造数字。下面是当前已注册且一期可答的指标与数据缺口清单。"
    blocks = [
        {"type": "note", "tone": "warn", "text": "未注册问题拒答：问数只认注册指标；可以换个说法，或从下方已注册指标里选。"},
        {"type": "table", "title": f"一期可答指标（共注册 {len(METRICS)} 个）",
         "columns": ["指标ID", "指标名称", "口径 / 公式", "数据源", "权限", "类型", "一期状态"],
         "rows": _registry_rows(), "max_rows": 12},
        {"type": "table", "title": f"数据缺口 / 待核清单（{len(PENDING_ROWS)} 项）",
         "columns": ["缺项", "谁提供", "前置条件", "补后能答什么"], "rows": PENDING_ROWS},
        {"type": "chips", "items": [{"label": m["id"] + " " + m["name"], "act": {"name": "query.metric", "params": {"metric_id": m["id"], "question": m["name"]}}}
                                    for m in METRICS if m["available"] and m["id"] not in ("Q-META-01", "Q-KY-02")]},
    ]
    _audit(ctx, text, "UNREGISTERED", True, "未注册指标")
    return _env("query", concl, blocks,
                    data={"metric_id": None, "registered": len(METRICS), "params": {"question": text}},
                    basis={"rules": ["FR-A13-09", "FR-A13-11", "BR-09", "POC-101"], "source": ["指标注册表 METRICS"], "read_at": db.now()},
                    status={"metric_id": None, "stat_type": "拒答", "available": False, "refused": True,
                            "refusal_reason": "未注册指标", "pending_count": len(PENDING_ROWS), "as_of": db.now()})


def act_metric(ctx: dict, params: dict) -> dict:
    """下钻 / 芯片重问：按指标 ID 重新读取权威模块并返回 blocks（不新开对话轮次，记录审计）。"""
    mid = params.get("metric_id") or ""
    if mid not in BY_ID:
        raise writes.Denied("没有这个已注册指标")
    text = params.get("question") or BY_ID[mid]["name"]
    env = answer(ctx, text, params.get("params") or {}, metric_id=mid)
    return {"expand": env["blocks"]}


ACTS = {"query.metric": act_metric}
