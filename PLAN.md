# Plan

Ideas, user feedback and open topics for iudb. One section per topic. When a topic is done,
note the commit or PR and move it to "Done"; drop it if it is rejected (with a short reason).

Status values: `idea` (not yet evaluated), `open` (agreed, not started), `in progress`,
`blocked`, `done`, `rejected`.

## Open

### Data growth and retention

- **Status:** in progress (implemented and deployed 2026-12-11, cron job running; off-server copies
  and `VACUUM` open)
- **Source:** maintainer, 2026-12-11, after checking the production database
- **Area:** `ingest` (`Paste`), `core/cleanup.py`, `manage.py cleanup` / `backup`, `docs/operations.md`

Production check on 2026-12-11 (three days of use): SQLite file 4.4 MB, of which 2.5 MB are raw
texts in `ingest_paste`. Four API exports alone were 1.2 MB (`api_buildings` 330 KB,
`api_research` 200 KB, `api_ranking` 90 KB each); ordinary page copies are 1–3 KB. About
250 KB a day without API exports, up to about 3.6 MB a day if all members paste API exports
daily. History tables grow by a few hundred rows a day (`universe_playerscore` about 475).
There was no retention rule and no backup job for iudb on the server.

Done (2026-12-11):

- Texts of 8 KB or more are stored zlib-compressed (`Paste.text_zlib`, read and written through
  `Paste.raw_text`); migration `ingest.0002` converts existing ones. On a copy of the production
  database: 13 texts compressed to 166 KB, all 281 texts are still recognized by the same
  parser, file 4.4 → 3.0 MB after `VACUUM`. Raw texts are still never deleted.
- `manage.py cleanup` with tasks registered per app (`@cleanup_task` in `<app>/cleanup.py`):
  audit log after 365 days, login logs after 90 days, expired sessions, player scores thinned to
  the day's last value after 30 days. Periods are settings (`IUDB_KEEP_*`, `0` = keep forever).
- `manage.py backup` for SQLite: daily file in `/data/backups`, keeps 14.
- Metrics `iudb_database_bytes` and `iudb_last_backup_timestamp_seconds`.

Still open:

- Checked 2026-12-13: the daily cron job runs on the server since 2026-12-11 (03:30,
  `backup && cleanup`, log in `~/backup/iudb-cron.log`). Backups of 11, 12 and 13 December exist
  in `/data/backups`; `cleanup` ran without errors and has deleted nothing yet.
- Copy backups off the server: they lie in the same Docker volume as the database.
- Run `VACUUM` once (short downtime, best together with a deploy); the database is still
  4.4 MB.
- Check later whether the retention periods fit, and whether `economy_planetstatus` (one row per
  paste with a status sidebar) or tech item revisions need thinning too.

### Review the geo scan rating

- **Status:** in progress (first version implemented; weights still need checking in the game)
- **Source:** maintainer, 2026-12-09
- **Area:** `scans` (`scans/rating.py`, `scans/filters.py`, `SiteSettings`)

Goal: check whether the rating fits the game. Decide which values should lead to which rating,
then write the rules down (in `docs/` and as help text on the scan pages).

Removed (2026-12-27, user: "Punktebewertung komplett raus"): score, tiers, their settings, `rating_stats`
and docs/rating.md are gone. History below for reference.

Done (2026-12-09):

- New score ("Punkte") modelled on the iwdb (see below): densities + life conditions / 4 + moon +
  special properties. Moon and special points are site settings. Sortable, filterable
  ("Punkte ab"), in the CSV export, with a breakdown on the planet page and in the tooltip.
- The tier ("sehr gut" / "mittel" / "schwach") is derived from the score with point thresholds
  (defaults 250 / 150, site settings) instead of life conditions; at first it was based on life
  conditions only, which contradicted the score (e.g. 292 points but "schwach").
  "Eisquelle" stays a separate mark for ice planets without life conditions.
- The tier filter follows `rate()`; new filter "schwach".
- Explanation box "So wird bewertet" on the scan list.
- `manage.py rating_stats` shows the score distribution to choose the thresholds.

Still open:

- Are the weights right for IceUniverse (iron and chemicals full, ice density half, life
  conditions a quarter)? They come from Icewars.
- Point values for special properties are guesses: Gold +30 and Natürliche Quelle +5 are taken
  from the iwdb (Gold, mystische Quelle), Wenig Rohstoffe −25 is our own guess. Which specials
  exist in the game, and what do they do?
- Gravity and the natural ice amount (`ice_amount`) do not count yet. Does high gravity cost
  something (e.g. higher costs), and should ice planets be rated by `ice_amount`?
- Are 250 / 150 points the right tier thresholds? Check with `rating_stats` once there are
  enough real scans (the test data ranges from 167 to 292).
- Does one score fit all uses, or are separate ratings needed (settlement vs. resources)?
  Decision (2026-12-20, user): the values depend on the purpose, so the scan list no longer
  shows rating and points (still on the planet page and in the CSV). New scans have no ice
  amount, so that column and filter are gone from the list too.

Reference: rating of the old iwdb (`rating()` in `includes/function.php`, identical in the
local archive r281 and in GitHub Olias/iwdb):

```
Rohstoffe = Eisengehalt + Chemievorkommen + Eisdichte / 2 + Lebensbedingungen / 4
Teiler    = Gebäudekosten × Gebäudedauer × Schiffskosten × Schiffsdauer   (0 → 1)
Rating    = Rohstoffe / Teiler + Besonderheiten
```

Specials: Asteroidengürtel +40, Gold +30, roter Nebel +30, Mond +25, gelber/grüner/violetter
Nebel +15, blauer Nebel +10, Ureinwohner +5, mystische Quelle +5, instabiler Kern −50,
planetarer Ring −50. The number was coloured by life conditions only: red < 75 %, yellow
75–95 %, green ≥ 95 %. IceUniverse reports have no cost or duration modifiers, so iudb has no
divisor.

### Import JSON from the game API

- **Status:** in progress (research, buildings, ranking, galaxy list, systems, solar system with
  geo scans and file upload done, 2026-12-10)
- **Source:** user, 2026-12-10, based on observations of the game front end
- **Area:** `ingest/parsers/api_json.py`, `techtree` (`TechItem.game_id`)

Members paste or upload JSON responses of `api.iceuniverse.de` (`/research`,
`/buildings?planetId=…`, `/ranking/overview`, galaxy list, systems of a galaxy, solar system)
copied from the browser's developer tools. iudb never calls the API and
accepts no cookies. See `docs/parser.md`.

Open:

- **Permission:** whether using the API is allowed is not confirmed. Ask the operator. If it is
  not allowed, remove the parsers (stored pastes stay and are shown as unrecognized after
  `reparse`).
- The level of detail may change at any time (alpha); the parsers are tolerant, but expect to
  bump their versions.
- Not yet: `/planet`, `/planets`, `/shipyard`.
- Solar system JSON: the text label for colonies other than the home world is assumed to be
  "Kolonie"; check against a system view with a colony.
- Done 2026-12-13: summary page "Techtree-Änderungen" (`/techtree/aenderungen/`) lists the
  `TechItemRevision` entries grouped by pasted text, newest first, with readable lines
  (costs per resource, added/removed requirements); texts that only created items are hidden
  unless `?neu=1`.
- Text pastes of a name that exists as research and building ("Biosphären") now go to the item
  of the matching kind, but an older database may already have mixed them into one item.

### Better use on mobile devices

- **Status:** in progress (implemented 2026-12-11; test on real Android and iOS devices open)
- **Source:** user, 2026-12-11
- **Area:** `core` (base layout, `app.css`, `app.js`), templates of all apps

Members should be able to use iudb comfortably on a phone. Described in
[docs/mobile.md](docs/mobile.md) with a test checklist.

Done (2026-12-11):

- Top navigation collapses into a "☰ Menü" button below 768 px; the user menu opens inline.
- All tables scroll horizontally with a sticky first column on small screens.
- Filter forms (scan list, players, tech tree) fold into a "Filter" panel on phones, open when a
  filter is active.
- Tech tree map: pinch zoom with two fingers, smaller minimap, full-width info box; the small map
  on a tech page lets vertical swipes scroll the page.
- Paste page: button "Aus Zwischenablage einfügen", phone instructions in the help text,
  auto-correction and capitalisation turned off.
- Larger touch targets on touch screens (inline buttons such as verlängern, freigeben, löschen;
  chips, subnav, zoom buttons).
- Fixed 2026-12-13 after a user report: the entries of the inline user menu could not be tapped,
  because Pico's full-screen close overlay of the open dropdown covered them.

Still open:

- Test on real devices (paste on Android and iOS, file upload, pinch zoom) with the checklist.
- Cards instead of tables for the widest lists, if horizontal scrolling turns out to be
  unpleasant in practice.

**Features from the old iwdb.** The topics below come from a comparison with the old iwdb (local archive r281 and the newer
GitHub version Olias/iwdb, 2012) on 2026-12-11. Marks: *(GitHub)* only in the GitHub version,
*(removed in GitHub)* in r281 but removed later, reason unknown. Topics that depend on game
features IceUniverse does not have yet are `blocked` until the game offers them.

Done (2026-12-20):

- Every table with five or more columns becomes one card per row on phones (offers, orders,
  economy, transfers, rankings, universe pages, sitting, admin lists). `app.js` fills in the
  labels from the header; without JavaScript the tables scroll sideways as before.
- Scan list on phones (2026-12-20): compact six-column cards (about five planets per screen,
  no sideways scrolling); column filters behind the "Spaltenfilter" button.
- Open geo scans on phones (2026-12-20): one line per planet with the button, reserved planets
  with a second line; same "Spaltenfilter" button.
- Member list on phones (2026-12-20): compact three-row cards (about five members per screen).
- Economy (2026-12-21, user): members with several planets show their total; the planets fold out.

### Fetch reports through official share links

- **Status:** blocked (the game does not offer share links yet)
- **Source:** user, 2026-12-11; iwdb `s_geoxml`, `s_sbxml`, `s_kbxml` *(GitHub)*
- **Area:** `ingest`

The iwdb fetched geo, ship and battle reports through XML links the game provided. Cryon plans
shareable survey reports for IceUniverse. A link the game offers for sharing is a wanted,
supported feature, so a member may paste such a link and iudb fetches the report once. This
may later apply to other report types too.

- Design rule 8 in `AGENTS.md` allows this since 2026-12-11 (what the game allows is not
  blocked); still no scraping, bots or game logins.
- Store the fetched content as a `Paste` like any other text, so `reparse` works.
- The parser must produce the same `geo_scan` records as the text parser.

### Record failed scans

- **Status:** idea
- **Source:** iwdb `s_fehlscan` *(GitHub)*
- **Area:** `ingest/parsers`, `scans`

Store failed surveys so members see that a planet was tried and when. Needs a fixture of a
failed survey in IceUniverse.

### Military features

- **Status:** blocked (depends on fleets and combat in IceUniverse)
- **Source:** iwdb `schiffe`, `s_schiffsuebersicht`, `s_*_flotten`, `angriffe`, `kbp`,
  `m_raidview`, `s_scan`, `s_gebaeudescan`
- **Area:** new app

- Fleet overview of the alliance from the shipyard or fleet pages (`/shipyard` JSON is still
  open in "Import JSON from the game API").
- Own and foreign fleet movements *(GitHub)*.
- Coordinate attacks: list incoming attacks on members, a member takes over the defense and
  releases it again *(GitHub)*.
- Battle reports and raid statistics per member and planet.
- Espionage scans: ships and buildings of foreign planets.

### Economy and logistics

- **Status:** in progress (alliance treasury bookings count in the transfer ranking)
- **Source:** iwdb `m_ress`, `s_production`, `s_resskolo`, `m_bestellung*`, `m_handel_*`,
  `m_lieferung`, `m_kasse`, `m_transferliste`
