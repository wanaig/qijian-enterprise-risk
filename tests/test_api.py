import os
import secrets
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.password = secrets.token_urlsafe(16)
        config = patch.dict(os.environ, {
            "DATABASE_URL": f"sqlite:///{Path(directory.name).as_posix()}/test.db",
            "APP_PASSWORD": cls.password,
            "ENVIRONMENT": "development",
        })
        config.start()
        cls.addClassCleanup(config.stop)
        from backend.app.main import app
        from backend.app.db import engine
        cls.addClassCleanup(engine.dispose)
        cls.app = app

    def setUp(self):
        self.client = self.enterContext(TestClient(self.app, headers={"X-Qijian": "1"}))

    def login(self):
        response = self.client.post("/api/login", json={"password": self.password})
        self.assertTrue(response.json()["owner"])

    def test_access(self):
        self.assertTrue(self.client.get("/healthz").json()["ok"])
        self.assertEqual(self.client.get("/api/history").status_code, 401)
        self.assertEqual(self.client.post("/api/ai/relay", json={}).status_code, 401)
        self.login()
        self.assertEqual(self.client.post("/api/ai/relay", json={"base": "http://localhost",
                         "operation": "models"}).status_code, 400)
        self.client.post("/api/logout", json={})
        self.assertEqual(self.client.get("/api/history").status_code, 401)

    def test_report_roundtrip(self):
        self.login()
        company = dict(full_name="本地测试有限公司", checked_at=int(time.time()*1000),
                       info=[dict(name="登记状态", value="存续")], hits=[])
        imported = self.client.post("/api/import", json={"company": company})
        self.assertEqual(imported.status_code, 200)
        rid = imported.json()["id"]
        self.assertEqual(self.client.get("/api/history").json()["rows"][0]["id"], rid)
        self.assertEqual(self.client.get("/api/report/"+rid).json()["profile"]["fields"]["登记状态"], "存续")
        self.client.post("/api/notes/"+rid, json={"text": "个人记录"})
        self.assertEqual(self.client.get("/api/report/"+rid).json()["notes"][0]["text"], "个人记录")
        self.client.post("/api/delete/"+rid, json={})
        self.assertEqual(self.client.get("/api/report/"+rid).status_code, 404)

    def test_job_validation(self):
        self.login()
        response = self.client.post("/api/v2/search/jobs", json={"name": "X"})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.client.get("/api/v2/search/jobs/missing").status_code, 404)

    def test_source_budget_does_not_poison_next_lookup(self):
        import search_limits

        gate = search_limits.Provider(0, 1)
        def read():
            return gate.run("public", lambda: b"ok", ValueError)

        with self.assertRaises(search_limits.Pause):
            search_limits.within_budget(time.monotonic() - 1, read)
        self.assertEqual(read(), b"ok")

    def test_running_job_returns_preview_only_on_change(self):
        from backend.app.db import session_scope
        from backend.app.models import SearchJob

        self.login()
        job_id = secrets.token_hex(16)
        with session_scope() as session:
            session.add(SearchJob(id=job_id, name="测试公司", progress=42,
                                  report_json='{"items":[]}', status="running"))
        path = "/api/v2/search/jobs/" + job_id
        self.assertEqual(self.client.get(path).json()["report"], {"items": []})
        self.assertIsNone(self.client.get(path + "?since=42").json()["report"])
        self.assertFalse(self.client.get("/api/history").json()["rows"])
