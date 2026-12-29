const API_BASE = "";

function formatINR(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
  }).format(Number(value));
}

function escapeHtml(text) {
  return String(text ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

let toastTimer;
function showToast(message, isError = false) {
  const el = document.getElementById("toast");
  el.textContent = message;
  el.classList.toggle("error", isError);
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    el.hidden = true;
  }, 3500);
}

async function apiFetch(path, options = {}) {
  const resp = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (resp.status === 204) return null;
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.detail || `Request failed (${resp.status})`);
  }
  return data;
}

/* Tabs */
document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    const target = btn.dataset.tab;
    document.querySelectorAll(".tab-btn").forEach((b) => {
      const active = b.dataset.tab === target;
      b.classList.toggle("active", active);
      b.setAttribute("aria-selected", String(active));
    });
    document.querySelectorAll(".tab-panel").forEach((panel) => {
      const active = panel.id === `panel-${target}`;
      panel.classList.toggle("active", active);
      panel.hidden = !active;
    });
  });
});

/* Modals */
function openModal(id) {
  document.getElementById(id).showModal();
}
function closeModal(id) {
  document.getElementById(id).close();
}

document.getElementById("btn-open-holding").addEventListener("click", () => openModal("modal-holding"));
document.getElementById("btn-open-trade").addEventListener("click", () => openModal("modal-trade"));
document.querySelectorAll("[data-close]").forEach((btn) => {
  btn.addEventListener("click", () => closeModal(btn.dataset.close));
});

/* Load Overview */
async function loadOverview() {
  const holdingsWrap = document.getElementById("holdings-container");
  const sectorWrap = document.getElementById("sector-bars");
  const alertsWrap = document.getElementById("overview-alerts");

  try {
    const [summary, txs] = await Promise.all([
      apiFetch("/analytics/summary"),
      apiFetch("/portfolio/transactions"),
    ]);

    document.getElementById("kpi-invested").textContent = formatINR(summary.total_invested);
    document.getElementById("kpi-current").textContent = formatINR(summary.total_current_value);
    document.getElementById("kpi-count").textContent = String(summary.total_holdings);

    const pnlEl = document.getElementById("kpi-pnl");
    const pnlPctEl = document.getElementById("kpi-pnl-pct");
    if (summary.total_unrealized_pnl === null || summary.total_unrealized_pnl === undefined) {
      pnlEl.textContent = "—";
      pnlEl.className = "kpi-value mono";
      pnlPctEl.textContent = "Live price unavailable";
    } else {
      const pos = summary.total_unrealized_pnl >= 0;
      pnlEl.textContent = `${pos ? "+" : ""}${formatINR(summary.total_unrealized_pnl)}`;
      pnlEl.className = `kpi-value mono ${pos ? "gain" : "loss"}`;
      pnlPctEl.textContent = `${pos ? "+" : ""}${summary.total_unrealized_pnl_pct}%`;
      pnlPctEl.className = `kpi-meta mono ${pos ? "gain" : "loss"}`;
    }

    // Alerts
    if (summary.concentration_alerts && summary.concentration_alerts.length) {
      alertsWrap.innerHTML = summary.concentration_alerts
        .map((a) => `<div class="alert-banner">${escapeHtml(a.message)}</div>`)
        .join("");
    } else {
      alertsWrap.innerHTML = "";
    }

    // Holdings table
    const holdingsResp = await apiFetch("/portfolio/holdings");
    const weightMap = Object.fromEntries(
      (summary.holding_weights || []).map((w) => [w.symbol, w])
    );

    if (!holdingsResp.length) {
      holdingsWrap.innerHTML = `<p class="empty-state">No holdings yet. Click "Add holding" to add your first NSE/BSE stock.</p>`;
    } else {
      holdingsWrap.innerHTML = `
        <table>
          <thead>
            <tr>
              <th>Symbol</th>
              <th>Sector</th>
              <th class="num">Qty</th>
              <th class="num">Avg price</th>
              <th class="num">Value</th>
              <th class="num">Weight</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            ${holdingsResp
              .map((h) => {
                const w = weightMap[h.symbol];
                const val = w ? formatINR(w.value) : formatINR(h.quantity * h.avg_buy_price);
                const wt = w ? `${w.weight_pct.toFixed(1)}%` : "—";
                return `
                  <tr>
                    <td class="ticker-cell">${escapeHtml(h.symbol)}</td>
                    <td><span class="sector-tag">${escapeHtml(h.sector || "Unknown")}</span></td>
                    <td class="num">${Number(h.quantity).toLocaleString("en-IN")}</td>
                    <td class="num">${formatINR(h.avg_buy_price)}</td>
                    <td class="num">${val}</td>
                    <td class="num">${wt}</td>
                    <td>
                      <button class="btn-danger-link" data-delete-symbol="${escapeHtml(h.symbol)}" type="button">
                        Remove
                      </button>
                    </td>
                  </tr>`;
              })
              .join("")}
          </tbody>
        </table>`;

      holdingsWrap.querySelectorAll("[data-delete-symbol]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const sym = btn.dataset.deleteSymbol;
          try {
            await apiFetch(`/portfolio/holdings/${encodeURIComponent(sym)}`, { method: "DELETE" });
            showToast(`${sym} removed`);
            loadOverview();
          } catch (err) {
            showToast(err.message, true);
          }
        });
      });
    }

    // Sector bars
    const sectors = Object.entries(summary.sector_allocation || {});
    if (!sectors.length) {
      sectorWrap.innerHTML = `<p class="empty-state">Add holdings to inspect sector balance.</p>`;
    } else {
      sectorWrap.innerHTML = sectors
        .sort((a, b) => b[1] - a[1])
        .map(
          ([sec, pct]) => `
            <div class="sector-row">
              <div class="sector-row-head">
                <span>${escapeHtml(sec)}</span>
                <span class="mono">${pct.toFixed(1)}%</span>
              </div>
              <div class="bar-track" aria-hidden="true">
                <div class="bar-fill" style="width:${Math.min(100, pct)}%"></div>
              </div>
            </div>`
        )
        .join("");
    }

    // Transactions
    const txWrap = document.getElementById("transactions-list");
    if (!txs.length) {
      txWrap.innerHTML = `<p class="empty-state">No trades logged yet.</p>`;
    } else {
      txWrap.innerHTML = txs
        .slice(0, 6)
        .map(
          (t) => `
            <div class="tx-item">
              <div>
                <span class="badge ${t.type === "BUY" ? "badge-buy" : "badge-sell"}">${escapeHtml(t.type)}</span>
                <strong class="mono">${escapeHtml(t.symbol)}</strong>
              </div>
              <div class="mono">${t.quantity} @ ${formatINR(t.price)}</div>
            </div>`
        )
        .join("");
    }
  } catch (err) {
    holdingsWrap.innerHTML = `<p class="empty-state loss">Could not load portfolio: ${escapeHtml(err.message)}</p>`;
  }
}

