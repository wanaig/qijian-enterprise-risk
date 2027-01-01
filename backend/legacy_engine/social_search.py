"""Public, bounded searches for enterprise names. Only actual results are evidence."""

import json
import re
import unicodedata
import time
import search_limits
from urllib.parse import urlsplit

import engine_index as engines
import free_sources as free
import public_cards as cards
import requests
import research as r

PLATFORMS = {
    "小红书": ("xiaohongshu.com", "避雷", "面试"),
    "知乎": ("zhihu.com", "怎么样", "员工评价"),
    "脉脉": ("maimai.cn", "加班", "员工评价"),
    "黑猫投诉": ("tousu.sina.com.cn", "投诉", "退款"),
}
REGIONS = (
    "北京 上海 天津 重庆 湖南 湖北 广东 广西 河南 河北 安徽 浙江 江苏 江西 山东 山西 陕西 福建 四川 云南 贵州 海南 甘肃 黑龙江 吉林 辽宁 青海 新疆 西藏 宁夏 内蒙古 香港 澳门 台湾 "
    "长沙 株洲 湘潭 衡阳 邵阳 岳阳 常德 张家界 益阳 郴州 永州 怀化 娄底 湘西 武汉 深圳 广州 珠海 东莞 佛山 杭州 宁波 温州 金华 南京 苏州 无锡 常州 成都 西安 济南 青岛 郑州 厦门 福州 合肥 南昌 大连 沈阳 长春 哈尔滨 石家庄 昆明 南宁 太原 贵阳 海口 兰州 呼和浩特 银川 西宁 乌鲁木齐 拉萨"
).split()
LEGAL = re.compile(
    r"(?:股份有限公司|有限责任公司|股份公司|有限公司|有限合伙|集团公司|公司)$"
)
SECTOR = re.compile(
    r"(品牌管理|网络科技|信息技术|信息科技|软件开发|软件科技|智能科技|科技发展|互联网科技|人力资源服务|管理咨询|企业管理|文化传媒|电子商务|房地产经纪|房地产咨询|网络技术|教育科技|科技|商贸|实业|集团)$"
)
GENERIC = set(REGIONS) | set(
    "信息 服务 科技 网络 品牌 公司 管理 软件 技术 发展 集团 中国 企业 投资 咨询 有限 互联网 房地产 员工 招聘 工资 投诉 个人 未知 暂无 无数据 不详 详情 未披露".split()
)
FAILURES = (
    requests.RequestException,
    ValueError,
    AttributeError,
    TypeError,
    KeyError,
    IndexError,
    OverflowError,
)
DISCUSSION = re.compile(
    "面经|劝退|吐槽|体验|避坑|单休|被辞退|克扣|退费|爆料|带看|租金|就业|见习|岗位|面试|评价|员工|打工|入职|离职|求职|上班|加班|裁员|欠薪|工资|社保|薪资|待遇|年终奖|试用期|劳动|仲裁|避雷|踩雷|投诉|举报|曝光|租房|押金|退款|维权|纠纷|骗局|诈骗|虚假|招聘|实习|口碑|怎么样|劝退|职场|离谱|回应|辟谣|澄清|黑心|坑|双休|996"
)
LABELS = {
    "曾用名": "曾用名",
    "曾用名称": "曾用名",
    "原名": "曾用名",
    "原企业名称": "曾用名",
    "品牌": "品牌名",
    "品牌名": "品牌名",
    "旗下品牌": "品牌名",
    "品牌名称": "品牌名",
    "公司简称": "简称",
    "企业简称": "简称",
    "证券简称": "简称",
    "股票简称": "简称",
    "简称": "简称",
}
LABEL_PATTERN = re.compile(
    r"(曾用名称?|公司简称|企业简称|品牌名称?|旗下品牌|原企业名称|证券简称)\s*[:：]\s*[“「【]?([\u3400-\u9fffA-Za-z0-9·()（）-]{2,36})"
)


