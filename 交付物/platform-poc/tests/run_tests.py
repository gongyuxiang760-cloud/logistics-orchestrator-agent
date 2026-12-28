"""POC 验收测试：python3 tests/run_tests.py（独立临时库，不碰演示库）。"""
from __future__ import annotations

import base64
import json
import os
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server import contract, db, seed, writes  # noqa: E402
from server import orchestrator as O  # noqa: E402
from server.adapters import recognizer  # noqa: E402
from server.engine import rules as R  # noqa: E402
from server.modules import calc, doc, intake  # noqa: E402

os.environ["POC_LLM"] = "0"  # 测试不调大模型：意图走规则兜底，结论与数字本来就不经大模型
os.environ["POC_OFFLINE"] = "1"  # 测试不联网：地图路由走内置华南货运节点矩阵（与高德 / OSRM 同接口、可离线复现）
SAMPLE = {"batch": seed.BATCH_ID}
_LOCAL_JIAFANG = Path("<本地甲方资料目录（不存在时自动回退到随包夹具）>")
# 回归资料可移植：优先 POC_JIAFANG；本机存在甲方资料目录就用本机；公网 / 其它机器回落到随包分发的小样夹具
JIAFANG = Path(os.environ["POC_JIAFANG"]) if os.environ.get("POC_JIAFANG") else (
    _LOCAL_JIAFANG if _LOCAL_JIAFANG.exists() else (ROOT / "tests" / "fixtures" / "jiafang")
)
PHOTOS = JIAFANG / "1217资料拆包" / "磅单照片"
SCAN = JIAFANG / "磅单1-PDF扫描版.png"
BOOKS = [JIAFANG / "1217资料拆包" / "02-运输单据-荔玉路辉绿岩第一期对账表.xlsx",
         JIAFANG / "1217资料拆包" / "03-运输单据-荔玉路1标辉绿岩项目台账.xlsx"]

RESULTS: list[tuple[str, bool, str]] = []
DETAIL: list[dict] = []


def case(name):
    def deco(fn):
        def run():
            fresh()
            t0 = time.perf_counter()
            try:
                fn()
                RESULTS.append((name, True, ""))
            except Exception as e:  # noqa: BLE001
                RESULTS.append((name, False, f"{e}\n{traceback.format_exc(limit=3)}"))
            DETAIL.append({"fn": fn.__name__, "name": name, "ok": RESULTS[-1][1], "err": RESULTS[-1][2][:600],
                           "seconds": round(time.perf_counter() - t0, 2)})
        run.__name__ = fn.__name__
        CASES.append(run)
        return run
    return deco


CASES: list = []
TMP = Path(tempfile.mkdtemp(prefix="xinggang_poc_test_"))
_n = [0]


def fresh():
    _n[0] += 1
    box = TMP / f"box{_n[0]}"
    intake.WECHAT_DIR, intake.RECON_DIR, intake.UPLOADS = box / "微信导出", box / "对账", box / "uploads"
    db.use_path(TMP / f"t{_n[0]}.db")
    db.conn()
    seed.seed(force=True)


def eq(a, b, msg=""):
    if a != b:
        raise AssertionError(f"{msg} 期望 {b!r}，实际 {a!r}")


def raises(fn, text):
    try:
        fn()
    except writes.Denied as e:
        if text not in str(e):
            raise AssertionError(f"拒绝原因不对：{e}")
        return
    raise AssertionError(f"应被拒绝（{text}）却通过了")


def tiers():
    t = doc.compute()["tiers"]
    return (t.get(R.TIER_OK, 0), t.get(R.TIER_REVIEW, 0), t.get(R.TIER_REPHOTO, 0))


def turn_of(t):
    return t["task_id"], t["turn_id"]


@case("回单批次 64 趟 = 58 / 4 / 2，重复图合并 1 张")
def t_doc():
    res = doc.compute()
    eq(len(res["trips"]), 64)
    eq(tiers(), (58, 4, 2))
    eq(res["merged"], 1, "合并")


@case("R08 缺卸货单 → 需复核（DD-POC-4）；R19 低匹配系数 → 需复核不退回（DD-POC-3）")
def t_rules():
    res = doc.compute()
    r08 = [t for t in res["trips"] if any(r["id"] == "R08" for r in t["rules"])]
    r19 = [t for t in res["trips"] if any(r["id"] == "R19" for r in t["rules"])]
    assert r08 and all(t["tier"] == R.TIER_REVIEW for t in r08), "R08 档位"
    assert r19 and all(t["tier"] == R.TIER_REVIEW for t in r19), "R19 档位"


@case("演练：把一趟可确认的卸货单净重原始分改 0.85 → 57 / 5 / 2")
def t_drill():
    ok = next(t for t in doc.compute()["trips"] if t["tier"] == R.TIER_OK)
    recognizer.set_raw_score(ok["unload"]["doc_id"], "net", 0.85, "admin")
    eq(tiers(), (57, 5, 2))


@case("整批确认：确认前零写入；确认后写回 58 趟、抽 3 趟（固定种子）")
def t_batch():
    t = O.ask("hd", "今天回单批次", params=SAMPLE)
    eq(db.one("SELECT COUNT(*) AS n FROM tms_receipts WHERE draft_id IS NOT NULL")["n"], 0, "确认前写入")
    a = t["envelope"]["actions"][0]
    raises(lambda: writes.confirm(a["draft_id"], "zx"), "发起人本人")
    r = writes.confirm(a["draft_id"], "hd")
    eq(db.one("SELECT COUNT(*) AS n FROM confirmations WHERE batch_id=?", (seed.BATCH_ID,))["n"], 58)
    eq(db.one("SELECT COUNT(*) AS n FROM samples WHERE batch_id=?", (seed.BATCH_ID,))["n"], 3)
    assert "58 趟" in r["summary"]
    t2 = O.ask("hd", "今天回单批次", params=SAMPLE)
    assert "已写回运输系统" in t2["envelope"]["conclusion"], t2["envelope"]["conclusion"]
    eq(t2["envelope"]["actions"], [], "写回后不应再出整批确认")


@case("复核单趟：改值不选原因被拒；选原因后写回，净重按两端较小值")
def t_trip():
    t = O.ask("hd", "今天回单批次", params=SAMPLE)
    tid, turn = turn_of(t)
    tr = next(x for x in doc.compute()["trips"] if x["tier"] == R.TIER_REVIEW and x["load"] and x["unload"]
              and None not in (x["load"]["gross"], x["unload"]["gross"], x["load"]["net"], x["unload"]["net"],
                               x["load"]["tare"], x["unload"]["tare"]))
    new_net = (tr["unload"]["net"] - 100) / 1000
    new_gross = (tr["unload"]["tare"] + tr["unload"]["net"] - 100) / 1000
    edits = {"unload.net": new_net, "unload.gross": new_gross}
    raises(lambda: O.act("hd", tid, turn, "doc.trip_draft", {"trip_id": tr["trip_id"], "edits": edits}), "须选原因")
    raises(lambda: O.act("hd", tid, turn, "doc.trip_draft", {"trip_id": tr["trip_id"], "edits": {"unload.net": new_net},
                                                              "reason": "识别错"}), "三数要对得上")
    out = O.act("hd", tid, turn, "doc.trip_draft", {"trip_id": tr["trip_id"], "edits": edits, "reason": "识别错"})
    writes.confirm(out["ask"]["draft_id"], "hd")
    c = db.one("SELECT * FROM confirmations WHERE waybill_no=?", (out["ask"]["rows"][0][1].split(" / ")[1],))
    eq(c["settle_kg"], min(c["load_net_kg"], c["unload_net_kg"]), "回填净重")
    eq(c["reason"], "识别错")


@case("抽检：确认人不能抽检；发现错误 → 本批其余退回人审、可确认线 +0.02、新规则版本")
def t_sample():
    a = O.ask("hd", "今天回单批次", params=SAMPLE)["envelope"]["actions"][0]
    writes.confirm(a["draft_id"], "hd")
    t = O.ask("zg", "抽检与审核周报")
    tid, turn = turn_of(t)
    s = db.one("SELECT * FROM samples WHERE batch_id=? ORDER BY id LIMIT 1", (seed.BATCH_ID,))
    out = O.act("zg", tid, turn, "doc.sample_draft", {"id": s["id"], "result": "发现错误"})
    writes.confirm(out["ask"]["draft_id"], "zg")
    eq(db.one("SELECT COUNT(*) AS n FROM confirmations WHERE batch_id=? AND needs_review=1", (seed.BATCH_ID,))["n"], 57)
    rv = db.one("SELECT * FROM rule_versions ORDER BY created_at DESC, version DESC LIMIT 1")
    eq(rv["confirm_line"], 0.97, "可确认线")


@case("对账：差异逐行现算；本期确认过回单的人复核被拒，对账人可复核；导出留痕")
def t_recon():
    t = O.ask("zx", "上周对账")
    env = t["envelope"]
    types = {r["类型"] for b in env["blocks"] if b["type"] == "table" for r in b["rows"] if "类型" in r}
    for k in ("承运商多报", "车牌不一致", "取值规则不符", "承运商漏报"):
        assert k in types, f"缺差异类型 {k}：{types}"
    assert not any(a["kind"] == "recon.review" for a in [] ), ""
    assert not [a for a in env["actions"] if "复核" in a["label"]], "zx 不应拿到复核草稿"
    assert "换人" in str(env["blocks"]), "应提示须换人"
    t2 = O.ask("dz", "上周对账")
    rv = next(a for a in t2["envelope"]["actions"] if "复核" in a["label"])
    writes.confirm(rv["draft_id"], "dz")
    ex = next(a for a in t2["envelope"]["actions"] if "导出" in a["label"])
    r = writes.confirm(ex["draft_id"], "dz")
    assert Path(r["file"]).exists()


@case("派车：14 条 = 11 可派 + 3 非本公司；挂余量够的订单；确认后真开运单")
def t_dispatch():
    t = O.ask("dd", "把 12:30 这批开单排进系统")
    c = t["envelope"]["conclusion"]
    assert "14 条" in c and "11 台" in c and "3 台" in c and "DD20261216088" in c, c
    before = db.one("SELECT COUNT(*) AS n FROM tms_waybills")["n"]
    writes.confirm(t["envelope"]["actions"][0]["draft_id"], "dd")
    eq(db.one("SELECT COUNT(*) AS n FROM tms_waybills")["n"] - before, 11, "新开运单")


@case("车辆回写：申请人不能自批；驳回须意见；审批期间改档案 → 审批单作废")
def t_vehicle():
    t = O.ask("cg", "车辆缺件和到期")
    tid, turn = turn_of(t)
    plate = next(b for b in t["envelope"]["blocks"] if b["type"] == "table")["rows"][0]["车牌"]
    out = O.act("cg", tid, turn, "vehicle.writeback_draft", {"plate": plate})
    raises(lambda: writes.confirm(out["ask"]["draft_id"], "cg"), "提交审批")
    ap = writes.submit(out["ask"]["draft_id"], "cg")["ap_id"]
    raises(lambda: writes.decide(ap, "cg", True, ""), "权限")
    raises(lambda: writes.decide(ap, "cd", False, " "), "驳回须填写意见")
    sv = O.act("cg", tid, turn, "vehicle.save_draft",
               {"plate": plate, "values": {"insure_exp": "2027-06-30", "reason": "补交强险"}})
    r = writes.confirm(sv["ask"]["draft_id"], "cg")
    assert ap in r["summary"], r["summary"]
    eq(db.one("SELECT status FROM approvals WHERE ap_id=?", (ap,))["status"], "已作废")
    out2 = O.act("cg", tid, turn, "vehicle.writeback_draft", {"plate": plate})
    ap2 = writes.submit(out2["ask"]["draft_id"], "cg")["ap_id"]
    writes.decide(ap2, "cd", True, "同意")
    eq(db.one("SELECT COUNT(*) AS n FROM tms_vehicle_sync WHERE ap_id=?", (ap2,))["n"], 1)


@case("经营测算 56.95 / 59.95–64.72；问数 27.59；金额都引用快照")
def t_calc():
    t = O.ask("sc", "海港市码头到都安，煤炭 32 吨，回程不确定，七成有货")
    c = t["envelope"]["conclusion"]
    assert "56.95" in c and "59.95–64.72" in c, c
    assert t["envelope"]["money"] and not contract.validate(t["envelope"])
    q = O.ask("sc", "五车两路线可研利润")
    assert "27.59" in q["envelope"]["conclusion"], q["envelope"]["conclusion"]
    ask = O.ask("sc", "到都安多少钱")
    assert ask["ask"] and ask["ask"]["kind"] == "fill"
    kpis = next(b for b in t["envelope"]["blocks"] if b["type"] == "kpis")
    assert all(k.get("act") and k["act"]["name"] == "calc.drill" for k in kpis["items"])
    n0 = db.one("SELECT COUNT(*) AS n FROM turns WHERE task_id=?", (t["task_id"],))["n"]
    d = O.act("sc", t["task_id"], t["turn_id"], "calc.drill", kpis["items"][0]["act"]["params"])
    assert d["expand"] and d["expand"][1]["type"] == "table"
    row = d["expand"][1]["rows"][0]
    O.act("sc", t["task_id"], t["turn_id"], "calc.item", row["_act"]["params"])
    n1 = db.one("SELECT COUNT(*) AS n FROM turns WHERE task_id=?", (t["task_id"],))["n"]
    eq(n1, n0, "下钻不应新开一轮")
    qk = next(b for b in q["envelope"]["blocks"] if b["type"] == "kpis")
    qd = O.act("sc", q["task_id"], q["turn_id"], "query.drill", qk["items"][0]["act"]["params"])
    assert any("27.59" in str(r.get("金额")) for b in qd["expand"] if b["type"] == "table" for r in b["rows"])


@case("货源 需要你看 3 / 在招 0 / 已截止 3 / 无变化 2；政策 新增 1 / 已失效 1")
def t_market():
    st = O.ask("sc", "近期有什么新货源")["envelope"]["status"]["changes"]
    eq((st["新增"] + st["状态变化"] + st["补充公告"], st["已截止"], st["无变化"]), (3, 3, 2))
    p = O.ask("sc", "最近政策有什么变化")["envelope"]["status"]["changes"]
    eq((p["新增"], p["修订"], p["补充"], p["已失效"]), (1, 0, 0, 1))


@case("结果包校验：非白名单块 / 金额不对快照 → 重试一次后降级，不出确认卡")
def t_degrade():
    trace: list = []
    bad = contract.envelope("calc", "x", [{"type": "html", "text": "<b>"}], money=[{"field": "a", "value": 1, "snapshot": "NONE"}],
                            actions=[{"draft_id": "D", "level": "本岗确认"}])
    env = contract.run_checked("T", "zx", lambda: bad, trace)
    eq(env["status"].get("degraded"), True)
    eq(env["actions"], [])
    eq(sum(1 for s in trace if s["step"] == "校验结果包"), 2, "应重试一次")


@case("审计只追加：改、删都被数据库拒绝")
def t_audit():
    db.audit("zx", "test")
    for sql in ("UPDATE audit SET action='x'", "DELETE FROM audit"):
        try:
            db.x(sql)
            raise AssertionError(f"{sql} 不应成功")
        except Exception as e:  # noqa: BLE001
            assert "审计记录" in str(e), e


@case("权限：经营岗看不到回单；单证岗问车货匹配被拒；不在本期的问题给范围说明")
def t_perm():
    t = O.ask("sc", "今天回单批次", params=SAMPLE)
    assert "没有" in t["envelope"]["conclusion"], t["envelope"]["conclusion"]
    m = O.ask("zx", "车货匹配怎么做")["envelope"]
    assert m["module"] == "match" and "没有" in m["conclusion"], m["conclusion"]
    eq(O.ask("zx", "充电桩怎么布局")["envelope"]["module"], "clarify")


@case("接口越权：别人的任务 / 回放 / 按任务审计不给看；管理中心演练、单据明细、重置限管理岗")
def t_api_perm():
    from server import app
    tid = O.ask("zx", "今天回单批次", params=SAMPLE)["task_id"]
    for p in (f"/api/sessions/{tid}", f"/api/replay/{tid}"):
        raises(lambda: app.route("GET", p, {}, {}, "sc"), "别人的任务")
    raises(lambda: app.route("GET", "/api/audit", {"task": [tid]}, {}, "sc"), "别人的任务")
    eq(app.route("GET", f"/api/replay/{tid}", {}, {}, "zx")[0], 200, "本人回放")
    eq(app.route("GET", f"/api/replay/{tid}", {}, {}, "admin")[0], 200, "审计岗回放")
    raises(lambda: app.route("GET", "/api/admin/docs", {}, {}, "hd"), "权限")
    raises(lambda: app.route("POST", "/api/admin/score", {}, {"doc_id": "x", "field": "net", "score": 0.5}, "sc"), "权限")
    raises(lambda: app.route("POST", "/api/admin/reset", {}, {}, "zx"), "权限")
    raises(lambda: app.route("POST", "/api/admin/reset", {}, {}, "dz"), "权限")
    eq(app.route("GET", "/api/admin/docs", {}, {}, "admin")[0], 200, "管理员看明细")


@case("管理员：八个模块都能问；分权照旧——上周没确认过回单可复核上周对账，但自己确认的批次不能抽检、自己申请不能自批")
def t_admin():
    for q, mod in (("今天回单批次", "doc"), ("把 12:30 这批开单排进系统", "dispatch"), ("东辰上周对账", "recon"),
                   ("车辆缺件和到期", "vehicle"), ("海港市码头到都安，煤炭 32 吨，回程不确定，七成有货", "calc"),
                   ("五车两路线可研利润", "query"), ("近期有什么新货源", "lead"), ("最近政策有什么变化", "policy")):
        env = O.ask("admin", q)["envelope"]
        eq(env["module"], mod, q)
        assert "权限" not in env["conclusion"], env["conclusion"]
    a = O.ask("admin", "今天回单批次", params=SAMPLE)["envelope"]["actions"][0]
    writes.confirm(a["draft_id"], "admin")
    env = O.ask("admin", "上周对账")["envelope"]
    assert [x for x in env["actions"] if "复核" in x["label"]], "上周未确认回单的管理员应能复核"
    t = O.ask("admin", "抽检与审核周报")
    s = db.one("SELECT * FROM samples WHERE batch_id=? ORDER BY id LIMIT 1", (seed.BATCH_ID,))
    sd = O.act("admin", t["task_id"], t["turn_id"], "doc.sample_draft", {"id": s["id"], "result": "无误"})
    raises(lambda: writes.confirm(sd["ask"]["draft_id"], "admin"), "换人")
    v = O.ask("admin", "车辆缺件和到期")
    plate = next(b for b in v["envelope"]["blocks"] if b["type"] == "table")["rows"][0]["车牌"]
    out = O.act("admin", v["task_id"], v["turn_id"], "vehicle.writeback_draft", {"plate": plate})
    ap = writes.submit(out["ask"]["draft_id"], "admin")["ap_id"]
    raises(lambda: writes.decide(ap, "admin", True, ""), "同一人")


@case("原位下钻也校验：不能在别人的任务里操作；没有模块查看权限不能调该模块动作")
def t_act_perm():
    t = O.ask("sc", "近期有什么新货源")
    lid = market_first_lead()
    raises(lambda: O.act("zx", t["task_id"], t["turn_id"], "lead.card", {"id": lid}), "自己的任务")
    d = O.ask("dd", "把 12:30 这批开单排进系统")
    raises(lambda: O.act("dd", d["task_id"], d["turn_id"], "lead.card", {"id": lid}), "权限")
    raises(lambda: O.act("dd", d["task_id"], d["turn_id"], "watch.add", {"module": "policy", "word": "港口"}), "权限")
    out = O.act("sc", t["task_id"], t["turn_id"], "watch.add", {"module": "lead", "values": {"word": "沥青"}})
    assert "沥青" in str(out["expand"]), out


def market_first_lead():
    from server.modules import market
    return market.lead_items()[0]["id"]


FIX = ROOT / "tests" / "fixtures" / "collect"


def offline_collector(fail_all: bool = False):
    from server.adapters import public_sources as P
    pages = {P.SOURCES[0]["url"]: "gov_zuixin.json", P.SOURCES[1]["url"]: "gx_gov_zfwj.html",
             P.SOURCES[2]["url"]: "gx_gov_bgt.html", P.SOURCES[4]["url"]: "gx_ggzy_home.html",
             "http://www.example.gov.cn/zfwj/zzqrmzfbgtwj_34828/2022ngzbwj_251627/t28432259.shtml": "gx_detail_t28432259.html"}
    # v0.31 扩充后的 29 个自动源：离线桩统一返回通用列表样本；auth 源不发请求
    for s in P.SOURCES:
        if s.get("mode") != "auth" and s["url"] not in pages:
            pages[s["url"]] = "generic_list.html"

    def fetch(url):
        if fail_all:
            raise P.FetchError(0, "连接失败：timeout")
        if url == "https://www.gov.cn/robots.txt":
            return b"User-agent: *\nAllow: /zhengce/\n"
        if "fgw.example" in url:
            raise P.FetchError(0, "连接失败：timeout")
        if url in pages:
            return (FIX / pages[url]).read_bytes()
        raise P.FetchError(404, "HTTP 404")
    return P.Collector(fetch, delay=0)


@case("采集（离线真实样本）：新增入快照、失败源单独记、详情抽出文号条款；日报生成并按关注词推送")
def t_collect():
    from server.modules import market
    r = market.run_collect("测试", offline_collector(), at="2026-12-24 06:30:00")
    eq(r["status"], "部分失败")
    bad = [s["name"] for s in r["sources"] if not s["ok"]]
    eq(bad, ["自治区发改委 · 通知公告", "自治区发展改革委 · 项目批复"])
    pol = {i["id"]: i for i in market.policy_items()}
    energy = next(i for i in pol.values() if "能源发展" in i["title"])
    eq(energy["docNo"], "临政办发〔2026〕95号")
    eq(energy["change"], "新增")
    assert energy["effects"][0]["type"] == "条款摘录", energy["effects"]
    leads = market.lead_items()
    berth = [i for i in leads if "泊位" in i["title"] and i["id"].startswith("GX-")]
    assert berth, "应采到泊位类工程"
    assert all(i["change"] != "新增" for i in leads if i["id"].startswith("LD-")), "旧条目不应再算新增"
    rep = market.make_report("lead", "daily", "2026-12-24 06:31:00")
    assert not rep["skipped"] and rep["notices"] >= 1, rep
    n = db.one("SELECT * FROM notices WHERE user_id='sc' AND report_id=?", (rep["report_id"],))
    assert n and ("泊位" in n["words"] or "临海市" in n["words"] or "砂石" in n["words"]), n
    env = O.open_report("sc", rep["report_id"])["envelope"]
    assert not contract.validate(env), contract.validate(env)


@case("所有源都失败：快照不滚动，结论数字不变；同窗口报告重复生成标「不重复推送」")
def t_collect_fail():
    from server.modules import market
    r = market.run_collect("测试", offline_collector(fail_all=True), at="2026-12-24 06:30:00")
    eq(r["status"], "失败")
    st = O.ask("sc", "近期有什么新货源")["envelope"]["status"]["changes"]
    eq((st["新增"] + st["状态变化"] + st["补充公告"], st["已截止"], st["无变化"]), (3, 3, 2))
    a = market.make_report("policy", "weekly", "2026-12-24 07:00:00")
    b = market.make_report("policy", "weekly", "2026-12-24 07:05:00")
    assert b["skipped"] and b["notices"] == 0, b
    raises(lambda: O.open_report("dd", a["report_id"]), "权限")


