"""Read public search snippets only. External documents are never fetched via user URLs."""

import json
import logging
import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import requests
import search_limits
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept-Language": "zh-CN,zh;q=0.9",
}
TOPICS = {
    "企业资料": "工商信息 法定代表人 注册资本 成立日期",
    "用工与薪酬": "欠薪 拖欠工资 裁员 劳动仲裁",
    "司法与信用": "失信被执行人 被执行 处罚 决定",
    "经营与口碑": "经营情况 员工评价 加班 怎么样",
}
SOURCES = {
    "360搜索": ("https://www.so.com/s", "q", "#main li.res-list"),
    "百度": (
        "https://www.baidu.com/s",
        "wd",
        "#content_left .result, #content_left .c-container",
    ),
}
OFFICIAL = (
    "gov.cn",
    "court.gov.cn",
    "sse.com.cn",
    "szse.cn",
    "bse.cn",
    "cninfo.com.cn",
)
TRUSTED = (
    "xinhuanet.com",
    "news.cn",
    "people.com.cn",
    "cctv.com",
    "yicai.com",
    "stcn.com",
    "cs.com.cn",
    "cnstock.com",
    "ce.cn",
    "jwview.com",
)
CORP = re.compile(
    r"(?:公司|有限公司|集团|事务所|合伙企业|研究院|工作室|经营部|分公司|银行|合作社|厂)(?:\(.{1,12}\))?$"
)
CUE = re.compile(
    r"拖欠劳动报酬|被列入经营异常名录|拒不支付劳动报酬|被吊销|被宣告破产|被列为被执行人|被罚款|被行政处罚|拖欠(?:员工|职工|农民工)?工资|因欠薪被|重大劳动保障违法|列(?:入|为)失信被执行人|被列入失信|被执行金额|被责令改正|采取责令改正|被处以罚款|行政处罚决定书|被立案调查|被申请破产|破产重整|宣布裁员|大规模裁员|吊销营业执照|限制消费令"
)
DENY = re.compile(
    r"(已结清|已补发|已履行|已解决|已支付|不属实|原告|申请执行人|未发现|未被|没有|不存在|无相关|否认|不涉及|未曾|未有|辟谣|并非|未列入|已撤销|已移出|已解除|已纠正|已整改|不予处罚|是否|[?？])"
)
pool = ThreadPoolExecutor(max_workers=8)
_catalog = (0, [])
_lock = Lock()


def clean(s):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(s or ""))).strip()


def key(s):
    return re.sub(r"\s+", "", clean(s)).casefold()


def check_name(name):
    name = clean(name)
    if not (
        2 <= len(name) <= 72
        and re.fullmatch(r"[\w\u3400-\u9fff·() &.+\-–]+", name)
        and re.search(r"[a-zA-Z0-9\u3400-\u9fff]", name)
    ):
        raise ValueError("请填写 2 至 72 个字符的企业名称或 6 位 A 股代码。")
    return name


def host_in(domain, domains):
    return any(domain == d or domain.endswith("." + d) for d in domains)


def safe_url(s):
    try:
        p = urlsplit(s)
        if (
            p.scheme not in ("http", "https")
            or p.username is not None
            or not p.hostname
            or "." not in p.hostname
            or "\\" in s
        ):
            return ""
        if not re.fullmatch(r"[A-Za-z0-9.-]+", p.hostname) or len(s) > 1800:
            return ""
        return urlunsplit((p.scheme, p.netloc, p.path, p.query, ""))
    except (ValueError, TypeError):
        return ""


class Blocked(ValueError):
    """A readable page that asks for verification or login."""


def fetch(url, params=None, *, form=None):
    if form is not None:
        return _fetch(url, params, form=form)
    return search_limits.guarded(url, params, lambda: _fetch(url, params), Blocked)


