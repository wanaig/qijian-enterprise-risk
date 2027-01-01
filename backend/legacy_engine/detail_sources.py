"""Fresh, anonymous, narrowly scoped searches for attributable details."""

import re
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, urljoin

import disclosures
import free_sources as free
import insight
import public_posts as posts
import regional_lists
import requests
import research as r
import social_search as social
from bs4 import BeautifulSoup

COURT = "https://pccz.court.gov.cn/pcajxxw/"
JOBS = "https://www.youjupin.cn"
PATHS = {
    k: "pcgg/ggxq?id="
    for k in (
        "案件公告",
        "其他公告",
        "拍卖公告",
        "招募投资人公告",
        "债权人会议公告",
        "招募管理人公告",
        "重整计划草案",
    )
}
PATHS.update(
    {
        "裁判文书": "pcws/wsxq?id=",
        "公开案件": "gkaj/gkajxq?id=",
        "债务人信息": "pczwr/zwrdh?id=",
        "预重整公告": "yczgg/ggxq?yczgg=",
    }
)


def page(url):
    doc = BeautifulSoup(posts._read(url), "html.parser", from_encoding="utf-8")
    if doc.title and re.search(
        "验证|受限|登录|访问异常|captcha", doc.title.get_text(), re.I
    ):
        raise posts.Unavailable("要求验证或登录")
    return doc


def text(el):
    return r.clean(el.get_text(" ", strip=True)) if el else ""


def evidence(label, title, url, body, **kw):
    return free.hit(
        title,
        url,
        posts.clean(body),
        kind=label,
        exact=True,
        indirect=True,
        context=kw.pop("context", "公开资料节选，未经独立核实"),
        **kw,
    )


def passage(body, name):
    m = re.search(re.escape(r.clean(name)) + r"(?![\u4e00-\u9fff]{0,12}分公司)", body)
    return body[max(0, m.start() - 80) : m.end() + 145] if m else ""


def court_text(detail):
    body = text(detail.select_one("#printDiv"))
    if body:
        return body
    frame = detail.select_one("#detail_content iframe[src]")
    if not frame:
        return ""
    path = frame["src"].partition("?file=")[2]
    if not re.fullmatch(
        r"https://pccz\.court\.gov\.cn/filedownloads/pcajxxw/\d{6}/(?:[a-zA-Z0-9]{32}/){2}[a-zA-Z0-9]{32}\.pdf(?:\?fn=[\w%+._-]{1,1400})?",
        path,
    ):
        return ""
    raw = posts._read(path, accept="application/pdf,application/octet-stream")
    if not raw.startswith(b"%PDF-"):
        return ""
    pdf = regional_lists.pdf
    pages = []
    try:
        with regional_lists.PDF_LOCK, pdf.PdfDocument(raw) as doc:
            for i in range(min(len(doc), 8)):
                pg = doc[i]
                try:
                    tp = pg.get_textpage()
                    try:
                        pages.append(tp.get_text_bounded()[:12000])
                    finally:
                        tp.close()
                finally:
                    pg.close()
    except pdf.PdfiumError:
        return ""
    return r.clean(" ".join(pages)).replace(" ", "")


def court(name, items, owners):
    with requests.Session() as client:
        client.trust_env = False
        params = dict(
            pageNum=1,
            search=name,
            fbrlx=None,
            fbr=None,
            ajlx=None,
            nrlb=None,
            fbkssj=None,
            fbjssj=None,
        )
        with client.post(
            COURT + "searchKey/gjsslb",
            json=params,
            timeout=(4, 9),
            allow_redirects=False,
            stream=True,
        ) as resp:
            resp.raise_for_status()
            raw = resp.raw.read(2000001, decode_content=True)
            if len(raw) > 2000000 or resp.status_code != 200:
                raise posts.Unavailable("未取得检索列表")
    doc = BeautifulSoup(raw, "html.parser", from_encoding="utf-8")
    q = doc.select_one("#gjz")
    links = doc.select("#gjsslb li a.fd-search-title")
    if (
        not q
        or r.key(q.get("value")) != r.key(name)
        or not links
        and "没有找到" not in text(doc)
    ):
        raise posts.Unavailable("无法确认检索结果")
    failed = 0
    for a in links[:5]:
        match = re.fullmatch(
            r"ckxq\('([^']+)','([a-fA-F0-9]{32})'\)",
            a.get("onclick", "").strip().rstrip(";"),
        )
        if not match or match[1] not in PATHS:
            failed += 1
            continue
        url = COURT + PATHS[match[1]] + match[2]
        time.sleep(0.4)
        try:
            detail = page(url)
        except social.FAILURES:
            failed += 1
            continue
        title = text(detail.select_one("#detail_content h2")) or text(a)
        try:
            body = court_text(detail)
        except social.FAILURES:
            body = ""
        if not body:
            failed += 1
            if passage(title, name):
                items.append(
                    evidence(
                        "法院公告提及",
                        title,
                        url,
                        "公告标题匹配全称，未读取到文书正文，未计入案号。",
                    )
                )
            continue
        excerpt = passage(body, name)
        if not excerpt:
            continue
        dt = text(a.find_parent("li").select_one(".fd-search-date"))
        role = re.search(
            r"(债务人|债权人|被申请人|申请人|管理人)\s*[:为]?\s*" + re.escape(name),
            excerpt,
        )
        # Only a unique case number and explicit party label qualify as a case.
        nums = set(disclosures.NUMBER.findall((title + body).replace(" ", "")))
        num = next(iter(nums)) if role and len(nums) == 1 else ""
        note = " · ".join(
            filter(None, [num, role[1] if role else "仅提及，角色不明", dt, excerpt])
        )
        items.append(
            evidence(
                "司法案件" if num else "法院公告提及",
                title,
                url,
                note,
                caseNo=num,
                role=role[1] if role else "",
            )
        )
    if failed:
        raise posts.Unavailable(f"前 {min(5, len(links))} 条中 {failed} 条未读到详情")
    return (
        f"全文检索 · 核对前 {min(len(links), 5)} 份公告" if links else "全文检索未命中"
    )


