"""编排器（SRS V2.5 2.4.1、PLAT-001）：识别意图、补问缺项、选子模块、校验结果包；不出业务结论、不算金额。

意图识别：大模型理解（DD-POC-34，llm.route）优先；不可用时退回关键词规则分类器（DD-POC-5，classify）。
大模型只决定「办哪件事、带什么条件」和一句话回应；结论与数字全部来自子模块。
"""
from __future__ import annotations

import json
import re
import time
from typing import Any, Optional

from . import contract, db, llm, writes
from .modules import (calc, common as C, dispatch, doc, intake, maint, market, match, query, recon, recon_real,
                      recon_voucher, vehicle)

INTENTS = {
    "doc": (["回单", "磅单", "单据", "卸货单", "装货单", "过闸", "例外", "写回", "净重", "批次", "复核", "那趟", "录入",
             "拦截", "退回重拍", "还没确认", "单子"], "单据处理"),
    "doc.import": (["导入", "收件夹", "微信群", "群里", "导了", "导出的", "录一下", "录进", "小程序", "传上来", "收单"], "单据处理"),
    "doc.audit": (["抽检", "审核周报", "周报", "差错"], "单据处理"),
    "recon": (["对账", "台账", "结算", "报账", "宏润", "第一期", "账单", "对一下", "对不对", "差异", "锁定", "凭证", "打款", "导出"], "单据处理"),
    "dispatch": (["派车", "派单", "开单", "调度", "在途", "派哪个单", "能派", "可以派", "排进系统"], "单据处理"),
    "vehicle": (["档案", "车辆", "缺件", "到期", "证照", "行驶证", "保险", "VIN", "车队", "年审", "可用", "能用", "资料没齐", "迎检", "回写", "套表"], "车辆档案"),
    "calc": (["保本", "至少收", "最低收", "报多少", "测算", "运价", "吨价", "报价", "回程", "回货", "多少钱"], "经营测算"),
    "query": (["可研", "四组合", "利润", "赚多少", "问数", "五车两路线", "净利", "指标", "毛利", "空驶率", "出勤率", "能耗", "维保成本", "回款", "应收", "结算率", "赚不赚钱", "最赚钱", "亏得最多"], "经营问数"),
    "lead": (["货源", "商机", "招标", "拍卖", "流拍", "线索", "监测范围", "监测网站", "哪些网站", "监测哪些", "爬了哪些", "爬取哪些", "覆盖哪些", "信息来源",
              "关键词", "关注企业", "关注词", "拉货", "运输需求", "采购", "推送"], "货源发现"),
    "policy": (["政策", "规划", "补贴", "发文", "实施方案", "文件", "新规", "通知", "公告", "发了什么文"], "政策监测"),
    "match": (["车货匹配", "配货", "运力", "接得住", "接不住", "缺口", "承运商", "配车", "几台车", "多少台车", "多少辆车",
               "回程货", "等货", "接续", "补几次电", "补能", "委派", "万吨", "运完", "拆给", "分给", "够不够", "接得下",
               "能接", "接吗", "包给", "外包", "分包", "充几次电", "充电几次", "补能几次"], "车货匹配"),
}
MATCH_STRONG = ("车货匹配", "配货", "运力", "接得住", "接不住", "万吨", "委派", "补几次电", "充几次电", "包给", "外包", "分包", "缺口", "接吗", "能接", "接得下")
LATER = ["能耗", "充电桩"]
NAMES = {"doc": "单据处理", "doc.import": "单据处理", "help": "说明", "chat": "说明", "doc.audit": "单据处理", "recon": "单据处理", "dispatch": "单据处理", "vehicle": "车辆档案",
         "calc": "经营测算", "query": "经营问数", "lead": "货源发现", "policy": "政策监测", "policy.rel": "政策监测",
         "match": "车货匹配", "help": "说明"}
RULE_NAMES = {"doc": "单据录入", "doc.import": "导入群里导出的单据", "doc.audit": "抽检与审核周报", "recon": "对账报账",
              "dispatch": "开单派车", "policy.rel": "政策与货源关联"}
CLARIFY = [("单据录入（回单）", "doc"), ("对账报账", "recon"), ("开单派车", "dispatch"), ("车辆档案", "vehicle"),
           ("经营测算（保本价）", "calc"), ("经营问数（可研利润）", "query"), ("车货匹配（接不接得住）", "match"),
           ("货源发现", "lead"), ("政策监测", "policy")]
ACTS = {**doc.ACTS, **vehicle.ACTS, **market.ACTS, **calc.ACTS, **recon_real.ACTS, **match.ACTS,
        **recon_voucher.ACTS, **maint.ACTS, **query.ACTS}
