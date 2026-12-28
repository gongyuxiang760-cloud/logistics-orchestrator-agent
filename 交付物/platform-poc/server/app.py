"""HTTP 接口层（标准库 http.server）：工作台与管理中心共用同一套接口、同一个库。"""
from __future__ import annotations

import base64
import json
import mimetypes
import re
import time
import traceback
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qs, unquote, urlparse

from . import corpus, db, obs, orchestrator as O, scheduler, seed, writes
from .adapters import ocr, public_sources, recognizer, tms_sim
from .modules import intake, recon_real, scenes
from .modules.common import uname as C_uname

WEB = db.ROOT / "web"
STATUS_TEXT = {"待确认": "待确认", "已执行": "已写入", "已取消": "未写入", "已替换": "已被新草稿替换",
               "审批中": "审批中", "已驳回": "已驳回", "已作废": "已作废", "执行失败": "写入失败"}


def _active_sources() -> list:
    from .modules import market
    try:
        return market.active_sources()
    except Exception:
        return public_sources.SOURCES


def _uid(h: "Handler") -> str:
    c = cookies.SimpleCookie(h.headers.get("Cookie", ""))
    uid = c["poc_uid"].value if "poc_uid" in c else db.kv_get("current_user", "zx")
    return uid if db.one("SELECT 1 AS x FROM users WHERE id=?", (uid,)) else "zx"


def _obs_uid(h: "Handler") -> Optional[str]:
    c = cookies.SimpleCookie(h.headers.get("Cookie", ""))
    uid = c["obs_uid"].value if "obs_uid" in c else None
    u = db.one("SELECT perms FROM users WHERE id=?", (uid,)) if uid else None
    return uid if u and "obs.view" in u["perms"].split() else None


def _obs_only(perms: str) -> bool:
    ps = perms.split()
    return bool(ps) and all(p.startswith("obs.") for p in ps)


def _user_view(uid: str) -> dict:
    u = writes.user(uid)
    return {"id": u["id"], "name": u["name"], "role": u["role"], "org": u["org"], "perms": sorted(u["perms"])}


ACTION_TEXT = {
    "act": "原位下钻", "admin.reset": "重置数据", "approval.approve": "审批通过", "approval.reject": "审批驳回",
    "approval.submit": "提交审批", "approval.void": "审批单作废", "contract.retry": "结果包重试", "draft.cancel": "取消草稿",
    "draft.confirm": "确认草稿", "draft.create": "生成草稿", "login": "切换岗位", "module.call": "调用子模块", "pin": "钉到看板",
    "recognizer.set_score": "演练改识别分", "seed": "灌入初始数据", "server.error": "服务出错",
    "switch.external_write": "切换外部写入", "task.create": "新建任务", "turn": "记录一轮", "write.done": "写入成功",
    "write.fail": "写入失败", "collect.run": "公开源采集", "report.create": "生成固定报告", "report.open": "打开固定报告",
    "job.run": "手动运行定时任务", "job.fail": "定时任务失败", "watch.add": "添加关注词", "watch.remove": "取消关注词",
    "intake.batch": "新建收单批次", "intake.files": "收图识别", "intake.miniapp": "司机小程序上传", "recon.mark": "处理对账差异",
    "recon.upload": "上传对账表", "tms.check": "运输系统核对", "tms.bill": "运输系统应付账单操作",
    "obs.run": "跑评测", "obs.mark": "标 Badcase", "obs.unmark": "撤销 Badcase", "obs.propose": "生成改动建议",
    "obs.approve": "同意改动建议", "obs.reject": "驳回改动建议", "obs.login": "进入观测平台",
    "scene.spot.publish": "发布应急发单", "scene.spot.cancel": "取消应急发单", "scene.spot.expire": "发单超时",
    "scene.grab.pick": "应急成交确认", "scene.grab.reject": "放弃报名继续等车", "scene.driver.grab": "司机抢单 / 报价",
    "scene.wechat": "发微信给司机确认", "scene.reply": "司机确认 / 异议", "scene.patrol.extract": "微信群提取巡检图片",
    "scene.patrol.warn": "巡检群预警", "scene.patrol.confirm": "巡检人工确认",
}


