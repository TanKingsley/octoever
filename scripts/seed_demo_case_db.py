#!/usr/bin/env python3
"""给演示/联调业务库 `anti_fraud_case` 扩容：补数据 + 新建 10 张案件域表。

为什么要有这个脚本：现有 5 张表各 100 行，NL2SQL / 本体关联 / 报表 / 大屏
在这么小的库上测不出东西（选表命中、JOIN 路径、聚合口径都太容易碰巧对）。

幂等：已有表**只补到目标行数**（按主键最大值续号），新表 `CREATE TABLE IF NOT EXISTS`
且**只在空表时灌数**；重复执行不会重复插入。

用法（仓库根目录）：

    .venv/bin/python scripts/seed_demo_case_db.py            # 真写
    .venv/bin/python scripts/seed_demo_case_db.py --dry-run  # 只打印要做什么

🔴 只针对**演示库**：连的是「空间默认数据源」，不读也不写 `.env` 明文。
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

TENANT = "default"
DATASOURCE_ID = "ds_4708fa373345"
SCHEMA = "anti_fraud_case"

# 目标行数（含原有 100 行）
N_CASE = 1000
N_VICTIM = 2000
N_SUSPECT = 1200
N_ACCOUNT = 3000
N_FLOW = 50000
N_EVIDENCE = 4000
N_CALL = 30000
N_CARD = 3000
N_FREEZE = 2500
N_REPORT = 2000
N_RELATION = 1500
N_DEVICE = 3500
N_CHAIN = 8000
N_POLICE = 300

RNG = random.Random(20261114)

SURNAMES = "王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭曾肖田董袁潘蒋蔡余杜叶程苏魏吕丁任沈姚卢姜崔钟谭陆汪范金石廖贾夏韦付方白邹孟熊秦邱江尹薛闫段雷侯龙史陶黎贺顾毛郝龚邵万钱严覃武戴莫孔向汤"
GIVEN = ["伟", "芳", "娜", "秀英", "敏", "静", "丽", "强", "磊", "军", "洋", "勇", "艳",
         "杰", "娟", "涛", "明", "超", "秀兰", "霞", "平", "刚", "桂英", "建国", "文",
         "浩", "宇", "欣", "雪", "晨", "鹏", "辉", "斌", "琳", "鑫", "婷", "磊", "凯"]

DISTRICTS = ["西湖区", "上城区", "拱墅区", "滨江区", "萧山区", "余杭区", "临平区",
             "钱塘区", "富阳区", "临安区", "桐庐县", "淳安县", "建德市"]
#: 区县中心（近似值）——**只为演示库合成坐标**，⛔ 不是真实地址坐标。
#: 同区县内任意两案距离 < 0.6 km，相邻区县中心距离 > 4 km ⇒ 3 km 空间半径
#: 不会把「同区县」拆开、也不会把「跨区县」并进来（S1/v2 指标口径因此不变）。
DISTRICT_COORDS: dict[str, tuple[float, float]] = {
    "西湖区": (30.2590, 120.1300), "上城区": (30.2425, 120.1690),
    "拱墅区": (30.3190, 120.1420), "滨江区": (30.2080, 120.2100),
    "萧山区": (30.1830, 120.2640), "余杭区": (30.4180, 120.0000),
    "临平区": (30.4190, 120.2990), "钱塘区": (30.3200, 120.4500),
    "富阳区": (30.0490, 119.9600), "临安区": (30.2340, 119.7240),
    "桐庐县": (29.7930, 119.6910), "淳安县": (29.6090, 119.0420),
    "建德市": (29.4760, 119.2810),
}
#: 杭州市默认中心（地址里认不出区县时兜底，仍会被区县硬门挡住）
CITY_CENTER = (30.2741, 120.1551)
STREETS = ["文一西路", "延安路", "江南大道", "文三路"]
#: 街道级偏移（±0.22 km）：合成「同区县不同街道」的细微差异，不做真实路网。
STREET_OFFSETS: dict[str, tuple[float, float]] = {
    "文一西路": (0.0020, -0.0020), "延安路": (-0.0020, 0.0020),
    "江南大道": (0.0020, 0.0020), "文三路": (-0.0020, -0.0020),
}
UNITS = [f"{d}{s}派出所" for d in DISTRICTS for s in ("城东", "城西", "中心", "新城")]
BANKS = ["中国工商银行", "中国农业银行", "中国银行", "中国建设银行", "交通银行",
         "招商银行", "浦发银行", "中信银行", "兴业银行", "民生银行", "平安银行",
         "邮储银行", "浙江农商银行", "微众银行", "网商银行"]
PAY = ["微信支付", "支付宝", "抖音支付", "云闪付", "USDT钱包"]
ACCOUNT_TYPES = [1, 1, 1, 1, 2, 2, 3, 3, 4, 5]
RISK = [1, 1, 2, 2, 3]
FREEZE = [0, 0, 0, 0, 0, 1, 2]
ROLES = [1, 2, 3, 4, 5, 6]
CASE_TYPES = [1, 1, 2, 2, 3, 4, 5, 6, 6, 7, 7, 8, 9, 10]
#: 案件类型字典（`case_info.case_type` 的**唯一可读口径**）。原先 case_type 只是 1~7 的裸整数、
#: 与 case_name 各自随机 ⇒ 「杭州案件特征」这类分析读不出可读类别。字典表见 DDL['case_type_dict']。
CASE_TYPE_NAMES: dict[int, tuple[str, str, str]] = {
    1: ("刷单返利诈骗", "利诱型", "以兼职刷单/点赞返利为名诱导垫付资金"),
    2: ("冒充客服退款诈骗", "冒充型", "冒充电商/快递客服以理赔退款为由诱导转账"),
    3: ("虚假投资理财诈骗", "利诱型", "以高回报理财/荐股平台为名诱导充值"),
    4: ("冒充公检法诈骗", "冒充型", "冒充公安/检察院以涉案审查为由要求转账验资"),
    5: ("网络贷款诈骗", "利诱型", "以低息无抵押放款为名骗取保证金/解冻费"),
    6: ("交友诱导投资诈骗", "情感型", "婚恋交友建立信任后诱导投资/赌博（杀猪盘）"),
    7: ("虚假购物游戏交易诈骗", "交易型", "低价商品/游戏账号装备交易后不发货或骗取解冻费"),
    8: ("网络赌博跑分洗钱", "资金型", "搭建赌博平台/招募卡农跑分，为电诈资金提供转移通道"),
    9: ("裸聊敲诈勒索", "情感型", "诱骗下载 APP 裸聊并录制视频，以此要挟转账消视频"),
    10: ("二手交易私下转账", "交易型", "二手/私下交易诱导脱离平台付款后不发货或拉黑"),
}
CASE_LEVELS = [1, 1, 1, 2, 2, 3]
CASE_STATUS = [0, 1, 1, 1, 2, 3, 4]
CALL_TYPES = [1, 1, 1, 2, 3, 4]
EVIDENCE_TYPES = [1, 2, 3, 4, 5, 6, 7]
REL_TYPES = [1, 2, 3, 3, 4, 5, 6]
DEVICE_TYPES = [1, 1, 1, 2, 3, 4, 5]


def _name() -> str:
    return RNG.choice(SURNAMES) + "".join(RNG.choice(GIVEN) for _ in range(RNG.choice((1, 2))))


def _id_card() -> str:
    return "3301%02d%s%04d" % (RNG.randint(1, 13), RNG.choice(["1985", "1990", "1993",
                                                              "1997", "2000"]),
                              RNG.randint(1, 9999))


def _phone() -> str:
    return "1" + RNG.choice(["30", "31", "32", "35", "36", "37", "38", "39", "50", "58",
                             "59", "70", "86", "88", "89"]) + "%08d" % RNG.randint(0, 99999999)


def _card_no() -> str:
    return "62" + "".join(str(RNG.randint(0, 9)) for _ in range(14))


def _dt(days_back: int = 320) -> datetime:
    base = datetime(2026, 1, 1) + timedelta(days=RNG.randint(0, days_back),
                                            seconds=RNG.randint(0, 86399))
    return base


def _d(v: float) -> Decimal:
    return Decimal(f"{v:.2f}")


# ---------------------------------------------------------------- 警情叙述
# 🔴 相似度文本的**第一来源**是 `case_report.report_content`
#    （`domain_pack.py` 的 `case_text_sql`：报案正文 → 受害人描述 → 案件摘要）。
#    演示库原先 2000 条报案里绝大多数是同一句 24 字样板 ⇒ 案件两两「文本相似」
#    恒等于 1，卡片标题也只能退回手法词。这里按案件类型生成 100~300 字警情叙述。
#    🔴 随机数由**案件 id**派生（⛔ 用全局 RNG）：重复执行写回的内容逐字节一致，
#    这是「只补 <100 字的行」这条幂等判据成立的前提。

_NARRATIVE_PLATFORMS: dict[int, tuple[str, ...]] = {
    1: ("抖音", "快手", "小红书", "58同城", "QQ群", "微信朋友圈"),
    2: ("淘宝", "京东", "拼多多", "抖音商城", "顺丰速运"),
    3: ("微信荐股群", "QQ投资群", "某财经直播间", "短视频荐股账号"),
    4: ("公安局", "检察院", "法院", "社保局", "通信管理局"),
    5: ("某网贷平台", "短信推送的贷款链接", "某消费金融APP"),
    6: ("探探", "Soul", "陌陌", "婚恋APP", "微信"),
    7: ("闲鱼", "游戏交易平台", "QQ群", "贴吧"),
    8: ("某赌博平台", "跑分平台", "微信兼职群"),
    9: ("QQ", "陌陌", "探探", "Soul"),
    10: ("闲鱼", "转转", "二手平台", "微信二手群"),
}
_NARRATIVE_APPS: dict[int, tuple[str, ...]] = {
    1: ("任务助手", "优选联盟", "云享汇", "乐赚兼职"),
    2: ("理赔中心", "屏幕共享会议", "云会议", "退款助手"),
    3: ("鑫达资本", "环球财富", "聚盈交易", "华信投资"),
    4: ("安全防护", "资金清查", "视频笔录"),
    5: ("易借钱包", "速贷宝", "惠民金融", "随心贷"),
    6: ("心动约会", "环球投资", "博彩国际", "聚宝盆"),
    7: ("游戏交易助手", "代充中心", "乐购商城"),
    8: ("好运彩", "博彩国际", "跑分助手"),
    9: ("私密视频", "夜色直播", "同城交友"),
    10: ("闲鱼优选", "二手交易助手", "乐购商城"),
}
_NARRATIVE_ISSUES: dict[int, tuple[str, ...]] = {
    2: ("存在质量问题", "在运输途中丢失", "被误开通了会员", "订单状态异常"),
    4: ("洗钱", "非法出入境", "社保卡异常", "名下账户涉案"),
}
_NARRATIVE_GOODS = ("手机", "游戏账号", "游戏装备", "名牌手表", "相机", "二手车")
#: 「添加/联系」用的渠道 vs 「接到」用的来电 —— 两者不能混（「添加对方陌生来电」不通）。
_NARRATIVE_CONTACTS = ("微信", "QQ", "钉钉", "支付宝")
_NARRATIVE_CALLS = ("陌生来电", "外地手机号来电", "网络电话", "短信")
#: 每种案件类型两组叙述（三段式：起因 / 经过 / 结果）。槽位见 `case_narrative`。
_NARRATIVE_TEMPLATES: dict[int, tuple[tuple[str, str, str], ...]] = {
    1: (
        ("报案人{victim}称：{time}，其在{plat}上看到兼职刷单广告，添加对方{contact}后，"
         "对方称完成点赞、关注任务即可获得佣金。",
         "其按指引下载“{app}”APP并完成几笔小额刷单任务，前几笔均如约返利。随后对方以"
         "“连单任务未完成”“操作失误需补单”为由，要求其继续垫付资金。",
         "其先后通过{bank}银行卡向对方指定账户转账{count}笔，共计{amount}元，对方仍要求"
         "继续转账，其察觉被骗后停止操作，遂到{police}报案。"),
        ("报案人{victim}称：{time}，其在{plat}浏览到“足不出户日赚百元”的兼职信息，"
         "按提示添加了对方{contact}。",
         "对方先让其做点赞、关注等简单任务并支付少量佣金，取得信任后，以“大额任务返利"
         "更高”诱导其垫付本金，后又以“任务超时需重新激活”不断加码。",
         "其分{count}次向对方提供的银行账户转账共计{amount}元，后对方将其拉黑、APP无法"
         "登录，方知被骗，现到{police}报案。"),
    ),
    2: (
        ("报案人{victim}称：{time}，其接到自称{plat}客服的{call}，对方称其购买的商品"
         "{issue}，可办理理赔退款。",
         "对方让其添加{contact2}并下载“{app}”APP开启屏幕共享，以“验证账户”“缴纳保证金”"
         "为由，引导其向指定账户转账。",
         "其按对方要求开启屏幕共享并操作手机银行，随后发现银行卡内{amount}元被分{count}"
         "笔转走，对方随即失联，现到{police}报案。"),
        ("报案人{victim}称：{time}，其接到陌生来电，对方自称是{plat}客服，准确报出其订单"
         "信息，称{issue}需要配合办理退款。",
         "对方以“退款需要验证银行卡额度”为由，诱导其将卡内资金转入所谓“安全账户”，"
         "并发来伪造的退款页面。",
         "其信以为真，先后转账{count}笔共计{amount}元，退款始终未到账，遂到{police}报案。"),
    ),
    3: (
        ("报案人{victim}称：{time}，其通过{plat}添加了一名自称投资顾问的网友，对方称掌握"
         "内部荐股渠道，可带其稳定盈利。",
         "在对方指导下，其下载“{app}”APP并注册账户，先后充值{count}次。平台初期显示盈利"
         "并可小额提现，随后对方以“行情好、加大投入”为由劝其继续充值。",
         "其累计投入{amount}元后，平台无法提现、客服失联，方知被骗，现到{police}报案。"),
        ("报案人{victim}称：{time}，其通过{plat}认识一名自称投资顾问的网友，对方称掌握"
         "内部荐股渠道，可带其稳定盈利。",
         "对方发来“{app}”交易平台的下载链接，指导其开户充值，并称“跟着导师操作、稳赚"
         "不赔”。平台账面持续飘红，但每次提现都被以“流水不足”拒绝。",
         "其先后投入{amount}元后察觉异常，要求退款被拉黑，遂到{police}报案。"),
    ),
    4: (
        ("报案人{victim}称：{time}，其接到自称{plat}工作人员的{call}，对方称其名下银行卡"
         "涉嫌{issue}，要求其配合调查。",
         "随后电话被转接给“办案民警”，对方通过{contact2}发来伪造的“通缉令”“资金清查"
         "通知书”，要求其将名下资金转入“安全账户”接受审查，并叮嘱其保密、不得告知家人。",
         "其在恐慌中按对方指示，通过{bank}账户分{count}笔向对方指定账户转账共计{amount}元，"
         "后发觉异常，到{police}报案。"),
        ("报案人{victim}称：{time}，其接到一个自称{plat}的{call}，对方称其身份信息被人"
         "冒用，涉嫌{issue}，需要立即接受资金核查。",
         "对方要求其下载“{app}”APP进行“视频笔录”，并以“案件涉密”为由要求其单独在房间内"
         "操作，不得向任何人透露。",
         "其按要求将{amount}元转入对方提供的“安全账户”，事后联系不上对方，遂到{police}"
         "报案。"),
    ),
    5: (
        ("报案人{victim}称：{time}，其因资金周转需求，通过{plat}申请网络贷款，并下载了"
         "对方推荐的“{app}”APP。",
         "提交资料后，对方以“银行卡号填写错误、账户被冻结”“需要缴纳解冻费”“刷流水提高"
         "额度”等理由，要求其先向指定账户转账。",
         "其信以为真，先后转账{count}笔共计{amount}元，贷款始终未到账，对方也不再回复，"
         "遂到{police}报案。"),
        ("报案人{victim}称：{time}，其收到一条短信链接，称可获得低息贷款、无抵押秒到账，"
         "点击后下载了“{app}”APP。",
         "其填写个人信息申请贷款后，平台显示额度获批，但对方客服称需先缴纳“保证金”"
         "“会员费”才能放款，并承诺放款后一并退还。",
         "其按对方要求分{count}笔转账共计{amount}元，贷款仍未发放，客服也将其拉黑，"
         "现到{police}报案。"),
    ),
    6: (
        ("报案人{victim}称：{time}，其于数月前通过{plat}认识一名异性网友，对方每日嘘寒"
         "问暖，双方很快确立恋爱关系。",
         "取得其信任后，对方称自己掌握“内部投资渠道”，推荐其下载“{app}”平台一起投资，"
         "并表示“稳赚不赔”。",
         "其先后投入{amount}元，平台账面持续盈利却始终无法提现，直至对方将其拉黑，才"
         "意识到被骗，现到{police}报案。"),
        ("报案人{victim}称：{time}，其在{plat}上结识一名自称在国外工作的网友，对方主动"
         "示好，双方以男女朋友相称。",
         "对方以“为将来结婚攒钱”为由，向其推荐“{app}”投资平台，并称自己已投入大量资金、"
         "收益稳定，劝其尽快跟投。",
         "其累计转账{amount}元后，平台显示盈利但无法提现，对方也失去联系，遂到{police}"
         "报案。"),
    ),
    7: (
        ("报案人{victim}称：{time}，其在{plat}上看到低价出售{goods}的信息，与对方{contact}"
         "联系后谈好价格。",
         "对方以“平台手续费高”“私下转账更便宜”为由，诱导其脱离平台直接付款，后又以"
         "“订单被冻结需缴纳解冻费”“账号需实名认证”等理由要求继续转账。",
         "其先后转账{count}笔共计{amount}元，对方既不发货也不退款，并将其拉黑，遂到"
         "{police}报案。"),
        ("报案人{victim}称：{time}，其通过{plat}购买{goods}，对方发来商品链接并称“走平台"
         "要扣点，私下转账可再优惠”。",
         "其转账后，对方以“货物被海关扣留”“需要缴纳解冻费”“快递保价费”等名义不断索要"
         "钱款，承诺到货后一并退还。",
         "其分{count}笔共支付{amount}元，对方始终未发货并失联，现到{police}报案。"),
    ),
    8: (
        ("报案人{victim}称：{time}，其在他人介绍下下载“{app}”赌博平台参与网络赌博，并通过"
         "{plat}接触到一个“跑分”团伙。",
         "对方称只需提供本人银行卡、微信、支付宝账户代为收款转账，即可按流水比例获取"
         "佣金。其遂将名下{bank}账户提供给对方使用，并按指示多次转移资金。",
         "后其账户被冻结，方知所转移资金系电信网络诈骗赃款，涉及金额{amount}元，现主动到"
         "{police}说明情况。"),
        ("报案人{victim}称：{time}，其在一个{plat}里看到“高薪兼职、日结佣金”的广告，"
         "对方称工作内容是用自己的账户帮忙跑分收转资金。",
         "对方承诺每转一万元支付数百元佣金，其按要求将名下{bank}银行卡及支付账户交由对方"
         "操作，并多次配合人脸验证。",
         "其账户因异常流水被冻结，涉及资金{amount}元，方知被用于转移诈骗资金，遂到"
         "{police}说明情况。"),
    ),
    9: (
        ("报案人{victim}称：{time}，其在{plat}上添加一名陌生女性为好友，聊天不久后对方"
         "提出视频“裸聊”。",
         "其按对方发送的链接下载了一款“{app}”APP并同意相关权限，视频结束后，对方发来其"
         "通讯录截图和不雅视频，威胁其转账，否则将视频群发给其亲友。",
         "其因害怕先后转账{count}笔共计{amount}元，对方仍不断加码索要，其无力支付，遂到"
         "{police}报案。"),
        ("报案人{victim}称：{time}，其在{plat}上认识一名网友，对方言语暧昧，邀请其下载"
         "“{app}”APP进行私密视频聊天。",
         "视频过程中，对方诱导其暴露身体并录屏，随后以“不转账就把视频发给通讯录好友”"
         "相要挟，并准确报出其部分亲友姓名。",
         "其在威胁下分{count}笔转账共计{amount}元，对方仍不罢休，其最终选择到{police}"
         "报案。"),
    ),
    10: (
        ("报案人{victim}称：{time}，其在{plat}上看到有人在出售{goods}，价格明显低于市场价，"
         "遂添加对方{contact}咨询。",
         "对方以“走平台要扣点”“私下转账可再优惠”为由，要求其直接转账付款，收款后又以"
         "“货物被扣需缴保证金”“快递保价费”等名义继续索要钱款。",
         "其先后转账{count}笔共计{amount}元，对方始终未发货并失联，现到{police}报案。"),
        ("报案人{victim}称：{time}，其在{plat}上联系卖家购买{goods}，对方称商品是自己的、"
         "可低价转让，但要求私下转账。",
         "其付款后，对方以“订单被冻结”“需要充值解冻”“平台保证金”等理由要求其继续转账，"
         "并承诺解冻后全额退还。",
         "其分{count}笔共转出{amount}元后，对方将其拉黑，商品也未收到，遂到{police}报案。"),
    ),
}


#: 每类型的**额外开场句**（与已有两套完整模板组合，形成 5 套以上变体）。
#: 🔴 只补开场，中段/结尾沿用同类型已有模板 —— 避免 30 份完整模板各写一遍而漂移。
_NARRATIVE_OPENINGS: dict[int, tuple[str, ...]] = {
    1: (
        "报案人{victim}称：{time}，其在{plat}看到“动动手指日入百元”的广告，添加{contact}后被拉进任务群。",
        "报案人{victim}称：{time}，其收到{contact}发来的兼职邀请，对方称在{plat}为商家刷销量可返佣金。",
        "报案人{victim}称：{time}，其通过{plat}下载“{app}”做兼职，平台客服称完成任务即可提现。",
    ),
    2: (
        "报案人{victim}称：{time}，其接到自称{plat}客服的{call}，称其购买的{goods}在运输中损坏，可申请理赔。",
        "报案人{victim}称：{time}，其在{plat}购买{goods}后收到短信，称订单异常需联系客服处理退款。",
        "报案人{victim}称：{time}，其接到陌生电话，对方自称{plat}客服，准确报出其订单号并称可办理退款。",
    ),
    3: (
        "报案人{victim}称：{time}，其在{plat}看到“内部荐股、稳赚不赔”的广告，添加{contact}后被拉进投资群。",
        "报案人{victim}称：{time}，其通过{contact}认识一名自称券商经理的人，对方推荐下载“{app}”开户投资。",
        "报案人{victim}称：{time}，其在{plat}观看直播时被主播引导添加{contact}，称跟着老师荐股可获高收益。",
    ),
    4: (
        "报案人{victim}称：{time}，其接到自称{plat}的{call}，称其身份信息被冒用，名下账户涉嫌{issue}。",
        "报案人{victim}称：{time}，其接到“+00”开头电话，对方自称办案民警，称其银行卡涉嫌{issue}，要求配合资金核查。",
        "报案人{victim}称：{time}，其在{plat}收到“协查通知”，对方称其涉嫌{issue}，要求下载“{app}”做视频笔录。",
    ),
    5: (
        "报案人{victim}称：{time}，其通过{plat}看到“无抵押、秒到账”的贷款广告，下载“{app}”申请贷款。",
        "报案人{victim}称：{time}，其收到贷款短信并点击链接，下载“{app}”后填写了身份和银行卡信息。",
        "报案人{victim}称：{time}，其经{contact}介绍下载“{app}”办理网贷，平台显示额度但无法提现。",
    ),
    6: (
        "报案人{victim}称：{time}，其在{plat}认识一名自称单身的异性，双方聊了数周后确立恋爱关系。",
        "报案人{victim}称：{time}，其通过{contact}添加一名网友，对方每天关心其生活，逐渐取得信任。",
        "报案人{victim}称：{time}，其在{plat}结识自称在海外工作的对象，对方称有内部投资渠道可一起赚钱。",
    ),
    7: (
        "报案人{victim}称：{time}，其在{plat}看到低价出售{goods}的帖子，添加{contact}后对方要求私下交易。",
        "报案人{victim}称：{time}，其通过{contact}购买{goods}，对方发来付款码称先付款再发货。",
        "报案人{victim}称：{time}，其在{plat}联系卖家购买{goods}，对方以“平台抽成高”为由诱导其站外转账。",
    ),
    8: (
        "报案人{victim}称：{time}，其在{plat}看到“高薪兼职、日结佣金”的广告，添加{contact}后对方称提供银行卡走账可按跑分流水返佣。",
        "报案人{victim}称：{time}，其经{contact}介绍，将名下{bank}银行卡提供给他人跑分收款转账，并按指示操作。",
        "报案人{victim}称：{time}，其在{plat}看到跑分广告，对方承诺按流水返佣，其提供了支付账户和验证码。",
    ),
    9: (
        "报案人{victim}称：{time}，其在{plat}添加一名陌生异性，对方主动提出裸聊视频聊天。",
        "报案人{victim}称：{time}，其通过{contact}认识一名网友，对方发来链接让其下载“{app}”进行裸聊私密视频。",
        "报案人{victim}称：{time}，其在{plat}与网友裸聊视频后，对方称已录屏并要求其转账删除。",
    ),
    10: (
        "报案人{victim}称：{time}，其在{plat}看到低价出售{goods}的信息，添加{contact}后对方要求微信直接转账。",
        "报案人{victim}称：{time}，其通过{contact}购买{goods}，对方称平台交易要手续费，诱导其私下付款。",
        "报案人{victim}称：{time}，其在{plat}联系二手卖家购买{goods}，付款后对方以“解冻订单”为由继续索要钱款。",
    ),
}


#: 通用事实句：把案发地/金额/受害人信息用**不同句式**带出来，⛔ 每篇都用同一条
#: 「案发地X，涉案金额Y元。」开头（那正是之前 `report_content` 同质化的主因）。
_NARRATIVE_FACT_LEADS = (
    "案发地位于{place}，涉案金额{amount}元。",
    "{time_phrase}，{place}的{victim}向{police}报案，称自己遭遇诈骗，损失{amount}元。",
    "据{police}接报，{place}一居民在{time_phrase}遭遇{type_name}，共计损失{amount}元。",
    "这起警情发生在{time_phrase}，地点为{place}，受害人共转出{amount}元。",
    "{victim}，{age}，{occupation_text}，在{place}遭遇{type_name}，损失{amount}元。",
    "“当时根本没往坏处想。”{place}的{victim}回忆，自己前后共损失{amount}元。",
    "日前，{place}发生一起{type_name}案件，受害人损失{amount}元。",
)

#: 通用背景句：补充受害人的年龄/职业/居住状态/家人视角，打破固定三段式。
_NARRATIVE_BACKGROUNDS = (
    "{victim}今年{age}岁，{occupation_text}，平时很少接触此类平台。",
    "据了解，{victim}{alone_note}，案发前并未察觉异常。",
    "受害人表示，对方说话很专业，自己一开始并没有起疑。",
    "其家人事后回忆，受害人转账时神情紧张，曾多次被对方催促。",
    "其曾提出疑问，被对方以各种理由搪塞过去。",
)

#: 通用结尾：不同收束方式（报案 / 民警处置 / 家人陪同 / 资金核查）。
_NARRATIVE_ENDINGS = (
    "其发现被骗后，立即停止转账并到{police}报案，目前案件正在进一步侦办中。",
    "接报后，民警已对相关聊天记录、转账凭证进行固定，案件正在进一步侦办中。",
    "其随后多次联系对方，电话和消息均无人回应，遂到{police}报案。",
    "其家人发现异常后陪同其到{police}报案，警方已介入调查。",
    "目前，{police}已受理该案，相关资金流向正在进一步核查。",
)

_PLACEHOLDER_RE = re.compile(r"\{(\w+)\}")


def _fillable(template: str, slots: dict) -> bool:
    """模板里每个占位符都必须有非空值；缺年龄/职业/独居信息时自动弃用该句。"""
    return all(str(slots.get(key) or "").strip()
               for key in _PLACEHOLDER_RE.findall(template))


def _fmt_money(value) -> str:
    """金额口语化：≥1 万按「万」表示，否则按整元。"""
    try:
        amount = float(value or 0)
    except (TypeError, ValueError):
        amount = 0.0
    if amount >= 10000:
        text = f"{amount / 10000:.1f}".rstrip("0").rstrip(".")
        return text + "万"
    return str(int(round(amount)))


def _incident_time(value) -> str:
    """`3月5日22时许`；解析不了 ⇒ `近日`（⛔ 拿当前时间冒充案发时间）。"""
    if not isinstance(value, datetime):
        text = str(value or "").strip()
        if not text:
            return "近日"
        try:
            value = datetime.fromisoformat(text)
        except ValueError:
            return "近日"
    return f"{value.month}月{value.day}日{value.hour}时许"


def _time_phrase(value) -> str:
    """时段口语：凌晨 / 清晨 / 上午 / 中午 / 下午 / 傍晚 / 深夜；解析不了 ⇒ 近日。"""
    if not isinstance(value, datetime):
        return "近日"
    hour = value.hour
    if hour < 6:
        return "凌晨"
    if hour < 9:
        return "清晨"
    if hour < 12:
        return "上午"
    if hour < 14:
        return "中午"
    if hour < 18:
        return "下午"
    if hour < 20:
        return "傍晚"
    return "深夜"


def case_narrative(case: dict, *, case_id: int, victim: str = "",
                   salt: str = "") -> str:
    """按案件类型生成 100~300 字警情叙述（纯函数，由 case_id + salt 派生随机数）。

    🆕 反同质化：开场 / 中段 / 结尾**独立抽取**，再随机插入事实句和背景句；
    ⛔ 每篇固定用同一句「案发地X，涉案金额Y元。」开头。
    """
    ctype = int(case.get("case_type") or 1)
    base = list(_NARRATIVE_TEMPLATES.get(ctype) or _NARRATIVE_TEMPLATES[1])
    openings = [t[0] for t in base] + list(_NARRATIVE_OPENINGS.get(ctype, ()))
    middles = [t[1] for t in base]
    endings = [t[2] for t in base] + list(_NARRATIVE_ENDINGS)

    rng = random.Random(f"narrative:{salt}:{int(case_id)}")
    district = str(case.get("district") or "").strip()
    street = str(case.get("street") or "").strip()
    place = (district + street).strip()
    if not place:
        place = str(case.get("crime_address") or "").strip()
    age_raw = case.get("victim_age")
    try:
        age_text = f"{int(age_raw)}岁" if age_raw not in (None, "") else ""
    except (TypeError, ValueError):
        age_text = ""
    occupation = str(case.get("victim_occupation") or "").strip()
    alone = case.get("is_alone")
    try:
        alone = int(alone) if alone not in (None, "") else None
    except (TypeError, ValueError):
        alone = None
    slots = {
        "victim": str(victim or "").strip(),
        "time": _incident_time(case.get("happen_time")),
        "time_phrase": _time_phrase(case.get("happen_time")),
        "place": place,
        "age": age_text,
        "occupation_text": f"职业为{occupation}" if occupation else "",
        "alone_note": "独自居住" if alone == 1 else ("与家人同住" if alone == 0 else ""),
        "type_name": CASE_TYPE_NAMES.get(ctype, ("诈骗",))[0],
        "district": district,
        "street": street,
        "plat": rng.choice(_NARRATIVE_PLATFORMS.get(ctype, _NARRATIVE_PLATFORMS[1])),
        "app": rng.choice(_NARRATIVE_APPS.get(ctype, _NARRATIVE_APPS[1])),
        "issue": rng.choice(_NARRATIVE_ISSUES.get(ctype, ("涉案",))),
        "goods": rng.choice(_NARRATIVE_GOODS),
        "contact": rng.choice(_NARRATIVE_CONTACTS),
        "contact2": rng.choice(_NARRATIVE_CONTACTS),
        "call": rng.choice(_NARRATIVE_CALLS),
        "bank": rng.choice(BANKS),
        "count": rng.randint(3, 12),
        "amount": _fmt_money(case.get("total_loss_money")),
        "police": str(case.get("police_unit") or "派出所"),
    }

    opening = rng.choice(openings)
    middle = rng.choice(middles)
    ending = rng.choice(endings)
    parts: list[str] = []
    leads = [t for t in _NARRATIVE_FACT_LEADS if _fillable(t, slots)]
    if leads and rng.random() < 0.65:
        parts.append(rng.choice(leads))
    backgrounds = [t for t in _NARRATIVE_BACKGROUNDS if _fillable(t, slots)]
    background = rng.choice(backgrounds) if backgrounds and rng.random() < 0.35 else ""
    if background and not parts and rng.random() < 0.35:
        parts.append(background)
        background = ""
    parts.append(opening)
    parts.append(middle)
    if background:
        parts.append(background)
    parts.append(ending)
    text = "".join(p.format(**slots) for p in parts).strip()
    if len(text) < 100:
        text += ("接报后，民警已对相关聊天记录、转账凭证等证据进行固定，"
                 "案件正在进一步侦办中。")
    if len(text) > 300:
        head = text[:300]
        cut = max(head.rfind("。"), head.rfind("；"))
        text = (head[:cut + 1] if cut >= 120
                else head[:299].rstrip("，；") + "。")
    return text


DDL: dict[str, str] = {
    "case_type_dict": """
