"""单据机审规则引擎（SRS V2.5 DOC-002/004/005/006/018/019/020/023）。

只做确定性计算：拆组配对、运单匹配、字段分交叉修正、记录分、规则命中、定档。
大模型不参与定档与重量计算。
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any, Optional

KEY_W = ("gross", "tare", "net")
TIER_OK, TIER_REVIEW, TIER_REPHOTO, TIER_BLOCK = "可确认", "需复核", "退回重拍", "拦截"
TIERS = (TIER_OK, TIER_REVIEW, TIER_REPHOTO, TIER_BLOCK)


def _t(s: Optional[str]) -> Optional[datetime]:
    return datetime.strptime(s[:16], "%Y-%m-%d %H:%M") if s else None


def plate_diff(a: Optional[str], b: Optional[str]) -> int:
    if not a or not b or len(a) != len(b):
        return 99
    return sum(1 for x, y in zip(a, b) if x != y)


def score_doc(doc: dict, wb_plate: Optional[str], cfg: dict) -> dict:
    """DOC-023 字段分：三数自洽取平均、不自洽取最低；车牌与运单一致不低于 0.95，差一位不高于 0.80。"""
    raw = json.loads(doc["raw"]) if isinstance(doc["raw"], str) else dict(doc["raw"])
    sc = dict(raw)
    why = {}
    g, t, n = doc["gross_kg"], doc["tare_kg"], doc["net_kg"]
    consistent = None not in (g, t, n) and abs(g - t - n) <= cfg["r01_kg"]
    vals = [raw[k] for k in KEY_W]
    if consistent:
        avg = round(sum(vals) / 3, 2)
        for k in KEY_W:
            sc[k] = avg
            why[k] = f"三数自洽，毛皮净取平均 {avg:.2f}"
    else:
        lo = min(vals)
        for k in KEY_W:
            sc[k] = lo
            why[k] = "三数缺失或不自洽，取三者最低" if None in (g, t, n) else "毛−皮≠净，取三者最低"
    d = plate_diff(doc["plate"], wb_plate)
    if doc["plate"] and wb_plate and d == 0:
        sc["plate"] = max(raw["plate"], 0.95)
        why["plate"] = "与运单车牌一致，不低于 0.95"
    elif d == 1:
        sc["plate"] = min(raw["plate"], 0.80)
        why["plate"] = "与运单车牌差一位，不高于 0.80"
    else:
        why["plate"] = "车牌未识别" if not doc["plate"] else "未与运单比对"
    for k, note in (doc.get("fixed") or {}).items():
        if k == "plate" and d == 1:
            why[k] = note + "；与运单车牌仍差一位"
            continue
        if k in KEY_W and not consistent and None not in (g, t, n):
            why[k] = note + "；毛−皮≠净"
            continue
        sc[k] = 1.0
        why[k] = note
    return {"sc": sc, "raw": raw, "why": why, "consistent": consistent}


def _doc_view(doc: Optional[dict], scored: Optional[dict]) -> Optional[dict]:
    if not doc:
        return None
    sc = scored["sc"]
    hide = lambda k, v: None if sc.get(k, 1) < 0.80 else v  # 红格不自动填值（DOC-023）
    return {
        "doc_id": doc["doc_id"], "image": doc["image"], "kind": doc["kind"], "no": doc["no"],
        "at": doc["weigh_at"][5:16] if doc["weigh_at"] else None,
        "plate": hide("plate", doc["plate"]),
        "gross": hide("gross", doc["gross_kg"]), "tare": hide("tare", doc["tare_kg"]), "net": hide("net", doc["net_kg"]),
        "sc": sc, "raw": scored["raw"], "why": scored["why"], "print_count": doc["print_count"],
        "fixed": sorted((doc.get("fixed") or {}).keys()),
    }


def group_key(doc: dict) -> str:
    raw = json.loads(doc["raw"])
    if doc["plate"] and raw.get("plate", 0) >= 0.80:
        return doc["plate"]
    return doc["hint_plate"]


def run_batch(docs: list[dict], waybills: list[dict], vehicles: dict[str, dict], registered: set,
              cfg: dict, confirm_line: float, run_at: str) -> dict[str, Any]:
    """返回 {trips: [...], merged: n, groups: n}。"""
    # 1 判重与合并：同编号且毛净一致的多图合并（DOC-002）；已登记指纹拦截（R07）
    seen: dict[str, dict] = {}
    merged = 0
    uniq = []
    for d in docs:
        if d["fingerprint"] in seen:
            seen[d["fingerprint"]].setdefault("images", [seen[d["fingerprint"]]["image"]]).append(d["image"])
            merged += 1
            continue
        d = dict(d)
        seen[d["fingerprint"]] = d
        uniq.append(d)

    # 2 拆组：车牌（不按日期切：夜里装、次日卸的真单要能配上）；车牌看不清时按上传人所属车辆
    groups: dict[Any, dict[str, list]] = {}
    for d in uniq:
        g = groups.setdefault(group_key(d), {"装货单": [], "卸货单": []})
        g[d["kind"]].append(d)

    trips = []
    run_t = _t(run_at)
    window_h = cfg.get("pair_window_h", 36)
    for plate, g in sorted(groups.items(), key=lambda kv: str(kv[0])):
        loads = sorted(g["装货单"], key=lambda d: d["weigh_at"] or "")
        unloads = sorted(g["卸货单"], key=lambda d: d["weigh_at"] or "")
        # 3 配对：按称重先后，卸货须晚于装货，且在配对时窗内
        pairs, used = [], set()
        for ld in loads:
            hit = None
            for j, ud in enumerate(unloads):
                if j in used:
                    continue
                if ud["weigh_at"] is None or ld["weigh_at"] is None or (
                        ud["weigh_at"] > ld["weigh_at"]
                        and (_t(ud["weigh_at"]) - _t(ld["weigh_at"])).total_seconds() <= window_h * 3600):
                    hit = j
                    break
            if hit is not None:
                used.add(hit)
                pairs.append((ld, unloads[hit]))
            else:
                pairs.append((ld, None))
        for j, ud in enumerate(unloads):
            if j not in used:
                pairs.append((None, ud))
        pairs.sort(key=lambda p: ((p[0] or p[1])["weigh_at"] or run_at))

        # 4 匹配运单（DOC-005）：车牌 + 装货日（只有卸货单时含前一日）；差一位进候选
        def cands_for(day: str, unload_only: bool) -> tuple[list, float, str, bool]:
            days = {day}
            if unload_only:
                days.add((_t(day + " 00:00") - timedelta(days=1)).strftime("%Y-%m-%d"))
            cs = [w for w in waybills if w["plate"] == plate and w["start_at"][:10] in days]
            co, why = 1.0, "唯一候选，必要条件全中"
            if not cs:
                near = [w for w in waybills if plate_diff(w["plate"], plate) == 1 and w["start_at"][:10] in days]
                if near:
                    cs, co, why = near, 0.7, "车牌差一位"
                else:
                    co, why = 0.0, "零候选"
            mu = len(cs) >= 2
            if mu:
                co, why = 0.6, f"同车同日 {len(cs)} 张运单，多候选"
            return sorted(cs, key=lambda w: w["start_at"]), co, why, mu

        day_seq: dict[str, int] = {}
        for ld, ud in pairs:
            day = ((ld or ud)["weigh_at"] or run_at)[:10]
            i = day_seq.get(day, 0)
            day_seq[day] = i + 1
            cands, coef, coef_why, multi = cands_for(day, ld is None)
            wb = cands[i] if i < len(cands) else (cands[0] if cands and not multi else None)
            wb_plate = wb["plate"] if wb else None
            sl = score_doc(ld, wb_plate, cfg) if ld else None
            su = score_doc(ud, wb_plate, cfg) if ud else None
            rules: list[dict] = []
            review_fields: set = set()

            # 规则
            for side, d, s in (("load", ld, sl), ("unload", ud, su)):
                if not d:
                    continue
                if None not in (d["gross_kg"], d["tare_kg"], d["net_kg"]) and not s["consistent"]:
                    rules.append({"id": "R01", "cls": "review", "text": f"{d['kind']}毛−皮−净超过 {cfg['r01_kg']} kg"})
                    review_fields.update(f"{side}.{k}" for k in KEY_W)
                if d["print_count"] and d["print_count"] >= 1:
                    rules.append({"id": "R10", "cls": "review", "text": f"{d['kind']}为重打单（打印 {d['print_count']} 次）"})
                v = vehicles.get(plate)
                if v and d["tare_kg"] and v["tare_hist_kg"]:
                    dev = abs(d["tare_kg"] - v["tare_hist_kg"]) / v["tare_hist_kg"] * 100
                    if dev > cfg["r09_pct"]:
                        rules.append({"id": "R09", "cls": "review", "text": f"{d['kind']}皮重偏离该车历史均值 {dev:.1f}%"})
                        review_fields.add(f"{side}.tare")
                if d["fingerprint"] in registered:
                    rules.append({"id": "R07", "cls": "block", "text": f"{d['kind']} {d['no']} 已在其他批次登记"})

            missing_end = None
            if ld and not ud:
                missing_end = "卸货单"
            elif ud and not ld:
                missing_end = "装货单"
            if missing_end:
                have = ld or ud
                hours = (run_t - _t(have["weigh_at"])).total_seconds() / 3600 if have["weigh_at"] else 0
                if hours > cfg["r08_timeout_h"]:
                    rules.append({"id": "R08", "cls": "review", "text": f"缺{missing_end}，已过 {hours:.1f} 小时（超过 {cfg['r08_timeout_h']} 小时）"})
                else:
                    rules.append({"id": "R08", "cls": "wait", "text": f"缺{missing_end}，等待中（{hours:.1f} 小时）"})

            net_l = ld["net_kg"] if ld and sl["sc"]["net"] >= 0.80 else None
            net_u = ud["net_kg"] if ud and su["sc"]["net"] >= 0.80 else None
            if net_l and net_u:
                pm = abs(net_l - net_u) / net_l * 1000
                if pm > cfg["r03_permille"]:
                    rules.append({"id": "R03", "cls": "review", "text": f"两端净重差 {pm:.1f}‰，超过 {cfg['r03_permille']}‰"})
                    review_fields.update({"load.net", "unload.net"})
            if multi:
                rules.append({"id": "R19", "cls": "review", "text": f"同车同日 {len(cands)} 趟，按称重先后建议配对第 {i + 1} 张运单"})
            if not cands:
                rules.append({"id": "R13", "cls": "block", "text": "找不到该车当日运输中运单"})

            # R20 回单净重取两端较小值
            settle = None
            if net_l and net_u:
                settle = {"kg": min(net_l, net_u), "from": "卸货单" if net_u < net_l else "装货单"}

            # 关键字段分与记录分（DOC-023）
            key_scores = {}
            plate_scores = [s["sc"]["plate"] for s in (sl, su) if s]
            key_scores["车牌"] = min(plate_scores)
            if sl:
                key_scores["装货净重"] = sl["sc"]["net"]
            if su:
                key_scores["卸货净重"] = su["sc"]["net"]
            field_min = min(key_scores.values())
            record = round(field_min * coef, 2)

            # 退回重拍：图像类原因（关键字段分 < 0.80 或值缺失）；缺端按 R08 处理，不算重拍（DD-POC-4）
            unreadable = [k for k, v in key_scores.items() if v < 0.80]
            for lbl, d in (("装货净重", ld), ("卸货净重", ud)):
                if d and d["net_kg"] is None and lbl not in unreadable:
                    unreadable.append(lbl)
            if unreadable:
                rules.append({"id": "R11", "cls": "rephoto", "text": "看不清：" + "、".join(dict.fromkeys(unreadable))})

            cls = {r["cls"] for r in rules}
            if "block" in cls:
                tier = TIER_BLOCK
            elif "rephoto" in cls:
                tier = TIER_REPHOTO
            elif record >= confirm_line and not ({"review", "wait"} & cls):
                tier = TIER_OK
            else:
                tier = TIER_REVIEW  # 匹配系数拉低记录分只进复核，不判重拍（DD-POC-3）

            # 黄格：需复核时低于 0.95 的字段 + 命中规则的字段
            hl = set()
            if tier == TIER_REVIEW:
                for side, s in (("load", sl), ("unload", su)):
                    if s:
                        hl.update(f"{side}.{k}" for k, v in s["sc"].items() if 0.80 <= v < 0.95)
                hl |= review_fields

            issue = _issue(rules)
            trips.append({
                "trip_id": None, "plate": plate, "date": day,
                "waybill_no": wb["waybill_no"] if wb else None,
                "waybill_start": wb["start_at"][11:16] if wb else None,
                "candidates": [{"waybill_no": w["waybill_no"], "start": w["start_at"][11:16]} for w in cands],
                "entrust_no": wb["entrust_no"] if wb else None, "ship": wb["ship"] if wb else None,
                "load": _doc_view(ld, sl), "unload": _doc_view(ud, su),
                "settle": settle, "key_scores": key_scores, "field_min": round(field_min, 2),
                "match_coef": coef, "match_why": coef_why, "record_score": record,
                "rules": rules, "tier": tier, "highlight": sorted(hl),
                "issue": issue or ("记录分低于可确认线" if tier == TIER_REVIEW else ""),
                "suggest": _suggest(rules, tier),
            })
    trips.sort(key=lambda t: ((t["load"] or t["unload"])["at"] or "", t["plate"]))
    for i, t in enumerate(trips):
        t["trip_id"] = f"T{i + 1:03d}"
    return {"trips": trips, "merged": merged, "groups": len(groups)}


def _issue(rules: list[dict]) -> str:
    ids = [r["id"] for r in rules]
    if "R07" in ids:
        return "重复提交"
    if "R13" in ids:
        return "无匹配运单"
    if "R11" in ids:
        text = next(r["text"] for r in rules if r["id"] == "R11")
        return "卸货单模糊" if "卸货" in text else "装货单模糊" if "装货" in text else "车牌看不清"
    if "R19" in ids:
        return "同车同日两趟"
    if "R08" in ids:
        return next(r["text"] for r in rules if r["id"] == "R08").split("，")[0]
    if "R03" in ids:
        return "两端净重差偏大"
    if "R01" in ids:
        return "毛皮净对不上"
    if "R09" in ids:
        return "皮重异常"
    if "R10" in ids:
        return "重打单"
    return ""


def _suggest(rules: list[dict], tier: str) -> str:
    ids = [r["id"] for r in rules]
    if tier == TIER_REPHOTO:
        return "请司机从收货方小程序重新下载卸货单后再传"
    if "R07" in ids:
        return "这张单已写入过运输系统，不重复写；如确是新的一趟，核对单号后再传"
    if "R13" in ids:
        return "运输系统里没有这辆车的运输中运单：先找调度补建运单或确认是否回程货，先不写回"
    if "R19" in ids:
        return "按称重先后给了建议配对，请确认"
    if "R08" in ids:
        miss = "装货单" if "缺装货单" in next(r["text"] for r in rules if r["id"] == "R08") else "卸货单"
        return f"{miss}到了再回填，先不写回"
    if "R03" in ids:
        return "两端差超过 3‰，核对两张单后再回填"
    if tier == TIER_OK:
        return "可随整批确认"
    return "核对高亮字段后写回"