def user_names(value):
    if not isinstance(value, str) or len(value) > 200:
        raise ValueError("请填写至多五个品牌或曾用名。")
    names = list(
        dict.fromkeys(
            r.check_name(x) for x in re.split("[、,，;；\n]", value) if x.strip()
        )
    )
    if len(names) > 5:
        raise ValueError("最多可补充五个名称。")
    return names


def split_name(name, fields):
    base = LEGAL.sub("", name)
    city = ""
    area = str(fields.get("注册地址") or fields.get("登记机关") or "")
    places = set(REGIONS)
    for word in re.findall(r"([\u4e00-\u9fff]{2,4})[省市县区]", area[:18]):
        places.add(word)
    for _ in range(2):
        place = next(
            (
                x
                for x in sorted(places, key=len, reverse=True)
                if base.startswith(x) and len(base) > len(x) + 1
            ),
            None,
        )
        if not place:
            break
        rest = base[len(place) :]
        if rest[:1] in ("省", "市", "县") and len(rest) >= 3:
            rest = rest[1:]
        if not SECTOR.sub("", rest) or len(SECTOR.sub("", rest)) < 2:
            break
        city = place
        base = rest
    core = SECTOR.sub("", base)
    if len(core) < 2:
        core = base
    return city, base, core


def candidates(report):
    name = report["name"]
    profile = report.get("profile") or {}
    fields = profile.get("fields") or {}
    city, base, core = split_name(name, fields)
    result = {}

    def add(value, kind, source):
        if not isinstance(value, str):
            return
        v = r.clean(value).strip(" “”、「」")
        if kind == "曾用名":
            v = re.sub(
                r"\s*\(\s*(?:19|20)\d{2}[-.年月日\d\s至今—–~]*\)\s*$", "", v
            ).strip()
        if (
            not 2 <= len(v) <= 56
            or v in GENERIC
            or r.key(v) == r.key(name)
            or v.isdigit()
        ):
            return
        if not re.fullmatch(r"[\w·() &.+\-–]+", v) or re.search(
            r"\d{7,}|https?|\bwww\b", v, re.I
        ):
            return
        result.setdefault(r.key(v), dict(name=v, kind=kind, source=source))

    for val in user_names(report.get("requestedAlias") or ""):
        add(val, "补充名称", "查询时提供")
    for k in ("alias", "brand", "formerName", "previousNames", "brands"):
        raw = profile.get(k, [])
        for v in (raw if isinstance(raw, list) else [raw])[:6]:
            add(
                v,
                "曾用名"
                if k in ("formerName", "previousNames")
                else "简称"
                if k == "alias"
                else "品牌名",
                "企业档案",
            )
    for label, kind in LABELS.items():
        raw = fields.get(label) or (report.get("fields") or {}).get(label)
        if isinstance(raw, dict):
            raw = raw.get("value")
        if isinstance(raw, str):
            for v in re.split("[,，、;；|/\\n]", raw)[:5]:
                add(v, kind, "企业档案")
    for previous in report.get("priorFormerNames", []):
        add(previous["name"], "曾用名", previous["source"])
    for h in report.get("items", []):
        if not h.get("exact") or h.get("post"):
            continue
        txt = h.get("title", "") + " " + h.get("body", "")
        if r.key(name) not in r.key(txt):
            continue
        for m in LABEL_PATTERN.finditer(txt):
            if len(re.findall("有限公司", txt[: m.start()])) > 1:
                continue
            add(m[2], LABELS[m[1]], "公开摘要 " + str(h.get("id", "")))
    if not report.get("inferredAlias"):
        add(report.get("alias"), "简称", "原报告")
    # The industry descriptor can itself identify a company more clearly than a two-character name.
    add(city + core, "简称", "名称推导")
    add(base, "简称", "名称推导")
    if base != core and len(base) > len(core) + 2:
        add(base[: len(core) + 2], "简称", "名称推导")
    add(core, "字号", "名称推导")
    add(LEGAL.sub("", name), "简称", "名称推导")
    return list(result.values())[:14]


