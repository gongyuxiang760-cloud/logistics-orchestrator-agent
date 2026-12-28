"""运输系统适配层 · 模拟实现。

接口按运输系统真实动作命名（读运输中运单、上传回单回填毛皮净、按订单多车指派、读应付明细、车辆信息回写）。
接真运输系统时只换本文件实现，子模块与规则层不动。
"""
from __future__ import annotations

import json
from typing import Any

from .. import db

LABEL = "模拟运输系统（本机数据库，接口与运输系统动作同形；未连接真实运输系统）"


def transit_waybills(carrier: str, day: str) -> list[dict]:
    return db.q("SELECT * FROM tms_waybills WHERE carrier=? AND substr(start_at,1,10)=? AND status IN ('运输中','已回单')",
                (carrier, day))


def receipts_for(waybills: list[str]) -> dict[str, dict]:
    if not waybills:
        return {}
    marks = ",".join("?" * len(waybills))
    return {r["waybill_no"]: r for r in db.q(f"SELECT * FROM tms_receipts WHERE waybill_no IN ({marks})", tuple(waybills))}


def returned(waybill_no: str) -> bool:
    """运输系统里这一运单最近一次核对是「有出入」：退回智能体，允许改完再写回同一行。"""
    d = db.one("SELECT id FROM tms_weigh_details WHERE waybill_no=? ORDER BY id DESC LIMIT 1", (waybill_no,))
    if not d:
        return False
    c = db.one("SELECT result FROM tms_checks WHERE detail_id=? ORDER BY id DESC LIMIT 1", (d["id"],))
    return bool(c and c["result"] == "有出入")


def write_receipt(waybill_no: str, gross: int, tare: int, net: int, load_net: int, weigh_no: str,
                  images: list[str], user: str, draft_id: str) -> None:
    """上传回单附件并回填毛皮净（TMS-K14/K17、DOC-025）。被退回的运单改回单记录，不另开一行。"""
    if db.one("SELECT 1 AS x FROM tms_receipts WHERE waybill_no=?", (waybill_no,)):
        if not returned(waybill_no):
            raise ValueError(f"运单 {waybill_no} 已回过单，不重复写入")
        db.x("UPDATE tms_receipts SET gross_kg=?, tare_kg=?, net_kg=?, load_net_kg=?, weigh_no=?, images=?,"
             " written_by=?, written_at=?, draft_id=? WHERE waybill_no=?",
             (gross, tare, net, load_net, weigh_no, json.dumps(images), user, db.now(), draft_id, waybill_no))
        return
    db.x("INSERT INTO tms_receipts(waybill_no, gross_kg, tare_kg, net_kg, load_net_kg, weigh_no, images, written_by,"
         " written_at, draft_id) VALUES(?,?,?,?,?,?,?,?,?,?)",
         (waybill_no, gross, tare, net, load_net, weigh_no, json.dumps(images), user, db.now(), draft_id))
    db.x("UPDATE tms_waybills SET status='已回单' WHERE waybill_no=?", (waybill_no,))


def orders(carrier: str) -> list[dict]:
    rows = db.q("SELECT * FROM tms_orders WHERE carrier=? ORDER BY issued_at", (carrier,))
    for r in rows:
        r["remain_t"] = round(r["total_t"] - r["assigned_t"], 2)
    return rows


def assign(order_no: str, trucks: list[dict], user: str, day: str) -> list[str]:
    """按订单多车一次指派，生成运输中运单（TMS-K16）。"""
    order = db.one("SELECT * FROM tms_orders WHERE order_no=?", (order_no,))
    need = sum(t["cap_t"] for t in trucks)
    if order["total_t"] - order["assigned_t"] < need - 1e-6:
        raise ValueError(f"订单 {order_no} 余量不足，需星港物流追加订单")
    made = []
    for t in trucks:
        n = db.one("SELECT COUNT(*) AS n FROM tms_waybills WHERE waybill_no LIKE ?", (f"Y{day.replace('-', '')}%",))["n"]
        no = f"Y{day.replace('-', '')}{n + 1:03d}"
        db.x("INSERT INTO tms_waybills VALUES(?,?,?,?,?,?,?,?,?,?,?)",
             (no, order_no, t["plate"], t["driver"], t["carrier"], "运输中", db.now()[:16], None, None, user, db.now()))
        made.append(no)
    db.x("UPDATE tms_orders SET assigned_t = assigned_t + ? WHERE order_no=?", (need, order_no))
    return made


