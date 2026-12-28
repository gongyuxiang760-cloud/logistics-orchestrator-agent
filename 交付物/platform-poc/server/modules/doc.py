"""单据处理 · 回单（A04 · DOC-018–025 · US-P0-19）：批次结论、例外复核、整批确认、写入运输系统并回读、抽检与审核周报。

批次有两类：真收单批次（微信群导出 / 小程序 / 对话框上传，本机识别）与规则回归样本（12-22 固定识别结果）。
"""
from __future__ import annotations

import json
import math
import random
from collections import Counter
from typing import Any, Optional

from .. import db, seed, writes
from ..adapters import recognizer, tms_sim
from ..contract import envelope
from ..engine import rules as R
from . import common as C, intake

SAMPLE = seed.BATCH_ID
SIDE_NAME = {"load": "装货单", "unload": "卸货单"}
FIELD_NAME = {"gross": "毛重", "tare": "皮重", "net": "净重", "no": "单号", "at": "称重时间", "plate": "车牌"}


def field_name(key: str) -> str:
    side, f = key.split(".")
    return SIDE_NAME[side] + FIELD_NAME.get(f, f)


def _fv(field: str, v) -> str:
    """改值前后的显示：重量按吨，其他原样；空值写看不清。"""
    if v is None:
        return "看不清"
    return C.fmt_t(v) if field.split(".")[-1] in ("gross", "tare", "net") else str(v)


def _b(params: Optional[dict]) -> str:
    return (params or {}).get("batch") or SAMPLE


def compute(batch: str = SAMPLE) -> dict:
    m = intake.meta(batch)
    cfg = C.cfg()
    docs = recognizer.load_batch(batch)
    wbs = intake.waybills(m)
    vehicles = {v["plate"]: v for v in db.q("SELECT * FROM vehicles")}
    res = R.run_batch(docs, wbs, vehicles, intake.registered(batch), cfg, C.confirm_line(), m["run_at"])
    confs: dict[str, dict] = {}
    for c in db.q("SELECT * FROM confirmations WHERE batch_id=? ORDER BY id", (batch,)):
        for no in json.loads(c["weigh_nos"]):
            confs[no] = c
    reph = {r["trip_id"] for r in db.q("SELECT trip_id FROM rephotos WHERE batch_id=?", (batch,))}
    dm = intake.doc_meta(batch) if not m["sample"] else {}
    for t in res["trips"]:
        nos = [(t[s] or {}).get("no") for s in ("load", "unload")]
        c = next((confs[n] for n in nos if n in confs), None)
        if c:
            t["waybill_no"] = c["waybill_no"]
        back = again = None
        if c:
            d = db.one("SELECT id FROM tms_weigh_details WHERE waybill_no=? ORDER BY id DESC LIMIT 1", (c["waybill_no"],))
            last = d and db.one("SELECT * FROM tms_checks WHERE detail_id=? ORDER BY id DESC LIMIT 1", (d["id"],))
            back = last if last and last["result"] == "有出入" else None
            again = last if last and last["result"] == "待再核对" else None
        t["status"] = "待处理" if back else (("已写回·待再核对" if again else "已写回") + ("·退回人审" if c and c["needs_review"] else "") if c else (
            "已通知重拍" if f"{batch}-{t['plate']}-{t['trip_id']}" in reph else "待处理"))
        if back:
            t["issue"] = f"运输系统核对退回（{C.uname(back['by_user'])}：{back['note']}）"
        t["confirmed_by"] = c["confirmer"] if c else None
        t["batch"] = batch
        for s in ("load", "unload"):
            if t[s] and t[s]["doc_id"] in dm:
                t[s]["meta"] = dm[t[s]["doc_id"]]
    res["tiers"] = Counter(t["tier"] for t in res["trips"])
    res["confirmed"] = confs
    res["meta"] = m
    res["docs"] = docs
    return res


def _basis(rules_hit: list[str], m: dict) -> dict:
    rv = C.rule_version()
    return {"rules": sorted(set(rules_hit)), "rule_version": rv["version"], "confirm_line": rv["confirm_line"],
            "source": [tms_sim.LABEL, m["source"]], "read_at": db.now()}


def _exc_rows(trips: list[dict], batch: str) -> list[dict]:
    groups: dict[tuple, list] = {}
    for t in trips:
        if t["tier"] != R.TIER_OK:
            groups.setdefault((t["plate"], t["issue"]), []).append(t)
    rows = []
    for (plate, issue), ts in groups.items():
        rows.append({"车牌": plate, "问题": issue, "趟数": len(ts),
                     "记录分": f"{min(t['record_score'] for t in ts):.2f}", "档位": ts[0]["tier"],
                     "建议处理": ts[0]["suggest"], "状态": "、".join(sorted({t["status"] for t in ts})),
                     "_act": {"name": "doc.pair", "params": {"plate": plate, "batch": batch}},
                     "_tone": "bad" if ts[0]["tier"] in (R.TIER_REPHOTO, R.TIER_BLOCK) else "warn"})
    return rows


def empty_state(ctx: dict) -> dict:
    n = len(intake.inbox_files())
    blocks = [
        {"type": "note", "text": "回单从三个地方进来：① 回单员把微信群里的单据导出到「星港物流收件夹」后让我导入；"
                                 "② 在下方对话框点「传单据」或把图片拖进对话区；③ 司机在运输系统小程序上传，识别完会通知你。"},
        {"type": "kv", "title": "现在的收件情况", "items": [
            ["星港物流收件夹（微信导出）", f"{n} 张图待导入" if n else "空"],
            ["小程序今日上传", f"{db.one('SELECT COUNT(*) AS n FROM intake_files f JOIN intake_batches b ON b.batch_id=f.batch_id WHERE b.channel=? AND substr(f.at,1,10)=?', (intake.CHANNEL_MINI, db.now()[:10]))['n']} 张"],
            ["收件夹位置", str(intake.WECHAT_DIR)]]},
        {"type": "chips", "items": ([{"label": f"导入收件夹里的 {n} 张单据", "ask": f"导入微信群导出的 {n} 张单据", "intent": "doc.import"}] if n else [])
         + [{"label": "看规则回归样本（12月22日）", "ask": "看 12 月 22 日规则回归样本", "intent": "doc", "params": {"batch": SAMPLE}}]},
        {"type": "links", "title": "另外两个入口", "items": [
            {"label": "司机小程序（运输系统小程序上传回单）", "url": "/driver.html", "note": "手机打开"},
            {"label": "运输系统 · 磅单信息明细 / 应付账单（模拟）", "url": "/tms.html", "note": "写入后在这里核对"}]},
    ]
    return envelope("doc", "还没有收到待录入的回单" + (f"；星港物流收件夹里有 {n} 张微信群导出的单据，可以导入识别" if n else ""), blocks,
                    basis={"source": [tms_sim.LABEL], "read_at": db.now()}, status={})