def _fetch(url, params=None, *, form=None):
    if form is None:
        r = requests.get(url, params=params, headers=HEADERS, timeout=(3.5, 6))
    else:
        r = requests.post(
            url, json=form, headers=HEADERS, timeout=(3.5, 6), allow_redirects=False
        )
    r.raise_for_status()
    page = urlsplit(r.url)
    if page.hostname == "www.tianyancha.com" and page.path.startswith("/login"):
        raise Blocked("天眼查要求登录")
    if (
        page.hostname in ("qcaptcha.so.com", "captcha.sogou.com", "wappass.baidu.com")
        or page.path.startswith(("/captcha/", "/pages/ds_svcp.html"))
        or "<title>安全验证".encode() in r.content[:8000]
        or (
            page.hostname in search_limits.providers
            and re.search(
                "访问异常页面|请输入验证码以便|<title>[^<]{0,20}(?:安全验证|验证码|CAPTCHA)|<title>.*?Too Many Requests",
                r.content[:9000].decode("utf-8", "ignore"),
                re.I,
            )
        )
    ):
        raise Blocked("网站要求安全验证")
    return r.content


def stock_profile(name):
    global _catalog
    if len(name) > 9 and not name.endswith("股份有限公司"):
        return None
    with _lock:
        if time.monotonic() > _catalog[0]:
            try:
                items = json.loads(
                    fetch("https://www.cninfo.com.cn/new/data/szse_stock.json")
                )["stockList"]
                _catalog = (time.monotonic() + 3600, items)
            except (requests.RequestException, ValueError, KeyError):
                _catalog = (time.monotonic() + 60, _catalog[1])
    rows = [r for r in _catalog[1] if key(name) in (key(r["zwjc"]), r["code"])]
    if not rows and name.endswith("股份有限公司"):
        rows = [
            r
            for r in _catalog[1]
            if len(r["zwjc"]) >= 3 and key(r["zwjc"]) in key(name)
        ]
    if len(rows) != 1:
        return None
    r = rows[0]
    code = r["code"]
    market = "SH" if code.startswith("6") else ("BJ" if code[0] in "489" else "SZ")
    addr = "https://emweb.securities.eastmoney.com/PC_HSF10/CompanySurvey/CompanySurveyAjax"
    try:
        info = json.loads(fetch(addr, {"code": market + code}))["jbzl"]
        if info["agdm"] != code or not info.get("gsmc"):
            return None
        if name != code and key(name) not in (key(info["gsmc"]), key(r["zwjc"])):
            return None
        fields = {
            "证券代码": "agdm",
            "法定代表人": "frdb",
            "注册资本": "zczb",
            "所属行业": "sshy",
            "注册地址": "zcdz",
            "办公地址": "bgdz",
            "公司网站": "gswz",
            "经营范围": "jyfw",
        }
        return {
            "name": check_name(info["gsmc"]),
            "alias": r["zwjc"],
            "fields": {
                k: str(info[v])[:800]
                for k, v in fields.items()
                if info.get(v) and info[v] != "--"
            },
            "source": "东方财富 · 公司概况",
            "url": addr + "?code=" + market + code,
            "disclosure": "https://www.cninfo.com.cn/new/disclosure/stock?"
            + urlencode({"stockCode": code, "orgId": r["orgId"]}),
        }
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return None


def search_navigation(href):
    """Exclude query echoes, galleries and search landing pages, not a company's own record."""
    u = urlsplit(href)
    host = u.hostname or ""
    if host in {
        "image.so.com",
        "image.baidu.com",
        "images.baidu.com",
        "ai.so.com",
        "nourl.ubs.baidu.com",
        "video.so.com",
        "v.so.com",
        "v.baidu.com",
    }:
        return True
    if host in (
        "www.baidu.com",
        "www.so.com",
        "www.bing.com",
        "cn.bing.com",
        "www.sogou.com",
        "www.google.com",
        "search.yahoo.co.jp",
        "search.naver.com",
    ):
        return u.path.rstrip("/") in (
            "",
            "/link",
            "/s",
            "/search",
            "/web",
            "/images/search",
            "/videos/search",
        )
    return False


def parse_results(data, engine, topic):
    doc = BeautifulSoup(data, "html.parser", from_encoding="utf-8")
    out = []
    for el in doc.select(SOURCES[engine][2])[:15]:
        link = el.select_one("h3 a,h2 a")
        if not link:
            continue
        href = safe_url(
            el.get("mu") or link.get("data-mdurl") or link.get("href") or ""
        )
        if not href:
            continue
        host = urlsplit(href).hostname
        if search_navigation(href):
            continue
        title = clean(link.get_text("", strip=True))[:160]
        for tag in el.select(
            "h3,h2,script,style,button,.res-linkinfo,.c-tools,.cosc-source"
        ):
            tag.decompose()
        body = re.sub(
            r"[\ue000-\uf8ff]|播报 暂停", "", clean(el.get_text("", strip=True))
        )[:430]
        if title:
            out.append(
                {
                    "title": title,
                    "body": body,
                    "href": href,
                    "host": host,
                    "topic": topic,
                    "engine": engine,
                }
            )
    return out