# —— 车货匹配（US-P0-24）：按订单项目名里的目的地词认线路 ——

def _like_any(words: tuple) -> tuple[str, tuple]:
    return "(" + " OR ".join("o.project LIKE ?" for _ in words) + ")", tuple(f"%{w}%" for w in words)


def lane_waybills(dest_words: tuple, d0: str, d1: str) -> list[dict]:
    cond, args = _like_any(dest_words)
    return db.q("SELECT w.*, o.cargo, o.project FROM tms_waybills w JOIN tms_orders o ON o.order_no=w.order_no"
                f" WHERE {cond} AND substr(w.start_at,1,10) BETWEEN ? AND ?", args + (d0, d1))


def cargo_waybills(cargo: str, d0: str, d1: str) -> list[dict]:
    return db.q("SELECT w.*, o.cargo FROM tms_waybills w JOIN tms_orders o ON o.order_no=w.order_no"
                " WHERE o.cargo=? AND substr(w.start_at,1,10) BETWEEN ? AND ?", (cargo, d0, d1))


def open_orders(dest_words: tuple, day: str) -> list[dict]:
    cond, args = _like_any(dest_words)
    rows = db.q(f"SELECT o.* FROM tms_orders o WHERE {cond} AND o.total_t > o.assigned_t AND o.due_to >= ?"
                " AND o.order_no NOT IN (SELECT order_no FROM tms_delegations) ORDER BY o.issued_at", args + (day,))
    for r in rows:
        r["remain_t"] = round(r["total_t"] - r["assigned_t"], 2)
    return rows


def create_delegation(order_no: str, project: str, cargo: str, tons: float, due_from: str, due_to: str, carrier: str,
                      lane: str, unit_price: float, user: str, draft_id: str, ap_id: str) -> bool:
    """按委派建一张运输系统订单（已派 0）+ 委派记录。订单号已存在则不重复建，返回 False。"""
    if db.one("SELECT 1 AS x FROM tms_orders WHERE order_no=?", (order_no,)):
        return False
    db.x("INSERT INTO tms_orders VALUES(?,?,?,?,?,?,?,?,?)",
         (order_no, project, cargo, db.now()[:16], tons, 0, due_from, due_to, carrier))
    db.x("INSERT INTO tms_delegations VALUES(?,?,?,?,?,?,?)",
         (order_no, draft_id, ap_id, lane, unit_price, user, db.now()))
    return True


def read_delegation(order_no: str) -> dict:
    return db.one("SELECT o.*, d.unit_price, d.lane, d.draft_id, d.ap_id FROM tms_orders o JOIN tms_delegations d"
                  " ON d.order_no=o.order_no WHERE o.order_no=?", (order_no,))


def orders_view(limit: int = 60) -> list[dict]:
    rows = db.q("SELECT o.*, d.unit_price, d.draft_id, d.ap_id, d.created_by AS delegated_by FROM tms_orders o"
                " LEFT JOIN tms_delegations d ON d.order_no=o.order_no ORDER BY o.issued_at DESC LIMIT ?", (limit,))
    for r in rows:
        r["remain_t"] = round(r["total_t"] - r["assigned_t"], 2)
    return rows


def payables(waybills: list[str]) -> dict[str, dict]:
    if not waybills:
        return {}
    marks = ",".join("?" * len(waybills))
    return {r["waybill_no"]: r for r in db.q(f"SELECT * FROM tms_payables WHERE waybill_no IN ({marks})", tuple(waybills))}


