import json
import secrets
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .db import init_db, session_scope
from .models import SearchJob
from .redis_client import get_queue, get_redis
from .schemas import SearchJobAccepted, SearchJobCreate, SearchJobStatus
from .worker_tasks import execute_search

settings = get_settings()
local_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="qijian-local")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title=settings.app_name, version="2.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization"],
)


@app.get("/healthz")
def healthz() -> dict[str, bool]:
    return {"ok": True}


@app.get("/readyz")
def readyz() -> dict[str, object]:
    try:
        get_redis().ping()
        return {"ok": True}
    except Exception as exc:
        if settings.environment != "production":
            return {"ok": True, "redis": False, "mode": "local-fallback"}
        raise HTTPException(status_code=503, detail="Redis 不可用") from exc


@app.post(
    "/api/v2/search/jobs",
    response_model=SearchJobAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
def create_search_job(payload: SearchJobCreate) -> SearchJobAccepted:
    job_id = secrets.token_hex(16)
    with session_scope() as session:
        session.add(
            SearchJob(id=job_id, name=payload.name.strip(), alias=payload.alias.strip())
        )
    try:
        get_queue().enqueue(
            execute_search,
            job_id,
            payload.name.strip(),
            payload.alias.strip(),
            payload.fresh,
            job_id=job_id,
            result_ttl=settings.result_ttl_seconds,
        )
    except Exception as exc:
        if settings.environment != "production":
            local_executor.submit(
                execute_search,
                job_id,
                payload.name.strip(),
                payload.alias.strip(),
                payload.fresh,
            )
            return SearchJobAccepted(
                id=job_id,
                status="queued",
                poll_url=f"/api/v2/search/jobs/{job_id}",
            )
        with session_scope() as session:
            job = session.get(SearchJob, job_id)
            if job:
                job.status = "failed"
                job.error = "搜索队列不可用，请检查 Redis。"
        raise HTTPException(status_code=503, detail="搜索队列不可用") from exc
    return SearchJobAccepted(id=job_id, status="queued", poll_url=f"/api/v2/search/jobs/{job_id}")


@app.get("/api/v2/search/jobs/{job_id}", response_model=SearchJobStatus)
def get_search_job(job_id: str) -> SearchJobStatus:
    with session_scope() as session:
        job = session.get(SearchJob, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="任务不存在")
        report = json.loads(job.report_json) if job.report_json else None
        return SearchJobStatus(
            id=job.id,
            name=job.name,
            status=job.status,
            progress=job.progress,
            error=job.error,
            report=report,
        )
