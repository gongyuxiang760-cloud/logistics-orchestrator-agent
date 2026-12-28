"""车货匹配（A07 v3.0 · US-P0-24 / 25）：一句话 → 货源、承载与缺口、走法与成本、收益、承运商分配、补能与接续。

工作流：六环顺序固定、全部确定性计算（engine/match_rules + 甲方原表引擎 + 模拟运输系统数据）；
唯一写操作是承运商委派，申请 + 审批 → 建单 → 读回核对。子模块之间不互相调用。
"""
from __future__ import annotations

import json
import math
import re
from datetime import date, timedelta
from decimal import Decimal
from statistics import median
from typing import Any, Optional

from .. import db, writes
from ..adapters import amap, tms_sim
from ..contract import envelope
from ..engine import match_rules as R
from ..engine.a03 import EB, LANE_DEST, LANE_WORDS, LOCK
from . import calc as A03
from . import common as C

D = Decimal
OWN = "星港物流自营"
NEAR = {"lane1": ("河川市", "都安", "新宁市", "武鸣"), "lane2": ("百山市", "田东")}
CN = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10, "半": 0.5}
RANGE_DEFAULT, WAGE_DEFAULT, BACK_T_DEFAULT = "180", "800", "20"
KEY_DOCS = ("license_exp", "transport_exp")


def _num(s: str) -> float:
    return float(CN[s]) if s in CN else float(s)


def _s(x: Any) -> str:
    d = D(str(x))
    return format(d.quantize(D(1)) if d == d.to_integral() else d.normalize(), "f")


