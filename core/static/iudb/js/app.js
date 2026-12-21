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
        // fixing also copies, so the member only clicks the bookmark in the game; with resources and
        // ships both, the resources are copied first and the ships button stays for the second flight
        const kind = Object.keys(current.resources).length ? "resources" : "ships";
        const button = copyButtons.find((candidate) => candidate.dataset.copyDelivery === kind);
        if (button) copyKind(kind, button);
      });
      change.addEventListener("click", () => setFixed(false));
      const copyKind = async (kind, button) => {
        const payload = {
          iudb: "fleet-order",
          v: 1,
          order: order.order,
          target: order.target,
          mission: order.missions[kind],
          [kind]: amounts()[kind],
        };
        const copied = await copyText(JSON.stringify(payload));
        const label = button.dataset.label || button.textContent;
        button.dataset.label = label;
        button.textContent = copied ? "kopiert ✓" : "Kopieren nicht möglich";
        setTimeout(() => (button.textContent = label), 2500);
        return copied;
      };
      copyButtons.forEach((button) =>
        button.addEventListener("click", () => copyKind(button.dataset.copyDelivery, button))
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
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
