import json

from .db import init_db, session_scope
from .models import SearchJob
from .search_runner import run_full_search


def execute_search(job_id: str, name: str, alias: str, fresh: bool) -> None:
    init_db()
    with session_scope() as session:
        job = session.get(SearchJob, job_id)
        if not job:
            return
        job.status = "running"
        job.progress = 10
    try:
        report = run_full_search(name, alias, fresh)
        with session_scope() as session:
            job = session.get(SearchJob, job_id)
            if job:
                job.status = "completed"
                job.progress = 100
                job.report_json = json.dumps(report, ensure_ascii=False)
    except Exception as exc:
        with session_scope() as session:
            job = session.get(SearchJob, job_id)
            if job:
                job.status = "failed"
                job.progress = 100
                job.error = str(exc)[:1000]
        raise
