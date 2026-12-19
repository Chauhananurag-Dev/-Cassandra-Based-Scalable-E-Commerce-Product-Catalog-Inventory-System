"""Direct Apache Cassandra CQL connection and catalog operations."""

import os
import ssl
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from cassandra.auth import PlainTextAuthProvider
from cassandra.cluster import Cluster, Session
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env.local", override=False)

KEYSPACE = os.getenv("CASSANDRA_KEYSPACE", "default_keyspace").strip()
TABLE = "inventory_by_outlet"
OUTLETS_TABLE = "catalog_outlets"

_cluster: Cluster | None = None
_session: Session | None = None
_signature: tuple[tuple[str, ...], int, str, str | None, str | None, bool, str | None] | None = None


class CassandraStoreError(Exception):
    """Safe-to-display Cassandra connection or query failure."""


def _contact_points() -> tuple[str, ...]:
    configured = os.getenv("CASSANDRA_CONTACT_POINTS", "127.0.0.1")
    return tuple(dict.fromkeys(host.strip() for host in configured.split(",") if host.strip()))


def _connection_settings() -> tuple[tuple[str, ...], int, str, str | None, str | None, bool, str | None]:
    hosts = _contact_points()
    if not hosts or not KEYSPACE:
        raise CassandraStoreError(
            "Configure CASSANDRA_CONTACT_POINTS and CASSANDRA_KEYSPACE before connecting."
        )

    try:
        port = int(os.getenv("CASSANDRA_PORT", "9042").strip())
    except ValueError:
        raise CassandraStoreError("CASSANDRA_PORT must be a number between 1 and 65535.") from None
    if not 1 <= port <= 65535:
        raise CassandraStoreError("CASSANDRA_PORT must be a number between 1 and 65535.")

    username = os.getenv("CASSANDRA_USERNAME", "").strip() or None
    password = os.getenv("CASSANDRA_PASSWORD", "") or None
    if bool(username) != bool(password):
        raise CassandraStoreError("Set both CASSANDRA_USERNAME and CASSANDRA_PASSWORD, or leave both empty.")

    ssl_value = os.getenv("CASSANDRA_SSL", "").strip().lower()
    if ssl_value not in {"", "0", "false", "no", "1", "true", "yes"}:
        raise CassandraStoreError("CASSANDRA_SSL must be true or false.")
    use_ssl = ssl_value in {"1", "true", "yes"}
    ca_cert_path = os.getenv("CASSANDRA_CA_CERT_PATH", "").strip() or None
    if ca_cert_path and not use_ssl:
        raise CassandraStoreError("Set CASSANDRA_SSL=true when configuring CASSANDRA_CA_CERT_PATH.")
    if ca_cert_path and not Path(ca_cert_path).is_file():
        raise CassandraStoreError("CASSANDRA_CA_CERT_PATH must point to a readable CA certificate file.")
    return hosts, port, KEYSPACE, username, password, use_ssl, ca_cert_path


def credentials_configured() -> bool:
    return bool(_contact_points() and KEYSPACE)


def simulation_enabled() -> bool:
    return os.getenv("ALLOW_SIMULATION", "").strip().lower() in {"1", "true", "yes"}


def safe_error(exc: Exception) -> str:
    if isinstance(exc, CassandraStoreError):
        return str(exc)
    name = type(exc).__name__.lower()
    if "authentication" in name:
        return "Cassandra authentication failed; verify CASSANDRA_USERNAME and CASSANDRA_PASSWORD."
    if "unauthorized" in name or "permission" in name:
        return "Cassandra denied access; verify the account permissions for the configured keyspace."
    if "timeout" in name or "connection" in name or "nohostavailable" in name:
        return "Apache Cassandra could not be reached; verify its contact points, port, and network access."
    return f"Cassandra request failed ({type(exc).__name__}); verify the server and CQL permissions."


def get_session() -> Session:
    global _cluster, _session, _signature
    settings = _connection_settings()
    hosts, port, keyspace, username, password, use_ssl, ca_cert_path = settings
    if _session is not None and _signature == settings:
        return _session
    try:
        if _cluster is not None:
            _cluster.shutdown()
        auth_provider = PlainTextAuthProvider(username, password) if username and password else None
        ssl_context = ssl.create_default_context(cafile=ca_cert_path) if use_ssl else None
        _cluster = Cluster(
            contact_points=list(hosts),
            port=port,
            auth_provider=auth_provider,
            ssl_context=ssl_context,
        )
        _session = _cluster.connect(keyspace)
        _signature = settings
        return _session
    except Exception as exc:
        _session = None
        _cluster = None
        _signature = None
        raise CassandraStoreError(safe_error(exc)) from None


def list_records() -> list[dict[str, Any]]:
    session = get_session()
    outlets = session.execute(
        f"SELECT outlet_identifier FROM {OUTLETS_TABLE} WHERE registry_id = %s",
        ("catalog",),
    )
    records: list[dict[str, Any]] = []
    for outlet in outlets:
        rows = session.execute(
            f"SELECT * FROM {TABLE} WHERE outlet_identifier = %s",
            (outlet.outlet_identifier,),
        )
        records.extend(_to_record(row) for row in rows)
    return records


