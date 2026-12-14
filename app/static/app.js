/* نظام عزوم — منطق الواجهة */
const $ = (s) => document.querySelector(s);
const $$ = (s) => document.querySelectorAll(s);

const STATUS_KEY = { draft: "st_draft", submitted: "st_submitted", won: "st_won", lost: "st_lost" };
const SECTOR_KEY = { government: "sector_gov", private: "sector_private", pif: "sector_pif", airports: "sector_airports", "": "sector_general" };
const fmt = (n) => Number(n || 0).toLocaleString(getLang() === "ar" ? "ar-SA" : "en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

let currentProposal = null;
let pendingFiles = [];

/* عند تبديل اللغة: أعد رسم أي محتوى ديناميكي معروض حالياً */
function onLangChange() {
  refreshEngineStatus();
  const active = $(".page.active");
  if (active) go(active.id.replace("page-", ""));
  if (currentProposal && active && active.id === "page-viewer") viewProposal(currentProposal);
}

let lastAiEnabled = null;
async function refreshEngineStatus() {
  if (lastAiEnabled === null) {
    try { lastAiEnabled = (await api("/api/status")).ai_enabled; } catch { return; }
  }
  $("#engineBadge").innerHTML = lastAiEnabled ? t("ai_engine_badge_on") : t("ai_engine_badge_off");
  $("#engineHint").textContent = lastAiEnabled ? t("ai_engine_hint_on") : t("ai_engine_hint_off");
}

/* ---------- الأدوار والشركات ---------- */
const ADMIN_PAGES = ["prices", "library", "repo", "analytics", "proposals"];
const PLATFORM_PAGES = ["companies", "newco", "billing"];
let ME = { role: "owner", is_admin: true, is_platform_admin: false };

async function loadMe() {
  try { ME = await api("/api/me"); } catch { return; }
  $("#roleChip").textContent = ME.role_ar || ME.role;
  $("#tenantName").textContent = ME.company_name || "—";
  $("#tenantMark").textContent = (ME.company_short || ME.company_name || "ع").slice(0, 1);
  $("#tenantPlan").textContent = ME.plan_ar || "";
  applyBrand();
  const showTenants = ME.is_admin || ME.is_platform_admin;
  $("#navgrpPlatform").hidden = !showTenants;
  $("#navTenants").hidden = !showTenants;
  ["navCompanies", "navNewco", "navBilling"].forEach((id) => { $(`#${id}`).hidden = !ME.is_platform_admin; });
  if (!ME.is_admin) {
    ADMIN_PAGES.forEach((pg) => {
      const btn = document.querySelector(`.nav-btn[data-page="${pg}"]`);
      if (btn) { btn.classList.add("locked"); const c = btn.querySelector(".nav-count"); if (c) c.textContent = "🔒"; }
    });
  }
  // مهندس الموقع: وحدة تنفيذ المشاريع فقط
  if (ME.role === "engineer") {
    $$(".nav-btn[data-page]").forEach((b) => { b.hidden = b.dataset.page !== "execution"; });
    $$(".nav-group").forEach((g) => { g.hidden = true; });
  }
}

function applyBrand() {
  // شعار الشركة النشطة — وشركة بلا شعار تعرض حرفها الأول بلونها، لا شعار غيرها
  const img = $("#brandLogoImg"), init = $("#brandInitial");
  if (ME.logo_url) {
    img.src = ME.logo_url;
    img.hidden = false; init.hidden = true;
  } else {
    img.hidden = true;
    init.hidden = false;
    init.textContent = (ME.company_name || "؟").slice(0, 1);
    init.style.background = ME.brand_color || "#175934";
  }
  if (ME.company_id !== 1) {
    $("#brandWordmark").textContent = ME.company_short || ME.company_name || "";
    $("#brandTagline").textContent = (ME.company_name || "") + " — نظام العروض الفنية والمالية";
  }
}

function toggleTenantMenu() {
  const menu = $("#tenantMenu");
  if (menu.hidden) fillTenantMenu();
  menu.hidden = !menu.hidden;
}
document.addEventListener("click", (e) => {
  if (!e.target.closest(".tenant")) $("#tenantMenu").hidden = true;
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && $("#subItemModal").style.display === "flex") closeSubItemModal();
});

async function fillTenantMenu() {
  const companies = await api("/api/me/companies");
  $("#tenantList").innerHTML = companies.map((c) => `
    <button onclick="switchCompany(${c.id})" ${c.id === ME.company_id ? 'style="background:var(--accent-soft)"' : ""}>
      <span class="tenant-mark">${escH((c.short_name || c.name).slice(0, 1))}</span>
      <span style="font-size:12.5px;font-weight:500">${escH(c.name)}</span>
      <span class="plan" style="margin-inline-start:auto">${t("role_" + c.role) || escH(c.role)}</span>
    </button>`).join("") || `<p class="muted" style="padding:8px">${t("tenant_none")}</p>`;
}

async function switchCompany(id) {
  if (id === ME.company_id) { $("#tenantMenu").hidden = true; go("dashboard"); return; }
  await api(`/api/session/company/${id}`, { method: "POST" });
  location.reload();
}

/* ---------- تنقّل ---------- */
function go(page) {
  if (ME.role === "engineer" && page !== "execution") page = "execution";
  if ((ADMIN_PAGES.includes(page) && !ME.is_admin) ||
      (PLATFORM_PAGES.includes(page) && !ME.is_platform_admin)) {
    $$(".page").forEach((p) => p.classList.remove("active"));
    $("#page-denied").classList.add("active");
    $("#deniedRole").textContent = ME.role_ar || ME.role;
    return;
  }
  $$(".page").forEach((p) => p.classList.remove("active"));
  // الشراء المباشر والتأهيل المسبق صفحتان تشتركان في قالب صفحة اعتماد بنوع مختلف
  const ET_PAGE_KIND = { etimad: "tender", direct: "direct", prequal: "prequal" };
  if (ET_PAGE_KIND[page]) ET_KIND = ET_PAGE_KIND[page];
  $(`#page-${ET_PAGE_KIND[page] ? "etimad" : page}`).classList.add("active");
  $$(".nav-btn").forEach((b) => b.classList.toggle("active", b.dataset.page === page));
  if (page === "dashboard") loadDashboard();
  if (page === "proposals") loadProposals();
  if (page === "review") loadReviews();
  if (page === "prices") loadPrices();
  if (page === "library") loadLibrary();
  if (ET_PAGE_KIND[page]) { applyEtKind(); loadEtimad(); }
  if (page === "forsah") loadForsah();
  if (page === "leads") loadLeads();
  if (page === "repo") loadRepo();
  if (page === "docs") loadDocs();
  if (page === "analytics") loadAnalytics();
  if (page === "settings") loadSettings();
  if (page === "tenants") loadTenants();
  if (page === "billing") { loadBillingPage(); loadAiModelPanel(); }
  if (page === "execution") loadExecution();
  const navBtn = document.querySelector(`.nav-btn[data-page="${page}"]`);
  const titleEl = document.getElementById("pageTitle");
  if (navBtn && titleEl) titleEl.textContent = (navBtn.childNodes[0]?.nodeValue || navBtn.textContent).trim();
}

const setCount = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v ?? "—"; };
async function loadNavCounts() {
  try {
    const c = await api("/api/status");
    setCount("cntProposals", c.proposals);
    setCount("cntPrices", c.price_items);
    setCount("cntLibrary", c.library);
    setCount("cntRepo", c.repo_files);
    setCount("cntEtimad", c.etimad);
    setCount("cntDirect", c.direct);
    setCount("cntPrequal", c.prequal);
    setCount("cntForsah", c.forsah);
    setCount("cntLeads", c.leads);
    setCount("cntDocs", c.docs);
  } catch {}
}
$$(".nav-btn").forEach((b) => b.addEventListener("click", () => go(b.dataset.page)));

function toast(msg, isErr = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast show" + (isErr ? " err" : "");
  setTimeout(() => t.classList.remove("show"), 3500);
}

async function api(url, opts = {}) {
  if (opts.json) {
    opts.body = JSON.stringify(opts.json);
    opts.headers = { "Content-Type": "application/json" };
    delete opts.json;
  }
  const res = await fetch(url, opts);
  if (res.status === 401) { location.href = "/login"; throw new Error(t("msg_session_expired")); }
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch {}
    throw new Error(detail);
  }
  return res.json();
}

async function logout() {
  await fetch("/api/logout", { method: "POST" });
  location.href = "/login";
}

async function savePassword() {
  const oldPw = $("#pwOld").value, newPw = $("#pwNew").value;
  if (!oldPw || !newPw) return toast(t("msg_enter_pw_both"), true);
  try {
    await api("/api/password", { method: "POST", json: { old: oldPw, new: newPw } });
    toast(t("msg_pw_changed"));
    $("#pwOld").value = ""; $("#pwNew").value = "";
  } catch (err) { toast(err.message, true); }
}

/* ---------- لوحة التحكم ---------- */
async function loadDashboard() {
  loadNavCounts();
  const [status, proposals] = await Promise.all([api("/api/status"), api("/api/proposals")]);
  lastAiEnabled = status.ai_enabled;
  refreshEngineStatus();

  const won = proposals.filter((p) => p.status === "won").length;
  const submitted = proposals.filter((p) => p.status === "submitted").length;
  $("#statCards").innerHTML = `
    <div class="card gold"><div class="num">${proposals.length}</div><div class="lbl">${t("dash_stat_total")}</div></div>
    <div class="card"><div class="num">${submitted}</div><div class="lbl">${t("dash_stat_submitted")}</div></div>
    <div class="card"><div class="num">${won}</div><div class="lbl">${t("dash_stat_won")}</div></div>
    <div class="card"><div class="num">${status.price_items}</div><div class="lbl">${t("dash_stat_priceitems")}</div></div>`;

  $("#recentTable tbody").innerHTML = proposals.slice(0, 8).map(rowHtml).join("") ||
    `<tr><td colspan="7" class="muted">${t("dash_empty")}</td></tr>`;

  // تنبيهات صلاحية وثائق الشركة
  const docs = await api("/api/docs");
  const expired = docs.filter((d) => d.status === "expired");
  const expiring = docs.filter((d) => d.status === "expiring");
  if (expired.length || expiring.length) {
    const parts = [];
    if (expired.length) parts.push(`⛔ ${t("docs_alert_expired")} ${expired.map((d) => escH(d.name)).join("، ")}`);
    if (expiring.length) parts.push(`⚠️ ${t("docs_alert_expiring")} ${expiring.map((d) => `${escH(d.name)} (${d.days_left} ${t("docs_alert_days")})`).join("، ")}`);
    $("#docsAlert").innerHTML = `<div class="alert">
      <div><b>${t("docs_alert_title")}</b><br><span style="line-height:1.9">${parts.join("<br>")}</span></div>
      <button class="btn ghost sm" onclick="go('docs')">${t("docs_alert_btn")}</button></div>`;
  } else {
    $("#docsAlert").innerHTML = "";
  }
}

function rowHtml(p) {
  return `<tr>
    <td class="code">${escH(p.ref_no)}</td><td class="ellipsis">${escH(p.title)}</td><td class="ellipsis">${escH(p.client)}</td>
    <td><span class="tag ${p.entity_type === "government" ? "gov" : "private"}">${t(SECTOR_KEY[p.entity_type]) || p.entity_type}</span></td>
    <td><span class="tag ${p.status}">${t(STATUS_KEY[p.status]) || p.status}</span></td>
    <td class="num-cell">${p.created_at.slice(0, 10)}</td>
    <td><button class="btn sm" onclick="openProposal(${p.id})">${t("open_btn")}</button>
        <button class="btn sm danger" onclick="removeProposal(${p.id})">${t("delete_btn")}</button></td>
  </tr>`;
}

/* ---------- عرض جديد ---------- */
const dropzone = $("#dropzone");
const fileInput = $("#fileInput");
dropzone.addEventListener("click", () => fileInput.click());
dropzone.addEventListener("dragover", (e) => { e.preventDefault(); dropzone.classList.add("drag"); });
dropzone.addEventListener("dragleave", () => dropzone.classList.remove("drag"));
dropzone.addEventListener("drop", (e) => {
  e.preventDefault();
  dropzone.classList.remove("drag");
  addFiles(e.dataTransfer.files);
});
fileInput.addEventListener("change", () => addFiles(fileInput.files));

function addFiles(list) {
  for (const f of list) pendingFiles.push(f);
  renderFileList();
}
const fileSize = (b) => b > 1048576 ? (b / 1048576).toFixed(1) + " MB" : Math.ceil(b / 1024) + " KB";
function renderFileList() {
  $("#fileList").innerHTML = pendingFiles.map((f, i) =>
    `<span class="file-chip">${escH(f.name)}<span class="size">${fileSize(f.size)}</span><button onclick="pendingFiles.splice(${i},1);renderFileList()">✕</button></span>`
  ).join("");
}

/* اقتراح العروض المشابهة أثناء كتابة اسم المشروع */
let similarTimer;
function suggestSimilar() {
  clearTimeout(similarTimer);
  similarTimer = setTimeout(async () => {
    const q = $("#npTitle").value.trim();
    if (q.length < 5) { $("#similarBox").innerHTML = ""; return; }
    try {
      const matches = await api(`/api/proposals/similar?q=${encodeURIComponent(q)}&sector=${$("#npEntity").value}`);
      if (!matches.length) { $("#similarBox").innerHTML = ""; return; }
      $("#similarBox").innerHTML = `
        <div class="mt" style="border:1px solid var(--accent);border-radius:10px;padding:12px 14px;background:var(--sand)">
          <b style="color:var(--primary)">${t("similar_title")}</b>
          ${matches.map((m) => `
            <div class="row mt" style="justify-content:space-between;font-size:13px">
              <span>${escH(m.title)} <span class="muted">(${escH(m.client)})</span></span>
              <span class="tag gov">${t("similar_match")} ${m.score}% • ${m.boq_lines} ${t("similar_lines")}</span>
            </div>`).join("")}
        </div>`;
    } catch { /* تجاهل أخطاء الاقتراح */ }
  }, 400);
}

$("#generateBtn").addEventListener("click", async () => {
  const title = $("#npTitle").value.trim();
  const client = $("#npClient").value.trim();
  if (!title || !client) return toast(t("msg_enter_project_client"), true);

  const form = new FormData();
  form.append("title", title);
  form.append("client", client);
  form.append("entity_type", $("#npEntity").value);
  for (const f of pendingFiles) form.append("files", f);

  $("#generateBtn").disabled = true;
  $("#genSpinner").classList.add("on");
  try {
    const proposal = await api("/api/proposals/generate", { method: "POST", body: form });
    pendingFiles = [];
    renderFileList();
    $("#npTitle").value = ""; $("#npClient").value = "";
    if (proposal.data.engine_note) toast(proposal.data.engine_note, true);
    else toast(`${t("msg_proposal_created")} ${proposal.ref_no} ${t("msg_proposal_created_suffix")}`);
    viewProposal(proposal);
  } catch (err) {
    toast(t("msg_gen_failed") + " " + err.message, true);
  } finally {
    $("#generateBtn").disabled = false;
    $("#genSpinner").classList.remove("on");
  }
});