def overview(ctx: dict, params: Optional[dict] = None) -> dict:
    batch = (params or {}).get("batch") or intake.latest_batch() or SAMPLE
    if not batch or not db.one("SELECT 1 AS ok FROM recognized_docs WHERE batch_id=? LIMIT 1", (batch,)):
        return empty_state(ctx)
    res = compute(batch)
    m = res["meta"]
    trips, tiers = res["trips"], res["tiers"]
    ok, rv, rp, bk = (tiers.get(R.TIER_OK, 0), tiers.get(R.TIER_REVIEW, 0), tiers.get(R.TIER_REPHOTO, 0),
                      tiers.get(R.TIER_BLOCK, 0))
    n = len(trips)
    _record_steps(ctx, res)
    concl = f"{m['title']}：配成 {n} 趟，{ok} 趟可整批确认，{rv} 趟需复核，{rp} 趟退回重拍"
    if bk:
        concl += f"，{bk} 趟拦截"
    ok_trips = [t for t in trips if t["tier"] == R.TIER_OK]
    pending_ok = [t for t in ok_trips if t["status"] == "待处理"]
    done = [t for t in trips if t["status"].startswith("已写回")]
    if done:
        who = {t["confirmed_by"] for t in done}
        concl += f"。已写回运输系统 {len(done)} 趟（确认人 {'、'.join(C.uname(w) for w in sorted(who))}）"
    extra = []
    if not m["sample"]:
        files = intake.files_of(batch)
        unknown = [f["name"] for f in files if not f["docs"]]
        extra.append(f"{len(files)} 张图认出 {len(res['docs'])} 张单据" + (f"；{len(unknown)} 张没认出是哪个磅房的单（{'、'.join(unknown)}），转人工看图" if unknown else ""))
    if res["merged"]:
        extra.append(f"同一张单重复发送 {res['merged']} 张，已合并，不重复计趟")
    extra.append(f"装卸单按车牌与称重先后配对（夜里装、次日卸也能配上，时窗 {C.cfg().get('pair_window_h', 36)} 小时）；"
                 f"回填净重按铝土矿规则取两端较小值；可确认线 {C.confirm_line():.2f}（{C.rule_version()['version']}）")

    blocks: list[dict] = [
        {"type": "note", "text": "；".join(extra)},
        {"type": "kpis", "items": [
            C.kpi("可确认", ok, "趟", "ok", {"name": "doc.tier", "params": {"tier": R.TIER_OK, "batch": batch}}),
            C.kpi("需复核", rv, "趟", "warn", {"name": "doc.tier", "params": {"tier": R.TIER_REVIEW, "batch": batch}}),
            C.kpi("退回重拍", rp, "趟", "bad", {"name": "doc.tier", "params": {"tier": R.TIER_REPHOTO, "batch": batch}}),
        ] + ([C.kpi("拦截", bk, "趟", "bad", {"name": "doc.tier", "params": {"tier": R.TIER_BLOCK, "batch": batch}})] if bk else [])},
    ]
    exc = _exc_rows(trips, batch)
    cols = ["车牌", "问题", "趟数", "记录分", "档位", "建议处理", "状态"]
    if exc:
        blocks.append({"type": "table", "title": "例外队列（只有这些要人看，点行看原图并复核）", "columns": cols, "rows": exc})
    if not m["sample"]:
        blocks.append(_docs_table(res))
        tms = _tms_status(batch)
        if tms:
            blocks.append(tms)
    chips = [{"label": "抽检与审核周报", "act": {"name": "doc.audit", "params": {"batch": batch}}}]
    others = [b for b in intake.batches() if b["batch_id"] != batch][:3]
    chips += [{"label": f"换批次：{b['channel']} {b['created_at'][5:16]}", "ask": f"看 {b['batch_id']} 这批回单",
               "intent": "doc", "params": {"batch": b["batch_id"]}} for b in others]
    chips.append({"label": "钉到看板", "pin": True})
    blocks.append({"type": "chips", "items": chips})

    actions = []
    if pending_ok and C.has_perm(ctx["user"], "doc.confirm"):
        tons = sum(t["settle"]["kg"] for t in pending_ok) / 1000
        orders = sorted({w["order_no"] for w in db.q("SELECT order_no FROM tms_waybills WHERE waybill_no IN (%s)" %
                                                         ",".join("?" * len(pending_ok)),
                                                         tuple(t["waybill_no"] for t in pending_ok))})
        snap = {"batch_id": batch, "rule_version": C.rule_version()["version"],
                "trips": [{"trip_id": t["trip_id"], "waybill_no": t["waybill_no"], "plate": t["plate"],
                           "record_score": t["record_score"], "settle_kg": t["settle"]["kg"]} for t in pending_ok]}
        actions.append(C.draft_action(
            ctx, "doc.batch_confirm", "本岗确认", snap, label=f"整批确认写回 {len(pending_ok)} 趟",
            title="整批确认写回运输系统",
            question=f"把 {len(pending_ok)} 趟「可确认」回单写回运输系统：上传回单照片、写入「磅单信息明细」并回填毛皮净，写完回读核对。需复核、退回重拍、拦截的不随批写入。",
            rows=[["条数", f"{len(pending_ok)} 趟"], ["合计结算净重", f"{tons:.2f} 吨"], ["涉及订单", "、".join(orders)],
                  ["写入后", f"按 {C.cfg()['sample_rate']:.0%} 抽检（每批不少于 {C.cfg()['sample_min']} 趟）；运输系统里由另一人核对"]],
            ok_label="确认写回"))
    table = {"columns": cols, "rows": exc}
    return envelope("doc", concl, blocks, data={"table": table, "trips": len(trips), "batch": batch},
                    basis=_basis([r["id"] for t in trips for r in t["rules"]], m),
                    status={"tiers": dict(tiers)}, actions=actions)


