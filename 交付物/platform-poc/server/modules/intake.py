"""收单（US-P0-19 · POC-26/27/35）：两个入口收图 → 本机识别 → 版式解析 → 入批次。

入口一：微信群批量导出（回单员把群里的单据导出到「星港物流收件夹」，或在对话框里拖入 / 选图上传）。
入口二：运输系统小程序（司机在小程序上传回单，直接进智能体识别，并通知回单员）。
本模块只收单和识别，不写运输系统；写入走 doc 模块的确认卡。
"""
from __future__ import annotations

import base64
import json
import re
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from .. import db, seed, writes
from ..adapters import ocr, recognizer, tms_sim, weighbill as W

INBOX = db.ROOT / "data" / "inbox"
WECHAT_DIR = INBOX / "微信导出"
RECON_DIR = INBOX / "对账"
UPLOADS = db.ROOT / "data" / "uploads"
IMG_EXT = {".png", ".jpg", ".jpeg", ".heic", ".webp", ".bmp", ".tif", ".tiff"}
CHANNEL_WECHAT, CHANNEL_MINI, CHANNEL_CHAT = "微信群导出", "运输系统小程序", "对话框上传"


def inbox_files() -> list[Path]:
    WECHAT_DIR.mkdir(parents=True, exist_ok=True)
    return sorted(p for p in WECHAT_DIR.iterdir() if p.suffix.lower() in IMG_EXT and not p.name.startswith("."))


def _safe(name: str) -> str:
    name = Path(name).name
    return re.sub(r"[^\w.\-\u4e00-\u9fff]", "_", name)[:80] or "image.png"


def new_batch(channel: str, source: str, uid: str, carrier: str = seed.CARRIER) -> str:
    bid = db.next_id("RB")
    db.x("INSERT INTO intake_batches VALUES(?,?,?,?,?,?,?,?)", (bid, channel, source, carrier, uid, db.now(), 0, "收件中"))
    db.audit(uid, "intake.batch", bid, "", {"channel": channel, "source": source})
    return bid


def _doc_rows(bid: str, n0: int, parsed: list[dict], img_url: str, hint: Optional[str]) -> list[tuple]:
    rows = []
    for k, d in enumerate(parsed):
        if not d["kind"]:
            continue
        f = d["fields"]
        v = lambda key: f[key]["v"] if f.get(key) else None
        raw = {key: (f[key]["s"] if f.get(key) else 0.0) for key in recognizer.FIELDS}
        at = v("at")
        doc_id = f"{bid}-{n0 + len(rows) + 1:02d}"
        no = v("no") or doc_id
        fp = seed._fp(no, v("gross"), v("net")) if v("gross") is not None else seed._fp(no, doc_id)
        rows.append((doc_id, bid, img_url, hint or v("plate"), d["kind"], v("plate"), None, v("gross"), v("tare"),
                     v("net"), at[:16] if at else None, v("no"), d["print_count"], json.dumps(raw), fp, d))
    return rows


def ingest(bid: str, files: list[tuple[str, bytes]], uid: str, sender: str = "", plate: Optional[str] = None) -> dict:
    """files: [(文件名, 内容)]。逐张识别、拆单、入库；返回本次收到的张数与认出的单据数。"""
    folder = UPLOADS / bid
    folder.mkdir(parents=True, exist_ok=True)
    got, docs_n, unknown = 0, 0, []
    for name, data in files:
        n_files = db.one("SELECT COUNT(*) AS n FROM intake_files WHERE batch_id=?", (bid,))["n"]
        fname = f"{n_files + 1:02d}_{_safe(name)}"
        path = folder / fname
        path.write_bytes(data)
        lines = ocr.read(path)
        parsed = W.parse(lines)
        n0 = db.one("SELECT COUNT(*) AS n FROM recognized_docs WHERE batch_id=?", (bid,))["n"]
        rows = _doc_rows(bid, n0, parsed, f"/api/img/{bid}/{fname}", plate)
        for r in rows:
            d = r[-1]
            db.x("INSERT INTO recognized_docs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", r[:-1])
            db.x("INSERT INTO doc_meta VALUES(?,?,?)", (r[0], bid, json.dumps({
                "file": name, "image": r[2], "template": d["template"], "site": d["site"], "copies": d["copies"],
                "disagree": d["disagree"], "times": d.get("times", []), "box": d["box"],
                "fields": {k: ({kk: f[kk] for kk in ("v", "s", "how", "text", "box")} if f else None)
                           for k, f in d["fields"].items()}}, ensure_ascii=False)))
        if not rows:
            unknown.append(name)
        db.x("INSERT INTO intake_files(batch_id, name, path, sender, plate, docs, at) VALUES(?,?,?,?,?,?,?)",
             (bid, name, str(path), sender, plate, len(rows), db.now()))
        got += 1
        docs_n += len(rows)
    db.x("UPDATE intake_batches SET files=(SELECT COUNT(*) FROM intake_files WHERE batch_id=?) WHERE batch_id=?", (bid, bid))
    db.audit(uid, "intake.files", bid, "", {"files": got, "docs": docs_n, "unknown": unknown})
    return {"batch_id": bid, "files": got, "docs": docs_n, "unknown": unknown}


