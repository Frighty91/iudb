"""Data of a game round (see core/rounds.py): Orders, deliveries, transfers, the alliance treasury and offers (ship
ranking settings stay)."""

ROUND_MODELS = [
    "logistics.Order",
    "logistics.OrderLine",
    "logistics.Delivery",
    "logistics.Transfer",
    "logistics.TransferItem",
    "logistics.TransferShip",
    "logistics.TreasuryEntry",
    "logistics.Offer",
    "logistics.OfferLine",
    "logistics.OfferClaim",
]