def _record_steps(ctx: dict, res: dict) -> None:
    m, trips, tiers = res["meta"], res["trips"], res["tiers"]
    kinds = Counter(d["kind"] for d in res["docs"])
    src = f"{m['files']} 张图" if not m["sample"] else "固定识别结果"
    C.step(ctx, "读取批次", f"{m['id']}（{m['channel']}）：{src}，识别出 {len(res['docs'])} 张单据（"
                          + "、".join(f"{k} {v}" for k, v in kinds.items()) + f"）；识别方式 {m['source'].split('（')[0]}")
    fixes = recognizer.fixes_of(m["id"])
    if fixes:
        C.step(ctx, "读人工补录", f"本批有 {len(fixes)} 处人工补录（"
                                + "、".join(f"{f['plate_hint'] or ''}{recognizer.FIELD_CN.get(f['field'], f['field'])}" for f in fixes[:4])
                                + "），按补录值重新机审")
    wbs = intake.waybills(m)
    C.step(ctx, "读运输系统运单", f"{m['carrier']} 运输中运单 {len(wbs)} 张（{m.get('d0', m['date'])} 至 {m['date']}），用来按车牌匹配")
    low = min(trips, key=lambda t: t["record_score"]) if trips else None
    C.step(ctx, "规则机审", f"按车牌与称重先后配成 {len(trips)} 趟" + (f"、重复单合并 {res['merged']} 张" if res["merged"] else "")
           + f"；记录分 = 关键字段最低分 × 配对系数，可确认线 {C.confirm_line():.2f}"
           + (f"；最低一趟 {low['plate']} {low['record_score']:.2f}" if low else "")
           + "；定档 " + "、".join(f"{k} {tiers.get(k, 0)}" for k in R.TIERS if tiers.get(k)))
    issues = Counter(t["issue"].split("（")[0] for t in trips if t["tier"] != R.TIER_OK and t["issue"])
    if issues:
        C.step(ctx, "要人看的原因", "；".join(f"{k}（{v} 趟）" for k, v in issues.most_common(5)))
    rows = _tms_status(m["id"])
    if rows:
        st = Counter(r["运输系统里核对"].split("（")[0] for r in rows["rows"])
        C.step(ctx, "回读运输系统", f"磅单信息明细里本批已写入 {len(rows['rows'])} 行：" + "、".join(f"{k} {v}" for k, v in st.items()))


def _docs_table(res: dict) -> dict:
    rows = []
    for d in res["docs"]:
        mt = intake.doc_meta(res["meta"]["id"]).get(d["doc_id"], {})
        raw = json.loads(d["raw"])
        low = min(raw[k] for k in ("plate", "gross", "tare", "net"))
        notes = []
        if mt.get("copies", 1) > 1:
            notes.append(f"{mt['copies']} 联互相印证" + (f"，{'、'.join(mt['disagree'])} 有联读数不一致" if mt.get("disagree") else ""))
        f = mt.get("fields") or {}
        if f.get("plate") and "省份" in (f["plate"].get("how") or ""):
            notes.append("车牌首字没认准")
        if any(f.get(k) and "反推" in (f[k].get("how") or "") for k in ("gross", "tare", "net")):
            notes.append("毛皮净无标签，按毛−皮=净反推")
        rows.append({"来源图": mt.get("file", "—"), "磅房": mt.get("site", "—"), "单据": d["kind"], "车牌": d["plate"] or "—",
                     "毛重": C.fmt_t(d["gross_kg"]), "皮重": C.fmt_t(d["tare_kg"]), "净重": C.fmt_t(d["net_kg"]),
                     "称重时间": (d["weigh_at"] or "—")[5:16], "单号": d["no"] or "—", "最低字段分": f"{low:.2f}",
                     "识别说明": "；".join(notes) or "—", "_tone": "bad" if low < 0.80 else "warn" if low < 0.95 else ""})
    return {"type": "table", "title": f"这批逐张识别结果（{intake.ocr.LABEL}）",
            "columns": ["来源图", "磅房", "单据", "车牌", "毛重", "皮重", "净重", "称重时间", "单号", "最低字段分", "识别说明"],
            "rows": rows, "max_rows": 10}


def _tms_status(batch: str) -> Optional[dict]:
    rows = db.q("SELECT d.id, d.waybill_no, d.plate, d.weigh_no, d.net_t, d.op_at FROM tms_weigh_details d"
                " JOIN confirmations c ON c.waybill_no=d.waybill_no WHERE c.batch_id=? ORDER BY d.id", (batch,))
    if not rows:
        return None
    items = []
    for r in rows:
        c = db.one("SELECT * FROM tms_checks WHERE detail_id=? ORDER BY id DESC LIMIT 1", (r["id"],))
        st = ("待再核对" if c and c["result"] == "待再核对" else
              f"{c['result']}（{C.uname(c['by_user'])}{'：' + c['note'] if c['note'] else ''}）" if c else "待人核对")
        items.append({"运单": r["waybill_no"], "车牌": r["plate"], "磅单号": r["weigh_no"], "净重量（吨）": f"{r['net_t']:.2f}",
                      "写入时间": r["op_at"][5:16], "运输系统里核对": st, "_tone": "" if c and c["result"] == "核对无误" else "warn"})
    return {"type": "table", "title": "已写入运输系统「磅单信息明细」（到运输系统页面由另一人核对）",
            "columns": ["运单", "车牌", "磅单号", "净重量（吨）", "写入时间", "运输系统里核对"], "rows": items}


def act_tier(ctx: dict, params: dict) -> dict:
    batch = _b(params)
    res = compute(batch)
    ts = [t for t in res["trips"] if t["tier"] == params["tier"]]
    if not ts:
        return {"expand": [{"type": "note", "text": f"{params['tier']} · 没有：这批 {len(res['trips'])} 趟里没有落在这一档的。"}]}
    rows = [{"车牌": t["plate"], "运单": t["waybill_no"] or "—", "装货净重": C.fmt_t((t["load"] or {}).get("net")),
             "卸货净重": C.fmt_t((t["unload"] or {}).get("net")),
             "回填净重": C.fmt_t(t["settle"]["kg"]) if t["settle"] else "—",
             "取自": t["settle"]["from"] if t["settle"] else "—", "记录分": f"{t['record_score']:.2f}",
             "原因": t["issue"] or "—", "状态": t["status"],
             "_act": {"name": "doc.pair", "params": {"plate": t["plate"], "batch": batch}}} for t in ts]
    return {"expand": [{"type": "table", "title": f"{params['tier']} · {len(ts)} 趟",
                        "columns": ["车牌", "运单", "装货净重", "卸货净重", "回填净重", "取自", "记录分", "原因", "状态"],
                        "rows": rows, "max_rows": 12}]}