def import_inbox(uid: str) -> dict:
    files = inbox_files()
    if not files:
        raise writes.Denied(f"收件夹里没有图片。请把微信群导出的单据放进 {WECHAT_DIR}")
    bid = new_batch(CHANNEL_WECHAT, str(WECHAT_DIR), uid)
    out = ingest(bid, [(p.name, p.read_bytes()) for p in files], uid, sender="微信群导出")
    db.x("UPDATE intake_batches SET status='已识别' WHERE batch_id=?", (bid,))
    done = WECHAT_DIR / "已导入" / bid
    done.mkdir(parents=True, exist_ok=True)
    for p in files:
        p.rename(done / p.name)
    return out


def upload(uid: str, items: list[dict]) -> dict:
    """对话框上传：items=[{name, data(base64)}]。"""
    files = _decode(items)
    bid = new_batch(CHANNEL_CHAT, "对话框上传", uid)
    out = ingest(bid, files, uid, sender=writes.user(uid)["name"])
    db.x("UPDATE intake_batches SET status='已识别' WHERE batch_id=?", (bid,))
    return out


def _decode(items: list[dict]) -> list[tuple[str, bytes]]:
    files = []
    for it in items or []:
        data = it.get("data") or ""
        if "," in data[:80]:
            data = data.split(",", 1)[1]
        raw = base64.b64decode(data)
        if len(raw) > 15 * 1024 * 1024:
            raise writes.Denied(f"{it.get('name')} 超过 15 MB，请压缩后再传")
        if Path(it.get("name") or "x.png").suffix.lower() not in IMG_EXT:
            raise writes.Denied(f"{it.get('name')} 不是图片；单据请拍照或导出为图片")
        files.append((it.get("name") or "image.png", raw))
    if not files:
        raise writes.Denied("没有收到图片")
    return files


def miniapp(plate: str, items: list[dict]) -> dict:
    """司机小程序上传：当天同承运商的小程序批次续收；识别完通知该承运商回单员。"""
    v = db.one("SELECT * FROM vehicles WHERE plate=?", (plate,))
    if not v:
        raise writes.Denied("小程序里没有这辆车，请先在运输系统登记车辆")
    files = _decode(items)
    day = db.now()[:10]
    b = db.one("SELECT batch_id FROM intake_batches WHERE channel=? AND carrier=? AND substr(created_at,1,10)=?"
               " AND status='收件中' ORDER BY created_at DESC LIMIT 1", (CHANNEL_MINI, v["carrier"], day))
    actor = f"driver:{plate}"
    bid = b["batch_id"] if b else new_batch(CHANNEL_MINI, f"{v['carrier']} 司机小程序", actor, v["carrier"])
    out = ingest(bid, files, actor, sender=f"{plate} {v['driver']}", plate=plate)
    docs = db.q("SELECT kind, plate, net_kg, weigh_at FROM recognized_docs WHERE batch_id=? ORDER BY doc_id DESC LIMIT ?",
                (bid, max(1, out["docs"])))
    items_n = [{"change": "司机上传", "title": f"{plate} {v['driver']} 上传 {out['files']} 张图，认出 "
                + ("、".join(f"{d['kind']}（净重 {d['net_kg'] / 1000:.2f} 吨）" if d["net_kg"] else d["kind"] for d in docs)
                   if out["docs"] else "0 张单据（转人工看图）")}]
    for u in db.q("SELECT id FROM users WHERE org=? AND perms LIKE '%doc.confirm%'", (v["carrier"],)):
        db.x("INSERT INTO notices(user_id, report_id, module, title, body, words, created_at) VALUES(?,?,?,?,?,?,?)",
             (u["id"], None, "doc", f"小程序回单 · {plate} 上传了单据，待你审核",
              json.dumps({"items": items_n, "link": f"app.html?intent=doc&batch={bid}&ask=" + "看司机小程序上传的回单"},
                         ensure_ascii=False), "", db.now()))
    out["notified"] = [u["id"] for u in db.q("SELECT id FROM users WHERE org=? AND perms LIKE '%doc.confirm%'", (v["carrier"],))]
    return out


