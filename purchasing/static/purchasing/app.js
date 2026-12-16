(function () {
  "use strict";
  const $ = (s, r) => (r || document).querySelector(s);
  const FA = "۰۱۲۳۴۵۶۷۸۹";
  const fa = (v) => String(v ?? "").replace(/\d/g, (d) => FA[d]);
  const money = (n) => (n === null || n === undefined || n === "" ? "—" : fa(Number(n).toLocaleString("en-US")).replace(/,/g, "٬"));
  const latin = (s) => String(s || "").replace(/[۰-۹]/g, (d) => FA.indexOf(d)).replace(/[٠-٩]/g, (d) => "٠١٢٣٤٥٦٧٨٩".indexOf(d));

  // ---- PWA
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});

  // ---- alerts: ask the server every 30 s; new items show a card, a tone and a system notification
  const badge = $("#badge");
  let last = Number(sessionStorage.getItem("scu-last") || 0);
  async function poll() {
    if (!badge) return;
    try {
      const r = await fetch(`/notifications/poll/?after=${last}`, { credentials: "same-origin" });
      if (!r.ok) return;
      const d = await r.json();
      for (const b of [badge, $("#badge2")]) { if (b) { b.hidden = !d.unread; b.textContent = fa(d.unread); } }
      if (d.items.length) {
        d.items.forEach(show);
        last = d.items[d.items.length - 1].id;
        try { sessionStorage.setItem("scu-last", String(last)); } catch (e) { /* private mode */ }
        beep();
      }
    } catch (e) { /* offline: try next round */ }
  }
  function show(n) {
    const box = $("#toasts");
    const el = document.createElement("div");
    el.className = "toast";
    el.setAttribute("role", "status");
    const a = document.createElement("a");
    a.href = `/notifications/${n.id}/`;
    a.textContent = fa(n.text);
    const x = document.createElement("button");
    x.setAttribute("aria-label", "بستن");
    x.textContent = "×";
    x.onclick = () => el.remove();
    el.append(a, x);
    box.prepend(el);
    while (box.children.length > 3) box.lastChild.remove();
    setTimeout(() => el.remove(), 60000);
    if ("Notification" in window && Notification.permission === "granted") {
      navigator.serviceWorker?.getRegistration().then((reg) => {
        const opt = { body: fa(n.text), tag: `scu-${n.id}`, data: { url: `/notifications/${n.id}/` }, dir: "rtl", lang: "fa", icon: "/static/purchasing/icons/icon-192.png" };
        if (reg) reg.showNotification("واحد تأمین و خرید", opt); else new Notification("واحد تأمین و خرید", opt);
      });
    }
  }
  function beep() {
    try {
      const C = window.AudioContext || window.webkitAudioContext; const c = new C();
      const o = c.createOscillator(), g = c.createGain(); o.frequency.value = 880;
      g.gain.setValueAtTime(0.15, c.currentTime); g.gain.exponentialRampToValueAtTime(0.001, c.currentTime + 0.5);
      o.connect(g).connect(c.destination); o.start(); o.stop(c.currentTime + 0.5);
    } catch (e) { /* no sound */ }
  }
  if (badge) {
    if (!sessionStorage.getItem("scu-last")) {  // first page of the session: show only what is still unread, once
      last = 0;
    }
    poll();
    setInterval(poll, 30000);
    document.addEventListener("visibilitychange", () => document.visibilityState === "visible" && poll());
  }
  const en = $("#enable-notify");
  if (en) en.onclick = async () => {
    const msg = $("#notify-msg");
    if (!("Notification" in window)) { msg.textContent = "این مرورگر اعلان سیستم ندارد؛ اعلان داخل برنامه کار می‌کند."; return; }
    const p = await Notification.requestPermission();
    msg.textContent = p === "granted" ? "اعلان این دستگاه فعال شد؛ وقتی برنامه باز است، با هر کار جدید اعلان می‌آید."
      : "اجازه داده نشد؛ از تنظیمات مرورگر، اعلان این سایت را باز کنید.";
  };

  // ---- inquiry form: payment period and freight fields appear only when needed
  const pay = $("#pay-type");
  if (pay) {
    const sync = () => {
      $("#pay-days").hidden = pay.value !== "daily";
      $("#pay-months").hidden = pay.value !== "monthly";
      const fr = document.querySelector("input[name=has_freight]:checked");
      $("#freight").hidden = !fr || fr.value !== "yes";
    };
    pay.addEventListener("change", sync);
    document.querySelectorAll("input[name=has_freight]").forEach((r) => r.addEventListener("change", sync));
    sync();
  }
  // money inputs: show the amount with separators under the box
  document.querySelectorAll("input.money").forEach((inp) => {
    const hint = document.createElement("span");
    hint.className = "muted small";
    inp.after(hint);
    const up = () => { const v = latin(inp.value).replace(/[^\d]/g, ""); hint.textContent = v ? `${money(v)} ریال` : ""; };
    inp.addEventListener("input", up); up();
  });

  // ---- new request: typing a known item code fills name, unit and buyer and shows its last purchase and inquiry
  const code = $("#code");
  if (code) {
    let t;
    const look = async () => {
      const v = latin(code.value).trim();
      const box = $("#item-hist");
      if (!v) { box.hidden = true; return; }
      const r = await fetch(`/items/lookup/?code=${encodeURIComponent(v)}`);
      const d = await r.json();
      if (!d.code) { box.hidden = false; box.textContent = "کالای جدید است؛ نام و واحد را وارد کنید."; return; }
      if (!$("#name").value) $("#name").value = d.name;
      if (!$("#unit").value) $("#unit").value = d.unit;
      if (d.assignee && !$("#assignee").value) $("#assignee").value = String(d.assignee);
      const p = d.last_purchase, q = d.last_inquiry;
      box.hidden = false;
      box.innerHTML = "";
      const line = (label, s) => { const div = document.createElement("div"); const b = document.createElement("b"); b.textContent = label + ": "; div.append(b, s); box.append(div); };
      line("آخرین خرید", p ? `${fa(p.date)} — ${p.supplier} — ${money(p.unit_price)} ریال${p.quantity ? " — " + fa(p.quantity) : ""}` : "ثبت نشده");
      line("آخرین استعلام", q ? `${fa(q.date)} — ${q.supplier} — ${money(q.unit_price)} ریال — ${fa(q.payment)}` : "ثبت نشده");
    };
    code.addEventListener("input", () => { clearTimeout(t); t = setTimeout(look, 400); });
    if (code.value) look();
  }
})();