def act_pair(ctx: dict, params: dict) -> dict:
    res = compute(_b(params))
    ts = [t for t in res["trips"] if t["plate"] == params["plate"]]
    blocks = []
    for t in ts:
        editable = (t["tier"] == R.TIER_REVIEW and t["load"] is not None and t["unload"] is not None
                    and t["status"] == "待处理")
        blocks.append({"type": "pair_review", "trip": t, "batch": res["meta"]["id"],
                       "editable": editable,
                       "fixable": not editable and not t["status"].startswith("已写回") and not res["meta"]["sample"],
                       "can_rephoto": t["tier"] == R.TIER_REPHOTO and t["status"] == "待处理",
                       "reasons": ["识别错", "票面错", "其他"]})
    return {"expand": blocks}


_STOP = {"华南", "那趟", "这趟", "为啥", "为什么", "复核", "单据", "磅单", "运单", "有限", "公司", "一下", "帮我", "怎么"}


def _trip_words(t: dict) -> set[str]:
    words = {t["plate"], t["plate"][1:], t["plate"][-5:], t["waybill_no"] or ""}
    for s in ("load", "unload"):
        m = (t[s] or {}).get("meta") or {}
        words |= {m.get("site") or "", m.get("file") or ""}
    return {w for w in words if w}


def focus(ctx: dict, batch: Optional[str], text: str) -> list[dict]:
    """用户点名某一趟（车牌 / 磅房 / 收货方 / 运单号）时，直接打开这趟的复核卡并说明原因。"""
    batch = batch or intake.latest_batch()
    if not batch or not text:
        return []
    res = compute(batch)
    best, hits, said = 1, [], ""
    for t in res["trips"]:
        words = _trip_words(t)
        score, sub = max(((n, text[i:i + n]) for n in range(2, len(text) + 1) for i in range(len(text) - n + 1)
                          if text[i:i + n] not in _STOP and any(text[i:i + n] in w for w in words)), default=(0, ""))
        if score > best:
            best, hits, said = score, [t], sub
        elif score == best and score > 1:
            hits.append(t)
    if hits:
        C.step(ctx, "定位趟次", f"你的话里「{said}」对上本批 {len(res['trips'])} 趟中的 "
                              + "、".join(f"{t['plate']}（{t['tier']}）" for t in hits) + "，直接打开复核卡")
    blocks = []
    line = C.confirm_line()
    for t in hits:
        low = min(t["key_scores"], key=t["key_scores"].get)
        sites = "→".join(((t[s] or {}).get("meta") or {}).get("site") or SIDE_NAME[s] for s in ("load", "unload") if t[s])
        why = [f"{t['plate']}（{sites}）现在是「{t['tier']}」",
               f"记录分 {t['record_score']:.2f} = 关键字段最低分 {t['field_min']:.2f}（{low}）× 配对系数 {t['match_coef']}"
               + (f"（{t['match_why']}）" if t["match_why"] else "")]
        if t["tier"] != R.TIER_OK and t["record_score"] < line:
            why.append(f"低于可确认线 {line:.2f}，所以不能随整批确认")
        why += [r["text"] for r in t["rules"]]
        if (t.get("issue") or "").startswith("运输系统核对退回"):
            why.append(t["issue"] + "，改完可以再写回")
        why.append(f"建议：{t['suggest']}")
        blocks.append({"type": "note", "tone": "warn" if t["tier"] != R.TIER_OK else "", "text": "；".join(why) + "。"})
        blocks += act_pair(ctx, {"plate": t["plate"], "batch": batch})["expand"]
    return blocks


def _apply_edits(t: dict, edits: dict) -> tuple[dict, list]:
    out = {"load": dict(t["load"]) if t["load"] else None, "unload": dict(t["unload"]) if t["unload"] else None}
    changes = []
    for key, val in (edits or {}).items():
        side, field = key.split(".")
        if val in (None, "") or out.get(side) is None or field not in recognizer.FIELDS:
            continue
        if field in ("gross", "tare", "net"):
            new = recognizer.parse_value(field, str(val), None, "")
            if new is None:
                raise writes.Denied(f"{field_name(key)}「{val}」不是有效吨数")
        else:
            new = recognizer.parse_value(field, str(val), None, (t.get("date") or db.now())[:4])
            if new is None:
                raise writes.Denied(f"{SIDE_NAME[side]}{recognizer.FIELD_CN[field]}「{val}」格式不对")
            if field == "at":
                new = new[5:16]
        if out[side].get(field) != new:
            changes.append({"field": key, "from": out[side].get(field), "to": new})
            out[side][field] = new
    return out, changes


def _side_tms(d: dict) -> dict:
    """写运输系统用：磅房、单据照片、毛皮称重时间。"""
    mt = d.get("meta") or {}
    times = mt.get("times") or []
    first, last = (times[0], times[-1]) if times else (None, None)
    tare_at, gross_at = (first, last) if d["kind"] == "装货单" else (last, first)
    return {"site": mt.get("site"), "image": d["image"], "tare_at": tare_at, "gross_at": gross_at}