def choose(report, priority):
    choices = candidates(report)
    if not isinstance(priority, list) or len(priority) > 14:
        priority = []
    order = [r.key(n) for n in priority if isinstance(n, str) and len(n) <= 56]
    choices.sort(
        key=lambda a: (
            order.index(r.key(a["name"])) if r.key(a["name"]) in order else 100
        )
    )
    # Keep at least one historical name, brand, and geographic variant even if the model omits them.
    picks = []
    for kind in ("曾用名", "品牌名", "补充名称", "字号", "简称"):
        one = next((a for a in choices if a["kind"] == kind), None)
        if one:
            picks.append(one)
    for a in choices:
        if a not in picks and len(picks) < 6:
            picks.append(a)
    return [dict(a, preferred=r.key(a["name"]) in order) for a in choices if a in picks]


def platform_hit(url, domain):
    u = urlsplit(r.safe_url(url))
    if not r.host_in(u.hostname or "", (domain,)):
        return False
    return u.path not in ("", "/") and not re.match(
        r"^/(?:hot/?$|protocols(?:/|$)|community/home(?:/|$)|ent/v\d+/loading/?$|search|login|signin|passport|user/profile|index/search|auth|signup|explore/?$|platform/login|web/search_center|people/|topic/|org/|profile/|users?/|index/?$)",
        u.path,
        re.I,
    )


def _index(query, web):
    return engines.search(query, web)


def _fetch_group(query, engine, alternate):
    """Try a second independent source for off-topic or inaccessible pages."""
    domain = re.match(r"site:([\w.]+) ", query)
    rest = query[domain.end() :] if domain else query
    anchors = re.findall(r'"([^"]+)"', rest) or [rest.split(" ", 1)[0]]

    def relevant(rows):
        scoped = [h for h in rows if not domain or platform_hit(h["href"], domain[1])]
        if rows and not scoped:
            return "未返回目标域名"
        if rows and not any(
            _match(h.get("title", "") + "。" + h.get("body", ""), a)
            for a in anchors
            for h in scoped
        ):
            return "未命中检索名称"
        return ""

    first_rows = []
    try:
        first = _index(query, engine)
        first_rows = first
        failure = relevant(first)
        if domain and not first and alternate and alternate[0] == "so_mobile":
            failure = "原索引为空"
        if (
            not alternate
            or not failure
            or (
                engine not in (True, False, "so_mobile", "baidu_mobile")
                and not (domain and alternate[0] == "so_mobile")
            )
        ):
            return first, None
    except FAILURES as exc:
        failure = engines.reason(exc)
    if alternate is None:
        return None, dict(error=failure)
    replacement, revised = alternate
    details = dict(
        fallback=engines.NAMES[replacement], firstError=failure, retryQuery=revised
    )
    if domain and first_rows and replacement != "so_mobile":
        details["priorCards"] = [
            dict(h, indexSource=engines.NAMES[engine])
            for h in first_rows
            if platform_hit(h["href"], domain[1])
        ]
    try:
        second = _index(revised, replacement)
        # A reformulation may produce fewer valid platform links. Keep the
        # original readable cards as well and count the group only once.
        if domain and first_rows and replacement == "so_mobile":
            return [
                dict(h, indexSource=engines.NAMES[engine]) for h in first_rows
            ] + second, details
        return second, details
    except FAILURES as exc:
        secondary = engines.reason(exc)
        if domain and first_rows and replacement == "so_mobile":
            return first_rows, dict(refineError=secondary, firstError=failure)
        if secondary not in (
            "未识别结果列表",
            "要求验证",
            "验证后暂停",
            "仅返回导航页",
            "达到每分钟请求上限",
            "请求间隔保护",
            "请求超时",
        ) and not secondary.startswith(("HTTP 429", "HTTP 503")):
            return None, dict(details, error=secondary)
        # Always keep a separate provider in reserve. A failed search is never
        # converted into a successful empty result without an actual response.
        candidates = ("naver", True, "yahoo") if domain else ("news360", "naver", True)
        third = next(e for e in candidates if e not in (engine, replacement))
        details.update(
            firstError=failure + "，" + engines.NAMES[replacement] + "：" + secondary,
            fallback=engines.NAMES[third],
        )
        try:
            return _index(revised, third), details
        except FAILURES as err:
            return None, dict(details, error=engines.reason(err))


