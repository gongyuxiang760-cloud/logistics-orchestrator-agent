"""公开源采集适配层：只读公开页 · 单线程 · 同站间隔 ≥4 秒 · 先查 robots · 白名单站点 · 单源失败不拖累其他源。

只负责「取到原文 + 抽出字段」，不判断变化类型（变化由 market.ingest 比快照得出）。
未见 robots 禁止 ≠ 取得商用授权；正式上线前须走数据授权。
"""
from __future__ import annotations

import hashlib
import re
import ssl
import time
import urllib.error
import urllib.request
import urllib.robotparser
from html import unescape
from typing import Callable, Optional
from urllib.parse import urljoin, urlparse

UA = "Mozilla/5.0 (compatible; ZyPlatPOC/0.17; +internal-poc)"
CTX = ssl.create_default_context()
WHITELIST = {
    "www.gov.cn", "www.example.gov.cn", "ggzy.example.gov.cn", "fgw.example.gov.cn",
    # v0.31 甲方调研补充（政府 / 公共资源 / 国企公开页 / 行业网站，全部只读公开栏目）
    "ggzy.jgswj.example.gov.cn", "zfcg.example.gov.cn", "jtt.example.gov.cn", "gxt.example.gov.cn",
    "sthjt.example.gov.cn", "dnr.example.gov.cn", "sthjj.example.gov.cn", "sthjj.example.gov.cn",
    "www.example.gov.cn", "yqb.example.gov.cn", "www.ndrc.gov.cn", "www.mot.gov.cn", "www.mof.gov.cn",
    "www.chinawuliu.com.cn", "www.example.com", "www.example.com", "www.gig.cn",
    "example.com", "www.example.com",
    # 调研补点：国资监管系统 + 周边省份公共资源交易平台（广东 / 贵州 / 云南）
    "gzw.example.gov.cn", "www.sasac.gov.cn", "ggzy.yn.gov.cn", "ggzy.guizhou.gov.cn", "ygp.gdzwfw.gov.cn",
    # v0.33 甲方「不止官网平台，一切跟货源有关的都要爬」：招采 / 行业协会 / 价格指数 / 港口航运 / 上市公司公告
    "www.chinabidding.com.cn", "www.ggzy.gov.cn", "www.ccgp.gov.cn", "www.mysteel.com", "www.ccement.com",
    "www.cctd.com.cn", "www.cninfo.com.cn", "www.zgss.org.cn", "www.clic.org.cn", "www.sse.net.cn", "www.cctat.cn",
}
MAX_BYTES = 2 * 1024 * 1024
DETAIL_CAP = 6