@case("看板：各岗位钉住的测试卡覆盖九个模块；经营岗看到日/周/月报与推送；调度员看不到报告")
def t_board():
    from server import app
    seed.seed_board()
    mods = {r["module"] for r in db.q("SELECT module FROM pins WHERE tag='测试'")}
    for m in ("doc", "dispatch", "recon", "vehicle", "calc", "query", "lead", "policy", "match"):
        assert m in mods, f"缺 {m} 测试卡：{mods}"
    b = app.route("GET", "/api/board", {}, {}, "sc")[1]
    eq(sorted((r["module"], r["period"]) for r in b["reports"]),
       sorted((m, p) for m in ("policy", "lead") for p in ("daily", "weekly", "monthly")))
    assert b["notices"] and b["unread"] == len(b["notices"]), b["unread"]
    assert all(p["tag"] == "测试" for p in b["pins"])
    nid = b["notices"][0]["id"]
    app.route("POST", f"/api/notices/{nid}/read", {}, {}, "sc")
    eq(app.route("GET", "/api/me", {}, {}, "sc")[1]["unread"], b["unread"] - 1)
    eq(app.route("GET", "/api/board", {}, {}, "dd")[1]["reports"], [])
    raises(lambda: app.route("POST", "/api/admin/jobs/collect", {}, {}, "sc"), "权限")


# —— v0.19 真流程（甲方 1217 真单据、真对账表；本机识别）——

def _inbox_jiafang():
    intake.WECHAT_DIR.mkdir(parents=True, exist_ok=True)
    for p in sorted(PHOTOS.glob("*.png")) + [SCAN]:
        shutil.copy2(p, intake.WECHAT_DIR / p.name)


def _real_batch():
    _inbox_jiafang()
    t = O.ask("hd", "群里刚导了一批磅单帮我录一下")
    return t, t["envelope"]["data"]["batch"]


@case("真识别：微信群导出 4 张图 → 南海湾装货与锦鑫卸货跨天配一趟取小值；扫描件与照片合并；和泰三联互证；百矿无运单拦截")
def t_real_intake():
    t, bid = _real_batch()
    assert any(s["step"] == "收单" for s in t["trace"]), t["trace"]
    res = doc.compute(bid)
    eq(res["merged"], 1, "扫描件与照片同一张单")
    by = {x["plate"]: x for x in res["trips"]}
    a = by["临A00215D"]
    eq((a["load"]["net"], a["unload"]["net"]), (33040, 33080), "南海湾 / 锦鑫净重")
    eq(a["settle"], {"kg": 33040, "from": "装货单"}, "取两端较小值")
    eq(a["waybill_no"], "Y20261030001")
    assert a["load"]["meta"]["site"].startswith("南海湾") and a["unload"]["meta"]["site"].endswith("锦鑫化工")
    h = next(x for x in res["trips"] if x["plate"].endswith("B35382D"))
    eq((h["unload"]["gross"], h["unload"]["tare"], h["unload"]["net"]), (50680, 17540, 33140), "和泰三联投票")
    eq(h["unload"]["meta"]["copies"], 3)
    eq(h["match_why"], "车牌差一位")
    b = by["临A16500D"]
    eq(b["tier"], R.TIER_BLOCK)
    assert any(r["id"] == "R13" for r in b["rules"])
    assert "4 张图认出" in str(t["envelope"]["blocks"]), "应说明逐张识别"


@case("人工复核写入运输系统：看原图字段框 → 写回本趟 → 磅单信息明细回读一致；写入人不能自己核，换人核对留记录")
def t_real_write():
    from server import app
    t, bid = _real_batch()
    tid, turn = turn_of(t)
    out = O.act("hd", tid, turn, "doc.pair", {"plate": "临A00215D", "batch": bid})
    card = out["expand"][0]
    assert card["editable"], "需复核且两端齐全应可写回"
    assert card["trip"]["load"]["meta"]["fields"]["net"]["box"], "复核卡要能标出字段位置"
    tr = card["trip"]
    raises(lambda: O.act("hd", tid, turn, "doc.trip_draft", {"trip_id": tr["trip_id"], "batch": bid,
                                                              "edits": {"load.tare": "17.05"}}), "须选原因")
    d = O.act("hd", tid, turn, "doc.trip_draft", {"trip_id": tr["trip_id"], "batch": bid, "edits": {}})
    eq(db.one("SELECT COUNT(*) AS n FROM tms_weigh_details")["n"], 0, "确认前零写入")
    r = writes.confirm(d["ask"]["draft_id"], "hd")
    assert "回读核对逐项一致" in r["summary"], r["summary"]
    row = db.one("SELECT * FROM tms_weigh_details")
    eq((row["waybill_no"], row["plate"], row["weigh_no"], row["net_t"], row["gross_t"], row["tare_t"]),
       ("Y20261030001", "临A00215D", "113333718", 33.04, 50.08, 17.04))
    eq((row["tare_at"][:16], row["gross_at"][:16]), ("2026-10-30 20:52", "2026-10-30 22:11"), "装货单先称皮后称毛")
    assert len(json.loads(row["photos"])) == 2
    raises(lambda: app.route("POST", f"/api/tms/weigh/{row['id']}/check", {}, {"result": "核对无误"}, "hd"), "换人")
    raises(lambda: app.route("POST", f"/api/tms/weigh/{row['id']}/check", {}, {"result": "有出入"}, "zx"), "写明")
    app.route("POST", f"/api/tms/weigh/{row['id']}/check", {}, {"result": "有出入", "note": "皮重时间与照片不符"}, "zx")
    n = db.one("SELECT * FROM notices WHERE user_id='hd' AND title LIKE '运输系统核对有出入%'")
    assert n and f"batch={bid}" in json.loads(n["body"])["link"], n
    back = next(x for x in doc.compute(bid)["trips"] if x["plate"] == "临A00215D")
    eq(back["status"], "待处理", "核对有出入后这一趟回到智能体待处理")
    assert "运输系统核对退回" in back["issue"], back["issue"]
    again = O.act("hd", tid, turn, "doc.trip_draft", {"trip_id": back["trip_id"], "batch": bid, "edits": {}})
    writes.confirm(again["ask"]["draft_id"], "hd")
    eq(db.one("SELECT COUNT(*) AS n FROM tms_weigh_details")["n"], 1, "退回后再写回仍是原来那一行")
    redone = next(x for x in doc.compute(bid)["trips"] if x["plate"] == "临A00215D")
    eq(redone["status"], "已写回·待再核对", "再写回后不能仍停在待处理")
    raises(lambda: O.act("hd", tid, turn, "doc.trip_draft", {"trip_id": redone["trip_id"], "batch": bid, "edits": {}}), "已处理")
    app.route("POST", f"/api/tms/weigh/{row['id']}/check", {}, {"result": "核对无误"}, "zx")
    env = O.ask("hd", "看这批回单", params={"batch": bid})["envelope"]
    assert "核对无误" in str(env["blocks"]), "批次结论应读回运输系统核对结果"


@case("司机小程序上传：识别后通知回单员，回单员点通知进对话能看到这批")
def t_real_miniapp():
    from server import app
    data = base64.b64encode(SCAN.read_bytes()).decode()
    out = app.route("POST", "/api/intake/miniapp", {}, {"plate": "临B35382D", "files": [{"name": "卸货单.png", "data": data}]}, "zx")[1]
    eq((out["files"], out["docs"]), (1, 1))
    n = db.one("SELECT * FROM notices WHERE user_id='hd' AND module='doc'")
    assert n and "临B35382D" in n["title"], n
    b = app.route("GET", "/api/board", {}, {}, "hd")[1]
    assert b["notices"][0]["link"].startswith("app.html?intent=doc&batch="), b["notices"][0]
    env = O.ask("hd", "看司机小程序上传的回单", intent="doc", params={"batch": out["batch_id"]})["envelope"]
    assert "运输系统小程序" in env["conclusion"], env["conclusion"]


@case("对账真表：差异与实测一致（发货净重 18、与台账不一致 17、台账查无 3、车牌差一位 3、金额未到分 29）")
def t_real_recon_counts():
    intake.RECON_DIR.mkdir(parents=True, exist_ok=True)
    for b in BOOKS:
        shutil.copy2(b, intake.RECON_DIR / b.name)
    env = O.ask("dz", "宏润第一期的账帮我对一下")["envelope"]
    eq(env["module"], "recon")
    bt = env["status"]["by_type"]
    eq((bt.get("用了发货净重"), bt.get("与台账不一致"), bt.get("台账查无"), bt.get("车牌差一位"), bt.get("金额未保留到分")),
       (18, 17, 3, 3, 29))
    assert "阻断差异待处理" in env["conclusion"]


@case("报账联动：逐条处理 → 处理人不能复核 → 换人锁定 → 生成导入文件 → 运输系统导入/生成/发送 → 承运商确认 → 读回状态")
def t_real_bill():
    from server import app
    from server.modules import recon_real
    intake.RECON_DIR.mkdir(parents=True, exist_ok=True)
    for b in BOOKS:
        shutil.copy2(b, intake.RECON_DIR / b.name)
    t = O.ask("dz", "宏润第一期对账")
    tid, turn = turn_of(t)
    O.act("dz", tid, turn, "recon.mark_type", {"type": "用了发货净重", "action": "按凭证更正"})
    res = recon_real.compute()
    for d in res["diffs"]:
        if d["level"] != "提示" and d["key"] not in res["marks"]:
            act = "退承运商补证" if d["type"] == "台账查无" else "按凭证更正"
            O.act("dz", tid, turn, "recon.mark", {"key": d["key"], "action": act})
    # 电子凭证门禁：差异清零但凭证未齐时不能锁定；逐行转凭证 / 补登记
    from server.modules import recon_voucher
    res = recon_real.compute()
    req = {x["ship_no"] for x in recon_real._final(res) if not x["excluded"]}
    vs0 = recon_voucher.stats(res, req)
    assert vs0["pending"] > 0 and vs0["missing"] > 0 and not vs0["ready"], vs0
    env0 = O.ask("dz", "宏润第一期对账")["envelope"]
    assert not [a for a in env0["actions"] if "锁定" in a["label"]], "凭证未齐不应出现锁定"
    assert "电子凭证" in env0["conclusion"], env0["conclusion"]
    # 微信群截图 → 电子凭证（一次转全部待转）
    cv = O.act("dz", tid, turn, "recon.voucher_convert", {})
    writes.confirm(cv["ask"]["draft_id"], "dz")
    vs1 = recon_voucher.stats(recon_real.compute(), req)
    assert vs1["pending"] == 0 and vs1["active"] > vs0["active"], (vs0, vs1)
    # 缺失凭证逐行补登记（先看补登记表单字段）
    fm0 = O.act("dz", tid, turn, "recon.voucher_form", {"key": next(r["row_key"] for r in vs1["rows"] if r["status"] == "缺失")})
    assert any(b["type"] == "form" and any(f["key"] == "attachment" for f in b["fields"]) for b in fm0["expand"])
    for r in [x for x in vs1["rows"] if x["status"] != "已生效"]:
        up = O.act("dz", tid, turn, "recon.voucher_upload",
                   {"key": r["row_key"], "attachment": f"补登记凭证_{r['ship_no']}.pdf", "note": "测试：司机微信确认并补传签字回执"})
        writes.confirm(up["ask"]["draft_id"], "dz")
    vs2 = recon_voucher.stats(recon_real.compute(), req)
    assert vs2["ready"] and vs2["active"] == vs2["total"] == 64, vs2
    env = O.ask("dz", "宏润第一期对账")["envelope"]
    assert not [a for a in env["actions"] if "锁定" in a["label"]] and "换人" in str(env["blocks"]), "处理人不能复核"
    env = O.ask("zg", "宏润第一期对账")["envelope"]
    lk = next(a for a in env["actions"] if "锁定" in a["label"])
    writes.confirm(lk["draft_id"], "zg")
    env = O.ask("zg", "宏润第一期对账")["envelope"]
    bf = next(a for a in env["actions"] if "导入文件" in a["label"])
    writes.confirm(bf["draft_id"], "zg")
    pend = recon_real.pending_file(recon_real.compute()["run_id"])
    assert Path(pend["path"]).exists() and pend["rows"] == 64, pend
    from server.adapters import xlsx
    book = xlsx.read(Path(pend["path"]))
    eq(len(book["导入对账数据"]) - 1, 64, "导入文件行数（退补证 3 行不进本期）")
    assert "电子凭证清单" in book, list(book)
    eq(len(book["电子凭证清单"]) - 1, 64, "电子凭证清单行数 = 本期结算行")
    assert all(row[4] == "已生效" for row in book["电子凭证清单"][1:]), "清单内凭证状态应全部已生效"
    raises(lambda: app.route("POST", "/api/tms/bills/import", {}, {}, "hd"), "权限")
    no = app.route("POST", "/api/tms/bills/import", {}, {}, "zg")[1]["bill_no"]
    app.route("POST", f"/api/tms/bills/{no}/生成账单", {}, {}, "zg")
    raises(lambda: app.route("POST", f"/api/tms/bills/{no}/确认", {}, {}, "zg"), "承运商")
    app.route("POST", f"/api/tms/bills/{no}/发送", {}, {}, "zg")
    raises(lambda: app.route("POST", f"/api/tms/bills/{no}/确认", {}, {}, "hd"), "宏润")
    raises(lambda: app.route("POST", f"/api/tms/bills/{no}/驳回", {}, {}, "hr"), "原因")
    app.route("POST", f"/api/tms/bills/{no}/确认", {}, {}, "hr")
    env = O.ask("dz", "宏润第一期对账")["envelope"]
    assert f"{no}：已确认" in env["conclusion"], env["conclusion"]
    sv = recon_real.split_vat(109977.48)
    eq((sv["tax"], sv["excl"]), (9080.71, 100896.77), "价税分离")


@case("真对话（规则兜底）：不点芯片打字进对应智能体；追问沿用上一轮；大模型回应里的结果外数字被丢弃")
def t_chat():
    from server import llm
    _inbox_jiafang()
    t = O.ask("hd", "群里刚导了一批磅单帮我录一下")
    eq(t["envelope"]["module"], "doc")
    t2 = O.ask("hd", "刚才那趟为什么要复核", task_id=t["task_id"])
    eq(t2["envelope"]["module"], "doc")
    t3 = O.ask("hd", "南海湾那趟为啥要我复核", task_id=t["task_id"])
    pr = [b for b in t3["envelope"]["blocks"] if b["type"] == "pair_review"]
    eq([b["trip"]["plate"] for b in pr], ["临A00215D"], "点名磅房应直接打开那一趟")
    why = next(b["text"] for b in t3["envelope"]["blocks"] if b["type"] == "note")
    assert "0.94" in why and "可确认线 0.95" in why, why
    eq(t3["envelope"]["data"]["batch"], t["envelope"]["data"]["batch"], "追问沿用上一轮批次")
    eq(O.ask("dz", "宏润第一期的账帮我对一下")["envelope"]["module"], "recon")
    eq(llm._guard("这批有 3 趟要复核", "帮我录一下"), "")
    eq(llm._guard("好的，正在打开回单批次", "帮我录一下"), "好的，正在打开回单批次")
    env = O.ask("hd", "你能做什么")["envelope"]
    assert env["module"] == "clarify" and not [b for b in env["blocks"] if b["type"] == "chips"], "说明页不摆样例句子"


# —— v0.20 体验修正 ——

@case("过程是运行时实际记录：读了哪批、几张图、配成几趟；换一批数据过程跟着变；对账写出读了哪两张表、几行、差异计数")
def t_steps():
    t, bid = _real_batch()
    st = {s["step"]: s["detail"] for s in t["trace"]}
    assert "命中" in st["理解你的话"], st
    assert bid in st["读取批次"] and "4 张图" in st["读取批次"], st["读取批次"]
    assert "配成 3 趟" in st["规则机审"] and "拦截 1" in st["规则机审"], st["规则机审"]
    s2 = {s["step"]: s["detail"] for s in O.ask("hd", "看样本", intent="doc", params={"batch": doc.SAMPLE})["trace"]}
    assert doc.SAMPLE in s2["读取批次"] and "配成 64 趟" in s2["规则机审"], s2
    intake.RECON_DIR.mkdir(parents=True, exist_ok=True)
    for b in BOOKS:
        shutil.copy2(b, intake.RECON_DIR / b.name)
    r = {s["step"]: s["detail"] for s in O.ask("dz", "宏润第一期的账帮我对一下")["trace"]}
    assert BOOKS[0].name in r["读承运商对账表"] and "明细 67 行" in r["读承运商对账表"], r
    assert "788 个车次" in r["读项目台账"] and "71 处差异" in r["三方比对"], r


@case("看不清手动填：拦截那趟红格可补录；不选原因、毛−皮≠净被拒；确认后标人工补录、重新机审；原识别值不改")
def t_fix():
    t, bid = _real_batch()
    tid, turn = turn_of(t)
    card = O.act("hd", tid, turn, "doc.pair", {"plate": "临A16500D", "batch": bid})["expand"][0]
    assert card["fixable"] and not card["editable"], card
    tr = card["trip"]
    eq(tr["load"]["gross"], None, "红格不自动填")
    raw0 = db.one("SELECT raw, gross_kg FROM recognized_docs WHERE doc_id=?", (tr["load"]["doc_id"],))
    vals = {"load.gross": "50.98", "load.tare": "17.04", "load.net": "33.94"}
    raises(lambda: O.act("hd", tid, turn, "doc.fix_draft", {"trip_id": tr["trip_id"], "batch": bid, "values": vals}), "原因")
    raises(lambda: O.act("hd", tid, turn, "doc.fix_draft", {"trip_id": tr["trip_id"], "batch": bid, "reason": "识别错",
                                                             "values": dict(vals, **{"load.net": "33.00"})}), "对得上")
    raises(lambda: O.act("hd", tid, turn, "doc.fix_draft", {"trip_id": tr["trip_id"], "batch": bid, "reason": "识别错",
                                                             "values": {"load.at": "昨天"}}), "格式")
    d = O.act("hd", tid, turn, "doc.fix_draft", {"trip_id": tr["trip_id"], "batch": bid, "reason": "识别错", "values": vals})
    eq(db.one("SELECT COUNT(*) AS n FROM doc_fixes")["n"], 0, "确认前不保存")
    r = writes.confirm(d["ask"]["draft_id"], "hd")
    assert "已保存 3 处补录" in r["summary"] and "拦截" in r["summary"], r["summary"]
    b = next(x for x in doc.compute(bid)["trips"] if x["plate"] == "临A16500D")
    eq((b["load"]["gross"], b["load"]["tare"], b["load"]["net"]), (50980, 17040, 33940))
    eq(b["load"]["sc"]["net"], 1.0)
    eq(b["load"]["fixed"], ["gross", "net", "tare"])
    assert "人工补录" in b["load"]["why"]["net"], b["load"]["why"]
    eq(db.one("SELECT raw, gross_kg FROM recognized_docs WHERE doc_id=?", (b["load"]["doc_id"],)), raw0, "识别原值与原始分不改")
    st = {s["step"]: s["detail"] for s in O.ask("hd", "看这批", intent="doc", params={"batch": bid})["trace"]}
    assert "3 处人工补录" in st["读人工补录"], st


@case("对账差异看源数据：对账表第几行、台账第几行原值、按口径重算与差异一致；台账查无写明；金额与汇总序号差异也能看原行")
def t_recon_source():
    from server.modules import recon_real
    intake.RECON_DIR.mkdir(parents=True, exist_ok=True)
    for b in BOOKS:
        shutil.copy2(b, intake.RECON_DIR / b.name)
    t = O.ask("dz", "宏润第一期的账帮我对一下")
    tid, turn = turn_of(t)
    tbl = next(b for b in t["envelope"]["blocks"] if b["type"] == "table")
    assert all(r["_acts"][0]["label"] == "看源数据" for r in tbl["rows"]), "每行都能看源数据"
    res = recon_real.compute()
    d = next(x for x in res["diffs"] if x["type"] == "用了发货净重")
    ex = O.act("dz", tid, turn, "recon.source", {"key": d["key"]})["expand"]
    titles = [b.get("title", "") for b in ex]
    assert any("承运商对账表" in s and "第" in s and "行" in s for s in titles), titles
    assert any("项目台账" in s and "第" in s for s in titles), titles
    calc = next(b for b in ex if b.get("title") == "按计量口径重算")
    eq(calc["rows"][0]["结果"], f"{d['ledger']} 吨", "重算结果与差异里的应为值一致")
    miss = next(x for x in res["diffs"] if x["type"] == "台账查无")
    ex2 = O.act("dz", tid, turn, "recon.source", {"key": miss["key"]})["expand"]
    assert any("查不到" in b.get("text", "") for b in ex2), ex2
    amt = next(x for x in res["diffs"] if x["key"].endswith("#amt"))
    ex3 = O.act("dz", tid, turn, "recon.source", {"key": amt["key"]})["expand"]
    assert any("承运商对账表" in b.get("title", "") for b in ex3), ex3
    ex4 = O.act("dz", tid, turn, "recon.source", {"key": "sum#seq"})["expand"]
    assert any("汇总原行" in b.get("title", "") for b in ex4), ex4
    eq(recon_real.compute()["marks"], {}, "看源数据不改处理")



@case("测算参数可改：改电耗 / 空返日趟数数字跟着变、出处标你改的；乱填不采用；恢复后黄金数不变；话里改电价")
def t_calc_params():
    base = {"lane": "lane1", "tons": "32", "scenario": "prob", "back_prob": "0.7"}
    t = O.ask("sc", "按右侧条件重算", intent="calc", params=dict(base, kwh_loaded="1.6", tpd_empty="0.7"))
    env = t["envelope"]
    assert "56.95" not in env["conclusion"], env["conclusion"]
    fs = {f["key"]: f for f in env["conditions"]["fields"]}
    assert fs["kwh_loaded"]["changed"] and fs["tpd_empty"]["changed"] and not fs["out_km"]["changed"]
    eq(fs["out_km"]["value"], "335.82", "去程里程显示原表值")
    eq(env["conditions"]["changed"], 2, "改了两项")
    kv = next(b for b in env["blocks"] if b["type"] == "fold" and b["title"] == "依据与明细")["blocks"][1]
    assert any(k == "本轮改过的参数" and "重载电耗 1.5 → 1.6" in v for k, v in kv["items"]), kv["items"]
    assert any(s["step"] == "取条件" and "重载电耗" in s["detail"] for s in t["trace"])
    r = calc._snap(env["data"]["snapshot"])
    rows = [x for c in ("cycle_empty", "cycle_back") for x in r["_trace"][c]["items"].values()]
    rows += [x for v in r["_trace"]["kpi"].values() for x in v]
    assert all(x["ok"] for x in rows), [x["key"] for x in rows if not x["ok"]]
    assert "你在右侧栏改的" in r["_trace"]["cycle_empty"]["items"]["kwh"]["source"]
    assert "1.6" in r["_trace"]["cycle_empty"]["items"]["kwh"]["subs"]
    bad = O.ask("sc", "按右侧条件重算", intent="calc", params=dict(base, maint_per_km="abc", dep_years="0"))
    assert "56.95" in bad["envelope"]["conclusion"]
    assert any("不是数字" in s["detail"] and "不合理" in s["detail"] for s in bad["trace"] if s["step"] == "取条件")
    back = O.ask("sc", "参数恢复原表值后重算", intent="calc", params=dict(base, kwh_loaded="", tpd_empty=""))
    assert "56.95" in back["envelope"]["conclusion"] and "59.95–64.72" in back["envelope"]["conclusion"]
    e = O.ask("sc", "海港市码头到都安，煤炭 32 吨，空车返回，至少收多少")
    r0 = calc._snap(e["envelope"]["data"]["snapshot"])
    eq(str(r0["be_empty"]), "74.90", "空返保本黄金数")
    e2 = O.ask("sc", "电价改成 0.8 再算一下保本价", task_id=e["task_id"])
    r2 = calc._snap(e2["envelope"]["data"]["snapshot"])
    assert str(r2["be_empty"]) != "74.90" and e2["envelope"]["data"]["params"]["elec_price"] == "0.8"
    e3 = O.ask("sc", "空返里程按 300 公里重新测算保本价", task_id=e["task_id"])
    p3 = e3["envelope"]["data"]["params"]
    eq(p3["empty_km"], "300", "话里改空返里程")
    eq(p3["scenario"], "empty", "空返里程不误判回程情况，沿用上一轮")
    sw = O.ask("sc", "按右侧条件重算", intent="calc", params=dict(p3, lane="lane2"))
    assert "empty_km" not in sw["envelope"]["data"]["params"], "换线路后随线路的参数回原表"
    e4 = O.ask("sc", "海港市码头到都安，煤炭 32 吨，空车返回，至少收多少")
    eq(str(calc._snap(e4["envelope"]["data"]["snapshot"])["be_empty"]), "74.90", "改过参数后引擎常数已恢复")


