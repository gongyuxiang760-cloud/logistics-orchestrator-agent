"""车辆档案（A10 · VEH-003/005、VA22/25/29/34/35、VEH-BR-01/06）。"""
from __future__ import annotations

import re
from datetime import date, timedelta

from .. import db, seed, writes
from ..adapters import tms_sim
from ..contract import envelope
from . import common as C

REQUIRED = [("vin", "VIN"), ("license_exp", "行驶证有效期"), ("transport_exp", "道路运输证有效期"), ("insure_exp", "交强险有效期")]
KEY = ("license_exp", "transport_exp")
WRITEBACK_FIELDS = ("vin", "license_exp", "transport_exp", "insure_exp")


def assess(v: dict, today: str, days: int) -> dict:
    missing = [lbl for k, lbl in REQUIRED if not v[k]]
    soon = (date.fromisoformat(today) + timedelta(days=days)).isoformat()
    exp = []
    for k, lbl in REQUIRED[1:]:
        if v[k] and v[k] < today:
            exp.append(f"{lbl[:-3]}已过期（{v[k]}）")
        elif v[k] and v[k] <= soon:
            exp.append(f"{lbl[:-3]} {v[k]} 到期")
    if any(not v[k] for k in KEY):
        state, why = "未知", "关键资料缺失，不默认补全"
    elif any(v[k] and v[k] < today for k in KEY):
        state, why = "有风险", "证照已过期；禁派规则待确认，暂不自动判不能派"
    else:
        state, why = "待规则确认", "可派规则未确认前不输出「能派」"
    return {"missing": missing, "expiring": exp, "state": state, "state_why": why}


def _own_fleet_summary(today: str, days: int) -> dict:
    """自营车队台账 55 台：按 Q-FLT-01 同一档案口径统计可用（不改数）。"""
    roster = db.q("SELECT * FROM fleet_roster WHERE carrier=? ORDER BY plate", (seed.OWN,))
    real = [r for r in roster if r["collected"] and (r.get("source") or "") != "演示假数据"]
    mock = [r for r in roster if (r.get("source") or "") == "演示假数据" and r["collected"]]
    pending = [r for r in roster if not r["collected"]]
    vmap = {v["plate"]: v for v in db.q("SELECT * FROM vehicles WHERE carrier=?", (seed.OWN,))}
    avail = 0
    for r in real:
        v = vmap.get(r["plate"])
        if v:
            a = assess(v, today, days)
            if not a["missing"] and not a["expiring"] and r["status"] != "运输中":
                avail += 1
    for r in mock:
        miss = [1 for k in ("license_exp", "transport_exp") if not r.get(k)]
        exp = [1 for k in ("license_exp", "transport_exp") if r.get(k) and r[k] < today]
        bad_model = "牵引车" not in (r.get("model") or "")
        if not miss and not exp and r["status"] != "运输中" and not bad_model:
            avail += 1
    return {"total": len(roster), "real": len(real), "mock": len(mock), "pending": len(pending), "avail": avail}