/* Quote Lookup */
document.getElementById("quote-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const input = document.getElementById("quote-symbol");
  const out = document.getElementById("quote-result");
  const sym = input.value.trim();
  if (!sym) return;
  out.textContent = "Fetching quote…";
  try {
    const q = await apiFetch(`/market/quote/${encodeURIComponent(sym)}`);
    const chgClass = (q.day_change ?? 0) >= 0 ? "gain" : "loss";
    const chgText =
      q.day_change !== null && q.day_change !== undefined
        ? `<span class="mono ${chgClass}">${q.day_change >= 0 ? "+" : ""}${q.day_change} (${q.day_change_pct}%)</span>`
        : "";
    out.innerHTML = `<strong class="mono">${escapeHtml(q.symbol)}</strong> <span>${formatINR(q.price)}</span> ${chgText}`;
  } catch (err) {
    out.innerHTML = `<span class="loss">${escapeHtml(err.message)}</span>`;
  }
});

/* Add Holding */
document.getElementById("form-holding").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.currentTarget;
  const errEl = document.getElementById("holding-form-error");
  errEl.hidden = true;
  const payload = {
    symbol: form.symbol.value.trim(),
    quantity: Number(form.quantity.value),
    avg_buy_price: Number(form.avg_buy_price.value),
    sector: form.sector.value.trim() || null,
  };
  try {
    await apiFetch("/portfolio/holdings", { method: "POST", body: JSON.stringify(payload) });
    form.reset();
    closeModal("modal-holding");
    showToast("Holding saved");
    loadOverview();
  } catch (err) {
    errEl.textContent = err.message;
    errEl.hidden = false;
    showToast(err.message, true);
  }
});

/* Log Trade */
document.getElementById("form-trade").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.currentTarget;
  const errEl = document.getElementById("trade-form-error");
  errEl.hidden = true;
  const payload = {
    symbol: form.symbol.value.trim(),
    type: form.type.value,
    quantity: Number(form.quantity.value),
    price: Number(form.price.value),
    sector: form.sector.value.trim() || null,
  };
  try {
    await apiFetch("/portfolio/transactions", { method: "POST", body: JSON.stringify(payload) });
    form.reset();
    closeModal("modal-trade");
    showToast("Trade recorded");
    loadOverview();
  } catch (err) {
    errEl.textContent = err.message;
    errEl.hidden = false;
    showToast(err.message, true);
  }
});

