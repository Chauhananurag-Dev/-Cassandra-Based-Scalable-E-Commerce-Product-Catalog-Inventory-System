"""HTTP routes for Astra-backed inventory and explicit simulation mode."""

import hmac
import json
import os
from functools import lru_cache
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Header, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, Field

from astra_store import (
    AstraStoreError,
    astra_credentials_configured,
    get_catalog_collection,
    get_database,
    safe_error,
    simulation_enabled,
)
from data_loader import assign_primary_node, load_catalog_data, murmur3_sim_token

router = APIRouter(prefix="/api")


class CatalogRecordInput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    Item_Identifier: str = Field(min_length=1, max_length=80)
    Item_Type: str = Field(min_length=1, max_length=120)
    Outlet_Identifier: str = Field(min_length=1, max_length=40)
    Item_MRP: float = Field(ge=0)
    Stock_Quantity: int = Field(ge=0, le=2_147_483_647)
    Reorder_Threshold: int = Field(default=15, ge=0, le=2_147_483_647)
    Item_Weight: float = Field(default=0, ge=0)
    Item_Fat_Content: str = "Unknown"
    Item_Visibility: float = Field(default=0, ge=0)
    Outlet_Establishment_Year: int = Field(default=0, ge=0)
    Outlet_Size: str = "Unknown"
    Outlet_Location_Type: str = "Unknown"
    Outlet_Type: str = "Unknown"
    Item_Outlet_Sales: float = Field(default=0, ge=0)


class CatalogRecordPatch(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    Stock_Quantity: int | None = Field(default=None, ge=0, le=2_147_483_647)
    Reorder_Threshold: int | None = Field(default=None, ge=0, le=2_147_483_647)
    Item_MRP: float | None = Field(default=None, ge=0)
    Item_Outlet_Sales: float | None = Field(default=None, ge=0)


def _record_id(item_identifier: str, outlet_identifier: str) -> str:
    if "::" in item_identifier or "::" in outlet_identifier:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Item and outlet identifiers cannot contain '::'.",
        )
    return f"{item_identifier}::{outlet_identifier}"


def _derive_fields(record: dict[str, Any]) -> dict[str, Any]:
    threshold = int(record["Reorder_Threshold"])
    quantity = int(record["Stock_Quantity"])
    record["Stock_Status"] = (
        "Critical" if quantity <= 5 else "Low Stock" if quantity <= threshold else "In Stock"
    )
    token = murmur3_sim_token(
        f"{record['Item_Type']}:{record['Outlet_Identifier']}"
    )
    record["Partition_Token"] = token
    record["Primary_Node"] = assign_primary_node(token)
    return record


@lru_cache(maxsize=1)
def _simulation_records() -> tuple[dict[str, Any], ...]:
    frame = load_catalog_data()
    rows = json.loads(frame.to_json(orient="records"))
    records = []
    for row in rows:
        row["_id"] = _record_id(row["Item_Identifier"], row["Outlet_Identifier"])
        row["Data_Source"] = "workbook_demo"
        records.append(row)
    return tuple(records)


def _mode_and_error() -> tuple[str, str | None]:
    if astra_credentials_configured():
        return "CONNECTED", None
    if simulation_enabled():
        return "SIMULATION MODE", (
            "Astra credentials are not configured; showing workbook-derived demo data."
        )
    return "DISCONNECTED", (
        "Configure ASTRA_DB_API_ENDPOINT and ASTRA_DB_APPLICATION_TOKEN, "
        "or explicitly enable ALLOW_SIMULATION for a local demo."
    )


def _read_catalog() -> tuple[str, str | None, list[dict[str, Any]]]:
    mode, error = _mode_and_error()
    if mode == "SIMULATION MODE":
        return mode, error, list(_simulation_records())
    if mode == "DISCONNECTED":
        raise HTTPException(status_code=503, detail=error)

    try:
        collection = get_catalog_collection()
        records = list(collection.find({}, limit=10000))
        return "CONNECTED", None, records
    except AstraStoreError as exc:
        if simulation_enabled():
            return "SIMULATION MODE", str(exc), list(_simulation_records())
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except Exception as exc:
        message = safe_error(exc)
        if simulation_enabled():
            return "SIMULATION MODE", message, list(_simulation_records())
        raise HTTPException(status_code=503, detail=message) from None


