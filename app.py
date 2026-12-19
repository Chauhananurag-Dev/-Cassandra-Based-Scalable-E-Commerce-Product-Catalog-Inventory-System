"""Vercel-compatible FastAPI application for CatalogScale."""

from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from inventory_api import router

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env.local", override=False)

app = FastAPI(
    title="CatalogScale",
    description="Product catalog and inventory dashboard using direct Apache Cassandra CQL.",
    version="1.0.0",
)
app.include_router(router)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.get("/", include_in_schema=False)
def dashboard() -> FileResponse:
    return FileResponse(ROOT / "templates" / "index.html", media_type="text/html")


@app.get("/api/schema")
def read_schema() -> dict[str, str]:
    return {"schema": (ROOT / "schema.cql").read_text(encoding="utf-8")}
