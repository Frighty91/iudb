# Parsers

A parser recognizes a supported game page or manually supplied JSON response and returns
records. Handlers in the domain apps apply those records to the database.

## Ingestion and reprocessing

1. Submitted text is normalized for line endings and stored raw before parsing. Texts of 8 KiB
   or more are compressed; always read them through `Paste.raw_text`. A matching text hash
   reuses the existing paste rather than creating a duplicate. Geo-parser pastes can be submitted
   again if their scans were deleted.
2. Each registered parser scores the text from 0 to 1. The parser with the highest positive score
   is selected. `planet_status` has a deliberately low score, so it is a fallback for pages with
   a `PLANETENSTATUS` block but no more specific parser.
3. The selected parser returns `ParsedRecord` objects. A handler registered for each record's
   `kind` stores it; outcomes include created, updated, unchanged, duplicate and skipped.
4. For every selected parser except `planet_status`, the `PLANETENSTATUS` sidebar is also parsed
   and sent to the economy handler when present. Its data belongs to the submitter's active
   planet. The sidebar parser version is not stored separately from the page's main parser.
5. Unknown text is retained as an unrecognized paste. Parse or handler errors are shown in the
   paste result; unsupported record kinds are skipped rather than stored.

Most pages have no game timestamp, so their paste time is the observation time. Handlers avoid
letting an older paste overwrite newer observations. Geo scans use the report time when present
and are deduplicated by planet and report time.

## Registered parsers

Parser versions below are the current `version` values. They are bumped when a parser's output
changes.