CAPS = [["单据录入", "微信群导出的磅单、司机小程序上传的回单：本机识别 → 配对 → 你复核 → 写入运输系统并回读；开单群信息筛自家车出派车草稿、确认后指派车辆"],
        ["对账报账", "承运商对账表 × 台账 × 运输系统：重算、出差异、你逐条处理、换人复核、生成运输系统导入文件"],
        ["车辆档案管理", "缺件、证照与年审到期、资料入档、自动套表迎检、回写运输系统（要审批）"],
        ["车辆运行与维保", "一期（维保）：维保资料到位台账、工单结构事实校验、绕车检查辅助初标与预警；维保智能体检核与运行损耗分析列二期"],
        ["经营测算", "一趟货至少收多少：空返、确定回货、回程不确定三种方案对比（可展开公式与代入）"],
        ["经营问数", "五车两路线可研四组合利润、对账与车队进度；财务 / 单车 / 运营效率按模拟测算应答并标非真账；真账待核清单保留"],
        ["车货匹配", "一批货自有车接不接得住、走法怎么选、缺口拆给哪几家承运商、要补几次电；委派要审批"],
        ["货源发现", "每天采集公开网站的新货源与变化，按关注词推送，可标记跟进"],
        ["政策监测", "政策新增、修订、失效与接续提示，逐字摘录并关联相关货源"]]
PERM = {"doc": "doc.view", "doc.audit": "doc.view", "recon": "recon.view", "dispatch": "dispatch.view",
        "vehicle": "vehicle.view", "calc": "calc", "query": "calc", "lead": "lead.view", "policy": "policy.view",
        "policy.rel": "policy.view", "match": "match"}
PERM["query"] = "query"
ACT_PERM = {"doc": "doc.view", "vehicle": "vehicle.view", "lead": "lead.view", "policy": "policy.view",
            "recon": "recon.view", "dispatch": "dispatch.view", "calc": "calc", "query": "query", "match": "match"}


KEYAN_WORDS = ("可研", "四组合", "五车两路线", "五车两路线利润")
QUERY_STRONG = ("经营问数", "经营总览", "经营概览", "能看什么", "给我看哪些", "经营情况", "总览", "指标", "口径", "注册表",
                "建档", "收齐档案", "自有车队", "近30天", "近 30 天", "对账概览", "对账进度", "本期对账",
                "维保数据到位", "维保资料到位", "维保到位", "维保边界", "维保阶段", "财务口径",
                "为什么不能看利润", "哪些数据还没有", "缺什么数据", "缺哪些数据", "数据缺口", "待核清单", "单车毛利", "线路毛利",
                "项目毛利", "单公里成本", "出勤率", "空驶率", "百公里能耗", "百公里电耗", "百公里油耗", "维保成本",
                "能耗成本", "单车成本", "线路成本", "批次处理情况", "回单批次处理情况", "自有车近",
                "最赚钱", "赚得最多", "赚不赚钱", "亏得最多", "最亏", "哪台车最赚", "哪个车最赚", "毛利最高", "毛利最低",
                "出车率", "出车几成", "回款", "回款情况", "应收", "结算率", "多少没结", "真账", "营业收入")
MAINT_WORDS = ("维保", "维修", "保养", "绕车", "体检", "检测表", "工单", "配件", "维修工单", "检测表")


