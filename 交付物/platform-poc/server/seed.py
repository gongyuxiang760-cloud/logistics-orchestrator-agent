"""种子数据：模拟运输系统、东辰车队、12-22 回单批次识别结果、上周确认记录、承运商对账表、货源政策快照。

种子只放「原始数据」（识别结果、运单、档案、快照），不放任何结论数字；
批次计数、档位、差异、周报、缺件、增减全部由规则与引擎在运行时现算。
固定随机种子，保证每次重建结果一致、可复核。
"""
from __future__ import annotations

import hashlib
import json
import math
import random
from datetime import datetime, timedelta
from pathlib import Path

from . import db

FIX = Path(__file__).resolve().parent / "fixtures"

TODAY = "2026-12-24"
BATCH_ID = "B-20261222"
BATCH_DATE = "2026-12-22"
BATCH_RUN_AT = "2026-12-22 22:00"
CARRIER = "东辰"
PROJECT = "铝土矿 · 北湾港务→和泰"
WEEK = ("2026-12-14", "2026-12-20")

USERS = [
    ("zx", "单证岗", "星港物流单证岗", "星港物流", "doc.view doc.confirm doc.edit dispatch.view vehicle.view calc query lead.view policy.view recon.view recon.review"),
    ("hd", "回单员", "承运商回单员", "东辰", "doc.view doc.confirm doc.edit"),
    ("dd", "调度员", "承运商调度员", "东辰", "dispatch.view dispatch.confirm doc.view"),
    ("dz", "对账人", "星港物流对账人", "星港物流", "recon.view recon.review recon.export doc.view audit.view"),
    ("zg", "对账主管", "星港物流对账主管", "星港物流", "doc.view doc.sample recon.view recon.review recon.export rule.view audit.view"),
    ("cg", "车管岗", "车管岗", "星港物流", "vehicle.view vehicle.edit vehicle.writeback.apply"),
    ("cd", "车队负责人", "车队负责人", "星港物流", "vehicle.view approval.vehicle_writeback audit.view"),
    ("sc", "经营岗", "经营岗", "星港物流", "calc query lead.view lead.edit policy.view match match.apply"),
    ("hr", "宏润对账员", "承运商对账员", "宏润", "recon.view"),
    ("pc", "开发评测", "开发评测", "项目组", "obs.view obs.run"),
    ("yy", "运营负责人", "运营负责人", "星港物流", "match approval.match_delegate audit.view"),
]
ALL_PERMS = " ".join(sorted({p for u in USERS for p in u[4].split()} | {"audit.view", "rule.view", "obs.approve"}))
USERS.append(("admin", "系统管理员", "系统管理员", "星港物流", ALL_PERMS))

WATCHES = [("sc", "policy", "新能源"), ("sc", "policy", "物流"), ("sc", "policy", "港口"), ("sc", "lead", "泊位"),
           ("sc", "lead", "砂石"), ("sc", "lead", "临海市"), ("admin", "policy", "交通"), ("admin", "lead", "港")]

SURNAMES = "黄韦梁陆蒙覃李罗莫农谢甘潘钟蓝卢廖唐何周吴邓雷龙谭苏"
DISPATCH_ROWS = [
    ("临A11767D", "黄师傅", "12:12"), ("临A8T231", "", "12:15"), ("临B90881", "韦师傅", "12:14"),
    ("临A3H218", "梁师傅", "10:05"), ("临A2K650", "陆师傅", "12:16"), ("临A5C902", "蒙师傅", "12:18"),
    ("临B3N470", "", "12:19"), ("临A7M315", "覃师傅", "12:20"), ("临B77210", "李师傅", "12:21"),
    ("临A6E087", "罗师傅", "12:23"), ("临A0W168", "", "12:24"), ("临A9F552", "莫师傅", "12:25"),
    ("临A1J734", "农师傅", "12:26"), ("临A4R619", "谢师傅", "12:28"),
]
OTHER_CARRIER = {"临A8T231": "钟师傅", "临B3N470": "蓝师傅", "临A0W168": "卢师傅"}
EXC_PLATES = ["临A11767D", "临B90881", "临A3H218", "临A6P188", "临A2K650"]


def _plate(rng: random.Random) -> str:
    prov = rng.choice(["临A", "临A", "临A", "临B", "临K", "临P"])
    letters = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    body = [str(rng.randint(0, 9)) for _ in range(5)]
    body[rng.randint(0, 2)] = rng.choice(letters)
    return prov + "".join(body)


def _fp(*parts) -> str:
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:16]


def _sc(rng: random.Random, lo=0.955, hi=0.995) -> float:
    return round(rng.uniform(lo, hi), 2)


def _canonical_scope() -> dict:
    """以公开源清单为准生成监测范围（36 个源），避免 SQLite 里残留旧版 10 源种子。"""
    from .adapters import public_sources as P
    fixture = json.loads((FIX / "lead_source.json").read_text("utf-8"))
    sources, auth_domains = [], []
    for x in P.SOURCES:
        mode = x.get("mode", "auto")
        name = x["name"]
        if x["module"] == "policy":
            col = "政策 / 通知"
            kind = "官方政策" if "官方" in (x.get("level") or "") else "行业网站"
        elif any(k in name for k in ("集团", "南海湾", "北辰投资", "星投集团", "港")):
            col, kind = "企业公开动态", "货源线索"
        elif any(k in name for k in ("园区", "生态环境", "环评")):
            col, kind = "园区 / 环评", "货源线索"
        else:
            col, kind = "招采 / 公共资源", "货源线索"
        note = ("需站方授权 / 站方法律声明禁止自动抓取，只登记不抓取" if mode == "auth"
                else "按 robots 与同站间隔只读公开栏目，不改原站")
        sources.append({"id": x["id"], "name": name, "column": col, "kind": kind, "mode": mode,
                        "on": mode != "auth", "url": x["url"], "note": note})
        if mode == "auth":
            host = x["url"].split("/")[2].lower()
            parts = host.split(".")
            dom = ".".join(parts[-2:]) if len(parts) >= 2 else host
            if dom not in auth_domains:
                auth_domains.append(dom)
    scope = dict(fixture["scope"])
    scope.setdefault("sectors", P.DEFAULT_SECTORS)
    scope.setdefault("business", P.DEFAULT_BUSINESS)
    focus = json.loads(json.dumps(P.FOCUS_PRESETS, ensure_ascii=False))
    return {"scope": scope, "sources": sources, "authDomains": auth_domains, "focus": focus}


