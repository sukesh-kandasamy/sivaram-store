// ---------- Translated text (from base.html: {{ js_text|json_script:"i18n-js" }}) ----------
const T = JSON.parse(document.getElementById("i18n-js")?.textContent || "{}");
const t = (key, fallback, vars = {}) =>
  Object.entries(vars).reduce((s, [k, v]) => s.split(`{${k}}`).join(v), T[key] || fallback);
const itemsText = (n) => (n === 1 ? t("item", "{n} item", { n }) : t("items", "{n} items", { n }));

// ---------- Horizontal rails: arrow buttons (desktop) ----------
document.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-rail]");
  if (!btn) return;
  const rail = document.getElementById(btn.dataset.rail);
  if (!rail) return;
  rail.scrollBy({ left: rail.clientWidth * 0.85 * (btn.dataset.dir === "prev" ? -1 : 1), behavior: "smooth" });
});

// ---------- Pack size picker on product cards ----------
document.addEventListener("change", (e) => {
  const pick = e.target.closest("[data-pack-select]");
  if (!pick) return;
  const card = pick.closest("[data-pack-card]");
  card.querySelectorAll("[data-pack]").forEach((el) => {
    el.hidden = el.dataset.pack !== pick.value;
    if (!el.hidden) { el.classList.remove("animate-pop"); void el.offsetWidth; el.classList.add("animate-pop"); }
  });
  card.querySelector("h3 a").href = pick.selectedOptions[0].dataset.href;
  const img = card.querySelector("[data-card-img]"), src = pick.selectedOptions[0].dataset.img;
  if (img && src && img.getAttribute("src") !== src) img.src = src; // a size can have its own photo
});

// ---------- Show / hide password ----------
document.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-toggle-password]");
  if (!btn) return;
  const input = btn.parentElement.querySelector("input");
  const show = input.type === "password";
  input.type = show ? "text" : "password";
  btn.setAttribute("aria-label", show ? t("hide_password", "Hide password") : t("show_password", "Show password"));
  btn.classList.toggle("text-brand-600", show);
});

// ---------- Toasts ----------
function showToast(text) {
  const box = document.getElementById("toasts");
  if (!box || !text) return;
  const el = document.createElement("div");
  el.dataset.toast = "";
  el.className = "pointer-events-auto w-full max-w-sm rounded-2xl bg-ink px-4 py-3 text-sm text-white shadow-lift transition duration-300";
  el.textContent = text;
  box.appendChild(el);
  hideLater(el);
}
// Toast with a button, e.g. "Removed Tomato · Undo". Stays a little longer so there is time to tap.
function showActionToast(text, label, onClick) {
  const box = document.getElementById("toasts");
  if (!box) return;
  const el = document.createElement("div");
  el.dataset.toast = "";
  el.className = "pointer-events-auto flex w-full max-w-sm items-center gap-3 rounded-2xl bg-ink py-2 pr-2 pl-4 text-sm text-white shadow-lift transition duration-300";
  const p = document.createElement("p");
  p.className = "min-w-0 flex-1 truncate";
  p.textContent = text;
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "h-9 shrink-0 rounded-full px-4 font-bold text-brand-300 transition hover:bg-white/10";
  btn.textContent = label;
  btn.addEventListener("click", () => { btn.disabled = true; el.remove(); onClick(); });
  el.append(p, btn);
  box.querySelectorAll("[data-undo-toast]").forEach((old) => old.remove()); // only the latest Undo
  el.dataset.undoToast = "";
  box.appendChild(el);
  hideLater(el, 6000);
}
function hideLater(el, ms = 3500) {
  setTimeout(() => { el.style.opacity = "0"; el.style.transform = "translateY(-8px)"; }, ms);
  setTimeout(() => el.remove(), ms + 400);
}
document.querySelectorAll("[data-toast]").forEach(hideLater);

// ---------- Cart: add / + / − without reloading the page ----------
document.addEventListener("submit", async (e) => {
  const form = e.target.closest("[data-cart-form]");
  if (!form) return;
  e.preventDefault();
  const data = new FormData(form);
  if (e.submitter && e.submitter.name) data.set(e.submitter.name, e.submitter.value);
  const suggested = form.closest("[data-cart-page]") && !data.has("page"); // a suggestion under the empty cart
  if (suggested) data.set("page", "cart");
  const url = form.getAttribute("action"); // not form.action: a button named "action" would shadow it
  form.querySelectorAll("button").forEach((b) => (b.disabled = true));
  try {
    const res = await fetch(url, {
      method: "POST", body: data, headers: { "X-Requested-With": "XMLHttpRequest" }, credentials: "same-origin",
    });
    if (!res.ok) throw new Error(res.status);
    const json = await res.json();
    if (json.page_html !== undefined) {
      showCartPage(json);
      if (suggested) scrollTo({ top: 0, behavior: "smooth" }); // show the cart that just appeared
      if (json.message) showToast(json.message);
      if (json.undo) {
        const u = json.undo, token = data.get("csrfmiddlewaretoken");
        showActionToast(u.text, u.label, () => undoRemove(url, token, u));
      }
      return;
    }
    const pid = data.get("product");
    document.querySelectorAll(`[data-cart-control="${pid}"]`).forEach((el) => {
      const size = el.querySelector("[name=size]")?.value || "";
      if (size === (data.get("size") || "")) {
        el.outerHTML = json.control;
        const fresh = document.querySelector(`[data-cart-control="${pid}"] form, [data-cart-control="${pid}"] > span`);
        fresh?.classList.add("animate-pop");
      }
      else { el.querySelectorAll("button").forEach((b) => (b.disabled = false)); }
    });
    updateCartUI(json.count, json.subtotal);
    if (json.message) showToast(json.message);
  } catch (err) {
    // Fall back to a normal form post, keeping which button was pressed
    const hidden = document.createElement("input");
    hidden.type = "hidden"; hidden.name = "action"; hidden.value = data.get("action") || "add";
    form.querySelectorAll("button[name=action]").forEach((b) => b.removeAttribute("name"));
    form.appendChild(hidden);
    HTMLFormElement.prototype.submit.call(form);
  }
});

