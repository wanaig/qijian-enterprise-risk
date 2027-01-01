"""Bounded live reads of Hunan science bureau admission lists, without a local corpus."""

import re
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from urllib.parse import urljoin

import pypdfium2 as pdf
import research as r
from bs4 import BeautifulSoup

ROOT = "https://kjt.hunan.gov.cn/kjt/xxgk/tzgg/tzgg_1/"
PATH = re.compile(
    r"(?:index(?:_\d+)?\.html|20\d{4}/(?:t20\d{6}_\d+\.html|\d+/files/[0-9a-fA-F]{32}\.pdf))"
)
PDF_LOCK = Lock()
LABEL = "湖南省科技厅 · 入库名单原文"
TERRITORY = (
    r"^(?:湖南|长沙|株洲|湘潭|衡阳|邵阳|岳阳|常德|张家界|益阳|郴州|永州|怀化|娄底|湘西)"
)


def allowed(url):
    return url.startswith(ROOT) and bool(PATH.fullmatch(url[len(ROOT) :]))


def fetch(url):
    if not allowed(url):
        raise ValueError("超出公告目录")
    exe = shutil.which("curl")
    if not exe:
        raise OSError("缺少 curl")
    return subprocess.run(
        [
            exe,
            "-q",
            "--proto",
            "=https",
            "--silent",
            "--fail",
            "--max-time",
            "6",
            "--max-filesize",
            "8000000",
            url,
        ],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=8,
    ).stdout


def links(url):
    doc = BeautifulSoup(fetch(url), "html.parser", from_encoding="utf-8")
    for link in doc.select("a[href]"):
        u = urljoin(url, link["href"])
        if allowed(u):
            yield u, r.clean(link.get_text("", strip=True))


def match_row(text, name):
    # Only an entire numbered row. The admission ID is not a business registration number.
    for line in text.splitlines():
        m = re.fullmatch(
            r"[\d,，]+\s+(.+?)\s+(20\d{2}43\d{4}[A-Z]\d{7})", r.clean(line)
        )
        if m and r.key(m[1]) == r.key(name):
            return m[2]


def scan(data, name, deadline):
    if not data.startswith(b"%PDF-") or len(data) > 8000000:
        raise ValueError()
    with PDF_LOCK, pdf.PdfDocument(data) as doc:
        if len(doc) > 800:
            raise ValueError()
        for i in range(len(doc)):
            if time.monotonic() > deadline:
                raise TimeoutError()
            pg = doc[i]
            try:
                tp = pg.get_textpage()
                try:
                    code = match_row(tp.get_text_bounded(), name)
                finally:
                    tp.close()
            finally:
                pg.close()
            if code:
                return i + 1, code


def query(name):
    if not re.match(TERRITORY, name):
        return None
    deadline = time.monotonic() + 40
    notices = {}
    found = []
    checked = 0
    failed = 0
    errors = (
        ValueError,
        OSError,
        subprocess.SubprocessError,
        pdf.PdfiumError,
        RuntimeError,
        IndexError,
    )

    def listing(suffix):
        for attempt in range(2):
            if time.monotonic() >= deadline - 10:
                break
            try:
                return list(links(ROOT + "index" + suffix + ".html"))
            except subprocess.CalledProcessError as exc:
                if exc.returncode != 28 or attempt:
                    break
            except errors:
                break
        return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        for page in pool.map(listing, ("", "_2", "_3", "_4", "_5")):
            if page is None:
                failed += 1
                continue
            for url, title in page:
                if re.search(
                    r"公布湖南省20\d\d年第.+?批入库科技型中小企业名单", title
                ) and url.endswith(".html"):
                    notices[url] = title
    for url, title in sorted(notices.items(), reverse=True)[:6]:
        if time.monotonic() > deadline:
            failed += 1
            break
        try:
            target = next(
                (
                    u
                    for u, t in links(url)
                    if u.endswith(".pdf") and "入库科技型中小企业" in t
                ),
                None,
            )
            if not target:
                failed += 1
                continue
            time.sleep(0.25)
            match = scan(fetch(target), name, deadline)
            checked += 1
            if match:
                num, code = match
                found.append(
                    dict(
                        href=target + "#page=" + str(num),
                        title=title,
                        body=f"{name} · 入库编号 {code} · PDF 第 {num} 页。仅表示该批次入库。",
                        host="kjt.hunan.gov.cn",
                        notice=url,
                        admission=code,
                    )
                )
        except errors:
            failed += 1
        time.sleep(0.25)
    return (
        LABEL,
        found,
        f"已核对 {checked} 份名单，未读取 {failed} 项" if checked else "未能读取名单",
    )
