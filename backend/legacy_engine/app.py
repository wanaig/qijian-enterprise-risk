import hmac
import json
import os
import re
import secrets
import sqlite3
import time
from collections import deque
from contextlib import closing
from datetime import timedelta
from functools import wraps
from pathlib import Path
from threading import BoundedSemaphore, Lock

import ai_relay
import detail_sources
import focus_search
import followup
import insight
import inspection
import module_data
import public_posts
import regional_lists
import research
import social_search
import wide_search
from dotenv import load_dotenv
from flask import Flask, jsonify, request, send_from_directory, session
from waitress import serve
from werkzeug.exceptions import HTTPException

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env", override=False)
DATA = Path(os.getenv("DATA_DIR", ROOT / "data"))
DATA.mkdir(parents=True, exist_ok=True)
DB = DATA / "reports.sqlite3"
password = os.getenv("APP_PASSWORD", "")
local_pin = (
    __name__ == "__main__"
    and os.getenv("HOST") == "127.0.0.1"
    and os.getenv("LOCAL_PIN_ENABLED") == "1"
    and len(password) == 6
    and password.isascii()
    and password.isdigit()
)
if not local_pin and (len(password) < 12 or not password.strip()):
    raise RuntimeError("请先在 .env 设置至少 12 位的 APP_PASSWORD，或运行初始化脚本。")
app = Flask(__name__, static_folder="static")
app.json.sort_keys = False
app.config.update(
    SECRET_KEY=secrets.token_bytes(32),
    MAX_CONTENT_LENGTH=1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Strict",
    SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE", "0") == "1",
    SESSION_COOKIE_NAME="qijian_sid",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
)
failures = deque()
guard = Lock()
limit = BoundedSemaphore(2)
update_lock = Lock()


def db():
    return sqlite3.connect(DB, timeout=5)


with closing(db()) as c, c:
    c.execute(
        "CREATE TABLE IF NOT EXISTS reports(id TEXT PRIMARY KEY,name TEXT,query TEXT,ts INTEGER,payload TEXT)"
    )
    c.execute("CREATE INDEX IF NOT EXISTS newest ON reports(ts DESC)")


def fetch_report(rid):
    with closing(db()) as c:
        row = c.execute("SELECT payload FROM reports WHERE id=?", (rid,)).fetchone()
    if not row:
        raise ValueError("报告已删除或不存在。")
    return json.loads(row[0])


def save(r, query, ts=None):
    r.update(id=secrets.token_hex(10), ts=ts or int(time.time()), query=query)
    with closing(db()) as c, c:
        c.execute(
            "INSERT INTO reports VALUES (?,?,?,?,?)",
            (r["id"], r["name"], query, r["ts"], json.dumps(r, ensure_ascii=False)),
        )
    return r


@app.before_request
def authorize():
    if request.method not in ("GET", "HEAD"):
        if not request.is_json or request.headers.get("X-Qijian") != "1":
            return jsonify(error="请求校验失败。"), 403
        if not isinstance(request.get_json(silent=True), dict):
            return jsonify(error="请求格式错误。"), 400
    if (
        request.path.startswith("/api/")
        and request.path not in ("/api/login", "/api/state")
        and not session.get("owner")
    ):
        return jsonify(error="请先登录个人空间。"), 401


@app.after_request
def headers(r):
    r.headers["Cache-Control"] = "no-store"
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "no-referrer"
    r.headers["X-Frame-Options"] = "DENY"
    r.headers["Content-Security-Policy"] = (
        "default-src 'self'; connect-src 'self' https: http://localhost:* http://127.0.0.1:*; script-src 'self'; style-src 'self'; img-src 'self' data:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'"
    )
    return r


@app.errorhandler(ValueError)
def invalid(e):
    return jsonify(error=str(e)), 400


@app.errorhandler(HTTPException)
def http_err(e):
    return jsonify(error="请求无法处理，请检查输入内容或文件大小。"), e.code


@app.errorhandler(Exception)
def other(e):
    app.logger.error("Request failed (%s)", type(e).__name__)
    return jsonify(error="操作未完成，请检查网络和数据目录权限后重试。"), 500


@app.get("/")
def home():
    return send_from_directory(ROOT / "static", "index.html")