def platform_sources(label, number):
    # Split domains across independent providers. Do not flood a blocked source.
    pos = (list(PLATFORMS).index(label) + number) % 4
    return (("yahoo", "naver"), ("naver", "yahoo"), (True, "yahoo"), (False, "naver"))[
        pos
    ]


def normalized(text):
    # Preserve the characters and their order. Allow typography, not edit-distance matches.
    return re.sub(
        r"[·•・_—\-「」【】《》()“”]",
        "",
        r.key(unicodedata.normalize("NFKC", text)).translate(
            str.maketrans(
                "網絡評價職員資訴離費維權體驗試業經長廣東學習貸",
                "网络评价职员资诉离费维权体验试业经长广东学习贷",
            )
        ),
    )


def _match(text, term):
    return bool(normalized(term)) and normalized(term) in normalized(text)


def _named(raw, name, terms, platform):
    out = []
    for h in raw:
        if (
            not h.get("title")
            or not r.safe_url(h.get("href", ""))
            or r.search_navigation(h["href"])
        ):
            continue
        if platform in PLATFORMS and not platform_hit(
            h["href"], PLATFORMS[platform][0]
        ):
            continue
        text = r.key(h["title"]) + "。" + r.key(h.get("body", ""))
        matched = next(
            (t for t in sorted(terms, key=len, reverse=True) if _match(text, t)),
            h.get("aliasMatch"),
        )
        if r.key(name) in text:
            hit = r.classify([h], name)
            if not hit or not hit[0]["exact"]:
                continue
            out.append(dict(hit[0], categorySource=platform))
            continue
        if _match(text, name):
            # Typographical variants remain unconfirmed, even if the legal suffix matches.
            matched = name
        if not matched or not (
            DISCUSSION.search(text)
            or DISCUSSION.search(normalized(text))
            or h.get("post")
            or (platform == "黑猫投诉" and "/complaint/view/" in h["href"])
        ):
            continue
        # A bare short trade name in an unrelated sentence is too weak.
        if not h.get("post"):
            # A different province or a different legal name can share an identical brand.
            other_region = next(
                (loc for loc in REGIONS if normalized(name).startswith(loc)), ""
            )
            if other_region and not normalized(matched).startswith(other_region):
                if any(
                    loc != other_region
                    and loc + normalized(matched) in normalized(text)
                    and loc + normalized(matched) not in normalized(name)
                    for loc in REGIONS
                ):
                    continue
        text = normalized(text)
        if len(matched) <= 2 and not h.get("post"):
            if not any(_match(text, a) for a in terms if len(a) > 2) and not re.search(
                re.escape(r.key(matched))
                + r"(?:公司|集团|公寓|科技|品牌|网络|面试|面经|入职|加班|工作|招聘|租房|押金|中介|离职|欠薪|职场|游戏|互娱|直租|人力资源)",
                text,
            ):
                continue
        if re.search(
            re.escape(normalized(matched)) + r"[\u4e00-\u9fff]{0,14}分公司", text
        ):
            continue
        if re.search(
            re.escape(normalized(matched))
            + r"[\u4e00-\u9fff]{0,12}(?:有限公司|有限责任公司)",
            text,
        ) and not LEGAL.search(matched):
            continue
        safe = free.hit(
            cards.scrub(h["title"]), h["href"], cards.scrub(h.get("body", ""))
        )
        safe.update(
            aliasMatch=matched,
            exact=False,
            categorySource=platform,
            post=bool(h.get("post")),
            indirect=True,
        )
        out.append(safe)
    return out