- **Area:** `economy`, `logistics`

Done: orders, production and resources, transfers (see Done). Open:

- **Alliance treasury:** parser `alliance_treasury` reads the page Allianzen → Allianzkasse
  (copy of 2026-12-22). Bookings are stored once each (`TreasuryEntry`). Decisions (user,
  2026-12-22): Allianzsteuer and Einzahlung count as credits sent, Auszahlung as credits
  received by the recipient, inside the transfer ranking under Credits, with an own weight
  "Allianzkasse (Credits)" that admins set. "Meine Steuerhistorie" counts for the page owner
  (user, 2026-12-22), because the transaction history only keeps the latest 100 bookings.
  Open: deposits and payouts older than the latest 100 bookings stay unknown unless someone
  pasted the page in time; a page of its own with balance history and
  deposits per member, if wanted.
- Trade ads and incoming deliveries *(GitHub)*: incoming deliveries could come from the fleet
  page ("Flotte"), which has no copy yet.

### Calculators

- **Status:** idea
- **Source:** iwdb `m_frachtkapa`, `m_effektiv`
- **Area:** `techtree` or new app

Number of transporters for an amount of resources, and ship class effectiveness. Needs the
ship values (capacity, classes) from the tech tree pages.

### Sitter orders without logins

- **Status:** idea
- **Source:** iwdb `sitterauftrag`, `sitterliste`, `dauerauftraege`
- **Area:** new app

Members post tasks for colleagues ("Forschung X starten um …"), one-off or recurring, with a
history of who did what. No game passwords are stored (design rule 8). Only useful if
IceUniverse allows sitting; check the game rules first.

### Reset at round end

- **Status:** idea
- **Source:** iwdb `m_reset` *(removed in GitHub)*
- **Area:** management command

Clear round data (owners, scans, owned marks) while keeping members and settings. Only if
IceUniverse gets rounds.

## Done

### Forgotten password: one-time link

- Done (user, 2026-12-28): an admin makes a one-time link on the member's page (`PasswordResetLink`, valid 24 h,
  used once, shown once, a new one ends the old one, only the hash stored); the member sets a new password with it,
  a login lockout for that name is lifted; both logged in the Protokoll.

### Start planner after a restart

- **Status:** done (2026-12-22)
- **Source:** user, 2026-12-22
- **Area:** `techtree` (`start_planner` view, `start_planner.json`), `core/static/iudb/js/start-planner.js`

