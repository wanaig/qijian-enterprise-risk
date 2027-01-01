import os
import unittest


class ApiSmokeTest(unittest.TestCase):
    def test_api_import_and_health(self):
        os.environ["DATABASE_URL"] = "sqlite://"
        os.environ["REDIS_URL"] = "redis://127.0.0.1:6399/0"
        from fastapi.testclient import TestClient
        from backend.app.main import app

        with TestClient(app) as client:
            response = client.get("/healthz")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {"ok": True})
        from backend.app.db import engine

        engine.dispose()