KIND_TEXT = {
    "dispatch.assign": "派车开单", "doc.batch_confirm": "回单整批确认", "doc.trip_confirm": "回单单趟复核", "doc.fix": "看不清字段人工补录",
    "doc.rephoto": "通知重拍", "doc.sample": "抽检结论", "lead.follow": "货源跟进", "lead.reject": "货源不跟",
    "lead.scope": "监测范围", "lead.source": "公开信息源维护", "recon.review": "对账复核", "recon.export": "对账导出", "vehicle.save": "车辆档案入档",
    "vehicle.writeback": "车辆回写运输系统", "recon.lock": "对账复核锁定", "recon.bill_file": "生成应付账单导入文件",
    "match.delegate": "向承运商委派",
    "scene.spot": "应急发单（车货快抢）", "scene.grab": "应急成交确认", "scene.wechat": "发微信给司机确认",
    "scene.patrol_warn": "巡检群预警", "scene.patrol_confirm": "巡检人工确认",
}


def _audit_rows(rows: list) -> list:
    names = {u["id"]: u["name"] for u in db.q("SELECT id, name FROM users")}
    names["system"] = "系统"
    for r in rows:
        r["user_name"] = names.get(r["user_id"], r["user_id"])
        r["target"] = names.get(r["target"], r["target"])
        if r.get("detail") in (None, "null"):
            r["detail"] = ""
        r["action_text"] = ACTION_TEXT.get(r["action"], r["action"])
    return rows


def _task_access(tid: str, uid: str) -> dict:
    s = db.one("SELECT * FROM sessions WHERE task_id=?", (tid,))
    if not s:
        raise writes.Denied("任务不存在")
    if s["user_id"] != uid and "audit.view" not in writes.user(uid)["perms"]:
        raise writes.Denied("这是别人的任务，只有本人或有审计权限的岗位能查看")
    return s


def _require_any(uid: str, *perms: str) -> None:
    if not set(perms) & writes.user(uid)["perms"]:
        writes.require(uid, perms[0])


def _session_view(tid: str, uid: str) -> dict:
    s = _task_access(tid, uid)
    turns = [O.turn_view(r) for r in db.q("SELECT * FROM turns WHERE task_id=? ORDER BY seq", (tid,))]
    drafts = {d["draft_id"]: d for d in db.q("SELECT draft_id, status, kind, level FROM drafts WHERE task_id=?", (tid,))}
    aps = {a["draft_id"]: a for a in db.q("SELECT * FROM approvals WHERE draft_id IN (SELECT draft_id FROM drafts WHERE task_id=?)", (tid,))}
    for t in turns:
        for a in (t["envelope"] or {}).get("actions", []) + ([t["ask"]] if t["ask"] and t["ask"].get("draft_id") else []):
            d = drafts.get(a["draft_id"])
            if d:
                a["status"] = d["status"]
                a["status_text"] = STATUS_TEXT.get(d["status"], d["status"])
                ap = aps.get(a["draft_id"])
                if ap:
                    a["approval"] = {"ap_id": ap["ap_id"], "status": ap["status"], "opinion": ap["opinion"]}
        for e in t["expansions"]:
            for b in e["blocks"]:
                pass
    return {"task": s, "turns": turns, "owner": s["user_id"] == uid}


PERIOD_TEXT = {"daily": "日报", "weekly": "周报", "monthly": "月报"}
MODULE_TEXT = {"doc": "单据处理", "recon": "单据处理", "dispatch": "单据处理", "vehicle": "车辆档案", "calc": "经营测算",
               "query": "经营问数", "lead": "货源发现", "policy": "政策监测", "match": "车货匹配", "clarify": "其他"}


def _unread(uid: str) -> int:
    return db.one("SELECT COUNT(*) AS n FROM notices WHERE user_id=? AND read_at IS NULL", (uid,))["n"]