Planer → Zielplaner (formerly Startplaner; tab next to Pfadplaner like the scan pages), visible with the role permission "Planer: Zielplaner nutzen" (admin role
by default). The browser simulates a restart without buildings until "Kolonie auf felsigen
Planeten": one building at a time (the game queue), research in parallel, production, workers,
population growth and the staffelung of small research labs. The page lists when to queue
which building and research, with a timeline. Data is the game catalogue of 2026-12-10, not the
tech tree in the database. The Bauarbeitersiedlung gives a second building slot until "Race into Space"; relief box contents come from
their game descriptions (Eisen 500, Stahl 250, Wasser 500, Energie 1000, Eis 250, Chemie 100). Baufreiminuten (Städtebau 200, Race into Space 600; "BFM" in an old start plan of the user) are kept for the university and control centre. Research order follows the user's old start plan (Bautechnik, Städtebau, chemische Reaktionen, …). Every inhabitant drinks 0.02 Wasser per hour (user, 2026-12-22). Satisfaction and credits follow the game formulas from the developer (2026-12-22): loss/h = tax/100 × ceil(pop/500) × g; change/h = building bonuses − loss − negative buildings; income/h = 0.05 × employed × tax/100; social costs/h = 0.02 × unemployed; below 20 % satisfaction production halves. The planner keeps the normal tax while credits last, raises it only below a reserve, and builds Stadtzentrum, parks or taverns when satisfaction drops. The rule-based queue is sensitive to small changes, so the page runs eight strategies (conversion rule, waiting time, time step) and shows the fastest that reaches the goal without negative credits; taxes only rise while satisfaction stays above the threshold. Energy: nuclear plant (Atomkraft, 400/h for 20 Chemie + 5 Wasser) and solar plant are optional research the strategy search tries; with Atomkraft the goal comes about 8 h earlier and needs far fewer chemical factories. Moon mines (exterrestrischer Bergbau) and the orbital solar plant (Microwellen; no satisfaction loss, unlike nuclear plants) are further options with a fixed-variant selector; until the colony goal they do not pay off, later they matter. The timeline tells when to set steel (or water) production to 0 % and back to 100 % (pauses of an hour or more), (user, 2026-12-22). The steel works is built early and kept at 0 % while iron is needed elsewhere, so the first lab comes early; a setting builds it only when the start steel runs low (about 20 h faster to the goal, research starts later). Sync with the game (user, 2026-12-22): a checkbox continues the plan from the member's newest pasted buildings page (building counts, queue with remaining time, sidebar resources, population, satisfaction, credits, running research; researched items from the research overview). Steps before the paste that match what exists are ticked automatically, the rest is recomputed from the time of the paste. Buildings the page does not show (used relief boxes, hidden entries) count as the plan had them by then. A newer home page (Heimatwelt) supplies queue, sidebar and running research with the game's finishing times ("Fertig um …", "Voraussichtliche Fertigstellung"). Extra research is chosen with one checkbox per option (Atomkraft, better solar energy, moon mines, orbital solar plant, large labs via planetary supercomputer and "semiintelligente KI Technik") and the large house (after "menschliches Zusammenleben"); checked research is not skipped. Small labs are capped ("kleine Forschungslabore höchstens", default 20, from the 21st only 15 FP/h). Research = lab base × University 1.08 × supercomputer 1.13 × Internet 1.05; each lab gets its value when finished (user, 2026-12-23). Credits never go negative (user, 2026-12-23): credit costs keep the reserve, the tax may rise up to 100 % shortly before 0 credits while satisfaction is above 20 %, and housing for workers comes only when their building is nearly affordable. Alliance income tax (default 5 % daily of the tax income) is a setting. Research idle (user, 2026-12-23): "Forschung höchstens leer (h)" (default 2) limits how long research waits for the resources of the next one; the building a later research needs is started in time (build time plus resource wait before the running research ends). "Forschung ohne Leerlauf" lets a later research go first instead of waiting. Chosen extra research is never skipped: only the goal waits for it. The figures show research idle time. Deliveries from others (user, 2026-12-23): a checkbox with an amount per day for each resource and credits, spread evenly over the day (by default off: own production only). Role in the alliance (user, 2026-12-23): Chemie-Buddler, Eisen-Buddler or Wandler (Stahl); with nothing else to build and enough energy, iron (for steel works) and no shortage elsewhere, the queue builds the role's building; the figures show its production at the end. Government (user, 2026-12-23): chosen in advance (preset from the member's Staatsform), it adds the research "Staatsform" (6,000 FP after "menschliches Zusammenleben") and takes effect once that is done: Demokratie +15 % FP and research buildings −10 % time, −15 % cost; Diktatur +10 % raw materials, +5 % conversion; Monarchie +50 % positive satisfaction buildings; Kommunismus ships only. When the synced page shows no running research, the next research starts at the time of the paste and is marked red ("keine Forschung aktiv: jetzt starten"); with 0 FP (no lab finished) no research runs until the first lab is done (user, 2026-12-23). Energy plants are chosen by cost/benefit among those allowed and buildable: building cost (steel ×2, chemicals ×1.5) plus 3 days of upkeep and satisfaction loss per energy/h, plus hours until it delivers (user, 2026-12-23). Spare resources (user, 2026-12-23): a line shows what can be given away now without delaying building or research: per resource the lowest planned stock from now (or the paste) until the goal; credits above the reserve. Storage limits are not modelled. Targets (user, 2026-12-23): Ziel, Folgeziel 1 and Folgeziel 2, any research or building of the tech tree (the planner's own data plus every item from the database, `techtree/start_planner.py`). The research order is what each target needs, target by target; research for a later target only fills gaps of up to 4 h; building targets are built as soon as their requirements are done. Buildings with levels are not offered. Admins can plan for another member (user, 2026-12-23): "Planung für" switches to that member's pasted state (buildings, queue, research); values and ticks are stored in the admin's browser per member, apart from the admin's own plan, and nobody else sees them. Quiet hours (user, 2026-12-23): with "Ruhezeiten beachten" and a time window nothing is started in it (buildings, research, tax); before the window the planner prefers a building or research that lasts through it. Building places (user, 2026-12-23): one building at a time; 1 waiting place, 2 with the construction workers' settlement until Race into Space. Per quiet window as many buildings may start as there are waiting places (to be queued before); the settlement is only built when quiet hours are on. Fillers that do not delay the building the queue waits for are tried as one more run of the best variant (they help with quiet hours, but cost time without them: 20.1 instead of 21.9 days with the defaults), and the steel works pauses for any building waiting on iron, not only the first of its kind. The tax changes at most every "Steuer höchstens alle (h)" (default 3) except shortly before 0 credits; "Credits: Mindestproduktion (/h)" raises the rate (as far as satisfaction allows). The building queue of the buildings page is also read when its cells are glued. A button "Als PDF speichern" opens the print dialog with a print layout: only the step list with empty boxes (user, 2026-12-23: the table is enough). Steps in the timeline can be ticked off when done (stored per browser; done steps can be hidden). Defaults (user, 2026-12-22): no combustion power plant, at most 2 nuclear plants; both are settings. Start stock of a new game (user, 2026-12-22): 1000 Eisen, 1000 Stahl, 50 Chemie, 700 Eis, 500 Wasser, 1000 Energie, 500 Credits, population 30 of 150 housing places, satisfaction 75 %. Sync for another member (user, 2026-12-23): a plan that starts after the pasted page (new plan, start = now) now starts at the page instead of silently ignoring the sync; the checkbox names the member. Tax (user, 2026-12-23: "warum stellt er die Steuersätze dauernd um"): the planner assumed the minimum rate after a sync, so it suggested rates far below the game's; new field "Steuersatz jetzt im Spiel", always visible next to the targets (user: changed often, so easy to reach); the next tax change is shown at the top among the figures. A due change that the entered rate does not match yet turns the field, the figure and the list entry red (checked every minute); ticking the due step takes its rate into the field. The same for the steel and water conversion sliders (user, 2026-12-23): fields "Stahlproduktion/Wasserproduktion jetzt im Spiel" (100 % / 0 %) next to the tax, the next conversion change among the figures, red when forgotten. A pasted page newer than the value entered by hand fills them in: 0/h steel or water means that slider is at 0 %, more steel means 100 % (more water says nothing, water heaters produce some too). Snapshot field `rates`. Energy note (user, 2026-12-23): the check for missing energy ran before the power plants that burn chemicals or water (converters) produced, so a building that used the stock down to nearly 0 showed "Energie reicht zeitweise nicht" for one tick; energy-producing converters now run first. Large labs (fixed 2026-12-23): since one building at a time the supercomputer waited for credits forever (satisfaction ~20 %, parks waiting for water); when no plan reaches the goal, all variants run again with a satisfaction building that can be paid now (Taverne instead of a park waiting for water). Not always, it costs 3 days with the defaults (Tavernen use energy). Population growth (user, 2026-12-23: "hängt das Bevölkerungswachstum nicht von bereits vorhandenen Bewohnern ab?"; game alpha update found by the user): 5 % of the inhabitants per hour below 1,000, then 2 %, as long as there is room. Matches the measurements (136 of 180: +7/h; 1656 of 2120: +33.5/h; 2150 to 2156 of 2650: +43.4 to +43.6/h); the old 7.2 % of free places only fit one point. Empty places do not speed it up, so houses ahead of a building that needs workers give just the missing room (the second large house before the university is gone). Two settings (growthLow, growthHigh); old saved values do not carry over. Large labs reach the goal again. Settings layout (user, 2026-12-23: "übersichtlicher"): short labels, explanations as a grey hint line (full text as tooltip), fields at the bottom of each cell so the fields of a row line up. "Bau fertig" and "Forschung fertig" are hidden by default except for the targets (user, 2026-12-23); the filter buttons still show them. Deadlock (user, 2026-12-23: target Staatsform, then Kolonie, page hung): every target waited for the chosen optional research, whose requirements (Raumfahrt, Computer via the university) counted as the colony's and were held back; research stopped at day 8 and each variant ran 90 days. Now only the last target waits for the optional research, everything that research needs (also through buildings) counts as the first target, and a run that starts nothing for a week stops ("Plan kommt nicht weiter"). "Staatsform" is a research checkbox of its own (user, 2026-12-23), on by default; a chosen government ticks and locks it. Baufreiminuten are a setting "Baufreiminuten vorhanden" in the building queue group, off by default (user, 2026-12-23: not yet in the game); without them the colony takes 23.3 instead of 20.0 days with the defaults. Alliance tax only in an alliance (user, 2026-12-23): checkbox "in einer Allianz", unticked locks the alliance tax field and counts 0 %; in iudb it is set from the universe data (player by name, without importing the universe app). Ticked steps before the paste no longer include tax, slider and Baufreiminuten steps of the plan from the start time (user saw "Steuersatz auf 71 % stellen" as done). It no longer lowers the rate while satisfaction does not sink at the current one, and skips changes of less than 5 points while credits are above the reserve. Calm tax (user, 2026-12-23, second try after the new growth model): the variants run once more with a calm tax (a rate that keeps credits from shrinking stays while credits are near the reserve and satisfaction is above the threshold); the fastest is taken if it costs at most 6 hours. With the defaults 6 instead of 32 changes at the same time; with quiet hours it costs days, so the plan keeps the normal tax there. Ice and water only when needed (user, 2026-12-23: iron, steel, chemicals and energy first): a variant builds ice crushers and water heaters only when the stock would run out within a day plus their build time (counting the drinking water of the inhabitants growing in that day), and for a building's ice or water cost only when a producer is faster than waiting (parks cost 200 water). Tried on the best variant; with nuclear and better solar energy the colony comes about a day earlier (16.3 instead of 17.6 days), with the defaults the early water heater was faster at first. Later (user, 2026-12-23: water heater built with enough water left, lab resources should come first) "only when needed" became the default, the early crusher and water heater are gone (also as a variant, user: "er baut immer noch einen Tauchsieder"): the second lab comes about 12 hours earlier, the colony comes at the same time with the defaults and earlier with quiet hours or nuclear and solar energy; from another member's pasted state the first lab comes after 19 instead of 26 hours. Houses as fillers (user, 2026-12-23: "sinnlos viele Häuser"): only when the inhabitants would reach the housing places within about 12 hours (empty places do not speed up growth); a house for missing workers goes through the normal resource check, and when energy is already short and the chosen plant lacks workers, solar panels come regardless of their price limit (the loop plant → workers → house → energy → plant stalled the large-lab plan). A variant with even fewer filler houses (only when the places fill up within the house's build time plus 2 hours) is tried on the best variant; with the defaults the early small houses stay faster (20.0 instead of 21.9 days: growth of 5 %/h below 1,000 inhabitants stops at the housing limit). Houses for a building's workers (university: 500) are separate and come with that building. Then (user, 2026-12-23: "er baut immer noch 3 Häuser", 58 unemployed of 148 inhabitants): filler houses are a setting "Häuser als Lückenfüller", off by default; more inhabitants without work only cost credits. The model still finds them faster (21.9 instead of 20.0 days with the defaults), likely because it does not value unemployment enough; to check with game data. Fillers (user, 2026-12-23): production first, and a filler never takes the workers the waited-for building needs (then only buildings with few or no workers, such as solar panels, ice crushers, water heaters); with the defaults the fillers are iron mines and one ice crusher. A variant (user's example: 100 missing, +50/h, a 3 h iron mine with 10 workers fits) counts the inhabitants that grow during the filler's build time, as far as there is housing room; it is tried on the best variant (allowed for all variants it made the plans with quiet hours 3 days longer, the extra iron goes to fillers). The Taverne fallback runs only when no plan reaches the goal (keeps the page near 4 s). Both the workers that remain and the housing room must exceed what the waited-for building needs by 10 (user's exception: 400 free of 900 with 1010 places before the university fits only exactly, so no iron mine). Review of all settings (user, 2026-12-23; 34 variants run with the page's defaults): "Stahlwerk spät" never built a lab (it requires a steel works) and failed with negative credits, now a building's required building comes first; the quiet-hour rule ignored "Atomkraftwerke max." (7 instead of 2, satisfaction down to 0 %), now capped; a plan with hours without energy or water counted as valid because the model keeps production running, now more than 2 such hours make a plan invalid like negative credits (the "faster" 19.2-day plan had 68 such hours); acute water shortage (less than 6 hours of drinking water, balance negative) comes before everything else and a water heater is built directly when enough ice is in stock; a building that would use up the drinking water first gets a water heater; the filler variants run on the two best strategies (the best combination was not built on the best one). Result: all 34 variants reach the goal without negative credits, without satisfaction below 20 % and without energy or water gaps; the defaults take 20.3 days. Idle time (user, 2026-12-23: "lieber einen etwas längeren Zeitplan wie Lücken darin"; build time lost now is missing after the goal): with "Bauschlange immer füllen" every idle hour counts like an hour longer when strategies are compared; a last filler stage builds solar panels beyond their price limit, ice crushers or water heaters rather than leaving the queue empty (the workers rule still holds); with much iron in stock the iron mine is the last filler instead of the first; an acute energy shortage (balance negative, stock for less than a day) comes before everything else like the acute water shortage. When no valid plan comes out, the strategies run again without the last filler stage and without the energy priority (each tips a few setups into a spiral). Result: the defaults take 18.5 days with about 2 hours idle; all 34 variants valid; large labs with all options take 25.5 days but need about 30 s to compute because of the extra runs. Tax with satisfaction near 100 % (user, 2026-12-23: "warum soll auf 14 % gestellt werden?", 99.92 % satisfaction): with credits to spare the planner dropped to the lowest rate (minimum or the rate for the minimum credit production) as soon as satisfaction sank, about 30 credits/h less for the user's state. Now, with satisfaction well above the threshold, the rate stays as long as satisfaction stays above the threshold for two more days, then goes to the highest rate satisfaction bears for good; below threshold + 15 it takes the lowest rate again so satisfaction builds a buffer for times short of credits (back to the high rate above threshold + 30; without the buffer the large-lab plan collapsed). Satisfaction buildings come with credits to spare only when even the minimum rate does not stop the fall. The game's own rates from the pasted page (user: "er rechnet nicht mit den realen Werten aus dem Parser") now feed the plan: `satRate` corrects the satisfaction model (real bonus = rate + loss at the rate entered as "Steuersatz jetzt"; the difference to the building bonuses is kept for the whole plan, at 100 % only upwards) and `creditsRate` gives the current tax when the field is empty. Stall after a building that needs more workers than are free (user, 2026-12-24: "er baut auf einmal nichts mehr", university in the queue with 500 workers and 140 free, housing full): more were employed than live on the planet, so buildings without workers (houses, solar panels, ice crushers) counted as lacking inhabitants too and the queue waited 262 hours for a large house; now buildings without workers can always start. The real cause (user: "ich habe noch 140 Bewohner frei … die 500 schon abgezogen"): the game's "Frei" already leaves out the workers of buildings in progress, and the planner subtracted them a second time; with a synced page it no longer does. The user's state: colony after 8.7 instead of 11.4 days, no idle time. The sync passed `satRate` and `creditsRate` to the page but not on to the simulation; now it does. Minimum stock (user, 2026-12-24): a settings group "Mindestbestand" with one field per resource; building and research never spend below it (credits keep the credit reserve). Fixed plan (user, 2026-12-24: "den aktuellen Plan fixieren, beim Parsen nur die Zeiten aktualisieren"): a checkbox "Plan fixieren" above the timeline stores the order of buildings (with their number) and research in the browser, per member in iudb. The simulation then takes the next stored building and research instead of choosing; what exists already (synced page) is skipped, the times come from the simulation as before, tax and conversion steps are computed anew. While the next stored building waits, fillers that do not delay it may go first; when it waits for a resource that is not produced at all, the planner's own choice comes in between, so a fixed plan does not stall on another start. With unchanged values the fixed plan gives exactly the same steps; when the stored list is used up the planner goes on freely. Role in the alliance and fillers (user, 2026-12-24: "die Rollen in der Allianz werden nicht mehr berücksichtigt", 14 iron mines at the end while only the colony research ran; "nur, wenn sie keinen Einfluss auf die Dauer haben"): the role's building only came when nothing else fitted, and fillers or the queue's own iron mines always fitted. Now the best plan runs again with a role window: from a time found by halving (earliest from which the goal still comes at the same time, idle and validity unchanged) the role's building goes first among fillers and takes the place of production buildings the queue chose for itself. A balance counts as short for the role only when its stock lasts less than two days (a slightly negative water balance with a full stock blocked it). The user's state with Chemie-Buddler: 7 small chemical factories at the end (+154 Chemie/h), colony at the same time. The page takes about 4 instead of 2 seconds with a role. A shortage blocks the role only when the role's building costs or uses that resource (user: "warum werden bei Wasserknappheit Eisenminen statt Chemie gebaut?"); the user's state: 14 chemical factories, colony at the same time. Producers before the limits (user, 2026-12-24: a short resource is to be rebuilt before the limits are reached, counting the time to finish, power included): with a negative balance, energy (the best plant), chemicals (small chemical factory), water (water heater, counting the drinking water of the inhabitants growing until then; a crusher first when ice is missing) and ice (crusher) get their producer as soon as the stock above the minimum stock lasts less than the producer's build time plus 6 hours; ice and water fillers and the conversion sliders respect the minimum stock too. Iron and steel are left out (only the steel works uses them, and the conversion setting pauses it; early on they are spent to 0 by design: with them the defaults took 21.8 instead of 18.5 days). The fallback without the energy priority also skips it for energy. Effect across the 34 variants: defaults unchanged (18.5 days), all valid; quiet hours 0–5 +15 h, Raumfahrt with a follow-up target +11 h, minimum credit production 20/h 2.4 days faster. The role window no longer replaces a producer of a falling resource (user: chemical factories "während Tauchsieder MK4 wartet" – the water heater was wanted for the shortage and was ready, the role took its place; with the defaults and Chemie-Buddler 18 times). Minimum stock 100 for ice, water and energy by default (user, 2026-12-24). It costs time: defaults 18.8 instead of 18.5 days, quiet hours 0–5 23.5 instead of 20.0, university as target 9.4 instead of 8.0; some variants get faster (deliveries 500/day 18.4 instead of 22.1, Raumfahrt with follow-up 20.4 instead of 22.4). When no valid plan comes out with the minimum stock (or satisfaction falls below 20 %), the strategies run once more without it and the plan says so ("Mindestbestand nicht eingehalten: mit ihm kommt kein gültiger Plan zustande"): large labs with all options and combustion allowed. Saved settings keep the value stored before. Role "Allrounder" (user, 2026-12-24): same logic as the other roles, but the buildings take turns: small iron mine, small chemical factory, 2 small iron mines, small steel works, then again; a turn moves on only when the role placed the building (also when the queue's own pick in the role window happened to be the one due). The figures show iron, chemicals and steel at the end. With the user's state: E C E E S E C E E S E C at the end, colony at the same time. Speed: the fallback runs now come after the filler rules of the base strategies, and a search run that is invalid for good (two days without energy or water, or credits below −1,000) stops early; the defaults take about 7 instead of 10 seconds, large labs about 17 instead of 70; results unchanged. Faster again (user, 2026-12-24: optimise without losing anything): the time step walks only the buildings that exist (list rebuilt when a count changes) with production and consumption prepared as arrays, sums the ordinary production per hour once while buildings, the 20 % rule and the government stay the same, keeps the converter order, caches building costs, and runs a strategy that comes up twice only once. All 34 variants give the same steps as before; about 2 to 3 times faster (defaults about 4 s, large labs about 6 s in Node). Hotfix (user, 2026-12-24: "der Planer macht nichts mehr"): with the sync ticked the simulation failed at once, because loading the pasted state reset a speed cache declared further down; the caches are declared before the state is loaded now. Ice crushers as last fillers (user, 2026-12-24: "Eiscrusher, obwohl durch die Mondbergwerke mehr als genug Eis da ist"): the last filler stage no longer builds an ice crusher while ice grows by more than 20/h and more than 500 above the minimum stock are in store, nor a water heater while water grows by more than 10/h with more than 500 above the minimum. The user's state: no crusher, colony slightly earlier; "ohne großes Haus" 16 hours later, the rest unchanged or a little faster. Storage limits (user, 2026-12-24: "wird beachtet, dass die Lager groß genug sind?"): 5,000 places each for chemicals, ice, water and energy plus the levels of Chemielager, Energielager (8 levels: +5,000, +10,000, +25,000, +50,000, +85,000, +130,000, +185,000, +250,000; 800/200 to 102,400/25,600 Eisen/Stahl) and Eis- & Wasserlager (6 levels, +2,500 to +65,000 for ice and water each), added up, as the game shows; iron and steel unlimited. The stores are buildings with levels in the simulation (3 h, no workers, research Lagerbau). What does not fit is lost and the plan notes "…-Lager voll ab Tag …". A store level is built only when a building's or research's cost plus a 10 % buffer does not fit (user: 5,000 Chemie in a 5,000 store needs the next level, 4,500 not), with Lagerbau first when needed; no levels as fillers for overflow; the minimum stock never asks for more than the store holds. Fields "Lager" (Chemie, Eis/Wasser, Energie; default 5,000) under Startbestand; with the sync the places come from the pasted sidebar (snapshot field `storage`, parsed already by planet_status). Effect: all 34 variants valid, most a few hours longer (defaults 19.1 instead of 18.8 days); gravity 1.5 3.6 days longer (energy lost from day 7); the user's state with his stores 8.65 days. Fillers are marked in the step list (user, 2026-12-24: only those that do not change the building queue's timing, so any building can go there): "Lückenfüller: kleine Eisenmine (während … wartet)" when the filler is finished before the waited-for building could start anyway (its missing resources and workers at the current rates) and takes none of what it waits for; other fillers keep only "(während … wartet)". Also every building started while the last research toward the goal already runs counts as a free gap, except buildings that bring research points (user: the role buildings at the end). Event field `flex`; plans unchanged. Notifications (user, 2026-12-24, variant 1 of three; calendar export and web push not built): a box "Benachrichtigung aktivieren" next to "Plan fixieren"; while the page is open it checks every 20 seconds and plays a short tone plus a browser notification (permission asked when ticking) for every unticked building, research, tax, conversion or Baufreiminuten step that fell due. Ticking plays the tone once (unlocks sound on tablets). Stored per browser. Tablets may delay it with the screen locked or the tab in the background. Quiet hours and conversion (user, 2026-12-24: slider changes fell into quiet hours): the slider is set once per quiet window, just before it starts (step shown a minute before), and stays: running, unless its input (iron, ice) is needed by the building due at the window's end; tax changes never fall into quiet hours either (the exception shortly before 0 credits is gone). Quiet hours 0–5 now 20.8 instead of 23.0 days, 23–7 21.2 instead of 22.0; other variants unchanged. The column "ab Start" in the step list is gone (user, 2026-12-24: not needed); the bars still show the day in their tooltip. Layout (user, 2026-12-24: "übersichtlicher und strukturierter", headings stay): one-sentence intro; "Planung für" and PDF in one row; figures in three blocks (Ziele; Jetzt im Spiel einstellen with the next tax and conversion change; Ergebnis am Ende, smaller); production at the goal and spare resources as one small table; notes as a list in a "Hinweise" box with the chosen strategy small below; "Jetzt im Spiel" (tax, steel, water) as a framed box at the top of the settings; "Als Nächstes" with the next three open steps and the time until them above the list (updated every minute); smaller filter buttons; options left, progress and buttons right. Sound (user, 2026-12-24: too quiet, choose another): next to "Benachrichtigung aktivieren" a sound (Glocke, Alarm, Piepen, Gong), a volume (leise, mittel, laut; default laut, full level through a compressor instead of 30 %) and repeats (1×, 3×, 5×), plus ▶ to listen; changing a choice plays it once; stored per browser. The device volume (and the iPad's silent mode) still limit it. Settings on all devices (user, 2026-12-24: the iPad did not have the settings; wants a save button and a pop-up on the other open device): new model `PlannerState` (user, player, JSON of the browser storage values for settings, ticks, fixed plan and hand-set times; one row per user and planned member) and endpoint `zielplaner/stand/` (GET returns it, POST with "Speichern" stores it; permission like the planner). A page opened later takes the saved state when it is newer than what that browser last had; an open page checks every 30 seconds (and when it comes back to the front) and shows "Auf einem anderen Gerät wurde ein neuerer Stand gespeichert" with Aktualisieren / Später. Notifications, sound and open groups stay per device. The claude.ai artifact has no server and keeps storing per browser. Small screens and tablets (user, 2026-12-24: the step list only after long scrolling): below 1024 px the list "Wann was einstellen" comes before the settings, a button "Zur Bauliste ↓" sits at the top, and the result block and the resource table are hidden there. The time line can be folded ("Zeitstrahl", remembered per device; folded at first below 1024 px, open on larger screens). Sync check on the iPad (user: the pop-up came on the PC but not on the iPad): the check is never answered from the browser cache (no-store fetch with a time parameter, never_cache on the server), and it also runs when the page gets the focus or is shown again. Settings in a dialog (user, 2026-12-24): only "Jetzt im Spiel" stays on the page; the button "Einstellungen" opens all other settings in a dialog with "Speichern" (saves in iudb and closes) and "Schließen". The step list now uses the full width. The separate "Speichern" button at the top is gone (user: settings are saved in the dialog); ticks, "Häkchen ausblenden/entfernen" and "Plan fixieren" and the "Jetzt im Spiel" values (tax rate, steel and water production) are saved in iudb by themselves 4 seconds after the last change. Overview (user, 2026-12-24, priority 1: "Wann was einstellen", "Jetzt im Spiel", "Überschuss jetzt" and the time to all goals): at the top three cards side by side (goals, spare resources now, "Jetzt im Spiel" with the values to set and the in-game inputs), directly below the step list; result at the end, production at the goal, notes and time line below the list, now also on small screens. Credit reserve (user, 2026-12-24: reserve 100 gave a slower plan than 450, by days): the reserve the tax rules steer by is now a lower bound; the planner also runs the three best base strategies with an assumed reserve of 250, 450 and 1,000 (normal and calm tax) and keeps the fastest valid plan, so a higher reserve never gives a faster plan (defaults: 100 → 19.1 d, 250 → 19.9 d, 450 → 20.1 d, 700 → 20.6 d; before 19.1 / 22.2 / 20.1 / 20.7). Several sweep variants got faster (gravity 1.5: 23.5 → 20.2 d, Staatsform → Kolonie: 21.5 → 18.6 d). Fillers (user, 2026-12-24: solar panels beyond the price limit as gap fillers): fillers are only the small iron mine, steel works and chemical factory, solar panels up to the price limit (the limit itself included, user: "bis 900" includes 900; now also before "Verbrennungstechnik") and houses with the setting; labs, ice crusher and water heater no longer fill gaps, and the last-resort stage of "Bauschlange immer füllen" is gone (the queue stays empty instead). All 34 sweep variants valid; most equal or faster (no nuclear plant: 22.2 → 20.1 d, gravity 1.5: 20.2 → 19.0 d), slower: large labs +1.0 d, waiting 2 h +0.7 d. Fillers also never use a resource the waited-for building lacks in their running use (steel works use energy) and take from its cost only if it is not pushed back, also with "Bauschlange immer füllen" (user: the moon mine waited for days behind steel works and mines). A gap that leaves the plan as it is goes to the role's building whenever in the plan, not only after the role window found by halving (user: "für Lückenfüller natürlich die Rolle beachten"). Without a role (solo player) the planner works like the all-rounder (option "keine (solo: wie Allrounder)"). The plan ends healthy (user, 2026-12-24: energy −78/h and credits −3/h at the goal): during the last research toward the goal power plants, water heaters and chemical factories come while energy (without the steel works), water or chemicals fall, and the tax does not let credits shrink where satisfaction bears it; what still falls after the goal is listed in the notes. Fewer steel slider moves (user, 2026-12-25): at the end the planner keeps the build and research order fixed and tries, shortest first, to leave out running breaks between two "auf 0 %" or to run such a stretch at 50 %; a change is kept only if the goal comes no later and the plan stays valid (quiet hours stay respected, changes are only removed). Sweep: all variants valid, none slower; steel moves e.g. defaults 10 → 8, quiet 23–7 22 → 10, no extra research 28 → 18, Baufreiminuten 20 → 10. "Jetzt im Spiel" steel has a 50 % option. More sounds (user, 2026-12-24): boxes "Bauschlange leer", "Forschung fertig" and "Gebäude fertig" next to "Benachrichtigung aktivieren", each on its own (per device), with the same sound and a browser message. Calendar subscription (user, 2026-12-24: notifications on the Apple Watch): settings group "Kalender (iPhone, Apple Watch)" on the own plan; with "Kalender-Abo füllen" the page sends the steps of the next days ("Tage voraus", default 2, at most 14) (optionally queue empty, research and building finished) to iudb a few seconds after the plan changed (model PlannerCalendar), and iudb serves them as an iCalendar feed with a reminder at each start (`zielplaner/kalender/<token>.ics`, no login, secret token, "Neue Adresse" replaces it). Only filled while a page with the plan is open somewhere. Turning "Kalender-Abo füllen" off empties the calendar once (the subscription stays, without entries). Notification fix (user, 2026-12-25: no sound on the iPad when a building became due): every due step sounds once (remembered for 12 hours), also when a new plan moves it to a time already passed; the page asks for media playback (navigator.audioSession, so the mute setting does not silence it), a sleeping audio context is replaced by a new one on the next tap, and the state is shown next to the test button ("Ton bereit" / "Ton schläft"). Zielplaner V2, production ratio in gaps (user, 2026-12-27; an earlier V2 attempt with stepping stones and filler rules was discarded): while the next building or research waits, the filler is the producer of iron, steel, VV4A or chemicals (small iron mine, small steel works, VV4A Walzwerk, small chemical factory): first what the waited-for building still lacks (longest wait first; its own producer may spend some of it if it earns it back in time), otherwise the resource furthest below its share of the net production per hour. Shares per role (Eisen 50/20/10/20, Chemie 25/20/10/45, Wandler 25/32/18/25, Allround or no role 35/25/15/25 for iron/steel/VV4A/chemicals; before the VV4A research 50/25/25, 30/25/45, 30/45/25, 42/28/30 for iron/steel/chemicals) are defaults in a settings group "Lückenfüller: Produktionsverhältnis" (V2 only). The role window and the idle queue are unchanged. The tech data has no production for the VV4A Walzwerk yet, so the table without VV4A is used until it is known. Second step (user: "die Priorisierung ist auch hierfür gedacht", 100 chemical factories while iron was far below its share; "Obergrenze für Eisenmine fliegt raus"): only resources below their share fill a gap (plus what the waited-for building lacks), a power plant comes first when the producers would leave too little energy or the building lacks energy, the role's building no longer fills gaps in V2, and V2 has no limit for small iron mines. Free gaps only (user, 2026-12-27: "massive Verzögerungen schon am Anfang im Gegensatz zum alten Zielplaner"; a new game took 19.0 instead of 18.2 days): the ratio picks a producer only for a gap that leaves the plan's timing as it is (done before the waited-for building could start anyway, taking nothing it needs); otherwise the fillers work as in the Zielplaner. The test variants are now as fast as the Zielplaner or faster. Running research (user, 2026-12-27: a lab finished during a research makes it faster in the game): the finishing time from the pasted page becomes the points still missing at the FP/h of that moment, so labs finished during it speed it up (Zielplaner and V2; before, the game's time stayed fixed). Figures at the top (user, 2026-12-27: durations did not match the dates of the list): with the sync the goal times were counted from the pasted page and the total from the end of the run (a little after the goals); now all are counted from the start time up to the goals, like the list (Zielplaner and V2). Each goal shows its date and the time from the start, e.g. "Fr., 08.01., 08:08 (11T 23h 48m)" (user, 2026-12-27); the separate total and "Zielzeitpunkt" are gone (the last goal says the same). Goal block (user, 2026-12-27: font too big, restructure): one compact row per goal, the label ("Ziel: …", "Folgeziel 1: …") small on top, below it the date and the time from the start ("Fr., 08.01., 08:08 · 11T 23h 48m"), the main goal highlighted.
the population growth formula (game: 5 % of the inhabitants per hour below 1,000, then 2 %, while there is room),. Conversion as in the game's "Rohstoffumwandlung" (user, 2026-12-22): 2 Eisen +
1 Energie → 1 Stahl, 2 Eis + 1 Energie → 1 Wasser; converters run only as far as their inputs reach. Solar panels cost 100 Eisen up to the
10th, then 100 Eisen more for each further one (user, 2026-12-22); above a set price the planner
switches to the combustion power plant with chemical factories for its 60 Chemie/h.

