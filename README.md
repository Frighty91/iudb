# iudb – alliance database for IceUniverse

A database for one alliance in the browser game [IceUniverse](https://iceuniverse.de), inspired by
the old Icewars database "iwdb". Members copy game pages (Ctrl+A, Ctrl+C) and paste them into
iudb, which parses them and makes the data available to all members.

The user interface is in German, like the game. Code, comments and documentation are in English
(see [AGENTS.md](AGENTS.md) and [CONTRIBUTING.md](CONTRIBUTING.md)).

> **Status: early version.** The game is in alpha and its pages still change. That is why iudb
> stores every pasted text raw and can parse it again after a parser update.

## Features

- **Members:** access by invite link only; roles admin / member / guest (read-only); login
  lockout after failed attempts; audit log of all important actions. Members set their play
  style (Buddler, Fleeter, Forscher, Händler) in the profile. Overviews of the members'
  known planets and of their buildings (count on all planets, from the building JSON).
- **Geo scans:** paste geological survey reports. Table with filters (galaxy, system range,
  planet type, densities, gravity, life conditions, moon, special properties, age), sorting,
  compact cards on phones, a score from densities, life conditions, moon and special
  properties with a rating tier on the planet page and in the CSV export (configurable, see
  [docs/rating.md](docs/rating.md)), history per planet, CSV export, saved
  personal filters (one can be the default), a filter on the gravity range a member can
  colonize (set in the profile), and a highscore of who submitted how many geo
  scans and system views.
- **Tech tree:** paste research and building pages. They build up the tech tree with costs,
  requirements and unlocks, as a list and as a graph. The **path planner** shows the way to a
  goal in the right order, with the total research points and resources, and the research
  duration from the member's FP per hour. Changes after game updates are kept as history and
  listed per pasted text on a "Techtree-Änderungen" page. The **start planner** (own
  permission "Zielplaner nutzen") simulates a restart without buildings: one building at a
  time, research in parallel, until "Kolonie auf felsigen Planeten", as a timeline of when to
  queue which building and research.
- **Sitting:** members who cannot be online post sitter orders (building, ships, research or
  free text, with "earliest" and "due" times); others mark them done. Member managers set up
  standing orders. A history shows who did what for whom, and sitter points rank the helpers
  (order 3, help without an order 1). Modelled on the sitter area of the old Icewars database,
  but without game passwords or game logins: IceUniverse has no sitter access yet, so each member
  can leave a free-text "Sitter-Zugang" note as a placeholder. Hidden until an admin switches it
  on in the database settings.
- **Genetics planner:** combine the changeable and permanent genetics traits ("Staatsform &
  Genetik") before setting them in the game. It counts the genetics points from the member's
  owned research (Human Gnome Projekt, Genetik, Genetik V2), checks requirements and exclusions,
  and keeps the selection in the URL for sharing. No database tables; values in
  `genetics/data.py`.
- **Universe:** paste galaxy maps, solar systems, rankings and the diplomacy page. Overview of
  all galaxies coloured by the age of the last system view or, as a political map, by
  diplomacy status, statistics per galaxy and alliance (coverage, colonies, shares), system
  pages with owners, a player list (alliance, points, planets, last seen; sortable by home planet or listed planet by planet) and an alliance list
  with diplomacy colours (own, Bündnis, NAP, Krieg). Ownership changes are recorded. Members can **reserve free
  planets** ("bitte nicht besiedeln"); a reservation ends when it expires, is released or the
  planet shows up colonised. The geo scan list shows owners and filters on free planets.
- **Orders:** members order resources or ships (from the tech tree) to one of their planets,
  with purpose and priority. Others record what they sent as partial deliveries; an order is
  done when everything has arrived, or when the requester closes it early or cancels it. Open
  orders can be edited (target, priority, quantities; not below what was already delivered).
  A bookmarklet fills the game's fleet form with an order (never sends it), see
  [docs/fleet-bookmarklet.md](docs/fleet-bookmarklet.md).
- Goal planner: bookmarklet "Planetenübersicht/Gebäude/Forschung senden" sends the pages Gebäude, Forschung and Heimatwelt from
  the open game tab in one click, see [docs/pages-bookmarklet.md](docs/pages-bookmarklet.md).
- **Economy:** every pasted game page updates the stock and production per hour of the planet
  that was active while copying (sidebar "Planetenstatus"): overview per member and colony
  with totals and nearly full storage marked. Pasted transport reports give transfer
  statistics (who sent what to whom) and are booked automatically on a matching open order.
  The pasted alliance treasury page (Allianzkasse) adds deposits, alliance tax and payouts to
  the transfer ranking, with a weight admins set.
  With "Schiffsübergabe berücksichtigen" the ranking also counts handed-over ships with their
  building costs per resource; admins pick the ships and costs under Administration →
  Rankingauswertung.
  Guests see this only if the site settings allow it.
- **Monitoring (optional):** Prometheus metrics at `/metrics` behind a token, and logfmt lines
  for logins, failed logins and other audit events (see [docs/operations.md](docs/operations.md)).
- **Phone friendly:** collapsible menu, sideways scrolling tables, foldable filters, pinch zoom
  on the tech tree map and pasting from the clipboard (see [docs/mobile.md](docs/mobile.md)).
- **Database of your choice:** SQLite (default), PostgreSQL or MariaDB/MySQL.

## Quick start with Docker

```bash
cp .env.example .env        # set IUDB_SECRET_KEY and your domain
docker compose up -d --build
docker compose exec web python manage.py createsuperuser
```

Then log in at http://127.0.0.1:8000 and create links for the other members under
*Einladungen*. For use on the internet, put a reverse proxy with HTTPS in front (example in
[docs/Caddyfile.example](docs/Caddyfile.example)).

Details: [docs/installation.md](docs/installation.md) (with and without Docker, all three
databases) and [docs/operations.md](docs/operations.md) (backup, retention, updates, switching databases).

## Development

```bash
python -m venv .venv
.venv/bin/pip install -e ".[dev]"        # Windows: .venv\Scripts\pip ...
export IUDB_DEBUG=1                      # Windows PowerShell: $env:IUDB_DEBUG = "1"
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
pytest
ruff check . && ruff format --check .
```

How parsers work and how to adapt them to game changes: [docs/parser.md](docs/parser.md).
Before contributing, read [CONTRIBUTING.md](CONTRIBUTING.md).

## Principles

- **Data from members:** pasted text, uploaded files, or what the game itself offers, such as
  official share links. No scraping, bots or automated game actions.
- **No game passwords** are stored.
- No handwritten SQL, so all three databases work. CI runs the tests against SQLite,
  PostgreSQL and MariaDB.
- No code from the old iwdb was reused, only the ideas.

## License

[MIT](LICENSE). Bundled libraries under `core/static/iudb/vendor/` are under their own licenses:
htmx (0BSD) and Pico CSS (MIT).
