"""Public search result adapters. Never visit result links or login pages."""

import base64
import json
import re
import time
from threading import Lock
from urllib.parse import parse_qs, urlsplit

import free_sources as free
import public_cards
import requests
import research as r
import search_limits
from bs4 import BeautifulSoup, SoupStrainer

NAMES = {
    "so_mobile": "360移动搜索",
    "baidu_mobile": "百度移动搜索",
    "yahoo": "Yahoo! JAPAN",
    "naver": "Naver 网页",
    "360": "360搜索",
    "toutiao": "头条搜索",
    "news360": "360资讯",
    "google_news": "Google 新闻",
    True: "必应网页",
    False: "必应索引",
}
_gate = Lock()
_pause_until = 0.0


def target(href):
    """Only unwrap known search redirects locally, without following them."""
    for _ in range(2):
        try:
            u = urlsplit(href)
            host = u.hostname or ""
            qs = parse_qs(u.query)
            if u.path == "/search/jump" and host in ("", "so.toutiao.com"):
                href = qs.get("url", [""])[0]
            elif host == "article.zlink.toutiao.com":
                href = qs.get("h5_url", [""])[0]
            elif host in ("www.bing.com", "cn.bing.com") and u.path == "/ck/a":
                value = qs.get("u", [""])[0]
                if not value.startswith("a1"):
                    return ""
                href = base64.urlsafe_b64decode(value[2:] + "===").decode()
            else:
                break
        except (TypeError, ValueError, UnicodeError):
            return ""
    href = r.safe_url(href)
    return href if href and not r.search_navigation(href) else ""


def parse(raw, engine):
    if not raw or not raw.strip():
        raise ValueError("空响应")
    if len(raw) > 5_000_000:
        raise ValueError("响应过大")
    if re.search(
        "安全验证码|访问异常页面|请输入验证码以便|<title>[^<]{0,20}安全验证",
        raw[:9000].decode("utf8", "ignore"),
    ):
        raise r.Blocked("要求验证")
    rows = []
    if engine in ("so_mobile", "baidu_mobile"):
        # Both indexes expose the original URL in the public result card.
        # Never follow a click redirect or accept a related-search widget.
        if "百度安全验证".encode() in raw[:9000]:
            raise r.Blocked("要求验证")
        mobile360 = engine == "so_mobile"
        doc = BeautifulSoup(
            raw,
            "html.parser",
            from_encoding="utf8",
            parse_only=SoupStrainer(
                "div", attrs={"data-pcurl" if mobile360 else "data-log": True}
            ),
        )
        seen = set()
        for box in doc.select(
            ".res-list[data-pcurl]" if mobile360 else ".result[data-log]"
        )[:18]:
            try:
                href = (
                    box["data-pcurl"]
                    if mobile360
                    else json.loads(box["data-log"]).get("mu")
                )
            except (ValueError, AttributeError):
                continue
            title = box.select_one("h3,.res-title,.cosc-title")
            url = (
                target(href)
                if isinstance(href, str) and href.startswith(("https://", "http://"))
                else ""
            )
            if (
                not title
                or not url
                or url in seen
                or urlsplit(url).hostname
                in ("m.baidu.com", "m.so.com", "wappass.baidu.com")
            ):
                continue
            seen.add(url)
            heading = title.get_text("", strip=True)
            snippet = box.get_text("", strip=True).removeprefix(heading)
            rows.append(free.hit(heading, url, snippet))
    elif engine == "yahoo":
        doc = free.html(raw)
        for card in doc.select(".Algo")[:15]:
            a = card.select_one("a.sw-Card__titleInner[href]")
            title = a.select_one("h3") if a else None
            desc = card.select_one(".sw-Card__summary")
            if a and title and (url := target(a["href"])):
                rows.append(
                    free.hit(
                        title.get_text("", strip=True),
                        url,
                        desc.get_text("", strip=True) if desc else "",
                    )
                )
        if not rows and re.search(
            "一致する情報は見つかりませんでした|一致するウェブページは見つかりませんでした|該当するページが見つかりません|検索結果はありません",
            doc.get_text("", strip=True),
        ):
            return []
    elif engine == "naver":
        doc = BeautifulSoup(
            raw,
            "html.parser",
            from_encoding="utf-8",
            parse_only=SoupStrainer("a", href=True),
        )
        groups = {}
        for a in doc.select('a[data-heatmap-target=".link"][href],a.link_tit[href]')[
            :50
        ]:
            url = target(a["href"])
            text = a.get_text("", strip=True).removesuffix("새 창 열림").strip()
            if url and text and text not in groups.setdefault(url, []):
                groups[url].append(text)
        for url, parts in list(groups.items())[:16]:
            rows.append(free.hit(parts[0], url, " ".join(parts[1:3])))
        if not rows and "검색결과가 없습니다".encode() in raw:
            return []
    elif engine == "toutiao":
        # Ignore large embedded app state, popups and query suggestions.
        doc = BeautifulSoup(
            raw,
            "html.parser",
            from_encoding="utf-8",
            parse_only=SoupStrainer(
                ["div", "section", "article"],
                class_=re.compile(r"(?:^|\s)result-content(?:\s|$)"),
            ),
        )
        for box in doc.select(".result-content")[:18]:
            links = [
                a
                for a in box.select("a[href]")
                if a.get_text("", strip=True)
                and target(a["href"])
                and not r.host_in(
                    urlsplit(target(a["href"])).hostname or "",
                    ("zjurl.cn", "so.toutiao.com"),
                )
            ]
            if not links:
                continue
            a = links[0]
            url = target(a["href"])
            title = a.get_text("", strip=True)
            body = next(
                (
                    n.get_text("", strip=True)
                    for n in links[1:]
                    if target(n["href"]) == url and n.get_text("", strip=True) != title
                ),
                "",
            )
            if not body:
                desc = box.select_one(
                    ".abstract,.result-abstract,.summary,[data-testid=abstract]"
                )
                if desc:
                    body = desc.get_text("", strip=True)
            rows.append(free.hit(title, url, body))
        if (
            not rows
            and b"data-test-result-list" in raw
            and doc.select_one('.result-content[real-index="-1"]')
            and not any(
                x.get("real-index", "").isdigit() for x in doc.select(".result-content")
            )
            and "未找到相关结果".encode() not in raw
        ):
            raise ValueError("仅返回导航页")
        if not rows and (
            "未找到相关结果".encode() in raw
            or (
                b"data-test-result-list" in raw
                and "以下是来自".encode() in raw
                and not doc.select(".result-content")
            )
        ):
            return []
    elif engine == "news360":
        doc = free.html(raw)
        if doc.select_one(".nors"):
            return []
        for box in doc.select("#news li.res-list")[:18]:
            title = box.select_one("h3")
            desc = box.select_one(".summary")
            a = box.select_one("a[href]")
            url = target(box.get("data-url") or (a["href"] if a else ""))
            if url and title:
                rows.append(
                    free.hit(
                        title.get_text("", strip=True),
                        url,
                        desc.get_text("", strip=True) if desc else "",
                    )
                )
    elif engine == "360":
        rows = r.parse_results(raw, "360搜索", "平台检索")
        if not rows and free.html(raw).select_one("#main .nors,.res-no-result"):
            return []
    else:
        doc = free.html(raw)
        for box in doc.select("li.b_algo")[:12]:
            a = box.select_one("h2 a[href]")
            desc = box.select_one(".b_caption p, p")
            url = target(a["href"]) if a else ""
            if url:
                rows.append(
                    free.hit(
                        a.get_text("", strip=True),
                        url,
                        desc.get_text("", strip=True) if desc else "",
                    )
                )
        if not rows and doc.select_one(".b_no"):
            return []
    if not rows:
        raise ValueError("未识别结果列表")
    for row in rows:
        row["title"] = public_cards.scrub(row.get("title", ""))
        row["body"] = public_cards.scrub(row.get("body", ""))
    return rows


