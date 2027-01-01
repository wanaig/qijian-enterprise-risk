"""Extract explicitly labelled facts from a verified company's public page."""

import re

import research as r

NUMBER = re.compile(r"\((?:19|20)\d{2}\)[一-龥\dA-Za-z]{1,25}?\d+号")
HOLDER = {
    "股东名称",
    "股东姓名",
    "股东",
    "股东姓名或名称",
    "股东(发起人)",
    "股东(发起人)名称",
    "股东/发起人",
    "出资人名称",
    "投资人名称",
    "股东及出资信息",
    "股东信息",
}
SHARE = {
    "持股比例",
    "持股占比",
    "股份比例",
    "股权比例",
    "股权占比",
    "占总股本比例",
    "持股比例(%)",
    "股权比例(%)",
    "持股占比(%)",
}


def grid(doc, possible):
    for table in doc.select("table"):
        heading = table.find_previous_sibling(["h2", "h3", "h4"])
        caption = table.find("caption")
        if re.search(
            "历史股东|曾经股东|原股东|对外投资|股东变更|历史投资人|最终受益人",
            " ".join(t.get_text(strip=True) for t in [heading, caption] if t),
        ):
            continue
        header = []
        for tr in table.select("tr")[:102]:
            if tr.find_parent("table") is not table:
                continue
            cells = tr.find_all(["td", "th"], recursive=False)
            values = [
                r.clean(c.get_text("", strip=True)).replace(" ", "") for c in cells
            ]
            if possible.intersection(values):
                header = values
                continue
            if (
                header
                and len(header) == len(cells)
                and len(set(header) & possible) == 1
            ):
                yield dict(zip(header, cells))


def holders(doc):
    found = {}
    for row in grid(doc, HOLDER):
        cell = next(row[k] for k in row if k in HOLDER)
        name = r.clean((cell.select_one("a") or cell).get_text("", strip=True))
        if not re.fullmatch(r"[一-龥A-Za-z0-9·() &.\-]{2,80}", name) or re.search(
            "暂无|加载|登录|查看|会员|详情|未公开|未披露|未知|股东信息|认缴|持股|发起人|实控人|受益人|^\\d+$",
            name,
        ):
            continue
        pct = ""
        key = next((k for k in row if k in SHARE), None)
        if key:
            value = r.clean(row[key].get_text("", strip=True)).replace(" ", "")
            if key.endswith("(%)") and value and "%" not in value:
                value += "%"
            if (
                re.fullmatch(r"\d{1,3}(?:\.\d+)?%", value)
                and 0 < float(value[:-1]) <= 100
            ):
                pct = value
        found.setdefault(name, set())
        if pct:
            found[name].add(pct)
    return [
        [name, "股东", next(iter(values)) if len(values) == 1 else ""]
        for name, values in found.items()
    ]


def cases(doc, name):
    records = {}
    keys = {"案号", "执行案号", "案件编号", "案件案号"}
    for row in grid(doc, keys):

        def get(*labels):
            return next(
                (
                    r.clean(row[k].get_text("", strip=True)).replace(" ", "")
                    for k in labels
                    if k in row
                ),
                "",
            )

        num = get(*keys)
        if not NUMBER.fullmatch(num):
            continue
        role = ""
        for k in (
            "被执行人",
            "申请执行人",
            "原告",
            "被告",
            "上诉人",
            "被上诉人",
            "申请人",
            "被申请人",
            "当事人",
            "被执行人姓名/名称",
            "被执行人名称",
        ):
            if r.key(name) in re.split("[、,;|]", r.key(get(k))):
                role = k
                break
        if not role:
            continue
        court = get("法院", "执行法院", "审理法院", "受理法院")
        date = get("立案时间", "立案日期")
        amount = get("执行标的(元)", "执行标的", "执行金额(元)")
        parts = [role, num]
        if re.fullmatch("[一-龥]{2,32}法院", court):
            parts.append(court)
        if re.fullmatch(r"\d{4}[-年./]\d{1,2}[-月./]\d{1,2}日?", date):
            parts.append("立案 " + date)
        if re.fullmatch(r"[\d,.]+元?", amount) and (
            "元" in amount or "执行标的(元)" in row or "执行金额(元)" in row
        ):
            parts.append("执行标的 " + amount.removesuffix("元") + "元")
        records[num] = dict(caseNo=num, role=role, body=" · ".join(parts))
    return list(records.values())