// Cart page: swap in the fresh list, bill and checkout bar
function showCartPage(json) {
  document.querySelectorAll("[data-cart-page]").forEach((el) => (el.innerHTML = json.page_html));
  document.querySelectorAll("[data-cart-checkout-bar]").forEach((el) => (el.innerHTML = json.bar_html));
  updateCartUI(json.count, json.subtotal);
}

// Undo: put the removed item back with the same quantity
async function undoRemove(url, token, u) {
  const body = new FormData();
  body.set("csrfmiddlewaretoken", token);
  body.set("product", u.product); body.set("quantity", u.quantity);
  body.set("action", "set"); body.set("page", "cart");
  try {
    const res = await fetch(url, { method: "POST", body, headers: { "X-Requested-With": "XMLHttpRequest" }, credentials: "same-origin" });
    if (!res.ok) throw new Error(res.status);
    const json = await res.json();
    showCartPage(json);
    if (json.message) showToast(json.message);
  } catch (err) { location.reload(); }
}

function updateCartUI(count, subtotal) {
  document.querySelectorAll("[data-cart-count]").forEach((el) => (el.textContent = count));
  document.querySelectorAll("[data-cart-items]").forEach((el) => (el.textContent = itemsText(count)));
  document.querySelectorAll("[data-cart-subtotal]").forEach((el) => (el.textContent = subtotal));
  document.querySelectorAll("[data-cart-count-label]").forEach((el) => (el.textContent = count ? itemsText(count) : t("my_cart", "My cart")));
  document.querySelectorAll("[data-cart-bar], [data-cart-badge]").forEach((el) => el.classList.toggle("hidden", !count));
  bump(document.querySelectorAll("[data-cart-badge], [data-cart-bar] a > span:first-child, [data-cart-count-label]"));
}

// Little "bump" so customers notice the cart changed
function bump(els) {
  els.forEach((el) => {
    el.classList.remove("animate-bump");
    void el.offsetWidth; // restart the animation
    el.classList.add("animate-bump");
  });
}


