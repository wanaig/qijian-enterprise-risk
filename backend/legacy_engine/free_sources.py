"""Keyless public sources. Network destinations are fixed, never copied from users."""

import json
import re
import time
from concurrent.futures import as_completed
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

import disclosures
import open_records as org
import requests
import research as r
from bs4 import BeautifulSoup

INDEX = json.loads(
    Path(__file__).with_name("bulletins.json").read_text(encoding="utf8")
)
BY_NAME = {}
for row in INDEX:
    for company in row["names"]:
        BY_NAME.setdefault(r.key(company), []).append(row)
TOPICS = {
    "欠薪与用工": "欠薪|拖薪|不发工资|拖欠.{0,8}(?:薪|工资|劳动报酬)|劳动(?:争议|仲裁|保障违法|纠纷)|拒不支付|不缴社保|漏缴|欠缴|违法解除|强制加班|克扣工资|裁员|降薪|工伤|童工|职场霸凌|就业歧视|性骚扰|违法辞退|强迫离职|拖欠社保|不签劳动合同|欠缴公积金",
    "招聘陷阱": "招聘骗局|虚假招聘|培训贷|招转培|招转贷|就业贷|付费入职|求职诈骗|招聘诈骗|扣押证件|收取押金|传销|黑中介",
    "投诉与曝光": "投诉|维权|黑猫|举报|被曝光|曝光台|黑幕|避雷|差评|员工爆料|媒体曝光|内部爆料|实名爆料|黑心|黑厂|黑企|血汗工厂|恶意辞退|强制离职|暴力裁员|退款难|虚假宣传|被指|欺诈|霸王条款|跑路|退费难|骗局|坑骗|欺骗消费者|产品召回",
    "诉讼与执行": "失信|被执行|限制(?:高消费|消费)|开庭|诉讼|判决|立案|财产保全|司法冻结|司法拍卖|查封|强制执行|终本|裁定|被告",
    "经营与债务": "破产|重整|清算|停工|停产|倒闭|停业|注销|吊销|经营异常|列入异常|违约|逾期|资不抵债|欠款|拖欠货款|资金链|债务危机|退市|股权冻结",
    "监管与税务": "监管函|警示函|处罚|罚款|罚没|责令|违法|违规|严重失信|黑名单|偷税|逃税|欠税|虚开|骗税|串标|围标|禁入|禁业|不合格",
    "安全与环境": "安全事故|生产事故|伤亡|火灾|爆炸事故|中毒|环境污染|超标排放|生态环境处罚|数据泄露|侵犯隐私|侵犯个人信息",
}
LIMITED = "受限或页面变更"


def hit(title, href, body="", **kw):
    href = r.safe_url(href)
    return dict(
        title=r.clean(title)[:220],
        href=href,
        body=r.clean(body)[:470],
        host=urlsplit(href).hostname or "",
        **kw,
    )


def local(name):
    return [
        hit(
            x["title"],
            x["url"],
            name + " · " + x["category"] + "历史公示。该公示仅反映发布时的情况。",
            bulletin=x["category"],
        )
        for x in BY_NAME.get(r.key(name), [])
    ]


def rss(name, terms="", news=False):
    return search_rss('"' + name + '" ' + terms, news)


def search_rss(query, news=False):
    if news:
        b = r.fetch(
            "https://news.google.com/rss/search",
            dict(q=query.strip(), hl="zh-CN", gl="CN", ceid="CN:zh-Hans"),
        )
    else:
        b = r.fetch("https://cn.bing.com/search", dict(q=query.strip(), format="rss"))
    if len(b) > 3000000 or b"<!ENTITY" in b.upper():
        raise ValueError()
    try:
        root = ET.fromstring(b)
    except ET.ParseError as exc:
        raise ValueError() from exc
    if root.find("channel") is None:
        raise ValueError()
    out = []
    for item in root.findall(".//item")[:100]:
        title = item.findtext("title", "")
        desc = item.findtext("description", "") if not news else ""
        if news:
            try:
                desc = (
                    "新闻索引日期 "
                    + parsedate_to_datetime(item.findtext("pubDate", ""))
                    .date()
                    .isoformat()
                )
            except (ValueError, TypeError, OverflowError):
                pass
        out.append(hit(title, item.findtext("link", ""), desc))
    return out


