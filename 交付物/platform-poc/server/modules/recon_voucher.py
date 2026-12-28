"""对账电子凭证与业财一体化（v0.27 · A05 RECON-017–023）。

每个进入本期结算的对账行绑定至少一份有效电子凭证：
- 司机确认记录（POC 为模拟接口，待接真 TMS / 小程序司机端）
- 上传附件（确认截图 / 签收回执等）
- 线下微信群截图须人工确认后转为电子凭证（来源标「微信群截图转凭证」）
待转 / 缺失凭证阻断复核锁定与生成运输系统导入文件；导出的导入文件附「电子凭证清单」。
POC 里司机确认记录、附件与群截图分布由 scope + 发货编号确定性生成（模拟数据，不是真实确认）。
"""
from __future__ import annotations

import hashlib
from typing import Optional

from .. import db, writes
from . import common as C

STATUS_OK = "已生效"
STATUS_PENDING = "待转凭证"
STATUS_MISSING = "缺失"
STATUS_VOID = "已作废"


def _voucher_id(row_key: str) -> str:
    return "EV-" + hashlib.sha1(row_key.encode("utf-8")).hexdigest()[:8].upper()


def _fp(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def _log(voucher_id: str, scope: str, action: str, detail: str, uid: str) -> None:
    db.x("INSERT INTO voucher_log(voucher_id, scope, action, detail, by_user, at) VALUES(?,?,?,?,?,?)",
         (voucher_id, scope, action, detail, uid, db.now()))


def ensure(res: dict) -> list[dict]:
    """幂等：为本期对账每个结算行初始化电子凭证台账（模拟来源）。"""
    scope = res["run_id"]
    have = {r["row_key"] for r in db.q("SELECT row_key FROM recon_vouchers WHERE scope=?", (scope,))}
    now = db.now()
    for ln in res["lines"]:
        key = ln["ship_no"]
        if key in have:
            continue
        h = int(hashlib.sha1(f"{scope}:{key}".encode("utf-8")).hexdigest(), 16)
        vid = _voucher_id(key)
        if h % 13 == 0:
            source, status, att, note = "—", STATUS_MISSING, "", "系统内没有司机确认记录，也没有上传附件（模拟台账）"
            fp, by, at = "", None, None
        elif h % 9 == 0:
            source, status, att, note = "微信群截图", STATUS_PENDING, f"微信群截图_{key[-4:]}.png", "线下微信群确认截图，待人工确认转为电子凭证（模拟台账）"
            fp, by, at = _fp(f"{scope}:{key}:wechat"), None, None
        elif h % 4 == 0:
            source, status, att, note = "附件上传", STATUS_OK, f"确认附件_{key[-4:]}.pdf", "模拟：已上传签收回执 / 确认附件"
            fp, by, at = _fp(f"{scope}:{key}:attachment"), "system", now
        else:
            source, status, att, note = "司机确认记录", STATUS_OK, f"司机端确认记录_{key}", "模拟：司机小程序确认记录自动抓取（待接真接口）"
            fp, by, at = _fp(f"{scope}:{key}:driver"), "system", now
        db.x("INSERT OR IGNORE INTO recon_vouchers(scope,row_key,voucher_id,plate,ship_no,source,status,attachment,fingerprint,note,created_by,created_at,confirmed_by,confirmed_at)"
             " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
             (scope, key, vid, ln["plate"], key, source, status, att, fp, note, by, at, by, at))
        if status == STATUS_OK and by == "system":
            _log(vid, scope, "自动抓取" if source == "司机确认记录" else "附件入库",
                 f"{source} 命中，自动生效（模拟接口 / 待接真系统）", "system")
    return rows(scope)


def rows(scope: str) -> list[dict]:
    return db.q("SELECT * FROM recon_vouchers WHERE scope=? ORDER BY row_key", (scope,))


def stats(res: dict, required_keys: Optional[set] = None) -> dict:
    """覆盖统计：默认按本期全部对账行；传 required_keys 时只统计进入本期结算的行（剔除退补证行）。"""
    all_rows = ensure(res)
    keys = set(required_keys) if required_keys is not None else {ln["ship_no"] for ln in res["lines"]}
    rs = [r for r in all_rows if r["row_key"] in keys]
    active = sum(1 for r in rs if r["status"] == STATUS_OK)
    pending = sum(1 for r in rs if r["status"] == STATUS_PENDING)
    missing = sum(1 for r in rs if r["status"] == STATUS_MISSING)
    void = sum(1 for r in rs if r["status"] == STATUS_VOID)
    total = len(rs)
    return {"scope": res["run_id"], "total": total, "active": active, "pending": pending, "missing": missing,
            "void": void, "ready": total > 0 and active == total, "rows": rs}


def ready_text(vs: dict) -> str:
    if vs["ready"]:
        return f"电子凭证 {vs['active']}/{vs['total']} 行已全部生效"
    return (f"电子凭证 {vs['active']}/{vs['total']} 行已生效，待转 {vs['pending']} 行、缺失 {vs['missing']} 行"
            + (f"、已作废 {vs['void']} 行" if vs["void"] else ""))


def ready(res: dict, required_keys: Optional[set] = None) -> dict:
    vs = stats(res, required_keys)
    if not vs["ready"]:
        raise writes.Denied(f"{ready_text(vs)}：存在待转 / 缺失电子凭证，补齐后才能复核锁定或生成运输系统导入文件")
    return vs


def _res() -> dict:
    from . import recon_real
    res = recon_real.compute()
    if not res:
        raise writes.Denied("没有找到对账表，请先把承运商对账表和台账发进对话")
    return res


def _required(res: dict) -> set:
    from . import recon_real
    return {x["ship_no"] for x in recon_real._final(res) if not x["excluded"]}


def act_vouchers(ctx: dict, params: dict) -> dict:
    res = _res()
    if res["lock"]:
        pass
    req = _required(res)
    vs = stats(res, req)
    C.step(ctx, "核对电子凭证", ready_text(vs) + "；凭证来源为模拟司机确认记录 / 附件 / 微信群截图（待接真系统）")
    blocks: list[dict] = [
        {"type": "kv", "title": "电子凭证覆盖（每笔结算须绑定有效凭证）", "items": [
            ["本期结算行", f"{vs['total']} 行"],
            ["已生效", f"{vs['active']} 行（司机确认记录 / 附件上传 / 群截图转凭证）"],
            ["待转凭证（线下微信群截图）", f"{vs['pending']} 行"],
            ["缺失凭证", f"{vs['missing']} 行"],
            ["已作废", f"{vs['void']} 行"],
            ["边界", "凭证来源为模拟司机确认记录 / 附件 / 群截图（待接真 TMS 司机端 / 企业微信）；锁定与导出前必须补齐"]]},
    ]
    todo = [r for r in vs["rows"] if r["status"] != STATUS_OK]
    if todo:
        tbl = []
        for r in todo:
            acts = []
            if r["status"] == STATUS_PENDING:
                acts.append({"label": "转为电子凭证", "act": {"name": "recon.voucher_convert", "params": {"key": r["row_key"]}}})
            else:
                acts.append({"label": "补登记凭证", "act": {"name": "recon.voucher_form", "params": {"key": r["row_key"]}}})
            tbl.append({"凭证号": r["voucher_id"], "发货编号": r["ship_no"], "车牌": r["plate"],
                        "来源": r["source"], "状态": r["status"], "附件 / 说明": f"{r['attachment'] or '—'}；{r['note'] or ''}",
                        "_tone": "bad" if r["status"] == STATUS_MISSING else "warn", "_acts": acts})
        blocks.append({"type": "table", "title": f"电子凭证待处理（{len(todo)} 行；逐行转凭证 / 补登记后才能锁定）",
                       "columns": ["凭证号", "发货编号", "车牌", "来源", "状态", "附件 / 说明"], "rows": tbl, "max_rows": 12})
    else:
        blocks.append({"type": "note", "tone": "ok", "text": "本期结算行电子凭证已全部生效；可继续复核锁定与导出。"})
    full = [{"凭证号": r["voucher_id"], "发货编号": r["ship_no"], "车牌": r["plate"], "来源": r["source"],
             "状态": r["status"], "附件 / 说明": f"{r['attachment'] or '—'}；{r['note'] or ''}",
             "确认人 / 时间": f"{C.uname(r['confirmed_by'])} {r['confirmed_at'] or ''}" if r["confirmed_by"] else "—"} for r in vs["rows"]]
    blocks.append({"type": "table", "title": f"电子凭证台账（{len(full)} 行；审计可追溯）",
                   "columns": ["凭证号", "发货编号", "车牌", "来源", "状态", "附件 / 说明", "确认人 / 时间"],
                   "rows": full, "max_rows": 15})
    blocks.append({"type": "note", "text": "电子凭证规则：每行结算须绑定至少一份有效凭证；司机确认记录自动抓取（模拟接口），附件上传按指纹判重；"
                                          "线下微信群截图须人工确认转电子凭证；凭证作废保留原记录与理由；审计只追加。"})
    return {"expand": blocks}


def act_voucher_sync(ctx: dict, params: dict) -> dict:
    writes.require(ctx["user"], "recon.review")
    res = _res()
    req = _required(res)
    vs = stats(res, req)
    db.audit(ctx["user"], "recon.voucher.sync", res["run_id"], ctx.get("task_id", ""),
             {"active": vs["active"], "total": vs["total"], "pending": vs["pending"], "missing": vs["missing"]})
    return {"expand": [{"type": "note", "tone": "warn" if not vs["ready"] else "ok",
                        "text": f"已读取司机端确认记录（模拟接口，待接真 TMS / 小程序司机端）：本轮命中并生效 {vs['active']} 行；"
                                f"{ready_text(vs)}。Mock 接口不会伪造新的确认记录；待转 / 缺失行请继续转凭证或补登记。"}]}


def _voucher(scope: str, key: str) -> Optional[dict]:
    return db.one("SELECT * FROM recon_vouchers WHERE scope=? AND row_key=?", (scope, key))


def act_voucher_convert(ctx: dict, params: dict) -> dict:
    writes.require(ctx["user"], "recon.review")
    res = _res()
    if res["lock"]:
        raise writes.Denied("本期已复核锁定，不能再改凭证")
    req = _required(res)
    key = (params.get("key") or "").strip()
    candidates = [r for r in stats(res, req)["rows"] if r["status"] == STATUS_PENDING and (not key or r["row_key"] == key)]
    if not candidates:
        raise writes.Denied("没有待转凭证可转换")
    keys = [r["row_key"] for r in candidates]
    a = C.draft_action(ctx, "recon.voucher", "本岗确认", {"run_id": res["run_id"], "action": "convert", "keys": keys},
                       label="转为电子凭证", title="微信群截图转电子凭证",
                       question="将线下微信群确认截图转为系统内电子凭证，绑定本期结算行；确认后记录操作人、时间与截图指纹，未转前不算有效凭证。",
                       rows=[["待转行数", f"{len(keys)} 行"], ["发货编号", "、".join(keys[:6]) + (" 等" if len(keys) > 6 else "")],
                             ["来源标注", "转后记为「微信群截图转凭证」"], ["指纹", "按行号 + 群截图生成，保留原截图索引"]],
                       ok_label="确认转为电子凭证")
    return {"ask": C.ask_from_action(a)}


def act_voucher_form(ctx: dict, params: dict) -> dict:
    writes.require(ctx["user"], "recon.review")
    res = _res()
    key = params["key"]
    v = _voucher(res["run_id"], key)
    if not v:
        raise writes.Denied("这行没有凭证记录，请刷新")
    if v["status"] == STATUS_OK:
        raise writes.Denied("这行已有生效电子凭证")
    return {"expand": [
        {"type": "note", "tone": "warn", "text": f"{key}（{v['plate']}）当前凭证状态：{v['status']}。补登记须填附件 / 凭证索引与说明；重复附件按指纹拦截。"},
        {"type": "form", "title": f"补登记电子凭证：{key}", "params": {"key": key},
         "fields": [{"key": "attachment", "label": "附件 / 凭证索引", "value": "", "placeholder": "例：微信群确认截图_20261220.png / 签收回执.pdf"},
                    {"key": "note", "label": "说明（必填）", "value": "", "placeholder": "写明确认人、确认时间与依据"}],
         "submit": {"label": "保存并生成凭证", "act": "recon.voucher_upload"}}]}


def act_voucher_upload(ctx: dict, params: dict) -> dict:
    writes.require(ctx["user"], "recon.review")
    res = _res()
    if res["lock"]:
        raise writes.Denied("本期已复核锁定，不能再改凭证")
    key = params["key"]
    vals = params.get("values") or params
    attachment = (vals.get("attachment") or "").strip()
    note = (vals.get("note") or "").strip()
    if not attachment or not note:
        raise writes.Denied("补登记凭证须填写附件 / 凭证索引与说明")
    v = _voucher(res["run_id"], key)
    if not v:
        raise writes.Denied("这行没有凭证记录，请刷新")
    if v["status"] == STATUS_OK:
        raise writes.Denied("这行已有生效电子凭证")
    fp = _fp(f"{res['run_id']}:{attachment.strip()}")
    dup = db.one("SELECT * FROM recon_vouchers WHERE scope=? AND fingerprint=? AND row_key<>? AND status IN (?,?)",
                 (res["run_id"], fp, key, STATUS_OK, STATUS_PENDING))
    if dup:
        raise writes.Denied(f"附件指纹与 {dup['ship_no']} 重复，不能重复作为两笔结算的凭证")
    a = C.draft_action(ctx, "recon.voucher", "本岗确认",
                       {"run_id": res["run_id"], "action": "upload", "key": key, "attachment": attachment,
                        "note": note, "fingerprint": fp},
                       label="补登记凭证", title="补登记电子凭证",
                       question="确认后写入电子凭证台账并记录操作人、时间与附件指纹；原始记录保留可追溯。",
                       rows=[["发货编号", key], ["车牌", v["plate"]], ["附件 / 凭证索引", attachment], ["说明", note],
                             ["指纹", fp]], ok_label="确认补登记")
    return {"ask": C.ask_from_action(a)}


def act_voucher_void_form(ctx: dict, params: dict) -> dict:
    writes.require(ctx["user"], "recon.review")
    res = _res()
    v = _voucher(res["run_id"], params["key"])
    if not v or v["status"] != STATUS_OK:
        raise writes.Denied("只有已生效的电子凭证可以作废")
    return {"expand": [
        {"type": "note", "tone": "warn", "text": f"作废 {v['voucher_id']}（{v['ship_no']}）须填写理由；原记录保留可追溯，作废后本期凭证不齐，锁定 / 导出会被阻断。"},
        {"type": "form", "title": f"作废电子凭证：{v['voucher_id']}", "params": {"key": v["row_key"]},
         "fields": [{"key": "reason", "label": "作废理由（必填）", "value": "", "placeholder": "例：对应错趟，已重新补登记正确凭证"}],
         "submit": {"label": "保存作废申请", "act": "recon.voucher_void_draft"}}]}


def act_voucher_void_draft(ctx: dict, params: dict) -> dict:
    writes.require(ctx["user"], "recon.review")
    res = _res()
    if res["lock"]:
        raise writes.Denied("本期已复核锁定，不能作废凭证")
    key = params["key"]
    vals = params.get("values") or params
    reason = (vals.get("reason") or "").strip()
    if not reason:
        raise writes.Denied("作废电子凭证须填写理由")
    v = _voucher(res["run_id"], key)
    if not v or v["status"] != STATUS_OK:
        raise writes.Denied("只有已生效的电子凭证可以作废")
    a = C.draft_action(ctx, "recon.voucher", "本岗确认",
                       {"run_id": res["run_id"], "action": "void", "key": key, "reason": reason},
                       label="作废凭证", title="作废电子凭证",
                       question="作废后原凭证保留可追溯，理由与操作人记入日志；本期凭证将不齐，需重新补登记后才能锁定 / 导出。",
                       rows=[["凭证号", v["voucher_id"]], ["发货编号", v["ship_no"]], ["作废理由", reason]], ok_label="确认作废")
    return {"ask": C.ask_from_action(a)}


ACTS = {
    "recon.vouchers": act_vouchers,
    "recon.voucher_sync": act_voucher_sync,
    "recon.voucher_convert": act_voucher_convert,
    "recon.voucher_form": act_voucher_form,
    "recon.voucher_upload": act_voucher_upload,
    "recon.voucher_void_form": act_voucher_void_form,
    "recon.voucher_void_draft": act_voucher_void_draft,
    "recon.voucher_void": act_voucher_void_draft,
}


@writes.register("recon.voucher")
def exec_voucher(snap: dict, uid: str, ctx: dict) -> dict:
    from . import recon_real
    res = recon_real.compute()
    if not res:
        raise writes.Denied("没有找到对账表")
    if res["run_id"] != snap.get("run_id"):
        raise writes.Denied("对账表已换，请重新对账")
    if res["lock"]:
        raise writes.Denied("本期已复核锁定，不能再改凭证")
    scope = snap["run_id"]
    action = snap["action"]
    now = db.now()
    if action == "convert":
        keys = snap["keys"]
        n = 0
        for k in keys:
            v = _voucher(scope, k)
            if not v or v["status"] != STATUS_PENDING:
                continue
            fp = _fp(f"{scope}:{k}:wechat-converted")
            db.x("UPDATE recon_vouchers SET status=?, source=?, confirmed_by=?, confirmed_at=?, fingerprint=?, note=? WHERE scope=? AND row_key=?",
                 (STATUS_OK, "微信群截图转凭证", uid, now, fp,
                  (v["note"] or "") + "；已人工确认转为电子凭证", scope, k))
            _log(v["voucher_id"], scope, "转凭证", f"微信群截图转为电子凭证：{v['attachment'] or ''}（确认人 {C.uname(uid)}）", uid)
            db.audit(uid, "recon.voucher.convert", v["voucher_id"], ctx.get("task_id", ""),
                     {"scope": scope, "ship_no": k, "attachment": v["attachment"], "fingerprint": fp})
            n += 1
        return {"summary": f"已将 {n} 条微信群截图转为电子凭证（来源标「微信群截图转凭证」，操作人与时间已记录）", "module": "recon"}
    if action == "upload":
        key = snap["key"]
        v = _voucher(scope, key)
        if not v:
            raise writes.Denied("这行没有凭证记录")
        if v["status"] == STATUS_OK:
            raise writes.Denied("这行已有生效电子凭证")
        dup = db.one("SELECT voucher_id, row_key FROM recon_vouchers WHERE scope=? AND fingerprint=? AND row_key<>? AND status<>? LIMIT 1",
                     (scope, snap["fingerprint"], key, STATUS_VOID))
        if dup:
            raise writes.Denied(f"这个附件指纹已被凭证 {dup['voucher_id']}（{dup['row_key']}）使用，不能重复补登记")
        db.x("UPDATE recon_vouchers SET status=?, source=?, attachment=?, fingerprint=?, note=?, confirmed_by=?, confirmed_at=? WHERE scope=? AND row_key=?",
             (STATUS_OK, "附件上传", snap["attachment"], snap["fingerprint"], snap["note"], uid, now, scope, key))
        _log(v["voucher_id"], scope, "补登记", f"补登记电子凭证：{snap['attachment']}；说明：{snap['note']}；指纹 {snap['fingerprint']}", uid)
        db.audit(uid, "recon.voucher.upload", v["voucher_id"], ctx.get("task_id", ""),
                 {"scope": scope, "ship_no": key, "attachment": snap["attachment"], "note": snap["note"],
                  "fingerprint": snap["fingerprint"]})
        return {"summary": f"已为 {key} 补登记电子凭证（附件：{snap['attachment']}；操作人、时间与附件指纹已留痕）", "module": "recon"}
    if action == "void":
        key = snap["key"]
        v = _voucher(scope, key)
        if not v or v["status"] != STATUS_OK:
            raise writes.Denied("只有已生效的电子凭证可以作废")
        db.x("UPDATE recon_vouchers SET status=?, note=? WHERE scope=? AND row_key=?",
             (STATUS_VOID, (v["note"] or "") + f"；已作废：{snap['reason']}（{C.uname(uid)}）", scope, key))
        _log(v["voucher_id"], scope, "作废", f"作废理由：{snap['reason']}；原凭证：{v['source']} / {v['attachment'] or '—'}", uid)
        db.audit(uid, "recon.voucher.void", v["voucher_id"], ctx.get("task_id", ""),
                 {"scope": scope, "ship_no": key, "reason": snap["reason"], "original": v["source"]})
        return {"summary": f"{v['voucher_id']}（{key}）已作废，原记录保留可追溯；本期凭证不齐，需补登记后才能锁定 / 导出", "module": "recon"}
    raise writes.Denied("未知的凭证操作")


def voucher_ledger(scope: str) -> list[dict]:
    """给审计 / 导出用：凭证台账（含作废记录与确认人、时间）。"""
    return db.q("SELECT * FROM recon_vouchers WHERE scope=? ORDER BY row_key", (scope,))


def voucher_logs(scope: str) -> list[dict]:
    return db.q("SELECT * FROM voucher_log WHERE scope=? ORDER BY id", (scope,))