def _related_posts(report, terms):
    name = report["name"]
    if (
        not re.match(
            "湖南|长沙|株洲|湘潭|衡阳|邵阳|岳阳|常德|张家界|益阳|郴州|永州|怀化|娄底|湘西",
            name,
        )
        or not terms
    ):
        return [], []
    seen = {u for h in report.get("items", []) for u in [h["href"], *h.get("also", [])]}
    area, base, core = split_name(name, (report.get("profile") or {}).get("fields", {}))
    selected = list(
        dict.fromkeys(
            [t for t in [core, base, *terms] if t in terms and t != report.get("alias")]
        )
    )[:2]
    jobs = [
        (portal, t, r.pool.submit(cards.search_posts, t, portal))
        for portal in cards.PORTALS
        for t in selected
    ]
    result = []
    audit = []
    pages = {}
    for portal, t, job in jobs:
        entry = dict(
            engine="红网 · " + portal,
            terms=[t],
            words=["公开留言"],
            ok=False,
            count=0,
            leads=0,
        )
        audit.append(entry)
        try:
            links = job.result()
            entry.update(ok=True)
            for url in links:
                if url in seen or len(pages) >= 12:
                    continue
                seen.add(url)
                pages[url] = (entry, r.pool.submit(cards.read_post, name, url, terms))
        except FAILURES:
            pass
    fingerprints = set()
    for entry, job in pages.values():
        try:
            hit = job.result()
            if not hit:
                continue
            key = hit.pop("fingerprint", hit["href"])
            if key in fingerprints:
                continue
            fingerprints.add(key)
            rows = _named([hit], name, terms, entry["engine"])
            for h in rows:
                entry["count" if h["exact"] else "leads"] += 1
                result.append(h)
        except FAILURES:
            entry["partial"] = True
    return result, audit


def employer(name, term):
    # Only follow a numeric employer id listed for the exact legal entity.
    root = "https://www.jobui.com"
    doc = free.html(r.fetch(root + "/cmp", {"keyword": term, "area": "全国"}))
    if not doc.select("a.company-name[href]") and not re.search(
        "0 条结果|没有找到", doc.get_text(" ", strip=True)
    ):
        raise ValueError("公司列表未读取")
    for a in doc.select("a.company-name[href]")[:20]:
        path = a["href"]
        if r.key(a.get_text("", strip=True)) != r.key(name) or not re.fullmatch(
            r"/company/[0-9]{3,12}/", path
        ):
            continue
        profile = free.html(r.fetch(root + path))
        if not profile.title or r.key(name) not in r.key(profile.title.get_text()):
            raise ValueError("企业页面未读取")
        text = profile.get_text(" ", strip=True)
        rows = []
        summary = re.search(r"公司概况 (.{4,190}?)全称[：:]\s*" + re.escape(name), text)
        if summary:
            rows.append(
                free.hit(
                    name + " · 职友集企业概况",
                    root + path,
                    cards.scrub(summary[1])
                    + "。网站估算，仅作背景参考，不是员工评价。",
                )
            )
        jobs = path + "jobs/"
        if not profile.find("a", href=jobs):
            return rows
        try:
            page = free.html(r.fetch(root + jobs))
        except FAILURES:
            if rows:
                return rows
            raise
        for para in page.select("p"):
            snippet = para.get_text("", strip=True)
            if (
                r.key(snippet).startswith(r.key(name) + "最新招聘")
                and "职位" in snippet
            ):
                rows.append(
                    free.hit(
                        name + " · 职友集招聘样本",
                        root + jobs,
                        cards.scrub(snippet)[:230]
                        + " 招聘平台样本，不代表实际在招人数或员工评价。",
                    )
                )
                break
        return rows
    return []


def regional_news(q):
    data = json.loads(
        r.fetch(
            "https://front-web.rednet.cn/content/red/search/new/1/20",
            dict(
                s="",
                q=q,
                searchType=1,
                searchCategory=2,
                orderType=2,
                timeType=3,
                pageSize=20,
                pageNum=1,
            ),
        )
    )

    def extract(s):
        return re.sub(r"<[^>]*>", "", s or "")

    return [
        free.hit(
            extract(row["title"]),
            row["contentUrl"],
            (row.get("publishTime") or "")[:10]
            + " "
            + extract(row.get("heightSummary")),
        )
        for row in data["list"][:20]
        if r.safe_url(row.get("contentUrl", ""))
        and re.fullmatch(r"/content/[0-9/]+\.html", urlsplit(row["contentUrl"]).path)
    ]