def search(name, topic, engine):
    url, param, _ = SOURCES[engine]
    if topic == "企业全称":
        from public_cards import card

        data = fetch(url, {param: name})
        results = parse_results(data, engine, topic)
        if engine == "360搜索":
            profile = card(
                BeautifulSoup(data, "html.parser", from_encoding="utf-8"), name
            )
            if profile:
                results.append(
                    dict(
                        href=profile["url"],
                        title=name,
                        body="",
                        engine=engine,
                        topic=topic,
                        companyCard=profile,
                    )
                )
        return results
    return parse_results(fetch(url, {param: name + " " + TOPICS[topic]}), engine, topic)


def discover(name):
    from open_records import USCC, profile

    if USCC.fullmatch(name):
        try:
            found = profile(name)
        except (requests.RequestException, ValueError, TypeError, KeyError):
            found = None
        if not found:
            raise ValueError(
                "GLEIF 没有返回唯一匹配的境内企业，请使用完整企业名称查询。"
            )
        return {"name": found["name"]}
    stock = stock_profile(name)
    if stock:
        return {"stock": stock}
    if re.fullmatch(r"\d{6}", name):
        raise ValueError("暂未找到该证券代码对应的企业，请改用企业全称查询。")
    if CORP.search(name) and len(name) >= 6:
        return {"name": name}
    from free_sources import rss, suggestions

    found = suggestions(name)
    jobs = [pool.submit(search, name, "企业资料", e) for e in SOURCES]
    jobs.append(pool.submit(rss, name))
    for job in as_completed(jobs):
        try:
            hits = job.result()
        except (
            requests.RequestException,
            ValueError,
            TypeError,
            AttributeError,
        ) as exc:
            logging.warning("Search provider unavailable (%s)", type(exc).__name__)
            continue
        for h in hits:
            for part in [h["title"], h["body"]]:
                for candidate in re.findall(
                    r"[\u4e00-\u9fffA-Za-z0-9·()]{2,36}?(?:股份有限公司|有限责任公司|有限公司|合伙企业)",
                    part,
                ):
                    candidate = re.split(
                        r"企业名称|公司名称|企业全称|关于|成立于|登记机关|隶属于|任职于|全称为|为您提供|法定代表人|点击查看|现任|显示|查看|简介|欢迎来到|查询|据悉",
                        candidate,
                    )[-1]
                    if (
                        key(name) in key(candidate)
                        and 6 <= len(candidate) <= 30
                        and not re.search(
                            "怎么样|信息网|天眼查|企查查|爱企查|[()]于|是由", candidate
                        )
                    ):
                        found.setdefault(candidate, set()).add(h["host"])
    return {
        "choices": [
            {"name": c, "n": len(found[c])}
            for c in sorted(found, key=lambda c: (-len(found[c]), len(c)))[:6]
        ]
    }