def act_trip_draft(ctx: dict, params: dict) -> dict:
    batch = _b(params)
    res = compute(batch)
    t = next((x for x in res["trips"] if x["trip_id"] == params["trip_id"]), None)
    if not t or t["status"] != "待处理":
        raise writes.Denied("这一趟已处理或不存在，请刷新")
    if t["tier"] != R.TIER_REVIEW:
        raise writes.Denied("只有「需复核」的趟次可以在这里写回")
    if not (t["load"] and t["unload"]):
        raise writes.Denied("缺一端单据，到齐后再写回")
    sides, changes = _apply_edits(t, params.get("edits") or {})
    reason = (params.get("reason") or "").strip()
    if changes and not reason:
        raise writes.Denied("改了识别值，须选原因（识别错 / 票面错 / 其他）")
    tol = C.cfg()["r01_kg"]
    for side in ("load", "unload"):
        s = sides[side]
        if None in (s["gross"], s["tare"], s["net"]):
            raise writes.Denied("还有留空的格子没填，不能写回")
        if abs(s["gross"] - s["tare"] - s["net"]) > tol:
            raise writes.Denied(f"{SIDE_NAME[side]}毛重 − 皮重 ≠ 净重（差 {abs(s['gross'] - s['tare'] - s['net'])} kg），"
                                f"改值后三数要对得上")
    nl, nu = sides["load"]["net"], sides["unload"]["net"]
    settle = (nu, "卸货单") if nu < nl else (nl, "装货单")
    wb = params.get("waybill_no") or t["waybill_no"]
    if wb not in [c["waybill_no"] for c in t["candidates"]]:
        raise writes.Denied("选的运单不在候选里")
    taken = {c["waybill_no"] for c in db.q("SELECT waybill_no FROM confirmations WHERE batch_id=?", (batch,))}
    if wb in taken and not tms_sim.returned(wb):
        raise writes.Denied(f"运单 {wb} 已经配过另一趟回单")
    wb_plate = db.one("SELECT plate FROM tms_waybills WHERE waybill_no=?", (wb,))["plate"]
    snap = {"batch_id": batch, "trip_id": t["trip_id"], "plate": wb_plate, "read_plate": t["plate"], "waybill_no": wb,
            "date": t["date"],
            "load": {k: sides["load"][k] for k in ("no", "at", "gross", "tare", "net")},
            "unload": {k: sides["unload"][k] for k in ("no", "at", "gross", "tare", "net")},
            "tms": {"load": _side_tms(t["load"]), "unload": _side_tms(t["unload"])},
            "settle_kg": settle[0], "settle_from": settle[1], "changes": changes, "reason": reason,
            "rules": [r["id"] for r in t["rules"]], "record_score": t["record_score"]}
    rows = [["车牌 / 运单", f"{wb_plate} / {wb}"], ["回填净重", f"{settle[0] / 1000:.2f} 吨（取自{settle[1]}）"]]
    if wb_plate != t["plate"]:
        rows.append(["车牌", f"以运单为准写 {wb_plate}（单上识别为 {t['plate']}）"])
    for c in changes:
        rows.append([f"改值 · {field_name(c['field'])}", f"{_fv(c['field'], c['from'])} → {_fv(c['field'], c['to'])}（{reason}）"])
    rows.append(["写入位置", "运输系统：回单上传 + 磅单信息明细（写完回读核对）"])
    a = C.draft_action(ctx, "doc.trip_confirm", "本岗确认", snap, label="写回本趟", title="写回这一趟",
                       question="确认后上传两张单据照片、写入磅单信息明细并回填毛皮净到运输系统，写完回读核对。", rows=rows, ok_label="确认写回")
    return {"ask": C.ask_from_action(a)}


def act_rephoto_draft(ctx: dict, params: dict) -> dict:
    batch = _b(params)
    res = compute(batch)
    t = next((x for x in res["trips"] if x["trip_id"] == params["trip_id"]), None)
    if not t:
        raise writes.Denied("这一趟不存在，请刷新")
    v = db.one("SELECT driver FROM vehicles WHERE plate=?", (t["plate"],)) or {"driver": "司机"}
    snap = {"batch_id": batch, "trip_key": f"{batch}-{t['plate']}-{t['trip_id']}", "plate": t["plate"],
            "driver": v["driver"], "reason": t["issue"], "date": res["meta"]["date"]}
    a = C.draft_action(ctx, "doc.rephoto", "本岗确认", snap, label="@司机重拍", title="通知司机重拍",
                       question=f"通知 {t['plate']} {v['driver']}：{t['suggest']}。",
                       rows=[["原因", t["issue"]], ["通知方式", "司机小程序待办（消息通道未接入）"]], ok_label="发出通知")
    return {"ask": C.ask_from_action(a)}


def act_fix_draft(ctx: dict, params: dict) -> dict:
    """看不清的格子人工补录（POC-40）：只改星港物流这边的识别结果，确认后按补录值重新机审。"""
    batch = _b(params)
    res = compute(batch)
    t = next((x for x in res["trips"] if x["trip_id"] == params.get("trip_id")), None)
    if not t:
        raise writes.Denied("这一趟不存在，请刷新")
    if t["status"].startswith("已写回"):
        raise writes.Denied("这一趟已写回运输系统，要改请在运输系统点「有出入」退回")
    reason = (params.get("reason") or "").strip()
    if not reason:
        raise writes.Denied("补录须选原因（识别错 / 票面错 / 其他）")
    docs = {d["doc_id"]: d for d in res["docs"]}
    fixes, rows = [], []
    for key, val in (params.get("values") or {}).items():
        side, field = key.split(".")
        view = t.get(side)
        if not view or field not in recognizer.FIELDS or str(val).strip() == "":
            continue
        d = docs[view["doc_id"]]
        new = recognizer.parse_value(field, str(val), d["weigh_at"], res["meta"]["date"][:4])
        if new is None:
            raise writes.Denied(f"{SIDE_NAME[side]}{recognizer.FIELD_CN[field]}「{val}」格式不对"
                                + ("（吨数，如 33.04）" if field in ("gross", "tare", "net") else
                                   "（如 10-31 18:29）" if field == "at" else "（如 临A16500D）" if field == "plate" else ""))
        old = d[recognizer.COLUMN[field]]
        shown = view.get(field) if field != "at" else view.get("at")
        fixes.append({"doc_id": d["doc_id"], "side": side, "field": field, "before": old, "after": new})
        rows.append([f"{SIDE_NAME[side]} · {recognizer.FIELD_CN[field]}",
                     f"{'看不清' if shown is None else _fv(field, old)} → {_fv(field, new)}"])
    if not fixes:
        raise writes.Denied("没有填任何格子")
    for side in ("load", "unload"):
        mine = {f["field"]: f["after"] for f in fixes if f["side"] == side}
        if not ({"gross", "tare", "net"} & mine.keys()) or not t.get(side):
            continue
        d = docs[t[side]["doc_id"]]
        g, ta, n = (mine.get(k, d[recognizer.COLUMN[k]]) for k in ("gross", "tare", "net"))
        if None not in (g, ta, n) and abs(g - ta - n) > C.cfg()["r01_kg"]:
            raise writes.Denied(f"{SIDE_NAME[side]}毛重 {g / 1000:.2f} − 皮重 {ta / 1000:.2f} ≠ 净重 {n / 1000:.2f}，"
                                f"三个数要对得上（看不清的也一起填上）")
    snap = {"batch_id": batch, "trip_id": t["trip_id"], "plate": t["plate"], "fixes": fixes, "reason": reason}
    rows.append(["原因", reason])
    rows.append(["保存后", "只改星港物流这边的识别结果，按补录值重新配对、匹配运单、定档；原图与识别原值保留可回看"])
    a = C.draft_action(ctx, "doc.fix", "本岗确认", snap, label="保存补录", title="保存看不清字段的补录",
                       question=f"把 {t['plate']} 这一趟 {len(fixes)} 处看不清的格子按你填的值保存，并重新机审。不写运输系统。",
                       rows=rows, ok_label="确认保存")
    return {"ask": C.ask_from_action(a)}