# mode=auto：按 robots 与同站间隔只读采集；mode=auth：调研点名但站方法律声明禁止自动抓取，
# 只登记、零请求，在采集记录中写「需站方授权 / 登记待核」，不算失败也不计入证据。
SOURCES = [
    {"id": "P1", "module": "policy", "name": "中国政府网 · 最新政策", "kind": "gov_json", "level": "官方原文",
     "url": "https://www.gov.cn/zhengce/zuixin/ZUIXINZHENGCE.json", "home": "https://www.gov.cn/zhengce/"},
    {"id": "P2", "module": "policy", "name": "华南政府 · 自治区政府文件", "kind": "gx_list", "level": "官方原文",
     "url": "http://www.example.gov.cn/zfwj/zzqrmzfwj_34845/"},
    {"id": "P3", "module": "policy", "name": "华南政府 · 政府办公厅文件", "kind": "gx_list", "level": "官方原文",
     "url": "http://www.example.gov.cn/zfwj/zzqrmzfbgtwj_34828/"},
    {"id": "P4", "module": "policy", "name": "自治区发改委 · 通知公告", "kind": "gx_list", "level": "官方原文",
     "url": "http://fgw.example.gov.cn/zfxxgkzl/wjzx/tzgg/"},
    {"id": "S15", "module": "lead", "name": "华南公共资源交易平台", "kind": "ggzy_home", "level": "标题级",
     "url": "http://ggzy.example.gov.cn/"},
    # —— v0.31 政策监测：甲方调研点名的国家部委 + 自治区厅局 + 行业网站 ——
    {"id": "P5", "module": "policy", "name": "自治区交通运输厅 · 新媒体信息", "kind": "generic", "level": "官方原文",
     "url": "http://jtt.example.gov.cn/xwdt/zwxmtxx/"},
    {"id": "P6", "module": "policy", "name": "自治区工业和信息化厅 · 通知公告", "kind": "generic", "level": "官方原文",
     "url": "http://gxt.example.gov.cn/"},
    {"id": "P7", "module": "policy", "name": "自治区生态环境厅 · 公示公告", "kind": "generic", "level": "官方原文",
     "url": "http://sthjt.example.gov.cn/"},
    {"id": "P8", "module": "policy", "name": "自治区自然资源厅 · 矿业权交易公示", "kind": "generic", "level": "官方原文",
     "url": "https://dnr.example.gov.cn/zfxxgk/fdzdgknr/jysc/kyqjy/"},
    {"id": "P9", "module": "policy", "name": "国家发展改革委 · 通知", "kind": "generic", "level": "官方原文",
     "url": "https://www.ndrc.gov.cn/xxgk/zcfb/tz/"},
    {"id": "P10", "module": "policy", "name": "交通运输部 · 政务公开", "kind": "generic", "level": "官方原文",
     "url": "https://www.mot.gov.cn/"},
    {"id": "P11", "module": "policy", "name": "财政部 · 政策发布", "kind": "generic", "level": "官方原文",
     "url": "https://www.mof.gov.cn/zhengwuxinxi/zhengcefabu/"},
    {"id": "P12", "module": "policy", "name": "中国物流与采购网 · 行业动态", "kind": "generic", "level": "行业网站",
     "url": "http://www.chinawuliu.com.cn/"},
    {"id": "P13", "module": "policy", "name": "自治区国资委 · 通知公告", "kind": "generic", "level": "官方原文",
     "url": "http://gzw.example.gov.cn/"},
    {"id": "P14", "module": "policy", "name": "国务院国资委 · 政策发布", "kind": "generic", "level": "官方原文",
     "url": "http://www.sasac.gov.cn/"},
    # —— v0.31 货源发现：招采 / 公共资源 / 国企 / 产业园区 / 生态环境 / 行业网站 ——
    {"id": "S1", "module": "lead", "name": "自治区生态环境厅 · 环评受理公示", "kind": "generic", "level": "标题级",
     "url": "http://sthjt.example.gov.cn/zfxxgk/zfxxgkgl/fdzdgknr/hjjccf/xzxk/hjyxslgk/"},
    {"id": "S2", "module": "lead", "name": "华南交通投资集团 · 招采公告", "kind": "generic", "level": "标题级",
     "url": "http://example.com/channels/19.html"},
    {"id": "S3", "module": "lead", "name": "自治区发展改革委 · 项目批复", "kind": "generic", "level": "标题级",
     "url": "http://fgw.example.gov.cn/zfxxgkzl/wjzx/xmpf/"},
    {"id": "S4", "module": "lead", "name": "自治区工业和信息化厅 · 通知公告", "kind": "generic", "level": "标题级",
     "url": "http://gxt.example.gov.cn/"},
    {"id": "S7", "module": "lead", "name": "自治区自然资源厅 · 矿业权交易公示", "kind": "generic", "level": "标题级",
     "url": "https://dnr.example.gov.cn/zfxxgk/fdzdgknr/jysc/kyqjy/"},
    {"id": "S8", "module": "lead", "name": "南海湾港集团（北湾港务）· 公开动态", "kind": "generic", "level": "标题级",
     "url": "https://www.example.com/"},
    {"id": "S9", "module": "lead", "name": "华南南海湾投资集团（北辰投资）· 公开动态", "kind": "generic", "level": "标题级",
     "url": "https://www.example.com/"},
    {"id": "S10", "module": "lead", "name": "华南投资集团（星投集团）· 公开动态", "kind": "generic", "level": "标题级",
     "url": "https://www.gig.cn/"},
    {"id": "S11", "module": "lead", "name": "临海市市产业园区工作办公室 · 投资动态", "kind": "generic", "level": "标题级",
     "url": "http://yqb.example.gov.cn/tzdt/"},
    {"id": "S12", "module": "lead", "name": "海港市市产业园区改革发展办公室 · 动态信息", "kind": "generic", "level": "标题级",
     "url": "https://www.example.gov.cn/bbwjjqgwh/dtxx/"},
    {"id": "S13", "module": "lead", "name": "临海市市生态环境局 · 通知公告", "kind": "generic", "level": "标题级",
     "url": "http://sthjj.example.gov.cn/"},
    {"id": "S14", "module": "lead", "name": "海港市市生态环境局 · 通知公告", "kind": "generic", "level": "标题级",
     "url": "http://sthjj.example.gov.cn/tzgg/"},
    {"id": "S16", "module": "lead", "name": "华南政府采购网 · 采购公告", "kind": "generic", "level": "标题级",
     "url": "https://zfcg.example.gov.cn/"},
    {"id": "S17", "module": "lead", "name": "华南公共资源交易平台（新入口）", "kind": "generic", "level": "标题级",
     "url": "http://ggzy.jgswj.example.gov.cn/"},
    {"id": "S18", "module": "lead", "name": "中国物流与采购网 · 行业动态", "kind": "generic", "level": "标题级",
     "url": "http://www.chinawuliu.com.cn/"},
    {"id": "S19", "module": "lead", "name": "自治区交通运输厅 · 新媒体信息", "kind": "generic", "level": "标题级",
     "url": "http://jtt.example.gov.cn/xwdt/zwxmtxx/"},
    {"id": "S20", "module": "lead", "name": "云南省公共资源交易平台", "kind": "generic", "level": "标题级",
     "url": "https://ggzy.yn.gov.cn/"},
    {"id": "S21", "module": "lead", "name": "贵州省公共资源交易平台", "kind": "generic", "level": "标题级",
     "url": "https://ggzy.guizhou.gov.cn/"},
    {"id": "S22", "module": "lead", "name": "广东省公共资源交易平台", "kind": "generic", "level": "标题级",
     "url": "https://ygp.gdzwfw.gov.cn/"},
    # —— v0.33 甲方要求「不止官网平台，一切跟货源有关的都要爬」：全国招采 / 行业价格 / 协会 / 上市公司公告 ——
    {"id": "S23", "module": "lead", "name": "中国采购与招标网 · 招标公告", "kind": "generic", "level": "标题级",
     "url": "https://www.chinabidding.com.cn/"},
    {"id": "S24", "module": "lead", "name": "全国公共资源交易平台 · 交易公告", "kind": "generic", "level": "标题级",
     "url": "https://www.ggzy.gov.cn/"},
    {"id": "S25", "module": "lead", "name": "中国政府采购网 · 采购公告", "kind": "generic", "level": "标题级",
     "url": "http://www.ccgp.gov.cn/"},
    {"id": "S26", "module": "lead", "name": "我的钢铁网 · 钢材与工业原料行情", "kind": "generic", "level": "行业网站",
     "url": "https://www.mysteel.com/"},
    {"id": "S27", "module": "lead", "name": "中国水泥网 · 水泥与熟料行情", "kind": "generic", "level": "行业网站",
     "url": "https://www.ccement.com/"},
    {"id": "S28", "module": "lead", "name": "中国煤炭市场网 · 煤炭供需与港口动态", "kind": "generic", "level": "行业网站",
     "url": "https://www.cctd.com.cn/"},
    {"id": "S29", "module": "lead", "name": "巨潮资讯网 · 上市公司公告（扩产 / 项目）", "kind": "generic", "level": "标题级",
     "url": "https://www.cninfo.com.cn/"},
    {"id": "S30", "module": "lead", "name": "中国砂石协会 · 砂石骨料行业动态", "kind": "generic", "level": "行业网站",
     "url": "https://www.zgss.org.cn/"},
    {"id": "S31", "module": "lead", "name": "中国物流信息中心 · 物流行业信息", "kind": "generic", "level": "行业网站",
     "url": "http://www.clic.org.cn/"},
    {"id": "P15", "module": "policy", "name": "上海航运交易所 · 航运与运价指数", "kind": "generic", "level": "行业网站",
     "url": "https://www.sse.net.cn/"},
    {"id": "P16", "module": "policy", "name": "中国交通运输协会 · 行业动态", "kind": "generic", "level": "行业网站",
     "url": "https://www.cctat.cn/"},
    # —— 调研点名但需站方授权 / 法律声明禁止自动抓取：只登记，零请求 ——
    {"id": "S5", "module": "lead", "name": "南海湾港集团（北湾港务旧网）", "kind": "auth", "level": "需授权", "mode": "auth",
     "url": "https://www.bbwgw.com/"},
    {"id": "S6", "module": "lead", "name": "华南投资集团电子采购平台", "kind": "auth", "level": "需授权", "mode": "auth",
     "url": "https://new.gigeps.com/"},
    # —— v0.34 公开渠道补全：微信公众号（无开放抓取接口，按公众号授权 / 人工转发文章链接接入，只登记零请求）——
    {"id": "W1", "module": "policy", "name": "华南交通运输厅（微信公众号）", "kind": "auth", "level": "需授权", "mode": "auth",
     "url": "https://mp.weixin.qq.com/"},
    {"id": "W2", "module": "lead", "name": "南海湾港集团（微信公众号）", "kind": "auth", "level": "需授权", "mode": "auth",
     "url": "https://mp.weixin.qq.com/"},
    {"id": "W3", "module": "lead", "name": "华南交通投资集团（微信公众号）", "kind": "auth", "level": "需授权", "mode": "auth",
     "url": "https://mp.weixin.qq.com/"},
    {"id": "W4", "module": "lead", "name": "华南南海湾投资集团（微信公众号）", "kind": "auth", "level": "需授权", "mode": "auth",
     "url": "https://mp.weixin.qq.com/"},
    {"id": "W5", "module": "lead", "name": "华南投资集团（微信公众号）", "kind": "auth", "level": "需授权", "mode": "auth",
     "url": "https://mp.weixin.qq.com/"},
    {"id": "W6", "module": "policy", "name": "中国物流与采购联合会（微信公众号）", "kind": "auth", "level": "需授权", "mode": "auth",
     "url": "https://mp.weixin.qq.com/"},
]

