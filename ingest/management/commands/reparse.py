import time

from django.core.management.base import BaseCommand, CommandError

from core.models import Round
from ingest.models import Paste
from ingest.parsers.base import all_parsers, get_parser
from ingest.services import process


class Command(BaseCommand):
    help = (
        "Gespeicherte Texte neu auswerten, z. B. nach einer Parser-Änderung. "
        "Ohne Optionen: alle nicht erkannten und fehlerhaften Texte."
    )

    def add_arguments(self, parser):
        parser.add_argument("--all", action="store_true", help="Alle Texte neu auswerten")
        parser.add_argument("--parser", help="Nur Texte, die dieser Parser zuletzt erkannt hat")
        parser.add_argument("--outdated", action="store_true", help="Nur Texte mit älterer Parser-Version")
        parser.add_argument("--id", type=int, action="append", dest="ids", help="Bestimmte Text-ID(s)")
        parser.add_argument("--limit", type=int, default=0, help="Maximale Anzahl an Texten pro Durchlauf")
        parser.add_argument(
            "--sleep",
            type=float,
            default=0.0,
            help="Pause in Sekunden zwischen zwei Texten (schont CPU/DB, z. B. 0.05)",
        )
        parser.add_argument("--dry-run", action="store_true", help="Nur zählen, nichts ändern")
        parser.add_argument(
            "--alle-runden",
            action="store_true",
            help="Auch Texte früherer Runden (sonst nur die aktive Runde; alte Texte würden sonst in die aktive Runde "
            "geschrieben)",
        )

    def handle(self, *args, **options):
        pastes = Paste.objects.order_by("pk")
        if not options["alle_runden"]:
            pastes = pastes.filter(round=Round.active().number)
        if options["ids"]:
            pastes = pastes.filter(pk__in=options["ids"])
        elif options["parser"]:
            if get_parser(options["parser"]) is None:
                keys = ", ".join(p.key for p in all_parsers())
                raise CommandError(f"Unbekannter Parser. Vorhanden: {keys}")
            pastes = pastes.filter(parser_key=options["parser"])
        elif options["outdated"]:
            ids = [
                paste.pk
                for paste in pastes.only("pk", "parser_key", "parser_version")
                if paste.parser_key
                and get_parser(paste.parser_key)
                and get_parser(paste.parser_key).version != paste.parser_version
            ]
            pastes = pastes.filter(pk__in=ids)
        elif not options["all"]:
            pastes = pastes.filter(status__in=[Paste.Status.UNRECOGNIZED, Paste.Status.ERROR, Paste.Status.PARTIAL])

        if options["limit"] > 0:
            pastes = pastes[: options["limit"]]

        total = pastes.count()
        if options["dry_run"]:
            self.stdout.write(f"{total} Texte würden neu ausgewertet.")
            return

        sleep_sec = max(0.0, options["sleep"])
        stats: dict[str, int] = {}
        for index, paste in enumerate(pastes.iterator(chunk_size=100), start=1):
            process(paste)
            stats[paste.status] = stats.get(paste.status, 0) + 1
            if index % 100 == 0:
                self.stdout.write(f"Fortschritt: {index}/{total} ...")
            if sleep_sec > 0:
                time.sleep(sleep_sec)

        summary = ", ".join(f"{k}: {v}" for k, v in sorted(stats.items())) or "nichts zu tun"
        self.stdout.write(self.style.SUCCESS(f"{total} Texte neu ausgewertet ({summary})."))
