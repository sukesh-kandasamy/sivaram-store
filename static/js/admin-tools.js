/* Sivaram Store admin: one-tap buttons that save without leaving the page.
 *
 *   [data-step]        order steps (templates/admin/orders/_next.html): posts, then shows "Undo"
 *   [data-stock]       stock page: plus, minus, typed number and the in-stock switch
 *   [data-prices]      today's prices: counts the changes before saving
 *   [data-shop-open]   dashboard switch: open / close online orders
 *   [data-cm-live]     parts of a page that are fetched again after a change (or when a new order arrives)
 * Errors and questions use our own box and bar, never the browser's alert() or confirm().
 */
(function () {
  "use strict";

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function icon(name) { return el("span", "material-symbols-outlined", name); }
  function token() {
    var n = document.querySelector("[name=csrfmiddlewaretoken]") || document.querySelector("[data-cm-csrf]");
    return n ? n.value || n.dataset.cmCsrf : "";
  }
  function post(url, data) {
    return fetch(url, {
      method: "POST", credentials: "same-origin",
      headers: { "X-CSRFToken": token(), Accept: "application/json" }, body: new URLSearchParams(data),
    }).then(function (r) {
      if ((r.headers.get("content-type") || "").indexOf("application/json") === 0) return r.json();
      return { ok: false, message: r.redirected || r.status === 403 ? "You are signed out. Please refresh the page and sign in again."
        : "Something went wrong. Please try again." };
    }).catch(function () { return { ok: false, message: "No connection. Please check the internet and try again." }; });
  }

  /* ---------- sidebar: stays as you left it ---------- */
  // Unfold closes the menu on every page up to 1280px wide, which includes many laptops (1920px at 150%).
  // From 1024px the menu sits beside the page and stays open until closed with the menu button.
  // Below that it covers the page, so it starts closed. Same width in static/css/admin.css.
  document.addEventListener("alpine:init", function () {
    var base = window.theme, wide = window.matchMedia("(min-width: 1024px)");
    if (!base) return;
    function kept() { return wide.matches && localStorage.getItem("sidebarOpen") !== "0"; }
    window.theme = function (name) {
      var t = base(name), was = wide.matches;
      t.sidebarOpen = kept();
      t.sidebarToggle = function () {
        this.sidebarOpen = !this.sidebarOpen;
        if (wide.matches) localStorage.setItem("sidebarOpen", this.sidebarOpen ? "1" : "0");
      };
      t.themeBindings["x-resize.window"] = function () {
        if (wide.matches === was) return;
        was = wide.matches;
        this.sidebarOpen = kept();
      };
      return t;
    };
  });

  document.addEventListener("alpine:initialized", function () {
    requestAnimationFrame(function () { // on a short screen the open page's item may be below the edge
      var list = document.getElementById("nav-sidebar-apps"), on = list && list.querySelector("a.active");
      if (!on) return;
      var gap = on.getBoundingClientRect().bottom + 12 - list.getBoundingClientRect().bottom;
      if (gap > 0) list.scrollTop += gap;
    });
  });

  /* ---------- message bar with Undo ---------- */
  var bar, barTimer;
  function say(text, opts) {
    opts = opts || {};
    if (!bar) {
      bar = el("div", "cm-snack");
      bar.setAttribute("role", "status");
      document.body.appendChild(bar);
    }
    bar.innerHTML = "";
    bar.className = "cm-snack is-on" + (opts.bad ? " is-bad" : "");
    bar.appendChild(icon(opts.bad ? "error" : "check_circle"));
    bar.appendChild(el("span", null, text));
    if (opts.undo) {
      var u = el("button", "cm-snack-undo", "Undo");
      u.type = "button";
      u.onclick = function () { u.disabled = true; opts.undo(); };
      bar.appendChild(u);
    }
    clearTimeout(barTimer);
    barTimer = setTimeout(function () { bar.classList.remove("is-on"); }, opts.undo ? 9000 : opts.bad ? 6000 : 3000);
  }

  /* ---------- question box ---------- */
  function ask(title, text, buttons) {
    return new Promise(function (resolve) {
      var d = el("dialog", "cm-ask"), row = el("div", "cm-ask-btns"), answer = null;
      d.appendChild(el("h2", null, title));
      d.appendChild(el("p", null, text));
      buttons.forEach(function (b) {
        var n = el("button", "cm-ask-btn " + (b.cls || ""));
        n.type = "button";
        if (b.icon) n.appendChild(icon(b.icon));
        n.appendChild(document.createTextNode(b.label));
        n.onclick = function () { answer = b.value; d.close(); };
        row.appendChild(n);
      });
      d.appendChild(row);
      d.addEventListener("click", function (e) { if (e.target === d) d.close(); });
      d.addEventListener("close", function () { d.remove(); resolve(answer); });
      document.body.appendChild(d);
      d.showModal();
    });
  }

  /* ---------- motion (the rest is in static/css/admin.css) ---------- */
  var still = window.matchMedia("(prefers-reduced-motion: reduce)");
  function move(node, frames, ms) {
    if (still.matches || !node || !node.animate) return Promise.resolve();
    return node.animate(frames, { duration: ms, easing: "cubic-bezier(.2,.8,.2,1)" }).finished.catch(function () {});
  }
  function pop(node) { move(node, [{ transform: "scale(1)" }, { transform: "scale(1.3)" }, { transform: "scale(1)" }], 320); }
  function rows(part) { // each order by its link, with the status it shows
    var out = {};
    part.querySelectorAll(".cm-ord, .cm-slot").forEach(function (li) {
      var a = li.querySelector(".cm-ord-main, .cm-slot-card"), pill = li.querySelector(".cm-pill");
      if (a) out[a.getAttribute("href")] = { li: li, state: pill ? pill.textContent.trim() : "" };
    });
    return out;
  }
  function foldAway(old, fresh) { // orders that are leaving this list close up first
    var now = rows(old), next = rows(fresh);
    return Promise.all(Object.keys(now).filter(function (k) { return !next[k]; }).map(function (k) {
      var li = now[k].li;
      li.style.overflow = "hidden";
      return move(li, [{ height: li.offsetHeight + "px", opacity: 1, transform: "none" },
        { opacity: 0, transform: "translateX(40px)", height: li.offsetHeight + "px", offset: .5 },
        { height: 0, minHeight: 0, paddingTop: 0, paddingBottom: 0, opacity: 0, transform: "translateX(40px)" }], 340)
        .then(function () { li.style.visibility = "hidden"; });
    }));
  }
  function swap(old, fresh) {
    var before = rows(old), had = Object.keys(before).length;
    var counts = [].map.call(old.querySelectorAll(".cm-tab-n, .cm-kpi-value"), function (x) { return x.textContent; });
    old.innerHTML = fresh.innerHTML;
    var after = rows(old);
    Object.keys(after).forEach(function (k) {
      if (had && (!before[k] || before[k].state !== after[k].state)) after[k].li.classList.add(before[k] ? "is-changed" : "is-new");
    });
    old.querySelectorAll(".cm-tab-n, .cm-kpi-value").forEach(function (x, i) { if (counts[i] !== undefined && counts[i] !== x.textContent) pop(x); });
  }

  /* ---------- fetch the changed parts again ---------- */
  function refresh() {
    var parts = document.querySelectorAll("[data-cm-live]");
    if (!parts.length) { location.reload(); return Promise.resolve(); }
    return fetch(parts[0].dataset.url || location.href, { credentials: "same-origin" })
      .then(function (r) { if (!r.ok || /\/login\//.test(r.url)) throw new Error("no page"); return r.text(); })
      .then(function (html) {
        var doc = new DOMParser().parseFromString(html, "text/html");
        var twin = function (old) { return doc.querySelector('[data-cm-live="' + old.dataset.cmLive + '"]'); };
        return Promise.all([].map.call(parts, function (old) { return twin(old) && foldAway(old, twin(old)); })).then(function () { return [doc, twin]; });
      })
      .then(function (got) {
        var doc = got[0];
        parts.forEach(function (old) {
          var fresh = got[1](old);
          if (!fresh) return;
          var picked = [].map.call(old.querySelectorAll("[name=_selected_action]:checked"), function (x) { return x.value; });
          swap(old, fresh);
          picked.forEach(function (v) {
            var x = old.querySelector('[name=_selected_action][value="' + v + '"]');
            if (x) x.checked = true;
          });
          old.querySelectorAll("[data-pick]").forEach(paintPicked);
        });
        showActiveTab();
        // the "new orders" number next to Orders in the menu
        document.querySelectorAll('#nav-sidebar a[href$="/orders/order/"]').forEach(function (a) {
          var b = doc.querySelector('#nav-sidebar a[href="' + a.getAttribute("href") + '"]');
          if (b && a.textContent !== b.textContent) { a.innerHTML = b.innerHTML; pop(a.querySelector(".sidebar-badge")); }
        });
      })
      .catch(function () { say("The page could not be updated. Please refresh it.", { bad: true }); });
  }

  function showActiveTab() { // on a phone the open tab may be off the right edge
    document.querySelectorAll(".cm-tabs, .cm-chips").forEach(function (bar) {
      var on = bar.querySelector(".is-on");
      if (on) bar.scrollLeft = on.offsetLeft - bar.offsetLeft - 16;
    });
  }

  /* ---------- order steps ---------- */
  function doStep(btn) {
    var ids = btn.dataset.ids, first = Promise.resolve("");
    if (btn.hasAttribute("data-picked")) {
      ids = [].map.call(btn.closest("form").querySelectorAll("[name=_selected_action]:checked"), function (x) { return x.value; }).join(",");
    }
    if (btn.dataset.step === "cancelled") {
      first = ask("Cancel this order?", "The items go back in stock and the customer sees the order as cancelled. This can't be undone.",
        [{ label: "Keep order", value: null }, { label: "Cancel order", value: "", cls: "is-danger", icon: "cancel" }]);
    } else if (btn.dataset.pay) {
      first = ask("How did the customer pay?", "Order #" + btn.dataset.number + " · ₹" + Number(btn.dataset.pay).toLocaleString("en-IN"),
        [{ label: "Cash", value: "cash", cls: "is-main", icon: "payments" }, { label: "UPI", value: "upi", cls: "is-main", icon: "qr_code_2" }]);
    }
    first.then(function (how) {
      if (how === null) return;
      btn.disabled = true;
      post(btn.dataset.url, { ids: ids, to: btn.dataset.step, paid_by: how }).then(function (r) { after(r, btn); });
    });
  }
  function after(r, btn) {
    if (document.querySelector("[data-cm-reload]")) { // the order page also has a form to bring up to date
      try { sessionStorage.setItem("cm-say", JSON.stringify({ r: r, at: Date.now() })); } catch (e) { /* only the message is lost */ }
      location.reload();
      return;
    }
    show(r);
    refresh().then(function () { if (btn && btn.isConnected) btn.disabled = false; });
  }
  function show(r) {
    say(r.message, { bad: !r.ok, undo: r.ok && r.undo ? function () {
      post(document.querySelector("[data-cm-undo]").dataset.cmUndo, { undo: r.undo }).then(function (x) { after(x); });
    } : null });
  }

  /* ---------- ticking several orders ---------- */
  function paintPicked(form) {
    var boxes = form.querySelectorAll("[name=_selected_action]"), n = form.querySelectorAll("[name=_selected_action]:checked").length;
    var all = form.querySelector("[data-pick-all]"), label = form.querySelector("[data-pick-n]");
    if (!all) return;
    all.checked = n > 0 && n === boxes.length;
    all.indeterminate = n > 0 && n < boxes.length;
    if (!label.dataset.text) label.dataset.text = label.textContent;
    label.textContent = n ? n + " selected" : label.dataset.text;
    form.querySelector("[data-pick-acts]").hidden = !n;
  }

  /* ---------- stock page ---------- */
  function saveStock(row, data) {
    data.product = row.dataset.stock;
    var n = (row._n = (row._n || 0) + 1);
    // one request after another, so fast taps can't overtake each other
    row._queue = (row._queue || Promise.resolve()).then(function () { return post(row.dataset.url, data); }).then(function (r) {
      if (n !== row._n) return; // only the newest answer is shown
      if ("stock" in r) {
        row.querySelector("[data-stock-n]").value = r.stock;
        row.querySelector("[data-stock-on]").checked = r.available;
        var pill = row.querySelector("[data-stock-pill]");
        pill.textContent = r.label;
        pill.className = "cm-pill cm-pill-text cm-tone-" + r.tone;
      }
      say(r.message, { bad: !r.ok });
    });
  }

  /* ---------- today's prices ---------- */
  function paintPrices() {
    var form = document.querySelector("[data-prices]"), n = 0;
    if (!form) return;
    form.querySelectorAll("[data-price]").forEach(function (x) {
      var changed = x.value.trim() === "" || Number(x.value) !== Number(x.dataset.price);
      x.closest("li").classList.toggle("is-changed", changed);
      if (changed) n++;
    });
    form.querySelector("[data-prices-n]").textContent = n ? n + (n === 1 ? " price changed" : " prices changed") : "No changes yet";
    form.querySelector("[type=submit]").disabled = !n;
    form._dirty = n > 0;
  }

  /* ---------- events ---------- */
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-step]");
    if (b) { e.preventDefault(); doStep(b); return; }
    b = e.target.closest("[data-stock-add]");
    if (b) {
      var row = b.closest("[data-stock]"), input = row.querySelector("[data-stock-n]"), by = Number(b.dataset.stockAdd);
      input.value = Math.max(0, (Number(input.value) || 0) + by); // show it at once
      move(input, [{ transform: "translateY(" + (by > 0 ? 8 : -8) + "px)", opacity: .3 }, { transform: "none", opacity: 1 }], 160);
      saveStock(row, { add: by });
    }
  });
  document.addEventListener("change", function (e) {
    var t = e.target;
    if (t.matches("[data-pick-all]")) {
      t.form.querySelectorAll("[name=_selected_action]").forEach(function (x) { x.checked = t.checked; });
      paintPicked(t.form);
    } else if (t.matches("[data-pick] [name=_selected_action]")) {
      paintPicked(t.form);
    } else if (t.matches("[data-stock-n]")) {
      saveStock(t.closest("[data-stock]"), { stock: t.value });
    } else if (t.matches("[data-stock-on]")) {
      saveStock(t.closest("[data-stock]"), { available: t.checked ? 1 : 0 });
    } else if (t.matches("[data-shop-open]")) {
      t.disabled = true;
      post(t.dataset.shopOpen, { open: t.checked ? 1 : 0 }).then(function (r) { say(r.message, { bad: !r.ok }); refresh(); });
    }
  });
  document.addEventListener("input", function (e) { if (e.target.matches("[data-price]")) paintPrices(); });
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Enter") return;
    if (e.target.matches("[data-stock-n]")) { e.preventDefault(); e.target.blur(); return; }
    if (!e.target.matches("[data-price]")) return;
    e.preventDefault(); // Enter goes to the next price, like a spreadsheet
    var all = [].slice.call(document.querySelectorAll("[data-price]")), next = all[all.indexOf(e.target) + 1];
    if (next) { next.focus(); next.select(); } else document.querySelector("[data-prices] [type=submit]").focus();
  });
  document.addEventListener("submit", function (e) { if (e.target.matches("[data-prices]")) e.target._dirty = false; });
  // Typed prices that were not saved: ask in our own box before following a link
  document.addEventListener("click", function (e) {
    var form = document.querySelector("[data-prices]"), a = e.target.closest("a[href]");
    if (!form || !form._dirty || !a || a.target === "_blank" || e.ctrlKey || e.metaKey || e.shiftKey ||
        /^(#|tel:|mailto:|javascript:)/.test(a.getAttribute("href"))) return;
    e.preventDefault();
    e.stopPropagation();
    ask("Save the new prices?", "You changed prices that are not saved yet.",
      [{ label: "Don't save", value: "leave" }, { label: "Save prices", value: "save", cls: "is-main", icon: "save" }]).then(function (how) {
      if (how === "save") form.requestSubmit();
      if (how === "leave") { form._dirty = false; location.href = a.href; }
    });
  }, true);

  // A new or cancelled order came in (static/js/admin-orders.js): bring open lists up to date
  document.addEventListener("mf-orders-changed", function () {
    if (document.querySelector("[data-cm-live][data-auto]") && !document.querySelector("dialog[open]")) refresh();
  });

  function start() {
    paintPrices();
    showActiveTab();
    try {
      var kept = JSON.parse(sessionStorage.getItem("cm-say") || "null");
      sessionStorage.removeItem("cm-say");
      if (kept && Date.now() - kept.at < 15000) show(kept.r);
    } catch (e) { /* storage is off */ }
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
