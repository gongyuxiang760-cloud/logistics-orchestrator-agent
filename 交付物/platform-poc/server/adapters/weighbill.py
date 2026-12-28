"""磅单版式解析（POC-29 · DD-POC-28/29）：识别文字块 → 拆单 → 取字段 → 多联投票 → 字段原始分。

只做确定性解析，不用大模型；数字全部来自识别文字。认不准的字段给低分，交给规则层与人工复核。
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any, Optional

PROV = "京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂甘桂临晋蒙陕吉闽贵粤青藏川宁琼"
PLATE_RE = re.compile(r"([" + PROV + r"])\s*([A-Z])\s*([A-Z0-9]{5,6})")
PLATE_LOOSE = re.compile(r"(\S)([A-Z])([0-9][A-Z0-9]{4,5})")

# 磅房版式（DD-POC-29）：发单单位 → 装货单 / 卸货单。项目配置，接新磅房时加一行。
TEMPLATES = [
    {"id": "nanhaiwan", "title": re.compile(r"南海湾港|海港市码头"), "kind": "装货单", "site": "南海湾港海港市码头", "style": "kv"},
    {"id": "jinxin", "title": re.compile(r"田东锦鑫"), "kind": "卸货单", "site": "华南田东锦鑫化工", "style": "grid"},
    {"id": "hetai", "title": re.compile(r"(和泰|和秦|隆安).*过磅单|过磅单.*(和泰|和秦)"), "kind": "卸货单", "site": "华南隆安和泰新材料", "style": "table",
     "order": ["gross", "tare", "deduct", "net"]},
    {"id": "santian", "title": re.compile(r"三田碳素.*过磅单|百矿.*过磅单"), "kind": "装货单", "site": "田东百矿三田碳素（回程装货）", "style": "grid"},
]
LABELS = {
    "gross": re.compile(r"[毛乇]\s*[重菌量置聖蛋]"),
    "tare": re.compile(r"皮\s*[重量置]"),
    "net": re.compile(r"[净淨]\s*[重量置里]"),
}
DT_RE = re.compile(r"(20\d{2})\s*[-/.:年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})\s*日?\s*(\d{1,2})\s*[:：]\s*(\d{2})(?:\s*[:：]\s*(\d{2}))?")
DATE8 = re.compile(r"(20\d{2})(\d{2})(\d{2})")
NO_RES = [re.compile(r"流水号[：:]\s*(\d{6,})"), re.compile(r"\b(XYBD\d{8,})"), re.compile(r"\b(XS\d{8,})"),
          re.compile(r"\b(X20\d{9,})"), re.compile(r"磅单号[：:]?\s*([A-Z0-9]{6,})")]
PRINT_RE = re.compile(r"第\s*(\d+)\s*次打印")


def raw_score(conf: float, fixed: bool = False) -> float:
    """识别置信度 → 字段原始分（初值，待承运商 50–100 张脱敏单标定）。"""
    s = 0.82 + (max(0.3, min(1.0, conf)) - 0.3) / 0.7 * 0.16
    if fixed:
        s -= 0.12
    return round(max(0.0, min(0.99, s)), 2)


def _num(text: str) -> Optional[tuple[float, bool]]:
    t = text.strip().replace("，", ".").replace(",", ".").replace(" ", "")
    t = re.sub(r"(吨|T|t|kg|KG|\||】|）|\))+$", "", t)
    t = re.sub(r"[（(].*$", "", t)
    orig = t
    t = re.sub(r"^[S$s§]", "5", t)
    t = t.replace("O", "0").replace("o", "0").replace("Q", "0").replace("l", "1").replace("I", "1")
    if not re.fullmatch(r"\d{1,3}\.\d{1,3}|\d{4,5}|\d{1,3}", t):
        return None
    if float(t) > 100000:
        return None
    return float(t), t != orig


def _kg(v: float) -> int:
    return int(round(v)) if v >= 1000 else int(round(v * 1000))


def _cy(o: dict) -> float:
    return o["y"] + o["h"] / 2


def _is_anchor(o: dict) -> Optional[dict]:
    t = o["text"]
    if "单位" in t or "：" in t or ":" in t:
        return None
    for tp in TEMPLATES:
        if tp["title"].search(t):
            return tp
    return None


def segment(lines: list[dict]) -> list[dict]:
    """一张图里有几张单（左右并排 / 上下多联）先拆开。"""
    anchors = []
    for o in lines:
        tp = _is_anchor(o)
        if tp and not any(abs(a["o"]["x"] - o["x"]) < 0.25 and abs(a["o"]["y"] - o["y"]) < 0.06 for a in anchors):
            anchors.append({"o": o, "tp": tp})
    if not anchors:
        return [{"tp": None, "lines": lines, "box": [0, 0, 1, 1]}]
    xs = sorted(a["o"]["x"] for a in anchors)
    if len(anchors) >= 2 and xs[-1] - xs[0] > 0.3:
        anchors.sort(key=lambda a: a["o"]["x"])
        cuts = [0.0] + [a["o"]["x"] - 0.03 for a in anchors[1:]] + [1.01]
        segs = []
        for i, a in enumerate(anchors):
            ls = [o for o in lines if cuts[i] <= o["x"] < cuts[i + 1]]
            segs.append({"tp": a["tp"], "lines": ls, "box": [cuts[i], 0, cuts[i + 1] - cuts[i], 1]})
        return segs
    anchors.sort(key=lambda a: a["o"]["y"])
    cuts = [0.0] + [a["o"]["y"] - 0.02 for a in anchors[1:]] + [1.01]
    segs = []
    for i, a in enumerate(anchors):
        ls = [o for o in lines if cuts[i] <= _cy(o) < cuts[i + 1]]
        segs.append({"tp": a["tp"], "lines": ls, "box": [0, cuts[i], 1, cuts[i + 1] - cuts[i]]})
    return segs


def _box(o: dict) -> list[float]:
    return [round(o["x"], 4), round(o["y"], 4), round(o["w"], 4), round(o["h"], 4)]


def _field(val: Any, conf: float, fixed: bool, o: Optional[dict], how: str) -> dict:
    return {"v": val, "s": raw_score(conf, fixed), "box": _box(o) if o else None, "how": how, "text": o["text"] if o else ""}


def _weights(seg: dict) -> dict:
    lines, tp = seg["lines"], seg["tp"]
    out: dict[str, dict] = {}
    # 1 同一块里「标签：值」
    for o in lines:
        for k, rx in LABELS.items():
            if k in out or "时间" in o["text"]:
                continue
            m = re.search(rx.pattern + r"\s*[：:]\s*(\S+)", o["text"])
            if m:
                n = _num(m.group(1))
                if n:
                    out[k] = _field(_kg(n[0]), o["conf"], n[1], o, "标签同行")
    # 2 标签在左、值在右（同一行）
    for o in lines:
        for k, rx in LABELS.items():
            if k in out or "时间" in o["text"] or not rx.search(o["text"]) or len(o["text"]) > 8:
                continue
            right = [v for v in lines if v is not o and v["x"] > o["x"] + o["w"] - 0.01 and abs(_cy(v) - _cy(o)) < 0.02 and _num(v["text"])]
            if right:
                v = min(right, key=lambda v: v["x"])
                n = _num(v["text"])
                out[k] = _field(_kg(n[0]), v["conf"], n[1], v, "标签右侧")
    if tp and tp.get("style") == "table" and len(out) < 3:
        # 3 表格版式：一行数字按列序（毛、皮、扣、净）
        rows: dict[int, list] = {}
        for o in lines:
            n = _num(o["text"])
            if n and (n[0] < 200 or n[0] >= 1000):
                rows.setdefault(round(_cy(o) / 0.02), []).append((o, n))
        best = max(rows.values(), key=len, default=[])
        best = [x for x in sorted(best, key=lambda x: x[0]["x"]) if x[1][0] > 0 or "." in x[0]["text"]]
        if len(best) >= 2:
            picks = {"gross": best[0], "net": best[-1]} if len(best) == 2 else {"gross": best[0], "tare": best[1], "net": best[-1]}
            for k, (o, n) in picks.items():
                if k not in out:
                    out[k] = _field(_kg(n[0]), o["conf"], n[1], o, "按表格列序")
    if len(out) < 3:
        # 4 标签没识别出来：在数字里找「毛 − 皮 = 净」
        nums = [(o, _num(o["text"])) for o in lines]
        nums = [(o, n) for o, n in nums if n and n[0] >= 5 and (n[0] < 200 or 1000 <= n[0] < 200000)]
        found = None
        for og, ng in nums:
            for ot, nt in nums:
                for on, nn in nums:
                    if len({id(og), id(ot), id(on)}) < 3:
                        continue
                    g, t, n = _kg(ng[0]), _kg(nt[0]), _kg(nn[0])
                    if g > t > 0 and n > 0 and abs(g - t - n) <= 20:
                        found = found or ((og, ng), (ot, nt), (on, nn))
        if found:
            for k, (o, n) in zip(("gross", "tare", "net"), found):
                if k not in out:
                    f = _field(_kg(n[0]), o["conf"], n[1], o, "毛−皮=净反推")
                    f["s"] = round(max(0, f["s"] - 0.05), 2)
                    out[k] = f
    return out


def _plate(seg: dict) -> Optional[dict]:
    best = None
    for o in seg["lines"]:
        t = o["text"].replace(" ", "")
        m = PLATE_RE.search(t)
        if m:
            pv = m.group(1) + m.group(2) + m.group(3)
            if pv.startswith("桂"):
                pv = "临" + pv[1:]
            f = _field(pv, o["conf"], False, o, "车牌")
            if not best or f["s"] > best["s"]:
                best = f
    if best:
        return best
    for o in seg["lines"]:
        m = PLATE_LOOSE.fullmatch(o["text"].replace(" ", ""))
        if m and m.group(1) not in PROV:
            pv = m.group(1) + m.group(2) + m.group(3)
            if pv.startswith("桂"):
                pv = "临" + pv[1:]
            f = _field(pv, o["conf"], True, o, f"车牌首字识别为「{m.group(1)}」，不是省份简称")
            f["s"] = 0.85
            f["bad_prov"] = True
            return f
    return None


def _row_label(seg: dict, o: dict) -> str:
    left = [v for v in seg["lines"] if v is not o and v["x"] < o["x"] and abs(_cy(v) - _cy(o)) < 0.02]
    return "".join(v["text"] for v in sorted(left, key=lambda v: v["x"]))


def _times(seg: dict) -> tuple[Optional[dict], list[str]]:
    found = []
    printed = None
    day = None
    for o in seg["lines"]:
        t = o["text"]
        for m in DT_RE.finditer(t):
            y, mo, d, hh, mm, ss = m.groups()
            v = f"{y}-{int(mo):02d}-{int(d):02d} {int(hh):02d}:{mm}:{ss or '00'}"
            if "打印" in t or "打印" in _row_label(seg, o):
                printed = (v, o)
            else:
                found.append((v, o))
        m8 = re.fullmatch(r"(20\d{2})(\d{2})(\d{2})", t.strip())
        if m8 and 1 <= int(m8.group(2)) <= 12 and 1 <= int(m8.group(3)) <= 31:
            day = day or (f"{m8.group(1)}-{m8.group(2)}-{m8.group(3)}", o)
    if not found and not day:
        for o in seg["lines"]:
            m8 = DATE8.search(o["text"])
            if m8 and 1 <= int(m8.group(2)) <= 12 and 1 <= int(m8.group(3)) <= 31:
                day = (f"{m8.group(1)}-{m8.group(2)}-{m8.group(3)}", o)
                break
    if not found and day:
        hms = []
        for o in seg["lines"]:
            dg = re.sub(r"\D", "", o["text"])
            if len(dg) == 6 and int(dg[:2]) < 24 and int(dg[2:4]) < 60 and int(dg[4:]) < 60 and not o["text"].startswith("20"):
                hms.append((1 if re.search(r"[:：\-]", o["text"]) else 0, f"{dg[:2]}:{dg[2:4]}:{dg[4:]}", o))
        if hms:
            sep, v, o = max(hms, key=lambda x: (x[0], x[1]))
            f = _field(f"{day[0]} {v}", min(o["conf"], day[1]["conf"]), True, o, "日期取自日期格，时间取识别出的最晚时刻")
            if not sep:
                f["s"] = round(max(0, f["s"] - 0.1), 2)
            return f, [day[0]]
        return _field(f"{day[0]} 00:00:00", day[1]["conf"], True, day[1], "只识别到日期"), [day[0]]
    if found:
        v, o = max(found, key=lambda x: x[0])
        return _field(v, o["conf"], False, o, "取单上最晚的称重时间（不含打印时间）"), [x[0] for x in found]
    if printed:
        return _field(printed[0], printed[1]["conf"], True, printed[1], "只识别到打印时间"), []
    return None, []


def _no(seg: dict) -> Optional[dict]:
    best = None
    for o in seg["lines"]:
        for rx in NO_RES:
            m = rx.search(o["text"].replace(" ", ""))
            if m:
                f = _field(m.group(1), o["conf"], False, o, "单号")
                if not best or f["s"] > best["s"]:
                    best = f
    return best


def parse_segment(seg: dict) -> dict:
    tp = seg["tp"]
    w = _weights(seg)
    at, all_times = _times(seg)
    pc = 0
    for o in seg["lines"]:
        m = PRINT_RE.search(o["text"])
        if m:
            pc = max(0, int(m.group(1)) - 1)
    return {"template": tp["id"] if tp else None, "site": tp["site"] if tp else "未登记的磅房",
            "kind": tp["kind"] if tp else None, "fields": {"plate": _plate(seg), "gross": w.get("gross"), "tare": w.get("tare"),
                                                          "net": w.get("net"), "at": at, "no": _no(seg)},
            "print_count": pc, "box": seg["box"], "times": sorted(set(all_times))}


def _vote(docs: list[dict]) -> dict:
    """同一页多联（同一版式、上下排列）互相印证：多数一致取多数，分数不低于 0.96。"""
    base = dict(docs[0])
    fields = {}
    notes = []
    for k in ("plate", "gross", "tare", "net", "at", "no"):
        vals = [d["fields"][k] for d in docs if d["fields"].get(k)]
        if not vals:
            fields[k] = None
            continue
        key = (lambda f: f["v"][1:]) if k == "plate" else (lambda f: f["v"])
        cnt = Counter(key(f) for f in vals)
        top, n = cnt.most_common(1)[0]
        pool = [f for f in vals if key(f) == top] if n >= 2 else vals
        pick = max(pool, key=lambda f: f["s"])
        pick = dict(pick)
        if n >= 2:
            pick["s"] = max(pick["s"], 0.96) if not pick.get("bad_prov") else pick["s"]
            pick["how"] += f"；{len(docs)} 联中 {n} 联读数一致"
        elif len(vals) > 1:
            pick["s"] = min(pick["s"], 0.85)
            pick["how"] += f"；{len(docs)} 联读数不一致（{'、'.join(str(key(f)) for f in vals)}）"
            notes.append(k)
        fields[k] = pick
    base["fields"] = fields
    base["copies"] = len(docs)
    base["disagree"] = notes
    return base


def parse(lines: list[dict]) -> list[dict]:
    segs = segment(lines)
    docs = [parse_segment(s) for s in segs]
    if len(docs) >= 2 and len({d["template"] for d in docs}) == 1 and docs[0]["template"]:
        tops = sorted(s["box"][1] for s in segs)
        if all(b - a > 0.15 for a, b in zip(tops, tops[1:])) and segs[0]["box"][2] > 0.9:
            return [_vote(docs)]
    for d in docs:
        d["copies"] = 1
        d["disagree"] = []
    return docs