def sync_vehicle(plate: str, fields: dict[str, Any], user: str, ap_id: str) -> None:
    db.x("INSERT INTO tms_vehicle_sync(plate, fields, written_by, written_at, ap_id) VALUES(?,?,?,?,?)",
         (plate, json.dumps(fields, ensure_ascii=False), user, db.now(), ap_id))


def stats() -> dict:
    return {
        "运单": db.one("SELECT COUNT(*) AS n FROM tms_waybills")["n"],
        "回单写入": db.one("SELECT COUNT(*) AS n FROM tms_receipts")["n"],
        "磅单信息明细": db.one("SELECT COUNT(*) AS n FROM tms_weigh_details")["n"],
        "车辆回写": db.one("SELECT COUNT(*) AS n FROM tms_vehicle_sync")["n"],
        "委派订单": db.one("SELECT COUNT(*) AS n FROM tms_delegations")["n"],
        "应付账单": db.one("SELECT COUNT(*) AS n FROM tms_bills")["n"],
    }


# —— 真流程（US-P0-19）：按运输系统页面「磅单信息明细」「财务对账-应付账单」的字段与动作 ——

def transit_waybills_between(carrier: str, d0: str, d1: str) -> list[dict]:
    return db.q("SELECT * FROM tms_waybills WHERE carrier=? AND substr(start_at,1,10) BETWEEN ? AND ?"
                " AND status IN ('运输中','已回单')", (carrier, d0, d1))


WEIGH_COLS = ["运单编号", "过磅位置", "地磅编号", "磅单号", "车牌号", "磅单照片", "皮重（吨）", "皮重时间",
              "毛重（吨）", "毛重时间", "净重量（吨）", "操作人", "操作时间", "数据来源"]


def write_weigh_detail(row: dict, user: str, draft_id: str) -> int:
    """回单上传时写入「磅单信息明细」一行（运输系统每次回单只记一组毛皮净）。
    这一行被核对为「有出入」后退回，再写回时改原来那一行，不新增一行。"""
    old = db.one("SELECT id FROM tms_weigh_details WHERE waybill_no=? ORDER BY id DESC LIMIT 1", (row["waybill_no"],))
    if old and returned(row["waybill_no"]):
        db.x("UPDATE tms_weigh_details SET site=?, scale_no=?, weigh_no=?, plate=?, photos=?, tare_t=?, tare_at=?,"
             " gross_t=?, gross_at=?, net_t=?, operator=?, op_at=?, draft_id=? WHERE id=?",
             (row.get("site"), row.get("scale_no"), row["weigh_no"], row["plate"],
              json.dumps(row.get("photos") or [], ensure_ascii=False), row["tare_t"], row.get("tare_at"),
              row["gross_t"], row.get("gross_at"), row["net_t"], user, db.now(), draft_id, old["id"]))
        db.x("INSERT INTO tms_checks(detail_id, waybill_no, result, note, by_user, at) VALUES(?,?,?,?,?,?)",
             (old["id"], row["waybill_no"], "待再核对", "改完已重新写入，请再核对", user, db.now()))
        return old["id"]
    return db.x("INSERT INTO tms_weigh_details(waybill_no, site, scale_no, weigh_no, plate, photos, tare_t, tare_at,"
                " gross_t, gross_at, net_t, operator, op_at, source, draft_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (row["waybill_no"], row.get("site"), row.get("scale_no"), row["weigh_no"], row["plate"],
                 json.dumps(row.get("photos") or [], ensure_ascii=False), row["tare_t"], row.get("tare_at"),
                 row["gross_t"], row.get("gross_at"), row["net_t"], user, db.now(), "磅单录入智能体（回单员确认后写入）",
                 draft_id))


def read_weigh_detail(detail_id: int) -> dict:
    r = db.one("SELECT * FROM tms_weigh_details WHERE id=?", (detail_id,))
    if r:
        r["photos"] = json.loads(r["photos"] or "[]")
    return r