| Key (version) | Source | Records and notable behavior |
|---|---|---|
| `geo_report` (3) | Opened "Geologischer Sondierungsbericht" message | `geo_scan`; supports the current report format with fields, timestamps, special properties and extra labeled fields. The older report format is not supported. |
| `research_info` (2) | Opened research detail dialog (`· EVO n`) | `tech_item` research with costs, requirements, effects and unlocks; status/footer text is excluded from item names. |
| `research_overview` (2) | Research cards (`EVO n`, name and status) | `research_overview`; creates missing tech-tree placeholders and marks completed research as owned. Missing cards do not remove existing ownership. Since version 2 also PC copies with category and EVO on one line ("PhysikEVO 1", `research_overview_inline_2026-12-29.txt`); categories in capitals (phone copies, "KOLONISATION") are stored as "Kolonisation". |
| `building_info` (6) | Buildings page, list and/or expanded entries | `tech_item` buildings with category, details, costs, levels, effects, requirements and ownership status. |
| `alliance_members` (1) | Alliance overview (`MEINE ALLIANZ`, member count and name/rank pairs) | `alliance_members`; an incomplete list is not treated as authoritative. Unknown rank labels are retained but not applied. |
| `galaxy_map` (1) | One galaxy map (`Galaxiekarte`, `Galaxie n`, system statuses) | `galaxy_map`; stores discoveries, stargates and visible features. "Unbekannt" never undoes another member's discovery. |
| `galaxy_system` (3) | One solar-system page (`Sonnensystem g-s`) | `galaxy_system`; stores position data and occupation changes. Supports own-ship count lines and HP/HC rank markers in alliance cells. Since version 3 also the glued layout of 2026-12-21 (cells without line breaks, see below). |
| `highscore` (2) | Tab-separated player or alliance ranking table | `player_ranking` or `alliance_ranking`; recognizes player categories and the glued "Du" marker on a unique own row. |
| `diplomacy` (1) | Alliance diplomacy page (`Bestehende Beziehungen`) | `diplomacy`; infers completeness by comparing relationship counts with the page counters. |
| `planet_status` (5) | `PLANETENSTATUS` sidebar | `planet_status`; extracts active planet, resources and production, storage, bunker, population, satisfaction and research-point production. Since version 4 also the research running now (`research`: name, FP done, FP total, from "🧪 Robotik" and "4.572,9 / 30.000 FP"). Also parses desktop/mobile active-planet layouts. Since version 3 also the sidebar without coordinates (object type and name only, see below). Since version 5 also the layout of 2026-12-29 with dashes: "3-97-5 Moep (Heimatwelt)" under `AKTIVER PLANET` (coordinates, name, object type in brackets; the own planet count on the next line). Since version 6 also sidebars whose lines run together (PC, 2026-12-29): "⛓️ Eisen(+978/h)29720", "🔬 Forschungspunkte737,1 FP/h", "🧪 exterrestrisches Siedeln8.253,8 / 25.000 FP", "LAGER🧪 Chemie 10.000…" and "BUNKER…" on one line, and the menu entry "◈HeimatweltMoep▦…" for the home world's name. Since version 8 the list under `AKTIVER PLANET` with several planets ("3-20-8 Knutschkugel (Heimatwelt)", "3-14-7 Flauschpuschel", …, then "3 eigene Planeten") is read as the list of all own planets; the active one is the planet named below it ("◈ / Kolonie / Flauschpuschel"), `planet_overview_multi_2026-12-29.txt`. Since version 7 the page "Wirtschaft" gives the active planet's name ("Wirtschaftsübersicht von Moep") when the sidebar names none (phone copies). |
| `economy_overview` (2) | Page "Wirtschaft" (since version 2 also with the sidebar, e.g. phone copies `economy_overview_phone_2026-12-30.txt`; then the sidebar's status counts and the page adds the planet name), copied without the sidebar (`Wirtschaftsübersicht von …`, credits, tax table, amounts and production of the Gebäudeübersicht; `economy_overview_2026-12-30.txt`) | `planet_status` for the named planet (found by name among the member's planets, else assigned by hand under Wirtschaft); storage, satisfaction and research points stay as in the planet's previous status. The planet is found by name first in the system views (owner = the member), then among the member's stored planet names. |
| `transport_report` (4) | Opened transport report ("Transportbericht") | `transport`; reads sender, receiver, coordinates, timestamp and cargo. The handler stores the transfer identity and cargo. Since version 4 it no longer takes ship-transfer reports. |
| `uebergabe_report` (1) | Opened ship-transfer report ("Schiffsübergabebericht") | Same layout and code as `transport_report` (subclass), so the paste list shows the kind: `transport` records with the handed-over ships (`TransferShip`) and the unloaded cargo (crew). |
| `alliance_treasury` (2) | Alliance treasury page (`Allianzkasse` with `Transaktionshistorie`) | `alliance_treasury`; one record with the current balance, every booking (Allianzsteuer, Einzahlung, Auszahlung) with time, player, recipient of a payout, amount and balance afterwards, and since version 2 the paid entries of "Meine Steuerhistorie" with the page owner. The handler stores each booking once and counts a tax payment found in both lists once. |
| `ship_info` (1) | Ship detail page from the shipyard ("Baukosten" and the footer "Katalogwerte ohne individuelle Baukosten- und Bauzeitboni.") | `tech_item` ship with building costs, build time, crew and the technical, civil and combat data as attributes. Requirements are not stored (see below). |
| `planet_overview` (7) | Galaxy planet overview in PDF/block or text-table form | `geo_scan` plus one `system_view` record per system. Already-scanned planets are skipped. There is currently no handler for `system_view`, so those records are reported as skipped and do not update universe data. |
| `api_research` (1) | JSON object with a `research` list | `tech_item` research, including costs, prerequisites, effects, unlocks and the submitter's completed status. |
| `api_buildings` (2) | JSON object with a `buildings` list | `tech_item` buildings, including base costs, levels, effects, requirements and the submitter's owned status/count when supplied. |
| `api_ranking` (1) | JSON with `playerRankings` and/or `allianceRankings` | Player total/building/research rankings and alliance total ranking. |
| `api_galaxies` (1) | JSON with a `galaxies` list | `galaxy_list`; stores galaxy type, unlock state, system count and stargate count. |
| `api_systems` (1) | JSON with one `galaxy` and its `systems` list | `galaxy_map`; the API view of a galaxy map. |
| `api_system` (1) | JSON with `galaxy_number`, `system_number` and `positions` | `galaxy_system` plus any included `geo_scan` findings. |