### Sitting (prepared for a future game feature)

- **Status:** done (branch `feature/sitting`), hidden by default; waiting for IceUniverse to offer a
  sitter access. Admins switch the page on under "Grundeinstellungen DB" ("Seite „Sitten“
  anzeigen", `SiteSettings.show_sitting`); while it is off only admins see it.
- **Source:** maintainer, 2026-12-20, modelled on the sitter area of the old Icewars database (iwdb)
- **Area:** new app `sitting`, navigation "Sitten"

Taken over from iwdb: sitter orders (building, ships, research, other; "frühestens" and
"fällig ab"), standing orders (only member managers), lists of due, standing and upcoming orders
(12 h ahead), sitter history (own entries; managers see all), sitter points (order 3, help without
an order or on a standing order 1, ranking over 30 days) and sitter rules that must be accepted
before sitting.

Deliberately not taken over: iwdb stored each member's sitter password (MD5) and redirected to
the game login with it. That breaks the security rule (no game passwords, no game logins). The
"Sitter-Zugang" is a free-text note per member instead, shown with their orders and in a list of
members who allow sitting; guests do not see it.

Open:
- When IceUniverse adds sitting, replace the note with whatever the game offers (e.g. a link
  or code the game shows), without storing passwords.
- Retention for `SitterEvent` (iwdb kept the log for 30 days); points currently count 30 days.
- iwdb gave points for a sitter login (0.25) and "friendship sitting" (2); both need the game
  feature and are left out.
- Building orders with automatic times from a pasted construction overview, and chained orders.

### Genetics planner

- **Status:** done (branch `feature/genetics-planner`); point values to be checked against the game
- **Source:** maintainer, 2026-12-20, with the old "Icewars Genetik Planner" V0.22 (`genetik.xml`)
  and a screenshot of the IceWars genetics page
- **Area:** new app `genetics` (no models), navigation next to "Planer"

Plans changeable traits (one level each) and permanent options, with requirements (chains such as
"Ich will mehr Zeit" → "noch mehr Zeit", Ikea build groups only with the apprentice, club cards
only with the master) and exclusions (apprentice vs. master of Ikea). Available points come from
owned research that grants genetics points (effect "genetikpunkte", else 5/10/10), or are entered
by hand. The selection lives in the URL.

Open: the point values are those of the IceWars tool; a later IceWars round already had other
values (e.g. "Bau auf Bau" −10 % for 5 instead of 10 points). Compare with IceUniverse, ideally
via the game's API response for the genetics page, and correct `genetics/data.py`. The groups of
"Baugruppe Bedfor" and "Baugruppe Skon" are guessed (the source lists "Lager und Bunker" for both).

### Play style in the member list

- **Status:** done (2026-12-13)
- **Source:** iwdb `members` (Solospieler, Fleeter, Buddler, …)
- **Area:** `accounts` (`User.play_style`)

Members choose one play style in the profile; the member list shows it as a coloured badge.
Styles (user, 2026-12-13): Buddler, Fleeter, Forscher, Händler.

### Research duration in the path planner

- **Status:** done (2026-12-13)
- **Source:** iwdb `m_research2` "Prognosen" *(removed in GitHub)*
- **Area:** `techtree` (planner), rate from `economy.PlanetStatus`

The planner shows the research duration (total FP ÷ FP per hour) and the approximate finish
time. The rate is prefilled with the member's FP/h from the planet sidebar ("Forschungspunkte
… FP/h") and can be overridden in the form (`fph`, decimal comma accepted). Building times and
waiting are not included. The sidebar FP/h is the player's global rate (user, 2026-12-13), so
the newest snapshot counts; the economy overview no longer sums it over planets but shows it
once per member, and the alliance total sums the members.

### Member overview: planets and buildings

- **Status:** done (2026-12-13)
- **Source:** iwdb `planeten`, `m_gebaeudeuebersicht` *(GitHub)*
- **Area:** `universe` (`/universum/mitgliederplaneten/`), `techtree` (`/techtree/mitglieder/`)

"Planeten der Mitglieder" lists the known planets of active members from the system views,
matched by in-game name (case-insensitive). "Gebäude der Mitglieder" is a matrix of buildings
and members: the count on all planets together from the building JSON (`globalCount`, parser
`api_buildings` version 2, stored in `OwnedTech.count`), or a tick when only "owned" is known.
Both are linked from the member list.

Decision (user, 2026-12-13): counts per member instead of per planet, because the building
JSON does not name the planet (it is only in the URL). Counts appear after members paste the
building JSON again or an admin runs `manage.py reparse --outdated`. Per planet would only be
possible through the text copy and its planet sidebar; not done.

### Colonizable gravity range in the profile

- **Status:** done (2026-12-13)
- **Source:** iwdb profile ("Welche Gravitation kann ich besiedeln?")
- **Area:** `accounts` (`User.gravity_min`, `gravity_max`), `scans` (filter `fits_me`)

Members enter the gravity range they can colonize in the profile (min and max, each optional,
decimal comma accepted). The scan list filter "für mich besiedelbar" keeps planets whose latest
scan has a gravity inside that range; planets with unknown gravity are left out. Without a
range the checkbox is disabled. It works in saved filters, using the range of whoever loads it.
Decision (user, 2026-12-13): a plain min/max range entered by hand. Still open: find out what
limits the range in IceUniverse (research, buildings) and derive it from owned items if possible.

### Saved filter presets for the scan list

- **Status:** done (2026-12-13)
- **Source:** iwdb `searchdb`, `profile_editpresets`
- **Area:** `scans` (`FilterPreset`, `scans/filters.py`, preset bar on the scan list)

Members save the current filters and sort order under a name (same name overwrites) and load
them as chips above the list. One preset can be the default: it is loaded when the scan list
is opened without filters; "zurücksetzen" (`?alle`) shows everything. Presets are personal
only for now (decision 2026-12-13); guests cannot save. Possible later: share a preset with
the alliance.

### Galaxy and alliance statistics

- **Status:** done (2026-12-13)
- **Source:** iwdb `m_galastats`, `m_allystats`
- **Area:** `universe` (`/universum/statistik/`, subnav "Statistik")

Per galaxy: systems, known systems and systems with a system view (with share of the galaxy),
colonies, players, alliances and geo-scanned planets, plus a total row. Per alliance: players
with colonies, colonies per galaxy, share of all known colonies and share of the summed alliance
points from the alliance ranking; colonies of players without an alliance form their own row.

### Scan highscore

- **Status:** done (2026-12-13)
- **Source:** iwdb `showhighscore`
- **Area:** `scans` (`/sondierungen/highscore/`)

Ranking of members by geo scans, system views (solar system as text or API JSON) and all
recognized pastes, for 7, 30 or 90 days or all time, by paste time. Linked from the scan list.
Only stored pastes count; texts deleted by an admin drop out of the ranking.

### Political map

- **Status:** done (2026-12-13)
- **Source:** iwdb `m_polkarte`
- **Area:** `universe` (overview, `?ansicht=politik`)

The galaxy overview can be coloured by diplomacy instead of age. With several alliances in one
system the most important relation wins: Krieg, then own alliance, Bündnis, NAP; other
colonised systems are grey. The per-galaxy line counts systems per status.

### Production, resources and transfer statistics

- **Status:** done (2026-12-11)
- **Source:** user, 2026-12-11; iwdb `m_ress`, `s_resskolo`, `m_transferliste`
- **Area:** `economy`, `logistics`, `ingest/parsers/planet_status.py`,
  `ingest/parsers/transport_report.py` (`transport_report`, `uebergabe_report`)

Production and resources come from the sidebar "PLANETENSTATUS" that almost every copied page
contains: stock, production per hour, storage and bunker of the active planet, stored per
paste for the submitter (`PlanetStatus`, newest snapshot per planet flagged). The page
"Wirtschaft" lists members and colonies with totals per member and for the alliance, and marks
storage that is at least 90 % full. Transport reports become `Transfer` records (one per
transport, even if both sides paste it); the page "Transfers" sums what each player sent and
received per resource for 7/30/90 days or all time. A transport to the receiver's only open
order at the target planet is booked there as a delivery (once per transport; capped at the
open quantity).

Decisions (user, 2026-12-11): automatic booking on orders; guests do not see economy data by
default, configurable in the site settings ("Gäste sehen Wirtschaftsdaten").

Open:

- The sidebar shows only the active planet. Colonies stay outdated until a member copies a
  page with that colony active. The game's page "Wirtschaft → Produktion & Verbrauch" may show
  all planets at once; a copy of it would allow a dedicated parser.
- The owner of a snapshot is the member who pasted it. Pasting someone else's page would file
  it under the wrong member.
- Ship transfers are stored per ship type (copy of 2026-12-20). With "Schiffsübergabe
  berücksichtigen" (user, 2026-12-22) the transfer ranking adds the building costs of
  handed-over ships (count × costs per resource, all ranking resources, weighted like the
  resource in the total ranking) for the fleeter as sent and the receiver as received.
  Administration → Rankingauswertung (formerly "Platzhalter 2") picks the ships and may override
  each resource's costs ("Standard": tech tree, fields locked; empty field: tech tree; 0: not
  counted). Tech-tree costs come from the
  ship detail page of the shipyard (parser `ship_info`, 2026-12-22). Transfers with non-members are
  stored and counted.

