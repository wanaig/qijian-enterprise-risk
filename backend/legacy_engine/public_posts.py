"""Anonymous, public HTML only. Allowlisted page templates; no accounts or redirects."""

import re
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

import public_cards
import requests
import research as r
import search_limits
import social_search as social
from bs4 import BeautifulSoup

SEARCH = {
    "小红书": ("https://www.xiaohongshu.com/search_result/", "keyword", {}),
    "知乎": ("https://www.zhihu.com/search", "q", {"type": "content"}),
    "脉脉": ("https://maimai.cn/web/search_center", "query", {"type": "feed"}),
    "黑猫投诉": ("https://tousu.sina.com.cn/index/search/", "keywords", {}),
}
LIMITS = {k: search_limits.Provider(1.1, 40) for k in SEARCH}
MAX_PAGES = 32
MAX_BYTES = 3_500_000


class Unavailable(ValueError):
    pass


def canonical(label, url):
    """Build the destination afresh. Never forward arbitrary query parameters."""
    if not isinstance(url, str) or not r.safe_url(url):
        return ""
    u = urlsplit(url)
    if u.scheme != "https" or u.netloc != u.hostname:
        return ""
    path = u.path.rstrip("/")
    host = u.hostname
    if label == "脉脉" and host == "maimai.cn":
        if path == "/article/detail":
            qs = parse_qs(u.query)
            if len(qs.get("fid", [])) != 1 or not re.fullmatch(
                r"\d{1,24}", qs["fid"][0]
            ):
                return ""
            args = {"fid": qs["fid"][0]}
            if "efid" in qs:
                if len(qs["efid"]) != 1 or not re.fullmatch(
                    r"[\w-]{1,80}", qs["efid"][0], re.ASCII
                ):
                    return ""
                args["efid"] = qs["efid"][0]
            return "https://maimai.cn/article/detail?" + urlencode(args)
        if re.fullmatch(r"/article/[\w-]{6,85}", path, re.ASCII):
            return "https://maimai.cn" + path
    if label == "知乎":
        if host == "zhuanlan.zhihu.com" and re.fullmatch(r"/p/\d{1,23}", path):
            return "https://zhuanlan.zhihu.com" + path
        if host in ("www.zhihu.com", "zhihu.com") and re.fullmatch(
            r"/question/\d{1,23}(?:/answer/\d{1,23})?", path
        ):
            return "https://www.zhihu.com" + path
    if label == "小红书" and host in ("www.xiaohongshu.com", "xiaohongshu.com"):
        match = re.fullmatch(
            r"/(?:explore|discovery/item|search_result)/([a-f0-9]{24})", path, re.I
        )
        if match:
            return "https://www.xiaohongshu.com/explore/" + match[1]
    if (
        label == "黑猫投诉"
        and host == "tousu.sina.com.cn"
        and re.fullmatch(r"/complaint/view/\d{4,24}", path)
    ):
        return "https://tousu.sina.com.cn" + path + "/"
    return ""


def _read(url, *, accept="text/html,application/xhtml+xml"):
    # Per-request sessions deliberately do not inherit .netrc, proxies or site cookies.
    with requests.Session() as client:
        client.trust_env = False
        with client.get(
            url,
            headers={
                "User-Agent": "Qijian/1.0 (public company research)",
                "Accept": accept,
                "Accept-Language": "zh-CN,zh;q=0.9",
            },
            stream=True,
            timeout=(3.5, 6),
            allow_redirects=False,
        ) as response:
            code = response.status_code
            if 300 <= code < 400:
                location = response.headers.get("Location", "")
                if re.search(r"signin|passport|login|sso/", location, re.I):
                    raise Unavailable("跳转登录")
                raise Unavailable("页面重定向")
            if code == 401:
                raise Unavailable("要求登录")
            if code == 403:
                raise Unavailable("拒绝访问 403")
            response.raise_for_status()
            if response.headers.get("Content-Type", "").split(";")[
                0
            ].strip().lower() not in accept.split(","):
                raise Unavailable("未返回网页")
            buf = bytearray()
            for block in response.iter_content(65536):
                if len(buf) + len(block) > MAX_BYTES:
                    raise Unavailable("页面过大")
                buf.extend(block)
            if not buf:
                raise Unavailable("空响应")
            return bytes(buf)