def _sync_scope() -> None:
    """老库迁移：只在缺公开源清单里的网站时补齐；保留用户已新增/删除/改名/停用的自定义配置。"""
    from .adapters import public_sources as P
    cur = db.kv_get("lead_scope") or {}
    if not cur.get("sources"):
        db.kv_set("lead_scope", _canonical_scope())
        return
    have = {x.get("id") for x in cur["sources"]}
    deleted = set(cur.get("deleted") or [])
    missing = [x for x in P.SOURCES if x["id"] not in have and x["id"] not in deleted]
    canon = _canonical_scope()
    sc = cur.setdefault("scope", {})
    sc.setdefault("sectors", P.DEFAULT_SECTORS)
    sc.setdefault("business", P.DEFAULT_BUSINESS)
    auth = set(cur.get("authDomains") or []) | set(canon.get("authDomains") or [])
    cur["authDomains"] = sorted(auth)
    if missing:
        add_ids = {x["id"] for x in missing}
        cur["sources"] += [x for x in canon["sources"] if x["id"] in add_ids]
    if "focus" not in cur:
        cur["focus"] = canon["focus"]
    if missing or cur != db.kv_get("lead_scope"):
        db.kv_set("lead_scope", cur)


def seed(force: bool = False) -> None:
    if not force and db.one("SELECT 1 AS ok FROM users LIMIT 1"):
        _sync_scope()
        return
    if force:
        db.reset_all()
    rng = random.Random(20261222)

    db.many("INSERT INTO users VALUES(?,?,?,?,?)", USERS)
    db.x("INSERT INTO rule_versions VALUES(?,?,?,?,?)", ("RV-1", 0.95, "初值（DOC-023）", "system", db.now()))
    db.kv_set("current_user", "zx")
    db.kv_set("poc_today", TODAY)
    db.kv_set("config", {"r08_timeout_h": 8, "r03_permille": 3, "r09_pct": 5, "r01_kg": 20,
                         "sample_rate": 0.05, "sample_min": 3, "line_step": 0.02, "r22_hours": 2,
                         "expire_days": 30})

    # —— 车队（东辰）——
    known = {p: d for p, d, _ in DISPATCH_ROWS if d}
    plates = list(dict.fromkeys(EXC_PLATES + list(known.keys())))
    while len(plates) < 70:
        p = _plate(rng)
        if p not in plates and p not in OTHER_CARRIER:
            plates.append(p)
    vehicles = []
    for i, p in enumerate(plates):
        driver = known.get(p) or (rng.choice(SURNAMES) + "师傅")
        model = rng.choice(["牵引车", "牵引车", "牵引车", "自卸车"])
        cap = 35.0 if model == "牵引车" else 32.0
        vin = "LZZ5CL" + "".join(rng.choice("0123456789ABCDEFGHJKLMNPRSTUVWXYZ") for _ in range(11))
        lic = f"{rng.randint(2027, 2029)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"
        trn = f"{rng.randint(2027, 2028)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"
        ins = f"2027-{rng.randint(2, 12):02d}-{rng.randint(1, 28):02d}"
        tare = 16200 if p in EXC_PLATES else rng.randint(15950, 16450)
        vehicles.append([p, CARRIER, model, rng.choice(["自有", "自有", "挂靠"]), driver, cap, vin, lic, trn, ins, tare])
    # 资料问题集中放在非派车、非例外车辆上（第 20–35 台），便于复核
    issues = {
        20: ("vin", ""), 21: ("vin", ""), 22: ("vin", ""), 23: ("license_exp", ""), 24: ("license_exp", ""),
        25: ("license_exp", "2025-11-01"), 26: ("license_exp", "2026-12-01"), 27: ("insure_exp", "2026-12-28"),
        28: ("insure_exp", "2027-01-05"), 29: ("insure_exp", "2027-01-12"), 30: ("insure_exp", "2026-12-20"),
        31: ("transport_exp", ""), 32: ("transport_exp", "2027-01-18"), 33: ("vin", ""),
    }
    col = {"vin": 6, "license_exp": 7, "transport_exp": 8, "insure_exp": 9}
    for idx, (k, v) in issues.items():
        vehicles[idx][col[k]] = v
    db.many("INSERT INTO vehicles VALUES(?,?,?,?,?,?,?,?,?,?,?,NULL,NULL)", [tuple(v) for v in vehicles])
    vmap = {v[0]: v for v in vehicles}

    # —— 模拟运输系统：订单 ——
    db.many("INSERT INTO tms_orders VALUES(?,?,?,?,?,?,?,?,?)", [
        ("DD20261210031", PROJECT, "铝土矿", "2026-12-10 09:00", 3000, 2980, "2026-12-10", "2026-12-31", CARRIER),
        ("DD20261216088", PROJECT, "铝土矿", "2026-12-16 10:30", 6000, 3060, "2026-12-16", "2027-01-15", CARRIER),
        ("DD20261220102", PROJECT, "铝土矿", "2026-12-20 14:00", 2000, 0, "2026-12-20", "2027-01-20", CARRIER),
    ])

    # —— 12-22 回单批次：运单 + 识别结果 ——
    waybills, docs = [], []
    wb_seq = [0]

    def new_wb(plate, start, entrust="WT-2612-0102", ship="海盛 18"):
        wb_seq[0] += 1
        no = f"Y20261222{wb_seq[0]:03d}"
        waybills.append((no, "DD20261216088", plate, vmap[plate][4], CARRIER, "运输中", f"{BATCH_DATE} {start}",
                         entrust, ship, "dd", f"{BATCH_DATE} {start}"))
        return no

    def add_doc(kind, plate, at, gross, tare, net, no, scores, hint=None, image=None, print_count=0):
        doc_id = f"IMG-{len(docs) + 1:04d}"
        raw = dict(scores)
        fp = _fp(no, gross, net) if gross is not None else _fp(no, doc_id)
        docs.append((doc_id, BATCH_ID, image or f"{doc_id}.jpg", hint or plate, kind, plate, "铝土矿",
                     gross, tare, net, f"{BATCH_DATE} {at}" if at else None, no, print_count,
                     json.dumps(raw), fp))

    normal = [p for p in plates if p not in EXC_PLATES][:58]
    t0 = datetime(2026, 12, 22, 6, 0)
    zh, xh = 500, 300
    for i, p in enumerate(normal):
        lt = t0 + timedelta(minutes=8 * i + rng.randint(0, 5))
        ut = lt + timedelta(minutes=rng.randint(270, 360))
        new_wb(p, (lt - timedelta(minutes=30)).strftime("%H:%M"))
        tare_hist = vmap[p][10]
        tare_l = tare_hist + rng.randint(-40, 40)
        net_l = rng.randint(32000, 35500)
        net_u = int(round(net_l * (1 + rng.uniform(-0.0025, 0.0015))))
        tare_u = tare_l + rng.randint(-20, 20)
        zh += 1
        xh += 1
        sc_l = {k: _sc(rng) for k in ("plate", "gross", "tare", "net", "at", "no")}
        sc_u = {k: _sc(rng) for k in ("plate", "gross", "tare", "net", "at", "no")}
        add_doc("装货单", p, lt.strftime("%H:%M"), tare_l + net_l, tare_l, net_l, f"ZH-1222-{zh:04d}", sc_l)
        add_doc("卸货单", p, ut.strftime("%H:%M"), tare_u + net_u, tare_u, net_u, f"XH-1222-{xh:04d}", sc_u)
        if i == 17:  # 同一张装货单被司机发了两次：DOC-002 合并，不重复计趟
            add_doc("装货单", p, lt.strftime("%H:%M"), tare_l + net_l, tare_l, net_l, f"ZH-1222-{zh:04d}", sc_l,
                    image=f"IMG-dup-{zh}.jpg")

    hi = {"plate": 0.99, "gross": 0.97, "tare": 0.97, "net": 0.97, "at": 0.97, "no": 0.98}
    # e1 同车同日两趟
    new_wb("临A11767D", "07:40")
    new_wb("临A11767D", "15:10")
    add_doc("装货单", "临A11767D", "08:10", 48200, 16200, 32000, "ZH-1222-0418", hi)
    add_doc("装货单", "临A11767D", "15:40", 50700, 16200, 34500, "ZH-1222-0461", dict(hi, gross=0.98, tare=0.98, net=0.98))
    add_doc("卸货单", "临A11767D", "13:05", 48260, 16200, 32060, "XH-1222-0233", dict(hi, gross=0.96, tare=0.96, net=0.96))
    add_doc("卸货单", "临A11767D", "20:35", 50620, 16200, 34420, "XH-1222-0287", dict(hi, gross=0.93, tare=0.93, net=0.93, at=0.95))
    # e2 两端净重差偏大
    new_wb("临B90881", "08:30")
    add_doc("装货单", "临B90881", "09:02", 49300, 16200, 33100, "ZH-1222-0425", dict(hi, gross=0.96, tare=0.96, net=0.96))
    add_doc("卸货单", "临B90881", "14:10", 49000, 16200, 32800, "XH-1222-0241", dict(hi, gross=0.95, tare=0.95, net=0.95))
    # e3 缺卸货单
    new_wb("临A3H218", "09:55")
    add_doc("装货单", "临A3H218", "10:26", 50800, 16200, 34600, "ZH-1222-0437", dict(hi, gross=0.96, tare=0.96, net=0.96))
    # e4 卸货单模糊（车牌也看不清，靠上传人所属车辆归组）
    new_wb("临A6P188", "10:45")
    add_doc("装货单", "临A6P188", "11:15", 49600, 16200, 33400, "ZH-1222-0444", hi)
    add_doc("卸货单", None, "16:20", None, None, None, "XH-1222-0259",
            {"plate": 0.42, "gross": 0.45, "tare": 0.45, "net": 0.45, "at": 0.66, "no": 0.71}, hint="临A6P188")
    # e5 卸货单重量看不清
    new_wb("临A2K650", "12:18")
    add_doc("装货单", "临A2K650", "12:48", 51000, 16200, 34800, "ZH-1222-0452", dict(hi, plate=0.98))
    add_doc("卸货单", "临A2K650", "17:52", None, None, None, "XH-1222-0266",
            {"plate": 0.98, "gross": 0.55, "tare": 0.55, "net": 0.55, "at": 0.68, "no": 0.74})

    db.many("INSERT INTO tms_waybills VALUES(?,?,?,?,?,?,?,?,?,?,?)", waybills)
    db.many("INSERT INTO recognized_docs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", docs)

    # —— 上周（12-14 至 12-20）确认记录 + 运单 + 应付明细 ——
    _seed_history(rng, plates, vmap)

    # —— 货源 / 政策快照 ——
    _seed_snapshots()
    _seed_monitor()
    seed_integration()
    db.audit("system", "seed", "种子数据", "", {"vehicles": len(vehicles), "batch_docs": len(docs)})