def classify(hits, name, alias=""):
    by_url = {}
    seen = set()
    for h in hits:
        href = safe_url(h["href"])
        if not href:
            continue
        if not (h.get("recordKey") or h.get("companyCard")) and search_navigation(href):
            continue
        host = urlsplit(href).hostname.lower()
        u = urlsplit(href)
        cleaned = urlencode(
            sorted(
                (k, v)
                for k, v in parse_qsl(u.query)
                if not k.lower().startswith(("utm_", "spm", "froms"))
            )
        )
        canonical = (host.removeprefix("www."), u.path.rstrip("/"), cleaned)
        if h.get("recordKey"):
            canonical += (h["recordKey"],)
        full = key(name)
        txt = key(h["title"] + " " + h["body"])
        exact = full in txt and len(full) >= 6 and bool(CORP.search(name))
        alt = alias if alias else name
        if not exact and key(alt) not in txt and full not in txt:
            continue
        if exact and re.search(re.escape(full) + r"[一-龥]{0,12}分公司", txt):
            exact = False
        kind = (
            "官方披露"
            if host_in(host, OFFICIAL)
            else ("新闻媒体" if host_in(host, TRUSTED) else "其他来源")
        )
        signal = ""
        for clause in re.split(
            r"[。！；!\n]|\.{2,}", clean(h["title"]) + "。" + clean(h["body"])
        ):
            clause = re.sub(r"\s+", "", clause)
            if not exact or full not in key(clause) or DENY.search(clause):
                continue
            if re.search(
                r"未.{0,6}(?:拖欠|失信|处罚|立案|裁员)|(?:不|无).{0,4}欠薪|已完成整改",
                clause,
            ):
                continue
            tail = clause[key(clause).find(full) + len(full) :]
            if re.match(
                r"(?:的)?(?:子公司|分公司|控股股东|股东|原董事|董事长|供应商|客户|母公司|关联公司|前员工|员工|总经理|[一-龥]{2,10}分公司)",
                tail,
            ):
                continue
            m = CUE.search(clause)
            if (
                m
                and abs(m.start() - key(clause).find(full)) < len(full) + 34
                and not re.search(
                    r"(?:公司|集团).{0,14}(?:公司|集团)", clause.replace(name, "主体")
                )
            ):
                if "公司" in clause.replace(name, "主体"):
                    continue
                signal = m.group()
                break
        h = dict(h, kind=kind, exact=exact, signal=signal, host=host, href=href)
        rank = (
            int(bool(h.get("bulletin"))),
            int(exact),
            int(bool(h.get("tags"))),
            int(bool(signal)),
            int(kind == "官方披露"),
            int(kind == "新闻媒体"),
            len(h["body"]),
        )
        if canonical not in by_url or rank > by_url[canonical][0]:
            by_url[canonical] = (rank, h)
    kept = []
    for _, h in sorted(by_url.values(), key=lambda z: z[0], reverse=True):
        fingerprint = h.get("recordKey") or re.sub(r"\W", "", key(h["title"]))[:200]
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        h["id"] = len(kept) + 1
        kept.append(h)
    return kept[:400]


def judge(items):
    exact = [h for h in items if h["exact"]]
    flags = [h for h in exact if h["signal"]]
    official = [h for h in flags if h["kind"] == "官方披露"]
    if official:
        level = "重点核验"
        summary = "官方或交易所相关摘要中出现待核验线索。请打开原文，确认当事人、发生时间与后续处理结果。"
    elif flags:
        level = "建议核验"
        summary = (
            "发现与企业全称同时出现的风险词。摘要可能缺少上下文，面试前建议交叉核对。"
        )
    elif len({h["host"] for h in exact}) < 2:
        level = "信息不足"
        summary = "能对上企业全称的独立来源不足。请补充工商全称或去官方平台查询，不能据此认定企业安全。"
    else:
        level = "未见明确信号"
        summary = "本次全称匹配的摘要未触发核验规则。搜索覆盖有限，仍需核对签约主体、发薪和社保安排。"
    return {
        "level": level,
        "summary": summary,
        "exact": len(exact),
        "flagged": len(flags),
        "domains": len({h["host"] for h in exact}),
    }


def extract_fields(items):
    fields = {}
    patterns = {
        "法定代表人": r"法定代表人(?:为|是)?[:\s]*([\u4e00-\u9fa5·]{2,5})(?=[\s,，|;。·、.])",
        "注册资本": r"注册资本(?:为|是)?[:\s]*([\d,.]+\s*(?:万|亿)?(?:元人民币|人民币|元|美元|港元))",
        "成立日期": r"(?:成立日期|成立时间|成立于|注册于)[:\s]*(\d{4}[-年/.]\d{1,2}[-月/.]\d{1,2}日?)",
        "统一社会信用代码": r"统一社会信用代码(?:为|是)?[:\s]*([0-9A-Z]{18})(?![0-9A-Z])",
    }
    for h in items:
        if not h["exact"]:
            continue
        body = h["body"]
        if len(set(re.findall(r"[\u4e00-\u9fa5]{4,}有限公司", body))) > 1:
            continue
        for label, pattern in patterns.items():
            m = re.search(pattern, body)
            if m and label not in fields:
                fields[label] = {"value": m.group(1), "ref": h["id"]}
    return fields


def research(name, profile=None, alias=""):
    from free_sources import collect

    return collect(name, profile or {}, alias)
