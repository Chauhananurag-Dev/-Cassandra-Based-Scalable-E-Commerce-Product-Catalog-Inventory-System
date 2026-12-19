"""Insert missing workbook records into Cassandra without overwriting data."""

import json

from cassandra_store import get_session, list_records, save_record
from data_loader import load_catalog_data
from inventory_api import _derive_fields, _record_id


def main() -> None:
    session = get_session()
    existing = {
        record["_id"]
        for record in list_records()
    }
    rows = json.loads(load_catalog_data().to_json(orient="records"))
    inserted = 0
    for row in rows:
        row["_id"] = _record_id(str(row["Item_Identifier"]), str(row["Outlet_Identifier"]))
        if row["_id"] in existing:
            continue
        row["Data_Source"] = "workbook_demo"
        _derive_fields(row)
        save_record(row)
        inserted += 1
    print(f"Connected to Apache Cassandra keyspace: {session.keyspace}")
    print(f"Workbook records: {len(rows)}")
    print(f"Already present (left unchanged): {len(rows) - inserted}")
    print(f"Inserted workbook demo records: {inserted}")


if __name__ == "__main__":
    main()