def classify(text: str) -> tuple[Optional[str], float, dict]:
    if any(w in text for w in ("你能做什么", "你可以做什么", "你能帮我做什么", "能干什么", "怎么用这个系统",
                               "这里能办什么", "有什么功能", "使用说明", "新手怎么用", "怎么用")):
        return "help", 1.0, {}
    # 口语问车队总数：明确走车辆档案（不要被经营问数 / 车货匹配抢走）
    if (("车队" in text and any(w in text for w in ("多少台车", "几台车", "多少台可用", "多少台", "几台", "多少车")))
            or any(w in text for w in ("多少台车可用", "有多少台可用", "有多少台车可用", "车辆档案有多少台"))) and not any(
            w in text for w in ("接得住", "接不住", "万吨", "拉完", "运完", "配几台", "自有", "建档")):
        return "vehicle", 0.92, {}
    keyan = any(w in text for w in KEYAN_WORDS)
    if not keyan:
        if "为什么不能看利润" in text or "财务口径" in text:
            return "query", 0.95, {}
        if any(w in text for w in QUERY_STRONG):
            return "query", 0.95, {}
        if any(w in text for w in ("收入", "成本", "毛利", "利润", "净利")) and "保本" not in text and "至少收" not in text:
            return "query", 0.9, {}
        if any(w in text for w in ("空车返回", "空返", "放空")) and not any(w in text for w in ("接得住", "万吨", "运完")):
            return "calc", 0.9, {}
        if any(w in text for w in ("电子凭证", "微信群截图", "群截图", "补登记凭证")):
            return "recon", 0.95, {}
        if any(w in text for w in MAINT_WORDS):
            return "vehicle", 0.92, {}
        # 口语测算：起讫点 + 吨数 + 回程/保本条件，不依赖「保本」「回程」等书面词
        if (re.search(r"\d+(?:\.\d+)?\s*吨", text) and any(w in text for w in ("到", "回", "从"))
                and any(w in text for w in ("至少收", "最低收", "保本", "至少多少", "报多少", "报价", "空车", "空返", "空跑", "回程", "回货", "几成有货"))
                and not any(w in text for w in ("接得住", "接不住", "接得下", "能接", "万吨", "运完", "拉完", "配几台", "缺口", "外包", "分包", "承运商", "补几次电", "充几次电"))):
            return "calc", 0.92, {}
        if any(w in text for w in ("配件", "坏没坏", "合不合理", "体检核")) and any(w in text for w in ("查", "做", "能", "什么时候", "价格")):
            return "vehicle", 0.9, {}
    scores = {k: sum(1 for w in words if w in text) for k, (words, _) in INTENTS.items()}
    if "doc.audit" in scores and scores["doc.audit"]:
        scores["doc.audit"] += 1
    if any(w in text for w in ("政策", "新规", "补贴", "规划")) and any(w in text for w in ("货源", "商机", "线索")):
        return "policy.rel", 0.9, {}
    if scores.get("calc") and scores.get("query") and "至少" not in text and "保本" not in text:
        scores["calc"] = 0
    if re.search(r"\d{3,}\s*吨|万\s*吨|自有\s*\d+\s*[台辆]", text) and "保本" not in text and "至少收" not in text:
        scores["match"] += 1
    if scores.get("match") and any(w in text for w in MATCH_STRONG) and "保本" not in text and "至少收" not in text:
        scores["match"] += 2
    if any(w in text for w in ("监测范围", "监测网站", "监测哪些", "哪些网站", "都爬了哪些", "爬取哪些",
                               "覆盖哪些网站", "信息来源有哪些", "爬哪些网站")):
        return "lead", 0.9, {"scope": True}
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    top, second = ranked[0], ranked[1]
    if top[1] == 0:
        return None, 0.0, {}
    conf = round(top[1] / (top[1] + second[1]), 2)
    if conf < 0.6:
        return None, conf, {"candidates": [top[0], second[0]]}
    return top[0], conf, {}


def rule_why(text: str, intent: Optional[str], conf: float) -> str:
    """规则识别这一步实际命中了哪些词、各类得几分。"""
    hits = {k: [w for w in words if w in text] for k, (words, _) in INTENTS.items()}
    ranked = sorted(((k, v) for k, v in hits.items() if v), key=lambda kv: -len(kv[1]))
    if not ranked:
        return f"规则识别：这句话没有命中任何业务词（置信度 {conf:.2f}）"
    parts = [f"{RULE_NAMES.get(k, NAMES.get(k, k))}命中「{'」「'.join(v)}」" for k, v in ranked[:3]]
    head = f"判为{RULE_NAMES.get(intent, NAMES.get(intent, intent))}" if intent else "两类得分接近，判不准"
    return f"规则识别：{'；'.join(parts)} → {head}（置信度 {conf:.2f}）"


def _session(task_id: Optional[str], uid: str, title: str, module: str) -> str:
    if task_id and db.one("SELECT 1 AS x FROM sessions WHERE task_id=?", (task_id,)):
        db.x("UPDATE sessions SET updated_at=?, module=COALESCE(module, ?) WHERE task_id=?", (db.now(), module, task_id))
        return task_id
    tid = db.next_id("TASK")
    db.x("INSERT INTO sessions VALUES(?,?,?,?,?,?)", (tid, uid, title[:28], module, db.now(), db.now()))
    db.audit(uid, "task.create", tid, tid, {"title": title})
    return tid


def _save_turn(tid: str, uid: str, q: str, quote: Optional[str], env: Optional[dict], trace: list,
               ask: Optional[dict], t0: float, tokens: int = 0) -> dict:
    seq = db.one("SELECT COUNT(*) AS n FROM turns WHERE task_id=?", (tid,))["n"] + 1
    ms = int((time.perf_counter() - t0) * 1000)
    turn_id = db.x("INSERT INTO turns(task_id, seq, user_id, question, quote, envelope, trace, ask, expansions,"
                   " elapsed_ms, usage_tok, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                   (tid, seq, uid, q, quote, json.dumps(env, ensure_ascii=False, default=str),
                    json.dumps(trace, ensure_ascii=False), json.dumps(ask, ensure_ascii=False) if ask else None,
                    "[]", ms, tokens, db.now()))
    if env and env.get("actions"):
        db.x("UPDATE drafts SET turn_id=? WHERE draft_id IN (%s)" % ",".join("?" * len(env["actions"])),
             (turn_id, *[a["draft_id"] for a in env["actions"]]))
    db.audit(uid, "turn", f"{tid}#{seq}", tid, {"module": (env or {}).get("module"), "intent": trace[0]["detail"] if trace else ""})
    return turn_view(db.one("SELECT * FROM turns WHERE turn_id=?", (turn_id,)))


