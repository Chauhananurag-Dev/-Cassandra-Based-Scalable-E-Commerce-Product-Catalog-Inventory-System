"""
Data Loader & Apache Cassandra Cluster Simulator
Loads the BlinkIT Grocery Catalog dataset and models distributed Cassandra
partitioning (Murmur3Partitioner), replication (RF=3), and inventory metrics.
"""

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
    """Return Cassandra's signed Murmur3Partitioner token for a UTF-8 key."""
    data = key.encode("utf-8")
    mask = (1 << 64) - 1

    def rotl(value: int, bits: int) -> int:
        return ((value << bits) | (value >> (64 - bits))) & mask

    def fmix(value: int) -> int:
        value ^= value >> 33
        value = (value * 0xFF51AFD7ED558CCD) & mask
        value ^= value >> 33
        value = (value * 0xC4CEB9FE1A85EC53) & mask
        value ^= value >> 33
        return value

    h1 = h2 = 0
    c1, c2 = 0x87C37B91114253D5, 0x4CF5AD432745937F
    block_end = len(data) - len(data) % 16
    for offset in range(0, block_end, 16):
        k1 = int.from_bytes(data[offset : offset + 8], "little")
        k2 = int.from_bytes(data[offset + 8 : offset + 16], "little")
        k1 = (rotl((k1 * c1) & mask, 31) * c2) & mask
        h1 ^= k1
        h1 = (rotl(h1, 27) + h2) & mask
        h1 = (h1 * 5 + 0x52DCE729) & mask
        k2 = (rotl((k2 * c2) & mask, 33) * c1) & mask
        h2 ^= k2
        h2 = (rotl(h2, 31) + h1) & mask
        h2 = (h2 * 5 + 0x38495AB5) & mask

    tail = data[block_end:]
    k1 = k2 = 0
    if len(tail) > 8:
        k2 = int.from_bytes(tail[8:], "little")
        k2 = (rotl((k2 * c2) & mask, 33) * c1) & mask
        h2 ^= k2
    if tail:
        k1 = int.from_bytes(tail[:8], "little")
        k1 = (rotl((k1 * c1) & mask, 31) * c2) & mask
        h1 ^= k1

    length = len(data)
    h1 ^= length
    h2 ^= length
    h1 = (h1 + h2) & mask
    h2 = (h2 + h1) & mask
    h1 = fmix(h1)
    h2 = fmix(h2)
    h1 = (h1 + h2) & mask
    return h1 if h1 < (1 << 63) else h1 - (1 << 64)


def assign_primary_node(token: int) -> str:
    """Map a token to an evenly spaced illustrative segment of a signed ring."""
    ring_offset = token + (1 << 63)
    idx = min(ring_offset * len(CASSANDRA_NODES) // (1 << 64), len(CASSANDRA_NODES) - 1)
    return CASSANDRA_NODES[idx]["node"]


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