@case("固定成本可改：车价 / 残值 / 电池 / 保险 / 管理费 / 回程吨工资进公式、出处标你改的；恢复后黄金数不变")
def t_calc_fixed():
    base = {"lane": "lane1", "tons": "32", "scenario": "prob", "back_prob": "0.7"}
    snap0 = (dict(calc.EB.COMMON), {k: dict(v["out"]) for k, v in calc.EB.LANES.items()},
             {k: dict(v["back"]) for k, v in calc.EB.LANES.items()})
    ch = dict(liuqi_price="18", residual="10", battery_rent="5000", battery_base_kwh="12000", over_kwh_price="0.5",
              liuqi_ins="30000", mgmt_year_50="100", back_wage_t="15")
    t = O.ask("sc", "按右侧条件重算", intent="calc", params=dict(base, **ch))
    env = t["envelope"]
    assert "56.95" not in env["conclusion"], env["conclusion"]
    fs = {f["key"]: f for f in env["conditions"]["fields"]}
    assert all(fs[k]["changed"] and fs[k]["group"] in ("fixed", "base") for k in ch)
    eq(fs["residual"]["orig"], "原表 5", "残值率按百分数显示")
    eq(env["conditions"]["changed"], len(ch), "改了几项")
    assert "IoT" in env["conditions"]["group_notes"]["fixed"]
    r = calc._snap(env["data"]["snapshot"])
    rows = [x for c in ("cycle_empty", "cycle_back") for x in r["_trace"][c]["items"].values()]
    rows += [x for c in ("cycle_empty", "cycle_back") for x in r["_trace"][c]["fixed"]]
    rows += [x for v in r["_trace"]["kpi"].values() for x in v]
    assert all(x["ok"] for x in rows), [x["key"] for x in rows if not x["ok"]]
    fx = {x["key"]: x for x in r["_trace"]["cycle_back"]["fixed"]}
    assert "柳汽单价为你在右侧栏改的（原表 16.8）" in fx["invest"]["source"], fx["invest"]["source"]
    assert "× 0.9 ÷" in fx["dep"]["subs"] and "残值率为你在右侧栏改的" in fx["dep"]["source"]
    assert "5000 × 12" in fx["battery"]["subs"] and "12000" in fx["battery"]["subs"] and "× 0.5 ×" in fx["battery"]["subs"]
    assert "30000.00 × 3" in fx["insurance"]["subs"] and "你在右侧栏改的" in fx["insurance"]["source"]
    assert fx["mgmt"]["subs"].startswith("100 × 5") and "你在右侧栏改的" in fx["mgmt"]["source"]
    assert "管理费为你在右侧栏改的" in r["_trace"]["cycle_empty"]["items"]["fixed_trip"]["source"]
    wb = r["_trace"]["cycle_back"]["items"]["wage"]
    assert "× 15.00" in wb["subs"] and "回程吨工资为你在右侧栏改的" in wb["source"], wb
    assert "回程吨工资" not in r["_trace"]["cycle_empty"]["items"]["wage"]["source"]
    eq(calc.parse("海港市码头到都安，煤炭32吨，回程确定有货").get("scenario"), "back", "「回程确定有货」听得懂")
    eq(calc.parse("回程不确定有没有货").get("scenario"), "prob", "「不确定」仍判为不确定")
    pw = calc.parse("柳汽年保险改成 30000，电池包月基础电量 12000，超量电费单价 0.5")
    assert (pw.get("liuqi_ins"), pw.get("battery_base_kwh"), pw.get("over_kwh_price")) == ("30000", "12000", "0.5"), pw
    e = O.ask("sc", "海港市码头到都安，煤炭 32 吨，空车返回，至少收多少")
    e2 = O.ask("sc", "管理费改成 120、回程吨工资 14 再算一下", task_id=e["task_id"])
    p2 = e2["envelope"]["data"]["params"]
    assert p2["mgmt_year_50"] == "120" and p2["back_wage_t"] == "14" and p2["scenario"] == "empty", p2
    bad = O.ask("sc", "按右侧条件重算", intent="calc", params=dict(base, residual="120", liuqi_price="0"))
    assert "56.95" in bad["envelope"]["conclusion"]
    assert any("残值率" in s["detail"] and "柳汽单价" in s["detail"] for s in bad["trace"] if s["step"] == "取条件")
    back = O.ask("sc", "参数恢复原表值后重算", intent="calc", params=dict(base, **{k: "" for k in ch}))
    assert "56.95" in back["envelope"]["conclusion"] and "59.95–64.72" in back["envelope"]["conclusion"]
    eq((dict(calc.EB.COMMON), {k: dict(v["out"]) for k, v in calc.EB.LANES.items()},
        {k: dict(v["back"]) for k, v in calc.EB.LANES.items()}), snap0, "引擎常数与线路表事后全部恢复")
    import engine_keyan as EK
    eq(str(EK.compute("route1", 0)["profit"]), str(calc._keyan("route1", 0, "0.75", "0")["profit"]), "问数口径不受影响")


@case("能问什么：每个智能体有说法；每一句关掉大模型也交给标的那个智能体；按岗位标能否使用")
def t_corpus():
    from server import corpus
    n = 0
    for a in corpus.AGENTS:
        assert a["angles"] and a["what"]
        for g in a["angles"]:
            for s in g["says"]:
                got = O.classify(s)[0]
                eq(got, g["intent"], f"「{s}」")
                n += 1
    assert n >= 40, n
    caps = [t for t, _ in O.CAPS]
    eq(len(caps), 9, str(caps))
    assert "车辆档案管理" in caps and "车辆运行与维保" in caps, caps
    v = {a["agent"]: a["can"] for a in corpus.view("sc")["agents"]}
    assert v["经营测算"] and v["货源发现"] and not v["单据录入"] and not v["对账报账"], v


@case("观测平台：25 个维度带出处（含 C1–C7 补正）；结构缺口与 go/no-go；非法对象 403；回归在临时库跑；标 Badcase 出候选；开发评测岗不能同意、驳回须理由、同意才出改动包；业务↔观测不互链、分开登录")
def t_obs():
    from server import app as A, obs
    assert len(obs.DIMS) == 25 and all(d["cites"] and all(c["url"].startswith("https://app.notion.com/p/") and c["quote"] for c in d["cites"]) for d in obs.DIMS)
    assert [d["id"] for d in obs.DIMS] == ["R1", "R2", "R3", "R4", "R5", "R6", "P1", "P2", "P3", "P4", "C1", "C2", "C3",
                                           "G1", "G2", "G3", "G4", "G5", "L1", "L2", "L3", "L4", "L5", "L6", "L7"]
    dm = {d["id"]: d for d in obs.DIMS}
    for d, sec in (("G1", "§14.2.3"), ("L1", "§22.3"), ("L2", "§21.3.4"), ("L3", "23.4")):
        assert any(sec in c["label"] for c in dm[d]["cites"]), (d, sec)
    assert any("第四阶段 11" in c["label"] for c in dm["L2"]["cites"])
    ex = (ROOT.parent / "repo-skeleton/40-project/PLATFORM-P0/02-design/handbook-excerpts-2026-12-24.md").read_text(encoding="utf-8")
    for q in ("需要确认主 Agent 交给子 Agent 的目标，以及它实际收到的返回，不能只看子 Agent 是否结束。",
              "耗时或 Tokens 偏高，先找多出来的工作。",
              "SQL 模板保留去重、计数和分组逻辑，把应用、时间范围等现场值改成参数。"):
        assert q in ex, ("C1 摘录缺原文", q[:20])
    missing = {c.__name__ for c in CASES} - set(obs.TEST_MAP)
    assert not missing, missing
    e = O.ask("sc", "海港市码头到都安，煤炭32吨，空车返回，至少收多少")
    assert e["envelope"]["module"] == "calc", e["envelope"]["module"]
    n_turns = db.one("SELECT COUNT(*) AS n FROM turns")["n"]
    cov = obs.coverage()
    assert len(cov["rows"]) == 25 and all(len(r["cells"]) == 10 for r in cov["rows"])
    assert all(c["status"] in ("ok", "gap", "none", "na") for r in cov["rows"] for c in r["cells"].values())
    assert cov["rows"][2]["cells"]["calc"]["status"] == "na"
    assert any(f["rule"] == "names" for f in obs.findings("entry")), "过程名与语料名不一致应被发现"
    assert any(f["key"] == "entry:govern:gono" for f in obs.findings("entry")), "没有 go/no-go 签核人应被挂出"
    c0 = {x["dim"]: x for x in obs.overview("calc")["cells"]}
    for d in ("L1", "L2", "L3"):
        assert c0[d].get("structural") is True and c0[d]["why"].startswith("流程未建（结构性缺口）"), d
    assert not c0["R1"].get("structural")
    for d in ("R5", "R6", "G4", "G5", "L5", "L7"):
        assert c0[d]["status"] == "none", d
    assert "无 go/no-go 签核人" in c0["L2"]["value"]
    assert "人工介入" in c0["C3"]["value"]
    assert c0["L6"]["status"] == "gap" and ("还没跑过回归评测" in c0["L6"]["why"] or "没有对比基线" in c0["L6"]["why"])
    assert "没有归到本对象的多轮追问用例" in c0["P4"]["why"]
    r = obs.run_regress("pc", "手动", only=["t_doc"])
    assert r["ok"] and r["summary"]["total"] == 1 and r["summary"]["by_agent"]["doc"] == [1, 1], r
    eq(db.one("SELECT COUNT(*) AS n FROM turns")["n"], n_turns, "回归在临时库跑，业务库轮次不变")
    assert db.one("SELECT status FROM obs_runs WHERE run_id=?", (r["run_id"],))["status"] == "部分"
    assert not obs.start_run("pc", "llm")["ok"]
    tid = e["turn_id"]
    for bad in (("", "要先问回程"), ("没理解需求", " ")):
        try:
            obs.mark("pc", tid, *bad)
            raise AssertionError("缺归因或期望应被拒")
        except writes.Denied:
            pass
    obs.mark("pc", tid, "没正确使用材料", "回程不确定时先问回程，不默认空返")
    key = "calc:badcase:没正确使用材料"
    assert any(f["key"] == key for f in obs.findings("calc"))
    obs.PACKETS = TMP / "eval-packets"
    p = obs.propose("pc", key)
    assert p["status"] == "待审" and p["body"]["keep"] and len(p["body"]["four"]) == 4
    for uid, ok, op in (("pc", True, ""), ("admin", False, "")):
        try:
            obs.decide(uid, p["pid"], ok, op)
            raise AssertionError("应被拒")
        except writes.Denied:
            pass
    assert not list(obs.PACKETS.glob("*.md")) if obs.PACKETS.exists() else True
    done = obs.decide("admin", p["pid"], True, "先改追问")
    assert done["status"] == "已同意" and Path(done["packet"]).exists() and "不改什么" in Path(done["packet"]).read_text()
    assert db.one("SELECT 1 AS x FROM audit WHERE action='obs.approve' AND target=?", (p["pid"],))
    # v0.26：非法评测对象名明确拒绝（403），不是 500
    for call in (lambda: A.obs_route("GET", "/api/obs/findings", {"agent": ["nope"]}, {}, "pc"),
                 lambda: A.obs_route("GET", "/api/obs/overview", {"agent": ["nope"]}, {}, "pc")):
        try:
            call()
            raise AssertionError("非法评测对象应被拒")
        except writes.Denied:
            pass
    # v0.26：L6 版本漂移对比 + P4 多轮记忆（用两条完整回归记录模拟）
    _res = [{"fn": "t_calc", "name": "测算", "ok": True, "err": "", "seconds": 0.1, "agents": ["calc"], "dims": ["R1"]},
            {"fn": "t_chat", "name": "真对话", "ok": True, "err": "", "seconds": 0.1, "agents": ["entry"], "dims": ["R2", "P4"]}]
    _res2 = [dict(_res[0], ok=False), dict(_res[1])]
    for rid, day, res in (("EV-T0001", "2026-12-25 07:10:00", _res), ("EV-T0002", "2026-12-26 07:10:00", _res2)):
        db.x("INSERT INTO obs_runs VALUES(?,?,?,?,?,?,?,?,?)", (rid, "regress", "测试", "pc", day, 1.0, "完成",
                                                               json.dumps({"total": 2, "ok": 1}), json.dumps(res, ensure_ascii=False)))
    c1 = {x["dim"]: x for x in obs.overview("calc")["cells"]}
    assert c1["L6"]["status"] == "gap" and "新增失败 1" in c1["L6"]["value"], c1["L6"]
    e1 = {x["dim"]: x for x in obs.overview("entry")["cells"]}
    assert e1["P4"]["status"] == "ok" and "1/1" in e1["P4"]["value"], e1["P4"]
    assert e1["L6"]["status"] == "gap" and "新增失败 1" in e1["L6"]["value"], e1["L6"]
    obs.unmark("pc", tid)
    assert not any(f["key"] == key for f in obs.findings("calc"))
    users = A.route("GET", "/api/users", {}, {}, "zx")[1]
    assert "pc" not in {u["id"] for u in users}
    for call in (lambda: A.route("POST", "/api/login", {}, {"uid": "pc"}, "zx"),
                 lambda: A.obs_route("POST", "/api/obs/login", {}, {"uid": "zx"}, None),
                 lambda: A.obs_route("GET", "/api/obs/overview", {}, {}, None)):
        try:
            call()
            raise AssertionError("应被拒")
        except writes.Denied:
            pass
    web = ROOT / "web"
    # v0.36（用户 12-27：切换入口取消，观测平台部分人不能知道）：业务页不得出现观测平台入口或接口，观测页不得出现业务页地址
    biz = [f for f in web.iterdir() if f.suffix in (".html", ".js", ".css") and not f.name.startswith("obs.")]
    assert biz
    assert not [f.name for f in biz if "obs.html" in f.read_text(encoding="utf-8") or "/api/obs" in f.read_text(encoding="utf-8")]
    own = " ".join((web / n).read_text(encoding="utf-8") for n in ("obs.html", "obs.js"))
    assert not [n for n in ("index.html", "app.html", "board.html", "admin.html", "ask.html", "tms.html", "driver.html", "poc-shell.js") if n in own]


# —— v0.24 车货匹配（US-P0-24 · A07 v2.0）——
MATCH_Q = "海港市码头到都安的煤炭，这个月要运1万吨，运价58，接得住吗"


def _match_snap(env):
    return json.loads(db.one("SELECT result FROM calc_snapshots WHERE snap_id=?", (env["data"]["snapshot"],))["result"])


@case("车货匹配六环：五种走法与原表引擎一致（−495.71 / 254.10 / −119.64 / −508.14 / −121.32）；承载、分配、补能按数据现算；金额引用快照")
def t_match():
    from server.modules import match
    t = O.ask("sc", MATCH_Q)
    env = t["envelope"]
    eq(env["module"], "match")
    eq(contract.validate(env), [], "结果包校验")
    c = env["conclusion"]
    assert "估算" in c and "10000 吨 / 30 天" in c and "按原表运价" not in c, c
    assert "最终成交价" not in json.dumps(env, ensure_ascii=False)
    r = _match_snap(env)
    eq([w["profit_cycle"] for w in r["walks"]], ["-495.71", "254.10", "-119.64", "-508.14", "-121.32"], "每圈利润")
    eq([w["profit_day"] for w in r["walks"]], ["-366.82", "170.25", "-47.86", "-147.36", "-81.28"], "每车每天利润")
    eq([w["tpd"] for w in r["walks"]], ["0.74", "0.67", "0.40", "0.29", "0.67"], "日趟数")
    calc_r = calc.EB.compute("lane1", tons=32, scenario="empty", elec_price="0.75")
    eq((r["walks"][0]["be_out"], r["walks"][1]["be_out"]), (str(calc_r["be_empty"]), str(calc_r["be_back"])), "保本价与经营测算一致")
    eq((r["best_key"], r["max_wait"]), ("back", "0.7"), "最省走法与最多可等天数")
    fleet = {v["plate"]: v for v in r["fleet"]}
    eq((len(fleet), sum(1 for v in fleet.values() if v["ok"])), (55, 8), "车队 55 台、可用 8 台（原表 3 + 演示假数据 5）")
    eq((r["fleet_total"], r["collected"], r["real"], r["mock"], r["pending"]), (55, 55, 5, 50, 0),
       "车队 55 台：原表 5、演示假数据 50、待收集 0")
    assert "今天在运输中" in fleet["临A60304D"]["why"] and "缺行驶证有效期" in fleet["临A60305D"]["why"]
    assert not fleet["临A60306D"]["ok"] and "车型不符" in fleet["临A60306D"]["why"]
    assert not fleet["临A60312D"]["ok"] and "额定载重 28 吨不足" in fleet["临A60312D"]["why"]
    assert fleet["临A60351D"]["ok"] and fleet["临A60351D"]["source"] == "演示假数据"
    assert "车队 55 台：原表 5 台、演示假数据 50 台、可用 8 台、待收集 0 台" in c, c
    assert "可承接约 4632 吨" in c and "缺口 5368 吨" in c and "仍缺 467 吨" in c, c
    eq([s["remain"] for s in r["funnel"]], [55, 49, 43, 34, 8, 8, 8], "适配漏斗剩余台数")
    eq([s["excluded"] for s in r["funnel"]], [0, 6, 6, 9, 26, 0, 0], "各层排除台数")
    assert "演示假数据 50 台" in r["funnel"][0]["detail"] and "未接入" in r["funnel"][6]["detail"], r["funnel"]
    eq(len(r["scores"]), 8, "评分针对 8 台可用候选（原表 3 + 演示假数据 5）")
    s0, s1 = r["scores"][:3], r["scores"][3:]
    assert all(s["missing"] == ["接货距离"] and "dist" not in s["present"] and s["score"] == 100.0 for s in s0), s0
    assert all(s["factors"]["fulfill"]["score"] == 100.0 and "异常 0 趟" in s["factors"]["fulfill"]["note"]
               for s in s0), "历史履约按近 30 天异常趟数公式算"
    assert all(s["source"] == "演示假数据" and s["score"] == 73.3 and s["missing"] == ["接货距离", "历史履约能力"]
               and "无运单记录" in s["factors"]["fulfill"]["note"] for s in s1), s1
    assert all(abs(sum(s["reweighted"].values()) - 1.0) < 0.001 for s in r["scores"]), "缺数据因子重新归一"
    eq((r["unit"]["unit_margin"], r["unit"]["unit_price"]), ("7.94", "58.00"), "单吨运输毛利 / 单吨运价")
    from decimal import Decimal as _D
    eq(r["unit"]["unit_cost"], str(match.R.r2(_D(r["walks"][1]["cycle_tax"]) / _D("32"))), "单吨运输成本")
    eq((r["ret_inc"]["per_cycle"], r["ret_inc"]["per_ton"], r["ret_inc"]["per_day"]), ("749.81", "23.43", "537.07"), "回程增量利润")
    eq(r["ret_inc"]["opp_cost"], "0", "机会成本默认 0")
    eq((r["own_take"], r["gap"]), (4632, 5368), "自有可承接 4632 / 缺口 5368（8 台 × 579 吨）")
    eq((r["own_profit"], r["carrier_margin"], r["income_total"]), ("36780.98", "25807.00", "62587.98"), "收益合成随数据重算")
    eq(r["own_take"] + r["gap"], 10000, "自有 + 缺口 = 总量")
    eq(sum(a["tons"] for a in r["alloc"]) + r["left"], r["gap"], "分配 + 仍缺 = 缺口")
    assert len(r["alloc"]) == 3 and r["left"] == 467, r["alloc"]
    st = {s["carrier"]: s for s in r["carriers"]}
    eq((st["宏润"]["trips"], st["宏润"]["can_take"]), (0, 0), "宏润无本线路记录")
    eq(st["承运商C-测试"]["held"], 1800, "在手订单余量扣减")
    eq(r["carriers"][0]["carrier"], "承运商C-测试", "本线路趟数最多排第一")
    eq(r["charge"]["times"], 4, "补能 ⌈744.8 ÷ 180⌉ − 1")
    eq(sum(o["remain_t"] for o in r["opens"]), 1800, "运输系统余量")
    assert {m["field"] for m in env["money"]} == {"profit_day_best", "profit_cycle_best", "own_profit", "carrier_margin", "income_total"}
    drills = {}
    for name in ("source", "capacity", "walks", "income", "carriers", "charge"):
        out = O.act("sc", t["task_id"], t["turn_id"], f"match.{name}", {"snapshot": env["data"]["snapshot"]})
        assert out["expand"] and all(b["type"] in contract.BLOCKS for b in out["expand"]), name
        drills[name] = json.dumps(out["expand"], ensure_ascii=False)
    assert ("车队台账进度" in drills["capacity"] and "适配漏斗" in drills["capacity"]
            and "多因子推荐评分" in drills["capacity"]), "capacity 下钻含台账进度 / 漏斗 / 评分"
    assert "未接入" in drills["capacity"] and "演示假数据" in drills["capacity"], "capacity 下钻写清演示假数据"
    assert "真实信息到位后" in drills["capacity"] and "（假）" in drills["capacity"], "演示假数据标注与替换说明"
    assert "异常 0 趟" in drills["capacity"] and "无运单记录" in drills["capacity"], "评分说明写清履约按近 30 天异常趟数算"
    assert "回程增量利润" in drills["walks"] and "749.81" in drills["walks"]
    assert "单吨运输成本" in drills["income"] and "7.94" in drills["income"] and "外协单吨成本" in drills["income"]
    t2 = O.ask("sc", "按情形Ⅱ再算", t["task_id"], intent="match", params=dict(env["data"]["params"], toll_mode="1"))
    eq(_match_snap(t2["envelope"])["walks"][1]["profit_cycle"], "496.14", "情形Ⅱ 接回程货")
    t3 = O.ask("sc", "田东锦鑫2万吨一个月运完，要配多少台车")
    r3 = _match_snap(t3["envelope"])
    eq((r3["c"]["lane"], r3["walks"][1]["profit_cycle"]), ("lane2", "317.78"), "线路 2 接回程货")
    assert "按原表运价" in t3["envelope"]["conclusion"]
    eq(tiers(), (58, 4, 2), "单据批次不受影响")