def _board(uid: str) -> dict:
    perms = writes.user(uid)["perms"]
    reports = []
    for mod in ("policy", "lead"):
        if f"{mod}.view" not in perms:
            continue
        for per in ("daily", "weekly", "monthly"):
            r = db.one("SELECT report_id, module, period, win_from, win_to, title, summary, skipped, counts, created_at"
                       " FROM reports WHERE module=? AND period=? ORDER BY created_at DESC, rowid DESC LIMIT 1", (mod, per))
            if r:
                r["counts"] = json.loads(r["counts"])
                r["period_text"] = PERIOD_TEXT[per]
                r["module_text"] = MODULE_TEXT[mod]
                r["history"] = db.one("SELECT COUNT(*) AS n FROM reports WHERE module=? AND period=?", (mod, per))["n"]
                reports.append(r)
    notices = db.q("SELECT * FROM notices WHERE user_id=? ORDER BY created_at DESC, id DESC LIMIT 30", (uid,))
    for n in notices:
        body = json.loads(n.pop("body"))
        n["items"], n["link"] = body["items"], body.get("link")
        n["module_text"] = MODULE_TEXT.get(n["module"], n["module"])
    pins = db.q("SELECT * FROM pins WHERE user_id=? ORDER BY created_at DESC", (uid,))
    for p in pins:
        p["module_text"] = MODULE_TEXT.get(p["module"], p["module"])
    return {"reports": reports, "notices": notices, "unread": _unread(uid), "pins": pins,
            "last_collect": db.one("SELECT run_id, trigger, started_at, status FROM collect_runs ORDER BY started_at DESC LIMIT 1")}


def _jobs_view() -> dict:
    st = scheduler.status()
    st["jobs"] = [j for j in st["jobs"] if j["job"] != "eval"]
    runs = db.q("SELECT * FROM collect_runs ORDER BY started_at DESC LIMIT 20")
    for r in runs:
        r["sources"] = json.loads(r["sources"] or "[]")
        r["counts"] = json.loads(r["counts"] or "{}")
    reps = db.q("SELECT report_id, module, period, title, summary, skipped, created_at FROM reports ORDER BY created_at DESC, rowid DESC LIMIT 30")
    for r in reps:
        r["module_text"] = MODULE_TEXT[r["module"]]
        r["period_text"] = PERIOD_TEXT[r["period"]]
    return {**st, "runs": runs, "reports": reps,
            "sources": [{k: s[k] for k in ("id", "name", "module", "url", "level")}
                        for s in _active_sources()]}


def _expansion_ask_status(out: dict) -> dict:
    a = out.get("ask")
    if a and a.get("draft_id"):
        d = db.one("SELECT status FROM drafts WHERE draft_id=?", (a["draft_id"],))
        a["status"] = d["status"]
    return out


