import hashlib
import zlib
from datetime import timedelta

from django.conf import settings
from django.db import models

def normalize_text(text: str) -> str:
    """Normalize line endings. Otherwise the raw text is left unchanged."""
    return text.replace("\r\n", "\n").replace("\r", "\n").strip("\n")

def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

# Texts of at least this size (UTF-8 bytes) are stored zlib-compressed. That hits the API JSON
# exports (80-330 KB, about 10x smaller compressed) and keeps ordinary page copies readable.
COMPRESS_MIN_BYTES = 8 * 1024

def compress_text(text: str) -> bytes:
    return zlib.compress(text.encode("utf-8"), 9)

def decompress_text(data) -> str:
    # PostgreSQL returns memoryview for binary fields.
    return zlib.decompress(bytes(data)).decode("utf-8")

class Paste(models.Model):
    """A pasted text. Always stored raw so it can be re-parsed after parser changes
    (the game is in alpha).

    Read and write the text through ``raw_text``. Large texts are kept compressed in
    ``text_zlib`` (see ``COMPRESS_MIN_BYTES``), small ones as plain text in ``text_plain``;
    ``save()`` decides. The text itself is never shortened or dropped.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "wartet"
        OK = "ok", "erkannt"
        PARTIAL = "partial", "teilweise erkannt"
        UNRECOGNIZED = "unrecognized", "nicht erkannt"
        ERROR = "error", "Fehler"

    text_plain = models.TextField("Text", blank=True, db_column="raw_text")
    text_zlib = models.BinaryField("Text (komprimiert)", null=True, blank=True, editable=False)
    sha256 = models.CharField(max_length=64, db_index=True, editable=False)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="pastes"
    )
    submitted_at = models.DateTimeField(auto_now_add=True, db_index=True)

    parser_key = models.CharField("Parser", max_length=50, blank=True, db_index=True)
    parser_version = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.PENDING, db_index=True)
    message = models.CharField(max_length=500, blank=True)
    record_count = models.PositiveIntegerField("Datensätze", default=0)
    result = models.JSONField(default=list, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "eingefügter Text"
        verbose_name_plural = "eingefügte Texte"
        ordering = ["-submitted_at"]

    def __str__(self):
        return f"#{self.pk} {self.parser_key or '?'} ({self.get_status_display()})"

    def save(self, *args, **kwargs):
        if self.text_zlib is None:  # new or replaced text; a compressed one stays as it is
            text = normalize_text(self.text_plain)
            self.sha256 = text_hash(text)
            if len(text.encode("utf-8")) >= COMPRESS_MIN_BYTES:
                self.text_plain, self.text_zlib, self._text_cache = "", compress_text(text), text
            else:
                self.text_plain = text
        super().save(*args, **kwargs)

    @property
    def raw_text(self) -> str:
        if self.text_zlib is None:
            return self.text_plain
        if getattr(self, "_text_cache", None) is None:
            self._text_cache = decompress_text(self.text_zlib)
        return self._text_cache

    @raw_text.setter
    def raw_text(self, value: str):
        self.text_plain, self.text_zlib, self._text_cache = value, None, None

    @property
    def is_compressed(self) -> bool:
        return self.text_zlib is not None

    @property
    def preview(self):
        first = next((line.strip() for line in self.raw_text.splitlines() if line.strip()), "")
        return first[:120]

    def _has_recent_planet_status(self) -> bool:
        if self.submitted_by_id is None:
            return False
        from economy.models import PlanetStatus

        qs = PlanetStatus.objects.filter(user_id=self.submitted_by_id, is_latest=True)
        planet_name = ""
        lines = [line.strip() for line in self.raw_text.splitlines() if line.strip()]
        if "Heimatwelt" in lines:
            idx = lines.index("Heimatwelt")
            if idx + 1 < len(lines):
                planet_name = lines[idx + 1][:100]
        if planet_name and qs.filter(planet_name__iexact=planet_name).exists():
            qs = qs.filter(planet_name__iexact=planet_name)
        latest = qs.order_by("-seen_at").first()
        if latest is None:
            return False
        return (self.submitted_at - latest.seen_at) <= timedelta(days=4)

    @property
    def error_details(self) -> list[str]:
        details = []
        if self.status == self.Status.ERROR:
            details.append(self.message or "Fehler beim Parsen")
        for entry in self.result or []:
            if not isinstance(entry, dict) or entry.get("status") != "error":
                continue
            entry_texts = [entry.get("message") or ""] + list(entry.get("warnings") or [])
            combined = " ".join(t for t in entry_texts if t).strip()
            label = entry.get("label") or ""
            detail = f"{label}: {combined}".strip(": ") if combined else label
            if detail and detail not in details:
                details.append(detail)
        return details

    @property
    def warning_details(self) -> list[str]:
        other_markers = ("älter als 4 Tage", "bisher kein Wirtschaftsstand")
        suppress_planet_missing = self._has_recent_planet_status()
        details = []

        def is_relevant_warning(text: str) -> bool:
            if any(m in text for m in other_markers):
                return True
            if "Planet nicht erkannt" in text and not suppress_planet_missing:
                return True
            return False

        if is_relevant_warning(self.message or "") and self.message:
            details.append(self.message)
        for entry in self.result or []:
            if not isinstance(entry, dict):
                continue
            entry_texts = [entry.get("message") or ""] + list(entry.get("warnings") or [])
            combined = " ".join(t for t in entry_texts if t).strip()
            if is_relevant_warning(combined):
                label = entry.get("label") or ""
                detail = f"{label}: {combined}".strip(": ") if combined else label
                if detail and detail not in details:
                    details.append(detail)
        return details

    @property
    def has_error(self) -> bool:
        return bool(self.error_details)

    @property
    def error_tooltip(self) -> str:
        return " | ".join(self.error_details)

    @property
    def has_warning(self) -> bool:
        return bool(self.warning_details)

    @property
    def warning_tooltip(self) -> str:
        return " | ".join(self.warning_details)