def turn_view(r: dict) -> dict:
    return {"turn_id": r["turn_id"], "task_id": r["task_id"], "seq": r["seq"], "question": r["question"],
            "quote": r["quote"], "envelope": json.loads(r["envelope"]) if r["envelope"] else None,
            "trace": json.loads(r["trace"] or "[]"), "ask": json.loads(r["ask"]) if r["ask"] else None,
            "expansions": json.loads(r["expansions"] or "[]"), "elapsed_ms": r["elapsed_ms"],
            "usage_tok": r["usage_tok"], "at": r["created_at"], "user_id": r["user_id"]}


def _produce(intent: str, ctx: dict, text: str, extra: dict) -> dict:
    if intent == "doc":
        params = extra.get("params") or _last_batch(ctx["task_id"])
        env = doc.overview(ctx, params)
        hit = doc.focus(ctx, (params or {}).get("batch"), text)
        if hit:
            env["blocks"] = env["blocks"][:1] + hit + [{"type": "fold", "title": "这批其他趟次", "blocks": env["blocks"][1:]}]
        elif re.search(r"临[A-Z]\s?[0-9A-Z]{5,6}", text or "") or any(w in (text or "") for w in ("那趟", "那张", "这趟", "这单", "那单")):
            env["blocks"].insert(1, {"type": "note", "tone": "warn",
                                     "text": "本批里没有找到与你说的车牌 / 趟次匹配的回单，当前显示整批概览；可核对车牌、运单号或换一批再看。"})
        return env
    if intent == "doc.import":
        if not intake.inbox_files():
            extra.setdefault("trace", []).append(
                {"step": "收单", "detail": f"收件夹 {intake.WECHAT_DIR} 里没有新图片，打开最近一批", "ok": True})
            return doc.overview(ctx, {})
        out = intake.import_inbox(ctx["user"])
        extra.setdefault("trace", []).append(
            {"step": "收单", "detail": f"从星港物流收件夹导入 {out['files']} 张图，本机识别出 {out['docs']} 张单据", "ok": True})
        return doc.overview(ctx, {"batch": out["batch_id"]})
    if intent == "doc.audit":
        env = doc.overview(ctx, extra.get("params"))
        env["blocks"] += doc.act_audit(ctx, extra.get("params") or {})["expand"]
        return env
    if intent == "recon":
        return recon.overview(ctx, extra.get("params"))
    if intent in ("help", "chat"):
        C.step(ctx, "回应", "这句话不是要办某件具体业务，列出能办的事与另外两个入口"
               + (f"；大模型回应「{extra['reply']}」" if extra.get("reply") else ""))
        return contract.envelope("clarify", extra.get("reply") or "我能帮你办下面这些事，直接用自己的话说就行", [
            {"type": "kv", "title": "我能帮你办的事", "items": CAPS},
            {"type": "links", "title": "另外两个入口", "items": [
                {"label": "司机小程序（运输系统小程序上传回单）", "url": "/driver.html", "note": "手机打开"},
                {"label": "运输系统（模拟）：磅单信息明细、应付账单", "url": "/tms.html", "note": "写入后在这里核对"}]}])
    if intent == "dispatch":
        return dispatch.overview(ctx, text)
    if intent == "vehicle":
        if any(w in text for w in MAINT_WORDS) or (extra.get("params") or {}).get("maint"):
            return maint.overview(ctx)
        return vehicle.overview(ctx, text)
    if intent == "calc":
        return calc.calc_env(ctx, extra["params"])
    if intent == "query":
        p = extra.get("params") or {}
        return query.answer(ctx, text, p)
    if intent == "match":
        return match.match_env(ctx, extra["params"])
    if intent == "lead":
        if extra.get("scope"):
            sc = db.kv_get("lead_scope") or {}
            sources = sc.get("sources") or []
            auto = [x for x in sources if x.get("mode") != "auth"]
            auth = [x for x in sources if x.get("mode") == "auth"]
            sp = sc.get("scope") or {}
            C.step(ctx, "读监测范围", f"货源源 {len(sources)} 个：自动采集 {len(auto)} 个、需站方授权只登记不抓取 {len(auth)} 个")
            concl = (f"货源发现当前监测范围共 {len(sources)} 个公开信息源：自动采集 {len(auto)} 个、"
                     f"需站方授权只登记不抓取 {len(auth)} 个" + (f"（{'、'.join(x['name'] for x in auth)}）" if auth else "") + "；"
                     + (f"覆盖区域：{sp.get('regions')}；重点品类：{sp.get('cargos')}；" if sp.get("regions") else "")
                     + "下方列出每个信息源的栏目、接入方式与启停状态，右侧可新增网站或调整范围（保存须确认、次日生效）。")
            blocks = [
                {"type": "note", "text": "监测范围与「货源发现 · 监测范围」共用同一份清单；需站方授权的网站只登记不发起请求，零抓取；自动采集源均只读公开栏目并按同站间隔限速。"},
                *market.act_scope(ctx, {})["expand"],
                {"type": "chips", "items": [
                    {"label": "看最新商机清单", "ask": "最近有哪些新货源", "intent": "lead"},
                    {"label": "我的关注词", "act": {"name": "watch.list", "params": {"module": "lead"}}}]},
            ]
            return contract.envelope("lead", concl, blocks,
                                     data={"scope": True, "source_count": len(sources), "auto": len(auto), "auth": len(auth),
                                           "params": {"question": text}},
                                     basis={"rules": ["LEAD-001", "LEAD-004"], "source": ["监测范围配置 lead_scope"],
                                            "read_at": db.now()},
                                     status={"scope": True, "source_count": len(sources), "auto": len(auto), "auth": len(auth)})
        env = market.lead_overview(ctx)
        if any(w in text for w in ("关注词", "关注了哪些", "我的关注")):
            env["blocks"] += market.act_watch_list(ctx, {"module": "lead"})["expand"]
        return env
    if intent in ("policy", "policy.rel"):
        return market.policy_overview(ctx, rel=intent == "policy.rel")
    raise ValueError("未知意图")