// ---------- Search: rotating hint, live suggestions, keyboard support ----------
(() => {
  const esc = (t) => String(t).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const icon = {
    search: '<svg class="size-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2"><path stroke-linecap="round" stroke-linejoin="round" d="m21 21-5.197-5.197m0 0A7.5 7.5 0 1 0 5.196 5.196a7.5 7.5 0 0 0 10.607 10.607Z"/></svg>',
    trend: '<svg class="size-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2"><path stroke-linecap="round" stroke-linejoin="round" d="M2.25 18 9 11.25l4.306 4.306a11.95 11.95 0 0 1 5.814-5.518l2.74-1.22m0 0-5.94-2.281m5.94 2.28-2.28 5.941"/></svg>',
    arrow: '<svg class="size-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2"><path stroke-linecap="round" stroke-linejoin="round" d="m4.5 19.5 15-15m0 0H8.25m11.25 0v11.25"/></svg>',
  };
  const mark = (text, q) => {
    const i = text.toLowerCase().indexOf(q.toLowerCase());
    if (!q || i < 0) return esc(text);
    return esc(text.slice(0, i)) + '<b class="font-bold text-ink">' + esc(text.slice(i, i + q.length)) + "</b>" + esc(text.slice(i + q.length));
  };

  document.querySelectorAll("[data-search]").forEach((form) => {
    const input = form.querySelector("input[name=q]");
    const box = form.querySelector("[data-suggest]");
    const clear = form.querySelector("[data-search-clear]");
    let timer, active = -1, lastQ = null, ctrl;

    // Typing hint: "Search for “tomato”" is typed letter by letter, erased, then the next word…
    const words = JSON.parse(input.dataset.words || "[]");
    // the hint is a pattern like "Search for “{w}”" (Tamil puts the word first)
    const pattern = input.dataset.lead || t("search_hint", "Search for “{w}”");
    const hint = (w) => (pattern.includes("{w}") ? pattern.replace("{w}", w) : `${pattern}“${w}”`);
    if (words.length) {
      const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
      let w = 0, n = 0, deleting = false;
      const idle = () => document.activeElement === input || input.value || document.hidden;
      const step = () => {
        if (idle()) { input.placeholder = hint(words[w]); return setTimeout(step, 600); }
        const word = words[w];
        if (still) {  // no animation: just swap the word every few seconds
          w = (w + 1) % words.length;
          input.placeholder = hint(words[w]);
          return setTimeout(step, 2600);
        }
        n += deleting ? -1 : 1;
        const done = n >= word.length;
        input.placeholder = hint(word.slice(0, n) + (done ? "" : "|"));
        if (!deleting && done) { deleting = true; return setTimeout(step, 1600); }   // hold the full word
        if (deleting && n <= 0) { deleting = false; w = (w + 1) % words.length; return setTimeout(step, 300); }
        setTimeout(step, deleting ? 40 : 95 + Math.random() * 60);                    // human-ish typing speed
      };
      n = words[0].length; deleting = true;
      setTimeout(step, 1800);
    }

    const open = (on) => { box.classList.toggle("hidden", !on); input.setAttribute("aria-expanded", on ? "true" : "false"); };
    const links = () => [...box.querySelectorAll("a")];
    const setActive = (i) => {
      const l = links(); if (!l.length) return;
      active = (i + l.length) % l.length;
      l.forEach((a, n) => a.classList.toggle("bg-stone-100", n === active));
      l[active].scrollIntoView({ block: "nearest" });
    };
    const syncClear = () => clear?.classList.toggle("hidden", !input.value) || clear?.classList.toggle("grid", !!input.value);

    async function load() {
      const q = input.value.trim();
      if (q === lastQ) { open(true); return; }
      lastQ = q;
      ctrl?.abort(); ctrl = new AbortController();
      try {
        const res = await fetch(`/search/suggest/?q=${encodeURIComponent(q)}`, { signal: ctrl.signal });
        const d = await res.json();
        let html = "";
        if (!q) {
          if (d.popular.length) html += `<p class="px-4 pt-3 pb-1 text-[11px] font-bold tracking-wider text-stone-400 uppercase">${esc(t("popular", "Popular right now"))}</p><div class="flex flex-wrap gap-2 px-4 pb-4 pt-1">` +
            d.popular.map((n) => `<a href="/products/?q=${encodeURIComponent(n)}" class="inline-flex items-center gap-1.5 rounded-full border border-line px-3 py-1.5 text-[13px] font-medium text-stone-700 hover:bg-stone-50">${icon.trend}${esc(n)}</a>`).join("") + "</div>";
        } else {
          html += d.categories.map((c) => `<a href="${c.url}" class="flex items-center gap-3 px-4 py-2.5 hover:bg-stone-50">${c.image ? `<img src="${c.image}" alt="" class="size-9 rounded-lg object-cover">` : ""}<span class="flex-1 text-sm text-stone-600">${mark(c.name, q)} <span class="text-stone-400">${esc(t("in_categories", "in Categories"))}</span></span>${icon.arrow}</a>`).join("");
          html += d.products.map((p) => `<a href="${p.url}" class="flex items-center gap-3 px-4 py-2.5 hover:bg-stone-50">
              <span class="size-11 shrink-0 overflow-hidden rounded-lg bg-stone-100">${p.image ? `<img src="${p.image}" alt="" class="size-full object-cover ${p.in_stock ? "" : "grayscale opacity-60"}">` : ""}</span>
              <span class="min-w-0 flex-1"><span class="block truncate text-sm text-stone-600">${mark(p.name, q)}</span><span class="block text-xs text-stone-400">${esc(p.unit)}${p.in_stock ? "" : " · " + esc(t("out_of_stock", "out of stock"))}</span></span>
              <span class="text-right text-sm font-bold text-ink">${esc(p.price)}${p.mrp ? `<span class="block text-[11px] font-normal text-stone-400 line-through">${esc(p.mrp)}</span>` : ""}</span></a>`).join("");
          html += `<a href="/products/?q=${encodeURIComponent(q)}" class="flex items-center gap-3 border-t border-line px-4 py-3 text-sm font-semibold text-brand-700 hover:bg-stone-50">${icon.search}${esc(t("see_all_results", "See all results for “{q}”", { q }))}</a>`;
          if (!d.products.length && !d.categories.length) html = `<p class="px-4 pt-4 text-sm text-stone-500">${esc(t("no_matches", "No matches for “{q}” yet.", { q }))}</p>` + html;
        }
        box.innerHTML = html;
        active = -1;
        open(!!html);
      } catch (e) { /* aborted or offline: keep the plain search working */ }
    }

    input.addEventListener("input", () => { syncClear(); clearTimeout(timer); timer = setTimeout(load, 140); });
    input.addEventListener("focus", () => { load(); });
    input.addEventListener("keydown", (e) => {
      if (box.classList.contains("hidden")) return;
      if (e.key === "ArrowDown") { e.preventDefault(); setActive(active + 1); }
      else if (e.key === "ArrowUp") { e.preventDefault(); setActive(active - 1); }
      else if (e.key === "Enter" && active >= 0) { e.preventDefault(); links()[active].click(); }
      else if (e.key === "Escape") { open(false); input.blur(); }
    });
    clear?.addEventListener("click", () => { input.value = ""; syncClear(); input.focus(); load(); });
    document.addEventListener("click", (e) => { if (!form.contains(e.target)) open(false); });
    syncClear();
  });

  // Shadow under the phone search bar once the page scrolls
  const bar = document.querySelector("[data-sticky-search]");
  if (bar) {
    const onScroll = () => bar.classList.toggle("shadow-[0_6px_16px_-10px_rgba(0,0,0,0.25)]", scrollY > 70);
    addEventListener("scroll", onScroll, { passive: true }); onScroll();
  }
})();

