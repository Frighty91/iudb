// iudb bookmarklet "aktuelle Bestellung ausfüllen" for the fleet page of IceUniverse.
//
// The member copies an order in iudb ("Für Flotte kopieren"), opens the fleet page in the game and
// clicks the bookmark. The script reads the order from the clipboard and fills the fleet form
// step by step: ships, galaxy, system, target position, mission, resource amounts. It waits a
// moment after every step because the game loads the next select lists after each choice.
// It never sends the fleet: the member checks the form and sends it in the game.
//
// The game's HTML is not documented, so fields are found by their visible German labels.
// Served by logistics/views.py (fleet_bookmarklet) as a javascript: link: lines starting with
// "//" are dropped there, so use /* */ comments inside the function.
(async () => {
  /* game labels */
  const RESOURCE_CLASS = { Eisen: 1, Stahl: 1, VV4A: 1, Chemie: 1, Eis: 2, Wasser: 2, Energie: 2 };
  const STEP_MS = 450;
  const notes = [];
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const clean = (text) => (text || "").replace(/\s+/g, " ").trim();
  const number = (text) => parseInt(String(text).replace(/[^\d]/g, ""), 10) || 0;

  /* read the order from the clipboard, or let the member paste it */
  let raw = "";
  try {
    raw = await navigator.clipboard.readText();
  } catch (error) {
    raw = "";
  }
  if (!raw.includes('"iudb"')) {
    raw = window.prompt("iudb: Bestellung hier einfügen (Strg+V). In iudb vorher „Für Flotte kopieren“ klicken.") || "";
  }
  let order;
  try {
    order = JSON.parse(raw);
  } catch (error) {
    order = null;
  }
  if (!order || order.iudb !== "fleet-order") {
    window.alert("iudb: Keine Bestellung in der Zwischenablage. In iudb bei der Bestellung „Für Flotte kopieren“ klicken.");
    return;
  }

  /* the planet block whose fleet selection is open (the game shows one block per planet);
     all searches stay inside it, so the menu on the left is never used */
  const openButton = () =>
    document.querySelector(".iu-fleet-selection-button[aria-expanded='true']") ||
    Array.from(document.querySelectorAll("button")).find((b) => /Flottenauswahl schlie/i.test(b.textContent));
  if (!openButton()) {
    /* closed: the button reads "Flotte zusammenstellen"; with several planets take the one on screen */
    const closed = Array.from(document.querySelectorAll("button")).filter(
      (b) => b.matches(".iu-fleet-selection-button") || /Flotte zusammenstellen|Flottenauswahl .ffnen/i.test(b.textContent)
    );
    const visible = closed.filter((b) => {
      const box = b.getBoundingClientRect();
      return box.height > 0 && box.bottom > 0 && box.top < window.innerHeight;
    });
    const button = closed.length === 1 ? closed[0] : visible.length === 1 ? visible[0] : null;
    if (!button) {
      window.alert(
        closed.length
          ? "iudb: Bitte zuerst beim Startplaneten „Flotte zusammenstellen“ klicken."
          : "iudb: Keine Flottenauswahl gefunden. Bitte die Flottenübersicht öffnen."
      );
      return;
    }
    button.click();
    for (let i = 0; i < 30 && !openButton(); i++) await new Promise((resolve) => setTimeout(resolve, 150));
    await new Promise((resolve) => setTimeout(resolve, 450));
  }
  const scope =
    (openButton() && (openButton().closest(".iu-fleet-location") || openButton().closest(".iu-fleet"))) ||
    document.querySelector(".iu-fleet") ||
    document.body;
  /* the flight order part (mission, amounts) may sit outside the planet block */
  const area = scope.closest(".iu-fleet") || document.querySelector(".game-main") || document.body;

  /* setting values so that the game's framework notices them */
  const setValue = (element, value) => {
    const proto = element instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, "value").set.call(element, String(value));
    element.dispatchEvent(new Event("input", { bubbles: true }));
    element.dispatchEvent(new Event("change", { bubbles: true }));
  };
  const textNodes = (pattern, root = scope) => {
    const found = [];
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT);
    while (walker.nextNode()) {
      const element = walker.currentNode;
      if (element.closest("script, style, select, option, nav")) continue;
      const own = clean(Array.from(element.childNodes).filter((n) => n.nodeType === 3).map((n) => n.textContent).join(" "));
      if (own && pattern.test(own)) found.push(element);
    }
    return found;
  };
  const following = (element, tag) => {
    const node = document.evaluate(`following::${tag}[1]`, element, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null).singleNodeValue;
    return node && area.contains(node) ? node : null;
  };
  /* a text counts as label only if the next control fits (menus may contain the same words) */
  const controlAfter = (pattern, tag, accept = () => true) => {
    for (const root of scope === area ? [scope] : [scope, area]) {
      for (const label of textNodes(pattern, root)) {
        /* the control may sit inside the label (<label>Mission <select>) or follow it */
        for (const control of [label.querySelector(tag), following(label, tag)]) {
          if (control && accept(control)) return control;
        }
      }
    }
    return null;
  };
  const optionsMatch = (optionPattern) => (select) =>
    Array.from(select.options).some((o) => optionPattern.test(clean(o.textContent)));
  /* target selects of the game: galaxy, system, position in "iu-fleet-target-select" */
  const targetSelects = () => Array.from(scope.querySelectorAll(".iu-fleet-target-select select"));
  const formSelect = () => targetSelects()[0] || controlAfter(/^Galaxie$/, "select", optionsMatch(/^Galaxie\b/i));
  const waitFor = async (find, timeout = 5000) => {
    const end = Date.now() + timeout;
    for (;;) {
      const result = find();
      if (result) return result;
      if (Date.now() > end) return null;
      await sleep(150);
    }
  };
  const chooseOption = async (labelPattern, optionPattern, what, index = -1) => {
    const option = await waitFor(() => {
      const fits = optionsMatch(optionPattern);
      const known = index >= 0 ? targetSelects()[index] : null;
      const select = known && fits(known) ? known : controlAfter(labelPattern, "select", fits);
      if (!select) return null;
      const match = Array.from(select.options).find((o) => optionPattern.test(clean(o.textContent)));
      return match ? { select, match } : null;
    });
    if (!option) {
      notes.push(`${what} nicht gefunden`);
      return false;
    }
    setValue(option.select, option.match.value);
    await sleep(STEP_MS);
    return true;
  };

  /* ship rows: every number field above the "Galaxie" select; its row is the largest block that
     contains only this field. Name = first text with letters, available = last plain number. */
  const shipRows = () => {
    const typed = Array.from(scope.querySelectorAll(".iu-fleet-selection-type"))
      .map((row) => {
        const input = row.querySelector("input");
        const name = clean((row.querySelector("span") || row).textContent.split("\n")[0]);
        const small = row.querySelector("small");
        const available = number(input && input.max) || number(small && small.textContent);
        const kind = /hyperraum/i.test(name) ? "hyper" : /systemtransporter/i.test(name) ? "system" : "";
        const cargo = (name.match(/Klasse\s*(\d)/i) || [])[1];
        return { name, base: clean(name.split("(")[0]), input, available, kind, cargo: cargo ? +cargo : 0 };
      })
      .filter((ship) => ship.input && ship.name);
    if (typed.length) return typed;
    const galaxySelect = formSelect();
    if (!galaxySelect) return [];
    const rows = [];
    for (const input of document.querySelectorAll("input")) {
      if (!/^(number|text|)$/.test(input.type || "")) continue;
      if (!(input.compareDocumentPosition(galaxySelect) & Node.DOCUMENT_POSITION_FOLLOWING)) continue;
      let row = input.parentElement;
      while (row.parentElement && row.parentElement.querySelectorAll("input").length === 1) row = row.parentElement;
      const texts = [];
      const walker = document.createTreeWalker(row, NodeFilter.SHOW_TEXT);
      while (walker.nextNode()) {
        const text = clean(walker.currentNode.textContent);
        if (text) texts.push(text);
      }
      const name = texts.find((t) => /[A-Za-zÄÖÜäöü]/.test(t)) || "";
      const numbers = texts.filter((t) => /^\d[\d.]*$/.test(t));
      if (!name || !numbers.length) continue;
      const kind = /hyperraum/i.test(name) ? "hyper" : /systemtransporter/i.test(name) ? "system" : "";
      const cargo = (name.match(/Klasse\s*(\d)/i) || [])[1];
      rows.push({
        name,
        base: clean(name.split("(")[0]),
        input,
        available: numbers.length ? number(numbers[numbers.length - 1]) : 0,
        kind,
        cargo: cargo ? +cargo : 0,
      });
    }
    return rows;
  };

  const ships = shipRows();
  if (!ships.length) {
    window.alert("iudb: Keine Schiffsauswahl gefunden. Bitte die Flottenübersicht mit geöffneter Flottenauswahl verwenden.");
    return;
  }
  const startText = clean((scope.querySelector(".iu-fleet-selection-body > strong") || textNodes(/^Start:/)[0] || {}).textContent);
  const startGalaxy = number((startText.match(/(\d+)\s*[-:]/) || [])[1]);
  const [galaxy, system, position] = order.target;

  /* 0. visibility: the game lists only systems in range. Choose the galaxy first and stop at once
     if the target system is not offered. */
  const galaxyPattern = new RegExp(`^Galaxie\\s+${galaxy}$`);
  const systemPattern = new RegExp(`^System\\s+${system}$`);
  if (!(await chooseOption(/^Galaxie$/, galaxyPattern, `Galaxie ${galaxy}`, 0))) {
    window.alert(`iudb: Galaxie ${galaxy} ist von diesem Planeten aus nicht erreichbar. Es wurde nichts eingetragen.`);
    return;
  }
  const systemList = await waitFor(() => {
    const select = targetSelects()[1] || controlAfter(/^Sonnensystem$/, "select", optionsMatch(/^System\s+\d+/));
    return select && optionsMatch(/^System\s+\d+/)(select) ? select : null;
  });
  if (systemList && !optionsMatch(systemPattern)(systemList)) {
    window.alert(
      `iudb: Das Zielsystem ${galaxy}:${system} ist nicht in deiner Sichtweite (nicht in der Liste „Sonnensystem“). ` +
        "Es wurde nichts eingetragen. Bitte einen anderen Startplaneten wählen."
    );
    return;
  }

  /* capacity shown as "Frachtkapazität Klasse 1 … 2.500 / 5.000": used (cargo and fuel) / total */
  const load = (cargoClass) => {
    const label = textNodes(new RegExp(`Frachtkapazit.t\\s+Klasse\\s+${cargoClass}`, "i"), area)[0];
    /* "Klasse 1" and "12.000 / 25.000" are separate elements without a space between them, so
       only an element whose own text is just "x / y" counts */
    const ratio = /^([\d.]+)\s*\/\s*([\d.]+)$/;
    let box = label;
    for (let i = 0; i < 4 && box; i++, box = box.parentElement) {
      for (const element of [box, ...box.querySelectorAll("*")]) {
        const match = clean(element.textContent).match(ratio);
        if (match) return { used: number(match[1]), total: number(match[2]) };
      }
    }
    return { used: 0, total: 0 };
  };
  const capacity = (cargoClass) => load(cargoClass).total;
  const transporters = {};

  /* 1. ships */
  if (order.mission === "Übergeben") {
    for (const [name, count] of Object.entries(order.ships || {})) {
      const ship = ships.find((s) => s.base.toLowerCase() === name.toLowerCase()) || ships.find((s) => s.name.toLowerCase().startsWith(name.toLowerCase()));
      if (!ship) {
        notes.push(`Schiff „${name}“ nicht gefunden`);
        continue;
      }
      const amount = ship.available ? Math.min(count, ship.available) : count;
      if (amount < count) notes.push(`${name}: nur ${amount} von ${count} verfügbar`);
      setValue(ship.input, amount);
      await sleep(STEP_MS);
    }
  } else {
    const needed = {};
    for (const [resource, amount] of Object.entries(order.resources || {})) {
      const cargoClass = RESOURCE_CLASS[resource];
      if (!cargoClass) {
        notes.push(`${resource}: unbekannte Frachtklasse, bitte selbst eintragen`);
        continue;
      }
      needed[cargoClass] = (needed[cargoClass] || 0) + amount;
    }
    const sameGalaxy = startGalaxy && startGalaxy === galaxy;
    for (const [cargoClass, amount] of Object.entries(needed)) {
      const fitting = ships.filter((s) => s.cargo === +cargoClass && s.available > 0);
      const preferred = fitting.filter((s) => s.kind === (sameGalaxy ? "system" : "hyper"));
      const candidates = sameGalaxy ? [...preferred, ...fitting.filter((s) => s.kind === "hyper")] : preferred;
      if (!candidates.length) {
        notes.push(`kein passender Transporter für Frachtklasse ${cargoClass}`);
        continue;
      }
      transporters[cargoClass] = candidates;
      for (const ship of candidates) {
        let count = number(ship.input.value);
        while (capacity(cargoClass) < amount && count < ship.available) {
          count += 1;
          setValue(ship.input, count);
          await sleep(STEP_MS);
        }
        if (capacity(cargoClass) >= amount) break;
      }
      if (capacity(cargoClass) < amount) notes.push(`Frachtklasse ${cargoClass}: Laderaum reicht nicht für ${amount.toLocaleString("de-DE")}`);
    }
  }

  /* 2. target, 3. mission */
  const galaxySelect = targetSelects()[0];
  if (!galaxySelect || !galaxyPattern.test(clean((galaxySelect.selectedOptions[0] || {}).textContent))) {
    await chooseOption(/^Galaxie$/, galaxyPattern, `Galaxie ${galaxy}`, 0);
  }
  await chooseOption(/^Sonnensystem$/, systemPattern, `System ${system}`, 1);
  await chooseOption(/^Zielposition$/, new RegExp(`^${galaxy}\\s*[-:]\\s*${system}\\s*[-:]\\s*${position}\\b`), `Zielposition ${galaxy}:${system}:${position}`, 2);
  /* game options: "Stationieren", "Transportieren", "Flotte übergeben", "Geosondierung" */
  const missionPattern = order.mission === "Übergeben" ? /übergeben/i : /^Transportieren$/i;
  await chooseOption(/^Mission$/, missionPattern, `Mission „${order.mission}“`);

  /* 4. resource amounts */
  if (order.mission !== "Übergeben") {
    for (const [resource, amount] of Object.entries(order.resources || {})) {
      if (!RESOURCE_CLASS[resource]) continue;
      const input = await waitFor(() => controlAfter(new RegExp(`^${resource}\\s*·`), "input"), 2500);
      if (!input) {
        notes.push(`Feld „${resource}“ nicht gefunden`);
        continue;
      }
      setValue(input, amount);
      await sleep(STEP_MS);
    }
  }

  /* 5. fuel also takes cargo space and is known only now: add transporters while overloaded */
  for (const [cargoClass, candidates] of Object.entries(transporters)) {
    for (const ship of candidates) {
      let count = number(ship.input.value);
      while (load(cargoClass).used > load(cargoClass).total && count < ship.available) {
        count += 1;
        setValue(ship.input, count);
        await sleep(STEP_MS * 2);
      }
    }
    const final = load(cargoClass);
    if (final.used > final.total) notes.push(`Frachtklasse ${cargoClass}: überladen (${final.used.toLocaleString("de-DE")} / ${final.total.toLocaleString("de-DE")})`);
  }

  window.alert(
    `iudb: Bestellung #${order.order} eingetragen.` +
      (notes.length ? `\n\nBitte prüfen:\n- ${notes.join("\n- ")}` : "") +
      "\n\nBitte alles prüfen und die Flotte selbst absenden."
  );
})();
