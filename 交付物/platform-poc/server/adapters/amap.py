"""高德地图泛化路网适配器（DD-POC-111）。

任意起讫点 → 公路里程 / 重卡通行费 / 行驶时长，三级兜底：
1. 高德 Web 服务：v4/direction/truck（重卡），失败回退 v3/direction/driving；key 取
   环境变量 AMAP_KEY / GAODE_KEY 或 kv 配置 amap_key。
2. 开放路网 OSRM：router.project-osrm.org（免 key，返回里程与时长）。
3. 内置华南货运节点路网矩阵：坐标直线距离 × 1.22 公路系数 + 重卡 ETC 估算。

结果写 SQLite 表 map_routes 缓存 30 天（同起讫点不重复请求）。
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

USER_AGENT = "Mozilla/5.0 (compatible; XinggangPOC/0.31; +https://example.local)"
TWO = Decimal("0.01")
CACHE_DAYS = 30

# 华南及周边主要货运节点（经纬度 + 标准名）。键为常用叫法/别称。
_NODES: dict[str, tuple[float, float, str]] = {
    "海港市码头": (108.345, 21.690, "海港市"),
    "海港市港": (108.345, 21.690, "海港市"),
    "海港市": (108.345, 21.690, "海港市"),
    "临海市港": (108.610, 21.740, "临海市港"),
    "临海市": (108.624, 21.980, "临海市"),
    "北湾市铁山港": (109.450, 21.530, "铁山港"),
    "铁山港": (109.450, 21.530, "铁山港"),
    "北湾市": (109.120, 21.480, "北湾市"),
    "新宁市": (108.320, 22.820, "新宁市"),
    "新宁市港": (108.380, 22.790, "新宁市港"),
    "崇山市": (107.360, 22.400, "崇山市"),
    "百山市": (106.620, 23.900, "百山市"),
    "田东": (107.120, 23.600, "田东"),
    "田阳": (106.920, 23.740, "田阳"),
    "平果": (107.580, 23.330, "平果"),
    "都安": (108.100, 23.930, "都安"),
    "大化": (107.990, 23.740, "大化"),
    "马山": (108.170, 23.710, "马山"),
    "龙城市": (109.420, 24.330, "龙城市"),
    "朗山市": (110.290, 25.270, "朗山市"),
    "临港市": (109.600, 23.110, "临港市"),
    "玉川市": (110.150, 22.630, "玉川市"),
    "贺川市": (111.570, 24.400, "贺川市"),
    "梧川市": (111.280, 23.480, "梧川市"),
    "来安市": (109.220, 23.750, "来安市"),
    "河川市": (108.060, 24.700, "河川市"),
    "宜州": (108.650, 24.490, "宜州"),
    "沿海公路": (108.610, 21.740, "沿海公路"),
    # v0.32 模拟真实业务补齐：边境口岸 / 县域集散地 / 周边省份货运枢纽
    "凭祥": (106.755, 22.110, "凭祥"),
    "友谊关": (106.718, 21.979, "凭祥"),
    "东兴": (108.114, 21.543, "东兴"),
    "龙州": (106.854, 22.344, "龙州"),
    "靖西": (106.418, 23.134, "靖西"),
    "德保": (106.618, 23.325, "德保"),
    "扶绥": (107.904, 22.633, "扶绥"),
    "宾阳": (108.812, 23.218, "宾阳"),
    "横州": (109.266, 22.684, "横州"),
    "武鸣": (108.277, 23.158, "武鸣"),
    "平川": (110.081, 23.394, "平川"),
    "岑溪": (111.029, 22.928, "岑溪"),
    "广州": (113.264, 23.129, "广州"),
    "湛江": (110.359, 21.271, "湛江"),
    "茂名": (110.925, 21.663, "茂名"),
    "深圳": (114.058, 22.543, "深圳"),
    "贵阳": (106.707, 26.598, "贵阳"),
    "昆明": (102.712, 25.040, "昆明"),
    # 常见水果 / 糖业 / 铝业集散点（地市别名已在上面，这里补县级产地）
    "隆安": (107.690, 23.166, "隆安"),
    "上林": (108.602, 23.432, "上林"),
    "合山": (108.886, 23.813, "合山"),
    "鹿寨": (109.744, 24.485, "鹿寨"),
    "藤县": (110.925, 23.375, "藤县"),
    "平南": (110.392, 23.539, "平南"),
    "北流": (110.354, 22.709, "北流"),
    "灵山": (109.291, 22.418, "灵山"),
    "浦北": (109.555, 22.267, "浦北"),
    "大新": (107.200, 22.831, "大新"),
    "宁明": (107.077, 22.140, "宁明"),
}

# 长别名优先匹配，避免「海港市码头」被识别成「海港市」。
_ALIASES = sorted(_NODES.keys(), key=len, reverse=True)

# 地名尾部的业务词/疑问词，提取自由文本地名时截断。
_STOP_TAILS = (
    "的", "运", "拉", "装", "卸", "配", "接", "多少钱", "多少", "钱", "吨", "趟", "每", "天",
    "这个", "一个", "一个月", "半个月", "煤炭", "水泥", "砂石", "矿石", "铝土", "沥青", "钢材",
    "粮食", "碳块", "回程", "空车", "空返", "空跑", "回货", "保本", "至少", "线路", "运费",
    "运价", "费用", "成本", "利润", "赚", "跑", "有", "返", "空", "运价", "，", ",", "。",
    # v0.32 华南常见货源品类，避免被误当目的地
    "水果", "白糖", "甘蔗", "氧化铝", "电解铝", "熟料", "木片", "纸浆", "化肥", "废钢", "冷链",
    "几点", "几天", "几成", "怎么", "多少", "够不够", "这次", "这批",
)
_PREFIXES = (
    "请问", "帮我算一下", "帮我算", "帮我", "测算一下", "测算", "算一下", "算算", "算",
    "问一下", "查一下", "看一下", "现在", "如果", "针对", "关于", "按", "从", "由", "把",
    "跑一趟", "跑", "请", "一下", "这个", "一个", "到", "从",
)


def _clean_place(raw: str) -> str:
    s = re.sub(r"\s+", "", raw or "")
    changed = True
    while changed and s:
        changed = False
        for p in _PREFIXES:
            if s.startswith(p) and len(s) > len(p):
                s = s[len(p):]
                changed = True
    cut = len(s)
    for t in _STOP_TAILS:
        i = s.find(t)
        if 0 < i < cut:
            cut = i
    return s[:cut].strip("的，,。 ")


def parse_route(text: str) -> Optional[tuple[str, str]]:
    """从自然语言里抽起讫点。优先匹配内置节点，其次按「从A到B / A到B」截取地名。"""
    t = (text or "").strip()
    if not t:
        return None
    # 1) 出现明确分隔词，且左右能量到内置节点
    for m in re.finditer(r"到|至|去|往", t):
        pos = m.start()
        d = m.group(0)
        left = [a for a in _ALIASES if t.rfind(a, 0, pos) >= 0 and pos - (t.rfind(a, 0, pos) + len(a)) <= 6]
        right = [a for a in _ALIASES if t.find(a, pos + len(d)) >= 0 and t.find(a, pos + len(d)) - (pos + len(d)) <= 4]
        if left and right:
            a = max(left, key=lambda x: t.rfind(x, 0, pos))
            b = min(right, key=lambda x: t.find(x, pos + len(d)))
            return _NODES[a][2], _NODES[b][2]
    # 2) 自由文本：取「到/至/回（非回程/回货）」前后截取
    for m in re.finditer(r"到|至|回(?![程货单头])", t):
        pos = m.start()
        before = _clean_place(t[max(0, pos - 12):pos])
        after = _clean_place(t[pos + len(m.group(0)):pos + len(m.group(0)) + 14])
        if 2 <= len(before) <= 8 and 2 <= len(after) <= 8 and re.fullmatch(r"[\u4e00-\u9fa5A-Za-z0-9]+", before + after):
            return before, after
    # 3) 只出现两个节点名（如「海港市 龙城市」）
    found = []
    for a in _ALIASES:
        i = t.find(a)
        if i >= 0:
            found.append((i, a))
    # 同一位置优先长名（临海市港优先于临海市），并丢弃被前一个地名覆盖的短别名
    found.sort(key=lambda x: (x[0], -len(x[1])))
    uniq = []
    last_end = -1
    for i, a in found:
        if i < last_end:
            continue
        c = _NODES[a][2]
        if not uniq or uniq[-1][1] != c:
            uniq.append((i, c))
            last_end = i + len(a)
    if len(uniq) >= 2:
        return uniq[0][1], uniq[1][1]
    return None


def canonical(name: str) -> str:
    s = _clean_place(name or "")
    if s in _NODES:
        return _NODES[s][2]
    if s.endswith("市") and s[:-1] in _NODES:
        return _NODES[s[:-1]][2]
    return s


def _coords(name: str) -> Optional[tuple[float, float]]:
    s = canonical(name)
    if s in _NODES:
        return _NODES[s][0], _NODES[s][1]
    for k, v in _NODES.items():
        if v[2] == s:
            return v[0], v[1]
    return None


def _haversine_km(lng1: float, lat1: float, lng2: float, lat2: float) -> float:
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _fallback(origin: str, dest: str) -> Optional[dict]:
    c1, c2 = _coords(origin), _coords(dest)
    if not c1 or not c2:
        return None
    straight = _haversine_km(c1[0], c1[1], c2[0], c2[1])
    km = Decimal(str(round(straight * 1.22, 2))).quantize(TWO)
    toll = _toll(km)
    dur = max(20, int(float(km) / 55 * 60 + 20))
    return {"km": km, "toll": toll, "duration_min": dur, "source": "内置路网估算",
            "note": f"内置华南货运节点直线距离 {straight:.0f}km × 公路系数 1.22，重卡 ETC 按 0.384 元/km 估算；接高德 key 后自动改用实测路网"}


def _toll(km: Decimal) -> Decimal:
    """重卡华南高速 ETC 估算：总体约 0.384 元/km，与 A03 既定基准口径一致。"""
    return (km * Decimal("0.384")).quantize(TWO, ROUND_HALF_UP)


def _amap_key() -> str:
    k = os.environ.get("AMAP_KEY") or os.environ.get("GAODE_KEY") or ""
    if k:
        return k.strip()
    try:
        from .. import db
        cfg = db.kv_get("config", {}) or {}
        return str(cfg.get("amap_key") or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def _http_json(url: str, timeout: float = 6.0) -> Optional[dict]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "ignore"))
    except Exception:  # noqa: BLE001
        return None


def _geocode_amap(name: str, key: str) -> Optional[tuple[float, float, str]]:
    q = urllib.parse.urlencode({"address": name, "key": key})
    j = _http_json(f"https://restapi.amap.com/v3/geocode/geo?{q}")
    if not j or j.get("status") != "1" or not j.get("geocodes"):
        return None
    g = j["geocodes"][0]
    loc = str(g.get("location") or "").split(",")
    if len(loc) != 2:
        return None
    try:
        return float(loc[0]), float(loc[1]), str(g.get("formatted_address") or name)
    except ValueError:
        return None


def _amap_route(origin: str, dest: str, key: str, points: list[dict]) -> Optional[dict]:
    def _query(path: str, o: tuple[float, float], d: tuple[float, float]) -> Optional[dict]:
        params = {
            "key": key, "origin": f"{o[0]:.6f},{o[1]:.6f}", "destination": f"{d[0]:.6f},{d[1]:.6f}",
            "strategy": "1", "extensions": "base",
        }
        if "truck" in path:
            params.update({"size": "4", "weight": "49", "axis": "6", "truck_size": "17.5,2.55,4.0"})
        return _http_json(f"https://restapi.amap.com{path}?{urllib.parse.urlencode(params)}")

    o, d = points[0], points[1]
    truck = _query("/v4/direction/truck", (o["lng"], o["lat"]), (d["lng"], d["lat"]))
    data = None
    if truck and str(truck.get("status")) == "1" and truck.get("route", {}).get("paths"):
        data = truck["route"]["paths"][0]
        toll = data.get("tolls")
        dur_s = data.get("duration")
    else:
        drive = _query("/v3/direction/driving", (o["lng"], o["lat"]), (d["lng"], d["lat"]))
        if not drive or str(drive.get("status")) != "1" or not drive.get("route", {}).get("paths"):
            return None
        data = drive["route"]["paths"][0]
        toll = data.get("tolls")
        dur_s = data.get("duration")
    km = Decimal(str(round(float(data.get("distance") or 0) / 1000, 2))).quantize(TWO)
    if km <= 0:
        return None
    try:
        toll_d = Decimal(str(toll)).quantize(TWO) if toll not in (None, "", False) else _toll(km)
    except Exception:  # noqa: BLE001
        toll_d = _toll(km)
    try:
        dur = int(float(dur_s) / 60)
    except Exception:  # noqa: BLE001
        dur = int(float(km) / 55 * 60 + 20)
    return {"km": km, "toll": toll_d, "duration_min": max(15, dur), "source": "高德地图",
            "note": "高德 Web 服务重卡路线规划（v4/direction/truck，49t 六轴，含通行费）"}


def _osrm_route(origin: str, dest: str, points: list[dict]) -> Optional[dict]:
    o, d = points[0], points[1]
    q = (f"{o['lng']:.6f},{o['lat']:.6f};{d['lng']:.6f},{d['lat']:.6f}?overview=false")
    # 部分 macOS Python（LibreSSL）对 OSRM 的 TLS 握手会失败：https 失败后回退 http 只读路网
    j = _http_json(f"https://router.project-osrm.org/route/v1/driving/{q}", timeout=5.0)
    if not j or j.get("code") != "Ok" or not j.get("routes"):
        try:
            j = _http_json(f"http://router.project-osrm.org/route/v1/driving/{q}", timeout=5.0)
        except Exception:  # noqa: BLE001
            j = None
    if not j or j.get("code") != "Ok" or not j.get("routes"):
        return None
    r = j["routes"][0]
    km = Decimal(str(round(float(r.get("distance") or 0) / 1000, 2))).quantize(TWO)
    if km <= 0:
        return None
    dur = max(15, int(float(r.get("duration") or 0) / 60))
    return {"km": km, "toll": _toll(km), "duration_min": dur, "source": "开放路网(OSRM)",
            "note": "OSRM 开源路网实测里程；通行费按华南重卡 ETC 0.384 元/km 估算；接高德 key 后自动改用高德实测"}


def _points(origin: str, dest: str, key: str) -> Optional[list[dict]]:
    pts = []
    for name in (origin, dest):
        c = _coords(name)
        if c:
            pts.append({"name": name, "lng": c[0], "lat": c[1]})
        elif key:
            g = _geocode_amap(name, key)
            if not g:
                return None
            pts.append({"name": name, "lng": g[0], "lat": g[1]})
        else:
            return None
    return pts


def _cache_get(ok: str, dk: str) -> Optional[dict]:
    try:
        from .. import db
        row = db.one("SELECT * FROM map_routes WHERE ok=? AND dk=? ORDER BY created_at DESC LIMIT 1", (ok, dk))
        if not row:
            return None
        if row["expires_at"] < db.now()[:19]:
            return None
        return {"km": Decimal(str(row["km"])), "toll": Decimal(str(row["toll"])),
                "duration_min": int(row["duration_min"]), "source": row["source"], "note": row["note"],
                "origin_clean": ok, "dest_clean": dk, "cached": True}
    except Exception:  # noqa: BLE001
        return None


def _cache_put(res: dict) -> None:
    try:
        from .. import db
        exp = (datetime.now() + timedelta(days=CACHE_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
        db.x("INSERT OR REPLACE INTO map_routes(ok,dk,km,toll,duration_min,source,note,expires_at,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
             (res["origin_clean"], res["dest_clean"], str(res["km"]), str(res["toll"]), res["duration_min"],
              res["source"], res["note"], exp, db.now()))
    except Exception:  # noqa: BLE001
        pass


def resolve(origin: str, dest: str, *, use_cache: bool = True) -> Optional[dict]:
    """任意起讫点 → 车牌路线参数。解析不了返回 None（调用方提示重写地名）。"""
    o, d = canonical(origin), canonical(dest)
    if not o or not d or o == d:
        return None
    offline = os.environ.get("POC_OFFLINE") == "1"
    if use_cache:
        c = _cache_get(o, d)
        # 内置估算缓存只在离线模式沿用；联网模式重新走高德 / OSRM，成功后覆盖缓存
        if c and (c.get("source") != "内置路网估算" or offline):
            return c
    key = "" if offline else _amap_key()
    res = None
    pts = _points(o, d, key)
    if pts and key:
        res = _amap_route(o, d, key, pts)
    if res is None and pts and not offline:
        res = _osrm_route(o, d, pts)
    if res is None:
        res = _fallback(o, d)
    if res is None:
        return None
    res.update({"origin_clean": o, "dest_clean": d, "cached": False})
    _cache_put(res)
    return res


def route_key(origin: str, dest: str) -> str:
    return "map-" + hashlib.md5(f"{canonical(origin)}>{canonical(dest)}".encode()).hexdigest()[:6]