def route(method: str, path: str, qs: dict, body: dict, uid: str) -> tuple[int, Any, Optional[str]]:
    """返回 (状态码, 数据, 新 cookie 用户)。"""
    if path == "/api/me":
        return 200, dict(_user_view(uid), unread=_unread(uid)), None
    if path == "/api/users":
        return 200, [_user_view(u["id"]) for u in db.q("SELECT id, perms FROM users") if not _obs_only(u["perms"])], None
    if path == "/api/login" and method == "POST":
        u = writes.user(body["uid"])
        if _obs_only(" ".join(u["perms"])):
            raise writes.Denied("这个岗位只用于观测平台")
        db.audit(u["id"], "login", u["id"])
        return 200, _user_view(u["id"]), u["id"]
    if path == "/api/sessions" and method == "GET":
        rows = db.q("SELECT * FROM sessions WHERE user_id=? ORDER BY updated_at DESC, task_id DESC LIMIT 60", (uid,))
        return 200, rows, None
    m = re.fullmatch(r"/api/sessions/([\w-]+)", path)
    if m and method == "GET":
        return 200, _session_view(m.group(1), uid), None
    if path == "/api/ask" and method == "POST":
        turn = O.ask(uid, body.get("text", ""), body.get("task_id"), body.get("quote"), body.get("intent"), body.get("params"))
        return 200, turn, None
    if path == "/api/act" and method == "POST":
        out = O.act(uid, body["task_id"], int(body["turn_id"]), body["name"], body.get("params") or {})
        return 200, _expansion_ask_status(out), None
    m = re.fullmatch(r"/api/drafts/([\w-]+)/(confirm|cancel|submit)", path)
    if m and method == "POST":
        did, op = m.groups()
        d = writes.get_draft(did)
        t0 = time.perf_counter()
        label = body.get("label") or d["kind"]
        if op == "cancel":
            writes.cancel(did, uid)
            turn = O.result_turn(uid, d["task_id"], f"先不写：{label}",
                                 {"summary": "已取消，没有写入任何系统", "module": d["kind"].split(".")[0]}, t0)
        elif op == "submit":
            r = writes.submit(did, uid)
            turn = O.result_turn(uid, d["task_id"], f"提交审批：{label}",
                                 {"summary": f"已提交审批（{r['ap_id']}），等{r['approver_role']}处理；批准前不写入运输系统",
                                  "module": d["kind"].split(".")[0], "rows": [["审批单", r["ap_id"]], ["审批人", r["approver_role"]]]}, t0)
        else:
            r = writes.confirm(did, uid, body.get("note", ""))
            turn = O.result_turn(uid, d["task_id"], f"确认：{label}", dict(r, draft_id=did, kind=d["kind"]), t0)
        return 200, turn, None
    if path == "/api/approvals" and method == "GET":
        perms = writes.user(uid)["perms"]
        see_all = "audit.view" in perms or any(p.startswith("approval.") for p in perms)
        rows = db.q("SELECT a.*, d.kind, d.snapshot, d.task_id, u.name AS applicant_name FROM approvals a"
                    " JOIN drafts d ON a.draft_id=d.draft_id LEFT JOIN users u ON u.id=a.applicant"
                    + ("" if see_all else " WHERE a.applicant=?") + " ORDER BY a.created_at DESC",
                    () if see_all else (uid,))
        for r in rows:
            r["snapshot"] = json.loads(r["snapshot"])
        return 200, rows, None
    m = re.fullmatch(r"/api/approvals/([\w-]+)/decide", path)
    if m and method == "POST":
        return 200, writes.decide(m.group(1), uid, bool(body.get("approve")), body.get("opinion", "")), None
    if path == "/api/audit":
        task = (qs.get("task") or [None])[0]
        if task:
            _task_access(task, uid)
            rows = db.q("SELECT * FROM audit WHERE task_id=? ORDER BY id", (task,))
        else:
            writes.require(uid, "audit.view")
            rows = db.q("SELECT * FROM audit ORDER BY id DESC LIMIT 300")
        return 200, _audit_rows(rows), None
    m = re.fullmatch(r"/api/replay/([\w-]+)", path)
    if m:
        tid = m.group(1)
        sv = _session_view(tid, uid)
        sv["task"]["user_name"] = C_uname(sv["task"]["user_id"])
        drafts = db.q("SELECT draft_id, kind, level, status, fingerprint, created_by, created_at FROM drafts WHERE task_id=?", (tid,))
        for d in drafts:
            d["kind_text"] = KIND_TEXT.get(d["kind"], d["kind"])
        return 200, {"session": sv, "audit": _audit_rows(db.q("SELECT * FROM audit WHERE task_id=? ORDER BY id", (tid,))),
                     "drafts": drafts}, None
    if path == "/api/pins" and method == "GET":
        return 200, db.q("SELECT * FROM pins WHERE user_id=? ORDER BY created_at DESC", (uid,)), None
    if path == "/api/pins" and method == "POST":
        return 200, O.pin(uid, body["task_id"], int(body["turn_id"])), None
    if path == "/api/board" and method == "GET":
        return 200, _board(uid), None
    if path == "/api/corpus" and method == "GET":
        return 200, corpus.view(uid), None
    m = re.fullmatch(r"/api/reports/([\w-]+)/open", path)
    if m and method == "POST":
        return 200, O.open_report(uid, m.group(1), body.get("task_id")), None
    m = re.fullmatch(r"/api/notices/(\d+|all)/read", path)
    if m and method == "POST":
        if m.group(1) == "all":
            db.x("UPDATE notices SET read_at=? WHERE user_id=? AND read_at IS NULL", (db.now(), uid))
        else:
            db.x("UPDATE notices SET read_at=? WHERE id=? AND user_id=? AND read_at IS NULL", (db.now(), int(m.group(1)), uid))
        return 200, {"unread": _unread(uid)}, None
    if path == "/api/watches" and method == "GET":
        return 200, db.q("SELECT * FROM watches WHERE user_id=? ORDER BY module, id", (uid,)), None
    if path.startswith("/api/admin/"):
        _require_any(uid, "rule.view", "audit.view")
    if path == "/api/admin/jobs" and method == "GET":
        return 200, _jobs_view(), None
    m = re.fullmatch(r"/api/admin/jobs/(collect|daily|weekly|monthly)", path)
    if m and method == "POST":
        writes.require(uid, "rule.view")
        db.audit(uid, "job.run", m.group(1))
        return 200, scheduler.run_job(m.group(1), f"手动（{writes.user(uid)['name']}）"), None
    if path == "/api/admin/sources":
        return 200, {"adapters": [{"name": "运输系统", "label": tms_sim.LABEL, "stats": tms_sim.stats()},
                                  {"name": "单据识别", "label": recognizer.LABEL}],
                     "lead_scope": db.kv_get("lead_scope"), "external_write_on": db.kv_get("external_write_on", True),
                     "today": db.kv_get("poc_today"), "config": db.kv_get("config")}, None
    if path == "/api/admin/rules":
        return 200, db.q("SELECT * FROM rule_versions ORDER BY created_at, version"), None
    if path == "/api/admin/switch" and method == "POST":
        writes.require(uid, "rule.view")
        db.kv_set("external_write_on", bool(body.get("on")))
        db.audit(uid, "switch.external_write", "", "", {"on": bool(body.get("on"))})
        return 200, {"on": bool(body.get("on"))}, None
    if path == "/api/admin/score" and method == "POST":
        writes.require(uid, "rule.view")
        try:
            return 200, recognizer.set_raw_score(body["doc_id"], body["field"], float(body["score"]), uid), None
        except ValueError as e:
            raise writes.Denied(str(e))
    if path == "/api/admin/docs":
        writes.require(uid, "rule.view")
        rows = db.q("SELECT doc_id, kind, plate, hint_plate, net_kg, no, raw FROM recognized_docs WHERE batch_id=? ORDER BY doc_id",
                    (seed.BATCH_ID,))
        for r in rows:
            r["raw"] = json.loads(r["raw"])
        return 200, rows, None
    # —— 真流程：收单、司机小程序、模拟运输系统页面（US-P0-19）——
    if path == "/api/intake/upload" and method == "POST":
        imgs = [f for f in body.get("files") or [] if not (f.get("name") or "").lower().endswith((".xlsx", ".xls"))]
        books = [f for f in body.get("files") or [] if (f.get("name") or "").lower().endswith((".xlsx", ".xls"))]
        out: dict = {}
        if books:
            writes.require(uid, "recon.view")
            intake.RECON_DIR.mkdir(parents=True, exist_ok=True)
            for f in books:
                if not f["name"].lower().endswith(".xlsx"):
                    raise writes.Denied(f"{f['name']} 是老版 .xls，请在 Excel 里另存为 .xlsx 再发")
                data = f["data"].split(",", 1)[1] if "," in f["data"][:80] else f["data"]
                (intake.RECON_DIR / intake._safe(f["name"])).write_bytes(base64.b64decode(data))
            db.audit(uid, "recon.upload", "", "", {"files": [f["name"] for f in books]})
            out["recon_files"] = [f["name"] for f in books]
        if imgs:
            writes.require(uid, "doc.view")
            out.update(intake.upload(uid, imgs))
        if not out:
            raise writes.Denied("没有收到文件")
        return 200, out, None
    if path == "/api/intake/miniapp" and method == "POST":
        out = intake.miniapp(body.get("plate", ""), body.get("files") or [])
        db.audit(f"driver:{body.get('plate')}", "intake.miniapp", out["batch_id"], "", {"files": out["files"], "docs": out["docs"]})
        return 200, out, None
    if path == "/api/driver/vehicles":
        mine = [v[0] for v in seed.INTEGRATION_VEHICLES]
        marks = ",".join("?" * len(mine))
        rows = db.q("SELECT v.plate, v.driver, v.carrier, w.waybill_no, w.status, w.start_at FROM vehicles v LEFT JOIN tms_waybills w"
                    " ON w.plate=v.plate AND w.status='运输中' WHERE v.plate IN (SELECT plate FROM tms_waybills WHERE status='运输中')"
                    f" OR v.plate IN ({marks}) ORDER BY v.plate IN ({marks}) DESC, w.start_at DESC LIMIT 60", tuple(mine) * 2)
        return 200, rows, None
    if path == "/api/driver/uploads":
        return 200, intake.driver_uploads((qs.get("plate") or [""])[0]), None
    if path == "/api/inbox":
        writes.require(uid, "doc.view")
        return 200, {"wechat": [p.name for p in intake.inbox_files()], "dir": str(intake.WECHAT_DIR),
                     "recon": [p.name for p in intake.RECON_DIR.glob("*.xlsx")] if intake.RECON_DIR.exists() else [],
                     "ocr": ocr.LABEL}, None
    if path.startswith("/api/tms/"):
        _require_any(uid, "doc.view", "recon.view", "match")
    if path == "/api/tms/orders":
        return 200, tms_sim.orders_view(), None
    if path == "/api/tms/waybills":
        return 200, db.q("SELECT w.*, (SELECT COUNT(*) FROM tms_weigh_details d WHERE d.waybill_no=w.waybill_no) AS weigh_rows"
                         " FROM tms_waybills w WHERE w.status IN ('运输中','已回单') OR w.waybill_no IN"
                         " (SELECT waybill_no FROM tms_weigh_details) ORDER BY w.start_at DESC LIMIT 120"), None
    if path == "/api/tms/weigh":
        rows = tms_sim.weigh_details()
        for r in rows:
            r["operator_name"] = C_uname(r["operator"])
            if r["check"]:
                r["check"]["by_name"] = C_uname(r["check"]["by_user"])
        return 200, {"columns": tms_sim.WEIGH_COLS, "rows": rows}, None
    m = re.fullmatch(r"/api/tms/weigh/(\d+)/check", path)
    if m and method == "POST":
        try:
            r = tms_sim.check_detail(int(m.group(1)), body.get("result", ""), body.get("note", ""), uid)
        except ValueError as e:
            raise writes.Denied(str(e))
        db.audit(uid, "tms.check", m.group(1), "", r | {"note": body.get("note", "")})
        if r["result"] == "有出入":
            row = tms_sim.read_weigh_detail(r["detail_id"])
            cb = db.one("SELECT batch_id FROM confirmations WHERE waybill_no=? ORDER BY rowid DESC LIMIT 1", (row["waybill_no"],))
            db.x("INSERT INTO notices(user_id, report_id, module, title, body, words, created_at) VALUES(?,?,?,?,?,?,?)",
                 (row["operator"], None, "doc", f"运输系统核对有出入 · {row['plate']} {row['waybill_no']}",
                  json.dumps({"items": [{"change": "核对有出入", "title": f"{C_uname(uid)}：{body.get('note', '')}"}],
                              "link": "app.html?intent=doc" + (f"&batch={cb['batch_id']}" if cb else "")
                                      + f"&ask={row['plate']}那趟运输系统核对说有出入"}, ensure_ascii=False),
                  "", db.now()))
        return 200, r, None
    if path == "/api/tms/bills" and method == "GET":
        res = recon_real.compute()
        pend = recon_real.pending_file(res["run_id"]) if res else None
        live = [b for b in tms_sim.bills(res["run_id"])] if res else []
        u = writes.user(uid)
        if "承运商" in u["role"]:
            return 200, {"bills": [b for b in tms_sim.bills() if u["org"] in b["carrier"]], "pending": None}, None
        return 200, {"bills": tms_sim.bills(), "pending": dict(pend, run_id=res["run_id"]) if pend and not [
            b for b in live if b["status"] != "已驳回" and b["import_file"] == pend["path"]] else None}, None
    if path == "/api/tms/bills/import" and method == "POST":
        writes.require(uid, "recon.export")
        res = recon_real.compute()
        pend = recon_real.pending_file(res["run_id"]) if res else None
        if not pend:
            raise writes.Denied("还没有可导入的对账数据文件，请先在星港物流 Agent 里完成对账复核并生成导入文件")
        try:
            no = tms_sim.import_bill_data(res["run_id"], pend["period"], pend["carrier"], pend["project"], pend["rows"],
                                          pend["tons"], pend["incl"], pend["path"], uid)
        except ValueError as e:
            raise writes.Denied(str(e))
        db.audit(uid, "tms.bill", no, "", {"step": "导入对账数据", "file": Path(pend["path"]).name})
        return 200, {"bill_no": no}, None
    m = re.fullmatch(r"/api/tms/bills/([\w-]+)/(生成账单|发送|确认|驳回)", unquote(path))
    if m and method == "POST":
        step = m.group(2)
        u = writes.user(uid)
        if step in ("确认", "驳回"):
            bill = db.one("SELECT carrier FROM tms_bills WHERE bill_no=?", (m.group(1),)) or {"carrier": ""}
            if "承运商" not in u["role"] or u["org"] not in bill["carrier"]:
                raise writes.Denied(f"这张账单要由{bill['carrier'] or '对应承运商'}的账号确认；请切换到该承运商的账号")
        else:
            writes.require(uid, "recon.export")
        try:
            b = tms_sim.bill_step(m.group(1), step, uid, body.get("opinion", ""))
        except ValueError as e:
            raise writes.Denied(str(e))
        db.audit(uid, "tms.bill", m.group(1), "", {"step": step, "opinion": body.get("opinion", "")})
        return 200, b, None
    # —— 三个会议场景示意（v0.37 · US-P0-37）：车货快抢 / 司机确认 / 群巡检 ——
    if path == "/api/scenes/overview" and method == "GET":
        return 200, scenes.overview(uid), None
    if path == "/api/scenes/draft" and method == "POST":
        return 200, scenes.create_scene_draft(uid, body.get("kind", ""), body), None
    if path == "/api/scenes/confirm" and method == "POST":
        did = body.get("draft_id", "")
        if not did:
            raise writes.Denied("缺少草稿号")
        d = writes.get_draft(did)
        r = writes.confirm(did, uid, body.get("note", ""))
        return 200, dict(r, draft_id=did, kind=d["kind"], kind_text=scenes.KIND_TEXT.get(d["kind"], d["kind"])), None
    if path == "/api/scenes/cancel" and method == "POST":
        if not body.get("draft_id"):
            raise writes.Denied("缺少草稿号")
        writes.cancel(body["draft_id"], uid)
        return 200, {"ok": True}, None
    if path == "/api/scenes/driver/grab" and method == "POST":
        return 200, scenes.driver_grab(body), None
    if path == "/api/scenes/driver/reply" and method == "POST":
        return 200, scenes.driver_reply(body), None
    if path == "/api/scenes/patrol/extract" and method == "POST":
        return 200, scenes.patrol_extract(uid), None
    if path == "/api/admin/reset" and method == "POST":
        writes.require(uid, "rule.view")
        db.audit(uid, "admin.reset")
        db.reset_all()
        seed.seed(force=True)
        seed.seed_board()
        return 200, {"ok": True}, None
    return 404, {"error": "接口不存在"}, None


