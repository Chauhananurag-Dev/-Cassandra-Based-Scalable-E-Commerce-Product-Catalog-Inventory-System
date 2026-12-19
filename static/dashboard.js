const state = {
  records: [], filtered: [], status: "DISCONNECTED", canWrite: false,
  authenticated: false, username: "", csrfToken: "", page: 1, pageSize: 250,
};
const byId = (id) => document.getElementById(id);
const sourceColumns = [
  "Item_Identifier", "Item_Type", "Outlet_Identifier", "Item_MRP",
  "Stock_Quantity", "Stock_Status", "Item_Outlet_Sales", "Primary_Node",
  "Partition_Token", "Data_Source",
];
const nodeData = [
  { node: "Node-01", dc: "dc_tier1", rack: "rack-1a", ip: "10.0.1.11" },
  { node: "Node-02", dc: "dc_tier1", rack: "rack-1b", ip: "10.0.1.12" },
  { node: "Node-03", dc: "dc_tier2", rack: "rack-2a", ip: "10.0.2.11" },
  { node: "Node-04", dc: "dc_tier2", rack: "rack-2b", ip: "10.0.2.12" },
  { node: "Node-05", dc: "dc_tier3", rack: "rack-3a", ip: "10.0.3.11" },
  { node: "Node-06", dc: "dc_tier3", rack: "rack-3b", ip: "10.0.3.12" },
];

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);
}

function number(value) {
  return Number(value) || 0;
}

function format(value) {
  return number(value).toLocaleString(undefined, { maximumFractionDigits: 2 });
}