def scan(report, priority, plan, *, platforms_only=False):
    end = time.monotonic() + 25 if platforms_only else None
    name = report["name"]
    chosen = choose(report, priority)
    terms = [a["name"] for a in chosen]
    queries = list(dict.fromkeys([name, *terms]))
    jobs = []
    geo, base, core = split_name(name, (report.get("profile") or {}).get("fields", {}))
    term = (
        geo + core
        if geo + core in terms
        else next((t for t in terms if len(t) >= 3), name)
    )
    fields = (report.get("profile") or {}).get("fields") or {}
    address = str(fields.get("注册地址") or fields.get("登记机关") or "")
    area = re.match(
        r"^(?:湖南省?)?(?:[\u4e00-\u9fff]{2,4}市)?([\u4e00-\u9fff]{1,5}?[县区市])",
        address,
    )
    if (
        not platforms_only
        and area
        and (
            "湖南" in address
            or name.startswith(("湖南", "长沙", "常德", "株洲", "湘潭", "岳阳"))
        )
    ):
        local = base if base in terms else term
        for w in ["见习", "招聘", "劳动争议"]:
            jobs.append(
                (
                    "红网新闻",
                    [local],
                    [area[1], w],
                    None,
                    r.pool.submit(regional_news, " ".join([local, area[1], w])),
                )
            )
    if not platforms_only:
        jobs.append(
            (
                "职友集",
                [term],
                ["企业概况", "招聘样本"],
                None,
                r.pool.submit(employer, name, term),
            )
        )

    def submit(label, ns, words, domain="", web=False):
        prefix = "site:" + domain + " " if domain else ""
        anchor = (
            ns[0]
            if len(ns) == 1
            else "(" + " OR ".join('"' + t + '"' for t in ns) + ")"
        )
        q = (prefix + anchor + " " + " ".join(words)).strip()
        alternate = None
        if domain or label == "全网补查":
            backup = (
                "yahoo"
                if web in ("360", True, "toutiao", "google_news")
                else "naver"
                if web is False
                else True
            )
            if domain and web == "toutiao":
                web, backup = "yahoo", "naver"
            if domain and web == "360":
                web, backup = "naver", "yahoo"
            alternate = (backup, q)
        future = (r.pool.submit(search_limits.within_budget, end, _fetch_group, q, web, alternate)
                  if end else r.pool.submit(_fetch_group, q, web, alternate))
        jobs.append((label, ns, words, web, future))

    # Prefer one short expression per engine. Do not combine every candidate and
    # every risk term into one query, which some engines reduce to the city name.
    focused = next(
        (a["name"] for a in chosen if a.get("preferred") and len(a["name"]) >= 3), term
    )
    brand = next(
        (
            a["name"]
            for a in chosen
            if a["kind"] in ("品牌名", "补充名称") and a["name"] != focused
        ),
        None,
    )
    context = " ".join(
        str(fields.get(k, "")) for k in ("国标行业", "所属行业", "经营范围")
    )
    housing = bool(
        re.search(
            "房地产中介|房地产经纪|住房租赁|长租公寓|房屋租赁|短租长签|退押金",
            context
            + " "
            + name
            + " ".join(
                h["title"]
                for h in report.get("items", [])
                if h.get("post") and h.get("exact")
            ),
        )
    )
    topic = brand or (base if base in terms and len(base) >= 3 else focused)
    historical = next((a["name"] for a in chosen if a["kind"] == "曾用名"), "")
    for label, (domain, w1, w2) in PLATFORMS.items():
        submit(label, [name], [], domain, web="toutiao")
        if platforms_only:
            submit(label, [name], [], domain, web=True)
            if focused != name:
                submit(
                    label, [focused], ["租房" if housing else "面试"], domain, web=False
                )
        submit(label, [focused], [w1] if focused == name else [], domain, web="360")
        submit(
            label,
            [topic],
            [w2 if label in ("知乎", "脉脉") else "押金" if housing else w1],
            domain,
            web=True,
        )
        if historical and historical not in (name, focused, topic):
            submit(label, [historical], [], domain, web="toutiao")
        rest = [t for t in queries if t not in (name, focused, topic, historical)]
        for i in range(0, len(rest), 3):
            submit(label, rest[i : i + 3], [], domain, web=False)
    if platforms_only:
        # Independent web-wide searches must not inflate the four platform counts.
        for via, subject, words in [
            ("so_mobile", name, []),
            ("baidu_mobile", name, []),
            ("news360", name, []),
            ("yahoo", name, []),
            ("naver", focused, ["面试"]),
            ("yahoo", focused, ["员工评价"]),
            ("news360", focused, ["投诉"]),
            ("toutiao", focused, ["退押金" if housing else "投诉"]),
            ("yahoo", topic, ["面试经历"]),
            ("toutiao", focused, ["入职", "工作体验"]),
            ("naver", brand or focused, ["离职", "避雷"]),
            (True, name, ["员工评价"]),
            (False, focused, ["离职", "加班"]),
            ("google_news", name, ["投诉", "OR", "曝光", "OR", "欠薪"]),
        ]:
            submit("全网补查", [subject], words, web=via)
        if historical:
            submit("全网补查", [historical], ["投诉"], web="news360")
            submit("全网补查", [historical], ["员工评价"], web="toutiao")
        return chosen, *_collect(jobs, name, terms, deadline=end)
    for i, batch in enumerate([terms[j : j + 3] for j in range(0, len(terms), 3)]):
        submit("别名检索", batch, ["员工评价", "面试", "避雷", *plan[0][:1]], web=True)
        submit("别名检索", batch, ["投诉", "曝光", "维权", *plan[1][:1]])
    rows, audit = _related_posts(report, terms)
    more, checks = _collect(jobs, name, terms)
    return chosen, rows + more, audit + checks