def obs_route(method: str, path: str, qs: dict, body: dict, uid: Optional[str]) -> tuple[int, Any, Optional[str]]:
    """观测平台接口（DD-POC-59）：独立的 obs_uid 登录，只认 obs.* 权限。"""
    if path == "/api/obs/users":
        return 200, [_user_view(u["id"]) for u in db.q("SELECT id, perms FROM users") if "obs.view" in u["perms"].split()], None
    if path == "/api/obs/login" and method == "POST":
        u = writes.user(body["uid"])
        if "obs.view" not in u["perms"]:
            raise writes.Denied("这个岗位没有观测平台权限")
        db.audit(u["id"], "obs.login", u["id"])
        return 200, _user_view(u["id"]), u["id"]
    if not uid:
        raise writes.Denied("请先用开发评测或系统管理员身份进入观测平台")
    run = lambda: writes.require(uid, "obs.run")  # noqa: E731
    agent = (qs.get("agent") or ["entry"])[0]
    if agent not in obs.AK:
        raise writes.Denied("没有这个评测对象")
    if path == "/api/obs/me":
        return 200, _user_view(uid), None
    if path == "/api/obs/overview":
        return 200, obs.overview(agent), None
    if path == "/api/obs/coverage":
        return 200, obs.coverage(), None
    if path == "/api/obs/findings":
        return 200, {"rows": obs.findings(agent), "agent": obs.AK[agent], "proposals": obs.proposals(agent)}, None
    if path == "/api/obs/turns":
        return 200, obs.turns_view(agent, (qs.get("f") or [""])[0]), None
    m = re.fullmatch(r"/api/obs/turns/(\d+)", path)
    if m:
        return 200, obs.turn_detail(int(m.group(1))), None
    if path == "/api/obs/mark" and method == "POST":
        run()
        return 200, obs.mark(uid, int(body["turn_id"]), body.get("cause", ""), body.get("expect", "")), None
    if path == "/api/obs/unmark" and method == "POST":
        run()
        return 200, obs.unmark(uid, int(body["turn_id"])), None
    if path == "/api/obs/runs" and method == "GET":
        return 200, obs.runs(), None
    m = re.fullmatch(r"/api/obs/runs/([\w-]+)", path)
    if m:
        return 200, obs.run_detail(m.group(1)), None
    if path == "/api/obs/run" and method == "POST":
        run()
        return 200, obs.start_run(uid, body.get("kind", "regress")), None
    if path == "/api/obs/propose" and method == "POST":
        run()
        return 200, obs.propose(uid, body["fkey"]), None
    m = re.fullmatch(r"/api/obs/proposals/([\w-]+)/decide", path)
    if m and method == "POST":
        return 200, obs.decide(uid, m.group(1), bool(body.get("ok")), body.get("opinion", "")), None
    if path == "/api/obs/jobs":
        return 200, scheduler.status(), None
    return 404, {"error": "not found"}, None