# v0.35 聚焦具体货源：聚焦渠道口径（6 类）+ 重点企业 / 重点项目预置档案。
# 关系：聚焦对象（企业/项目/产业）→ 绑定已登记信息源 → 品类 + 事件词 → 线索/商机；所有渠道都可核实回原文。
# 商业平台（天眼查/企查查等）登录或会员内容不抓取，只作为人工核实入口登记（零请求）。
AUTH_HINT_HOSTS = {
    "tianyancha.com": "天眼查", "www.tianyancha.com": "天眼查",
    "qcc.com": "企查查", "www.qcc.com": "企查查",
    "qichacha.com": "企查查", "www.qichacha.com": "企查查",
    "aiqicha.baidu.com": "爱企查",
}
FOCUS_CHANNEL_GUIDE = [
    {"type": "重点企业官网 / 招采栏目", "how": "只读公开招采、新闻、采购公告栏目（robots + 同站间隔），可自动采集",
     "verify": "企业全称 + 公告原文链接 + 发布日期"},
    {"type": "企业 / 项目公众号", "how": "微信无开放抓取接口：登记公众号或文章链接，零请求；走人工转发 / 授权聚合",
     "verify": "公众号主体 + 文章链接 + 日期 + 文中提到的公司/项目"},
    {"type": "公共资源交易 / 中标公示", "how": "华南 / 全国公共资源交易平台等公开栏目自动采集",
     "verify": "招标人 + 项目名称 + 中标金额 + 公告编号"},
    {"type": "立项 / 环评 / 施工许可", "how": "生态环境厅、发改委、自然资源厅等公开栏目自动采集（提前看货源）",
     "verify": "项目代码 + 建设单位 + 建设地点 + 预计开工时间"},
    {"type": "天眼查 / 企查查等商业平台", "how": "登录 / 会员内容不抓取；只登记入口待核（零请求）",
     "verify": "须回到公共资源交易平台 / 企业官网找原始公告；仅有商业平台单源时标「单源待核」"},
    {"type": "行业网站 / 上市公司公告", "how": "公开栏目只读采集，用作供需与扩产信号",
     "verify": "公告原文；行业价格与扩产信号不直接当运输订单"},
]
FOCUS_PRESETS = [
    {"id": "FT1", "type": "重点企业", "target": "华南投资集团（星投集团）",
     "aliases": ["华南投资集团", "星投集团集团", "星投集团"],
     "cargo": "能源、铝、港口物流、大宗原料", "region": "华南（新宁市 / 临海市 / 海港市）",
     "events": ["运输招标", "采购公告", "中标", "扩产", "投产"], "channel_ids": ["S10", "W5", "S6"],
     "verify": "采购 / 招标公告原文 + 公共资源交易平台中标公示 + 国家企业信用信息公示系统主体核对",
     "note": "公开采购平台有运输及港口包干类公告；需供应商账号或付费的文件不抓取"},
    {"id": "FT2", "type": "重点企业", "target": "华南南海湾港集团（北湾港务）",
     "aliases": ["南海湾港集团", "北湾港务集团", "北湾港务"],
     "cargo": "港口集疏运、集装箱、散货", "region": "临海市 / 海港市 / 北湾市",
     "events": ["运输招标", "采购公告", "中标", "泊位", "航线"], "channel_ids": ["S8", "W2", "S5"],
     "verify": "企业官网动态原文 + 公共资源交易平台中标公示 + 港区公告",
     "note": "北湾港务旧网按站方声明只登记不抓取"},
    {"id": "FT3", "type": "重点企业", "target": "华南交通投资集团（星联交通）",
     "aliases": ["华南交通投资集团", "星联交通集团", "星联交通"],
     "cargo": "公路 / 桥隧 / 基建工程物资（钢材、水泥、砂石、沥青）", "region": "华南",
     "events": ["运输招标", "采购公告", "中标", "开工", "施工"], "channel_ids": ["S2", "W3"],
     "verify": "企业招采公告原文 + 自治区公共资源交易平台中标公示",
     "note": "工程物资运输需求以招采 / 中标原公告为准"},
    {"id": "FT4", "type": "重点企业", "target": "华南南海湾投资集团（北辰投资）",
     "aliases": ["南海湾投资集团", "北辰投资集团", "北辰投资"],
     "cargo": "路网 / 基建工程物资（钢材、水泥、砂石、沥青）", "region": "华南",
     "events": ["运输招标", "采购公告", "中标", "开工", "施工"], "channel_ids": ["S9", "W4"],
     "verify": "企业官网公开动态原文 + 公共资源交易平台中标公示",
     "note": "公众号只登记待核，零请求"},
    {"id": "FT5", "type": "重点项目", "target": "自治区重点工程与环评项目",
     "aliases": ["自治区重点工程", "重点工程", "环评项目", "星海运河"],
     "cargo": "砂石骨料、水泥、钢材、土石方、矿建", "region": "华南",
     "events": ["立项", "环评", "施工", "中标", "运输招标"], "channel_ids": ["S1", "S3", "S7", "S15", "S17", "S24"],
     "verify": "环评 / 批复原文 + 公共资源交易平台中标公示（以公告原文为准）",
     "note": "立项环评是提前预测货源，不等于已产生运输订单"},
    {"id": "FT6", "type": "产业关注", "target": "大宗建材与能源扩产（水泥/钢材/煤炭/砂石/食糖）",
     "aliases": ["大宗建材", "建材扩产", "水泥扩产"],
     "cargo": "水泥、钢材、煤炭、砂石骨料、食糖", "region": "华南及周边",
     "events": ["扩产", "投产", "价格", "采购", "运输招标"], "channel_ids": ["S26", "S27", "S28", "S29", "S30"],
     "verify": "行业网站 / 上市公司公告原文；供需信号需人工核实后才能作为线索",
     "note": "行业价格与扩产动态仅作货源信号，不直接当运输订单"},
    {"id": "FT7", "type": "核实辅助", "target": "商业平台中标公告（天眼查 / 企查查）",
     "aliases": ["天眼查", "企查查", "商业平台中标公告"],
     "cargo": "中标 / 采购原始公告（按公告识别货物）", "region": "全国",
     "events": ["中标", "采购", "招标"], "channel_ids": [],
     "channels": [
         {"type": "商业平台中标公告", "name": "天眼查（人工核实入口）", "url": "https://www.tianyancha.com/",
          "mode": "auth", "note": "需登录 / 会员，只登记零请求；不抓取登录后内容"},
         {"type": "官方中标公示（替代核实）", "name": "全国公共资源交易平台", "url": "https://www.ggzy.gov.cn/",
          "mode": "auto", "note": "优先用原始公告核实"},
         {"type": "官方中标公示（替代核实）", "name": "华南公共资源交易平台", "url": "http://ggzy.example.gov.cn/",
          "mode": "auto", "note": "华南本地中标公示"}],
     "verify": "两条证据：官方公共资源交易平台原始公告 + 国家企业信用信息公示系统主体核对；仅有商业平台来源时标「单源待核」",
     "note": "用户要的是「盯住这家公司的中标/采购/扩产」，不是天眼查这个品牌；商业平台只作人工核实入口"},
]