function money(value) {
  return number(value).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

async function requestJson(url, options = {}) {
  const response = await fetch(url, { cache: "no-store", ...options });
  let payload = {};
  try { payload = await response.json(); } catch { /* Response may be empty. */ }
  if (response.status === 401 && url !== "/api/auth/login") {
    state.authenticated = false;
    state.username = "";
    state.csrfToken = "";
    renderAuthState();
    applyStatus(state.status);
  }
  if (!response.ok) throw new Error(payload.detail || `Request failed (${response.status}).`);
  return payload;
}

function applyStatus(status, message = "") {
  state.status = status;
  const pill = byId("connection-status");
  pill.textContent = status;
  pill.className = `status-pill ${
    status === "CONNECTED" ? "status-connected" :
    status === "SIMULATION MODE" ? "status-simulation" : "status-disconnected"
  }`;
  const banner = byId("connection-message");
  const demoNotice = status === "SIMULATION MODE"
    ? "No live Cassandra data is being shown. Stock levels, partition tokens, nodes, and performance figures are illustrative."
    : "";
  const content = [message, demoNotice].filter(Boolean).join(" ");
  banner.hidden = !content;
  banner.textContent = content;
  banner.className = `connection-message ${
    status === "CONNECTED" ? "connected" :
    status === "SIMULATION MODE" ? "simulation" : "disconnected"
  }`;
  document.querySelectorAll(".admin-form button, .admin-form input, .admin-form select, #delete-record").forEach((control) => {
    control.disabled = status !== "CONNECTED" || !state.canWrite || !state.authenticated;
  });
}

function renderAuthState() {
  byId("login-form").hidden = state.authenticated;
  byId("admin-signed-in").hidden = !state.authenticated;
  byId("admin-actions").hidden = !state.authenticated;
  byId("admin-user").textContent = state.username;
}

function tableHtml(columns, rows) {
  if (!rows.length) return '<div class="chart-empty">No records to display.</div>';
  const head = columns.map((col) => `<th>${escapeHtml(col.replaceAll("_", " "))}</th>`).join("");
  const body = rows.map((row) => `<tr>${columns.map((col) => `<td>${escapeHtml(row[col])}</td>`).join("")}</tr>`).join("");
  return `<div class="table-wrap"><table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
}

function renderBars(element, entries, labelKey, valueKey, options = {}) {
  if (!entries.length) {
    element.innerHTML = '<div class="chart-empty">No records to display.</div>';
    return;
  }
  const sorted = entries.slice().sort((a, b) => options.ascending
    ? number(a[valueKey]) - number(b[valueKey])
    : number(b[valueKey]) - number(a[valueKey])).slice(0, options.max || 12);
  const max = Math.max(...sorted.map((entry) => number(entry[valueKey])), 1);
  element.innerHTML = `<div class="bar-chart">${sorted.map((entry, index) => {
    const width = Math.max(2, number(entry[valueKey]) / max * 100);
    const color = options.colors?.[index] || options.color || "#818cf8";
    return `<div class="bar-row">
      <span class="bar-label" title="${escapeHtml(entry[labelKey])}">${escapeHtml(entry[labelKey])}</span>
      <span class="bar-track"><span class="bar-fill" style="display:block;width:${width}%;background:${color}"></span></span>
      <span class="bar-value">${format(entry[valueKey])}</span>
    </div>`;
  }).join("")}</div>`;
}

function aggregate(rows, key, valueKey) {
  const totals = new Map();
  rows.forEach((row) => totals.set(row[key], (totals.get(row[key]) || 0) + number(row[valueKey])));
  return [...totals].map(([label, total]) => ({ label, total }));
}

function renderOverview() {
  const outlet = byId("outlet-select").value;
  const selected = outlet === "All Outlets"
    ? state.records
    : state.records.filter((row) => row.Outlet_Identifier === outlet);
  const outlets = aggregate(state.records, "Outlet_Identifier", "Stock_Quantity").sort((a, b) => a.label.localeCompare(b.label));
  const maxStock = Math.max(...outlets.map((item) => item.total), 1);
  byId("outlet-chart").innerHTML = outlets.length
    ? `<div class="bar-chart">${outlets.map(({ label, total }) => {
      const color = label === outlet ? "#fbbf24" : "#818cf8";
      return `<div class="bar-row">
        <span class="bar-label">${escapeHtml(label)}</span>
        <span class="bar-track"><span class="bar-fill" style="display:block;width:${Math.max(2, total / maxStock * 100)}%;background:${color}"></span></span>
        <span class="bar-value">${format(total)}</span>
      </div>`;
    }).join("")}</div>`
    : '<div class="chart-empty">No inventory records.</div>';

  const counts = { "In Stock": 0, "Low Stock": 0, Critical: 0 };
  selected.forEach((row) => { if (row.Stock_Status in counts) counts[row.Stock_Status] += 1; });
  const totalCount = Object.values(counts).reduce((sum, count) => sum + count, 0);
  const colors = { "In Stock": "#10b981", "Low Stock": "#f59e0b", Critical: "#ef4444" };
  let stop = 0;
  const slices = Object.entries(counts).map(([label, count]) => {
    const start = stop;
    stop += totalCount ? count / totalCount * 100 : 0;
    return `${colors[label]} ${start}% ${stop}%`;
  });
  byId("stock-chart-title").textContent = `Inventory health mix (${outlet})`;
  byId("stock-chart").innerHTML = totalCount
    ? `<div class="donut" style="background:conic-gradient(${slices.join(",")})"></div>
       <div class="donut-legend">${Object.entries(counts).map(([label, count]) =>
         `<div class="legend-item"><span class="legend-dot" style="background:${colors[label]}"></span>${label}: ${format(count)}</div>`
       ).join("")}</div>`
    : '<div class="chart-empty">No stock data.</div>';

  const skuCount = new Set(selected.map((row) => row.Item_Identifier)).size;
  const outletCount = new Set(selected.map((row) => row.Outlet_Identifier)).size;
  const stockTotal = selected.reduce((sum, row) => sum + number(row.Stock_Quantity), 0);
  const alerts = selected.filter((row) => ["Low Stock", "Critical"].includes(row.Stock_Status)).length;
  const sales = selected.reduce((sum, row) => sum + number(row.Item_Outlet_Sales), 0);
  const avgMrp = selected.length ? selected.reduce((sum, row) => sum + number(row.Item_MRP), 0) / selected.length : 0;
  const kpis = [
    ["Catalog Records", format(selected.length), `${format(skuCount)} unique SKUs`],
    ["Total Stock Units", format(stockTotal), `Across ${format(outletCount)} outlet(s)`],
    ["Reorder Alerts", format(alerts), "Low Stock + Critical SKUs"],
    ["Catalog Sales Volume", `${(sales / 1e6).toFixed(2)}M`, `Avg MRP: ${money(avgMrp)}`],
  ];
  byId("kpi-row").innerHTML = kpis.map(([label, value, sub]) =>
    `<article class="kpi-card"><div class="kpi-label">${label}</div><div class="kpi-value">${value}</div><div class="kpi-sub">${sub}</div></article>`
  ).join("");
  byId("catalog-caption").textContent =
    `Cassandra CQL inventory · ${format(state.records.length)} SKU-Outlet records · ${format(new Set(state.records.map((row) => row.Item_Identifier)).size)} unique SKUs · ${format(new Set(state.records.map((row) => row.Outlet_Identifier)).size)} outlet partitions`;
  const top = selected.slice().sort((a, b) => number(b.Item_Outlet_Sales) - number(a.Item_Outlet_Sales)).slice(0, 8);
  byId("top-skus").innerHTML = tableHtml([
    "Item_Identifier", "Item_Type", "Outlet_Identifier", "Item_MRP",
    "Stock_Quantity", "Stock_Status", "Item_Outlet_Sales", "Primary_Node",
  ], top);
}

function renderAnalytics() {
  const category = aggregate(state.records, "Item_Type", "Item_Outlet_Sales").map(({ label, total }) => ({ label, total })).sort((a, b) => a.total - b.total);
  renderBars(byId("category-chart"), category, "label", "total", { ascending: true, max: 25, color: "#8b5cf6" });

  const groups = new Map();
  state.records.forEach((row) => {
    const key = `${row.Outlet_Location_Type || "Unknown"} · ${row.Outlet_Type || "Unknown"}`;
    groups.set(key, (groups.get(key) || 0) + number(row.Item_Outlet_Sales));
  });
  const tier = [...groups].map(([label, total]) => ({ label, total }));
  renderBars(byId("tier-chart"), tier, "label", "total", { color: "#6366f1" });
}

function filteredRecords() {
  const search = byId("search-input").value.trim().toLowerCase();
  const category = byId("category-filter").value;
  const outlet = byId("outlet-filter").value;
  const stockStatus = byId("status-filter").value;
  state.filtered = state.records.filter((row) =>
    (!search || String(row.Item_Identifier).toLowerCase().includes(search)) &&
    (category === "All" || row.Item_Type === category) &&
    (outlet === "All" || row.Outlet_Identifier === outlet) &&
    (stockStatus === "All" || row.Stock_Status === stockStatus)
  );
  state.page = 1;
  byId("filter-caption").textContent = `Showing ${format(state.filtered.length)} of ${format(state.records.length)} records`;
  renderInventoryPage();
}

function renderInventoryPage() {
  const pageCount = Math.max(1, Math.ceil(state.filtered.length / state.pageSize));
  state.page = Math.min(state.page, pageCount);
  const pageRows = state.filtered.slice((state.page - 1) * state.pageSize, state.page * state.pageSize);
  byId("inventory-table").innerHTML = tableHtml([
    "Item_Identifier", "Item_Type", "Outlet_Identifier", "Stock_Quantity",
    "Stock_Status", "Item_MRP", "Item_Outlet_Sales", "Primary_Node", "Partition_Token",
  ], pageRows);
  byId("page-caption").textContent = `Page ${format(state.page)} of ${format(pageCount)}`;
  byId("prev-page").disabled = state.page <= 1;
  byId("next-page").disabled = state.page >= pageCount;
}

function populateFilters() {
  const categories = [...new Set(state.records.map((row) => row.Item_Type).filter(Boolean))].sort();
  const outlets = [...new Set(state.records.map((row) => row.Outlet_Identifier).filter(Boolean))].sort();
  for (const [selectId, values] of [["category-filter", categories], ["outlet-filter", outlets], ["outlet-select", outlets]]) {
    const select = byId(selectId);
    const selected = select.value;
    const allText = selectId === "outlet-select" ? "All Outlets" : "All";
    select.innerHTML = `<option>${allText}</option>${values.map((value) => `<option value="${escapeHtml(value)}">${escapeHtml(value)}</option>`).join("")}`;
    if ([...select.options].some((option) => option.value === selected)) select.value = selected;
  }
  const edit = byId("edit-record");
  const oldValue = edit.value;
  edit.innerHTML = state.records.map((row) =>
    `<option value="${escapeHtml(row._id)}">${escapeHtml(row.Item_Identifier)} · ${escapeHtml(row.Outlet_Identifier)}</option>`
  ).join("");
  if ([...edit.options].some((option) => option.value === oldValue)) edit.value = oldValue;
}

function renderPerformance() {
  const nodes = aggregate(state.records, "Primary_Node", "Stock_Quantity")
    .map(({ label, total }) => ({ label, total })).sort((a, b) => a.label.localeCompare(b.label));
  renderBars(byId("node-chart"), nodes, "label", "total", { color: "#6366f1" });
  byId("comparison-table").innerHTML = tableHtml(
    ["Query Model", "P99 Latency (ms)", "Throughput (ops/sec)"],
    [
      { "Query Model": "V1 · Unpartitioned Scan", "P99 Latency (ms)": "64.2 (demo)", "Throughput (ops/sec)": "1,450 (demo)" },
      { "Query Model": "V2 · Composite Partition Key", "P99 Latency (ms)": "3.8 (demo)", "Throughput (ops/sec)": "28,400 (demo)" },
    ],
  );
}

function renderPipeline() {
  const steps = [
    "Dataset ingestion · workbook demo or Apache Cassandra catalog records",
    "Coordinator node · Apache Cassandra server",
    "Murmur3Partitioner · token example is computed locally for demonstration",
    "Token ring · node/replica placement is illustrative only",
    "Write path · records are written with CQL INSERT/UPDATE statements",
    "Compaction · managed by the Cassandra cluster and not observable through this app",
    "Consistency · configured by the Cassandra server/driver; per-query telemetry is not exposed here",
    "CatalogScale · dashboard renders the records returned by its active data mode",
  ];
  byId("pipeline-steps").innerHTML = steps.map((step, index) =>
    `<div class="pipeline-step"><span class="step-num">${String(index + 1).padStart(2, "0")}</span>${escapeHtml(step)}</div>`
  ).join("");
  byId("node-table").innerHTML = tableHtml(["node", "dc", "rack", "ip"], nodeData);
}

function renderAll() {
  renderOverview();
  renderAnalytics();
  filteredRecords();
  renderPerformance();
  renderPipeline();
  populateFilters();
  filteredRecords();
}

async function loadDashboard() {
  try {
    const session = await requestJson("/api/auth/session");
    state.authenticated = session.authenticated === true;
    state.username = state.authenticated ? session.username : "";
    state.csrfToken = state.authenticated ? session.csrf_token : "";
    renderAuthState();
  } catch {
    state.authenticated = false;
    state.username = "";
    state.csrfToken = "";
    renderAuthState();
  }

  try {
    const health = await requestJson("/api/health");
    const catalog = await requestJson("/api/catalog");
    state.records = Array.isArray(catalog.records) ? catalog.records : [];
    state.canWrite = health.status === "CONNECTED" &&
      ["create", "update", "delete"].every((operation) => health.operations?.[operation]);
    const mode = catalog.status || "DISCONNECTED";
    const unavailableWrites = ["create", "update", "delete"]
      .filter((operation) => !health.operations?.[operation]);
    const healthWarning = health.status !== "CONNECTED"
      ? `Cassandra connection check: ${health.message || "write capability was not confirmed."}`
      : unavailableWrites.length
        ? `Connected for catalog reads; these database operations are unavailable: ${unavailableWrites.join(", ")}.`
        : "";
    const statusMessage = [catalog.message, healthWarning].filter(Boolean).join(" ");
    applyStatus(mode, statusMessage);
    renderAll();
    if (catalog.status === "CONNECTED") {
      const demoCount = state.records.filter((row) => row.Data_Source === "workbook_demo").length;
      if (demoCount) {
        byId("connection-message").hidden = false;
        byId("connection-message").className = "connection-message connected";
        byId("connection-message").textContent = `CONNECTED to Apache Cassandra over native CQL. ${format(demoCount)} seeded rows are workbook-derived demo data; their stock quantities and partition metrics are not live cluster telemetry.`;
      }
    }
  } catch (error) {
    state.records = [];
    applyStatus("DISCONNECTED", error.message || "The backend could not be reached.");
    renderAll();
  }
}

function csvEscape(value) {
  return `"${String(value ?? "").replaceAll('"', '""')}"`;
}

function downloadCsv(rows, filename) {
  if (!rows.length) return;
  const columns = sourceColumns.filter((column) => column in rows[0]);
  const csv = [columns.map(csvEscape).join(","), ...rows.map((row) => columns.map((column) => csvEscape(row[column])).join(","))].join("\r\n");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
  link.download = filename;
  link.click();
  URL.revokeObjectURL(link.href);
}

function adminHeaders() {
  if (!state.csrfToken) throw new Error("Sign in again before changing inventory.");
  return { "Content-Type": "application/json", "X-CSRF-Token": state.csrfToken };
}

function showAdminMessage(message, isError = false) {
  const element = byId("admin-result");
  element.textContent = message;
  element.style.color = isError ? "#991b1b" : "#065f46";
}

document.querySelectorAll(".tab").forEach((button) => button.addEventListener("click", () => {
  document.querySelectorAll(".tab").forEach((tab) => tab.classList.toggle("active", tab === button));
  document.querySelectorAll(".tab-panel").forEach((panel) => { panel.hidden = panel.id !== button.dataset.tab; });
}));

byId("outlet-select").addEventListener("change", renderOverview);
["search-input", "category-filter", "outlet-filter", "status-filter"].forEach((id) =>
  byId(id).addEventListener(id === "search-input" ? "input" : "change", filteredRecords)
);
byId("export-filtered").addEventListener("click", () => downloadCsv(state.filtered, "cassandra_inventory_filtered.csv"));
byId("export-full").addEventListener("click", () => downloadCsv(state.records, "cassandra_full_catalog.csv"));
byId("prev-page").addEventListener("click", () => {
  state.page = Math.max(1, state.page - 1);
  renderInventoryPage();
});
byId("next-page").addEventListener("click", () => {
  state.page = Math.min(Math.ceil(state.filtered.length / state.pageSize), state.page + 1);
  renderInventoryPage();
});

byId("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const formElement = event.currentTarget;
  const form = Object.fromEntries(new FormData(formElement).entries());
  try {
    const session = await requestJson("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(form),
    });
    state.authenticated = true;
    state.username = session.username;
    state.csrfToken = session.csrf_token;
    formElement.reset();
    renderAuthState();
    applyStatus(state.status);
    showAdminMessage("Signed in. Inventory changes require an active Cassandra connection.");
  } catch (error) {
    showAdminMessage(error.message, true);
  }
});

