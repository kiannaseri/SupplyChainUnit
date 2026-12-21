// Inbound stage 4: the chosen QC group's post-arrival tests as a table (cards on phones),
// with a pass/fail suggestion when the limit is a number bound.
(function () {
  const root = document.querySelector("[data-qc]");
  if (!root) return;
  const read = (id) => { const el = document.getElementById(id); try { return el ? JSON.parse(el.textContent) : null; } catch (e) { return null; } };
  const groups = read("qc-data") || {};
  const saved = read("qc-results") || {};
  const select = document.getElementById("qc_group");
  const locked = root.dataset.locked === "1";
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const latin = (s) => String(s || "").replace(/[۰-۹]/g, (d) => "۰۱۲۳۴۵۶۷۸۹".indexOf(d)).replace(/[٠-٩]/g, (d) => "٠١٢٣٤٥٦٧٨٩".indexOf(d)).replace("٫", ".");
  const num = (s) => { const m = latin(s).match(/[-+]?\d+(?:[.,/]\d+)?/); return m ? parseFloat(m[0].replace(/[,/]/, ".")) : null; };

  function evaluate(value, limit) {  // same rules as the server (qc.evaluate)
    const v = num(value), lim = latin(limit).trim();
    if (v === null || !lim) return "";
    const r = lim.match(/^\s*([-+]?\d+(?:\.\d+)?)\s*(?:-|تا|–)\s*([-+]?\d+(?:\.\d+)?)\s*$/);
    if (r) { const [a, b] = [parseFloat(r[1]), parseFloat(r[2])].sort((x, y) => x - y); return v >= a && v <= b ? "pass" : "fail"; }
    const n = num(lim);
    if (n === null) return "";
    if (/حداکثر|کمتر|max|≤|<=|<|زیر/i.test(lim)) return v <= n ? "pass" : "fail";
    if (/حداقل|بیشتر|min|≥|>=|>|بالای/i.test(lim)) return v >= n ? "pass" : "fail";
    return "";
  }

  function draw() {
    const g = groups[select.value];
    if (!g) { root.innerHTML = '<div class="muted">گروه کالایی را انتخاب کنید تا آزمون‌های بعد از ورود بارِ آن بیاید.</div>'; return; }
    const dis = locked ? " disabled" : "";
    let html = `<div class="qc-table" role="table" aria-label="آزمون‌های ${esc(g.title)}">
      <div class="qc-row qc-head" role="row"><span>عنوان آزمون</span><span>شرح و معیار پذیرش</span><span>نتیجه</span><span>واحد</span><span>حد مجاز</span><span>وضعیت</span><span>توضیحات</span></div>`;
    g.post.forEach((t, i) => {
      const r = saved[t.title] || {};
      const st = r.status || "";
      html += `<div class="qc-row" role="row" data-i="${i}">
        <span class="qc-title"><b>${esc(t.title)}</b>${t.type ? ` <span class="chip">${esc(t.type)}</span>` : ""}</span>
        <span class="qc-desc muted small">${esc(t.desc)}</span>
        <label><span class="qc-lbl">نتیجه</span><input name="qv_${i}" value="${esc(r.value)}" aria-label="${esc(t.title)}: نتیجه"${dis}></label>
        <span class="qc-unit small">${esc(t.unit)}</span>
        <label><span class="qc-lbl">حد مجاز</span><input name="ql_${i}" value="${esc(r.limit)}" placeholder="${t.unit === "توصیفی" ? "مطابق نمونه" : "مثلاً حداکثر ۱۲"}" aria-label="${esc(t.title)}: حد مجاز"${dis}></label>
        <label><span class="qc-lbl">وضعیت</span><select name="qs_${i}" class="qc-status s-${st}" aria-label="${esc(t.title)}: وضعیت"${dis}>
          <option value="">—</option><option value="pass"${st === "pass" ? " selected" : ""}>قبول</option><option value="fail"${st === "fail" ? " selected" : ""}>مردود</option><option value="conditional"${st === "conditional" ? " selected" : ""}>مشروط</option></select></label>
        <label><span class="qc-lbl">توضیحات</span><input name="qn_${i}" value="${esc(r.note)}" aria-label="${esc(t.title)}: توضیحات"${dis}></label>
      </div>`;
    });
    root.innerHTML = html + "</div>";
    if (g.pre && g.pre.length) {
      root.insertAdjacentHTML("beforeend", `<details class="qc-pre"><summary class="small">بررسی‌های قبل از خرید این گروه (${g.pre.length.toLocaleString("fa-IR")} مورد — روی نمونه انجام می‌شود)</summary><ul class="small">${g.pre.map((c) => `<li><b>${esc(c.title)}:</b> ${esc(c.desc)}</li>`).join("")}</ul></details>`);
    }
  }

  root.addEventListener("input", (e) => {
    const row = e.target.closest(".qc-row[data-i]");
    if (!row) return;
    const i = row.dataset.i;
    const sel = row.querySelector(`[name=qs_${i}]`);
    if (sel.dataset.manual) return;
    const s = evaluate(row.querySelector(`[name=qv_${i}]`).value, row.querySelector(`[name=ql_${i}]`).value);
    if (s) { sel.value = s; sel.className = `qc-status s-${s}`; }
  });
  root.addEventListener("change", (e) => {
    if (e.target.matches(".qc-status")) { e.target.dataset.manual = "1"; e.target.className = `qc-status s-${e.target.value}`; }
  });
  // the load's final result: suggest «مردود» when any test failed, «قبول» when all filled tests passed
  const final = document.querySelector("select[name=lab_result]");
  root.addEventListener("change", () => {
    if (!final || final.dataset.manual) return;
    const sts = [...root.querySelectorAll(".qc-status")].map((s) => s.value).filter(Boolean);
    if (!sts.length) return;
    final.value = sts.includes("fail") ? "fail" : sts.includes("conditional") ? "conditional" : "pass";
  });
  if (final) final.addEventListener("change", () => { final.dataset.manual = "1"; });
  select.addEventListener("change", draw);
  draw();
})();