### Building queue (start planner)

`planet_status.parse_build_status(text)` and `parse_research_status(text)` read the home page
("AUSBAUSTATUS": per planet `(galaxy, system, position)` the queue with "Fertig um 23.12., 09:55 Uhr"
and the remaining time, with a day count when more than a day is left ("1 T 02:35:58"); "FORSCHUNGSSTATUS": current research, FP done/total, FP/h and
"Voraussichtliche Fertigstellung: 25.12.2026, 21:38:23"). Both handle glued cells. They are not part of
`parse()`. When the home page was pasted after the buildings page, the start planner takes queue,
sidebar and research from it (matched by the coordinates of the buildings page's planet); buildings
the buildings page had queued and that are finished by then count as built.

`building_info.parse_build_queue(text)` reads the queue at the top of the buildings page
("BAUPLATZ 01", status "Im Bau" or "Warteschlange", building name, "05:29:08 verbleibend" or "1 T 03:10:00 verbleibend"; one cell
per line or glued into one line, free slots skipped) as a list
of `{slot, status, name, remaining_seconds, finish}`; `finish` is the clock time from "Fertig um 01:55 Uhr
(23.12.2026)" as (hour, minute, day, month, year), without a date when the game shows none. The start
planner prefers it over the remaining time (which counts from copying, not pasting); a building already
finished at the time of the paste counts as built. The time of the copy is derived from a finishing clock time minus its remaining time; the running research from the sidebar then ends after its missing FP at the sidebar's FP/h, counted from the copy (if that is before the paste, it counts as researched). It is not part of `parse()` (so the parser version is
unchanged); the start planner (`techtree.views.start_planner_snapshot`) reads it from the member's
newest stored buildings paste together with the building counts, the sidebar (`parse_status`) and the
member's owned research, and continues its plan from that state.

## What to copy and what is stored

In-game menu names are German.

- **Geo scan:** Nachrichten → Flottenberichte → open the report → Ctrl+A, Ctrl+C. The page
  navigation may be included.
- **Research:** Forschung → click a technology so the detail dialog is open → copy.
- **Ship:** Werft → Schiffbau → open a ship → copy (the dialog alone or the whole page). The
  name is the line after "Zurück zur Schiffsübersicht", otherwise the first short line above
  the description. Building costs ("Baukosten", without "Besatzung") replace the ship's costs
  in the tech tree; the transfer ranking's ship evaluation uses them. Crew, build time and the
  data blocks are stored as attributes. Requirements are left as they are: the page names the
  prototype research by an internal name ("Systrans1") and lists alternative shipyards, which
  the tech tree cannot express. Fixtures `ship_info_*_2026-12-22.txt`.
- **Research overview:** Forschung → enable "Abgeschlossene Forschungen anzeigen" → copy.
  Creates missing technologies with their category and marks completed ones as owned for you.
- **Buildings:** Gebäude → copy the whole page (preferably with "Ausgeblendete anzeigen"). This
  yields category, costs, build time, workers, build limit and effects, and marks what you
  already own. **Requirements and base costs** only appear in the expanded entry: click the
  building and copy again. A later list copy does not delete that information.