def document(label, url):
    raw = LIMITS[label].run(url, lambda: _read(url), r.Blocked)
    doc = BeautifulSoup(raw, "html.parser", from_encoding="utf-8")
    title = doc.title.get_text(strip=True) if doc.title else ""
    if re.search(
        r"安全验证|访问异常|验证码|captcha|安全中心|安全检测", title, re.I
    ) or doc.select_one("form[action*=captcha]"):
        raise Unavailable("要求验证")
    if re.search(
        r"^(登录|请登录|帐号登录|账号登录|知乎登录|微博登录|登录注册|访问受限)", title
    ):
        raise Unavailable("要求登录")
    return doc


def search(label, term):
    base, key, other = SEARCH[label]
    doc = document(label, base + "?" + urlencode({key: term, **other}))
    urls = []
    for a in doc.select("a[href]"):
        url = canonical(label, urljoin(base, a["href"]))
        if url and url not in urls:
            urls.append(url)
        if len(urls) >= MAX_PAGES:
            break
    if urls:
        return urls, "已返回帖子链接"
    text = doc.get_text(" ", strip=True)
    if re.search("登录后(?:可|才能|查看|搜索)|请先登录|请登录后", text):
        raise Unavailable("要求登录")
    if re.search("暂无相关|未找到相关|没有找到相关|没有搜到|无相关结果", text):
        return [], "未找到相关结果"
    return [], "未返回公开结果列表"


CONTENT = {
    "脉脉": "#__next .break-words, .article-content, article",
    "知乎": ".Post-RichTextContainer, .RichContent-inner .RichText, .AnswerItem .RichText, .QuestionRichText, article .RichText",
    "小红书": "#detail-desc, .note-content .desc, .note-text, article .note-content",
    "黑猫投诉": ".ts-deta-show, .ts-deta-bb, .complaint-content, .complaint_detail, .ts-content, .detail-content",
}


def detail(doc, label):
    for x in doc.select(
        "script,style,noscript,footer,nav,aside,.recommend,.comments,.CommentList,.related,.author-info,form"
    ):
        x.decompose()
    title = (
        doc.select_one("h1,.note-content .title,#detail-title,.ts-deta-title")
        or doc.title
    )
    title = title.get_text(" ", strip=True) if title else ""
    parts = []
    for node in doc.select(CONTENT[label]):
        value = node.get_text(" ", strip=True)
        if value and not any(value in v for v in parts):
            parts.append(value)
    body = "\n".join(parts).strip()
    if re.search(
        "登录后查看全文|登录后继续阅读|登录后查看完整|请登录后查看|打开APP查看全文",
        body or doc.get_text("", strip=True),
        re.I,
    ):
        raise Unavailable("正文要求登录或客户端")
    if len(body) < 10 or body == title:
        raise Unavailable("无可解析正文")
    return title, body


def clean(text):
    return public_cards.scrub(
        re.sub(
            r"(?i)https?://\S+|[\w.+-]+@[\w.-]+\.\w+|(?:微信|电话|手机|qq)[号:：\s]*[\w-]{5,}|1[3-9](?:[- ]?\d){9}",
            "[已隐藏]",
            text,
        )
    )


def analyze(label, url, title, body, name, aliases):
    # Scan the whole readable body. Store only a small context around a match.
    text = r.key(body)
    normal = social.normalized(body)
    terms = sorted(set([name, *aliases]), key=len, reverse=True)
    matched = next((t for t in terms if len(t) >= 2 and social._match(normal, t)), "")
    if not matched:
        matched = next(
            (t for t in terms if len(t) >= 2 and social._match(title, t)), ""
        )
    full = r.key(name)
    exact = bool(full in text or full in r.key(title)) and not re.search(
        re.escape(full) + r"[\u4e00-\u9fff]{0,12}分公司", text + "。" + r.key(title)
    )
    if exact:
        matched = name
    pos = text.find(r.key(matched)) if matched else -1
    if pos < 0 and matched:
        pos = normal.find(social.normalized(matched))
    start = max(0, pos - 85)
    excerpt = clean(re.sub(r"\s+", "", body)[start : start + 460])
    return dict(
        platform=label,
        host=urlsplit(url).hostname,
        href=url,
        title=clean(title)[:210] or "公开帖子",
        body=excerpt,
        length=len(body),
        anchor=matched,
        exact=exact,
        bodyMatch=bool(matched and pos >= 0),
        via="匿名公开正文",
        passed=exact,
        rule="全称出现" if exact else "名称待确认" if matched else "未发现名称",
        indirect=True,
        origin="平台公开正文",
        context="匿名读取的公开帖子节选，内容和身份未经核实",
    )


