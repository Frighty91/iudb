"""Data of a game round (see core/rounds.py): owned marks and the goal planners' ticks, fixed plans and results. The
tech tree itself stays; the goal planner settings are carried over into a new round."""

ROUND_MODELS = [
    "techtree.OwnedTech",
    "techtree.PlannerState",
    "techtree.PlannerResult",
]

# stored goal planner values kept for a new round: the settings, not ticks or the fixed plan
SETTINGS_KEYS = ("iudb-startplaner-v3", "iudb-startplaner2-v3", "iudb-startplaner3-v3")


def carry_over():
    """Before a new round: remember the goal planner settings; the returned function stores them again afterwards."""
    from .models import PlannerState

    kept = []
    for state in PlannerState.objects.all():
        data = {k: v for k, v in state.data.items() if k.startswith(SETTINGS_KEYS)}
        if data:
            kept.append((state.user_id, state.player_id, data))

    def restore():
        for user_id, player_id, data in kept:
            PlannerState.objects.create(user_id=user_id, player_id=player_id, data=data)

    return restore