DEFAULT_SECTORS = "基础设施与工程建设、建材与砂石、钢铁与冶金、煤炭与能源、农林与食品、矿山与矿产、港口与航运、综合物流与制造业"
DEFAULT_BUSINESS = ("普通货物公路运输、大宗散货运输、集装箱运输、港口集疏运、工程物资运输、建材运输、"
                    "煤炭及矿石运输、钢材及工业原料运输、农产品及食糖运输、仓储及装卸、多式联运、物流外包及运输服务采购")
SECTOR_KW = {
    "基础设施与工程建设": ["工程", "施工", "基建", "建设", "土石方", "填海"],
    "建材与砂石": ["水泥", "熟料", "砂石", "骨料", "混凝土", "建材"],
    "钢铁与冶金": ["钢材", "钢铁", "钢结构", "冶金", "铁矿"],
    "煤炭与能源": ["煤炭", "焦炭", "能源", "电力"],
    "农林与食品": ["粮食", "食糖", "白糖", "甘蔗", "农产品", "水果", "林"],
    "矿山与矿产": ["矿", "矿山", "采矿", "矿石", "铝土"],
    "港口与航运": ["港口", "港区", "港务", "码头", "泊位", "航道", "航运", "水运", "船"],
    "综合物流与制造业": ["物流", "仓储", "园区", "制造", "供应链", "厂房", "生产线"],
}
BUSINESS_KW = {
    "普通货物公路运输": ["运输", "货运", "公路"],
    "大宗散货运输": ["大宗", "散货", "砂石", "水泥", "煤炭", "矿石"],
    "集装箱运输": ["集装箱", "箱量", "多式联运"],
    "港口集疏运": ["港口", "港区", "码头", "泊位", "集疏运"],
    "工程物资运输": ["工程", "施工", "建材", "土石方", "填海"],
    "建材运输": ["水泥", "砂石", "骨料", "沥青", "建材"],
    "煤炭及矿石运输": ["煤炭", "矿石", "铝土", "矿"],
    "钢材及工业原料运输": ["钢材", "钢铁", "工业原料", "化工"],
    "农产品及食糖运输": ["粮食", "食糖", "白糖", "甘蔗", "水果", "农产品"],
    "仓储及装卸": ["仓储", "装卸", "库存", "堆场"],
    "多式联运": ["多式联运", "铁水", "公铁", "联运", "一单制"],
    "物流外包及运输服务采购": ["物流服务", "运输服务", "运输采购", "物流采购", "外包", "承运"],
}