# 联调运单（DD-POC-36）：按甲方 1217 真磅单上的车牌与地点在模拟运输系统里建运输中运单，供真流程配对。
# 临A16500D（田东百矿回程装货）故意不建运单，用来验证「找不到运输中运单」拦截。
INTEGRATION_ORDERS = [
    ("DD20261028015", "铝土矿 · 南海湾港海港市码头→田东锦鑫", "铝土矿", "2026-10-28 09:00", 35, 35, "2026-10-28", "2026-11-30", CARRIER),
    ("DD20261201021", "铝土矿 · 海港市→隆安和泰", "铝土矿", "2026-12-01 09:00", 35, 35, "2026-12-01", "2026-12-31", CARRIER),
]
INTEGRATION_WAYBILLS = [
    ("Y20261030001", "DD20261028015", "临A00215D", "覃师傅", CARRIER, "运输中", "2026-10-30 20:30", None, None, "dd", "2026-10-30 20:30"),
    ("Y20261204001", "DD20261201021", "临B35382D", "韦师傅", CARRIER, "运输中", "2026-12-04 08:00", None, None, "dd", "2026-12-04 08:00"),
]
INTEGRATION_VEHICLES = [
    ("临A00215D", CARRIER, "牵引车", "自有", "覃师傅", 35.0, "LZZ5CLVB1PA215001", "2028-03-01", "2027-09-01", "2027-06-01", 17030),
    ("临B35382D", CARRIER, "牵引车", "自有", "韦师傅", 35.0, "LZZ5CLVB3PA382002", "2028-05-01", "2027-10-01", "2027-07-01", 17500),
    ("临A16500D", CARRIER, "牵引车", "挂靠", "黄师傅", 35.0, "LZZ5CLVB5PA165003", "2028-01-01", "2027-08-01", "2027-05-01", 17050),
]



