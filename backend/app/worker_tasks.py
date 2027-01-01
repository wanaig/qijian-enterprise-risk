import json
import logging
import time

from .db import session_scope
from .models import SearchJob
from .search_runner import run_full_search


def execute_search(job_id: str, name: str, alias: str, fresh: bool, literal=False) -> None:
    started = int(time.time())

    def publish(progress, report=None, error=None):
        with session_scope() as session:
            job = session.get(SearchJob, job_id)
            if not job:
                return
            job.status = "failed" if error else "completed" if progress == 100 else "running"
            job.progress = progress
            job.error = error
            if report is not None:
                snapshot = dict(report, id=job_id, query=name, ts=started)
                job.report_json = json.dumps(snapshot, ensure_ascii=False)

    publish(10)
    try:
        report = run_full_search(name, alias, fresh, literal, publish)
        publish(100, report)
    except Exception as exc:
        logging.exception("Search job %s failed", job_id)
        publish(100, error=str(exc)[:500] if isinstance(exc, ValueError) and str(exc)
                else "部分来源处理失败，已保留本次返回的资料。")
        raise