/* ---------- مراجعة العروض قبل التسليم ---------- */
let RV_ID = null, RV_DATA = null, RV_ALL_LINES = false;
async function loadReviews() {
  const list = await api("/api/reviews");
  $("#rvTable tbody").innerHTML = list.map((p) => {
    const r = p.review;
    const badge = r ? `<span class="tag ${r.ready ? "src" : "draft"}">${r.score}%</span> ${escH(r.verdict || "")}
        ${r.decision === "approved" ? ` · <b style="color:var(--primary)">✅ ${t("rv_approved")}</b>` : r.decision === "returned" ? ` · ↩️ ${t("rv_returned")}` : ""}` : `<span class="muted">${t("rv_never")}</span>`;
    return `<tr><td>${escH(p.ref_no)}</td><td>${escH(p.title.slice(0, 60))}</td><td>${escH((p.client || "").slice(0, 30))}</td>
      <td><span class="tag ${p.status}">${t(STATUS_KEY[p.status]) || p.status}</span></td>
      <td class="num-cell">${p.subtotal ? fmt(p.subtotal) : "—"}</td><td>${badge}</td>
      <td><button class="btn sm ${r ? "ghost" : "gold"}" onclick="openReview(${p.id})">🔍 ${t("rv_open_btn")}</button></td></tr>`;
  }).join("") || `<tr><td colspan="7" class="muted">${t("proposals_empty")}</td></tr>`;
}
async function openReview(id) {
  RV_ID = id; RV_ALL_LINES = false;
  const el = $("#rvDetail");
  el.style.display = "block";
  el.innerHTML = `<div class="row" style="gap:8px;flex-wrap:wrap;align-items:center">
      <label class="muted" style="margin:0">${t("rv_req_label")}</label>
      <input type="file" id="rvFiles" multiple accept=".pdf,.docx,.xlsx,.txt" style="max-width:320px">
      <button class="btn gold" id="rvRunBtn" onclick="runReview()">🔍 ${t("rv_run_btn")}</button>
      <span class="spinner" id="rvSpin"><span class="dot"></span><span>${t("rv_running")}</span></span>
      <button class="btn ghost sm" onclick="$('#rvDetail').style.display='none'">✕</button></div>
    <div id="rvBody" class="mt"></div>`;
  el.scrollIntoView({ behavior: "smooth" });
  try { RV_DATA = await api(`/api/reviews/${id}`); renderReview(); } catch { $("#rvBody").innerHTML = `<p class="muted">${t("rv_never")}</p>`; }
}
async function runReview() {
  const form = new FormData();
  for (const f of $("#rvFiles").files) form.append("files", f);
  $("#rvRunBtn").disabled = true; $("#rvSpin").classList.add("on");
  try { RV_DATA = await api(`/api/reviews/${RV_ID}`, { method: "POST", body: form }); renderReview(); loadReviews(); }
  catch (err) { toast(err.message, true); }
  finally { $("#rvRunBtn").disabled = false; $("#rvSpin").classList.remove("on"); }
}
function rvScoreBox(label, v, sub) {
  const c = v >= 85 ? "#1E7A46" : v >= 70 ? "#B7791F" : "#B03A2E";
  return `<div style="flex:1;min-width:150px;border:1px solid var(--line);border-radius:10px;padding:12px 14px">
    <div style="font-size:28px;font-weight:700;color:${c}">${v}%</div><div class="muted" style="font-size:12px">${label}${sub ? " · " + sub : ""}</div></div>`;
}
function renderReview() {
  const r = RV_DATA, P = r.price, T = r.technical;
  const color = r.ready ? "#1E7A46" : "#B03A2E";
  const flagged = P.lines.filter((l) => l.flags.length);
  const rows = (RV_ALL_LINES ? P.lines : flagged).map((l) => {
    const canFix = l.benchmark && l.flags.some((f) => /سعر الشركة/.test(f[1]));
    const dev = l.deviation == null ? "—" : `<b style="color:${l.deviation <= -20 ? "#B03A2E" : l.deviation >= 30 ? "#B7791F" : "inherit"}">${l.deviation > 0 ? "+" : ""}${l.deviation}%</b>`;
    return `<tr><td>${canFix ? `<input type="checkbox" class="rvPick" value="${l.index}" checked>` : ""}</td><td>${escH(l.ref)}</td>
      <td dir="auto">${escH(l.name.slice(0, 90))}</td><td>${escH(l.unit)}</td><td class="num-cell">${fmt(l.qty)}</td>
      <td class="num-cell">${fmt(l.price)}</td><td class="num-cell">${l.benchmark ? fmt(l.benchmark) : "—"}<br><span class="muted" style="font-size:11px">${escH(l.benchmark_basis || "")}</span></td>
      <td class="num-cell">${dev}</td><td>${l.flags.map((f) => `<span class="tag ${f[0] === "error" ? "draft" : f[0] === "warn" ? "est" : "src"}">${escH(f[1])}</span>`).join(" ")}</td></tr>`;
  }).join("");
  const checks = T.checks.map((c) => `<li>${c.ok ? "✅" : "❌"} ${escH(c.label)} ${c.critical && !c.ok ? `<span class="tag draft">${t("rv_critical")}</span>` : ""}
      ${c.fixable ? `<label style="display:inline;margin:0 8px"><input type="checkbox" class="rvSec" value="${c.key}" checked> ${t("rv_add_it")}</label>` : ""}</li>`).join("");
  const disc = T.disciplines.map((d) => `<span class="tag ${d.covered ? "src" : "draft"}">${d.covered ? "✓" : "✗"} ${escH(d.discipline)} (${d.boq_lines})</span>`).join(" ");
  const reqs = (T.requirements || []).map((q) => `<tr><td>${q.covered ? "✅" : "❌"}</td><td dir="auto">${escH(q.text)}</td><td class="num-cell">${q.coverage}%</td></tr>`).join("");
  const issues = [...(P.issues || []), ...(T.issues || [])].map((i) => `<li><span class="tag ${i.level === "error" ? "draft" : "est"}">${i.level === "error" ? t("rv_err") : t("rv_warn")}</span> ${escH(i.text)}</li>`).join("");
  const cm = T.committee ? `<div class="panel"><h3>🏛️ ${t("rv_committee")} — ${T.committee.score}%</h3>
      <p><b>${t("rv_strengths")}:</b></p><ul>${T.committee.strengths.map((x) => `<li>${escH(x)}</li>`).join("")}</ul>
      <p><b>${t("rv_gaps")}:</b></p><ul>${T.committee.gaps.map((g) => `<li>${escH(g.gap)} — <span class="muted">${escH(g.fix)}</span></li>`).join("")}</ul></div>` : "";
  const dec = r.decision === "approved" ? `<p style="color:var(--primary)"><b>✅ ${t("rv_approved")}</b> ${escH(r.note || "")} <span class="muted">${escH((r.decided_at || "").slice(0, 16))}</span></p>`
    : r.decision === "returned" ? `<p><b>↩️ ${t("rv_returned")}</b> ${escH(r.note || "")}</p>` : "";
  $("#rvBody").innerHTML = `
    <div class="panel" style="background:${color};color:#fff;display:flex;justify-content:space-between;align-items:center">
      <div><b style="font-size:18px">${escH(r.verdict)}</b><br><small>${r.blockers ? `${r.blockers} ${t("rv_blockers")}` : t("rv_no_blockers")}</small></div>
      <b style="font-size:34px">${r.score}%</b></div>
    <div style="display:flex;gap:10px;flex-wrap:wrap">
      ${rvScoreBox(t("rv_price_score"), P.score, `${t("rv_cov")} ${P.benchmark_coverage}%`)}
      ${rvScoreBox(t("rv_tech_score"), T.score, `${T.sections} ${t("rv_sections")}`)}
      <div style="flex:1;min-width:150px;border:1px solid var(--line);border-radius:10px;padding:12px 14px">
        <div style="font-size:20px;font-weight:700">${P.weighted_deviation == null ? "—" : (P.weighted_deviation > 0 ? "+" : "") + P.weighted_deviation + "%"}</div>
        <div class="muted" style="font-size:12px">${t("rv_wdev")} · ${t("rv_profit")} ${P.markups.profit}%</div></div></div>
    ${issues ? `<div class="panel"><h3>${t("rv_issues")}</h3><ul>${issues}</ul></div>` : ""}
    <div class="panel"><h3>💰 ${t("rv_price_title")} <span class="muted">(${flagged.length} ${t("rv_flagged")})</span></h3>
      <div class="row" style="gap:8px;flex-wrap:wrap">
        <button class="btn sm" onclick="rvApplyPrices()">${t("rv_apply_btn")}</button>
        ${P.lines.some((l) => !l.price) ? `<button class="btn sm gold" onclick="rvFillMissing()">💰 ${t("pb_fill_one")}</button>` : ""}
        <button class="btn sm ghost" onclick="RV_ALL_LINES=!RV_ALL_LINES;renderReview()">${RV_ALL_LINES ? t("rv_show_flagged") : t("rv_show_all")}</button></div>
      <div class="t-wrap mt"><table><thead><tr><th></th><th>${t("th_num")}</th><th>${t("th_item")}</th><th>${t("th_unit")}</th><th>${t("th_qty")}</th>
        <th>${t("th_unit_price")}</th><th>${t("rv_th_company")}</th><th>${t("rv_th_dev")}</th><th>${t("rv_th_notes")}</th></tr></thead>
        <tbody>${rows || `<tr><td colspan="9" class="muted">${t("rv_no_flags")}</td></tr>`}</tbody></table></div></div>
    <div class="panel"><h3>📘 ${t("rv_tech_title")}</h3>
      <ul style="list-style:none;padding:0">${checks}</ul>
      ${T.checks.some((c) => c.fixable) ? `<button class="btn sm" onclick="rvAddSections()">${t("rv_add_btn")}</button>` : ""}
      <h3 class="mt">${t("rv_disc_title")}</h3><div>${disc || `<span class="muted">—</span>`}</div>
      ${reqs ? `<h3 class="mt">${t("rv_req_title")}</h3><div class="t-wrap"><table><tbody>${reqs}</tbody></table></div>` : `<p class="muted mt">${t("rv_req_hint")}</p>`}
    </div>
    ${cm}
    <div class="panel"><h3>${t("rv_decision_title")}</h3>${dec}
      <textarea id="rvNote" rows="2" placeholder="${t("rv_note_ph")}"></textarea>
      <div class="row mt" style="gap:8px"><button class="btn" onclick="rvDecide('approved')">✅ ${t("rv_approve_btn")}</button>
        <button class="btn ghost" onclick="rvDecide('returned')">↩️ ${t("rv_return_btn")}</button>
        <button class="btn ghost" onclick="openProposal(${RV_ID})">📝 ${t("rv_edit_btn")}</button></div></div>`;
}
async function rvApplyPrices() {
  const idx = [...$$(".rvPick")].filter((x) => x.checked).map((x) => +x.value);
  if (!idx.length) return toast(t("rv_pick_none"), true);
  try { RV_DATA = await api(`/api/reviews/${RV_ID}/apply-prices`, { method: "POST", json: { indexes: idx } }); toast(`✅ ${RV_DATA.applied} ${t("rv_applied")}`); renderReview(); loadReviews(); }
  catch (err) { toast(err.message, true); }
}
async function rvFillMissing() {
  try {
    const r = await api(`/api/proposals/${RV_ID}/fill-prices`, { method: "POST" });
    toast(`✅ ${t("pb_filled")} ${r.filled}`);
    await runReview();
  } catch (err) { toast(err.message, true); }
}
async function rvAddSections() {
  const keys = [...$$(".rvSec")].filter((x) => x.checked).map((x) => x.value);
  if (!keys.length) return toast(t("rv_pick_none"), true);
  try { RV_DATA = await api(`/api/reviews/${RV_ID}/add-sections`, { method: "POST", json: { keys } }); toast(`✅ ${t("rv_added")}: ${RV_DATA.added.join("، ")}`); renderReview(); loadReviews(); }
  catch (err) { toast(err.message, true); }
}
async function rvDecide(decision) {
  const note = $("#rvNote").value.trim();
  let body = { decision, note };
  if (decision === "approved" && !RV_DATA.ready) {
    if (!note) return toast(t("rv_override_note"), true);
    if (!confirm(t("rv_override_confirm"))) return;
    body.override = true;
  }
  try { RV_DATA = { ...RV_DATA, ...(await api(`/api/reviews/${RV_ID}/decision`, { method: "POST", json: body })) }; toast(t("msg_status_updated")); renderReview(); loadReviews(); }
  catch (err) { toast(err.message, true); }
}

/* ---------- أرشيف العروض ---------- */
async function loadProposals() {
  const proposals = await api("/api/proposals");
  $("#proposalsTable tbody").innerHTML = proposals.map(rowHtml).join("") ||
    `<tr><td colspan="7" class="muted">${t("proposals_empty")}</td></tr>`;
}

async function removeProposal(id) {
  if (!confirm(t("confirm_delete_proposal"))) return;
  await api(`/api/proposals/${id}`, { method: "DELETE" });
  toast(t("msg_proposal_deleted"));
  loadProposals(); loadDashboard();
}

async function openProposal(id) {
  viewProposal(await api(`/api/proposals/${id}`));
}

/* ---------- عارض العرض ---------- */
$$(".tab-btn").forEach((b) => b.addEventListener("click", () => {
  $$(".tab-btn").forEach((x) => x.classList.toggle("active", x === b));
  $$(".tab-pane").forEach((p) => p.classList.toggle("active", p.id === `tab-${b.dataset.tab}`));
}));

function viewProposal(p) {
  currentProposal = p;
  go("viewer");
  $$(".nav-btn").forEach((b) => b.classList.remove("active"));
  $("#vTitle").textContent = `${p.ref_no} — ${p.title}`;
  const engine = p.data.engine === "claude" ? t("engine_claude")
    : p.data.reference ? t("engine_reference") : t("engine_template");
  let meta = `${p.client} • ${t(SECTOR_KEY[p.entity_type]) || p.entity_type} • ${engine}`;
  if (p.data.similar_refs?.length) {
    meta += ` • ${t("built_on_label")} ${p.data.similar_refs.map((r) => `${r.title.slice(0, 30)}… (${r.score}%)`).join("، ")}`;
  }
  $("#vMeta").textContent = meta + (p.data.project_kind ? " • " + t("kind_label") + " " + p.data.project_kind : "")
    + (p.data.master_ref ? " • 📋 " + t("master_clone_label") + ": " + p.data.master_ref : "")
    + (p.data.boq_mode === "project" ? " • 🧾 " + t("boq_mode_project") : "");
  $("#vStatus").value = p.status;
  renderTech(p.data);
  renderFin(p.data);
  renderPlan(p.data);
}

let showProvenance = false;
function toggleProvenance() { showProvenance = !showProvenance; renderTech(currentProposal.data); }

function renderTech(d) {
  let html = "";
  const st = d.style || {};
  if (st.total_sections) {
    html += `<div class="alert" style="background:#F4FAF6;border-color:#D8E8DD;color:#4A5B51">
      <div><b>${t("style_bar_title")}</b> <span class="num-cell">${st.score}%</span>
      — ${st.bank_sections} ${t("style_bar_of")} ${st.total_sections} ${t("style_bar_frombank")}</div>
      <button class="btn ghost sm" onclick="toggleProvenance()">${showProvenance ? t("style_bar_hide") : t("style_bar_show")}</button>
    </div>`;
  }
  html += (d.technical_sections || []).map((s) =>
    `<div class="panel section-block"><h4>${escH(s.title)}
       ${showProvenance && s.source ? (s.source === "bank"
         ? `<span class="tag src" title="${escH(s.source_ref || "")}">${t("prov_bank")}</span>`
         : `<span class="tag est">${t("prov_new")}</span>`) : ""}</h4><p>${escH(s.body)}</p></div>`).join("");

  if (d.team?.length) {
    html += `<div class="panel section-block"><h4>${t("team_title")}</h4>
      <div class="t-wrap"><table><thead><tr><th>${t("th_role")}</th><th>${t("th_count")}</th></tr></thead><tbody>
      ${d.team.map((t2) => `<tr><td>${escH(t2.role)}</td><td>${escH(t2.count)}</td></tr>`).join("")}
      </tbody></table></div></div>`;
  }
  if (d.compliance_matrix?.length) {
    html += `<div class="panel section-block"><h4>${t("compliance_title")}</h4>
      <div class="t-wrap"><table><thead><tr><th>${t("th_requirement")}</th><th>${t("th_compliance")}</th><th>${t("th_reference")}</th></tr></thead><tbody>
      ${d.compliance_matrix.map((m) => `<tr><td>${escH(m.requirement)}</td><td>${escH(m.response)}</td><td>${escH(m.reference)}</td></tr>`).join("")}
      </tbody></table></div></div>`;
  }
  $("#tab-tech").innerHTML = html;
}

function renderFin(d) {
  const boq = d.boq || [];
  const f = d.financial || {};
  const cur = t("currency");
  // بوابة الجودة: بند بلا سعر = العرض مسودة لا تُقدَّم (كان يخرج «عرض بـ 742 ريالاً»)
  const unpriced = boq.filter((l) => !l.excluded && !(+l.unit_price) && !String(l.quantity_issue || "").startsWith("سعر وحدة فقط"));
  const refShare = (() => {
    const tot = boq.reduce((a, l) => a + (+l.qty || 0) * (+l.unit_price || 0), 0);
    const ref = boq.filter((l) => String(l.source || "").startsWith("سعر مرجعي")).reduce((a, l) => a + (+l.qty || 0) * (+l.unit_price || 0), 0);
    return tot ? Math.round(ref / tot * 100) : 0;
  })();
  const notProject = ["reference", "keywords", "ai", "missing"].includes(d.boq_mode);
  const files = (d.boq_files_report || []).map((r) => "• " + escH(r.file) + ": " + escH(r.note)).join("<br>");
  const gate = notProject
    ? `<div class="panel" style="border:2px solid var(--danger,#c0392b);background:rgba(192,57,43,.06)">
        <h3>⛔ ${d.boq_mode === "missing" ? t("boq_missing_title") : t("boq_not_project_title")}</h3>
        <p class="muted">${t("boq_missing_hint")}</p>${files ? `<p class="muted">${files}</p>` : ""}</div>`
    : unpriced.length
    ? `<div class="panel" style="border:2px solid var(--danger,#c0392b);background:rgba(192,57,43,.06)">
        <h3>⛔ ${t("draft_gate_title")}: ${unpriced.length} ${t("draft_gate_of")} ${boq.length}</h3>
        <p class="muted">${t("draft_gate_hint")}</p>
        <p class="muted">${unpriced.slice(0, 8).map((l) => "• " + escH(((l.ref || "") + " " + l.name).slice(0, 80))).join("<br>")}${unpriced.length > 8 ? "<br>…" : ""}</p>
        <button class="btn gold sm" onclick="fillProposalPrices()">💰 ${t("pb_fill_one")}</button></div>`
    : refShare >= 30 ? `<div class="panel" style="border:1px solid var(--warn,#c98a00)"><p>⚠️ ${refShare}% ${t("ref_share_hint")}</p></div>` : "";
  $("#tab-fin").innerHTML = gate + `
    <div class="panel">
      <h3>${t("boq_title")} <span class="muted">${t("boq_hint")}</span></h3>
      <div class="t-wrap"><table>
        <thead><tr><th>${t("th_num")}</th><th>${t("th_code")}</th><th>${t("th_item")}</th><th>${t("th_unit")}</th><th>${t("th_qty")}</th><th>${t("th_unit_price")}</th><th>${t("th_total")}</th><th>${t("th_source")}</th><th></th></tr></thead>
        <tbody>${boq.map((l, i) => renderBoqRow(l, i)).join("")}</tbody>
      </table></div>
      <div class="mt"><button class="btn ghost sm" onclick="addBoqLine()">${t("add_item_btn")}</button></div>
    </div>
    <div class="panel fin-summary">
      <h3>${t("fin_summary_title")}</h3>
      <div class="fin-row"><span>${t("fin_direct_cost")}</span><span class="num-cell">${fmt(f.direct_cost)} ${cur}</span></div>
      <div class="fin-row"><span>${t("fin_overhead")} (${f.overhead_pct ?? 0}%)</span><span class="num-cell">${fmt(f.overhead)} ${cur}</span></div>
      <div class="fin-row"><span>${t("fin_risk")} (${f.risk_pct ?? 0}%)</span><span class="num-cell">${fmt(f.risk)} ${cur}</span></div>
      <div class="fin-row"><span>${t("fin_profit")} (${f.profit_pct ?? 0}%)</span><span class="num-cell">${fmt(f.profit)} ${cur}</span></div>
      <div class="fin-row"><span>${t("fin_subtotal")}</span><span class="num-cell">${fmt(f.subtotal)} ${cur}</span></div>
      <div class="fin-row"><span>${t("fin_vat")} (${f.vat_rate ?? 15}%)</span><span class="num-cell">${fmt(f.vat)} ${cur}</span></div>
      <div class="fin-row total"><span>${t("fin_grand_total")}</span><span class="v num-cell">${fmt(f.grand_total)} ${cur}</span></div>
      <p class="muted mt">${t("fin_bid_bond")} (${f.bid_bond_pct ?? 1}%): <b>${fmt(f.bid_bond)} ${cur}</b></p>
      <p class="muted mt" style="border-top:1px solid var(--line);padding-top:8px">🔒 ${t("fin_internal_note")}</p>
    </div>
    ${(d.assumptions || []).length ? `<div class="panel"><h3>${t("assumptions_title")}</h3>${d.assumptions.map((a) => `<p class="muted">• ${escH(a)}</p>`).join("")}</div>` : ""}`;
}