def html(b):
    return BeautifulSoup(b, "html.parser", from_encoding="utf-8")


def cctv(name):
    doc = html(
        r.fetch("https://search.cctv.com/search.php", dict(qtext=name, type="web"))
    )
    out = []
    for h in doc.select("h3.tit")[:15]:
        a = h.select_one("[lanmu1]")
        p = h.find_next_sibling("p", class_="bre")
        if a:
            out.append(
                hit(
                    h.get_text("", strip=True),
                    a["lanmu1"],
                    p.get_text("", strip=True) if p else "",
                )
            )
    if not out and not re.search(
        "没有找到|未找到|找到.*?0条", doc.get_text("", strip=True)
    ):
        raise ValueError()
    return out


def filings(name):
    data = json.loads(
        r.fetch(
            "https://www.cninfo.com.cn/new/fulltextSearch/full",
            dict(searchkey=name, pageNum=1, pageSize=30),
        )
    )
    out = []
    if data.get("totalAnnouncement") == 0:
        return []
    for a in data["announcements"]:
        path = a.get("adjunctUrl") or ""
        if re.fullmatch(r"finalpage/\d{4}-\d\d-\d\d/\d+\.pdf", path, re.I):
            title = re.sub(r"<[^>]+>", "", a["announcementTitle"])
            out.append(
                hit(
                    title,
                    "https://static.cninfo.com.cn/" + path,
                    path.split("/")[1]
                    + " · 公告方 "
                    + a["secName"]
                    + "。公告可能同时涉及其他主体。",
                )
            )
    return out


_court = (0, [])


def court():
    global _court
    if time.monotonic() < _court[0]:
        return _court[1]
    base = "https://pccz.court.gov.cn/pcajxxw/"
    doc = html(r.fetch(base + "index/xxwsy"))
    results = []
    for a in doc.select('a[href^="pcgg/ggxq?id="]'):
        if not re.fullmatch(r"pcgg/ggxq\?id=[A-Za-z0-9-]+", a["href"]):
            continue
        label = a.select_one("[title]")
        title = label["title"] if label else a.get_text("", strip=True)
        results.append(
            hit(
                title,
                base + a["href"],
                "全国企业破产重整案件信息网 · 仅匹配首页公告标题，注意区分债权人和债务人。",
            )
        )
    if not results:
        raise ValueError()
    _court = (time.monotonic() + 1800, results)
    return results


REG = "https://www.tianyancha.com"


def registry_rows(name):
    doc = html(r.fetch(REG + "/search", {"key": name}))
    found = []
    for a in doc.select('a[href*="/company/"]'):
        url = a.get("href", "")
        if not re.fullmatch(r"https://www\.tianyancha\.com/company/\d+", url):
            continue
        title = r.clean(a.get_text("", strip=True))
        if r.key(name) not in r.key(title) or not r.CORP.search(title):
            continue
        row = a.parent.parent.parent
        fields = {}
        status = re.search(
            "存续|在业|开业|注销|吊销|迁出|停业|撤销",
            a.parent.parent.get_text(" ", strip=True).replace(title, ""),
        )
        if status:
            fields["登记状态"] = status[0]
        if row:
            txt = r.clean(row.get_text(" ", strip=True))
            address = re.search(
                r"(?:^| )地址:\s*(.{6,150}?)(?: \d+ 条自身风险| 关注|$)", txt
            )
            if address and "****" not in address[1]:
                fields["注册地址"] = address[1]
            for k, v in re.findall(
                r"(法定代表人|注册资本|成立日期|统一社会信用代码)\s*:\s*([^\s|]+)", txt
            ):
                if v not in ("-", "--"):
                    fields[k] = v[:75]
        if fields:
            found.append(
                dict(name=title, source="天眼查 · 公开页面", url=url, fields=fields)
            )
    return found