def _forced_intent(text: str, quote: Optional[str] = None) -> Optional[str]:
    """v0.27 三个新模块的强规则直通：这些问法不交给大模型，避免被误判成 help / clarify。"""
    t = text + (" " + quote if quote else "")
    if any(w in t for w in KEYAN_WORDS) or "保本" in t or "至少收" in t:
        return None
    intent, conf, _ = classify(t)
    if intent == "query" and conf >= 0.9:
        if any(w in t for w in QUERY_STRONG + ("毛利", "营收", "收入", "成本", "利润", "净利")):
            return "query"
    if intent == "recon" and conf >= 0.9 and any(w in t for w in ("电子凭证", "微信群截图", "群截图", "补登记凭证")):
        return "recon"
    if intent == "vehicle" and conf >= 0.9 and any(w in t for w in MAINT_WORDS):
        return "vehicle"
    return None


def ask(uid: str, text: str, task_id: Optional[str] = None, quote: Optional[str] = None,
        intent: Optional[str] = None, params: Optional[dict] = None) -> dict:
    t0 = time.perf_counter()
    trace: list[dict] = []
    text = (text or "").strip()
    extra: dict = {}
    tokens = 0
    routed = None
    forced = None if (intent or not text) else _forced_intent(text, quote)
    if intent:
        conf = 1.0
        src = "、".join(f"{k}={v}" for k, v in (params or {}).items() if isinstance(v, (str, int, float)) and str(v) != "") if params else ""
        trace.append({"step": "理解你的话", "detail": f"这一轮由按钮 / 链接直接指定交给「{NAMES.get(intent, intent)}」，没有再做意图判断"
                      + (f"；带入条件 {src}" if src else ""), "ok": True})
    elif forced:
        intent, conf = forced, 0.95
        why = rule_why(text + " " + (quote or ""), intent, conf)
        trace.append({"step": "理解你的话", "detail": f"规则高置信直通（不调用大模型）：{why}", "ok": True})
    elif not any(w in text for w in LATER) and text and llm.enabled():
        hist = _history(task_id)
        routed = llm.route(text + (f"（引用：{quote}）" if quote else ""), hist)
    if routed:
        intent, tokens = routed["tool"], routed["tokens"]
        extra["reply"] = routed["reply"]
        if routed["args"].get("batch"):
            params = dict(params or {}, batch=routed["args"]["batch"])
        ctx_note = f"，参考了本任务前 {len(hist)} 轮" if hist else ""
        trace.append({"step": "理解你的话", "detail": f"{routed['model']} 判断{ctx_note}："
                      + (routed["why"] or "（理由含数字或为空，已按数字闸丢弃）")
                      + f" → 交给「{NAMES.get(intent, intent)}」"
                      + (f"；条件 批次={routed['args']['batch']}" if routed["args"].get("batch") else "")
                      + f"（本步用量 {tokens} tok）", "ok": True})
    elif intent:
        pass
    elif any(w in text for w in LATER):
        intent, conf = None, 1.0
        tid = _session(task_id, uid, text, "clarify")
        trace.append({"step": "理解你的话", "detail": f"命中「{'」「'.join(w for w in LATER if w in text)}」，属于能耗分析 / 充电桩布局，不在本期", "ok": True})
        env = contract.envelope("clarify", "能耗分析与充电桩布局在分批上线计划里，当前还不能处理", [
            {"type": "note", "text": "当前可用：单据处理（回单、派车、对账）、车辆档案管理、车辆运行与维保（一期 · 维保）、经营测算、经营问数、车货匹配（含每圈补几次电）、货源发现、政策监测。"},
            {"type": "chips", "items": [{"label": l, "ask": q, "intent": i} for q, i in CLARIFY[:4] for l in [q[:10]]]}])
        return _save_turn(tid, uid, text, quote, env, trace, None, t0)
    else:
        intent, conf, extra = classify(text + " " + (quote or ""))
        why = rule_why(text + " " + (quote or ""), intent, conf)
        if intent is None and task_id and text:
            last = _history(task_id)
            if last and last[-1]["tool"] in INTENTS:
                intent, conf = last[-1]["tool"], 0.6
                why += f"；本任务上一轮在「{NAMES.get(intent, intent)}」，按追问沿用"
        why += "（大模型未启用）" if not llm.enabled() else "（大模型这次没给出可用结果，退回规则）"
        trace.append({"step": "理解你的话", "detail": why, "ok": bool(intent)})
    if not intent:
        tid = _session(task_id, uid, text or "新任务", "clarify")
        ask_spec = {"kind": "clarify", "title": "想办哪件事？", "question": "没听准你要办哪件事。可以换个说法，或选一类：",
                    "options": [{"label": q, "ask": q, "intent": i} for q, i in CLARIFY], "allow_text": True}
        env = contract.envelope("clarify", "没听准要办哪件事，请换个说法或在输入框上方选一类", [])
        return _save_turn(tid, uid, text, quote, env, trace, ask_spec, t0, tokens)
    if intent in ("doc", "doc.audit", "recon") and params:
        extra["params"] = params

    perm = PERM.get(intent, "doc.view")
    if intent not in ("help", "chat") and not C.has_perm(uid, perm):
        tid = _session(task_id, uid, text or NAMES.get(intent, ""), intent)
        u = writes.user(uid)
        env = contract.envelope(intent, f"{u['role']}没有「{NAMES.get(intent)}」的查看权限", [
            {"type": "note", "tone": "warn", "text": "可在左下角个人中心切换到对应岗位。"}])
        trace.append({"step": "核对权限", "detail": f"{u['name']}（{u['role']}）没有「{perm}」这项权限，停在这一步", "ok": False})
        return _save_turn(tid, uid, text, quote, env, trace, None, t0)
    if intent not in ("help", "chat"):
        u = writes.user(uid)
        trace.append({"step": "核对权限", "detail": f"{u['name']}（{u['role']}）有「{perm}」权限，可以查看{NAMES.get(intent)}", "ok": True})

    if intent == "calc":
        prev = _last_params(task_id, "calc")
        p = calc.parse(text, prev if params is None else dict(prev or {}, **params))
        if params:
            p.update(params)
            p.pop("lane_unknown", None)
        miss = calc.missing(p)
        if miss:
            tid = _session(task_id, uid, text, "calc")
            got = "、".join(f"{k}={v}" for k, v in p.items() if k != "lane_unknown" and v not in (None, ""))
            trace.append({"step": "补问缺项", "detail": f"从这句话读到 {got or '没有条件'}；还缺「{miss['title']}」，先问你再算", "ok": True})
            ask_spec = {"kind": "fill", "title": miss["title"], "question": miss["question"], "allow_text": True,
                        "options": [{"label": o["label"], "fill": o["fill"]} for o in miss["options"]],
                        "base": {k: v for k, v in p.items() if k != "lane_unknown"}, "text": text, "intent": "calc"}
            env = contract.envelope("calc", f"还差一项条件：{miss['title']}，补上就算", [])
            return _save_turn(tid, uid, text, quote, env, trace, ask_spec, t0)
        extra["params"] = p
    if intent == "lead" and any(w in text for w in ("监测范围", "监测网站", "哪些网站", "都爬了哪些", "爬取哪些", "覆盖哪些网站")):
        extra["scope"] = True
    if intent == "match":
        prev = _last_params(task_id, "match")
        p = match.parse(text, prev if params is None else dict(prev or {}, **params))
        if params:
            p.update(params)
            p.pop("lane_unknown", None)
        miss = match.missing(p)
        if miss:
            tid = _session(task_id, uid, text, "match")
            got = "、".join(f"{k}={v}" for k, v in p.items() if k != "lane_unknown" and v not in (None, ""))
            trace.append({"step": "补问缺项", "detail": f"从这句话读到 {got or '没有条件'}；还缺「{miss['title']}」，先问你再算", "ok": True})
            ask_spec = {"kind": "fill", "title": miss["title"], "question": miss["question"], "allow_text": True,
                        "options": [{"label": o["label"], "fill": o["fill"]} for o in miss["options"]],
                        "base": {k: v for k, v in p.items() if k != "lane_unknown"}, "text": text, "intent": "match"}
            env = contract.envelope("match", f"还差一项条件：{miss['title']}，补上就算", [])
            return _save_turn(tid, uid, text, quote, env, trace, ask_spec, t0)
        extra["params"] = p
    if intent == "query":
        prev = _last_params(task_id, "query") or {}
        p = dict(prev, **(params or {}))
        if "路线2" in text or "田东" in text:
            p["route"] = "route2"
        if "路线1" in text or "都安" in text:
            p["route"] = "route1"
        if "非星联交通" in text or "情形Ⅱ" in text or "情形2" in text:
            p["toll_mode"] = "1"
        extra["params"] = p

    tid = _session(task_id, uid, text or NAMES.get(intent, ""), intent)
    seq = db.one("SELECT COUNT(*) AS n FROM turns WHERE task_id=?", (tid,))["n"] + 1
    ctx = {"user": uid, "task_id": tid, "turn_id": None, "steps": []}
    t1 = time.perf_counter()
    call = {"step": "交给智能体", "detail": f"「{NAMES.get(intent, intent)}」", "ok": True}
    trace.append(call)
    checks: list = []

    def produce() -> dict:
        ctx["steps"].clear()
        extra.pop("trace", None)
        return _produce(intent, ctx, text, extra)

    env = contract.run_checked(tid, uid, produce, checks)
    call["detail"] += f"，本轮处理耗时 {int((time.perf_counter() - t1) * 1000)} 毫秒"
    trace += extra.get("trace", []) + ctx["steps"] + checks
    db.audit(uid, "module.call", intent, tid, {"seq": seq, "degraded": bool(env["status"].get("degraded"))})
    return _save_turn(tid, uid, text, quote, env, trace, None, t0, tokens)