// ---------- Banner carousel: swipe, dots, auto-advance ----------
document.querySelectorAll("[data-carousel]").forEach((root) => {
  const track = root.querySelector("[data-track]");
  const dots = [...root.querySelectorAll("[data-dot]")];
  const slides = [...track.children];
  let i = 0, timer;
  const go = (n) => { i = (n + slides.length) % slides.length; track.scrollTo({ left: slides[i].offsetLeft - track.offsetLeft, behavior: "smooth" }); };
  const mark = () => {
    const w = track.clientWidth;
    i = Math.round(track.scrollLeft / (slides[0].offsetWidth + 12 || w));
    dots.forEach((d, n) => { d.classList.toggle("w-5", n === i); d.classList.toggle("bg-ink", n === i); d.classList.toggle("bg-stone-300", n !== i); });
  };
  const auto = () => { clearInterval(timer); timer = setInterval(() => go(i + 1), 4500); };
  track.addEventListener("scroll", () => requestAnimationFrame(mark), { passive: true });
  dots.forEach((d, n) => d.addEventListener("click", () => { go(n); auto(); }));
  root.addEventListener("pointerdown", auto);
  if (!matchMedia("(prefers-reduced-motion: reduce)").matches) auto();
  mark();
});

// ---------- Share (product page) ----------
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-share]");
  if (!b) return;
  const data = { title: document.title, url: location.href };
  try {
    if (navigator.share) await navigator.share(data);
    else { await navigator.clipboard.writeText(location.href); showToast(t("link_copied", "Link copied")); }
  } catch (err) { /* user closed the share sheet */ }
});

