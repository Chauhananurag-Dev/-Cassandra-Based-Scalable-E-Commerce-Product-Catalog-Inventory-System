import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import app
from astra_store import AstraStoreError


class FakeResult:
    def __init__(self, count: int) -> None:
        self.update_info = {"n": count}
        self.deleted_count = count


class FakeCollection:
    def __init__(self) -> None:
        self.documents: dict[str, dict] = {}

    def find(self, _filter: dict, limit: int | None = None) -> list[dict]:
        values = list(self.documents.values())
        return values[:limit] if limit is not None else values

    def find_one(self, filter: dict) -> dict | None:
        return self.documents.get(filter["_id"])

    def insert_one(self, document: dict) -> None:
        if document["_id"] in self.documents:
            raise ValueError("duplicate key")
        self.documents[document["_id"]] = dict(document)

    def update_one(self, filter: dict, update: dict) -> FakeResult:
        document = self.documents.get(filter["_id"])
        if document is None:
            return FakeResult(0)
        document.update(update["$set"])
        return FakeResult(1)

    def delete_one(self, filter: dict) -> FakeResult:
        existed = self.documents.pop(filter["_id"], None) is not None
        return FakeResult(int(existed))


class InventoryApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.environment = patch.dict(os.environ, {}, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.client = TestClient(app)
        self.collection = FakeCollection()
        self.collection_patch = patch("inventory_api.get_catalog_collection", return_value=self.collection)
        self.collection_patch.start()
        self.addCleanup(self.collection_patch.stop)

    def test_simulation_requires_explicit_opt_in(self) -> None:
        response = self.client.get("/api/catalog")
        self.assertEqual(response.status_code, 503)

        with patch.dict(os.environ, {"ALLOW_SIMULATION": "true"}):
            response = self.client.get("/api/catalog")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "SIMULATION MODE")
        self.assertEqual(len(response.json()["records"]), 8523)
        self.assertTrue(all(row["Data_Source"] == "workbook_demo" for row in response.json()["records"]))

    def test_admin_token_protects_create_update_delete(self) -> None:
        with patch.dict(os.environ, {
            "ASTRA_DB_API_ENDPOINT": "https://example.apps.astra.datastax.com",
            "ASTRA_DB_APPLICATION_TOKEN": "private-token",
            "CATALOG_WRITE_TOKEN": "write-token",
        }):
            payload = {
                "Item_Identifier": "SKU-1",
                "Item_Type": "Dairy",
                "Outlet_Identifier": "OUT-1",
                "Item_MRP": 4.5,
                "Stock_Quantity": 7,
            }
            response = self.client.post("/api/catalog", json=payload)
            self.assertEqual(response.status_code, 401)

            headers = {"X-Catalog-Write-Token": "write-token"}
            response = self.client.post("/api/catalog", json=payload, headers=headers)
            self.assertEqual(response.status_code, 201)
            record_id = response.json()["record"]["_id"]
            self.assertEqual(response.json()["record"]["Stock_Status"], "Low Stock")

            response = self.client.patch(
                f"/api/catalog/{record_id}",
                json={"Stock_Quantity": 25},
                headers=headers,
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["record"]["Stock_Status"], "In Stock")

            response = self.client.delete(f"/api/catalog/{record_id}", headers=headers)
            self.assertEqual(response.status_code, 204)
            self.assertNotIn(record_id, self.collection.documents)

    def test_health_checks_all_crud_operations_and_cleans_probe(self) -> None:
        database_patch = patch("inventory_api.get_database")
        database_patch.start()
        self.addCleanup(database_patch.stop)

        with patch.dict(os.environ, {
            "ASTRA_DB_API_ENDPOINT": "https://example.apps.astra.datastax.com",
            "ASTRA_DB_APPLICATION_TOKEN": "private-token",
        }):
            response = self.client.get("/api/health")

        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["status"], "CONNECTED")
        self.assertTrue(all(result["operations"].values()))
        self.assertEqual(self.collection.documents, {})

    def test_authentication_failure_is_disconnected_without_leaking_credentials(self) -> None:
        with patch.dict(os.environ, {
            "ASTRA_DB_API_ENDPOINT": "https://example.apps.astra.datastax.com",
            "ASTRA_DB_APPLICATION_TOKEN": "must-not-appear-in-response",
        }), patch(
            "inventory_api.get_database",
            side_effect=AstraStoreError(
                "Astra DB authentication failed; verify the application token.",
                reachable=True,
                authenticated=False,
            ),
        ):
            response = self.client.get("/api/health")

        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["status"], "DISCONNECTED")
        self.assertTrue(result["reachable"])
        self.assertFalse(result["authenticated"])
        self.assertNotIn("must-not-appear-in-response", response.text)

    def test_astra_failure_uses_simulation_only_when_enabled(self) -> None:
        with patch.dict(os.environ, {
            "ASTRA_DB_API_ENDPOINT": "https://example.apps.astra.datastax.com",
            "ASTRA_DB_APPLICATION_TOKEN": "private-token",
            "ALLOW_SIMULATION": "true",
        }), patch(
            "inventory_api.get_catalog_collection",
            side_effect=AstraStoreError("Astra DB authentication failed; verify the application token."),
        ):
            response = self.client.get("/api/catalog")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "SIMULATION MODE")
        self.assertIn("authentication failed", response.json()["message"])
        self.assertTrue(all(
            record["Data_Source"] == "workbook_demo"
            for record in response.json()["records"]
        ))

    def test_astra_failure_is_not_hidden_without_simulation_opt_in(self) -> None:
        with patch.dict(os.environ, {
            "ASTRA_DB_API_ENDPOINT": "https://example.apps.astra.datastax.com",
            "ASTRA_DB_APPLICATION_TOKEN": "private-token",
        }), patch(
            "inventory_api.get_catalog_collection",
            side_effect=AstraStoreError("Astra DB authentication failed; verify the application token."),
        ):
            response = self.client.get("/api/catalog")

        self.assertEqual(response.status_code, 503)
        self.assertIn("authentication failed", response.json()["detail"])
        self.assertNotIn("private-token", response.text)

    def test_health_does_not_claim_connected_when_crud_is_incomplete(self) -> None:
        original_update = self.collection.update_one
        self.collection.update_one = lambda _filter, _update: FakeResult(0)
        database_patch = patch("inventory_api.get_database")
        database_patch.start()
        self.addCleanup(database_patch.stop)

        with patch.dict(os.environ, {
            "ASTRA_DB_API_ENDPOINT": "https://example.apps.astra.datastax.com",
            "ASTRA_DB_APPLICATION_TOKEN": "private-token",
        }):
            response = self.client.get("/api/health")

        self.collection.update_one = original_update
        self.assertEqual(response.json()["status"], "DISCONNECTED")
        self.assertFalse(response.json()["operations"]["update"])
        self.assertEqual(self.collection.documents, {})

    def test_dashboard_and_schema_are_served(self) -> None:
        self.assertEqual(self.client.get("/").status_code, 200)
        response = self.client.get("/api/schema")
        self.assertEqual(response.status_code, 200)
        self.assertIn("CREATE KEYSPACE", response.json()["schema"])


if __name__ == "__main__":
    unittest.main()