def _last_batch(task_id: Optional[str]) -> Optional[dict]:
    """同一任务里追问单据，沿用上一轮看的批次。"""
    if not task_id:
        return None
    for r in db.q("SELECT envelope FROM turns WHERE task_id=? ORDER BY seq DESC LIMIT 5", (task_id,)):
        env = json.loads(r["envelope"] or "null") or {}
        b = (env.get("data") or {}).get("batch")
        if env.get("module") == "doc" and b:
            return {"batch": b}
    return None


def _history(task_id: Optional[str]) -> list[dict]:
    if not task_id:
        return []
    out = []
    for r in db.q("SELECT question, envelope FROM turns WHERE task_id=? ORDER BY seq DESC LIMIT 3", (task_id,)):
        env = json.loads(r["envelope"] or "null") or {}
        out.append({"q": r["question"] or "", "tool": env.get("module", "chat"), "c": env.get("conclusion", "")})
    return list(reversed(out))


def _last_params(task_id: Optional[str], module: str) -> Optional[dict]:
    if not task_id:
        return None
    for r in db.q("SELECT envelope FROM turns WHERE task_id=? ORDER BY seq DESC", (task_id,)):
        env = json.loads(r["envelope"] or "null")
        if env and env.get("module") == module and env.get("data", {}).get("params"):
            return dict(env["data"]["params"])
    return None