def driver_uploads(plate: str) -> list[dict]:
    rows = db.q("SELECT f.batch_id, f.name, f.docs, f.at FROM intake_files f WHERE f.plate=? ORDER BY f.id DESC LIMIT 20", (plate,))
    return rows


# —— 批次元信息（doc 模块按批次计算）——

def latest_batch() -> Optional[str]:
    r = db.one("SELECT batch_id FROM intake_batches ORDER BY created_at DESC, batch_id DESC LIMIT 1")
    return r["batch_id"] if r else None


def batches(limit: int = 8) -> list[dict]:
    return db.q("SELECT * FROM intake_batches ORDER BY created_at DESC, batch_id DESC LIMIT ?", (limit,))


def meta(bid: str) -> dict:
    if bid == seed.BATCH_ID:
        m, d = seed.BATCH_DATE[5:7].lstrip("0"), seed.BATCH_DATE[8:10].lstrip("0")
        return {"id": bid, "sample": True, "date": seed.BATCH_DATE, "run_at": seed.BATCH_RUN_AT, "carrier": seed.CARRIER,
                "title": f"{m}月{d}日回单（{seed.CARRIER} · {seed.PROJECT} · 规则回归样本）", "source": recognizer.LABEL,
                "channel": "规则回归样本"}
    b = db.one("SELECT * FROM intake_batches WHERE batch_id=?", (bid,))
    if not b:
        raise writes.Denied(f"找不到批次 {bid}")
    days = [r["d"] for r in db.q("SELECT substr(weigh_at,1,10) AS d FROM recognized_docs WHERE batch_id=? AND weigh_at IS NOT NULL", (bid,))]
    d1 = max(days) if days else db.now()[:10]
    d0 = min(days) if days else d1
    return {"id": bid, "sample": False, "date": d1, "d0": d0, "run_at": db.now()[:16], "carrier": b["carrier"],
            "title": f"{b['channel']}收单 {b['created_at'][5:16]}（{b['files']} 张图）", "channel": b["channel"],
            "source": ocr.LABEL, "files": b["files"], "created_by": b["created_by"]}


def waybills(m: dict) -> list[dict]:
    if m["sample"]:
        return tms_sim.transit_waybills(m["carrier"], m["date"])
    d0 = (datetime.strptime(m["d0"], "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
    return tms_sim.transit_waybills_between(m["carrier"], d0, m["date"])


def registered(bid: str) -> set:
    """R07：别的批次里同一张单（同指纹）已经写进运输系统。"""
    if bid == seed.BATCH_ID:
        return recognizer.registered_fingerprints(bid)
    nos = set()
    for c in db.q("SELECT weigh_nos FROM confirmations WHERE batch_id<>?", (bid,)):
        nos.update(json.loads(c["weigh_nos"]))
    if not nos:
        return set()
    marks = ",".join("?" * len(nos))
    return {r["fingerprint"] for r in db.q(f"SELECT fingerprint FROM recognized_docs WHERE batch_id<>? AND no IN ({marks})",
                                           (bid, *nos))}


def doc_meta(bid: str) -> dict[str, dict]:
    return {r["doc_id"]: json.loads(r["data"]) for r in db.q("SELECT * FROM doc_meta WHERE batch_id=?", (bid,))}


def files_of(bid: str) -> list[dict]:
    return db.q("SELECT * FROM intake_files WHERE batch_id=? ORDER BY id", (bid,))


def image_path(bid: str, name: str) -> Optional[Path]:
    p = (UPLOADS / bid / name).resolve()
    if not str(p).startswith(str(UPLOADS.resolve())) or not p.is_file():
        return None
    return p


def seed_inbox(src_dir: Path) -> int:
    """把甲方提供的单据照片放进「微信导出」收件夹（模拟回单员从微信群导出）。"""
    WECHAT_DIR.mkdir(parents=True, exist_ok=True)
    n = 0
    for p in sorted(src_dir.iterdir()):
        if p.suffix.lower() in IMG_EXT:
            shutil.copy2(p, WECHAT_DIR / p.name)
            n += 1
    return n