function renderBoqRow(l, i) {
  const kids = l.children || [];
  const hasKids = kids.length > 0;
  const parentRow = `
    <tr class="${hasKids ? "boq-parent" : ""}">
      <td>${i + 1}</td>
      <td class="num-cell">${escH(l.code || "—")}</td>
      <td>${escH(l.name)}</td>
      <td>${escH(l.unit)}</td>
      <td style="width:90px"><input type="number" value="${l.qty}" step="0.01" onchange="editBoq(${i},'qty',this.value)"></td>
      <td style="width:120px">${hasKids
        ? `<input type="number" value="${l.unit_price}" disabled title="${t("boq_computed_hint")}">`
        : `<input type="number" value="${l.unit_price}" step="0.01" onchange="editBoq(${i},'unit_price',this.value)">`}</td>
      <td class="num-cell">${fmt(l.total)}</td>
      <td><span class="tag ${l.source === "قاعدة الأسعار" ? "src" : "est"}">${boqSourceLabel(l.source)}</span></td>
      <td>
        <button class="btn sm ghost" onclick="addBoqSubItem(${i})" title="${t("add_sub_item_hint")}">${t("add_sub_item_btn")}</button>
        <button class="btn sm danger" onclick="removeBoqLine(${i})">✕</button>
      </td>
    </tr>`;
  const subRows = kids.map((c, j) => `
    <tr class="boq-sub-row${j === kids.length - 1 ? " last" : ""}">
      <td class="muted num-cell">${i + 1}.${j + 1}</td>
      <td></td>
      <td><div class="boq-sub-name"><span class="boq-sub-arrow">↳</span><input type="text" value="${escH(c.name)}" onchange="editBoqSub(${i},${j},'name',this.value)"></div></td>
      <td style="width:80px"><input type="text" value="${escH(c.unit ?? l.unit)}" onchange="editBoqSub(${i},${j},'unit',this.value)"></td>
      <td style="width:90px"><input type="number" value="${c.qty ?? l.qty}" step="0.01" onchange="editBoqSub(${i},${j},'qty',this.value)"></td>
      <td style="width:120px"><input type="number" value="${c.unit_price}" step="0.01" onchange="editBoqSub(${i},${j},'unit_price',this.value)"></td>
      <td class="num-cell muted">${fmt(c.total ?? ((c.qty ?? l.qty) * c.unit_price))}</td>
      <td></td>
      <td><button class="btn sm danger" onclick="removeBoqSub(${i},${j})">✕</button></td>
    </tr>`).join("");
  return parentRow + subRows;
}

function companyStatusTag(status) {
  const map = { active: ["submitted", "status_active"], read_only: ["draft", "status_readonly"],
               suspended: ["lost", "status_suspended"] };
  const [cls, key] = map[status] || ["est", "status_active"];
  return `<span class="tag ${cls}">${t(key)}</span>`;
}

function boqSourceLabel(source) {
  if (source === "قاعدة الأسعار") return t("source_catalog");
  if (source === "معدّل يدوياً") return t("source_manual_edit");
  if (source === "يدوي") return t("source_manual");
  return source || t("source_estimate");
}

function renderPlan(d) {
  const plan = d.plan || [];
  const totalWeeks = plan.reduce((s, p) => s + Number(p.duration_weeks || 0), 0) || 1;
  let start = 0;
  const gantt = plan.map((p) => {
    const width = (p.duration_weeks / totalWeeks) * 100;
    const bar = `<div class="gantt-row">
      <div class="gantt-label">${escH(p.phase)}</div>
      <div class="gantt-track"><div class="gantt-bar" style="inset-inline-start:${(start / totalWeeks) * 100}%;width:${width}%"></div></div>
    </div>`;
    start += Number(p.duration_weeks || 0);
    return bar;
  }).join("");

  $("#tab-plan").innerHTML = `
    <div class="panel">
      <h3>${t("plan_title")} ${d.duration_weeks || totalWeeks} ${t("weeks_label")}</h3>
      ${plan.map((p, i) => `
        <div class="phase">
          <h4>${t("phase_label")} ${i + 1}: ${escH(p.phase)} <span class="dur">(${escH(p.duration_weeks)} ${t("weeks_label_short")})</span></h4>
          <p>${escH(p.description)}</p>
          <ul>${(p.deliverables || []).map((x) => `<li>${escH(x)}</li>`).join("")}</ul>
        </div>`).join("")}
      <h3 class="mt">${t("timeline_title")}</h3>
      <div class="gantt">${gantt}</div>
    </div>`;
}

async function saveBoqChanges() {
  currentProposal = await api(`/api/proposals/${currentProposal.id}`, {
    method: "PUT",
    json: { data: currentProposal.data },
  });
  renderFin(currentProposal.data);
}

function editBoq(i, field, value) {
  currentProposal.data.boq[i][field] = Number(value);
  if (field === "unit_price") currentProposal.data.boq[i].source = "معدّل يدوياً";
  saveBoqChanges();
}
function removeBoqLine(i) {
  currentProposal.data.boq.splice(i, 1);
  saveBoqChanges();
}
function addBoqLine() {
  const name = prompt(t("new_item_prompt"));
  if (!name) return;
  currentProposal.data.boq.push({ code: "", name, unit: "وحدة", qty: 1, unit_price: 0, source: "يدوي" });
  saveBoqChanges();
}

/* مراحل فرعية داخل بند واحد: نفس الكمية، وسعر البند الأب = مجموع أسعار مراحله */
let _subItemTargetIndex = null;

function addBoqSubItem(i) {
  _subItemTargetIndex = i;
  const line = currentProposal.data.boq[i];
  $("#boqStageLabel").value = "";
  $("#boqStagePrice").value = "0";
  $("#boqStageQty").value = line.qty || 1;
  $("#boqStageUnit").value = line.unit || "وحدة";
  $("#subItemModal").style.display = "flex";
  $("#boqStageLabel").focus();
}
function closeSubItemModal() {
  $("#subItemModal").style.display = "none";
  _subItemTargetIndex = null;
}
function confirmAddSubItem() {
  const name = $("#boqStageLabel").value.trim();
  if (!name) return toast(t("msg_sub_item_name_required"), true);
  const price = Number($("#boqStagePrice").value || 0);
  const line = currentProposal.data.boq[_subItemTargetIndex];
  if (!line.children) line.children = [];
  line.children.push({
    name,
    unit: $("#boqStageUnit").value.trim() || line.unit || "وحدة",
    qty: Number($("#boqStageQty").value || line.qty || 1),
    unit_price: price,
  });
  closeSubItemModal();
  saveBoqChanges();
}
function editBoqSub(i, j, field, value) {
  currentProposal.data.boq[i].children[j][field] =
    (field === "unit_price" || field === "qty") ? Number(value) : value;
  saveBoqChanges();
}
function removeBoqSub(i, j) {
  const line = currentProposal.data.boq[i];
  line.children.splice(j, 1);
  if (!line.children.length) delete line.children;
  saveBoqChanges();
}

async function changeStatus() {
  currentProposal = await api(`/api/proposals/${currentProposal.id}`, {
    method: "PUT", json: { status: $("#vStatus").value },
  });
  toast(t("msg_status_updated"));
}

function exportDocx() { window.location = `/api/proposals/${currentProposal.id}/export/docx`; }
function exportPdf(kind) {
  toast(t("msg_pdf_building"));
  window.location = `/api/proposals/${currentProposal.id}/export/pdf?kind=${kind}`;
}
function previewProposal() { window.open(`/api/proposals/${currentProposal.id}/preview?kind=technical`, "_blank"); }

/* ---------- ملف الشركة التعريفي ---------- */
async function loadCompanyProfile() {
  if (!$("#cpJson")) return;
  try {
    const r = await api("/api/company-profile");
    $("#cpJson").value = JSON.stringify(r.profile || {}, null, 2);
    $("#cpMedia").innerHTML = (r.media || []).map((m) =>
      `<figure style="margin:0;width:150px"><img src="/api/company-profile/media/${m.id}" style="width:150px;height:96px;object-fit:cover;border-radius:6px">
        <figcaption class="muted" style="font-size:11px">${escH(m.caption || m.file)} · ${escH(m.kind)}
        <button class="btn ghost sm" onclick="deleteCompanyPhoto(${m.id})">✕</button></figcaption></figure>`).join("");
  } catch (err) { /* غير الأدمن لا يرى المحرر */ }
}
async function saveCompanyProfile() {
  let profile;
  try { profile = JSON.parse($("#cpJson").value || "{}"); } catch (e) { return toast(t("msg_cp_bad_json"), true); }
  try { await api("/api/company-profile", { method: "PUT", json: { profile } }); toast(t("msg_settings_saved")); }
  catch (err) { toast(err.message, true); }
}
async function uploadCompanyPhoto() {
  const f = $("#cpPhoto").files[0];
  if (!f) return;
  const fd = new FormData();
  fd.append("photo", f); fd.append("caption", $("#cpCaption").value || ""); fd.append("kind", $("#cpKind").value);
  try { await api("/api/company-profile/media", { method: "POST", body: fd }); $("#cpPhoto").value = ""; loadCompanyProfile(); }
  catch (err) { toast(err.message, true); }
}
async function deleteCompanyPhoto(id) {
  try { await api(`/api/company-profile/media/${id}`, { method: "DELETE" }); loadCompanyProfile(); }
  catch (err) { toast(err.message, true); }
}
function exportXlsx() { window.location = `/api/proposals/${currentProposal.id}/export/xlsx`; }

/* ---------- قاعدة الأسعار ---------- */
/* ---------- تطوير قاعدة الأسعار: التغطية والتعلم والصيانة ---------- */
async function loadPriceHealth() {
  if (!$("#pbHealth")) return;
  let h;
  try { h = await api("/api/prices/health"); } catch { return; }
  const kpi = (v, l) => `<div style="flex:1;min-width:150px;border:1px solid var(--line);border-radius:10px;padding:12px 14px">
    <div style="font-size:26px;font-weight:700;color:var(--primary)">${v}</div><div class="muted" style="font-size:12px">${l}</div></div>`;
  const src = (h.by_source || []).map((x) => `<div class="fin-row"><span>${escH(x.source)}</span><span class="num-cell">${x.count} (${x.pct}%)</span></div>`).join("");
  const learned = (h.recent_learned || []).map((x) => `<li>${escH(x.name)} — <b>${fmt(x.unit_price)}</b> / ${escH(x.unit)} <span class="muted">(${escH(x.category)})</span></li>`).join("");
  const dups = (h.duplicates || []).slice(0, 6).map((x) => `<li>${escH(x.name)}: ${fmt(x.a)} ↔ ${fmt(x.b)} <span class="muted">${escH(x.codes.join(" / "))}</span></li>`).join("");
  $("#pbHealth").innerHTML = `
    <h3>🧠 ${t("pb_title")}</h3>
    <p class="muted">${t("pb_hint")}</p>
    <div style="display:flex;gap:10px;flex-wrap:wrap">${kpi(h.items, t("pb_items"))}${kpi(h.learned, t("pb_learned"))}${kpi(h.rate_book, t("pb_rate_book"))}${kpi(h.unpriced_lines, t("pb_unpriced"))}</div>
    <div class="row mt" style="gap:8px;flex-wrap:wrap">
      <button class="btn gold" id="pbFillBtn" onclick="fillDraftPrices()">💰 ${t("pb_fill_btn")} ${h.drafts_with_gaps ? `(${h.drafts_with_gaps})` : ""}</button>
    </div>
    ${src ? `<h3 class="mt">${t("pb_sources")}</h3>${src}` : ""}
    ${learned ? `<h3 class="mt">${t("pb_recent_learned")}</h3><ul>${learned}</ul>` : ""}
    ${dups ? `<h3 class="mt">⚠️ ${t("pb_dups")} (${h.duplicates_count})</h3><ul>${dups}</ul>` : ""}
    ${h.stale ? `<p class="muted mt">⏳ ${h.stale} ${t("pb_stale")}</p>` : ""}`;
}
async function fillDraftPrices() {
  $("#pbFillBtn").disabled = true;
  try {
    const r = await api("/api/prices/fill-drafts", { method: "POST" });
    toast(`✅ ${t("pb_filled")} ${r.filled} — ${r.proposals} ${t("pb_filled_props")}`);
    loadPriceHealth();
  } catch (err) { toast(err.message, true); }
  finally { const b = $("#pbFillBtn"); if (b) b.disabled = false; }
}
async function fillProposalPrices() {
  if (!currentProposal) return;
  try {
    const r = await api(`/api/proposals/${currentProposal.id}/fill-prices`, { method: "POST" });
    toast(`✅ ${t("pb_filled")} ${r.filled}`);
    viewProposal(r.proposal);
  } catch (err) { toast(err.message, true); }
}

async function loadPrices() {
  loadPriceHealth();
  const search = $("#prSearch").value || "";
  const cat = $("#prFilterCat").value || "";
  const items = await api(`/api/prices?search=${encodeURIComponent(search)}&category=${encodeURIComponent(cat)}`);

  const cats = [...new Set((await api("/api/prices")).map((i) => i.category))];
  $("#catList").innerHTML = cats.map((c) => `<option value="${c}">`).join("");
  const filterSel = $("#prFilterCat");
  if (filterSel.options.length <= 1) {
    filterSel.innerHTML = `<option value="">${t("all_categories")}</option>` + cats.map((c) => `<option>${c}</option>`).join("");
  } else {
    filterSel.options[0].textContent = t("all_categories");
  }

  $("#pricesTable tbody").innerHTML = items.map((i) => `
    <tr>
      <td class="num-cell">${escH(i.code)}</td><td>${escH(i.category)}</td><td>${escH(i.name)}</td><td>${escH(i.unit)}</td>
      <td class="num-cell"><b>${fmt(i.unit_price)}</b></td>
      <td class="num-cell muted">${i.updated_at.slice(0, 10)}</td>
      <td>
        <button class="btn sm ghost" onclick='fillPriceForm(${JSON.stringify(i).replace(/'/g, "&#39;")})'>${t("edit_btn")}</button>
        <button class="btn sm danger" onclick="removePrice(${i.id})">${t("delete_btn")}</button>
      </td>
    </tr>`).join("");
}

function fillPriceForm(i) {
  $("#prCode").value = i.code; $("#prCat").value = i.category;
  $("#prName").value = i.name; $("#prUnit").value = i.unit;
  $("#prPrice").value = i.unit_price;
  window.scrollTo({ top: 0, behavior: "smooth" });
}

async function savePrice() {
  const item = {
    code: $("#prCode").value.trim(), category: $("#prCat").value.trim(),
    name: $("#prName").value.trim(), unit: $("#prUnit").value.trim(),
    unit_price: Number($("#prPrice").value),
  };
  if (!item.code || !item.name || !item.category || !item.unit) return toast(t("msg_fill_required"), true);
  await api("/api/prices", { method: "POST", json: item });
  toast(t("msg_price_saved"));
  ["prCode", "prCat", "prName", "prUnit", "prPrice"].forEach((id) => $("#" + id).value = "");
  loadPrices();
}

async function removePrice(id) {
  if (!confirm(t("confirm_delete_price"))) return;
  await api(`/api/prices/${id}`, { method: "DELETE" });
  loadPrices();
}

$("#csvImport").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  const form = new FormData();
  form.append("file", file);
  const res = await api("/api/prices/import/csv", { method: "POST", body: form });
  let msg = `${t("msg_csv_imported")} ${res.imported} ${t("msg_csv_imported_suffix")}`;
  if (res.errors && res.errors.length) msg += ` — ${res.errors.length} ${t("csv_errors_suffix")}`;
  if (res.skipped_over_plan_limit) msg += ` — ${res.skipped_over_plan_limit} ${t("csv_over_limit_suffix")}`;
  toast(msg, !!(res.errors && res.errors.length) || !!res.skipped_over_plan_limit);
  e.target.value = "";
  loadPrices();
});

/* ---------- المكتبة الفنية ---------- */
async function loadLibrary() {
  const entries = await api("/api/library");
  $("#libraryList").innerHTML = entries.map((e) => `
    <div class="panel">
      <div class="row" style="justify-content:space-between">
        <div><b style="color:var(--primary)">${escH(e.title)}</b> <span class="tag gov">${escH(e.category)}</span></div>
        <div>
          <button class="btn sm ghost" onclick='fillLibraryForm(${JSON.stringify(e).replace(/'/g, "&#39;")})'>${t("edit_btn")}</button>
          <button class="btn sm danger" onclick="removeLibrary(${e.id})">${t("delete_btn")}</button>
        </div>
      </div>
      <p class="muted mt" style="line-height:1.8">${escH(e.body)}</p>
    </div>`).join("");
}

function fillLibraryForm(e) {
  $("#libId").value = e.id; $("#libCat").value = e.category;
  $("#libTitle").value = e.title; $("#libBody").value = e.body;
  window.scrollTo({ top: 0, behavior: "smooth" });
}
function clearLibraryForm() {
  ["libId", "libCat", "libTitle", "libBody"].forEach((id) => $("#" + id).value = "");
}

async function saveLibrary() {
  const entry = {
    id: $("#libId").value ? Number($("#libId").value) : undefined,
    category: $("#libCat").value.trim() || "عام",
    title: $("#libTitle").value.trim(),
    body: $("#libBody").value.trim(),
  };
  if (!entry.title || !entry.body) return toast(t("msg_title_body_required"), true);
  await api("/api/library", { method: "POST", json: entry });
  toast(t("msg_saved"));
  clearLibraryForm();
  loadLibrary();
}

async function removeLibrary(id) {
  if (!confirm(t("confirm_delete_lib"))) return;
  await api(`/api/library/${id}`, { method: "DELETE" });
  loadLibrary();
}

/* ---------- منافسات اعتماد ---------- */
const ET_STATUSES = ["جديدة", "مهتمون", "مستبعدة", "أُنشئ عرض"];
const ET_STATUS_KEY = { "جديدة": "et_status_new", "مهتمون": "et_status_interested", "مستبعدة": "et_status_excluded", "أُنشئ عرض": "et_status_created" };

let ET_KIND = "tender";
const ET_KIND_TEXT = {
  tender: { title: "etimad_title", sub: "etimad_sub", btn: "fetch_btn" },
  direct: { title: "direct_title", sub: "direct_sub", btn: "direct_fetch_btn" },
  prequal: { title: "prequal_title", sub: "prequal_sub", btn: "prequal_fetch_btn" },
};
function applyEtKind() {
  const k = ET_KIND_TEXT[ET_KIND];
  $("#etTitle").textContent = t(k.title);
  $("#etSub").textContent = t(k.sub);
  $("#etimadFetchBtn").textContent = t(k.btn);
}

