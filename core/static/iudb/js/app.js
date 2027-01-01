// Small progressive enhancements for all pages. Every page works without this script.
(function () {
  "use strict";

  const narrow = window.matchMedia("(max-width: 768px)");

  // Collapsible top navigation on small screens. The CSS hides the links only when <html> has the
  // class "js" (set inline in the base layout), so without JavaScript they stay visible.
  function initNav() {
    const topbar = document.querySelector(".topbar");
    const toggle = topbar && topbar.querySelector(".nav-toggle");
    if (!toggle) return;
    const setOpen = (open) => {
      topbar.classList.toggle("nav-open", open);
      toggle.setAttribute("aria-expanded", String(open));
    };
    toggle.addEventListener("click", () => setOpen(!topbar.classList.contains("nav-open")));
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") setOpen(false); });
    narrow.addEventListener("change", () => setOpen(false));
  }

  // Filter panels (<details class="filter-panel">) are always open on wide screens. On small
  // screens they stay as the server rendered them: open only when a filter is active.
  function initFilterPanels() {
    const panels = document.querySelectorAll("details.filter-panel");
    const apply = () => { if (!narrow.matches) panels.forEach((d) => { d.open = true; }); };
    apply();
    narrow.addEventListener("change", apply);
  }

  // "Aus Zwischenablage einfügen": reads the clipboard into a textarea. Long-pressing a large
  // textarea on a phone is fiddly. Needs HTTPS (or localhost) and the browser's permission.
  function initClipboardButtons() {
    document.querySelectorAll("[data-paste-into]").forEach((button) => {
      const target = document.getElementById(button.dataset.pasteInto);
      if (!target || !navigator.clipboard || !navigator.clipboard.readText) return;
      button.hidden = false;
      button.addEventListener("click", async () => {
        try {
          const text = await navigator.clipboard.readText();
          if (!text) { alert("Die Zwischenablage ist leer."); return; }
          target.value = text;
          target.dispatchEvent(new Event("input", {bubbles: true}));
        } catch (err) {
          alert("Kein Zugriff auf die Zwischenablage. Bitte lange in das Textfeld tippen und „Einfügen“ wählen.");
        }
      });
    });
  }

  // htmx drops error responses silently, so a failed action looked like "nothing happens".
  function initHtmxErrors() {
    document.body.addEventListener("htmx:responseError", (e) => {
      const status = e.detail.xhr ? e.detail.xhr.status : 0;
      alert(status === 403 ? "Keine Berechtigung für diese Aktion."
        : `Die Aktion ist fehlgeschlagen (Fehler ${status}). Bitte die Seite neu laden und es noch einmal versuchen.`);
    });
    document.body.addEventListener("htmx:sendError", () => {
      alert("Keine Verbindung zum Server. Bitte die Seite neu laden und es noch einmal versuchen.");
    });
  }

  // Card tables (class "table-cards", see app.css): copy the column names of the first header
  // row into data-label of every body and footer cell that has none, honouring colspan.
  function labelCardTables() {
    document.querySelectorAll("table.table-cards").forEach((table) => {
      const header = table.tHead && (table.tHead.querySelector("tr.sort-row") || table.tHead.rows[0]);
      if (!header) return;
      const labels = [];
      Array.from(header.cells).forEach((cell) => {
        const text = cell.textContent.replace(/[▲▼]/g, "").replace(/\s+/g, " ").trim();
        for (let i = 0; i < (cell.colSpan || 1); i++) labels.push(i === 0 ? text : "");
      });
      const rows = [...table.tHead.querySelectorAll("tr.filter-row"),
        ...Array.from(table.tBodies).flatMap((body) => Array.from(body.rows)),
        ...(table.tFoot ? Array.from(table.tFoot.rows) : [])];
      rows.forEach((row) => {
        let column = 0;
        Array.from(row.cells).forEach((cell) => {
          if (!cell.hasAttribute("data-label")) cell.setAttribute("data-label", labels[column] || "");
          column += cell.colSpan || 1;
        });
      });
    });
  }

  // "Spaltenfilter" button above card tables on phones (scan lists): shows or hides the column filters.
  // The choice survives htmx swaps of the table; the server opens them when one is active.
  let columnFiltersOpen = null;

  function columnFilterTable(button) {
    return button.closest("#scan-table, #open-scan-wrap")?.querySelector("table.has-column-filters");
  }

  function applyColumnFilters() {
    document.querySelectorAll("[data-toggle-filters]").forEach((button) => {
      const table = columnFilterTable(button);
      if (!table) return;
      if (columnFiltersOpen !== null && !table.classList.contains("filters-open")) {
        table.classList.toggle("filters-open", columnFiltersOpen);
      }
      button.setAttribute("aria-expanded", String(table.classList.contains("filters-open")));
    });
  }

  function initColumnFilters() {
    document.body.addEventListener("click", (event) => {
      const button = event.target.closest("[data-toggle-filters]");
      if (!button) return;
      const table = columnFilterTable(button);
      if (!table) return;
      columnFiltersOpen = !table.classList.contains("filters-open");
      table.classList.toggle("filters-open", columnFiltersOpen);
      button.setAttribute("aria-expanded", String(columnFiltersOpen));
    });
    applyColumnFilters();
    document.body.addEventListener("htmx:afterSwap", applyColumnFilters);
  }

  // "Code kopieren" of a bookmarklet (core/_bookmarklet_copy.html): phones cannot drag or copy the link
  document.addEventListener("click", async (event) => {
    const button = event.target.closest && event.target.closest("[data-copy-from]");
    if (!button) return;
    const id = button.getAttribute("data-copy-from");
    const area = document.getElementById(id);
    if (!area) return;
    area.select();
    const done = document.querySelector(`[data-copy-done="${id}"]`);
    if (await copyText(area.value) && done) done.hidden = false;
  });

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (error) {
      const area = document.createElement("textarea");
      area.value = text;
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      const copied = document.execCommand("copy");
      area.remove();
      return copied;
    }
  }

  // Delivery on an order page in three steps: 1. enter and fix the amounts the supplier can send,
  // 2. copy them for the fleet bookmarklet, 3. record the delivery. Fixed amounts survive a reload
  // of the page (sessionStorage) and are cleared when the delivery is recorded.
  function initDeliverySteps() {
    document.querySelectorAll("form[data-delivery-steps]").forEach((form) => {
      const order = JSON.parse(form.getAttribute("data-delivery-steps"));
      const inputs = Array.from(form.querySelectorAll("[data-fleet-kind]"));
      const submit = form.querySelector('[type="submit"]');
      const fix = form.querySelector("[data-fix-amounts]");
      const change = form.querySelector("[data-change-amounts]");
      const step = form.querySelector("[data-fleet-step]");
      const copyButtons = Array.from(form.querySelectorAll("[data-copy-delivery]"));
      const key = `iudb-delivery-${order.order}`;
      const amounts = () => {
        const result = { resources: {}, ships: {} };
        inputs.forEach((input) => {
          const value = parseInt(input.value, 10);
          if (value > 0) result[input.dataset.fleetKind][input.dataset.fleetName] = value;
        });
        return result;
      };
      const setFixed = (fixed) => {
        form.classList.toggle("amounts-fixed", fixed);
        inputs.forEach((input) => (input.readOnly = fixed));
        fix.hidden = fixed;
        change.hidden = !fixed;
        step.hidden = !fixed;
        submit.disabled = !fixed;
        const current = amounts();
        copyButtons.forEach((button) => {
          button.hidden = !fixed || !Object.keys(current[button.dataset.copyDelivery]).length;
        });
        try {
          if (fixed) {
            sessionStorage.setItem(key, JSON.stringify(inputs.map((input) => input.value)));
          } else {
            sessionStorage.removeItem(key);
          }
        } catch (error) {
          /* storage may be unavailable; the steps still work on this page */
        }
      };
      fix.addEventListener("click", () => {
        const invalid = inputs.find((input) => !input.checkValidity());
        if (invalid) {
          invalid.reportValidity();
          return;
        }
        const current = amounts();
        if (!Object.keys(current.resources).length && !Object.keys(current.ships).length) {
          window.alert("Bitte mindestens eine Menge eintragen.");
          return;
        }
        setFixed(true);
      });
      change.addEventListener("click", () => setFixed(false));
      copyButtons.forEach((button) =>
        button.addEventListener("click", async () => {
          const kind = button.dataset.copyDelivery;
          const payload = {
            iudb: "fleet-order",
            v: 1,
            order: order.order,
            target: order.target,
            mission: order.missions[kind],
            [kind]: amounts()[kind],
          };
          const label = button.textContent;
          button.textContent = (await copyText(JSON.stringify(payload))) ? "kopiert ✓" : "Kopieren nicht möglich";
          setTimeout(() => (button.textContent = label), 2000);
        })
      );
      form.addEventListener("submit", () => {
        try {
          sessionStorage.removeItem(key);
        } catch (error) {
          /* ignore */
        }
      });
      let restored = null;
      try {
        restored = JSON.parse(sessionStorage.getItem(key) || "null");
      } catch (error) {
        restored = null;
      }
      if (Array.isArray(restored) && restored.length === inputs.length) {
        inputs.forEach((input, index) => (input.value = restored[index]));
        setFixed(true);
      } else {
        setFixed(false);
      }
    });
  }

  // Economy: members with several planets show a total row; ▸ shows or hides their planets.
  function initPlanetToggles() {
    document.body.addEventListener("click", (event) => {
      const button = event.target.closest("[data-toggle-planets]");
      if (!button) return;
      const open = button.getAttribute("aria-expanded") !== "true";
      document
        .querySelectorAll(`tr[data-planet-of="${button.dataset.togglePlanets}"]`)
        .forEach((row) => row.classList.toggle("open", open));
      button.setAttribute("aria-expanded", String(open));
      button.textContent = open ? "▾" : "▸";
      button.title = open ? "Planeten ausblenden" : "Planeten anzeigen";
    });
  }

  // Hints on [data-hint] (planet properties, nebulae; user, 2026-12-27): shown after hovering for a second, at once
  // on a tap or with the keyboard focus; one box for the whole page.
  function initTips() {
    let box = null, timer = null, pending = null, current = null, shownAt = 0;
    const hide = () => { clearTimeout(timer); timer = null; pending = null; current = null; if (box) box.hidden = true; };
    const show = (el) => {
      const text = el.dataset.hint;
      if (!text) return;
      if (!box) { box = document.createElement("div"); box.className = "hint-box"; box.setAttribute("role", "tooltip"); document.body.appendChild(box); }
      box.textContent = text;
      box.hidden = false;
      current = el;
      shownAt = Date.now();
      const r = el.getBoundingClientRect(), w = box.offsetWidth, h = box.offsetHeight;
      const left = Math.max(8, Math.min(window.innerWidth - w - 8, r.left));
      const top = r.bottom + h + 8 > window.innerHeight ? r.top - h - 6 : r.bottom + 6;
      box.style.left = left + window.scrollX + "px";
      box.style.top = top + window.scrollY + "px";
    };
    document.addEventListener("mouseover", (e) => {
      const el = e.target.closest && e.target.closest("[data-hint]");
      if (el === current || (el && el === pending)) return;
      clearTimeout(timer); timer = null; pending = null;
      if (!el) { if (current) hide(); return; }
      if (current) hide();
      pending = el;
      timer = setTimeout(() => { pending = null; show(el); }, 1000);
    });
    document.addEventListener("click", (e) => {
      const el = e.target.closest && e.target.closest("[data-hint]");
      if (el && el.dataset.hint) { clearTimeout(timer); timer = null; pending = null; if (current !== el) show(el); else if (Date.now() - shownAt > 400) hide(); }
      else if (current) hide();
    });
    document.addEventListener("focusin", (e) => { const el = e.target.closest && e.target.closest("[data-hint]"); if (el && el.dataset.hint) show(el); });
    document.addEventListener("focusout", hide);
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") hide(); });
    window.addEventListener("scroll", hide, { passive: true });
    document.body.addEventListener("htmx:beforeSwap", hide);
  }

  // Property filters "Muss" and "Ohne" in the scan table (user, 2026-12-27): a button opens a window to tick the
  // properties; "Übernehmen" filters (htmx on the button), "Abbrechen" restores the ticks, a group box ticks its
  // properties, "Leeren" unticks all.
  function initSpecialsDialogs() {
    const groupItems = (box) => {
      const items = [];
      let li = box.closest("li").nextElementSibling;
      while (li && li.classList.contains("specials-item")) { items.push(li.querySelector("input")); li = li.nextElementSibling; }
      return items;
    };
    const sync = (dlg) => dlg.querySelectorAll("input.specials-all").forEach((g) => {
      const items = groupItems(g), on = items.filter((i) => i.checked).length;
      g.checked = on > 0 && on === items.length;
      g.indeterminate = on > 0 && on < items.length;
    });
    const restore = (dlg) => { dlg.querySelectorAll(".specials-item input").forEach((i) => { i.checked = i.defaultChecked; }); sync(dlg); };
    document.addEventListener("click", (e) => {
      const t = e.target.closest && e.target.closest(".specials-open, .specials-none, .specials-cancel, .specials-apply");
      if (!t) return;
      if (t.classList.contains("specials-open")) {
        const dlg = document.getElementById(t.dataset.dialog);
        if (dlg) { restore(dlg); dlg.showModal(); }
        return;
      }
      const dlg = t.closest("dialog");
      if (t.classList.contains("specials-none")) { dlg.querySelectorAll("input[type=checkbox]").forEach((i) => { i.checked = false; i.indeterminate = false; }); }
      else if (t.classList.contains("specials-cancel")) { restore(dlg); dlg.close(); }
      else if (t.classList.contains("specials-apply")) { dlg.dataset.applied = "1"; dlg.close(); }
    });
    document.addEventListener("change", (e) => {
      const dlg = e.target.closest && e.target.closest("dialog.specials-dlg");
      if (!dlg) return;
      if (e.target.classList.contains("specials-all")) groupItems(e.target).forEach((i) => { i.checked = e.target.checked; });
      sync(dlg);
    });
    // closed with Escape or a click outside: the ticks stay as they were
    document.addEventListener("close", (e) => {
      const dlg = e.target;
      if (!dlg.matches || !dlg.matches("dialog.specials-dlg")) return;
      if (dlg.dataset.applied) delete dlg.dataset.applied; else restore(dlg);
    }, true);
    document.addEventListener("click", (e) => { if (e.target.matches && e.target.matches("dialog.specials-dlg")) e.target.close(); });
    const syncAll = () => document.querySelectorAll("dialog.specials-dlg").forEach(sync);
    syncAll();
    document.body.addEventListener("htmx:afterSwap", syncAll);
  }

  function init() {
    labelCardTables();
    initPlanetToggles();
    initDeliverySteps();
    initColumnFilters();
    // a swap may replace only a tbody, so label the whole page again (cells keep existing labels)
    document.body.addEventListener("htmx:afterSwap", () => labelCardTables());
    initHtmxErrors();
    initNav();
    initFilterPanels();
    initClipboardButtons();
    initTips();
    initSpecialsDialogs();
  }

  // filter fields with data-autosubmit send their form on change (Eingefügte Texte)
  document.addEventListener("change", (e) => {
    const el = e.target;
    if (!el.matches || !el.matches("[data-autosubmit]") || !el.form) return;
    if (el.form.requestSubmit) el.form.requestSubmit(); else el.form.submit();
  });

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