def jobs(name, items, owners):
    doc = page(JOBS + "/enterprise?keyword=" + quote(name))
    links = doc.select('a[href^="/enterprise/detail/"] h3')
    if not links and not re.search(r"共找到\s*0\s*家企业", text(doc)):
        raise posts.Unavailable("未识别企业列表")
    for h in links:
        path = h.find_parent("a")["href"]
        if r.key(text(h)) != r.key(name) or not re.fullmatch(
            r"/enterprise/detail/\d+", path
        ):
            continue
        d = page(JOBS + path)
        if r.key(text(d.select_one("h1"))) != r.key(name):
            raise posts.Unavailable("企业页名称不一致")
        for a in d.select('a[href^="/review/detail/"],a[href^="/interview/detail/"]')[
            :24
        ]:
            m = re.fullmatch(r"/(review|interview)/detail/\d+", a["href"])
            body = text(a.select_one("p"))
            if not m or len(body) < 5 or re.search(r"登录后|登录查看|暂无点评", body):
                continue
            if m[1] == "review" and not any(
                v in ("前员工", "在职员工", "现员工", "已离职", "在职", "离职员工")
                for v in a.stripped_strings
            ):
                continue
            label = "员工点评" if m[1] == "review" else "面试经历"
            items.append(
                evidence(
                    label,
                    name + " · " + label,
                    JOBS + a["href"],
                    body,
                    context="平台用户自述，身份与内容未核实",
                )
            )
        return "已核对企业公开点评区"
    return "未找到全称一致的企业页"


def labour(name, items, owners):
    root = "https://www.laodongfa.com/"
    d = page(root + "index.php?m=search&c=index&a=init&siteid=1&q=" + quote(name))
    rows = d.select(".search-con .sc-box")
    if not rows and "暂无搜索内容数据" not in text(d):
        raise posts.Unavailable("未识别站内搜索结果")
    for row in rows[:15]:
        a = row.select_one("a.scMore[href]")
        title = text(row.select_one("h3"))
        body = text(row.select_one("p"))
        url = urljoin(root, a["href"]) if a else ""
        if (
            title
            and url.startswith(root)
            and r.safe_url(url)
            and passage(title + " " + body, name)
        ):
            items.append(evidence("劳动争议资料", title, url, body))
    return "已检索劳动争议资料"


def directory(name, items, owners, *, sq):
    root = (
        "https://so.11467.com/s?wd=" + quote(name) + "&t=co"
        if sq
        else "https://www.qiyes.com/directory?kw=" + quote(name)
    )
    d = page(root)
    rows = d.select("a.sou-co-name" if sq else "a.dy-item")
    if not rows and not re.search("没有找到|共找到\\s*0\\s*家企业|暂无相关", text(d)):
        raise posts.Unavailable("未识别企业目录")
    for a in rows:
        title = text(a).removesuffix("皇冠").strip() if sq else text(a.select_one("h3"))
        if r.key(title) != r.key(name):
            continue
        url = urljoin(root, a.get("href", ""))
        if not re.fullmatch(
            r"https://www\.11467\.com/qiye/\d+\.htm"
            if sq
            else r"https://[a-z0-9-]+\.qiyes\.com/?",
            url,
        ):
            continue
        doc = page(url)
        if r.key(text(doc.select_one("h1"))) != r.key(name):
            raise posts.Unavailable("详情页主体未核实")
        owners.extend(
            insight.member(who, role, pct, "", url)
            for who, role, pct in disclosures.holders(doc)
        )
        for case in disclosures.cases(doc, name):
            items.append(
                evidence("司法案件", name + " · " + case["caseNo"], url, **case)
            )
        return "已核对企业页股东及司法表格"
    return "目录无全称一致的企业页"


def gather(name):
    sources = {
        "全国企业破产重整案件信息网 · 全文": court,
        "快聘 · 员工点评": jobs,
        "劳动法苑 · 站内检索": labour,
        "顺企网 · 企业目录": lambda *args: directory(*args, sq=True),
        "启业网 · 企业目录": lambda *args: directory(*args, sq=False),
    }

    def one(label):
        items, owners = [], []
        try:
            status = sources[label](name, items, owners)
            ok = True
        except social.FAILURES as exc:
            status = posts.reason(exc)
            ok = False
        for h in items:
            h.update(engine=label, platform=label)
        return (
            dict(label=label, ok=ok, status=status, count=len(items) + len(owners)),
            items,
            owners,
        )

    with ThreadPoolExecutor(max_workers=5) as pool:
        return list(pool.map(one, sources))