def _j(v: Any) -> Any:
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, dict):
        return {k: _j(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_j(x) for x in v]
    return v


def _has(p: dict, k: str) -> bool:
    return p.get(k) not in (None, "")


# —— 取条件（MATCH-001 / 002）——

def parse(text: str, base: Optional[dict] = None) -> dict:
    p = dict(base or {})
    t = text
    for key, pat in (("back_price", r"回程(?:运价|吨价)\s*(\d+(?:\.\d+)?)"), ("comp", r"压车补偿\s*(\d+(?:\.\d+)?)"),
                     ("range_km", r"充满[^\d，,。]{0,6}(\d+)\s*(?:公里|km)"), ("wage_day", r"日工资\s*(\d+)"),
                     ("own_n", r"自有\s*(\d+)\s*(?:台|辆)")):
        m = re.search(pat, t)
        if m:
            p[key] = m.group(1)
            t = t[:m.start()] + t[m.end():]
    m = re.search(r"回程[^，,。\d]{0,4}?(\d+(?:\.\d+)?)\s*吨", t)
    if m:
        p["back_t"] = m.group(1)
        t = t[:m.start()] + t[m.end():]
    m = re.search(r"等\s*(\d+(?:\.\d+)?|[一两二三四五半])\s*天", t)
    if m:
        p["wait"] = _s(_num(m.group(1)))
        t = t[:m.start()] + t[m.end():]
    m = re.search(r"(\d+(?:\.\d+)?)\s*万\s*吨", t)
    if m:
        p["total_t"] = _s(D(m.group(1)) * 10000)
        t = t[:m.start()] + t[m.end():]
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*吨(?!/)", t):
        v = D(m.group(1))
        if v >= 100:
            p["total_t"] = _s(v)
        else:
            p["tons"] = _s(v)
    m = re.search(r"运价\s*(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*元\s*/?\s*(?:每)?吨", t)
    if m:
        p["price"] = m.group(1) or m.group(2)
    if re.search(r"这个月|一个月|本月|这一个月", t):
        p["days"] = "30"
    elif "半个月" in t:
        p["days"] = "15"
    elif "两周" in t:
        p["days"] = "14"
    else:
        m = re.search(r"(\d+|[一两二三四五六])\s*个月", t)
        if m:
            p["days"] = _s(_num(m.group(1)) * 30)
        else:
            m = re.search(r"(\d+)\s*天", t)
            if m:
                p["days"] = m.group(1)
    if re.search(r"情形Ⅱ|情形2|情形二|非星联交通", t):
        p["toll_mode"] = "1"
    hit = None
    for lane, words in LANE_WORDS.items():
        if any(w in t for w in words):
            hit = lane
    if hit:
        p["lane"] = hit
        p.pop("lane_unknown", None)
    # v0.31 高德泛化线路：任意「A到B」；两条基准仍走原表，其余由地图解析并注册
    route = amap.parse_route(t)
    if route:
        o, d = route
        if o == "海港市" and d == "都安":
            p["lane"] = "lane1"
        elif o == "海港市" and d == "田东":
            p["lane"] = "lane2"
        else:
            p["lane"] = amap.route_key(o, d)
            p["lane_from"], p["lane_to"] = o, d
        p.pop("lane_unknown", None)
    elif re.search(r"(到|去|往)[^，,。]{1,8}", t) and not (base or {}).get("lane"):
        p["lane_unknown"] = True
    for cg in sorted(A03.DYN_CARGOS, key=len, reverse=True):
        if cg in text:
            p["cargo"] = cg
            break
    if "煤" in text:
        p["cargo"] = "煤炭"
    return p


def missing(p: dict) -> Optional[dict]:
    if p.get("lane_unknown") or not _has(p, "lane"):
        return {"key": "lane", "title": "选线路",
                "question": "没识别出线路。可直接说任意起讫点（如「临海市港到百山市」），或先选原表基准线路：",
                "options": [{"label": "海港市码头→都安（煤炭）", "fill": {"lane": "lane1"}},
                            {"label": "海港市→田东锦鑫（煤炭）", "fill": {"lane": "lane2"}}]}
    if not _has(p, "total_t"):
        return {"key": "total_t", "title": "补总量", "question": "这批货一共要运多少吨？承载和缺口按总量算：",
                "options": [{"label": f"{n}", "fill": {"total_t": v}} for n, v in
                            (("5000 吨", "5000"), ("1 万吨", "10000"), ("2 万吨", "20000"))]}
    if not _has(p, "days"):
        return {"key": "days", "title": "补工期", "question": "要在多少天内运完？车数按工期算：",
                "options": [{"label": f"{d} 天", "fill": {"days": str(d)}} for d in (15, 30, 60)]}
    return None


def _ensure_lane_match(p: dict) -> Optional[dict]:
    """动态线路经高德/OSRM/内置路网解析后注册进引擎线路表，并给本模块补目的地近邻词。"""
    info = A03._ensure_lane(p)
    if info and p.get("lane") not in ("lane1", "lane2"):
        LANE_DEST[p["lane"]] = (info["dest_clean"],)
    return info


def _clean(p: dict) -> tuple[dict, list[str]]:
    """把条件转成数字；不合理的不用，记下来告诉人。"""
    lane = EB.LANES[p["lane"]]
    bad: list[str] = []

    def num(key: str, name: str, dflt: Any, lo: float, hi: float) -> D:
        v = p.get(key)
        if v in (None, ""):
            return D(str(dflt))
        try:
            d = D(str(v).strip())
        except Exception:
            bad.append(f"{name}填的「{v}」不是数字")
            return D(str(dflt))
        if d < D(str(lo)) or d > D(str(hi)):
            bad.append(f"{name}填的「{v}」不合理")
            return D(str(dflt))
        return d

    c = {"lane": p["lane"], "lane_name": lane["name"], "cargo": lane["cargo"],
         "total_t": num("total_t", "总量", 10000, 1, 2000000), "days": int(num("days", "工期", 30, 1, 365)),
         "price": num("price", "运价", lane["out"]["price_ref"], 1, 1000),
         "tons": num("tons", "实载", lane["out"]["tons"], 1, 49),
         "toll_mode": 1 if str(p.get("toll_mode") or "0") == "1" else 0,
         "back_t": num("back_t", "回程吨数", BACK_T_DEFAULT, 1, 49),
         "back_price": num("back_price", "回程运价", lane["back"]["price_ref"], 1, 1000),
         "comp": num("comp", "压车补偿", 0, 0, 100000),
         "range_km": num("range_km", "每次充满可跑里程", RANGE_DEFAULT, 30, 1000),
         "wage_day": num("wage_day", "司机日工资", WAGE_DEFAULT, 0, 10000)}
    c["price_given"] = _has(p, "price")
    c["wait_user"] = num("wait", "回程等几天", 0, 0, 10) if _has(p, "wait") else None
    c["own_n"] = int(num("own_n", "自有可用车", 0, 0, 500)) if _has(p, "own_n") else None
    return c, bad


# —— 读数据 ——

def _window() -> tuple[str, str]:
    t = date.fromisoformat(C.today())
    return (t - timedelta(days=30)).isoformat(), (t - timedelta(days=1)).isoformat()


def _own_fleet(lane: str, d0: str, d1: str, tons: D) -> list[dict]:
    """车队 55 台台账起步：5 台原表建档 + 50 台演示假数据（待车队真实信息替换）；未建档的不默认可用。"""
    today = C.today()
    busy_wb = {w["plate"] for w in db.q("SELECT plate FROM tms_waybills WHERE carrier=? AND status='运输中'", (OWN,))}
    fam: dict[str, int] = {}
    for w in tms_sim.lane_waybills(LANE_DEST[lane], d0, d1):
        if w["carrier"] == OWN:
            fam[w["plate"]] = fam.get(w["plate"], 0) + 1
    perf = {r["plate"]: (int(r["n"] or 0), int(r["bad"] or 0)) for r in db.q(
        "SELECT plate, COUNT(*) AS n, SUM(CASE WHEN status='异常' THEN 1 ELSE 0 END) AS bad "
        "FROM tms_waybills WHERE carrier=? AND substr(start_at,1,10)>=? AND substr(start_at,1,10)<=? "
        "GROUP BY plate", (OWN, d0, d1))}
    out = []
    for row in db.q("SELECT * FROM fleet_roster WHERE carrier=? ORDER BY plate", (OWN,)):
        plate = row["plate"]
        src = row.get("source") or ("待收集" if not row["collected"] else "原表建档")
        if not row["collected"] or not row.get("model"):
            out.append({"plate": plate, "model": "待收集", "driver": "待收集", "cap_t": None, "state": "待收集",
                        "collected": False, "source": "待收集", "ok": False,
                        "why": "档案待车队收集（车型、司机、证照、状态）",
                        "lane_trips": fam.get(plate, 0), "trips_30d": 0, "bad_30d": 0,
                        "flags": {"model": False, "cap": False, "doc": False, "time": False,
                                  "contract": False, "dist": None}})
            continue
        busy = plate in busy_wb or row.get("status") == "运输中"
        why = []
        model_ok = bool(row["model"]) and "牵引车" in row["model"]
        if not model_ok:
            why.append(f"车型不符（{row['model']}，非专用牵引车）")
        cap_ok = bool(row["cap_t"]) and D(str(row["cap_t"])) >= D(str(tons))
        if not cap_ok:
            why.append(f"额定载重 {_s(row['cap_t'])} 吨不足（本单实载 {_s(tons)} 吨）")
        if busy:
            why.append("今天在运输中")
        miss = [n for k, n in (("license_exp", "行驶证有效期"), ("transport_exp", "道路运输证有效期")) if not row.get(k)]
        if miss:
            why.append(f"档案缺{'、'.join(miss)}")
        exp = [n for k, n in (("license_exp", "行驶证"), ("transport_exp", "道路运输证"))
               if row.get(k) and row[k] < today]
        if exp:
            why.append(f"{'、'.join(exp)}已过期")
        n30, bad30 = perf.get(plate, (0, 0))
        out.append({"plate": plate, "model": row["model"], "driver": row["driver"], "cap_t": row["cap_t"],
                    "state": "运输中" if busy else "空闲", "collected": True, "source": src,
                    "ok": not why, "why": "；".join(why) or "可用", "lane_trips": fam.get(plate, 0),
                    "trips_30d": n30, "bad_30d": bad30,
                    "flags": {"model": model_ok, "cap": cap_ok, "doc": not miss and not exp,
                              "time": not busy, "contract": True, "dist": None}})
    out.sort(key=lambda x: (not x["ok"], -x["lane_trips"], x["plate"]))
    return out


def _carriers(c: dict, d0: str, d1: str) -> tuple[list[dict], list[dict], Optional[str]]:
    dest_words = LANE_DEST.get(c["lane"]) or (c["lane_name"].split("→")[-1],)
    lane_rows = tms_sim.lane_waybills(dest_words, d0, d1)
    cargo_rows = tms_sim.cargo_waybills(c["cargo"], d0, d1)
    proxy = None
    if not lane_rows:
        if cargo_rows:
            proxy = f"本线路近 30 天无运单，承运商排序与结算单价按同货类「{c['cargo']}」历史代估"
        else:
            cargo_rows = db.q("SELECT w.*, o.cargo FROM tms_waybills w JOIN tms_orders o ON o.order_no=w.order_no "
                              "WHERE substr(w.start_at,1,10) BETWEEN ? AND ?", (d0, d1))
            if cargo_rows:
                proxy = f"本线路与同货类「{c['cargo']}」近 30 天均无运单，按全网历史代估"
            else:
                proxy = "本线路无近 30 天历史，且无应付历史，需人工询价"
    ids = list({w["waybill_no"] for w in lane_rows + cargo_rows})
    pay = tms_sim.payables(ids)
    opens = tms_sim.open_orders(dest_words, C.today())
    stats = []
    for row in db.q("SELECT name FROM carriers WHERE kind='承运商' ORDER BY name"):
        name = row["name"]
        cr = [w for w in cargo_rows if w["carrier"] == name]
        s = R.carrier_stats(name, [w for w in lane_rows if w["carrier"] == name], cr, pay, c["days"])
        if not lane_rows and cr:
            prices, sign_t = [], 0.0
            for w in cr:
                p = pay.get(w["waybill_no"])
                if p and p.get("sign_kg"):
                    sign_t += p["sign_kg"] / 1000
                    if p.get("est_fee"):
                        prices.append(p["est_fee"] / (p["sign_kg"] / 1000))
            if prices:
                s["unit_price"] = R.r2(median(prices))
            s["can_take"] = int(sign_t / 30 * c["days"])
            s["proxy_trips"] = len(cr)
        held = sum(o["remain_t"] for o in opens if o["carrier"] == name)
        s["held"] = held
        s["can_take"] = max(0, int(s["can_take"] - held))
        stats.append(s)
    return R.rank(stats), opens, proxy


def _leads(lane: str) -> list[dict]:
    near = NEAR.get(lane) or (EB.LANES[lane]["name"].split("→")[-1],)
    out = []
    for r in db.q("SELECT data FROM lead_snapshots WHERE run='curr' ORDER BY item_id"):
        it = json.loads(r["data"])
        if any(a in (it.get("region") or "") for a in near):
            url = next((b.get("url") for b in it.get("basis") or [] if b.get("url")), "")
            out.append({"id": it["id"], "title": it.get("short") or it.get("title"), "region": it.get("region"),
                        "status": it.get("status") or "—", "goods": it.get("goods") or "", "url": url})
    return out


def _snapshot(params: dict, result: dict) -> str:
    sid = db.next_id("MATCH", width=4)
    db.x("INSERT INTO calc_snapshots VALUES(?,?,?,?,?)",
         (sid, "a07_match", json.dumps(params, ensure_ascii=False), json.dumps(_j(result), ensure_ascii=False), db.now()))
    return sid


# —— 六环 ——

def compute(p: dict) -> dict:
    p = dict(p)
    map_info = _ensure_lane_match(p)
    c, bad = _clean(p)
    waits = [1, 2]
    if c["wait_user"] is not None and c["wait_user"] not in (D(1), D(2)) and c["wait_user"] > 0:
        waits.append(c["wait_user"])
    back_label = None if c["lane"] in ("lane1", "lane2") else "接回程配货"
    with LOCK:
        ws = R.walks(c["lane"], c["price"], c["tons"], c["toll_mode"], tuple(waits), c["back_t"], c["back_price"], c["comp"], back_label)
        mw = R.max_wait(c["lane"], c["price"], c["tons"], c["toll_mode"], c["back_price"], c["comp"])
    best = max(ws, key=lambda w: w["profit_day"])
    empty = next(w for w in ws if w["key"] == "empty")
    back = next((w for w in ws if w["key"] == "back"), best)
    d0, d1 = _window()
    fleet = _own_fleet(c["lane"], d0, d1, c["tons"])
    avail = [v for v in fleet if v["ok"]]
    funnel = R.funnel(fleet)
    scores = R.score_vehicles(avail, c["tons"])
    n_avail = c["own_n"] if c["own_n"] is not None else len(avail)
    cycles, per_t = R.per_truck_tons(best["tpd"], c["days"], c["tons"])
    total = int(c["total_t"])
    need = math.ceil(total / per_t) if per_t > 0 else 0
    use_n = min(n_avail, need)
    own_take = int(min(total, use_n * per_t))
    gap = total - own_take
    ranked, opens, proxy = _carriers(c, d0, d1)
    alloc, left = R.allocate(gap, ranked)
    own_profit = R.r2(best["profit_cycle"] * own_take / c["tons"])
    margin = R.r2(sum((D(a["tons"]) * (c["price"] - a["unit_price"]) for a in alloc if a["unit_price"] is not None), D(0)))
    charge = R.charging(best["km"], c["range_km"], c["wage_day"])
    leads = _leads(c["lane"])
    unit = R.unit_economics(best, c["tons"], c["price"])
    ret_inc = R.return_increment(back, empty, c["tons"])
    return {"c": c, "bad": bad, "walks": ws, "best_key": best["key"], "max_wait": mw, "fleet": fleet,
            "fleet_total": len(fleet), "collected": sum(1 for v in fleet if v.get("collected")),
            "real": sum(1 for v in fleet if v.get("source") == "原表建档"),
            "mock": sum(1 for v in fleet if v.get("source") == "演示假数据"),
            "pending": sum(1 for v in fleet if not v.get("collected")),
            "funnel": funnel, "scores": scores, "unit": unit, "ret_inc": ret_inc,
            "n_avail": n_avail, "use_n": use_n, "need_n": need, "cycles": cycles, "per_t": per_t,
            "own_take": own_take, "gap": gap, "carriers": ranked, "alloc": alloc, "left": left, "opens": opens,
            "leads": leads, "charge": charge, "window": [d0, d1], "proxy": proxy, "map": map_info,
            "per_day": R.r2(D(total) / c["days"]),
            "profit_day_best": best["profit_day"], "profit_cycle_best": best["profit_cycle"],
            "own_profit": own_profit, "carrier_margin": margin, "income_total": R.r2(own_profit + margin)}


def _route_help(ctx: dict, msg: str) -> dict:
    C.step(ctx, "核对起讫点", msg, ok=False)
    return envelope("match", msg, [
        {"type": "note", "tone": "warn", "text": "请把起讫点写成两个不同地点，再补上总量和工期（如「临海市港到百山市，煤炭 1 万吨，15 天，接得住吗」）即可匹配。"},
        {"type": "chips", "items": [
            {"label": "海港市→都安（原表线路）", "ask": "海港市码头到都安，煤炭 1 万吨，15 天，运价 100 元/吨，接得住吗？", "intent": "match"},
            {"label": "凭祥→新宁市（水果）", "ask": "凭祥到新宁市，水果 5000 吨，3 天，接得住吗？", "intent": "match"}]}])


def match_env(ctx: dict, p: dict) -> dict:
    p = dict(p)
    try:
        _ensure_lane_match(p)
        r = compute(p)
    except writes.Denied as e:
        return _route_help(ctx, str(e))
    c = r["c"]
    map_info = r.get("map")
    best = next(w for w in r["walks"] if w["key"] == r["best_key"])
    params = {k: v for k, v in p.items() if k != "lane_unknown" and v not in (None, "")}
    sid = _snapshot(params, r)
    dyn_lane = c["lane"] not in ("lane1", "lane2")
    price_txt = f"运价 {_s(c['price'])} 元/吨" + ("" if c["price_given"] else ("（按地图线路估算）" if dyn_lane else "（按原表运价）"))
    alloc_txt = "、".join(f"{a['carrier']} {a['tons']} 吨" for a in r["alloc"])
    C.step(ctx, "取条件", f"{c['lane_name']} {c['cargo']} {_s(c['total_t'])} 吨、{c['days']} 天、{price_txt}、实载 {_s(c['tons'])} 吨、"
                         f"{'情形Ⅱ 仅缴非星联交通' if c['toll_mode'] else '情形Ⅰ 全额缴纳'}"
                         + (f"；线路由{map_info['source']}解析：{map_info['km']} km、重卡通行费约 {map_info['toll']} 元、约 {map_info['duration_min']} 分钟" if map_info else "")
                         + (f"；没采用：{'；'.join(r['bad'])}" if r["bad"] else ""), ok=not r["bad"])
    C.step(ctx, "① 货源", f"每天要运 {r['per_day']} 吨；运输系统本线路在手订单余量 {sum(o['remain_t'] for o in r['opens']):.0f} 吨；"
                         f"目的地附近公开线索 {len(r['leads'])} 条（未核实，不计入收益）")
    C.step(ctx, "② 承载与缺口", f"车队台账 {r['fleet_total']} 台：原表建档 {r['real']} 台、演示假数据 {r['mock']} 台、今日可用 {sum(1 for v in r['fleet'] if v['ok'])} 台、待车队收集 {r['pending']} 台"
                            + (f"（按你填的 {r['n_avail']} 台算）" if c["own_n"] is not None else "")
                            + f"；单车 {c['days']} 天约 {_s(r['cycles'])} 圈、{_s(r['per_t'])} 吨；自有可承接 {r['own_take']} 吨，缺口 {r['gap']} 吨")
    C.step(ctx, "③ 走法与成本", "按甲方原表公式算五种走法：" + "；".join(f"{w['name']} 每车每天 {w['profit_day']}" for w in r["walks"])
                            + f"；回程货最多等 {_s(r['max_wait'])} 天仍不亏")
    C.step(ctx, "④ 收益", f"自有部分 {r['own_profit']} 元 + 承运商毛差 {r['carrier_margin']} 元 = {r['income_total']} 元（估算）")
    C.step(ctx, "⑤ 承运商分配", f"读模拟运输系统 {r['window'][0]} 至 {r['window'][1]} 运单与应付明细；"
                            + (f"{r['proxy']}；" if r.get("proxy") else "")
                            + (f"分配：{alloc_txt}" if r["alloc"] else "没有缺口或没有可分配的承运商")
                            + (f"；仍缺 {r['left']} 吨" if r["left"] else ""))
    C.step(ctx, "⑥ 补能与接续", f"一圈 {_s(best['km'])} km，每次充满按 {_s(c['range_km'])} km，每圈补能 {r['charge']['times']} 次；测算快照 {sid}")

    fleet_txt = (f"车队 {r['fleet_total']} 台：原表 {r['real']} 台、演示假数据 {r['mock']} 台、"
                 f"可用 {sum(1 for v in r['fleet'] if v['ok'])} 台、待收集 {r['pending']} 台")
    if c["own_n"] is not None:
        own_txt = f"按你填的 {r['n_avail']} 台自有可用算，投入 {r['use_n']} 台（{fleet_txt}）"
    else:
        own_txt = f"自有可用 {r['use_n']} 台（{fleet_txt}）"
    if r["gap"] <= 0:
        cover = f"{own_txt}就能接住（约 {r['own_take']} 吨）"
    elif r["alloc"]:
        cover = (f"{own_txt}可承接约 {r['own_take']} 吨，缺口 {r['gap']} 吨建议由 {alloc_txt} 承接"
                 + (f"，仍缺 {r['left']} 吨，建议延长工期或外部找车" if r["left"] else ""))
    else:
        cover = f"{own_txt}可承接约 {r['own_take']} 吨，缺口 {r['gap']} 吨，近 30 天没有承运商跑过本线路，需人工询价"
    concl = (f"{c['lane_name']} {c['cargo']} {_s(c['total_t'])} 吨 / {c['days']} 天（{price_txt}）：{cover}；"
             f"最省走法「{best['name']}」每车每天 {best['profit_day']} 元；本单收益估算约 {r['income_total']} 元"
             + (f"（线路由{map_info['source']}解析：{map_info['origin_clean']}→{map_info['dest_clean']} {map_info['km']} km、"
                f"重卡通行费约 {map_info['toll']} 元、约 {map_info['duration_min']} 分钟）" if map_info else ""))

    def act(name: str) -> dict:
        return {"name": f"match.{name}", "params": {"snapshot": sid}}

    kp = [C.kpi("自有可承接", r["own_take"], "吨", "ok", act("capacity")),
          C.kpi("缺口", r["gap"], "吨", "warn" if r["gap"] else "ok", act("carriers")),
          C.kpi("最省走法每车每天", best["profit_day"], "元", "ok" if best["profit_day"] >= 0 else "bad", act("walks")),
          C.kpi("本单收益估算", r["income_total"], "元", "", act("income"))]
    bad_walks = [w for w in r["walks"] if w["profit_cycle"] < 0]
    chain = [
        {"环节": "① 货源", "结论": f"每天要运 {r['per_day']} 吨；本线路在手订单余量 {sum(o['remain_t'] for o in r['opens']):.0f} 吨；"
                                 f"附近线索 {len(r['leads'])} 条", "依据": "本次需求、模拟运输系统订单、货源发现快照", "_act": act("source")},
        {"环节": "② 承载与缺口", "结论": f"车队 {r['fleet_total']} 台（原表 {r['real']} 台、演示假数据 {r['mock']} 台、待收集 {r['pending']} 台），可用 {sum(1 for v in r['fleet'] if v['ok'])} 台"
                                         + (f"，按你填的 {r['n_avail']} 台算" if c["own_n"] is not None else "")
                                         + f"，投入 {r['use_n']} 台承接 {r['own_take']} 吨；缺口 {r['gap']} 吨",
         "依据": "车队台账、今日运单、档案证照", "_act": act("capacity"), "_tone": "warn" if r["gap"] else ""},
        {"环节": "③ 走法与成本", "结论": f"最省「{best['name']}」每圈 {best['profit_cycle']} 元；"
                                    f"回程货最多等 {_s(r['max_wait'])} 天仍不亏"
                                    + (f"；{len(bad_walks)} 种走法每圈亏" if bad_walks else ""),
         "依据": "甲方原表公式", "_act": act("walks")},
        {"环节": "④ 收益", "结论": f"自有 {r['own_profit']} + 承运商毛差 {r['carrier_margin']} = {r['income_total']} 元（估算）",
         "依据": "③ × ② + ⑤", "_act": act("income")},
        {"环节": "⑤ 承运商分配", "结论": (alloc_txt or "无需分配") + (f"；仍缺 {r['left']} 吨" if r["left"] else ""),
         "依据": "模拟运输系统近 30 天运单与应付明细", "_act": act("carriers"), "_tone": "bad" if r["left"] else ""},
        {"环节": "⑥ 补能与接续", "结论": f"每圈补能 {r['charge']['times']} 次，约 {_s(r['charge']['hours_lo'])}–{_s(r['charge']['hours_hi'])} 小时；"
                                    f"人工折算 {r['charge']['cost_lo']}–{r['charge']['cost_hi']} 元/圈（不计入利润）",
         "依据": "每次充满可跑里程、司机日工资（可改）", "_act": act("charge")},
    ]
    chips = [{"label": "回程货等两天再算", "recalc": {"wait": "2"}},
             {"label": "回程只有 20 吨再算", "recalc": {"back_t": "20"}},
             {"label": "按情形Ⅱ再算" if not c["toll_mode"] else "按情形Ⅰ再算", "recalc": {"toll_mode": "0" if c["toll_mode"] else "1"}}]
    if r["alloc"] and C.has_perm(ctx["user"], "match.apply"):
        chips.append({"label": "按分配向承运商委派", "act": {"name": "match.delegate_draft", "params": {"snapshot": sid}}})
    chips.append({"label": "钉到看板", "pin": True})
    blocks = [
        {"type": "kpis", "items": kp},
        {"type": "table", "title": "匹配链条（点一行看明细）", "columns": ["环节", "结论", "依据"], "rows": chain},
        {"type": "chips", "items": chips},
        {"type": "fold", "title": "依据与明细", "blocks": [
            {"type": "kv", "title": "口径", "items": [
                ["走法", "按甲方测算原表公式逐项算一圈成本与利润；等货按「一圈天数 + 等待天数」折日趟数，固定成本随之多摊"],
                ["承载", "单车工期运量 = 最省走法日趟数 × 工期 × 每月出车天数 27 ÷ 30 × 实载"],
                ["承运商", "近 30 天本线路运单与应付明细；排序按本线路趟数 → 同货类趟数 → 异常少，不打加权分；可承接 = 30 天吨数 ÷ 30 × 工期 − 在手订单余量"],
                ["收益", "自有部分是原表利润，承运商部分是毛差（未含管理成本与税差），两者口径不同，合计只作量级参考"],
                ["业务本体", "12 类对象（订单、任务、货物、车辆、司机、承运商、装卸点、线路、合同、运价、运单、事件）；硬约束筛可用、软约束做推荐；车辆状态 空闲 → 已预留 → 前往装货 → 装货中 → 运输中 → 卸货中 → 可承接下一任务"],
                ["推荐评分", "综合运输成本 35%、接货距离 15%、时间适配 15%、返程匹配价值 20%、历史履约 10%、载重利用 5%；缺数据因子不计并重新归一；权重为头脑风暴方案初值，待真实数据校准"],
                ["未接入", "车辆位置、空驶 / 转场距离、货车路网、ETA 未接入，写「待收集」，不编造数字"],
                ["数据", f"自有车队按 55 台车队台账（2026-12-26 用户确认）：原表建档 {r.get('real', 0)} 台、演示假数据 {r.get('mock', 0)} 台（临A60306D–55D，按用户 12-26 指示先补假数据，真实信息到位后整表替换并重算）、待车队收集 {r['pending']} 台（不默认可用）；演示假数据车型 / 载重 / 司机 / 证照 / 今日状态为固定规则生成，不代表真实车队；承运商历史取模拟运输系统，名称带「-测试」的为演练数据"],
                ["说明", "结果为估算；派车仍由车队在开单派车 / 运输系统确认"], ["测算快照", sid]]}]},
    ]
    if map_info:
        blocks.insert(1, {"type": "note", "tone": "warn",
                          "text": f"本线路由{map_info['source']}解析：{map_info['origin_clean']}→{map_info['dest_clean']} "
                                  f"{map_info['km']} km、重卡通行费约 {map_info['toll']} 元、约 {map_info['duration_min']} 分钟（{map_info['note']}）；"
                                  "去程/回程吨价按 0.175 / 0.15 元·吨·km 估算，其余沿用原表公式与台账，属泛化模拟。"})
    if r.get("proxy"):
        blocks.insert(1, {"type": "note", "tone": "warn", "text": r["proxy"] + "（承运商排序、可承接吨数与结算单价为代估，非本线路真实历史）。"})
    if r["bad"]:
        blocks.insert(1, {"type": "note", "tone": "warn", "text": "右侧栏有几项没采用，按默认值算：" + "；".join(r["bad"])})
    money = [{"field": f, "value": str(r[f]), "snapshot": sid}
             for f in ("profit_day_best", "profit_cycle_best", "own_profit", "carrier_margin", "income_total")]
    lane = EB.LANES[c["lane"]]

    def fx(key: str, label: str, value: Any, dflt: Any, orig: str, group: str = "fleet") -> dict:
        v = _s(value) if value not in (None, "") else ""
        d = _s(dflt)
        return {"key": key, "label": label, "value": v or d, "default": d, "orig": orig, "changed": bool(v) and v != d,
                "group": group}

    lane_opts = [["lane1", "海港市码头→都安"], ["lane2", "海港市→田东锦鑫"]]
    dyn_fields = []
    if c["lane"] not in ("lane1", "lane2"):
        lane_opts.append([c["lane"], f"{p.get('lane_from', '')}→{p.get('lane_to', '')}（地图解析）"])
        dyn_fields = [
            {"key": "lane_from", "label": "起讫点-起点（地图解析）", "value": p.get("lane_from", ""), "group": "turn"},
            {"key": "lane_to", "label": "起讫点-终点（地图解析）", "value": p.get("lane_to", ""), "group": "turn"},
        ]
    cond = {"module": "match", "fields": [
        {"key": "lane", "label": "线路", "type": "select", "value": c["lane"], "group": "turn",
         "options": lane_opts},
        *dyn_fields,
        {"key": "total_t", "label": "总量（吨）", "value": _s(c["total_t"]), "group": "turn"},
        {"key": "days", "label": "工期（天）", "value": str(c["days"]), "group": "turn"},
        fx("price", "运价（元/吨）", p.get("price"), lane["out"]["price_ref"], f"原表 {_s(lane['out']['price_ref'])}", "turn"),
        fx("tons", "实载（吨/车）", p.get("tons"), lane["out"]["tons"], f"原表 {_s(lane['out']['tons'])}", "turn"),
        {"key": "toll_mode", "label": "缴费", "type": "select", "value": str(c["toll_mode"]), "group": "turn",
         "options": [["0", "情形Ⅰ 全额缴纳"], ["1", "情形Ⅱ 仅缴非星联交通"]]},
        {"key": "wait", "label": "回程等几天（另加一行）", "value": p.get("wait") or "", "group": "turn"},
        fx("back_t", "回程不满载吨数", p.get("back_t"), BACK_T_DEFAULT, "默认 20", "turn"),
        fx("back_price", "回程运价（元/吨）", p.get("back_price"), lane["back"]["price_ref"],
           f"原表 {lane['back']['name']} {_s(lane['back']['price_ref'])}", "turn"),
        fx("comp", "压车补偿（元/天）", p.get("comp"), 0, "默认 0", "turn"),
        fx("own_n", "自有可用车（台）", p.get("own_n"), sum(1 for v in r["fleet"] if v["ok"]), "按台账与今日状态"),
        fx("range_km", "每次充满可跑里程（km）", p.get("range_km"), RANGE_DEFAULT, "默认 180：续航 220 留约 20% 余量，满载未实测"),
        fx("wage_day", "司机日工资（元）", p.get("wage_day"), WAGE_DEFAULT, "默认 800：12-25 会上举例")],
        "groups": [["turn", "本轮条件", True], ["fleet", "运力与补能", any(_has(p, k) for k in ("own_n", "range_km", "wage_day"))]],
        "changed": sum(1 for k in ("own_n", "range_km", "wage_day") if _has(p, k))}
    return envelope("match", concl, blocks, data={"params": params, "snapshot": sid},
                    basis={"engine": "A03-calc/assets/engine_breakeven.py + engine/match_rules.py", "snapshot": sid,
                           "source": ["甲方 1217《五车两路线四组合》原表公式"]
                                     + ([f"{map_info['source']}路线解析（{map_info['origin_clean']}→{map_info['dest_clean']} {map_info['km']}km）"] if map_info else [])
                                     + [tms_sim.LABEL, "货源发现快照"],
                           "read_at": db.now()},
                    status={"estimate": "估算"}, money=money, conditions=cond)


# —— 下钻（MATCH-010：只读快照，不重算）——

def _snap(params: dict) -> dict:
    row = db.one("SELECT result FROM calc_snapshots WHERE snap_id=? AND engine='a07_match'", (params.get("snapshot") or "",))
    if not row:
        raise writes.Denied("找不到这次匹配的底稿，请重新问一次")
    return json.loads(row["result"])


NOTE = "数字取本轮测算快照，点开不重算。"


def act_source(ctx: dict, params: dict) -> dict:
    r = _snap(params)
    c = r["c"]
    blocks = [{"type": "kv", "title": "本次需求", "items": [
        ["线路 / 货类", f"{c['lane_name']} · {c['cargo']}"], ["总量", f"{_s(c['total_t'])} 吨"], ["工期", f"{c['days']} 天"],
        ["每天要运", f"{r['per_day']} 吨"]]}]
    blocks.append({"type": "table", "title": "运输系统本线路还没派完的订单", "columns": ["订单", "承运商", "总量", "已派", "余量", "截止"],
                   "rows": [{"订单": o["order_no"], "承运商": o["carrier"], "总量": _s(o["total_t"]), "已派": _s(o["assigned_t"]),
                             "余量": _s(o["remain_t"]), "截止": o["due_to"]} for o in r["opens"]]})
    blocks.append({"type": "table", "title": "目的地附近公开货源线索（未核实，不计入收益）", "columns": ["线索", "地区", "货物", "原文"],
                   "rows": [{"线索": x["title"], "地区": x["region"], "货物": x["goods"][:60], "原文": x["url"] or "—"} for x in r["leads"]]})
    blocks.append({"type": "note", "text": NOTE + " 线索来自货源发现最新快照，是否能接回程须人工核实。"})
    return {"expand": blocks}


def act_capacity(ctx: dict, params: dict) -> dict:
    r = _snap(params)
    blocks: list[dict] = []
    if r.get("funnel"):
        blocks.append({"type": "kv", "title": "车队台账进度（55 台）", "items": [
            ["车队台账", f"{r['fleet_total']} 台（2026-12-26 用户确认）"],
            ["原表建档", f"{r.get('real', 0)} 台（按甲方原表参数与证照，可参与测算）"],
            ["演示假数据", f"{r.get('mock', 0)} 台（按用户 12-26 指示先补假数据：车型 / 载重 / 司机 / 证照 / 今日状态为固定规则生成；真实信息到位后整表替换并重算，不代表真实车队）"],
            ["待车队收集", f"{r['pending']} 台（不默认可用）"],
            ["今日可用", f"{sum(1 for v in r['fleet'] if v['ok'])} 台"],
            ["状态口径", "空闲 → 已预留 → 前往装货 → 装货中 → 运输中 → 卸货中 → 可承接下一任务；本期按今日运单与台账状态判空闲 / 运输中，未建档写「待收集」"]]})
        blocks.append({"type": "table", "title": "适配漏斗（硬约束逐层筛；演示假数据只用于演示漏斗，不代表真实车队）",
                       "columns": ["步骤", "条件", "剩余台数", "本层排除", "说明"],
                       "rows": [{"步骤": s["step"], "条件": s["cond"], "剩余台数": s["remain"], "本层排除": s["excluded"],
                                 "说明": s["detail"]} for s in r["funnel"]]})
    if r.get("scores"):
        keys = ("cost", "dist", "time", "back", "fulfill", "load")
        labels = r["scores"][0]["labels"]
        weights = r["scores"][0]["weights"]
        cols = ["车牌"] + [f"{labels[k]} {int(round(weights[k] * 100))}%" for k in keys] + ["综合分", "缺项 / 归一"]
        srows = []
        for s in r["scores"]:
            tag = "（假）" if s.get("source") == "演示假数据" else ""
            row = {"车牌": s["plate"] + tag}
            for k in keys:
                f = s["factors"][k]
                row[f"{labels[k]} {int(round(weights[k] * 100))}%"] = "未接入（不计）" if f["score"] is None else f["score"]
            row["综合分"] = s["score"]
            row["缺项 / 归一"] = ("、".join(s["missing"]) + " 不计，其余权重重新归一") if s["missing"] else "无"
            srows.append(row)
        blocks.append({"type": "table", "title": "多因子推荐评分（0–100；缺数据因子不计并重新归一；车牌带（假）= 演示假数据）", "columns": cols, "rows": srows})
        ful_txt = "；".join(f"{s['plate']}{'（假）' if s.get('source') == '演示假数据' else ''} {s['factors']['fulfill']['note']}"
                            for s in r["scores"])
        blocks.append({"type": "note", "text": "综合运输成本：候选同车型同线路、单圈成本相同，按设计并列 100。"
                                             f"历史履约能力 = 100 ×（1 − 近 30 天异常趟数 ÷ 趟数）：{ful_txt}。"
                                             "演示假数据车无历史运单，历史履约不计、近 30 天本线路 0 趟 → 返程 0 分，所以排在原表建档 3 台之后；"
                                             "真实车队信息到位后整表替换，评分随之重算。"
                                             "评分用于自有车候选推荐排序；硬约束先行，承运商仍按规则排序（本线路趟数 → 同货类 → 异常少）。"
                                             "权重为头脑风暴方案建议初值，待真实运营数据校准；位置数据补齐后排名才会拉开差距。" + NOTE})
    rows = [{"车牌": v["plate"], "来源": v.get("source", "—"), "车型": v["model"], "司机": v["driver"],
             "近 30 天本线路": f"{v['lane_trips']} 趟", "状态": v["why"], "_tone": "" if v["ok"] else "bad"} for v in r["fleet"]]
    blocks.append({"type": "table", "title": f"自有车逐台（车队 {r.get('fleet_total', len(r['fleet']))} 台：原表 {r.get('real', 0)} 台、演示假数据 {r.get('mock', 0)} 台；不可用的写原因）",
                   "columns": ["车牌", "来源", "车型", "司机", "近 30 天本线路", "状态"], "rows": rows})
    blocks.append({"type": "kv", "title": "承载怎么算", "items": [
        ["单车工期圈数", f"最省走法日趟数 × {r['c']['days']} 天 × 27 ÷ 30 = {r['cycles']} 圈"],
        ["单车工期运量", f"{r['cycles']} 圈 × {r['c']['tons']} 吨 = {r['per_t']} 吨"],
        ["需要车数", f"总量 {r['c']['total_t']} ÷ {r['per_t']} 向上取整 = {r['need_n']} 台"],
        ["投入自有", f"可用 {r['n_avail']} 台，投入 {r['use_n']} 台，承接 {r['own_take']} 吨"],
        ["缺口", f"{r['gap']} 吨"],
        ["未接入", "车辆位置、接货空驶距离、转场距离、货车路网、ETA 未接入（待车队收集位置与轨迹）"],
        ["说明", "派车仍由车队在开单派车 / 运输系统确认；" + NOTE]]})
    return {"expand": blocks}


def act_walks(ctx: dict, params: dict) -> dict:
    r = _snap(params)
    rows = [{"走法": w["name"], "日趟数": w["tpd"], "一圈里程": w["km"], "一圈含税成本": w["cycle_tax"], "一圈收入": w["rev_tax"],
             "每圈利润": w["profit_cycle"], "每车每天利润": w["profit_day"], "去程保本价": w["be_out"],
             "_tone": "ok" if w["key"] == r["best_key"] else ("bad" if D(w["profit_cycle"]) < 0 else "")} for w in r["walks"]]
    cost = [{"走法": w["name"], "司机工资": w["wage"], "通行费": w["toll"], "充电": w["elec"], "维保": w["maint"],
             "固定成本摊销": w["fixed_trip"]} for w in r["walks"]]
    blocks = [
        {"type": "table", "title": "五种走法对比（元；绿色 = 每车每天赚得最多）",
         "columns": ["走法", "日趟数", "一圈里程", "一圈含税成本", "一圈收入", "每圈利润", "每车每天利润", "去程保本价"], "rows": rows},
        {"type": "table", "title": "一圈成本分项（元）", "columns": ["走法", "司机工资", "通行费", "充电", "维保", "固定成本摊销"], "rows": cost},
    ]
    inc = r.get("ret_inc")
    empty = next((w for w in r["walks"] if w["key"] == "empty"), None)
    best = next(w for w in r["walks"] if w["key"] == r["best_key"])
    back = next((w for w in r["walks"] if w["key"] == "back"), best)
    if inc and empty:
        bl = "接原表回程货" if "原表" in back["name"] else "接回程配货"
        blocks.append({"type": "kv", "title": f"回程增量利润（{bl} vs 空车返回）", "items": [
            ["公式", "返程订单收入 −（匹配后总成本 − 原运输总成本）− 机会成本"],
            ["每圈增量", f"{bl} {back['profit_cycle']} − ({empty['profit_cycle']}) = {inc['per_cycle']} 元/圈"],
            ["每吨增量", f"{inc['per_cycle']} ÷ {r['c']['tons']} = {inc['per_ton']} 元/吨"],
            ["每车每天增量", f"{bl} {back['profit_day']} − ({empty['profit_day']}) = {inc['per_day']} 元"],
            ["机会成本", f"{inc['opp_cost']} 元（默认 0，未计入；如影响下一笔高价值订单需人工确认）"]]})
    mp = r.get("map")
    blocks.append({"type": "note", "text": f"回程货最多等 {r['max_wait']} 天这一圈仍不亏（0.1 天一档）。等货日趟数 = 1 ÷（1 ÷ 整圈日趟数 + 等待天数）；"
                                          f"利润 = 不含税收入 − 成本 − 附加 − 管理费 − 利息（甲方原表口径）。"
                                          + (f"本线路里程/通行费由{mp['source']}解析（{mp['km']} km、通行费约 {mp['toll']} 元，{mp['note']}），去程/回程吨价泛化估算。"
                                             if mp else "本版只用原表线路里程；空驶 / 转场距离未接入（待车队收集位置）。") + NOTE})
    return {"expand": blocks}


def act_income(ctx: dict, params: dict) -> dict:
    r = _snap(params)
    best = next(w for w in r["walks"] if w["key"] == r["best_key"])
    rows = [{"承运商": a["carrier"], "分配吨": a["tons"], "运价": r["c"]["price"], "历史结算单价": a["unit_price"] or "—",
             "毛差": str(R.r2(D(a["tons"]) * (D(r["c"]["price"]) - D(a["unit_price"])))) if a["unit_price"] else "—"}
            for a in r["alloc"]]
    blocks = [
        {"type": "kv", "title": "收益怎么合成（估算）", "items": [
            ["自有部分", f"最省走法每圈 {best['profit_cycle']} 元 × 自有承接 {r['own_take']} 吨 ÷ 实载 {r['c']['tons']} 吨 = {r['own_profit']} 元"],
            ["承运商部分", f"Σ 分配吨 ×（运价 − 历史结算单价）= {r['carrier_margin']} 元（毛差，未含管理成本与税差）"],
            ["合计", f"{r['income_total']} 元；两部分口径不同，只作量级参考"]]},
    ]
    unit = r.get("unit")
    if unit:
        blocks.append({"type": "kv", "title": "单吨口径（自营按原表成本口径；外协按采购成本口径）", "items": [
            ["单吨运输成本", f"最省走法一圈含税成本 {best['cycle_tax']} 元 ÷ 实载 {r['c']['tons']} 吨 = {unit['unit_cost']} 元/吨"],
            ["单吨运价", f"{unit['unit_price']} 元/吨"],
            ["单吨运输毛利", f"最省走法每圈利润 {best['profit_cycle']} 元 ÷ 实载 {r['c']['tons']} 吨 = {unit['unit_margin']} 元/吨"],
            ["外协单吨成本", "承运商本线路历史结算单价（应付明细预计运费 ÷ 签收吨，取中位数），见下表；与自营口径不混加"]]})
    blocks.append({"type": "table", "title": "承运商毛差逐家", "columns": ["承运商", "分配吨", "运价", "历史结算单价", "毛差"], "rows": rows})
    blocks.append({"type": "note", "text": NOTE})
    return {"expand": blocks}


def act_carriers(ctx: dict, params: dict) -> dict:
    r = _snap(params)
    took = {a["carrier"]: a["tons"] for a in r["alloc"]}
    rows = [{"承运商": s["carrier"], "本线路趟数": s["trips"], "在跑车数": s["plates"], "同货类趟数": s["cargo_trips"],
             "最近一次": (s["last"] or "—")[:10], "30 天吨数": s["tons30"], "结算单价": s["unit_price"] or "—",
             "异常": s["abnormal"], "在手余量": _s(s["held"]), "可承接": s["can_take"] if s["trips"] else "无本线路记录，可人工询价",
             "建议分配": took.get(s["carrier"], 0)} for s in r["carriers"]]
    return {"expand": [
        {"type": "table", "title": f"承运商近 30 天（{r['window'][0]} 至 {r['window'][1]}）· 按本线路趟数 → 同货类 → 异常少排序",
         "columns": ["承运商", "本线路趟数", "在跑车数", "同货类趟数", "最近一次", "30 天吨数", "结算单价", "异常", "在手余量", "可承接", "建议分配"],
         "rows": rows},
        {"type": "note", "tone": "warn" if (r["left"] or r.get("proxy")) else "",
         "text": ((r.get("proxy") + "；") if r.get("proxy") else "")
                 + (f"缺口 {r['gap']} 吨按顺序分配后仍缺 {r['left']} 吨，建议延长工期或外部找车。" if r["left"] else f"缺口 {r['gap']} 吨已分配完。")
                 + "结算单价 = 应付明细预计运费 ÷ 签收吨，取中位数；可承接 = 30 天吨数 ÷ 30 × 工期 − 在手订单余量。" + NOTE}]}


def act_charge(ctx: dict, params: dict) -> dict:
    r = _snap(params)
    best = next(w for w in r["walks"] if w["key"] == r["best_key"])
    ch, c = r["charge"], r["c"]
    return {"expand": [{"type": "kv", "title": "补能怎么算（不计入原表利润）", "items": [
        ["每圈补能次数", f"⌈一圈 {best['km']} km ÷ 每次充满 {c['range_km']} km⌉ − 1 = {ch['times']} 次"],
        ["每次耗时", "0.5–1 小时（承运商调研）"], ["每圈补能耗时", f"{ch['hours_lo']}–{ch['hours_hi']} 小时"],
        ["人工折算", f"耗时 × 日工资 {c['wage_day']} ÷ 24 = {ch['cost_lo']}–{ch['cost_hi']} 元/圈（12-25 会上口径）"],
        ["待确认", "原表日趟数是否已含补能时间；补能点是否在线路上（车队确认）"], ["说明", NOTE]]}]}


# —— 委派（MATCH-012 · Preview—Approve—Commit—Verify）——

def act_delegate_draft(ctx: dict, params: dict) -> dict:
    r = _snap(params)
    if not r["alloc"]:
        raise writes.Denied("这次匹配没有需要委派的缺口")
    c = r["c"]
    start = date.fromisoformat(C.today())
    snap = {"match_snapshot": params["snapshot"], "lane": c["lane"], "lane_name": c["lane_name"], "cargo": c["cargo"],
            "due_from": start.isoformat(), "due_to": (start + timedelta(days=int(c["days"]) - 1)).isoformat(),
            "items": [{"carrier": a["carrier"], "tons": a["tons"], "unit_price": a["unit_price"]} for a in r["alloc"]]}
    a = C.draft_action(ctx, "match.delegate", "申请 + 审批", snap, label="提交委派申请", title="向承运商委派",
                       question="批准后在运输系统按每家建委派订单并读回核对；须运营负责人审批，申请人与审批人不得为同一人。",
                       rows=[[x["carrier"], f"{x['tons']} 吨 · 参考单价 {x['unit_price'] or '人工询价'} 元/吨"] for x in snap["items"]]
                       + [["线路", f"{c['lane_name']} · {c['cargo']}"], ["工期", f"{snap['due_from']} 至 {snap['due_to']}"],
                          ["匹配快照", params["snapshot"]]])
    return {"ask": C.ask_from_action(a)}


@writes.register("match.delegate")
def exec_delegate(snap: dict, uid: str, ctx: dict) -> dict:
    did = ctx["draft_id"]
    made, rows, diff = [], [], []
    for i, it in enumerate(snap["items"], 1):
        no = f"WP{did.replace('DR-', '').replace('-', '')}{i:02d}"
        tms_sim.create_delegation(no, f"{snap['cargo']} · {snap['lane_name']}", snap["cargo"], float(it["tons"]),
                                  snap["due_from"], snap["due_to"], it["carrier"], snap["lane"],
                                  float(it["unit_price"] or 0), uid, did, ctx.get("ap_id", ""))
        back = tms_sim.read_delegation(no)
        want = {"carrier": it["carrier"], "total_t": float(it["tons"]), "due_from": snap["due_from"],
                "due_to": snap["due_to"], "unit_price": float(it["unit_price"] or 0)}
        bad = [k for k, v in want.items() if not back or back[k] != v]
        if bad:
            diff.append(f"{no} {'、'.join(bad)}")
        made.append(no)
        rows.append([it["carrier"], f"{no} · {it['tons']} 吨"])
    check = "回读核对逐项一致" if not diff else "回读不一致：" + "；".join(diff)
    if diff:
        raise ValueError(check)
    rows.append(["核对", check])
    return {"summary": f"已在运输系统向 {len(made)} 家承运商建委派订单（审批单 {ctx.get('ap_id')}），{check}",
            "module": "match", "rows": rows,
            "links": [{"label": "到运输系统看订单与委派", "url": "/tms.html#orders", "note": "模拟运输系统"}]}


ACTS = {"match.source": act_source, "match.capacity": act_capacity, "match.walks": act_walks,
        "match.income": act_income, "match.carriers": act_carriers, "match.charge": act_charge,
        "match.delegate_draft": act_delegate_draft}