### Orders of resources and ships

- **Status:** done (2026-12-11)
- **Source:** user, 2026-12-11; iwdb `m_bestellung`, `m_bestellung_schiffe` *(GitHub)*
- **Area:** new app `logistics`

A member orders resources and ships to a planet (coordinates, default: home planet), with
purpose ("Zweck") and priority (niedrig / normal / dringend). Ships can only be chosen from the
tech tree (kind "Schiff"). Other members record partial deliveries; a delivery cannot exceed
the open quantity. When every line is delivered, the order is done automatically; deleting a
delivery opens it again. The requester, admins, HP and HC can mark an order as done, cancel
it or open it again; suppliers (or managers) can delete their deliveries. Guests can read.

Added 2026-12-13 (user): the same people can edit an open order (target, priority, purpose,
note, quantities, add or remove lines). A quantity cannot drop below what was already
delivered, so lines with deliveries stay. Lowering quantities to the delivered amount completes
the order. The actions sit at the top of the order page, with a hint that an order can be
marked as done before everything has arrived.

Decisions (user, 2026-12-11): partial deliveries as in the iwdb; ships can be handed over to
other players in the game; ships only from the tech tree; extra fields are purpose and
priority (no deadline, no payment).

Open:

- Energy and population are assumed not to be transportable and are not offered
  (`NOT_TRANSPORTABLE` in `logistics/models.py`). Check in the game, also for credits.
