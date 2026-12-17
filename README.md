# CatalogScale

CatalogScale is a six-tab product catalog and inventory dashboard. The original
Streamlit presentation has been moved to a Vercel-compatible FastAPI application
that serves the dashboard and its API from the same origin.

## Architecture and data behavior

- **Production UI and backend:** Python FastAPI (`app.py`) with HTML, CSS, and
  JavaScript under `templates/` and `static/`.
- **Database:** Astra DB Serverless Data API through the official `astrapy`
  client. The endpoint identifies the Astra database; the app verifies that its
  reported database name is `db_anurag`.
- **Data model:** one document per SKU/outlet in the `inventory_catalog`
  collection in Astra's `default_keyspace`. Documents retain the workbook field
  names and use a composite `_id` (`Item_Identifier::Outlet_Identifier`).
- **Original schema:** `schema.cql` remains available for reference only. The
  app does not execute CQL, create the CQL keyspace/tables, or apply their
  replication or consistency settings.
- **Legacy local demo:** `streamlit_demo.py` retains the old Streamlit screen.
  It is explicitly marked as simulation-only; it is not the production app.

### Real data and simulation

When both Astra variables are configured, the API attempts Astra first. Catalog
reads use `inventory_catalog`; the app never silently substitutes workbook
data after an Astra failure. Set `ALLOW_SIMULATION=true` explicitly to allow a
workbook-derived fallback. The UI then displays **SIMULATION MODE** and labels
the stock, token-ring, topology, latency, throughput, and availability values
as illustrative rather than live cluster telemetry.

The Excel source contains sales/catalog values, not actual warehouse stock.
`Stock_Quantity`, `Stock_Status`, token assignments, and node assignments are
derived demo values. The one-time import script marks those documents with
`Data_Source=workbook_demo` so that the UI keeps this distinction visible.

To initialize or top up the collection, configure Astra credentials locally in
`.env.local`, then run:

```powershell
python scripts/seed_astra.py
```

The importer creates `inventory_catalog` if needed and inserts only rows whose
composite IDs are missing. It does not update or delete existing documents.
Existing non-workbook documents are preserved. Do not run the importer if you
do not want workbook-derived demo records added to your database.

## Astra API and security

| Variable | Required | Purpose |
| --- | --- | --- |
| `ASTRA_DB_API_ENDPOINT` | For live DB mode | HTTPS API endpoint copied from the `db_anurag` database details |
| `ASTRA_DB_APPLICATION_TOKEN` | For live DB mode | Astra application token; server-side only |
| `CATALOG_WRITE_TOKEN` | For create/update/delete | Separate long random admin token; never use the Astra token here |
| `ALLOW_SIMULATION` | No | Explicit simulation opt-in; defaults to `false` |

Copy `.env.example` to `.env.local` for local work and replace placeholders
locally. `.env.local`, `.env`, and `.env.*` are Git-ignored. Never put Astra
credentials in HTML, JavaScript, or browser storage.

The `GET /api/health` endpoint reports connectivity, authentication, collection
readiness, and create/read/update/delete capability. It tests CRUD with a
unique temporary probe document and removes that probe; it does not modify
catalog records. CRUD routes require `X-Catalog-Write-Token` matching
`CATALOG_WRITE_TOKEN`. They are disabled if that server-side setting is absent.

## Run locally

Install the Vercel-compatible application dependencies and start FastAPI:

```powershell
python -m pip install -r requirements.txt
python -m uvicorn app:app --reload
```

Open `http://127.0.0.1:8000`. For the demo data path, set
`ALLOW_SIMULATION=true` in `.env.local`. If Astra credentials are present and
valid, Astra takes precedence.

To run the retained Streamlit demo instead:

```powershell
python -m pip install -r requirements-streamlit.txt
python -m streamlit run streamlit_demo.py
```

That legacy screen is always a demo and does not connect to Astra.

## Vercel setup

Vercel detects the FastAPI application from `app.py` and `requirements.txt`.
`vercel.json` includes the dashboard assets, schema, and workbook required by the
Python Function. No separate frontend build command, output directory, API
rewrite, or localhost URL is required.

Configure the Vercel project:

- **Root Directory:** repository root (`./`)
- **Framework/runtime:** Python / FastAPI (auto-detected)
- **Build Command:** leave at the detected/default setting
- **Output Directory:** leave unset
- **Environment Variables:** add the four names in the table above for the
  Production environment. Set `ALLOW_SIMULATION=false` in production.
- **Python version:** `3.14`, selected by `.python-version`

The application token and write token must be configured as server-side Vercel
environment variables. Redeploy after changing them. Do not add a custom
`ASTRA_DB_NAME`; the endpoint is verified against the expected Astra name
`db_anurag`.

## API routes

- `GET /api/health` — live connection/authentication and CRUD probe, or explicit
  simulation/disconnected status.
- `GET /api/catalog` — reads live Astra documents or explicitly enabled demo
  records.
- `POST /api/catalog` — create a record.
- `PATCH /api/catalog/{record_id}` — update supported inventory/price fields.
- `DELETE /api/catalog/{record_id}` — delete a record.
- `GET /api/schema` — returns the reference CQL file.

## Validation and limitations

Run local checks with:

```powershell
python -m unittest discover -s tests -v
python -m compileall -q app.py astra_store.py inventory_api.py data_loader.py scripts tests
```

The Data API supports document CRUD used by this app. This integration does not
provide arbitrary CQL, multi-table CQL transactions, CQL consistency levels,
replication configuration, node-level topology, or live Cassandra performance
telemetry. Those concepts remain explanatory demo content in the dashboard.

## Push to GitHub

After reviewing the diff, commit and push it to the branch connected to Vercel:

```powershell
git add .
git commit -m "Connect CatalogScale to Astra DB and prepare Vercel"
git push origin <branch-name>
```

Pushing does not deploy unless the repository is connected to Vercel's Git
integration. No deployment is triggered by these local code changes.