def _plate_focus(ctx: dict, plate: str, today: str, days: int) -> dict | None:
    """按车牌看单车档案：先查东辰车辆档案，再查星港物流自营车队台账。"""
    v = db.one("SELECT * FROM vehicles WHERE plate=?", (plate,))
    if v:
        a = assess(v, today, days)
        synced = db.q("SELECT * FROM tms_vehicle_sync WHERE plate=? ORDER BY id DESC LIMIT 1", (plate,))
        state = "资料齐全、证照有效" if not a["missing"] and not a["expiring"] else (
            "缺 " + "、".join(a["missing"]) if a["missing"] else "；".join(a["expiring"]))
        blocks = [
            {"type": "kv", "title": f"{plate} · {v['model']} · {v['driver']} · {v['carrier']}", "items": [
                ["所属车队", f"{v['carrier']}（{v.get('owner') or '车辆档案'}）"],
                ["行驶证有效期", v["license_exp"] or "未登记"],
                ["道路运输证有效期", v["transport_exp"] or "未登记"],
                ["交强险有效期", v["insure_exp"] or "未登记"],
                ["VIN", v["vin"] or "未登记"],
                ["档案状态", state],
                ["可派状态", f"{a['state']}（{a['state_why']}）"],
                ["运输系统车辆信息", f"最近回写 {synced[0]['written_at']}" if synced else "未回写过"]]},
            {"type": "chips", "items": [
                {"label": "补录 / 修改档案", "act": {"name": "vehicle.edit", "params": {"plate": plate}}},
                {"label": "看全车队需处理车辆", "ask": "车辆档案有哪些到期或缺件的车", "intent": "vehicle"}]},
        ]
        concl = (f"{plate}（{v['carrier']} · {v['model']} · {v['driver']}）车辆档案：{state}；"
                 f"行驶证 {v['license_exp'] or '未登记'}、道路运输证 {v['transport_exp'] or '未登记'}、"
                 f"交强险 {v['insure_exp'] or '未登记'}、VIN {v['vin'] or '未登记'}；可派状态：{a['state']}（{a['state_why']}）。")
        return envelope("vehicle", concl, blocks, data={"plate": plate, "params": {"plate": plate}},
                        basis={"rules": ["VEH-003", "VA22", "VA25"], "source": ["车辆档案"], "read_at": db.now()}, status={})
    r = db.one("SELECT * FROM fleet_roster WHERE plate=?", (plate,))
    if r:
        src = r.get("source") or ("原表建档" if r["collected"] else "待收集")
        is_mock = src == "演示假数据"
        blocks = [
            {"type": "note", "tone": "warn" if is_mock else "",
             "text": "这台车在星港物流自营车队台账（55 台）里" + ("，当前为演示假数据，真实信息到位后整表替换" if is_mock else "，按甲方原表建档") + "；东辰承运商车辆档案表里没有这台车。"},
            {"type": "kv", "title": f"{plate} · {r.get('model') or '—'} · {r.get('driver') or '—'} · 星港物流自营", "items": [
                ["所属车队", f"{r['carrier']}（{src}）"],
                ["车型 / 核定载重", f"{r.get('model') or '—'} · {r.get('cap_t') or '—'} 吨"],
                ["司机", r.get("driver") or "—"],
                ["行驶证有效期", r.get("license_exp") or "未登记"],
                ["道路运输证有效期", r.get("transport_exp") or "未登记"],
                ["VIN / 交强险", "台账未登记（需补入车辆档案）" if not is_mock else "演示假数据未生成（待真实信息替换）"],
                ["当前状态", r.get("status") or "—"],
                ["建档状态", "已建档" if r["collected"] else "待车队收集"]]},
            {"type": "chips", "items": [
                {"label": "看车队总览", "ask": "车队一共有多少台车，有多少台可用", "intent": "vehicle"}]},
        ]
        concl = (f"{plate}（星港物流自营 · {src} · {r.get('model') or '—'} · {r.get('driver') or '—'}）："
                 f"行驶证 {r.get('license_exp') or '未登记'}、道路运输证 {r.get('transport_exp') or '未登记'}；"
                 + ("演示假数据，VIN / 交强险待真实信息补充；" if is_mock else "台账未登记 VIN / 交强险，需补入车辆档案；")
                 + f"当前状态 {r.get('status') or '—'}。")
        return envelope("vehicle", concl, blocks, data={"plate": plate, "params": {"plate": plate}},
                        basis={"rules": ["VEH-003", "VA22", "Q-FLT-01"], "source": ["车队台账 fleet_roster"], "read_at": db.now()}, status={})
    return None


