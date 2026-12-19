"""Create CatalogScale tables in the configured Apache Cassandra keyspace."""

from pathlib import Path

from cassandra_store import get_session


def main() -> None:
    schema = (Path(__file__).resolve().parents[1] / "schema.cql").read_text(encoding="utf-8")
    session = get_session()
    for statement in schema.split(";"):
        statement = "\n".join(line for line in statement.splitlines() if not line.strip().startswith("--")).strip()
        if statement:
            session.execute(statement)
    print("CatalogScale CQL tables are ready.")


if __name__ == "__main__":
    main()