def repair_failed(audit, name, terms, deadline=None):
    """After the whole batch has settled, resubmit only unresolved groups once.
    Rebuild scopes from trusted platform names, never from returned URLs.
    """
    jobs = []
    waiting = []
    unique = {}
    for entry in audit:
        if entry.get("ok") or entry.get("repair") or entry.get("via") == "站内公开页":
            continue
        label = entry["engine"]
        ns = entry.get("terms") or [name]
        words = entry.get("words", [])
        scope = PLATFORMS.get(label)
        anchor = (
            ns[0]
            if len(ns) == 1
            else "(" + " OR ".join('"' + x + '"' for x in ns) + ")"
        )
        q = (
            ("site:" + scope[0] + " " if scope else "") + anchor + " " + " ".join(words)
        ).strip()
        # Public search indexes only. Respect per-source cooldowns in guarded().
        providers = (
            ("naver", True, False, "yahoo")
            if scope
            else ("news360", "naver", True, "yahoo")
        )
        previous = {entry.get("via"), entry.get("fallback")}
        choices = [x for x in providers if engines.NAMES[x] not in previous]
        primary = choices[0]
        backup = (choices[1], q) if len(choices) > 1 else None
        key = (q, primary, backup)
        if key not in unique:
            unique[key] = (r.pool.submit(search_limits.within_budget, deadline, _fetch_group, q, primary, backup)
                           if deadline else r.pool.submit(_fetch_group, q, primary, backup))
        jobs.append((label, ns, words, primary, unique[key]))
        waiting.append(entry)
    if not jobs:
        return []
    rows, checks = _collect(jobs, name, terms, repair=False)
    for entry, check in zip(waiting, checks):
        entry["repair"] = dict(
            originalError=entry.get("error") or "未读取",
            via=check.get("via"),
            fallback=check.get("fallback"),
            firstError=check.get("firstError"),
            ok=check["ok"],
            error=check.get("error"),
        )
        entry.pop("error", None)
        entry.update(
            {
                k: v
                for k, v in check.items()
                if k
                not in (
                    "engine",
                    "terms",
                    "words",
                    "via",
                    "fallback",
                    "retryQuery",
                    "firstError",
                )
            }
        )
    return [dict(h, recovered=True) for h in rows]