def overview(ctx: dict, text: str = "") -> dict:
    today, days = C.today(), C.cfg()["expire_days"]
    plate_m = re.search(r"临[A-Z]\s?[0-9A-Z]{5,6}", text or "")
    if plate_m:
        plate = plate_m.group(0).replace(" ", "")
        hit = _plate_focus(ctx, plate, today, days)
        if hit:
            C.step(ctx, "查单车档案", f"按车牌 {plate} 查到档案并逐项核对缺件与到期（按 {today} 起 {days} 天）")
            return hit
        C.step(ctx, "查单车档案", f"车辆档案与自营台账里都没有 {plate}", ok=False)
        return envelope("vehicle", f"没找到车牌 {plate}：东辰车辆档案 73 台和星港物流自营车队台账 55 台里都没有这台车，请核对车牌是否写全（如 临A60301D）。", [
            {"type": "note", "tone": "warn", "text": "可先看车队总览，或换个完整车牌再查；刚收集的新车可能要等车队台账建档后才能查到。"},
            {"type": "chips", "items": [
                {"label": "看车队总览", "ask": "车队一共有多少台车，有多少台可用", "intent": "vehicle"},
                {"label": "看需处理车辆", "ask": "车辆档案有哪些到期或缺件的车", "intent": "vehicle"}]}],
            data={"plate": plate}, basis={"rules": ["VEH-003"], "source": ["车辆档案", "车队台账"], "read_at": db.now()}, status={})
    vs = db.q("SELECT * FROM vehicles WHERE carrier=? ORDER BY plate", (seed.CARRIER,))
    rows, filled, total = [], 0, 0
    miss_n = exp_n = unknown = 0
    for v in vs:
        a = assess(v, today, days)
        total += len(REQUIRED)
        filled += len(REQUIRED) - len(a["missing"])
        miss_n += 1 if a["missing"] else 0
        exp_n += len(a["expiring"])
        unknown += 1 if a["state"] == "未知" else 0
        if a["missing"] or a["expiring"]:
            rows.append({"车牌": v["plate"], "车型": v["model"], "缺件": "、".join(a["missing"]) or "—",
                         "到期": "；".join(a["expiring"]) or "—", "可派状态": a["state"],
                         "_act": {"name": "vehicle.edit", "params": {"plate": v["plate"]}},
                         "_tone": "bad" if a["state"] in ("未知", "有风险") else "warn"})
    rate = filled / total if total else 0
    C.step(ctx, "读车辆档案", f"{seed.CARRIER} {len(vs)} 台车，应有资料 {len(REQUIRED)} 项 / 台，按 {today} 起 {days} 天内算到期")
    C.step(ctx, "逐台核对", f"已填 {filled} / {total} 项；缺资料 {miss_n} 台（缺关键证照 {unknown} 台）；到期或已过期 {exp_n} 份")
    ready_n = sum(1 for v in vs if not any(assess(v, today, days)[k] for k in ("missing", "expiring")))
    conduct_own = _own_fleet_summary(today, days)
    concl = (f"{seed.CARRIER}车队（车辆档案）{len(vs)} 台：资料完整率 {rate:.1%}；{miss_n} 台缺资料（其中 {unknown} 台缺关键证照、可派为未知），"
             f"{exp_n} 份证照 {days} 天内到期或已过期；档案齐全且证照有效 {ready_n} 台。"
             f"另外星港物流自营车队台账 {conduct_own['total']} 台（原表建档 {conduct_own['real']} 台 + 演示假数据 {conduct_own['mock']} 台），"
             f"档案口径可用 {conduct_own['avail']} 台。两本账口径不同，均不等于调度可派结论。")
    blocks = [
        {"type": "kpis", "items": [C.kpi("车辆档案", len(vs), "台"), C.kpi("完整率", f"{rate:.1%}", ""),
                                   C.kpi("缺资料", miss_n, "台", "warn"), C.kpi("到期/过期", exp_n, "份", "bad" if exp_n else ""),
                                   C.kpi("自营台账", conduct_own["total"], "台"), C.kpi("自营档案可用", conduct_own["avail"], "台", "ok")]},
        {"type": "note", "text": f"应有资料：{'、'.join(l for _, l in REQUIRED)}；按 {today} 计算到期，提前 {days} 天提醒。"
                                 f"车队总账：{seed.CARRIER}车辆档案 {len(vs)} 台（齐全有效 {ready_n} 台）；星港物流自营车队台账 {conduct_own['total']} 台"
                                 f"（原表建档 {conduct_own['real']} 台、演示假数据 {conduct_own['mock']} 台、待收集 {conduct_own['pending']} 台；档案口径可用 {conduct_own['avail']} 台，真实信息到位后替换）。"},
        {"type": "table", "title": "需处理车辆（点行补资料）", "columns": ["车牌", "车型", "缺件", "到期", "可派状态"], "rows": rows},
        {"type": "chips", "items": [{"label": "钉到看板", "pin": True},
                                   {"label": "看 临A60301D", "ask": "临A60301D 的档案给我看看", "intent": "vehicle"},
                                   {"label": "看 临A60306D", "ask": "临A60306D 的档案给我看看", "intent": "vehicle"}]},
    ]
    return envelope("vehicle", concl, blocks, data={"table": {"columns": ["车牌", "缺件", "到期"], "rows": rows}},
                    basis={"rules": ["VEH-003", "VA22", "VA25", "VEH-BR-06"], "source": ["车辆档案"], "read_at": db.now()},
                    status={})


def act_edit(ctx: dict, params: dict) -> dict:
    v = db.one("SELECT * FROM vehicles WHERE plate=?", (params["plate"],))
    a = assess(v, C.today(), C.cfg()["expire_days"])
    synced = db.q("SELECT * FROM tms_vehicle_sync WHERE plate=? ORDER BY id DESC LIMIT 1", (v["plate"],))
    pend = db.q("SELECT a.ap_id, a.status FROM approvals a JOIN drafts d ON a.draft_id=d.draft_id WHERE d.kind='vehicle.writeback'"
                " AND d.snapshot LIKE ? ORDER BY a.created_at DESC LIMIT 3", (f'%"{v["plate"]}"%',))
    blocks = [
        {"type": "kv", "title": f"{v['plate']} · {v['model']} · {v['driver']}", "items": [
            ["可派状态", f"{a['state']}（{a['state_why']}）"], ["缺件", "、".join(a["missing"]) or "无"],
            ["到期", "；".join(a["expiring"]) or "无"],
            ["运输系统车辆信息", f"最近回写 {synced[0]['written_at']}" if synced else "未回写过"],
            ["回写审批", "；".join(f"{p['ap_id']} {p['status']}" for p in pend) or "无"]]},
        {"type": "form", "title": "补录资料（入档须确认）", "submit": {"label": "保存入档", "act": "vehicle.save_draft"},
         "params": {"plate": v["plate"]},
         "fields": [{"key": k, "label": lbl, "value": v[k] or "", "placeholder": "YYYY-MM-DD" if k != "vin" else "17 位"}
                    for k, lbl in REQUIRED] + [{"key": "reason", "label": "更正原因", "value": "", "placeholder": "必填"}]},
    ]
    if C.has_perm(ctx["user"], "vehicle.writeback.apply"):
        blocks.append({"type": "chips", "items": [{"label": "提交运输系统回写申请",
                                                   "act": {"name": "vehicle.writeback_draft", "params": {"plate": v["plate"]}}}]})
    return {"expand": blocks}


