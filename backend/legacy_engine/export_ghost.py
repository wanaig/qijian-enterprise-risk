"""Optional. Run locally on the Ghost Job PC. Only one company's public fields leave SQLite."""

import json
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path


def export():
    rows = []
    for db in (Path.home() / ".ghost-job" / "accounts").glob("*/db.sqlite3"):
        try:
            with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
                conn.execute("PRAGMA query_only=ON")
                for item in conn.execute(
                    "SELECT brand_id,name,full_name,checked_at FROM companies ORDER BY checked_at DESC"
                ):
                    rows.append((db, *item))
        except sqlite3.Error:
            print("一份本地数据库暂时无法读取，已跳过。")
    if not rows:
        print("没有找到已查询的企业。请在安装 Ghost Job 的 Windows 用户下运行。")
        return
    for i, (_, _, name, full, ts) in enumerate(rows, 1):
        print(
            i,
            full or name,
            datetime.fromtimestamp(ts / 1000).strftime("%Y-%m-%d %H:%M"),
        )
    choice = input("输入一家企业的序号，回车取消：").strip()
    if not choice.isdigit() or not 1 <= int(choice) <= len(rows):
        return
    db, brand, _, _, _ = rows[int(choice) - 1]
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.execute("PRAGMA query_only=ON")
        row = conn.execute(
            "SELECT name,full_name,info,hits,checked_at FROM companies WHERE brand_id=?",
            (brand,),
        ).fetchone()
    if not row:
        return
    name, full, info, hits, ts = row

    def pick(s, fields):
        return [
            {k: h.get(k, "") for k in fields}
            for h in (json.loads(s or "[]") or [])
            if isinstance(h, dict)
        ]

    payload = {
        "name": name,
        "full_name": full,
        "checked_at": ts,
        "info": pick(info, ("name", "value")),
        "hits": pick(hits, ("title", "href", "body", "query")),
    }
    dest = Path.cwd() / ("ghost-company-" + str(time.time_ns()) + ".json")
    with dest.open("x", encoding="utf8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print("已导出到", dest)
    print("文件只保存在本机。登录企鉴后，选择“导入报告”并上传这个文件。")


if __name__ == "__main__":
    export()
