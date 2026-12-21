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

  // "… für Flotte kopieren" on an order: puts the order data for the bookmarklet on the clipboard.
  function initFleetCopy() {
    document.body.addEventListener("click", async (event) => {
      const button = event.target.closest("[data-copy-fleet]");
      if (!button) return;
      const text = button.getAttribute("data-copy-fleet");
      let copied = false;
      try {
        await navigator.clipboard.writeText(text);
        copied = true;
      } catch (error) {
        const area = document.createElement("textarea");
        area.value = text;
        area.style.position = "fixed";
        area.style.opacity = "0";
        document.body.appendChild(area);
        area.select();
        copied = document.execCommand("copy");
        area.remove();
      }
      const label = button.textContent;
      button.textContent = copied ? "kopiert ✓" : "Kopieren nicht möglich";
      setTimeout(() => (button.textContent = label), 2000);
    });
  }

  function init() {
    labelCardTables();
    initFleetCopy();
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
