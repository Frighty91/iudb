"""Data of a game round (see core/rounds.py): Universe: alliances, players, scores, galaxies, solar systems, owners,
planet history and reservations."""

ROUND_MODELS = [
    "universe.Alliance",
    "universe.Player",
    "universe.PlayerScore",
    "universe.Galaxy",
    "universe.SolarSystem",
    "universe.Occupation",
    "universe.PlanetEvent",
    "universe.Reservation",
]
