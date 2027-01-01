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
  /* Firefox may block the popup of a bookmarklet (user, 2027-01-01); then the pages are read anyway and a
     button in the game tab opens the iudb window: a click on it counts as the member's own action */
  let win = window.open(IUDB, "iudb_pages", "width=480,height=380");

  /* the smallest clickable element whose text passes the test (menu entries hold a title and a subtitle).
     Visible ones first; in a narrow window (phone, small iPad window) the game folds the menu away, so
     hidden ones count too: their text is read from textContent and a click still reaches the app */
  const CLICKABLE = "a, button, [role=link], [role=button], [role=menuitem], [onclick], label";
  const label = (el) => clean(el.offsetParent !== null ? el.innerText : el.textContent);
  const clickable = (test, hidden = false) => {
    const all = [...document.querySelectorAll(CLICKABLE)].filter((el) => hidden || el.offsetParent !== null);
    const hits = all.filter((el) => test(label(el)));
    hits.sort((a, b) => label(a).length - label(b).length);
    return hits[0] || null;
  };
  /* the button that opens the folded menu in a narrow window */
  const menuToggle = () =>
    [...document.querySelectorAll("button, [role=button], [aria-label]")].find((el) => {
      if (el.offsetParent === null) return false;
      const text = clean(el.innerText), aria = el.getAttribute("aria-label") || "";
      return /^(☰|≡|⋮|menü|menu)$/i.test(text) || /men[uü]|navigation|sidebar|seitenleiste/i.test(aria);
    }) || null;
  const menuEntry = async (test) => {
    let el = clickable(test);
    if (el) return el;
    const toggle = menuToggle();
    if (toggle) { toggle.click(); await sleep(700); el = clickable(test); if (el) return el; }
    return clickable(test, true);
  };
  /* the sidebar ("PLANETENSTATUS", queue) can be folded away too: then read the page with the menu open */
  const sidebarHidden = () => !pageText().includes("PLANETENSTATUS") && (document.body.textContent || "").includes("PLANETENSTATUS");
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
      /* the home planet's entry is "Heimatwelt", every other planet's is "Kolonie" (user, 2027-01-01) */
      name: "Heimatwelt/Kolonie",
      menu: (t) => /^◈?\s*(Heimatwelt|Kolonie)\b/.test(t) && !t.includes("AKTIVER PLANET") && t.length < 80,
      ready: (t) => t.includes("AUSBAUSTATUS") || t.includes("PLANETENÜBERSICHT"),
      show: async () => {},
    },
  ];

  const pages = [];
  const missing = [];
  for (const p of PAGES) {
    const entry = await menuEntry(p.menu);
    if (!entry) { missing.push(p.name + " (Menüpunkt nicht gefunden)"); continue; }
    entry.click();
    if (!(await waitFor(p.ready))) { missing.push(p.name + " (Seite lud nicht)"); continue; }
    await sleep(800);
    await p.show();
    if (sidebarHidden()) { const toggle = menuToggle(); if (toggle) { toggle.click(); await sleep(700); } }
    pages.push({ name: p.name, text: pageText() });
  }
  if (!pages.length) { try { if (win) win.close(); } catch (e) {} alert("iudb: Keine Seite gelesen. " + missing.join(", ")); return; }

  /* hand the texts to the iudb window once it is ready (it answers "iudb-ack") */
  const send = async (w) => {
    let acked = false;
    window.addEventListener("message", (ev) => { if (ev.source === w && ev.data === "iudb-ack") acked = true; });
    const target = new URL(IUDB).origin;
    for (let i = 0; i < 60 && !acked; i++) {
      try { w.postMessage({ iudb: "pages", v: 1, pages, missing }, target); } catch (e) {}
      await sleep(500);
    }
    if (!acked) alert("iudb: Das iudb-Fenster hat nicht geantwortet. Bist du in iudb angemeldet?");
  };
  if (win) { await send(win); return; }

  /* popup was blocked: a button over the game page opens the iudb window on the member's click */
  const box = document.createElement("div");
  box.setAttribute("style", "position:fixed;z-index:2147483647;left:50%;top:20px;transform:translateX(-50%);" +
    "background:rgb(20,24,33);color:rgb(238,238,255);border:1px solid rgb(74,144,217);border-radius:10px;padding:14px 16px;" +
    "font:15px/1.4 system-ui,sans-serif;box-shadow:0 4px 24px rgba(0,0,0,.6);max-width:90vw;text-align:center");
  box.innerHTML = "<div style='margin-bottom:10px'>iudb: " + pages.length + " Seiten gelesen. Der Browser hat das Fenster blockiert.</div>";
  const button = document.createElement("button");
  button.textContent = "An iudb senden";
  button.setAttribute("style", "font:inherit;padding:8px 16px;border-radius:8px;border:0;background:rgb(74,144,217);color:white;cursor:pointer;margin:0 4px");
  const cancel = document.createElement("button");
  cancel.textContent = "Abbrechen";
  cancel.setAttribute("style", "font:inherit;padding:8px 16px;border-radius:8px;border:1px solid rgb(102,102,119);background:transparent;color:rgb(238,238,255);cursor:pointer;margin:0 4px");
  box.append(button, cancel);
  document.body.appendChild(box);
  cancel.addEventListener("click", () => box.remove());
  button.addEventListener("click", () => {
    const w = window.open(IUDB, "iudb_pages", "width=480,height=380");
    if (!w) { alert("iudb: Das Fenster wurde wieder blockiert. Bitte Pop-ups für iceuniverse.de erlauben (Hinweis in der Adresszeile bzw. unten im Browser)."); return; }
    box.remove();
    send(w);
  });
})();