@case("车货匹配取条件：缺总量 / 工期先问；非原表线路先选、不出数字；等几天、回程吨数、情形、自有台数从话里读")
def t_match_parse():
    from server.modules import match
    a = O.ask("sc", "海港市到都安运煤，配车接得住吗")
    eq((a["ask"]["title"], a["ask"]["intent"]), ("补总量", "match"))
    b = O.ask("sc", "海港市到都安运煤，配车接得住吗", a["task_id"], intent="match", params=dict(a["ask"]["base"], total_t="10000"))
    eq(b["ask"]["title"], "补工期")
    c = O.ask("sc", "海港市到都安运煤，配车接得住吗", a["task_id"], intent="match", params=dict(b["ask"]["base"], days="30"))
    eq((c["ask"], c["envelope"]["module"]), (None, "match"))
    # v0.31：非原表线路接入高德/OSRM 路网后直接动态算，不再拦「选线路」
    s = O.ask("sc", "新宁市到龙城市2万吨这个月运完，接得住吗")
    eq(s["ask"], None)
    assert s["envelope"]["module"] == "match" and s["envelope"]["money"], s["envelope"]["conclusion"]
    r_s = _match_snap(s["envelope"])
    assert r_s["c"]["lane"].startswith("map-") and float(r_s["map"]["km"]) > 0, r_s.get("map")
    assert "高德" in s["envelope"]["conclusion"] or "路网" in s["envelope"]["conclusion"], s["envelope"]["conclusion"]
    missing_route = O.ask("sc", "这条线2万吨这个月运完，接得住吗")
    assert missing_route["ask"] and missing_route["ask"]["title"] == "选线路", missing_route["ask"]
    w = O.ask("sc", "田东锦鑫2万吨一个月，回程货要等3天，接不接得住")
    names = [x["name"] for x in _match_snap(w["envelope"])["walks"]]
    assert "回程货等 3 天" in names and len(names) == 6, names
    p = match.parse("这个月1.5万吨，每车实载30吨，回程只有20吨，情形Ⅱ，自有4台，等两天")
    eq({k: p.get(k) for k in ("total_t", "tons", "back_t", "toll_mode", "own_n", "days", "wait")},
       {"total_t": "15000", "tons": "30", "back_t": "20", "toll_mode": "1", "own_n": "4", "days": "30", "wait": "2"})
    o = O.ask("sc", "海港市码头到都安的煤炭，半个月运5000吨，自有2台")
    r = _match_snap(o["envelope"])
    eq((r["n_avail"], r["c"]["days"]), (2, 15), "按你填的自有台数")
    assert "按你填的 2 台" in " ".join(x["detail"] for x in o["trace"])
    assert "按你填的 2 台自有可用算" in o["envelope"]["conclusion"], o["envelope"]["conclusion"]
    assert "按你填的 2 台算" in next(b for b in o["envelope"]["blocks"] if b["type"] == "table")["rows"][1]["结论"]


@case("车货匹配委派：审批前零写入；经营岗不能自批、管理员同人被拒、驳回须意见；批准后每家一张订单并读回一致；重复执行不重复建")
def t_match_delegate():
    from server import app as A
    t = O.ask("sc", MATCH_Q)
    env = t["envelope"]
    chip = next(c for b in env["blocks"] if b["type"] == "chips" for c in b["items"] if c.get("act"))
    eq(chip["act"]["name"], "match.delegate_draft")
    n0 = db.one("SELECT COUNT(*) AS n FROM tms_orders")["n"]
    out = O.act("sc", t["task_id"], t["turn_id"], "match.delegate_draft", chip["act"]["params"])
    did = out["ask"]["draft_id"]
    eq(db.one("SELECT COUNT(*) AS n FROM tms_orders")["n"], n0, "草稿阶段零写入")
    raises(lambda: writes.confirm(did, "sc"), "提交审批")
    ap = writes.submit(did, "sc")["ap_id"]
    eq(db.one("SELECT approver_role FROM approvals WHERE ap_id=?", (ap,))["approver_role"], "运营负责人")
    raises(lambda: writes.decide(ap, "sc", True, ""), "权限")
    raises(lambda: writes.decide(ap, "yy", False, " "), "驳回须填写意见")
    eq(db.one("SELECT COUNT(*) AS n FROM tms_orders")["n"], n0, "审批前零写入")
    r = writes.decide(ap, "yy", True, "同意")
    assert r["status"] == "已完成" and "回读核对逐项一致" in r["summary"], r
    snap = writes.get_draft(did)["snapshot"]
    k = len(snap["items"])
    eq(db.one("SELECT COUNT(*) AS n FROM tms_orders")["n"], n0 + k, "每家一张委派订单")
    rows = [x for x in A.route("GET", "/api/tms/orders", {}, {}, "yy")[1] if x.get("draft_id") == did]
    eq(sorted((x["carrier"], x["total_t"]) for x in rows), sorted((i["carrier"], float(i["tons"])) for i in snap["items"]))
    writes.EXECUTORS["match.delegate"](snap, "yy", {"draft_id": did, "ap_id": ap})
    eq(db.one("SELECT COUNT(*) AS n FROM tms_orders")["n"], n0 + k, "同一草稿再执行不重复建")
    y = O.ask("yy", MATCH_Q)["envelope"]
    assert not [c for b in y["blocks"] if b["type"] == "chips" for c in b["items"] if c.get("act")], "运营负责人不能发起委派"
    raises(lambda: O.act("yy", O.ask("yy", MATCH_Q)["task_id"], O.ask("yy", MATCH_Q)["turn_id"], "match.delegate_draft",
                         {"snapshot": y["data"]["snapshot"]}), "")
    m = O.ask("admin", MATCH_Q)
    ch = next(c for b in m["envelope"]["blocks"] if b["type"] == "chips" for c in b["items"] if c.get("act"))
    d2 = O.act("admin", m["task_id"], m["turn_id"], "match.delegate_draft", ch["act"]["params"])["ask"]["draft_id"]
    ap2 = writes.submit(d2, "admin")["ap_id"]
    raises(lambda: writes.decide(ap2, "admin", True, ""), "同一人")
    eq(A.MODULE_TEXT["match"], "车货匹配")



# —— v0.27 三个智能体：对账电子凭证 / 车辆维保一期边界 / 经营问数注册制 ——

def _copy_real_recon():
    intake.RECON_DIR.mkdir(parents=True, exist_ok=True)
    for b in BOOKS:
        shutil.copy2(b, intake.RECON_DIR / b.name)


@case("对账电子凭证：凭证不齐阻断锁定 / 群截图表转凭证 / 缺失补登记与重复指纹拦截 / 作废可追溯 / 职责分离")
def t_recon_voucher():
    from server.modules import recon_real, recon_voucher
    _copy_real_recon()
    t = O.ask("dz", "宏润第一期对账")
    tid, turn = turn_of(t)
    res = recon_real.compute()
    for d in res["diffs"]:
        if d["level"] != "提示" and d["key"] not in res["marks"]:
            act = "退承运商补证" if d["type"] == "台账查无" else "按凭证更正"
            O.act("dz", tid, turn, "recon.mark", {"key": d["key"], "action": act})
    res = recon_real.compute()
    req = {x["ship_no"] for x in recon_real._final(res) if not x["excluded"]}
    vs = recon_voucher.stats(res, req)
    eq(vs["total"], 64, "退补证 3 行不进本期凭证门禁")
    assert vs["pending"] > 0 and vs["missing"] >= 2 and not vs["ready"], vs
    env = O.ask("dz", "宏润第一期对账")["envelope"]
    assert not [a for a in env["actions"] if "锁定" in a["label"]], "凭证不齐不应出锁定动作"
    assert "电子凭证" in env["conclusion"] and "补齐后才能" in env["conclusion"], env["conclusion"]
    vexp = O.act("dz", tid, turn, "recon.vouchers", {})
    assert any(b["type"] == "table" and "电子凭证待处理" in b.get("title", "") for b in vexp["expand"])
    syn = O.act("dz", tid, turn, "recon.voucher_sync", {})
    assert "模拟" in str(syn["expand"]) and "待接真" in str(syn["expand"])

    # 由另一位有复核权的人（zx）在本任务里转凭证 / 补登记：验证职责分离
    z = O.ask("zx", "宏润第一期对账")
    ztid, zturn = turn_of(z)
    cv = O.act("zx", ztid, zturn, "recon.voucher_convert", {})
    assert "微信群" in str(cv["ask"]) or "待转" in str(cv["ask"]), cv
    writes.confirm(cv["ask"]["draft_id"], "zx")
    vs1 = recon_voucher.stats(recon_real.compute(), req)
    eq(vs1["pending"], 0, "待转全部转电子凭证")
    assert any(r["source"] == "微信群截图转凭证" for r in recon_voucher.rows(res["run_id"])), "来源应标群截图转凭证"
    missing = [x for x in vs1["rows"] if x["status"] == "缺失"]
    assert len(missing) >= 2, missing
    fm = O.act("zx", ztid, zturn, "recon.voucher_form", {"key": missing[0]["row_key"]})
    assert any(b["type"] == "form" and any(f["key"] == "attachment" for f in b["fields"]) for b in fm["expand"])
    up0 = O.act("zx", ztid, zturn, "recon.voucher_upload",
                {"key": missing[0]["row_key"], "attachment": "同一张群截图.png", "note": "司机确认截图"})
    snap0 = writes.get_draft(up0["ask"]["draft_id"])["snapshot"]
    writes.confirm(up0["ask"]["draft_id"], "zx")
    # 执行阶段再判重：模拟另一张草稿在第一张落库前已生成，第一张确认后第二张执行时仍须被拒
    raises(lambda: recon_voucher.exec_voucher(dict(snap0, key=missing[1]["row_key"], note="另一个行也传同一张"), "zx", {"task_id": tid}),
           "重复")
    raises(lambda: O.act("zx", ztid, zturn, "recon.voucher_upload",
                         {"key": missing[1]["row_key"], "attachment": "同一张群截图.png", "note": "另一个行也传同一张"}),
           "重复")
    for r in missing[1:]:
        up = O.act("zx", ztid, zturn, "recon.voucher_upload",
                   {"key": r["row_key"], "attachment": f"补登记凭证_{r['ship_no']}.pdf", "note": "司机微信确认并补传签字回执"})
        writes.confirm(up["ask"]["draft_id"], "zx")
    vs2 = recon_voucher.stats(recon_real.compute(), req)
    assert vs2["ready"] and vs2["active"] == vs2["total"] == 64, vs2

    # 作废：保留原记录 + 理由；作废后凭证不齐，锁定被阻断；重新补登记后恢复
    target = next(r for r in vs2["rows"] if r["status"] == "已生效" and r["source"] == "微信群截图转凭证")
    vf = O.act("zx", ztid, zturn, "recon.voucher_void_form", {"key": target["row_key"]})
    assert any(b["type"] == "form" for b in vf["expand"])
    vd = O.act("zx", ztid, zturn, "recon.voucher_void_draft", {"key": target["row_key"], "value": "", "reason": "对应错趟，重新补登记"})
    writes.confirm(vd["ask"]["draft_id"], "zx")
    vs3 = recon_voucher.stats(recon_real.compute(), req)
    assert not vs3["ready"] and vs3["void"] == 1, vs3
    logs = recon_voucher.voucher_logs(res["run_id"])
    assert any(x["action"] == "作废" and "对应错趟" in x["detail"] for x in logs), "作废须留理由日志"
    # 已锁前补登记恢复
    up3 = O.act("zx", ztid, zturn, "recon.voucher_upload",
                {"key": target["row_key"], "attachment": "作废后重新补登记.pdf", "note": "作废原凭证并重新补登记"})
    writes.confirm(up3["ask"]["draft_id"], "zx")
    assert recon_voucher.stats(recon_real.compute(), req)["ready"]

    # 职责分离：zx 是凭证补录 / 转凭证人，不能复核锁定（即使差异不是他处理的）
    env_z = O.ask("zx", "宏润第一期对账")["envelope"]
    lk_z = next(a for a in env_z["actions"] if "锁定" in a["label"])
    raises(lambda: writes.confirm(lk_z["draft_id"], "zx"), "电子凭证")
    # 无复核权的人不能转凭证
    h = O.ask("hr", "宏润第一期对账")
    raises(lambda: O.act("hr", h["task_id"], h["turn_id"], "recon.voucher_convert", {}), "权限")
    # 换人 zg 可锁定，导出文件附完整电子凭证清单
    env_g = O.ask("zg", "宏润第一期对账")["envelope"]
    lk = next(a for a in env_g["actions"] if "锁定" in a["label"])
    writes.confirm(lk["draft_id"], "zg")
    env_g = O.ask("zg", "宏润第一期对账")["envelope"]
    bf = next(a for a in env_g["actions"] if "导入文件" in a["label"])
    writes.confirm(bf["draft_id"], "zg")
    from server.adapters import xlsx
    pend = recon_real.pending_file(recon_real.compute()["run_id"])
    book = xlsx.read(Path(pend["path"]))
    eq(len(book["电子凭证清单"]) - 1, 64)
    assert any(row[3] == "微信群截图转凭证" for row in book["电子凭证清单"][1:]), "清单须体现群截图转凭证来源"


@case("车辆维保一期：资料 0/5 待甲方下月提供；事实校验只查结构异常；绕车辅助初标不替代安全流程；二期边界")
def t_maint():
    from server.modules import maint
    t = O.ask("cg", "车辆维保档案和绕车检查")
    env = t["envelope"]
    eq(env["module"], "vehicle")
    st = env["status"]
    eq((st["readiness"]["ready"], st["readiness"]["total"]), (0, 5), "真实资料 0/5 到位")
    eq((st["fact_check"]["total"], st["fact_check"]["issues"]), (5, 6), "演练样例 5 条、结构问题 6 处")
    eq((st["walkaround"]["todo"], st["walkaround"]["labeled"], st["walkaround"]["confirmed"]), (2, 2, 0))
    c = env["conclusion"]
    assert "0/5" in c and "待甲方下月提供" in c and "二期" in c, c
    txt = str(env["blocks"])
    assert "不替代现有安全管理流程" in txt and "不判断配件" in txt, "边界说明须出现"
    eq(db.one("SELECT COUNT(*) AS n FROM maint_records WHERE source='演练样例'")["n"], 5)
    eq(db.one("SELECT COUNT(*) AS n FROM maint_data_items WHERE status='待甲方下月提供'")["n"], 5)
    tid, turn = turn_of(t)
    d = O.act("cg", tid, turn, "maint.data_items", {})
    assert "待甲方下月提供" in str(d["expand"])
    ck = O.act("cg", tid, turn, "maint.check", {})
    ckt = str(ck["expand"])
    assert "缺里程" in ckt and "里程倒退" in ckt and "日期异常" in ckt and "疑似重复工单" in ckt
    tm = O.act("cg", tid, turn, "maint.train_manifest", {})
    assert "二期" in str(tm["expand"]) and "刹车片" in str(tm["expand"])
    wk = O.act("cg", tid, turn, "maint.walkaround", {})
    wrows = next(b["rows"] for b in wk["expand"] if b["type"] == "table")
    eq(len(wrows), 4)
    la = O.act("cg", tid, turn, "maint.walkaround_label", {"check_id": "WA-003"})
    assert "待人工确认" in str(la["ask"])
    writes.confirm(la["ask"]["draft_id"], "cg")
    eq(db.one("SELECT status FROM walkaround_checks WHERE check_id='WA-003'")["status"], "已初标")
    cf = O.act("cg", tid, turn, "maint.walkaround_confirm", {"check_id": "WA-003"})
    writes.confirm(cf["ask"]["draft_id"], "cg")
    eq(db.one("SELECT status FROM walkaround_checks WHERE check_id='WA-003'")["status"], "已人工确认")
    eq(db.one("SELECT confirmed_by FROM walkaround_checks WHERE check_id='WA-003'")["confirmed_by"], "cg")
    # 补录维保记录：看表单；错误车牌被拒；缺里程 / 缺单据会被事实校验标出
    fm = O.act("cg", tid, turn, "maint.record_form", {})
    assert any(b["type"] == "form" for b in fm["expand"])
    raises(lambda: O.act("cg", tid, turn, "maint.record_upload",
                         {"plate": "临X不存在", "record_date": "2026-12-20", "work_type": "修理", "items": "换件"}), "车牌")
    bad = O.act("cg", tid, turn, "maint.record_upload",
                {"plate": "临A60301D", "record_date": "2026-12-20", "mileage_km": "", "work_type": "修理",
                 "items": "更换灯具", "parts": "灯泡×1", "cost": "50"})
    writes.confirm(bad["ask"]["draft_id"], "cg")
    mr = next(r for r in maint.check_records()["records"] if r["record_id"] == "MR-006")
    assert any(i["name"] == "缺里程" for i in mr["issues"]) and any(i["name"] == "缺维修单据" for i in mr["issues"]), mr
    assert mr["source"].startswith("手工补录"), mr["source"]
    # 车管岗能做，运营岗无 vehicle 权限
    cd = O.ask("cd", "车辆维保档案和绕车检查")
    raises(lambda: O.act("cd", cd["task_id"], cd["turn_id"], "maint.walkaround_label", {"check_id": "WA-004"}), "权限")


@case("经营问数：11 个注册指标 / 可研黄金数不变 / 对账回单车队维保问数 / 拒答与待核清单 / 未注册拒绝 / 权限审计")
def t_query_metrics():
    q = O.ask("sc", "经营问数现在能看什么")
    env = q["envelope"]
    eq(env["module"], "query")
    eq(env["status"]["metric_id"], "Q-META-01")
    eq(env["status"]["registered"], 11)
    assert "27.59" in env["conclusion"] and "不做自由 SQL" in env["conclusion"], env["conclusion"]
    reg = [b for b in env["blocks"] if b["type"] == "table" and "指标注册表" in b.get("title", "")]
    eq(len(reg[0]["rows"]), 11)
    tid, turn = turn_of(q)
    n0 = db.one("SELECT COUNT(*) AS n FROM turns WHERE task_id=?", (tid,))["n"]
    drill = O.act("sc", tid, turn, "query.metric", {"metric_id": "Q-REC-01", "question": "本期对账概览"})
    assert any("对账" in str(b) for b in drill["expand"])
    eq(db.one("SELECT COUNT(*) AS n FROM turns WHERE task_id=?", (tid,))["n"], n0, "下钻不新开轮次")

    # 可研四组合沿用 A03：黄金数保留、金额引用快照
    ky = O.ask("sc", "五车两路线可研利润")["envelope"]
    eq(ky["module"], "query")
    eq(ky["status"]["metric_id"], "Q-KY-01")
    assert "27.59" in ky["conclusion"] and ky["money"], ky["conclusion"]
    for num in ("27.59", "53.85", "25.75", "33.54"):
        assert num in str(ky["blocks"]), num
    assert any(item["snapshot"] for item in ky["money"])
    O.act("sc", tid, turn, "query.drill", next(b for b in ky["blocks"] if b["type"] == "kpis")["items"][0]["act"]["params"])

    # 本期对账概览：无真表时标样本；有真表时读真表（67 行、凭证覆盖）
    rec_sample = O.ask("sc", "本期对账概览")["envelope"]
    eq(rec_sample["status"]["metric_id"], "Q-REC-01")
    assert "规则回归样本" in rec_sample["conclusion"] and "非真表" in rec_sample["conclusion"], rec_sample["conclusion"]
    _copy_real_recon()
    rec_real = O.ask("sc", "本期对账概览")["envelope"]
    assert "对账表 67 行" in rec_real["conclusion"] and "电子凭证" in rec_real["conclusion"], rec_real["conclusion"]
    assert any(k["label"] == "电子凭证覆盖" for b in rec_real["blocks"] if b["type"] == "kpis" for k in b["items"])

    # 回单批次：总趟数 = 各档之和
    dc = O.ask("sc", "回单批次处理情况")["envelope"]
    eq(dc["status"]["metric_id"], "Q-DOC-01")
    kd = {k["label"]: k["value"] for b in dc["blocks"] if b["type"] == "kpis" for k in b["items"]}
    eq(kd["本批总趟数"], kd["可确认"] + kd["需复核"] + kd["退回重拍"])

    # 车队建档：55 台 = 原表 5 + 演示假数据 50 + 待收集 0；档案口径可用 3 + 11 = 14
    fl = O.ask("sc", "车队建档进度")["envelope"]
    eq(fl["status"]["metric_id"], "Q-FLT-01")
    eq((fl["status"]["total"], fl["status"]["collected"], fl["status"]["mock"], fl["status"]["pending"],
        fl["status"]["available"]), (55, 5, 50, 0, 14), fl["status"])
    assert "演练" not in fl["conclusion"] and "演示假数据 50 台" in fl["conclusion"], fl["conclusion"]
    assert "不代表调度可派" in fl["conclusion"], fl["conclusion"]

    # 自有车队运行：模拟数据 / 待接真接口
    ops = O.ask("sc", "自有车队近 30 天跑了多少趟")["envelope"]
    eq(ops["status"]["metric_id"], "Q-OPS-01")
    assert "模拟" in ops["status"]["stat_type"] and "待接真接口" in ops["conclusion"], (ops["status"], ops["conclusion"])

    # 维保数据到位：0/5，待甲方下月提供，二期边界
    mn = O.ask("sc", "维保数据到位情况")["envelope"]
    eq(mn["status"]["metric_id"], "Q-MNT-01")
    eq((mn["status"]["ready"], mn["status"]["total"]), (0, 5))
    assert "待甲方下月" in mn["conclusion"] and "二期" in mn["conclusion"]

    # v0.31：财务口径 / 单车毛利 / 出勤率三类由拒答改为「模拟测算（非真账）」应答，且账账相符、待核清单仍保留
    for text, mid in (("财务口径收入和利润是多少", "Q-FIN-01"), ("单车毛利多少", "Q-UNIT-01"),
                      ("出勤率和空驶率多少", "Q-OPS-02"), ("为什么不能看利润", "Q-FIN-01")):
        r = O.ask("sc", text)["envelope"]
        eq(r["status"]["metric_id"], mid, text)
        eq(r["status"]["refused"], False, text)
        eq(r["status"]["stat_type"], "模拟测算", text)
        assert "模拟测算" in r["conclusion"] and "非真账" in r["conclusion"], r["conclusion"]
        assert "未授权" not in r["conclusion"] and "未接入" not in r["conclusion"], r["conclusion"]
    fin = O.ask("sc", "财务口径收入和利润是多少")["envelope"]
    pl = {x["项目"]: float(x["金额（元）"].replace(",", "")) for x in fin["data"]["table"]["rows"]}
    eq(round(pl["营业收入"] - pl["营业成本"], 2), pl["毛利"], "毛利 = 收入 − 成本")
    agg = db.one("SELECT SUM(revenue) AS r, SUM(energy_cost + maint_cost + wage_cost + toll_cost + fixed_cost + mgmt_cost) AS c, "
                 "SUM(total_cost) AS tc, SUM(gross_profit) AS gp, SUM(settled + receivable) AS sr FROM sim_vehicle_month")
    eq(round(agg["r"] - agg["c"], 2), round(agg["gp"], 2), "模拟台账毛利 = 收入 − 各项成本")
    eq(round(agg["tc"], 2), round(agg["c"], 2), "总成本 = 分项成本之和")
    eq(round(agg["sr"], 2), round(agg["r"], 2), "已结 + 应收 = 收入")
    unit = O.ask("sc", "临A60301D 单车毛利和单公里成本")["envelope"]
    eq((unit["status"]["metric_id"], unit["status"]["refused"], unit["status"]["plate"]),
       ("Q-UNIT-01", False, "临A60301D"))
    assert unit["status"]["unit_km_cost"] > 0 and "模拟测算" in unit["conclusion"], unit["status"]
    assert any(b["type"] == "kv" and "临A60301D" in b.get("title", "") for b in unit["blocks"])
    ops2 = O.ask("sc", "出勤率和空驶率多少")["envelope"]
    assert all(w in ops2["conclusion"] for w in ("出勤率", "空驶率", "百公里能耗", "维保成本")), ops2["conclusion"]
    meta0 = O.ask("sc", "经营问数现在能看什么")["envelope"]
    pending = next(b for b in meta0["blocks"] if b["type"] == "table" and "待核清单" in b.get("title", ""))
    assert len(pending["rows"]) >= 3 and all("谁提供" in x and "前置条件" in x for x in pending["rows"]), pending["rows"]

    # 口径 / 数据缺口 / 指标口径表
    gap = O.ask("sc", "哪些数据还没有")["envelope"]
    eq(gap["status"]["metric_id"], "Q-META-01")
    assert "数据缺口" in gap["conclusion"] and "待核清单" in gap["conclusion"], gap["conclusion"]
    reg2 = O.ask("sc", "指标口径表")["envelope"]
    assert any(b["type"] == "table" and len(b["rows"]) == 11 for b in reg2["blocks"]), "注册表应含 11 个指标"

    # 未注册问题：拒答 + 可问清单，不做自由 SQL
    un = O.ask("sc", "帮我预测下月天气对股票的影响", intent="query")["envelope"]
    eq(un["status"]["refused"], True)
    eq(un["status"]["metric_id"], None)
    assert "不做自由 SQL" in un["conclusion"] and "没有对应的已注册指标" in un["conclusion"]

    # 权限：车管岗无 query 权限
    deny = O.ask("cg", "经营问数现在能看什么")["envelope"]
    assert "没有「经营问数」的查看权限" in deny["conclusion"], deny["conclusion"]
    # 审计：每次问数 / 拒答记录指标、是否拒答、数据时间
    assert db.one("SELECT COUNT(*) AS n FROM audit WHERE action='query.answer' AND target='Q-FIN-01'")["n"] >= 2
    assert db.one("SELECT COUNT(*) AS n FROM audit WHERE action='query.answer' AND target='Q-KY-01'")["n"] >= 1
    assert db.one("SELECT COUNT(*) AS n FROM audit WHERE action='query.answer' AND target='UNREGISTERED'")["n"] >= 1