- Orders cannot be edited yet; cancel and create a new one.
- Match deliveries automatically against fleet pastes once the game's fleet pages are known
  (iwdb `m_lieferung`).
- No notifications; members have to look at the list.

Added 2026-12-21 (user): bookmarklet "aktuelle Bestellung ausfüllen". The order page copies
target and open amounts to the clipboard; the bookmarklet fills the game's fleet form step by
step (transporters, galaxy, system, position, mission, amounts) and never sends it. See
[docs/fleet-bookmarklet.md](docs/fleet-bookmarklet.md). Works on the live fleet page (user,
2026-12-21, after fixes in #18–#21). Open: confirm with the game developer that filling the form
by bookmarklet is fine. Cargo classes confirmed by the ship page of the Lurch (2026-12-22):
class 2 carries Eis, Wasser and Energie.

Added 2026-12-21 (user): the delivery on the order page has three steps: enter and fix what can
be sent, copy exactly these amounts for the fleet, then record the delivery. A warning appears
when the target is outside the member's Sichtweite; the bookmarklet also stops at once when the
target system is not in the game's list.

### Derive "owned" buildings from owned research

- **Status:** done (2026-12-10)
- **Source:** user feedback, 2026-12-09
- **Area:** `techtree` (owned marks, path planner)

Original message (German, verbatim):

> verbesserungsvorschlag: wenn forschungen markiert sind als "vorhanden" dann die gebäude, die
> sich daraus bauen lassen, ebenfalls gleich als "vorhanden" markieren sofern alle
> voraussetzungen erfüllt sind dafür

Summary: when a member marks research as owned ("vorhanden"), buildings whose requirements are
then all met should be marked as owned too.

Notes and questions:

- "Owned" for a building currently means it is built, while all requirements met only means it
  *can* be built. Decide whether the derived state is the same `OwnedTech` mark or a separate
  state such as "baubar" (buildable), shown in the list, detail page and planner.
- Requirements may have `min_level`; owned marks have no level. Decide how levelled
  requirements count (ignore the level, or treat them as not met).
- Requirements come per origin page (`Requirement.origin`); use the union of all statements.
  Placeholder items (`is_placeholder`) have unknown requirements and must not be derived.
- Should derivation cascade (building → items that need the building), or only one step from
  research to buildings?
- Triggers: manual toggle (`toggle_owned`) and pastes (`_sync_owned` in
  `techtree/handlers.py`). If marks are stored, removing a research mark must also handle the
  derived marks, and `reparse` must stay idempotent. A computed state (no stored marks) avoids
  both problems.

Decision and implementation (2026-12-10): a computed state "baubar" instead of stored marks
(`buildable_ids` in `techtree/graph.py`). An item is buildable when it is a building, ship or
defense, not owned, not a placeholder, has at least one known requirement and all of them are
owned (union over all origins). `min_level` is ignored, and it does not cascade. Shown in the
list (card mark and status filter "baubar"), on the detail page (badge, "Ermöglicht" chips) and
on the map (node style, tooltip, info panel, legend). Nothing is stored, so toggling marks and
`reparse` need no follow-up.

### Docker test commands in AGENTS.md do not work

- **Status:** done (2026-12-09)
- **Source:** found while testing the rating, 2026-12-09

The documented `docker compose -f compose.yaml -f compose.<db>.yaml run --rm web pytest` failed:
the image had no pytest, the MariaDB user could not create `test_iudb`, and a `.env` was needed.

Fix: `compose.test.yaml` with services `test-sqlite`, `test-postgres` and `test-mariadb`
(own project name `iudb-test`, databases on tmpfs, no `.env`, MariaDB tests as root like CI)
and a `test` stage in the Dockerfile with the dev extras. The runtime image is unchanged and
still the default target. Also added `tests/fixtures/eingang` to `.dockerignore`: raw game
copies were copied into images built from a working copy that had them.

## Rejected

### iwdb features not taken over

- **Status:** rejected (user, 2026-12-11, comparison with the old iwdb)

- Player activity derived from score history (`m_aktivitaet`, removed in the iwdb GitHub
  version): not wanted.
- News, shoutbox and personal notepad (`m_news`, `m_shoutbox`, `m_notice`): not wanted; the
  alliance communicates elsewhere.
- Free-text admin log (`m_log`): the automatic audit log is enough.
- Sitting with stored game logins: design rule 8, no game passwords.
- Icewars-only modules: colour table, code book, planet demolitions (`m_colors`, `m_code`,
  `m_sprengung`).
- Admin pages for buildings, ship types, menu and styles: items come from pastes.

## Spielerübersicht and Kriegsstatistiken (user, 2026-12-25)

- Done: new app `war`, menu "Krieg" right of "Wirtschaft" with the tabs "Spielerübersicht" and "Kriegsstatistiken". Tables by diplomacy (Krieg, Feinde, Freunde, Neutral,
  Nichtangriffspakt, Bündnis, Eigene Allianz), each foldable (Krieg and Feinde open; red badge on the menu item while at war): player, alliance, planets with
  points, total points, last spy report. Search like in the player lists (picker from the ranking, alliance filter); "Sichtbar" limits to the own visibility range.
  Friend list (Freundesliste, table "Freunde" between "Feinde" and "Neutral") next to the enemy list; a player is on
  one list only; players are picked from the full ranking list (search while typing, filter by alliance or "Allianzlos", no free text, without the own alliance).
  Enemy list (Feindesliste) as a dialog opened from the overview, with add (player from a list) and remove; editing needs the new role right
  "Kriegsfunktionen" (`can_war`), which also opens Administration → Krieg ("Farbgebung Sondierungsalter": age colours of the spy report: green up to
  5 h, yellow up to 24 h, red older by default).
- Done: wars (model `War`) follow the diplomacy: opened when an alliance turns to war (start: "Beziehung seit"),
  closed when it leaves war; alliances already at war got an open war in the migration. Kriegsstatistiken has a
  selection: "Gesamtstatistik" or one war, labelled like "JKA ➜ TA · 25.12.2026 – offen" (arrow from the side that
  declared; direction, start and end are edited in Administration → Krieg).
- Open: "Letzte Sondierung" needs a parser for spy reports (Spionageberichte); waiting for copies from the game. Then
  the date links to a clean view of the report and gets its colour.
- Open: tab "Kriegsstatistiken" is there with its three foldable tables (empty); columns player, target, target alliance and a foldable list; filling them (destroyed ships, stolen resources, destroyed buildings; per player and target,
  foldable) needs battle reports (Kampfberichte); waiting for copies from the game.

## Menu groups (user, 2026-12-25)

- Done: Sondierungen (Geo-Sondierungen, Offene Geo-Sondierungen), Planungstools (formerly Planer: Pfadplaner, Zielplaner with its right, Large lab limit (user, 2026-12-25: "ein Limit für große Forschungslabore"): setting "Große Labore max." next to the small labs, default 25 (empty = no limit, 0 = none, only with the large-lab option); the supercomputer still comes. Credits at the end (user, 2026-12-26: "Creditziel am Schluss"): setting "Credits am Schluss"; after the last target the planner keeps going with the highest rate satisfaction bears (satisfaction buildings when that brings less than the missing credits within two days) until the amount is in stock; the plan ends then ("Creditziel erreicht"). Strategies are compared by the time of the targets first, then by the end. Defaults with 5,000: colony after 19.1 days, credits after 27.6 days. Settings window: the plan is computed only with "Speichern"; "Schließen" drops the changes. "Startwerte wiederherstellen" keeps the start time, the sync with the pasted overview, "Jetzt im Spiel" and the targets (user: "Standard" showed a new game, 18 days 23 h, although much was built). Moon mines and small labs mixed (user, 2026-12-26: "kann auch vermischt sein"): with the moon mines in the plan, the search also runs the best strategies with 1, 2, 4, 6 or 8 labs per moon mine, with 10, 20 or all labs before the first moon mine, and 10 labs first then 1:1; the fastest valid plan is kept (none that lets satisfaction fall below 20 % when the plan before did not). Defaults 18.2 instead of 19.0 days (8 labs per moon mine); most sweep variants 0.4 to 0.9 days faster, none slower. Take over settings (user, 2026-12-26): button "Einstellungen übernehmen …" next to "Als PDF speichern" opens a window with the members who stored a plan for themselves; "Übernehmen" applies that member's settings, for the own plan also "Jetzt im Spiel", start time, sync, calendar and notifications stay. When planning for another member, only that member's own plan is offered and taken over completely (settings, "Jetzt im Spiel", start time, sync, ticks, fixed plan); the member in turn sees "Planung von … für dich" and can take that over completely, so settings can be optimised for someone and handed over. Then computed and saved. "Jetzt im Spiel" also shows what tax and conversions should be set to now according to the plan (user, 2026-12-26: only the next change was shown, the value needed now was gone once the plan changed): "Laut Plan jetzt: Steuer … · Stahlproduktion … · Wasserproduktion …", red when it differs from the value entered. Bookmarklet "Planetenübersicht/Gebäude/Forschung senden" for the planner (user, 2026-12-26): one click in the game tab switches to Gebäude (hidden buildings shown), Forschung (finished research shown) and Heimatwelt and sends all three; offered under Zielplaner → Einstellungen → Start and on the paste page next to the single-page bookmarklet, now called "Aktuelle Seite senden" (which stays). See docs/pages-bookmarklet.md. Building levels (user, 2026-12-26: Kolonisationszentrum showed the costs of level 2): the buildings parser now reads the one-line level "Stufe: 1 / 8 · Nächste: 2 · …", so the "Kosten" of the next level no longer become the building's costs (building_info version 5). Zielplaner V2 (user, 2026-12-27: "zum Experimentieren", "unabhängig voneinander"): page zielplaner-v2/ next to the goal planner (menu Planungstools, heading tabs), same template with its own script start-planner-v2.js (a copy) and its own stored values (keys "iudb-startplaner2-…", locally and in the same PlannerState row, each version with its own time stamp; saving one never touches the other). The first opening starts with the goal planner's values. No calendar subscription.
- Goal planner loads quickly (user, 2026-12-27: "lädt lange, auch wenn sich nichts geändert hat"): done. The last result is kept in the browser (localStorage "iudb-startplaner-ergebnis…") with a key over the settings, start time, sync switch, planner data, pasted overview and the planner code; opening the page or a resize with nothing changed reuses it instead of computing all strategies again (was several seconds, twice with the resize observer). Then (user, 2026-12-27, both goal planners): the plan is computed in a background worker (the script itself runs as the worker; fallback in the page) while the previous plan stays visible, marked "wird neu berechnet"; the result is also stored on the server (PlannerResult, one per member plan and version, compressed) so another device shows it at once.
- Goal planner list (user, 2026-12-27): done. The whole step list with its filters folds away under "Bauschleife" (the notification switches stay outside; remembered, opened for the PDF and by "Zur Bauliste"). "Wann was einstellen" shows the next 4 buildings and 2 research steps; what is already running (ticked or pasted, end not yet passed) says "bereits im Bau" in green with its end time; research shows the current one ("am Forschen" with its end, also when only the pasted overview knows it runs, or "fällig") and the next.
- Geo-Sondierungen properties (user, 2026-12-27): done. Properties and the nebula badge show what they do after hovering for a second (tap on phones, keyboard focus); texts in scans/specials.py (from the game, given by the user). The "Besonderheiten" column filter is a list to tick several properties (one spelling per property: leading "*", case, close typos and trailing text merged into the known properties, only known properties and nebulae count (page texts like "Jetzt aktualisieren", "Später" or update notices dropped; a new property of the game is added to scans/specials.py), quantities kept only for natural sources and natives; all ticked must be present; old links with a typed text still work). Then (user, 2026-12-27): two buttons in the column that open a window to tick the properties, "Übernehmen" filters (groups: Nebel; Negative Eigenschaften: Radioaktiv, Toxisch, Wenig Rohstoffe, Instabiler Kern, Planetarer Ring; Anderes), each group with its own box: "Muss" (every ticked property must be there, parameter "special") and "Ohne" (planets with a ticked property are hidden, parameter "ohne"), each with "Leeren" and "Abbrechen"; a nebula also counts through the solar system.
- "für mich besiedelbar" (user, 2026-12-27): done. Also hides planets with an owner.
- Tech tree costs per level (user, 2026-12-27, e.g. Kolonisationszentrum, Solarplatten): done. building_info v6 keeps the "Kosten" of the next level ("Stufe: 2 / 8" -> level 3) or the next unit ("Vorhanden: 10" -> unit 11) as level_costs; the handler collects them per level (an older paste never replaces a newer one); the detail page has a choice "Stufe" (1 to max) or "Nr." (known units) that switches the costs and build time, unknown levels say which paste is missing. Run reparse --outdated after the deploy to collect the levels from stored pastes.
- Game rounds (user, 2026-12-27): done. Administration → Rundenwechsel (admins only), two steps with the code 0815; the active round is saved completely before every change (RoundArchive) and every round can be made active again, back and forth. Round tables per app in <app>/rounds.py; pastes carry their round (reparse and duplicates only in the active round); goal planner settings carried over. Accounts stay across rounds, but in a new round members have to be let in (RoundAccess per round, admins always; until then a waiting page; invited members are let in at once); the list to let them in is on the same page.
- Settings per round (user, 2026-12-27): done. Saved with the round and restored when switching back; a new round starts with defaults: role permissions off (admin role stays), everyone except admins becomes Gast, Grundeinstellungen DB (100 / 2 / 20 / 15 / 5 / 5 / 5, manual paste off, clipboard and bookmarklet on, Sitten off), profile choices (ranks HP, HC, Pinguin, Jedi; eleven play styles; governments), ranking ship settings none, war 24 / 48 h, member profile values (home planet and visibility automatic, gravity 0,5 to 2,0). Alliance name, tag and game URL carry over. Home planet automatic from pasted pages (active planet marked Heimatwelt or the only planet) or manual. Pages show which round their values belong to.
- Speed and structure review (user, 2026-12-27): done. Roles are loaded once per user object (the menu asked about a dozen permissions per page, one query each; cleared on role changes); the goal planner catalogue is kept in the process cache until the tech tree changes; the scan list loads only the solar systems of the page. Profile choices (core.SiteSettings.profile_choices) and visibility bonuses (economy.VisionBonus, a round table) moved out of the audit log, whose entries older than IUDB_KEEP_AUDIT_DAYS the cleanup deletes (they would have been lost).
- Tech tree placeholders with a cut-off name (user, 2026-12-27, from the old template project, e.g. "Fängt mal wer den Müll wieder ein? Er rennt"): done. Dropped (not merged, user: old entries) when a known item's name begins with it, also slightly differently written (punctuation, case, one letter in at most two words; numbers, roman numerals and short words must match; at least 15 characters, one candidate, same kind preferred): once by migration techtree 0009 and when such an item is pasted; a page naming it again links the known item. Placeholders used by orders or offers are merged instead.
  Techtree, Genetik; Techtree and Genetik left the top menu and are headings next to the planners), Ranglisten (Spielerliste, Transfer-Ranking) and Krieg (Spielerübersicht,
  Kriegsstatistiken) fold out in the top menu; "Handel" holds Angebote and Bestellungen and shows the open
  counts under its name ("A:" offers in green, "B:" orders in red); both pages head their tabs like Sondierungen.
  "Allianz" holds Mitglieder and Wirtschaft in the same way (headings "Mitglieder", "Wirtschaft").
- Done: uniform page heads. Sibling pages are heading tabs (Universum: Übersicht, Allianzen, Statistik,
  Reservierungen; Sitten: Alle Aufträge, Meine Aufträge, Historie, Einstellungen & Richtlinien; Techtree Karte and
  Änderungen under the Planungstools headings); views within a page are pill subnavs (Wirtschaft: Produktion &
  Rohstoffe, Transfers; Mitglieder: Liste, Planeten, Gebäude; Techtree: Liste, Karte, Änderungen). Single pages
  wrap their heading in `page-head` for the same spacing. Administration keeps its own subnav. The Krieg page heads its tabs like Sondierungen ("Spielerübersicht",
  "Kriegsstatistiken" as headings).
- Done: "Zuletzt da" in the member list follows activity (user, 2026-12-27), not the last login: pasted pages, orders, offers, deliveries, accepted offers, sitter orders and sitter history. New field `User.last_activity_at` (filled once from the stored data), kept up to date by signals listed in `accounts/activity.py`; the last login is in the tooltip.
- Done: crowns in the transfer ranking (user, 2026-12-27): in each ranking (sent, received, total) the first three get a crown next to the name, gold, silver and bronze (`core/_crown.html`, reusable for other rankings).
- Done: all font sizes one step smaller (user, 2026-12-28): base size 88.75 % instead of 95 % (phones 93.75 % instead of 100 %); everything in rem scales with it.
- Done: compact layout (user, 2026-12-28: "an manchen Stellen wird unnötig viel Platz verschwendet"): number fields at most 12rem wide (6rem and low in tables), date and time fields at most 16rem; form fields and buttons lower and with less space below; table cells with less padding; the ship cost table of the ranking evaluation only as wide as its columns need, ship names on one line; free text in table cells (paste results, sitter history, invites, reservations, access notes, audit log) wraps within 28rem (`td.cell-text`); member notes 4 rows high.
- Done: building levels from "Nächste" (user, 2026-12-28: Kolonisationszentrum showed the same costs for levels 1 and 2; the game showed "Stufe: 0 / 8 · Nächste: 2" while level 1 was being built): building parser version 7 takes the level of the shown costs from "Nächste", base costs only for level 1, wrong base costs equal to a later level are fixed. After deploy: `manage.py reparse --outdated`.
- Done: notifications per planned member (user, 2026-12-28: it rang for another member's plan, and the message did not say for whom): the notification switches and the reported steps are stored per planned member, so switching them on for one's own plan no longer covers plans made for others; a message for another member says "Zielplaner für <Name>"; the calendar address is only given to the page of one's own plan (Zielplaner and V2).
- Done: "Flexibler Zielplaner" (user, 2026-12-28): a third goal planner at `zielplaner-flexibel/`, a copy of Zielplaner V2 (`start-planner-flex.js`, keys "iudb-startplaner3-…", state and result with `v=3`, starts with the values of V2), to be developed on its own. Planning tools in the order Pfadplaner, Techtree, Genetik, Zielplaner, Zielplaner V2, Flexibler Zielplaner (menu and tabs). The planner versions in `techtree/views.py` are numbered (1, 2, 3). Own building list (user, 2026-12-28, flexible planner only): a list of buildings (with count) and research in the member's order, added by search at the end or before an entry, moved with ▲▼, removed with ✕, or taken over from the computed plan; an entry only goes behind its requirements (owned at the start, i.e. the pasted pages when synced, or earlier in the list), otherwise a hint says what is missing. The simulation follows the list (relative counts) with start and finish times per entry; "Bis zum Ziel erweitern" goes on to the goal afterwards, otherwise the plan ends with the list; "Planer darf dazwischen ergänzen" allows fillers while an entry waits, "nur hinten" runs the list exactly. Stored with the fixed-plan key (saved in iudb); replaces "Plan fixieren" there. Views and buttons (user, 2026-12-28: "Ansicht umschaltbar: Planungsmodus, Normal; Ergänzen/Berechnen nur mit Button"): the list is edited in the planning mode only; edits change the plan only with "Berechnen" (the list as it is, the plan ends with it) or "Bis zum Ziel ergänzen" (the planner goes on to the goal, the computed steps become the list); until then the page shows the list as last computed and says so. Named plans (user, 2026-12-28) in the planning mode: "Neue Planung" (empty list, no goals), "Planung speichern" (under a name, with list, goals and the in-between choice), "Planung laden" (choice of the saved ones, also delete), "Planung leeren" (the list), "Planung resetten" (list and settings to the defaults); all stored with the list in iudb. The planning mode hides goals, surplus, now in game, next steps and notifications. A new flexible planner starts with the own list on and empty, and an empty or not yet computed list gives an empty building loop (also without the steps done from the pasted pages). Special actions in the list (user, 2026-12-28): tax rate, steel or water production (0/50/100 %) and a pause of some hours, each coming when the entries before it have started; a tax set in the list ends the automatic tax for the rest of the plan; "Bis zum Ziel ergänzen" keeps them at their place. Settings button only in the planning mode. "Berechnen" with a goal set goes on from the list to the goal, without one it ends with the list; "Bauschleife leeren" empties only the building loop and keeps the list. Saving and loading (user, 2026-12-28) by kind: a project (settings and own list), settings only, or the own list only; the in-game values of the moment (start time, tax, sliders now) are not saved; loading changes only what was saved. Saved plans are shared (user, 2026-12-28): stored on the server (`SavedPlan`, with owner, title and time), listed for everyone with goal planner access, saved by members (guests only load), overwritten under the same title by their owner and deleted only by their owner; plans saved in the browser before go to the server once. Under each list entry a compact line with stock and net production per hour when it starts (user, 2026-12-28), hidden with the filter "Ressourcen anzeigen"; "Mit meiner Gebäudeübersicht abgleichen" sits on the planning page instead of the settings (with it the plan starts from the pasted pages, without it from the start resources). "Ressourcen berechnen" fills only these lines (the list computed on its own, the building loop stays), optionally again automatically a set number of seconds after the list or settings changed. The lines show the state once an entry is finished (also a start line, population and satisfaction with its balance); after a change they stay, pale, marked as not current; a falling balance is yellow, red when the set minimum is reached within 24 h; an entry whose costs the stock before it does not cover is red with what it needs and what is missing. A category choice (tech tree "Kategorie", only sent to the flexible planner) narrows the search for buildings and research; list entries move by drag and drop at the grip ⠿ (mouse and finger) as well as with ▲▼, with the same requirement check.
- Done: Transfer ranking without self-transfers (user, 2026-12-29): transports a player sends to themselves (one own planet to another, same name in any case or same account) count neither as sent nor as received, also not as a ship transfer; the ranking page says so.
- Done: Flexibler Zielplaner, view "Normal" with its own loaded plan (user, 2026-12-29): the normal view no longer takes the plan or the list of the planning mode. "Plan laden" there picks a saved plan with a building list; the view shows exactly that plan (kept in iudb with the planner's state, "Plan entfernen" drops it). The pasted pages only update the times, mark what is being built ("bereits im Bau", with its end) or researched, and tick what is finished ("erledigt"); nothing else is computed, sliders and tax stay as set in the game except for the plan's own actions. Building numbers are absolute: a saved plan now keeps what the planet had when it was saved (`base`), older plans count from the pasted pages at loading. Without a loaded plan the view shows only what is running.
- Done: Flexibler Zielplaner, compact page (user, 2026-12-29): the plan bar of "Normal" sits in the row of the view switch, the three top cards keep their own height with smaller figures and padding, "Wann was einstellen" shows building and research side by side with one line per step; all rules scoped to `body.fx-page`, the other planners keep their look.
- Done: Flexibler Zielplaner, "Normal" without computing (user, 2026-12-29: "nur ein Bauablauf/Forschungsablauf … die Berechnung erfolgt im Planungsmodus"): saving a plan computed for exactly its list also keeps the computed flow (`tl`: steps with real times and durations). "Normal" shows that flow as it is; the pasted pages tick what is built or researched, mark what is running with its real end and move later steps when one runs late (one building and one research at a time, never earlier than planned; special actions move with the building flow). No resources, tax or satisfaction are computed there; the figures of the planning mode (Überschuss, Ergebnis am Ende, Produktion, Zeitstrahl) are hidden. Plans saved without a computed flow say so. Supersedes the automatic tax of PR #115 (closed).
- Done: Flexibler Zielplaner, starting values in the planning mode (user, 2026-12-29): "Ausgangswerte" (tax, steel and water production) in the box "Eigene Bauliste" are what the computation starts with; at first a copy of "Jetzt im Spiel", then set on their own ("Aus „Jetzt im Spiel“ übernehmen" copies again), saved with the planner state and with projects and settings. "Jetzt im Spiel" in "Normal" is only a display of what is set in the game and what to change; the computation no longer reads it.
- Done: the flow for "Normal" comes from the own building list in its order, with the times the list shows (from "Berechnen" or from "Ressourcen berechnen", the building loop need not be filled), plus the tax and slider changes the computation added itself. A plan loaded into "Normal" that equals the current list takes its times from there even if it was saved before. The server keeps `tl`, `base` and `p0` of a saved plan (it dropped them before, so "Normal" got no times). What the pasted pages show running but the flow lacks (started before the plan, or a list entry without a time) is shown as "bereits im Bau" / "am Forschen" with its end, and the later steps wait for it; a tax or slider change the computation added is left out when the list has the same change at that time. Research times in "Normal" follow the research points: the rate of the pasted page (remaining points / remaining hours of the running research), raised whenever a lab, the university or the planetary supercomputer of the flow or the building queue is finished.
- Done: Flexibler Zielplaner, "Normal": earliest and latest time per building (user, 2026-12-29). The game's building queue holds two (one being built, one waiting): a building can go into the queue as soon as the one two places before it is finished (earliest, left, green) and must be in it when the one before it is finished (latest, right, no idle time). Shown in "Wann was einstellen"; the table names the earliest time after the building.
- Done: Flexibler Zielplaner, messages by kind (user, 2026-12-29): "Gebäude fertig" sounds when a building is finished while another one is still being built (a place in the game's queue is free), "Bauschlange leer" when none is left; finishes the pasted pages already show give no message. Own sound, volume, repetitions and "min vorher" (lead time, 0–240 minutes) for the building loop (start, tax, conversion), buildings (finished, queue empty) and research (start, finished); at first all as the one sound set before. Stored per device.
- Done: Flexibler Zielplaner, one box and one sound row per kind of message (user, 2026-12-29): "Bauschleife" (start a building, queue empty), "Gebäude fertig", "Steuer/Wandlung" (new, own sound), "Forschung fertig" (research start and end), each with sound, volume, repetitions and lead time in minutes and seconds; "Benachrichtigung aktivieren" switches all. The page's three former boxes are hidden in this planner; their settings are taken over once.
- Done: staged messages (user, 2026-12-29: "5 min vorher und dann nochmal 1 min vorher"): "+ Stufe" adds further lead times (minutes and seconds, removable with ×) to each kind of message; each stage sounds once, stages passed together sound once.
- Done: Zielplaner and Zielplaner V2 get the same messages as the flexible planner (user, 2026-12-29): four kinds (Bauschleife, Gebäude fertig, Steuer/Wandlung, Forschung fertig) with own box, sound, volume, repetitions, lead time in minutes and seconds and further stages; "Gebäude fertig" when a place in the game's queue is free. Each planner keeps its own stored settings.
- Done: Allianz → Parserstände (user, 2026-12-29): a list of the active members with the time of their newest paste per kind: Allianzkasse per account, Wirtschaft (sidebar status), Gebäude and Forschung per planet (planet from the sidebar of the page). Buildings pages count only with hidden buildings shown, research pages only with the completed research shown. Dates are coloured by age in three steps; colours (picker and hex code) and the hours of steps 1 and 2 are set under Grundeinstellungen DB.
- Done: planet status parser v5 (user, 2026-12-29): the sidebar layout "AKTIVER PLANET / 3-97-5 Moep (Heimatwelt) / 1 eigene Planeten" gives coordinates, name and object type again (before, such copies had no planet, so Parserstände and Wirtschaft missed them). Parserstände takes the planet the sidebar of a paste was stored for and counts a buildings page as incomplete only by the switch "Ausgeblendete einblenden/anzeigen".
- Done: Parserstände also places copies without coordinates (sidebar lines run together, phone copies): on the member's planet of that name, or on the only planet of a member with one planet.
- Done: PC copies with lines run together (user, 2026-12-29): research overview parser v2 reads "PhysikEVO 1" (before such research pages were not recognized), planet status parser v6 reads the run-together sidebar ("⛓️ Eisen(+978/h)29720", "LAGER🧪 Chemie 10.000…", "◈HeimatweltMoep▦…"). Stored pastes need a reparse (Administration → Parserhistorie → neu auswerten).
- Done: Parserstände checked with phone copies (user, 2026-12-29): "Wirtschaft" shows the same "Stand" as the page Wirtschaft (newest sidebar of any page, user, 2026-12-29); planet status parser v7 takes the planet name from it; phone copies without planet go to the planet stored for their sidebar (amounts) or the only planet; research overview categories in capitals become "Kolonisation".
- Parserstände: research counts per account (user, 2026-12-29: research is the same on every planet), the newest complete research page wherever it was copied, shown once per member.
- Done: planet status parser v8 (user, 2026-12-29): with several planets the list under AKTIVER PLANET names all own planets; the active planet is the one named below the list (before, the first entry, the home world, was taken for every page).
- Done: parser `economy_overview` (user, 2026-12-30): the page "Wirtschaft" copied without the sidebar ("PLANETENVERWALTUNG … Wirtschaftsübersicht von Systrodox") becomes the planet status of the named planet (amounts and production from the Gebäudeübersicht, credits); storage, satisfaction and research points stay as in the previous status.
- Done: a skipped planet status says why and what is needed (user, 2026-12-30): the planet name that matched none of the member's known planets (listed), or that the page names no planet, and that a copy with the sidebar or the planet's home page with "PLANETENÜBERSICHT [g:s:p]" makes it known; names also match an older status of the member.
- Done: a planet status naming a planet without coordinates also finds the member's planet of that name in the universe (system views: owner = player of the member's name), e.g. a new colony; the skip message names the system view as a way.
- Done: no overwriting of another planet (user, 2026-12-30: the colony Aurora overwrote the home world): a page found without coordinates (by amounts or as the only planet) is skipped when it names a different planet than the one found; "only planet" needs the page's count of one and no other planet of the member in the system views; Parserstände no longer assumes the only planet for copies without a count.
- Done: planet names only from a clean link to coordinates (user, 2026-12-30): the name of a page is stored only when the page itself gives the coordinates (home or colony page, sidebar with coordinates, system table); otherwise the planet keeps the name of a system view or of its earlier status (also when assigned by hand). Pages "Wirtschaft" without sidebar can be assigned by hand.
- Done: Wirtschaft and Parserstände show the planet name of the newest system view where it shows the member as owner (renamed or wrongly named planets; nothing saved).
- Done: planets of the system views are listed under their owner in Wirtschaft ("noch kein Stand", no amounts) and Parserstände as soon as a system view shows them (user, 2026-12-30: a new colony appears right away); the first page with its amounts fills the row.
- Done: economy page parser v2 (user, 2026-12-30): also pages with sidebar (phone copies with "Wirtschaftsübersicht von Aurora") count as Wirtschaft, the planet name comes from the page; names are resolved first by the system views, stored names that a system view contradicts no longer count.
- Done: on reparse only a planet assigned by hand stays; one found automatically is found again, so wrong matches are corrected, and the planet the status left shows its previous status again.
- Done: members known only from system views are grouped like others in the Wirtschaft overview (header "n Planeten", "noch kein Stand").
- Done: "Eingefügte Texte" has a filter row in the table head (Nr., Datum, Von for admins, Parser, Status; fields send on change).
- Done: Flex planner "Normal": changes to "Jetzt im Spiel" (tax, steel, water) are stored right away and survive a reload.
- Done: build queues with more than a day left ("1 T 02:35:58") are read on the home and buildings page, so the planners see the queued building.
- Done: stores (Chemie-, Energie-, Eis- & Wasserlager) in the pasted queue get the planner id, so V1/V2 no longer plan a queued store once more.
- Done: Techtree → Sichern: export the shared tech tree as JSON (everyone), import it again (admins; adds missing, optional overwrite, never deletes).
- Done: the pages bookmarklet also reads "Wirtschaft" (Produktion & Verbrauch) and sends four pages.
- Done: the goal planners (V1, V2, flex) take the tax rate for "Jetzt im Spiel" from the newest economy page when it is newer than the hand entry; the pages bookmarklet is named "Planetenübersicht/Gebäude/Forschung/Wirtschaft senden" and its hints say to click it once per planet.
- Done: the pages bookmarklet works in narrow windows (phone, small iPad window): it opens the folded game menu and reads the sidebar with it.
- Done: the pages bookmarklet finds the planet page as "Heimatwelt" or "Kolonie" (every planet but the home planet).
- Done: orders offer the member's own planets as target (home planet, planets with a status, planets of system views); other coordinates can still be typed.
- Done: bookmarklets offer their code to copy ("Am Handy: Code zum Kopieren"), for phones where the link cannot be copied (Firefox on Android).
- Done: offers offer the own planets as start planet, and claims as target (other coordinates still possible).
- Done: when the browser blocks the popup of a bookmarklet (Firefox, also on phones), a box over the game page offers "An iudb senden"; the click opens the iudb window.
- Done: the goal planners (V1, V2, flex) scale the ice production of buildings with the ice density of the planet from the pasted page ("Eis 99,31% Eisdichte"). Open: the density falls with mined ice; not modelled over the plan. Findings (2027-01-02): geo reports give "Natürliches Eisvorkommen" = Eisdichte × 30,000 (2.82M/94 %, 3.03M/101 %, 1.365M/45.5 %), so 1 point = 30,000 ice. Measured on a home planet (5 crushers, +10 % government bonus, 8 moon mines): 99.31 % (30.12. 07:51), 99.23 % (01.01. 16:39), 99.20 % (02.01. 10:56), i.e. about 40–50 ice/h depleted while the crushers yield about 100/h base; which production counts is unclear. IceWars had a floor of 5 % (ice planets 15 %). Idea: measure the fall per planet from the stored statuses and continue it linearly.