POLICY_KW = re.compile("物流|运输|货车|货运|交通|公路|港口|港区|航道|铁路|联运|新能源|充电|换电|大宗|砂石|能源|降本|车辆|运河|陆海|口岸|枢纽|船舶")

KEYWORDS = {
    "现代物流": ["物流", "仓储", "枢纽"],
    "公路运输": ["公路", "货运", "营运货车", "干线物流", "零担"],
    "多式联运": ["多式联运", "一单制", "一箱制", "铁水", "公铁", "联运"],
    "新能源车辆": ["新能源", "重卡", "电动货车", "氢能"],
    "交通能源": ["充电", "换电", "加氢", "交能", "清洁能源"],
    "港航水运": ["港口", "港区", "航道", "船舶", "星海运河", "泊位"],
    "产业发展": ["产业", "产能", "园区", "设备更新"],
    "跨境物流": ["跨境", "东盟", "西部陆海", "口岸", "国际物流"],
}
BIZ = {
    "大宗运输": ["大宗", "砂石", "水泥", "煤炭", "矿石", "建材"],
    "新能源车辆": ["新能源", "重卡", "电动", "氢能"],
    "充电服务": ["充电", "换电", "加氢", "补能"],
    "通道与枢纽": ["通道", "枢纽", "港口", "星海运河", "铁路专用线"],
}


class FetchError(Exception):
    def __init__(self, status: int, msg: str):
        super().__init__(msg)
        self.status = status


def http_fetch(url: str, timeout: int = 15, extra_hosts: Optional[set] = None) -> bytes:
    """真实抓取；不跟随跳出白名单 / 人工登记域名的重定向。"""
    host = urlparse(url).hostname or ""
    allowed = WHITELIST | set(extra_hosts or ())
    if host not in allowed:
        raise FetchError(0, f"不在白名单：{host}")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=CTX) as resp:
            if (urlparse(resp.geturl()).hostname or "") not in allowed:
                raise FetchError(0, "被重定向出白名单")
            body = resp.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        raise FetchError(e.code, f"HTTP {e.code}") from None
    except FetchError:
        raise
    except Exception as e:  # noqa: BLE001
        raise FetchError(0, f"连接失败：{type(e).__name__}") from None
    if len(body) > MAX_BYTES:
        raise FetchError(0, "页面超过 2MB，已放弃")
    return body


class Collector:
    """fetch 可注入（测试用离线样本）；delay=0 用于测试。"""

    def __init__(self, fetch: Optional[Callable[[str], bytes]] = None, delay: float = 4.0,
                 extra_hosts: Optional[set] = None):
        self.extra_hosts = set(extra_hosts or ())
        self.fetch_raw = fetch or (lambda url: http_fetch(url, extra_hosts=self.extra_hosts))
        self.delay = delay
        self._last: dict[str, float] = {}
        self._robots: dict = {}

    def _wait(self, host: str) -> None:
        gap = time.time() - self._last.get(host, 0)
        if gap < self.delay:
            time.sleep(self.delay - gap)
        self._last[host] = time.time()

    def _get(self, url: str) -> bytes:
        self._wait(urlparse(url).hostname or "")
        return self.fetch_raw(url)

    def allowed(self, url: str) -> tuple[bool, str]:
        p = urlparse(url)
        host = p.hostname or ""
        if host not in WHITELIST and host not in self.extra_hosts:
            return False, "不在白名单"
        if host not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                body = self._get(f"{p.scheme}://{host}/robots.txt")
                rp.parse(body.decode("utf-8", "ignore").splitlines())
                self._robots[host] = rp
            except FetchError as e:
                # 政府 / 公共栏目 robots 常返回 401/403/404（不存在或统一网关拦截）：
                # 仅白名单内公开站点按「无 robots 声明」只读采；auth 源不进白名单、零请求。
                self._robots[host] = None if e.status in (401, 403, 404, 410, 412) else f"robots 不可读（{e}），不采"
        rp = self._robots[host]
        if isinstance(rp, str):
            return False, rp
        if rp is not None and not rp.can_fetch(UA, url):
            return False, "robots 禁止"
        return True, "robots 未禁止" if rp is not None else "robots 不可读或无文件，按公开栏目只读采"

    def get(self, url: str) -> bytes:
        ok, why = self.allowed(url)
        if not ok:
            raise FetchError(0, why)
        return self._get(url)


