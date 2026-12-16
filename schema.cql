-- ============================================================================
-- Apache Cassandra CQL Schema
-- Project: Cassandra-Based Scalable E-Commerce Product Catalog & Inventory System
-- Keyspace: ecommerce_catalog (NetworkTopologyStrategy, RF=3)
-- ============================================================================

CREATE KEYSPACE IF NOT EXISTS ecommerce_catalog
WITH replication = {
    'class': 'NetworkTopologyStrategy',
    'dc_tier1': 3,
    'dc_tier2': 2,
    'dc_tier3': 2
}
AND durable_writes = true;

USE ecommerce_catalog;

-- 1. Query Pattern: Fetch product catalog by category (Partitioned by item_type)
CREATE TABLE IF NOT EXISTS products_by_category (
    item_type text,
    item_mrp double,
    item_identifier text,
    item_weight double,
    item_fat_content text,
    item_visibility double,
    PRIMARY KEY ((item_type), item_mrp, item_identifier)
) WITH CLUSTERING ORDER BY (item_mrp DESC, item_identifier ASC)
  AND compaction = {'class': 'LeveledCompactionStrategy'}
  AND comment = 'Optimized for category browsing sorted by price';

-- 2. Query Pattern: Direct SKU lookup across distributed nodes
CREATE TABLE IF NOT EXISTS products_by_id (
    item_identifier text PRIMARY KEY,
    item_type text,
    item_weight double,
    item_fat_content text,
    item_mrp double,
    item_visibility double
) WITH compaction = {'class': 'SizeTieredCompactionStrategy'};

-- 3. Query Pattern: Distributed inventory per outlet/warehouse node
CREATE TABLE IF NOT EXISTS inventory_by_outlet (
    outlet_identifier text,
    item_type text,
    item_identifier text,
    stock_quantity int,
    reorder_threshold int,
    stock_status text,
    item_mrp double,
    item_outlet_sales double,
    outlet_size text,
    outlet_location_type text,
    outlet_type text,
    last_updated timestamp,
    PRIMARY KEY ((outlet_identifier), item_type, item_identifier)
) WITH CLUSTERING ORDER BY (item_type ASC, item_identifier ASC)
  AND compaction = {'class': 'LeveledCompactionStrategy'};

-- 4. Query Pattern: Global stock availability for a given SKU across all outlets
CREATE TABLE IF NOT EXISTS inventory_by_item (
    item_identifier text,
    outlet_identifier text,
    stock_quantity int,
    stock_status text,
    item_outlet_sales double,
    outlet_location_type text,
    last_updated timestamp,
    PRIMARY KEY ((item_identifier), outlet_identifier)
);

-- 5. Query Pattern: Low-stock & out-of-stock alerts partitioned by outlet
CREATE TABLE IF NOT EXISTS low_stock_alerts (
    outlet_identifier text,
    stock_status text,
    item_identifier text,
    item_type text,
    stock_quantity int,
    reorder_threshold int,
    PRIMARY KEY ((outlet_identifier), stock_status, item_identifier)
);