PUBLIC_FIELDS = set(
    "成立日期 统一社会信用代码 注册资本 实缴资本 工商注册号 纳税人资质 营业期限 核准日期 登记状态 企业类型 国标行业 人员规模 参保人数 登记机关 注册地址 经营范围".split()
)


def detail(b, name):
    for table in html(b).select("table"):
        fields = {}
        for tr in table.select("tr"):
            cells = [
                r.clean(c.get_text(" ", strip=True))
                for c in tr.find_all(["td", "th"], recursive=False)
            ]
            for k, v in zip(cells[::2], cells[1::2]):
                if k == "企业名称" and "曾用名" in v:
                    v, old = v.split("曾用名", 1)
                    if old.strip():
                        fields["曾用名"] = old.strip()[:145]
                if k == "法定代表人" and re.fullmatch(r"(.) \1[一-龥·]{1,5}", v):
                    v = v[2:]
                if k in PUBLIC_FIELDS or k in (
                    "企业名称",
                    "法定代表人",
                    "组织机构代码",
                ):
                    if v and v not in ("-", "--", "查看详情") and "登录" not in v:
                        fields[k] = v.removesuffix("附近公司").strip()[:800]
        if r.key(fields.pop("企业名称", "")) == r.key(name):
            return fields
    return {}


def registry_tables(doc):
    counts = {}
    for a in doc.select("a[at]"):
        words = list(a.stripped_strings)
        if (
            len(words) == 2
            and words[0]
            in {
                "司法案件",
                "开庭公告",
                "裁判文书",
                "限制消费令",
                "终本案件",
                "被执行人",
                "失信被执行人",
                "股权冻结",
                "破产案件",
                "行政处罚",
                "税务非正常户",
                "欠税公告",
                "经营异常",
                "劳动仲裁",
                "股东信息",
                "对外投资",
                "变更记录",
                "主要人员",
                "分支机构",
                "企业年报",
                "严重违法",
                "环保处罚",
                "招聘信息",
                "知识产权",
                "招投标",
                "股权出质",
                "行政许可",
                "商标信息",
                "专利信息",
            }
            and words[1].isdigit()
        ):
            counts[words[0]] = int(words[1])
    owners = disclosures.holders(doc)
    return counts, owners


def registry(name):
    rows = [p for p in registry_rows(name) if r.key(name) == r.key(p["name"])]
    if not rows:
        return None
    p = rows[0]
    if len({row["url"] for row in rows}) != 1:
        return None
    try:
        raw = r.fetch(p["url"])
        fields = detail(raw, name)
        if fields and all(
            not p["fields"].get(k) or not fields.get(k) or p["fields"][k] == fields[k]
            for k in ("统一社会信用代码",)
        ):
            p["fields"].update(fields)
            p["detail"] = True
            doc = html(raw)
            p["publicCounts"], p["publicOwners"] = registry_tables(doc)
            p["publicCases"] = disclosures.cases(doc, name)
    except (requests.RequestException, ValueError):
        pass
    return p


def suggestions(name):
    found = {}
    for x in INDEX:
        for n in x["names"]:
            if r.key(name) in r.key(n):
                found.setdefault(n, set()).add(urlsplit(x["url"]).hostname)
    try:
        for p in registry_rows(name):
            found.setdefault(p["name"], set()).add("www.tianyancha.com")
    except (requests.RequestException, ValueError, AttributeError):
        pass
    try:
        for row in org.records(name):
            n = org.ident(row)
            if r.key(name) in r.key(n) and r.CORP.search(n) and len(n) <= 72:
                found.setdefault(n, set()).add("gleif.org")
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
        pass
    return found