# —— 列表解析 ——
_LIST = re.compile(r'<a[^>]*href="(\./[^"]*?t\d+\.shtml)"[^>]*title="([^"]+)"[^>]*>.*?</a>\s*<span[^>]*>\s*（?\s*(\d{4}-\d{2}-\d{2})', re.S)


def _clean(s: str) -> str:
    return re.sub(r"\s+", "", unescape(re.sub(r"<[^>]+>", "", s)))


def parse_gov_json(body: bytes) -> list[dict]:
    import json
    out = []
    for x in json.loads(body.decode("utf-8", "ignore")):
        title = _clean(x.get("TITLE") or "")
        if title and x.get("URL"):
            out.append({"title": title, "url": x["URL"], "date": (x.get("DOCRELPUBTIME") or "")[:10]})
    return out


def parse_list(body: bytes, base: str) -> list[dict]:
    text = body.decode("utf-8", "ignore")
    return [{"title": _clean(t), "url": urljoin(base, u), "date": d} for u, t, d in _LIST.findall(text)]


def parse_ggzy(body: bytes, base: str) -> list[dict]:
    return [r for r in parse_list(body, base) if "/jyfw/" in r["url"]]


_A_TAG = re.compile(r'<a\b[^>]*?href=["\']([^"\']+)["\'][^>]*?>(.*?)</a>', re.S | re.I)
_DATE = re.compile(r"(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})")
_NOISE = ("网站地图", "联系我们", "关于本站", "版权所有", "无障碍", "登录", "注册", "更多>>", "上一页", "下一页",
          "返回首页", "首页", "政务公开指南", "隐私声明")


def _decode_html(body: bytes) -> str:
    raw = body.decode("utf-8", "ignore")
    if raw.count("\ufffd") > 40:
        try:
            raw = body.decode("gb18030", "ignore")
        except Exception:  # noqa: BLE001
            pass
    return raw


def _parse_feed(raw: str, base: str) -> list[dict]:
    """RSS / Atom 订阅源解析：抽 title / link / pubDate 为标题级线索。"""
    rows = []
    for m in re.finditer(r"(?is)<(item|entry)\b[^>]*>(.*?)</\1>", raw):
        blk = m.group(2)
        tm = re.search(r"(?is)<title[^>]*>(.*?)</title>", blk)
        title = unescape(re.sub(r"(?s)<[^>]+>", " ", tm.group(1))).strip() if tm else ""
        lm = re.search(r'(?is)<link[^>]*href=["\']([^"\']+)["\']', blk) or re.search(r"(?is)<link[^>]*>(.*?)</link>", blk)
        href = (lm.group(1).strip() if lm else "")
        dm = re.search(r"(?i)<(pubDate|published|updated|dc:date)[^>]*>(.*?)</\1>", blk)
        date = ""
        if dm:
            txt = dm.group(2)
            d = re.search(r"(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})", txt)
            if d:
                date = f"{d.group(1)}-{int(d.group(2)):02d}-{int(d.group(3)):02d}"
            else:
                mon = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
                d2 = re.search(r"(\d{1,2})\s+([A-Za-z]{3})[a-zA-Z]*\s+(20\d{2})", txt)
                if d2 and d2.group(2).lower() in mon:
                    date = f"{d2.group(3)}-{mon[d2.group(2).lower()]:02d}-{int(d2.group(1)):02d}"
                else:
                    d3 = re.search(r"([A-Za-z]{3})[a-zA-Z]*\s+(\d{1,2}),?\s+(20\d{2})", txt)
                    if d3 and d3.group(1).lower() in mon:
                        date = f"{d3.group(3)}-{mon[d3.group(1).lower()]:02d}-{int(d3.group(2)):02d}"
        if not title or not href:
            continue
        rows.append({"title": _clean(title), "url": urljoin(base, href), "date": date})
        if len(rows) >= 120:
            break
    return rows


def parse_generic(body: bytes, base: str) -> list[dict]:
    """通用列表解析：从常见政府 / 国企 / 行业门户首页或栏目页抽「标题 + 链接 + 日期」，
    也支持 RSS / Atom 订阅源。只登记标题级线索，正文须回原文核；同一链接 / 标题去重，最多 120 条。"""
    raw = _decode_html(body)
    if re.search(r"(?is)<(rss|feed)\b", raw[:2000]) or re.search(r"(?is)<(item|entry)\b", raw):
        feed_rows = _parse_feed(raw, base)
        if feed_rows:
            return feed_rows
    out, seen = [], set()
    for m in _A_TAG.finditer(raw):
        href = (m.group(1) or "").strip()
        if not href or href.startswith(("javascript:", "#", "mailto:", "tel:")):
            continue
        title = _clean(m.group(2))
        if len(title) < 8 or len(title) > 160:
            continue
        if any(x in title for x in _NOISE):
            continue
        tail = raw[m.end():m.end() + 320]
        head = raw[max(0, m.start() - 180):m.start()]
        dm = _DATE.search(title) or _DATE.search(tail) or _DATE.search(head)
        if not dm:
            continue
        date = f"{dm.group(1)}-{int(dm.group(2)):02d}-{int(dm.group(3)):02d}"
        title_clean = title if re.search(r"20\d{2}[-/.年]\d{1,2}[-/.月]\d{1,2}", title) else title
        url = urljoin(base, href)
        key = (url, title_clean[:40])
        if key in seen:
            continue
        seen.add(key)
        out.append({"title": title_clean, "url": url, "date": date})
        if len(out) >= 120:
            break
    return out