CREATE TABLE IF NOT EXISTS `case_type_dict` (
  `type_code` tinyint NOT NULL COMMENT '案件类型码（case_info.case_type）',
  `type_name` varchar(64) NOT NULL DEFAULT '' COMMENT '类型名称（可读口径）',
  `type_group` varchar(32) NOT NULL DEFAULT '' COMMENT '类型分组：利诱型/冒充型/情感型/交易型',
  `description` varchar(255) NOT NULL DEFAULT '' COMMENT '一句话说明（进提示词的可读定义）',
  `create_at` datetime DEFAULT NULL COMMENT '记录创建时间',
  `update_at` datetime DEFAULT NULL COMMENT '记录更新时间',
  `delete_mark` tinyint NOT NULL DEFAULT 0 COMMENT '逻辑删除：0正常 1已删除',
  PRIMARY KEY (`type_code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='案件类型字典表（case_info.case_type 的可读口径）'""",
    # 场所类型字典（画像/空间维用：接触型案件里「酒吧/KTV/工地」比区县有判别力）
    "scene_type_dict": """
CREATE TABLE IF NOT EXISTS `scene_type_dict` (
  `type_code` tinyint NOT NULL COMMENT '场所类型码（case_info.scene_type）',
  `type_name` varchar(32) NOT NULL DEFAULT '' COMMENT '类型名称',
  `domain` varchar(32) NOT NULL DEFAULT '通用' COMMENT '适用领域（通用/治安/盗窃…）',
  `description` varchar(255) NOT NULL DEFAULT '' COMMENT '一句话说明',
  `create_at` datetime DEFAULT NULL COMMENT '记录创建时间',
  `update_at` datetime DEFAULT NULL COMMENT '记录更新时间',
  `delete_mark` tinyint NOT NULL DEFAULT 0 COMMENT '逻辑删除：0正常 1已删除',
  PRIMARY KEY (`type_code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='场所类型字典表（case_info.scene_type 的可读口径）'""",
    # 增量补数的幂等台账（`augment_*` 只在没记过时跑一次）
    "seed_meta": """
CREATE TABLE IF NOT EXISTS `seed_meta` (
  `k` varchar(64) NOT NULL COMMENT '增量批次键',
  `v` varchar(255) NOT NULL DEFAULT '' COMMENT '备注/影响行数',
  `update_at` datetime DEFAULT NULL COMMENT '执行时间',
  PRIMARY KEY (`k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='种子数据增量批次台账'""",
    "case_region": """
CREATE TABLE IF NOT EXISTS `case_region` (
  `region_code` varchar(12) NOT NULL COMMENT '行政区划代码',
  `province` varchar(32) NOT NULL DEFAULT '' COMMENT '省/直辖市',
  `city` varchar(32) NOT NULL DEFAULT '' COMMENT '地市',
  `county` varchar(32) NOT NULL DEFAULT '' COMMENT '区县',
  `region_level` tinyint NOT NULL DEFAULT 3 COMMENT '层级：1省 2市 3区县',
  `police_unit` varchar(128) NOT NULL DEFAULT '' COMMENT '对应反诈承办单位',
  `create_at` datetime DEFAULT NULL COMMENT '记录创建时间',
  PRIMARY KEY (`region_code`),
  KEY `idx_region_county` (`county`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='区域行政区划码表（案件辖区维度）'""",
    "sys_user": """
CREATE TABLE IF NOT EXISTS `sys_user` (
  `user_id` bigint NOT NULL COMMENT '民警用户ID',
  `username` varchar(64) NOT NULL DEFAULT '' COMMENT '登录账号',
  `real_name` varchar(32) NOT NULL DEFAULT '' COMMENT '真实姓名',
  `police_no` varchar(32) NOT NULL DEFAULT '' COMMENT '警号',
  `police_unit` varchar(128) NOT NULL DEFAULT '' COMMENT '所属单位',
  `role` tinyint NOT NULL DEFAULT 1 COMMENT '角色：1民警 2中队长 3大队长 4管理员',
  `phone` varchar(20) NOT NULL DEFAULT '' COMMENT '工作手机号',
  `status` tinyint NOT NULL DEFAULT 1 COMMENT '状态：1在职 0停用',
  `create_at` datetime DEFAULT NULL COMMENT '记录创建时间',
  `update_at` datetime DEFAULT NULL COMMENT '记录更新时间',
  PRIMARY KEY (`user_id`),
  KEY `idx_user_unit` (`police_unit`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='民警/系统用户表（case_info.handler_police_id 关联）'""",
    "case_evidence": """
CREATE TABLE IF NOT EXISTS `case_evidence` (
  `evidence_id` bigint NOT NULL AUTO_INCREMENT COMMENT '证据主键',
  `case_id` bigint NOT NULL COMMENT '关联案件ID',
  `evidence_type` tinyint NOT NULL DEFAULT 1 COMMENT '证据类型：1转账凭证 2聊天记录 3通话录音 4网页截图 5视频 6电子数据 7笔录',
  `evidence_name` varchar(256) NOT NULL DEFAULT '' COMMENT '证据名称',
  `file_path` varchar(512) NOT NULL DEFAULT '' COMMENT '文件存储路径',
  `file_hash` varchar(64) NOT NULL DEFAULT '' COMMENT '文件SHA256摘要',
  `collect_time` datetime DEFAULT NULL COMMENT '取证时间',
  `collector` varchar(64) NOT NULL DEFAULT '' COMMENT '取证民警',
  `verify_status` tinyint NOT NULL DEFAULT 0 COMMENT '核验状态：0待核验 1已核验 2存疑',
  `remark` varchar(512) NOT NULL DEFAULT '' COMMENT '备注',
  `create_at` datetime DEFAULT NULL COMMENT '记录创建时间',
  `update_at` datetime DEFAULT NULL COMMENT '记录更新时间',
  `delete_mark` tinyint NOT NULL DEFAULT 0 COMMENT '逻辑删除：0正常 1已删除',
  PRIMARY KEY (`evidence_id`),
  KEY `idx_evidence_case` (`case_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='案件证据材料表'""",
    "case_call_record": """
CREATE TABLE IF NOT EXISTS `case_call_record` (
  `call_id` bigint NOT NULL AUTO_INCREMENT COMMENT '通话记录主键',
  `case_id` bigint NOT NULL COMMENT '关联案件ID',
  `suspect_id` bigint DEFAULT NULL COMMENT '关联嫌疑人ID，可为空',
  `caller_phone` varchar(20) NOT NULL DEFAULT '' COMMENT '主叫号码',
  `callee_phone` varchar(20) NOT NULL DEFAULT '' COMMENT '被叫号码',
  `call_time` datetime DEFAULT NULL COMMENT '通话开始时间',
  `duration_sec` int NOT NULL DEFAULT 0 COMMENT '通话时长（秒）',
  `call_type` tinyint NOT NULL DEFAULT 1 COMMENT '通话类型：1电话 2短信 3VoIP 4微信语音',
  `tower_location` varchar(128) NOT NULL DEFAULT '' COMMENT '基站/归属地',
  `is_key_call` tinyint NOT NULL DEFAULT 0 COMMENT '是否关键通话：0否 1是',
  `create_at` datetime DEFAULT NULL COMMENT '记录创建时间',
  `update_at` datetime DEFAULT NULL COMMENT '记录更新时间',
  `delete_mark` tinyint NOT NULL DEFAULT 0 COMMENT '逻辑删除：0正常 1已删除',
  PRIMARY KEY (`call_id`),
  KEY `idx_call_case` (`case_id`),
  KEY `idx_call_suspect` (`suspect_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='涉案通话记录表'""",
    "case_bank_card": """
CREATE TABLE IF NOT EXISTS `case_bank_card` (
  `card_id` bigint NOT NULL AUTO_INCREMENT COMMENT '卡片主键',
  `account_id` bigint NOT NULL COMMENT '关联涉案账户ID',
  `case_id` bigint NOT NULL COMMENT '关联案件ID',
  `suspect_id` bigint DEFAULT NULL COMMENT '账户归属嫌疑人ID',
  `card_no` varchar(32) NOT NULL DEFAULT '' COMMENT '银行卡号（脱敏）',
  `bank_name` varchar(128) NOT NULL DEFAULT '' COMMENT '发卡行',
  `open_branch` varchar(128) NOT NULL DEFAULT '' COMMENT '开户网点',
  `open_time` datetime DEFAULT NULL COMMENT '开户时间',
  `card_status` tinyint NOT NULL DEFAULT 0 COMMENT '卡状态：0正常 1止付 2冻结 3销户',
  `credit_limit` decimal(18,2) NOT NULL DEFAULT 0.00 COMMENT '单日交易限额',
  `is_first_card` tinyint NOT NULL DEFAULT 0 COMMENT '是否一级涉案卡：0否 1是',
  `create_at` datetime DEFAULT NULL COMMENT '记录创建时间',
  `update_at` datetime DEFAULT NULL COMMENT '记录更新时间',
  `delete_mark` tinyint NOT NULL DEFAULT 0 COMMENT '逻辑删除：0正常 1已删除',
  PRIMARY KEY (`card_id`),
  KEY `idx_card_account` (`account_id`),
  KEY `idx_card_case` (`case_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='涉案银行卡信息表'""",
    "case_freeze_record": """
CREATE TABLE IF NOT EXISTS `case_freeze_record` (
  `freeze_id` bigint NOT NULL AUTO_INCREMENT COMMENT '冻结记录主键',
  `case_id` bigint NOT NULL COMMENT '关联案件ID',
  `account_id` bigint NOT NULL COMMENT '关联涉案账户ID',
  `freeze_amount` decimal(18,2) NOT NULL DEFAULT 0.00 COMMENT '冻结金额',
  `freeze_time` datetime DEFAULT NULL COMMENT '冻结时间',
  `unfreeze_time` datetime DEFAULT NULL COMMENT '解冻时间，空=仍在冻结',
  `freeze_status` tinyint NOT NULL DEFAULT 0 COMMENT '状态：0冻结中 1已解冻 2冻结失败',
  `freeze_authority` varchar(128) NOT NULL DEFAULT '' COMMENT '冻结执行机关',
  `freeze_doc_no` varchar(64) NOT NULL DEFAULT '' COMMENT '冻结文书编号',
  `create_at` datetime DEFAULT NULL COMMENT '记录创建时间',
  `update_at` datetime DEFAULT NULL COMMENT '记录更新时间',
  `delete_mark` tinyint NOT NULL DEFAULT 0 COMMENT '逻辑删除：0正常 1已删除',
  PRIMARY KEY (`freeze_id`),
  KEY `idx_freeze_account` (`account_id`),
  KEY `idx_freeze_case` (`case_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='资金冻结记录表'""",
    "case_report": """
CREATE TABLE IF NOT EXISTS `case_report` (
  `report_id` bigint NOT NULL AUTO_INCREMENT COMMENT '报案记录主键',
  `case_id` bigint NOT NULL COMMENT '关联案件ID',
  `victim_id` bigint NOT NULL COMMENT '关联受害人ID',
  `report_time` datetime DEFAULT NULL COMMENT '报案时间',
  `report_way` tinyint NOT NULL DEFAULT 1 COMMENT '报案渠道：1线下派出所 2 110电话 3国家反诈APP 4线上举报',
  `report_content` varchar(1024) NOT NULL DEFAULT '' COMMENT '报案陈述摘要',
  `police_unit` varchar(128) NOT NULL DEFAULT '' COMMENT '受理单位',
  `accept_status` tinyint NOT NULL DEFAULT 0 COMMENT '受理状态：0待受理 1已受理 2已立案 3退回',
  `create_at` datetime DEFAULT NULL COMMENT '记录创建时间',
  `update_at` datetime DEFAULT NULL COMMENT '记录更新时间',
  `delete_mark` tinyint NOT NULL DEFAULT 0 COMMENT '逻辑删除：0正常 1已删除',
  PRIMARY KEY (`report_id`),
  KEY `idx_report_victim` (`victim_id`),
  KEY `idx_report_case` (`case_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='报案登记表'""",
    "case_suspect_relation": """
CREATE TABLE IF NOT EXISTS `case_suspect_relation` (
  `relation_id` bigint NOT NULL AUTO_INCREMENT COMMENT '关系主键',
  `case_id` bigint NOT NULL COMMENT '关联案件ID',
  `suspect_a_id` bigint NOT NULL COMMENT '嫌疑人A',
  `suspect_b_id` bigint NOT NULL COMMENT '嫌疑人B',
  `relation_type` tinyint NOT NULL DEFAULT 3 COMMENT '关系类型：1同乡 2亲属 3同案 4上下线 5同行 6资金往来',
  `confidence` decimal(5,2) NOT NULL DEFAULT 0.50 COMMENT '关系可信度（0-1）',
  `source` varchar(64) NOT NULL DEFAULT '' COMMENT '关系来源',
  `create_at` datetime DEFAULT NULL COMMENT '记录创建时间',
  `update_at` datetime DEFAULT NULL COMMENT '记录更新时间',
  `delete_mark` tinyint NOT NULL DEFAULT 0 COMMENT '逻辑删除：0正常 1已删除',
  PRIMARY KEY (`relation_id`),
  KEY `idx_rel_case` (`case_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='嫌疑人关系表'""",
    "case_device": """
CREATE TABLE IF NOT EXISTS `case_device` (
  `device_id` bigint NOT NULL AUTO_INCREMENT COMMENT '设备主键',
  `case_id` bigint NOT NULL COMMENT '关联案件ID',
  `suspect_id` bigint DEFAULT NULL COMMENT '关联嫌疑人ID',
  `device_type` tinyint NOT NULL DEFAULT 1 COMMENT '设备类型：1手机 2电脑 3平板 4物联网卡 5GoIP设备',
  `imei` varchar(64) NOT NULL DEFAULT '' COMMENT 'IMEI/设备标识（脱敏）',
  `mac_addr` varchar(32) NOT NULL DEFAULT '' COMMENT 'MAC地址',
  `brand_model` varchar(64) NOT NULL DEFAULT '' COMMENT '品牌型号',
  `first_seen` datetime DEFAULT NULL COMMENT '首次出现时间',
  `last_seen` datetime DEFAULT NULL COMMENT '最近出现时间',
  `is_control` tinyint NOT NULL DEFAULT 0 COMMENT '是否作案设备：0否 1是',
  `create_at` datetime DEFAULT NULL COMMENT '记录创建时间',
  `update_at` datetime DEFAULT NULL COMMENT '记录更新时间',
  `delete_mark` tinyint NOT NULL DEFAULT 0 COMMENT '逻辑删除：0正常 1已删除',
  PRIMARY KEY (`device_id`),
  KEY `idx_device_suspect` (`suspect_id`),
  KEY `idx_device_case` (`case_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='涉案设备表'""",
    "case_transfer_chain": """
CREATE TABLE IF NOT EXISTS `case_transfer_chain` (
  `chain_id` bigint NOT NULL AUTO_INCREMENT COMMENT '链路主键',
  `case_id` bigint NOT NULL COMMENT '关联案件ID',
  `from_account` varchar(128) NOT NULL DEFAULT '' COMMENT '转出账号',
  `to_account` varchar(128) NOT NULL DEFAULT '' COMMENT '收款账号',
  `from_account_id` bigint DEFAULT NULL COMMENT '转出涉案账户ID',
  `to_account_id` bigint DEFAULT NULL COMMENT '收款涉案账户ID',
  `transfer_money` decimal(18,2) NOT NULL DEFAULT 0.00 COMMENT '转账金额',
  `transfer_time` datetime DEFAULT NULL COMMENT '转账时间',
  `chain_level` tinyint NOT NULL DEFAULT 1 COMMENT '链路层级：1一级卡 2二级卡 3三级卡 4取现',
  `channel` varchar(32) NOT NULL DEFAULT '' COMMENT '通道：银行/微信/支付宝/USDT',
  `create_at` datetime DEFAULT NULL COMMENT '记录创建时间',
  `update_at` datetime DEFAULT NULL COMMENT '记录更新时间',
  `delete_mark` tinyint NOT NULL DEFAULT 0 COMMENT '逻辑删除：0正常 1已删除',
  PRIMARY KEY (`chain_id`),
  KEY `idx_chain_case` (`case_id`),
  KEY `idx_chain_from` (`from_account`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='资金转移链路表'""",
}


def _regions() -> list[dict]:
    rows: list[dict] = []
    now = datetime(2026, 1, 1)
    # 省代码 → (省名, {市: [区县]})；市级代码 = 省*10000 + 序号*100（贴近真实区划码）
    plan = {
        33: ("浙江省", {"杭州市": DISTRICTS,
                        "宁波市": ["海曙区", "江北区", "鄞州区", "镇海区", "北仑区"],
                        "温州市": ["鹿城区", "龙湾区", "瓯海区", "瑞安市"],
                        "嘉兴市": ["南湖区", "秀洲区", "桐乡市"],
                        "绍兴市": ["越城区", "柯桥区", "上虞区"]}),
        32: ("江苏省", {"南京市": ["玄武区", "秦淮区", "建邺区", "江宁区"],
                        "苏州市": ["姑苏区", "吴中区", "昆山市"]}),
        44: ("广东省", {"广州市": ["天河区", "越秀区", "白云区", "番禺区"],
                        "深圳市": ["福田区", "南山区", "龙岗区", "宝安区"]}),
        41: ("河南省", {"郑州市": ["金水区", "二七区", "中原区"],
                        "洛阳市": ["涧西区", "洛龙区"]}),
        51: ("四川省", {"成都市": ["锦江区", "武侯区", "成华区", "双流区"]}),
        34: ("安徽省", {"合肥市": ["蜀山区", "包河区", "庐阳区"]}),
        36: ("江西省", {"南昌市": ["东湖区", "西湖区", "青山湖区"]}),
    }
    for pid, (prov, cities) in plan.items():
        base = pid * 10000
        rows.append({"region_code": str(base), "province": prov, "city": "", "county": "",
                     "region_level": 1, "police_unit": f"{prov}公安厅反诈中心",
                     "create_at": now})
        for ci, (city, counties) in enumerate(cities.items(), start=1):
            city_code = base + ci * 100
            rows.append({"region_code": str(city_code), "province": prov, "city": city,
                         "county": "", "region_level": 2,
                         "police_unit": f"{city}公安局反诈中心", "create_at": now})
            for i, county in enumerate(counties, start=1):
                rows.append({"region_code": str(city_code + i), "province": prov,
                             "city": city, "county": county, "region_level": 3,
                             "police_unit": f"{county}公安局反诈中队", "create_at": now})
    return rows


def _police_users() -> list[dict]:
    out = []
    for uid in range(1, N_POLICE + 1):
        out.append({
            "user_id": uid,
            "username": f"police{uid:04d}",
            "real_name": _name(),
            "police_no": f"33{uid:06d}",
            "police_unit": RNG.choice(UNITS),
            "role": RNG.choice([1, 1, 1, 1, 2, 3, 4]),
            "phone": _phone(),
            "status": 1 if RNG.random() < 0.95 else 0,
            "create_at": _dt(), "update_at": _dt(),
        })
    return out


def district_of(address: str) -> str:
    """地址串 → 区县名；认不出 ⇒ `""`（由调用方决定降级）。"""
    return next((d for d in DISTRICTS if d in address), "")


def street_of(address: str) -> str:
    """地址串 → 街道名；认不出 ⇒ `""`。"""
    return next((s for s in STREETS if s in address), "")


def coords_for(case_id: int, district: str, street: str) -> tuple[float, float]:
    """`case_id` 确定性合成坐标（同 id 永远同一坐标，重复执行幂等）。

    返回 `(latitude, longitude)`。演示库专用：区县中心 + 街道偏移 + 按 id 的
    微小抖动，保证「同区县 < 0.6 km、相邻区县 > 4 km」，S7 的 3 km 半径可用。
    """
    lat0, lon0 = DISTRICT_COORDS.get(district, CITY_CENTER)
    dlat, dlon = STREET_OFFSETS.get(street, (0.0, 0.0))
    jitter = random.Random(f"case-geo:{case_id}")  # 字符串种子走 sha512，跨进程稳定
    return (round(lat0 + dlat + jitter.uniform(-0.0008, 0.0008), 6),
            round(lon0 + dlon + jitter.uniform(-0.0008, 0.0008), 6))


def _new_cases(start: int, end: int) -> list[dict]:
    out = []
    for cid in range(start, end + 1):
        file_dt = _dt()
        status = RNG.choice(CASE_STATUS)
        close = file_dt + timedelta(days=RNG.randint(20, 150)) if status in (2, 3, 4) else None
        # 🔴 案名必须由**类型**推出来（原先两者各自随机 ⇒ 同一案件「案由说刷单、类型说冒充客服」，
        # 图谱/特征分析按类型聚合时和案名对不上）。类型名与说明见 CASE_TYPE_NAMES。
        ctype = RNG.choice(CASE_TYPES)
        tname, _tgroup, tdesc = CASE_TYPE_NAMES[ctype]
        district = RNG.choice(DISTRICTS)
        street = RNG.choice(STREETS)
        latitude, longitude = coords_for(cid, district, street)
        out.append({
            "case_id": cid,
            "case_code": f"FA2026{cid:06d}",
            "case_name": tname + "案",
            "case_type": ctype,
            # 电诈里 2/4（冒充客服/公检法）走电话，其余走网络；线下接触型另由领域包定义
            "scene_type": 2 if ctype in (2, 4) else 1,
            "case_level": RNG.choice(CASE_LEVELS),
            "crime_address": f"浙江省杭州市{district}{street}{RNG.randint(1, 999)}号",
            "longitude": longitude,
            "latitude": latitude,
            "happen_time": file_dt - timedelta(days=RNG.randint(0, 20)),
            "file_time": file_dt,
            "close_time": close,
            "case_status": status,
            "police_unit": RNG.choice(UNITS),
            "handler_police": "待分配",
            "handler_police_id": RNG.randint(1, N_POLICE),
            "total_loss_money": _d(RNG.uniform(2000, 900000)),
            "suspect_count": RNG.randint(0, 12),
            "victim_count": RNG.randint(1, 8),
            "case_summary": tdesc + "；受害人多次转账后对方失联。",
            "create_at": file_dt, "update_at": file_dt, "delete_mark": 0,
        })
    return out


def _new_victims(start: int, end: int, case_ids: list[int]) -> list[dict]:
    out = []
    ordered = sorted(case_ids)
    # 🔴 每个案件至少 1 名受害人：前 len(case_ids) 条按案件顺序一对一播，其余随机
    forced = {start + i: ordered[i] for i in range(min(len(ordered), end - start + 1))}
    for vid in range(start, end + 1):
        loss = _d(RNG.uniform(500, 300000))
        out.append({
            "victim_id": vid, "case_id": forced.get(vid, RNG.choice(case_ids)),
            "name": _name(), "id_card": _id_card(), "phone": _phone(),
            "age": RNG.randint(18, 72), "gender": RNG.choice([1, 1, 2, 2]),
            # 画像维用：职业与独居是「专挑某类人」假设的唯一可落地字段（未知≠否）
            "occupation": RNG.choice(["", "公司职员", "个体经营者", "学生", "退休人员",
                                      "教师", "务工人员", "企业财务"]),
            "is_alone": RNG.choice([0, 1, 2]),
            "address": f"浙江省杭州市{RNG.choice(DISTRICTS)}"
                       f"{RNG.choice(['文一西路', '延安路', '江南大道'])}"
                       f"{RNG.randint(1, 999)}号",
            "loss_money": loss, "report_time": _dt(),
            "report_way": RNG.choice([1, 2, 3, 4]),
            "harm_level": RNG.choice([1, 1, 2, 2, 3]),
            "victim_desc": "对方以兼职刷单返利为由要求下载指定APP并垫付资金。",
            "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
        })
    return out


def _new_suspects(start: int, end: int, case_ids: list[int]) -> list[dict]:
    out = []
    ordered = sorted(case_ids)
    forced = {start + i: ordered[i] for i in range(min(len(ordered), end - start + 1))}
    for sid in range(start, end + 1):
        arrest = RNG.choice([0, 1, 1, 2, 3, 4])
        out.append({
            "suspect_id": sid, "case_id": forced.get(sid, RNG.choice(case_ids)),
            "name": _name(), "alias": RNG.choice(["阿强", "老K", "小飞", "财神", "阿龙", ""]),
            "id_card": _id_card() if RNG.random() < 0.7 else "",
            "phone": ",".join(_phone() for _ in range(RNG.randint(1, 3))),
            "gender": RNG.choice([1, 1, 1, 2]),
            "birth": datetime(RNG.randint(1970, 2004), RNG.randint(1, 12),
                              RNG.randint(1, 28)).date(),
            "native_place": RNG.choice(["福建省安溪县", "广东省茂名市", "河南省周口市",
                                        "湖南省娄底市", "广西宾阳县", "江西省余干县"]),
            "current_address": f"浙江省杭州市{RNG.choice(DISTRICTS)}出租房{RNG.randint(1, 30)}号",
            "suspect_role": RNG.choice(ROLES),
            # 画像维用：前科三态（2=未知 ≠ 0=无）
            "prior_record": RNG.choice([0, 0, 1, 2, 2]),
            "arrest_status": arrest,
            "arrest_time": _dt() if arrest else None,
            "involve_money": _d(RNG.uniform(10000, 2000000)),
            "remark": "作案时使用多张他人银行卡收款。",
            "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
        })
    return out


def _new_accounts(start: int, end: int, case_ids: list[int],
                  suspect_by_case: dict[int, list[int]],
                  all_suspects: list[int]) -> list[dict]:
    out = []
    for aid in range(start, end + 1):
        atype = RNG.choice(ACCOUNT_TYPES)
        freeze = RNG.choice(FREEZE)
        cid = RNG.choice(case_ids)
        # 🔴 线上库 `case_account.suspect_id` 是 NOT NULL：案件没有嫌疑人时兜底挂一个人
        pool = suspect_by_case.get(cid) or all_suspects
        out.append({
            "account_id": aid, "case_id": cid,
            "suspect_id": RNG.choice(pool) if pool else 1,
            "account_type": atype, "account_no": _card_no(),
            "account_name": _name(),
            "bank_name": RNG.choice(BANKS) if atype == 1 else RNG.choice(PAY),
            "register_phone": _phone(),
            "freeze_status": freeze,
            "freeze_time": _dt() if freeze else None,
            "total_in_flow": _d(RNG.uniform(0, 3000000)),
            "total_out_flow": _d(RNG.uniform(0, 3000000)),
            "risk_level": RNG.choice(RISK),
            "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
        })
    return out


def _rows_case_children(case_ids: list[int], suspect_by_case: dict[int, list[int]],
                        account_by_case: dict[int, list[dict]],
                        victim_by_case: dict[int, list[int]]) -> dict[str, list[dict]]:
    evidence, calls, cards, freezes, reports, rels, devices, chains = [], [], [], [], [], [], [], []
    for _ in range(N_EVIDENCE):
        cid = RNG.choice(case_ids)
        evidence.append({
            "case_id": cid, "evidence_type": RNG.choice(EVIDENCE_TYPES),
            "evidence_name": RNG.choice(["转账截图", "聊天记录导出", "通话录音", "涉诈网页截图",
                                         "监控视频", "电子数据勘验报告", "询问笔录"]),
            "file_path": f"/evidence/{cid}/{RNG.randint(1000, 9999)}.pdf",
            "file_hash": "%064x" % RNG.getrandbits(256),
            "collect_time": _dt(), "collector": _name(),
            "verify_status": RNG.choice([0, 1, 1, 2]),
            "remark": "", "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
        })
    for _ in range(N_CALL):
        cid = RNG.choice(case_ids)
        sus = suspect_by_case.get(cid) or []
        calls.append({
            "case_id": cid, "suspect_id": RNG.choice(sus) if sus and RNG.random() < 0.8 else None,
            "caller_phone": _phone(), "callee_phone": _phone(),
            "call_time": _dt(), "duration_sec": RNG.choice([0, 12, 35, 68, 120, 240, 600]),
            "call_type": RNG.choice(CALL_TYPES),
            "tower_location": RNG.choice(DISTRICTS),
            "is_key_call": 1 if RNG.random() < 0.12 else 0,
            "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
        })
    accts = [a for a in (x for lst in account_by_case.values() for x in lst)]
    RNG.shuffle(accts)
    for acc in accts[:N_CARD]:
        cards.append({
            "account_id": acc["account_id"], "case_id": acc["case_id"],
            "suspect_id": acc.get("suspect_id"), "card_no": acc["account_no"],
            "bank_name": acc["bank_name"],
            "open_branch": f"{acc['bank_name']}{RNG.choice(DISTRICTS)}支行",
            "open_time": _dt(), "card_status": {0: 0, 1: 1, 2: 2}.get(acc["freeze_status"], 0),
            "credit_limit": _d(RNG.uniform(5000, 500000)),
            "is_first_card": 1 if RNG.random() < 0.3 else 0,
            "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
        })
    frozen = [a for a in accts if a["freeze_status"] in (1, 2)]
    for acc in frozen[:N_FREEZE]:
        status = RNG.choice([0, 0, 1, 1, 2])
        fz = acc.get("freeze_time") or _dt()
        freezes.append({
            "case_id": acc["case_id"], "account_id": acc["account_id"],
            "freeze_amount": _d(RNG.uniform(0, float(acc["total_in_flow"] or 0) + 1)),
            "freeze_time": fz,
            "unfreeze_time": fz + timedelta(days=RNG.randint(30, 180)) if status == 1 else None,
            "freeze_status": status,
            "freeze_authority": RNG.choice(UNITS),
            "freeze_doc_no": f"浙公冻字〔2026〕{RNG.randint(1, 9999)}号",
            "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
        })
    vids = [(vid, cid) for cid, lst in victim_by_case.items() for vid in lst]
    for vid, cid in vids[:N_REPORT]:
        reports.append({
            "case_id": cid, "victim_id": vid, "report_time": _dt(),
            "report_way": RNG.choice([1, 2, 3, 4]),
            "report_content": "称在网上被诱导转账，发现被骗后到派出所报案。",
            "police_unit": RNG.choice(UNITS),
            "accept_status": RNG.choice([0, 1, 1, 2]),
            "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
        })
    rel_cases = [cid for cid, sus in suspect_by_case.items() if len(sus) >= 2]
    for _ in range(N_RELATION):
        if not rel_cases:
            break
        cid = RNG.choice(rel_cases)
        a, b = RNG.sample(suspect_by_case[cid], 2)
        rels.append({
            "case_id": cid, "suspect_a_id": a, "suspect_b_id": b,
            "relation_type": RNG.choice(REL_TYPES),
            "confidence": _d(RNG.uniform(0.3, 0.99)),
            "source": RNG.choice(["笔录供述", "话单分析", "资金往来", "同住登记"]),
            "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
        })
    for _ in range(N_DEVICE):
        cid = RNG.choice(case_ids)
        sus = suspect_by_case.get(cid) or []
        first = _dt()
        devices.append({
            "case_id": cid, "suspect_id": RNG.choice(sus) if sus else None,
            "device_type": RNG.choice(DEVICE_TYPES),
            "imei": "86" + "".join(str(RNG.randint(0, 9)) for _ in range(13)),
            "mac_addr": ":".join("%02x" % RNG.randint(0, 255) for _ in range(6)),
            "brand_model": RNG.choice(["iPhone 13", "Redmi Note 12", "华为 P50",
                                       "GoIP-16口", "Oppo A58"]),
            "first_seen": first, "last_seen": first + timedelta(days=RNG.randint(0, 90)),
            "is_control": 1 if RNG.random() < 0.2 else 0,
            "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
        })
    chain_cases = [cid for cid, accs in account_by_case.items() if len(accs) >= 2]
    for _ in range(N_CHAIN):
        if not chain_cases:
            break
        cid = RNG.choice(chain_cases)
        a, b = RNG.sample(account_by_case[cid], 2)
        chains.append({
            "case_id": cid, "from_account": a["account_no"], "to_account": b["account_no"],
            "from_account_id": a["account_id"], "to_account_id": b["account_id"],
            "transfer_money": _d(RNG.uniform(100, 200000)), "transfer_time": _dt(),
            "chain_level": RNG.choice([1, 1, 2, 2, 3, 4]),
            "channel": RNG.choice(["银行", "银行", "微信", "支付宝", "USDT"]),
            "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
        })
    return {
        "case_evidence": evidence, "case_call_record": calls, "case_bank_card": cards,
        "case_freeze_record": freezes, "case_report": reports,
        "case_suspect_relation": rels, "case_device": devices,
        "case_transfer_chain": chains,
    }


#: 案名关键词 → 类型码（顺序即优先级）。
#: 🔴 先查字典全名（`type_name in name`），再按这里的顺序兜底：否则「股票群带单杀猪盘」会被
#: 「交友」抢成类型 6、而它其实是投资理财型，「虚拟货币跑分洗钱」也会被「投资」抢成类型 3。
_TYPE_KEYWORDS: list[tuple[int, tuple[str, ...]]] = [
    (4, ("公检法", "纪检", "税务", "海关", "出入境", "经侦", "反诈中心", "国安")),
    (9, ("裸聊", "敲诈")),
    (8, ("赌博", "跑分", "卡农", "GOIP", "引流", "洗钱", "棋牌", "百家乐", "扑克",
         "麻将", "彩票")),
    (1, ("刷单", "点赞", "兼职")),
    (2, ("客服", "理赔", "退货")),
    (10, ("二手", "私下交易")),
    (7, ("购物", "游戏")),
    (5, ("贷款", "经营贷", "消费贷", "网贷", "解冻", "信贷")),
    # 「杀猪盘」的定义性机制是**先交友后投资** ⇒ 归 6，⛔ 别被后面的「投资」抢走
    (6, ("杀猪盘", "交友")),
    (3, ("投资", "理财", "配资", "原油", "贵金属", "黄金", "外汇", "股票",
         "虚拟币", "虚拟货币", "期货")),
    (10, ("交易",)),
]


def _type_code_for_name(name: str) -> int | None:
    """从案名反推类型码（用于修**历史行**：老数据里 case_type 与案名各自随机、对不上）。"""
    n = name or ""
    for code, (tname, _group, _desc) in CASE_TYPE_NAMES.items():
        if tname in n:
            return code
    for code, words in _TYPE_KEYWORDS:
        if any(w in n for w in words):
            return code
    return None


def _normalize_case_types(conn) -> dict[str, int]:
    """把 `case_type` 钉成案名对应的类型，形成「可读类别 ↔ 整数码」一一对应。

    - `case_id <= 100`：**老演示行**案名与摘要都是精心写的 ⇒ 只改 `case_type`，⛔ 不动案名。
    - `case_id > 100`：本脚本生成，案名来自旧名称池 ⇒ 一并改成字典名 + 字典说明。
    幂等（同样输入永远得到同样结果），无需 seed_meta 记账。
    """
    from sqlalchemy import text

    fixed = renamed = 0
    for cid, name, cur, summary in conn.execute(text(
            "SELECT case_id, case_name, case_type, CASE WHEN case_summary IS NULL THEN '' "
            "ELSE case_summary END FROM case_info WHERE delete_mark=0")).all():
        cid, cur = int(cid), int(cur or 0)
        code = _type_code_for_name(name)
        if code is None:
            continue
        if cid > 100:
            tname, _g, tdesc = CASE_TYPE_NAMES[code]
            new_name, new_sum = tname + "案", tdesc + "；受害人多次转账后对方失联。"
            if cur == code and name == new_name and summary == new_sum:
                continue          # 已归一，别再白写 900 行
            conn.execute(text(
                "UPDATE case_info SET case_type=:t, case_name=:n, case_summary=:s "
                "WHERE case_id=:c"),
                {"t": code, "n": new_name, "s": new_sum, "c": cid})
            renamed += 1
        elif cur != code:
            conn.execute(text("UPDATE case_info SET case_type=:t WHERE case_id=:c"),
                         {"t": code, "c": cid})
            fixed += 1
    return {"type_fixed": fixed, "renamed": renamed}


def _case_type_rows() -> list[dict]:
    now = datetime.now()
    return [{"type_code": code, "type_name": name, "type_group": group,
             "description": desc, "create_at": now, "update_at": now, "delete_mark": 0}
            for code, (name, group, desc) in CASE_TYPE_NAMES.items()]


def _split_phones(raw) -> list[str]:
    """`case_suspect.phone` 是**逗号拼接多值**（1~3 个），图索引按号码匹配前必须拆开。"""
    return [p.strip() for p in str(raw or "").replace(" ", "").split(",") if p.strip()]


def _augment_links(conn) -> dict[str, int]:
    """增量补「人 — 号码」链路：嫌疑人号码 ↔ 受害人号码、同案嫌疑人互打。

    🔴 为什么必须补：原先 3 万条通话的号码是**独立随机池**，与 `case_suspect.phone` /
    `case_victim.phone` 几乎零交集（实测 30000 条里只有 1 条沾嫌疑人号码）⇒ 图索引做
    「这个号关联了谁」时通话这条边永远是空的。本函数**只在原有数据上追加**，⛔ 不改不删旧行。

    幂等：`seed_meta` 里有批次键就跳过（重复执行不会重复插入）。
    """
    from sqlalchemy import text

    KEY = "augment_links_v1"
    if conn.execute(text("SELECT 1 FROM seed_meta WHERE k=:k"), {"k": KEY}).scalar():
        return {}

    suspects_by_case: dict[int, list[tuple[int, list[str]]]] = {}
    for sid, cid, ph in conn.execute(text(
            "SELECT suspect_id, case_id, phone FROM case_suspect "
            "WHERE delete_mark=0 AND phone<>''")):
        suspects_by_case.setdefault(int(cid), []).append((int(sid), _split_phones(ph)))
    victims_by_case: dict[int, list[tuple[int, str]]] = {}
    for vid, cid, ph in conn.execute(text(
            "SELECT victim_id, case_id, phone FROM case_victim "
            "WHERE delete_mark=0 AND phone<>''")):
        victims_by_case.setdefault(int(cid), []).append((int(vid), str(ph).strip()))
    cases = {int(cid): (happen, filed) for cid, happen, filed in conn.execute(text(
        "SELECT case_id, happen_time, file_time FROM case_info WHERE delete_mark=0"))}

    calls: list[dict] = []
    for cid, sus in suspects_by_case.items():
        pairs = [(sid, ph) for sid, phones in sus for ph in phones]
        if not pairs:
            continue
        _happen, filed = cases.get(cid, (None, None))
        base = filed or _happen or datetime.now()

        def _call(sid, caller, callee, days):
            return {
                "case_id": cid, "suspect_id": sid,
                "caller_phone": caller, "callee_phone": callee,
                "call_time": base - timedelta(days=RNG.randint(0, days),
                                              seconds=RNG.randint(0, 86399)),
                "duration_sec": RNG.choice([0, 12, 35, 68, 120, 240, 600]),
                "call_type": RNG.choice([1, 1, 1, 3]),   # 电诈以电话 + VoIP 为主
                "tower_location": RNG.choice(DISTRICTS),
                "is_key_call": 1 if RNG.random() < 0.15 else 0,
                "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
            }

        # ① 嫌疑人打给受害人（每个案件 1~2 个嫌疑人号码 × 最多 3 名受害人 × 1~2 通）
        vics = victims_by_case.get(cid) or []
        if vics:
            for sid, sph in pairs[:2]:
                for _vid, vph in vics[:3]:
                    if vph == sph:
                        continue
                    for _ in range(RNG.randint(1, 2)):
                        calls.append(_call(sid, sph, vph, 25))
        # ② 同案嫌疑人互打（团伙内部联络）
        if len(pairs) >= 2:
            (a_id, a_ph), (_b_id, b_ph) = RNG.sample(pairs, 2)
            for _ in range(RNG.randint(1, 2)):
                calls.append(_call(a_id, a_ph, b_ph, 40))

    if calls:
        _insert(conn, "case_call_record", calls)
    conn.execute(text("INSERT INTO seed_meta (k, v, update_at) VALUES (:k, :v, :t)"),
                 {"k": KEY, "v": f"新增通话 {len(calls)} 条", "t": datetime.now()})
    return {"calls": len(calls)}


def _augment_shared_accounts(conn) -> dict[str, int]:
    """增量补「串并案」：同一个 `account_no` 出现在**多起案件**里。

    原数据里账户号是全局随机、无复用 ⇒ 「这些案是不是一伙的」这类跨案关联永远为 0。
    做法：挑 25 个枢纽账户，各在另外 2 起案件里再出现一份（同一账户号/开户行/注册手机），
    账号主来自**目标案件自己的嫌疑人**。同样只追加、不改旧行。
    """
    from sqlalchemy import text

    KEY = "augment_shared_accounts_v1"
    if conn.execute(text("SELECT 1 FROM seed_meta WHERE k=:k"), {"k": KEY}).scalar():
        return {}

    hubs = conn.execute(text(
        "SELECT account_id, case_id, account_no, account_name, bank_name, register_phone, "
        "risk_level, account_type FROM case_account "
        "WHERE delete_mark=0 AND freeze_status=0 "
        "ORDER BY account_id LIMIT 600")).all()
    case_ids = [int(r[0]) for r in conn.execute(text(
        "SELECT case_id FROM case_info WHERE delete_mark=0"))]
    suspect_of_case = {int(cid): int(sid) for cid, sid in conn.execute(text(
        "SELECT case_id, MIN(suspect_id) FROM case_suspect "
        "WHERE delete_mark=0 GROUP BY case_id"))}
    max_aid = int(conn.execute(text(
        "SELECT COALESCE(MAX(account_id),0) FROM case_account")).scalar() or 0)

    rows: list[dict] = []
    for _aid, cid, no, name, bank, regph, risk, atype in RNG.sample(
            hubs, min(25, len(hubs))):
        others = [c for c in RNG.sample(case_ids, min(8, len(case_ids))) if int(c) != int(cid)][:2]
        for oc in others:
            max_aid += 1
            rows.append({
                "account_id": max_aid, "case_id": oc,
                "suspect_id": suspect_of_case.get(oc) or 1,
                "account_type": int(atype or 1), "account_no": no, "account_name": name,
                "bank_name": bank, "register_phone": regph,
                "freeze_status": 0, "freeze_time": None,
                "total_in_flow": _d(RNG.uniform(0, 3000000)),
                "total_out_flow": _d(RNG.uniform(0, 3000000)),
                "risk_level": risk,
                "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
            })
    if rows:
        _insert(conn, "case_account", rows)
    conn.execute(text("INSERT INTO seed_meta (k, v, update_at) VALUES (:k, :v, :t)"),
                 {"k": KEY, "v": f"新增跨案复用账户 {len(rows)} 行", "t": datetime.now()})
    return {"shared_accounts": len(rows)}


def _ensure_geo_columns(conn, dry_run: bool = False) -> list[str]:
    """`case_info` 补可空经纬度列（幂等；老库不可能自带，新库也可能没跑过本脚本）。"""
    from sqlalchemy import text

    have = {row[0] for row in conn.execute(text(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema=DATABASE() AND table_name='case_info'"))}
    added: list[str] = []
    for col in ("longitude", "latitude"):
        if col in have:
            continue
        if dry_run:
            print(f"[dry] ALTER case_info ADD COLUMN {col} DECIMAL(10,6) NULL")
        else:
            conn.execute(text(
                f"ALTER TABLE `case_info` ADD COLUMN `{col}` DECIMAL(10,6) NULL "
                "COMMENT '合成坐标（S7 演示用，⛔ 非真实地址）'"))
        added.append(col)
    return added


def _backfill_coords(conn) -> int:
    """给缺坐标的行按「区县中心 + 街道偏移 + id 抖动」补坐标；已有一律不覆写。"""
    from sqlalchemy import text

    rows = conn.execute(text(
        "SELECT case_id, crime_address FROM case_info "
        "WHERE longitude IS NULL OR latitude IS NULL")).all()
    params = []
    for cid, address in rows:
        address = str(address or "")
        latitude, longitude = coords_for(int(cid), district_of(address), street_of(address))
        params.append({"cid": int(cid), "lon": Decimal(str(longitude)),
                       "lat": Decimal(str(latitude))})
    if params:
        conn.execute(text(
            "UPDATE case_info SET longitude=:lon, latitude=:lat WHERE case_id=:cid"), params)
    return len(params)


#: 场所类型（通用口径）。电诈多为网络/电话；线下接触型（盗窃/打架/抢劫）由领域包另加码。
SCENE_TYPES: dict[int, str] = {
    1: "网络", 2: "电话/电信", 3: "线下见面", 4: "其他",
}


def _scene_type_rows() -> list[dict]:
    base = datetime(2026, 1, 1)
    return [{"type_code": code, "type_name": name, "domain": "通用",
             "description": "", "create_at": base, "update_at": base,
             "delete_mark": 0} for code, name in SCENE_TYPES.items()]


#: 画像 / 场所字段（业务库本来就该有，演示库原先没有）。
#: 🔴 三态默认值必须是「未知」而不是「否」：`is_alone=2` / `prior_record=2`。
_PROFILE_COLUMNS = (
    ("case_info", "scene_type", "TINYINT NULL COMMENT '场所类型：见 scene_type_dict'"),
    ("case_victim", "occupation",
     "VARCHAR(32) NOT NULL DEFAULT '' COMMENT '受害人职业/身份（画像用）'"),
    ("case_victim", "is_alone",
     "TINYINT NOT NULL DEFAULT 2 COMMENT '是否独居：0否 1是 2未知（未知≠否）'"),
    ("case_suspect", "prior_record",
     "TINYINT NOT NULL DEFAULT 2 COMMENT '前科：0无 1有 2未知（未知≠无）'"),
    # 🆕 v7 人员槽（合成演示值；真实客户库有这些列才会被相似度消费）
    ("case_suspect", "occupation",
     "VARCHAR(32) NOT NULL DEFAULT '' COMMENT '嫌疑人职业（v7 人员特征）'"),
    ("case_suspect", "industry",
     "VARCHAR(32) NOT NULL DEFAULT '' COMMENT '嫌疑人所处行业（v7 人员特征）'"),
    ("case_suspect", "work_status",
     "VARCHAR(32) NOT NULL DEFAULT '' COMMENT '嫌疑人工作状态（v7 人员特征）'"),
    ("case_suspect", "family_status",
     "VARCHAR(32) NOT NULL DEFAULT '' COMMENT '嫌疑人家庭状态（v7 人员特征）'"),
)

#: 演示用合成值。🔴 只验证管道，⛔ 拿它当真实案件标定。
_SUSPECT_PROFILE_CHOICES = {
    "occupation": ("无业", "务工", "公司职员", "个体经营", "学生", "退休人员", "其他"),
    "industry": ("电信网络", "金融", "居民服务", "制造", "建筑", "农业", "无固定行业"),
    "work_status": ("在职", "灵活就业", "无业", "学生", "退休", "未知"),
    "family_status": ("未婚", "已婚无子女", "已婚有子女", "离异", "丧偶", "未知"),
}


def _ensure_profile_columns(conn, dry_run: bool = False) -> list[str]:
    """补画像/场所列（幂等；老库必然没有）。"""
    from sqlalchemy import text

    have: dict[str, set[str]] = {}
    for table in ("case_info", "case_victim", "case_suspect"):
        have[table] = {row[0] for row in conn.execute(text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema=DATABASE() AND table_name=:t"), {"t": table})}
    added: list[str] = []
    for table, col, spec in _PROFILE_COLUMNS:
        if col in have[table]:
            continue
        if dry_run:
            print(f"[dry] ALTER {table} ADD COLUMN {col}")
        else:
            conn.execute(text(f"ALTER TABLE `{table}` ADD COLUMN `{col}` {spec}"))
        added.append(f"{table}.{col}")
    return added


def _backfill_scene_types(conn) -> int:
    """存量案件补场所类型：2/4（冒充客服/公检法）走电话，其余网络。幂等（只填 NULL）。"""
    from sqlalchemy import text

    res = conn.execute(text(
        "UPDATE case_info SET scene_type = CASE WHEN case_type IN (2, 4) THEN 2 ELSE 1 END "
        "WHERE scene_type IS NULL"))
    return int(res.rowcount or 0)


def _backfill_suspect_profiles(conn) -> int:
    """给嫌疑人补职业/行业/工作状态/家庭状态的**演示值**；幂等（只填空串）。

    🔴 按 `suspect_id` 确定性取值 ⇒ 重复执行结果一致；真实客户库不跑这段。
    """
    from sqlalchemy import text

    columns = tuple(_SUSPECT_PROFILE_CHOICES)
    rows = conn.execute(text(
        "SELECT suspect_id, occupation, industry, work_status, family_status "
        "FROM case_suspect")).all()
    filled = 0
    for row in rows:
        sid = int(row[0])
        current = dict(zip(columns, row[1:]))
        rng = random.Random(f"suspect-profile:{sid}")
        values = {
            col: rng.choice(_SUSPECT_PROFILE_CHOICES[col])
            for col in columns
            if not str(current.get(col) or "").strip()
        }
        if not values:
            continue
        sets = ", ".join(f"`{col}`=:{col}" for col in values)
        conn.execute(text(
            f"UPDATE case_suspect SET {sets} WHERE suspect_id=:sid"),
            {**values, "sid": sid})
        filled += 1
    return filled


#: 画像分组造数（2026-11-30）。🔴 **合成真值**：只用来验证画像维与装置，
#: ⛔ 当成真实案件的统计口径（真库必须重扫）。
_PROFILE_GROUPS = (
    {"key": "elderly_women", "label": "专挑 60+ 女性", "case_type": 4, "n": 8,
     "age": (62, 75), "gender": 2, "occupation": "退休人员", "is_alone": 1,
     "amount": (50000, 300000), "district": "西湖区", "street": "延安路"},
    {"key": "students", "label": "专挑 18~24 岁", "case_type": 1, "n": 8,
     "age": (18, 24), "gender": None, "occupation": "学生", "is_alone": 1,
     "amount": (1000, 20000), "district": "余杭区", "street": "文一西路"},
    {"key": "finance", "label": "专挑企业财务", "case_type": 2, "n": 8,
     "age": (30, 45), "gender": None, "occupation": "企业财务", "is_alone": 0,
     "amount": (100000, 500000), "district": "上城区", "street": "延安路"},
)

#: 组内统一叙述（让文本/手法维在同一组内确实相似，而不是靠标签）。
#: 🔴 必须 ≥100 字：`_backfill_narratives` 会把 <100 字的正文整段重写，
#: 否则**重跑脚本一次**组内叙事就散成各不相同的随机文本，画像组失去文本信号。
_NARRATIVE_TAIL = "接报后，民警已对相关转账记录、聊天记录予以固定，案件正在进一步侦办中。"
_GROUP_NARRATIVES = {
    "elderly_women": "受害人称接到自称公安局民警的电话，对方称其涉嫌洗钱，要求把存款转入所谓的“安全账户”配合调查。受害人分多次向对方提供的账户转账，事后发现被骗。" + _NARRATIVE_TAIL,
    "students": "受害人称在社交平台上看到兼职刷单广告，对方要求先垫付货款做任务，前几单返还小额佣金后，以大额任务需要连续完成才能提现为由，诱导其多次转账。" + _NARRATIVE_TAIL,
    "finance": "受害人称接到自称购物平台客服的电话，对方称其订单有质量问题可以办理退款理赔，引导其下载屏幕共享软件并操作企业网银，随后对公账户内资金被分批转走。" + _NARRATIVE_TAIL,
}

#: 画像硬负例：受害画像与「专挑 60+ 女性」完全相同，但**话术/手法各不相同**
#: （同案件类型、同辖区、同金额档，仍可比）。
#: 🔴 必须**八条互不相同**：文本是手法信号的载体，若八条同一段 ⇒ `text` 维恒 1.0，
#: 这组就不是硬负例，而是「专挑 60+ 女性」组的第二份拷贝（实测 28 对里 16 对过 eps）。
_NEGATIVE_ELDERLY_NARRATIVES = (
    # 1 黄金邮寄
    "受害人称收到自称检察院工作人员的短信，对方以案件核查为由，称其名下账户涉案需要资金清查，"
    "要求其到银行取出全部存款并购买黄金，再邮寄到对方指定的地址。"
    "受害人分两次购买黄金后寄出，此后对方电话停机，无法再取得联系，遂发现被骗。" + _NARRATIVE_TAIL,
    # 2 安全账户
    "受害人称接到自称公安民警的电话，对方称其身份证被人冒用注册银行卡，需要配合调查，"
    "要求其把所有存款转到公安机关的“安全账户”进行资金比对。受害人先后三次汇款后，对方失联。" + _NARRATIVE_TAIL,
    # 3 医保卡盗刷
    "受害人称接到自称医保中心工作人员的电话，对方称其医保卡在外地被大量购买药品，涉嫌骗保，"
    "要将电话转接给公安核实。随后一名“警官”要求其缴纳保证金以免被拘留，受害人转账后无法联系。" + _NARRATIVE_TAIL,
    # 4 共享屏幕
    "受害人称接到自称通信管理局的来电，对方称其手机号被用于发送诈骗短信，需要下载“安全防护”软件"
    "配合远程核查。受害人按指引安装软件并开启屏幕共享，对方随即操作其手机银行转走存款。" + _NARRATIVE_TAIL,
    # 5 包裹藏毒
    "受害人称接到自称快递公司客服的电话，对方称其包裹内查出违禁品已移交公安，随后一名“民警”"
    "通过电话要求其缴纳案件保证金以免被追究。受害人因害怕先后多次转账，事后对方不再接听。" + _NARRATIVE_TAIL,
    # 6 法院涉诉
    "受害人称接到自称法院工作人员的电话，对方称其因担保纠纷被起诉，需先行缴纳诉讼保证金，"
    "否则将冻结名下全部存款并上门执行。受害人按要求分两笔转账至对方提供的账户，之后被拉黑。" + _NARRATIVE_TAIL,
    # 7 账户冻结
    "受害人称接到自称反诈中心的电话，对方称其银行账户因涉诈资金流入已被冻结，需要缴纳解冻金"
    "并提供银行卡密码配合核查。受害人转账后账户并未解冻，再拨打对方电话已无法接通。" + _NARRATIVE_TAIL,
    # 8 通缉令
    "受害人称在社交软件上收到一名“警官”发来的通缉令截图，对方称其涉嫌洗钱已被立案，"
    "要求其瞒着家人单独到宾馆开房接受“远程讯问”，并把存款转到指定账户自证清白。受害人照做后对方失联。" + _NARRATIVE_TAIL,
)

#: 身份组：同一嫌疑人（姓名 + 证件号 + 出生）出现在 3 起案件；**电话各不相同**
#: ⇒ 用来验「只靠证件号也应能连案」。
_IDENTITY_GROUPS = (
    {"key": "same_id_1", "name": "王建国", "id_card": "33010619850001",
     "birth": date(1985, 3, 12), "district": "滨江区", "street": "江南大道"},
    {"key": "same_id_2", "name": "李海龙", "id_card": "33010619900002",
     "birth": date(1990, 7, 8), "district": "萧山区", "street": "江南大道"},
    {"key": "same_id_3", "name": "张伟", "id_card": "33010619930003",
     "birth": date(1993, 11, 21), "district": "临平区", "street": "文三路"},
)

#: 姓名撞车硬负例：姓名相同、证件号不同 ⇒ 重名不是同一个人，⛔ 连案。
_NAME_COLLISION = {
    "name": "陈强",
    "id_cards": ("33010619920011", "33010619940022", "33010619960033"),
    "district": "拱墅区", "street": "文三路",
}

#: `case_suspect.suspect_role` 的取值口径（与 `docs/case-similarity-model-layers.md` 一致）。
_ROLE_LABELS = {1: "组织者", 2: "引流", 3: "客服", 4: "卡农", 5: "车手", 6: "其他"}

#: 团伙结构组造数（actor 维，2026-11-30）。🔴 **合成真值**：只验证该维与装置。
#: 每组**角色集合 + 人数档固定**，但案件类型/叙事/辖区/时间/金额各不相同 ⇒
#: 其它维没有系统性信号，组内相似只可能来自 `actor`。
#: 叙事必须 ≥100 字：`_backfill_narratives` 会把 <100 字的正文整段重写。
_ACTOR_GROUPS = (
    {"key": "crew_full", "label": "完整链路团伙（组织者/引流/客服/卡农）",
     "roles": (1, 2, 3, 4), "cases": (
         (8, "受害人报案称，其被网络赌博平台的“代理”以高额返点为诱饵，先后在多个跑分平台注册账号并绑定银行卡，按对方指示将收到的资金拆分转入指定账户，累计转出三十余万元后平台关闭，承诺的佣金也未结算。" + _NARRATIVE_TAIL),
         (8, "受害人报案称，其在社交群内被人拉入一个百家乐赌博群，按“导师”发送的链接下载赌博软件并充值，前期小额提现成功，随后连续大额充值均被告知流水不足无法提现，共损失二十余万元。" + _NARRATIVE_TAIL),
         (1, "受害人报案称，其在短视频平台看到兼职刷单广告，添加对方后按指引在指定店铺下单垫付货款，前两单返还本金和佣金，之后对方以任务未完成、需要连单为由要求继续转账，累计垫付八万余元后被拉黑。" + _NARRATIVE_TAIL),
         (4, "受害人报案称，其接到自称公安机关的电话，对方称其名下银行卡涉嫌洗钱，要求其将存款转入“安全账户”接受资金审查，并通过聊天软件发送伪造的通缉令。受害人分五次转账共计四十余万元，事后发现被骗。" + _NARRATIVE_TAIL),
     )},
    {"key": "crew_small", "label": "引流客服双人组",
     "roles": (2, 3), "cases": (
         (2, "受害人报案称，其接到自称电商平台客服的电话，对方称其购买的商品存在质量问题可以三倍理赔，引导其下载屏幕共享软件并操作手机银行，随后账户内十二万元被分批转走。" + _NARRATIVE_TAIL),
         (5, "受害人报案称，其在网上看到无抵押低息贷款广告，添加客服后按对方要求缴纳包装费、解冻费和保证金，对方承诺放款后一并退还，受害人先后转账六万余元，贷款始终未到账。" + _NARRATIVE_TAIL),
         (9, "受害人报案称，其在交友软件上认识一名女子，对方诱导其下载某聊天软件并进行视频裸聊，随后以公开视频和通讯录相要挟，要求其多次转账“消灾”，受害人被迫转账五万余元。" + _NARRATIVE_TAIL),
         (10, "受害人报案称，其在二手交易平台看中一部手机，卖家要求添加微信私下交易并先付定金，受害人转账后对方又以海关扣货、需要缴纳保证金为由继续索要钱款，最终未收到货物并被拉黑。" + _NARRATIVE_TAIL),
     )},
    {"key": "crew_driver", "label": "车手+其他（同人数档·角色不相交）",
     "roles": (5, 6), "cases": (
         (3, "受害人报案称，其被拉入一个荐股群，群内“老师”每日讲解股票并推荐所谓内部理财平台，受害人小额投入后看到盈利，随后追加投入五十余万元，平台随即无法登录。" + _NARRATIVE_TAIL),
         (6, "受害人报案称，其通过婚恋网站认识一名自称海外工程师的男子，对方每日嘘寒问暖并称掌握博彩网站漏洞，诱导其充值下注，受害人先后投入三十余万元，提现时被要求缴税，最终对方失联。" + _NARRATIVE_TAIL),
         (7, "受害人报案称，其在游戏内看到低价出售稀有装备的广告，添加对方后通过扫码支付货款，对方以账号被冻结、需要解冻费为由继续索要钱款，受害人累计支付两万余元仍未收到装备。" + _NARRATIVE_TAIL),
         (1, "受害人报案称，其收到陌生短信称可在家做手工活赚佣金，添加后对方让其下载专用软件领取任务，任务实为向指定账户充值刷信誉，受害人完成多单后本金和佣金均无法提现，损失七万余元。" + _NARRATIVE_TAIL),
     )},
)


def _augment_profile_groups(conn) -> dict[str, int]:
    """增量造「画像组 / 身份组 / 硬负例」+ 真值 JSON（幂等：`seed_meta` 记过就跳过）。

    🔴 为什么不改既有行：存量案件的年龄/职业/证件号是随机生成的，改它们会**推翻已有
    演示结果与快照**。本函数只追加新案件，旧行一个字节都不动。

    真值落 `scripts/demo_case_profile_truth.json`，供离线评估与用例读取。
    """
    from sqlalchemy import text

    KEY = "augment_profile_v1"
    if conn.execute(text("SELECT 1 FROM seed_meta WHERE k=:k"), {"k": KEY}).scalar():
        return {}

    rng = random.Random("profile_v1")

    def local_name() -> str:
        return rng.choice(SURNAMES) + "".join(
            rng.choice(GIVEN) for _ in range(rng.choice((1, 2))))

    def local_id() -> str:
        return "3301%02d%s%04d" % (
            rng.randint(1, 13), rng.choice(["1985", "1990", "1993", "1997", "2000"]),
            rng.randint(1, 9999))

    def max_id(table: str, pk: str) -> int:
        return int(conn.execute(text(
            f"SELECT COALESCE(MAX(`{pk}`),0) FROM `{table}`")).scalar() or 0)

    cid = max_id("case_info", "case_id")
    vid = max_id("case_victim", "victim_id")
    sid = max_id("case_suspect", "suspect_id")

    cases: list[dict] = []
    victims: list[dict] = []
    suspects: list[dict] = []
    reports: list[dict] = []
    evidence: list[dict] = []
    truth: dict = {"version": "profile_v1", "generated_at": "2026-11-30",
                   "profile_groups": [], "identity_groups": [], "hard_negatives": {}}

    def add_case(*, ctype: int, district: str, street: str, tname: str, tdesc: str,
                 amount: float, narrative: str | None, victim_age: int,
                 victim_gender: int, occupation: str, is_alone: int,
                 suspect_list: list[dict]) -> int:
        nonlocal cid, vid, sid
        cid += 1
        happen = datetime(2026, 10, 15) + timedelta(
            days=rng.randint(0, 40), seconds=rng.randint(0, 86399))
        file_dt = happen + timedelta(days=rng.randint(0, 3))
        lat, lon = coords_for(cid, district, street)
        unit = f"{district}城东派出所"
        case_stub = {"case_type": ctype, "happen_time": happen,
                     "total_loss_money": _d(amount), "police_unit": unit,
                     "district": district, "street": street,
                     # 🆕 叙述多样性：带上受害人画像，用于年龄/职业/独居句
                     "victim_age": victim_age, "victim_gender": victim_gender,
                     "victim_occupation": occupation, "is_alone": is_alone}
        cases.append({
            "case_id": cid, "case_code": f"FA2026{cid:06d}",
            "case_name": tname + "案", "case_type": ctype,
            "scene_type": 2 if ctype in (2, 4) else 1,
            "case_level": rng.choice(CASE_LEVELS),
            "crime_address": f"浙江省杭州市{district}{street}{rng.randint(1, 999)}号",
            "longitude": lon, "latitude": lat,
            "happen_time": happen, "file_time": file_dt, "close_time": None,
            "case_status": 1, "police_unit": unit,
            "handler_police": "待分配", "handler_police_id": rng.randint(1, N_POLICE),
            "total_loss_money": _d(amount), "suspect_count": len(suspect_list),
            # 🔴 摘要用 `_normalize_case_types` 的规范形态（重跑时才不会被改成别的口径）；
            # 真正的叙事进 `case_report.report_content` / `case_victim.victim_desc`。
            "victim_count": 1, "case_summary": tdesc + "；受害人多次转账后对方失联。",
            "create_at": file_dt, "update_at": file_dt, "delete_mark": 0,
        })
        vid += 1
        victim_name = local_name()
        victims.append({
            "victim_id": vid, "case_id": cid, "name": victim_name,
            "id_card": local_id(), "phone": _phone(),
            "age": victim_age, "gender": victim_gender,
            "occupation": occupation, "is_alone": is_alone,
            "address": f"浙江省杭州市{district}{street}{rng.randint(1, 999)}号",
            "loss_money": _d(amount), "report_time": file_dt,
            "report_way": rng.choice([1, 2, 3, 4]), "harm_level": 2,
            "victim_desc": narrative or case_narrative(
                case_stub, case_id=cid, victim=victim_name, salt="victim"),
            "create_at": file_dt, "update_at": file_dt, "delete_mark": 0,
        })
        for s in suspect_list:
            sid += 1
            suspects.append({
                "suspect_id": sid, "case_id": cid, "name": s["name"], "alias": "",
                "id_card": s["id_card"], "phone": _phone(),
                "gender": s.get("gender", 1), "birth": s["birth"],
                "native_place": s.get("native_place", "福建省安溪县"),
                "current_address": f"浙江省杭州市{district}出租房{rng.randint(1, 30)}号",
                "suspect_role": s.get("role", rng.choice(ROLES)),
                "prior_record": s.get("prior_record", rng.choice([0, 0, 1, 2, 2])),
                "arrest_status": 1, "arrest_time": file_dt + timedelta(days=30),
                "involve_money": _d(amount * 3), "remark": "",
                "create_at": file_dt, "update_at": file_dt, "delete_mark": 0,
            })
        reports.append({
            "case_id": cid, "victim_id": vid, "report_time": file_dt,
            "report_way": 1,
            "report_content": narrative or case_narrative(
                case_stub, case_id=cid, victim=victim_name, salt="report"),
            "police_unit": unit, "accept_status": 1,
            "create_at": file_dt, "update_at": file_dt, "delete_mark": 0,
        })
        for _ in range(3):
            evidence.append({
                "case_id": cid, "evidence_type": rng.choice(EVIDENCE_TYPES),
                "evidence_name": rng.choice(["转账截图", "聊天记录导出", "通话录音",
                                             "涉诈网页截图", "电子数据勘验报告", "询问笔录"]),
                "file_path": f"/evidence/{cid}/{rng.randint(1000, 9999)}.pdf",
                "file_hash": "%064x" % rng.getrandbits(256),
                "collect_time": file_dt, "collector": local_name(),
                "verify_status": 1, "remark": "",
                "create_at": file_dt, "update_at": file_dt, "delete_mark": 0,
            })
        return cid

    for g in _PROFILE_GROUPS:
        tname, _tgroup, tdesc = CASE_TYPE_NAMES[g["case_type"]]
        ids = [add_case(
            ctype=g["case_type"], district=g["district"], street=g["street"],
            tname=tname, tdesc=tdesc, amount=rng.uniform(*g["amount"]),
            narrative=_GROUP_NARRATIVES[g["key"]],
            victim_age=rng.randint(*g["age"]),
            victim_gender=g["gender"] or rng.choice([1, 2]),
            occupation=g["occupation"], is_alone=g["is_alone"],
            suspect_list=[{"name": local_name(), "id_card": local_id(),
                           "birth": date(rng.randint(1975, 2000), rng.randint(1, 12),
                                         rng.randint(1, 28))}],
        ) for _ in range(g["n"])]
        truth["profile_groups"].append(
            {"id": g["key"], "label": g["label"], "case_ids": ids,
             # 组内共有的画像特征（验证时按它判「画像相同」）
             "profile": {"age": list(g["age"]), "gender": g["gender"],
                         "occupation": g["occupation"], "is_alone": g["is_alone"]}})

    tname, _tgroup, tdesc = CASE_TYPE_NAMES[4]
    neg_ids = [add_case(
        ctype=4, district="西湖区", street="延安路", tname=tname, tdesc=tdesc,
        amount=rng.uniform(50000, 300000), narrative=narr,
        victim_age=rng.randint(62, 75), victim_gender=2,
        occupation="退休人员", is_alone=1,
        suspect_list=[{"name": local_name(), "id_card": local_id(),
                       "birth": date(rng.randint(1975, 2000), rng.randint(1, 12),
                                     rng.randint(1, 28))}],
    ) for narr in _NEGATIVE_ELDERLY_NARRATIVES]
    truth["hard_negatives"]["same_profile_diff_method"] = {
        "case_ids": neg_ids,
        "note": "受害画像与「专挑 60+ 女性」相同，但八条话术/手法互不相同；"
                "验画像维单独不能并簇（同类型同辖区同金额档 ⇒ 前四维之外只剩画像）",
    }

    for g in _IDENTITY_GROUPS:
        tname, _tgroup, tdesc = CASE_TYPE_NAMES[5]
        ids = [add_case(
            ctype=5, district=g["district"], street=g["street"], tname=tname,
            tdesc=tdesc, amount=rng.uniform(10000, 200000), narrative=None,
            victim_age=rng.randint(25, 55), victim_gender=rng.choice([1, 2]),
            occupation=rng.choice(["公司职员", "个体经营者"]),
            is_alone=rng.choice([0, 1]),
            suspect_list=[{"name": g["name"], "id_card": g["id_card"],
                           "birth": g["birth"], "gender": 1,
                           "native_place": "福建省安溪县"}],
        ) for _ in range(3)]
        truth["identity_groups"].append(
            {"id": g["key"], "case_ids": ids,
             "shared": {"name": g["name"], "id_card": g["id_card"]}})

    tname, _tgroup, tdesc = CASE_TYPE_NAMES[5]
    nc_ids = [add_case(
        ctype=5, district=_NAME_COLLISION["district"],
        street=_NAME_COLLISION["street"], tname=tname, tdesc=tdesc,
        amount=rng.uniform(10000, 200000), narrative=None,
        victim_age=rng.randint(25, 55), victim_gender=rng.choice([1, 2]),
        occupation="公司职员", is_alone=0,
        suspect_list=[{"name": _NAME_COLLISION["name"], "id_card": idc,
                       "birth": date(rng.randint(1975, 2000), rng.randint(1, 12),
                                     rng.randint(1, 28))}],
    ) for idc in _NAME_COLLISION["id_cards"]]
    truth["hard_negatives"]["same_name_diff_idcard"] = {
        "case_ids": nc_ids,
        "note": "姓名相同但证件号不同；验姓名不连案（重名不是身份）",
    }

    _insert(conn, "case_info", cases)
    _insert(conn, "case_victim", victims)
    _insert(conn, "case_suspect", suspects)
    _insert(conn, "case_report", reports)
    _insert(conn, "case_evidence", evidence)

    truth_path = Path(__file__).resolve().parent / "demo_case_profile_truth.json"
    truth_path.write_text(json.dumps(truth, ensure_ascii=False, indent=2) + "\n",
                          encoding="utf-8")
    summary = f"案件 {len(cases)} / 受害人 {len(victims)} / 嫌疑人 {len(suspects)}"
    conn.execute(text("INSERT INTO seed_meta (k, v, update_at) VALUES (:k, :v, :t)"),
                 {"k": KEY, "v": summary, "t": datetime.now()})
    return {"cases": len(cases), "victims": len(victims), "suspects": len(suspects),
            "reports": len(reports), "evidence": len(evidence), "truth": str(truth_path)}


def _augment_actor_groups(conn) -> dict[str, int]:
    """增量造「团伙结构组」+ 真值（幂等：`seed_meta` 记过就跳过）。

    只追加新案件，旧行一个字节都不动。真值写进与画像组**同一个**文件
    （`scripts/demo_case_profile_truth.json` 的 `actor_groups`），不改其余键。
    """
    from sqlalchemy import text

    KEY = "augment_actor_v1"
    if conn.execute(text("SELECT 1 FROM seed_meta WHERE k=:k"), {"k": KEY}).scalar():
        return {}

    rng = random.Random("actor_v1")

    def local_name() -> str:
        return rng.choice(SURNAMES) + "".join(
            rng.choice(GIVEN) for _ in range(rng.choice((1, 2))))

    def local_id() -> str:
        return "3301%02d%s%04d" % (
            rng.randint(1, 13), rng.choice(["1985", "1990", "1993", "1997", "2000"]),
            rng.randint(1, 9999))

    def max_id(table: str, pk: str) -> int:
        return int(conn.execute(text(
            f"SELECT COALESCE(MAX(`{pk}`),0) FROM `{table}`")).scalar() or 0)

    cid = max_id("case_info", "case_id")
    vid = max_id("case_victim", "victim_id")
    sid = max_id("case_suspect", "suspect_id")

    cases: list[dict] = []
    victims: list[dict] = []
    suspects: list[dict] = []
    reports: list[dict] = []
    evidence: list[dict] = []
    truth_groups: list[dict] = []
    district_cycle = (("西湖区", "文三路"), ("上城区", "解放路"),
                      ("拱墅区", "莫干山路"), ("滨江区", "江南大道"))
    seq = 0
    for g in _ACTOR_GROUPS:
        ids: list[int] = []
        for idx, (ctype, narrative) in enumerate(g["cases"]):
            # 🔴 短叙事会被 `_backfill_narratives` 重写 ⇒ 重跑一次组内叙事就散掉。
            if len(narrative) < 100:
                raise ValueError(
                    f"团伙组 {g['key']} 第 {idx + 1} 条叙事不足 100 字")
            cid += 1
            seq += 1
            ids.append(cid)
            district, street = district_cycle[(seq - 1) % len(district_cycle)]
            happen = datetime(2026, 7, 1) + timedelta(
                days=(seq - 1) * 9 + rng.randint(0, 3))
            file_dt = happen + timedelta(days=rng.randint(0, 3))
            lat, lon = coords_for(cid, district, street)
            unit = f"{district}城东派出所"
            tname, _tgroup, tdesc = CASE_TYPE_NAMES[ctype]
            amount = rng.uniform(20000, 300000)
            victim_name = local_name()
            cases.append({
                "case_id": cid, "case_code": f"FA2026{cid:06d}",
                "case_name": tname + "案", "case_type": ctype,
                "scene_type": 2 if ctype in (2, 4) else 1,
                "case_level": rng.choice(CASE_LEVELS),
                "crime_address": f"浙江省杭州市{district}{street}{rng.randint(1, 999)}号",
                "longitude": lon, "latitude": lat,
                "happen_time": happen, "file_time": file_dt, "close_time": None,
                "case_status": 1, "police_unit": unit,
                "handler_police": "待分配", "handler_police_id": rng.randint(1, N_POLICE),
                "total_loss_money": _d(amount), "suspect_count": len(g["roles"]),
                "victim_count": 1, "case_summary": tdesc + "；受害人多次转账后对方失联。",
                "create_at": file_dt, "update_at": file_dt, "delete_mark": 0,
            })
            vid += 1
            victims.append({
                "victim_id": vid, "case_id": cid, "name": victim_name,
                "id_card": local_id(), "phone": _phone(),
                "age": rng.randint(25, 55), "gender": 1 if seq % 2 else 2,
                "occupation": "公司职员", "is_alone": 0,
                "address": f"浙江省杭州市{district}{street}{rng.randint(1, 999)}号",
                "loss_money": _d(amount), "report_time": file_dt,
                "report_way": rng.choice([1, 2, 3, 4]), "harm_level": 2,
                "victim_desc": narrative,
                "create_at": file_dt, "update_at": file_dt, "delete_mark": 0,
            })
            for role in g["roles"]:
                sid += 1
                suspects.append({
                    "suspect_id": sid, "case_id": cid, "name": local_name(), "alias": "",
                    "id_card": local_id(), "phone": _phone(),
                    "gender": rng.choice([1, 1, 2]),
                    "birth": date(rng.randint(1975, 2000), rng.randint(1, 12),
                                  rng.randint(1, 28)),
                    "native_place": rng.choice(["福建省安溪县", "广东省茂名市",
                                                "广西壮族自治区宾阳县"]),
                    "current_address": f"浙江省杭州市{district}出租房{rng.randint(1, 30)}号",
                    "suspect_role": role,
                    "prior_record": rng.choice([0, 0, 1, 2, 2]),
                    "arrest_status": 1, "arrest_time": file_dt + timedelta(days=30),
                    "involve_money": _d(amount * 3), "remark": "",
                    "create_at": file_dt, "update_at": file_dt, "delete_mark": 0,
                })
            reports.append({
                "case_id": cid, "victim_id": vid, "report_time": file_dt,
                "report_way": 1, "report_content": narrative, "police_unit": unit,
                "accept_status": 1,
                "create_at": file_dt, "update_at": file_dt, "delete_mark": 0,
            })
            for _ in range(3):
                evidence.append({
                    "case_id": cid, "evidence_type": rng.choice(EVIDENCE_TYPES),
                    "evidence_name": rng.choice(["转账截图", "聊天记录导出", "通话录音",
                                                 "涉诈网页截图", "电子数据勘验报告", "询问笔录"]),
                    "file_path": f"/evidence/{cid}/{rng.randint(1000, 9999)}.pdf",
                    "file_hash": "%064x" % rng.getrandbits(256),
                    "collect_time": file_dt, "collector": local_name(),
                    "verify_status": 1, "remark": "",
                    "create_at": file_dt, "update_at": file_dt, "delete_mark": 0,
                })
        truth_groups.append({
            "id": g["key"], "label": g["label"], "case_ids": ids,
            "roles": list(g["roles"]),
            "role_labels": [_ROLE_LABELS[r] for r in g["roles"]],
            "suspect_count": len(g["roles"]),
        })

    _insert(conn, "case_info", cases)
    _insert(conn, "case_victim", victims)
    _insert(conn, "case_suspect", suspects)
    _insert(conn, "case_report", reports)
    _insert(conn, "case_evidence", evidence)

    truth_path = Path(__file__).resolve().parent / "demo_case_profile_truth.json"
    truth = (json.loads(truth_path.read_text(encoding="utf-8"))
             if truth_path.exists() else {})
    truth.setdefault("version", "profile_v1")
    truth["actor_groups"] = truth_groups
    truth["actor_generated_at"] = "2026-11-30"
    truth_path.write_text(json.dumps(truth, ensure_ascii=False, indent=2) + "\n",
                          encoding="utf-8")
    summary = f"案件 {len(cases)} / 受害人 {len(victims)} / 嫌疑人 {len(suspects)}"
    conn.execute(text("INSERT INTO seed_meta (k, v, update_at) VALUES (:k, :v, :t)"),
                 {"k": KEY, "v": summary, "t": datetime.now()})
    return {"cases": len(cases), "victims": len(victims), "suspects": len(suspects),
            "reports": len(reports), "evidence": len(evidence), "truth": str(truth_path)}


#: 相似度种子（`seed_demo_similarity_cases.py`）的案件 id 段。
#: 🔴 这批叙述承载**场景差异**（刷单 vs 点赞、电话 vs 短信…），由那边维护；
#: `_backfill_narratives` ⛔ 覆盖 —— 即使当前 <100 字也不许重写，否则正样本与
#: 硬负例会被同一套 `case_narrative` 模板抹平（实测 P 0.725 → 0.286）。
SIMILARITY_SEED_RANGE = (950100, 950157)


def _is_similarity_seed_case(case_id) -> bool:
    try:
        cid = int(case_id)
    except (TypeError, ValueError):
        return False
    return SIMILARITY_SEED_RANGE[0] <= cid <= SIMILARITY_SEED_RANGE[1]


def _backfill_narratives(conn, *, rewrite: bool = False) -> dict[str, int]:
    """把 100 字以下的报案正文 / 受害人描述补成 100~300 字警情叙述。

    幂等：默认只改 `CHAR_LENGTH(...) < 100` 的行，且生成文本由案件 id 派生 ⇒
    第二遍不会再命中（`case_narrative` 输出必然 ≥100 字），内容也逐字节一致。
    改了模板要重生成全部叙述时用 `--rewrite-narratives`（仍跳过相似度种子段）。
    老演示行（`case_id <= 100`）的长文本原样保留。
    🔴 相似度种子段（`SIMILARITY_SEED_RANGE`）**整段跳过**：那批叙述是场景差异的
    载体，补成通用模板会把正/硬负例抹平。
    """
    from sqlalchemy import text

    cases: dict[int, dict] = {}
    for cid, ctype, happen, loss, unit, address in conn.execute(text(
            "SELECT case_id, case_type, happen_time, total_loss_money, police_unit, "
            "crime_address FROM case_info WHERE delete_mark=0")).all():
        addr = str(address or "")
        cases[int(cid)] = {
            "case_type": int(ctype or 1), "happen_time": happen,
            "total_loss_money": loss, "police_unit": str(unit or ""),
            "crime_address": addr, "district": district_of(addr),
            "street": street_of(addr),
        }
    counts = {"case_report": 0, "case_victim": 0, "skipped_similarity": 0}

    reports = conn.execute(text(
        "SELECT r.report_id, r.case_id, COALESCE(v.name, ''), "
        "       v.age, v.gender, v.occupation, v.is_alone "
        "FROM case_report r "
        "LEFT JOIN case_victim v ON v.victim_id = r.victim_id "
        "WHERE r.delete_mark = 0"
        + ("" if rewrite else " AND CHAR_LENGTH(r.report_content) < 100"))).all()
    for rid, cid, name, age, gender, occupation, alone in reports:
        if _is_similarity_seed_case(cid):
            counts["skipped_similarity"] += 1
            continue
        case = dict(cases.get(int(cid)) or {})
        if not case:
            continue
        case.update({"victim_age": age, "victim_gender": gender,
                     "victim_occupation": occupation, "is_alone": alone})
        conn.execute(text(
            "UPDATE case_report SET report_content=:c WHERE report_id=:i"),
            {"c": case_narrative(case, case_id=int(cid), victim=str(name or ""),
                                 salt=f"report:{int(rid)}"),
             "i": int(rid)})
        counts["case_report"] += 1

    victims = conn.execute(text(
        "SELECT victim_id, case_id, name, age, gender, occupation, is_alone "
        "FROM case_victim WHERE delete_mark = 0"
        + ("" if rewrite else " AND CHAR_LENGTH(victim_desc) < 100"))).all()
    for vid, cid, name, age, gender, occupation, alone in victims:
        if _is_similarity_seed_case(cid):
            counts["skipped_similarity"] += 1
            continue
        case = dict(cases.get(int(cid)) or {})
        if not case:
            continue
        case.update({"victim_age": age, "victim_gender": gender,
                     "victim_occupation": occupation, "is_alone": alone})
        conn.execute(text(
            "UPDATE case_victim SET victim_desc=:c WHERE victim_id=:i"),
            {"c": case_narrative(case, case_id=int(cid), victim=str(name or ""),
                                 salt=f"victim:{int(vid)}"),
             "i": int(vid)})
        counts["case_victim"] += 1
    return counts


def _ensure_phone_indexes(conn) -> list[str]:
    """通话表按号码查必须有索引（图索引的手机号检索就是 `caller_phone/callee_phone = ?`）。"""
    from sqlalchemy import text

    added: list[str] = []
    for idx, col in (("idx_call_caller_phone", "caller_phone"),
                     ("idx_call_callee_phone", "callee_phone")):
        exists = conn.execute(text(
            "SELECT COUNT(*) FROM information_schema.statistics "
            "WHERE table_schema=DATABASE() AND table_name='case_call_record' "
            "AND index_name=:i"), {"i": idx}).scalar()
        if not exists:
            conn.execute(text(f"CREATE INDEX `{idx}` ON `case_call_record` (`{col}`)"))
            added.append(idx)
    return added


def _insert(conn, table: str, rows: list[dict]) -> int:
    if not rows:
        return 0
    cols = list(rows[0])
    stmt = text_stub(table, cols)
    for i in range(0, len(rows), 2000):
        conn.execute(stmt, rows[i:i + 2000])
    return len(rows)


def text_stub(table: str, cols: list[str]):
    from sqlalchemy import text
    col_sql = ", ".join(f"`{c}`" for c in cols)
    val_sql = ", ".join(f":{c}" for c in cols)
    return text(f"INSERT INTO `{table}` ({col_sql}) VALUES ({val_sql})")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--rewrite-narratives", action="store_true",
                    help="改模板后强制重写全部警情叙述（仍跳过相似度种子段）")
    args = ap.parse_args()

    from sqlalchemy import create_engine, text

    from octoever.models.base import init_meta_db
    from octoever.utils.datasource_store import compose_db_url, get_datasource_store

    init_meta_db()
    ds = get_datasource_store().get(TENANT, DATASOURCE_ID)
    if not ds:
        print(f"❌ 数据源不存在: {DATASOURCE_ID}")
        return 1
    engine = create_engine(compose_db_url(ds))

    with engine.begin() as conn:
        for table, ddl in DDL.items():
            if args.dry_run:
                print(f"[dry] 建表 {table}")
            else:
                conn.execute(text(ddl))

        # S7：`case_info` 的可空经纬度列（老库必然没有 ⇒ 必须先补列再插入带坐标的行）
        _ensure_geo_columns(conn, dry_run=args.dry_run)
        # 画像维：场所 + 受害人职业/独居 + 嫌疑人前科（业务库本该有，演示库原先没有）
        _ensure_profile_columns(conn, dry_run=args.dry_run)

        def count(table: str) -> int:
            return int(conn.execute(text(f"SELECT COUNT(*) FROM `{table}`")).scalar() or 0)

        if args.dry_run:
            for t, n in (("case_info", N_CASE), ("case_victim", N_VICTIM),
                         ("case_suspect", N_SUSPECT), ("case_account", N_ACCOUNT),
                         ("case_fund_flow", N_FLOW)):
                print(f"[dry] {t}: {count(t)} → {n}")
            print("[dry] 案件类型归一（case_type 按案名重钉）")
            print("[dry] 追加 嫌疑人↔受害人/嫌疑人的通话、跨案复用账户 + 通话号码索引")
            print("[dry] 回填 case_info 缺坐标的行（区县中心 + 街道偏移 + id 抖动）")
            print("[dry] 补画像/场所列：case_info.scene_type / case_victim.occupation·is_alone"
                  " / case_suspect.prior_record·occupation·industry·work_status·family_status")
            print("[dry] 回填 case_info.scene_type（按案件类型：冒充客服/公检法走电话，其余网络）")
            print("[dry] 追加 画像组 24 起 + 硬负例 16 起 + 身份组 9 起（合成真值 JSON）")
            print("[dry] 回填 100 字以下的报案正文/受害人描述（生成 100~300 字警情叙述）")
            return 0

        # ---- 维度表 ----
        if count("case_region") == 0:
            _insert(conn, "case_region", _regions())
        if count("sys_user") == 0:
            _insert(conn, "sys_user", _police_users())
        # 案件类型字典（case_info.case_type 原本是裸整数 1~7，没有可读名 ⇒ 特征分析读不出类别）
        if count("case_type_dict") == 0:
            _insert(conn, "case_type_dict", _case_type_rows())
        # 场所类型字典（画像/空间维的可读口径；`case_info.scene_type` 指向它）
        if count("scene_type_dict") == 0:
            _insert(conn, "scene_type_dict", _scene_type_rows())

        # ---- 既有表续号 ----
        def max_id(table: str, pk: str) -> int:
            return int(conn.execute(text(f"SELECT COALESCE(MAX(`{pk}`),0) FROM `{table}`")).scalar() or 0)

        case_max = max_id("case_info", "case_id")
        case_ids = [r[0] for r in conn.execute(text("SELECT case_id FROM case_info")).all()]
        if case_max < N_CASE:
            new = _new_cases(case_max + 1, N_CASE)
            _insert(conn, "case_info", new)
            case_ids += [r["case_id"] for r in new]
        # 存量行（以及任何缺坐标的新行）补坐标；已有坐标不覆写
        backfilled = _backfill_coords(conn)
        if backfilled:
            print(f"✅ case_info 回填坐标 {backfilled} 行")
        scene_filled = _backfill_scene_types(conn)
        if scene_filled:
            print(f"✅ case_info 回填场所类型 {scene_filled} 行")

        vmax = max_id("case_victim", "victim_id")
        if vmax < N_VICTIM:
            _insert(conn, "case_victim", _new_victims(vmax + 1, N_VICTIM, case_ids))

        smax = max_id("case_suspect", "suspect_id")
        if smax < N_SUSPECT:
            _insert(conn, "case_suspect", _new_suspects(smax + 1, N_SUSPECT, case_ids))
        profile_filled = _backfill_suspect_profiles(conn)
        if profile_filled:
            print(f"✅ case_suspect 回填职业/行业/工作/家庭 {profile_filled} 行")

        # ---- 关联映射（读回来，保证新流水引用真实存在的行）----
        suspect_by_case: dict[int, list[int]] = {}
        for sid, cid in conn.execute(text("SELECT suspect_id, case_id FROM case_suspect")):
            suspect_by_case.setdefault(int(cid), []).append(int(sid))
        all_suspects = [sid for lst in suspect_by_case.values() for sid in lst]

        amax = max_id("case_account", "account_id")
        if amax < N_ACCOUNT:
            _insert(conn, "case_account",
                    _new_accounts(amax + 1, N_ACCOUNT, case_ids,
                                  suspect_by_case, all_suspects))

        victim_by_case: dict[int, list[int]] = {}
        for vid, cid in conn.execute(text("SELECT victim_id, case_id FROM case_victim")):
            victim_by_case.setdefault(int(cid), []).append(int(vid))
        account_by_case: dict[int, list[dict]] = {}
        for aid, cid, no, bank, fs, tin in conn.execute(text(
                "SELECT account_id, case_id, account_no, bank_name, freeze_status, total_in_flow "
                "FROM case_account")):
            account_by_case.setdefault(int(cid), []).append({
                "account_id": int(aid), "case_id": int(cid), "account_no": no,
                "bank_name": bank, "freeze_status": int(fs or 0),
                "total_in_flow": tin, "freeze_time": None})

        # 账户回填 suspect_id（同一案件里随机挂一个嫌疑人）
        conn.execute(text(
            "UPDATE case_account a JOIN (SELECT case_id, MIN(suspect_id) sid FROM case_suspect "
            "GROUP BY case_id) s ON s.case_id=a.case_id SET a.suspect_id=s.sid "
            "WHERE a.suspect_id IS NULL"))

        # 新增案件的 victim_count / suspect_count 对齐真实行数（原有 100 行不动）
        conn.execute(text(
            "UPDATE case_info c SET "
            "victim_count=(SELECT COUNT(*) FROM case_victim v WHERE v.case_id=c.case_id), "
            "suspect_count=(SELECT COUNT(*) FROM case_suspect s WHERE s.case_id=c.case_id) "
            "WHERE c.case_id > 100"))

        # 办案人姓名与 sys_user 对齐（否则文本查询与 JOIN 结果会打架）
        conn.execute(text(
            "UPDATE case_info c JOIN sys_user u ON u.user_id=c.handler_police_id "
            "SET c.handler_police=u.real_name WHERE c.case_id > 100"))

        # 案件类型与案名对齐（老数据里两者各自随机 ⇒ 按类型聚合和按案名看不是一回事）
        print("案件类型归一:", _normalize_case_types(conn))

        # ---- 资金流水 ----
        fmax = max_id("case_fund_flow", "flow_id")
        if fmax < N_FLOW:
            flows = []
            for _ in range(fmax + 1, N_FLOW + 1):
                cid = RNG.choice(case_ids)
                vids = victim_by_case.get(cid) or []
                sids = suspect_by_case.get(cid) or []
                pay = _card_no()
                recv = _card_no()
                flows.append({
                    "case_id": cid,
                    "victim_id": RNG.choice(vids) if vids else None,
                    "suspect_id": RNG.choice(sids) if sids else None,
                    "transfer_time": _dt(), "transfer_money": _d(RNG.uniform(50, 200000)),
                    "pay_account": pay, "receive_account": recv,
                    "pay_bank": RNG.choice(BANKS + PAY),
                    "receive_bank": RNG.choice(BANKS + PAY),
                    "transfer_type": RNG.choice([1, 1, 1, 2, 3, 4, 5]),
                    "flow_no": "%018d" % RNG.randint(0, 10 ** 18 - 1),
                    "fund_tag": RNG.choice([1, 1, 1, 2, 3, 4]),
                    "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
                })
            _insert(conn, "case_fund_flow", flows)

        # ---- 新表 ----
        children = _rows_case_children(case_ids, suspect_by_case, account_by_case,
                                       victim_by_case)
        for table, rows in children.items():
            if count(table) == 0:
                _insert(conn, table, rows)

        # 警情叙述（相似度文本的第一来源）：把样板句/短描述补成 100~300 字
        print("补警情叙述:", _backfill_narratives(
            conn, rewrite=args.rewrite_narratives))

        # ---- 增量补链路（只在原有数据上追加，幂等）----
        # 图检索/研判要的是「一个手机号 → 受害人/同伙/账户/案件」这样的多跳链路，
        # 而原数据里通话号码与人物号码零交集、账户号全局不复用 ⇒ 先把这两类边补出来。
        print("补通话链路:", _augment_links(conn))
        print("补跨案复用账户:", _augment_shared_accounts(conn))
        # 画像组 / 身份组 / 硬负例（合成真值见 scripts/demo_case_profile_truth.json）
        print("补画像/身份组:", _augment_profile_groups(conn) or "已存在（seed_meta）")
        # 团伙结构组（actor 维真值，写进同一个 truth 文件的 `actor_groups` 键）
        print("补团伙结构组:", _augment_actor_groups(conn) or "已存在（seed_meta）")
        # 增量组会插入新嫌疑人 ⇒ 再补一次 v7 个体字段（幂等，只填空串）
        profile_filled = _backfill_suspect_profiles(conn)
        if profile_filled:
            print(f"✅ case_suspect 回填职业/行业/工作/家庭 {profile_filled} 行")

    # 索引单独一个事务：MySQL 里 CREATE INDEX 会**隐式提交**，混在主事务里会让回滚失去意义
    with engine.begin() as conn:
        print("补号码索引:", _ensure_phone_indexes(conn) or "已存在")

    # ---- 汇总 ----
    with engine.connect() as conn:
        print("表".ljust(24), "行数")
        for t in ("case_info", "case_type_dict", "scene_type_dict", "case_victim", "case_suspect",
                  "case_account", "case_fund_flow", "case_region", "sys_user",
                  "case_evidence", "case_call_record", "case_bank_card",
                  "case_freeze_record", "case_report", "case_suspect_relation",
                  "case_device", "case_transfer_chain", "seed_meta"):
            print(t.ljust(24), conn.execute(text(f"SELECT COUNT(*) FROM `{t}`")).scalar())
    print("\n✅ 完成。界面里请刷新一次 Schema 缓存后再试 NL2SQL。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