Notes on building costs from the list: they apply to the next unit or the next level. For level
buildings from level 1 on they are not the building's costs; since version 6 they are kept as `level_costs`
(costs and build time of the next level), which the tech tree collects per level over several
pastes for its level choice (an older paste never replaces a newer one; on a reparse, what the same paste stored
under another level is dropped). Since version 7 the level the costs are for comes from "Nächste: n" (as a heading
or on the level line), and only n = 1 gives the base costs: the game can show "Stufe: 0 / 8 · Nächste: 2" while
level 1 is being built. Without "Nächste" it is the current level + 1. Base costs equal to the costs of a later level
(left by such a misread) are replaced by the known costs of level 1 or dropped. Build times stop before "👥" when
the page has both on one line. The level is read from the heading "Stufe:" with "x / y" on the next line, or from the
one-line form "Stufe: x / y · Nächste: … · Planetenkapazität: …" (since version 5; before, a member with level 1
stored the costs of level 2 as the building's costs). For buildings you already own they count as
"observed" (some, e.g. labs, get more expensive with every unit) and never overwrite costs that
are already known.

- **Alliance members:** Allianzen → Übersicht → copy. Applies the in-game ranks (HP/HC/Mitglied)
  to matching iudb accounts. Only pastes by an admin, HP or HC are applied; HP/HC can only set
  ranks below their own (an HC cannot appoint HCs). The result lists players without an iudb
  account. An older paste never overrides a newer rank (later paste or manual change).

- **Transport or ship-transfer report:** Nachrichten → Flottenberichte → open the report →
  copy. Cargo is stored once per transfer identity (timestamp, sender, receiver and coordinates),
  even if both parties paste it. Cargo rows retain delivered, expired and returned amounts.
  A ship-transfer report ("Schiffsübergabebericht", fixture
  `ship_transfer_report_2026-12-20.txt`) gives two records with the same transfer identity: the
  ships ("Schiffstyp Anzahl Besatzung") and the unloaded cargo (e.g. Bevölkerung as crew). Ships
  are stored per type and count (`TransferShip`) and matched to the tech-tree ship of the same
  name (with or without the type in brackets); an unmatched name is matched again when the
  ranking is computed. Ship transfers pasted before ship counts were stored need
  `manage.py reparse --parser transport_report` (they are then recognized as `uebergabe_report`;
  `--outdated` finds them too). Ship counts are not matched to orders.
- **Alliance treasury:** Allianzen → Allianzkasse → copy the whole page. The game shows the
  latest 100 bookings, so paste the page again from time to time. Each booking is stored once
  (`TreasuryEntry`, key: type, time, player, recipient, amount and balance afterwards), so
  pasting overlapping pages only adds the new ones. A payout line "A → B" is booked by A for
  recipient B. Amounts keep their decimals. The transfer ranking counts Allianzsteuer and
  Einzahlung as credits sent by the payer and Auszahlung as credits received by the recipient,
  weighted with the admin setting "Allianzkasse (Credits)"; bookings do not count as transfers.
  The transaction history holds only the latest 100 bookings of the whole alliance, so it
  loses older tax payments quickly. "Meine Steuerhistorie" lists every tax payment of the
  member who copied the page; its paid entries ("Bezahlt", amount above 0) are stored as tax
  of the page owner: the name from the PC sidebar ("<name> · Profil bearbeiten"), otherwise
  the member who pasted it (the phone copy has no profile line). A tax payment of the same
  player and amount within 10 minutes counts once, because both lists show the same payment
  with times up to a minute apart. A payment first known only from the own history (no
  balance) takes over time and balance when the transaction history shows it. The tax
  settings on the page are not stored. The phone copy has the same layout (fixture
  `alliance_treasury_handy_2026-12-22.txt`).
- **Resources and production:** most supported game pages carry the sidebar of the planet that
  was active while copying. To update a colony, switch to it in the game and copy a supported
  page. The active coordinates must be recognized for the status to be assigned to a planet.

- **Planet overview:** copy the galaxy planet overview (PDF text or its text/block view). The
  parser extracts geo-scan values and groups listed planets by system. Planets with any existing
  geo scan are skipped. It also emits a system summary record, but no handler currently stores
  that record; it appears as skipped in the paste result.

- **Galaxy map:** Galaxie → choose a galaxy → copy. Records every system of the galaxy, marks
  discovered systems, stargates and features such as nebulae. "Unbekannt" only means the
  submitter has not discovered the system yet; it never undoes a discovery by someone else.
- **Solar system:** Galaxie → open a system → copy. Stores planet type, object type, owner,
  alliance tag, planet name and points per position. Owners become players, tags become
  alliances. A changed owner is recorded as "besiedelt", "Besitzer gewechselt" or "verlassen",
  and active reservations of a planet that is now colonised end automatically.
- **Ranking:** Rangliste → Spieler or Allianzen → copy. Player ranking records rank, points,
  alliance and HP/HC per player, plus a points history. The category (Gesamt, Gebäude, Forschung)
  comes from the points column; only the total ranking updates rank and alliance. The game marks
  the own row with a "Du" badge glued to the name ("SpielerMDu"); the parser removes it only if
  exactly one name ends in "Du". Alliance ranking stores name, members and points for the total
  category only.
- **Diplomacy:** Allianzen → Diplomatie → copy. Sets NAP and war per alliance. Only pastes by an
  admin, HP or HC are applied. When the counters show the list is complete, NAPs and wars that
  are no longer listed are reset to neutral; a manually set Bündnis stays.

For pages without an explicit observation date, the time of pasting counts as the observation
time. A paste never overrides data seen later (including during `reparse`).

Geo reports: special properties (e.g. "Gold", "Natürliche Quelle: 15 / h") are combined into
"Natürliche Quelle (15 / h), Gold"; the scan list can filter on them.

Research requirements name buildings only by their internal name (e.g. `universitaet`). They are
mapped to the building "Universität" via the slug as soon as its page is pasted.

## JSON from the game API (unofficial)

The game front end loads data as JSON from `api.iceuniverse.de`. The API is undocumented, and
whether players may use it is **not confirmed**. iudb never calls it and never accepts cookies or
tokens. A member can submit a response as pasted text or upload UTF-8 JSON object files on the
paste page (up to 10 files at once; each must fit `IUDB_MAX_PASTE_CHARS`, 500,000 characters by
default). Each file becomes its own `Paste`. Supported response shapes:

- **Research (`research` list):** research catalogue values, categories, EVO, FP and resource
  costs, effects, requirements and unlocks. A completed status marks the item as owned by the
  submitter. `firstResearcher` data about other players is discarded.
- **Buildings (`buildings` list):** catalogue values, base costs (from `costs`, falling back to
  `costDetails.baseCosts` and `kosten`), build time, workers, points, limit, effects, levels,
  requirements and unlocks. Unsupported complex requirements and source notes are kept as notes.
  Planet-dependent `effectiveCosts` are ignored. `globalCount` supplies the submitter's total
  building count across planets and ownership status; counts are replaced only by newer pastes.
  `localCount` can indicate ownership but is not used as the stored total. The response does not
  name the planet, so counts cannot be assigned to one. The API has no categories; categories
  already learned from a buildings page are retained.
- **Ranking (`playerRankings`, `allianceRankings`):** player total, building and research
  rankings, and alliance total rankings. Points are rounded to whole numbers and
  `isCurrentPlayer` marks the submitter's row.
- **Galaxy list (`galaxies`):** type, unlock state, number of systems and stargates per galaxy;
  stored as `universe.Galaxy`.
- **Systems of a galaxy (`galaxy`, `systems`):** like the galaxy map page. Visible systems count
  as discovered, `stargate` marks a stargate, and `nebula_type` becomes a feature. Invisible
  systems only mean the submitter has not discovered them.
- **Solar system (`positions`):** like the solar-system page, with body type, owner, alliance
  tag and rank, planet name and building points. Body types come from included scans when
  possible; `rocky` and `ice` map to Gesteinsplanet and Eisplanet. Unknown body types produce a
  warning. Occupied positions are represented as "Heimatplanet" or "Kolonie". Included
  `geology_scan_findings` become `geo_scan` records. Their timestamps are truncated to seconds
  so the same scan pasted from a text report is a duplicate. The API names no central object, so
  a previously known one is kept.

Items reference each other by **game id** (for example `kolonie_felsige_planeten`), which can
differ from their display names. `TechItem.game_id` stores the id. References with names in the
same response use those names; unresolved references start as placeholders and are merged or
renamed when catalogue data arrives. Matching names of the same kind take precedence over
different ids because the game uses aliases. If a research and building share a name, the second
item's slug includes its kind.

Placeholders with an internal name also match display names: names made from a game id
("systrans", "lurch systemtransporter klasse 2") and lower-case placeholders without type from
text pages (prototype research pages name their ship "prototypen: slayer"). They match
display names with a type in brackets ("Systrans (Systemtransporter Klasse 1)"); names are
compared as slugs, with and without the bracket part (`techtree/merge.py`):

- an item of the same kind with that display name absorbs the placeholder (all references move:
  requirements, owned marks, costs, revisions, orders, offers, sitter orders);
- otherwise the placeholder takes the display name another item knows, typically the prototype
  research of the research overview (ships are listed there under "Prototypen"); the kinds stay
  separate;
- only a unique match counts.

Migrations `techtree/0004_merge_provisional_duplicates` and `0005_merge_internal_ship_names`
applied this to existing data (user report 2026-12-21: ships listed twice in orders and offers;
0004 missed the placeholders without game id).

Ships offered anywhere in iudb (orders, offers, sitter orders, tech tree list, path planner) are
only those that match a prototype research ("Prototypen" in the research overview), by display
name; ship items with internal names stay hidden (`techtree/ships.py`). Without any known
prototype, every ship with a display name counts. Existing order and offer lines keep showing
their ship.

Forms group ships by the type in brackets of the display name (`ship_group` in
`techtree/ships.py`): Transporter Klasse 1, Transporter Klasse 2, Koloschiffe ("Kolonisten",
"Kolonieschiff"), Kriegsschiffe (Zerstörer, Korvette, Kreuzer, …), Sonden ("Sonde", Scout),
Sonstige. Orders and offers show a heading per group; the sitter order select uses option
groups.

Items last updated from API data carry `attributes.api_import`, and the detail page marks their
values as unofficial. A later text-page import clears that mark. API imports also show an
unconfirmed-data warning in the paste result. Import order does not affect the final matching;
research first can provide nicer intermediate names.

## When the game changes a format

1. Put a real copy of the new page into `tests/fixtures/` as a fixture (anonymized, see the
   README there).
2. Write a test that checks the expected values and adapt the parser until it passes. Keep old
   fixtures so old reports keep working.
3. Bump `version` in the parser.
4. After deploying the update, run `python manage.py reparse --outdated` to reprocess pastes
   whose main parser version changed. This does not detect changes to the separately attached
   planet-status parser; run `python manage.py reparse --all` after changing that parser.

`reparse` without options retries unrecognized, failed and partial pastes. It also supports
`--all`, `--parser KEY`, `--id ID`, `--limit N` and `--dry-run`.

New, unknown fields in a geo scan automatically go into `extra` and are shown on the planet page.
That way a format change is noticed without losing data.

## Adding a new parser

```python
# ingest/parsers/my_parser.py
from .base import ParsedRecord, Parser, ParseResult, register


@register
class MyParser(Parser):
    key = "my_parser"
    label = "Meine Seite"  # shown to users, so German
    version = 1

    def recognize(self, text):
        return 0.9 if "Eindeutige Überschrift" in text else 0.0

    def parse(self, text):
        return ParseResult(records=[ParsedRecord(kind="my_kind", label="…", data={...})])
```

Then add the module to `MODULES` in `ingest/parsers/__init__.py` and register a handler with
`@handles("my_kind")` in the domain app (example: `scans/handlers.py`). The handler returns an
`Outcome` and must be idempotent, because `reparse` calls it again. Add fixture-backed parser
tests and update this guide whenever parser code or parser-related ingestion behavior changes.


## Layout of 2026-12-21: glued cells, active planet without coordinates

Copies of the solar-system page from 2026-12-21 (`tests/fixtures/galaxy_system_joined_2026-12-21.txt`)
glue table cells together:

| Old (one cell per line) | New |
|---|---|
| `Planet` … `Aktionen` (one header per line) | `PlanetPlanetentypObjekttypNameAllianztagPlanetennamePunkteAktionen` |
| `Gesteinsplanet` / `Kolonie` | `GesteinsplanetKolonie` |
| `SpielerA` / `[AllyB]` / `(HC)` | unchanged, one line each (rank glued to the next cell) |
| `Eisblume` / `2` | `(HC)Eisblume2` |
| `Gesteinsplanet` / `—` / `Unbesetzt` / `—` / `—` / `—` | `Gesteinsplanet—Unbesetzt———` |
| `Weiter ›` | `Weiter›` |

`galaxy.py` (`_joined_row`) splits the first line at the known planet types (or the first dash),
treats the rest as object type, reads owner and tag from their own lines, a leading `(HP)`/`(HC)`
as rank, the trailing number (with `.` thousands separators) as points and the rest as planet
name. A planet name that ends in a digit or space cannot be told apart from the points: the record
gets the warning "Planetenname und Punkte nicht sicher getrennt". The old layout is still parsed as
before (all older fixtures give the same output).

The `AKTIVER PLANET` sidebar no longer shows `[g:s:p] Name` but the object type and the name:

```
AKTIVER PLANET
2 eigene Planeten
◈
Kolonie
Eisblume
```

`planet_status.py` stores them as `active_object_type` and `active_planet_name` (with
"Heimatwelt" as `homeworld_name`). Coordinates of the active planet come only from:

1. `[g:s:p] Name` under `AKTIVER PLANET`, or since 2026-12-29 `g-s-p Name (Typ)` there
   (`buildings_dash_planet_2026-12-29.txt`);
2. `PLANETENÜBERSICHT` → `Planet` → `[g:s:p] Name`;
3. a system table in the same text with exactly one planet of the active planet's name (preferring
   the same object type).

