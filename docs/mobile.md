# Mobile devices

iudb is meant to work on a phone as well as on a desktop. There is no separate mobile site: the
same server-rendered pages adapt through CSS (`core/static/iudb/css/app.css`) and a small script
(`core/static/iudb/js/app.js`). Every page still works without JavaScript.

## How the layout adapts

| Topic | Behaviour below 768 px width | Where |
|---|---|---|
| Page width | Phones: 0.75 rem margin. From 768 px (tablets, desktops) the content uses the full width with a 1.25 rem margin, capped at 1800 px, instead of Pico's fixed container steps | `app.css` (`main.container`) |
| Page headers | Links and buttons in the header nav wrap instead of running off the right edge; buttons get slightly smaller. A button group (`.head-actions`) keeps its buttons together and right-aligned on its own line | `app.css`, e.g. member list |
| Top navigation | Collapses into a "☰ Menü" button; the user menu opens inline | `core/base.html`, `app.js` |
| Tables | Every table sits in `<div class="overflow-auto">` (or `table-scroll`) and scrolls sideways; the first column stays visible | all list and detail templates |
| Wide tables (`table-cards`) | Each row becomes a card: the first cell is the card title, every other cell shows its column name. Sortable headers become a row of sort links ("Sortieren: …"), filter rows (`tr.filter-row`) a two-column grid, sum rows and the table footer become their own cards, and a table nested in a cell (order lines, costs) spans the card width. Cards need JavaScript (`html.js`); without it the table scrolls sideways. Desktop keeps the table | every table with five or more columns: scans, open scans, members, offers, orders, economy, transfers, transfer ranking, universe (players, alliances, systems, statistics, reservations, member planets), sitting, paste list, invites, audit log, parser history; `tests/test_mobile.py` lists them |
| Economy, members with several planets | One total row per member (sum of amounts and production, FP/h, oldest status); ▸ folds out the planets (`app.js`, `initPlanetToggles`). On phones the planet cards are indented with a dashed border. Without JavaScript all rows show. Sorting by status or resource keeps the flat list | economy |
| Member list (`member-cards`) | Compact card: name, rank badge and edit link; play style, government and roles; home planet, visibility and last login, each with a small label; fleeter and absence only when set | members |
| Open scans (`open-cards`) | One line per planet: coordinates, planet type and the button (Reservieren / Erneuern, Löschen); reserved planets get a second line with name and expiry. The column filters fold away behind "Spaltenfilter" like on the scan list (class `has-column-filters`) | open geo scans |
| Scan list (`scan-cards`) | Compact card per planet in a six-column grid: coordinates, type and date; the six values (Eisen, Chemie, Eis, Grav., Leben, Mond) with small labels; specials only if present; owner and button; reservation only if reserved. About five planets per screen, no sideways scrolling. The column filters fold away behind the "Spaltenfilter" button and open by themselves when one is active | scan list |
| Tooltips with lists (`.tip`, text in `data-tip`) | Tap the "(?)" to open, tap elsewhere to close; the box spans the screen width below it. Desktop: on hover, right-aligned below the "(?)". `position: fixed` keeps it from being cut off by a scrolling table | transfer ranking, column "davon Schiffe" |
| Filter forms | Wrapped in `<details class="filter-panel">`; closed unless a filter is active, always open on wide screens | scan list, player list, tech tree list |
| Tech tree map | Pans with one finger, zooms with two (pinch); smaller minimap; the info box spans the width | `techmap.js`, `app.css` |
| Small map on a tech page | Vertical swipes scroll the page instead of panning the map | `app.css` (`touch-action: pan-y`) |
| Touch targets | On touch screens (`pointer: coarse`) inline buttons, chips, subnav links and zoom buttons get bigger | `app.css` |
| Paste page | Button "Aus Zwischenablage einfügen" (needs HTTPS and the browser's permission); the text field turns off auto-correction and capitalisation | `ingest/templates/ingest/paste_form.html`, `ingest/forms.py` |

Rules for new templates:

- Wrap every table in `<div class="overflow-auto">`, except tables nested inside a table cell.
  `tests/test_mobile.py` checks the main list pages.
- For a table with many columns, add `class="table-cards"` to the `<table>`. `app.js`
  (`labelCardTables`) copies the column names from the first header row into `data-label` of
  every body and footer cell, also after htmx swaps. Set `data-label` yourself only where the
  header does not fit (`data-label=""` hides the label, e.g. for buttons). The first cell becomes
  the card title, so put the name or coordinates first.
- Put action buttons of a page header into `<span class="head-actions">` with
  `role="button" class="outline secondary"`, so they stay together and right-aligned.
- Two small buttons in one table cell (e.g. renew ↻ and delete ✕) go into
  `<span class="action-pair">`; otherwise the `.inline-form` rule stacks them.
- Put a large filter form into `<details class="filter-panel">` with `open` when a filter is set.
- Use `.inline-form` for small row buttons so they get the larger touch size.

## Test checklist

Use real devices where possible, otherwise the browser's device emulation (Chrome/Edge: F12,
"Toggle device toolbar", e.g. 390 × 844). Check with a member account that has data.

- [ ] Navigation: menu button opens and closes, all links reachable, user menu (Profil,
      Abmelden) works, Escape closes it.
- [ ] Offers, orders, economy, transfers, ranking lists, universe pages, sitting, admin lists:
      wide tables show one card per row with labels, sort links work, nothing overflows the
      page width. Narrow tables scroll sideways with the first column in place.
- [ ] Filters: closed by default on the phone, open after filtering, htmx updates still work.
- [ ] Tech tree map: pan with one finger, pinch to zoom, tap a node selects it, double tap opens
      it; the small map on a tech page does not block scrolling.
- [ ] Path planner: steps readable, buttons reachable.
- [ ] Genetics planner: traits and options wrap to one column, radio buttons and checkboxes are
      easy to hit, the point summary stays readable.
- [ ] Paste on Android (Chrome) and iOS (Safari): in the game long-press, "Alles auswählen",
      "Kopieren"; in iudb long-press the text field and "Einfügen", or use
      "Aus Zwischenablage einfügen". The result must match the same paste from a desktop.
- [ ] File upload: choose a saved JSON file from the phone's file manager.
- [ ] Reservations: "verlängern", "freigeben" and "löschen" are easy to hit.
- [ ] Desktop still looks unchanged.
