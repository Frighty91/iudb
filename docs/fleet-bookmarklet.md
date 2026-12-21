# Bookmarklet "aktuelle Bestellung ausfüllen"

A bookmarklet that fills the fleet form of the game with an order from iudb. The member clicks it
on the game's fleet page while logged in to the game. It **never sends a fleet**: the member
checks the form and sends it in the game.

iudb never contacts the game and never handles game logins or session cookies. The order data
travels through the member's clipboard.

## Flow

1. Order page in iudb, section "Lieferung" (open orders, members who may submit), three steps:
   1. The supplier enters what he can send (not every order can be sent in full) and clicks
      "Mengen festlegen und kopieren". The fields become read-only ("Mengen ändern" unlocks them)
      and the fixed amounts are copied at once (user, 2026-12-21: one click less).
   2. "Ressourcen erneut kopieren" / "Schiffe für Flotte kopieren" copy again; with resources and
      ships in one delivery the resources are copied first, the ships button is for the second
      flight. The clipboard holds a JSON object:

      ```json
      {"iudb": "fleet-order", "v": 1, "order": 42, "target": [3, 81, 2],
       "mission": "Transportieren", "resources": {"Stahl": 2500}}
      ```

      Ship deliveries use `"mission": "Übergeben"` and `"ships": {"Systrans": 2}`.
   3. After sending in the game: "Lieferung eintragen" (enabled once the amounts are fixed)
      records the same amounts.

   Order number and target come from `logistics.fleet.fleet_order`; the amounts from the form
   fields (`data-fleet-name`, `data-fleet-kind`, set in `DeliveryForm`). `initDeliverySteps` in
   `app.js` handles the steps; fixed amounts survive a reload (sessionStorage) and are cleared on
   submit. Without JavaScript the form works as a plain delivery form.

   If the target system lies outside the member's Sichtweite (profile, see Mitglieder;
   `effective_visibility_range`, e.g. "3:84 bis 3:110, 4:1 bis 4:12"), the section starts with a
   warning (`logistics.fleet.in_visibility`).
2. Game, fleet page (scroll to the start planet): click the bookmark. If the selection is still
   closed, the bookmark clicks "Flotte zusammenstellen" itself. It reads the clipboard
   (`navigator.clipboard.readText`; if the browser refuses, a prompt asks to paste with Ctrl+V).
3. It first selects the target galaxy and checks that the target system is in the list
   "Sonnensystem" (the game lists only systems in range). If not, it stops at once with a message
   and fills nothing. Then it fills the form step by step and waits about 0.45 s after each step,
   because the game loads the next select lists after each choice:
   1. **Resources:** transporters of the matching cargo class, one by one, until the capacity
      shown ("Frachtkapazität Klasse N … x / y") covers the amount. Same galaxy as the start
      planet: system transporters first, then hyperspace transporters; other galaxy: hyperspace
      transporters only. **Ships:** the ordered ship types, at most the available count.
   2. "Galaxie", "Sonnensystem", "Zielposition".
   3. "Mission": "Transportieren", or "Flotte übergeben" for ships (game options:
      Stationieren, Transportieren, Flotte übergeben, Geosondierung).
   4. Resource amounts ("Eisen · Max. …" fields).
   5. Fuel also takes cargo space and is only known once the target is set: while the capacity
      shows more used than total ("x / y" with x > y), one more transporter is added.
4. A message lists what could not be filled; the member checks and sends.

Cargo classes in the script: class 1 Eisen, Stahl, VV4A, Chemie; class 2 Eis, Wasser, Energie.
Other resources are reported as "bitte selbst eintragen".

## How fields are found

The game is a React app. The fleet page (seen 2026-12-21) has one `section.iu-fleet-location`
per planet; the script works only inside the block whose button
`.iu-fleet-selection-button[aria-expanded="true"]` ("Flottenauswahl schließen") is open. If the
selection is closed, it clicks "Flotte zusammenstellen": the only one, or the only one visible on
screen; otherwise it asks the member to click it at the start planet. The game's menu
(`nav.game-sidebar`) is never searched.

| Field | Game structure used first |
|---|---|
| Ship rows | `.iu-fleet-selection-type` → `label` → `span` (name), `input[type=number]` (`max` = available), `small` (available) |
| Start planet | `.iu-fleet-selection-body > strong` ("Start: 3-97-5") |
| Galaxy, system, position | the three `select`s in `.iu-fleet-target-select` |

Mission, capacity and resource amounts are found by their labels, first inside the planet block,
then in the whole `.iu-fleet` area (the flight order part may sit outside the block). A control
inside its label (`<label>Eisen · Max. 0 <input></label>`) is taken before the next control
after it; otherwise "Eisen" would get the "Stahl" field (live test 2026-12-21).

If the classes above are missing, the script falls back to the visible German labels:

| Field | Found by |
|---|---|
| Ship rows | every input above the galaxy select of the form; its row is the largest block containing only that input; name = first text with letters, available = last plain number; "(Systemtransporter Klasse 1)" / "(Hyperraumtransporter Klasse 2)" in the name give transporter kind and cargo class |
| Start planet | text "Start: 3-97-5" |
| Selects | the first `select` after the labels "Galaxie", "Sonnensystem", "Zielposition", "Mission" whose options fit ("Galaxie 3", "System 81", "3-81-2 – …"). A text only counts as label if the following control fits, because the game's menu also contains words like "Galaxie" |
| Resource amounts | the first `input` after "Eisen ·", "Stahl ·", … |
| Capacity | the element whose own text is just "x / y" near "Frachtkapazität Klasse N": used (cargo and fuel) / total. The game puts "Klasse 1" and "12.000 / 25.000" into separate elements without a space, so the combined text would read "Klasse 112.000 / 25.000" |

Values are set through the native `value` setter followed by `input` and `change` events, so
the game's front-end framework notices them. Apart from "Flotte zusammenstellen" (to open the
selection) the script presses no button.

## Code

- Script: `core/static/iudb/js/fleet-bookmarklet.js`. Use `/* */` comments inside the function:
  `logistics.fleet.bookmarklet_href()` drops lines starting with `//` and joins the rest into one
  `javascript:` link.
- Set-up page: `/bestellungen/lesezeichen/` (`fleet_bookmarklet`), linked from the order pages.
- Delivery steps and copy buttons: `initDeliverySteps` in `core/static/iudb/js/app.js`.

When the game changes its fleet page, update the labels in the script and this table. Tested
against a mock of the page modelled on screenshots from 2026-12-21, including a menu entry
"Galaxie" above the form (first live test failed on that, fixed), and later rebuilt after the page's real structure.