# —— 维保数据到位 / 演练样例 / 绕车检查（v0.27 · VEH-009–VEH-013）——
MAINT_DATA_ITEMS = [
    ("MD-01", "原始维修工单 / 结算清单", 1, "待甲方下月提供", "星港物流业务方", "下月（2027-01）", "需含配件名称、规格、数量、单价、工时、维修单位、日期、车牌、里程"),
    ("MD-02", "维修照片（换件 / 损坏部位）", 1, "待甲方下月提供", "星港物流业务方", "下月（2027-01）", "需原始照片，能对应工单与车辆损坏部位"),
    ("MD-03", "车辆运行里程台账", 1, "待甲方下月提供", "星港物流业务方 / 车队", "下月（2027-01）", "用于评估磨损与里程关联（刹车片等）"),
    ("MD-04", "车辆检测 / 评定表", 1, "待甲方下月提供", "星港物流业务方", "下月（2027-01）", "整理好的检测表等档案数据"),
    ("MD-05", "维保工单汇总表与配件价格", 1, "待甲方下月提供", "星港物流业务方", "下月（2027-01）", "整理好的车辆维修表等档案数据；含配件价格 / 质保信息更佳"),
]
# 5 条演练样例（source='演练样例'，仅演示字段与事实校验，不混入真实到位）
MAINT_RECORDS = [
    ("MR-001", "临A60301D", "2026-11-08", 182000, "二级维护", "更换刹车片、轮毂保养", "刹车片×1副", 1860.0,
     "新宁市柳汽服务站", "演练样例", "结算单_001.jpg", "换件后照片×1", "system", "2026-12-26 09:00:00", "字段完整、里程正常（演练样例）"),
    ("MR-002", "临A60302D", "2026-11-15", None, "修理", "更换轮胎", "轮胎×2", 3200.0,
     "海港市轮胎店", "演练样例", "维修单_002.jpg", None, "system", "2026-12-26 09:00:00", "缺里程、缺照片（演练样例）"),
    ("MR-003", "临A60301D", "2026-11-28", 179500, "修理", "更换雨刮", "雨刮片×2", 120.0,
     "路边维修店", "演练样例", "收据_003.jpg", "维修照片×1", "system", "2026-12-26 09:00:00", "里程比上一条 182000 低（演练样例）"),
    ("MR-004", "临A60303D", "2026-12-28", 98000, "检测", "二级维护竣工检测", "—", 500.0,
     "检测站", "演练样例", None, None, "system", "2026-12-26 09:00:00", "日期晚于当前、缺单据、缺照片（演练样例）"),
    ("MR-005", "临A60304D", "2026-12-05", 121000, "换件", "更换空调滤芯", "空调滤芯×1", 85.0,
     "服务站", "演练样例", "工单_005.jpg", "换件照片×1", "system", "2026-12-26 09:00:00", "字段完整、里程正常（演练样例）"),
]
WALKAROUND_CHECKS = [
    ("WA-001", "临A60301D", "韦师傅", "2026-12-24 06:40", 4, "正常", "", "已初标", "system", "2026-12-24 06:45", "辅助初标，待人工确认；出车前绕车检查拍照流程不变"),
    ("WA-002", "临A60302D", "潘师傅", "2026-12-24 06:50", 4, "车损", "右前保险杠可见擦碰（辅助初标，待人工确认）", "已初标", "system", "2026-12-24 06:55", "辅助初标，待人工确认；出车前绕车检查拍照流程不变"),
    ("WA-003", "临A60303D", "覃师傅", "2026-12-24 07:00", 3, "待人工确认", "", "待初标", None, None, "司机已按原流程拍照上传，待图片初标辅助"),
    ("WA-004", "临A60304D", "蒙师傅", "2026-12-24 07:20", 4, "待人工确认", "", "待初标", None, None, "司机已按原流程拍照上传，待图片初标辅助"),
]