def get_record(item_identifier: str, outlet_identifier: str) -> dict[str, Any] | None:
    row = get_session().execute(
        f"SELECT * FROM {TABLE} WHERE outlet_identifier = %s AND item_identifier = %s",
        (outlet_identifier, item_identifier),
    ).one()
    return _to_record(row) if row else None


def save_record(record: dict[str, Any], *, insert_only: bool = False) -> bool:
    session = get_session()
    fields = (
        "item_identifier", "item_type", "outlet_identifier", "item_mrp",
        "stock_quantity", "reorder_threshold", "item_weight", "item_fat_content",
        "item_visibility", "outlet_establishment_year", "outlet_size",
        "outlet_location_type", "outlet_type", "item_outlet_sales", "stock_status",
        "partition_token", "primary_node", "data_source", "last_updated",
    )
    values = (
        record["Item_Identifier"], record["Item_Type"], record["Outlet_Identifier"],
        record["Item_MRP"], record["Stock_Quantity"], record["Reorder_Threshold"],
        record.get("Item_Weight", 0), record.get("Item_Fat_Content", "Unknown"),
        record.get("Item_Visibility", 0), record.get("Outlet_Establishment_Year", 0),
        record.get("Outlet_Size", "Unknown"), record.get("Outlet_Location_Type", "Unknown"),
        record.get("Outlet_Type", "Unknown"), record.get("Item_Outlet_Sales", 0),
        record["Stock_Status"], record["Partition_Token"], record["Primary_Node"],
        record.get("Data_Source", "manual"), datetime.utcnow(),
    )
    columns = ", ".join(fields)
    placeholders = ", ".join(["%s"] * len(fields))
    conditional = " IF NOT EXISTS" if insert_only else ""
    result = session.execute(
        f"INSERT INTO {TABLE} ({columns}) VALUES ({placeholders}){conditional}",
        values,
    )
    applied = bool(result.was_applied) if insert_only else True
    if not applied:
        return False
    session.execute(
        f"INSERT INTO {OUTLETS_TABLE} (registry_id, outlet_identifier) VALUES (%s, %s)",
        ("catalog", record["Outlet_Identifier"]),
    )
    return True


def delete_record(item_identifier: str, outlet_identifier: str) -> bool:
    get_session().execute(
        f"DELETE FROM {TABLE} WHERE outlet_identifier = %s AND item_identifier = %s",
        (outlet_identifier, item_identifier),
    )
    return True


def probe_operations() -> tuple[dict[str, bool], str | None]:
    operations = {"create": False, "read": False, "update": False, "delete": False}
    item_id = f"__probe__{uuid4().hex}"
    outlet_id = "__catalogscale_probe__"
    session = get_session()
    try:
        session.execute(
            f"INSERT INTO {TABLE} (outlet_identifier, item_identifier, item_type, stock_quantity, reorder_threshold, stock_status, item_mrp, item_weight, item_fat_content, item_visibility, outlet_establishment_year, outlet_size, outlet_location_type, outlet_type, item_outlet_sales, partition_token, primary_node, data_source, last_updated) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (outlet_id, item_id, "probe", 1, 1, "Critical", 0.0, 0.0, "Unknown", 0.0, 0, "Unknown", "Unknown", "Unknown", 0.0, 0, "probe", "health_probe", datetime.utcnow()),
        )
        operations["create"] = True
        found = session.execute(
            f"SELECT item_identifier FROM {TABLE} WHERE outlet_identifier = %s AND item_identifier = %s",
            (outlet_id, item_id),
        ).one()
        operations["read"] = found is not None
        session.execute(
            f"UPDATE {TABLE} SET stock_quantity = %s WHERE outlet_identifier = %s AND item_identifier = %s",
            (2, outlet_id, item_id),
        )
        operations["update"] = True
        session.execute(
            f"DELETE FROM {TABLE} WHERE outlet_identifier = %s AND item_identifier = %s",
            (outlet_id, item_id),
        )
        operations["delete"] = True
        return operations, None
    except Exception as exc:
        if operations["create"]:
            try:
                session.execute(
                    f"DELETE FROM {TABLE} WHERE outlet_identifier = %s AND item_identifier = %s",
                    (outlet_id, item_id),
                )
                operations["delete"] = True
            except Exception:
                pass
        return operations, safe_error(exc)


def _to_record(row: Any) -> dict[str, Any]:
    names = {
        "item_identifier": "Item_Identifier", "item_type": "Item_Type",
        "outlet_identifier": "Outlet_Identifier", "item_mrp": "Item_MRP",
        "stock_quantity": "Stock_Quantity", "reorder_threshold": "Reorder_Threshold",
        "item_weight": "Item_Weight", "item_fat_content": "Item_Fat_Content",
        "item_visibility": "Item_Visibility",
        "outlet_establishment_year": "Outlet_Establishment_Year",
        "outlet_size": "Outlet_Size", "outlet_location_type": "Outlet_Location_Type",
        "outlet_type": "Outlet_Type", "item_outlet_sales": "Item_Outlet_Sales",
        "stock_status": "Stock_Status", "partition_token": "Partition_Token",
        "primary_node": "Primary_Node", "data_source": "Data_Source",
    }
    result = {target: getattr(row, source) for source, target in names.items()}
    result["_id"] = f"{result['Item_Identifier']}::{result['Outlet_Identifier']}"
    return result