def act_save_draft(ctx: dict, params: dict) -> dict:
    v = db.one("SELECT * FROM vehicles WHERE plate=?", (params["plate"],))
    vals = params.get("values") or {}
    reason = (vals.pop("reason", "") or "").strip()
    changes = []
    for k, lbl in REQUIRED:
        nv = (vals.get(k) or "").strip()
        if nv != (v[k] or ""):
            if k != "vin" and nv:
                try:
                    date.fromisoformat(nv)
                except ValueError:
                    raise writes.Denied(f"{lbl}格式应为 YYYY-MM-DD")
            if k == "vin" and nv:
                if len(nv) != 17:
                    raise writes.Denied("VIN 应为 17 位")
                other = db.one("SELECT plate FROM vehicles WHERE vin=? AND plate<>?", (nv, v["plate"]))
                if other:
                    raise writes.Denied(f"这个 VIN 已属于 {other['plate']}：车牌与 VIN 指向不同车辆，阻止入档")
            changes.append({"field": k, "label": lbl, "from": v[k] or "", "to": nv})
    if not changes:
        raise writes.Denied("没有改动")
    if not reason:
        raise writes.Denied("请填写更正原因")
    snap = {"plate": v["plate"], "changes": changes, "reason": reason}
    a = C.draft_action(ctx, "vehicle.save", "本岗确认", snap, label="保存入档", title="资料入档",
                       question="确认后写入车辆档案，记录改前改后、原因与操作人。",
                       rows=[[c["label"], f"{c['from'] or '空'} → {c['to'] or '空'}"] for c in changes] + [["原因", reason]],
                       ok_label="确认入档")
    return {"ask": C.ask_from_action(a)}


@writes.register("vehicle.save")
def exec_save(snap: dict, uid: str, ctx: dict) -> dict:
    for c in snap["changes"]:
        db.x(f"UPDATE vehicles SET {c['field']}=?, updated_by=?, updated_at=? WHERE plate=?",
             (c["to"] or None, uid, db.now(), snap["plate"]))
    voided = writes.void_for(lambda s: s.get("plate") == snap["plate"] and "fields" in s, uid,
                             "档案在审批期间被改动，须重提")
    msg = f"{snap['plate']} 已入档：" + "；".join(f"{c['label']} {c['from'] or '空'}→{c['to'] or '空'}" for c in snap["changes"])
    if voided:
        msg += f"。审批中的回写申请 {'、'.join(voided)} 已作废，须重提"
    return {"summary": msg, "module": "vehicle"}


def act_writeback_draft(ctx: dict, params: dict) -> dict:
    v = db.one("SELECT * FROM vehicles WHERE plate=?", (params["plate"],))
    fields = {k: v[k] for k in WRITEBACK_FIELDS}
    snap = {"plate": v["plate"], "fields": fields}
    a = C.draft_action(ctx, "vehicle.writeback", "申请 + 审批", snap, label="提交回写申请", title="运输系统车辆信息回写",
                       question="回写须车队负责人审批；申请人与审批人不得为同一人。审批期间改档案，本申请作废。",
                       rows=[[dict(REQUIRED)[k], str(val or "空")] for k, val in fields.items()])
    return {"ask": C.ask_from_action(a)}


@writes.register("vehicle.writeback")
def exec_writeback(snap: dict, uid: str, ctx: dict) -> dict:
    tms_sim.sync_vehicle(snap["plate"], snap["fields"], uid, ctx.get("ap_id", ""))
    return {"summary": f"{snap['plate']} 车辆信息已按审批快照回写运输系统（审批单 {ctx.get('ap_id')}）", "module": "vehicle"}


ACTS = {"vehicle.edit": act_edit, "vehicle.save_draft": act_save_draft, "vehicle.writeback_draft": act_writeback_draft}