// ---- photo picker: camera or gallery/files, previews, remove, shrink on the phone before upload ----
(function () {
  const MAX = 1600;
  const canMove = (() => { try { return !!new DataTransfer(); } catch (e) { return false; } })();
  async function shrink(file) {
    if (!/^image\/(jpeg|png|webp)$/.test(file.type) || file.size < 400 * 1024) return file;
    try {
      const bmp = await createImageBitmap(file, { imageOrientation: "from-image" });
      const k = Math.min(1, MAX / Math.max(bmp.width, bmp.height));
      const c = document.createElement("canvas");
      c.width = Math.round(bmp.width * k); c.height = Math.round(bmp.height * k);
      c.getContext("2d").drawImage(bmp, 0, 0, c.width, c.height);
      const blob = await new Promise((res) => c.toBlob(res, "image/jpeg", 0.85));
      return blob && blob.size < file.size ? new File([blob], file.name.replace(/\.\w+$/, "") + ".jpg", { type: "image/jpeg" }) : file;
    } catch (e) { return file; }
  }
  document.querySelectorAll("[data-photo-pick]").forEach((box) => {
    const cam = box.querySelector("[data-camera]"), gal = box.querySelector("[data-gallery]");
    const prev = box.querySelector("[data-previews]"), count = box.querySelector("[data-count]");
    const form = box.closest("form"), submitRow = form && form.querySelector("[data-photo-submit]");
    let files = [];
    function sync() {
      if (canMove) {
        const dt = new DataTransfer(); files.forEach((f) => dt.items.add(f)); gal.files = dt.files;
        cam.value = "";
      }
      count.textContent = files.length ? `${files.length.toLocaleString("fa-IR")} عکس آماده` : "";
      if (submitRow) submitRow.hidden = !files.length;
      prev.innerHTML = "";
      files.forEach((f, i) => {
        const fig = document.createElement("figure");
        const img = document.createElement("img"); img.alt = "پیش‌نمایش"; img.src = URL.createObjectURL(f);
        img.onload = () => URL.revokeObjectURL(img.src);
        const x = document.createElement("button"); x.type = "button"; x.className = "x"; x.textContent = "×"; x.setAttribute("aria-label", "حذف این عکس");
        x.onclick = () => { files.splice(i, 1); sync(); };
        fig.append(img, x); prev.append(fig);
      });
    }
    async function add(input) {
      const picked = [...input.files];
      if (!canMove) { files = [...(cam.files || []), ...(gal.files || [])]; sync(); return; }
      count.textContent = "در حال آماده‌سازی عکس…";
      for (const f of picked) files.push(await shrink(f));
      if (files.length > 12) { files = files.slice(0, 12); alert("حداکثر ۱۲ عکس."); }
      sync();
    }
    cam.addEventListener("change", () => add(cam));
    gal.addEventListener("change", () => add(gal));
  });
})();

// ---- any item-code field: show the item's name (or why it is not found) right under it
(function () {
  const latin = (s) => String(s || "").replace(/[۰-۹]/g, (d) => "۰۱۲۳۴۵۶۷۸۹".indexOf(d)).replace(/[٠-٩]/g, (d) => "٠١٢٣٤٥٦٧٨٩".indexOf(d));
  document.querySelectorAll("input[data-item]").forEach((inp) => {
    const hint = document.createElement("span");
    hint.className = "small item-hint";
    inp.after(hint);
    let t;
    const look = async () => {
      const v = latin(inp.value).trim();
      if (!v) { hint.textContent = ""; return; }
      try {
        const d = await (await fetch(`/items/lookup/?code=${encodeURIComponent(v)}`, { credentials: "same-origin" })).json();
        hint.className = "small item-hint " + (d.code ? "green" : "red");
        hint.textContent = d.code ? `${d.name}${d.unit ? " · " + d.unit : ""}` : "این کد در برنامه نیست.";
      } catch (e) { hint.textContent = ""; }
    };
    inp.addEventListener("input", () => { clearTimeout(t); t = setTimeout(look, 350); });
    if (inp.value) look();
  });
})();