def act(uid: str, task_id: str, turn_id: int, name: str, params: dict) -> dict:
    if name not in ACTS:
        raise writes.Denied("这个操作不存在")
    s = db.one("SELECT user_id FROM sessions WHERE task_id=?", (task_id,))
    if not s or s["user_id"] != uid:
        raise writes.Denied("只能在自己的任务里操作")
    mod = name.split(".")[0]
    perm = f"{(params or {}).get('module') or 'policy'}.view" if mod == "watch" else ACT_PERM.get(mod)
    if perm:
        writes.require(uid, perm)
    ctx = {"user": uid, "task_id": task_id, "turn_id": turn_id}
    db.audit(uid, "act", name, task_id, params)
    out = ACTS[name](ctx, params or {})
    if "expand" in out:
        bad = [b["type"] for b in out["expand"] if b.get("type") not in contract.BLOCKS]
        if bad:
            raise writes.Denied("展开内容未通过校验")
        r = db.one("SELECT expansions FROM turns WHERE turn_id=?", (turn_id,))
        exps = json.loads(r["expansions"] or "[]")
        exps.append({"act": name, "params": params, "blocks": out["expand"], "at": db.now()})
        db.x("UPDATE turns SET expansions=? WHERE turn_id=?", (json.dumps(exps, ensure_ascii=False, default=str), turn_id))
    return out