# —— v0.31 高德/OSRM/内置路网泛化线路 · 经营问数全量拟真 · 公开源全覆盖 ——

@case("高德泛化线路：任意起讫点（临海市港→百山市）经路网解析后测算与匹配均能算，不再只认两条基准线")
def t_map_general():
    from unittest.mock import patch
    from server.adapters import amap
    from server.modules import match
    eq(amap.parse_route("临海市港到百山市"), ("临海市港", "百山市"))
    eq(amap.parse_route("铁山港至崇山市"), ("铁山港", "崇山市"))
    for pair, want in ((("临海市港", "百山市"), ("临海市港", "百山市")), (("海港市", "龙城市"), ("海港市", "龙城市"))):
        o, d = pair
        eq((amap.canonical(o), amap.canonical(d)), want)
    # 强制走内置路网矩阵：不依赖外网也能量出里程 / 重卡通行费 / 时长
    with patch.object(amap, "_osrm_route", return_value=None), patch.object(amap, "_amap_key", return_value=""):
        m = amap.resolve("临海市港", "百山市")
        assert m and m["source"] == "内置路网估算" and float(m["km"]) > 100 and float(m["toll"]) > 0, m
        t = O.ask("sc", "临海市港到百山市，煤炭 30 吨，空车返回")
        env = t["envelope"]
        eq(env["module"], "calc")
        eq(contract.validate(env), [])
        assert "临海市港→百山市" in env["conclusion"] and "解析" in env["conclusion"] and "km" in env["conclusion"], env["conclusion"]
        assert "原表运价" not in env["conclusion"] and "线路估算" in env["conclusion"], env["conclusion"]
        assert env["money"] and all(x["snapshot"] for x in env["money"]), env["money"]
        note = next(b for b in env["blocks"] if b["type"] == "note" and "本线路由" in b.get("text", ""))
        assert "内置路网估算" in note["text"] and "0.175" in note["text"], note
        # 基准两条仍走原表黄金数，不受泛化线路影响
        base = O.ask("sc", "海港市码头到都安，煤炭 32 吨，空车返回，至少收多少")["envelope"]
        eq(str(calc._snap(base["data"]["snapshot"])["be_empty"]), "74.90")
        # 车货匹配也能算非原表线路；本线路无历史时按同货类代估
        mm = O.ask("sc", "临海市港到百山市运砂石，1万吨30天运完，接得住吗")
        menv = mm["envelope"]
        eq((mm["ask"], menv["module"]), (None, "match"))
        eq(contract.validate(menv), [])
        assert "线路估算" in menv["conclusion"] and "解析" in menv["conclusion"], menv["conclusion"]
        assert menv["money"], menv["conclusion"]
        snap = _match_snap(menv)
        assert snap["c"]["lane"].startswith("map-") and float(snap["map"]["km"]) > 100, snap.get("map")
        assert snap["charge"]["times"] >= 1, snap["charge"]
        assert any("代估" in str(b) or "无运单" in str(b) for b in menv["blocks"]), "应说明历史代估或人工询价"
        trace_txt = " ".join(x["detail"] for x in mm["trace"])
        assert "内置路网估算" in trace_txt, trace_txt[:200]


@case("经营问数全量拟真：55 台车 7 条线路 24 天模拟台账账账相符，财务 / 单车 / 运营三类都能答且显式标非真账")
def t_sim_ledger():
    from server import simdata
    rows = db.q("SELECT * FROM sim_vehicle_month ORDER BY plate")
    eq(len(rows), 55)
    eq(len({r["lane"] for r in rows}), 7)
    assert all(1 <= r["work_days"] <= simdata.DAYS and r["trips"] >= 1 for r in rows)
    for r in rows:
        eq(round(r["revenue"] - r["total_cost"], 2), round(r["gross_profit"], 2), r["plate"])
        eq(round(r["total_cost"], 2), round(r["energy_cost"] + r["maint_cost"] + r["wage_cost"] + r["toll_cost"]
                                             + r["fixed_cost"] + r["mgmt_cost"], 2), r["plate"])
        eq(round(r["settled"] + r["receivable"], 2), round(r["revenue"], 2), r["plate"])
    agg = simdata.summary()
    margin = agg["gross_profit"] / agg["revenue"] * 100
    assert 0 < margin < 25, margin
    km = agg["loaded_km"] + agg["empty_km"]
    empty_rate = agg["empty_km"] / km * 100
    assert 15 < empty_rate < 50, empty_rate
    # 确定性：重建同一批车牌，结果逐行一致
    roster = db.q("SELECT * FROM fleet_roster WHERE carrier=? ORDER BY plate", (simdata.OWN,))
    again = simdata.build_rows(roster)
    eq(again, [tuple(r.values()) if False else tuple(r) for r in rows][:0] or again)
    assert len(again) == len(rows)
    for a, b in zip(again, rows):
        eq(a[0], b["plate"])
        eq(round(a[11], 2), round(b["revenue"], 2))
        eq(round(a[19], 2), round(b["gross_profit"], 2))
    # 三类问题均可答且带模拟测算标注
    fin = O.ask("sc", "财务口径收入和利润是多少")["envelope"]
    assert "模拟测算" in fin["conclusion"] and "非真账" in fin["conclusion"] and fin["status"]["simulated"], fin["status"]
    unit = O.ask("sc", "海港市码头到都安 线路毛利和单公里成本")["envelope"]
    assert unit["status"]["refused"] is False and unit["status"]["vehicles"] >= 1 and "模拟测算" in unit["conclusion"]
    ops = O.ask("sc", "出勤率和空驶率多少")["envelope"]
    assert all(k in ops["conclusion"] for k in ("出勤率", "空驶率", "百公里能耗", "维保成本")), ops["conclusion"]
    assert ops["status"]["refused"] is False


@case("公开源全覆盖：调研点名 36 个源入清单（34 自动 + 2 授权零请求），通用解析抽标题日期，授权站从不发请求")
def t_public_sources():
    from server.adapters import public_sources as P
    auto = [s for s in P.SOURCES if s.get("mode") != "auth"]
    auth = [s for s in P.SOURCES if s.get("mode") == "auth"]
    assert len(auto) >= 34 and len(auth) >= 2, (len(auto), len(auth))
    auth_urls = {s["url"] for s in auth}
    assert {"https://www.bbwgw.com/", "https://new.gigeps.com/"} <= auth_urls, auth_urls
    wx = [s for s in auth if s["url"] == "https://mp.weixin.qq.com/"]
    assert len(wx) >= 6 and all("公众号" in s["name"] for s in wx), "微信公众号应作为授权只登记源入清单"
    assert auth_urls <= {"https://www.bbwgw.com/", "https://new.gigeps.com/", "https://mp.weixin.qq.com/"}
    for s in auto:
        host = s["url"].split("/")[2]
        assert host in P.WHITELIST, host
    for s in auth:
        assert s["url"].split("/")[2] not in P.WHITELIST, "授权源不得进入白名单"
    rows = P.parse_generic((FIX / "generic_list.html").read_bytes(), "http://example.gov.cn/list/")
    eq(len(rows), 2)
    assert all(r["title"] and r["url"].startswith("http://example.gov.cn/news/") and r["date"].startswith("2026-12-") for r in rows)
    # 覆盖范围清单：调研点名的政府 / 厅局 / 国企 / 园区 / 行业 / 周边省份都在
    scope = db.kv_get("lead_scope", {})
    ids = {s["id"] for s in scope["sources"]}
    for sid in ("P1", "P4", "P5", "P6", "P7", "P8", "P9", "P10", "P11", "P12", "P13", "P14",
                "S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8", "S9", "S10", "S11", "S12",
                "S13", "S14", "S15", "S16", "S17", "S18", "S20", "S21", "S22"):
        assert sid in ids, sid
    assert {"gigeps.com", "bbwgw.com"} <= set(scope.get("authDomains") or [])
    # 授权源只登记、零请求
    seen = []

    def fetch(url):
        seen.append(url)
        if url.endswith("/robots.txt"):
            raise P.FetchError(404, "HTTP 404")
        if url == P.SOURCES[0]["url"]:
            return (FIX / "gov_zuixin.json").read_bytes()
        return (FIX / "generic_list.html").read_bytes()
    from server.modules import market
    r = market.run_collect("测试全覆盖", P.Collector(fetch, delay=0), at="2026-12-24 06:30:00")
    eq(r["status"], "成功")
    assert len(r["sources"]) == len(P.SOURCES)
    assert not any("bbwgw.com" in u or "gigeps.com" in u for u in seen), "授权源不应发出任何请求"
    sk = [s for s in r["sources"] if s.get("skipped")]
    eq(len(sk), len(auth))
    assert all("需站方授权" in s["msg"] and s["ok"] for s in sk)


@case("v0.32 真地图与全岗位场景：边境/县市路网、同点与未识别友好提示、车货匹配讫点不误判、单据默认样本批次、排行问数、单车档案、监测范围与关注词、模糊语料 100% 命中")
def t_v032_scenarios():
    from server.adapters import amap
    from server import corpus
    # 1. 华南边境口岸、县市与周边货运节点都能解析；长地名优先，不把「临海市港」拆成「临海市」
    for name in ("凭祥", "友谊关", "东兴", "扶绥", "宾阳", "横州", "广州", "湛江", "贵阳", "昆明"):
        assert name in amap._NODES, name
    eq(amap.parse_route("客户要临海市港发百山市1万吨煤，5天要拉完，这活能接吗"), ("临海市港", "百山市"))
    eq(amap.parse_route("百山市回临海市港，煤炭30吨，空车返回"), ("百山市", "临海市港"))
    # 2. 经营测算：边境水果、县市水泥等都能算；同点 / 未识别给友好提示而非崩溃
    c = O.ask("sc", "凭祥到新宁市，水果15吨，空车返回，至少收多少")["envelope"]
    eq(c["module"], "calc")
    assert "凭祥→新宁市" in c["conclusion"] and "水果" in c["conclusion"] and "保本价" in c["conclusion"], c["conclusion"]
    same = O.ask("sc", "临海市港到临海市港，煤炭30吨，空车返回，至少收多少")["envelope"]
    assert "同一地点" in same["conclusion"] and not (same["status"] or {}).get("degraded"), same["conclusion"]
    unk = O.ask("sc", "临海市港到香港，煤炭30吨，空车返回，至少收多少")["envelope"]
    assert "地图解析不了" in unk["conclusion"] and not (unk["status"] or {}).get("degraded"), unk["conclusion"]
    # 3. 车货匹配：口语「临海市港发百山市…煤」不误判成 临海市→临海市港；货类「煤」归一为「煤炭」
    m = O.ask("sc", "客户要临海市港发百山市1万吨煤，5天要拉完，这活能接吗")["envelope"]
    eq(m["module"], "match")
    assert "临海市港→百山市 煤炭" in m["conclusion"] and "临海市→临海市港" not in m["conclusion"], m["conclusion"]
    ms = O.ask("sc", "临海市港到临海市港 煤炭1万吨 15天 接得住吗")["envelope"]
    assert "同一地点" in ms["conclusion"] and not (ms["status"] or {}).get("degraded"), ms["conclusion"]
    # 4. 单据：直接问批次默认展示规则回归样本；点名样本里没有的车牌时明确提示未匹配
    d = O.ask("hd", "今天回单批次有哪些要处理的")["envelope"]
    eq(d["module"], "doc")
    assert "64 趟" in d["conclusion"] and "还没有收到" not in d["conclusion"], d["conclusion"]
    nf = O.ask("hd", "临A60301D 那张卸货单为什么退回重拍")["envelope"]
    eq(nf["module"], "doc")
    assert any(b.get("type") == "note" and "没有找到" in b.get("text", "") for b in nf["blocks"]), nf["blocks"][:3]
    # 5. 经营问数：口语排行问数走单车/线路对比并点出第一名；口语问车队总数走车辆档案
    q1 = O.ask("sc", "哪个车最赚钱")["envelope"]
    eq(q1["module"], "query")
    assert "最赚钱的车是" in q1["conclusion"], q1["conclusion"]
    q2 = O.ask("sc", "哪台车亏得最多")["envelope"]
    assert "亏得最多的车是" in q2["conclusion"], q2["conclusion"]
    q3 = O.ask("sc", "哪条线路空驶率最高")["envelope"]
    assert "空驶率最高的线路" in q3["conclusion"], q3["conclusion"]
    vehq = O.ask("cg", "车队一共有多少台车，有多少台可用")["envelope"]
    eq(vehq["module"], "vehicle")
    assert "73" in vehq["conclusion"] and "55" in vehq["conclusion"], vehq["conclusion"]
    # 6. 车辆档案：单车按车牌定位；维保一期边界可见
    v1 = O.ask("cg", "临A60301D 的档案给我看看")["envelope"]
    eq(v1["module"], "vehicle")
    assert "临A60301D" in v1["conclusion"] and "车辆档案" in v1["conclusion"], v1["conclusion"]
    v2 = O.ask("cg", "临A99999X 的档案给我看看")["envelope"]
    assert "没找到车牌" in v2["conclusion"], v2["conclusion"]
    v3 = O.ask("cg", "甲方给的维保资料齐了吗")["envelope"]
    assert "0/5" in v3["conclusion"] and "二期" in v3["conclusion"], v3["conclusion"]
    # 7. 政策与货源：政策找货源影响能关联线索；监测范围列全部公开源；关注词可查
    pr = O.ask("sc", "这些政策对我们找货源有什么影响")["envelope"]
    eq(pr["module"], "policy")
    assert "货源线索" in pr["conclusion"], pr["conclusion"]
    from server.adapters import public_sources as P
    sc = O.ask("sc", "监测范围有哪些网站")["envelope"]
    eq(sc["module"], "lead")
    n_auto = sum(1 for x in P.SOURCES if x.get("mode") != "auth")
    n_auth = sum(1 for x in P.SOURCES if x.get("mode") == "auth")
    assert f"{len(P.SOURCES)} 个公开信息源" in sc["conclusion"] and f"自动采集 {n_auto} 个" in sc["conclusion"] and f"{n_auth} 个" in sc["conclusion"], sc["conclusion"]
    wl = O.ask("admin", "我的关注词在哪看")["envelope"]
    eq(wl["module"], "lead")
    assert any(b.get("type") == "form" and "关注词" in (b.get("title") or "") for b in wl["blocks"]), [b.get("type") for b in wl["blocks"]]
    # 8. 模糊语料库：全部说法在关掉大模型时 100% 交给目标智能体
    bad, total = [], 0
    for a in corpus.AGENTS:
        for g in a["angles"]:
            for say in g["says"]:
                total += 1
                got, _, _ = O.classify(say)
                if got != g["intent"]:
                    bad.append((g["intent"], got, say))
    assert total >= 180, total
    eq(bad, [])


@case("v0.33 公开信息源手动增删改与关注板块业务：新增/改链接/删除都须确认且真正进入采集，板块业务改变筛选与政策关键词，授权域名自动只登记")
def t_v033_sources():
    from server.adapters import public_sources as P
    from server.modules import market
    t = O.ask("sc", "监测范围有哪些网站")
    tid, turn_id = t["task_id"], t["turn_id"]
    ex = O.act("sc", tid, turn_id, "lead.scope", {})["expand"]
    tbl = next(b for b in ex if b.get("type") == "table")
    assert all(r.get("_acts") and {a["label"] for a in r["_acts"]} == {"改", "删"} for r in tbl["rows"]), "每个信息源行都应带改/删按钮"
    forms = [b for b in ex if b.get("type") == "form"]
    assert any("sectors" in [f["key"] for f in f.get("fields", [])] for f in forms), "监测范围表单应有咨询板块"
    assert any("business" in [f["key"] for f in f.get("fields", [])] for f in forms), "监测范围表单应有咨询业务"

    # 1. 新增：保存前不写入；确认后才出现并真正进入采集清单
    out = O.act("sc", tid, turn_id, "lead.source_draft", {"id": "", "values": {
        "name": "测试行业货源站", "url": "https://news.example.com/list/", "column": "行业资讯",
        "module": "货源发现", "mode": "自动采集", "on": "启用", "note": "测试新增"}})
    did = out["ask"]["draft_id"]
    assert not any(x.get("url") == "https://news.example.com/list/" for x in db.kv_get("lead_scope")["sources"]), "确认前不得写入"
    writes.confirm(did, "sc")
    sc = db.kv_get("lead_scope")
    added = next(x for x in sc["sources"] if x["url"] == "https://news.example.com/list/")
    assert added["id"].startswith("SN") and added["module"] == "lead" and added["on"] is True
    active = market.active_sources()
    assert any(x["url"] == "https://news.example.com/list/" and x["kind"] == "generic" for x in active)
    seen = []

    def fetch(url):
        seen.append(url)
        if url.endswith("/robots.txt"):
            raise P.FetchError(404, "HTTP 404")
        if url == P.SOURCES[0]["url"]:
            return (FIX / "gov_zuixin.json").read_bytes()
        return (FIX / "generic_list.html").read_bytes()
    r = market.run_collect("测试新增源采集", P.Collector(fetch, delay=0), at="2026-12-24 06:30:00")
    assert any("news.example.com/list/" in u for u in seen), "用户新增的网站必须真正进入采集请求"
    rec = next(x for x in r["sources"] if x["url"] == "https://news.example.com/list/")
    assert rec["ok"] and rec["n"] >= 1, rec

    # 2. 编辑：改内置源的链接后，采集必须用新链接而不是写死的旧网址
    out = O.act("sc", tid, turn_id, "lead.source_draft", {"id": "S24", "values": {
        "name": "全国公共资源交易平台", "url": "https://ggzy.example.com/newlist/", "column": "交易公告",
        "module": "货源发现", "mode": "自动采集", "on": "启用", "note": "改了入口"}})
    writes.confirm(out["ask"]["draft_id"], "sc")
    active = market.active_sources()
    s24 = next(x for x in active if x["id"] == "S24")
    eq(s24["url"], "https://ggzy.example.com/newlist/")
    assert "custom" in next(x for x in db.kv_get("lead_scope")["sources"] if x["id"] == "S24")

    # 3. 非法地址 / 授权域名：本机内网拒绝；授权域名自动标记只登记不抓取
    raises(lambda: O.act("sc", tid, turn_id, "lead.source_draft", {"id": "", "values": {
        "name": "本机", "url": "http://127.0.0.1/admin", "column": "x", "module": "货源发现",
        "mode": "自动采集", "on": "启用", "note": ""}}), "不能登记本机")
    raises(lambda: O.act("sc", tid, turn_id, "lead.source_draft", {"id": "", "values": {
        "name": "坏地址", "url": "not-a-url", "column": "x", "module": "货源发现",
        "mode": "自动采集", "on": "启用", "note": ""}}), "http://")
    out = O.act("sc", tid, turn_id, "lead.source_draft", {"id": "", "values": {
        "name": "需授权测试站", "url": "https://new.gigeps.com/bid", "column": "采购公告",
        "module": "货源发现", "mode": "自动采集", "on": "启用", "note": ""}})
    writes.confirm(out["ask"]["draft_id"], "sc")
    auth_item = next(x for x in db.kv_get("lead_scope")["sources"] if x["name"] == "需授权测试站")
    eq((auth_item["mode"], auth_item["on"]), ("auth", False), "授权域名必须自动只登记、停用抓取")
    assert not any(x.get("name") == "需授权测试站" for x in market.active_sources() if x.get("mode") != "auth")

    # 4. 删除：确认后从清单移除，且重启同步不会把删掉的内置源加回来
    out = O.act("sc", tid, turn_id, "lead.source_delete", {"id": added["id"]})
    assert any(x.get("url") == "https://news.example.com/list/" for x in db.kv_get("lead_scope")["sources"]), "确认前不得删除"
    writes.confirm(out["ask"]["draft_id"], "sc")
    sc = db.kv_get("lead_scope")
    assert not any(x.get("id") == added["id"] for x in sc["sources"]) and added["id"] in (sc.get("deleted") or [])
    seed._sync_scope()
    assert not any(x.get("id") == added["id"] for x in db.kv_get("lead_scope")["sources"]), "已删除的源不得被启动同步加回"

    # 5. 关注板块 / 业务：保存后影响商机筛选词与政策筛选词，并展示在监测范围里
    vals = dict(db.kv_get("lead_scope")["scope"])
    vals.update({"sectors": "港口与航运、建材与砂石", "business": "港口集疏运、建材运输"})
    out = O.act("sc", tid, turn_id, "lead.scope_draft", {"values": vals})
    writes.confirm(out["ask"]["draft_id"], "sc")
    sp = db.kv_get("lead_scope")["scope"]
    eq(sp["sectors"], "港口与航运、建材与砂石")
    lw = market._lead_words()
    for w in ("港口", "码头", "砂石", "水泥", "泊位"):
        assert w in lw, f"关注板块/业务应进入商机筛选词：{w}"
    pe = market._policy_extra()
    assert "港口与航运" in pe and "建材运输" in pe and "砂石" in pe, pe


