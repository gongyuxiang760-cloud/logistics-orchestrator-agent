import os, sys, tempfile, json
from pathlib import Path
"""v0.32 全岗位 79 场景模拟走查脚本（离线：默认；联网：LIVE=1）。独立临时库，不碰演示库。"""
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
os.environ["POC_LLM"]="0"
if os.environ.get("LIVE")!="1": os.environ["POC_OFFLINE"]="1"
from server import db, seed, orchestrator as O
from server.modules import intake
tmp=Path(tempfile.mkdtemp(prefix="sim_v032_"))
box=tmp/"box"
db.use_path(tmp/"sim.db"); db.conn(); seed.seed(force=True)

cases=[
("hd","今天回单批次有哪些要处理的",1,"doc"),
("hd","哪些回单还没确认",1,"doc"),
("hd","临A60301D 那张卸货单为什么退回重拍",1,"doc"),
("hd","田东百矿这趟净重为什么比装货单少",1,"doc"),
("zx","这周抽检情况怎么样",1,"doc"),
("zx","上周审核周报发我看看",1,"doc"),
("dd","12点那批开单帮我排一下车",1,"dispatch"),
("dd","哪些车可以派单",1,"dispatch"),
("dd","临A6E087 这车今天派哪个单",1,"dispatch"),
("hd","开单群这批车帮我派一下",0,None),
("dz","宏润荔玉路这期的账帮我对一下",1,"recon"),
("dz","对账差异还剩几处没处理",1,"recon"),
("dz","阻断差异清零了没有",1,"recon"),
("hr","宏润这期对账表帮我核一下",1,"recon"),
("dz","把对账结果导出给运输系统导入",1,"recon"),
("dz","对账电子凭证齐了吗",1,"recon"),
("dz","群里的确认截图帮我补成电子凭证",1,"recon"),
("cg","临A60301D 的档案给我看看",1,"vehicle"),
("cg","临A60306D 的档案给我看看",1,"vehicle"),
("cg","临A99999X 的档案给我看看",1,"vehicle"),
("cg","车队一共有多少台车，有多少台可用",1,"vehicle"),
("cg","哪台车保险快到期了",1,"vehicle"),
("cg","甲方给的维保资料齐了吗",1,"vehicle"),
("cg","哪张维修工单里程对不上",1,"vehicle"),
("cg","配件坏没坏、价格合不合理能查吗",1,"vehicle"),
("cd","回写申请批了吗",1,"vehicle"),
("sc","临海市港到百山市，煤炭30吨，空车返回，至少收多少",1,"calc"),
("sc","凭祥到新宁市，水果15吨，空车返回，至少收多少",1,"calc"),
("sc","北湾市到新宁市，砂石30吨，回程不确定，八成有货，报多少合适",1,"calc"),
("sc","玉川市到梧川市，水泥20吨，回程不确定，五成有货，报多少合适",1,"calc"),
("sc","百山市回临海市港，煤炭30吨，空车返回，保本价多少",1,"calc"),
("sc","从临海市港出发到崇山市，铝土矿30吨，空车返回，至少收多少",1,"calc"),
("sc","临港市到广州钢材30吨，空车返回，至少收多少",1,"calc"),
("sc","临海市港到临海市港，煤炭30吨，空车返回，至少收多少",1,"calc"),
("sc","临海市港到香港，煤炭30吨，空车返回，至少收多少",1,"calc"),
("sc","五车两路线一年赚多少",1,"query"),
("sc","路线2 只缴非星联交通的话利润多少",1,"query"),
("sc","这个月营业收入和毛利是多少",1,"query"),
("sc","哪个车最赚钱",1,"query"),
("sc","哪台车亏得最多",1,"query"),
("sc","哪条线路毛利最高",1,"query"),
("sc","哪条线路空驶率最高",1,"query"),
("sc","车子每天出车几成",1,"query"),
("sc","百公里电耗多少、维保贵不贵",1,"query"),
("sc","应收还有多少没结",1,"query"),
("sc","这个月回款情况怎么样",1,"query"),
("sc","你能给我看哪些指标",1,"query"),
("sc","利润表的口径是怎么算的",1,"query"),
("sc","还缺哪些数据才能看真账",1,"query"),
("sc","对账进度怎么样",1,"query"),
("sc","车队建档进度",1,"query"),
("sc","维保数据到位情况",1,"query"),
("sc","客户要临海市港发百山市1万吨煤，5天要拉完，这活能接吗",1,"match"),
("sc","凭祥到新宁市水果5000吨，3天运完，接得住吗",1,"match"),
("sc","临港市到广州钢材1万吨10天，能不能接得下",1,"match"),
("sc","临海市港到百山市煤炭2万吨15天，自有车够不够",1,"match"),
("sc","临港市到新宁市钢材8000吨20天，怎么配车",1,"match"),
("sc","海港市码头到都安，煤炭1万吨，15天，空车回还是等货划算",1,"match"),
("sc","海港市码头到都安，煤炭1万吨，15天，回程没货还接得住吗",1,"match"),
("sc","海港市码头到都安，煤炭1万吨，15天，缺口包给哪些车队",1,"match"),
("sc","海港市码头到都安，煤炭1万吨，15天，一圈要充几次电，司机工资多耽误多少",1,"match"),
("sc","临海市港到临海市港 煤炭1万吨 15天 接得住吗",1,"match"),
("sc","最近华南有什么拉货的活",1,"lead"),
("sc","砂石厂有什么招标采购",1,"lead"),
("sc","临海市港附近有新的运输需求吗",1,"lead"),
("sc","有没有合适的水果冷链货源",1,"lead"),
("sc","监测范围有哪些网站",1,"lead"),
("sc","你们监测哪些网站",1,"lead"),
("sc","都爬了哪些网站",1,"lead"),
("sc","最近政策有什么变化",1,"policy"),
("sc","交通厅最近发了什么文",1,"policy"),
("sc","有没有治超或者新能源补贴的新规",1,"policy"),
("sc","这些政策对我们找货源有什么影响",1,"policy"),
("sc","政策里提到的运输需求能当线索吗",1,"policy"),
("sc","补贴政策跟哪些货源有关",1,"policy"),
("admin","你能做什么",1,"clarify"),
("sc","车队一共有多少台车，有多少台可用",0,None),
("hd","你们监测哪些网站",0,None),
("cg","海港市码头到都安，煤炭32吨，空车返回，至少收多少",0,None),
]
fails=[]; notes=[]
tasks={}
for i,(uid,q,allow,exp) in enumerate(cases,1):
    tid=tasks.get(uid+"::ctx")
    r=O.ask(uid,q)
    env=r["envelope"] or {}
    deg=bool((env.get("status") or {}).get("degraded"))
    mod=env.get("module")
    ask=r.get("ask")
    concl=(env.get("conclusion") or "").replace("\n"," ")[:100]
    ok=True; why=[]
    if allow:
        if deg: ok=False; why.append("DEGRADED")
        if ask: ok=False; why.append("ASK:"+str((ask or {}).get("title")))
        if exp and mod!=exp: ok=False; why.append(f"module={mod}!=exp={exp}")
        if not concl: ok=False; why.append("NO_CONCL")
    else:
        if deg: ok=False; why.append("DEGRADED")
        if mod not in ("doc","recon","dispatch","vehicle","calc","query","match","lead","policy","policy.rel","clarify"):
            ok=False; why.append("weirdmod")
        if not any(w in concl for w in ("没有","权限")): ok=False; why.append("no-denial?")
    if not ok: fails.append((i,uid,q,why,mod,concl))
    notes.append((i,uid,mod,ask and ask.get("title"),concl))

print("TOTAL",len(cases),"FAIL",len(fails))
for f in fails: print("FAIL",f)
print("--- ALL ---")
for n in notes: print(n)