@writes.register("doc.fix")
def exec_fix(snap: dict, uid: str, ctx: dict) -> dict:
    batch = snap["batch_id"]
    for f in snap["fixes"]:
        db.x("INSERT INTO doc_fixes(doc_id, batch_id, field, before, after, reason, plate_hint, by_user, at, draft_id)"
             " VALUES(?,?,?,?,?,?,?,?,?,?)",
             (f["doc_id"], batch, f["field"], json.dumps(f["before"], ensure_ascii=False), json.dumps(f["after"], ensure_ascii=False),
              snap["reason"], snap["plate"], uid, db.now(), ctx["draft_id"]))
    res = compute(batch)
    ids = {f["doc_id"] for f in snap["fixes"]}
    t = next((x for x in res["trips"] if any((x[s] or {}).get("doc_id") in ids for s in ("load", "unload"))), None)
    after = (f"重新机审后 {t['plate']} 为「{t['tier']}」，记录分 {t['record_score']:.2f}"
             + (f"（{t['issue']}）" if t["issue"] else "")) if t else "重新机审完成"
    return {"summary": f"已保存 {len(snap['fixes'])} 处补录（{snap['reason']}）；{after}",
            "rows": [[f"{SIDE_NAME[f['side']]} · {recognizer.FIELD_CN[f['field']]}", _fv(f["field"], f["after"])] for f in snap["fixes"]],
            "module": "doc", "intent_params": {"batch": batch}}


def _write_tms(waybill_no: str, plate: str, src: dict, settle_kg: int, load_net: int, weigh_nos: list[str],
               photos: list[str], tms: dict, uid: str, draft_id: str) -> tuple[int, list[str]]:
    """回单上传 + 写磅单信息明细 + 回读逐项核对。返回 (明细行号, 不一致项)。"""
    tms_sim.write_receipt(waybill_no, src["gross"], src["tare"], settle_kg, load_net, weigh_nos[-1], photos, uid, draft_id)
    want = {"waybill_no": waybill_no, "site": tms.get("site"), "weigh_no": src["no"], "plate": plate, "photos": photos,
            "tare_t": round(src["tare"] / 1000, 2), "tare_at": tms.get("tare_at"),
            "gross_t": round(src["gross"] / 1000, 2), "gross_at": tms.get("gross_at"), "net_t": round(settle_kg / 1000, 2)}
    did = tms_sim.write_weigh_detail(want, uid, draft_id)
    got = tms_sim.read_weigh_detail(did)
    diff = [name for key, name in (("plate", "车牌号"), ("weigh_no", "磅单号"), ("gross_t", "毛重"), ("tare_t", "皮重"),
                                   ("net_t", "净重量"), ("photos", "磅单照片")) if got.get(key) != want[key]]
    return did, diff


@writes.register("doc.batch_confirm")
def exec_batch(snap: dict, uid: str, ctx: dict) -> dict:
    batch = snap["batch_id"]
    res = compute(batch)
    by_wb = {t["waybill_no"]: t for t in res["trips"]}
    done, details, bad = 0, [], []
    for s in snap["trips"]:
        t = by_wb.get(s["waybill_no"])
        if not t or t["tier"] != R.TIER_OK or t["settle"]["kg"] != s["settle_kg"]:
            raise writes.Denied(f"{s['plate']} 的机审结果已变化，请回到批次结论重新确认")
    for s in snap["trips"]:
        t = by_wb[s["waybill_no"]]
        src_key = "unload" if t["settle"]["from"] == "卸货单" else "load"
        src = t[src_key]
        wb_plate = db.one("SELECT plate FROM tms_waybills WHERE waybill_no=?", (t["waybill_no"],))["plate"]
        did, diff = _write_tms(t["waybill_no"], wb_plate, src, t["settle"]["kg"], t["load"]["net"],
                               [t["load"]["no"], t["unload"]["no"]], [t["load"]["image"], t["unload"]["image"]],
                               _side_tms(src), uid, ctx["draft_id"])
        details.append(did)
        if diff:
            bad.append(f"{t['plate']}：{'、'.join(diff)}")
        db.x("INSERT INTO confirmations(batch_id, trip_id, waybill_no, plate, date, entrust_no, ship, load_gross_kg,"
             " load_tare_kg, load_net_kg, unload_gross_kg, unload_tare_kg, unload_net_kg, settle_kg, settle_from,"
             " weigh_nos, tier, edits, reason, confirmer, confirmed_at, handle_min, needs_review, draft_id)"
             " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
             (batch, f"{batch}-{t['waybill_no']}", t["waybill_no"], wb_plate, t["date"], t["entrust_no"], t["ship"],
              t["load"]["gross"], t["load"]["tare"], t["load"]["net"], t["unload"]["gross"], t["unload"]["tare"],
              t["unload"]["net"], t["settle"]["kg"], t["settle"]["from"],
              json.dumps([t["load"]["no"], t["unload"]["no"]]), R.TIER_OK, None, None, uid, db.now(),
              round(0.5 / max(1, len(snap["trips"])) * 60, 2), 0, ctx["draft_id"]))
        done += 1
    cfg = C.cfg()
    n = max(cfg["sample_min"], math.ceil(done * cfg["sample_rate"]))
    picks = random.Random(batch).sample(snap["trips"], min(n, done))
    for p in picks:
        db.x("INSERT INTO samples(batch_id, trip_id, plate, result, note, by_user, at) VALUES(?,?,?,?,?,?,?)",
             (batch, f"{batch}-{p['waybill_no']}", p["plate"], "待抽检", "", None, db.now()))
    summary = (f"已写回运输系统 {done} 趟（上传回单照片、写入磅单信息明细、回填毛皮净）；"
               f"回读核对 {'全部一致' if not bad else '有 ' + str(len(bad)) + ' 趟不一致'}；按规则抽出 {len(picks)} 趟待对账主管抽检")
    return {"summary": summary, "rows": [["写回", f"{done} 趟"], ["回读核对", "；".join(bad) or f"{done} 趟逐项一致（车牌号、磅单号、毛重、皮重、净重量、照片）"],
                                         ["抽检", "、".join(p["plate"] for p in picks)], ["草稿", ctx["draft_id"]]],
            "links": [{"label": "到运输系统「磅单信息明细」核对", "url": "/tms.html#weigh", "note": "须由写入人以外的人核对"}],
            "module": "doc", "intent_params": {"batch": batch}}