# —— 详情抽取（沿用 A02 专项口径）——
def strip_html(html: str) -> str:
    for pat in (r"(?is)<script[^>]*>.*?</script>", r"(?is)<style[^>]*>.*?</style>", r"(?is)<!--.*?-->"):
        html = re.sub(pat, " ", html)
    html = re.sub(r"(?is)<br\s*/?>|</p>|</div>|</tr>", "\n", html)
    html = re.sub(r"(?is)<[^>]+>", " ", html)
    text = unescape(html).replace("\xa0", " ").replace("\u3000", " ")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n", text).strip()


def find_doc_no(text: str) -> Optional[str]:
    m = re.search(r"([\u4e00-\u9fa5]{1,12}〔\d{4}〕\d+号)", text)
    return m.group(1) if m else None


def _meta(raw: str, name: str) -> str:
    m = re.search(rf'<meta\s+name="{name}"\s+content="([^"]*)"', raw, re.I)
    return _clean(m.group(1)) if m else ""


def classify(text: str) -> tuple[list, list, list]:
    cats = [c for c, kws in KEYWORDS.items() if any(k in text for k in kws)]
    biz = [b for b, kws in BIZ.items() if any(k in text for k in kws)]
    force = [f for f, ws in (("强制", ["应当", "必须", "严禁", "不得", "禁止"]), ("鼓励", ["鼓励", "支持", "引导", "推动"]),
                             ("试点", ["试点", "示范", "先行"])) if any(w in text for w in ws)]
    return cats or ["其他"], biz, force or ["引导"]


def pick_clauses(text: str, max_n: int = 3) -> list[dict]:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    scored = []
    for i, ln in enumerate(lines):
        if len(ln) < 25 or len(ln) > 260:
            continue
        score = 2 if re.match(r"^[（(]?[一二三四五六七八九十\d]+", ln) else 0
        score += sum(1 for kws in list(KEYWORDS.values()) + list(BIZ.values()) if any(k in ln for k in kws))
        score += 1 if any(w in ln for w in ("鼓励", "支持", "应当", "不得", "补贴", "申报", "截止", "试点")) else 0
        if score >= 2:
            scored.append((score, i, ln))
    scored.sort(key=lambda x: (-x[0], x[1]))
    out, seen = [], set()
    for _, i, ln in scored:
        if ln[:40] in seen:
            continue
        seen.add(ln[:40])
        out.append({"loc": f"正文约第{i + 1}行", "text": ln[:180]})
        if len(out) >= max_n:
            break
    return out


def parse_detail(body: bytes) -> dict:
    raw = body.decode("utf-8", "ignore")
    text = strip_html(raw)
    cats, biz, force = classify(text)
    pub = _meta(raw, "PubDate") or _meta(raw, "firstpublishedtime")
    return {"doc_no": find_doc_no(_meta(raw, "ArticleTitle")) or find_doc_no(text), "date": pub[:10] if pub else None,
            "cats": cats, "biz": biz, "force": force, "clauses": pick_clauses(text),
            "sha": hashlib.sha256(text.encode()).hexdigest()[:16], "chars": len(text)}


# —— 一次采集 ——
def collect(since: dict, known_urls: set, collector: Optional[Collector] = None,
            sources: Optional[list] = None, policy_extra: Optional[list] = None) -> dict:
    """since: {"policy": "YYYY-MM-DD", "lead": "YYYY-MM-DD"}，早于该日的条目只作存量基线；
    known_urls: 已有快照里的原文链接（不再重复取详情）。
    sources: 运行时监测源清单（默认 SOURCES）；支持用户手动增删改后的网站列表。
    policy_extra: 用户关注的板块 / 业务词，用于政策筛选。"""
    src_list = list(sources) if sources else SOURCES
    extra_hosts = {urlparse(x["url"]).hostname or "" for x in src_list if x.get("url")}
    c = collector or Collector(extra_hosts=extra_hosts)
    c.extra_hosts = set(getattr(c, "extra_hosts", ()) or ()) | extra_hosts
    p_extra = [w for w in (policy_extra or []) if w]
    res = {"policy": [], "lead": [], "sources": []}
    for s in src_list:
        rec = {"id": s["id"], "name": s["name"], "module": s["module"], "url": s["url"], "ok": False, "n": 0, "msg": ""}
        if s.get("mode") == "auth":
            # 需站方授权 / 站方法律声明禁止自动抓取：只登记，零请求，不算失败
            rec.update(ok=True, n=0, skipped=True, mode="auth",
                       msg="需站方授权 / 登记待核，不自动抓取（站方法律声明禁止自动化抓取）")
            res["sources"].append(rec)
            continue
        try:
            body = c.get(s["url"])
            if s["kind"] == "gov_json":
                rows = parse_gov_json(body)
            elif s["kind"] == "ggzy_home":
                rows = parse_ggzy(body, s["url"])
            elif s["kind"] == "generic":
                rows = parse_generic(body, s["url"])
            else:
                rows = parse_list(body, s["url"])
            for r in rows:
                r.update(source=s["id"], source_name=s["name"], level=s["level"])
            if s["module"] == "policy":
                rows = [r for r in rows if r["date"] and r["date"] >= since["policy"]
                        and (POLICY_KW.search(r["title"]) or any(w in r["title"] for w in p_extra))]
            else:
                rows = [r for r in rows if r.get("date")]
            res[s["module"]] += rows
            rec.update(ok=True, n=len(rows), msg="正常" if rows else "正常（本轮无新条目）")
        except FetchError as e:
            rec["msg"] = str(e)
        res["sources"].append(rec)

    fetched = 0
    for r in sorted(res["policy"], key=lambda r: r["date"], reverse=True):
        if r["url"] in known_urls or fetched >= DETAIL_CAP:
            continue
        try:
            r["detail"] = parse_detail(c.get(r["url"]))
            fetched += 1
        except FetchError as e:
            r["detail_error"] = str(e)
    return res