def search(query, engine):
    global _pause_until
    if engine == "360":
        with _gate:
            if time.monotonic() < _pause_until:
                raise r.Blocked("验证后暂停")
            try:
                return parse(r.fetch(r.SOURCES["360搜索"][0], {"q": query}), engine)
            except r.Blocked:
                _pause_until = time.monotonic() + 300
                raise
    if engine in (True, False, "yahoo", "naver", "so_mobile", "baidu_mobile"):
        m = re.fullmatch(r'(?:site:([\w.]+) )?([^"\s()]+)(?: (.*))?', query)
        if m:
            domain, subject, extra = m.groups()
            query = " ".join(
                x
                for x in (
                    '"' + subject + '"',
                    extra,
                    "site:" + domain if domain else "",
                )
                if x
            )
    if engine == "google_news":
        return free.search_rss(query, news=True)
    if engine is False:
        return free.search_rss(query)
    url, param = {
        "so_mobile": ("https://m.so.com/s", "q"),
        "baidu_mobile": ("https://m.baidu.com/s", "word"),
        "yahoo": ("https://search.yahoo.co.jp/search", "p"),
        "naver": ("https://search.naver.com/search.naver", "query"),
        "toutiao": ("https://so.toutiao.com/search", "keyword"),
        "news360": ("https://news.so.com/ns", "q"),
        True: ("https://cn.bing.com/search", "q"),
    }[engine]
    params = {param: query}
    if engine == "naver":
        params["where"] = "web"
    return parse(r.fetch(url, params), engine)


def reason(exc):
    if isinstance(exc, search_limits.Pause):
        return str(exc)
    if isinstance(exc, r.Blocked):
        return "验证后暂停" if str(exc) == "验证后暂停" else "要求验证"
    if isinstance(exc, requests.Timeout):
        return "请求超时"
    if isinstance(exc, requests.exceptions.SSLError):
        return "安全连接失败"
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        return "HTTP " + str(exc.response.status_code)
    if isinstance(exc, requests.RequestException):
        return "网络连接失败"
    if str(exc) in ("空响应", "响应过大", "未识别结果列表", "仅返回导航页"):
        return str(exc)
    return "返回格式异常"