def reason(exc):
    if isinstance(exc, (Unavailable, search_limits.Pause)):
        return str(exc)[:60]
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        return "HTTP " + str(exc.response.status_code)
    if isinstance(exc, requests.Timeout):
        return "读取超时"
    if isinstance(exc, requests.RequestException):
        return "网络请求失败"
    return "页面格式无法识别"


def inspect(report, *, extend=False):
    name = report["name"]
    aliases = [h["name"] for h in social.choose(report, [])]
    previous = report.get("publicPosts") or {}
    known = {key: {} for key in SEARCH}

    def add(h):
        for label in SEARCH:
            link = canonical(label, h.get("href"))
            if link:
                known[label][link] = max(
                    known[label].get(link, 0),
                    int(bool(h.get("passed") or h.get("anchor") or h.get("exact"))),
                )
                break

    for h in [*report.get("items", []), *report.get("priorMentions", [])]:
        add(h)
    for key in (
        "platformIndex",
        "searchTrail",
        "freeTrail",
        "platformReplay",
        "repairTrail",
    ):
        trail = report.get(key) or {}
        for rd in trail.get("rounds", []):
            aliases.extend(
                i["term"] for i in rd.get("ideas", []) if i["kind"] != "关键词"
            )
            aliases.extend(d["anchor"] for d in rd.get("directions", []))
        for a in trail.get("audit", []):
            for h in a.get("cards", []):
                add(h)
        for h in [*trail.get("items", []), *trail.get("leads", [])]:
            add(h)
    terms = [name]
    short = next((a for a in aliases if a != name and len(a) >= 3), "")
    if short:
        terms.append(short)
    deadline = time.monotonic() + 68

    def one(label):
        prior = (
            next((a for a in previous.get("audit", []) if a["engine"] == label), None)
            if extend
            else None
        )
        urls = known[label]
        searches = []
        docs = []
        errors = []
        if prior:
            searches = prior["searches"]
            docs = prior["cards"][:]
            for href in prior.get("discovered", []):
                urls[href] = 2
            errors = prior["errors"][:]
        else:
            for term in terms:
                try:
                    found, status = search(label, term)
                    for href in found:
                        urls[href] = 2
                    searches.append(dict(term=term, status=status, count=len(found)))
                    if not found and status != "未找到相关结果":
                        break
                except (ValueError, requests.RequestException) as exc:
                    searches.append(dict(term=term, status=reason(exc), count=0))
                    break
        seen = {a["href"] for a in [*docs, *errors]}
        paused = prior.get("paused", "") if prior else ""
        fresh = sorted((u for u in urls if u not in seen), key=lambda u: -urls[u])
        for href in fresh:
            if paused:
                break
            if len(docs) + len(errors) >= MAX_PAGES:
                paused = "达到单平台读取上限"
                break
            if time.monotonic() > deadline:
                paused = "达到本次读取时限"
                break
            try:
                title, body = detail(document(label, href), label)
                docs.append(analyze(label, href, title, body, name, aliases))
            except (ValueError, requests.RequestException) as exc:
                error = reason(exc)
                errors.append(dict(href=href, error=error))
                if (
                    re.search("登录|验证|拒绝|429|暂停|请求上限|503", error)
                    or len(errors) >= 3
                ):
                    paused = error
        return dict(
            engine=label,
            searches=searches,
            discovered=[u for u in urls if urls[u] == 2],
            candidates=len(urls),
            read=len(docs),
            errors=errors,
            paused=paused,
            skipped=max(0, len(urls) - len(docs) - len(errors)),
            cards=docs,
            count=sum(h["exact"] for h in docs),
            leads=sum(bool(h["anchor"]) and not h["exact"] for h in docs),
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        audit = list(pool.map(one, SEARCH))
    items = [
        dict(h, id=7001 + i)
        for i, h in enumerate(h for a in audit for h in a["cards"] if h["exact"])
    ]
    return dict(
        ts=int(time.time()),
        audit=audit,
        items=items,
        candidates=sum(a["candidates"] for a in audit),
        read=sum(a["read"] for a in audit),
        failed=sum(len(a["errors"]) for a in audit),
        skipped=sum(a["skipped"] for a in audit),
        exact=len(items),
        leads=sum(a["leads"] for a in audit),
    )