// ---------- Product lists: filters, sort, categories and pages update in place (no reload) ----------
(() => {
  const isListing = (u) => u.origin === location.origin && /^\/(products|category\/[^/]+)\/$/.test(u.pathname);
  let ctrl;

  // thin progress bar at the top while loading
  const bar = document.createElement("div");
  bar.className = "fixed inset-x-0 top-0 z-[60] h-0.5 origin-left bg-brand-500 opacity-0 transition-[transform,opacity]";
  bar.style.transform = "scaleX(0)";
  document.body.append(bar);
  const progress = (on) => {
    bar.style.transitionDuration = on ? "1.2s" : "200ms";
    bar.classList.toggle("opacity-0", !on);
    bar.style.transform = on ? "scaleX(.8)" : "scaleX(1)";
    if (!on) setTimeout(() => { if (bar.classList.contains("opacity-0")) bar.style.transform = "scaleX(0)"; }, 250);
  };

  async function swap(url, { push = true, toTop = false } = {}) {
    const root = document.querySelector("[data-listing]");
    if (!root) return location.assign(url);
    ctrl?.abort();
    ctrl = new AbortController();
    root.setAttribute("aria-busy", "true");
    root.querySelector("[data-results]")?.classList.add("opacity-50", "pointer-events-none");
    progress(true);
    try {
      const res = await fetch(url, { signal: ctrl.signal, credentials: "same-origin" });
      if (!res.ok) throw new Error("bad status");
      const doc = new DOMParser().parseFromString(await res.text(), "text/html");
      const fresh = doc.querySelector("[data-listing]");
      if (!fresh) throw new Error("no listing");

      // keep the sideways scroll of chip rows so they don't jump back to the start
      const rows = [...root.querySelectorAll(".overflow-x-auto")].map((el) => el.scrollLeft);
      document.querySelectorAll("dialog[open]").forEach((d) => d.close());
      root.innerHTML = fresh.innerHTML;
      root.querySelectorAll(".overflow-x-auto").forEach((el, i) => { if (rows[i] != null) el.scrollLeft = rows[i]; });
      const strip = doc.querySelector("[data-cat-strip]");
      if (strip) document.querySelectorAll("[data-cat-strip]").forEach((el) => (el.innerHTML = strip.innerHTML));
      document.title = doc.title;
      if (push) history.pushState({ listing: true }, "", url);
      if (toTop) scrollTo({ top: 0, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    } catch (err) {
      if (err.name !== "AbortError") location.assign(url); // fall back to a normal page load
      return;
    } finally {
      root.removeAttribute("aria-busy");
      progress(false);
    }
  }

  document.addEventListener("click", (e) => {
    const a = e.target.closest("a[href]");
    if (!a || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || a.target) return;
    if (!a.closest("[data-listing], [data-listing-link]") || !document.querySelector("[data-listing]")) return;
    const u = new URL(a.href, location.href);
    if (!isListing(u)) return;
    e.preventDefault();
    // new category or another page → back to the top; a filter on the same list → stay where you are
    swap(u.href, { toTop: u.pathname !== location.pathname || a.hasAttribute("data-page-link") });
  });

  addEventListener("popstate", () => {
    if (document.querySelector("[data-listing]") && isListing(new URL(location.href))) swap(location.href, { push: false });
  });
})();

// ---------- Password rules: info button + live checks (the server still checks everything) ----------
(() => {
  const COMMON = ["password", "password1", "password12", "password123", "passw0rd", "12345678", "123456789", "1234567890",
    "qwerty", "qwerty123", "qwertyuiop", "iloveyou", "abc12345", "abcd1234", "admin123", "welcome", "welcome1",
    "welcome123", "letmein", "monkey", "dragon", "sunshine", "football", "baseball", "superman", "india123",
    "princess", "11111111", "00000000", "87654321", "asdfghjk", "zxcvbnm", "1q2w3e4r", "trustno1"];
  const tick = '<svg class="size-3" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="3.5"><path stroke-linecap="round" stroke-linejoin="round" d="m4.5 12.75 6 6 9-13.5"/></svg>';
  const cross = '<svg class="size-3" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="3.5"><path stroke-linecap="round" stroke-linejoin="round" d="M6 18 18 6M6 6l12 12"/></svg>';

  document.querySelectorAll("[data-pw-rules]").forEach((panel) => {
    const wrap = panel.parentElement;
    const input = wrap.querySelector("input[type=password], input[data-pw-shown]") || wrap.querySelector("input");
    const info = wrap.querySelector("[data-pw-info]");
    const meter = wrap.querySelector("[data-pw-meter]");
    const form = input.form;
    let pinned = false, timer;

    const personal = () => {
      const bits = (input.dataset.personal || "").split("|");
      ["full_name", "phone", "email"].forEach((n) => { const el = form?.elements[n]; if (el?.value) bits.push(el.value); });
      return bits.flatMap((b) => b.toLowerCase().split(/[\s@._-]+/)).filter((w) => w.length >= 4);
    };
    const check = (v) => {
      const low = v.toLowerCase();
      return {
        length: v.length >= 8,
        numeric: !/^\d+$/.test(v),
        common: !COMMON.includes(low),
        personal: !personal().some((w) => low.includes(w) || (low.length >= 4 && w.includes(low))),
      };
    };
    const paint = (show) => {
      const v = input.value;
      const r = check(v);
      const ok = Object.values(r).every(Boolean);
      panel.querySelectorAll("[data-rule]").forEach((li) => {
        const pass = r[li.dataset.rule];
        const icon = li.querySelector("[data-rule-icon]");
        if (!v) { icon.className = "grid size-[18px] shrink-0 place-items-center rounded-full bg-stone-100 text-stone-400"; icon.textContent = "•"; li.className = "flex items-center gap-2 text-stone-600"; return; }
        icon.className = `grid size-[18px] shrink-0 place-items-center rounded-full ${pass ? "bg-brand-100 text-brand-700" : "bg-red-100 text-red-600"}`;
        icon.innerHTML = pass ? tick : cross;
        li.className = `flex items-center gap-2 ${pass ? "text-stone-500" : "font-semibold text-red-700"}`;
      });
      panel.classList.toggle("ring-red-200", !!v && !ok);
      panel.classList.toggle("bg-red-50/40", !!v && !ok);
      panel.querySelector("[data-pw-title]").lastChild.textContent = v && !ok ? t("pw_fix", "Please fix this:") : t("pw_must", "Your password must:");
      // strength: rules passed + a bonus for length and mixing letters/digits/symbols
      if (meter) {
        meter.classList.toggle("hidden", !v); meter.classList.toggle("flex", !!v);
        let score = 0;
        if (ok) score = 1 + (v.length >= 10) + (/[a-z]/i.test(v) && /\d/.test(v)) + (/[^a-z0-9]/i.test(v) || v.length >= 14);
        score = Math.min(score, 4);
        const [label, colour] = [[t("pw_too_weak", "Too weak"), "bg-red-500"], [t("pw_okay", "Okay"), "bg-amber-500"], [t("pw_good", "Good"), "bg-lime-500"], [t("pw_strong", "Strong"), "bg-brand-500"], [t("pw_strong", "Strong"), "bg-brand-600"]][score];
        meter.querySelectorAll("span > span").forEach((bar, i) => { bar.className = `h-1 flex-1 rounded-full transition-colors ${i < Math.max(score, 1) ? colour : "bg-stone-200"}`; });
        const lab = meter.querySelector("[data-pw-meter-label]");
        lab.textContent = label;
        lab.className = `w-14 text-right text-[11px] font-bold ${score === 0 ? "text-red-600" : score === 1 ? "text-amber-600" : "text-brand-700"}`;
      }
      if (show !== undefined) panel.hidden = !(pinned || (v && !ok && show));
      info?.setAttribute("aria-expanded", String(!panel.hidden));
      return ok;
    };

    info?.addEventListener("click", () => { pinned = panel.hidden; panel.hidden = !pinned; paint(); });
    // while typing, wait a moment before complaining; leaving the box shows problems at once
    input.addEventListener("input", () => { clearTimeout(timer); paint(false === panel.hidden ? true : undefined); timer = setTimeout(() => paint(true), 700); });
    input.addEventListener("blur", () => paint(true));
    form?.addEventListener("submit", (e) => {
      if (!paint(true) && input.value) { e.preventDefault(); panel.hidden = false; input.focus(); }
    });
    if (wrap.querySelector(".field-error")) { panel.hidden = false; paint(); }
  });

  // "Passwords don't match" under the confirmation box
  document.querySelectorAll("[data-pw-match]").forEach((msg) => {
    const confirm = msg.parentElement.querySelector("input");
    const first = confirm.form?.querySelector("[data-pw-rules]")?.parentElement.querySelector("input");
    if (!first) return;
    const sync = (final) => {
      const a = first.value, b = confirm.value;
      if (!b) { msg.classList.add("hidden"); return; }
      const same = a === b, partial = a.startsWith(b);
      if (same) { msg.textContent = t("pw_match", "✓ Passwords match"); msg.className = "mt-1.5 text-xs font-semibold text-brand-700"; }
      else if (partial && !final) { msg.classList.add("hidden"); return; }
      else { msg.textContent = t("pw_no_match", "Passwords don't match yet"); msg.className = "mt-1.5 text-xs font-semibold text-red-600"; }
    };
    confirm.addEventListener("input", () => sync(false));
    confirm.addEventListener("blur", () => sync(true));
    first.addEventListener("input", () => confirm.value && sync(true));
  });
})();

/* ---------- "Are you sure?" sheet ----------
 * The shop's own confirm step (templates/partials/confirm_dialog.html), used instead of the browser's
 * own grey pop-up. A form opts in with:
 *   data-confirm="Cancel this order?"       question (required)
 *   data-confirm-text="..."                 a line of explanation
 *   data-confirm-ok / data-confirm-cancel   button labels
 *   data-confirm-busy="Cancelling…"         shown on the button while the form is being sent
 *   data-confirm-icon="x" | "trash"
 */
(function () {
  var dialog = document.getElementById("confirm-dialog");
  if (!dialog || typeof dialog.showModal !== "function") return; // very old browser: forms just send
  var title = dialog.querySelector("#confirm-title"), text = dialog.querySelector("#confirm-text");
  var ok = dialog.querySelector("[data-confirm-ok]"), cancel = dialog.querySelector("[data-confirm-cancel]");
  var iconSlot = dialog.querySelector("[data-confirm-icon]");
  var defaults = { ok: ok.textContent, cancel: cancel.textContent };
  var pending = null, opener = null;

  function close() { dialog.close(); pending = null; if (opener) opener.focus(); }

  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (!form.matches || !form.matches("form[data-confirm]") || form.dataset.confirmed) return;
    e.preventDefault();
    pending = form;
    opener = e.submitter || form.querySelector("button");
    var d = form.dataset;
    title.textContent = d.confirm;
    text.textContent = d.confirmText || "";
    text.hidden = !d.confirmText;
    ok.textContent = d.confirmOk || defaults.ok;
    cancel.textContent = d.confirmCancel || defaults.cancel;
    ok.disabled = cancel.disabled = false;
    var tpl = dialog.querySelector('template[data-icon="' + (d.confirmIcon || "trash") + '"]');
    if (tpl) iconSlot.replaceChildren(tpl.content.cloneNode(true));
    dialog.showModal();
    cancel.focus(); // the safe choice has focus, so Enter doesn't cancel an order by accident
  });

  cancel.addEventListener("click", close);
  dialog.addEventListener("cancel", function (e) { e.preventDefault(); if (!ok.disabled) close(); }); // Esc / back
  dialog.addEventListener("click", function (e) { if (e.target === dialog && !ok.disabled) close(); }); // tap outside
  ok.addEventListener("click", function () {
    if (!pending) return;
    var form = pending;
    form.dataset.confirmed = "1";
    ok.disabled = cancel.disabled = true;
    var busy = document.createElement("span");
    busy.className = "btn-spinner";
    ok.replaceChildren(busy, document.createTextNode(" " + (form.dataset.confirmBusy || ok.textContent)));
    form.submit();
  });
  // The page slide animation can't run while the sheet is on top: skip it for that one page change.
  window.addEventListener("pageswap", function (e) {
    if (dialog.open && e.viewTransition) e.viewTransition.skipTransition();
  });
  // Coming back with the browser's Back button: let the form ask again.
  window.addEventListener("pageshow", function () {
    document.querySelectorAll("form[data-confirmed]").forEach(function (f) { delete f.dataset.confirmed; });
    if (dialog.open) dialog.close();
  });
})();