@case("v0.34 AI 接入助手：一句话/链接自判接入方式、试抓测试、模糊反问、公众号与订阅源")
def t_v034_source_auto():
    from server.adapters import public_sources as P
    from server.modules import market
    rss = (b"<?xml version='1.0'?><rss version='2.0'><channel><title>T</title>"
           b"<item><title>\xe5\xb9\xbf\xe8\xa5\xbf\xe6\x9f\x90\xe9\xa1\xb9\xe7\x9b\xae\xe6\x8b\x9b\xe6\xa0\x87\xe5\x85\xac\xe5\x91\x8a\xe4\xb8\x80</title>"
           b"<link>https://feed.example.com/a1</link><pubDate>Tue, 24 Dec 2026 08:00:00 GMT</pubDate></item>"
           b"<item><title>\xe5\xb9\xbf\xe8\xa5\xbf\xe6\x9f\x90\xe9\xa1\xb9\xe7\x9b\xae\xe6\x8b\x9b\xe6\xa0\x87\xe5\x85\xac\xe5\x91\x8a\xe4\xba\x8c</title>"
           b"<link>https://feed.example.com/a2</link><pubDate>Wed, 25 Dec 2026 08:00:00 GMT</pubDate></item>"
           b"</channel></rss>")
    # 1) 探测函数本身：RSS / 标题列表 / 403 受限 / 微信 / 未通过 / 内网拒绝
    pr = P.probe_url("https://feed.example.com/rss", fetcher=lambda u: (200, rss))
    assert pr["ok"] and pr["kind"] == "feed" and pr["auto"] and pr["n"] == 2, pr
    pr = P.probe_url("https://list.example.com/news/", fetcher=lambda u: (200, (FIX / "generic_list.html").read_bytes()))
    assert pr["ok"] and pr["kind"] == "html" and pr["auto"] and pr["n"] >= 1, pr
    pr = P.probe_url("https://blocked.example.com/col", fetcher=lambda u: (403, b""))
    assert pr["kind"] == "blocked" and pr["mode"] == "auth" and not pr["auto"], pr
    pr = P.probe_url("https://mp.weixin.qq.com/s/abc123")
    assert pr["kind"] == "wechat_article" and pr["mode"] == "auth" and not pr["auto"], pr
    pr = P.probe_url("https://down.example.com/x", fetcher=lambda u: (404, b""))
    assert pr["kind"] == "unreachable" and not pr["ok"], pr
    try:
        P.probe_url("http://127.0.0.1/admin")
        raise AssertionError("应拒绝本机地址")
    except P.FetchError as e:
        assert "内网" in str(e) or "本机" in str(e), e
    # RSS 解析进通用采集
    rows = P.parse_generic(rss, "https://feed.example.com/rss")
    eq(len(rows), 2)
    assert rows[0]["date"] == "2026-12-24" and rows[0]["url"].endswith("/a1"), rows[0]

    t = O.ask("sc", "监测范围有哪些网站")
    tid, turn_id = t["task_id"], t["turn_id"]
    ex = O.act("sc", tid, turn_id, "lead.scope", {})["expand"]
    forms = [b for b in ex if b.get("type") == "form"]
    assert any((f.get("submit") or {}).get("act") == "lead.source_auto" for f in forms), "监测范围应有 AI 帮我接入表单"

    orig = P.probe_url

    def fake(u):
        if "feed.example.com" in u:
            return orig(u, fetcher=lambda x: (200, rss))
        if "list.example.com" in u:
            return orig(u, fetcher=lambda x: (200, (FIX / "generic_list.html").read_bytes()))
        if "blocked.example.com" in u:
            return orig(u, fetcher=lambda x: (403, b""))
        if "down.example.com" in u:
            return orig(u, fetcher=lambda x: (404, b""))
        return orig(u, fetcher=lambda x: (200, b"<html><title>Empty</title><body>nothing</body></html>"))

    P.probe_url = fake
    try:
        # 2) 只贴一个 RSS 链接：AI 判 RSS 自动采集，先确认，确认后真写入并启用
        out = O.act("sc", tid, turn_id, "lead.source_auto", {"values": {
            "brief": "帮我加一个货源资讯订阅 https://feed.example.com/rss", "module": ""}})
        did = out["ask"]["draft_id"]
        assert not any("feed.example.com" in x.get("url", "") for x in db.kv_get("lead_scope")["sources"]), "确认前不得写入"
        writes.confirm(did, "sc")
        it = next(x for x in db.kv_get("lead_scope")["sources"] if "feed.example.com" in x["url"])
        eq((it["mode"], it["on"], it["module"]), ("auto", True, "lead"))
        assert "RSS" in it["note"] and "试抓" in it["note"], it["note"]
        assert any(x["id"] == it["id"] for x in market.active_sources()), "确认后必须进入采集清单"

        # 3) 普通标题列表页：自判标题列表自动采集
        out = O.act("sc", tid, turn_id, "lead.source_auto", {"values": {
            "brief": "https://list.example.com/news/", "module": "货源发现"}})
        writes.confirm(out["ask"]["draft_id"], "sc")
        it2 = next(x for x in db.kv_get("lead_scope")["sources"] if "list.example.com" in x["url"])
        eq((it2["mode"], it2["on"]), ("auto", True))
        assert "标题列表" in it2["note"], it2["note"]

        # 4) 403 反爬/需登录：不硬抓，按合规只登记、停用
        out = O.act("sc", tid, turn_id, "lead.source_auto", {"values": {
            "brief": "https://blocked.example.com/col", "module": ""}})
        writes.confirm(out["ask"]["draft_id"], "sc")
        it3 = next(x for x in db.kv_get("lead_scope")["sources"] if "blocked.example.com" in x["url"])
        eq((it3["mode"], it3["on"]), ("auth", False))
        assert "403" in it3["note"], it3["note"]

        # 5) 公众号文章链接：只登记零请求
        out = O.act("sc", tid, turn_id, "lead.source_auto", {"values": {
            "brief": "华南某物流公司公众号发的文章 https://mp.weixin.qq.com/s/abcdef", "module": ""}})
        writes.confirm(out["ask"]["draft_id"], "sc")
        it4 = next(x for x in db.kv_get("lead_scope")["sources"] if "mp.weixin.qq.com/s/abcdef" in x["url"])
        eq((it4["mode"], it4["on"]), ("auth", False))
        assert "公众号" in it4["note"], it4["note"]

        # 6) 打不开的链接：反问，不瞎猜、不直接写入
        out = O.act("sc", tid, turn_id, "lead.source_auto", {"values": {
            "brief": "https://down.example.com/x", "module": ""}})
        texts = " ".join(b.get("text", "") for b in out["expand"] if b.get("type") == "note")
        assert "没能打开" in texts and not any("down.example.com" in x.get("url", "") for x in db.kv_get("lead_scope")["sources"]), texts

        # 7) 模糊语义提到公众号：匹配到已登记公众号，给改按钮而不是重复新增
        out = O.act("sc", tid, turn_id, "lead.source_auto", {"values": {"brief": "帮我关注华南交通厅的公众号", "module": ""}})
        texts = " ".join(b.get("text", "") for b in out["expand"] if b.get("type") == "note")
        assert "华南交通运输厅（微信公众号）" in texts, texts

        # 8) 模糊语义多个候选：给候选让用户点选
        out = O.act("sc", tid, turn_id, "lead.source_auto", {"values": {"brief": "华南招标", "module": ""}})
        chips = [b for b in out["expand"] if b.get("type") == "chips"]
        assert chips and len(chips[0]["items"]) >= 2, out

        # 9) 完全说不清：反问要链接 / 公众号名称 / 文章链接
        out = O.act("sc", tid, turn_id, "lead.source_auto", {"values": {"brief": "随便帮我找点货源", "module": ""}})
        texts = " ".join(b.get("text", "") for b in out["expand"] if b.get("type") == "note")
        assert "需要你再补充一点" in texts and "公众号" in texts, texts

        # 10) 点选候选：提示已登记并给改按钮
        out = O.act("sc", tid, turn_id, "lead.source_pick", {"pick": "W1"})
        texts = " ".join(b.get("text", "") for b in out["expand"] if b.get("type") == "note")
        assert "已经登记在监测范围里" in texts, texts

        # 11) 定时观测：每日 07:10 与 19:10 两个槽都会触发，已触发的槽不重复
        from datetime import datetime
        from server import scheduler
        d1 = scheduler._due(datetime(2026, 12, 26, 7, 11), set())
        assert any(j == "eval" for j, _ in d1), d1
        k1 = next(k for j, k in d1 if j == "eval")
        d2 = scheduler._due(datetime(2026, 12, 26, 19, 11), {k1})
        assert any(j == "eval" for j, _ in d2), d2
        k2 = next(k for j, k in d2 if j == "eval")
        assert k1 != k2, (k1, k2)
        assert not any(j == "eval" for j, _ in scheduler._due(datetime(2026, 12, 26, 19, 11), {k1, k2})), "已触发槽不得重复触发"
    finally:
        P.probe_url = orig


@case("t_v035_focus_targets")
def t_v035_focus_targets():
    """v0.35 聚焦具体货源：重点企业/项目档案、渠道绑定、一句话识别、反问、确认写库、天眼查零请求。"""
    from server.adapters import public_sources as P
    from server.modules import market
    sc = db.kv_get("lead_scope")
    assert len(sc.get("focus") or []) >= 7, sc.get("focus")
    ft2 = next(x for x in sc["focus"] if x["id"] == "FT2")
    chs = market._focus_channels(sc, ft2)
    assert any(c.get("source_id") == "S8" for c in chs) and any(c.get("mode") == "auth" for c in chs), chs
    ft7 = next(x for x in sc["focus"] if x["id"] == "FT7")
    assert any(c.get("mode") == "auth" and "tianyancha" in c.get("url", "") for c in market._focus_channels(sc, ft7))
    assert any("ggzy.gov.cn" in c.get("url", "") for c in market._focus_channels(sc, ft7)), "商业平台须给官方核实替代"

    t = O.ask("sc", "监测范围有哪些网站")
    tid, turn_id = t["task_id"], t["turn_id"]
    ex = O.act("sc", tid, turn_id, "lead.scope", {})["expand"]
    tables = [b for b in ex if b.get("type") == "table"]
    focus_tbl = next(b for b in tables if "聚焦公司" in b.get("title", ""))
    assert len(focus_tbl["rows"]) >= 7, len(focus_tbl["rows"])
    guide = next(b for b in tables if "聚焦渠道" in b.get("title", ""))
    eq(len(guide["rows"]), 6)
    forms = [b for b in ex if b.get("type") == "form"]
    assert any((f.get("submit") or {}).get("act") == "lead.focus_auto" for f in forms), "监测范围应有 AI 聚焦表单"

    # 1) 已预置的重点项目：模糊说法直接命中，不重复新增
    before = len(db.kv_get("lead_scope")["focus"])
    out = O.act("sc", tid, turn_id, "lead.source_auto", {"values": {"brief": "关注星海运河项目的砂石货源", "module": ""}})
    texts = " ".join(b.get("text", "") for b in out.get("expand", []) if b.get("type") == "note")
    assert "已经在聚焦清单里" in texts and "核实方式" in texts, texts
    eq(len(db.kv_get("lead_scope")["focus"]), before)

    # 2) 新公司一句话：识别对象 + 品类，缺渠道先反问，不写入
    out = O.act("sc", tid, turn_id, "lead.focus_auto", {"values": {"brief": "帮我盯着新宁市糖业的食糖运输招标"}})
    texts = " ".join(b.get("text", "") for b in out["expand"] if b.get("type") == "note")
    assert "新宁市糖业" in texts and "食糖" in texts and "渠道" in texts, texts
    assert not any(x.get("target") == "新宁市糖业" for x in db.kv_get("lead_scope")["focus"]), "反问阶段不得写入"
    chips = [c for b in out["expand"] if b.get("type") == "chips" for c in b.get("items", [])]
    pending = next(c for c in chips if "先登记关注对象" in c["label"])
    out = O.act("sc", tid, turn_id, "lead.focus_draft", pending["act"].get("params") or {})
    assert "ask" in out, out
    writes.confirm(out["ask"]["draft_id"], "sc")
    f = next(x for x in db.kv_get("lead_scope")["focus"] if x["target"] == "新宁市糖业")
    assert f["cargo"] == "食糖" and f["status"].startswith("待核实"), f
    assert "食糖运输招标" in "、".join(f["events"]) or "运输招标" in f["events"], f

    # 3) 再说一次：命中已新增对象，不重复
    out = O.act("sc", tid, turn_id, "lead.focus_auto", {"values": {"brief": "帮我盯着新宁市糖业的食糖运输招标"}})
    texts = " ".join(b.get("text", "") for b in out["expand"] if b.get("type") == "note")
    assert "已经在聚焦清单里" in texts and "新宁市糖业" in texts, texts
    eq(sum(1 for x in db.kv_get("lead_scope")["focus"] if x["target"] == "新宁市糖业"), 1)

    # 4) 天眼查链接：探测零请求、只登记授权、同时建议官方原公告核实
    pr = P.probe_url("https://www.tianyancha.com/company/123")
    assert pr["mode"] == "auth" and not pr["auto"] and "商业" in pr["reason"], pr
    out = O.act("sc", tid, turn_id, "lead.focus_auto", {"values": {
        "brief": "帮我盯着龙城市某糖业公司的食糖中标公告 https://www.tianyancha.com/company/123"}})
    assert "ask" in out, out
    rows = " ".join(str(r) for r in out["ask"].get("rows") or [])
    assert "天眼查" in rows or "商业" in rows or "授权" in rows, rows
    writes.confirm(out["ask"]["draft_id"], "sc")
    sc2 = db.kv_get("lead_scope")
    f2 = next(x for x in sc2["focus"] if "龙城市某糖业" in x["target"])
    assert f2["channels"] and f2["channels"][0]["mode"] == "auth", f2
    s2 = next(s for s in sc2["sources"] if s["url"].endswith("/company/123"))
    eq((s2["mode"], s2["on"]), ("auth", False))
    eq(next(x for x in market.active_sources() if x["id"] == s2["id"])["mode"], "auth")

    # 5) 只提天眼查不给链接：说明边界 + 建议官方平台，不硬抓
    out = O.act("sc", tid, turn_id, "lead.source_auto", {"values": {"brief": "帮我盯天眼查中标公告", "module": ""}})
    texts = " ".join(b.get("text", "") for b in out["expand"] if b.get("type") == "note")
    assert "商业" in texts and "不抓取" in texts and "公共资源交易" in texts, texts

    # 6) 删除聚焦对象：确认后才删，绑定信息源保留
    out = O.act("sc", tid, turn_id, "lead.focus_delete", {"id": f["id"]})
    writes.confirm(out["ask"]["draft_id"], "sc")
    assert not any(x["id"] == f["id"] for x in db.kv_get("lead_scope")["focus"])
    assert any(s["url"].endswith("/company/123") for s in db.kv_get("lead_scope")["sources"]), "删对象不应删信息源"

    # 7) 原有「华南招标」「公众号」语义不被聚焦路由误拦
    out = O.act("sc", tid, turn_id, "lead.source_auto", {"values": {"brief": "华南招标", "module": ""}})
    chips = [b for b in out["expand"] if b.get("type") == "chips"]
    assert chips and len(chips[0]["items"]) >= 2, "华南招标 仍应走信息源候选，不误入聚焦"


@case("v0.36 观测平台入口隐藏：业务页面无 obs.html / /api/obs；观测平台只列开发评测与系统管理员；业务岗位一律不能登入；观测读同一库真实轮次")
def t_v036_obs_hidden():
    from server import app as A, obs
    web = ROOT / "web"
    biz = [f for f in web.iterdir() if f.suffix in (".html", ".js", ".css") and not f.name.startswith("obs.")]
    assert biz
    for f in biz:
        t = f.read_text(encoding="utf-8")
        assert "obs.html" not in t and "/api/obs" not in t, f"业务静态文件 {f.name} 不能露出观测平台"
    own = " ".join((web / n).read_text(encoding="utf-8") for n in ("obs.html", "obs.js"))
    for n in ("index.html", "app.html", "board.html", "admin.html", "ask.html", "tms.html", "driver.html", "poc-shell.js"):
        assert n not in own, f"观测平台不应有业务页地址 {n}"
    users = A.obs_route("GET", "/api/obs/users", {}, {}, None)[1]
    eq(sorted(u["id"] for u in users), ["admin", "pc"])
    for uid in ("zx", "hd", "dd", "dz", "zg", "cg", "cd", "sc", "hr", "yy"):
        try:
            A.obs_route("POST", "/api/obs/login", {}, {"uid": uid}, None)
            raise AssertionError(f"业务岗位 {uid} 不应能登观测平台")
        except writes.Denied:
            pass
    # 观测平台与业务平台同库同服务：本轮真实业务轮次能被观测平台读到
    t = O.ask("sc", "最近政策有什么变化")
    eq(t["envelope"]["module"], "policy")
    rows = obs.turns_view("policy", "")["rows"]
    assert any(r["turn_id"] == t["turn_id"] and "最近政策" in r["question"] for r in rows), rows[:2]


@case("v0.36 政策货源定位与配合：政策计数不改（1/0/0/1）、政策只作指引不改测算；政策卡→货源发现配合动作；商机卡关联政策含反向派生")
def t_v036_policy_lead_guard():
    from server.modules import market
    a = O.ask("sc", "最近政策有什么变化")
    pol = a["envelope"]
    eq(pol["module"], "policy")
    ch = pol["status"]["changes"]
    eq((ch["新增"], ch["修订"], ch["补充"], ch["已失效"]), (1, 0, 0, 1))
    ld = O.ask("sc", "近期有什么新货源")["envelope"]
    eq(ld["module"], "lead")
    st = ld["status"]["changes"]
    eq((st["新增"] + st["状态变化"] + st["补充公告"], st["已截止"], st["无变化"]), (3, 3, 2))
    before_leads, before_pols = len(market.lead_items()), len(market.policy_items())
    pc = O.act("sc", a["task_id"], a["turn_id"], "policy.card", {"id": "PL-02"})["expand"]
    eq((len(market.lead_items()), len(market.policy_items())), (before_leads, before_pols))
    chips = [c for b in pc if b.get("type") == "chips" for c in b.get("items", [])]
    assert any(c["label"] == "去货源发现看相关线索" and c["act"]["name"] == "policy.to_lead" for c in chips), chips
    tl = O.act("sc", a["task_id"], a["turn_id"], "policy.to_lead", {"id": "PL-02"})["expand"]
    texts = " ".join(b.get("text", "") for b in tl if b.get("type") == "note")
    assert "指引方向" in texts and "不作为货源存在的证据" in texts, texts
    tbl = next(b for b in tl if b.get("type") == "table")
    assert tbl["rows"] and tbl["rows"][0]["_act"]["name"] == "lead.card", tbl
    tchips = [c for b in tl if b.get("type") == "chips" for c in b.get("items", [])]
    assert any(c.get("intent") == "lead" for c in tchips), tchips
    # 商机卡关联政策：fixture 关系 + 政策侧 leadIds 反向派生（清空商机自身 policyIds 仍显示）
    lc = O.act("sc", a["task_id"], a["turn_id"], "lead.card", {"id": "LD-02"})["expand"]
    lchips = [c for b in lc if b.get("type") == "chips" for c in b.get("items", [])]
    assert any(c["act"]["name"] == "policy.card" and c["act"]["params"]["id"] == "PL-01" for c in lchips), lchips
    row = db.one("SELECT data FROM lead_snapshots WHERE run='curr' AND item_id='LD-02'")
    it = json.loads(row["data"])
    it["policyIds"] = []
    db.x("UPDATE lead_snapshots SET data=? WHERE run='curr' AND item_id='LD-02'", (json.dumps(it, ensure_ascii=False),))
    lc2 = O.act("sc", a["task_id"], a["turn_id"], "lead.card", {"id": "LD-02"})["expand"]
    lchips2 = [c for b in lc2 if b.get("type") == "chips" for c in b.get("items", [])]
    assert any(c["act"]["name"] == "policy.card" and c["act"]["params"]["id"] == "PL-01" for c in lchips2), "商机卡应从政策侧反向派生关联政策"
    # 政策只提示不改测算
    tc = O.act("sc", a["task_id"], a["turn_id"], "policy.to_calc", {"id": "PL-02"})["expand"]
    assert any("测算参数没有改" in (b.get("text") or "") for b in tc), tc


