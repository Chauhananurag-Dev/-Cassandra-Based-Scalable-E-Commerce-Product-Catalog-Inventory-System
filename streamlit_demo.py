"""
CatalogScale — Cassandra-Based Scalable E-Commerce Product Catalog & Inventory System
Legacy Streamlit demonstration dashboard. Production uses the FastAPI app.
"""

from pathlib import Path
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from data_loader import CASSANDRA_NODES, load_catalog_data

st.set_page_config(
    page_title="CatalogScale · Cassandra E-Commerce Inventory",
    page_icon="🗄️",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# ── Custom CSS (FraudTrace-inspired clean light theme + dark hero card) ──────
st.markdown(
    """
<style>
    .stApp { background-color: #f8f9fc; color: #1e1b4b; }
    .block-container { padding-top: 1.5rem; padding-bottom: 2rem; max-width: 1380px; }
    .header-bar {
        display: flex; justify-content: space-between; align-items: center;
        padding: 0.75rem 1.25rem; background: #ffffff; border-radius: 14px;
        border: 1px solid #e5e7eb; margin-bottom: 1.25rem;
    }
    .brand-title { font-size: 1.35rem; font-weight: 700; color: #4f46e5; margin: 0; }
    .brand-sub { font-size: 0.85rem; color: #6b7280; margin-left: 0.5rem; }
    .status-pill {
        background: #ede9fe; color: #5b21b6; padding: 0.35rem 0.85rem;
        border-radius: 999px; font-size: 0.8rem; font-weight: 600;
    }
    .kpi-card {
        background: #ffffff; border: 1px solid #e5e7eb; border-radius: 14px;
        padding: 1.1rem 1.25rem; box-shadow: 0 1px 3px rgba(0,0,0,0.03);
    }
    .kpi-label { font-size: 0.82rem; color: #6b7280; font-weight: 600; margin-bottom: 0.25rem; }
    .kpi-value { font-size: 1.75rem; font-weight: 700; color: #111827; line-height: 1.2; }
    .kpi-sub { font-size: 0.78rem; color: #6b7280; margin-top: 0.25rem; }
    .hero-card {
        background: linear-gradient(135deg, #1e1b4b 0%, #312e81 100%);
        border-radius: 16px; padding: 1.25rem; color: #ffffff;
    }
    .pipeline-step {
        background: #ffffff; border: 1px solid #e5e7eb; border-left: 4px solid #6366f1;
        border-radius: 10px; padding: 0.85rem 1.1rem; margin-bottom: 0.6rem;
        font-size: 0.92rem;
    }
    .step-num { color: #4f46e5; font-weight: 700; margin-right: 0.6rem; }
</style>
""",
    unsafe_allow_html=True,
)


@st.cache_data(show_spinner="Loading distributed catalog & partition ring...")
def get_data() -> pd.DataFrame:
    return load_catalog_data()


df = get_data()

# ── Top Header ───────────────────────────────────────────────────────────────
st.markdown(
    f"""
<div class="header-bar">
    <div>
        <span class="brand-title">🗄️ CatalogScale</span>
        <span class="brand-sub">Cassandra-Based Scalable E-Commerce Product Catalog &amp; Inventory System</span>
    </div>
    <div class="status-pill">SIMULATION MODE · workbook-derived demo data</div>
</div>
""",
    unsafe_allow_html=True,
)

# ── Navigation Tabs ──────────────────────────────────────────────────────────
tab_overview, tab_analytics, tab_explorer, tab_perf, tab_pipeline, tab_reports = st.tabs(
    [
        "Overview",
        "Catalog Analytics",
        "Inventory Explorer",
        "Cluster Performance",
        "Cassandra Pipeline",
        "Reports & CQL",
    ]
)

# =============================================================================
# TAB 1: OVERVIEW
# =============================================================================
with tab_overview:
    st.subheader("Distributed catalog overview")
    st.caption(
        f"Keyspace `ecommerce_catalog` · `RF=3` · `{len(df):,}` SKU-Outlet records · "
        f"`{df['Item_Identifier'].nunique():,}` unique SKUs · `{df['Outlet_Identifier'].nunique()}` outlet nodes"
    )

    outlets = sorted(df["Outlet_Identifier"].unique())
    selected_outlet = st.selectbox(
        "Inspect Outlet / Warehouse Partition",
        options=["All Outlets"] + outlets,
        index=0,
    )

    view_df = df if selected_outlet == "All Outlets" else df[df["Outlet_Identifier"] == selected_outlet]

    col_left, col_right = st.columns([1.65, 1])

    with col_left:
        outlet_agg = (
            df.groupby("Outlet_Identifier", as_index=False)
            .agg(Total_Stock=("Stock_Quantity", "sum"), SKUs=("Item_Identifier", "count"))
            .sort_values("Outlet_Identifier")
        )
        colors = [
            "#fbbf24" if o == selected_outlet else "#818cf8"
            for o in outlet_agg["Outlet_Identifier"]
        ]
        fig_bar = go.Figure(
            go.Bar(
                x=outlet_agg["Outlet_Identifier"],
                y=outlet_agg["Total_Stock"],
                marker_color=colors,
                text=outlet_agg["Total_Stock"],
                textposition="outside",
            )
        )
        fig_bar.update_layout(
            title="Inventory units by outlet node",
            paper_bgcolor="#1e1b4b",
            plot_bgcolor="#1e1b4b",
            font=dict(color="#f8fafc"),
            height=330,
            margin=dict(l=20, r=20, t=45, b=25),
            xaxis_title="Outlet Node",
            yaxis_title="Stock Units",
        )
        st.plotly_chart(fig_bar, use_container_width=True)

    with col_right:
        status_counts = view_df["Stock_Status"].value_counts().reset_index()
        status_counts.columns = ["Status", "Count"]
        fig_donut = px.pie(
            status_counts,
            names="Status",
            values="Count",
            hole=0.62,
            color="Status",
            color_discrete_map={
                "In Stock": "#10b981",
                "Low Stock": "#f59e0b",
                "Critical": "#ef4444",
            },
            title=f"Inventory health mix ({selected_outlet})",
        )
        fig_donut.update_layout(
            height=330,
            margin=dict(l=15, r=15, t=45, b=15),
            paper_bgcolor="#ffffff",
        )
        st.plotly_chart(fig_donut, use_container_width=True)

    # KPI Row
    k1, k2, k3, k4 = st.columns(4)
    with k1:
        st.markdown(
            f"""<div class="kpi-card">
            <div class="kpi-label">Catalog Records</div>
            <div class="kpi-value">{len(view_df):,}</div>
            <div class="kpi-sub">{view_df['Item_Identifier'].nunique():,} unique SKUs</div>
            </div>""",
            unsafe_allow_html=True,
        )
    with k2:
        st.markdown(
            f"""<div class="kpi-card">
            <div class="kpi-label">Total Stock Units</div>
            <div class="kpi-value">{int(view_df['Stock_Quantity'].sum()):,}</div>
            <div class="kpi-sub">Across {view_df['Outlet_Identifier'].nunique()} outlet(s)</div>
            </div>""",
            unsafe_allow_html=True,
        )
    with k3:
        low_crit = int(view_df["Stock_Status"].isin(["Low Stock", "Critical"]).sum())
        st.markdown(
            f"""<div class="kpi-card">
            <div class="kpi-label">Reorder Alerts</div>
            <div class="kpi-value">{low_crit:,}</div>
            <div class="kpi-sub">Low Stock + Critical SKUs</div>
            </div>""",
            unsafe_allow_html=True,
        )
    with k4:
        total_sales = view_df["Item_Outlet_Sales"].sum() / 1e6
        st.markdown(
            f"""<div class="kpi-card">
            <div class="kpi-label">Catalog Sales Volume</div>
            <div class="kpi-value">{total_sales:.2f}M</div>
            <div class="kpi-sub">Avg MRP: {view_df['Item_MRP'].mean():.2f}</div>
            </div>""",
            unsafe_allow_html=True,
        )

    st.markdown("#### Top high-value SKUs")
    top_skus = (
        view_df.sort_values("Item_Outlet_Sales", ascending=False)
        .head(8)[
            [
                "Item_Identifier",
                "Item_Type",
                "Outlet_Identifier",
                "Item_MRP",
                "Stock_Quantity",
                "Stock_Status",
                "Item_Outlet_Sales",
                "Primary_Node",
            ]
        ]
    )
    st.dataframe(top_skus, use_container_width=True, hide_index=True)

# =============================================================================
# TAB 2: CATALOG ANALYTICS
# =============================================================================
with tab_analytics:
    st.subheader("Catalog & revenue analytics")
    c1, c2 = st.columns(2)

    with c1:
        cat_sales = (
            df.groupby("Item_Type", as_index=False)["Item_Outlet_Sales"]
            .sum()
            .sort_values("Item_Outlet_Sales", ascending=True)
        )
        fig_cat = px.bar(
            cat_sales,
            x="Item_Outlet_Sales",
            y="Item_Type",
            orientation="h",
            title="Total sales by product category (partition key)",
            color="Item_Outlet_Sales",
            color_continuous_scale="Purples",
        )
        fig_cat.update_layout(height=460, margin=dict(l=10, r=10, t=40, b=10))
        st.plotly_chart(fig_cat, use_container_width=True)

    with c2:
        tier_sales = (
            df.groupby(["Outlet_Location_Type", "Outlet_Type"], as_index=False)["Item_Outlet_Sales"]
            .sum()
        )
        fig_tier = px.bar(
            tier_sales,
            x="Outlet_Location_Type",
            y="Item_Outlet_Sales",
            color="Outlet_Type",
            barmode="group",
            title="Sales distribution by outlet tier & type",
        )
        fig_tier.update_layout(height=460, margin=dict(l=10, r=10, t=40, b=10))
        st.plotly_chart(fig_tier, use_container_width=True)

# =============================================================================
# TAB 3: INVENTORY EXPLORER
# =============================================================================
with tab_explorer:
    st.subheader("Search distributed inventory")
    f1, f2, f3, f4 = st.columns([1.4, 1, 1, 1])
    with f1:
        search_q = st.text_input("Search Item ID", placeholder="e.g. FDA15")
    with f2:
        cat_filter = st.selectbox("Category", ["All"] + sorted(df["Item_Type"].unique()))
    with f3:
        out_filter = st.selectbox("Outlet", ["All"] + sorted(df["Outlet_Identifier"].unique()))
    with f4:
        stat_filter = st.selectbox("Stock Status", ["All", "In Stock", "Low Stock", "Critical"])

    filt = df.copy()
    if search_q:
        filt = filt[filt["Item_Identifier"].str.contains(search_q.strip(), case=False, na=False)]
    if cat_filter != "All":
        filt = filt[filt["Item_Type"] == cat_filter]
    if out_filter != "All":
        filt = filt[filt["Outlet_Identifier"] == out_filter]
    if stat_filter != "All":
        filt = filt[filt["Stock_Status"] == stat_filter]

    st.caption(f"Showing **{len(filt):,}** of **{len(df):,}** records")
    st.download_button(
        "↓ Export filtered CSV",
        data=filt.to_csv(index=False).encode("utf-8"),
        file_name="cassandra_inventory_filtered.csv",
        mime="text/csv",
    )
    st.dataframe(
        filt[
            [
                "Item_Identifier",
                "Item_Type",
                "Outlet_Identifier",
                "Stock_Quantity",
                "Stock_Status",
                "Item_MRP",
                "Item_Outlet_Sales",
                "Primary_Node",
                "Partition_Token",
            ]
        ],
        use_container_width=True,
        hide_index=True,
    )

# =============================================================================
# TAB 4: CLUSTER PERFORMANCE
# =============================================================================
with tab_perf:
    st.subheader("Cassandra cluster performance & partitioning")
    st.warning(
        "Illustrative demo metrics only. These values are not measured from a live "
        "Cassandra or Astra DB cluster."
    )
    p1, p2, p3, p4 = st.columns(4)
    p1.metric("Replication Factor", "RF = 3", "NetworkTopologyStrategy")
    p2.metric("Read Consistency", "QUORUM", "2 of 3 replicas")
    p3.metric("P99 Read Latency (V2)", "3.8 ms", "-94% vs V1 full scan")
    p4.metric("Cluster Availability", "99.99%", "Zero single point of failure")

    col_a, col_b = st.columns(2)
    with col_a:
        node_dist = df["Primary_Node"].value_counts().reset_index()
        node_dist.columns = ["Node", "Partitions"]
        fig_nodes = px.bar(
            node_dist.sort_values("Node"),
            x="Node",
            y="Partitions",
            title="Murmur3Partitioner token distribution across 6 nodes",
            color="Partitions",
            color_continuous_scale=[
                [0, "#E0E7FF"],
                [0.5, "#6366F1"],
                [1, "#312E81"],
            ],
        )
        st.plotly_chart(fig_nodes, use_container_width=True)

    with col_b:
        comp_df = pd.DataFrame(
            {
                "Query Model": ["V1 · Unpartitioned Scan", "V2 · Composite Partition Key"],
                "P99 Latency (ms)": [64.2, 3.8],
                "Throughput (ops/sec)": [1450, 28400],
            }
        )
        st.markdown("#### Query Model Comparison (V1 vs V2)")
        st.dataframe(comp_df, use_container_width=True, hide_index=True)
        st.info(
            "**V2** partitions by `(outlet_identifier, item_type)` and `(item_type, item_mrp)` "
            "to eliminate cross-node scatter-gather queries."
        )

# =============================================================================
# TAB 5: CASSANDRA PIPELINE
# =============================================================================
with tab_pipeline:
    st.subheader("Distributed Cassandra read/write pipeline")
    st.warning(
        "Simulation only. This pipeline describes the demo model, not live Astra DB "
        "infrastructure or telemetry."
    )
    steps = [
        ("01", "Dataset Ingestion · 8,523 BlinkIT catalog & outlet records loaded"),
        ("02", "Coordinator Node · Client request routed to any stateless coordinator"),
        ("03", "Murmur3Partitioner · 64-bit token computed from partition key"),
        ("04", "Token Ring · Primary node + 2 replica nodes selected (RF=3)"),
        ("05", "Write Path · Sequential append to CommitLog + in-memory Memtable"),
        ("06", "Compaction · Memtable flushed to immutable SSTables (LeveledCompaction)"),
        ("07", "Consistency · QUORUM acknowledgment returned to client"),
        ("08", "Streamlit · Real-time catalog & inventory analytics rendered"),
    ]
    for num, desc in steps:
        st.markdown(
            f'<div class="pipeline-step"><span class="step-num">{num}</span>{desc}</div>',
            unsafe_allow_html=True,
        )

    st.markdown("#### Cluster Topology (6 Nodes · 3 Data Centers)")
    st.dataframe(pd.DataFrame(CASSANDRA_NODES), use_container_width=True, hide_index=True)

# =============================================================================
# TAB 6: REPORTS & CQL
# =============================================================================
with tab_reports:
    st.subheader("CQL Schema & Exportable Reports")
    schema_path = Path(__file__).parent / "schema.cql"
    if schema_path.exists():
        st.code(schema_path.read_text(encoding="utf-8"), language="sql")

    st.download_button(
        "↓ Download Full Enriched Catalog CSV",
        data=df.to_csv(index=False).encode("utf-8"),
        file_name="cassandra_full_catalog.csv",
        mime="text/csv",
    )
