"""HTTP routes for CQL-backed inventory and explicit simulation mode."""

import hmac
import json
import os
from functools import lru_cache
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from auth import (
    SESSION_COOKIE,
    SESSION_TTL_SECONDS,
    auth_configured,
    create_session,
    read_session,
    verify_admin_credentials,
)
from cassandra_store import (
    CassandraStoreError,
    KEYSPACE,
    credentials_configured,
    delete_record as cql_delete_record,
    get_record as cql_get_record,
    get_session,
    list_records,
    probe_operations,
    safe_error,
    save_record,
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


class AdminLogin(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)


def _record_id(item_identifier: str, outlet_identifier: str) -> str:
    if "::" in item_identifier or "::" in outlet_identifier:
        raise HTTPException(status_code=422, detail="Item and outlet identifiers cannot contain '::'.")
    return f"{item_identifier}::{outlet_identifier}"


def _split_record_id(record_id: str) -> tuple[str, str]:
    parts = record_id.split("::")
    if len(parts) != 2 or not all(parts):
        raise HTTPException(status_code=404, detail="Catalog record not found.")
    return parts[0], parts[1]


def _derive_fields(record: dict[str, Any]) -> dict[str, Any]:
    quantity = int(record["Stock_Quantity"])
    threshold = int(record["Reorder_Threshold"])
    record["Stock_Status"] = "Critical" if quantity <= 5 else "Low Stock" if quantity <= threshold else "In Stock"
    token = murmur3_sim_token(f"{record['Item_Type']}:{record['Outlet_Identifier']}")
    record["Partition_Token"] = token
    record["Primary_Node"] = assign_primary_node(token)
    return record


@lru_cache(maxsize=1)
def _simulation_records() -> tuple[dict[str, Any], ...]:
    rows = json.loads(load_catalog_data().to_json(orient="records"))
    records = []
    for row in rows:
        row["_id"] = _record_id(row["Item_Identifier"], row["Outlet_Identifier"])
        row["Data_Source"] = "workbook_demo"
        records.append(row)
    return tuple(records)


def _read_catalog() -> tuple[str, str | None, list[dict[str, Any]]]:
    if not credentials_configured():
        if simulation_enabled():
            return "SIMULATION MODE", "Cassandra connection settings are not configured; showing workbook-derived demo data.", list(_simulation_records())
        raise HTTPException(status_code=503, detail="Configure Apache Cassandra connection settings or explicitly enable ALLOW_SIMULATION.")
    try:
        return "CONNECTED", None, list_records()
    except Exception as exc:
        message = safe_error(exc)
        if simulation_enabled():
            return "SIMULATION MODE", f"Apache Cassandra unavailable; showing demo data. {message}", list(_simulation_records())
        raise HTTPException(status_code=503, detail=message) from None


def _require_admin(request: Request, csrf_token: str | None) -> str:
    session = read_session(request.cookies.get(SESSION_COOKIE))
    if session is None:
        raise HTTPException(status_code=401, detail="Sign in to manage the catalog.")
    if not csrf_token or not hmac.compare_digest(csrf_token, session["csrf"]):
        raise HTTPException(status_code=403, detail="The request could not be verified. Refresh your admin session.")
    return session["sub"]


def _secure_cookie() -> bool:
    return os.getenv("VERCEL", "").strip() == "1" or os.getenv("COOKIE_SECURE", "").strip().lower() in {"1", "true", "yes"}


def _require_session() -> Any:
    if not credentials_configured():
        raise HTTPException(status_code=503, detail="Apache Cassandra connection settings are not configured.")
    try:
        return get_session()
    except CassandraStoreError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except Exception as exc:
        raise HTTPException(status_code=503, detail=safe_error(exc)) from None


@router.get("/health")
def health() -> dict[str, Any]:
    if not credentials_configured():
        mode = "SIMULATION MODE" if simulation_enabled() else "DISCONNECTED"
        return {
            "status": mode, "database": "Apache Cassandra (CQL)",
            "keyspace": KEYSPACE,
            "reachable": False, "authenticated": False,
            "operations": {"create": False, "read": False, "update": False, "delete": False},
            "message": "Cassandra connection settings are not configured; showing demo data." if simulation_enabled() else "Configure CASSANDRA_CONTACT_POINTS and CASSANDRA_KEYSPACE.",
        }
    try:
        get_session()
        operations, error = probe_operations()
        connected = all(operations.values())
        return {
            "status": "CONNECTED" if connected else "DISCONNECTED",
            "database": "Apache Cassandra (CQL)",
            "keyspace": KEYSPACE,
            "reachable": True, "authenticated": True,
            "tables_ready": connected, "operations": operations, "message": error,
        }
    except Exception as exc:
        message = safe_error(exc)
        if simulation_enabled():
            return {
                "status": "SIMULATION MODE", "database": "Apache Cassandra (CQL)",
                "keyspace": KEYSPACE,
                "reachable": False, "authenticated": False,
                "operations": {"create": False, "read": False, "update": False, "delete": False},
                "message": f"Apache Cassandra unavailable; showing demo data. {message}",
            }
        return {
            "status": "DISCONNECTED", "database": "Apache Cassandra (CQL)",
            "keyspace": KEYSPACE,
            "reachable": False, "authenticated": False,
            "operations": {"create": False, "read": False, "update": False, "delete": False},
            "message": message,
        }


@router.get("/auth/session")
def read_auth_session(request: Request, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    session = read_session(request.cookies.get(SESSION_COOKIE))
    if session is None:
        return {"authenticated": False}
    return {"authenticated": True, "username": session["sub"], "csrf_token": session["csrf"]}


@router.post("/auth/login")
def login(payload: AdminLogin, response: Response) -> dict[str, Any]:
    if not auth_configured():
        raise HTTPException(
            status_code=503,
            detail="Configure ADMIN_USERNAME, ADMIN_PASSWORD_HASH, and a SESSION_SECRET with at least 32 bytes.",
        )
    try:
        authenticated = verify_admin_credentials(payload.username, payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    if not authenticated:
        raise HTTPException(status_code=401, detail="Invalid username or password.")
    token, csrf_token = create_session(payload.username)
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        secure=_secure_cookie(),
        samesite="lax",
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"
    return {"authenticated": True, "username": payload.username, "csrf_token": csrf_token}


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, x_csrf_token: str | None = Header(default=None)) -> Response:
    _require_admin(request, x_csrf_token)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(
        key=SESSION_COOKIE,
        httponly=True,
        secure=_secure_cookie(),
        samesite="lax",
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/catalog")
def read_catalog() -> dict[str, Any]:
    mode, error, records = _read_catalog()
    return {"status": mode, "message": error, "records": records, "record_limit": 10000}


@router.post("/catalog", status_code=status.HTTP_201_CREATED)
def create_record(payload: CatalogRecordInput, response: Response, request: Request, x_csrf_token: str | None = Header(default=None)) -> dict[str, Any]:
    _require_admin(request, x_csrf_token)
    _require_session()
    record = _derive_fields(payload.model_dump())
    record["_id"] = _record_id(record["Item_Identifier"], record["Outlet_Identifier"])
    record["Data_Source"] = "manual"
    try:
        if not save_record(record, insert_only=True):
            raise HTTPException(status_code=409, detail="That item already exists for this outlet.")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail=safe_error(exc)) from None
    response.headers["Cache-Control"] = "no-store"
    return {"record": record}


@router.patch("/catalog/{record_id}")
def update_record(record_id: str, payload: CatalogRecordPatch, request: Request, x_csrf_token: str | None = Header(default=None)) -> dict[str, Any]:
    _require_admin(request, x_csrf_token)
    _require_session()
    updates = payload.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(status_code=422, detail="Provide at least one supported field to update.")
    item_identifier, outlet_identifier = _split_record_id(record_id)
    try:
        record = cql_get_record(item_identifier, outlet_identifier)
        if record is None:
            raise HTTPException(status_code=404, detail="Catalog record not found.")
        record.update(updates)
        _derive_fields(record)
        save_record(record)
        return {"record": record}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail=safe_error(exc)) from None


@router.delete("/catalog/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_record(record_id: str, request: Request, x_csrf_token: str | None = Header(default=None)) -> Response:
    _require_admin(request, x_csrf_token)
    _require_session()
    item_identifier, outlet_identifier = _split_record_id(record_id)
    try:
        if cql_get_record(item_identifier, outlet_identifier) is None:
            raise HTTPException(status_code=404, detail="Catalog record not found.")
        cql_delete_record(item_identifier, outlet_identifier)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail=safe_error(exc)) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)