async function fetchEtimad() {
  $("#etimadFetchBtn").disabled = true;
  $("#etSpinner").classList.add("on");
  try {
    const r = await api(`/api/etimad/fetch?pages=3&kind=${ET_KIND}`, { method: "POST" });
    if (r.ok) toast(r.message && getLang() === "ar" ? `✅ ${r.message}` : `${t("msg_fetch_ok")} ${r.scanned} ${t("msg_fetch_ok_mid")} ${r.added} ${t("msg_fetch_ok_end")}`);
    else toast(r.error, true);
    loadEtimad();
  } catch (err) {
    toast(t("msg_fetch_failed") + " " + err.message, true);
  } finally {
    $("#etimadFetchBtn").disabled = false;
    $("#etSpinner").classList.remove("on");
  }
}

async function loadEtimad() {
  const params = new URLSearchParams({
    q: $("#etQ").value.trim(),
    status: $("#etStatus").value,
    min_relevance: $("#etRelevant").checked ? 15 : 0,
    sort: $("#etSort")?.value || "newest",
    closed: $("#etClosed")?.checked ? 1 : 0,
    kind: ET_KIND,
  });
  const data = await api(`/api/etimad?${params}`);
  ET_TENDERS = data.tenders;
  $("#etimadSessionNote").style.display = data.session ? "none" : "block";
  $("#etimadTable tbody").innerHTML = data.tenders.map((t3, idx) => `
    <tr>
      <td><a href="${safeUrl(t3.details_url)}" target="_blank" rel="noopener" style="color:var(--primary);font-weight:600">${escH(t3.name.slice(0, 70))}</a>
        ${t3.matched_ref ? `<br><span class="muted" style="font-size:11px">${t("closest_experience")} ${escH(t3.matched_ref.slice(0, 50))}</span>` : ""}</td>
      <td>${escH(t3.agency.slice(0, 35))}</td>
      <td class="num-cell">${escH(t3.published || "—")}</td>
      <td class="num-cell">${escH(t3.added || "—")}</td>
      <td class="num-cell">${t3.deadline || "—"}</td>
      <td><span class="tag ${t3.relevance >= 30 ? "src" : t3.relevance >= 15 ? "est" : "draft"}">${t3.relevance}%</span></td>
      <td><select onchange="setEtStatus(${t3.id}, this.value)" style="padding:4px 8px;font-size:12px">
        ${ET_STATUSES.map((s) => `<option value="${s}" ${s === t3.status ? "selected" : ""}>${t(ET_STATUS_KEY[s])}</option>`).join("")}</select></td>
      <td>
        ${ET_KIND === "prequal"
          ? `<button class="btn sm ${t3.has_dossier ? "ghost" : "gold"}" onclick="openPrequal(${idx})">${t3.has_dossier ? "✓ " + t("pq_open_btn") : t("pq_row_btn")}</button>`
          : `<button class="btn sm ghost" onclick="etToProposal(${idx})">${t("create_proposal_btn")}</button>`}
      </td>
    </tr>`).join("") ||
    `<tr><td colspan="8" class="muted">${t("empty_tenders")}</td></tr>`;
  renderEtChips(data.counts || {});
}

// أزرار تصفية سريعة بالحالة مع العدد — «مهتمون» بضغطة بدل القائمة المنسدلة
function renderEtChips(counts) {
  const cur = $("#etStatus").value;
  const total = Object.values(counts).reduce((a, n) => a + n, 0);
  const chip = (val, label, n) => `<button class="btn sm ${cur === val ? "" : "ghost"}" onclick="setEtFilter('${val}')">${label} <b>(${n})</b></button>`;
  $("#etChips").innerHTML = chip("", t("all_statuses"), total)
    + ET_STATUSES.map((s) => chip(s, (s === "مهتمون" ? "⭐ " : "") + t(ET_STATUS_KEY[s]), counts[s] || 0)).join("");
}

function setEtFilter(val) {
  $("#etStatus").value = val;
  loadEtimad();
}

function setEtStatus(id, status) {
  api(`/api/etimad/${id}`, { method: "PUT", json: { status } }).then(() => { toast(t("msg_status_updated")); loadEtimad(); });
}

let ET_TENDERS = [];

/* ---------- وكيل التأهيل المسبق ---------- */
let PQ_TENDER = null;
function closePrequal() { $("#prequalModal").style.display = "none"; }
async function openPrequal(idx) {
  PQ_TENDER = ET_TENDERS[idx];
  if (!PQ_TENDER) return;
  $("#pqInvite").textContent = `${PQ_TENDER.name} — ${PQ_TENDER.agency} — ${t("th_deadline")}: ${PQ_TENDER.deadline || "—"}`;
  $("#pqFiles").value = ""; $("#pqNotes").value = ""; $("#pqResult").innerHTML = "";
  $("#prequalModal").style.display = "flex";
  try { renderPrequal(await api(`/api/prequal/${PQ_TENDER.id}`)); } catch (e) { /* لم يُبنَ بعد */ }
}
async function buildPrequal() {
  if (!PQ_TENDER) return;
  const form = new FormData();
  form.append("notes", $("#pqNotes").value.trim());
  for (const f of $("#pqFiles").files) form.append("files", f);
  $("#pqBuildBtn").disabled = true; $("#pqSpinner").classList.add("on");
  try {
    renderPrequal(await api(`/api/prequal/${PQ_TENDER.id}/build`, { method: "POST", body: form }));
    toast(t("pq_built"));
    loadEtimad();
  } catch (err) {
    toast(err.message, true);
  } finally {
    $("#pqBuildBtn").disabled = false; $("#pqSpinner").classList.remove("on");
  }
}
const PQ_CRIT = { experience: "pq_c_experience", financial: "pq_c_financial", staff: "pq_c_staff", equipment: "pq_c_equipment",
  quality: "pq_c_quality", legal: "pq_c_legal", local: "pq_c_local" };
function renderPrequal(r) {
  const color = { green: "#1E7A46", amber: "#B7791F", red: "#B03A2E" }[r.tone] || "#555";
  const id = PQ_TENDER.id;
  const bars = Object.keys(PQ_CRIT).map((k) => `<div class="fin-row"><span>${t(PQ_CRIT[k])} <span class="muted">(${r.weights[k] || 0}%)</span></span>
      <span style="flex:1;margin:0 10px;height:8px;background:var(--line);border-radius:6px;overflow:hidden"><i style="display:block;height:100%;width:${r.scores[k] || 0}%;background:${color}"></i></span>
      <b class="num-cell">${r.scores[k] || 0}%</b></div>`).join("");
  const gaps = (r.gaps || []).map((g) => `<tr><td><span class="tag ${g.priority === "حرجة" ? "draft" : g.priority === "عالية" ? "est" : "src"}">${escH(g.priority)}</span></td><td>${escH(g.gap)}</td><td>${escH(g.action)}</td></tr>`).join("");
  const sims = (r.similar || []).map((p) => `<li>${escH(p.name)} <span class="muted">— ${escH(p.client || "")} (${p.score}%)</span></li>`).join("");
  $("#pqResult").innerHTML = `
    <div class="panel" style="background:${color};color:#fff;display:flex;justify-content:space-between;align-items:center">
      <div><b style="font-size:18px">${escH(r.verdict)}</b><br><small>${escH(r.fit?.note || "")} · ${escH(r.category || "")}</small></div>
      <b style="font-size:34px">${r.total}%</b></div>
    <p class="muted">${t("pq_source")}: ${escH(r.requirements_source)}${r.days_left != null ? ` · ${t("pq_days_left")}: <b>${r.days_left}</b>` : ""} · ${t("pq_engine")}: ${r.engine === "claude" ? "Claude" : t("engine_template")}</p>
    <div class="panel"><h3>${t("pq_scores_title")}</h3>${bars}</div>
    ${gaps ? `<div class="panel"><h3>${t("pq_gaps_title")}</h3><div class="t-wrap"><table><thead><tr><th>${t("pq_priority")}</th><th>${t("pq_gap")}</th><th>${t("pq_action")}</th></tr></thead><tbody>${gaps}</tbody></table></div></div>` : ""}
    ${sims ? `<div class="panel"><h3>${t("pq_similar_title")}</h3><ul>${sims}</ul></div>` : ""}
    <div class="row" style="gap:8px;flex-wrap:wrap">
      <button class="btn" onclick="window.open('/api/prequal/${id}/pdf?kind=dossier','_blank')">⬇️ ${t("pq_pdf_dossier")}</button>
      <button class="btn ghost" onclick="window.open('/api/prequal/${id}/preview?kind=dossier','_blank')">👁️ ${t("pq_preview_dossier")}</button>
      <button class="btn ghost" onclick="window.open('/api/prequal/${id}/pdf?kind=assessment','_blank')">🔒 ${t("pq_pdf_assessment")}</button>
      <button class="btn ghost" onclick="window.open('/api/prequal/${id}/preview?kind=assessment','_blank')">👁️ ${t("pq_preview_assessment")}</button>
    </div>`;
}
function etToProposal(idx) {
  const t3 = ET_TENDERS[idx];
  if (!t3) return;
  go("new");
  // قيم تُسند عبر .value (نص خام، لا HTML) — آمنة من الحقن
  $("#npTitle").value = (t3.name || "").slice(0, 90);
  $("#npClient").value = (t3.agency || "").slice(0, 60);
  $("#npEntity").value = "government";
  suggestSimilar();
  toast(t("msg_etimad_loaded_hint"));
}

/* ---------- فرص القطاع الخاص (Lead Generation) ---------- */
const LEAD_STATUSES = ["جديدة", "موكلة", "تمت الزيارة", "طُلب عرض", "فوز", "خسارة", "مستبعدة"];
const LEAD_STATUS_KEY = {
  "جديدة": "ld_st_new", "موكلة": "ld_st_assigned", "تمت الزيارة": "ld_st_visited",
  "طُلب عرض": "ld_st_proposal", "فوز": "ld_st_won", "خسارة": "ld_st_lost", "مستبعدة": "ld_st_ignored",
};
let LEAD_MEMBERS = null;

async function loadLeads() {
  const sel = $("#ldStatus");
  if (sel.options.length <= 1)
    for (const s of LEAD_STATUSES) sel.add(new Option(t(LEAD_STATUS_KEY[s]), s));
  if (ME.is_admin && LEAD_MEMBERS === null) {
    try { LEAD_MEMBERS = await api("/api/members"); } catch { LEAD_MEMBERS = []; }
  }
  const params = new URLSearchParams({
    q: $("#ldQ").value.trim(), status: sel.value, mine: $("#ldMine").checked ? 1 : 0,
  });
  const data = await api(`/api/leads?${params}`);
  const counts = data.stats.counts || {};
  $("#leadStats").innerHTML = LEAD_STATUSES.map((s) =>
    `<span class="tag ${s === "فوز" ? "src" : s === "جديدة" ? "est" : "draft"}">${t(LEAD_STATUS_KEY[s])}: ${counts[s] || 0}</span>`).join("");
  const memberOpts = (lead) => !ME.is_admin ? "" :
    `<select onchange="assignLead(${lead.id}, this.value)" style="padding:4px 6px;font-size:12px">
       <option value="">${t("ld_assign_ph")}</option>
       ${(LEAD_MEMBERS || []).map((m) => `<option value="${m.id}" ${m.id === lead.assigned_to ? "selected" : ""}>${escH(m.display_name || m.username)}</option>`).join("")}
     </select>`;
  $("#leadsTable tbody").innerHTML = data.leads.map((l) => `
    <tr>
      <td>${l.source_url ? `<a href="${safeUrl(l.source_url)}" target="_blank" rel="noopener" style="color:var(--primary);font-weight:600">${escH(l.title.slice(0, 65))}</a>` : `<b>${escH(l.title.slice(0, 65))}</b>`}
        ${l.sector || l.est_value ? `<br><span class="muted" style="font-size:11px">${escH([l.sector, l.est_value, l.source_name].filter(Boolean).join(" · "))}</span>` : ""}
        ${l.visit_notes ? `<br><span class="muted" style="font-size:11px">📝 ${escH(l.visit_notes.slice(0, 70))}</span>` : ""}</td>
      <td>${l.developer ? escH(l.developer.slice(0, 35)) : "—"}${l.contact ? `<br><span class="muted" style="font-size:11px">☎️ ${escH(l.contact.slice(0, 30))}</span>` : ""}</td>
      <td>${escH(l.city || "—")}</td>
      <td><span class="tag ${l.relevance >= 30 ? "src" : l.relevance >= 15 ? "est" : "draft"}">${l.relevance}%</span></td>
      <td><select onchange="setLeadStatus(${l.id}, this.value)" style="padding:4px 8px;font-size:12px">
        ${LEAD_STATUSES.map((s) => `<option value="${s}" ${s === l.status ? "selected" : ""}>${t(LEAD_STATUS_KEY[s])}</option>`).join("")}</select></td>
      <td>${memberOpts(l) || escH(l.assigned_name || "—")}</td>
      <td>
        <button class="btn sm ghost" onclick="leadNotes(${l.id})" title="${t("ld_notes_btn")}">📝</button>
        <button class="btn sm ghost" onclick="leadToProposal(${l.id})">${t("create_proposal_btn")}</button>
      </td>
    </tr>`).join("") ||
    `<tr><td colspan="7" class="muted">${t("empty_leads")}</td></tr>`;
  const srcPanel = $("#leadSourcesPanel");
  srcPanel.hidden = !ME.is_admin;
  if (ME.is_admin) loadLeadSources();
}

async function collectLeads() {
  $("#leadsCollectBtn").disabled = true;
  $("#ldSpinner").classList.add("on");
  try {
    const r = await api("/api/leads/collect", { method: "POST" });
    const failed = r.sources.filter((s) => !s.ok).length;
    toast(`${t("ld_collect_done")} ${r.added} ${t("ld_collect_new")}` +
          (failed ? ` — ${failed} ${t("ld_collect_failed")}` : ""), !!failed && !r.added);
    loadLeads();
  } catch (err) {
    toast(t("msg_fetch_failed") + " " + err.message, true);
  } finally {
    $("#leadsCollectBtn").disabled = false;
    $("#ldSpinner").classList.remove("on");
  }
}

async function addLead() {
  const text = $("#leadText").value.trim();
  if (!text) return;
  try {
    await api("/api/leads", { method: "POST", json: { text } });
    $("#leadText").value = "";
    toast(t("ld_added"));
    loadLeads();
  } catch (err) { toast(err.message, true); }
}

function setLeadStatus(id, status) {
  api(`/api/leads/${id}`, { method: "PUT", json: { status } }).then(() => { toast(t("msg_status_updated")); loadLeads(); });
}

async function assignLead(id, uid) {
  if (!uid) return;
  try {
    await api(`/api/leads/${id}/assign`, { method: "POST", json: { user_id: +uid } });
    toast(t("ld_assigned_ok"));
    loadLeads();
  } catch (err) { toast(err.message, true); }
}

async function leadNotes(id) {
  const notes = prompt(t("ld_notes_prompt"));
  if (notes === null) return;
  const contact = prompt(t("ld_contact_prompt")) || "";
  await api(`/api/leads/${id}`, { method: "PUT", json: { visit_notes: notes, ...(contact ? { contact } : {}) } });
  toast(t("msg_status_updated"));
  loadLeads();
}

async function leadToProposal(id) {
  const pre = await api(`/api/leads/${id}/convert`, { method: "POST" });
  go("new");
  $("#npTitle").value = pre.title;
  $("#npClient").value = pre.client;
  $("#npEntity").value = pre.entity_type;
  if (pre.files_text) {
    pendingFiles.push(new File([pre.files_text], "بطاقة-الفرصة.txt", { type: "text/plain" }));
    renderFileList();
  }
  suggestSimilar();
  toast(t("ld_convert_hint"));
}

let LEAD_SOURCES = [];
async function loadLeadSources() {
  const data = await api("/api/leads/sources");
  LEAD_SOURCES = data.sources;
  $("#leadSourcesTable tbody").innerHTML = data.sources.map((s) => `
    <tr>
      <td><b>${escH(s.name)}</b></td>
      <td><span class="muted" style="font-size:11px;direction:ltr;display:inline-block">${escH(s.url.slice(0, 45))}</span></td>
      <td class="muted" style="font-size:11px">${s.last_run ? escH(s.last_run.slice(0, 16).replace("T", " ")) + "<br>" + escH(s.last_result || "") : "—"}</td>
      <td><input type="checkbox" ${s.enabled ? "checked" : ""} onchange="toggleLeadSource(${s.id}, this.checked)" style="width:auto"></td>
      <td><button class="btn sm ghost danger" onclick="delLeadSource(${s.id})">🗑️</button></td>
    </tr>`).join("");
}

async function saveLeadSource() {
  try {
    await api("/api/leads/sources", { method: "POST", json: { name: $("#srcName").value, url: $("#srcUrl").value } });
    $("#srcName").value = ""; $("#srcUrl").value = "";
    toast(t("ld_src_saved"));
    loadLeadSources();
  } catch (err) { toast(err.message, true); }
}

function toggleLeadSource(id, enabled) {
  const s = LEAD_SOURCES.find((x) => x.id === id);
  if (!s) return;
  api("/api/leads/sources", { method: "POST", json: { id, name: s.name, url: s.url, enabled: enabled ? 1 : 0 } })
    .then(() => toast(t("msg_status_updated")));
}

async function delLeadSource(id) {
  if (!confirm(t("ld_src_del_confirm"))) return;
  await api(`/api/leads/sources/${id}`, { method: "DELETE" });
  loadLeadSources();
}

/* ---------- المستودع الفني ومحرك الأسلوب ---------- */
function repoTab(which) {
  $$("[data-repo-tab]").forEach((b) => b.classList.toggle("active", b.dataset.repoTab === which));
  $("#repoTabFin").hidden = which !== "fin";
  $("#repoTabTech").hidden = which !== "tech";
  if (which === "tech") loadTechRepo();
}

