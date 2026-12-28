"""调度与协同（US-P0-37 / US-P0-38 · DD-POC-147–155 / 156–159）：车货调度 / 对账确认 / 车辆巡检。

口径：
- 写操作一律走 writes 草稿（校验 + 快照）→ 本岗确认 → executor 落库 → 审计；确认前零写入。
- 司机端抢单 / 报价、确认 / 有异议直接落库并留审计。
- 业务文案按对外交付口径书写，不出现内部提示词。
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from .. import db, writes
from ..adapters import amap

FIX = Path(__file__).resolve().parent.parent / "fixtures" / "patrol_wechat.json"
ROUTES_FIX = Path(__file__).resolve().parent.parent / "fixtures" / "routes_demo.json"
SLOTS = ["车头", "左侧", "右侧", "车尾", "轮胎", "挡风玻璃"]

NEARBY = [
    {"id": "OWN-1", "plate": "临A60305D", "driver": "黄师傅", "carrier": "星港物流自营", "kind": "自有空闲车", "km": 2.1, "lng": 108.3648, "lat": 21.68826, "road": "海港市港区疏港大道"},
    {"id": "OWN-2", "plate": "临A60351D", "driver": "梁师傅", "carrier": "星港物流自营", "kind": "自有空闲车", "km": 4.6, "lng": 108.37701, "lat": 21.705, "road": "临海高速海港市段"},
    {"id": "SOC-1", "plate": "临K12345", "driver": "李师傅", "carrier": "个体司机", "kind": "社会运力", "km": 3.2, "lng": 108.37195, "lat": 21.69332, "road": "临海高速海港市段"},
    {"id": "SOC-2", "plate": "临B9K302", "driver": "张师傅", "carrier": "个体司机", "kind": "社会运力", "km": 5.8, "lng": 108.37946, "lat": 21.7155, "road": "临海高速海港市段"},
    {"id": "FLT-1", "plate": "临A7T216", "driver": "赵师傅", "carrier": "新宁市顺达物流", "kind": "车队运力", "km": 8.5, "lng": 108.37642, "lat": 21.73958, "road": "临海高速海港市段"},
]
DRIVERS = {x["plate"]: x for x in NEARBY}

DEMO_ROWS = [
    {"row_key": "FH-20261224-01", "ship_no": "FH-20261224-01", "plate": "临A60301D", "driver": "韦师傅",
     "waybill_no": "YM20261224001", "goods": "铝土矿", "tons": 32.15, "price": 58.0, "amount": 1864.70},
    {"row_key": "FH-20261224-02", "ship_no": "FH-20261224-02", "plate": "临A60302D", "driver": "潘师傅",
     "waybill_no": "YM20261224002", "goods": "铝土矿", "tons": 31.80, "price": 58.0, "amount": 1844.40},
    {"row_key": "FH-20261224-03", "ship_no": "FH-20261224-03", "plate": "临A60303D", "driver": "覃师傅",
     "waybill_no": "YM20261224003", "goods": "铝土矿", "tons": 32.40, "price": 58.0, "amount": 1879.20},
    {"row_key": "FH-20261224-04", "ship_no": "FH-20261224-04", "plate": "临A60304D", "driver": "蒙师傅",
     "waybill_no": "YM20261224004", "goods": "铝土矿", "tons": 31.65, "price": 58.0, "amount": 1835.70},
]

DRIVER_APP: dict[str, dict] = {
    "临A60305D": {
        "model": "解放 J6P 6×4 牵引车", "trailer": "临A·60305挂", "cap_t": 32.0,
        "rating": 4.9, "completed": 326, "online": True, "location": "海港市港区疏港大道", "updated": "08:15",
        "week_trips": 6, "week_income": 11026.0, "week_bars": [1, 1, 1, 0, 1, 1, 1],
        "today": {"trips": 1, "km": 139.6, "income": 1856.0},
        "tasks": [
            {"waybill_no": "YM20261228001", "route": "海港市码头 → 新宁市江南", "cargo": "铝土矿", "tons": 32.0,
             "time": "05:20 装货 · 08:05 卸货", "status": "已完成", "income": 1856.0},
            {"waybill_no": "YM20261228012", "route": "海港市码头 → 临海市港", "cargo": "铝土矿", "tons": 30.5,
             "time": "10:00 前到港装货", "status": "待装货", "income": 1464.0},
        ],
    },
    "临A60351D": {
        "model": "东风天龙 KL 6×4 牵引车", "trailer": "临A·60351挂", "cap_t": 32.0,
        "rating": 4.8, "completed": 288, "online": True, "location": "临海高速海港市段", "updated": "08:12",
        "week_trips": 5, "week_income": 9180.0, "week_bars": [1, 1, 0, 1, 1, 0, 1],
        "today": {"trips": 0, "km": 0.0, "income": 0.0},
        "tasks": [
            {"waybill_no": "YM20261228018", "route": "海港市码头 → 龙城市", "cargo": "石灰石", "tons": 31.5,
             "time": "09:30 前到港装货", "status": "待装货", "income": 2079.0},
        ],
    },
    "临K12345": {
        "model": "乘龙 H7 6×4 牵引车", "trailer": "临K·12345挂", "cap_t": 31.0,
        "rating": 4.7, "completed": 214, "online": True, "location": "临海高速海港市段", "updated": "08:08",
        "week_trips": 4, "week_income": 7452.0, "week_bars": [1, 0, 1, 1, 0, 1, 0],
        "today": {"trips": 1, "km": 118.2, "income": 1520.0},
        "tasks": [
            {"waybill_no": "YM20261228021", "route": "海港市码头 → 临海市港", "cargo": "锰矿", "tons": 30.4,
             "time": "04:50 装货 · 07:40 卸货", "status": "已完成", "income": 1520.0},
            {"waybill_no": "YM20261228027", "route": "海港市码头 → 新宁市江南", "cargo": "铝土矿", "tons": 30.4,
             "time": "10:40 前到港装货", "status": "待装货", "income": 1519.0},
        ],
    },
    "临B9K302": {
        "model": "重汽豪沃 TX 6×4 牵引车", "trailer": "临B·9K302挂", "cap_t": 32.0,
        "rating": 4.6, "completed": 176, "online": True, "location": "海港市北站物流园", "updated": "07:55",
        "week_trips": 3, "week_income": 5580.0, "week_bars": [0, 1, 0, 1, 0, 0, 1],
        "today": {"trips": 0, "km": 0.0, "income": 0.0},
        "tasks": [
            {"waybill_no": "YM20261228031", "route": "海港市码头 → 新宁市江南", "cargo": "铝土矿", "tons": 31.8,
             "time": "11:20 前到港装货", "status": "待装货", "income": 1547.0},
        ],
    },
    "临A7T216": {
        "model": "陕汽德龙 X3000 6×4 牵引车", "trailer": "临A·7T216挂", "cap_t": 32.0,
        "rating": 4.8, "completed": 241, "online": True, "location": "临海高速海港市段", "updated": "08:02",
        "week_trips": 5, "week_income": 9300.0, "week_bars": [1, 1, 1, 0, 1, 1, 0],
        "today": {"trips": 1, "km": 62.5, "income": 1600.0},
        "tasks": [
            {"waybill_no": "YM20261228035", "route": "海港市码头 → 临海市港", "cargo": "铝土矿", "tons": 32.0,
             "time": "07:10 发车 · 预计 10:30 卸货", "status": "进行中", "income": 1600.0},
            {"waybill_no": "YM20261228042", "route": "海港市码头 → 龙城市", "cargo": "石灰石", "tons": 31.8,
             "time": "13:00 前到港装货", "status": "待装货", "income": 2067.0},
        ],
    },
}


def _driver_app(plate: str) -> dict:
    base = DRIVERS.get(plate) or {}
    extra = DRIVER_APP.get(plate) or {}
    out = {"plate": plate, "name": base.get("driver") or "", "carrier": base.get("carrier") or "",
           "kind": base.get("kind") or "", "km": base.get("km"), "road": base.get("road") or ""}
    out.update(extra)
    return out


_SURNAMES = ["韦", "潘", "覃", "蒙", "黄", "梁", "李", "张", "赵", "陆", "莫", "罗", "卢", "陈", "周", "吴", "刘", "杨"]


def _driver_name(plate: str) -> str:
    """按车牌稳定生成司机称呼（对外业务口径，同一车牌每次一致）。"""
    plate = (plate or "").strip()
    n = sum(ord(c) for c in plate)
    return _SURNAMES[n % len(_SURNAMES)] + "师傅"

KIND_TEXT = {
    "scene.spot": "应急发单", "scene.grab": "应急成交确认", "scene.wechat": "发微信给司机确认",
    "scene.patrol_warn": "巡检群预警", "scene.patrol_confirm": "巡检人工确认",
}
PERM_OF = {"scene.spot": "match", "scene.grab": "match", "scene.wechat": "recon.review",
           "scene.patrol_warn": "vehicle.edit", "scene.patrol_confirm": "vehicle.edit"}


def _today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _f(v: Any, name: str) -> float:
    try:
        x = float(v)
    except Exception:  # noqa: BLE001
        raise writes.Denied(f"{name}要填数字")
    return x


def _refresh_expired() -> None:
    """按日期判断超时：最晚装车日期早于今天仍未成交 → 已超时。"""
    today = _today()
    for s in db.q("SELECT * FROM spot_orders WHERE status='抢单中'"):
        if (s.get("load_at") or "")[:10] and s["load_at"][:10] < today:
            db.x("UPDATE spot_orders SET status='已超时' WHERE spot_id=?", (s["spot_id"],))
            db.x("UPDATE spot_offers SET status='已失效' WHERE spot_id=? AND status='已提交'", (s["spot_id"],))
            db.audit("system", "scene.spot.expire", s["spot_id"], "", {"reason": "已过最晚装车日期，未成交"})


# —— 读模型 ——

_LANE_ALIAS = {
    "海港市码头": "海港市码头", "海港市": "海港市码头", "海港市港": "海港市码头",
    "新宁市江南": "新宁市江南", "新宁市": "新宁市江南",
    "临海市港": "临海市港", "临海市": "临海市港", "龙城市": "龙城市",
}
_ROUTES_CACHE: dict = {}


def _routes_fixture() -> dict:
    if not _ROUTES_CACHE:
        try:
            _ROUTES_CACHE.update(json.loads(ROUTES_FIX.read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001
            _ROUTES_CACHE.update({"lanes": {}})
    return _ROUTES_CACHE


def _lane_norm(name: str) -> str:
    name = (name or "").strip()
    if name in _LANE_ALIAS:
        return _LANE_ALIAS[name]
    for k, v in _LANE_ALIAS.items():
        if name.startswith(k):
            return v
    return name


def _haversine(a: list[float], b: list[float]) -> float:
    import math
    p1, p2 = math.radians(a[1]), math.radians(b[1])
    dp = p2 - p1
    dl = math.radians(b[0] - a[0])
    x = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(x))


def _route_by_points(o: tuple[float, float], d: tuple[float, float]) -> Optional[dict]:
    """真实路网：优先 OSRM（联网），失败则返回直线兜底；离线只用内置真实节点。"""
    import os
    if os.environ.get("POC_OFFLINE") == "1":
        return None
    url = (f"https://router.project-osrm.org/route/v1/driving/{o[0]:.5f},{o[1]:.5f};{d[0]:.5f},{d[1]:.5f}"
           f"?overview=full&geometries=geojson")
    for u in (url, url.replace("https://", "http://")):
        try:
            import urllib.request
            req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"})
            j = json.loads(urllib.request.urlopen(req, timeout=4.0).read().decode("utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if j.get("code") != "Ok" or not j.get("routes"):
            continue
        r = j["routes"][0]
        raw = r.get("geometry", {}).get("coordinates") or []
        if len(raw) < 2:
            continue
        step = max(1, len(raw) // 120)
        coords = [[round(c[0], 5), round(c[1], 5)] for c in raw[::step]]
        if coords[-1] != [round(raw[-1][0], 5), round(raw[-1][1], 5)]:
            coords.append([round(raw[-1][0], 5), round(raw[-1][1], 5)])
        return {"coords": coords, "km": round(float(r.get("distance") or 0) / 1000, 2),
                "duration_min": max(15, int(float(r.get("duration") or 0) / 60)), "source": "OSRM 实路网"}
    return None


def _route_shape(origin: str, dest: str) -> dict:
    """按起讫点给出真实路线几何（fixture 实测线路 → 联网 OSRM → 节点直线兜底）。"""
    o, d = _lane_norm(origin), _lane_norm(dest)
    for key, lane in (_routes_fixture().get("lanes") or {}).items():
        a, _, b = key.partition("→")
        if (a, b) == (o, d):
            return {"origin": origin, "dest": dest, "coords": lane["coords"], "km": lane["km"],
                    "duration_min": lane.get("duration_min"), "source": lane.get("source", "实路网")}
        if (b, a) == (o, d):
            return {"origin": origin, "dest": dest, "coords": list(reversed(lane["coords"])), "km": lane["km"],
                    "duration_min": lane.get("duration_min"), "source": lane.get("source", "实路网")}
    co = amap._coords(amap.canonical(o) or o)
    cd = amap._coords(amap.canonical(d) or d)
    if co and cd:
        live = _route_by_points(co, cd)
        if live:
            return {"origin": origin, "dest": dest, **live}
        return {"origin": origin, "dest": dest,
                "coords": [[round(co[0], 5), round(co[1], 5)], [round(cd[0], 5), round(cd[1], 5)]],
                "km": round(_haversine(list(co), list(cd)) * 1.22, 2), "duration_min": None, "source": "路网节点"}
    return {"origin": origin, "dest": dest, "coords": [], "km": None, "duration_min": None, "source": ""}


def _spot_view() -> dict:
    _refresh_expired()
    orders = db.q("SELECT * FROM spot_orders ORDER BY created_at DESC, rowid DESC")
    offers = db.q("SELECT * FROM spot_offers ORDER BY at DESC, rowid DESC")
    by: dict[str, list] = {}
    for o in offers:
        by.setdefault(o["spot_id"], []).append(o)
    for o in orders:
        o["offers"] = by.get(o["spot_id"], [])
        o["pending"] = [x for x in o["offers"] if x["status"] == "已提交"]
        o["can_grab"] = o["status"] == "抢单中" and not o["pending"]
    cur = next((o for o in orders if o["status"] == "抢单中"), None) or (orders[0] if orders else None)
    origin = (cur or {}).get("origin") or "海港市码头"
    dest = (cur or {}).get("dest") or "新宁市江南"
    return {"nearby": NEARBY, "orders": orders, "drivers": NEARBY, "map": _route_shape(origin, dest),
            "driverApp": {d["plate"]: _driver_app(d["plate"]) for d in NEARBY}}


def _recon_source() -> dict:
    rows: list[dict] = []
    src, period, carrier = "本期对账", "2026-12-01 至 2026-12-28", "新宁市市宏润物流有限公司"
    res = None
    try:
        from . import recon_real
        res = recon_real.compute()
    except Exception:  # noqa: BLE001
        res = None
    if res:
        try:
            finals = [x for x in recon_real._final(res) if not x.get("excluded")]
        except Exception:  # noqa: BLE001
            finals = []
        if finals:
            src = "对账表"
            period = res["stmt"].get("period") or period
            carrier = res["stmt"].get("carrier") or carrier
            seen = set()
            for ln in finals:
                ship = ln.get("ship_no")
                if not ship or ship in seen:
                    continue
                seen.add(ship)
                plate = ln.get("final_plate") or ln.get("plate") or ""
                v = db.one("SELECT driver FROM vehicles WHERE plate=? LIMIT 1", (plate,)) or {}
                sd = str(ln.get("ship_date") or "").replace("-", "")
                rows.append({
                    "row_key": ship, "ship_no": ship, "plate": plate,
                    "driver": v.get("driver") or _driver_name(plate),
                    "waybill_no": f"YM{sd}001" if sd else "—",
                    "goods": ln.get("goods") or "—",
                    "tons": round(float(ln.get("final_weight") or 0), 2),
                    "price": float(ln.get("price") or 0),
                    "amount": round(float(ln.get("final_amount") or 0), 2),
                })
    if not rows:
        rows = [dict(x) for x in DEMO_ROWS]
    return {"rows": rows, "source": src, "period": period, "carrier": carrier}


def _confirm_view() -> dict:
    src = _recon_source()
    recs = db.q("SELECT * FROM driver_confirms ORDER BY sent_at DESC, rowid DESC")
    latest: dict[str, dict] = {}
    for r in recs:
        latest.setdefault(r["row_key"], r)
    rows = []
    for base in src["rows"]:
        r = latest.get(base["row_key"])
        row = dict(base)
        row["confirm_id"] = r["confirm_id"] if r else ""
        raw = r["status"] if r else "未发送"
        # 对外只有三种状态：未发送 / 已发送 / 已确认；司机异议归入「已发送」并附 disputed 标记
        disputed = False
        if raw in ("待确认", "已发送"):
            row["status"] = "已发送"
            disputed = bool((r or {}).get("reason") and (r or {}).get("replied_at"))
        elif raw == "有异议":
            row["status"] = "已发送"
            disputed = True
        else:
            row["status"] = raw
        row["disputed"] = disputed
        row["channel"] = r["channel"] if r else "—"
        row["sent_at"] = r["sent_at"] if r else ""
        row["replied_at"] = (r or {}).get("replied_at") or ""
        row["reason"] = (r or {}).get("reason") or ""
        if r and r.get("driver"):
            row["driver"] = r["driver"]
        ev: dict = {}
        if r and r.get("evidence"):
            try:
                ev = json.loads(r["evidence"])
            except Exception:  # noqa: BLE001
                ev = {"text": r["evidence"]}
        row["voucher"] = ev.get("voucher", "")
        row["evidence_text"] = ev.get("text", "")
        row["confirmed_at"] = ev.get("confirmed_at", "")
        rows.append(row)
    stats = {"total": len(rows), "未发送": 0, "已发送": 0, "已确认": 0, "有异议": 0}
    for x in rows:
        stats[x["status"]] = stats.get(x["status"], 0) + 1
        if x.get("disputed"):
            stats["有异议"] += 1
    return {"rows": rows, "stats": stats, "source": src["source"], "period": src["period"], "carrier": src["carrier"]}


def _patrol_fixture() -> dict:
    try:
        return json.loads(FIX.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {"group": "星港物流车队安全巡检群", "date": "", "messages": []}


def _patrol_view() -> dict:
    fx = _patrol_fixture()
    photos = db.q("SELECT * FROM patrol_photos ORDER BY msg_at, rowid")
    groups: dict[str, list] = {}
    for p in photos:
        groups.setdefault(p["plate"], []).append(p)
    batches = []
    for plate, ps in groups.items():
        for p in ps:
            try:
                p["issues"] = json.loads(p["issues"] or "[]")
            except Exception:  # noqa: BLE001
                p["issues"] = []
            try:
                p["box"] = json.loads(p["box"]) if p.get("box") else None
            except Exception:  # noqa: BLE001
                p["box"] = None
        have_slots = {p["slot"] for p in ps}
        missing = [s for s in SLOTS if s not in have_slots]
        abn = [p for p in ps if p["label"] == "疑似异常"]
        blur = [p for p in ps if p["label"] == "待人工确认"]
        mismatch = sorted({p["plate_in_msg"] for p in ps if p.get("plate_in_msg") and p["plate_in_msg"] != p["plate"]})
        driver0 = ps[0].get("driver") or ""
        sender_odd = sorted({p.get("sender") or "" for p in ps
                             if "代发" in (p.get("sender") or "") and driver0 not in (p.get("sender") or "")})
        confirmed = [p for p in ps if p.get("confirmed_at")]
        warned = [p for p in ps if p["status"] == "已发预警"]
        warn_todo = [p for p in abn if p["status"] == "已初标"]
        status = "已初标"
        if confirmed:
            status = "已人工确认异常" if any(p["status"] == "已人工确认异常" for p in ps) else "已人工确认正常"
        elif warned:
            status = "已发预警"
        senders = sorted({p.get("sender") or "" for p in ps})
        batches.append({
            "plate": plate, "driver": ps[0].get("driver") or "", "date": ps[0].get("drive_date") or "",
            "senders": senders, "sender_match": not sender_odd,
            "msg_count": len({p.get("msg_id") for p in ps if p.get("msg_id")}),
            "have": len(ps), "expected": len(SLOTS), "missing": missing,
            "abnormal": len(abn), "blur": len(blur),
            "mismatch": mismatch, "sender_odd": sender_odd,
            "can_warn": bool(warn_todo), "warn_todo": len(warn_todo),
            "warning": next((p.get("warning") for p in ps if p.get("warning")), ""),
            "confirmed": bool(confirmed), "confirmed_by": (confirmed[0].get("confirmed_by") if confirmed else ""),
            "confirmed_at": (confirmed[0].get("confirmed_at") if confirmed else ""),
            "status": status, "photos": ps,
        })
    batches.sort(key=lambda b: b["plate"])
    extracted_at = db.kv_get("patrol_extracted_at", "")
    return {"group": fx.get("group", ""), "date": fx.get("date", ""), "slots": SLOTS,
            "messages": fx.get("messages", []), "extracted": bool(photos),
            "extracted_at": extracted_at or "", "batches": batches}


def overview(uid: str) -> dict:
    u = writes.user(uid)
    perms = u["perms"]
    return {
        "me": {"id": u["id"], "name": u["name"], "role": u["role"], "perms": sorted(perms)},
        "can": {"spot": "match" in perms, "wechat": "recon.review" in perms,
                "extract": "vehicle.view" in perms, "patrolEdit": "vehicle.edit" in perms},
        "spot": _spot_view(),
        "confirm": _confirm_view(),
        "patrol": _patrol_view(),
    }


# —— 草稿创建（校验 + 快照；确认前不写）——

def _lines_spot(snap: dict) -> list[list[str]]:
    if snap["op"] == "cancel":
        return [["发单号", snap["spot_id"]], ["线路", f"{snap['origin']} → {snap['dest']}"], ["动作", "取消发单，未成交报名一并失效"]]
    return [["起点", snap["origin"]], ["终点", snap["dest"]], ["货类", snap["cargo"]],
            ["吨数", f"{snap['tons']:g} 吨"], ["最晚装车", snap["load_at"]], ["限价", f"{snap['price_cap']:g} 元/吨"],
            ["模式", snap["mode"] + ("（先到先得）" if snap["mode"] == "抢单" else "（多方报价，发布方选标）")],
            ["应急原因", snap["reason"]]]


def create_scene_draft(uid: str, kind: str, p: dict) -> dict:
    if kind not in PERM_OF:
        raise writes.Denied("未知的场景操作类型")
    writes.require(uid, PERM_OF[kind])
    lines: list[list[str]] = []
    if kind == "scene.spot":
        op = p.get("op") or "publish"
        if op == "cancel":
            _refresh_expired()
            spot = db.one("SELECT * FROM spot_orders WHERE spot_id=?", (p.get("spot_id"),))
            if not spot:
                raise writes.Denied("发单不存在")
            if spot["status"] != "抢单中":
                raise writes.Denied(f"这单当前是「{spot['status']}」，不能取消")
            snap = {"op": "cancel", "spot_id": spot["spot_id"], "origin": spot["origin"], "dest": spot["dest"]}
            title = f"取消应急发单 {spot['spot_id']}（{spot['origin']} → {spot['dest']}）"
        else:
            origin, dest = (p.get("origin") or "").strip(), (p.get("dest") or "").strip()
            cargo = (p.get("cargo") or "").strip()
            mode = p.get("mode") or "抢单"
            reason = (p.get("reason") or "").strip()
            if not origin or not dest:
                raise writes.Denied("起点和终点都要填")
            if not cargo:
                raise writes.Denied("货类要填")
            if mode not in ("抢单", "竞价"):
                raise writes.Denied("模式只能选抢单或竞价")
            tons = _f(p.get("tons"), "吨数")
            price_cap = _f(p.get("price_cap"), "限价")
            if tons <= 0 or tons > 45:
                raise writes.Denied("单趟吨数要在 0–45 吨之间（一辆半挂约 32 吨）")
            if price_cap <= 0:
                raise writes.Denied("限价要大于 0")
            load_at = (p.get("load_at") or "").strip()
            if re.fullmatch(r"\d{1,2}:\d{2}", load_at):
                load_at = f"{_today()} {load_at.zfill(5)}"
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", load_at):
                raise writes.Denied("最晚装车时间请填今天的时间（时:分，如 18:00）")
            if load_at[:10] < _today():
                raise writes.Denied("最晚装车日期已经过了，请选今天或以后")
            if not reason:
                raise writes.Denied("请写清应急原因（如：临时加量 1 车，现有排班接不上）")
            snap = {"op": "publish", "origin": origin, "dest": dest, "cargo": cargo, "tons": round(tons, 2),
                    "load_at": load_at, "price_cap": round(price_cap, 2), "mode": mode, "reason": reason,
                    "note": (p.get("note") or "").strip()[:200]}
            title = f"发布应急发单：{origin} → {dest}，{cargo} {tons:g} 吨，{mode}模式，限价 {price_cap:g} 元/吨"
        lines = _lines_spot(snap)
    elif kind == "scene.grab":
        op = p.get("op") or "pick"
        _refresh_expired()
        spot = db.one("SELECT * FROM spot_orders WHERE spot_id=?", (p.get("spot_id"),))
        if not spot:
            raise writes.Denied("发单不存在")
        offer = db.one("SELECT * FROM spot_offers WHERE offer_id=? AND spot_id=?", (p.get("offer_id"), spot["spot_id"]))
        if not offer:
            raise writes.Denied("这条报名 / 报价不存在")
        if op == "reject":
            if spot["status"] != "抢单中" or offer["status"] != "已提交":
                raise writes.Denied("这条报名已经处理过，不能放弃")
            snap = {"op": "reject", "spot_id": spot["spot_id"], "offer_id": offer["offer_id"]}
            title = f"不选 {offer['driver']}（{offer['plate']}），继续等车"
            lines = [["发单号", spot["spot_id"]], ["线路", f"{spot['origin']} → {spot['dest']}"],
                     ["司机 / 车辆", f"{offer['driver']} · {offer['plate']}"], ["动作", "放弃这条报名，发单继续抢单中"]]
        else:
            if spot["status"] != "抢单中":
                raise writes.Denied(f"发单当前是「{spot['status']}」，不能成交")
            if offer["status"] != "已提交":
                raise writes.Denied("这条报名已经处理过，不能重复中标")
            price = offer["price"] if offer["price"] is not None else spot["price_cap"]
            snap = {"op": "pick", "spot_id": spot["spot_id"], "offer_id": offer["offer_id"],
                    "plate": offer["plate"], "driver": offer["driver"], "price": price}
            title = f"确认成交：{spot['origin']} → {spot['dest']}，{offer['plate']} {offer['driver']}，{price:g} 元/吨"
            lines = [["发单号", spot["spot_id"]], ["线路", f"{spot['origin']} → {spot['dest']}"],
                     ["司机 / 车辆", f"{offer['driver']} · {offer['plate']}（{offer['carrier']}）"],
                     ["报名方式", f"{offer['kind']}（{offer['kind']}价 {price:g} 元/吨）"], ["成交价", f"{price:g} 元/吨"],
                     ["后续", "成交后进入派车流程"]]
    elif kind == "scene.wechat":
        row_key = p.get("row_key")
        src = _recon_source()
        row = next((r for r in src["rows"] if r["row_key"] == row_key), None)
        if not row:
            raise writes.Denied("对账行不存在")
        existing = db.one("SELECT * FROM driver_confirms WHERE row_key=? ORDER BY rowid DESC LIMIT 1", (row_key,))
        if existing:
            disputed = existing["status"] == "有异议" or (
                existing["status"] in ("待确认", "已发送") and existing.get("reason") and existing.get("replied_at"))
            if existing["status"] in ("待确认", "已发送") and not disputed:
                raise writes.Denied("这行已经发过微信，正在等司机确认")
            if existing["status"] == "已确认":
                raise writes.Denied("司机已经确认过，无需再发")
        text = (f"{src['carrier']} 对账单（{src['period']}）：{row['ship_no']}，{row['plate']}，{row['driver']}，"
                f"{row['tons']:.2f} 吨，含税 {row['amount']:,.2f} 元。请核对后点「确认无误」或「有异议」。")
        snap = {"row_key": row_key, "ship_no": row["ship_no"], "plate": row["plate"], "driver": row["driver"],
                "waybill_no": row["waybill_no"], "tons": row["tons"], "amount": row["amount"],
                "period": src["period"], "carrier": src["carrier"], "text": text}
        title = f"发微信给司机确认：{row['plate']} {row['driver']}，{row['ship_no']}，{row['amount']:,.2f} 元"
        lines = [["司机 / 车牌", f"{row['driver']} · {row['plate']}"], ["发货编号", row["ship_no"]],
                 ["运单号", row["waybill_no"]], ["吨数", f"{row['tons']:.2f} 吨"], ["金额", f"{row['amount']:,.2f} 元"],
                 ["期间 / 承运商", f"{src['period']} · {src['carrier']}"],
                 ["通道", "微信；司机确认后生成电子凭证并留档"]]
    elif kind == "scene.patrol_warn":
        plate = (p.get("plate") or "").strip()
        ps = db.q("SELECT * FROM patrol_photos WHERE plate=?", (plate,))
        if not ps:
            raise writes.Denied("还没有从微信群提取这一车的照片，请先提取")
        abn = [x for x in ps if x["label"] == "疑似异常"]
        if not abn:
            raise writes.Denied("这一车没有疑似异常的照片，不需要发预警")
        todo = [x for x in abn if x["status"] == "已初标"]
        if not todo:
            raise writes.Denied("已经发过预警")
        detail = []
        for x in todo:
            try:
                iss = json.loads(x["issues"] or "[]")
            except Exception:  # noqa: BLE001
                iss = []
            detail.append(f"{x['slot']}：{'、'.join(iss) or '疑似异常'}")
        summary = f"【巡检预警】{plate}（{ps[0].get('driver') or '司机'}）出车前检查发现疑似异常 {len(todo)} 处：{'；'.join(detail)}。请核实后按车队安全流程处理。"
        snap = {"plate": plate, "photo_ids": [x["photo_id"] for x in todo], "summary": summary}
        title = f"发预警到微信群：{plate}，疑似异常 {len(todo)} 张"
        lines = [["车牌 / 司机", f"{plate} · {ps[0].get('driver') or ''}"], ["预警图片", f"{len(todo)} 张（{'、'.join(x['slot'] for x in todo)}）"],
                 ["预警内容", summary]]
    else:  # scene.patrol_confirm
        plate = (p.get("plate") or "").strip()
        op = p.get("op")
        note = (p.get("note") or "").strip()[:200]
        if op not in ("正常", "异常"):
            raise writes.Denied("请选择确认结果：正常或异常")
        ps = db.q("SELECT * FROM patrol_photos WHERE plate=?", (plate,))
        if not ps:
            raise writes.Denied("还没有从微信群提取这一车的照片，请先提取")
        if any(x.get("confirmed_at") for x in ps):
            raise writes.Denied("这一车已经人工确认过，不重复确认")
        if op == "正常":
            abn = [x for x in ps if x["label"] == "疑似异常"]
            if abn:
                raise writes.Denied(f"这一车有疑似异常照片（{'、'.join(x['slot'] for x in abn)}），不能直接确认正常")
            blur = [x for x in ps if x["label"] == "待人工确认"]
            if blur:
                raise writes.Denied(f"有 {len(blur)} 张模糊照片（{'、'.join(x['slot'] for x in blur)}）看不清，不能确认正常；请让司机补拍或标为异常")
            if any(x.get("plate_in_msg") and x["plate_in_msg"] != x["plate"] for x in ps):
                raise writes.Denied("微信群消息车牌与照片登记车牌不一致，请先核实，不能直接确认正常")
            driver0 = ps[0].get("driver") or ""
            if any("代发" in (x.get("sender") or "") and driver0 not in (x.get("sender") or "") for x in ps):
                raise writes.Denied("发送人不是登记司机（代发），请先与司机核实，不能直接确认正常")
        snap = {"plate": plate, "op": op, "note": note}
        title = f"人工确认 {plate}：{op}" + (f"（{note}）" if note else "")
        lines = [["车牌 / 司机", f"{plate} · {ps[0].get('driver') or ''}"], ["确认结果", op],
                 ["备注", note or "—"]]
    d = writes.create_draft("SCENES", None, kind, "本岗确认", snap, uid)
    return {"draft_id": d["draft_id"], "kind": kind, "kind_text": KIND_TEXT.get(kind, kind), "title": title,
            "lines": lines, "level": "本岗确认", "status": "待确认", "snapshot": snap}


# —— 执行器（确认后落库 + 审计）——

@writes.register("scene.spot")
def exec_spot(snap: dict, uid: str, ctx: dict) -> dict:
    if snap["op"] == "publish":
        spot_id = db.next_id("SPT")
        db.x("INSERT INTO spot_orders(spot_id,mode,origin,dest,cargo,tons,load_at,price_cap,reason,note,status,created_by,created_at,draft_id)"
             " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
             (spot_id, snap["mode"], snap["origin"], snap["dest"], snap["cargo"], snap["tons"], snap["load_at"],
              snap["price_cap"], snap["reason"], snap.get("note", ""), "抢单中", uid, db.now(), ctx.get("draft_id", "")))
        db.audit(uid, "scene.spot.publish", spot_id, ctx.get("task_id", ""),
                 {k: snap[k] for k in ("mode", "origin", "dest", "cargo", "tons", "load_at", "price_cap", "reason")})
        return {"ok": True, "spot_id": spot_id, "status": "抢单中",
                "summary": f"已发布应急发单 {spot_id}（{snap['origin']} → {snap['dest']}），推送给附近运力，等待司机抢单 / 报价"}
    spot = db.one("SELECT * FROM spot_orders WHERE spot_id=?", (snap["spot_id"],))
    if not spot or spot["status"] != "抢单中":
        raise writes.Denied("发单状态已变化，不能取消，请刷新")
    db.x("UPDATE spot_orders SET status='已取消' WHERE spot_id=?", (snap["spot_id"],))
    db.x("UPDATE spot_offers SET status='已失效' WHERE spot_id=? AND status='已提交'", (snap["spot_id"],))
    db.audit(uid, "scene.spot.cancel", snap["spot_id"], ctx.get("task_id", ""), {"offers": "已失效"})
    return {"ok": True, "spot_id": snap["spot_id"], "status": "已取消", "summary": f"已取消发单 {snap['spot_id']}，未成交报名一并失效"}


@writes.register("scene.grab")
def exec_grab(snap: dict, uid: str, ctx: dict) -> dict:
    spot = db.one("SELECT * FROM spot_orders WHERE spot_id=?", (snap["spot_id"],))
    offer = db.one("SELECT * FROM spot_offers WHERE offer_id=?", (snap["offer_id"],))
    if not spot or not offer:
        raise writes.Denied("发单或报名不存在")
    if snap["op"] == "reject":
        if spot["status"] != "抢单中" or offer["status"] != "已提交":
            raise writes.Denied("这条报名已经处理过")
        db.x("UPDATE spot_offers SET status='未中标' WHERE offer_id=?", (offer["offer_id"],))
        db.audit(uid, "scene.grab.reject", snap["spot_id"], ctx.get("task_id", ""),
                 {"offer_id": offer["offer_id"], "plate": offer["plate"], "driver": offer["driver"]})
        return {"ok": True, "summary": f"已放弃 {offer['driver']}（{offer['plate']}）的报名，发单继续等车"}
    if spot["status"] != "抢单中":
        raise writes.Denied(f"发单当前是「{spot['status']}」，不能成交")
    if offer["status"] != "已提交":
        raise writes.Denied("这条报名已经处理过，不能重复中标")
    now = db.now()
    db.x("UPDATE spot_orders SET status='已接单', driver_plate=?, driver_name=?, deal_price=?, deal_at=?, draft_id=? WHERE spot_id=?",
         (offer["plate"], offer["driver"], snap["price"], now, ctx.get("draft_id", ""), spot["spot_id"]))
    db.x("UPDATE spot_offers SET status='已中标' WHERE offer_id=?", (offer["offer_id"],))
    db.x("UPDATE spot_offers SET status='未中标' WHERE spot_id=? AND status='已提交' AND offer_id<>?",
         (spot["spot_id"], offer["offer_id"]))
    db.audit(uid, "scene.grab.pick", spot["spot_id"], ctx.get("task_id", ""),
             {"offer_id": offer["offer_id"], "plate": offer["plate"], "driver": offer["driver"], "price": snap["price"]})
    return {"ok": True, "spot_id": spot["spot_id"], "status": "已接单",
            "summary": f"已确认成交：{offer['plate']} {offer['driver']}，{snap['price']:g} 元/吨；正式派车单仍走 TMS 流程"}


@writes.register("scene.wechat")
def exec_wechat(snap: dict, uid: str, ctx: dict) -> dict:
    existing = db.one("SELECT * FROM driver_confirms WHERE row_key=? ORDER BY rowid DESC LIMIT 1", (snap["row_key"],))
    now = db.now()
    ev = json.dumps({"text": snap["text"]}, ensure_ascii=False)
    if existing:
        disputed = existing["status"] == "有异议" or (
            existing["status"] in ("待确认", "已发送") and existing.get("reason") and existing.get("replied_at"))
        if existing["status"] in ("待确认", "已发送") and not disputed:
            raise writes.Denied("这行已经发过微信，正在等司机确认")
        if existing["status"] == "已确认":
            raise writes.Denied("司机已经确认过，无需再发")
        cid = existing["confirm_id"]
        db.x("UPDATE driver_confirms SET status='已发送', channel='微信', sent_by=?, sent_at=?, replied_at=NULL,"
             " reason='', evidence=?, draft_id=? WHERE confirm_id=?", (uid, now, ev, ctx.get("draft_id", ""), cid))
    else:
        cid = db.next_id("WC")
        db.x("INSERT INTO driver_confirms(confirm_id,row_key,period,carrier,ship_no,plate,driver,waybill_no,tons,amount,"
             "status,channel,sent_by,sent_at,replied_at,reason,evidence,draft_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
             (cid, snap["row_key"], snap["period"], snap["carrier"], snap["ship_no"], snap["plate"], snap["driver"],
              snap["waybill_no"], snap["tons"], snap["amount"], "已发送", "微信", uid, now, None, "", ev,
              ctx.get("draft_id", "")))
    db.audit(uid, "scene.wechat", cid, ctx.get("task_id", ""),
             {"row_key": snap["row_key"], "plate": snap["plate"], "driver": snap["driver"], "amount": snap["amount"]})
    return {"ok": True, "confirm_id": cid, "status": "已发送",
            "summary": f"已发微信给司机 {snap['driver']}（{snap['plate']}），等司机确认；确认记录将作为财务补充凭证"}


@writes.register("scene.patrol_warn")
def exec_patrol_warn(snap: dict, uid: str, ctx: dict) -> dict:
    n = 0
    for pid in snap["photo_ids"]:
        p = db.one("SELECT * FROM patrol_photos WHERE photo_id=?", (pid,))
        if not p or p["status"] != "已初标":
            continue
        db.x("UPDATE patrol_photos SET status='已发预警', warning=? WHERE photo_id=?", (snap["summary"], pid))
        n += 1
    if n == 0:
        raise writes.Denied("已经发过预警")
    db.audit(uid, "scene.patrol.warn", snap["plate"], ctx.get("task_id", ""),
             {"photos": snap["photo_ids"], "summary": snap["summary"]})
    return {"ok": True, "summary": f"已发预警到微信群：{snap['plate']}，异常图片 {n} 张已标「已发预警」"}


@writes.register("scene.patrol_confirm")
def exec_patrol_confirm(snap: dict, uid: str, ctx: dict) -> dict:
    ps = db.q("SELECT * FROM patrol_photos WHERE plate=?", (snap["plate"],))
    if not ps:
        raise writes.Denied("还没有从微信群提取这一车的照片")
    if any(x.get("confirmed_at") for x in ps):
        raise writes.Denied("这一车已经人工确认过，不重复确认")
    if snap["op"] == "正常":
        abn = [x for x in ps if x["label"] == "疑似异常"]
        blur = [x for x in ps if x["label"] == "待人工确认"]
        if abn or blur:
            raise writes.Denied("有疑似异常或模糊照片，不能确认正常，请刷新后重新选择")
        driver0 = ps[0].get("driver") or ""
        if any(x.get("plate_in_msg") and x["plate_in_msg"] != x["plate"] for x in ps):
            raise writes.Denied("微信群消息车牌与照片登记车牌不一致，请先核实，不能直接确认正常")
        if any("代发" in (x.get("sender") or "") and driver0 not in (x.get("sender") or "") for x in ps):
            raise writes.Denied("发送人不是登记司机（代发），请先与司机核实，不能直接确认正常")
    st = "已人工确认正常" if snap["op"] == "正常" else "已人工确认异常"
    now = db.now()
    for x in ps:
        db.x("UPDATE patrol_photos SET status=?, confirmed_by=?, confirmed_at=?, note=? WHERE photo_id=?",
             (st, uid, now, snap.get("note", ""), x["photo_id"]))
    db.audit(uid, "scene.patrol.confirm", snap["plate"], ctx.get("task_id", ""), {"op": snap["op"], "note": snap.get("note", "")})
    return {"ok": True, "summary": f"已人工确认 {snap['plate']}：{snap['op']}，结果已留痕"}


# —— 执行外部角色动作（司机端 / 微信群），直接落库并留审计 ——

def driver_grab(p: dict) -> dict:
    spot_id = p.get("spot_id")
    plate = (p.get("plate") or "").strip()
    drv = DRIVERS.get(plate)
    if not drv:
        raise writes.Denied("这辆车 / 司机不在本单运力清单里，不能参与抢单")
    _refresh_expired()
    spot = db.one("SELECT * FROM spot_orders WHERE spot_id=?", (spot_id,))
    if not spot:
        raise writes.Denied("发单不存在")
    if spot["status"] != "抢单中":
        raise writes.Denied(f"这单当前是「{spot['status']}」，不能再抢")
    if db.one("SELECT 1 AS x FROM spot_offers WHERE spot_id=? AND plate=? AND status='已提交'", (spot_id, plate)):
        raise writes.Denied("你已经报过名了，等发布方确认")
    mode = spot["mode"]
    if mode == "抢单":
        pend = db.one("SELECT * FROM spot_offers WHERE spot_id=? AND status='已提交' LIMIT 1", (spot_id,))
        if pend:
            raise writes.Denied(f"手慢了，已被 {pend['driver']}（{pend['plate']}）抢到，等待发布方确认")
        price = float(spot["price_cap"])
        note = "先到先得"
    else:
        price = _f(p.get("price"), "报价")
        if price <= 0:
            raise writes.Denied("报价要大于 0")
        if price > float(spot["price_cap"]) + 1e-9:
            raise writes.Denied(f"报价 {price:g} 元/吨超过发布方限价 {spot['price_cap']:g} 元/吨，不能提交")
        price = round(price, 2)
        note = (p.get("note") or "").strip()[:120]
    eta = p.get("eta_min")
    eta_i = int(eta) if str(eta or "").isdigit() else None
    oid = db.next_id("SOF")
    db.x("INSERT INTO spot_offers(offer_id,spot_id,plate,driver,carrier,kind,price,eta_min,status,at,note) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
         (oid, spot_id, plate, drv["driver"], drv["carrier"], mode, price, eta_i, "已提交", db.now(), note))
    db.audit(f"driver:{plate}", "scene.driver.grab", spot_id, "",
             {"offer_id": oid, "kind": mode, "price": price, "driver": drv["driver"]})
    return {"ok": True, "offer_id": oid, "kind": mode, "price": price,
            "summary": ("已抢单，等发布方确认成交" if mode == "抢单" else f"已报价 {price:g} 元/吨，等发布方选标")}


def driver_reply(p: dict) -> dict:
    row_key = p.get("row_key")
    plate = (p.get("plate") or "").strip()
    action = p.get("action")
    reason = (p.get("reason") or "").strip()
    rec = db.one("SELECT * FROM driver_confirms WHERE row_key=? ORDER BY rowid DESC LIMIT 1", (row_key,))
    if not rec:
        raise writes.Denied("对账岗还没有把这一行发微信给你，请等对账岗发送")
    if rec["plate"] != plate:
        raise writes.Denied("这单不是这辆车 / 这位司机的，不能替别人确认")
    if action == "confirm":
        if rec["status"] == "已确认":
            raise writes.Denied("已经确认过，无需重复确认")
        if rec["status"] == "有异议" or (rec["status"] in ("待确认", "已发送") and rec.get("reason")):
            raise writes.Denied("这一行已经有异议记录，请等对账岗核对后重新发送")
        if rec["status"] not in ("待确认", "已发送"):
            raise writes.Denied("这一行当前不能确认")
        now = db.now()
        vid = db.next_id("EV-WC")
        try:
            text = json.loads(rec["evidence"] or "{}").get("text", "")
        except Exception:  # noqa: BLE001
            text = rec["evidence"] or ""
        ev = {"text": text, "voucher": vid, "confirmed_at": now, "channel": "微信"}
        db.x("UPDATE driver_confirms SET status='已确认', replied_at=?, evidence=?, reason='' WHERE confirm_id=?",
             (now, json.dumps(ev, ensure_ascii=False), rec["confirm_id"]))
        db.audit(f"driver:{plate}", "scene.reply", rec["confirm_id"], "",
                 {"action": "确认无误", "row_key": row_key, "voucher": vid})
        return {"ok": True, "status": "已确认", "voucher": vid, "summary": f"已确认无误，生成电子凭证 {vid}"}
    if action == "dispute":
        if rec["status"] == "已确认":
            raise writes.Denied("这一行已经确认，不能再提异议")
        if rec["status"] == "有异议" or (rec["status"] in ("待确认", "已发送") and rec.get("reason")):
            raise writes.Denied("这一行已经提过异议，等对账岗处理")
        if rec["status"] not in ("待确认", "已发送"):
            raise writes.Denied("这一行当前不能提异议")
        if not reason:
            raise writes.Denied("有异议要写清楚哪里不对，方便对账岗核对")
        now = db.now()
        db.x("UPDATE driver_confirms SET status='已发送', replied_at=?, reason=? WHERE confirm_id=?",
             (now, reason[:200], rec["confirm_id"]))
        db.audit(f"driver:{plate}", "scene.reply", rec["confirm_id"], "",
                 {"action": "有异议", "row_key": row_key, "reason": reason[:200]})
        return {"ok": True, "status": "已发送", "disputed": True, "reason": reason[:200],
                "summary": f"已提交异议：{reason[:200]}；对账岗会收到并核对"}
    raise writes.Denied("请选择确认无误或有异议")


def patrol_extract(uid: str) -> dict:
    """从微信群消息流提取巡检图片（按 msg_id 幂等）并完成图片初标；群消息版本变化时重置旧照片。"""
    writes.require(uid, "vehicle.view")
    fx = _patrol_fixture()
    ver = str(fx.get("version") or "1")
    if db.kv_get("patrol_fixture_ver", "") != ver:
        db.x("DELETE FROM patrol_photos")
        db.kv_set("patrol_extracted_at", "")
        db.kv_set("patrol_fixture_ver", ver)
    new = 0
    skipped = 0
    for msg in fx.get("messages", []):
        mid = msg.get("msg_id") or ""
        if not mid:
            continue
        if db.one("SELECT 1 AS x FROM patrol_photos WHERE msg_id=? LIMIT 1", (mid,)):
            skipped += 1
            continue
        text = msg.get("text") or ""
        m = re.search(r"临[A-Z][A-Z0-9·]+", text)
        plate_in_msg = m.group(0) if m else ""
        for i, ph in enumerate(msg.get("photos", []), 1):
            clarity = ph.get("clarity") or "清晰"
            label = ph.get("label") or ("待人工确认" if clarity == "模糊" else "正常")
            if clarity == "模糊" and label == "正常":
                label = "待人工确认"
            if label == "待人工确认":
                clarity = "模糊"
            issues = json.dumps(ph.get("issues") or [], ensure_ascii=False)
            box = json.dumps(ph["box"], ensure_ascii=False) if ph.get("box") else None
            db.x("INSERT OR IGNORE INTO patrol_photos(photo_id,msg_id,plate,driver,sender,plate_in_msg,msg_at,drive_date,slot,"
                 "file,clarity,label,issues,box,status,warning,confirmed_by,confirmed_at,note)"
                 " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (f"{mid}-{i:02d}", mid, ph.get("plate") or "", ph.get("driver") or "", msg.get("sender") or "",
                  plate_in_msg, msg.get("at") or "", fx.get("date") or "", ph.get("slot") or "", ph.get("file") or "",
                  clarity, label, issues, box, "已初标", "", None, None,
                  ""))
            new += 1
    total = db.one("SELECT COUNT(*) AS n FROM patrol_photos")["n"]
    batches = len({r["plate"] for r in db.q("SELECT DISTINCT plate FROM patrol_photos")})
    if new:
        db.kv_set("patrol_extracted_at", db.now())
        db.audit(uid, "scene.patrol.extract", "wechat-group", "", {"new": new, "messages": len(fx.get("messages", []))})
    return {"ok": True, "new": new, "skipped_messages": skipped, "total": total, "batches": batches,
            "summary": (f"已从微信群提取巡检图片 {new} 张，按车牌 + 当日出车分成 {batches} 组并完成初标"
                        if new else "群里的图片已经提取过了，没有重复入库")}
