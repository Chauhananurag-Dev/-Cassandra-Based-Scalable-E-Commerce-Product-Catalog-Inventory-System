"""
Data Loader & Apache Cassandra Cluster Simulator
Loads the BlinkIT Grocery Catalog dataset and models distributed Cassandra
partitioning (Murmur3Partitioner), replication (RF=3), and inventory metrics.
"""

import hashlib
from pathlib import Path
import pandas as pd
import numpy as np

EXCEL_FILE = Path(__file__).parent / "Tableau BlinkIT Grocery Project U16955293080 (4).xlsx"

CASSANDRA_NODES = [
    {"node": "Node-01", "dc": "dc_tier1", "rack": "rack-1a", "ip": "10.0.1.11"},
    {"node": "Node-02", "dc": "dc_tier1", "rack": "rack-1b", "ip": "10.0.1.12"},
    {"node": "Node-03", "dc": "dc_tier2", "rack": "rack-2a", "ip": "10.0.2.11"},
    {"node": "Node-04", "dc": "dc_tier2", "rack": "rack-2b", "ip": "10.0.2.12"},
    {"node": "Node-05", "dc": "dc_tier3", "rack": "rack-3a", "ip": "10.0.3.11"},
    {"node": "Node-06", "dc": "dc_tier3", "rack": "rack-3b", "ip": "10.0.3.12"},
]


def murmur3_sim_token(key: str) -> int:
    """Deterministic 64-bit signed token simulating Cassandra Murmur3Partitioner."""
    digest = hashlib.md5(key.encode("utf-8")).digest()
    val = int.from_bytes(digest[:8], byteorder="big", signed=True)
    return val


def assign_primary_node(token: int) -> str:
    """Map a 64-bit token onto one of the 6 ring nodes."""
    idx = abs(token) % len(CASSANDRA_NODES)
    return CASSANDRA_NODES[idx]["node"]


def check_live_cassandra(host: str = "127.0.0.1", port: int = 9042) -> tuple[bool, str]:
    """Check if a live local Apache Cassandra node is reachable."""
    try:
        from cassandra.cluster import Cluster  # type: ignore

        cluster = Cluster([host], port=port, connect_timeout=1.5)
        session = cluster.connect()
        row = session.execute("SELECT release_version FROM system.local").one()
        version = row.release_version if row else "Unknown"
        cluster.shutdown()
        return True, f"Connected to Apache Cassandra {version} ({host}:{port})"
    except Exception as exc:
        return False, f"Simulation Mode (no live node at {host}:{port}: {type(exc).__name__})"


def load_catalog_data() -> pd.DataFrame:
    """Load, clean, and enrich the BlinkIT Excel dataset for Cassandra analytics."""
    df = pd.read_excel(EXCEL_FILE, engine="openpyxl")

    # Normalize fat content labels
    fat_map = {
        "LF": "Low Fat",
        "low fat": "Low Fat",
        "Low Fat": "Low Fat",
        "reg": "Regular",
        "Regular": "Regular",
    }
    df["Item_Fat_Content"] = df["Item_Fat_Content"].map(fat_map).fillna("Low Fat")

    # Fill missing weights with category median, and missing outlet sizes with 'Medium'
    df["Item_Weight"] = df.groupby("Item_Type")["Item_Weight"].transform(
        lambda s: s.fillna(s.median())
    )
    df["Outlet_Size"] = df["Outlet_Size"].fillna("Medium")

    # Compute deterministic inventory quantities & stock status
    rng = np.random.default_rng(seed=42)
    base_stock = np.clip((df["Item_Outlet_Sales"] / df["Item_MRP"]).round().astype(int), 2, 120)
    jitter = rng.integers(-5, 25, size=len(df))
    df["Stock_Quantity"] = np.clip(base_stock + jitter, 0, 150)
    df["Reorder_Threshold"] = 15

    df["Stock_Status"] = np.where(
        df["Stock_Quantity"] <= 5,
        "Critical",
        np.where(df["Stock_Quantity"] <= df["Reorder_Threshold"], "Low Stock", "In Stock"),
    )

    # Cassandra Murmur3 partition token & primary node assignment (partition key: Item_Type + Outlet)
    partition_keys = df["Item_Type"].astype(str) + ":" + df["Outlet_Identifier"].astype(str)
    tokens = partition_keys.map(murmur3_sim_token)
    df["Partition_Token"] = tokens
    df["Primary_Node"] = tokens.map(assign_primary_node)

    return df