async function loadTechRepo() {
  const [data, bank] = await Promise.all([
    api("/api/repository/technical"), api("/api/paragraph-bank")]);
  const pr = data.profile || {};
  const gl = JSON.parse(pr.glossary_json || "[]");
  $("#styleProfileBox").innerHTML = pr.sample_count ? `
    <div class="grid-3">
      <div><b>${t("sp_sentence")}</b><br>${pr.avg_sentence_len} ${t("sp_words")}</div>
      <div><b>${t("sp_voice")}</b><br>${pr.voice === "first_person_plural" ? t("sp_voice_we") : t("sp_voice_co")}</div>
      <div><b>${t("sp_secwords")}</b><br>${pr.avg_section_words} ${t("sp_words")}</div>
      <div><b>${t("sp_samples")}</b><br>${pr.sample_count} ${t("sp_paras")} / ${pr.docs} ${t("sp_docs")}</div>
      <div style="grid-column:span 2"><b>${t("sp_glossary")}</b><br><span class="muted">${gl.slice(0, 12).join("، ") || "—"}</span></div>
    </div>
    ${pr.reliable ? "" : `<div class="alert mt">${t("sp_unreliable")}</div>`}` :
    `<div class="alert">${t("sp_empty")}</div>`;

  $("#paraBank").innerHTML = bank.map((b) => `
    <div class="card" style="text-align:start">
      <div class="row mb" style="justify-content:space-between">
        <span class="tag ${b.approved ? "src" : "est"}">${escH(b.title.slice(0, 25))}</span>
        <span class="muted" style="font-size:11px">${t("bank_used")} ${b.use_count}</span>
      </div>
      <p class="muted" style="font-size:12px;line-height:1.8">${escH(b.body.slice(0, 180))}…</p>
      <button class="btn sm ${b.approved ? "ghost" : ""}" onclick="toggleParagraph(${b.id}, ${b.approved ? 0 : 1})">
        ${b.approved ? t("bank_unapprove") : t("bank_approve")}</button>
    </div>`).join("") || `<p class="muted">${t("bank_empty")}</p>`;

  $("#techDocsTable tbody").innerHTML = data.documents.map((d) => `
    <tr>
      <td class="ellipsis">${escH(d.filename)}</td>
      <td><span class="tag ${d.doc_kind === "competitor" ? "est" : "gov"}">${d.doc_kind === "competitor" ? t("kind_competitor") : t("kind_azoom")}</span></td>
      <td>${escH(d.project_kind || "—")}</td>
      <td class="num-cell">${d.sections_count}</td>
      <td class="num-cell">${d.paragraphs_count}</td>
      <td>${d.is_style_source ? `<span class="tag src">${t("style_src_yes")}</span>` : "—"}</td>
    </tr>`).join("") || `<tr><td colspan="6" class="muted">${t("tech_docs_empty")}</td></tr>`;
}

async function toggleParagraph(id, approved) {
  await api(`/api/paragraphs/${id}`, { method: "PUT", json: { approved: !!approved } });
  loadTechRepo();
}

async function rebuildStyle() {
  const pr = await api("/api/style-profile/rebuild", { method: "POST" });
  toast(`↻ ${t("style_rebuilt")} — ${pr.sample_count} ${t("sp_paras")}`);
  loadTechRepo();
}

/* ---------- الشركات والمستخدمون ---------- */
async function loadTenants() {
  const members = await api("/api/members");
  const canManage = ME.role === "owner" || ME.is_platform_admin;
  $("#membersTable tbody").innerHTML = members.map((m) => `
    <tr>
      <td class="code">${escH(m.username)}</td>
      <td>${escH(m.display_name || "—")}</td>
      <td>${canManage && m.id !== ME.user_id ? `
        <select onchange="changeRole(${m.id}, this.value)" style="padding:4px 8px;font-size:12px">
          ${["viewer", "engineer", "editor", "admin", "owner"].map((r) => `<option value="${r}" ${r === m.role ? "selected" : ""}>${t("role_" + r)}</option>`).join("")}
        </select>` : `<span class="tag ${m.role === "owner" || m.role === "admin" ? "admin" : "est"}">${t("role_" + m.role) || m.role}</span>`}</td>
      <td>${ME.is_admin ? `
        <input type="text" value="${escH(m.email)}" placeholder="email" style="width:150px;font-size:11.5px;margin-bottom:2px" onchange="saveMemberContact(${m.id}, this, 'email')"><br>
        <input type="text" value="${escH(m.phone)}" placeholder="9665xxxxxxxx" style="width:150px;font-size:11.5px" onchange="saveMemberContact(${m.id}, this, 'phone')">`
        : `<span class="muted" style="font-size:11.5px">${escH(m.email) || "—"}<br>${escH(m.phone) || ""}</span>`}</td>
      <td class="num-cell muted">${(m.last_login_at || "").slice(0, 10) || "—"}</td>
      <td>${canManage && m.id !== ME.user_id ? `<button class="btn sm danger" onclick="removeMember(${m.id})">${t("member_remove")}</button>` : ""}</td>
    </tr>`).join("");
  $("#membersTitle").textContent = `${t("members_title_for")} ${ME.company_name || ""}`;

  $("#btnGoNewco").hidden = !ME.is_platform_admin;
  $("#platformOverviewPanel").hidden = !ME.is_platform_admin;
  $("#plansOverviewPanel").hidden = !ME.is_platform_admin;
  if (!ME.is_platform_admin) return;

  const companies = await api("/api/companies");
  const totalProposals = companies.reduce((s, c) => s + c.usage.proposals_total, 0);
  const mt = await api("/api/platform/metrics");
  $("#platformOverviewStats").innerHTML = `
    <div class="card"><div class="num">${totalProposals}</div><div class="lbl">${t("mt_all_proposals")}</div></div>
    <div class="card gold"><div class="num">${fmt(mt.mrr).replace(/[.٫]00$/, "")}</div><div class="lbl">${t("mt_mrr")}</div></div>
    <div class="card"><div class="num">${mt.active_users_30d}</div><div class="lbl">${t("mt_active_users")}</div></div>
    <div class="card"><div class="num">${mt.companies_total}</div><div class="lbl">${t("mt_companies")} <span class="muted">(${mt.paid_count} ${t("mt_paid_label")})</span></div></div>`;
  $("#companiesTableOverview tbody").innerHTML = companies.map((c) => `
    <tr>
      <td><b>${escH(c.name)}</b>${c.id === ME.company_id ? ` <span class="tag src">${t("company_current")}</span>` : ""}</td>
      <td><span class="tag est">${t("plan_" + c.plan) || escH(c.plan)}</span></td>
      <td>${escH(c.sector || "—")}</td>
      <td class="num-cell">${c.usage.users}</td>
      <td class="num-cell">${c.usage.proposals_total}</td>
      <td class="num-cell">${c.usage.price_items}</td>
      <td>${companyStatusTag(c.effective_status)}</td>
      <td><div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;min-width:200px">
        <select style="width:auto;padding:4px 8px;font-size:12px" onchange="setCompanyPlan(${c.id}, {plan: this.value})" title="${t("sub_plan")}">
          ${["trial", "basic", "pro", "enterprise"].map((p) =>
            `<option value="${p}" ${p === c.plan ? "selected" : ""} ${p === "trial" && c.plan !== "trial" ? "disabled" : ""}>${t("plan_" + p) || p}</option>`).join("")}
        </select>
        <button class="btn sm ghost" onclick="setCompanyPrice(${c.id}, ${c.custom_price ?? "null"})">${t("sub_price_btn")}${c.monthly_price ? ` (${fmt(c.monthly_price).replace(/[.٫]00$/, "")})` : ""}</button>
        <select style="width:auto;padding:4px 8px;font-size:12px" onchange="setCompanyPlan(${c.id}, {status: this.value})">
          ${["active", "read_only", "suspended"].map((st) =>
            `<option value="${st}" ${st === (c.subscription_status || "active") ? "selected" : ""}>${t("sub_status_" + st)}</option>`).join("")}
        </select>
      </div></td>
      <td><button class="btn sm ghost" onclick="switchCompany(${c.id})">${t("company_open")}</button></td>
    </tr>`).join("");

  loadPlanCards();
}

async function setCompanyPlan(id, body) {
  try {
    await api(`/api/companies/${id}`, { method: "PUT", json: body });
    toast(t("sub_updated"));
  } catch (err) { toast(err.message, true); }
  loadTenants();
}

async function setCompanyPrice(id, current) {
  const raw = prompt(t("sub_price_prompt"), current ?? "");
  if (raw === null) return;
  await setCompanyPlan(id, { custom_price: raw.trim() === "" ? null : Number(raw) });
}

async function loadPlanCards() {
  const plans = await api("/api/plans");
  $("#plansCards").innerHTML = plans.map((p) => `
    <div class="card">
      <div class="lbl">${p.name_ar}</div>
      <div class="num">${p.price == null ? t("plan_custom") : (p.price ? fmt(p.price).replace(/[.٫]00$/, "") + " " + t("currency") : t("plan_free"))}</div>
      ${p.price ? `<div class="note">${t("plan_per_month")}</div>` : ""}
      <div class="note mt">${p.users == null ? t("plan_unlimited") : p.users} ${t("mt_paid_of_users")} ·
        ${p.proposals_month == null ? t("plan_unlimited") : p.proposals_month} ${t("plan_proposals_mo")}</div>
    </div>`).join("");
}


/* الاشتراكات والفوترة — الإيراد المتكرر وفواتير كل شركة */
async function loadBillingPage() {
  const mt = await api("/api/platform/metrics");
  const avgRevenue = mt.paid_count ? mt.mrr / mt.paid_count : 0;
  const trialsSoon = mt.trials_ending || [];
  const nextTrial = trialsSoon[0];
  $("#platformMetrics").innerHTML = `
    <div class="card"><div class="num">${trialsSoon.length}</div><div class="lbl">${t("mt_trials_ending")}</div>
      ${nextTrial ? `<div class="note">${nextTrial.name} — ${t("mt_days_left_pre")} ${nextTrial.days_left} ${t("mt_days_left_post")}</div>` : ""}</div>
    <div class="card"><div class="num">${fmt(avgRevenue).replace(/[.٫]00$/, "")}</div><div class="lbl">${t("mt_avg_revenue")}</div></div>
    <div class="card"><div class="num">${mt.paid_count}</div><div class="lbl">${t("mt_paid")} <span class="muted">${t("mt_paid_of")} ${mt.companies_total}</span></div></div>
    <div class="card gold"><div class="num">${fmt(mt.mrr).replace(/[.٫]00$/, "")}</div><div class="lbl">${t("mt_mrr")}</div>
      ${mt.mrr_delta ? `<div class="note">${mt.mrr_delta > 0 ? "+" : ""}${fmt(mt.mrr_delta).replace(/[.٫]00$/, "")} ${t("mt_this_month")}</div>` : ""}</div>`;

  const companies = await api("/api/companies");
  const usageBar = (used, limit) => {
    const pct = limit ? Math.min(100, (used / limit) * 100) : 8;
    const cls = !limit ? "" : pct >= 100 ? "danger" : pct >= 80 ? "warn" : "";
    return `<span class="fit ${cls}"><i style="width:${pct}%"></i></span> <span class="num-cell">${used} / ${limit == null ? "∞" : limit}</span>`;
  };
  $("#planUsageTable tbody").innerHTML = companies.map((c) => `
    <tr>
      <td><b>${escH(c.name)}</b></td>
      <td><span class="tag est">${t("plan_" + c.plan) || escH(c.plan)}</span></td>
      <td>${usageBar(c.usage.users, c.limits.users)}</td>
      <td>${usageBar(c.usage.proposals_month, c.limits.proposals_month)}</td>
      <td>${usageBar(c.usage.price_items, c.limits.price_items)}</td>
    </tr>`).join("");

  $("#invoicesTable tbody").innerHTML = (mt.invoices || []).map((i) => `
    <tr>
      <td class="code">${i.ref}</td>
      <td>${i.company_name}</td>
      <td><span class="tag est">${t("plan_" + i.plan) || i.plan}</span></td>
      <td class="num-cell">${fmt(i.amount)}</td>
      <td class="date">${i.period_start} → ${i.period_end}</td>
      <td class="date">${i.due_at}</td>
      <td><span class="tag ${i.status === "paid" ? "submitted" : "draft"}">${t("invoice_status_" + i.status) || i.status}</span></td>
    </tr>`).join("") || `<tr><td colspan="7" class="muted">${t("invoices_none")}</td></tr>`;

  loadPlanCompareTable();
}

async function loadPlanCompareTable() {
  const plans = await api("/api/plans");
  const rows = [
    { key: "users", label: t("cmp_users") },
    { key: "proposals_month", label: t("cmp_proposals") },
    { key: "price_items", label: t("cmp_price_items") },
    { key: "integrations", label: t("cmp_integrations") },
    { key: "style_engine", label: t("cmp_style_engine") },
    { key: "audit_days", label: t("cmp_audit") },
    { key: "support", label: t("cmp_support") },
    { key: "price", label: t("cmp_price") },
  ];
  const SUPPORT_BY_PLAN = { trial: t("support_email"), basic: t("support_email"),
                           pro: t("support_email_phone"), enterprise: t("support_dedicated") };
  const fmtCell = (r, p) => {
    if (r.key === "support") return SUPPORT_BY_PLAN[p.id] || "—";
    if (r.key === "price") {
      if (p.price == null) return t("plan_custom");
      return p.price ? `${fmt(p.price).replace(/[.٫]00$/, "")} ${t("currency")}` : t("plan_free");
    }
    if (r.key === "audit_days") {
      const v = p.audit_days;
      if (v == null) return t("plan_unlimited");
      if (!v) return `<span class="tag draft">${t("no")}</span>`;
      return `${v} ${t("cmp_days")}`;
    }
    const v = p[r.key];
    if (typeof v === "boolean") return v ? `<span class="tag submitted">${t("yes")}</span>` : `<span class="tag draft">${t("no")}</span>`;
    if (v == null) return t("plan_unlimited");
    return v;
  };
  $("#planCompareHead").innerHTML = `<th>${t("cmp_feature")}</th>` + plans.map((p) => `<th>${p.name_ar}</th>`).join("");
  $("#planCompareBody").innerHTML = rows.map((r) => `
    <tr><td>${r.label}</td>${plans.map((p) => `<td class="num-cell">${fmtCell(r, p)}</td>`).join("")}</tr>`).join("");
}

async function uploadCompanyLogo() {
  const f = $("#logoInput").files[0];
  if (!f) return;
  const form = new FormData();
  form.append("logo", f);
  try {
    await api(`/api/companies/${ME.company_id}/logo`, { method: "POST", body: form });
    toast(t("logo_uploaded"));
    ME.logo_url = `/api/companies/${ME.company_id}/logo?v=${Date.now()}`;
    applyBrand();
  } catch (err) { toast(err.message, true); }
  $("#logoInput").value = "";
}

async function saveMemberContact(uid, input, field) {
  const row = input.closest("td");
  const inputs = row.querySelectorAll("input");
  await api(`/api/members/${uid}/contact`, { method: "POST", json: {
    email: inputs[0].value.trim(), phone: inputs[1].value.trim() } });
  toast(t("msg_saved"));
}

async function inviteMember() {
  const username = $("#invUsername").value.trim();
  if (!username) return toast(t("invite_need_user"), true);
  try {
    await api("/api/members", { method: "POST", json: {
      username, password: $("#invPassword").value, role: $("#invRole").value,
      email: $("#invEmail").value.trim(), phone: $("#invPhone").value.trim() } });
    toast(t("invite_done"));
    $("#invUsername").value = ""; $("#invPassword").value = "";
    $("#invEmail").value = ""; $("#invPhone").value = "";
    loadTenants();
  } catch (err) { toast(err.message, true); }
}

async function changeRole(uid, role) {
  try {
    await api(`/api/members/${uid}`, { method: "PUT", json: { role } });
    toast(t("role_changed"));
  } catch (err) { toast(err.message, true); loadTenants(); }
}

async function removeMember(uid) {
  if (!confirm(t("member_remove_confirm"))) return;
  try {
    await api(`/api/members/${uid}`, { method: "DELETE" });
    loadTenants();
  } catch (err) { toast(err.message, true); }
}

async function issueInvoices() {
  try {
    const r = await api("/api/platform/invoices/issue", { method: "POST" });
    toast(`🧾 ${t("invoices_issued")}: ${r.issued} — ${t("invoices_skipped")}: ${r.skipped}`);
    loadBillingPage();
  } catch (err) { toast(err.message, true); }
}

async function createCompany() {
  const name = $("#ncName").value.trim(), owner = $("#ncOwner").value.trim();
  const logoFile = $("#ncLogo").files[0];
  if (!name || !owner) return toast(t("newco_need_fields"), true);
  if (!logoFile) return toast(t("newco_need_logo"), true);
  try {
    const c = await api("/api/companies", { method: "POST", json: {
      name, plan: $("#ncPlan").value, sector: $("#ncSector").value.trim(),
      cr_no: $("#ncCr").value.trim(), vat_no: $("#ncVat").value.trim(),
      currency: $("#ncCurrency").value, contact_phone: $("#ncPhone").value.trim(),
      owner_username: owner, owner_password: $("#ncOwnerPass").value } });
    const form = new FormData();
    form.append("logo", logoFile);
    try { await api(`/api/companies/${c.id}/logo`, { method: "POST", body: form }); }
    catch { /* الشركة أُنشئت بنجاح؛ الشعار يمكن رفعه لاحقاً إن فشل */ }
    toast(`🏢 ${t("newco_done")} — ${c.name}`);
    ["ncName", "ncOwner", "ncOwnerPass", "ncCr", "ncVat", "ncSector", "ncPhone"].forEach((id) => $(`#${id}`).value = "");
    $("#ncLogo").value = "";
    $("#ncLogoName").textContent = t("newco_logo_hint");
  } catch (err) { toast(err.message, true); }
}

/* ---------- مشاريع منصة فرصة ---------- */
const FS_STATUSES = ["جديد", "مهتمون", "مستبعد", "أُنشئ عرض"];
let forsahCredsLoaded = false;

async function loadForsahCreds() {
  if (forsahCredsLoaded) return;
  const s = await api("/api/settings");
  $("#forsahEmail").value = s.forsah_email || "";
  if (s.forsah_password_set === "1") $("#forsahPassword").placeholder = "•••••• (محفوظة — اكتب لتغييرها)";
  forsahCredsLoaded = true;
}

async function saveForsahCreds() {
  const email = $("#forsahEmail").value.trim();
  const pw = $("#forsahPassword").value;
  const payload = { forsah_email: email };
  if (pw) payload.forsah_password = pw;
  await api("/api/settings", { method: "PUT", json: payload });
  $("#forsahPassword").value = "";
  $("#forsahPassword").placeholder = "•••••• (محفوظة — اكتب لتغييرها)";
  toast("💾 حُفظت بيانات دخول فرصة محلياً في قاعدة بيانات النظام");
}

