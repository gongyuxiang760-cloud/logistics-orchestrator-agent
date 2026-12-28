"""开单派车（A04 · DOC-016、R21、R22）：开单信息 → 过滤他家车 → 建议订单 → 一次确认按订单指派。"""
from __future__ import annotations

import re
from datetime import datetime

from .. import db, seed, writes
from ..adapters import tms_sim
from ..contract import envelope
from . import common as C

LINE = re.compile(r"(临[A-Z][A-Z0-9]{5,6})\s*([\u4e00-\u9fa5]{1,3}师傅)?\s*(\d{1,2}[:：]\d{2})")
BATCH_AT = "12:30"
EVAL_AT = "12:35"


def sample_text() -> str:
    return "\n".join(f"{p} {d or seed.OTHER_CARRIER.get(p, '')} {t}" for p, d, t in seed.DISPATCH_ROWS)


def parse(text: str) -> list[dict]:
    out = []
    for m in LINE.finditer(text):
        out.append({"plate": m.group(1), "driver_text": m.group(2) or "", "open_at": m.group(3).replace("：", ":")})
    return out


def plan(lines: list[dict]) -> dict:
    cfg = C.cfg()
    fleet = {v["plate"]: v for v in db.q("SELECT * FROM vehicles WHERE carrier=?", (seed.CARRIER,))}
    orders = tms_sim.orders(seed.CARRIER)
    remain = {o["order_no"]: o["remain_t"] for o in orders}
    rows, filtered, skipped = [], [], set()
    ev = datetime.strptime(EVAL_AT, "%H:%M")
    for ln in lines:
        v = fleet.get(ln["plate"])
        if not v:
            filtered.append(dict(ln, reason="不在本承运商车辆档案"))
            continue
        cap = v["cap_t"]
        order = None
        for o in orders:
            if remain[o["order_no"]] >= cap:
                order = o["order_no"]
                break
            skipped.add(o["order_no"])
        late_h = (ev - datetime.strptime(ln["open_at"], "%H:%M")).total_seconds() / 3600
        notes = []
        if late_h > cfg["r22_hours"]:
            notes.append(f"开单已 {late_h:.1f} 小时，运单开始时间会晚于实际出发")
        if ln["driver_text"] and ln["driver_text"] != v["driver"]:
            notes.append(f"开单司机{ln['driver_text']}与档案主司机{v['driver']}不同")
        today = C.today()
        for k, lbl in (("license_exp", "行驶证"), ("transport_exp", "道路运输证"), ("insure_exp", "交强险")):
            if v[k] and v[k] < today:
                notes.append(f"{lbl}已过期（可派规则待确认，仅提示）")
        if order:
            remain[order] -= cap
        rows.append({"plate": ln["plate"], "driver": v["driver"], "open_at": ln["open_at"], "order": order,
                     "cap_t": cap, "carrier": seed.CARRIER, "notes": notes})
    short = [r for r in rows if not r["order"]]
    used = {}
    for r in rows:
        if r["order"]:
            used[r["order"]] = used.get(r["order"], 0) + r["cap_t"]
    skipped_info = [o for o in orders if o["order_no"] in skipped and o["order_no"] not in used]
    return {"rows": rows, "filtered": filtered, "short": short, "orders": orders, "used": used,
            "skipped": skipped_info}


