// Draws the test form of the chosen test group (profile) and picks the group from the item.
// Used by the samples page and the inbound quality-control page.
(function () {
  const root = document.querySelector("[data-tests]");
  if (!root) return;
  const read = (id) => { const el = document.getElementById(id); try { return el ? JSON.parse(el.textContent) : null; } catch (e) { return null; } };
  const profiles = read("profiles-data") || {};
  let answers = read("answers-data") || {};
  const select = document.getElementById("profile");
  const kindBox = document.getElementById("kind-box");
  const recentBox = document.getElementById("recent-box");
  const codeInput = document.getElementById("item_code");
  const nameInput = document.getElementById("title");
  const locked = root.dataset.locked === "1";
  let autoName = "";
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  function draw() {
    const p = profiles[select.value];
    if (!p) { root.innerHTML = '<div class="muted">گروه آزمون را انتخاب کنید تا آزمون‌هایش بیاید.</div>'; return; }
    let html = `<div class="tests-head"><span class="chip k-${p.kind}">${esc(p.kind_title)}</span> <b>${esc(p.title)}</b>`
      + (p.source ? `<span class="muted small"> · ${esc(p.source)}</span>` : "") + "</div>";
    p.sections.forEach((sec, si) => {
      const got = answers[sec.title] || {};
      html += `<fieldset class="box tests"><legend>${si + 1}. ${esc(sec.title)}</legend><div class="grid">`;
      sec.fields.forEach((f, fi) => {
        const id = `t_${si}_${fi}`, v = got[f.name];
        const val = v && typeof v === "object" ? v.v : (v || "");
        const dis = locked ? " disabled" : "";
        if (f.suggest && f.suggest.length === 1 && f.suggest[0] === "√") {
          html += `<label class="opt"><input type="checkbox" name="${id}" value="√"${val ? " checked" : ""}${dis}> ${esc(f.name)}</label>`;
        } else if (f.measure) {
          const std = v && typeof v === "object" ? v.std : "";
          html += `<div class="field measure"><span>${esc(f.name)}${f.unit ? ` <span class="muted small">(${esc(f.unit)})</span>` : ""}</span>`
            + `<div class="pair"><input name="${id}" value="${esc(val)}" placeholder="نتیجه" aria-label="${esc(f.name)} نتیجه" inputmode="decimal"${dis}>`
            + `<input name="s_${si}_${fi}" value="${esc(std)}" placeholder="استاندارد" aria-label="${esc(f.name)} استاندارد"${dis}></div></div>`;
        } else {
          const list = f.suggest && f.suggest.length ? `dl_${si}_${fi}` : "";
          html += `<label class="field">${esc(f.name)}<input name="${id}" value="${esc(val)}"${list ? ` list="${list}"` : ""}${dis}></label>`;
          if (list) html += `<datalist id="${list}">${f.suggest.map((x) => `<option value="${esc(x)}">`).join("")}</datalist>`;
        }
      });
      html += "</div></fieldset>";
    });
    root.innerHTML = html;
  }

  function showRecent(list, title) {
    if (!recentBox) return;
    if (!list || !list.length) { recentBox.innerHTML = '<div class="muted small">نمونه‌ی قبلی در این گروه نیست.</div>'; return; }
    recentBox.innerHTML = `<div class="muted small">آخرین نمونه‌های «${esc(title)}»</div><ul class="recent">` + list.map((x) =>
      `<li><a href="/samples/${x.id}/">${esc(x.title)}</a> <span class="muted small">${esc(x.supplier)} · ${esc(x.date)}</span> `
      + `<span class="chip d-${x.result === "conditional" ? "temporary" : (x.result || "none")}">${esc(x.result_title)}</span></li>`).join("") + "</ul>";
  }

  async function match(useProfile) {
    const qs = new URLSearchParams();
    if (codeInput && codeInput.value.trim()) qs.set("code", codeInput.value.trim());
    else if (nameInput && nameInput.value.trim()) qs.set("name", nameInput.value.trim());
    if (useProfile && select.value) qs.set("profile", select.value);
    if (![...qs.keys()].length) return;
    try {
      const r = await fetch(`/tests/match/?${qs}`, { credentials: "same-origin" });
      const d = await r.json();
      if (kindBox) {
        kindBox.innerHTML = d.item ? `<span class="chip k-${esc(d.item.kind)}">${esc(d.item.kind_title)}</span> ${esc(d.item.name)}`
          + (d.reason && !useProfile ? ` <span class="muted small">· آزمون‌ها: ${esc(d.reason)}</span>` : "")
          : (codeInput && codeInput.value.trim() ? '<span class="red small">این کد کالا پیدا نشد.</span>' : "");
      }
      if (!useProfile && d.profile && profiles[d.profile] && !root.dataset.touched) { select.value = d.profile; draw(); }
      if (!useProfile && d.qc_group && qcSel && !qcSel.dataset.touched) { qcSel.value = d.qc_group; drawPre(); }
      if (d.profile && profiles[d.profile]) showRecent(d.recent, profiles[d.profile].title);
      if (nameInput && d.item && (!nameInput.value.trim() || nameInput.value === autoName)) { nameInput.value = d.item.name; autoName = d.item.name; }
    } catch (e) { /* offline: keep the form as it is */ }
  }

  // before-purchase checks of the item's QC group (تأیید شد / ناقص / نامربوط)
  const qcSel = document.getElementById("sample_qc"), preBox = document.querySelector("[data-pre]");
  const qcGroups = read("qc-data") || {}, preSaved = read("pre-saved") || {};
  function drawPre() {
    if (!preBox) return;
    const g = qcGroups[qcSel.value];
    if (!g) { preBox.innerHTML = '<div class="muted small">گروه کالایی را انتخاب کنید.</div>'; return; }
    preBox.innerHTML = '<div class="pre-list">' + g.pre.map((c, i) => {
      const v = preSaved[c.title] || {};
      const opt = (val, t) => `<option value="${val}"${v.status === val ? " selected" : ""}>${t}</option>`;
      return `<div class="pre-row"><b>${esc(c.title)}${c.type ? ` <span class="chip">${esc(c.type)}</span>` : ""}</b><span class="muted small">${esc(c.desc)}</span>`
        + `<select name="p_s_${i}" aria-label="${esc(c.title)}: وضعیت">${opt("", "—")}${opt("ok", "تأیید شد")}${opt("partial", "ناقص")}${opt("na", "نامربوط")}</select>`
        + `<input name="p_n_${i}" value="${esc(v.note)}" placeholder="توضیحات" aria-label="${esc(c.title)}: توضیحات"></div>`;
    }).join("") + "</div>";
  }
  if (qcSel) { qcSel.addEventListener("change", () => { qcSel.dataset.touched = "1"; drawPre(); }); drawPre(); }
  select.addEventListener("change", () => { root.dataset.touched = "1"; draw(); match(true); });
  // keep typed answers when switching group back and forth
  root.addEventListener("input", () => {
    const p = profiles[select.value]; if (!p) return;
    const fd = new FormData(root.closest("form"));
    p.sections.forEach((sec, si) => sec.fields.forEach((f, fi) => {
      const v = fd.get(`t_${si}_${fi}`) || "", s = fd.get(`s_${si}_${fi}`) || "";
      answers[sec.title] = answers[sec.title] || {};
      answers[sec.title][f.name] = f.measure ? { v, std: s } : v;
    }));
  });
  let t;
  const later = () => { clearTimeout(t); t = setTimeout(() => match(false), 400); };
  if (codeInput && !locked) codeInput.addEventListener("input", later);
  if (nameInput && !locked) nameInput.addEventListener("change", () => { if (!codeInput || !codeInput.value.trim()) match(false); });
  draw();
  if (select.value) match(true);
})();
