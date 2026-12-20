from collections import defaultdict

from django.shortcuts import render
from django.utils import timezone

from accounts.permissions import economy_required

from .models import PlanetStatus

# Storage is shown as nearly full from this share on.
NEARLY_FULL = 0.9


def _seen_age_style(seen_at) -> str:
    if not seen_at:
        return ""
    days = (timezone.now() - seen_at).total_seconds() / 86400
    if days <= 2:
        return "color: #22c55e;"
    if days <= 4:
        return "color: #eab308;"
    return "color: #ef4444;"


def _cell(values: dict | None) -> dict | None:
    if not values:
        return None
    amount, storage = values.get("amount"), values.get("storage")
    full = bool(amount is not None and storage and not values.get("unlimited") and amount >= storage * NEARLY_FULL)
    return {**values, "full": full}


def _columns(statuses) -> list[tuple[str, str]]:
    seen: dict[str, tuple[int, str]] = {}
    for status in statuses:
        for key, values in status.resources.items():
            seen.setdefault(key, (values.get("order", 100), values.get("name", key)))
    return [(key, name) for key, (_, name) in sorted(seen.items(), key=lambda item: (item[1][0], item[1][1]))]


def _sum(statuses, columns):
    totals = []
    for key, _ in columns:
        amounts = [s.resources.get(key, {}).get("amount") for s in statuses]
        rates = [s.resources.get(key, {}).get("per_hour") for s in statuses]
        totals.append(
            {
                "amount": sum(a for a in amounts if a is not None),
                "per_hour": sum(r for r in rates if r is not None),
            }
        )
    return totals


@economy_required
def overview(request):
    statuses = list(
        PlanetStatus.objects.filter(is_latest=True)
        .select_related("user")
        .order_by("user__username", "galaxy", "system", "position")
    )
    columns = _columns(statuses)
    column_keys = {key for key, _ in columns}

    by_user = defaultdict(list)
    for status in statuses:
        by_user[status.user].append(status)

    user_fp: dict[int, float | None] = {}
    for user, planets in by_user.items():
        # FP/h is the player's global rate: the newest planet snapshot counts, not a sum
        rated = [status for status in planets if status.fp_per_hour is not None]
        user_fp[user.pk] = max(rated, key=lambda status: status.seen_at).fp_per_hour if rated else None

    sort = request.GET.get("sort") or "member"
    if sort not in {"member", "seen", "fp"} and sort not in column_keys:
        sort = "member"
    default_dir = "asc" if sort == "member" else "desc"
    direction = request.GET.get("dir") if request.GET.get("dir") in {"asc", "desc"} else default_dir
    reverse = direction == "desc"

    members = []
    if sort == "member":
        ordered_users = sorted(by_user.keys(), key=lambda u: u.username.lower(), reverse=reverse)
        for user in ordered_users:
            planets = by_user[user]
            rows = [
                {
                    "status": status,
                    "age_style": _seen_age_style(status.seen_at),
                    "cells": [_cell(status.resources.get(key)) for key, _ in columns],
                    "show_user": idx == 0,
                    "show_fp": idx == 0,
                    "fp_per_hour": user_fp[user.pk],
                }
                for idx, status in enumerate(planets)
            ]
            members.append({"user": user, "rows": rows, "totals": _sum(planets, columns)})
    else:
        if sort == "seen":
            ordered_statuses = sorted(statuses, key=lambda s: s.seen_at.timestamp(), reverse=reverse)
        elif sort == "fp":
            ordered_statuses = sorted(
                statuses,
                key=lambda s: (user_fp[s.user.pk] is not None, user_fp[s.user.pk] or 0.0),
                reverse=reverse,
            )
        else:
            ordered_statuses = sorted(
                statuses,
                key=lambda s: (
                    s.resources.get(sort, {}).get("per_hour") is not None,
                    s.resources.get(sort, {}).get("per_hour") or 0.0,
                    s.resources.get(sort, {}).get("amount") or 0,
                ),
                reverse=reverse,
            )
        for status in ordered_statuses:
            row = {
                "status": status,
                "age_style": _seen_age_style(status.seen_at),
                "cells": [_cell(status.resources.get(key)) for key, _ in columns],
                "show_user": True,
                "show_fp": True,
                "fp_per_hour": user_fp[status.user.pk],
            }
            members.append({"user": status.user, "rows": [row], "totals": []})

    total = _sum(statuses, columns)
    for item in total:
        item["per_day"] = item["per_hour"] * 24
    context = {
        "columns": columns,
        "members": members,
        "total": total,
        "fp_total": sum(fp or 0 for fp in user_fp.values()),
        "planet_count": len(statuses),
        "sort": sort,
        "direction": direction,
    }
    return render(request, "economy/overview.html", context)
