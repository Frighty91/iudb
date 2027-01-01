# Bookmarklet "Planetenübersicht/Gebäude/Forschung/Wirtschaft senden"

A bookmarklet for the goal planner: one click in the open game tab sends the member's pages "Gebäude",
"Forschung", "Wirtschaft" and "Heimatwelt" (on other planets "Kolonie") to iudb, so the planner can sync with the current state. The single-page
bookmarklet "Aktuelle Seite senden" on the paste page stays as it is.

It only reads pages the member can open. It never builds, researches or sends anything in the game, and
iudb never contacts the game or handles game logins (decided by the project owner on 2026-12-26: no game
advantage).

## Flow

1. Zielplaner → Einstellungen → Start, or the paste page (+ Einfügen, next to "Aktuelle Seite senden"): drag
   "Planetenübersicht/Gebäude/Forschung/Wirtschaft senden" to the bookmarks bar once (shown when the site setting "Bookmarklet
   erlauben" is on and the user may submit).
2. In the game tab, click the bookmark. It opens the iudb window first (browsers open pop-ups only right
   after a click): `ingest.views.pages_bookmarklet`, template `ingest/pages_bookmarklet.html`.
3. The game is a React app, so switching pages does not reload the tab and the script keeps running.
   It clicks the menu entries by their visible text and waits for each page. In a narrow window (phone,
   small iPad window) the game folds the menu away: the script then opens it with the menu button
   (text "☰"/"Menü" or an aria-label with "Menü"/"Navigation"), or clicks the hidden entry, and opens
   the menu again before reading when the sidebar ("PLANETENSTATUS") is folded away:

   | Page | Menu entry (text contains) | Page ready when the text contains | Switch |
   |---|---|---|---|
   | Gebäude | "Planeten ausbauen" | "GEBÄUDEKOMPLEX" | "… einblenden/anzeigen" for hidden buildings (not when it reads "verbergen") |
   | Forschung | "Technologien entwickeln" | "FORSCHUNGSZENTRUM" | "Abgeschlossene Forschungen anzeigen", unless "✓ Abgeschlossen" is already listed or its checkbox is on |
   | Wirtschaft | "Produktion & Verbrauch" | "Wirtschaftsübersicht" or "Gesamtwirtschaft" | – |
   | Heimatwelt/Kolonie | starts with "Heimatwelt" (home planet) or "Kolonie" (other planets) | "AUSBAUSTATUS" or "PLANETENÜBERSICHT" | – |

4. It sends the texts to the iudb window with `postMessage` (repeated until the window answers
   "iudb-ack"). The window accepts messages only from its opener on `iceuniverse.de` or a subdomain and
   posts them as JSON (with the CSRF token) to the same address. Each text is filed like a paste
   (`ingest.services.submit`, source "Bookmarklet") and logged as `paste.submitted`. At most 5 texts.
5. If the browser blocks the popup (Firefox does this for bookmarklets), the script reads the pages anyway and
   then shows a box over the game page with "An iudb senden"; a click there opens the iudb window (a click
   counts as the member's own action, so the popup is allowed) and hands the texts over.
6. The bookmarklet reads the planet that is active in the game. Members with several planets click it once per
   planet (switch the planet in the game, then click again); the hints in iudb say so.
7. The window lists the result per page and pages that could not be read. Then reload the planner.

The script is `core/static/iudb/js/pages-bookmarklet.js`; `ingest/bookmarklet.py` turns it into the
javascript: link (lines starting with `//` are dropped, so use `/* */` comments inside the function).
