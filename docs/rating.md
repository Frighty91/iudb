# Geo scan rating

Every geo scan gets a score (Punkte) and a tier (Bewertung) derived from it. Both are shown on
the planet page and in the CSV export. The scan list no longer shows them: what makes a planet
good depends on what it is used for, so members filter and sort by the values themselves.

## Score (Punkte)

Modelled on the rating of the old iwdb:

```
Punkte = Eisendichte + Chemiedichte + Eisdichte / 2 + Lebensbedingungen / 4
       + points for a moon
       + points for each configured special property found in "Besonderheiten"
```

- Missing values count as 0. A scan without any density or life conditions has no score.
- Moon and special points are set under **Einstellungen**. Defaults: moon 25, `Gold = 30`,
  `Natürliche Quelle = 5`, `Wenig Rohstoffe = -25`. One special per line as `Name = Punkte`;
  the name is searched in the special properties text, ignoring case for ASCII letters (on
  SQLite, umlauts must match in case, so write the name as the game does).
- The weights of the densities and life conditions are fixed in `scans/rating.py` (`WEIGHTS`).
- The iwdb divided the sum by cost and duration modifiers of the planet. IceUniverse reports
  have no such values, so there is no divisor.
- The planet page shows how the score is made up.

## Tier (Bewertung)

| Tier | Rule |
|---|---|
| Eisquelle | planet type starts with "Eis" and the life conditions are empty or 0, whatever the score |
| sehr gut | score ≥ "Bewertung „sehr gut“ ab Punkten" (default 250) |
| mittel | score ≥ "Bewertung „mittel“ ab Punkten" (default 150) |
| schwach | below that |
| – | no scan, or a scan without measurements |

The "Bewertung" filter uses the same rules ("mittel+" includes "sehr gut"). Life conditions
still have their own column and filter ("Lebensbed. ab %").

## Choosing the thresholds

`rating_stats` shows how the scores of the stored scans are distributed (minimum, median,
percentiles, a histogram) and how many scans each tier gets with the current thresholds:

```bash
python manage.py rating_stats                 # latest scan per planet
python manage.py rating_stats --galaxy 3      # one galaxy only
python manage.py rating_stats --all-scans     # every scan, including older ones
python manage.py rating_stats --step 50       # wider histogram steps
```

With Docker, prefix it with `docker compose exec web`. Ice sources are counted separately and
are not part of the distribution.

## Implementation note

The score is computed twice: in Python for display (`score_parts`) and as a database
expression for sorting and filtering (`score_expression`). Both must stay in step; a test
checks that they agree.