def result_turn(uid: str, task_id: str, question: str, result: dict, t0: float) -> dict:
    module = result.get("module", "doc")
    blocks = []
    if result.get("rows"):
        blocks.append({"type": "kv", "title": "写入结果", "items": result["rows"]})
    if result.get("links"):
        blocks.append({"type": "links", "title": "下一步", "items": result["links"]})
    back = {"label": "回到最新结论", "ask": "刷新", "intent": _back_intent(module)}
    if result.get("intent_params"):
        back["params"] = result["intent_params"]
    blocks.append({"type": "chips", "items": [back]})
    env = contract.envelope(module, result["summary"], blocks, basis={"source": ["写操作层"], "read_at": db.now()})
    u = writes.user(uid)
    trace = [{"step": "你的选择", "detail": f"{u['name']}（{u['role']}）在确认卡上选了「{question}」", "ok": True}]
    if result.get("draft_id"):
        n = db.one("SELECT COUNT(*) AS n FROM audit WHERE target=?", (result["draft_id"],))["n"]
        trace += [{"step": "执行写入", "detail": f"按草稿 {result['draft_id']}（{result.get('kind')}）执行：{result['summary']}", "ok": True},
                  {"step": "记审计", "detail": f"审计表里这张草稿现有 {n} 条记录（生成、确认、执行），只能追加不能改删", "ok": True}]
    else:
        trace.append({"step": "结果", "detail": result["summary"], "ok": True})
    return _save_turn(task_id, uid, question, None, env, trace, None, t0)


def _back_intent(module: str) -> str:
    return {"recon": "recon", "dispatch": "dispatch", "vehicle": "vehicle", "lead": "lead", "match": "match"}.get(module, "doc")


def open_report(uid: str, report_id: str, task_id: Optional[str] = None) -> dict:
    """固定报告作为一轮对话打开：内容取报告生成时的结果包，不重算。"""
    t0 = time.perf_counter()
    rep = db.one("SELECT * FROM reports WHERE report_id=?", (report_id,))
    if not rep:
        raise writes.Denied("报告不存在")
    writes.require(uid, f"{rep['module']}.view")
    env = json.loads(rep["envelope"])
    tid = _session(task_id, uid, rep["title"], rep["module"])
    u = writes.user(uid)
    cnt = "、".join(f"{k} {v}" for k, v in json.loads(rep["counts"] or "{}").items())
    trace = [{"step": "理解你的话", "detail": f"从看板点开「{rep['title']}」，直接打开这期固定报告", "ok": True},
             {"step": "核对权限", "detail": f"{u['name']}（{u['role']}）有「{rep['module']}.view」权限", "ok": True},
             {"step": "读取报告", "detail": f"{rep['report_id']}：窗口 {rep['win_from'][5:10]} 至 {rep['win_to'][5:10]}，"
                                        f"生成于 {rep['created_at'][5:16]}，计数 {cnt or '无'}；取生成当时的结果，不重新采集", "ok": True}]
    errs = contract.validate(env)
    if errs:
        env = contract.degrade(env, errs)
        trace.append({"step": "校验结果包", "detail": "；".join(errs), "ok": False})
    db.audit(uid, "report.open", report_id, tid)
    return _save_turn(tid, uid, rep["title"], None, env, trace, None, t0)


def pin(uid: str, task_id: str, turn_id: int, tag: Optional[str] = None) -> dict:
    r = db.one("SELECT * FROM turns WHERE turn_id=? AND task_id=?", (turn_id, task_id))
    env = json.loads(r["envelope"])
    ver = db.one("SELECT COUNT(*) AS n FROM pins WHERE task_id=? AND module=?", (task_id, env["module"]))["n"] + 1
    title = db.one("SELECT title FROM sessions WHERE task_id=?", (task_id,))["title"]
    pid = db.x("INSERT INTO pins(task_id, turn_id, module, title, conclusion, version, rule_version, user_id, created_at, tag)"
               " VALUES(?,?,?,?,?,?,?,?,?,?)",
               (task_id, turn_id, env["module"], title, env["conclusion"], ver,
                env.get("basis", {}).get("rule_version") or env.get("basis", {}).get("snapshot") or "—", uid, db.now(), tag))
    db.audit(uid, "pin", str(pid), task_id, {"version": ver})
    return {"pin_id": pid, "version": ver}