@app.get("/healthz")
def health():
    return {"ok": True}


@app.get("/api/state")
def state():
    return {
        "owner": bool(session.get("owner")),
        "themes": list(insight.THEMES) if session.get("owner") else [],
        "searchWords": inspection.SEARCH_WORDS if session.get("owner") else [],
        "focusWords": focus_search.WORDS if session.get("owner") else {},
    }


@app.post("/api/login")
def login():
    with guard:
        now = time.monotonic()
        while failures and failures[0] < now - 60:
            failures.popleft()
        if len(failures) >= 8:
            return jsonify(error="尝试次数过多，请一分钟后重试。"), 429
        if not hmac.compare_digest(
            str(request.json.get("password", "")).encode(), password.encode()
        ):
            failures.append(now)
            return jsonify(error="访问密码不正确。"), 403
        failures.clear()
    session.clear()
    session.permanent = True
    session["owner"] = True
    return state()


@app.post("/api/logout")
def logout():
    session.clear()
    return state()


def bounded(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if not limit.acquire(blocking=False):
            return jsonify(error="已有查询在进行，请稍后再试。"), 429
        try:
            return f(*a, **kw)
        finally:
            limit.release()

    return wrapper


def save_trail(rid, result, slot):
    # Save public search evidence only. Session tokens and model configuration
    # are not part of the report.
    data = {k: v for k, v in result.items() if k not in ("token", "sources")}
    with update_lock, closing(db()) as c, c:
        c.execute(
            "UPDATE reports SET payload=json_set(payload,?,json(?)) WHERE id=?",
            ("$." + slot, json.dumps(data, ensure_ascii=False), rid),
        )


@app.post("/api/wide-search/<rid>")
@bounded
def wide(rid):
    result = wide_search.inspect(fetch_report(rid))
    save_trail(rid, result, "wideSearch")
    return result


@app.post("/api/public-posts/<rid>")
@bounded
def public_post_search(rid):
    # The client may select a saved report, never the URL to request.
    result = public_posts.inspect(
        with_history(fetch_report(rid)), extend=request.json.get("extend") is True
    )
    save_trail(rid, result, "publicPosts")
    return result


@app.post("/api/ai/replay/<rid>")
@bounded
def replay(rid):
    result = followup.replay_platforms(fetch_report(rid))
    save_trail(rid, result, "platformReplay")
    return result


@app.post("/api/ai/repair/<rid>")
@bounded
def repair(rid):
    result = followup.recover_previous(fetch_report(rid), request.json)
    save_trail(rid, result, "repairTrail")
    return result


@app.post("/api/ai/explore/<rid>")
@bounded
def explore(rid):
    result = followup.advance(fetch_report(rid), request.json)
    if result["stop"] and result["rounds"] and any(a["ok"] for a in result["audit"]):
        save_trail(rid, result, "freeTrail" if result["rulesOnly"] else "searchTrail")
    return result


@app.post("/api/ai/focus/<rid>")
@bounded
def ai_focus(rid):
    result = focus_search.inspect(fetch_report(rid), request.json)
    save_trail(rid, result, "focusTrail")
    return result


@app.post("/api/ai/search/<rid>")
@bounded
def ai_search(rid):
    data = inspection.web_research(
        fetch_report(rid),
        request.json.get("groups", []),
        request.json.get("aliases", []),
    )
    data["ts"] = int(time.time())
    if any(a["ok"] for a in data["audit"]):
        save_trail(rid, data, "searchTrail")
    return data


@app.post("/api/ai/relay")
@bounded
def ai_forward():
    if (
        not request.is_secure
        and request.remote_addr not in ("127.0.0.1", "::1")
        and os.getenv("COOKIE_SECURE") != "1"
    ):
        return jsonify(error="转发密钥需要 HTTPS 或本机访问。"), 403
    try:
        return ai_relay.relay(request.json)
    except ai_relay.ProviderError as exc:
        return jsonify(error=str(exc)), 502


def with_history(data):
    if data.get("freshOnly"):
        return data
    # Enrich the response without changing the original snapshot or model evidence.
    name = data.get("name", "")
    if not data.get("autoQuery") or not research.CORP.search(name):
        return data
    with closing(db()) as conn:
        rows = conn.execute(
            "SELECT ts,payload FROM reports WHERE name=? AND id<>? AND ts<=? ORDER BY ts DESC LIMIT 40",
            (name, data.get("id", ""), data.get("ts", int(time.time()))),
        ).fetchall()
    codes = set()
    best = None
    matches = {}
    for ts, raw in rows:
        old = json.loads(raw)
        if (
            not old.get("autoQuery")
            or old.get("archiveDate")
            or old.get("name") != name
        ):
            continue
        p = old.get("profile") or {}
        fields = p.get("fields") or {}
        code = fields.get("统一社会信用代码")
        if "代码不一致" in (old.get("assessment") or {}).get("summary", ""):
            continue
        if (
            p.get("name", name) == name
            and isinstance(code, str)
            and re.fullmatch("[0-9A-Z]{18}", code)
        ):
            codes.add(code)
            if best is None:
                facts = []
                for fact in old.get("digest", {}).get("facts", []):
                    item = next(
                        (
                            i
                            for i in old["items"]
                            if i.get("id") == fact.get("id") and i.get("exact")
                        ),
                        None,
                    )
                    if item and research.safe_url(item["href"]):
                        facts.append(dict(fact, href=item["href"]))
                best = dict(ts=ts, profile=p, facts=facts[:5], id=old["id"])
        for slot in (
            "platformIndex",
            "publicPosts",
            "searchTrail",
            "freeTrail",
            "platformReplay",
        ):
            for h in old.get(slot, {}).get("items", []):
                url = h.get("href", "")
                if not h.get("exact") or name not in (
                    h.get("title", "") + " " + h.get("body", "")
                ):
                    continue
                for label in public_posts.SEARCH:
                    link = public_posts.canonical(label, url)
                    if link and len(matches) < 12:
                        matches.setdefault(
                            link,
                            dict(
                                ts=ts, platform=label, href=link, title=h["title"][:130]
                            ),
                        )
    current = (data.get("profile") or {}).get("fields", {}).get("统一社会信用代码")
    if current:
        codes.add(current)
    if len(codes) <= 1 and "代码不一致" not in (data.get("assessment") or {}).get(
        "summary", ""
    ):
        if best:
            data["priorSnapshot"] = best
        data["priorMentions"] = list(matches.values())
    return data


def prior_former_names(report):
    """Recover only previously disclosed name variants, not prior risk findings."""
    fields = (report.get("profile") or {}).get("fields", {})
    code = fields.get("统一社会信用代码")
    if (
        not isinstance(code, str)
        or not re.fullmatch(r"[0-9A-Z]{18}", code)
        or "代码不一致" in (report.get("assessment") or {}).get("summary", "")
        or any(a["kind"] == "曾用名" for a in social_search.candidates(report))
    ):
        return []
    with closing(db()) as c:
        rows = c.execute(
            "SELECT ts,payload FROM reports WHERE name=? ORDER BY ts DESC, rowid DESC LIMIT 25",
            (report["name"],),
        )
        for ts, payload in rows:
            past = json.loads(payload)
            profile = past.get("profile") or {}
            if (
                not past.get("autoQuery")
                or past.get("archiveDate")
                or profile.get("fields", {}).get("统一社会信用代码") != code
                or "代码不一致" in (past.get("assessment") or {}).get("summary", "")
            ):
                continue
            matches = [
                a["name"]
                for a in social_search.candidates(
                    {"name": report["name"], "profile": profile}
                )
                if a["kind"] == "曾用名" and a["source"] == "企业档案"
            ]
            if matches:
                return [
                    dict(
                        name=n,
                        source="同信用代码历史档案 · "
                        + time.strftime("%Y-%m-%d", time.localtime(ts)),
                    )
                    for n in matches[:3]
                ]
    return []


@app.post("/api/search")
@bounded
def search():
    n = research.check_name(request.json.get("name", ""))
    names = social_search.user_names(request.json.get("alias") or "")
    alias = "、".join(names)
    fresh = request.json.get("fresh") is True
    if fresh:
        import open_records
        import search_limits

        for provider in [
            *search_limits.providers.values(),
            *public_posts.LIMITS.values(),
            *wide_search.GATES.values(),
        ]:
            with provider.lock:
                provider.cache.clear()
                provider.size = 0
        open_records._recent.clear()
        with research._lock:
            research._catalog = (0, [])
    row = None
    if not fresh:
        with closing(db()) as c:
            row = c.execute(
                "SELECT payload FROM reports WHERE (query=? OR name=?) AND ts>? ORDER BY ts DESC LIMIT 1",
                (n, n, int(time.time()) - 86400),
            ).fetchone()
    if row and not fresh and not request.json.get("refresh"):
        saved = json.loads(row[0])
        if (
            saved.get("inspectionVersion") == inspection.VERSION
            and saved.get("platformIndex", {}).get("version") == 8
            and saved.get("publicPosts")
            and saved.get("wideSearch", {}).get("version") == 1
            and saved.get("requestedAlias", "") == alias
            and (saved["items"] or saved["profile"])
        ):
            return {"report": with_history(saved), "cached": True}
    resolved = research.discover(n)
    if "choices" in resolved and request.json.get("literal") is not True:
        return {"choices": resolved["choices"]}
    stock = resolved.get("stock", {})
    if not fresh and request.json.get("refresh") and not stock:
        old = request.json.get("previous")
        if old:
            p = fetch_report(old)
            if n == p["name"] and p["profile"].get("fields", {}).get("证券代码"):
                new = research.stock_profile(p["profile"]["fields"]["证券代码"])
                if new and new["name"] == n:
                    stock = new
    subject = stock.get("name", resolved.get("name", n))
    regional = research.pool.submit(regional_lists.query, subject) if fresh else None
    details = research.pool.submit(detail_sources.gather, subject) if fresh else None
    r = inspection.inspect(subject, stock, names[0] if names else "")
    r["requestedAlias"] = alias
    r["freshOnly"] = fresh
    r["priorFormerNames"] = [] if fresh else prior_former_names(r)
    supplemental = (
        research.pool.submit(module_data.supplements, r["name"]) if fresh else None
    )
    r["platformIndex"] = inspection.platform_index(r)
    more = research.pool.submit(wide_search.inspect, dict(r))
    r["publicPosts"] = public_posts.inspect(with_history(dict(r)))
    r["wideSearch"] = more.result()
    if supplemental:
        extras = supplemental.result()
        notice = regional.result()
        if notice:
            label, matches, status = notice
            r["audit"].append(
                dict(
                    label=label,
                    status=status,
                    count=len(matches),
                    ok=status.startswith("已核对"),
                )
            )
            r["officialListings"] = matches
        module_data.build(
            r,
            extras,
            details.result()
            if subject == r["name"]
            else detail_sources.gather(r["name"]),
        )
        module_data.finalize(r)
    return {"report": with_history(save(r, n))}


@app.post("/api/depth/<rid>")
@bounded
def depth(rid):
    if not update_lock.acquire(blocking=False):
        return jsonify(error="已有资料正在保存，请稍后再试。"), 409
    try:
        report = fetch_report(rid)
        insight.update_depth(report, request.json)
        value = json.dumps(report["depth"], ensure_ascii=False)
        with closing(db()) as c, c:
            changed = c.execute(
                "UPDATE reports SET payload=json_set(payload,'$.depth',json(?)) WHERE id=?",
                (value, rid),
            )
            if not changed.rowcount:
                raise ValueError("原报告已被删除。")
        return {"nodes": report["depth"]}
    finally:
        update_lock.release()


@app.post("/api/notes/<rid>")
def notes(rid):
    """Manual evidence remains separate from automatic findings and dated snapshots."""
    with update_lock:
        report = fetch_report(rid)
        notes = report.get("notes", [])
        if "remove" in request.json:
            notes = [n for n in notes if n["id"] != request.json["remove"]]
        else:
            text = research.clean(request.json.get("text", ""))
            url = research.clean(request.json.get("url", ""))
            if not 2 <= len(text) <= 1200 or len(notes) >= 50:
                raise ValueError(
                    "请填写 2 至 1200 字，每份快照最多保留 50 条核验记录。"
                )
            if url and (not research.safe_url(url) or not url.startswith("https://")):
                raise ValueError("请填写有效的 HTTPS 原文网址，或留空。")
            notes.insert(
                0,
                dict(id=secrets.token_hex(8), text=text, url=url, ts=int(time.time())),
            )
        with closing(db()) as c, c:
            if not c.execute(
                "UPDATE reports SET payload=json_set(payload,'$.notes',json(?)) WHERE id=?",
                (json.dumps(notes, ensure_ascii=False), rid),
            ).rowcount:
                raise ValueError("报告已删除。")
        return {"notes": notes}


@app.get("/api/history")
def history():
    with closing(db()) as c:
        rows = c.execute("""
            SELECT id,name,ts,json_extract(payload,'$.assessment.level'),json_array_length(payload,'$.items'),
                CASE WHEN json_extract(payload,'$.freshOnly') AND (
                    json_array_length(payload,'$.items')=0 OR
                    json_array_length(payload,'$.focusTrail.items')>0 OR
                    json_array_length(payload,'$.searchTrail.items')>0 OR
                    json_array_length(payload,'$.freeTrail.items')>0 OR
                    json_array_length(payload,'$.repairTrail.items')>0
                ) THEN payload END
            FROM reports ORDER BY ts DESC,rowid DESC
        """)
        output = []
        for rid, name, ts, level, count, raw in rows:
            if raw:
                view = module_data.finalize(json.loads(raw))
                level = view["assessment"]["level"]
                count = len(view["items"])
            output.append(dict(id=rid, name=name, ts=ts, level=level, count=count))
    return {"rows": output}


@app.get("/api/report/<rid>")
def report(rid):
    data = with_history(fetch_report(rid))
    focus_search.apply(data, data.get("focusTrail"))
    if data.get("freshOnly"):
        module_data.finalize(data)
    data["searchAliases"] = social_search.candidates(data)
    if data.get("audit") and not data.get("digest"):
        return inspection.summarize(data)
    return data


@app.post("/api/delete/<rid>")
def remove(rid):
    with closing(db()) as c, c:
        c.execute("DELETE FROM reports WHERE id=?", (rid,))
    return {"ok": True}


@app.post("/api/import")
def import_record():
    raw = request.json.get("company")
    if (
        not isinstance(raw, dict)
        or not isinstance(raw.get("hits"), list)
        or not isinstance(raw.get("info"), list)
    ):
        raise ValueError("请选择导出脚本生成的企业 JSON 文件。")
    name = research.check_name(raw.get("full_name", ""))
    alias = research.check_name(raw.get("name") or name)
    fields = {
        research.clean(f.get("name"))[:35]: research.clean(f.get("value"))[:800]
        for f in raw["info"][:32]
        if isinstance(f, dict) and f.get("name") and f.get("value")
    }
    hits = []
    for h in raw["hits"][:80]:
        if not isinstance(h, dict) or not isinstance(h.get("href"), str):
            continue
        href = research.safe_url(h["href"])
        if not href:
            continue
        hits.append(
            {
                "href": href,
                "title": research.clean(h.get("title"))[:160],
                "body": research.clean(h.get("body"))[:430],
                "topic": research.clean(h.get("query"))[:40] or "导入资料",
                "engine": "Ghost Job",
            }
        )
    items = research.classify(hits, name, alias)
    if not fields and not items:
        raise ValueError("没有可导入的企业资料。")
    stamp = raw.get("checked_at")
    if (
        type(stamp) not in (int, float)
        or not 946684800000 <= stamp <= time.time() * 1000 + 60000
    ):
        raise ValueError("文件缺少有效的原始查询时间。")
    r = {
        "name": name,
        "profile": {"alias": alias, "fields": fields, "source": "Ghost Job 本地快照"},
        "items": items,
        "fields": {},
        "assessment": research.judge(items),
        "engines": ["Ghost Job"],
        "coverage": [],
        "total": 0,
        "searched": 0,
        "topics": {},
    }
    return save(r, alias, int(stamp / 1000))


if __name__ == "__main__":
    serve(
        app,
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "8787")),
        threads=8,
        channel_timeout=120,
        max_request_body_size=1048576,
        expose_tracebacks=False,
    )