def tag(h):
    if (
        re.search(
            "法定代表人/高管/股东|他担任|她担任|他投资的公司|她投资的公司", h["title"]
        )
        or len(
            re.findall(
                r"(?:失信被执行人|限制高消费|股权出质|股权冻结|立案信息|开庭公告|裁判文书|行政处罚|经营异常)\s*\d+",
                h["body"],
            )
        )
        >= 3
    ):
        h.update(signal="", tags=[], context="个人资料或栏目统计，不作为企业风险")
        return
    if h.get("recordKey"):
        h.update(signal="", tags=[h["category"]], context=h["description"])
        return
    if h.get("regulatory"):
        h.update(signal="监管记录", tags=["监管与税务"], context="监管处理对象全称一致")
        return
    if h.get("bulletin"):
        h["signal"] = "历史公示" if h["exact"] else ""
        h["tags"] = ["监管与税务" if h["bulletin"] == "税务与合规" else "欠薪与用工"]
        h["context"] = "公示名单全称匹配"
        return
    s = h["title"] + " " + h["body"].split(" · 仅匹配首页")[0]
    if re.search(
        r"为您提供.{0,70}(?:查询|包括|包含)|风险信息查询|风险查询.{0,10}企业查询|为您展示.{0,40}信息|查询.{0,8}包括行政处罚",
        s,
    ) and not re.search(
        r"罚款[0-9]|被执行金额[:： ]*\d|被列入|案号[:：]|被投诉|行政处罚决定书文号|\(\d{4}\).{1,12}号",
        s,
    ):
        h.update(signal="", tags=[], context="查询栏目介绍")
        return
    s = re.sub(
        r"注销.{0,24}?(?:期权|限制性股票|股权激励)|(?:回购|期权|激励计划).{0,15}注销",
        "",
        s,
    )
    s = re.sub(
        r"(?:回购)?注销(?:部分|已授予尚未行权的|公司)?(?:股票期权|期权|限制性股票|股份|股票)|(?:股票期权|股份|库存股|限制性股票)(?:回购)?注销|注销募集资金(?:专户|账户)|注销银行账户|注销证券账户|新品曝光|配置曝光|渲染图曝光|参数曝光|真机曝光|外观曝光|专利曝光|投诉电话|投诉热线|投诉渠道|无重大违法记录",
        "",
        s,
    )
    if re.search(
        r"无人机|手机|相机|芯片|处理器|旗舰|平板|汽车|镜头|跑分|价格|图片|照片|续航|像素|车型|新款|新机|谍照|手表|配置|新品|渲染图|新车|发布会|折叠屏|外观|实拍|新功能|真机|路透|专利",
        s,
    ):
        s = re.sub(r"爆料|曝光", "", s)
    # Bare “曝光” and “爆料” are common in product-launch coverage.
    if re.search("曝光|爆料", s) and re.search(
        "黑幕|内幕|乱象|造假|劣质|骚扰|欺压|霸王|不退|陷阱|克扣|压榨|拖薪|欠薪|不发工资|区别对待|不正当|维权|不合规|逼退|恶意|非法|违规|违法|欺骗|强迫|性骚扰|霸凌|歧视",
        s,
    ):
        s += " 媒体曝光"
    if h.get("mention"):
        h.update(signal="", tags=["欠薪与用工"], context="公示正文提及，角色待核实")
        return
    h["tags"] = [k for k, expr in TOPICS.items() if re.search(expr, s)]
    if not h["exact"]:
        h["context"] = "简称或关联主体，待确认"
    elif r.DENY.search(s) or re.search(
        "已结清|已补发|撤回|澄清|不实|谣言|已履行|结案|已支付|原告|申请执行人|债权人|申请人|已解决|举报称|向.{1,18}(?:投诉|举报)|提起诉讼|报案称|发布声明|冒充|被冒用|被假冒|遭遇诈骗|假借",
        s,
    ):
        h["context"] = "可能有澄清、进展或不同角色"
        h["signal"] = ""
    else:
        h["context"] = "全称出现在相关资料中"
    if h["signal"] and not h["tags"]:
        h["tags"] = ["监管与税务"]


