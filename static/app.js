const $ = (s) => document.querySelector(s);
let chart = null;
const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const WAIT = ["Checking the scorebook…", "Counting deliveries…", "Pulling up the records…"];

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function fmt(v) {
  if (typeof v === "number" && !Number.isInteger(v)) return v.toFixed(2);
  return v ?? "–";
}
function renderTable(res) {
  if (!res || !res.columns) { $("#table").innerHTML = ""; return; }
  const numeric = res.columns.map((_, i) => res.rows.length > 0 && res.rows.every((r) => r[i] === null || typeof r[i] === "number"));
  const head = `<tr>${res.columns.map((c, i) => `<th class="${numeric[i] ? "num" : ""}">${esc(c.replaceAll("_", " "))}</th>`).join("")}</tr>`;
  const body = res.rows.slice(0, 200).map((r) =>
    `<tr>${r.map((v) => `<td class="${typeof v === "number" ? "num" : ""}">${esc(fmt(v))}</td>`).join("")}</tr>`).join("");
  $("#table").innerHTML = head + body;
}
function renderChart(spec, res) {
  if (chart) { chart.destroy(); chart = null; }
  const box = $(".chartbox");
  const cols = res?.columns || [];
  const xi = cols.indexOf(spec?.x), yi = cols.indexOf(spec?.y);
  const ok = spec && (spec.type === "bar" || spec.type === "line") && xi >= 0 && yi >= 0 && res.rows.length > 1;
  box.hidden = !ok;
  if (!ok) return;
  const rows = res.rows.slice(0, 40);
  const ink = css("--pitch");
  chart = new Chart($("#chart"), {
    type: spec.type,
    data: { labels: rows.map((r) => r[xi]),
            datasets: [{ label: spec.y, data: rows.map((r) => r[yi]), backgroundColor: ink, borderColor: ink,
                         borderWidth: 2, borderRadius: 2, pointRadius: 3, pointBackgroundColor: css("--accent") }] },
    options: { maintainAspectRatio: false,
               plugins: { legend: { display: false } },
               scales: { x: { ticks: { color: css("--ink2"), font: { family: "IBM Plex Mono" } }, grid: { display: false } },
                         y: { ticks: { color: css("--ink2"), font: { family: "IBM Plex Mono" } },
                              grid: { color: css("--rule") }, beginAtZero: true } } },
  });
}
async function askQ(q) {
  $("#q").value = q;
  $("#go").disabled = true;
  $("#out").hidden = false;
  $("#answer").className = "answer wait";
  $("#answer").textContent = WAIT[Math.floor(Math.random() * WAIT.length)];
  $("#assume").textContent = ""; $("#sql").textContent = ""; $("#table").innerHTML = ""; $("#meta").textContent = "";
  if (chart) { chart.destroy(); chart = null; }
  try {
    const r = await fetch("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" },
                                        body: JSON.stringify({ question: q }) });
    const isJson = (r.headers.get("content-type") || "").includes("application/json");
    const d = isJson ? await r.json() : null;
    if (!r.ok || !d) {
      throw new Error(d?.detail || (r.status >= 500
        ? "the server is busy or waking up. Please try again in a few seconds."
        : `request failed (${r.status})`));
    }
    $("#answer").className = "answer";
    $("#answer").textContent = d.answer;
    $("#assume").textContent = d.assumptions?.length ? "Scope: " + d.assumptions.join(" · ") : "";
    $("#sql").textContent = d.sql;
    $("#meta").textContent = `· ${d.sql_attempts} ${d.sql_attempts === 1 ? "query" : "queries"} · ${d.seconds}s`;
    renderTable(d.result);
    renderChart(d.chart, d.result);
  } catch (e) {
    $("#answer").className = "answer err";
    $("#answer").textContent = "Couldn't answer that one: " + e.message;
  } finally { $("#go").disabled = false; }
}
$("#form").addEventListener("submit", (e) => { e.preventDefault(); const q = $("#q").value.trim(); if (q) askQ(q); });
(async () => {
  try {
    const ex = await (await fetch("/api/examples")).json();
    $("#chips").innerHTML = ex.questions.map((q) => `<button class="chip" type="button">${esc(q)}</button>`).join("");
    $("#chips").style.display = "contents";
    $("#chips").addEventListener("click", (e) => { const b = e.target.closest(".chip"); if (b) askQ(b.textContent); });
    const s = await (await fetch("/api/stats")).json();
    if (s.ready) $("#stats").textContent =
      `${s.matches.toLocaleString()} matches · ${s.deliveries.toLocaleString()} deliveries · ${s.players.toLocaleString()} players · last match ${s.latest_match}`;
  } catch {}
})();