/* Risk Analytics */
async function runRiskAnalysis() {
  const btn = document.getElementById("btn-run-risk");
  const period = document.getElementById("risk-period").value;
  const errBox = document.getElementById("risk-error");
  errBox.hidden = true;
  btn.disabled = true;
  btn.textContent = "Analyzing…";

  try {
    const r = await apiFetch(`/analytics/risk?period=${encodeURIComponent(period)}`);
    document.getElementById("risk-return").textContent = `${r.annualized_return_pct}%`;
    document.getElementById("risk-return").className = `kpi-value mono ${r.annualized_return_pct >= 0 ? "gain" : "loss"}`;
    document.getElementById("risk-vol").textContent = `${r.annualized_volatility_pct}%`;
    document.getElementById("risk-level").textContent = `Risk level: ${r.risk_level}`;
    document.getElementById("risk-sharpe").textContent = r.sharpe_ratio !== null ? String(r.sharpe_ratio) : "—";
    document.getElementById("risk-rf").textContent = `vs ${r.risk_free_rate_pct}% risk-free`;
    document.getElementById("risk-drawdown").textContent = `${r.max_drawdown_pct}%`;

    // Diversification gauge (SVG)
    const score = r.diversification_score;
    const radius = 54;
    const circ = 2 * Math.PI * radius;
    const offset = circ * (1 - score / 100);
    document.getElementById("div-gauge").innerHTML = `
      <svg width="144" height="144" viewBox="0 0 144 144" role="img" aria-label="Diversification score ${score} out of 100">
        <circle cx="72" cy="72" r="${radius}" fill="none" stroke="#efeee9" stroke-width="12" />
        <circle cx="72" cy="72" r="${radius}" fill="none" stroke="#0f5c4d" stroke-width="12"
          stroke-linecap="round" stroke-dasharray="${circ}" stroke-dashoffset="${offset}"
          transform="rotate(-90 72 72)" />
        <text x="72" y="70" text-anchor="middle" font-family="JetBrains Mono, monospace" font-size="24" font-weight="600" fill="#16181d">${score}</text>
        <text x="72" y="90" text-anchor="middle" font-family="Plus Jakarta Sans, sans-serif" font-size="11" fill="#5b616e">out of 100</text>
      </svg>`;

    const alertsWrap = document.getElementById("risk-alerts");
    alertsWrap.innerHTML = (r.concentration_alerts || [])
      .map((a) => `<div class="alert-banner">${escapeHtml(a.message)}</div>`)
      .join("");

    // Correlation table
    const syms = Object.keys(r.correlation_matrix || {});
    const corrWrap = document.getElementById("corr-container");
    if (!syms.length) {
      corrWrap.innerHTML = `<p class="empty-state">No correlation data available.</p>`;
    } else {
      corrWrap.innerHTML = `
        <table>
          <thead>
            <tr>
              <th>Symbol</th>
              ${syms.map((s) => `<th class="num">${escapeHtml(s.replace(".NS", ""))}</th>`).join("")}
            </tr>
          </thead>
          <tbody>
            ${syms
              .map(
                (row) => `
                  <tr>
                    <td class="ticker-cell">${escapeHtml(row.replace(".NS", ""))}</td>
                    ${syms
                      .map((col) => {
                        const val = r.correlation_matrix[row][col];
                        const alpha = Math.min(0.32, Math.abs(val) * 0.32);
                        const bg =
                          val >= 0
                            ? `rgba(15, 92, 77, ${alpha})`
                            : `rgba(185, 56, 44, ${alpha})`;
                        return `<td class="num" style="background:${bg}">${val.toFixed(2)}</td>`;
                      })
                      .join("")}
                  </tr>`
              )
              .join("")}
          </tbody>
        </table>`;
    }
  } catch (err) {
    errBox.textContent = err.message;
    errBox.hidden = false;
  } finally {
    btn.disabled = false;
    btn.textContent = "Analyze risk";
  }
}
document.getElementById("btn-run-risk").addEventListener("click", runRiskAnalysis);

