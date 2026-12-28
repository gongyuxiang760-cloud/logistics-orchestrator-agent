"""识别适配层 · 样本实现。

读取已识别的单据字段与逐字段原始分。接真识别引擎时换成「上传图片 → 返回同结构字段与原始分」，
规则层（engine/rules.py）不动。

人工补录（POC-40）：看不清的格子由人填，补录值盖在识别结果上、原始分记 1.0；识别原值不改，可回看。
"""
from __future__ import annotations

import json
import re
from typing import Optional

from .. import db

LABEL = "识别结果样本（固定样本，字段与原始分按承运商单据格式构造；未接真实识别引擎）"
FIELDS = ("plate", "gross", "tare", "net", "at", "no")
FIELD_CN = {"plate": "车牌", "gross": "毛重", "tare": "皮重", "net": "净重", "at": "称重时间", "no": "单号"}
COLUMN = {"plate": "plate", "no": "no", "at": "weigh_at", "gross": "gross_kg", "tare": "tare_kg", "net": "net_kg"}


def fixes_of(batch_id: str) -> list[dict]:
    return db.q("SELECT * FROM doc_fixes WHERE batch_id=? ORDER BY id", (batch_id,))


def load_batch(batch_id: str) -> list[dict]:
    docs = db.q("SELECT * FROM recognized_docs WHERE batch_id=? ORDER BY doc_id", (batch_id,))
    fixes: dict[str, dict] = {}
    for f in fixes_of(batch_id):
        fixes.setdefault(f["doc_id"], {})[f["field"]] = f
    if not fixes:
        return docs
    names = {u["id"]: u["name"] for u in db.q("SELECT id, name FROM users")}
    for d in docs:
        fx = fixes.get(d["doc_id"])
        if not fx:
            continue
        raw = json.loads(d["raw"])
        d["fixed"] = {}
        for field, f in fx.items():
            d[COLUMN[field]] = json.loads(f["after"])
            raw[field] = 1.0
            d["fixed"][field] = f"人工补录（{names.get(f['by_user'], f['by_user'])} · {f['reason']}）"
        d["raw"] = json.dumps(raw)
    return docs


def parse_value(field: str, text: str, old_at: Optional[str], year: str):
    """把人填的字转成存储值：重量为千克整数，时间补成 年-月-日 时:分。看不懂返回 None。"""
    text = (text or "").strip()
    if not text:
        return None
    if field in ("gross", "tare", "net"):
        try:
            v = float(text)
        except ValueError:
            return None
        return int(round(v * 1000)) if 0 < v < 200 else None
    if field == "at":
        m = re.fullmatch(r"(?:(\d{4})-)?(\d{1,2})-(\d{1,2})\s+(\d{1,2}):(\d{2})", text)
        if not m:
            return None
        y = m.group(1) or (old_at or "")[:4] or year
        return f"{y}-{int(m.group(2)):02d}-{int(m.group(3)):02d} {int(m.group(4)):02d}:{m.group(5)}:00"
    if field == "plate":
        t = text.upper().replace(" ", "")
        return t if re.fullmatch(r"[\u4e00-\u9fa5][A-Z][A-Z0-9]{5,6}", t) else None
    return text[:40]


def registered_fingerprints(exclude_batch: str) -> set:
    """其他批次已登记的指纹（R07）。"""
    return {r["fingerprint"] for r in db.q("SELECT fingerprint FROM recognized_docs WHERE batch_id<>?", (exclude_batch,))}


def set_raw_score(doc_id: str, field: str, score: float, user: str) -> dict:
    """演练用：改某张单某字段的识别原始分，看结论是否随之变化。"""
    if field not in FIELDS:
        raise ValueError("字段只能是 " + "、".join(FIELDS))
    if not 0 <= score <= 1:
        raise ValueError("分数须在 0 到 1 之间")
    row = db.one("SELECT raw FROM recognized_docs WHERE doc_id=?", (doc_id,))
    if not row:
        raise ValueError(f"找不到单据 {doc_id}")
    raw = json.loads(row["raw"])
    before = raw.get(field)
    raw[field] = score
    db.x("UPDATE recognized_docs SET raw=? WHERE doc_id=?", (json.dumps(raw), doc_id))
    db.audit(user, "recognizer.set_score", doc_id, "", {"field": field, "from": before, "to": score})
    return {"doc_id": doc_id, "field": field, "from": before, "to": score}