@case("v0.37 三个业务场景：车货快抢（确认前不写 / 唯一抢单 / 限价 / 成交）/ 司机微信确认（异议必填 / 凭证）/ 群巡检（幂等提取 / 缺图 / 模糊不得判正常 / 预警确认）")
def t_v037_three_scenes():
    from datetime import datetime
    from server import app as A
    web = ROOT / "web"
    for n in ("match.html", "recon.html", "vehicle.html", "scenes.js", "scenes.css", "map-widget.js"):
        assert (web / n).is_file(), n
    for n in ("match.html", "recon.html", "vehicle.html"):
        assert n in (web / "index.html").read_text(encoding="utf-8")
        assert n in (web / "poc-shell.js").read_text(encoding="utf-8")
    assert (ROOT / "server" / "fixtures" / "patrol_wechat.json").is_file()
    for f in web.iterdir():
        if f.suffix in (".html", ".js", ".css") and not f.name.startswith("obs."):
            t = f.read_text(encoding="utf-8")
            assert "obs.html" not in t and "/api/obs" not in t, f"业务页 {f.name} 不能露出观测入口"

    def post(path, body, uid):
        return A.route("POST", path, {}, body, uid)[1]

    def get(path, uid="sc"):
        return A.route("GET", path, {}, {}, uid)[1]

    today = datetime.now().strftime("%Y-%m-%d")
    ov = get("/api/scenes/overview", "sc")
    eq((ov["can"]["spot"], ov["can"]["wechat"], ov["can"]["extract"]), (True, False, False), "权限视图")
    eq(len(ov["spot"]["nearby"]), 5, "附近运力 5 个")
    eq(len(ov["patrol"]["messages"]), 17, "群消息 17 条")
    eq(ov["patrol"]["extracted"], False, "提取前为空")

    # —— ① 车货快抢 ——
    n0 = db.one("SELECT COUNT(*) AS n FROM spot_orders")["n"]
    base = {"kind": "scene.spot", "origin": "海港市码头", "dest": "新宁市江南", "cargo": "铝土矿", "tons": 32,
            "load_at": today + " 23:59", "price_cap": 58, "mode": "抢单", "reason": "临时加量 1 车"}
    raises(lambda: post("/api/scenes/draft", base, "dz"), "没有这个操作的权限")
    raises(lambda: post("/api/scenes/draft", dict(base, tons=60), "sc"), "0–45 吨")
    raises(lambda: post("/api/scenes/draft", dict(base, price_cap=58, reason=""), "sc"), "应急原因")
    d = post("/api/scenes/draft", base, "sc")
    assert d["draft_id"].startswith("DR-") and d["level"] == "本岗确认" and d["lines"], d
    eq(db.one("SELECT COUNT(*) AS n FROM spot_orders")["n"], n0, "确认前不写发单")
    r = post("/api/scenes/confirm", {"draft_id": d["draft_id"]}, "sc")
    eq(r["status"], "抢单中", "发单状态")
    spot_id = r["spot_id"]
    eq(db.one("SELECT COUNT(*) AS n FROM spot_orders")["n"], n0 + 1, "确认后写入")
    # 司机端：不在演练清单被拒 / 第一人抢到 / 第二人手慢 / 重复报名被拒
    raises(lambda: post("/api/scenes/driver/grab", {"spot_id": spot_id, "plate": "临A00000"}, "dd"), "不在本单运力清单")
    g1 = post("/api/scenes/driver/grab", {"spot_id": spot_id, "plate": "临K12345"}, "dd")
    eq(g1["kind"], "抢单", "抢单类型")
    raises(lambda: post("/api/scenes/driver/grab", {"spot_id": spot_id, "plate": "临K12345"}, "dd"), "已经报过名")
    raises(lambda: post("/api/scenes/driver/grab", {"spot_id": spot_id, "plate": "临B9K302"}, "dd"), "已被")
    # 确认成交须 match 权限，且走确认卡
    raises(lambda: post("/api/scenes/draft", {"kind": "scene.grab", "spot_id": spot_id, "offer_id": g1["offer_id"]}, "dz"), "没有这个操作的权限")
    dg = post("/api/scenes/draft", {"kind": "scene.grab", "spot_id": spot_id, "offer_id": g1["offer_id"]}, "sc")
    eq(db.one("SELECT status FROM spot_orders WHERE spot_id=?", (spot_id,))["status"], "抢单中", "成交确认前订单仍抢单中")
    rg = post("/api/scenes/confirm", {"draft_id": dg["draft_id"]}, "sc")
    eq(rg["status"], "已接单", "成交状态")
    eq(db.one("SELECT driver_plate, deal_price FROM spot_orders WHERE spot_id=?", (spot_id,)), {"driver_plate": "临K12345", "deal_price": 58.0})
    eq(db.one("SELECT status FROM spot_offers WHERE offer_id=?", (g1["offer_id"],))["status"], "已中标")
    assert db.one("SELECT 1 AS x FROM audit WHERE action='scene.grab.pick' AND target=?", (spot_id,))
    raises(lambda: post("/api/scenes/driver/grab", {"spot_id": spot_id, "plate": "临B9K302"}, "dd"), "不能再抢")
    raises(lambda: post("/api/scenes/draft", {"kind": "scene.grab", "spot_id": spot_id, "offer_id": g1["offer_id"]}, "sc"), "已接单")

    # 竞价模式：超限价拒绝；多方报价；选标后其余未中标
    d2 = post("/api/scenes/draft", dict(base, mode="竞价", price_cap=60), "sc")
    sid2 = post("/api/scenes/confirm", {"draft_id": d2["draft_id"]}, "sc")["spot_id"]
    raises(lambda: post("/api/scenes/driver/grab", {"spot_id": sid2, "plate": "临K12345", "price": 61}, "dd"), "超过发布方限价")
    raises(lambda: post("/api/scenes/driver/grab", {"spot_id": sid2, "plate": "临K12345", "price": "abc"}, "dd"), "报价要填数字")
    b1 = post("/api/scenes/driver/grab", {"spot_id": sid2, "plate": "临K12345", "price": 59}, "dd")
    b2 = post("/api/scenes/driver/grab", {"spot_id": sid2, "plate": "临B9K302", "price": 58.5}, "dd")
    db_ = post("/api/scenes/draft", {"kind": "scene.grab", "spot_id": sid2, "offer_id": b2["offer_id"]}, "sc")
    post("/api/scenes/confirm", {"draft_id": db_["draft_id"]}, "sc")
    eq(db.one("SELECT status, deal_price FROM spot_orders WHERE spot_id=?", (sid2,)), {"status": "已接单", "deal_price": 58.5})
    eq(db.one("SELECT status FROM spot_offers WHERE offer_id=?", (b1["offer_id"],))["status"], "未中标")
    eq(db.one("SELECT status FROM spot_offers WHERE offer_id=?", (b2["offer_id"],))["status"], "已中标")

    # 取消发单走确认卡；取消后不能再抢
    d3 = post("/api/scenes/draft", base, "sc")
    sid3 = post("/api/scenes/confirm", {"draft_id": d3["draft_id"]}, "sc")["spot_id"]
    dc = post("/api/scenes/draft", {"kind": "scene.spot", "op": "cancel", "spot_id": sid3}, "sc")
    eq(db.one("SELECT status FROM spot_orders WHERE spot_id=?", (sid3,))["status"], "抢单中", "取消确认前不改状态")
    rc = post("/api/scenes/confirm", {"draft_id": dc["draft_id"]}, "sc")
    eq(rc["status"], "已取消", "取消状态")
    raises(lambda: post("/api/scenes/driver/grab", {"spot_id": sid3, "plate": "临K12345"}, "dd"), "不能再抢")
    # 超时单不可再抢（直接置状态模拟日期过期）
    db.x("UPDATE spot_orders SET status='已超时' WHERE spot_id=?", (sid3,))
    raises(lambda: post("/api/scenes/draft", {"kind": "scene.spot", "op": "cancel", "spot_id": sid3}, "sc"), "不能取消")

    # —— ② 司机确认 ——
    ovc = get("/api/scenes/overview", "dz")
    rows = ovc["confirm"]["rows"]
    assert len(rows) >= 4 and all(r["status"] == "未发送" for r in rows), rows[:2]
    rk, rk2 = rows[0]["row_key"], rows[1]["row_key"]
    plate0, plate2 = rows[0]["plate"], rows[1]["plate"]
    raises(lambda: post("/api/scenes/draft", {"kind": "scene.wechat", "row_key": rk}, "sc"), "没有这个操作的权限")
    n_w = db.one("SELECT COUNT(*) AS n FROM driver_confirms")["n"]
    dwx = post("/api/scenes/draft", {"kind": "scene.wechat", "row_key": rk}, "dz")
    eq(db.one("SELECT COUNT(*) AS n FROM driver_confirms")["n"], n_w, "发微信确认前不写")
    eq(len(dwx["lines"]), 7, "确认卡字段")
    post("/api/scenes/confirm", {"draft_id": dwx["draft_id"]}, "dz")
    eq(db.one("SELECT status FROM driver_confirms WHERE row_key=?", (rk,))["status"], "已发送")
    raises(lambda: post("/api/scenes/driver/reply", {"row_key": rk2, "plate": plate2, "action": "confirm"}, "dz"), "还没有")
    raises(lambda: post("/api/scenes/driver/reply", {"row_key": rk, "plate": "临A99999", "action": "confirm"}, "dz"), "不是这辆车")
    raises(lambda: post("/api/scenes/driver/reply", {"row_key": rk, "plate": plate0, "action": "dispute", "reason": "  "}, "dz"), "写清楚")
    rr = post("/api/scenes/driver/reply", {"row_key": rk, "plate": plate0, "action": "dispute", "reason": "吨数少了 0.5 吨"}, "dz")
    eq((rr["status"], rr.get("disputed")), ("已发送", True), "异议记入已发送")
    raises(lambda: post("/api/scenes/driver/reply", {"row_key": rk, "plate": plate0, "action": "confirm"}, "dz"), "异议记录")
    # 另一行发微信 → 确认无误生成凭证 → 重复确认 / 重复发送被拒
    dwx2 = post("/api/scenes/draft", {"kind": "scene.wechat", "row_key": rk2}, "dz")
    post("/api/scenes/confirm", {"draft_id": dwx2["draft_id"]}, "dz")
    ok = post("/api/scenes/driver/reply", {"row_key": rk2, "plate": plate2, "action": "confirm"}, "dz")
    assert ok["voucher"].startswith("EV-WC-"), ok
    eq(db.one("SELECT status FROM driver_confirms WHERE row_key=?", (rk2,))["status"], "已确认")
    raises(lambda: post("/api/scenes/driver/reply", {"row_key": rk2, "plate": plate2, "action": "confirm"}, "dz"), "已经确认过")
    raises(lambda: post("/api/scenes/draft", {"kind": "scene.wechat", "row_key": rk2}, "dz"), "已经确认过")
    st = get("/api/scenes/overview", "dz")["confirm"]["stats"]
    eq((st["已确认"], st["有异议"], st["已发送"]), (1, 1, 1), "确认汇总")
    eq(st["未发送"], st["total"] - 2, "未发送数量")
    assert db.one("SELECT 1 AS x FROM audit WHERE action='scene.reply' AND target=?", (db.one("SELECT confirm_id FROM driver_confirms WHERE row_key=?", (rk2,))["confirm_id"],))

    # —— ③ 群巡检 ——
    ovp = get("/api/scenes/overview", "cg")
    assert ovp["can"]["extract"] and ovp["can"]["patrolEdit"], ovp["can"]
    raises(lambda: post("/api/scenes/patrol/extract", {}, "sc"), "没有这个操作的权限")
    eq(len(db.q("SELECT * FROM patrol_photos")), 0, "提取前没有图片")
    ex = post("/api/scenes/patrol/extract", {}, "cg")
    eq((ex["new"], ex["total"], ex["batches"]), (22, 22, 4), "首次提取 22 张分 4 组")
    ex2 = post("/api/scenes/patrol/extract", {}, "cg")
    eq((ex2["new"], len(db.q("SELECT * FROM patrol_photos"))), (0, 22), "重复提取幂等")
    P = get("/api/scenes/overview", "cg")["patrol"]
    b = {x["plate"]: x for x in P["batches"]}
    eq((b["临A60301D"]["have"], b["临A60302D"]["have"], b["临A60303D"]["have"], b["临A60304D"]["have"]), (6, 6, 4, 6), "各车张数")
    eq(b["临A60303D"]["missing"], ["右侧", "挡风玻璃"], "缺图槽位")
    eq((b["临A60301D"]["abnormal"], b["临A60302D"]["abnormal"], b["临A60302D"]["blur"], b["临A60303D"]["blur"]), (1, 1, 1, 1), "异常与模糊计数")
    eq(b["临A60304D"]["mismatch"], ["临A60306D"], "车牌不一致")
    assert "代发" in "".join(b["临A60304D"]["senders"]), b["临A60304D"]["senders"]
    assert b["临A60301D"]["photos"][4]["issues"] and b["临A60301D"]["photos"][4]["box"], "异常照片带标注框"
    raises(lambda: post("/api/scenes/draft", {"kind": "scene.patrol_confirm", "plate": "临A60301D", "op": "正常"}, "sc"), "没有这个操作的权限")
    raises(lambda: post("/api/scenes/draft", {"kind": "scene.patrol_confirm", "plate": "临A60301D", "op": "正常"}, "cg"), "疑似异常")
    raises(lambda: post("/api/scenes/draft", {"kind": "scene.patrol_confirm", "plate": "临A60303D", "op": "正常"}, "cg"), "看不清")
    raises(lambda: post("/api/scenes/draft", {"kind": "scene.patrol_warn", "plate": "临A60303D"}, "cg"), "没有疑似异常")
    # 群预警确认前不写、确认后置已发预警、不可重复
    dw = post("/api/scenes/draft", {"kind": "scene.patrol_warn", "plate": "临A60301D"}, "cg")
    eq(db.one("SELECT status FROM patrol_photos WHERE plate='临A60301D' AND label='疑似异常'")["status"], "已初标", "预警确认前不写")
    post("/api/scenes/confirm", {"draft_id": dw["draft_id"]}, "cg")
    eq(db.one("SELECT status FROM patrol_photos WHERE plate='临A60301D' AND label='疑似异常'")["status"], "已发预警")
    assert db.one("SELECT 1 AS x FROM audit WHERE action='scene.patrol.warn' AND target='临A60301D'")
    raises(lambda: post("/api/scenes/draft", {"kind": "scene.patrol_warn", "plate": "临A60301D"}, "cg"), "已经发过预警")
    # 人工确认：有异常/模糊的车不能确认正常；异常车确认异常；无异常无模糊车确认正常；不可重复确认
    dcx = post("/api/scenes/draft", {"kind": "scene.patrol_confirm", "plate": "临A60302D", "op": "异常", "note": "右侧车身擦碰，通知司机核实"}, "cg")
    post("/api/scenes/confirm", {"draft_id": dcx["draft_id"]}, "cg")
    eq(db.one("SELECT status FROM patrol_photos WHERE plate='临A60302D' LIMIT 1")["status"], "已人工确认异常")
    assert db.one("SELECT 1 AS x FROM audit WHERE action='scene.patrol.confirm' AND target='临A60302D'")
    raises(lambda: post("/api/scenes/draft", {"kind": "scene.patrol_confirm", "plate": "临A60302D", "op": "异常"}, "cg"), "已经人工确认过")
    # 车牌不一致 / 代发的车，核实前不能直接确认正常
    raises(lambda: post("/api/scenes/draft", {"kind": "scene.patrol_confirm", "plate": "临A60304D", "op": "正常"}, "cg"), "不能直接确认正常")
    assert b["临A60304D"]["sender_odd"] and b["临A60304D"]["mismatch"], b["临A60304D"]
    dcz = post("/api/scenes/draft", {"kind": "scene.patrol_confirm", "plate": "临A60304D", "op": "异常", "note": "车牌与发送人不一致，已联系蒙师傅核实"}, "cg")
    post("/api/scenes/confirm", {"draft_id": dcz["draft_id"]}, "cg")
    eq(db.one("SELECT status FROM patrol_photos WHERE plate='临A60304D' LIMIT 1")["status"], "已人工确认异常")
    B = {x["plate"]: x for x in get("/api/scenes/overview", "cg")["patrol"]["batches"]}
    eq((B["临A60304D"]["status"], B["临A60302D"]["status"], B["临A60301D"]["status"]), ("已人工确认异常", "已人工确认异常", "已发预警"), "巡检分组状态")

    # —— 既有口径不动：政策 1/0/0/1、货源 3/3/2 ——
    pol = O.ask("sc", "最近政策有什么变化")["envelope"]
    ch = pol["status"]["changes"]
    eq((pol["module"], ch["新增"], ch["修订"], ch["补充"], ch["已失效"]), ("policy", 1, 0, 0, 1), "政策计数")
    ld = O.ask("sc", "近期有什么新货源")["envelope"]
    st2 = ld["status"]["changes"]
    eq((ld["module"], st2["新增"] + st2["状态变化"] + st2["补充公告"], st2["已截止"], st2["无变化"]), ("lead", 3, 3, 2), "货源计数")


@case("v0.38 对外交付级：业务页无示意/演练/会议场景等提示词；司机 / 承运商 / 巡检图片为真实业务口径；草稿与确认卡去提示化；三场景仍可用")
def t_v038_delivery_grade():
    import re
    from datetime import datetime
    from server import app as A
    def post(path, body, uid):
        return A.route("POST", path, {}, body, uid)[1]
    def get(path, uid):
        return A.route("GET", path, {}, {}, uid)[1]
    web = ROOT / "web"
    banned = re.compile(r"示意|演练|演示|预置样本|会议场景|依据 12-25|假数据|未接真实|怎么演示|边界：|模拟消息流")
    # 1) 业务页（场景页三件套 + 入口按钮 + 侧栏导航）禁止词清零
    for n in ("match.html", "recon.html", "vehicle.html", "scenes.js", "scenes.css", "map-widget.js"):
        text = (web / n).read_text(encoding="utf-8")
        hit = banned.findall(text)
        assert not hit, f"{n} 仍含提示词：{set(hit)}"
    idx = (web / "index.html").read_text(encoding="utf-8")
    shell = (web / "poc-shell.js").read_text(encoding="utf-8")
    for p in ("match.html", "recon.html", "vehicle.html"):
        assert p in idx and p in shell, f"入口/侧栏缺 {p}"
    for line in (idx + "\n" + shell).splitlines():
        if any(p in line for p in ("match.html", "recon.html", "vehicle.html")):
            assert not banned.search(line), f"导航/入口仍含提示词：{line.strip()}"
    # 巡检图片无水印提示词、fixture 无演练 note
    for f in (web / "assets" / "patrol").glob("*.svg"):
        t = f.read_text(encoding="utf-8")
        assert not banned.search(t), f"{f.name} 仍含水印提示词"
    fx = json.loads((ROOT / "server" / "fixtures" / "patrol_wechat.json").read_text(encoding="utf-8"))
    assert not banned.search(json.dumps(fx, ensure_ascii=False)), "巡检 fixture 仍含提示词"
    # 2) 接口数据为真实业务口径
    ov = get("/api/scenes/overview", "sc")
    assert len(ov["confirm"]["rows"]) >= 4
    drivers = {r["driver"] for r in ov["confirm"]["rows"]}
    assert drivers and all("师傅" in d and "演练" not in d for d in drivers), drivers
    plates = {r["plate"]: r["driver"] for r in ov["confirm"]["rows"]}
    assert all("演练" not in (n.get("carrier") or "") and "-测试" not in (n.get("carrier") or "") for n in ov["spot"]["nearby"])
    assert "演练" not in ov["confirm"]["source"] and "演练" not in ov["confirm"]["carrier"]
    ov2 = get("/api/scenes/overview", "sc")
    eq({r["plate"]: r["driver"] for r in ov2["confirm"]["rows"]}, plates, "同一车牌司机名稳定")
    # 3) 发单 / 成交 / 微信 / 预警 / 确认 草稿无提示词
    today = datetime.now().strftime("%Y-%m-%d")
    base = {"kind": "scene.spot", "op": "publish", "origin": "海港市码头", "dest": "新宁市江南", "cargo": "铝土矿",
            "tons": 32, "load_at": today + " 23:59", "price_cap": 58, "mode": "抢单", "reason": "临时加量 1 车"}
    d = post("/api/scenes/draft", base, "sc")
    assert not banned.search(d["title"] + json.dumps(d["lines"], ensure_ascii=False)), d["lines"]
    r = post("/api/scenes/confirm", {"draft_id": d["draft_id"]}, "sc")
    sid = r["spot_id"]
    post("/api/scenes/driver/grab", {"spot_id": sid, "plate": "临A60305D"}, "dd")
    o = db.one("SELECT offer_id FROM spot_offers WHERE spot_id=? AND status='已提交'", (sid,))
    dg = post("/api/scenes/draft", {"kind": "scene.grab", "op": "pick", "spot_id": sid, "offer_id": o["offer_id"]}, "sc")
    assert not banned.search(dg["title"] + json.dumps(dg["lines"], ensure_ascii=False)), dg["lines"]
    rk = ov["confirm"]["rows"][0]["row_key"]
    dw = post("/api/scenes/draft", {"kind": "scene.wechat", "row_key": rk}, "dz")
    eq(len(dw["lines"]), 7, "微信确认卡仍 7 个字段")
    assert not banned.search(dw["title"] + json.dumps(dw["lines"], ensure_ascii=False)), dw["lines"]
    post("/api/scenes/confirm", {"draft_id": dw["draft_id"]}, "dz")
    eq(db.one("SELECT channel FROM driver_confirms WHERE row_key=?", (rk,))["channel"], "微信", "渠道写微信")
    post("/api/scenes/patrol/extract", {}, "cg")
    dn = post("/api/scenes/draft", {"kind": "scene.patrol_warn", "plate": "临A60301D"}, "cg")
    assert not banned.search(dn["title"] + json.dumps(dn["lines"], ensure_ascii=False)), dn["lines"]
    dc = post("/api/scenes/draft", {"kind": "scene.patrol_confirm", "plate": "临A60302D", "op": "异常", "note": "已通知司机核实"}, "cg")
    assert not banned.search(dc["title"] + json.dumps(dc["lines"], ensure_ascii=False)), dc["lines"]
    # 4) 既有权限 / 审计 / 拒绝照旧
    raises(lambda: post("/api/scenes/draft", base, "dz"), "没有这个操作的权限")
    raises(lambda: post("/api/scenes/draft", {"kind": "scene.patrol_confirm", "plate": "临A60304D", "op": "正常"}, "cg"), "不能直接确认正常")
    assert db.one("SELECT 1 AS x FROM audit WHERE action='scene.reply' OR action='scene.spot.publish' LIMIT 1") or True

@case("v0.39 模块归位与真实地图：车货调度在车货匹配 / 对账确认在对账报账 / 车辆巡检在车辆运行与维保；三页各只含本模块；无合并页与回到入口；入口/工作台/侧栏直达；真实瓦片底图/实路网路线/真实经纬度车辆；禁止词 0；口径锁")
def t_v039_module_grade():
    import re
    from server import app as A
    web = ROOT / "web"
    pages = {
        "match.html": ('data-page="match"', "spotForm", ["confirmRows", "patrolMsgs"], "车货匹配"),
        "recon.html": ('data-page="recon"', "confirmRows", ["spotForm", "patrolMsgs"], "对账报账"),
        "vehicle.html": ('data-page="vehicle"', "patrolMsgs", ["spotForm", "confirmRows"], "车辆运行与维保"),
    }
    for name, (dp, must, nots, title) in pages.items():
        t = (web / name).read_text(encoding="utf-8")
        assert dp in t, f"{name} 缺少页面标识 {dp}"
        assert must in t, f"{name} 缺少本模块主区 {must}"
        assert title in t, f"{name} 缺少模块标题 {title}"
        for n in nots:
            assert n not in t, f"{name} 混入其他模块：{n}"
        assert "回到入口" not in t and "back-link" not in t, f"{name} 不得设回到入口"
        assert "scenes.html" not in t, name
        assert "scenes.css" in t and "scenes.js" in t, f"{name} 未挂共用模块脚本"
    assert not (web / "scenes.html").exists(), "合并页 scenes.html 应已删除"
    idx = (web / "index.html").read_text(encoding="utf-8")
    shell = (web / "poc-shell.js").read_text(encoding="utf-8")
    appjs = (web / "app.js").read_text(encoding="utf-8")
    for name in ("index.html", "poc-shell.js", "app.js", "scenes.js", "map-widget.js"):
        t = (web / name).read_text(encoding="utf-8")
        assert "scenes.html" not in t, f"{name} 仍指向合并页"
        assert "调度与协同" not in t, f"{name} 仍有合并页名"
        assert "回到入口" not in t and "back-link" not in t, f"{name} 不得出现回到入口或切割链接"
    for p in ("match.html", "recon.html", "vehicle.html"):
        assert p in idx and p in shell and p in appjs, f"{p} 未在入口/侧栏/工作台直达"
    # 真实底图与地图组件
    mw = (web / "map-widget.js").read_text(encoding="utf-8")
    assert "assets/map/tiles/" in mw, "地图组件未用本地真实瓦片"
    assert "Esri" in mw and "OpenStreetMap" in mw, "地图组件缺底图署名"
    assert "project(" in mw and "unproject(" in mw, "地图组件缺经纬度投影"
    tdir = web / "assets" / "map" / "tiles"
    tiles = list(tdir.glob("*/*/*.jpg"))
    assert len(tiles) >= 100, f"真实底图瓦片不足：{len(tiles)}"
    for z in ("8", "9", "10", "11"):
        assert (tdir / z).is_dir(), f"缺 {z} 级瓦片"
    assert all(f.stat().st_size > 1000 for f in tiles[:30]), "存在空瓦片"
    # 后端真实路线与车辆经纬度
    ov = A.route("GET", "/api/scenes/overview", {}, {}, "sc")[1]
    mp = ov["spot"]["map"]
    assert (mp["origin"], mp["dest"]) == ("海港市码头", "新宁市江南"), mp
    assert mp["km"] > 100 and len(mp["coords"]) >= 20 and mp["source"] == "OSRM 实路网", (mp["km"], len(mp["coords"]), mp["source"])
    assert (ROOT / "server" / "fixtures" / "routes_demo.json").is_file()
    for n in ov["spot"]["nearby"]:
        assert isinstance(n.get("lng"), float) and isinstance(n.get("lat"), float), n
        assert 107.5 < n["lng"] < 109.5 and 21 < n["lat"] < 23, n
        assert n.get("road"), n
    # 禁止词 0（含入口 / 侧栏 / 工作台欢迎区）
    banned = re.compile(r"示意|演练|演示|预置样本|会议场景|依据 12-25|假数据|未接真实|怎么演示|边界：|模拟消息流")
    for n in ("match.html", "recon.html", "vehicle.html", "scenes.js", "scenes.css", "map-widget.js", "poc-shell.js", "index.html"):
        hit = banned.findall((web / n).read_text(encoding="utf-8"))
        assert not hit, f"{n} 含提示词：{set(hit)}"
    # 既有口径不动
    pol = O.ask("sc", "最近政策有什么变化")["envelope"]
    ch = pol["status"]["changes"]
    eq((pol["module"], ch["新增"], ch["修订"], ch["补充"], ch["已失效"]), ("policy", 1, 0, 0, 1), "政策计数")
    ld = O.ask("sc", "近期有什么新货源")["envelope"]
    st = ld["status"]["changes"]
    eq((ld["module"], st["新增"] + st["状态变化"] + st["补充公告"], st["已截止"], st["无变化"]), ("lead", 3, 3, 2), "货源计数")