@writes.register("doc.trip_confirm")
def exec_trip(snap: dict, uid: str, ctx: dict) -> dict:
    side = "unload" if snap["settle_from"] == "卸货单" else "load"
    src = snap[side]
    tms = snap.get("tms") or {}
    photos = [x["image"] for x in (tms.get("load"), tms.get("unload")) if x]
    did, diff = _write_tms(snap["waybill_no"], snap["plate"], src, snap["settle_kg"], snap["load"]["net"],
                           [snap["load"]["no"], snap["unload"]["no"]], photos, tms.get(side) or {}, uid, ctx["draft_id"])
    batch = snap["batch_id"]
    date = snap.get("date") or (seed.BATCH_DATE if batch == SAMPLE else db.now()[:10])
    db.x("INSERT INTO confirmations(batch_id, trip_id, waybill_no, plate, date, entrust_no, ship, load_gross_kg,"
         " load_tare_kg, load_net_kg, unload_gross_kg, unload_tare_kg, unload_net_kg, settle_kg, settle_from,"
         " weigh_nos, tier, edits, reason, confirmer, confirmed_at, handle_min, needs_review, draft_id)"
         " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
         (batch, f"{batch}-{snap['waybill_no']}", snap["waybill_no"], snap["plate"], date, None, None,
          snap["load"]["gross"], snap["load"]["tare"], snap["load"]["net"], snap["unload"]["gross"],
          snap["unload"]["tare"], snap["unload"]["net"], snap["settle_kg"], snap["settle_from"],
          json.dumps([snap["load"]["no"], snap["unload"]["no"]]), R.TIER_REVIEW,
          json.dumps(snap["changes"], ensure_ascii=False) if snap["changes"] else None, snap["reason"] or None,
          uid, db.now(), 5.0, 0, ctx["draft_id"]))
    ch = "；".join(f"{field_name(c['field'])} {_fv(c['field'], c['from'])}→{_fv(c['field'], c['to'])}" for c in snap["changes"])
    return {"summary": f"{snap['plate']} 已写回运单 {snap['waybill_no']}，回填净重 {snap['settle_kg'] / 1000:.2f} 吨（取自{snap['settle_from']}）"
                       + (f"；改值：{ch}（{snap['reason']}）" if ch else "")
                       + ("；回读核对逐项一致" if not diff else f"；回读发现不一致：{'、'.join(diff)}"),
            "rows": [["运输系统磅单信息明细", f"第 {did} 行"], ["回读核对", "车牌号、磅单号、毛重、皮重、净重量、照片 逐项一致" if not diff else "、".join(diff)]],
            "links": [{"label": "到运输系统「磅单信息明细」核对这一行", "url": f"/tms.html#weigh-{did}", "note": "须由写入人以外的人核对"}],
            "module": "doc", "intent_params": {"batch": batch}}


@writes.register("doc.rephoto")
def exec_rephoto(snap: dict, uid: str, ctx: dict) -> dict:
    db.x("INSERT INTO rephotos(batch_id, trip_id, plate, date, reason, notified_by, at) VALUES(?,?,?,?,?,?,?)",
         (snap["batch_id"], snap["trip_key"], snap["plate"], snap.get("date") or seed.BATCH_DATE, snap["reason"], uid, db.now()))
    return {"summary": f"已记下重拍待办：{snap['plate']} {snap['driver']}（{snap['reason']}）。消息通道未接入，司机小程序待办里可见",
            "module": "doc", "intent_params": {"batch": snap["batch_id"]}}


# —— 抽检与审核周报（DOC-024）——

def weekly(start: str, end: str) -> dict:
    cs = db.q("SELECT * FROM confirmations WHERE date BETWEEN ? AND ?", (start, end))
    n = len(cs)
    if not n:
        return {"trips": 0}
    auto = sum(1 for c in cs if c["tier"] == R.TIER_OK and not c["edits"])
    edits = Counter(c["reason"] for c in cs if c["edits"])
    batches = {c["batch_id"] for c in cs}
    marks = ",".join("?" * len(batches))
    smp = db.q(f"SELECT * FROM samples WHERE batch_id IN ({marks}) AND result<>'待抽检'", tuple(batches))
    err = sum(1 for s in smp if s["result"] == "发现错误")
    reph = db.one("SELECT COUNT(*) AS n FROM rephotos WHERE date BETWEEN ? AND ?", (start, end))["n"]
    avg = sum(c["handle_min"] or 0 for c in cs) / n
    return {"trips": n, "auto_rate": auto / n, "edit_rate": sum(edits.values()) / n, "edits": dict(edits),
            "sampled": len(smp), "sample_err": err, "sample_err_rate": (err / len(smp)) if smp else 0,
            "rephoto": reph, "rephoto_rate": reph / n, "avg_min": avg}