def _require_write_token(token: str | None) -> None:
    expected = os.getenv("CATALOG_WRITE_TOKEN", "").strip()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="Catalog mutations are disabled until CATALOG_WRITE_TOKEN is configured.",
        )
    if not token or not hmac.compare_digest(token, expected):
        raise HTTPException(status_code=401, detail="A valid catalog write token is required.")


def _require_live_collection() -> Any:
    if not astra_credentials_configured():
        raise HTTPException(status_code=503, detail="Astra DB credentials are not configured.")
    try:
        return get_catalog_collection()
    except AstraStoreError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except Exception as exc:
        raise HTTPException(status_code=503, detail=safe_error(exc)) from None


def _safe_probe(collection: Any) -> tuple[dict[str, bool], str | None]:
    operations = {"create": False, "read": False, "update": False, "delete": False}
    probe_id = f"__catalogscale_probe__{uuid4().hex}"
    inserted = False
    error_message = None

    try:
        collection.insert_one({"_id": probe_id, "probe": "created"})
        inserted = True
        operations["create"] = True

        found = collection.find_one({"_id": probe_id})
        operations["read"] = found is not None
        if not operations["read"]:
            raise RuntimeError("Probe document was not returned after insert.")

        update_result = collection.update_one(
            {"_id": probe_id}, {"$set": {"probe": "updated"}}
        )
        operations["update"] = bool(update_result.update_info.get("n"))
        if not operations["update"]:
            raise RuntimeError("Probe document could not be updated.")
    except Exception as exc:
        error_message = safe_error(exc)
    finally:
        if inserted:
            try:
                delete_result = collection.delete_one({"_id": probe_id})
                operations["delete"] = bool(delete_result.deleted_count)
                if not operations["delete"] and error_message is None:
                    error_message = "The temporary database probe could not be removed."
            except Exception as exc:
                operations["delete"] = False
                error_message = safe_error(exc)

    return operations, error_message


@router.get("/health")
def health() -> dict[str, Any]:
    mode, error = _mode_and_error()
    if mode != "CONNECTED":
        return {
            "status": mode,
            "database": "db_anurag",
            "reachable": False,
            "authenticated": False,
            "collection": "inventory_catalog",
            "operations": {"create": False, "read": False, "update": False, "delete": False},
            "message": error,
        }

    try:
        get_database()
    except AstraStoreError as exc:
        if simulation_enabled():
            return {
                "status": "SIMULATION MODE",
                "database": "db_anurag",
                "reachable": bool(exc.reachable),
                "authenticated": bool(exc.authenticated),
                "collection": "inventory_catalog",
                "operations": {"create": False, "read": False, "update": False, "delete": False},
                "message": f"Astra DB unavailable; showing demo data. {exc}",
            }
        return {
            "status": "DISCONNECTED",
            "database": "db_anurag",
            "reachable": bool(exc.reachable),
            "authenticated": bool(exc.authenticated),
            "collection": "inventory_catalog",
            "operations": {"create": False, "read": False, "update": False, "delete": False},
            "message": str(exc),
        }
    except Exception as exc:
        message = safe_error(exc)
        if simulation_enabled():
            return {
                "status": "SIMULATION MODE",
                "database": "db_anurag",
                "reachable": False,
                "authenticated": False,
                "collection": "inventory_catalog",
                "operations": {"create": False, "read": False, "update": False, "delete": False},
                "message": f"Astra DB unavailable; showing demo data. {message}",
            }
        return {
            "status": "DISCONNECTED",
            "database": "db_anurag",
            "reachable": False,
            "authenticated": False,
            "collection": "inventory_catalog",
            "operations": {"create": False, "read": False, "update": False, "delete": False},
            "message": message,
        }

    try:
        collection = get_catalog_collection()
    except AstraStoreError as exc:
        if simulation_enabled():
            return {
                "status": "SIMULATION MODE",
                "database": "db_anurag",
                "reachable": bool(exc.reachable) if exc.reachable is not None else True,
                "authenticated": bool(exc.authenticated) if exc.authenticated is not None else True,
                "collection": "inventory_catalog",
                "collection_ready": False,
                "operations": {"create": False, "read": False, "update": False, "delete": False},
                "message": f"Astra collection unavailable; showing demo data. {exc}",
            }
        return {
            "status": "DISCONNECTED",
            "database": "db_anurag",
            "reachable": bool(exc.reachable) if exc.reachable is not None else True,
            "authenticated": bool(exc.authenticated) if exc.authenticated is not None else True,
            "collection": "inventory_catalog",
            "collection_ready": False,
            "operations": {"create": False, "read": False, "update": False, "delete": False},
            "message": str(exc),
        }
    except Exception as exc:
        message = safe_error(exc)
        if simulation_enabled():
            return {
                "status": "SIMULATION MODE",
                "database": "db_anurag",
                "reachable": True,
                "authenticated": True,
                "collection": "inventory_catalog",
                "collection_ready": False,
                "operations": {"create": False, "read": False, "update": False, "delete": False},
                "message": f"Astra collection unavailable; showing demo data. {message}",
            }
        return {
            "status": "DISCONNECTED",
            "database": "db_anurag",
            "reachable": True,
            "authenticated": True,
            "collection": "inventory_catalog",
            "collection_ready": False,
            "operations": {"create": False, "read": False, "update": False, "delete": False},
            "message": message,
        }

    operations, probe_error = _safe_probe(collection)
    all_operations_available = all(operations.values())
    if not all_operations_available and simulation_enabled():
        return {
            "status": "SIMULATION MODE",
            "database": "db_anurag",
            "reachable": True,
            "authenticated": True,
            "collection": "inventory_catalog",
            "collection_ready": True,
            "operations": operations,
            "message": f"Astra operations are incomplete; showing demo data. {probe_error or ''}".strip(),
        }
    return {
        "status": "CONNECTED" if all_operations_available else "DISCONNECTED",
        "database": "db_anurag",
        "reachable": True,
        "authenticated": True,
        "collection": "inventory_catalog",
        "collection_ready": True,
        "operations": operations,
        "message": probe_error,
    }