// ---------- Busy buttons: show a spinner while a form is being sent ----------
// Any POST form (except the cart and confirm-sheet forms, which have their own) gets a spinner in the
// button that sent it, so people can see the shop is working. Set data-busy="Signing in…" on the form
// to change the button's words while it waits.
document.addEventListener("submit", (e) => {
  const form = e.target;
  if (e.defaultPrevented || !form.matches?.("form") || form.method.toLowerCase() !== "post") return;
  if (form.matches("[data-cart-form], [data-confirm], [data-no-busy]")) return;
  const btn = e.submitter || form.querySelector("button[type=submit], button:not([type])");
  if (!btn || btn.dataset.busyOn) return;
  btn.dataset.busyOn = "1";
  btn.dataset.idleHtml = btn.innerHTML;
  btn.setAttribute("aria-busy", "true");
  btn.classList.add("is-busy");
  const spin = document.createElement("span");
  spin.className = "btn-spinner";
  spin.setAttribute("aria-hidden", "true");
  btn.replaceChildren(spin, document.createTextNode(" " + (form.dataset.busy || btn.textContent.trim())));
  // Disable after the browser has read the form, so the pressed button's value still gets sent.
  setTimeout(() => { btn.disabled = true; }, 0);
});
// Back button brings the page from cache: put the buttons back as they were.
window.addEventListener("pageshow", () => {
  document.querySelectorAll("button[data-busy-on]").forEach((btn) => {
    btn.innerHTML = btn.dataset.idleHtml;
    btn.disabled = false;
    btn.removeAttribute("aria-busy");
    btn.classList.remove("is-busy");
    delete btn.dataset.busyOn;
  });
});