def seed_maint() -> None:
    """幂等：维保数据到位台账（真实数据待甲方下月提供）、演练样例与绕车检查记录。"""
    if not db.one("SELECT 1 AS x FROM maint_data_items LIMIT 1"):
        db.many("INSERT OR IGNORE INTO maint_data_items VALUES(?,?,?,?,?,?,?)", MAINT_DATA_ITEMS)
    if not db.one("SELECT 1 AS x FROM maint_records LIMIT 1"):
        db.many("INSERT OR IGNORE INTO maint_records VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", MAINT_RECORDS)
    if not db.one("SELECT 1 AS x FROM walkaround_checks LIMIT 1"):
        db.many("INSERT OR IGNORE INTO walkaround_checks VALUES(?,?,?,?,?,?,?,?,?,?,?)", WALKAROUND_CHECKS)


def seed_integration() -> None:
    """幂等：已有库启动时也补上联调运单与车辆。"""
    for r in INTEGRATION_ORDERS:
        db.x("INSERT OR IGNORE INTO tms_orders VALUES(?,?,?,?,?,?,?,?,?)", r)
    for r in INTEGRATION_WAYBILLS:
        db.x("INSERT OR IGNORE INTO tms_waybills VALUES(?,?,?,?,?,?,?,?,?,?,?)", r)
    for r in INTEGRATION_VEHICLES:
        db.x("INSERT OR IGNORE INTO vehicles VALUES(?,?,?,?,?,?,?,?,?,?,?,NULL,NULL)", r)
    db.x("INSERT OR IGNORE INTO users VALUES(?,?,?,?,?)", next(u for u in USERS if u[0] == "hr"))
    db.x("INSERT OR IGNORE INTO users VALUES(?,?,?,?,?)", next(u for u in USERS if u[0] == "pc"))
    db.x("INSERT OR IGNORE INTO users VALUES(?,?,?,?,?)", next(u for u in USERS if u[0] == "yy"))
    db.x("UPDATE users SET perms=? WHERE id='sc'", (next(u for u in USERS if u[0] == "sc")[4],))
    db.x("UPDATE users SET perms=? WHERE id='admin'", (ALL_PERMS,))
    seed_match()
    seed_maint()
    seed_scenes()
    from . import simdata
    simdata.ensure()


def seed_scenes() -> None:
    """幂等：调度与协同历史数据（US-P0-37）：1 条已成交的应急发单。"""
    if not db.one("SELECT 1 AS x FROM spot_orders LIMIT 1"):
        db.x("INSERT OR IGNORE INTO spot_orders(spot_id,mode,origin,dest,cargo,tons,load_at,price_cap,reason,note,status,"
             "created_by,created_at,driver_plate,driver_name,deal_price,deal_at,draft_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
             ("SPT-20261227-0001", "抢单", "海港市码头", "新宁市江南", "铝土矿", 32.0, "2026-12-27 14:00", 58.0,
              "临时加量 1 车，现有排班接不上", "演示历史：已成交", "已接单", "sc", "2026-12-27 10:20:00",
              "临A60305D", "黄师傅", 58.0, "2026-12-27 10:26:00", ""))
        db.x("INSERT OR IGNORE INTO spot_offers(offer_id,spot_id,plate,driver,carrier,kind,price,eta_min,status,at,note)"
             " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
             ("SOF-20261227-0001", "SPT-20261227-0001", "临A60305D", "黄师傅", "星港物流自营", "抢单", 58.0, 40,
              "已中标", "2026-12-27 10:23:00", "先到先得"))


# 车货匹配（DD-POC-65 / DD-POC-74）：自有车队 55 台（2026-12-26 用户确认；仅 5 台按原表建档可测，50 台待车队收集）。
# 承运商近 30 天运单在模拟运输系统里。东辰本线路历史只放 12-13 之前，不进对账周（12-14 至 12-20）。
# 三家「-测试」承运商为演练数据。
OWN = "星港物流自营"
OWN_FLEET_N = 55
MOCK_DRIVER_SURNAMES = "梁陆莫农谢甘钟蓝卢廖唐何周吴邓雷龙谭苏"
MATCH_CARRIERS = [
    (OWN, "自营", OWN_FLEET_N, "新宁市", "车队台账 55 台（原表 5 台 + 演示假数据 50 台，待车队真实信息替换）"),
    (CARRIER, "承运商", 70, "海港市", "模拟运输系统"),
    ("宏润", "承运商", 30, "临海市", "模拟运输系统"),
    ("承运商C-测试", "承运商", 40, "海港市", "模拟运输系统（演练）"),
    ("承运商D-测试", "承运商", 25, "新宁市", "模拟运输系统（演练）"),
    ("承运商E-测试", "承运商", 12, "河川市", "模拟运输系统（演练）"),
]
OWN_VEHICLES = [
    ("临A60301D", OWN, "柳汽牵引车", "自有", "韦师傅", 32.0, "LGCL6EV31PA603011", "2028-06-01", "2027-11-01", "2027-08-01", 16800),
    ("临A60302D", OWN, "柳汽牵引车", "自有", "潘师傅", 32.0, "LGCL6EV33PA603022", "2028-06-01", "2027-11-01", "2027-08-01", 16820),
    ("临A60303D", OWN, "柳汽牵引车", "自有", "覃师傅", 32.0, "LGCL6EV35PA603033", "2028-06-01", "2027-11-01", "2027-08-01", 16790),
    ("临A60304D", OWN, "陕汽牵引车", "自有", "蒙师傅", 32.0, "LZGJL4V48PX604044", "2028-07-01", "2027-12-01", "2027-09-01", 17100),
    ("临A60305D", OWN, "陕汽牵引车", "自有", "黄师傅", 32.0, "LZGJL4V40PX604055", None, "2027-12-01", "2027-09-01", 17080),
]
MATCH_ORDERS = [
    ("DD20261120201", "煤炭 · 海港市码头→都安", "煤炭", "2026-11-20 09:00", 9000, 9000, "2026-11-20", "2026-12-31", "承运商C-测试"),
    ("DD20261201205", "煤炭 · 海港市码头→都安", "煤炭", "2026-12-01 09:00", 5000, 3200, "2026-12-01", "2027-01-10", "承运商C-测试"),
    ("DD20261121203", "煤炭 · 海港市码头→都安", "煤炭", "2026-11-21 09:00", 4000, 4000, "2026-11-21", "2026-12-31", "承运商D-测试"),
    ("DD20261122204", "煤炭 · 海港市→田东锦鑫", "煤炭", "2026-11-22 09:00", 3000, 3000, "2026-11-22", "2026-12-31", "承运商D-测试"),
    ("DD20261123206", "煤炭 · 海港市码头→都安", "煤炭", "2026-11-23 09:00", 1500, 1500, "2026-11-23", "2026-12-31", "承运商E-测试"),
    ("DD20261123207", "煤炭 · 海港市→田东锦鑫", "煤炭", "2026-11-23 09:00", 2000, 2000, "2026-11-23", "2026-12-12", CARRIER),
    ("DD20261125208", "煤炭 · 海港市码头→都安", "煤炭", "2026-11-25 09:00", 600, 600, "2026-11-25", "2026-12-31", OWN),
]
# (承运商, 订单, 起, 止(含), 趟数, 车数, 结算单价, 异常趟数)
MATCH_RUNS = [
    ("承运商C-测试", "DD20261120201", "2026-11-24", "2026-12-23", 120, 14, 52.0, 2),
    ("承运商D-测试", "DD20261121203", "2026-11-24", "2026-12-23", 60, 7, 53.0, 1),
    ("承运商D-测试", "DD20261122204", "2026-11-24", "2026-12-23", 40, 5, 53.5, 0),
    ("承运商E-测试", "DD20261123206", "2026-11-24", "2026-12-23", 25, 3, 54.0, 0),
    (CARRIER, "DD20261123207", "2026-11-24", "2026-12-12", 30, 6, 50.5, 0),
    (OWN, "DD20261125208", "2026-11-25", "2026-12-20", 18, 3, 58.0, 0),
]


