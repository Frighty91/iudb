// iudb bookmarklet "Planetenübersicht/Gebäude/Forschung/Wirtschaft senden" for IceUniverse.
//
// The member clicks it in the open game tab. It opens the iudb window first (a popup only opens
// right after the click), then switches inside the game (a React app, the tab does not reload) to
// "Gebäude", "Forschung", "Wirtschaft" and "Heimatwelt", shows hidden buildings and finished research,
// reads each page's text and hands the texts to the iudb window, which files them like pasted pages.
// It only reads pages the member can open; it never builds, researches or sends anything.
//
// The game's HTML is not documented, so menu entries and switches are found by their visible German
// text. Served by ingest/bookmarklet.py as a javascript: link: lines starting with "//" are dropped
// there, so use /* */ comments inside the function. __IUDB_URL__ is replaced with the iudb window.
(async () => {
  const IUDB = "__IUDB_URL__";
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const clean = (text) => (text || "").replace(/\s+/g, " ").trim();
  const pageText = () => (document.body && document.body.innerText) || "";
  const win = window.open(IUDB, "iudb_pages", "width=480,height=380");
  if (!win) { alert("iudb: Das Fenster wurde blockiert. Bitte Pop-ups für das Spiel erlauben und erneut klicken."); return; }

  /* the smallest clickable element whose text passes the test (menu entries hold a title and a subtitle) */
  const clickable = (test) => {
    const all = [...document.querySelectorAll("a, button, [role=link], [role=button], [role=menuitem], [onclick], label")];
    const hits = all.filter((el) => el.offsetParent !== null && test(clean(el.innerText)));
    hits.sort((a, b) => clean(a.innerText).length - clean(b.innerText).length);
    return hits[0] || null;
  };
  const waitFor = async (test, ms = 12000) => {
    const end = Date.now() + ms;
    while (Date.now() < end) { if (test(pageText())) return true; await sleep(250); }
    return false;
  };
  const count = (re) => (pageText().match(re) || []).length;

  const PAGES = [
    {
      name: "Gebäude",
      menu: (t) => t.includes("Planeten ausbauen"),
      ready: (t) => t.includes("GEBÄUDEKOMPLEX") || t.includes("Gebäudeausbau"),
      /* hidden buildings: the switch reads "… einblenden/anzeigen" while they are hidden, "… verbergen" when shown */
      show: async () => {
        const sw = clickable((t) => /(ausgeblendet|gebäude)/i.test(t) && /(einblenden|anzeigen)/i.test(t) && !/verbergen/i.test(t) && t.length < 60);
        if (sw) { sw.click(); await sleep(1200); }
      },
    },
    {
      name: "Forschung",
      menu: (t) => t.includes("Technologien entwickeln"),
      ready: (t) => t.includes("FORSCHUNGSZENTRUM") || t.includes("Technologien"),
      /* finished research: shown when the page lists "Abgeschlossen"; otherwise switch it on */
      show: async () => {
        if (count(/✓ Abgeschlossen/g) > 0) return;
        const sw = clickable((t) => /abgeschlossene forschungen anzeigen/i.test(t) && t.length < 60);
        if (!sw) return;
        const box = sw.querySelector("input[type=checkbox]") || (sw.htmlFor && document.getElementById(sw.htmlFor));
        if (box && box.checked) return;
        sw.click();
        await sleep(1200);
      },
    },
    {
      /* economy page (user, 2026-12-30): tax table and resources of the active planet */
      name: "Wirtschaft",
      menu: (t) => t.includes("Produktion & Verbrauch"),
      ready: (t) => t.includes("Wirtschaftsübersicht") || t.includes("Gesamtwirtschaft"),
      show: async () => {},
    },
    {
      name: "Heimatwelt",
      menu: (t) => /^◈?\s*Heimatwelt\b/.test(t) && !t.includes("AKTIVER PLANET") && t.length < 80,
      ready: (t) => t.includes("AUSBAUSTATUS") || t.includes("PLANETENÜBERSICHT"),
      show: async () => {},
    },
  ];

  const pages = [];
  const missing = [];
  for (const p of PAGES) {
    const entry = clickable(p.menu);
    if (!entry) { missing.push(p.name + " (Menüpunkt nicht gefunden)"); continue; }
    entry.click();
    if (!(await waitFor(p.ready))) { missing.push(p.name + " (Seite lud nicht)"); continue; }
    await sleep(800);
    await p.show();
    pages.push({ name: p.name, text: pageText() });
  }
  if (!pages.length) { try { win.close(); } catch (e) {} alert("iudb: Keine Seite gelesen. " + missing.join(", ")); return; }

  /* hand the texts to the iudb window once it is ready (it answers "iudb-ack") */
  let acked = false;
  window.addEventListener("message", (ev) => { if (ev.source === win && ev.data === "iudb-ack") acked = true; });
  const target = new URL(IUDB).origin;
  for (let i = 0; i < 60 && !acked; i++) {
    try { win.postMessage({ iudb: "pages", v: 1, pages, missing }, target); } catch (e) {}
    await sleep(500);
  }
  if (!acked) alert("iudb: Das iudb-Fenster hat nicht geantwortet. Bist du in iudb angemeldet?");
})();
