"""经营测算（A03 保本价倒推）与经营问数（A13 可研四组合）：直接调用 A03-calc/assets 两个引擎，结果存快照。"""
from __future__ import annotations

import json
import re
from contextlib import contextmanager
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional

from .. import db, writes
from ..adapters import amap
from ..contract import envelope
from ..engine.a03 import EB, EK, ENGINE_DIR, LANE_WORDS  # noqa: F401
from ..engine.a03 import LOCK as _engine_lock
from . import common as C
from . import formula as F

PARAM_VER = "v2026.12"
SCN = {"empty": "空车返回", "back": "回程确定有货", "prob": "回程不确定"}
CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _j(v: Any) -> Any:
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, dict):
        return {k: _j(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_j(x) for x in v]
    return v


def snapshot(engine: str, params: dict, result: dict) -> str:
    sid = db.next_id(f"CALC-{PARAM_VER}", day="", width=4).replace("--", "-")
    db.x("INSERT INTO calc_snapshots VALUES(?,?,?,?,?)",
         (sid, engine, json.dumps(params, ensure_ascii=False), json.dumps(_j(result), ensure_ascii=False), db.now()))
    return sid


# —— 测算：从话里取条件 ——

PARAM_WORDS = (("空返日均趟数", "tpd_empty"), ("空返通行费", "empty_toll"), ("空返里程", "empty_km"), ("去程通行费", "out_toll"),
               ("去程里程", "out_km"), ("回程吨工资", "back_wage_t"), ("吨工资", "wage_t"),
               ("柳汽单价", "liuqi_price"), ("陕汽单价", "shaanqi_price"), ("挂车单价", "trailer_price"),
               ("残值率", "residual"), ("电池月租", "battery_rent"), ("超量电费", "over_kwh_price"),
               ("包月基础电量", "battery_base_kwh"), ("柳汽年保险", "liuqi_ins"), ("陕汽年保险", "shaanqi_ins"),
               ("柳汽保险", "liuqi_ins"), ("陕汽保险", "shaanqi_ins"), ("管理费", "mgmt_year_50"), ("重载电耗", "kwh_loaded"), ("空驶电耗", "kwh_empty"),
               ("维保单价", "maint_per_km"), ("出车天数", "days_per_month"), ("折旧年限", "dep_years"),
               ("贷款利率", "loan_rate"), ("其他费用", "other"), ("电价", "elec_price"))


def parse(text: str, base: Optional[dict] = None) -> dict:
    p = dict(base or {})
    for word, key in PARAM_WORDS:
        m = re.search(word + r"[^0-9，,。；;]{0,6}?(\d+(?:\.\d+)?)", text)
        if m:
            p[key] = m.group(1)
            text = text[:m.start()] + text[m.end():]
    for lane, words in LANE_WORDS.items():
        if any(w in text for w in words):
            p["lane"] = lane
    # v0.31 高德泛化线路：识别任意「A到B」，两条基准线路仍走原表，其余线路由地图解析注册
    route = amap.parse_route(text)
    if route:
        o, d = route
        if o == "海港市" and d == "都安":
            p["lane"] = "lane1"
        elif o == "海港市" and d == "田东":
            p["lane"] = "lane2"
        else:
            p["lane"] = amap.route_key(o, d)
            p["lane_from"], p["lane_to"] = o, d
        p.pop("lane_unknown", None)
    elif re.search(r"(到|去|往)[^，,。]{1,8}", text) and "lane" not in p and not (base or {}).get("lane"):
        p["lane_unknown"] = True
    m = re.search(r"(\d+(?:\.\d+)?)\s*吨", text)
    if m:
        p["tons"] = m.group(1)
    if re.search(r"空车|空返|空跑", text):
        p["scenario"] = "empty"
    elif re.search(r"不确定|概率|成有货|可能有货", text):
        p["scenario"] = "prob"
    elif re.search(r"确定.{0,3}回货|确定有货|有回货|回程有货", text):
        p["scenario"] = "back"
    m = re.search(r"([一二两三四五六七八九])成", text)
    if m:
        p["back_prob"] = str(CN_NUM[m.group(1)] / 10)
    m = re.search(r"(\d{1,3})\s*%", text)
    if m:
        p["back_prob"] = str(int(m.group(1)) / 100)
    for cg in sorted(DYN_CARGOS, key=len, reverse=True):
        if cg in text:
            p["cargo"] = cg
            break
    if "煤" in text:
        p["cargo"] = "煤炭"
    return p


def missing(p: dict) -> Optional[dict]:
    if p.get("lane_unknown") or not p.get("lane"):
        return {"key": "lane", "title": "选线路", "question": "没识别出线路。可以直接说任意起讫点（如「临海市港到百山市」），或先选一条原表基准线路：",
                "options": [{"label": "海港市码头→都安（煤炭）", "fill": {"lane": "lane1"}},
                            {"label": "海港市→田东锦鑫（煤炭）", "fill": {"lane": "lane2"}}]}
    if not p.get("tons"):
        return {"key": "tons", "title": "补实载吨数", "question": "实载多少吨？保本价按吨摊，不能猜。",
                "options": [{"label": f"{t} 吨", "fill": {"tons": str(t)}} for t in (30, 32, 35)]}
    if not p.get("scenario"):
        return {"key": "scenario", "title": "回程情况", "question": "回程怎么算？",
                "options": [{"label": "空车返回", "fill": {"scenario": "empty"}},
                            {"label": "确定有回货", "fill": {"scenario": "back"}},
                            {"label": "不确定，七成有货", "fill": {"scenario": "prob", "back_prob": "0.7"}}]}
    if p["scenario"] == "prob" and not p.get("back_prob"):
        return {"key": "back_prob", "title": "回货概率", "question": "回程不确定时要给回货概率，才能算期望保本：",
                "options": [{"label": f"{k}成有货", "fill": {"back_prob": str(v)}} for k, v in (("五", 0.5), ("七", 0.7), ("九", 0.9))]}
    return None


# —— 测算：右侧栏可改的基础参数与推定项（POC-43 · DD-POC-48）——
# (键, 名称, 单位, 分组, 是否随线路)；分组 base=原表基础参数，guess=原表没有的推定项
BASE_PARAMS = (
    ("out_km", "去程里程", "km", "base", True),
    ("wage_t", "去程吨工资", "元/吨", "base", True),
    ("back_wage_t", "回程吨工资", "元/吨", "base", True),
    ("out_toll", "去程通行费", "元", "base", True),
    ("kwh_loaded", "重载电耗", "度/km", "base", False),
    ("kwh_empty", "空驶电耗", "度/km", "base", False),
    ("elec_price", "电价", "元/度", "base", False),
    ("maint_per_km", "维保单价", "元/km", "base", False),
    ("other", "其他", "元/圈", "base", False),
    ("days_per_month", "每月出车天数", "天", "base", False),
    ("dep_years", "折旧年限", "年", "base", False),
    ("loan_rate", "贷款利率", "%", "base", False),
    ("liuqi_price", "柳汽单价", "万元/台", "fixed", False),
    ("shaanqi_price", "陕汽单价", "万元/台", "fixed", False),
    ("trailer_price", "挂车单价", "万元/台", "fixed", False),
    ("residual", "残值率", "%", "fixed", False),
    ("battery_rent", "电池月租", "元/台·月", "fixed", False),
    ("battery_base_kwh", "电池包月基础电量", "度/台·月", "fixed", False),
    ("over_kwh_price", "超量电费单价", "元/度", "fixed", False),
    ("liuqi_ins", "柳汽年保险", "元/台·年", "fixed", False),
    ("shaanqi_ins", "陕汽年保险", "元/台·年", "fixed", False),
    ("mgmt_year_50", "管理费", "万元/年·50 台", "fixed", False),
    ("empty_km", "空返里程", "km", "guess", True),
    ("empty_toll", "空返通行费", "元", "guess", True),
    ("tpd_empty", "空返日均趟数", "圈/天", "guess", True),
)
PARAM_LABEL = {k: (n, u) for k, n, u, _, _ in BASE_PARAMS}
PARAM_GROUP = {k: g for k, _, _, g, _ in BASE_PARAMS}
PCT_KEYS = ("loan_rate", "residual")
COMMON_KEYS = ("kwh_loaded", "kwh_empty", "maint_per_km", "days_per_month", "dep_years", "loan_rate",
               *(k for k, *_ in BASE_PARAMS if PARAM_GROUP[k] == "fixed"))
ZERO_OK = ("other", "out_toll", "empty_toll", "empty_km", "residual", "battery_base_kwh", "over_kwh_price",
           "trailer_price")
FIXED_LOCKED = (f"IoT（600 元/台·年）、监控外包、车队台数（柳汽 {EB.FLEET_L} 台、陕汽 {EB.FLEET_S} 台）按原表，"
                "这里改不了：它们写死在测算引擎里")


def _s(d: Any) -> str:
    d = Decimal(str(d))
    return format(d.quantize(Decimal(1)) if d == d.to_integral() else d.normalize(), "f")


def _defaults(lane_id: str) -> dict:
    lane, c = EB.LANES[lane_id], EB.COMMON
    o = lane["out"]
    d = {"out_km": o["km"], "wage_t": o["wage_t"], "back_wage_t": lane["back"]["wage_t"], "out_toll": o["toll"],
         "elec_price": Decimal("0.75"), "other": Decimal(0)}
    for k in COMMON_KEYS:
        d[k] = c[k] * 100 if k in PCT_KEYS else c[k]
    return d


def _read_params(p: dict, dflt: dict) -> tuple[dict, list[str]]:
    """右侧栏填的值：空、与原表相同都算没改；不是数字或越界的不用，记下来告诉人。"""
    ov, bad = {}, []
    for key, name, unit, group, per_lane in BASE_PARAMS:
        v = p.get(key)
        if v in (None, "") or key == "tpd_empty":
            continue
        try:
            d = Decimal(str(v).strip())
        except Exception:
            bad.append(f"{name}填的「{v}」不是数字")
            continue
        if d < 0 or (d == 0 and key not in ZERO_OK) or (key in PCT_KEYS and d >= 100):
            bad.append(f"{name}填的「{v}」不合理")
            continue
        base = dflt.get(key)
        if key == "empty_km":
            base = ov.get("out_km", dflt["out_km"])
        elif key == "empty_toll":
            base = ov.get("out_toll", dflt["out_toll"])
        if base is not None and d == base:
            continue
        ov[key] = d
    return ov, bad


@contextmanager
def _patched(lane_id: str, ov: dict, tpd: Optional[Decimal]):
    """引擎锁内临时覆盖原表参数，算完恢复；不改引擎文件。"""
    o, b, c = EB.LANES[lane_id]["out"], EB.LANES[lane_id]["back"], EB.COMMON
    saved_o, saved_b, saved_c, orig_cc = dict(o), dict(b), {k: c[k] for k in COMMON_KEYS}, EB.cycle_cost
    try:
        if "out_km" in ov:
            o["km"] = ov["out_km"]
        if "wage_t" in ov:
            o["wage_t"] = ov["wage_t"]
        if "back_wage_t" in ov:
            b["wage_t"] = ov["back_wage_t"]
        if "out_toll" in ov:
            o["toll"], o["toll_jtt"] = ov["out_toll"], min(o["toll_jtt"], ov["out_toll"])
        for k in COMMON_KEYS:
            if k in ov:
                c[k] = ov[k] / 100 if k in PCT_KEYS else ov[k]
        if tpd is not None:
            def cycle_cost(legs, trips_per_day, *a, **kw):
                return orig_cc(legs, tpd if len(legs) == 2 else trips_per_day, *a, **kw)
            EB.cycle_cost = cycle_cost
        yield
    finally:
        o.clear()
        o.update(saved_o)
        b.clear()
        b.update(saved_b)
        c.update(saved_c)
        EB.cycle_cost = orig_cc


def _run(p: dict, ov: dict) -> dict:
    return EB.compute(p["lane"], tons=p["tons"], scenario=p["scenario"], back_prob=p.get("back_prob"),
                      back_price=p.get("back_price") or None, toll_mode=int(p.get("toll_mode") or 0),
                      elec_price=str(ov.get("elec_price", "0.75")), other=ov.get("other", 0),
                      empty_km=ov.get("empty_km"), empty_toll=ov.get("empty_toll"))


# —— v0.31 高德泛化线路（DD-POC-111/112）：不改引擎文件，锁内把动态线路注册进 EB.LANES ——
DYN_CARGOS = ("煤炭", "砂石", "水泥", "铝土矿", "矿石", "钢材", "粮食", "碳块", "沥青", "高钙石",
              "水果", "白糖", "甘蔗", "氧化铝", "电解铝", "熟料", "木片", "纸浆", "化肥", "废钢")


def _cargo_of(p: dict) -> str:
    c = p.get("cargo")
    return c if c in DYN_CARGOS else "大宗"


def _dynamic_lane(m: dict, o: str, d: str, cargo: str) -> dict:
    km = Decimal(str(m["km"]))
    toll = Decimal(str(m["toll"]))
    out_price = max(1, int((km * Decimal("0.175")).quantize(Decimal(1), rounding=ROUND_HALF_UP)))
    back_km = (km * Decimal("0.9")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    back_price = max(1, int((back_km * Decimal("0.15")).quantize(Decimal(1), rounding=ROUND_HALF_UP)))
    bk_toll = (toll * Decimal("0.8")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {
        "name": f"{o}→{d}", "cargo": cargo,
        "out": {"km": km, "tons": Decimal("32"), "wage_t": Decimal("16.35"),
                "toll": toll, "toll_jtt": toll, "price_ref": Decimal(out_price)},
        "back": {"name": f"{d}→{o}（回程配货）", "cargo": "回程配货", "empty_before": Decimal("0"),
                 "km": back_km, "tons": Decimal("32"), "wage_t": Decimal("13.63"),
                 "price_ref": Decimal(back_price), "empty_after": Decimal("0"),
                 "toll": bk_toll, "toll_jtt": bk_toll},
        "trips_per_day_full": Decimal("0.67") if km <= Decimal("750") else Decimal("0.5"),
    }


def _ensure_lane(p: dict) -> Optional[dict]:
    """动态线路：用高德/OSRM/内置路网解析里程与通行费并注册到引擎线路表；基准两条原样不动。"""
    lane = p.get("lane") or ""
    if lane in ("lane1", "lane2"):
        p.pop("lane_from", None)
        p.pop("lane_to", None)
        return None
    o, d = p.get("lane_from"), p.get("lane_to")
    if not o or not d:
        return None
    co, cd = amap.canonical(o), amap.canonical(d)
    key = amap.route_key(o, d)
    if co == cd:
        raise writes.Denied(f"起点和终点都是「{co}」，同一地点不需要做运费测算或车货匹配；请换成不同的起讫点，如「临海市港→百山市」")
    m = amap.resolve(o, d)
    if not m:
        raise writes.Denied(f"地图解析不了「{o}→{d}」，请写成华南及周边常见货运地名（如 临海市港、百山市、凭祥、临港市、广州），或选原表两条基准线路")
    with _engine_lock:
        EB.LANES[key] = _dynamic_lane(m, o, d, _cargo_of(p))
    p["lane"] = key
    p["lane_from"], p["lane_to"] = m["origin_clean"], m["dest_clean"]
    return m


def _route_help(ctx: dict, msg: str) -> dict:
    C.step(ctx, "核对起讫点", msg, ok=False)
    return envelope("calc", msg, [
        {"type": "note", "tone": "warn", "text": "请把起讫点写成两个不同地点（如「临海市港→百山市」「凭祥→新宁市」「临港市→广州」），再补上吨数和回程情况即可测算。"},
        {"type": "chips", "items": [
            {"label": "临海市港→百山市（煤炭）", "ask": "临海市港到百山市，煤炭 30 吨，空车返回，至少收多少？", "intent": "calc"},
            {"label": "凭祥→新宁市（水果）", "ask": "凭祥到新宁市，水果 15 吨，空车返回，至少收多少？", "intent": "calc"},
            {"label": "改选原表线路", "ask": "海港市码头到都安，煤炭 32 吨，空车返回，至少收多少？", "intent": "calc"}]}],
        status={"estimate": "估算"})


def calc_env(ctx: dict, p: dict) -> dict:
    p = dict(p)
    try:
        map_info = _ensure_lane(p)
    except writes.Denied as e:
        return _route_help(ctx, str(e))
    if p.get("param_lane") and p["param_lane"] != p["lane"]:
        dropped = [n for k, n, _, _, per_lane in BASE_PARAMS if per_lane and p.pop(k, None) not in (None, "")]
        if dropped:
            C.step(ctx, "换线路", f"线路换了，{'、'.join(dropped)}回到新线路的原表值")
    with _engine_lock:
        dflt = _defaults(p["lane"])
        ov, bad = _read_params(p, dflt)
        with _patched(p["lane"], ov, None):
            derived_tpd = _run(p, ov)["tpd_empty"]
        tpd = None
        if p.get("tpd_empty") not in (None, ""):
            try:
                tpd = Decimal(str(p["tpd_empty"]).strip())
                if tpd <= 0 or tpd > 5:
                    bad.append(f"空返日均趟数填的「{p['tpd_empty']}」不合理")
                    tpd = None
            except Exception:
                bad.append(f"空返日均趟数填的「{p['tpd_empty']}」不是数字")
            if tpd is not None and tpd == derived_tpd:
                tpd = None
        if tpd is not None:
            ov["tpd_empty"] = tpd
        guess_base = {"empty_km": ov.get("out_km", dflt["out_km"]), "empty_toll": ov.get("out_toll", dflt["out_toll"]),
                      "tpd_empty": derived_tpd}
        changed = {k: _s(guess_base[k] if k in guess_base else dflt[k]) for k in ov}
        with _patched(p["lane"], ov, tpd):
            r = _run(p, ov)
            if tpd is not None:
                r["tpd_empty"] = tpd
            r["_trace"] = F.breakeven_trace(EB, dict(p, elec_price=str(ov.get("elec_price", "0.75")),
                                                     other=str(ov.get("other", 0))), r, changed)
    p = {k: v for k, v in p.items() if not (k in PARAM_LABEL and k not in ov)}
    for k, v in ov.items():
        p[k] = _s(v)
    p["param_lane"] = p["lane"]
    r["_changed"] = changed
    sid = snapshot("engine_breakeven", p, r)
    be = r["breakeven"]
    ce0 = r["cycle_empty"]
    chg_text = "；".join(f"{PARAM_LABEL[k][0]} {changed[k]} → {_s(v)} {PARAM_LABEL[k][1]}" for k, v in ov.items())
    C.step(ctx, "取条件", f"线路 {r['lane_name']}、{r['cargo']} {r['tons']} 吨、回程「{SCN[p['scenario']]}」"
                         + (f"（回货概率 {p['back_prob']}）" if p.get("back_prob") else "")
                         + (f"；线路由{map_info['source']}解析：{map_info['origin_clean']}→{map_info['dest_clean']} "
                            f"{map_info['km']} km、重卡通行费约 {map_info['toll']} 元、约 {map_info['duration_min']} 分钟" if map_info else "")
                         + (f"；改过的参数：{chg_text}" if ov else "；参数全部按原表（电价暂定 0.75 元/度，推定项按原表折算）")
                         + (f"；没采用：{'；'.join(bad)}" if bad else ""), ok=not bad)
    C.step(ctx, "按原表公式算一圈成本", f"空返一圈 {ce0['km']} km、{ce0['kwh']} 度电，含税成本 {ce0['cycle_tax']} 元"
                                  f"（通行费 {ce0['toll']}、充电 {ce0['elec']}、固定成本摊销 {ce0['fixed_trip']}）")
    C.step(ctx, "反解保本价", f"令利润 = 0 反解：空返 {r['be_empty']}、有回货 {r['be_back']}"
                           + (f"、期望 {r['be_prob']}" if r["be_prob"] is not None else "") + f" 元/吨；对照{'线路估算' if map_info else '原表'}运价 {r['price_ref']}，"
                           f"安全垫 {r['cushion']}；测算快照 {sid}")
    tail = f"，期望（{Decimal(p['back_prob']) * 10:.0f}成有货）" if p["scenario"] == "prob" else ""
    plbl = "线路估算参考运价" if map_info else "原表运价"
    gap = (f"{plbl} {r['price_ref']}，安全垫 {r['cushion']} 元/吨" if Decimal(str(r["cushion"])) >= 0
           else f"{plbl} {r['price_ref']} 低于保本价 {abs(Decimal(str(r['cushion'])))} 元/吨，按此价接单会亏")
    concl = (f"{r['lane_name']} {r['cargo']} {r['tons']} 吨、{SCN[p['scenario']]}{tail}：去程保本价 {be} 元/吨（估算），"
             f"参考报价 {r['ref_lo']}–{r['ref_hi']} 元/吨；{gap}"
             + (f"（路线由{map_info['source']}解析：{map_info['origin_clean']}→{map_info['dest_clean']} {map_info['km']} km、"
                f"重卡通行费约 {map_info['toll']} 元、约 {map_info['duration_min']} 分钟）" if map_info else ""))
    money = [{"field": f, "value": str(r[f]), "snapshot": sid}
             for f in ("breakeven", "be_empty", "be_back", "back_floor", "ref_lo", "ref_hi", "cushion")]
    drill = lambda field: {"name": "calc.drill", "params": {"snapshot": sid, "field": field}}
    kp = [C.kpi("空返保本", r["be_empty"], "元/吨", "bad", drill("be_empty")),
          C.kpi("有回货保本", r["be_back"], "元/吨", "ok", drill("be_back")),
          C.kpi("回程最低可接受价", r["back_floor"], "元/吨", "", drill("back_floor"))]
    if r["be_prob"] is not None:
        kp.append(C.kpi("期望保本", r["be_prob"], "元/吨", "warn", drill("be_prob")))
    bars = [{"label": "空车返回", "value": float(r["be_empty"])},
            {"label": "期望" if r["be_prob"] is not None else "本情景", "value": float(be)},
            {"label": "确定有回货", "value": float(r["be_back"])}]
    ce, cb = r["cycle_empty"], r["cycle_back"]
    cost_rows = [{"项目": k, "空返一圈": str(ce[key]), "回货一圈": str(cb[key])}
                 for k, key in (("里程 km", "km"), ("电量 kWh", "kwh"), ("司机工资", "wage"), ("通行费", "toll"),
                                ("充电", "elec"), ("维保", "maint"), ("其他", "other"), ("固定成本摊销", "fixed_trip"),
                                ("一圈含税成本", "cycle_tax"))]
    blocks = [
        {"type": "kpis", "items": kp},
        {"type": "fold", "title": "图表与构成", "blocks": [
            {"type": "bars", "title": "情景对比（元/吨）", "items": bars, "ref": {"label": plbl, "value": float(r["price_ref"])}}]},
        {"type": "chips", "items": [
            {"label": "改成确定回货", "recalc": {"scenario": "back"}},
            {"label": "回货概率改五成", "recalc": {"scenario": "prob", "back_prob": "0.5"}},
            {"label": "实载改 30 吨", "recalc": {"tons": "30"}},
            {"label": "钉到看板", "pin": True}]},
        {"type": "fold", "title": "依据与明细", "blocks": [
            {"type": "table", "title": "一圈成本分项（元）", "columns": ["项目", "空返一圈", "回货一圈"], "rows": cost_rows},
            {"type": "kv", "title": "公式与推定项", "items": [
                ["保本条件", "利润 = 不含税收入 − 成本 − 附加 − 管理费 − 利息 = 0，反解收入"],
                ["期望保本", "（1 − 回货概率）× 空返保本 + 回货概率 × 有回货保本"],
                ["参考价", "保本价 ÷（1 − 5%）至 保本价 ÷（1 − 12%）"],
                ["推定项", f"空返里程 {_s(r['empty_km'])} km、空返通行费 {_s(r['empty_toll'])} 元、空返日均趟数 {_s(r['tpd_empty'])} 圈/天"
                           f"（原表没有，{'含你改过的值' if any(k in ov for k in ('empty_km', 'empty_toll', 'tpd_empty')) else '按原表折算'}；右侧栏可改）"],
                ["本轮改过的参数", chg_text or "没有，全部按原表（电价按原表暂定 0.75 元/度）"],
                ["说明", "结果为估算，非正式对外报价"], ["测算快照", sid]]}]},
    ]
    if map_info:
        blocks.insert(1, {"type": "note", "tone": "warn",
                          "text": f"本线路由{map_info['source']}解析：{map_info['origin_clean']}→{map_info['dest_clean']} "
                                  f"{map_info['km']} km、重卡通行费约 {map_info['toll']} 元、约 {map_info['duration_min']} 分钟（{map_info['note']}）。"
                                  "去程/回程吨价按 0.175 / 0.15 元·吨·km 估算，其余沿用原表公式，属泛化测算，非正式对外报价。"})
    if bad:
        blocks.insert(1, {"type": "note", "tone": "warn", "text": "右侧栏有几项没采用，按原表值算：" + "；".join(bad)})
    def pf(key: str) -> dict:
        name, unit = PARAM_LABEL[key]
        group = next(g for k, _, _, g, _ in BASE_PARAMS if k == key)
        if key == "tpd_empty":
            base, orig = _s(derived_tpd), f"推定：按原表整圈日趟数折算 = {_s(derived_tpd)}"
        elif key in ("empty_km", "empty_toll"):
            base = _s(ov.get("out_km" if key == "empty_km" else "out_toll", dflt["out_km" if key == "empty_km" else "out_toll"]))
            orig = f"推定：与去程相同 = {base}"
        else:
            base = _s(dflt[key])
            orig = f"原表 {base}" + ("（暂定）" if key == "elec_price" else "")
        return {"key": key, "label": f"{name}（{unit}）", "value": _s(ov[key]) if key in ov else base, "default": base,
                "orig": orig, "changed": key in ov, "group": group}
    lane_opts = [["lane1", "海港市码头→都安"], ["lane2", "海港市→田东锦鑫"]]
    dyn_fields = []
    if p["lane"] not in ("lane1", "lane2"):
        lane_opts.append([p["lane"], f"{p.get('lane_from', '')}→{p.get('lane_to', '')}（地图解析）"])
        dyn_fields = [
            {"key": "lane_from", "label": "起讫点-起点（地图解析）", "value": p.get("lane_from", ""), "group": "turn"},
            {"key": "lane_to", "label": "起讫点-终点（地图解析）", "value": p.get("lane_to", ""), "group": "turn"},
        ]
    cond = {"module": "calc", "fields": [
        {"key": "lane", "label": "线路", "type": "select", "value": p["lane"], "group": "turn",
         "options": lane_opts},
        *dyn_fields,
        {"key": "tons", "label": "实载（吨）", "value": str(p["tons"]), "group": "turn"},
        {"key": "scenario", "label": "回程", "type": "select", "value": p["scenario"], "group": "turn",
         "options": [[k, v] for k, v in SCN.items()]},
        {"key": "back_prob", "label": "回货概率", "value": p.get("back_prob") or "", "group": "turn"},
        {"key": "back_price", "label": "回程吨价", "value": p.get("back_price") or "", "group": "turn",
         "orig": f"空着按原表回程运价 {_s(r['back_price'])}"},
        {"key": "toll_mode", "label": "缴费", "type": "select", "value": str(p.get("toll_mode") or 0), "group": "turn",
         "options": [["0", "情形Ⅰ 全额缴纳"], ["1", "情形Ⅱ 仅缴非星联交通"]]},
        *[pf(k) for k, *_ in BASE_PARAMS]],
        "groups": [["turn", "本轮条件", True],
                   ["base", "基础参数（甲方原表，可改）", any(PARAM_GROUP[k] == "base" for k in ov)],
                   ["fixed", "固定成本（甲方原表，可改）", any(PARAM_GROUP[k] == "fixed" for k in ov)],
                   ["guess", "推定项（原表没有，可改）", any(PARAM_GROUP[k] == "guess" for k in ov)]],
        "group_notes": {"fixed": FIXED_LOCKED},
        "changed": len(ov)}
    return envelope("calc", concl, blocks, data={"params": p, "snapshot": sid},
                    basis={"engine": "A03-calc/assets/engine_breakeven.py", "snapshot": sid, "param_version": PARAM_VER,
                           "source": ["甲方 1217《五车两路线四组合》原表公式"]
                                     + ([f"{map_info['source']}路线解析（{map_info['origin_clean']}→{map_info['dest_clean']} {map_info['km']}km）"] if map_info else []),
                           "read_at": db.now()},
                    status={"estimate": "估算"}, money=money, conditions=cond)


# —— 经营问数：可研四组合 ——

def _keyan(route: str, mode: int, elec: str, other: str) -> dict:
    with _engine_lock:
        old = EK.COMMON["elec_price"]
        try:
            EK.COMMON["elec_price"] = Decimal(elec)
            r = EK.compute(route, mode)
        finally:
            EK.COMMON["elec_price"] = old
    oth = Decimal(other or "0")
    if oth:
        r["profit"] = EK.rnd(r["profit"] - oth, 2)
        r["net"] = EK.rnd(r["profit"] * (1 - EK.COMMON["cit"]) if r["profit"] > 0 else r["profit"], 2)
    return r


def query_env(ctx: dict, p: dict) -> dict:
    route, mode = p.get("route", "route1"), int(p.get("toll_mode", 0))
    elec, other = p.get("elec_price") or "0.75", p.get("other") or "0"
    combos = []
    for rid, md, name in EK.COMBOS:
        r = _keyan(rid, md, elec, other)
        r["combo"] = name
        combos.append(r)
    cur = next(r for r in combos if r["route_id"] == route and r["toll_mode"] == mode)
    snap = {f"{r['route_id']}-{r['toll_mode']}": r for r in combos}
    with _engine_lock:
        trace = F.keyan_trace(EK, route, mode, elec, cur, other)
    snap.update(profit=cur["profit"], net=cur["net"], toll_trip=cur["toll_trip"], _cur=f"{route}-{mode}", _trace=trace)
    sid = snapshot("engine_keyan", {"elec": elec, "other": other, "route": route, "toll_mode": mode}, snap)
    C.step(ctx, "取条件", f"{cur['route_name']}、{cur['toll_mode_name']}、电价 {elec} 元/度、其他 {other} 万元/年")
    C.step(ctx, "按可研原表复算四组合", "；".join(f"{r['combo']} {r['profit']} 万" for r in combos)
           + f"；本轮取 {cur['route_name']} {cur['toll_mode_name'][:3]}：年趟数/车 {cur['trips_year']}、单趟变动成本 {cur['var_cost_trip']} 元；测算快照 {sid}")
    concl = (f"{cur['route_name']} {cur['toll_mode_name']}：5 台车年利润总额 {cur['profit']} 万元，净利润 {cur['net']} 万元"
             f"（可研复算，单趟通行费 {cur['toll_trip']} 元）")
    money = [{"field": f, "value": str(cur[f]), "snapshot": sid} for f in ("profit", "net", "toll_trip")]
    rows = [{"组合": r["combo"], "线路": r["route_name"], "缴费": r["toll_mode_name"], "利润总额（万）": str(r["profit"]),
             "净利润（万）": str(r["net"]), "单趟通行费": str(r["toll_trip"]),
             "_act": None} for r in combos]
    drill = lambda field: {"name": "query.drill", "params": {"snapshot": sid, "field": field}}
    blocks = [
        {"type": "kpis", "items": [C.kpi("利润总额", cur["profit"], "万元", "ok", drill("profit")),
                                   C.kpi("净利润", cur["net"], "万元", "", drill("net")),
                                   C.kpi("单趟变动成本", cur["var_cost_trip"], "元", "", drill("var_cost_trip")),
                                   C.kpi("年趟数/车", cur["trips_year"], "趟", "", drill("trips_year"))]},
        {"type": "fold", "title": "图表与构成", "blocks": [
            {"type": "bars", "title": "四组合利润总额（万元）", "items": [{"label": f"{r['combo']} {r['route_name']}·{r['toll_mode_name'][:3]}",
                                                                   "value": float(r["profit"])} for r in combos]}]},
        {"type": "chips", "items": [{"label": "这趟货至少收多少", "ask": "海港市码头到都安，煤炭 32 吨，空车返回，至少收多少？", "intent": "calc"},
                                    {"label": "钉到看板", "pin": True}]},
        {"type": "fold", "title": "依据与明细", "blocks": [
            {"type": "table", "title": "四组合", "columns": ["组合", "线路", "缴费", "利润总额（万）", "净利润（万）", "单趟通行费"], "rows": rows},
            {"type": "kv", "title": "依据", "items": [["口径", "按甲方可研原表公式逐项复算"], ["测算快照", sid],
                                                     ["说明", "；".join(cur["flags"])]]}]},
    ]
    cond = {"module": "query", "fields": [
        {"key": "route", "label": "线路", "type": "select", "value": route, "options": [["route1", "路线1"], ["route2", "路线2"]]},
        {"key": "toll_mode", "label": "缴费", "type": "select", "value": str(mode),
         "options": [["0", "情形Ⅰ 全额缴纳"], ["1", "情形Ⅱ 仅缴非星联交通"]]},
        {"key": "elec_price", "label": "电价（元/度）", "value": elec},
        {"key": "other", "label": "其他（万元/年）", "value": other}]}
    return envelope("query", concl, blocks, data={"params": p, "snapshot": sid},
                    basis={"engine": "A03-calc/assets/engine_keyan.py", "snapshot": sid, "read_at": db.now()},
                    status={"estimate": "可研复算"}, money=money, conditions=cond)


CYCLE_ITEMS = (("里程 km", "km"), ("电量 kWh", "kwh"), ("司机工资", "wage"), ("通行费", "toll"),
               ("充电", "elec"), ("维保", "maint"), ("其他", "other"), ("固定成本摊销", "fixed_trip"),
               ("一圈含税成本", "cycle_tax"))
FIELD_NAME = {"be_empty": "空返保本", "be_back": "有回货保本", "back_floor": "回程最低可接受价",
              "be_prob": "期望保本", "profit": "利润总额", "net": "净利润",
              "var_cost_trip": "单趟变动成本", "trips_year": "年趟数/车"}


def _snap(sid: str) -> dict:
    row = db.one("SELECT result FROM calc_snapshots WHERE snap_id=?", (sid,))
    if not row:
        raise writes.Denied("找不到这次测算的底稿，请重新问一次")
    return json.loads(row["result"])


def _cycle_of(field: str) -> str:
    return "back" if field in ("be_back", "back_floor") else "empty"


TRACE_NOTE = "以下数字都在测算当时按原表公式算好存进快照，点开只读快照、不重算；与引擎逐项核对过，对不上的行不显示数字。"
KPI_TRACE = {"be_empty": "be_empty", "be_back": "be_back", "back_floor": "back_floor", "be_prob": "be_prob"}


def _trace_rows(rows: list[dict]) -> list[dict]:
    return [{"步骤": x["name"], "公式": x["formula"], "本轮代入": x["subs"] if x["ok"] else "—",
             "结果": f"{x['result']} {x['unit']}" if x["ok"] else "未通过核对，不显示", "出处": x["source"],
             "_tone": "" if x["ok"] else "bad"} for x in rows]


def act_calc_drill(ctx: dict, params: dict) -> dict:
    r = _snap(params.get("snapshot") or "")
    field = params.get("field") or "be_empty"
    if field not in ("be_empty", "be_back", "back_floor", "be_prob"):
        raise writes.Denied("这个指标不能下钻")
    cycle = _cycle_of(field)
    tr = (r.get("_trace") or {})
    ct = tr.get("cycle_back" if cycle == "back" else "cycle_empty") or {}
    cc = r["cycle_back" if cycle == "back" else "cycle_empty"]
    rows = []
    for name, key in CYCLE_ITEMS:
        t = (ct.get("items") or {}).get(key)
        rows.append({"项目": name, "公式": t["formula"] if t else "—", "金额": str(cc[key]),
                     "_act": {"name": "calc.item", "params": {"snapshot": params["snapshot"], "field": field, "item": key}}})
    title = f"{FIELD_NAME[field]} {r[field]} 元/吨 · {'回货' if cycle == 'back' else '空返'}一圈成本（元/圈）"
    blocks: list[dict] = []
    chain = (tr.get("kpi") or {}).get(KPI_TRACE[field])
    if field == "back_floor" and tr.get("kpi"):
        chain = tr["kpi"]["be_empty"][:-1][-1:] + tr["kpi"]["be_back"][:-1][-1:] + chain
    if chain:
        blocks.append({"type": "table", "title": f"{FIELD_NAME[field]}怎么算出来（公式 → 代入 → 结果）",
                       "columns": ["步骤", "公式", "本轮代入", "结果", "出处"], "rows": _trace_rows(chain)})
    blocks.append({"type": "table", "title": title, "columns": ["项目", "公式", "金额"], "rows": rows})
    blocks.append({"type": "note", "text": TRACE_NOTE + " 点成本表一行，看这一项的代入数字与参数出处。"})
    return {"expand": blocks}


def act_calc_item(ctx: dict, params: dict) -> dict:
    r = _snap(params.get("snapshot") or "")
    field, item = params.get("field") or "be_empty", params.get("item") or ""
    name = next((n for n, k in CYCLE_ITEMS if k == item), None)
    if not name:
        raise writes.Denied("没有这一项")
    cycle = _cycle_of(field)
    ct = (r.get("_trace") or {}).get("cycle_back" if cycle == "back" else "cycle_empty") or {}
    t = (ct.get("items") or {}).get(item)
    other = r["cycle_empty" if cycle == "back" else "cycle_back"]
    scene = "回货一圈" if cycle == "back" else "空返一圈"
    if not t:
        return {"expand": [{"type": "kv", "title": f"{name} · {scene}", "items": [
            ["本情景金额", str(r["cycle_back" if cycle == "back" else "cycle_empty"][item])], ["测算快照", params.get("snapshot") or "—"]]}]}
    items = [["公式", t["formula"]], ["本轮代入", t["subs"] if t["ok"] else "—"],
             ["结果", f"{t['result']} {t['unit']}" if t["ok"] else "未通过核对，不显示"],
             ["参数出处", t["source"]], ["另一情景同项", f"{other[item]}"], ["情景", scene],
             ["测算快照", params.get("snapshot") or "—"], ["说明", "结果为估算，非正式对外报价"]]
    blocks: list[dict] = [{"type": "kv", "title": f"{name} · {scene}", "items": items}]
    if item == "fixed_trip" and ct.get("fixed"):
        blocks.append({"type": "table", "title": "固定成本摊销再往下一层（按年额 ÷ 年总趟数摊到每圈）",
                       "columns": ["步骤", "公式", "本轮代入", "结果", "出处"], "rows": _trace_rows(ct["fixed"])})
        blocks.append({"type": "note", "text": "各项每圈金额分别四舍五入后，合计可能与上面差 0.01 元。"})
    if item in ("km", "kwh") and ct.get("tpd") and cycle == "empty":
        blocks.append({"type": "table", "title": "空返一圈的日均趟数", "columns": ["步骤", "公式", "本轮代入", "结果", "出处"],
                       "rows": _trace_rows([ct["tpd"]])})
    return {"expand": blocks}


def _query_cur(snap: dict) -> dict:
    cur = snap.get(snap.get("_cur") or "")
    if not isinstance(cur, dict):
        raise writes.Denied("快照里没有这一组合的明细")
    return cur


def act_query_drill(ctx: dict, params: dict) -> dict:
    snap = _snap(params.get("snapshot") or "")
    field = params.get("field") or "profit"
    if field not in ("profit", "net", "var_cost_trip", "trips_year"):
        raise writes.Denied("这个指标不能下钻")
    cur = _query_cur(snap)
    sid = params["snapshot"]
    if field in ("profit", "net"):
        rows = [
            ["年收入（含税，万）", cur["rev_tax"]], ["年收入（不含税，万）", cur["rev_ex"]],
            ["年成本（不含税，万）", cur["cost_ex"]], ["毛利（万）", cur["gross"]],
            ["增值税及附加（万）", cur["tax_surcharge"]], ["管理费（万）", cur["mgmt"]],
            ["利息（万）", cur["interest"]], ["利润总额（万）", cur["profit"]], ["净利润（万）", cur["net"]],
        ]
        tr = snap.get("_trace") or {}
        table = [{"项目": a, "公式": (tr.get(a) or {}).get("formula", "—"), "金额": str(b),
                  "_act": {"name": "query.item", "params": {"snapshot": sid, "field": field, "item": a}}}
                 for a, b in rows]
        note = ("利润总额 = 不含税收入 − 不含税成本 − 附加 − 管理费 − 利息（可研复算）。"
                if field == "profit" else "净利润 = 利润总额扣企业所得税；利润不为正时不扣（可研复算）。")
        return {"expand": [{"type": "note", "text": note + " 点下面一行看这一项。"},
                           {"type": "table", "title": f"{FIELD_NAME[field]}怎么合成", "columns": ["项目", "公式", "金额"], "rows": table}]}
    if field == "var_cost_trip":
        rows = [["司机工资", cur["wage_trip"]], ["通行费", cur["toll_trip"]], ["充电", cur["elec_trip"]],
                ["轮胎维保", cur["maint_trip"]], ["单趟变动成本", cur["var_cost_trip"]]]
        tr = snap.get("_trace") or {}
        table = [{"项目": a, "公式": (tr.get(a) or {}).get("formula", "—"), "金额（元）": str(b),
                  "_act": {"name": "query.item", "params": {"snapshot": sid, "field": field, "item": a}}}
                 for a, b in rows]
        return {"expand": [{"type": "note", "text": "单趟变动成本 = 司机工资 + 通行费 + 充电 + 轮胎维保。点下面一行看这一项的代入数字。"},
                           {"type": "table", "title": "单趟变动成本分项", "columns": ["项目", "公式", "金额（元）"], "rows": table}]}
    tr = snap.get("_trace") or {}
    return {"expand": [{"type": "table", "title": "年趟数怎么来", "columns": ["步骤", "公式", "本轮代入", "结果", "出处"],
                        "rows": _trace_rows([tr[k] for k in ("年趟数/车",) if k in tr])},
                       {"type": "kv", "title": "快照", "items": [["月趟数", str(cur["trips_month"])], ["测算快照", sid]]}]}


def act_query_item(ctx: dict, params: dict) -> dict:
    snap = _snap(params.get("snapshot") or "")
    item = params.get("item") or ""
    cur = _query_cur(snap)
    t = (snap.get("_trace") or {}).get(item)
    if not t:
        raise writes.Denied("没有这一项")
    return {"expand": [{"type": "kv", "title": f"{item} · {cur['route_name']} · {cur['toll_mode_name']}", "items": [
        ["公式", t["formula"]], ["本轮代入", t["subs"] if t["ok"] else "—"],
        ["结果", f"{t['result']} {t['unit']}" if t["ok"] else "未通过核对，不显示"], ["参数出处", t["source"]],
        ["测算快照", params.get("snapshot") or "—"], ["说明", "可研复算，非正式对外报价；点开只读快照，不重算"]]}]}


ACTS = {"calc.drill": act_calc_drill, "calc.item": act_calc_item,
        "query.drill": act_query_drill, "query.item": act_query_item}
