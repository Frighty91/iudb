# Bookmarklet "aktuelle Bestellung ausfüllen"

A bookmarklet that fills the fleet form of the game with an order from iudb. The member clicks it
on the game's fleet page while logged in to the game. It **never sends a fleet**: the member
checks the form and sends it in the game.

iudb never contacts the game and never handles game logins or session cookies. The order data
travels through the member's clipboard.

## Flow

1. Order page in iudb: "Ressourcen für Flotte kopieren" / "Schiffe für Flotte kopieren"
   (open orders, members who may submit). It copies a JSON object with the remaining amounts:

   ```json
   {"iudb": "fleet-order", "v": 1, "order": 42, "target": [3, 81, 2],
    "mission": "Transportieren", "resources": {"Stahl": 2500}}
   ```

   Ship orders use `"mission": "Übergeben"` and `"ships": {"Systrans": 2}`. Built by
   `logistics/fleet.py` (`fleet_payloads`).
2. Game, fleet page with the fleet selection open: click the bookmark. It reads the clipboard
   (`navigator.clipboard.readText`; if the browser refuses, a prompt asks to paste with Ctrl+V).
3. It fills the form step by step and waits about 0.45 s after each step, because the game loads
   the next select lists after each choice:
   1. **Resources:** transporters of the matching cargo class, one by one, until the capacity
      shown ("Frachtkapazität Klasse N … x / y") covers the amount. Same galaxy as the start
      planet: system transporters first, then hyperspace transporters; other galaxy: hyperspace
      transporters only. **Ships:** the ordered ship types, at most the available count.
   2. "Galaxie", "Sonnensystem", "Zielposition".
   3. "Mission": "Transportieren" or "Übergeben".
   4. Resource amounts ("Eisen · Max. …" fields).
4. A message lists what could not be filled; the member checks and sends.

Cargo classes in the script: class 1 Eisen, Stahl, VV4A, Chemie; class 2 Eis, Wasser, Energie.
Other resources are reported as "bitte selbst eintragen".

## How fields are found

The game's HTML is not documented, so the script finds fields by their visible German labels:

| Field | Found by |
|---|---|
| Ship rows | every input above the galaxy select of the form; its row is the largest block containing only that input; name = first text with letters, available = last plain number; "(Systemtransporter Klasse 1)" / "(Hyperraumtransporter Klasse 2)" in the name give transporter kind and cargo class |
| Start planet | text "Start: 3-97-5" |
| Selects | the first `select` after the labels "Galaxie", "Sonnensystem", "Zielposition", "Mission" whose options fit ("Galaxie 3", "System 81", "3-81-2 – …"). A text only counts as label if the following control fits, because the game's menu also contains words like "Galaxie" |
| Resource amounts | the first `input` after "Eisen ·", "Stahl ·", … |
| Capacity | the "x / y" next to "Frachtkapazität Klasse N" |

Values are set through the native `value` setter followed by `input` and `change` events, so
the game's front-end framework notices them. If the fleet selection is closed, the script clicks
the "Flottenauswahl" button to open it; it presses no other button.

## Code

- Script: `core/static/iudb/js/fleet-bookmarklet.js`. Use `/* */` comments inside the function:
  `logistics.fleet.bookmarklet_href()` drops lines starting with `//` and joins the rest into one
  `javascript:` link.
- Set-up page: `/bestellungen/lesezeichen/` (`fleet_bookmarklet`), linked from the order pages.
- Copy button: `initFleetCopy` in `core/static/iudb/js/app.js`.

When the game changes its fleet page, update the labels in the script and this table. Tested
against a mock of the page modelled on screenshots from 2026-12-21, including a menu entry
"Galaxie" above the form (first live test failed on that, fixed).