/* Recommendations */
async function loadRecommendations() {
  const btn = document.getElementById("btn-load-recs");
  const wrap = document.getElementById("recs-container");
  const profile = document.getElementById("rec-profile").value;
  const period = document.getElementById("rec-period").value;
  btn.disabled = true;
  btn.textContent = "Scoring…";

  try {
    const data = await apiFetch(
      `/recommendations?period=${encodeURIComponent(period)}&limit=6&risk_profile=${encodeURIComponent(profile)}`
    );
    if (!data.suggestions.length) {
      wrap.innerHTML = `<p class="empty-state">No new candidates matched the '${escapeHtml(profile)}' volatility cap. Try widening the risk profile.</p>`;
      return;
    }
    wrap.innerHTML = data.suggestions
      .map(
        (s) => `
          <article class="rec-card">
            <div class="rec-top">
              <div>
                <div class="rec-symbol">${escapeHtml(s.symbol)}</div>
                <div class="rec-name">${escapeHtml(s.name)} · ${escapeHtml(s.sector)}</div>
              </div>
              <span class="rec-score">${s.score.toFixed(1)}</span>
            </div>
            <div class="rec-metrics">
              <div><span>Return</span><strong class="${s.annualized_return_pct >= 0 ? "gain" : "loss"}">${s.annualized_return_pct}%</strong></div>
              <div><span>Volatility</span><strong>${s.annualized_volatility_pct}%</strong></div>
              <div><span>Sharpe</span><strong>${s.sharpe_ratio ?? "—"}</strong></div>
            </div>
            <ul class="rec-reasons">
              ${s.reasons.map((reason) => `<li>${escapeHtml(reason)}</li>`).join("")}
            </ul>
          </article>`
      )
      .join("");
  } catch (err) {
    wrap.innerHTML = `<p class="empty-state loss">${escapeHtml(err.message)}</p>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "Find suggestions";
  }
}
document.getElementById("btn-load-recs").addEventListener("click", loadRecommendations);

/* Rebalance */
async function runRebalance() {
  const btn = document.getElementById("btn-run-rebalance");
  const wrap = document.getElementById("rebalance-result");
  const strategy = document.getElementById("reb-strategy").value;
  const maxW = Number(document.getElementById("reb-max-w").value) || 40;
  btn.disabled = true;
  btn.textContent = "Optimizing…";

  try {
    const data = await apiFetch("/recommendations/rebalance", {
      method: "POST",
      body: JSON.stringify({ strategy, period: "1y", max_weight_pct: maxW }),
    });
    wrap.innerHTML = `
      <div class="rebalance-summary">
        <div class="rebalance-stat">
          <span class="label">Return (current → projected)</span>
          <strong class="mono">${data.current_annualized_return_pct}% → ${data.projected_annualized_return_pct}%</strong>
        </div>
        <div class="rebalance-stat">
          <span class="label">Volatility (current → projected)</span>
          <strong class="mono">${data.current_annualized_volatility_pct}% → ${data.projected_annualized_volatility_pct}%</strong>
        </div>
        <div class="rebalance-stat">
          <span class="label">Sharpe ratio (current → projected)</span>
          <strong class="mono">${data.current_sharpe_ratio ?? "—"} → ${data.projected_sharpe_ratio ?? "—"}</strong>
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Symbol</th>
              <th>Sector</th>
              <th class="num">Current %</th>
              <th class="num">Target %</th>
              <th class="num">Delta %</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            ${data.allocations
              .map(
                (a) => `
                  <tr>
                    <td class="ticker-cell">${escapeHtml(a.symbol)}</td>
                    <td><span class="sector-tag">${escapeHtml(a.sector)}</span></td>
                    <td class="num">${a.current_weight_pct.toFixed(1)}%</td>
                    <td class="num">${a.target_weight_pct.toFixed(1)}%</td>
                    <td class="num ${a.delta_pct > 0 ? "gain" : a.delta_pct < 0 ? "loss" : ""}">
                      ${a.delta_pct > 0 ? "+" : ""}${a.delta_pct.toFixed(1)}%
                    </td>
                    <td>
                      <span class="badge ${a.action === "BUY" ? "badge-buy" : a.action === "SELL" ? "badge-sell" : "badge-hold"}">
                        ${escapeHtml(a.action)}
                      </span>
                    </td>
                  </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>`;
  } catch (err) {
    wrap.innerHTML = `<p class="empty-state loss">${escapeHtml(err.message)}</p>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "Run rebalance";
  }
}
document.getElementById("btn-run-rebalance").addEventListener("click", runRebalance);

document.getElementById("btn-refresh").addEventListener("click", () => {
  loadOverview();
  showToast("Portfolio refreshed");
});

loadOverview();
