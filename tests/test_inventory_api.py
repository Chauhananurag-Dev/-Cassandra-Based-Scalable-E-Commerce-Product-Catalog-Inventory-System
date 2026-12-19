import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import app
from auth import SESSION_TTL_SECONDS, create_session, hash_password, read_session


class FakeSession:
    keyspace = "default_keyspace"

    def execute(self, *_args, **_kwargs):
        return []


class InventoryApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.environment = patch.dict(os.environ, {}, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.client = TestClient(app)

    def test_simulation_requires_explicit_opt_in(self) -> None:
        with patch("inventory_api.credentials_configured", return_value=False):
            response = self.client.get("/api/catalog")
        self.assertEqual(response.status_code, 503)

        with patch.dict(os.environ, {"ALLOW_SIMULATION": "true"}), patch(
            "inventory_api.credentials_configured", return_value=False
        ), patch("inventory_api._simulation_records", return_value=({"Data_Source": "workbook_demo"},)):
            response = self.client.get("/api/catalog")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "SIMULATION MODE")
        self.assertEqual(response.json()["records"][0]["Data_Source"], "workbook_demo")

    def test_admin_session_and_csrf_protect_create_update_delete(self) -> None:
        record = {
            "Item_Identifier": "SKU-1", "Item_Type": "Dairy", "Outlet_Identifier": "OUT-1",
            "Item_MRP": 4.5, "Stock_Quantity": 7, "Reorder_Threshold": 15,
            "Data_Source": "manual", "_id": "SKU-1::OUT-1",
        }
        saved = []
        environment = {
            "ADMIN_USERNAME": "admin",
            "ADMIN_PASSWORD_HASH": hash_password("strong-test-password"),
            "SESSION_SECRET": "test-session-secret-with-at-least-32-bytes",
        }
        with patch.dict(os.environ, environment), patch(
            "inventory_api._require_session", return_value=FakeSession()
        ), patch("inventory_api.cql_get_record", side_effect=[record, record]), patch(
            "inventory_api.save_record", side_effect=lambda value, **kwargs: saved.append(dict(value)) or True
        ), patch("inventory_api.cql_delete_record", return_value=True):
            payload = {
                "Item_Identifier": "SKU-1", "Item_Type": "Dairy", "Outlet_Identifier": "OUT-1",
                "Item_MRP": 4.5, "Stock_Quantity": 7,
            }
            self.assertEqual(self.client.post("/api/catalog", json=payload).status_code, 401)
            login = self.client.post(
                "/api/auth/login",
                json={"username": "admin", "password": "strong-test-password"},
            )
            self.assertEqual(login.status_code, 200)
            self.assertTrue(login.json()["authenticated"])
            self.assertIn("httponly", login.headers["set-cookie"].lower())
            self.assertIn("samesite=lax", login.headers["set-cookie"].lower())
            headers = {"X-CSRF-Token": login.json()["csrf_token"]}
            response = self.client.post("/api/catalog", json=payload, headers=headers)
            self.assertEqual(response.status_code, 201)
            self.assertEqual(response.json()["record"]["Stock_Status"], "Low Stock")
            response = self.client.patch("/api/catalog/SKU-1%3A%3AOUT-1", json={"Stock_Quantity": 25}, headers=headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["record"]["Stock_Status"], "In Stock")
            response = self.client.delete("/api/catalog/SKU-1%3A%3AOUT-1", headers=headers)
            self.assertEqual(response.status_code, 204)
            self.assertEqual(self.client.get("/api/auth/session").json()["username"], "admin")
            self.assertEqual(self.client.post("/api/auth/logout", headers=headers).status_code, 204)
            self.assertFalse(self.client.get("/api/auth/session").json()["authenticated"])
        self.assertEqual(len(saved), 2)

    def test_admin_login_rejects_bad_credentials_and_missing_csrf(self) -> None:
        environment = {
            "ADMIN_USERNAME": "admin",
            "ADMIN_PASSWORD_HASH": hash_password("strong-test-password"),
            "SESSION_SECRET": "test-session-secret-with-at-least-32-bytes",
        }
        with patch.dict(os.environ, environment):
            rejected = self.client.post(
                "/api/auth/login",
                json={"username": "admin", "password": "wrong-password"},
            )
            self.assertEqual(rejected.status_code, 401)
            accepted = self.client.post(
                "/api/auth/login",
                json={"username": "admin", "password": "strong-test-password"},
            )
            self.assertEqual(accepted.status_code, 200)
            response = self.client.post(
                "/api/catalog",
                json={
                    "Item_Identifier": "SKU-2", "Item_Type": "Dairy", "Outlet_Identifier": "OUT-1",
                    "Item_MRP": 4.5, "Stock_Quantity": 7,
                },
            )
            self.assertEqual(response.status_code, 403)

    def test_signed_admin_sessions_expire_and_reject_tampering(self) -> None:
        with patch.dict(os.environ, {"SESSION_SECRET": "test-session-secret-with-at-least-32-bytes"}), patch(
            "auth.time.time", return_value=1_000
        ):
            token, _ = create_session("admin")
            self.assertEqual(read_session(token)["sub"], "admin")
            self.assertIsNone(read_session(f"{token}x"))
        with patch.dict(os.environ, {"SESSION_SECRET": "test-session-secret-with-at-least-32-bytes"}), patch(
            "auth.time.time", return_value=1_000 + SESSION_TTL_SECONDS
        ):
            self.assertIsNone(read_session(token))

    def test_health_reports_cql_operations(self) -> None:
        with patch("inventory_api.credentials_configured", return_value=True), patch(
            "inventory_api.get_session", return_value=FakeSession()
        ), patch("inventory_api.probe_operations", return_value=({"create": True, "read": True, "update": True, "delete": True}, None)):
            response = self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "CONNECTED")

    def test_dashboard_and_cql_schema_are_served(self) -> None:
        self.assertEqual(self.client.get("/").status_code, 200)
        response = self.client.get("/api/schema")
        self.assertEqual(response.status_code, 200)
        self.assertIn("CREATE TABLE", response.json()["schema"])


if __name__ == "__main__":
    unittest.main()