byId("logout-button").addEventListener("click", async () => {
  try {
    await requestJson("/api/auth/logout", {
      method: "POST",
      headers: { "X-CSRF-Token": state.csrfToken },
    });
    state.authenticated = false;
    state.username = "";
    state.csrfToken = "";
    renderAuthState();
    applyStatus(state.status);
    showAdminMessage("You have signed out.");
  } catch (error) {
    showAdminMessage(error.message, true);
  }
});

byId("create-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const formElement = event.currentTarget;
  try {
    const form = Object.fromEntries(new FormData(formElement).entries());
    const payload = {
      ...form,
      Item_MRP: Number(form.Item_MRP),
      Stock_Quantity: Number(form.Stock_Quantity),
      Item_Outlet_Sales: Number(form.Item_Outlet_Sales || 0),
    };
    await requestJson("/api/catalog", { method: "POST", headers: adminHeaders(), body: JSON.stringify(payload) });
    formElement.reset();
    showAdminMessage("Record created in Cassandra.");
    await loadDashboard();
  } catch (error) {
    showAdminMessage(error.message, true);
  }
});

byId("update-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    const recordId = byId("edit-record").value;
    const quantity = Number(new FormData(event.currentTarget).get("Stock_Quantity"));
    await requestJson(`/api/catalog/${encodeURIComponent(recordId)}`, {
      method: "PATCH", headers: adminHeaders(), body: JSON.stringify({ Stock_Quantity: quantity }),
    });
    showAdminMessage("Record updated in Cassandra.");
    await loadDashboard();
  } catch (error) {
    showAdminMessage(error.message, true);
  }
});

byId("delete-record").addEventListener("click", async () => {
  const recordId = byId("edit-record").value;
  if (!recordId || !window.confirm("Delete this record from Cassandra? This action cannot be undone.")) return;
  try {
    await requestJson(`/api/catalog/${encodeURIComponent(recordId)}`, {
      method: "DELETE", headers: adminHeaders(),
    });
    showAdminMessage("Record deleted from Cassandra.");
    await loadDashboard();
  } catch (error) {
    showAdminMessage(error.message, true);
  }
});

requestJson("/api/schema")
  .then((response) => { byId("schema-content").textContent = response.schema; })
  .catch(() => { byId("schema-content").textContent = "The reference schema could not be loaded."; });

loadDashboard();
