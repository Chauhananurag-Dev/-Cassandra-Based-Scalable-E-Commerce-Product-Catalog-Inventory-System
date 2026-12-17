"""Server-side Astra DB Data API access."""

import os
from pathlib import Path
from typing import Any

from astrapy import DataAPIClient
from astrapy.collection import Collection
from astrapy.database import Database
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env.local", override=False)

DATABASE_NAME = "db_anurag"
COLLECTION_NAME = "inventory_catalog"

_cached_signature: tuple[str, str] | None = None
_cached_database: Database | None = None


class AstraStoreError(Exception):
    """Safe-to-display Astra DB failure."""

    def __init__(
        self,
        message: str,
        *,
        reachable: bool | None = None,
        authenticated: bool | None = None,
    ) -> None:
        super().__init__(message)
        self.reachable = reachable
        self.authenticated = authenticated


def _http_status_code(exc: Exception) -> int | None:
    status_code = getattr(exc, "status_code", None)
    if status_code is None:
        status_code = getattr(getattr(exc, "response", None), "status_code", None)
    return status_code if isinstance(status_code, int) else None

def safe_error(exc: Exception) -> str:
    status_code = _http_status_code(exc)
    if status_code == 401:
        return "Astra DB authentication failed; verify the application token."
    if status_code == 403:
        return "Astra DB denied access; verify the token permissions."
    if status_code == 404:
        return "The Astra DB endpoint or database resource was not found."
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return "Astra DB could not be reached; verify the endpoint and database status."
    return (
        f"Astra DB request failed ({type(exc).__name__}); "
        "verify the endpoint, token permissions, and database status."
    )


def astra_credentials_configured() -> bool:
    return bool(
        os.getenv("ASTRA_DB_API_ENDPOINT", "").strip()
        and os.getenv("ASTRA_DB_APPLICATION_TOKEN", "").strip()
    )


def simulation_enabled() -> bool:
    return os.getenv("ALLOW_SIMULATION", "").strip().lower() in {"1", "true", "yes"}


def get_database() -> Database:
    global _cached_database, _cached_signature

    endpoint = os.getenv("ASTRA_DB_API_ENDPOINT", "").strip()
    token = os.getenv("ASTRA_DB_APPLICATION_TOKEN", "").strip()
    if not endpoint or not token:
        raise AstraStoreError(
            "Set ASTRA_DB_API_ENDPOINT and ASTRA_DB_APPLICATION_TOKEN to connect to Astra DB."
        )
    if not endpoint.startswith("https://"):
        raise AstraStoreError("ASTRA_DB_API_ENDPOINT must use HTTPS.")

    signature = (endpoint, token)
    if _cached_database is not None and _cached_signature == signature:
        return _cached_database

    try:
        database = DataAPIClient().get_database(endpoint, token=token)
        database_info = database.info()
        actual_name = getattr(database_info, "name", None)
        if actual_name and actual_name.casefold() != DATABASE_NAME.casefold():
            raise AstraStoreError(
                f"The configured endpoint identifies '{actual_name}', not '{DATABASE_NAME}'."
            )
    except AstraStoreError:
        raise
    except Exception as exc:
        status_code = _http_status_code(exc)
        raise AstraStoreError(
            safe_error(exc),
            reachable=status_code in {401, 403, 404},
            authenticated=status_code == 403,
        ) from None

    _cached_signature = signature
    _cached_database = database
    return database


def get_catalog_collection() -> Collection[dict[str, Any]]:
    try:
        database = get_database()
        collection_names = database.list_collection_names()
        if COLLECTION_NAME not in collection_names:
            try:
                database.create_collection(COLLECTION_NAME)
            except Exception:
                if COLLECTION_NAME not in database.list_collection_names():
                    raise
        return database.get_collection(COLLECTION_NAME)
    except AstraStoreError:
        raise
    except Exception as exc:
        status_code = _http_status_code(exc)
        raise AstraStoreError(
            safe_error(exc),
            reachable=status_code in {401, 403, 404},
            authenticated=status_code == 403,
        ) from None
