import re

from django import template
from django.utils import timezone
from django.utils.html import escape, format_html
from django.utils.safestring import mark_safe

from core.models import SiteSettings

register = template.Library()


@register.filter
def age_class(dt):
    """CSS class by report age: fresh / medium / old (as in the old iwdb)."""
    if not dt:
        return "age-unknown"
    settings_obj = SiteSettings.load()
    days = (timezone.now() - dt).total_seconds() / 86400
    if days <= settings_obj.scan_fresh_days:
        return "age-fresh"
    if days >= settings_obj.scan_old_days:
        return "age-old"
    return "age-medium"


NO_SPECIALS = re.compile(r"keine\s+weiteren\s+besonderen\s+eigenschaften?\.?", re.IGNORECASE)


@register.filter
def short_specials(text):
    """Shorten "Keine weiteren besonderen Eigenschaften." to "keine Eigenschaften" for display."""
    return NO_SPECIALS.sub("keine Eigenschaften", text or "")


@register.filter
def specials_tips(text):
    """Properties as separate items with what they do (shown on hover after a moment, tap on phones)."""
    from scans.specials import NO_SPECIALS_RE, display_special, special_info

    if not text:
        return ""
    if NO_SPECIALS_RE.fullmatch(text.strip()):
        return "keine Eigenschaften"
    items = []
    for part in (display_special(p) for p in text.split(",")):
        if not part:
            continue
        info = special_info(part)
        hint = '<span class="hint" tabindex="0" data-hint="{}">{}</span>'
        items.append(format_html(hint, info, part) if info else escape(part))
    return mark_safe(", ".join(str(i) for i in items))


@register.filter
def nebula_tip(solar):
    """What the nebula of a solar system does, or ""."""
    from scans.specials import nebula_info

    if not solar:
        return ""
    return nebula_info(solar.center, solar.feature)[1]


@register.filter
def de_number(value, decimals=0):
    """Number in German format: 1.234.567 or 0,89."""
    if value is None or value == "":
        return "–"
    try:
        decimals = int(decimals)
        text = f"{float(value):,.{decimals}f}"
    except (TypeError, ValueError):
        return value
    return text.replace(",", "\u2009").replace(".", ",").replace("\u2009", ".")


@register.filter
def hours_text(hours):
    """Duration in hours as German text: "3 Tage 4 Std.", "5 Std. 20 Min.", "45 Min."."""
    if hours is None:
        return "–"
    minutes = max(round(float(hours) * 60), 1)
    days, rest = divmod(minutes, 24 * 60)
    hrs, mins = divmod(rest, 60)
    if days:
        return f"{days} {'Tag' if days == 1 else 'Tage'}" + (f" {hrs} Std." if hrs else "")
    if hrs:
        return f"{hrs} Std." + (f" {mins} Min." if mins else "")
    return f"{mins} Min."


@register.simple_tag(takes_context=True)
def query_with(context, **kwargs):
    """Keep the current GET parameters and replace some of them (for sort links)."""
    params = context["request"].GET.copy()
    for key, value in kwargs.items():
        if value is None or value == "":
            params.pop(key, None)
        else:
            params[key] = value
    return params.urlencode()


KIND_ICONS = {"research": "🔬", "building": "🏗️", "ship": "🚀", "defense": "🛡️", "other": "◆"}


@register.filter
def kind_icon(kind):
    """Symbol for a tech item kind."""
    return KIND_ICONS.get(kind, "◆")


@register.inclusion_tag("core/_round_note.html")
def round_note(what="Diese Einstellungen"):
    """Note that values belong to the active game round (user, 2026-12-27)."""
    from core.models import Round

    return {"round": Round.active(), "what": what}
