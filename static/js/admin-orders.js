/* Sivaram Store admin: real-time order notifications.
 *
 * Loaded on every admin page (UNFOLD["SCRIPTS"] in config/settings.py). Every few seconds it asks
 * the server (OrderAdmin.live_view) for order activity: new orders and cancellations.
 *   - Bell in the top bar (templates/unfold/helpers/userlinks.html): the latest 15, with a red
 *     unread count. Opening the list marks them as read.
 *   - Pop-up card in the corner for each new one (stays until closed).
 *   - Chime + desktop notification, once "Sound & desktop alerts" is turned on in the bell list.
 *   - Count in the tab title while the tab is in the background: "(2) New order!".
 * Read / seen ids are kept in localStorage, so several open tabs stay in step.
 */
(function () {
  "use strict";
  var me = document.currentScript;
  var feed = me && new URL(me.src, location.href).searchParams.get("feed");
  if (!feed || !window.fetch || !window.localStorage) return;

  var VISIBLE_EVERY = 10000, HIDDEN_EVERY = 30000;
  var KEY_SEEN = "mf-notify-seen", KEY_READ = "mf-notify-read", KEY_CHIMED = "mf-notify-chimed", KEY_ON = "mf-orders-alerts";
  var seen = null, recent = [], latest = 0, unreadTitle = 0, baseTitle = document.title;
  var timer = null, audio = null, stopped = false, openReadBefore = 0, root, btn, panel, list, count, soundBtn;

  function num(key) { return parseInt(localStorage.getItem(key) || "0", 10) || 0; }
  function alertsOn() { return localStorage.getItem(KEY_ON) === "on"; }
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function icon(name) { return el("span", "material-symbols-outlined", name); }
  function ago(iso) {
    var s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
    if (s < 45) return "just now";
    if (s < 3600) return Math.round(s / 60) + " min ago";
    if (s < 86400) return Math.round(s / 3600) + " h ago";
    var d = Math.round(s / 86400);
    return d === 1 ? "yesterday" : d + " days ago";
  }
  function title(n) { return n.kind === "cancelled" ? "Order #" + n.number + " cancelled" : "New order #" + n.number; }

  /* ---------- sound (Web Audio, no file needed) ---------- */
  function unlockAudio() {
    try {
      audio = audio || new (window.AudioContext || window.webkitAudioContext)();
      if (audio.state === "suspended") audio.resume();
    } catch (e) { audio = null; }
  }
  function chime(kind) {
    if (!alertsOn() || !audio) return;
    if (audio.state === "suspended") audio.resume();
    var t = audio.currentTime + 0.05;
    var notes = kind === "cancelled" ? [[520, 0], [390, 0.22]] : [[880, 0], [1320, 0.16], [880, 0.6], [1320, 0.76]];
    notes.forEach(function (n) {
      var o = audio.createOscillator(), g = audio.createGain();
      o.type = "sine"; o.frequency.value = n[0];
      g.gain.setValueAtTime(0.0001, t + n[1]);
      g.gain.exponentialRampToValueAtTime(0.35, t + n[1] + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t + n[1] + 0.4);
      o.connect(g).connect(audio.destination);
      o.start(t + n[1]); o.stop(t + n[1] + 0.45);
    });
  }
  // Browsers only allow sound after the user has clicked or typed on the page.
  ["pointerdown", "keydown"].forEach(function (ev) {
    document.addEventListener(ev, function () { if (alertsOn()) unlockAudio(); }, { once: true, capture: true });
  });

  /* ---------- bell list in the top bar ---------- */
  function paintCount() {
    var read = num(KEY_READ);
    var n = recent.filter(function (x) { return x.id > read; }).length;
    count.hidden = !n;
    count.textContent = n > 9 ? "9+" : String(n);
    btn.classList.toggle("has-unread", !!n);
    btn.setAttribute("aria-label", n ? "Notifications, " + n + " unread" : "Notifications");
  }
  function paintList(highlightAbove) {
    list.innerHTML = "";
    if (!recent.length) {
      list.appendChild(el("li", "mf-notify-empty", "No orders yet. New orders will show up here."));
      return;
    }
    recent.forEach(function (n) {
      var li = el("li");
      var a = el("a", "mf-notify-item" + (n.id > highlightAbove ? " is-unread" : "") + (n.kind === "cancelled" ? " is-cancelled" : ""));
      a.href = n.url;
      var ic = el("span", "mf-notify-ic");
      ic.appendChild(icon(n.kind === "cancelled" ? "cancel" : "shopping_bag"));
      a.appendChild(ic);
      var body = el("span", "mf-notify-body");
      body.appendChild(el("span", "mf-notify-title", title(n)));
      body.appendChild(el("span", "mf-notify-text", n.customer + " · " + n.total + " · " + n.type + " " + n.when));
      body.appendChild(el("span", "mf-notify-time", ago(n.at)));
      a.appendChild(body);
      li.appendChild(a);
      list.appendChild(li);
    });
  }
  function paintSound() {
    var on = alertsOn();
    soundBtn.innerHTML = "";
    soundBtn.appendChild(icon(on ? "volume_up" : "volume_off"));
    soundBtn.appendChild(el("span", null, on ? "Sound & desktop alerts on" : "Turn on sound & desktop alerts"));
    soundBtn.appendChild(el("span", "mf-switch" + (on ? " is-on" : "")));
    soundBtn.classList.toggle("is-off", !on);
    btn.classList.toggle("is-muted", !on);
  }
  function markAllRead() {
    if (latest > num(KEY_READ)) localStorage.setItem(KEY_READ, String(latest));
    paintCount();
  }
  function openPanel() {
    openReadBefore = num(KEY_READ);
    paintList(openReadBefore); // keep the new ones highlighted while the list is open
    stack.innerHTML = ""; // the pop-ups are in the list now, and would cover it
    panel.hidden = false;
    btn.setAttribute("aria-expanded", "true");
    markAllRead();
  }
  function closePanel() {
    panel.hidden = true;
    btn.setAttribute("aria-expanded", "false");
  }

  /* ---------- pop-up cards ---------- */
  var stack = el("div", "mf-toasts");
  stack.setAttribute("role", "region");
  stack.setAttribute("aria-label", "Order alerts");
  stack.setAttribute("aria-live", "polite");

  function toast(n) {
    var card = el("div", "mf-toast" + (n.kind === "cancelled" ? " is-cancelled" : ""));
    var head = el("div", "mf-toast-head");
    head.appendChild(el("span", "mf-toast-dot"));
    head.appendChild(el("strong", null, title(n)));
    var close = el("button", "mf-toast-x");
    close.type = "button";
    close.setAttribute("aria-label", "Close");
    close.appendChild(icon("close"));
    close.onclick = function () { card.remove(); };
    head.appendChild(close);
    card.appendChild(head);
    card.appendChild(el("p", "mf-toast-who", n.customer + " · " + n.phone));
    var meta = el("p", "mf-toast-meta");
    meta.appendChild(el("b", null, n.total));
    meta.appendChild(document.createTextNode(" · " + n.items + (n.items === 1 ? " item" : " items") + " · " + n.type + " " + n.when));
    card.appendChild(meta);
    var actions = el("div", "mf-toast-actions");
    var open = el("a", "mf-btn mf-btn-primary");
    open.href = n.url;
    open.appendChild(icon("open_in_new"));
    open.appendChild(document.createTextNode("Open order"));
    actions.appendChild(open);
    if (document.querySelector("#result_list")) {
      var refresh = el("button", "mf-btn");
      refresh.type = "button";
      refresh.appendChild(icon("refresh"));
      refresh.appendChild(document.createTextNode("Refresh list"));
      refresh.onclick = function () { location.reload(); };
      actions.appendChild(refresh);
    }
    card.appendChild(actions);
    stack.prepend(card);
    while (stack.children.length > 5) stack.lastChild.remove();
  }

  /* ---------- desktop notification + tab title ---------- */
  function desktop(n) {
    if (!alertsOn() || !("Notification" in window) || Notification.permission !== "granted") return;
    try {
      var fav = document.querySelector('link[rel~="icon"]');
      var d = new Notification(title(n) + " · " + n.total, {
        body: n.customer + " · " + n.type + " " + n.when,
        icon: fav ? fav.href : undefined,
        tag: "order-event-" + n.id, // the same event shows once even with several tabs open
      });
      d.onclick = function () { window.focus(); location.href = n.url; d.close(); };
    } catch (e) { /* some browsers only allow notifications from a service worker */ }
  }
  function paintTitle() {
    document.title = unreadTitle ? "(" + unreadTitle + ") New order! | " + baseTitle : baseTitle;
  }

  /* ---------- polling ---------- */
  function schedule(ms) {
    clearTimeout(timer);
    if (!stopped) timer = setTimeout(check, ms == null ? (document.hidden ? HIDDEN_EVERY : VISIBLE_EVERY) : ms);
  }
  function check() {
    var stored = num(KEY_SEEN);
    var after = Math.max(seen || 0, stored);
    var url = feed + (seen === null && !stored ? "" : "?after=" + after);
    fetch(url, { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) {
        var json = (r.headers.get("content-type") || "").indexOf("application/json") === 0;
        if (r.status === 403 || r.redirected || !json) { stopped = true; return null; } // signed out / no access
        return r.ok ? r.json() : null;
      })
      .then(function (data) {
        if (!data) return;
        recent = data.recent || [];
        latest = data.latest || 0;
        if (seen === null) { // first answer on this page
          seen = Math.max(stored, latest);
          if (!stored) localStorage.setItem(KEY_SEEN, String(seen));
          if (!localStorage.getItem(KEY_READ)) localStorage.setItem(KEY_READ, String(latest)); // first visit: nothing unread
        }
        var fresh = (data.fresh || []).filter(function (n) { return n.id > seen; });
        fresh.forEach(function (n) { toast(n); desktop(n); });
        if (fresh.length) {
          document.dispatchEvent(new CustomEvent("mf-orders-changed")); // open lists update themselves (admin-tools.js)
          var top = fresh[fresh.length - 1].id;
          seen = top;
          if (top > num(KEY_SEEN)) localStorage.setItem(KEY_SEEN, String(top));
          if (top > num(KEY_CHIMED)) { // one chime across tabs
            localStorage.setItem(KEY_CHIMED, String(top));
            chime(fresh.some(function (n) { return n.kind === "new"; }) ? "new" : "cancelled");
          }
          if (document.hidden) {
            unreadTitle += fresh.filter(function (n) { return n.kind === "new"; }).length;
            paintTitle();
          }
        }
        paintCount();
        if (panel.hidden) paintList(num(KEY_READ));
        else { paintList(openReadBefore); markAllRead(); } // list is open: new ones are being looked at now
      })
      .catch(function () { /* offline for a moment: try again next round */ })
      .then(function () { schedule(); });
  }

  function start() {
    root = document.querySelector("[data-mf-notify]");
    if (!root) return; // signed-out pages, or staff who can't see orders
    btn = root.querySelector(".mf-notify-btn");
    panel = root.querySelector(".mf-notify-panel");
    list = root.querySelector("[data-mf-list]");
    count = root.querySelector(".mf-notify-count");
    soundBtn = root.querySelector("[data-mf-sound]");

    btn.addEventListener("click", function (e) {
      e.stopPropagation();
      if (panel.hidden) openPanel(); else closePanel();
    });
    document.addEventListener("click", function (e) { if (!panel.hidden && !root.contains(e.target)) closePanel(); });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape" && !panel.hidden) { closePanel(); btn.focus(); } });
    root.querySelector("[data-mf-read-all]").addEventListener("click", function () { markAllRead(); paintList(latest); });
    soundBtn.addEventListener("click", function () {
      if (alertsOn()) {
        localStorage.setItem(KEY_ON, "off");
      } else {
        localStorage.setItem(KEY_ON, "on");
        unlockAudio();
        chime("new"); // short test so staff know the volume is up
        if ("Notification" in window && Notification.permission === "default") Notification.requestPermission();
      }
      paintSound();
    });
    window.addEventListener("storage", function (e) {
      if (e.key === KEY_ON) paintSound();
      if (e.key === KEY_READ) { paintCount(); if (panel.hidden) paintList(num(KEY_READ)); }
    });
    document.addEventListener("visibilitychange", function () {
      if (!document.hidden) { unreadTitle = 0; paintTitle(); }
      schedule(800);
    });
    setInterval(function () { // keep "5 min ago" fresh
      if (panel.hidden) paintList(num(KEY_READ));
    }, 30000);

    document.body.appendChild(stack);
    paintSound();
    check();
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