def act_audit(ctx: dict, params: dict) -> dict:
    batch = _b(params)
    blocks: list[dict] = []
    smp = db.q("SELECT * FROM samples WHERE batch_id=? ORDER BY id", (batch,))
    if not smp:
        blocks.append({"type": "note", "text": f"本批还没整批确认。确认后按 {C.cfg()['sample_rate']:.0%} 现抽（每批不少于 {C.cfg()['sample_min']} 趟）。"})
    else:
        confs = {c["trip_id"]: c for c in db.q("SELECT * FROM confirmations WHERE batch_id=?", (batch,))}
        rows = []
        for s in smp:
            c = confs.get(s["trip_id"], {})
            row = {"车牌": s["plate"], "运单": c.get("waybill_no", "—"), "结算净重": C.fmt_t(c.get("settle_kg")),
                   "取自": c.get("settle_from", "—"), "抽检结论": s["result"], "抽检人": C.uname(s["by_user"])}
            if s["result"] == "待抽检":
                row["_acts"] = [{"label": "抽检通过", "act": {"name": "doc.sample_draft", "params": {"id": s["id"], "result": "通过"}}},
                                {"label": "发现错误", "act": {"name": "doc.sample_draft", "params": {"id": s["id"], "result": "发现错误"}}}]
            rows.append(row)
        blocks.append({"type": "table", "title": f"本批抽检样本 · {len(smp)} 趟（抽检人须为对账主管）",
                       "columns": ["车牌", "运单", "结算净重", "取自", "抽检结论", "抽检人"], "rows": rows})
    w = weekly(*seed.WEEK)
    if w["trips"]:
        ed = "、".join(f"{k} {v}" for k, v in sorted(w["edits"].items(), key=lambda kv: -kv[1])) or "无"
        blocks.append({"type": "kv", "title": "上周审核周报（12月14日—12月20日，由确认记录现算）", "items": [
            ["趟数", f"{w['trips']} 趟"], ["自动通过率", f"{w['auto_rate']:.1%}"],
            ["人工改值率", f"{w['edit_rate']:.1%}（{ed}）"],
            ["抽检差错率", f"{w['sample_err_rate']:.1%}（抽 {w['sampled']} 趟，错 {w['sample_err']} 趟）"],
            ["退回重拍率", f"{w['rephoto_rate']:.1%}（{w['rephoto']} 趟）"], ["平均处理时长", f"{w['avg_min']:.1f} 分钟/趟"]]})
    rvs = db.q("SELECT * FROM rule_versions ORDER BY created_at")
    blocks.append({"type": "kv", "title": "审核分工与规则版本", "items": [
        ["一 机审", "本机识别 + 规则引擎定档；净重只由规则计算"],
        ["二 人审", "承运商回单员看原图确认写回；对账复核人不得是本批回单确认人"],
        ["三 运输系统核对", "写入后回读逐项比对；再由写入人以外的人在运输系统「磅单信息明细」里点核对"],
        ["四 抽检", "星港物流对账主管；发现错误时本批其余可确认趟次退回人审，可确认线上调 0.02"],
        ["规则版本", "；".join(f"{r['version']} 可确认线 {r['confirm_line']:.2f}（{r['reason']}）" for r in rvs)]]})
    return {"expand": blocks}


def act_sample_draft(ctx: dict, params: dict) -> dict:
    s = db.one("SELECT * FROM samples WHERE id=?", (params["id"],))
    if not s or s["result"] != "待抽检":
        raise writes.Denied("这条抽检已处理")
    others = db.one("SELECT COUNT(*) AS n FROM confirmations WHERE batch_id=? AND tier=? AND trip_id<>?",
                    (s["batch_id"], R.TIER_OK, s["trip_id"]))["n"]
    line = C.confirm_line()
    rows = [["车牌", s["plate"]], ["结论", params["result"]]]
    if params["result"] == "发现错误":
        rows += [["影响", f"本批其余 {others} 趟可确认记录退回人审"],
                 ["可确认线", f"{line:.2f} → {line + C.cfg()['line_step']:.2f}（记新规则版本）"]]
    snap = {"sample_id": s["id"], "batch_id": s["batch_id"], "trip_id": s["trip_id"], "plate": s["plate"],
            "result": params["result"], "line_before": line}
    a = C.draft_action(ctx, "doc.sample", "本岗确认", snap, label="记录抽检结论", title="记录抽检结论",
                       question="确认后写入抽检记录。", rows=rows, ok_label="确认")
    return {"ask": C.ask_from_action(a)}


@writes.register("doc.sample")
def exec_sample(snap: dict, uid: str, ctx: dict) -> dict:
    batch = snap.get("batch_id", SAMPLE)
    confirmers = {c["confirmer"] for c in db.q("SELECT confirmer FROM confirmations WHERE batch_id=?", (batch,))}
    if uid in confirmers:
        raise writes.Denied("你确认过本批回单，抽检须换人")
    db.x("UPDATE samples SET result=?, by_user=?, at=?, note=? WHERE id=?",
         (snap["result"], uid, db.now(), ctx.get("note", ""), snap["sample_id"]))
    if snap["result"] != "发现错误":
        return {"summary": f"{snap['plate']} 抽检通过", "module": "doc"}
    db.x("UPDATE confirmations SET needs_review=1 WHERE batch_id=? AND tier=? AND trip_id<>?",
         (batch, R.TIER_OK, snap["trip_id"]))
    cnt = db.one("SELECT COUNT(*) AS n FROM confirmations WHERE batch_id=? AND needs_review=1", (batch,))["n"]
    new_line = round(snap["line_before"] + C.cfg()["line_step"], 2)
    ver = f"RV-{db.one('SELECT COUNT(*) AS n FROM rule_versions')['n'] + 1}"
    db.x("INSERT INTO rule_versions VALUES(?,?,?,?,?)",
         (ver, new_line, f"{snap['plate']} 抽检发现错误，上调 0.02", uid, db.now()))
    return {"summary": f"{snap['plate']} 抽检发现错误：本批其余 {cnt} 趟退回人审；可确认线 {snap['line_before']:.2f} → {new_line:.2f}（{ver}）",
            "module": "doc"}


ACTS = {"doc.tier": act_tier, "doc.pair": act_pair, "doc.trip_draft": act_trip_draft, "doc.fix_draft": act_fix_draft,
        "doc.rephoto_draft": act_rephoto_draft, "doc.audit": act_audit, "doc.sample_draft": act_sample_draft}
