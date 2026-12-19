-- Create the configured keyspace in Apache Cassandra before initializing tables.
-- The app connects to CASSANDRA_KEYSPACE and this file creates its tables.

CREATE TABLE IF NOT EXISTS inventory_by_outlet (
    outlet_identifier text,
    item_identifier text,
    item_type text,
    item_mrp double,
    stock_quantity int,
    reorder_threshold int,
    item_weight double,
    item_fat_content text,
    item_visibility double,
    outlet_establishment_year int,
    outlet_size text,
    outlet_location_type text,
    outlet_type text,
    item_outlet_sales double,
    stock_status text,
    partition_token bigint,
    primary_node text,
    data_source text,
    last_updated timestamp,
    PRIMARY KEY ((outlet_identifier), item_identifier)
);

-- Small registry of outlet partitions used by the dashboard to read the
-- catalog without a table scan. Each outlet's records live in the table above.
CREATE TABLE IF NOT EXISTS catalog_outlets (
    registry_id text,
    outlet_identifier text,
    PRIMARY KEY ((registry_id), outlet_identifier)
);