async function fetchForsah() {
  $("#forsahFetchBtn").disabled = true;
  $("#fsSpinner").classList.add("on");
  try {
    const r = await api("/api/forsah/fetch", { method: "POST" });
    if (r.ok) {
      const cats = Object.entries(r.by_category || {}).filter(([, n]) => n)
        .map(([c, n]) => `${c}: ${n}`).join("، ");
      toast(`✅ فُحص ${r.scanned} مشروعاً وأُضيف ${r.added} جديداً${cats ? " — " + cats : ""}`);
      if (r.note) setTimeout(() => toast("⚠️ " + r.note, true), 2500);
    } else toast(r.error, true);
    loadForsah();
  } catch (err) {
    toast("فشل السحب: " + err.message, true);
  } finally {
    $("#forsahFetchBtn").disabled = false;
    $("#fsSpinner").classList.remove("on");
  }
}

async function loadForsah() {
  loadForsahCreds();
  const params = new URLSearchParams({
    q: $("#fsQ").value.trim(),
    category: $("#fsCategory").value,
    status: $("#fsStatus").value,
  });
  const data = await api(`/api/forsah?${params}`);
  FS_PROJECTS = data.projects;
  $("#forsahTable tbody").innerHTML = data.projects.map((p, idx) => `
    <tr>
      <td><a href="${safeUrl(p.details_url)}" target="_blank" rel="noopener" style="color:var(--primary);font-weight:600">${escH(p.title.slice(0, 70))}</a>
        ${p.matched_ref ? `<br><span class="muted" style="font-size:11px">أقرب خبرة: ${escH(p.matched_ref.slice(0, 50))}</span>` : ""}</td>
      <td><span class="tag est">${escH(p.category)}</span></td>
      <td class="num-cell">${escH(p.budget || "—")}</td>
      <td class="num-cell">${escH(p.deadline || "—")}</td>
      <td><span class="fit${p.relevance < 15 ? " low" : ""}"><i style="width:${Math.min(p.relevance * 2, 100)}%"></i></span> <span class="num-cell">${p.relevance}%</span></td>
      <td><select onchange="setFsStatus(${p.id}, this.value)" style="padding:4px 8px;font-size:12px">
        ${FS_STATUSES.map((s) => `<option ${s === p.status ? "selected" : ""}>${escH(s)}</option>`).join("")}</select></td>
      <td>
        <button class="btn sm ghost" onclick="fsToProposal(${idx})">✨ أنشئ عرضاً</button>
      </td>
    </tr>`).join("") ||
    `<tr><td colspan="7" class="muted">لا مشاريع مخزنة — احفظ بيانات الدخول ثم اضغط «سحب المشاريع من فرصة»</td></tr>`;
}

function setFsStatus(id, status) {
  api(`/api/forsah/${id}`, { method: "PUT", json: { status } }).then(() => toast("تم تحديث الحالة"));
}

let FS_PROJECTS = [];
function fsToProposal(idx) {
  const p = FS_PROJECTS[idx];
  if (!p) return;
  go("new");
  $("#npTitle").value = (p.title || "").slice(0, 90);
  $("#npEntity").value = "private";
  suggestSimilar();
  toast("حُمّل اسم المشروع — أدخل اسم العميل وارفع ملفات المشروع ثم اضغط توليد");
}

/* ---------- المستودع المعرفي ---------- */
let repoFiles = [];
const repoDrop = $("#repoDrop"), repoInput = $("#repoFileInput");
repoDrop.addEventListener("click", () => repoInput.click());
repoDrop.addEventListener("dragover", (e) => { e.preventDefault(); repoDrop.classList.add("drag"); });
repoDrop.addEventListener("dragleave", () => repoDrop.classList.remove("drag"));
repoDrop.addEventListener("drop", (e) => {
  e.preventDefault(); repoDrop.classList.remove("drag");
  for (const f of e.dataTransfer.files) repoFiles.push(f);
  renderRepoFiles();
});
repoInput.addEventListener("change", () => {
  for (const f of repoInput.files) repoFiles.push(f);
  renderRepoFiles();
});
function renderRepoFiles() {
  $("#repoFileList").innerHTML = repoFiles.map((f, i) =>
    `<span class="file-chip">${escH(f.name)}<span class="size">${fileSize(f.size)}</span><button onclick="repoFiles.splice(${i},1);renderRepoFiles()">✕</button></span>`).join("");
}

async function uploadRepo() {
  if (!repoFiles.length) return toast(t("msg_choose_files_first"), true);
  const form = new FormData();
  form.append("source_type", $("#repoSource").value);
  form.append("company", $("#repoCompany").value.trim());
  form.append("notes", $("#repoNotes").value.trim());
  form.append("as_reference", $("#repoAsRef").checked ? "1" : "");
  form.append("sector", $("#repoSector").value);
  for (const f of repoFiles) form.append("files", f);
  $("#repoUploadBtn").disabled = true;
  $("#repoSpinner").classList.add("on");
  try {
    const results = await api("/api/repo/upload", { method: "POST", body: form });
    const total = results.reduce((s, r) => s + r.items_count, 0);
    const refs = results.filter((r) => r.reference);
    const failed = results.filter((r) => r.note || r.reference_note);
    toast(`${t("msg_upload_stored")} ${results.length} ${t("msg_upload_files_word")} ${total} ${t("msg_upload_items_word")}` +
          (refs.length ? ` ${t("msg_upload_refs_word")} ${refs.length} ${t("msg_upload_refs_word2")}` : ""));
    failed.slice(0, 3).forEach((r, i) => setTimeout(() =>
      toast(`⚠️ ${r.filename.slice(0, 35)}: ${r.note || r.reference_note}`, true), 2500 + i * 4000));
    repoFiles = []; renderRepoFiles();
    loadRepo();
  } catch (err) {
    toast(t("msg_upload_failed") + " " + err.message, true);
  } finally {
    $("#repoUploadBtn").disabled = false;
    $("#repoSpinner").classList.remove("on");
  }
}

async function loadRepo() {
  const data = await api("/api/repo");
  $("#repoTable tbody").innerHTML = data.files.map((f) => `
    <tr>
      <td>${escH(f.filename)}</td>
      <td><span class="tag ${f.source_type.includes("منافس") ? "est" : "gov"}">${escH(f.source_type)}</span></td>
      <td>${t(SECTOR_KEY[f.sector || ""]) || t("sector_general")}</td>
      <td>${escH(f.company || "—")}</td>
      <td class="num-cell">${f.items_count}</td>
      <td class="num-cell muted">${f.uploaded_at.slice(0, 10)}</td>
      <td style="white-space:nowrap">
        <button class="btn sm" onclick="makeReference(${f.id})" title="${t("ref_btn_title")}">${t("ref_btn")}</button>
        <button class="btn sm danger" onclick="removeRepoFile(${f.id})">${t("delete_btn")}</button>
      </td>
    </tr>`).join("") ||
    `<tr><td colspan="7" class="muted">${t("repo_empty")}</td></tr>`;
}

async function makeReference(id) {
  try {
    const ref = await api(`/api/repo/${id}/make-reference`, { method: "POST" });
    toast(`${t("msg_ref_created")} ${ref.ref_no} (${ref.boq_lines} ${t("similar_lines")}) — ${t("msg_ref_built_on")}`);
  } catch (err) {
    toast(err.message, true);
  }
}

async function removeRepoFile(id) {
  if (!confirm(t("confirm_delete_repofile"))) return;
  await api(`/api/repo/${id}`, { method: "DELETE" });
  loadRepo();
}

let marketTimer;
$("#marketSector").addEventListener("change", () => $("#marketSearch").dispatchEvent(new Event("input")));
$("#marketSearch").addEventListener("input", () => {
  clearTimeout(marketTimer);
  marketTimer = setTimeout(async () => {
    const q = $("#marketSearch").value.trim();
    const sector = $("#marketSector").value;
    if (q.length < 3) { $("#marketResult").innerHTML = ""; return; }
    const r = await api(`/api/market/search?q=${encodeURIComponent(q)}&sector=${sector}`);
    const b = r.benchmark;
    let html = "";
    if (b.count) {
      html += `<div class="row mb" style="gap:20px">
        <span>${t("msg_market_count")} (${b.count} ${t("msg_market_notes")}):</span>
        <span>${t("msg_market_min")} <b>${fmt(b.min)}</b></span>
        <span>${t("msg_market_avg")} <b style="color:var(--accent)">${fmt(b.avg)}</b></span>
        <span>${t("msg_market_max")} <b>${fmt(b.max)}</b></span></div>`;
    }
    if (r.azoom.length) {
      html += `<p class="muted mb">${t("msg_azoom_prices_match")} ${r.azoom.slice(0, 3).map((a) => `${escH(a.name.slice(0, 30))} = <b>${fmt(a.unit_price)}</b>`).join(" • ")}</p>`;
    }
    html += r.market.length ? `<div class="t-wrap"><table>
      <thead><tr><th>${t("th_item")}</th><th>${t("th_unit")}</th><th>${t("th_price")}</th><th>${t("th_source")}</th></tr></thead>
      <tbody>${r.market.slice(0, 12).map((m) => `<tr><td>${escH(m.name.slice(0, 60))}</td><td>${escH(m.unit || "—")}</td>
        <td class="num-cell"><b>${fmt(m.unit_price)}</b></td>
        <td class="muted">${escH(m.source_company || m.source_type || m.filename || "")}</td></tr>`).join("")}</tbody>
      </table></div>` : `<p class="muted">${t("msg_no_market_notes")}</p>`;
    $("#marketResult").innerHTML = html;
  }, 400);
});