def _roster_rows() -> list[tuple]:
    """55 台车队台账：5 台按原表建档（临A60301D–05D）+ 50 台演示假数据（临A60306D–55D，待车队真实信息替换）。

    假数据分布（固定规则、无随机，方便复核）：
      06–11 车型不符（载货车）6 台；12–17 载重不足（28 吨）6 台；
      18–21 缺行驶证 4 台；22–25 道路运输证过期 4 台；
      26–50 今日运输中 25 台；51–55 今日空闲 5 台（进候选与评分）。
    假数据只用于演示漏斗与评分，真实档案到位后整表替换并重算。
    """
    busy = {"临A60304D"}
    rows = []
    for i in range(1, OWN_FLEET_N + 1):
        plate = f"临A603{i:02d}D"
        if i <= len(OWN_VEHICLES):
            v = OWN_VEHICLES[i - 1]
            rows.append((plate, OWN, 1, "运输中" if plate in busy else "空闲", "未接入",
                         "已建档：按甲方原表参数与证照", v[2], v[4], v[5], v[7], v[8], "原表建档"))
            continue
        driver = MOCK_DRIVER_SURNAMES[(i * 3) % len(MOCK_DRIVER_SURNAMES)] + "师傅"
        model, cap, lic, tr, st = "柳汽牵引车", 32.0, "2028-05-31", "2027-10-31", "空闲"
        if 6 <= i <= 11:
            model = "乘龙载货车"
        elif 12 <= i <= 17:
            cap = 28.0
        elif 18 <= i <= 21:
            lic = None
        elif 22 <= i <= 25:
            tr = "2026-11-30"
        elif 26 <= i <= 50:
            st = "运输中"
            model = "柳汽牵引车" if i % 2 == 0 else "陕汽牵引车"
        else:
            model = "柳汽牵引车" if i % 2 == 0 else "陕汽牵引车"
        rows.append((plate, OWN, 1, st, "未接入", "演示假数据（待车队真实信息替换）",
                     model, driver, cap, lic, tr, "演示假数据"))
    return rows


def seed_match() -> None:
    """幂等：已有库启动时也补上车货匹配要用的承运商、55 台车队台账、近 30 天运单与应付明细。"""
    _seed_match_core()
    db.x("UPDATE carriers SET fleet_n=?, source=? WHERE name=?", (OWN_FLEET_N, MATCH_CARRIERS[0][4], OWN))
    stale = (not db.one("SELECT 1 AS x FROM fleet_roster LIMIT 1")
             or db.one("SELECT 1 AS x FROM fleet_roster WHERE source IS NULL OR source='待收集' LIMIT 1") is not None)
    if stale:
        db.x("DELETE FROM fleet_roster")
        db.many("INSERT OR IGNORE INTO fleet_roster VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", _roster_rows())


