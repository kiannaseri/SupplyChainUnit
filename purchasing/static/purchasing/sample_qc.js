// Samples page: گروه کالایی → زیرگروه → محصول (each list filtered by the one before), then the product's
// QC tests, filtered by stage (قبل از خرید / بعد از خرید) with their description and acceptance criteria.
(function () {
  const read = (id) => { const el = document.getElementById(id); try { return el ? JSON.parse(el.textContent) : null; } catch (e) { return null; } };
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const norm = (s) => String(s || "").replace(/ي/g, "ی").replace(/ك/g, "ک").replace(/\u200c/g, " ").replace(/\s+/g, " ").trim().toLowerCase();
  const cat = read("catalog-data") || { mains: [], subs: {}, products: [] };
  const byId = Object.fromEntries(cat.products.map((p) => [String(p.id), p]));
  const fill = (sel, items, first, current) => {
    sel.innerHTML = `<option value="">${first}</option>` + items.map((x) => {
      const [v, t] = Array.isArray(x) ? x : [x, x];
      return `<option value="${esc(v)}"${String(v) === String(current) ? " selected" : ""}>${esc(t)}</option>`;
    }).join("");
  };

  // ---- list filters (top of the page)
  const fMain = document.getElementById("f_main"), fSub = document.getElementById("f_sub");
  if (fMain && fSub) {
    const subsFor = (m) => m ? (cat.subs[m] || []) : [...new Set(Object.values(cat.subs).flat())];
    fill(fSub, subsFor(fMain.value), "همه", fSub.dataset.current);
    fMain.addEventListener("change", () => fill(fSub, subsFor(fMain.value), "همه", ""));
  }

  // ---- the form
  const main = document.getElementById("c_main"), sub = document.getElementById("c_sub"), prod = document.getElementById("c_prod");
  const find = document.getElementById("c_find"), info = document.getElementById("prod-info");
  const code = document.getElementById("item_code"), title = document.getElementById("title");
  const qcSel = document.getElementById("sample_qc"), stage = document.getElementById("qc_stage"), box = document.querySelector("[data-qc-sample]");
  if (!main || !prod) return;
  const groups = read("qc-data") || {};
  const preSaved = read("pre-saved") || {}, postSaved = read("post-saved") || {};
  let autoTitle = "";

  function refreshSubs(keep) {
    const list = main.value ? (cat.subs[main.value] || []) : [...new Set(Object.values(cat.subs).flat())];
    fill(sub, list, "همه‌ی زیرگروه‌ها", keep ? sub.value : "");
  }
  function refreshProducts(keep) {
    const q = norm(find.value);
    const list = cat.products.filter((p) => (!main.value || p.main === main.value) && (!sub.value || p.sub === sub.value) && (!q || norm(p.name).includes(q)));
    const cur = keep ? prod.value : "";
    fill(prod, list.map((p) => [p.id, p.name + (p.item ? "" : "  (بدون کد)")]), list.length ? `انتخاب کنید (${list.length.toLocaleString("fa-IR")} محصول)` : "محصولی پیدا نشد", cur);
  }
  function choose(p, fromCode) {
    if (!p) { info.innerHTML = ""; return; }
    if (main.value !== p.main) { main.value = p.main; refreshSubs(false); }
    if (sub.value !== p.sub) { sub.value = p.sub; }
    refreshProducts(false);
    prod.value = String(p.id);
    info.innerHTML = `<span class="chip">${esc(p.code)}</span> ${esc(p.main)} · ${esc(p.sub)}${p.family ? ` · خانواده: ${esc(p.family)}` : ""}`
      + (p.qc_title ? ` · <b>گروه کنترل کیفیت: ${esc(p.qc_title)}</b>` : ' · <span class="amber">برای این زیرگروه در فایل آزمونی تعریف نشده</span>');
    if (!fromCode && code) {
      code.value = p.item || "";
      code.dispatchEvent(new Event("input", { bubbles: true }));  // tests.js: kind + evaluation form
    }
    if (title && (!title.value.trim() || title.value === autoTitle)) { title.value = p.name; autoTitle = p.name; }
    if (qcSel && !qcSel.dataset.touched) { qcSel.value = p.qc || ""; draw(); }
  }

  function draw() {
    const g = groups[qcSel.value];
    if (!g) { box.innerHTML = '<div class="muted">محصول یا گروه کنترل کیفیت را انتخاب کنید تا آزمون‌هایش بیاید.</div>'; return; }
    const opt = (v, cur, t) => `<option value="${v}"${cur === v ? " selected" : ""}>${t}</option>`;
    let pre = `<section class="qc-stage" data-stage="pre"><h3 class="stage-title"><span class="chip s-new">قبل از خرید</span> ${g.pre.length.toLocaleString("fa-IR")} بررسی</h3>
      <div class="qc-table pre-table"><div class="qc-row qc-head"><span>عنوان</span><span>شرح و معیار پذیرش</span><span>وضعیت</span><span>توضیحات</span></div>`;
    g.pre.forEach((c, i) => {
      const v = preSaved[c.title] || {};
      pre += `<div class="qc-row"><span class="qc-title"><b>${esc(c.title)}</b>${c.type ? ` <span class="chip">${esc(c.type)}</span>` : ""}</span>
        <span class="qc-desc small">${esc(c.desc)}</span>
        <label><span class="qc-lbl">وضعیت</span><select name="p_s_${i}" class="pre-status s-${v.status || ""}" aria-label="${esc(c.title)}: وضعیت">${opt("", v.status || "", "—")}${opt("ok", v.status, "تأیید شد")}${opt("partial", v.status, "ناقص")}${opt("na", v.status, "نامربوط")}</select></label>
        <label><span class="qc-lbl">توضیحات</span><input name="p_n_${i}" value="${esc(v.note)}" aria-label="${esc(c.title)}: توضیحات"></label></div>`;
    });
    pre += "</div></section>";
    let post = `<section class="qc-stage" data-stage="post"><h3 class="stage-title"><span class="chip s-approved">آزمون کنترل کیفیت (بعد از خرید)</span> ${g.post.length.toLocaleString("fa-IR")} آزمون</h3>
      <div class="muted small" style="margin-bottom:6px">اگر روی نمونه آزمایش هم انجام شده، نتیجه را اینجا بنویسید. همین آزمون‌ها بعد از ورود بار در «ورود بار و کنترل کیفی» تکرار می‌شوند.</div>
      <div class="qc-table"><div class="qc-row qc-head" role="row"><span>عنوان آزمون</span><span>شرح و معیار پذیرش</span><span>نتیجه</span><span>واحد</span><span>حد مجاز</span><span>وضعیت</span><span>توضیحات</span></div>`;
    g.post.forEach((t, i) => {
      const r = postSaved[t.title] || {}, st = r.status || "";
      post += `<div class="qc-row" data-i="${i}"><span class="qc-title"><b>${esc(t.title)}</b>${t.type ? ` <span class="chip">${esc(t.type)}</span>` : ""}</span>
        <span class="qc-desc small">${esc(t.desc)}</span>
        <label><span class="qc-lbl">نتیجه</span><input name="qv_${i}" value="${esc(r.value)}" aria-label="${esc(t.title)}: نتیجه"></label>
        <span class="qc-unit small">${esc(t.unit)}</span>
        <label><span class="qc-lbl">حد مجاز</span><input name="ql_${i}" value="${esc(r.limit)}" aria-label="${esc(t.title)}: حد مجاز"></label>
        <label><span class="qc-lbl">وضعیت</span><select name="qs_${i}" class="qc-status s-${st}" aria-label="${esc(t.title)}: وضعیت">${opt("", st, "—")}${opt("pass", st, "قبول")}${opt("fail", st, "مردود")}${opt("conditional", st, "مشروط")}</select></label>
        <label><span class="qc-lbl">توضیحات</span><input name="qn_${i}" value="${esc(r.note)}" aria-label="${esc(t.title)}: توضیحات"></label></div>`;
    });
    post += "</div></section>";
    box.innerHTML = pre + post;
    applyStage();
  }
  function applyStage() {
    box.querySelectorAll(".qc-stage").forEach((s) => { s.hidden = !(stage.value === "all" || stage.value === s.dataset.stage); });
  }
  box.addEventListener("change", (e) => {
    if (e.target.matches(".pre-status, .qc-status")) e.target.className = e.target.className.replace(/\bs-\S*/g, "") + " s-" + e.target.value;
  });

  main.addEventListener("change", () => { refreshSubs(false); refreshProducts(false); info.innerHTML = ""; });
  sub.addEventListener("change", () => { refreshProducts(false); info.innerHTML = ""; });
  find.addEventListener("input", () => {
    refreshProducts(true);
    if (prod.options.length === 2) { choose(byId[prod.options[1].value]); }  // one match: pick it
  });
  prod.addEventListener("change", () => choose(byId[prod.value]));
  qcSel.addEventListener("change", () => { qcSel.dataset.touched = "1"; draw(); });
  stage.addEventListener("change", applyStage);
  if (code) code.addEventListener("input", (e) => {
    if (!e.isTrusted) return;  // our own update
    const p = cat.products.find((x) => x.item && x.item === code.value.trim());
    if (p) choose(p, true);
  });

  fill(main, cat.mains, "همه‌ی گروه‌ها", "");
  refreshSubs(false);
  refreshProducts(false);
  const start = window.CUR_PRODUCT && byId[String(window.CUR_PRODUCT)];
  if (start) { const keepTitle = title && title.value; choose(start, true); if (keepTitle) title.value = keepTitle; }
  if (Object.keys(preSaved).length || Object.keys(postSaved).length) {
    stage.value = Object.keys(postSaved).length && !Object.keys(preSaved).length ? "post" : Object.keys(postSaved).length ? "all" : "pre";
  }
  draw();
})();