// ---------- Order updates: the customer's bell ----------
// Asks the shop for the latest steps on this customer's orders every 30 seconds while the page is open.
// New ones pop up as a toast. (Alerts with the store closed come by Web Push: see "Order alerts" below.)
// What's been read is kept in this browser; on a first visit, older updates count as already read.
(() => {
  const root = document.querySelector("[data-notify]");
  if (!root) return;
  const btn = root.querySelector("[data-notify-btn]");
  const panel = root.querySelector("[data-notify-panel]");
  const list = root.querySelector("[data-notify-list]");
  const count = root.querySelector("[data-notify-count]");
  const bell = root.querySelector("[data-notify-bell]");
  const KEY = `sv-notify-${root.dataset.user}`;
  const POLL_MS = 30000;
  let items = [];
  let state = (() => { try { return JSON.parse(localStorage.getItem(KEY)); } catch { return null; } })();
  const save = () => { try { localStorage.setItem(KEY, JSON.stringify(state)); } catch { /* private mode */ } };
  const lang = document.documentElement.lang || "en";
  const rtf = "RelativeTimeFormat" in Intl ? new Intl.RelativeTimeFormat(lang, { numeric: "auto" }) : null;

  function ago(iso) {
    const s = Math.round((new Date(iso) - Date.now()) / 1000);
    if (!rtf) return new Date(iso).toLocaleString(lang);
    for (const [unit, size] of [["day", 86400], ["hour", 3600], ["minute", 60]]) {
      if (Math.abs(s) >= size) return rtf.format(Math.round(s / size), unit);
    }
    return rtf.format(0, "second");
  }

  function render() {
    const unread = items.filter((n) => n.id > state.read).length;
    count.textContent = unread > 9 ? "9+" : String(unread);
    count.classList.toggle("hidden", !unread);
    count.classList.toggle("grid", !!unread);
    btn.setAttribute("aria-label", unread ? root.dataset.labelUnread.replace("{n}", unread) : root.dataset.label);
    list.replaceChildren();
    if (!items.length) {
      const li = document.createElement("li");
      li.className = "px-4 py-8 text-center text-sm text-stone-500";
      li.textContent = root.dataset.empty;
      list.appendChild(li);
      return;
    }
    for (const n of items) {
      const li = document.createElement("li");
      const a = document.createElement("a");
      a.href = n.url;
      a.className = "flex gap-3 px-4 py-3 transition hover:bg-stone-50" + (n.id > state.read ? " bg-brand-50/60" : "");
      const ic = document.createElement("span");
      ic.className = "grid size-9 shrink-0 place-items-center rounded-xl " + (n.cancelled ? "bg-red-50 text-red-600" : "bg-brand-50 text-brand-700");
      const tpl = root.querySelector(`template[data-ni="${n.icon}"]`) || root.querySelector('template[data-ni="receipt"]');
      ic.appendChild(tpl.content.cloneNode(true));
      const body = document.createElement("span");
      body.className = "min-w-0 flex-1";
      const t = document.createElement("span");
      t.className = "block text-sm font-semibold text-ink";
      t.textContent = n.title;
      const p = document.createElement("span");
      p.className = "block text-xs text-stone-600";
      p.textContent = n.text;
      const time = document.createElement("span");
      time.className = "mt-0.5 block text-[11px] text-stone-400";
      time.textContent = ago(n.at);
      body.append(t, p, time);
      a.append(ic, body);
      if (n.id > state.read) {
        const dot = document.createElement("span");
        dot.className = "mt-1.5 size-2 shrink-0 rounded-full bg-brand-600";
        a.appendChild(dot);
      }
      li.appendChild(a);
      list.appendChild(li);
    }
  }

  function announce(n) {
    showToast(`${n.title}: ${n.text}`);
    bell.classList.remove("animate-ring");
    void bell.offsetWidth; // restart the little ring animation
    bell.classList.add("animate-ring");
  }

  async function poll() {
    try {
      const res = await fetch(root.dataset.url, { credentials: "same-origin", headers: { Accept: "application/json" } });
      if (!res.ok) return;
      items = (await res.json()).items || [];
    } catch { return; } // offline for a moment: try again next time
    const newest = items.length ? items[0].id : 0;
    if (!state) { state = { read: newest, known: newest }; save(); } // first visit: old news isn't news
    const fresh = items.filter((n) => n.id > state.known).reverse();
    fresh.slice(-3).forEach(announce);
    if (newest > state.known) { state.known = newest; save(); }
    render();
  }

  function openPanel(open) {
    panel.hidden = !open;
    btn.setAttribute("aria-expanded", String(open));
    if (open) {
      const newest = items.length ? items[0].id : 0;
      render(); // show which ones were new, then count them as read
      if (newest > state.read) { state.read = newest; save(); }
      count.classList.add("hidden"); count.classList.remove("grid");
      btn.setAttribute("aria-label", root.dataset.label);
    }
  }
  btn.addEventListener("click", () => openPanel(panel.hidden));
  document.addEventListener("click", (e) => { if (!panel.hidden && !root.contains(e.target)) openPanel(false); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !panel.hidden) { openPanel(false); btn.focus(); } });

  poll();
  let timer = setInterval(poll, POLL_MS);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") { poll(); clearInterval(timer); timer = setInterval(poll, POLL_MS); }
  });
})();

