"""Append missing workbook catalog records to Astra DB without overwriting data."""

import json

from astra_store import COLLECTION_NAME, get_catalog_collection, get_database
from data_loader import load_catalog_data


def main() -> None:
    database = get_database()
    collection = get_catalog_collection()

    existing_ids = set()
    for document in collection.find(
        {},
        projection={"_id": True, "Item_Identifier": True, "Outlet_Identifier": True},
    ):
        if document.get("_id") is not None:
            existing_ids.add(document["_id"])
        if document.get("Item_Identifier") and document.get("Outlet_Identifier"):
            existing_ids.add(
                f"{document['Item_Identifier']}::{document['Outlet_Identifier']}"
            )

    rows = json.loads(load_catalog_data().to_json(orient="records"))
    missing = []
    for row in rows:
        item_identifier = str(row["Item_Identifier"])
        outlet_identifier = str(row["Outlet_Identifier"])
        document_id = f"{item_identifier}::{outlet_identifier}"
        if document_id in existing_ids:
            continue
        row["_id"] = document_id
        row["Data_Source"] = "workbook_demo"
        missing.append(row)

    inserted_count = 0
    for start in range(0, len(missing), 100):
        batch = missing[start : start + 100]
        result = collection.insert_many(batch, ordered=False, concurrency=2)
        inserted_count += len(result.inserted_ids)

    print(f"Connected to database {database.info().name}.")
    print(f"Collection: {COLLECTION_NAME}")
    print(f"Workbook records: {len(rows)}")
    print(f"Already present (left unchanged): {len(rows) - len(missing)}")
    print(f"Inserted missing records: {inserted_count}")


if __name__ == "__main__":
    main()
