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

  function init() {
    initHtmxErrors();
    initNav();
    initFilterPanels();
    initClipboardButtons();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
