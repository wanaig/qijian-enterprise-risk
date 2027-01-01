"""GLEIF reference data and public government bulletin lists."""

import json
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin

import requests
import research as r
from bs4 import BeautifulSoup

LEI_API = "https://api.gleif.org/api/v1/lei-records"
USCC = re.compile(r"[0-9A-HJ-NPQRTUWXY]{18}", re.I)
LEI = re.compile(r"[A-Z0-9]{20}")
RELATIONS = {
    "direct-parent": "直接合并母公司",
    "ultimate-parent": "最终合并母公司",
    "direct-children": "直接并表子公司",
}


def records(name):
    code = USCC.fullmatch(name)
    label = "registeredAs" if code else "legalName"
    data = json.loads(
        r.fetch(
            LEI_API,
            {
                "filter[entity." + label + "]": name.upper() if code else name,
                "page[size]": 20,
            },
        )
    )
    return data["data"]


def ident(item):
    return r.clean(item["attributes"]["entity"]["legalName"]["name"])


def profile(name):
    is_code = bool(USCC.fullmatch(name))
    out = []
    for item in records(name):
        a = item["attributes"]
        e = a["entity"]
        n = ident(item)
        registered = e.get("registeredAs") or ""
        lei = a["lei"]
        if not LEI.fullmatch(lei) or item["id"] != lei or e["jurisdiction"] != "CN":
            continue
        if r.key(registered if is_code else n) != r.key(name):
            continue
        if not r.CORP.search(n):
            continue
        addr = e.get("legalAddress") or {}
        reg = a["registration"]
        f = {}
        if USCC.fullmatch(registered):
            f["统一社会信用代码"] = registered
        f["LEI 编码"] = lei
        f["LEI 记录状态"] = {
            "ISSUED": "已签发",
            "LAPSED": "未续期（不等于企业注销）",
        }.get(reg["status"], reg["status"])
        f["LEI 更新日期"] = (reg.get("lastUpdateDate") or "")[:10]
        if e.get("creationDate"):
            try:
                f["成立日期"] = (
                    datetime.fromisoformat(e["creationDate"])
                    .astimezone(timezone(timedelta(hours=8)))
                    .date()
                    .isoformat()
                )
            except ValueError:
                pass
        f["注册地址"] = " ".join(addr.get("addressLines") or [])
        f["登记城市"] = addr.get("city")
        f["英文名称"] = next(
            (x["name"] for x in e.get("otherNames", []) if x.get("language") == "en"),
            None,
        )
        links = [
            k
            for k in RELATIONS
            if "related" in item.get("relationships", {}).get(k, {}).get("links", {})
        ]
        out.append(
            dict(
                name=r.check_name(n),
                fields={k: r.clean(v)[:350] for k, v in f.items() if v},
                source="GLEIF · 全球法人识别编码",
                url="https://search.gleif.org/#/record/" + lei,
                lei=lei,
                relations=links,
            )
        )
    return out[0] if len(out) == 1 else None


def relations(p):
    code = p["lei"]
    if not LEI.fullmatch(code):
        raise ValueError()
    out = []
    for rel in p["relations"]:
        if rel not in RELATIONS:
            continue
        url = f"{LEI_API}/{code}/{rel}"
        data = json.loads(
            r.fetch(url, {"page[size]": 50} if rel == "direct-children" else None)
        )["data"]
        for item in data if isinstance(data, list) else [data]:
            if not item or not LEI.fullmatch(item["id"]) or item["id"] == code:
                continue
            out.append([ident(item), RELATIONS[rel], item["id"], url])
    return out


REGIONS = {
    "福建": "https://rst.fujian.gov.cn/zw/ldjy/",
    "重庆": "https://rlsbj.cq.gov.cn/zwgk_182/fdzdgknr/cfqz_635/xkcfsgs/",
}
_recent = {}


def notices(region):
    if _recent.get(region, (0,))[0] > time.monotonic():
        return _recent[region][1]
    base = REGIONS[region]
    doc = BeautifulSoup(r.fetch(base), "html.parser", from_encoding="utf-8")
    links = {}
    for a in doc.select("a[href]"):
        t = r.clean(a.get("title") or a.get_text("", strip=True))
        if not re.search("重大劳动保障违法|拖欠农民工工资失信", t):
            continue
        link = urljoin(base, a["href"])
        if not link.startswith(base) or not re.fullmatch(
            r"\d{6}/t\d{8}_\d+\.html?", link[len(base) :]
        ):
            continue
        links[link] = t[:125]
    if not links:
        raise ValueError()
    pages = []
    for url, title in list(links.items())[:3]:
        try:
            page = BeautifulSoup(r.fetch(url), "html.parser", from_encoding="utf-8")
            body = r.key(page.get_text("", strip=True))
            if len(body) > 280 and "公司" in body and "劳动" in body:
                pages.append((title, url, body[:130000]))
        except requests.RequestException:
            continue
    if not pages:
        raise ValueError()
    _recent[region] = (time.monotonic() + 21600, pages)
    return pages


def regional(name, region):
    from free_sources import hit

    k = r.key(name)
    pages = notices(region)
    results = []
    for title, url, body in pages:
        if (
            k in body
            and r.CORP.search(name)
            and not re.search(re.escape(k) + r"[一-龥]{0,10}分公司", body)
        ):
            results.append(
                hit(
                    title,
                    url,
                    name
                    + " · 该名称在劳动保障公示正文出现，可能为其他相关方。请核对主体及处理情况。",
                    mention=True,
                )
            )
    return results, len(pages)