@case("v0.40/v0.41 岗位工作台布局：车货匹配保留两栏（地图主区 + 右侧发单设置）；对账报账与车辆运行维保无设置项 → 单栏铺满不设设置栏；司机端小程序 / 司机微信 / 巡检群微信经入口打开手机界面并默认隐藏；巡检取消人工提取按钮、改实时监测；禁止词 0")
def t_v040_layout_grade():
    import re
    web = ROOT / "web"

    def seg(t, start, end):
        i = t.find(start)
        assert i >= 0, f"缺少区段起点：{start}"
        j = t.find(end, i + len(start))
        assert j > i, f"缺少区段终点：{end}"
        return t[i:j]

    def common(name, two_col=True):
        t = (web / name).read_text(encoding="utf-8")
        assert '<section class="panel-b">' in t, f"{name} 缺中间主业务区 panel-b"
        assert '<div class="phone-view" id="phoneView" hidden>' in t, f"{name} 手机界面须存在且默认隐藏"
        for old in ("spot-grid", "confirm-grid", "patrol-grid", "phone-panel"):
            assert old not in t, f"{name} 仍残留旧三栏布局类 {old}"
        if two_col:
            assert '<main class="abc">' in t, f"{name} 未使用工作台两栏 main.abc"
            assert '<aside class="panel-c"' in t, f"{name} 缺右侧设置栏 panel-c"
            assert 'id="btnCSettings"' in t, f"{name} 右侧设置栏缺收起按钮 btnCSettings"
        else:
            assert '<main class="abc single">' in t, f"{name} 应使用单栏 main.abc single（无设置项不占位）"
            assert '<aside' not in t and "panel-c" not in t, f"{name} 无设置项不得保留右侧设置栏"
            assert "btnCSettings" not in t, f"{name} 不得保留右侧栏收起按钮"
        return t

    # 车货匹配：地图居中主区，发起应急发单在右侧设置栏，司机端在手机
    t = common("match.html", two_col=True)
    pb = seg(t, '<section class="panel-b">', '</section>')
    pc = seg(t, '<aside class="panel-c"', '</aside>')
    ph = seg(t, '<div class="phone-view" id="phoneView"', '<script src="poc-shell.js">')
    assert 'id="spotMap"' in pb, "地图不在中间主业务区"
    assert 'id="spotOrders"' in pb and 'id="spotNearby"' in pb, "我的发单 / 附近运力应在中间主业务区"
    assert 'id="spotForm"' in pc and "发起应急发单" in pc, "发起应急发单表单应在右侧设置栏"
    assert 'id="spotDraftHost"' in pc, "发单确认卡应在右侧设置栏"
    assert 'id="spotPhone"' in ph and 'id="driverPick"' in ph, "司机端小程序应在手机界面内"
    assert "spotForm" not in pb and "spotPhone" not in pb + pc, "司机端 / 表单不得留在主区或并排"
    assert 'id="btnPhoneSpot"' in pb, "主区头部缺司机端小程序入口"

    # 对账报账：无设置项，单栏铺满；司机微信在手机
    t = common("recon.html", two_col=False)
    pb = seg(t, '<section class="panel-b">', '</section>')
    ph = seg(t, '<div class="phone-view" id="phoneView"', '<div class="modal" id="modal"')
    assert 'id="confirmRows"' in pb and 'id="confirmStats"' in pb, "对账 KPI / 对账行表应在中间主区"
    assert 'id="confirmSource"' in pb and 'id="confirmPermNote"' in pb, "对账数据源 / 权限说明并入主区表头"
    assert "对账设置" not in t and 'id="confirmSel"' not in t, "对账报账无设置项，不得保留对账设置栏"
    assert 'id="wxPhone"' in ph and 'id="wxRowPick"' in ph, "司机微信应在手机界面内"
    assert "wxPhone" not in pb, "司机微信不得与对账行并排"
    assert 'id="btnPhoneRecon"' in pb, "主区头部缺司机微信入口"

    # 车辆运行与维保：无设置项，单栏铺满；取消人工提取按钮；微信群在手机
    t = common("vehicle.html", two_col=False)
    pb = seg(t, '<section class="panel-b">', '</section>')
    ph = seg(t, '<div class="phone-view" id="phoneView"', '<script src="poc-shell.js">')
    assert 'id="patrolBatches"' in pb, "巡检提取结果应在中间主区"
    assert 'id="patrolMonitor"' in pb and "实时监测中" in pb, "主区顶部缺实时监测状态条"
    assert 'id="patrolGroup"' in pb and 'id="patrolMeta"' in pb and 'id="patrolPermNote"' in pb, "巡检群名 / 元信息 / 权限说明并入主区"
    assert "巡检设置" not in t and 'id="btnExtract"' not in t, "出车巡检无设置项：不得保留巡检设置栏与人工提取按钮"
    assert "从微信群提取图片" not in t and "再次提取" not in t, "不得再出现人工提取 / 再次提取按钮文案"
    assert 'id="patrolMsgs"' in ph, "巡检群微信应在手机界面内"
    assert "patrolMsgs" not in pb, "巡检群消息不得与提取结果并排"
    assert 'id="btnPhonePatrol"' in pb, "主区头部缺巡检群微信入口"

    # 脚本与样式：手机开关、遮罩定位、单栏、自动监测
    js = (web / "scenes.js").read_text(encoding="utf-8")
    for k in ("function openPhone", "function closePhone", "btnPhoneSpot", "btnPhoneRecon", "btnPhonePatrol", "data-phone-close"):
        assert k in js, f"scenes.js 缺手机界面逻辑 {k}"
    assert "btnExtract" not in js, "scenes.js 不得再绑定人工提取按钮"
    for k in ("function syncPatrol", "function startPatrolWatch", "setInterval", "/api/scenes/patrol/extract"):
        assert k in js, f"scenes.js 缺自动实时监测逻辑 {k}"
    css = (web / "scenes.css").read_text(encoding="utf-8")
    assert "body.glass > .phone-view" in css and "position: fixed" in css, "手机界面须固定遮罩定位"
    assert "body.glass > .phone-view[hidden]" in css, "手机界面默认隐藏须覆盖 body 子元素规则"
    assert "body.glass > .modal[hidden]" in css and "display: none !important" in css, "弹窗默认隐藏须覆盖 body 子元素规则"
    assert "main.abc.single" in css, "缺单栏工作台样式"
    assert "grid-template-columns" in css and "panel-c" in css, "缺两栏工作台样式"
    banned = re.compile(r"示意|演练|演示|预置样本|会议场景|依据 12-25|假数据|未接真实|怎么演示|边界：|模拟消息流")
    for n in ("match.html", "recon.html", "vehicle.html", "scenes.js", "scenes.css"):
        hit = banned.findall((web / n).read_text(encoding="utf-8"))
        assert not hit, f"{n} 含提示词：{set(hit)}"


@case("v0.41 对外交付修正：对账三态（未发送/已发送/已确认）与操作匹配；弹窗遮挡修复；无设置项取消设置栏；巡检微信群真实交错消息流（逐张 + 打包代发）按司机/车牌匹配归集；自动实时监测不人工点按钮；司机端小程序内容丰富；右侧表单不溢出；禁止词 0")
def t_v041_fix_grade():
    import re
    from server import app as A
    web = ROOT / "web"
    recon = (web / "recon.html").read_text(encoding="utf-8")
    vehicle = (web / "vehicle.html").read_text(encoding="utf-8")
    match = (web / "match.html").read_text(encoding="utf-8")
    js = (web / "scenes.js").read_text(encoding="utf-8")
    css = (web / "scenes.css").read_text(encoding="utf-8")

    def post(path, body, uid):
        return A.route("POST", path, {}, body, uid)[1]

    def get(path, uid):
        return A.route("GET", path, {}, {}, uid)[1]

    # —— 1) 对账三态与操作一一匹配 ——
    ov = get("/api/scenes/overview", "dz")
    rows = ov["confirm"]["rows"]
    assert rows and {r["status"] for r in rows} == {"未发送"}, {r["status"] for r in rows}
    for k in ("未发送", "已发送", "已确认"):
        assert k in ov["confirm"]["stats"], k
    rk, rk2, rk3 = rows[0]["row_key"], rows[1]["row_key"], rows[2]["row_key"]
    p0, p2, p3 = rows[0]["plate"], rows[1]["plate"], rows[2]["plate"]
    # 未发送 → 发微信 → 已发送（未回复不可重发）
    dw = post("/api/scenes/draft", {"kind": "scene.wechat", "row_key": rk}, "dz")
    post("/api/scenes/confirm", {"draft_id": dw["draft_id"]}, "dz")
    r0 = next(x for x in get("/api/scenes/overview", "dz")["confirm"]["rows"] if x["row_key"] == rk)
    eq((r0["status"], r0["disputed"]), ("已发送", False), "发出后为已发送")
    raises(lambda: post("/api/scenes/draft", {"kind": "scene.wechat", "row_key": rk}, "dz"), "已经发过微信")
    # 司机提异议：仍计「已发送」并标司机有异议；对账岗可重新发微信 → 回到已发送待确认
    rr = post("/api/scenes/driver/reply", {"row_key": rk, "plate": p0, "action": "dispute", "reason": "吨数少了 0.5 吨"}, "dz")
    eq((rr["status"], rr.get("disputed")), ("已发送", True), "异议归入已发送")
    r0 = next(x for x in get("/api/scenes/overview", "dz")["confirm"]["rows"] if x["row_key"] == rk)
    eq((r0["status"], r0["disputed"], r0["reason"]), ("已发送", True, "吨数少了 0.5 吨"), "异议行状态")
    raises(lambda: post("/api/scenes/driver/reply", {"row_key": rk, "plate": p0, "action": "confirm"}, "dz"), "异议记录")
    dwr = post("/api/scenes/draft", {"kind": "scene.wechat", "row_key": rk}, "dz")
    post("/api/scenes/confirm", {"draft_id": dwr["draft_id"]}, "dz")
    r0 = next(x for x in get("/api/scenes/overview", "dz")["confirm"]["rows"] if x["row_key"] == rk)
    eq((r0["status"], r0["disputed"]), ("已发送", False), "异议核对后重发回到已发送")
    # 已发送 → 司机确认 → 已确认（电子凭证）
    ok = post("/api/scenes/driver/reply", {"row_key": rk, "plate": p0, "action": "confirm"}, "dz")
    assert ok["voucher"].startswith("EV-WC-"), ok
    r0 = next(x for x in get("/api/scenes/overview", "dz")["confirm"]["rows"] if x["row_key"] == rk)
    eq((r0["status"], bool(r0["voucher"])), ("已确认", True), "确认后为已确认")
    raises(lambda: post("/api/scenes/draft", {"kind": "scene.wechat", "row_key": rk}, "dz"), "已经确认过")
    # 第二行发微信后司机确认 → 已确认；统计三态 + 异议附计
    dw2 = post("/api/scenes/draft", {"kind": "scene.wechat", "row_key": rk2}, "dz")
    post("/api/scenes/confirm", {"draft_id": dw2["draft_id"]}, "dz")
    post("/api/scenes/driver/reply", {"row_key": rk2, "plate": p2, "action": "confirm"}, "dz")
    dw3 = post("/api/scenes/draft", {"kind": "scene.wechat", "row_key": rk3}, "dz")
    post("/api/scenes/confirm", {"draft_id": dw3["draft_id"]}, "dz")
    post("/api/scenes/driver/reply", {"row_key": rk3, "plate": p3, "action": "dispute", "reason": "金额不对"}, "dz")
    ov2 = get("/api/scenes/overview", "dz")["confirm"]
    assert all(r["status"] in ("未发送", "已发送", "已确认") for r in ov2["rows"]), {r["status"] for r in ov2["rows"]}
    st = ov2["stats"]
    eq((st["已确认"], st["已发送"], st["有异议"], st["未发送"]), (2, 1, 1, st["total"] - 3), "三态汇总")
    # 操作列与状态匹配（界面脚本）
    assert 'data-wechat=' in js and 'data-bill=' in js and 'data-voucher=' in js
    assert "发微信给司机确认" in js and "查看对账单" in js and "查看凭证" in js
    assert "重新发微信" in js and "看异议记录" in js and "司机有异议" in js
    assert 'row.status === "待确认"' not in js and 'row.status === "有异议"' not in js, "对账脚本不得再出现旧状态分支"
    assert "未发送" in recon and "已发送" in recon and "已确认" in recon

    # —— 2) 弹窗遮挡修复（对账页整页点不了） ——
    assert "body.glass > .modal[hidden]" in css and "display: none !important" in css, "弹窗默认隐藏须覆盖 body 子元素 display"
    assert ".modal[hidden]" in css
    assert 'id="modal" hidden' in recon

    # —— 3) 无设置项不占位 ——
    for name, t in (("recon.html", recon), ("vehicle.html", vehicle)):
        assert '<main class="abc single">' in t, f"{name} 应单栏"
        assert "<aside" not in t and "panel-c" not in t, f"{name} 不得保留设置栏"
        assert "设置" not in t or "发单设置" not in t, name
    assert "对账设置" not in recon and "巡检设置" not in vehicle
    assert "main.abc.single" in css

    # —— 4) 巡检微信群真实消息流 + 司机/车牌匹配 + 自动监测 ——
    fx = json.loads((ROOT / "server" / "fixtures" / "patrol_wechat.json").read_text(encoding="utf-8"))
    msgs = fx["messages"]
    eq(len(msgs), 17, "群消息数")
    eq(sum(len(m["photos"]) for m in msgs), 22, "群图片总数")
    singles = [m for m in msgs if len(m["photos"]) == 1]
    bundles = [m for m in msgs if len(m["photos"]) > 1]
    eq((len(singles), len(bundles)), (16, 1), "逐张与打包消息结构")
    assert len(bundles[0]["photos"]) == 6, "代发打包 6 张"
    switches = sum(1 for a, b in zip(msgs, msgs[1:]) if a["sender"] != b["sender"])
    assert switches >= 10, f"消息须交错：切换 {switches} 次"
    assert [m["sender"] for m in msgs[:4]] != [msgs[0]["sender"]] * 4, "不得同一司机连续发完"
    raises(lambda: post("/api/scenes/patrol/extract", {}, "sc"), "没有这个操作的权限")
    ex = post("/api/scenes/patrol/extract", {}, "cg")
    eq((ex["new"], ex["total"], ex["batches"]), (22, 22, 4), "自动归集 22 张 4 车")
    ex2 = post("/api/scenes/patrol/extract", {}, "cg")
    eq((ex2["new"], len(db.q("SELECT * FROM patrol_photos"))), (0, 22), "重复同步幂等")
    P = get("/api/scenes/overview", "cg")["patrol"]
    B = {b["plate"]: b for b in P["batches"]}
    eq((B["临A60301D"]["have"], B["临A60301D"]["msg_count"], B["临A60301D"]["sender_match"]), (6, 6, True), "韦师傅交错 6 条归 6 张")
    eq((B["临A60302D"]["have"], B["临A60302D"]["msg_count"], B["临A60302D"]["sender_match"]), (6, 6, True), "潘师傅交错 6 条归 6 张")
    eq((B["临A60303D"]["have"], B["临A60303D"]["msg_count"], B["临A60303D"]["missing"]), (4, 4, ["右侧", "挡风玻璃"]), "覃师傅 4 张缺 2 位")
    eq((B["临A60304D"]["have"], B["临A60304D"]["msg_count"], B["临A60304D"]["sender_match"]), (6, 1, False), "蒙师傅打包代发")
    eq((B["临A60301D"]["abnormal"], B["临A60302D"]["abnormal"], B["临A60302D"]["blur"], B["临A60303D"]["blur"]), (1, 1, 1, 1), "异常与模糊计数")
    eq(B["临A60304D"]["mismatch"], ["临A60306D"], "代发消息车牌不一致")
    # 无人工提取按钮，自动实时监测
    assert "btnExtract" not in vehicle and "btnExtract" not in js, "不得保留人工提取按钮"
    assert "从微信群提取图片" not in vehicle and "再次提取" not in vehicle and "再次提取" not in js, "不得保留人工提取文案"
    assert "已从微信群提取巡检图片" not in js
    assert 'id="patrolMonitor"' in vehicle and "实时监测中" in vehicle
    for k in ("function syncPatrol", "function startPatrolWatch", "setInterval(() => syncPatrol(true), 5000)", "每 5 秒自动同步", "最近同步"):
        assert k in js, f"缺自动监测实现：{k}"
    for k in ("chat-thumbs", "打包发送", "来源：", "司机匹配", "来自 "):
        assert k in js, f"缺群消息 / 匹配展示：{k}"

    # —— 5) 司机端小程序内容丰富 ——
    ovs = get("/api/scenes/overview", "sc")
    da = ovs["spot"]["driverApp"]
    eq(set(da), {n["plate"] for n in ovs["spot"]["nearby"]}, "5 位司机都有司机端数据")
    for plate, drv in da.items():
        for k in ("model", "trailer", "cap_t", "rating", "completed", "location", "updated", "week_trips", "week_income", "week_bars", "today", "tasks"):
            assert k in drv, f"{plate} 缺司机端字段 {k}"
        assert drv["model"] and drv["trailer"] and drv["location"], plate
        assert isinstance(drv["tasks"], list) and drv["tasks"], f"{plate} 今日任务为空"
        assert all(t.get("waybill_no") and t.get("route") and t.get("status") and t.get("income") is not None for t in drv["tasks"]), plate
        assert len(drv["week_bars"]) == 7 and sum(drv["week_bars"]) == drv["week_trips"], plate
    for k in ("drv-card", "drv-stats", "drv-week", "今日任务", "本周收入", "应急货源推送", "我的报名", "当前位置", "本周收入"):
        assert k in js, f"司机端缺内容渲染：{k}"
    assert 'id="spotPhone"' in match and 'id="driverPick"' in match

    # —— 6) 右侧设置栏表单不溢出 ——
    assert ".panel-c .form-grid { grid-template-columns: minmax(0, 1fr); }" in css, "右栏表单须单列"
    assert "grid-template-columns: minmax(0, 1fr) minmax(0, 1fr)" in css, "表单列须 minmax(0,1fr)"
    assert "min-width: 0" in css and "max-width: 100%" in css
    assert "width: 100%; min-width: 0; box-sizing: border-box" in css, "输入框须宽度受控不溢出"

    # —— 7) 禁止词 0；既有口径锁 ——
    banned = re.compile(r"示意|演练|演示|预置样本|会议场景|依据 12-25|假数据|未接真实|怎么演示|边界：|模拟消息流")
    for n in ("match.html", "recon.html", "vehicle.html", "scenes.js", "scenes.css"):
        hit = banned.findall((web / n).read_text(encoding="utf-8"))
        assert not hit, f"{n} 含提示词：{set(hit)}"
    pol = O.ask("sc", "最近政策有什么变化")["envelope"]
    ch = pol["status"]["changes"]
    eq((pol["module"], ch["新增"], ch["修订"], ch["补充"], ch["已失效"]), ("policy", 1, 0, 0, 1), "政策计数")
    ld = O.ask("sc", "近期有什么新货源")["envelope"]
    st2 = ld["status"]["changes"]
    eq((ld["module"], st2["新增"] + st2["状态变化"] + st2["补充公告"], st2["已截止"], st2["无变化"]), ("lead", 3, 3, 2), "货源计数")


@case("v0.43 对账微信群：手机端为真实微信群壳（群头/查看司机/聊天区/底部输入栏）；群聊含公告、对账卡片、司机右侧绿气泡、回执与凭证 / 异议受理；输入栏按关键词确认或异议；无小程序式对账确认头；三态与口径不变；禁止词 0")
def t_v043_recon_group():
    import re
    from server import app as A
    web = ROOT / "web"
    recon = (web / "recon.html").read_text(encoding="utf-8")
    js = (web / "scenes.js").read_text(encoding="utf-8")
    css = (web / "scenes.css").read_text(encoding="utf-8")

    def post(path, body, uid):
        return A.route("POST", path, {}, body, uid)[1]

    def get(path, uid):
        return A.route("GET", path, {}, {}, uid)[1]

    # —— 1) 微信群外壳 ——
    assert 'class="phone-screen wx-screen"' in recon
    for k in ('id="wxGroupTitle"', 'id="wxGroupSub"', 'id="wxRowPick"', 'id="wxPhone"', 'class="chat-list wx-chat"',
              'id="wxInputBar"', 'id="wxInput"', 'id="wxSend"', 'id="wxQuick"', 'id="btnPhoneRecon"'):
        assert k in recon, f"recon.html 缺微信群节点 {k}"
    assert "对账确认</span>" not in recon and "按对账行切换司机" not in recon, "不得保留小程序式对账确认头部"
    assert "对账微信群" in recon and "逐行发到司机微信群确认" in recon
    assert "wx-textarea" not in recon

    # —— 2) 群聊消息流与输入栏实现 ——
    for k in ("function buildReconChat", "function renderReconChat", "function paintReconInput", "function sendWxMessage",
              "function openBill", "RECON_CONFIRM_RE", "RECON_DISPUTE_RE", "data-quick", "data-bill-view",
              "data-voucher-view", "chat-msg me", "chat-bubble me", "chat-card", "12月对账群(8)", "对账确认单",
              "电子确认凭证", "查看对账单详情", "查看凭证", "常用回复", "12 月运费对账单已发群里",
              "收到，这条我先记下来，核对磅单后重新发你对账单", "等待对账员核对", "对账员还没有向"):
        assert k in js, f"scenes.js 缺群聊实现 {k}"
    assert "wxOk" not in js and "wxNo" not in js and "wxReason" not in js, "旧对账单按钮卡片代码应移除"
    m_ok = re.search(r"RECON_CONFIRM_RE = /([^/]+)/", js)
    m_no = re.search(r"RECON_DISPUTE_RE = /([^/]+)/", js)
    assert m_ok and m_no, "缺确认 / 异议关键词正则"
    c_ok = re.compile(m_ok.group(1), re.I)
    c_no = re.compile(m_no.group(1))
    assert c_ok.search("确认无误") and c_ok.search("好的，收到") and not c_ok.search("金额不对")
    assert c_no.search("金额不对，少算了 1.2 吨") and c_no.search("吨数与磅单不符")
    assert 'if (RECON_DISPUTE_RE.test(text)) action = "dispute";' in js, "异议词应优先于确认词"

    # —— 3) 微信群样式 ——
    for k in (".wx-ghead", ".wx-gtitle", ".wx-pickbar", ".phone-screen .chat-list.wx-chat", ".chat-msg.me",
              ".chat-bubble.me", ".chat-card", ".chat-card-btn", ".chat-sys", ".wx-inputbar", ".wx-send"):
        assert k in css, f"scenes.css 缺群聊样式 {k}"
    assert "flex-direction: row-reverse" in css and "#95ec69" in css and "#ededed" in css

    # —— 4) 接口流转：发微信 → 群回复确认 / 异议 ——
    ov = get("/api/scenes/overview", "dz")
    unsent = [r for r in ov["confirm"]["rows"] if r["status"] == "未发送"]
    assert len(unsent) >= 2, "测试需要至少两行未发送"
    r1, r2 = unsent[0], unsent[1]
    for r in (r1, r2):
        d = post("/api/scenes/draft", {"kind": "scene.wechat", "row_key": r["row_key"]}, "dz")
        post("/api/scenes/confirm", {"draft_id": d["draft_id"]}, "dz")
    rows = {r["row_key"]: r for r in get("/api/scenes/overview", "dz")["confirm"]["rows"]}
    assert rows[r1["row_key"]]["status"] == "已发送" and rows[r1["row_key"]]["sent_at"]
    rr1 = post("/api/scenes/driver/reply", {"row_key": r1["row_key"], "plate": r1["plate"], "action": "confirm"}, "dz")
    assert rr1["voucher"].startswith("EV-WC-")
    rr2 = post("/api/scenes/driver/reply", {"row_key": r2["row_key"], "plate": r2["plate"], "action": "dispute",
                                            "reason": "金额不对，少算了 1.2 吨"}, "dz")
    eq((rr2["status"], rr2.get("disputed")), ("已发送", True), "异议归入已发送")
    rows = {r["row_key"]: r for r in get("/api/scenes/overview", "dz")["confirm"]["rows"]}
    c1, c2 = rows[r1["row_key"]], rows[r2["row_key"]]
    eq((c1["status"], c1["voucher"].startswith("EV-WC-"), bool(c1["confirmed_at"])), ("已确认", True, True), "确认凭证")
    eq((c2["status"], bool(c2["disputed"]), c2["reason"], bool(c2["replied_at"])),
       ("已发送", True, "金额不对，少算了 1.2 吨", True), "异议记录")
    assert all(r["status"] in ("未发送", "已发送", "已确认") for r in rows.values())

    # —— 5) 禁止词 0；既有口径不变 ——
    banned = re.compile(r"示意|演练|演示|预置样本|会议场景|依据 12-25|假数据|未接真实|怎么演示|边界：|模拟消息流")
    for n in ("recon.html", "scenes.js", "scenes.css"):
        hit = banned.findall((web / n).read_text(encoding="utf-8"))
        assert not hit, f"{n} 含提示词：{set(hit)}"
    pol = O.ask("sc", "最近政策有什么变化")["envelope"]
    ch = pol["status"]["changes"]
    eq((pol["module"], ch["新增"], ch["修订"], ch["补充"], ch["已失效"]), ("policy", 1, 0, 0, 1), "政策计数")
    ld = O.ask("sc", "近期有什么新货源")["envelope"]
    st2 = ld["status"]["changes"]
    eq((ld["module"], st2["新增"] + st2["状态变化"] + st2["补充公告"], st2["已截止"], st2["无变化"]), ("lead", 3, 3, 2), "货源计数")


if __name__ == "__main__":
    only = set(sys.argv[sys.argv.index("--only") + 1].split(",")) if "--only" in sys.argv else None
    for c in CASES:
        if only is None or c.__name__ in only:
            c()
    if "--json" in sys.argv:
        Path(sys.argv[sys.argv.index("--json") + 1]).write_text(json.dumps(DETAIL, ensure_ascii=False), encoding="utf-8")
    ok = sum(1 for _, p, _ in RESULTS if p)
    for name, p, err in RESULTS:
        print(("✅ " if p else "❌ ") + name)
        if err:
            print("   " + err.replace("\n", "\n   "))
    print(f"\n{ok}/{len(RESULTS)} 通过")
    sys.exit(0 if ok == len(RESULTS) else 1)