def recovery_stats(audit):
    retried = [a for a in audit if a.get("repair")]
    return dict(
        attempted=len(retried),
        read=sum(a["ok"] for a in retried),
        matched=sum(bool(a.get("count") or a.get("leads")) for a in retried),
        unresolved=sum(not a["ok"] for a in audit),
    )


def _platform_cards(raw, label, name, terms, source):
    """Capture the public index text before applying any company/topic threshold."""
    if label not in PLATFORMS:
        return []
    rows = []
    for h in raw:
        url = r.safe_url(h.get("href", ""))
        if (
            not url
            or not platform_hit(url, PLATFORMS[label][0])
            or r.search_navigation(url)
        ):
            continue

        def scrub(value):
            return cards.scrub(
                re.sub(
                    r"(?i)https?://\S+|[\w.+-]+@[\w.-]+\.\w+|(?:\+?86[- ]?)?1[3-9](?:[- ]?\d){9}(?!\d)",
                    "[已隐藏]",
                    str(value or ""),
                )
            )

        title, body = scrub(h.get("title"))[:220], scrub(h.get("body"))[:470]
        text = title + "。" + body
        alias = next(
            (
                t
                for t in sorted(set([name, *terms]), key=len, reverse=True)
                if _match(text, t)
            ),
            "",
        )
        passed = _named([h], name, terms, label)
        reason = (
            ("全称通过" if passed[0]["exact"] else "别名通过")
            if passed
            else (
                "无可用文字"
                if not title and not body
                else "未发现名称"
                if not alias
                else "缺少讨论词"
                if not DISCUSSION.search(normalized(text))
                else "主体或简称校验未通过"
            )
        )
        rows.append(
            dict(
                href=url,
                title=title,
                body=body,
                platform=label,
                via=h.get("indexSource") or source,
                rule=reason,
                anchor=alias,
                passed=bool(passed),
            )
        )
    return rows


def _collect(jobs, name, terms, repair=True, deadline=None):
    rows, audit = [], []
    for label, ns, words, web, job in jobs:
        entry = dict(
            engine=label,
            terms=ns,
            words=words,
            via=engines.NAMES.get(web, "站内公开页"),
            ok=False,
            count=0,
            leads=0,
        )
        audit.append(entry)
        try:
            if web is None:
                raw = job.result()
            else:
                raw, details = job.result()
                if details:
                    entry.update(details)
                prior = entry.pop("priorCards", [])
                if raw is None and not prior:
                    continue
                if prior:
                    if raw is None:
                        entry["refineError"] = entry.pop("error", "未读取")
                    raw = prior + (raw or [])
            entry["returned"] = len(raw)
            entry["cards"] = _platform_cards(
                raw, label, name, terms, entry.get("fallback", entry["via"])
            )
            valid = _named(raw, name, terms, label)
            entry["ignored"] = len(raw) - len(valid)
            entry["unmatched"] = bool(raw and not valid)
            # An index may ignore a site filter and return unrelated domains.
            scoped = label not in PLATFORMS or any(
                platform_hit(x["href"], PLATFORMS[label][0]) for x in raw
            )
            entry.update(
                ok=True,
                scoped=scoped,
                scopedLinks=sum(
                    platform_hit(x["href"], PLATFORMS[label][0]) for x in raw
                )
                if label in PLATFORMS
                else 0,
                count=sum(h["exact"] for h in valid),
                leads=sum(not h["exact"] for h in valid),
            )
            raw_sources = {
                h["href"]: h["indexSource"] for h in raw if h.get("indexSource")
            }
            rows.extend(
                dict(
                    h,
                    via=raw_sources.get(h["href"], entry.get("fallback", entry["via"])),
                )
                for h in valid
            )
        except FAILURES as exc:
            entry["error"] = engines.reason(exc)
    if repair:
        rows.extend(repair_failed(audit, name, terms, deadline))
    return rows, audit