// ---------- Order alerts on this phone/computer (Web Push) ----------
// [data-push-box] (partials/push_prompt.html) offers to turn alerts on. The browser then gives us a
// push address, which the shop keeps (orders/push.py) to send order updates even when the store is closed.
// The background script /sw.js shows them. iPhones only allow this once the store is on the home screen.
(() => {
  const boxes = [...document.querySelectorAll("[data-push-box]")];
  if (!boxes.length) return;
  const cfg = boxes[0].dataset;
  const isIOS = /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  const standalone = window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
  const supported = window.isSecureContext && "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

  function show(state) {
    for (const box of boxes) {
      const quiet = "pushQuiet" in box.dataset; // the order-page card only asks; it doesn't report
      box.classList.toggle("hidden", !state || (quiet && (state === "on" || state === "blocked")));
      box.querySelectorAll("[data-push-state]").forEach((el) => { el.hidden = el.dataset.pushState !== state; });
    }
  }
  const keyBytes = (b64) => {
    const raw = atob(b64.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (b64.length % 4)) % 4));
    return Uint8Array.from(raw, (c) => c.charCodeAt(0));
  };
  const post = (url, body) => fetch(url, {
    method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-CSRFToken": cfg.csrf }, body: JSON.stringify(body),
  });
  const worker = () => navigator.serviceWorker.register(cfg.sw, { scope: "/" });

  async function refresh() {
    if (!supported) { show(isIOS && !standalone ? "ios" : null); return; }
    if (Notification.permission === "denied") { show("blocked"); return; }
    try {
      const sub = await (await worker()).pushManager.getSubscription();
      if (sub && Notification.permission === "granted") {
        // Signed in again, or the browser renewed its address: make sure the shop has it
        if (sub.endpoint !== cfg.endpoint) post(cfg.url, sub.toJSON()).catch(() => {});
        show("on");
      } else show("off");
    } catch { show(null); }
  }

  async function turnOn(btn) {
    btn.disabled = true;
    try {
      const permission = await Notification.requestPermission();
      if (permission !== "granted") { show(permission === "denied" ? "blocked" : "off"); return; }
      await worker();
      const reg = await navigator.serviceWorker.ready;
      const sub = (await reg.pushManager.getSubscription())
        || (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(cfg.key) }));
      const res = await post(cfg.url, sub.toJSON());
      if (!res.ok) throw new Error(String(res.status));
      cfg.endpoint = sub.endpoint;
      show("on");
      showToast(cfg.done);
    } catch {
      showToast(cfg.fail);
    } finally { btn.disabled = false; }
  }

  async function turnOff(btn) {
    btn.disabled = true;
    try {
      const reg = await navigator.serviceWorker.getRegistration("/");
      const sub = reg && (await reg.pushManager.getSubscription());
      if (sub) {
        await post(cfg.offUrl, { endpoint: sub.endpoint }).catch(() => {});
        await sub.unsubscribe().catch(() => {});
      }
      show("off");
    } finally { btn.disabled = false; }
  }

  for (const box of boxes) {
    box.querySelector("[data-push-on]")?.addEventListener("click", (e) => turnOn(e.currentTarget));
    box.querySelector("[data-push-off]")?.addEventListener("click", (e) => turnOff(e.currentTarget));
  }
  refresh();
})();