`AUSBAUSTATUS` and `EIGENE FLOTTENBEWEGUNGEN` list several planets in the same order whichever
planet is active (compare `planet_overview_2026-12-21.txt`, home world active, with
`planet_overview_colony_2026-12-21.txt`, colony active; the planet overview says "Heimatplanet"
on both) and never decide the active one (user, 2026-12-21; before, the first `AUSBAUSTATUS` entry was taken, which put a colony's
status on the home world). Without coordinates the handler (`economy/handlers.py`,
`_resolve_coords`) looks the name up among the member's planets with a stored status, so a colony
is recognised by name once one status of it was stored (also by hand, see below). The stored
planet name is the name from the sidebar if the text has no coordinates.

Not every phone copy glues cells: a phone copy of the same page from another account
(`galaxy_system_handy_2026-12-21.txt`, PC: `galaxy_system_pc_2026-12-21.txt`) keeps one cell per
line but has no `AKTIVER PLANET` block at all, puts the hourly rate on its own line and shows the
population as "38 / 1658 / 2120" with "Frei / Gesamt / Maximal" below. All three copies give the
same system table. Without any hint to the active planet, the handler projects the member's
latest status of each planet (at most 48 hours old) with its hourly rates and takes the one planet
whose amounts fit (each within 2 % or 25, one resource may differ). Otherwise the status is
skipped ("Aktiver Planet nicht erkannt").

Members who only use a phone have no earlier status to compare with. The economy page therefore
lists the member's own pastes of the last 7 days whose status was skipped ("Nicht zugeordnete
Planetenstände") and lets them pick the planet (known planets, profile home planet, or typed
coordinates; `economy/views.py`, `assign_status`). The status is then stored for that planet;
a reparse keeps a planet assigned this way unless the text itself names the coordinates. Later
phone copies within 48 hours are matched by their values.

`planet_status` v3 also reads "🔷 VV4A 0" in the bunker as VV4A; before it took "A" (names with a
digit), which created a resource "A". Migration `economy/0002_fix_vv4a_bunker` moves those bunker
values to VV4A and deletes the resource "A" if nothing refers to it.