class Handler(BaseHTTPRequestHandler):
    server_version = "XinggangPOC/0.16"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code: int, data: Any, ctype: str = "application/json; charset=utf-8", set_uid: Optional[str] = None,
              cookie: str = "poc_uid"):
        raw = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        if set_uid:
            self.send_header("Set-Cookie", f"{cookie}={set_uid}; Path=/; SameSite=Lax")
        self.end_headers()
        self.wfile.write(raw)

    def _handle(self, method: str):
        u = urlparse(self.path)
        if not u.path.startswith("/api/"):
            return self._static(u.path)
        if u.path.startswith("/api/img/"):
            return self._image(u.path)
        body = {}
        if method == "POST":
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}") if n else {}
        obs_side = u.path.startswith("/api/obs/")
        uid = _obs_uid(self) if obs_side else _uid(self)
        try:
            if obs_side:
                code, data, set_uid = obs_route(method, u.path, parse_qs(u.query), body, uid)
                return self._send(code, data, set_uid=set_uid, cookie="obs_uid")
            code, data, set_uid = route(method, u.path, parse_qs(u.query), body, uid)
            self._send(code, data, set_uid=set_uid)
        except writes.Denied as e:
            self._send(403, {"error": str(e)})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            db.audit(uid or "obs", "server.error", u.path, body.get("task_id", "") if isinstance(body, dict) else "", {"error": str(e)})
            self._send(500, {"error": "处理出错，已记录。可以重试。"})

    def _image(self, path: str):
        parts = unquote(path).split("/")
        uid = _uid(self)
        if len(parts) != 5 or "doc.view" not in writes.user(uid)["perms"]:
            return self._send(403, b"forbidden", "text/plain")
        f = intake.image_path(parts[3], parts[4])
        if not f:
            return self._send(404, b"not found", "text/plain")
        self._send(200, f.read_bytes(), mimetypes.guess_type(str(f))[0] or "image/png")

    def _static(self, path: str):
        if path in ("", "/"):
            path = "/index.html"
        f = (WEB / path.lstrip("/")).resolve()
        if not str(f).startswith(str(WEB.resolve())) or not f.is_file():
            return self._send(404, b"not found", "text/plain")
        ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript",):
            ctype += "; charset=utf-8"
        self._send(200, f.read_bytes(), ctype)

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")


def serve(host: str = "127.0.0.1", port: int = 8790) -> None:
    db.conn()
    seed.seed()
    seed.seed_integration()
    httpd = ThreadingHTTPServer((host, port), Handler)
    print(f"星港物流平台 POC 已启动：http://{host}:{port}/")
    httpd.serve_forever()