def overview(ctx: dict, text: str) -> dict:
    lines = parse(text)
    src = "你发来的开单信息"
    if not lines:
        lines = parse(sample_text())
        src = f"{BATCH_AT} 开单群这批"
    p = plan(lines)
    rows, filt = p["rows"], p["filtered"]
    C.step(ctx, "读开单信息", f"{src}：解析出 {len(lines)} 条车辆")
    C.step(ctx, "过滤与挂单", f"本公司可派 {len(rows)} 台、非本公司 {len(filt)} 台已过滤；读到 {len(p['orders'])} 张在途订单，"
           + ("、".join(f"{o} 需 {t:.0f} 吨" for o, t in p["used"].items()) or "没有可挂的订单")
           + (f"；{len(p['short'])} 台订单余量不足" if p["short"] else ""))
    ok = [r for r in rows if r["order"]]
    om = {o["order_no"]: o for o in p["orders"]}
    parts = [f"{src}共 {len(lines)} 条：本公司 {len(rows)} 台可派，{len(filt)} 台不是本公司车辆已过滤"]
    for o, t in p["used"].items():
        parts.append(f"建议挂 {o}（余 {om[o]['remain_t']:.0f} 吨，本批需 {t:.0f} 吨）")
    if p["short"]:
        parts.append(f"{len(p['short'])} 台订单余量不足，需星港物流追加订单，不超量调度")
    concl = "；".join(parts)
    late = [r for r in rows if any("运单开始时间" in n for n in r["notes"])]
    blocks = [
        {"type": "kpis", "items": [C.kpi("开单", len(lines), "条"), C.kpi("可派", len(ok), "台", "ok"),
                                   C.kpi("已过滤", len(filt), "台", "warn"), C.kpi("超时提示", len(late), "条", "warn" if late else "")]},
    ]
    if p["skipped"]:
        blocks.append({"type": "note", "text": "；".join(f"{o['order_no']} 只余 {o['remain_t']:.0f} 吨，不够一车，已跳过"
                                                         for o in p["skipped"])})
    blocks.append({"type": "table", "title": "派车草稿（确认前不调度）",
                   "columns": ["车牌", "司机", "开单时间", "建议订单", "核定载重", "提示"],
                   "rows": [{"车牌": r["plate"], "司机": r["driver"], "开单时间": r["open_at"], "建议订单": r["order"] or "余量不足",
                             "核定载重": f"{r['cap_t']:.0f} 吨", "提示": "；".join(r["notes"]) or "—",
                             "_tone": "warn" if r["notes"] else ""} for r in rows]})
    if filt:
        blocks.append({"type": "table", "title": "已过滤", "columns": ["车牌", "开单时间", "原因"],
                       "rows": [{"车牌": f["plate"], "开单时间": f["open_at"], "原因": f["reason"]} for f in filt]})
    blocks.append({"type": "chips", "items": [{"label": "钉到看板", "pin": True}]})
    actions = []
    if ok and C.has_perm(ctx["user"], "dispatch.confirm"):
        snap = {"rows": [{k: r[k] for k in ("plate", "driver", "order", "cap_t", "carrier")} for r in ok],
                "day": C.today()}
        actions.append(C.draft_action(
            ctx, "dispatch.assign", "本岗确认", snap, label=f"确认派车 {len(ok)} 台", title="确认派车",
            question="按订单分组，多车一次「指派车辆」生成运输中运单。",
            rows=[[o, f"{sum(1 for r in ok if r['order'] == o)} 台 · {t:.0f} 吨"] for o, t in p["used"].items()],
            ok_label="确认派车"))
    elif ok:
        blocks.insert(0, {"type": "note", "tone": "warn", "text": "当前岗位不能确认派车，可在个人中心切换到承运商调度员"})
    return envelope("dispatch", concl, blocks, data={"table": {"columns": ["车牌", "建议订单"],
                                                               "rows": [{"车牌": r["plate"], "建议订单": r["order"]} for r in rows]}},
                    basis={"rules": ["R21", "R22", "DOC-016"], "source": [tms_sim.LABEL, "车辆档案"], "read_at": db.now()},
                    status={}, actions=actions)


@writes.register("dispatch.assign")
def exec_assign(snap: dict, uid: str, ctx: dict) -> dict:
    by_order: dict = {}
    for r in snap["rows"]:
        by_order.setdefault(r["order"], []).append(r)
    made = []
    for o, trucks in by_order.items():
        made += tms_sim.assign(o, trucks, uid, snap["day"])
    return {"summary": f"已按订单指派 {len(made)} 台，生成运输中运单 {made[0]} 等 {len(made)} 张", "module": "dispatch"}


ACTS: dict = {}