/* ---------- تحليل فرصة الفوز ---------- */
async function runOpportunity() {
  const title = $("#npTitle").value.trim();
  if (!title) return toast(t("msg_enter_project_first"), true);
  const form = new FormData();
  form.append("title", title);
  form.append("client", $("#npClient").value.trim());
  for (const f of pendingFiles) form.append("files", f);
  $("#oppBtn").disabled = true;
  $("#oppResult").innerHTML = `<div class="spinner on"><div class="dot"></div>${t("opp_analyzing")}</div>`;
  try {
    const a = await api("/api/opportunity", { method: "POST", body: form });
    const colors = { go: "var(--ok)", caution: "var(--warn)", nogo: "#a33" };
    $("#oppResult").innerHTML = `
      <div class="panel mt" style="border-inline-start:5px solid ${colors[a.verdict_class]}">
        <div class="row" style="justify-content:space-between">
          <h3 style="margin:0">${t("opp_score_title")} ${a.score}%</h3>
          <b style="color:${colors[a.verdict_class]}">${escH(a.verdict)}</b>
        </div>
        <div class="mt">${a.factors.map((f) => `
          <div class="fin-row"><span>${escH(f.name)} <span class="muted">(${t("opp_weight_label")} ${f.weight}%)</span><br>
            <span class="muted" style="font-size:12px">${escH(f.detail)}</span></span>
            <b class="num-cell" style="color:${f.score >= 65 ? "var(--ok)" : f.score >= 40 ? "var(--warn)" : "#a33"}">${f.score}%</b></div>`).join("")}
        </div>
        ${a.qualification_warnings.length ? `<div class="mt"><b>${t("opp_warnings_title")}</b>
          ${a.qualification_warnings.map((w) => `<p class="muted" style="margin-top:6px">• ${w}</p>`).join("")}</div>` : ""}
      </div>`;
  } catch (err) {
    $("#oppResult").innerHTML = "";
    toast(t("msg_analysis_failed") + " " + err.message, true);
  } finally {
    $("#oppBtn").disabled = false;
  }
}

/* ---------- وثائق الشركة ---------- */
const DOC_STATUS = {
  expired: ["doc_status_expired", "lost"],
  expiring: ["doc_status_expiring", "est"],
  valid: ["doc_status_valid", "src"],
  missing: ["doc_status_missing", "draft"],
};

async function loadDocs() {
  const docs = await api("/api/docs");
  $("#docsTable tbody").innerHTML = docs.map((d) => {
    const [labelKey, cls] = DOC_STATUS[d.status] || DOC_STATUS.missing;
    const days = d.status === "expiring" ? ` (${d.days_left} ${t("docs_alert_days")})` : "";
    return `<tr>
      <td><b>${escH(d.name)}</b></td><td class="num-cell">${escH(d.number || "—")}</td><td>${escH(d.issuer || "—")}</td>
      <td class="num-cell">${escH(d.expiry_date || "—")}</td>
      <td><span class="tag ${cls}">${t(labelKey)}${days}</span></td>
      <td>
        <button class="btn sm ghost" onclick='fillDocForm(${JSON.stringify(d).replace(/'/g, "&#39;")})'>${t("edit_btn")}</button>
        <button class="btn sm danger" onclick="removeDoc(${d.id})">${t("delete_btn")}</button>
      </td></tr>`;
  }).join("");
}

function fillDocForm(d) {
  $("#docId").value = d.id; $("#docName").value = d.name;
  $("#docNumber").value = d.number || ""; $("#docIssuer").value = d.issuer || "";
  $("#docIssue").value = d.issue_date || ""; $("#docExpiry").value = d.expiry_date || "";
  $("#docNotes").value = d.notes || "";
  window.scrollTo({ top: 0, behavior: "smooth" });
}
function clearDocForm() {
  ["docId", "docName", "docNumber", "docIssuer", "docIssue", "docExpiry", "docNotes"]
    .forEach((id) => $("#" + id).value = "");
}

async function saveDoc() {
  const doc = {
    id: $("#docId").value ? Number($("#docId").value) : undefined,
    name: $("#docName").value.trim(),
    number: $("#docNumber").value.trim(),
    issuer: $("#docIssuer").value.trim(),
    issue_date: $("#docIssue").value,
    expiry_date: $("#docExpiry").value,
    notes: $("#docNotes").value.trim(),
  };
  if (!doc.name) return toast(t("msg_doc_name_required"), true);
  await api("/api/docs", { method: "POST", json: doc });
  toast(t("msg_doc_saved"));
  clearDocForm();
  loadDocs();
}

async function removeDoc(id) {
  if (!confirm(t("confirm_delete_doc"))) return;
  await api(`/api/docs/${id}`, { method: "DELETE" });
  loadDocs();
}

/* ---------- التحليلات ---------- */
async function loadAnalytics() {
  const a = await api("/api/analytics");
  const t4 = a.totals;
  $("#anCards").innerHTML = `
    <div class="card gold"><div class="num">${t4.win_rate !== null ? t4.win_rate + "%" : "—"}</div><div class="lbl">${t("an_win_rate")}</div></div>
    <div class="card"><div class="num">${fmt(t4.won_value)}</div><div class="lbl">${t("an_won_value")}</div></div>
    <div class="card"><div class="num">${fmt(t4.pipeline_value)}</div><div class="lbl">${t("an_pipeline_value")}</div></div>
    <div class="card"><div class="num">${t4.by_status.won} / ${t4.by_status.won + t4.by_status.lost}</div><div class="lbl">${t("an_won_decided")}</div></div>`;

  const m = a.margins;
  $("#anMargins").innerHTML = `
    <h3>${t("margin_calib_title")}</h3>
    <div class="row" style="gap:26px">
      <div>${t("avg_won_margin_pre")} <b style="color:var(--ok)">${t("avg_won_margin_word")}</b> ${t("avg_margin_post")}: <b>${m.avg_won_margin !== null ? m.avg_won_margin + "%" : "—"}</b></div>
      <div>${t("avg_won_margin_pre")} <b style="color:#a33">${t("avg_lost_margin_word")}</b> ${t("avg_margin_post")}: <b>${m.avg_lost_margin !== null ? m.avg_lost_margin + "%" : "—"}</b></div>
    </div>
    <p class="muted mt" style="line-height:1.9">💡 ${m.hint}</p>`;

  const ENTITY_KEY = { government: "entity_gov", private: "entity_private", pif: "entity_pif", airports: "entity_airports" };
  $("#anEntityTable tbody").innerHTML = Object.entries(a.by_entity).map(([k, e]) => `
    <tr><td><b>${t(ENTITY_KEY[k])}</b></td><td>${e.total}</td><td>${e.won}</td>
    <td>${e.win_rate !== null ? e.win_rate + "%" : "—"}</td>
    <td class="num-cell">${fmt(e.won_value)}</td></tr>`).join("");

  $("#anClientTable tbody").innerHTML = a.by_client.map((c) => `
    <tr><td>${escH(c.client)}</td><td>${c.total}</td><td>${c.won}</td><td>${c.lost}</td>
    <td>${c.win_rate !== null ? c.win_rate + "%" : "—"}</td>
    <td class="num-cell">${fmt(c.won_value)}</td></tr>`).join("") ||
    `<tr><td colspan="6" class="muted">${t("no_data")}</td></tr>`;
}

/* ---------- الإعدادات ---------- */
// الأسرار لا تصل الواجهة أبداً: يعود علم `<key>_set` فقط، والحقل يبقى فارغاً بلا قيمة
const SECRET_KEYS = ["forsah_password", "smtp_pass", "whatsapp_token"];

async function loadSettings() {
  loadCompanyProfile();
  const s = await api("/api/settings");
  $$("[data-key]").forEach((el) => {
    const key = el.dataset.key;
    if (SECRET_KEYS.includes(key)) {
      el.value = "";
      el.placeholder = s[key + "_set"] === "1" ? "•••••• (محفوظ — اكتب لتغييره)" : "";
    } else {
      el.value = s[key] ?? "";
    }
  });
  // إعدادات الشركة للأدمن فقط — لا يرى غيره النموذج (الخادم يرفض كتابته أصلاً)
  $$("[data-key]").forEach((el) => {
    const panel = el.closest(".panel");
    if (panel) panel.hidden = !ME.is_admin;
  });
  const err = $("#notifLastError");
  if (err) {
    err.hidden = !(ME.is_admin && s.notify_last_error);
    err.textContent = s.notify_last_error ? `⚠ ${t("notify_last_error")}: ${s.notify_last_error}` : "";
  }
}

async function saveSettings() {
  const values = {};
  $$("[data-key]").forEach((el) => {
    // سر لم يُكتب = إبقاء المحفوظ (لا نرسل فراغاً فوق السر الفعلي)
    if (SECRET_KEYS.includes(el.dataset.key) && !el.value) return;
    values[el.dataset.key] = el.value;
  });
  try {
    await api("/api/settings", { method: "PUT", json: values });
    toast(t("msg_settings_saved"));
    loadSettings();
  } catch (err) { toast(err.message, true); }
}

/* ---------- تنفيذ المشاريع: الإنتاجية اليومية ومقاولو الباطن ---------- */
let EXEC = { projects: [], executors: [], editing: null };
const escH = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
// رابط آمن لسمة href: يسمح بـ http/https/mailto فقط (يمنع javascript: وغيرها)،
// ويُهرَّب كنص. المصادر الخارجية (أخبار/منصات حكومية) قد تحمل روابط خبيثة.
const safeUrl = (u) => {
  const s = String(u ?? "").trim();
  return /^(https?:|mailto:)/i.test(s) ? escH(s) : "#";
};

async function loadExecution() {
  await Promise.all([loadExecProjects(), loadExecExecutors()]);
  $("#execProfitTabBtn").hidden = !ME.is_admin;
  execTab("reports");
  loadExecRequestsBadge();
}

function execTab(which) {
  $$("[data-exec-tab]").forEach((b) => b.classList.toggle("active", b.dataset.execTab === which));
  const panes = { reports: "execTabReports", summary: "execTabSummary", projects: "execTabProjects",
                  subs: "execTabSubs", requests: "execTabRequests", profit: "execTabProfit" };
  Object.entries(panes).forEach(([k, id]) => { $("#" + id).hidden = k !== which; });
  if (which === "reports") loadExecReports();
  if (which === "summary") loadExecSummary();
  if (which === "projects") renderExecProjects();
  if (which === "subs") loadExecSubs();
  if (which === "requests") loadExecRequests();
  if (which === "profit") initExecProfit();
}

async function loadExecProjects() {
  EXEC.projects = await api("/api/execution/projects");
  const opts = EXEC.projects.filter((p) => p.status !== "مكتمل")
    .map((p) => `<option value="${p.id}">${escH(p.name)}</option>`).join("");
  $("#execRepProject").innerHTML = opts || `<option value="">${t("exec_no_projects")}</option>`;
  $("#execSummaryProject").innerHTML = `<option value="0">${t("exec_all_projects")}</option>` +
    EXEC.projects.map((p) => `<option value="${p.id}">${escH(p.name)}</option>`).join("");
  if (ME.role !== "engineer") {
    try {
      const props = await api("/api/proposals");
      $("#execPjProposal").innerHTML = '<option value="">—</option>' +
        props.map((p) => `<option value="${p.id}">${escH(p.ref_no)} — ${escH(p.title)}</option>`).join("");
    } catch {}
  }
}

async function loadExecExecutors() {
  EXEC.executors = await api("/api/execution/executors");
}

function execExecutorSelect(sel) {
  const cur = sel || "company:0";
  return `<select onchange="">` + EXEC.executors.map((e) => {
    const v = `${e.type}:${e.id}`;
    return `<option value="${v}" ${v === cur ? "selected" : ""}>${escH(e.label)}</option>`;
  }).join("") + "</select>";
}

/* --- نموذج التقرير --- */
function openExecReportForm(report) {
  EXEC.editing = report ? report.id : null;
  $("#execReportForm").hidden = false;
  $("#execReportFormTitle").textContent = report
    ? `${t("exec_report_edit_title")} — ${report.report_date}` : t("exec_report_form_title");
  $("#execRepSaveBtn").textContent = report && ME.role !== "owner" && !ME.is_platform_admin
    ? t("exec_request_edit_btn") : t("exec_save_report_btn");
  $("#execRepDate").value = report ? report.report_date : new Date().toISOString().slice(0, 10);
  $("#execRepNotes").value = report ? (report.notes || "") : "";
  if (report) $("#execRepProject").value = report.project_id;
  $("#execRepLines").innerHTML = "";
  (report ? report.lines : [null]).forEach((l) => addExecLine(l));
  loadExecBoqList();
  $("#execReportForm").scrollIntoView({ behavior: "smooth" });
}

function closeExecReportForm() { $("#execReportForm").hidden = true; EXEC.editing = null; }

function addExecLine(l) {
  const tr = document.createElement("tr");
  const sel = l ? `${l.executor_type}:${l.subcontractor_id || 0}` : "company:0";
  tr.innerHTML = `
    <td><input type="text" class="ex-item" list="execBoqList" value="${escH(l?.item)}" placeholder="${t("exec_line_item_ph")}"></td>
    <td style="width:90px"><input type="text" class="ex-unit" value="${escH(l?.unit)}"></td>
    <td style="width:110px"><input type="number" class="ex-qty" step="0.01" value="${l?.qty ?? ""}"></td>
    <td class="ex-exec">${execExecutorSelect(sel)}</td>
    <td><input type="text" class="ex-notes" value="${escH(l?.notes)}"></td>
    <td><button class="btn sm ghost" onclick="this.closest('tr').remove()">🗑</button></td>`;
  $("#execRepLines").appendChild(tr);
}

async function loadExecBoqList() {
  const pid = Number($("#execRepProject").value || 0);
  if (!pid) { $("#execBoqList").innerHTML = ""; return; }
  try {
    const items = await api(`/api/execution/projects/${pid}/boq`);
    $("#execBoqList").innerHTML = items.map((i) =>
      `<option value="${escH(i.name)}">${escH(i.unit)}</option>`).join("");
  } catch { $("#execBoqList").innerHTML = ""; }
}

function collectExecLines() {
  return [...$("#execRepLines").children].map((tr) => {
    const [type, id] = tr.querySelector(".ex-exec select").value.split(":");
    return {
      item: tr.querySelector(".ex-item").value.trim(),
      unit: tr.querySelector(".ex-unit").value.trim(),
      qty: Number(tr.querySelector(".ex-qty").value || 0),
      executor_type: type,
      subcontractor_id: Number(id || 0),
      notes: tr.querySelector(".ex-notes").value.trim(),
    };
  }).filter((l) => l.item);
}

async function saveExecReport() {
  const body = {
    project_id: Number($("#execRepProject").value || 0),
    report_date: $("#execRepDate").value,
    notes: $("#execRepNotes").value.trim(),
    lines: collectExecLines(),
  };
  if (!body.project_id) return toast(t("exec_msg_pick_project"), true);
  if (!body.lines.length) return toast(t("exec_msg_no_lines"), true);
  try {
    let res;
    if (EXEC.editing) {
      res = await api(`/api/execution/reports/${EXEC.editing}`, { method: "PUT", json: body });
    } else {
      res = await api("/api/execution/reports", { method: "POST", json: body });
    }
    if (res.pending) toast(t("exec_msg_edit_requested"));
    else toast(EXEC.editing ? t("exec_msg_updated") : t("exec_msg_report_locked"));
    closeExecReportForm();
    loadExecReports();
  } catch (e) { toast(e.message, true); }
}

/* --- قائمة التقارير --- */
async function loadExecReports() {
  const rows = await api("/api/execution/reports");
  EXEC.reports = rows;
  $("#execReportsTable").innerHTML = rows.map((r) => `
    <tr>
      <td>${r.report_date}</td>
      <td>${escH(r.project_name)}</td>
      <td>${escH(r.engineer_name)}</td>
      <td>${r.lines.length}</td>
      <td>${r.pending_edit
        ? `<span class="tag" style="background:#f6e3c5">${t("exec_status_pending")}</span>`
        : `<span class="tag admin">🔒 ${t("exec_status_locked")}</span>`}</td>
      <td style="white-space:nowrap">
        <button class="btn sm ghost" onclick="viewExecReport(${r.id})">👁</button>
        <button class="btn sm ghost" onclick="editExecReport(${r.id})" title="${t("exec_edit_btn_hint")}">✏️</button>
        ${ME.role === "owner" || ME.is_platform_admin
          ? `<button class="btn sm ghost" onclick="deleteExecReport(${r.id})">🗑</button>` : ""}
      </td>
    </tr>`).join("") || `<tr><td colspan="6" class="muted">${t("exec_no_reports")}</td></tr>`;
  $("#execReportDetail").hidden = true;
}

function viewExecReport(id) {
  const r = EXEC.reports.find((x) => x.id === id);
  if (!r) return;
  const d = $("#execReportDetail");
  d.hidden = false;
  d.innerHTML = `
    <h3>${escH(r.project_name)} — ${r.report_date} <span class="muted">(${escH(r.engineer_name)})</span></h3>
    ${r.notes ? `<p class="muted">${escH(r.notes)}</p>` : ""}
    <div class="table-wrap"><table>
      <thead><tr><th>${t("exec_line_item")}</th><th>${t("exec_line_unit")}</th>
        <th>${t("exec_line_qty")}</th><th>${t("exec_line_executor")}</th><th>${t("exec_line_notes")}</th></tr></thead>
      <tbody>${r.lines.map((l) => `<tr>
        <td>${escH(l.item)}</td><td>${escH(l.unit)}</td><td>${l.qty}</td>
        <td>${escH(l.executor_name)}</td><td>${escH(l.notes)}</td></tr>`).join("")}</tbody>
    </table></div>`;
  d.scrollIntoView({ behavior: "smooth" });
}

function editExecReport(id) {
  const r = EXEC.reports.find((x) => x.id === id);
  if (!r) return;
  if (r.pending_edit && ME.role !== "owner" && !ME.is_platform_admin)
    return toast(t("exec_msg_already_pending"), true);
  openExecReportForm(r);
}

async function deleteExecReport(id) {
  if (!confirm(t("exec_confirm_delete_report"))) return;
  await api(`/api/execution/reports/${id}`, { method: "DELETE" });
  toast(t("msg_deleted"));
  loadExecReports();
}

/* --- كم اشتغل كل منفّذ --- */
async function loadExecSummary() {
  const pid = Number($("#execSummaryProject").value || 0);
  const rows = await api(`/api/execution/productivity${pid ? `?project_id=${pid}` : ""}`);
  $("#execSummaryTable").innerHTML = rows.map((r) => `
    <tr>
      <td>${r.executor_type === "company" ? "🏗" : "🤝"} ${escH(r.executor)}</td>
      <td>${r.reports}</td>
      <td>${r.lines}</td>
      <td>${r.by_unit.map((u) => `<span class="tag" style="margin-inline-end:6px">${u.qty} ${escH(u.unit)}</span>`).join("")}</td>
    </tr>`).join("") || `<tr><td colspan="4" class="muted">${t("exec_no_data")}</td></tr>`;
}

/* --- مشاريع التنفيذ --- */
function renderExecProjects() {
  $("#execProjectFormPanel").hidden = ME.role === "engineer" || ME.role === "viewer";
  $("#execProjectsTable").innerHTML = EXEC.projects.map((p) => `
    <tr>
      <td>${escH(p.name)}</td><td>${escH(p.client)}</td><td>${p.reports_count}</td>
      <td>${ME.role === "engineer" || ME.role === "viewer" ? escH(p.status)
        : `<button class="btn sm ghost" onclick="toggleExecProject(${p.id})">${escH(p.status)} ⇄</button>`}</td>
    </tr>`).join("") || `<tr><td colspan="4" class="muted">${t("exec_no_projects")}</td></tr>`;
}

async function saveExecProject() {
  const name = $("#execPjName").value.trim();
  if (!name) return toast(t("exec_msg_project_name"), true);
  await api("/api/execution/projects", { method: "POST", json: {
    name, client: $("#execPjClient").value.trim(),
    proposal_id: Number($("#execPjProposal").value || 0) || null,
  } });
  $("#execPjName").value = ""; $("#execPjClient").value = "";
  toast(t("msg_saved"));
  await loadExecProjects();
  renderExecProjects();
}

async function toggleExecProject(id) {
  const p = EXEC.projects.find((x) => x.id === id);
  if (!p) return;
  await api("/api/execution/projects", { method: "POST", json: {
    ...p, status: p.status === "نشط" ? "مكتمل" : "نشط" } });
  await loadExecProjects();
  renderExecProjects();
}

/* --- مقاولو الباطن --- */
async function loadExecSubs() {
  $("#execSubFormPanel").hidden = !ME.is_admin;
  const subs = await api("/api/execution/subcontractors");
  $("#execSubsTable").innerHTML = subs.map((s) => `
    <tr>
      <td>${escH(s.name)}</td><td>${escH(s.trade)}</td><td>${escH(s.phone)}</td>
      <td>${s.active ? "✅" : "⏸"}</td>
      <td style="white-space:nowrap">${ME.is_admin ? `
        <button class="btn sm ghost" onclick="toggleExecSub(${s.id})">${s.active ? "⏸" : "▶️"}</button>
        <button class="btn sm ghost" onclick="deleteExecSub(${s.id})">🗑</button>` : ""}</td>
    </tr>`).join("") || `<tr><td colspan="5" class="muted">${t("exec_no_subs")}</td></tr>`;
  EXEC.subs = subs;
}

async function saveExecSub() {
  const name = $("#execScName").value.trim();
  if (!name) return toast(t("exec_msg_sub_name"), true);
  try {
    await api("/api/execution/subcontractors", { method: "POST", json: {
      name, trade: $("#execScTrade").value.trim(), phone: $("#execScPhone").value.trim() } });
    $("#execScName").value = ""; $("#execScTrade").value = ""; $("#execScPhone").value = "";
    toast(t("msg_saved"));
    await loadExecExecutors();
    loadExecSubs();
  } catch (e) { toast(e.message, true); }
}

async function toggleExecSub(id) {
  const s = EXEC.subs.find((x) => x.id === id);
  if (!s) return;
  await api("/api/execution/subcontractors", { method: "POST", json: { ...s, active: s.active ? 0 : 1 } });
  await loadExecExecutors();
  loadExecSubs();
}

async function deleteExecSub(id) {
  if (!confirm(t("exec_confirm_delete_sub"))) return;
  await api(`/api/execution/subcontractors/${id}`, { method: "DELETE" });
  await loadExecExecutors();
  loadExecSubs();
}

/* --- طلبات التعديل --- */
async function loadExecRequests() {
  const reqs = await api("/api/execution/edit-requests");
  const isOwner = ME.role === "owner" || ME.is_platform_admin;
  $("#execRequestsList").innerHTML = reqs.map((q) => {
    const newLines = (q.payload.lines || []);
    const statusTag = q.status === "pending"
      ? `<span class="tag" style="background:#f6e3c5">${t("exec_req_pending")}</span>`
      : q.status === "approved"
        ? `<span class="tag admin">${t("exec_req_approved")}</span>`
        : `<span class="tag" style="background:#f3d3d0">${t("exec_req_rejected")}</span>`;
    return `
    <div class="panel" style="margin-top:10px">
      <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">
        <b>${escH(q.project_name)} — ${q.report_date}</b>
        <span class="muted">${t("exec_req_by")} ${escH(q.requested_by_name)}</span>
        ${statusTag}
        <div style="flex:1"></div>
        ${isOwner && q.status === "pending" ? `
          <button class="btn sm" onclick="decideExecRequest(${q.id}, 'approve')">✅ ${t("exec_req_approve")}</button>
          <button class="btn sm ghost" onclick="decideExecRequest(${q.id}, 'reject')">❌ ${t("exec_req_reject")}</button>` : ""}
      </div>
      ${q.reason ? `<p class="muted">${t("exec_req_reason")}: ${escH(q.reason)}</p>` : ""}
      <div class="table-wrap" style="margin-top:8px"><table>
        <thead><tr><th>${t("exec_line_item")}</th><th>${t("exec_line_unit")}</th>
          <th>${t("exec_line_qty")}</th><th>${t("exec_line_executor")}</th></tr></thead>
        <tbody>${newLines.map((l) => `<tr><td>${escH(l.item || l.name)}</td><td>${escH(l.unit)}</td>
          <td>${l.qty}</td><td>${escH(l.executor_name || "")}</td></tr>`).join("")}</tbody>
      </table></div>
      ${q.decision_note ? `<p class="muted">${t("exec_req_decision_note")}: ${escH(q.decision_note)}</p>` : ""}
    </div>`;
  }).join("") || `<p class="muted">${t("exec_no_requests")}</p>`;
}

async function loadExecRequestsBadge() {
  if (ME.role !== "owner" && !ME.is_platform_admin) return;
  try {
    const reqs = await api("/api/execution/edit-requests");
    const n = reqs.filter((q) => q.status === "pending").length;
    $("#execReqBadge").textContent = n ? `(${n})` : "";
  } catch {}
}

async function decideExecRequest(id, action) {
  const note = action === "reject" ? (prompt(t("exec_req_note_prompt")) || "") : "";
  await api(`/api/execution/edit-requests/${id}/decision`, { method: "POST", json: { action, note } });
  toast(action === "approve" ? t("exec_msg_approved") : t("exec_msg_rejected"));
  loadExecRequests();
  loadExecRequestsBadge();
}

/* --- التكلفة والربحية (مالك/أدمن فقط — الخادم يفرضها أيضاً) --- */
function initExecProfit() {
  const sel = $("#execProfitProject");
  sel.innerHTML = EXEC.projects.map((p) => `<option value="${p.id}">${escH(p.name)}</option>`).join("")
    || `<option value="">${t("exec_no_projects")}</option>`;
  $("#execAgExecutor").innerHTML = EXEC.executors.map((e) =>
    `<option value="${e.type}:${e.id}">${escH(e.label)}</option>`).join("");
  loadExecProfit();
}

async function loadExecProfit() {
  const pid = Number($("#execProfitProject").value || 0);
  if (!pid) {
    $("#execAgreementsTable").innerHTML = ""; $("#execProfitTable").innerHTML = "";
    $("#execProfitCards").innerHTML = ""; return;
  }
  try {
    const items = await api(`/api/execution/projects/${pid}/boq`);
    $("#execBoqList").innerHTML = items.map((i) =>
      `<option value="${escH(i.name)}">${escH(i.unit)}</option>`).join("");
  } catch {}
  const ags = await api(`/api/execution/agreements?project_id=${pid}`);
  $("#execAgreementsTable").innerHTML = ags.map((a) => `
    <tr>
      <td>${escH(a.item)}</td><td>${escH(a.executor_name)}</td><td>${escH(a.unit)}</td>
      <td class="num-cell">${fmt(a.unit_rate)}</td>
      <td><button class="btn sm ghost" onclick="deleteExecAgreement(${a.id})">🗑</button></td>
    </tr>`).join("") || `<tr><td colspan="5" class="muted">${t("exec_ag_empty")}</td></tr>`;

  const pr = await api(`/api/execution/profitability?project_id=${pid}`);
  const tt = pr.totals;
  $("#execProfitCards").innerHTML = `
    <div class="card"><div class="num">${fmt(tt.revenue)}</div><div class="lbl">${t("exec_pr_revenue")}</div></div>
    <div class="card"><div class="num">${fmt(tt.cost)}</div><div class="lbl">${t("exec_pr_cost")}</div></div>
    <div class="card"><div class="num" style="color:${tt.profit >= 0 ? "inherit" : "#c0392b"}">${fmt(tt.profit)}</div><div class="lbl">${t("exec_pr_profit")}</div></div>
    <div class="card"><div class="num">${tt.margin_pct != null ? tt.margin_pct + "%" : "—"}</div><div class="lbl">${t("exec_pr_margin")}</div></div>
    ${tt.missing_rates ? `<div class="card"><div class="num" style="color:#c0392b">${tt.missing_rates}</div><div class="lbl">${t("exec_pr_missing")}</div></div>` : ""}`;
  $("#execProfitTable").innerHTML = pr.rows.map((r) => `
    <tr ${r.over_qty ? 'style="background:#fdf3ec"' : ""}>
      <td>${escH(r.item)}</td><td>${escH(r.executor)}</td>
      <td class="num-cell">${r.executed_qty} / ${r.contract_qty ?? "—"} ${escH(r.unit)}
        ${r.over_qty ? ` <span class="tag" style="background:#f3d3d0">${t("exec_pr_over")}</span>` : ""}</td>
      <td class="num-cell">${r.client_price != null ? fmt(r.client_price) : "—"}</td>
      <td class="num-cell">${r.rate != null ? fmt(r.rate) : `<span class="tag" style="background:#f6e3c5">${t("exec_pr_no_rate")}</span>`}</td>
      <td class="num-cell">${r.revenue != null ? fmt(r.revenue) : "—"}</td>
      <td class="num-cell">${r.cost != null ? fmt(r.cost) : "—"}</td>
      <td class="num-cell" style="color:${(r.profit ?? 0) >= 0 ? "inherit" : "#c0392b"}">${r.profit != null ? fmt(r.profit) : "—"}</td>
      <td class="num-cell">${r.margin_pct != null ? r.margin_pct + "%" : "—"}</td>
    </tr>`).join("") || `<tr><td colspan="9" class="muted">${t("exec_no_data")}</td></tr>`;
  if (!pr.project.linked_proposal)
    $("#execProfitTable").innerHTML += `<tr><td colspan="9" class="muted">${t("exec_pr_link_hint")}</td></tr>`;
}

async function saveExecAgreement() {
  const item = $("#execAgItem").value.trim();
  const rate = $("#execAgRate").value;
  if (!item || rate === "") return toast(t("exec_ag_required"), true);
  const [type, id] = $("#execAgExecutor").value.split(":");
  await api("/api/execution/agreements", { method: "POST", json: {
    project_id: Number($("#execProfitProject").value || 0),
    subcontractor_id: type === "subcontractor" ? Number(id) : 0,
    item, unit: $("#execAgUnit").value.trim(), unit_rate: Number(rate),
  } });
  $("#execAgItem").value = ""; $("#execAgUnit").value = ""; $("#execAgRate").value = "";
  toast(t("msg_saved"));
  loadExecProfit();
}

async function deleteExecAgreement(id) {
  await api(`/api/execution/agreements/${id}`, { method: "DELETE" });
  loadExecProfit();
}

async function testNotifyChannels() {
  try {
    const r = await api("/api/notify/test", { method: "POST", json: {} });
    toast(`${t("notify_test_email")}: ${r.email} — ${t("notify_test_wa")}: ${r.whatsapp}`,
          r.email.startsWith("فشل") || r.whatsapp.startsWith("فشل"));
  } catch (e) { toast(e.message, true); }
}

/* ---------- الإشعارات ---------- */
async function loadNotifs() {
  try {
    const n = await api("/api/notifications");
    const b = $("#notifBadge");
    b.hidden = !n.unread;
    b.textContent = n.unread > 99 ? "99+" : n.unread;
    $("#notifList").innerHTML = n.items.map((i) => `
      <button style="display:block;width:100%;text-align:start;border:0;background:${i.is_read ? "transparent" : "var(--accent-soft)"};padding:8px;border-radius:8px;cursor:pointer;margin-bottom:4px"
              onclick="openNotif(${i.id}, '${escH(i.ref)}')">
        <b style="font-size:12.5px">${escH(i.title)}</b><br>
        <span class="muted" style="font-size:11.5px">${escH(i.body)}</span><br>
        <span class="muted" style="font-size:10.5px">${(i.created_at || "").slice(0, 16).replace("T", " ")}</span>
      </button>`).join("") || `<p class="muted" style="padding:8px">${t("notif_empty")}</p>`;
  } catch {}
}

function toggleNotifMenu() {
  const m = $("#notifMenu");
  m.hidden = !m.hidden;
  if (!m.hidden) loadNotifs();
}
document.addEventListener("click", (e) => {
  if (!e.target.closest("#notifWrap")) $("#notifMenu").hidden = true;
});

async function openNotif(id, ref) {
  await api("/api/notifications/read", { method: "POST", json: { id } });
  $("#notifMenu").hidden = true;
  loadNotifs();
  if ((ref || "").startsWith("edit_request:")) { go("execution"); setTimeout(() => execTab("requests"), 300); }
  else if ((ref || "").startsWith("report:")) { go("execution"); }
}

async function markAllNotifs() {
  await api("/api/notifications/read", { method: "POST", json: {} });
  loadNotifs();
}

/* ---------- محرك الذكاء: تحديث الموديل تلقائياً من منصة Claude ---------- */
async function loadAiModelPanel() {
  if (!ME.is_platform_admin) return;
  try {
    const m = await api("/api/platform/model");
    $("#aimCards").innerHTML = `
      <div class="card"><div class="num" style="font-size:15px;direction:ltr">${escH(m.active)}</div><div class="lbl">${t("aim_active")}</div></div>
      <div class="card"><div class="num">${m.api_key_present ? "✅" : "⛔"}</div><div class="lbl">${t("aim_key")}</div></div>
      <div class="card"><div class="num">${m.auto_update ? "🟢" : "⏸"}</div><div class="lbl">${t("aim_auto_state")}</div></div>
      <div class="card"><div class="num" style="font-size:13px">${(m.checked_at || "—").slice(0, 16).replace("T", " ")}</div><div class="lbl">${t("aim_checked")}</div></div>`;
    $("#aimAuto").value = m.auto_update ? "1" : "0";
    $("#aimTier").value = m.tier || "sonnet";
    $("#aimPin").value = m.pinned || "";
    $("#aimLog").innerHTML = m.log.length
      ? `<b>${t("aim_log_title")}:</b><br>` + m.log.map((l) =>
          `↗ <span dir="ltr">${escH(l.from)} ← ${escH(l.to)}</span> — ${escH((l.at || "").slice(0, 16).replace("T", " "))}`).join("<br>")
      : t("aim_log_empty");
  } catch {}
}

async function saveAiModelCfg() {
  try {
    await api("/api/platform/model", { method: "PUT", json: {
      auto_update: $("#aimAuto").value === "1",
      tier: $("#aimTier").value,
      pinned: $("#aimPin").value.trim(),
    } });
    toast(t("msg_saved"));
    loadAiModelPanel();
  } catch (e) { toast(e.message, true); }
}

async function refreshAiModel() {
  try {
    const r = await api("/api/platform/model/refresh", { method: "POST", json: {} });
    toast(r.switched ? `${t("aim_switched")}: ${r.model}` : (r.detail || t("aim_no_change")), !r.ok);
    loadAiModelPanel();
  } catch (e) { toast(e.message, true); }
}

/* ---------- وكيل الجودة والمراجعة ---------- */
async function runQualityAgent() {
  if (!currentProposal) return;
  try {
    const r = await api(`/api/proposals/${currentProposal.id}/quality`);
    renderQuality(r);
  } catch (e) { toast(e.message, true); }
}

function renderQuality(r) {
  $("#qaPanel").hidden = false;
  const col = r.score >= 85 ? "var(--accent)" : r.score >= 70 ? "#b7791f" : "#c0392b";
  $("#qaCards").innerHTML = `
    <div class="card"><div class="num" style="color:${col}">${r.score}</div><div class="lbl">${t("qa_score")}</div></div>
    <div class="card"><div class="num">${r.ready ? "✅" : "⛔"}</div><div class="lbl">${t("qa_ready")}</div></div>
    <div class="card"><div class="num">${r.bank_sections}/${r.total_sections}</div><div class="lbl">${t("qa_voice")}</div></div>
    <div class="card"><div class="num">${r.errors}</div><div class="lbl">${t("qa_errors")}</div></div>
    <div class="card"><div class="num">${r.warnings}</div><div class="lbl">${t("qa_warnings")}</div></div>`;
  $("#qaIssues").innerHTML = r.issues.length
    ? r.issues.map((i) => `<div class="alert ${i.level === "error" ? "danger" : ""}" style="margin-top:6px">
        ${i.level === "error" ? "⛔" : "⚠️"} ${i.section ? `<b>${escH(i.section)}</b> — ` : ""}${escH(i.text)}
        ${i.fixable ? ` <span class="tag est">${t("qa_fixable")}</span>` : ""}</div>`).join("")
    : `<div class="alert info">✅ ${t("qa_clean")}</div>`;
  $("#qaFixBtn").hidden = !r.issues.some((i) => i.fixable);
  $("#qaPanel").scrollIntoView({ behavior: "smooth" });
}

async function runQualityFix() {
  if (!currentProposal) return;
  try {
    const r = await api(`/api/proposals/${currentProposal.id}/quality/fix`, { method: "POST", json: {} });
    const n = r.fixes.removed_phrases.length;
    toast(n ? `${t("qa_fixed_msg")} (${n})` : t("qa_nothing_msg"));
    const p = await api(`/api/proposals/${currentProposal.id}`);
    viewProposal(p);
    renderQuality(r.report);
  } catch (e) { toast(e.message, true); }
}

/* ---------- الوكيلان: تحليل ثم اعتماد ---------- */
let AGENT_SESSION = null;

function agentForm() {
  const form = new FormData();
  form.append("title", $("#npTitle").value.trim());
  form.append("client", $("#npClient").value.trim());
  form.append("entity_type", $("#npEntity").value);
  for (const f of pendingFiles) form.append("files", f);
  return form;
}

async function runAgentsAnalyze() {
  const title = $("#npTitle").value.trim(), client = $("#npClient").value.trim();
  if (!title || !client) return toast(t("msg_enter_project_client"), true);
  $("#agentsBtn").disabled = true;
  $("#genSpinner").classList.add("on");
  try {
    const a = await api("/api/agents/analyze", { method: "POST", body: agentForm() });
    AGENT_SESSION = a.session_id;
    renderAgents(a);
  } catch (e) { toast(e.message, true); }
  finally { $("#agentsBtn").disabled = false; $("#genSpinner").classList.remove("on"); }
}

function renderAgents(a) {
  $("#agentsPanel").hidden = false;
  const sim = a.similar.length
    ? a.similar.map((m) => `<li>${escH(m.title)} <span class="muted">(${m.ref_no} — ${Math.round((m.score || 0) * 100)}%)</span></li>`).join("")
    : `<li class="muted">${t("agent_no_similar")}</li>`;
  const bankList = a.tech.from_bank.length
    ? a.tech.from_bank.map((x) => `<span class="tag est" style="margin:2px">${escH(x)}</span>`).join("")
    : `<span class="muted">${t("agent_no_bank")}</span>`;
  $("#agentTechBody").innerHTML = `
    <p>📁 ${t("agent_kind")}: <b>${escH(a.project_kind)}</b></p>
    <p>🔎 ${t("agent_similar")}:</p><ul style="margin:4px 18px">${sim}</ul>
    ${a.tech.build_mode === "master_clone"
      ? `<p style="color:var(--accent)">📋 <b>${t("agent_master_mode")}</b>: ${escH(a.tech.master_ref)}</p>` : ""}
    <p>🏦 ${t("agent_bank_cover")}: <b>${a.tech.from_bank_count}/${a.tech.sections_total}</b>
      ${a.tech.style_score != null ? ` — ${t("agent_style_score")}: <b>${a.tech.style_score}</b>` : ""}</p>
    <div>${bankList}</div>`;
  const srcRows = a.fin.by_source.map((x) => `<li>${escH(x.source)}: <b>${x.count}</b></li>`).join("");
  $("#agentFinBody").innerHTML = `
    <p>📋 ${t("agent_boq_items")}: <b>${a.fin.total}</b> — ${t("agent_confident")}: <b>${a.fin.confident_pct}%</b></p>
    <ul style="margin:4px 18px">${srcRows}</ul>
    ${a.financial_preview.grand_total ? `<p>💵 ${t("agent_grand_preview")}: <b>${fmt(a.financial_preview.grand_total)}</b> ${t("sar")}</p>` : ""}
    ${a.fin.unpriced.length ? `<p style="color:#c0392b">⚠️ ${t("agent_unpriced")}: ${a.fin.unpriced.map(escH).join("، ")}</p>` : ""}`;
  const icon = { blocker: "⛔", warn: "⚠️", info: "ℹ️", ok: "✅" };
  $("#agentRecs").innerHTML = a.recommendations.map((r) => `
    <div class="alert ${r.level === "blocker" ? "danger" : r.level === "warn" ? "warning" : "info"}" style="margin-top:6px">
      ${icon[r.level] || ""} ${escH(r.text)}</div>`).join("");
  $("#agentsGenerateBtn").disabled = !a.can_generate;
  $("#agentsGenerateBtn").textContent = a.can_generate ? t("agents_generate_btn") : t("agents_blocked_btn");
  $("#agentsPanel").scrollIntoView({ behavior: "smooth" });
}

async function runAgentsGenerate() {
  if (!AGENT_SESSION) return;
  $("#agentsGenerateBtn").disabled = true;
  $("#genSpinner").classList.add("on");
  try {
    const proposal = await api("/api/agents/generate", { method: "POST", json: { session_id: AGENT_SESSION } });
    pendingFiles = []; renderFileList();
    $("#npTitle").value = ""; $("#npClient").value = "";
    $("#agentsPanel").hidden = true; AGENT_SESSION = null;
    toast(`${t("msg_proposal_created")} ${proposal.ref_no} ${t("msg_proposal_created_suffix")}`);
    viewProposal(proposal);
  } catch (e) { toast(e.message, true); }
  finally { $("#agentsGenerateBtn").disabled = false; $("#genSpinner").classList.remove("on"); }
}

/* ---------- معالج تهيئة المستأجر ---------- */
async function openOnboarding() {
  $("#onboardModal").style.display = "flex";
  await refreshOnboarding();
}
function closeOnboarding() { $("#onboardModal").style.display = "none"; }

async function refreshOnboarding() {
  try {
    const o = await api("/api/onboarding");
    $("#onbMeters").innerHTML = `
      <div class="card"><div class="num">${o.tech_readiness}%</div><div class="lbl">${t("onb_meter_tech")}</div></div>
      <div class="card"><div class="num">${o.fin_readiness}%</div><div class="lbl">${t("onb_meter_fin")}</div></div>
      <div class="card"><div class="num">${o.style_docs}/${o.style_docs_target}</div><div class="lbl">${t("onb_meter_docs")}</div></div>
      <div class="card"><div class="num">${o.price_items}</div><div class="lbl">${t("onb_meter_prices")}</div></div>`;
    $("#onbLogoState").innerHTML = o.logo
      ? `<span class="tag admin">✅ ${t("onb_logo_ok")}</span>`
      : `<span class="tag" style="background:#f3d3d0">⛔ ${t("onb_logo_missing")}</span>`;
    if (o.brand_color) $("#onbBrandColor").value = o.brand_color;
  } catch (e) { toast(e.message, true); }
}

async function onbUploadLogo() {
  const f = $("#onbLogoInput").files[0];
  if (!f) return;
  const form = new FormData();
  form.append("logo", f);
  try {
    await api(`/api/companies/${ME.company_id}/logo`, { method: "POST", body: form });
    toast(t("logo_uploaded"));
    ME.logo_url = `/api/companies/${ME.company_id}/logo?v=${Date.now()}`;
    applyBrand();
    refreshOnboarding();
  } catch (e) { toast(e.message, true); }
  $("#onbLogoInput").value = "";
}

async function onbSaveColor(v) {
  try { await api("/api/settings", { method: "PUT", json: { brand_color: v } }); toast(t("msg_saved")); } catch (e) { toast(e.message, true); }
}

async function onbUploadTech() {
  const files = [...$("#onbTechInput").files];
  if (!files.length) return;
  const form = new FormData();
  files.forEach((f) => form.append("files", f));
  $("#onbTechResult").textContent = t("onb_uploading");
  try {
    const r = await api("/api/onboarding/technical-upload", { method: "POST", body: form });
    $("#onbTechResult").innerHTML = r.results.map((x) => x.ok
      ? `✅ ${escH(x.filename)} — ${x.sections ?? "؟"} ${t("onb_sections")} / ${x.paragraphs ?? "؟"} ${t("onb_paragraphs")}`
      : `❌ ${escH(x.filename)} — ${escH(x.error || "")}`).join("<br>");
    refreshOnboarding();
  } catch (e) { $("#onbTechResult").textContent = ""; toast(e.message, true); }
  $("#onbTechInput").value = "";
}

async function onbUploadFin() {
  const files = [...$("#onbFinInput").files];
  if (!files.length) return;
  const form = new FormData();
  form.append("source_type", "عرض الشركة السابق");
  form.append("as_reference", "1");
  files.forEach((f) => form.append("files", f));
  $("#onbFinResult").textContent = t("onb_uploading");
  try {
    const r = await api("/api/repo/upload", { method: "POST", body: form });
    $("#onbFinResult").innerHTML = r.map((x) => `✅ ${escH(x.filename || "")} — ${x.items_count ?? 0} ${t("onb_price_items")}`).join("<br>");
    refreshOnboarding();
  } catch (e) { $("#onbFinResult").textContent = ""; toast(e.message, true); }
  $("#onbFinInput").value = "";
}

async function finishOnboarding() {
  try {
    await api("/api/onboarding/complete", { method: "POST", json: {} });
    toast(t("onb_done_msg"));
    closeOnboarding();
  } catch (e) { toast(e.message, true); }
}

async function maybeAutoOnboarding() {
  if (!ME.is_admin || ME.role === "engineer") return;
  try {
    const o = await api("/api/onboarding");
    if (!o.done && !sessionStorage.getItem("onb_prompted")) {
      sessionStorage.setItem("onb_prompted", "1");
      openOnboarding();
    }
  } catch {}
}

/* ---------- بدء التشغيل ---------- */
loadMe().then(() => {
  if (ME.role === "engineer") go("execution");
  else loadDashboard();
  loadNotifs();
  setInterval(loadNotifs, 60000);
  maybeAutoOnboarding();
});
