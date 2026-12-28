"""写操作层：草稿 → 本岗确认 / 申请 + 审批 / 仅留痕 → 执行器 → 适配层（SRS V2.5 PLAT-003/006、DOC-007）。

确认前零写入；跳过不写；审批单绑定草稿指纹，草稿改动则作废；申请人与审批人不得为同一人。
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Callable

from . import db

EXECUTORS: dict[str, Callable[[dict, str, dict], dict]] = {}
KIND_PERM = {
    "doc.batch_confirm": "doc.confirm", "doc.trip_confirm": "doc.confirm", "doc.rephoto": "doc.confirm", "doc.fix": "doc.confirm",
    "doc.sample": "doc.sample", "dispatch.assign": "dispatch.confirm", "recon.review": "recon.review",
    "recon.export": "recon.export", "recon.lock": "recon.review", "recon.bill_file": "recon.export", "vehicle.save": "vehicle.edit", "vehicle.writeback": "vehicle.writeback.apply",
    "lead.follow": "lead.edit", "lead.reject": "lead.edit", "lead.scope": "lead.edit", "lead.source": "lead.edit",
    "lead.focus": "lead.edit",
    "match.delegate": "match.apply",
    "recon.voucher": "recon.review", "maint.record": "vehicle.edit", "maint.walkaround": "vehicle.edit",
    "scene.spot": "match", "scene.grab": "match", "scene.wechat": "recon.review",
    "scene.patrol_warn": "vehicle.edit", "scene.patrol_confirm": "vehicle.edit",
}
APPROVER = {"vehicle.writeback": ("approval.vehicle_writeback", "车队负责人"),
            "match.delegate": ("approval.match_delegate", "运营负责人")}


class Denied(Exception):
    """权限或职责分离不满足：对用户显示业务话。"""


def register(kind: str):
    def deco(fn):
        EXECUTORS[kind] = fn
        return fn
    return deco


def user(uid: str) -> dict:
    u = db.one("SELECT * FROM users WHERE id=?", (uid,))
    if not u:
        raise Denied("账号不存在")
    u["perms"] = set(u["perms"].split())
    return u


def require(uid: str, perm: str) -> dict:
    u = user(uid)
    if perm not in u["perms"]:
        raise Denied(f"{u['role']}没有这个操作的权限，可在个人中心切换到对应岗位")
    return u


def fingerprint(snapshot: dict) -> str:
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def create_draft(task_id: str, turn_id: Any, kind: str, level: str, snapshot: dict, uid: str) -> dict:
    require(uid, KIND_PERM[kind])
    did = db.next_id("DR")
    fp = fingerprint(snapshot)
    db.x("INSERT INTO drafts VALUES(?,?,?,?,?,?,?,?,?,?,?)",
         (did, task_id, turn_id, kind, level, json.dumps(snapshot, ensure_ascii=False, default=str), fp,
          "待确认", uid, db.now(), db.now()))
    db.audit(uid, "draft.create", did, task_id, {"kind": kind, "level": level, "fingerprint": fp[:12]})
    return {"draft_id": did, "fingerprint": fp, "level": level, "kind": kind}


def get_draft(did: str) -> dict:
    d = db.one("SELECT * FROM drafts WHERE draft_id=?", (did,))
    if not d:
        raise Denied("草稿不存在")
    d["snapshot"] = json.loads(d["snapshot"])
    return d


def _execute(d: dict, uid: str, ctx: dict) -> dict:
    if fingerprint(d["snapshot"]) != d["fingerprint"]:
        raise Denied("草稿内容与提交时不一致，已停止写入")
    try:
        result = EXECUTORS[d["kind"]](d["snapshot"], uid, dict(ctx, draft_id=d["draft_id"], task_id=d["task_id"]))
    except Denied:
        raise
    except Exception as e:
        db.x("UPDATE drafts SET status='执行失败', updated_at=? WHERE draft_id=?", (db.now(), d["draft_id"]))
        db.audit(uid, "write.fail", d["draft_id"], d["task_id"], {"error": str(e)})
        raise Denied(f"写入没有成功：{e}。草稿已保留，可重试")
    db.x("UPDATE drafts SET status='已执行', updated_at=? WHERE draft_id=?", (db.now(), d["draft_id"]))
    db.audit(uid, "write.done", d["draft_id"], d["task_id"], {"kind": d["kind"], "result": result.get("summary")})
    return result


def confirm(did: str, uid: str, note: str = "") -> dict:
    d = get_draft(did)
    if d["status"] != "待确认":
        raise Denied(f"草稿状态是「{d['status']}」，不能再确认")
    if d["level"] == "申请 + 审批":
        raise Denied("这类写操作要提交审批，不能本岗直接确认")
    require(uid, KIND_PERM[d["kind"]])
    if d["level"] == "本岗确认" and d["created_by"] != uid:
        raise Denied("本岗确认须由发起人本人确认")
    db.audit(uid, "draft.confirm", did, d["task_id"], {"note": note})
    return _execute(d, uid, {"note": note})


def cancel(did: str, uid: str) -> None:
    d = get_draft(did)
    if d["status"] == "待确认":
        db.x("UPDATE drafts SET status='已取消', updated_at=? WHERE draft_id=?", (db.now(), did))
        db.audit(uid, "draft.cancel", did, d["task_id"], {})


def submit(did: str, uid: str) -> dict:
    d = get_draft(did)
    if d["level"] != "申请 + 审批":
        raise Denied("这类写操作不需要审批")
    if d["status"] != "待确认":
        raise Denied(f"草稿状态是「{d['status']}」，不能提交")
    require(uid, KIND_PERM[d["kind"]])
    perm, role = APPROVER[d["kind"]]
    ap = db.next_id("AP")
    db.x("INSERT INTO approvals VALUES(?,?,?,?,?,?,?,?,?,?,?)",
         (ap, did, d["fingerprint"], uid, role, None, "待审批", None, None, db.now(), None))
    db.x("UPDATE drafts SET status='审批中', updated_at=? WHERE draft_id=?", (db.now(), did))
    db.audit(uid, "approval.submit", ap, d["task_id"], {"draft": did, "approver_role": role})
    return {"ap_id": ap, "approver_role": role}


def void_for(predicate: Callable[[dict], bool], uid: str, reason: str) -> list[str]:
    """草稿被改动 → 绑定的待审批单作废（SRS 2.4.8 第 2 条）。"""
    voided = []
    for ap in db.q("SELECT a.ap_id, a.draft_id, d.snapshot, d.task_id FROM approvals a JOIN drafts d ON a.draft_id=d.draft_id"
                   " WHERE a.status='待审批'"):
        if predicate(json.loads(ap["snapshot"])):
            db.x("UPDATE approvals SET status='已作废', opinion=?, decided_at=? WHERE ap_id=?", (reason, db.now(), ap["ap_id"]))
            db.x("UPDATE drafts SET status='已作废', updated_at=? WHERE draft_id=?", (db.now(), ap["draft_id"]))
            db.audit(uid, "approval.void", ap["ap_id"], ap["task_id"], {"reason": reason})
            voided.append(ap["ap_id"])
    return voided


def decide(ap_id: str, uid: str, approve: bool, opinion: str) -> dict:
    ap = db.one("SELECT * FROM approvals WHERE ap_id=?", (ap_id,))
    if not ap:
        raise Denied("审批单不存在")
    if ap["status"] != "待审批":
        raise Denied(f"审批单状态是「{ap['status']}」，不能再处理")
    d = get_draft(ap["draft_id"])
    perm, _ = APPROVER[d["kind"]]
    u = require(uid, perm)
    if uid == ap["applicant"]:
        raise Denied("申请人与审批人不得为同一人")
    if not approve and not opinion.strip():
        raise Denied("驳回须填写意见")
    if d["fingerprint"] != ap["fingerprint"] or fingerprint(d["snapshot"]) != ap["fingerprint"]:
        db.x("UPDATE approvals SET status='已作废', opinion=?, decided_at=? WHERE ap_id=?",
             ("草稿已改动，须重提", db.now(), ap_id))
        db.audit(uid, "approval.void", ap_id, d["task_id"], {"reason": "指纹不一致"})
        raise Denied("审批期间草稿被改动，原审批单已作废，须重提")
    if not approve:
        db.x("UPDATE approvals SET status='已驳回', approver=?, opinion=?, decided_at=? WHERE ap_id=?",
             (uid, opinion, db.now(), ap_id))
        db.x("UPDATE drafts SET status='已驳回', updated_at=? WHERE draft_id=?", (db.now(), d["draft_id"]))
        db.audit(uid, "approval.reject", ap_id, d["task_id"], {"opinion": opinion})
        return {"status": "已驳回", "summary": f"已驳回：{opinion}"}
    db.x("UPDATE approvals SET status='已批准', approver=?, opinion=?, decided_at=? WHERE ap_id=?",
         (uid, opinion, db.now(), ap_id))
    db.audit(uid, "approval.approve", ap_id, d["task_id"], {"opinion": opinion})
    switch = db.kv_get("external_write_on", True)
    if not switch:
        db.x("UPDATE approvals SET status='待执行' WHERE ap_id=?", (ap_id,))
        return {"status": "待执行", "summary": "外部写入开关已关闭，批准后停在待执行"}
    try:
        result = _execute(d, uid, {"ap_id": ap_id, "applicant": ap["applicant"]})
    except Denied as e:
        db.x("UPDATE approvals SET status='执行失败', result=? WHERE ap_id=?", (str(e), ap_id))
        raise
    db.x("UPDATE approvals SET status='已完成', result=? WHERE ap_id=?", (result.get("summary"), ap_id))
    return dict(result, status="已完成")