def _seed_match_core() -> None:
    if db.one("SELECT 1 AS x FROM carriers LIMIT 1"):
        return
    rng = random.Random(20261225)
    db.many("INSERT OR IGNORE INTO carriers VALUES(?,?,?,?,?)", MATCH_CARRIERS)
    db.many("INSERT OR IGNORE INTO vehicles VALUES(?,?,?,?,?,?,?,?,?,?,?,NULL,NULL)", OWN_VEHICLES)
    db.many("INSERT OR IGNORE INTO tms_orders VALUES(?,?,?,?,?,?,?,?,?)", MATCH_ORDERS)
    wbs, pays, seq = [], [], {}
    own_plates = [v[0] for v in OWN_VEHICLES[:3]]
    for carrier, order, d0, d1, n, nv, price, bad in MATCH_RUNS:
        plates = own_plates if carrier == OWN else [_plate(rng) for _ in range(nv)]
        drivers = {p: rng.choice(SURNAMES) + "师傅" for p in plates}
        days = (datetime.fromisoformat(d1) - datetime.fromisoformat(d0)).days + 1
        bad_idx = set(rng.sample(range(n), bad))
        for i in range(n):
            d = datetime.fromisoformat(d0) + timedelta(days=i * days // n)
            dk = d.strftime("%Y%m%d")
            seq[dk] = seq.get(dk, 0) + 1
            no = f"YM{dk}{seq[dk]:03d}"
            p = plates[i % len(plates)]
            drv = next(v[4] for v in OWN_VEHICLES if v[0] == p) if carrier == OWN else drivers[p]
            status = "异常" if i in bad_idx else "已完成"
            wbs.append((no, order, p, drv, carrier, status, f"{d:%Y-%m-%d} {rng.randint(6, 18):02d}:{rng.randint(0, 59):02d}",
                        None, None, "seed", f"{d:%Y-%m-%d} 06:00"))
            if status == "已完成":
                kg = rng.randint(31500, 34800)
                pays.append((no, 1, round(kg / 1000 * (price + rng.choice([-0.5, 0, 0, 0.5])), 2), kg))
    # 自有车今天一台在运输中（不计入可用）
    wbs.append(("YM20261224001", "DD20261125208", "临A60304D", "蒙师傅", OWN, "运输中", f"{TODAY} 07:20", None, None,
                "seed", f"{TODAY} 07:00"))
    db.many("INSERT OR IGNORE INTO tms_waybills VALUES(?,?,?,?,?,?,?,?,?,?,?)", wbs)
    db.many("INSERT OR IGNORE INTO tms_payables VALUES(?,?,?,?)", pays)


def _seed_history(rng: random.Random, plates: list[str], vmap: dict) -> None:
    ships = ["海盛 18", "远航 7", "临海 12"]
    confs, wbs, pays, reph, samples = [], [], [], [], []
    d0 = datetime(2026, 12, 14)
    ledger_keys = []
    for day in range(7):
        d = d0 + timedelta(days=day)
        ds = d.strftime("%Y-%m-%d")
        dk = d.strftime("%m%d")
        n = rng.randint(54, 64)
        day_plates = rng.sample(plates, n)
        entrust = f"WT-2612-{91 + day // 2:04d}"
        ship = ships[day % 3]
        auto_ids = []
        batch = f"B-2026{dk}"
        for k, p in enumerate(day_plates):
            wb = f"Y2026{dk}{k + 1:03d}"
            tare = vmap[p][10] + rng.randint(-40, 40)
            net_l = rng.randint(32000, 35500)
            net_u = int(round(net_l * (1 + rng.uniform(-0.0028, 0.0018))))
            tare_u = tare + rng.randint(-20, 20)
            settle, src = (net_u, "卸货单") if net_u < net_l else (net_l, "装货单")
            roll = rng.random()
            tier, edits, reason, who, minutes = "可确认", None, None, "hd", round(rng.uniform(0.2, 0.6), 1)
            if roll < 0.065:
                tier = "需复核"
                who = "zx" if rng.random() < 0.4 else "hd"
                minutes = round(rng.uniform(3, 12), 1)
                if rng.random() < 0.55:
                    reason = rng.choices(["识别错", "票面错", "其他"], [0.7, 0.25, 0.05])[0]
                    edits = json.dumps({"field": "卸货单净重", "from": net_u + rng.choice([-10, 10, 20]), "to": net_u})
            elif roll < 0.092:
                tier = "需复核"
                who = "hd"
                minutes = round(rng.uniform(15, 40), 1)
                reph.append((batch, f"{batch}-{k + 1:03d}", p, ds, "卸货单模糊", "hd", f"{ds} 20:00"))
            trip_id = f"{batch}-{k + 1:03d}"
            if tier == "可确认":
                auto_ids.append((trip_id, p))
            confs.append((batch, trip_id, wb, p, ds, entrust, ship, tare + net_l, tare, net_l, tare_u + net_u, tare_u,
                          net_u, settle, src, json.dumps([f"ZH-{dk}-{k:04d}", f"XH-{dk}-{k:04d}"]), tier, edits, reason,
                          who, f"{ds} 21:{rng.randint(0, 59):02d}:00", minutes, 0, None))
            wbs.append((wb, "DD20261210031" if day < 3 else "DD20261216088", p, vmap[p][4], CARRIER, "已完成",
                        f"{ds} 07:00", entrust, ship, "dd", f"{ds} 07:00"))
            pays.append((wb, 1, round(settle / 1000 * 58.0, 2), settle))
            ledger_keys.append((wb, p, ds, net_l, net_u, settle))
        m = max(3, math.ceil(len(auto_ids) * 0.05))
        for trip_id, p in random.Random(batch).sample(auto_ids, m):
            samples.append((batch, trip_id, p, "通过", "", "zg", f"{ds} 22:30"))
    # 运输系统应付明细：一趟未匹配计费规则、预计运费 0（RECON-011）
    bad = rng.randrange(len(pays))
    pays[bad] = (pays[bad][0], 0, 0.0, pays[bad][3])

    db.many("INSERT INTO confirmations(batch_id, trip_id, waybill_no, plate, date, entrust_no, ship, load_gross_kg,"
            " load_tare_kg, load_net_kg, unload_gross_kg, unload_tare_kg, unload_net_kg, settle_kg, settle_from,"
            " weigh_nos, tier, edits, reason, confirmer, confirmed_at, handle_min, needs_review, draft_id)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", confs)
    db.many("INSERT INTO tms_waybills VALUES(?,?,?,?,?,?,?,?,?,?,?)", wbs)
    db.many("INSERT INTO tms_payables VALUES(?,?,?,?)", pays)
    db.many("INSERT INTO rephotos(batch_id, trip_id, plate, date, reason, notified_by, at) VALUES(?,?,?,?,?,?,?)", reph)
    db.many("INSERT INTO samples(batch_id, trip_id, plate, result, note, by_user, at) VALUES(?,?,?,?,?,?,?)", samples)

    # 承运商对账表：按承运商自己的台账填，带几处常见错误（由对账规则去发现）
    period = f"{WEEK[0]}~{WEEK[1]}"
    stmt = []
    pick = random.Random(77)
    idx_trunc, idx_wrong_end, idx_plate, idx_omit = pick.sample(range(len(ledger_keys)), 4)
    for i, (wb, p, ds, nl, nu, settle) in enumerate(ledger_keys):
        if i == idx_omit:
            continue
        t = round(settle / 1000, 2)
        plate = p
        if i == idx_trunc:
            t = math.floor(settle / 100) / 10
        elif i == idx_wrong_end:
            t = round(max(nl, nu) / 1000, 2)
        elif i == idx_plate:
            plate = p[:-1] + ("8" if p[-1] != "8" else "6")
        stmt.append((period, plate, ds, wb, t))
    stmt.append((period, plates[40], "2026-12-19", None, 33.50))
    db.many("INSERT INTO carrier_statements(period, plate, date, waybill_no, settle_t) VALUES(?,?,?,?,?)", stmt)


LEAD_STATE = {
    "LD-01": ({"status": "重新发布", "addenda": 0}, {"status": "流拍", "addenda": 0}),
    "LD-02": ({"status": "招标中", "addenda": 0}, {"status": "招标中", "addenda": 1}),
    "LD-03": ({"status": "施工招标", "addenda": 0}, {"status": "施工招标", "addenda": 0}),
    "LD-04": (None, {"status": "环评受理", "addenda": 0}),
    "LD-05": ({"status": "环评受理", "addenda": 0}, {"status": "环评受理", "addenda": 0}),
    "LD-06": ({"status": "已截止", "addenda": 0}, {"status": "已截止", "addenda": 0}),
    "LD-07": ({"status": "已截止", "addenda": 0}, {"status": "已截止", "addenda": 0}),
    "LD-08": ({"status": "已截止", "addenda": 0}, {"status": "已截止", "addenda": 0}),
}
POLICY_VALID_TO = {"PL-08": "2025-12-31"}


def _seed_monitor() -> None:
    from .modules import market
    db.many("INSERT INTO watches(user_id, module, word, created_at) VALUES(?,?,?,?)",
            [(u, m, w, f"{BATCH_DATE} 09:00:00") for u, m, w in WATCHES])
    db.kv_set("market_asof", {"lead": BATCH_DATE, "policy": BATCH_DATE})
    market.seed_events(f"{BATCH_DATE} 06:30:00")
    for module in ("policy", "lead"):
        for period in ("monthly", "weekly", "daily"):
            market.make_report(module, period, f"{TODAY} 07:30:00")


TEST_PINS = [
    ("zx", "今天回单批次"), ("dd", "把 12:30 这批开单排进系统"), ("dz", "东辰上周对账"), ("zg", "抽检审核周报"),
    ("cg", "车辆缺件和到期"),
    ("sc", "海港市码头到都安，煤炭 32 吨，回程不确定，七成有货"), ("sc", "五车两路线可研利润"),
    ("sc", "近期有什么新货源"), ("sc", "最近政策有什么变化"),
    ("admin", "今天回单批次"), ("admin", "把 12:30 这批开单排进系统"), ("admin", "东辰上周对账"), ("admin", "车辆缺件和到期"),
    ("admin", "海港市码头到都安，煤炭 32 吨，回程不确定，七成有货"), ("admin", "五车两路线可研利润"),
    ("admin", "最近政策有什么变化"), ("admin", "近期有什么新货源"),
    ("sc", "海港市码头到都安的煤炭，这个月要运1万吨，运价58，接得住吗"), ("yy", "田东锦鑫2万吨一个月运完，要配多少台车"),
]


def seed_board() -> None:
    """看板测试内容：按各岗位真实走一遍提问 → 钉住，标「测试」。只在启动演练库时调用，测试库不调用。"""
    from . import orchestrator as O
    for uid, q in TEST_PINS:
        t = O.ask(uid, q)
        if t["envelope"] and not t.get("ask"):
            O.pin(uid, t["task_id"], t["turn_id"], tag="测试")


def _seed_snapshots() -> None:
    lead = json.loads((FIX / "lead_source.json").read_text("utf-8"))
    rows = []
    for it in lead["items"]:
        it = dict(it)
        it.pop("change", None)
        prev, curr = LEAD_STATE[it["id"]]
        if prev is not None:
            rows.append(("prev", it["id"], json.dumps(dict(it, **prev), ensure_ascii=False)))
        rows.append(("curr", it["id"], json.dumps(dict(it, **curr), ensure_ascii=False)))
    db.many("INSERT INTO lead_snapshots VALUES(?,?,?)", rows)
    db.kv_set("lead_scope", _canonical_scope())

    pol = json.loads((FIX / "policy_source.json").read_text("utf-8"))
    rows = []
    for it in pol["items"]:
        it = dict(it)
        it.pop("change", None)
        it["valid_to"] = POLICY_VALID_TO.get(it["id"])
        it["attachments"] = 0
        if it["id"] != "PL-01":
            rows.append(("prev", it["id"], json.dumps(it, ensure_ascii=False)))
        rows.append(("curr", it["id"], json.dumps(it, ensure_ascii=False)))
    db.many("INSERT INTO policy_snapshots VALUES(?,?,?)", rows)