def weigh_details(limit: int = 200) -> list[dict]:
    rows = db.q("SELECT d.*, w.status AS wb_status FROM tms_weigh_details d LEFT JOIN tms_waybills w"
                " ON w.waybill_no=d.waybill_no ORDER BY d.id DESC LIMIT ?", (limit,))
    for r in rows:
        r["photos"] = json.loads(r["photos"] or "[]")
        c = db.one("SELECT * FROM tms_checks WHERE detail_id=? ORDER BY id DESC LIMIT 1", (r["id"],))
        r["check"] = c
    return rows


def check_detail(detail_id: int, result: str, note: str, user: str) -> dict:
    """人在运输系统里核对智能体写入的一行：核对无误 / 有出入（须写明）。"""
    r = read_weigh_detail(detail_id)
    if not r:
        raise ValueError("这一行不存在")
    if result not in ("核对无误", "有出入"):
        raise ValueError("核对结果只能是「核对无误」或「有出入」")
    if result == "有出入" and not note.strip():
        raise ValueError("有出入须写明哪一项不对")
    if r["operator"] == user:
        raise ValueError("写入人不能自己核对，须换人")
    db.x("INSERT INTO tms_checks(detail_id, waybill_no, result, note, by_user, at) VALUES(?,?,?,?,?,?)",
         (detail_id, r["waybill_no"], result, note, user, db.now()))
    return {"detail_id": detail_id, "result": result}


BILL_FLOW = {"生成账单": ("待发送", "待生成"), "发送": ("待对方确认", "待发送"),
             "确认": ("已确认", "待对方确认"), "驳回": ("已驳回", "待对方确认")}


def import_bill_data(run_id: str, period: str, carrier: str, project: str, rows: int, tons: float, amount: float,
                     path: str, user: str) -> str:
    """运营在「财务对账-应付账单」点「导入对账数据」：读智能体生成的导入文件。"""
    old = db.one("SELECT bill_no, status FROM tms_bills WHERE run_id=? AND status NOT IN ('已驳回')", (run_id,))
    if old:
        raise ValueError(f"本期已导入（{old['bill_no']}，{old['status']}），不重复导入")
    n = db.one("SELECT COUNT(*) AS n FROM tms_bills")["n"] + 1
    no = f"YF{db.now()[:10].replace('-', '')}{n:03d}"
    db.x("INSERT INTO tms_bills(bill_no, run_id, period, carrier, project, rows, tons, amount, import_file, status,"
         " imported_by, imported_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
         (no, run_id, period, carrier, project, rows, tons, amount, path, "待生成", user, db.now()))
    return no


def bill_step(bill_no: str, step: str, user: str, opinion: str = "") -> dict:
    b = db.one("SELECT * FROM tms_bills WHERE bill_no=?", (bill_no,))
    if not b:
        raise ValueError("账单不存在")
    to, need = BILL_FLOW[step]
    if b["status"] != need:
        raise ValueError(f"账单现在是「{b['status']}」，不能「{step}」")
    if step == "驳回" and not opinion.strip():
        raise ValueError("驳回须写明原因")
    col = {"生成账单": ("generated_by", "generated_at"), "发送": ("sent_by", "sent_at"),
           "确认": ("decided_by", "decided_at"), "驳回": ("decided_by", "decided_at")}[step]
    db.x(f"UPDATE tms_bills SET status=?, {col[0]}=?, {col[1]}=?, opinion=COALESCE(NULLIF(?, ''), opinion) WHERE bill_no=?",
         (to, user, db.now(), opinion, bill_no))
    return db.one("SELECT * FROM tms_bills WHERE bill_no=?", (bill_no,))


def bills(run_id: str = None) -> list[dict]:
    if run_id:
        return db.q("SELECT * FROM tms_bills WHERE run_id=? ORDER BY imported_at DESC", (run_id,))
    return db.q("SELECT * FROM tms_bills ORDER BY imported_at DESC")