@router.get("/catalog")
def read_catalog() -> dict[str, Any]:
    mode, error, records = _read_catalog()
    return {
        "status": mode,
        "message": error,
        "records": records,
        "record_limit": 10000,
    }


@router.post("/catalog", status_code=status.HTTP_201_CREATED)
def create_record(
    payload: CatalogRecordInput,
    response: Response,
    x_catalog_write_token: str | None = Header(default=None),
) -> dict[str, Any]:
    _require_write_token(x_catalog_write_token)
    collection = _require_live_collection()
    record = _derive_fields(payload.model_dump())
    record["_id"] = _record_id(record["Item_Identifier"], record["Outlet_Identifier"])
    record["Data_Source"] = "manual"
    try:
        collection.insert_one(record)
    except Exception as exc:
        message = safe_error(exc)
        if "duplicate" in type(exc).__name__.lower():
            raise HTTPException(status_code=409, detail="That item already exists for this outlet.") from None
        raise HTTPException(status_code=503, detail=message) from None
    response.headers["Cache-Control"] = "no-store"
    return {"record": record}


@router.patch("/catalog/{record_id}")
def update_record(
    record_id: str,
    payload: CatalogRecordPatch,
    x_catalog_write_token: str | None = Header(default=None),
) -> dict[str, Any]:
    _require_write_token(x_catalog_write_token)
    collection = _require_live_collection()
    updates = payload.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(status_code=422, detail="Provide at least one supported field to update.")
    try:
        current = collection.find_one({"_id": record_id})
        if current is None:
            raise HTTPException(status_code=404, detail="Catalog record not found.")
        updated = {**current, **updates}
        _derive_fields(updated)
        updates["Stock_Status"] = updated["Stock_Status"]
        updates["Partition_Token"] = updated["Partition_Token"]
        updates["Primary_Node"] = updated["Primary_Node"]
        collection.update_one({"_id": record_id}, {"$set": updates})
        refreshed = collection.find_one({"_id": record_id})
        return {"record": refreshed}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail=safe_error(exc)) from None


@router.delete("/catalog/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_record(
    record_id: str,
    x_catalog_write_token: str | None = Header(default=None),
) -> Response:
    _require_write_token(x_catalog_write_token)
    collection = _require_live_collection()
    try:
        result = collection.delete_one({"_id": record_id})
    except Exception as exc:
        raise HTTPException(status_code=503, detail=safe_error(exc)) from None
    if not result.deleted_count:
        raise HTTPException(status_code=404, detail="Catalog record not found.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
