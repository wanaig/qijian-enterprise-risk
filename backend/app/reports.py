"""Personal workspace and report operations shared by Vue and the search worker."""

import json
import secrets
import time
from collections import deque
from datetime import timezone
from threading import Lock

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import func, select

from .config import get_settings
from .db import session_scope
from .models import SearchJob
from .search_runner import inspection, module_data, public_posts, research, social_search

import ai_relay
import focus_search
import followup
import insight

router = APIRouter(prefix="/api")
failures = deque()
login_lock = Lock()
update_lock = Lock()


def authorized(request):
    return bool(request.session.get("owner"))


@router.get("/state")
def state(request: Request):
    if not authorized(request):
        return {"owner": False}
    return dict(owner=True, themes=list(insight.THEMES), searchWords=inspection.SEARCH_WORDS,
                focusWords=focus_search.WORDS)


@router.post("/login")
def login(body: dict, request: Request):
    password = get_settings().app_password
    if not password:
        raise HTTPException(503, "请先在服务器设置 APP_PASSWORD")
    with login_lock:
        now = time.monotonic()
        while failures and failures[0] < now - 60:
            failures.popleft()
        if len(failures) >= 8:
            raise HTTPException(429, "尝试次数过多，请稍后重试")
        if not secrets.compare_digest(str(body.get("password", "")).encode(), password.encode()):
            failures.append(now)
            raise HTTPException(403, "访问密码不正确")
        failures.clear()
    request.session.clear()
    request.session["owner"] = True
    return state(request)


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return state(request)


def unpack(job):
    if not job or job.status != "completed" or not job.report_json:
        raise HTTPException(404, "报告不存在或尚未完成")
    data = json.loads(job.report_json)
    if "choices" in data:
        raise HTTPException(409, "请先选择企业主体")
    data.update(id=job.id)
    data.setdefault("ts", int(job.created_at.replace(tzinfo=timezone.utc).timestamp()))
    data.setdefault("query", job.name)
    return data


@router.get("/history")
def history():
    rows = []
    with session_scope() as db:
        mysql = db.get_bind().dialect.name == "mysql"

        def field(path):
            value = func.json_extract(SearchJob.report_json, path)
            return func.json_unquote(value) if mysql else value

        length = func.json_length if mysql else func.json_array_length
        query = select(
            SearchJob.id, SearchJob.created_at, field("$.name"), field("$.ts"),
            field("$.assessment.level"), length(SearchJob.report_json, "$.items"),
        ).where(SearchJob.status == "completed", field("$.name").is_not(None))
        for rid, created, name, ts, level, count in db.execute(query):
            timestamp = int(ts) if ts else int(created.replace(tzinfo=timezone.utc).timestamp())
            rows.append(dict(id=rid, name=name, count=count, level=level, ts=timestamp))
    return {"rows": sorted(rows, key=lambda x: x["ts"], reverse=True)}


@router.get("/report/{rid}")
def report(rid: str):
    with session_scope() as db:
        data = unpack(db.get(SearchJob, rid))
    data["searchAliases"] = social_search.candidates(data)
    return data


def save_fields(rid, **fields):
    with update_lock, session_scope() as db:
        job = db.get(SearchJob, rid, with_for_update=True)
        data = unpack(job)
        data.update(fields)
        if any(k.endswith("Trail") or k == "publicPosts" for k in fields):
            focus_search.apply(data, data.get("focusTrail"))
            module_data.finalize(data)
        job.report_json = json.dumps(data, ensure_ascii=False)


@router.post("/delete/{rid}")
def delete(rid: str):
    with session_scope() as db:
        job = db.get(SearchJob, rid)
        unpack(job)
        db.delete(job)
    return {"ok": True}


@router.post("/depth/{rid}")
def depth(rid: str, body: dict):
    data = report(rid)
    insight.update_depth(data, body)
    save_fields(rid, depth=data["depth"])
    return {"nodes": data["depth"]}


@router.post("/notes/{rid}")
def notes(rid: str, body: dict):
    records = report(rid).get("notes", [])
    if "remove" in body:
        records = [n for n in records if n["id"] != body["remove"]]
    else:
        text = research.clean(body.get("text", ""))
        url = research.clean(body.get("url", ""))
        if not 2 <= len(text) <= 1200 or len(records) >= 50:
            raise ValueError("请填写 2 至 1200 字，每份报告最多保存 50 条备注。")
        if url and (not research.safe_url(url) or not url.startswith("https://")):
            raise ValueError("请填写有效的 HTTPS 原文网址，或留空。")
        records.insert(0, dict(id=secrets.token_hex(8), text=text, url=url, ts=int(time.time())))
    save_fields(rid, notes=records)
    return {"notes": records}


@router.post("/ai/relay")
def relay(body: dict):
    try:
        return ai_relay.relay(body)
    except ai_relay.ProviderError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.post("/public-posts/{rid}")
def posts(rid: str, body: dict):
    result = public_posts.inspect(report(rid), extend=body.get("extend") is True)
    save_fields(rid, publicPosts=result)
    return result


@router.post("/ai/{operation}/{rid}")
def explore(operation: str, rid: str, body: dict):
    data = report(rid)
    if operation == "explore":
        result = followup.advance(data, body)
        if not result["rounds"] or not any(a["ok"] for a in result["audit"]):
            return result
        key = "freeTrail" if result["rulesOnly"] else "searchTrail"
    elif operation == "focus":
        key, result = "focusTrail", focus_search.inspect(data, body)
    elif operation == "repair":
        key, result = "repairTrail", followup.recover_previous(data, body)
    elif operation == "search":
        key = "searchTrail"
        result = inspection.web_research(data, body.get("groups", []), body.get("aliases", []))
        result["ts"] = int(time.time())
    elif operation == "replay":
        key, result = "platformReplay", followup.replay_platforms(data)
    else:
        raise HTTPException(404, "不支持该操作")
    save_fields(rid, **{key: {k: v for k, v in result.items() if k not in ("token", "sources")}})
    return result


@router.post("/import")
def import_record(body: dict):
    raw = body.get("company")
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
    r.update(id=secrets.token_hex(16), ts=int(stamp / 1000), query=alias)
    with session_scope() as db:
        db.add(SearchJob(id=r["id"], name=name, alias=alias, progress=100, status="completed",
                         report_json=json.dumps(r, ensure_ascii=False)))
    return r