# —— v0.34 AI 接入探测：给一个链接，自判接入方式并试抓（只读，不写库）——
def _safety_host(url: str):
    from urllib.parse import urlparse as _up
    u = _up(url)
    host = (u.hostname or "").lower()
    if u.scheme not in ("http", "https") or not host or "." not in host:
        raise FetchError(0, "网址要以 http:// 或 https:// 开头并包含完整域名，例如 https://example.gov.cn/list/")
    if host in ("localhost", "0.0.0.0") or host.endswith(".local"):
        raise FetchError(0, "不能探测本机或内网地址，请填公开网站")
    import ipaddress
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise FetchError(0, "不能探测内网地址，请填公开网站")
    except ValueError:
        pass
    return u, host


def probe_url(url: str, fetcher: Optional[Callable] = None, timeout: int = 10) -> dict:
    """接入探测：判断一个公开链接用什么方式接入，并做一次只读试抓。
    返回 kind（feed / html / json / wechat / wechat_article / blocked / error）、推荐 mode、测试结果与样本标题。"""
    u, host = _safety_host(url)
    res = {"url": url, "host": host, "ok": False, "status": 0, "kind": "error", "mode": "auth",
           "auto": False, "reason": "", "samples": [], "n": 0, "title": ""}
    if host == "mp.weixin.qq.com" or host.endswith(".mp.weixin.qq.com"):
        res.update(ok=True, kind="wechat", mode="auth", reason="微信公众号 / 文章页：微信无开放抓取接口，批量采集需公众号授权或合规聚合（如自建 RSSHub / 授权服务）；先登记，零请求")
        if u.path.startswith("/s"):
            res.update(kind="wechat_article", reason="微信公众号文章链接：可登记；批量采集同一公众号需公众号授权或合规聚合，先登记、零请求")
        return res
    if "sogou.com" in host and "weixin" in u.path:
        res.update(ok=True, kind="wechat", mode="auth", reason="搜狗微信搜索页有验证码反爬，无授权不抓取；先登记待核")
        return res
    hint = next((v for k, v in AUTH_HINT_HOSTS.items() if host == k or host.endswith("." + k)), "")
    if hint:
        res.update(ok=True, kind="blocked", mode="auth",
                   reason=f"{hint}是商业企业信息平台：登录 / 会员内容不抓取，只登记为人工核实入口（零请求）；建议回到全国 / 华南公共资源交易平台中标公示或企业官网原始公告核实，仅有商业平台单源时标「单源待核」")
        return res
    try:
        if fetcher is not None:
            status, body = fetcher(url)
        else:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"})
            with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
                status = getattr(r, "status", 200) or 200
                body = r.read(MAX_BYTES)[:400 * 1024]
    except urllib.error.HTTPError as e:
        status, body = int(e.code), b""
    except Exception as e:  # noqa: BLE001
        res["reason"] = f"探测失败：{type(e).__name__}: {e}"
        res["kind"] = "unreachable"
        return res
    res["status"] = status
    if status in (401, 403, 407, 419, 429, 503) or status >= 500:
        res.update(ok=True, kind="blocked", mode="auth", reason=f"HTTP {status}：需登录 / 有反爬或站方限制，按需授权只登记处理，零抓取")
        return res
    if status >= 400:
        res["reason"] = f"HTTP {status}：链接打不开，请确认是不是公开栏目页的完整链接"
        res["kind"] = "unreachable"
        return res
    raw = _decode_html(body)
    tm = re.search(r"(?is)<title[^>]*>(.*?)</title>", raw)
    if tm:
        res["title"] = _clean(tm.group(1))[:80]
    lower = raw[:1500].lower()
    if re.search(r"(?is)<(rss|feed)\b", raw) or "application/rss+xml" in lower or "application/atom+xml" in lower:
        rows = _parse_feed(raw, url)
        res.update(ok=bool(rows), kind="feed", mode="auto" if rows else "auth", auto=bool(rows),
                   n=len(rows), samples=[r["title"][:40] for r in rows[:3]],
                   reason=(f"识别为 RSS / Atom 订阅源，试抓成功 {len(rows)} 条，可自动采集标题级线索" if rows
                           else "识别为订阅源但没解析到条目，先登记待核"))
        return res
    stripped = raw.lstrip()
    if stripped[:1] in ("{", "["):
        res.update(ok=True, kind="json", mode="auth", reason="JSON 数据接口：需要专用字段适配，先登记，人工确认字段后再接")
        return res
    rows = parse_generic(body, url)
    if len(rows) >= 1:
        res.update(ok=True, kind="html", mode="auto", auto=True, n=len(rows), samples=[r["title"][:40] for r in rows[:3]],
                   reason=f"识别为标题列表页，试抓成功 {len(rows)} 条带日期条目，可自动采集标题级线索")
        return res
    if re.search(r"验证码|captcha|安全验证|验证中心|访问受限|人机验证", raw, re.I):
        res.update(ok=True, kind="blocked", mode="auth", reason="页面要求验证码 / 人机验证，无授权不绕过；先登记待核")
        return res
    res.update(ok=True, kind="html_no_list", mode="auth",
               reason="页面可达，但没有解析到带日期的标题列表：可能首页没有列表、需填具体栏目页链接，或页面由脚本动态加载。先登记待核，并请确认栏目页链接")
    return res