def collect(name, profile, alias, additional=(), preview=None):
    import engine_index
    import search_limits

    alias = alias or profile.get("alias", "")
    identity = None
    sources = [
        ("政府通报索引", local, (name,)),
        ("GLEIF 法人识别", org.profile, (name,)),
        ("福建人社 · 近期", org.regional, (name, "福建")),
        ("重庆人社 · 近期", org.regional, (name, "重庆")),
        ("必应 · 企业全称", rss, (name,)),
        ("必应 · 劳动与招聘", rss, (name, "欠薪 OR 裁员 OR 招聘骗局 OR 培训贷")),
        ("必应 · 司法与监管", rss, (name, "site:gov.cn 处罚 OR 违法 OR 失信 OR 欠税")),
        ("必应 · 投诉曝光", rss, (name, "投诉 OR 曝光 OR 维权 OR 避雷")),
        ("央视网", cctv, (name,)),
        ("巨潮 · 公告标题", filings, (name,)),
        ("法院破产网 · 首页公告", court, ()),
        ("Google 新闻", rss, (name, "", True)),
        ("百度", r.search, (name, "企业全称", "百度")),
        ("360 搜索", r.search, (name, "企业全称", "360搜索")),
    ]
    if alias and r.key(alias) != r.key(name):
        sources.extend(
            [
                (
                    "品牌 · 360资讯曝光",
                    engine_index.search,
                    (alias + " 曝光", "news360"),
                ),
                (
                    "品牌 · Naver 用工",
                    engine_index.search,
                    (alias + " 劳动仲裁", "naver"),
                ),
                ("品牌 · 口碑", rss, (alias, "避雷 OR 黑猫投诉 OR 欠薪 OR 培训贷")),
            ]
        )
    sources.extend(additional)
    if not profile:
        sources.insert(1, ("工商公开页", registry, (name,)))
    priority = {
        "工商公开页",
        "搜狗 · 企业全称",
        "360 搜索",
        "Yahoo! JAPAN · 企业全称",
        "必应网页 · 企业全称",
    }
    ordered = sorted(sources, key=lambda task: task[0] not in priority)
    jobs = {r.pool.submit(fn, *args): label for label, fn, args in ordered}
    hits = []
    audit = []
    card = None
    for job in as_completed(jobs):
        label = jobs[job]
        count = 0
        ok = False
        status = LIMITED
        try:
            results = job.result()
            region_count = 0
            if label == "360 搜索" and results:
                card = next(
                    (h["companyCard"] for h in results if h.get("companyCard")), None
                )
                results = [h for h in results if not h.get("companyCard")]
            if label.endswith("· 近期"):
                results, region_count = results
            if label == "GLEIF 法人识别":
                identity = results
                count = int(bool(results))
                ok = True
                status = "已匹配全称" if count else "本范围未匹配"
            elif label == "工商公开页":
                if results:
                    profile = results
                    ok = True
                    count = 1
                    status = "已读详情" if results.get("detail") else "仅搜索页"
                else:
                    status = "受限或无同名结果"
            elif (
                not results
                and label in ("百度", "360 搜索", "搜狗 · 企业全称")
                and not (label == "360 搜索" and card)
            ):
                status = "受限或无可读摘要"
            else:
                matches = r.classify(
                    results, name, alias if label.startswith("品牌") else ""
                )
                hits.extend(dict(h, engine=label, topic="企业资料") for h in matches)
                ok = True
                count = len(matches)
                status = "匹配资料" if count else "本范围未匹配"
                if region_count:
                    status = f"读取 {region_count} 份" + (
                        " · 匹配" if count else " · 未匹配"
                    )
        except (r.Blocked, search_limits.Pause) as exc:
            status = str(exc)
        except requests.Timeout:
            status = "请求超时"
        except requests.HTTPError as exc:
            status = (
                f"HTTP {exc.response.status_code}"
                if exc.response is not None
                else "网页访问失败"
            )
        except requests.RequestException:
            status = "网络或访问受限"
        except (ValueError, TypeError, AttributeError, KeyError, IndexError):
            pass
        audit.append(dict(label=label, count=count, ok=ok, status=status))
        if preview and (count or len(audit) % 6 == 0):
            preview(len(audit), len(jobs), profile, hits)
    audit.sort(
        key=lambda x: next(i for i, s in enumerate(sources) if s[0] == x["label"])
    )
    hits.sort(key=lambda h: (not h.get("bulletin"), h["engine"], h["title"]))
    for h in hits:
        tag(h)
    hits.sort(key=lambda h: (not h.get("bulletin"), not h["tags"]))
    items = r.classify(hits, name, alias)
    for h in items:
        tag(h)
        if h["tags"]:
            h["topic"] = h["tags"][0]
    conflict = False
    if identity:
        key = "统一社会信用代码"
        f = profile.get("fields", {})
        code = identity["fields"].get(key)
        conflict = bool(code and f.get(key) and code != f.get(key))
        if not profile:
            profile = identity
        elif not conflict:
            profile = dict(
                profile,
                gleif=identity["url"],
                fields={
                    **f,
                    **{k: v for k, v in identity["fields"].items() if k not in f},
                },
            )
    fields = r.extract_fields(items)
    for k in profile.get("fields", {}):
        fields.pop(k, None)
    assessment = r.judge(items)
    status = profile.get("fields", {}).get("登记状态", "")
    problem = status if re.search("注销|吊销|迁出|停业|撤销", status) else ""
    if conflict:
        assessment.update(
            level="重点核验",
            summary="两个同名来源的统一社会信用代码不一致。已停止合并，请先核对合同上的信用代码和工商主体。",
        )
    elif any(h.get("bulletin") for h in items):
        assessment.update(
            level="重点核验",
            summary="企业全称出现在政府历史公示中。先查看原文与后续处理，不能据此判断今天仍有违法或欠款。",
        )
    elif problem:
        assessment.update(
            level="重点核验",
            summary="公开页面显示登记状态为“"
            + problem
            + "”。请到国家企业信用信息公示系统确认最新状态和签约主体。",
        )
    elif (
        any(h["exact"] and h["tags"] and "澄清" not in h["context"] for h in items)
        and not assessment["flagged"]
    ):
        assessment.update(
            level="建议核验",
            summary="资料同时提到企业全称和风险相关词。可能涉及其他当事人、否认或已处理事项，请阅读原文。",
        )
    elif any(h["tags"] for h in items) and not assessment["flagged"]:
        assessment.update(
            level="仍需核验" if assessment["exact"] else "信息不足",
            summary="线索涉及简称、其他当事人或后续说明。请核对原文中企业的角色，不能仅凭关键词判断企业有责。",
        )
    elif not assessment["flagged"] and assessment["level"] != "信息不足":
        assessment.update(
            level="仍需核验",
            summary="本次匹配资料中未识别到明确风险词。另有需要验证码、登录或线下核实的记录。",
        )
    engines = [x["label"] for x in audit if x["ok"]]
    return dict(
        name=name,
        profile=profile,
        identity=None if conflict else identity,
        companyCard=card,
        alias=alias,
        items=items,
        fields=fields,
        assessment=assessment,
        engines=engines,
        coverage=sorted({h["topic"] for h in items}),
        total=len(audit),
        searched=len(engines),
        topics=list(TOPICS),
        audit=audit,
        indexSize=[len(INDEX), len(BY_NAME)],
        registrationAlert=problem,
    )
