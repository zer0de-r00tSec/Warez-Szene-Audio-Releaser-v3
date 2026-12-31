import os
import sys
import argparse
from rich.markup import escape
from core.config_loader import BASE_DIR, LOCAL_CONFIG, load_config, resolve_path
from core.discogs_lookup import parse_release_id
from core.logger import setup_logger
from core.release_engine import process_music_release


def main():
    # 1. CLI-Argumente definieren
    parser = argparse.ArgumentParser(
        description="Warez Audio Releaser v3 - Creates Scene-compliant MP3/FLAC releases.",
        formatter_class=argparse.RawTextHelpFormatter
    )

    parser.add_argument(
        "-i", "--input",
        type=str,
        help="Pfad zum Quell-Ordner (z.B. ./input_music/Daft_Punk_Album)",
        required=False
    )

    parser.add_argument(
        "-b", "--batch",
        action="store_true",
        help="Batch-Modus: Verarbeitet alle Unterordner im Input-Verzeichnis als einzelne Releases"
    )

    parser.add_argument(
        "--delete",
        action="store_true",
        help="Autodelete: Löscht die Audio-Dateien der Quelle, nachdem die Kopien geprüft wurden"
    )

    parser.add_argument(
        "-s", "--source",
        type=str,
        help="Überschreibe die Source (z.B. CD, VINYL, WEB)",
        default=None
    )

    parser.add_argument("--label", type=str, help="Label von Hand angeben (geht vor Tags und MusicBrainz)")
    parser.add_argument("--catalog", type=str, help="Katalognummer von Hand angeben (nicht im Batch-Modus)")
    parser.add_argument("--discogs", type=str, metavar="LINK",
                        help="Discogs-Link oder Release-ID der genauen Ausgabe (nicht im Batch-Modus)")
    parser.add_argument("--genre", type=str, help="Genre von Hand angeben")

    parser.add_argument("-c", "--check", action="store_true",
                        help="Nur prüfen: Tags und Online-Suche anzeigen, ohne etwas anzulegen oder zu löschen")

    parser.add_argument(
        "-q", "--quiet",
        action="store_true",
        help="Deaktiviert die bunte Konsolenausgabe (nur log-Datei)"
    )

    args = parser.parse_args()
    if args.batch and (args.catalog or args.discogs):
        parser.error("--catalog und --discogs gelten nur für ein einzelnes Album, nicht für --batch")
    try:
        discogs_id = parse_release_id(args.discogs) if args.discogs else None
    except ValueError as e:
        parser.error(f"--discogs: {e}")
    overrides = {"label": args.label, "catalog": args.catalog, "genre": args.genre,
                 "discogs_id": discogs_id}

    # 2. Logger und Config initialisieren
    logger = setup_logger(silent_cli=args.quiet)

    logger.info("[bold magenta]==========================================[/bold magenta]")
    logger.info("[bold magenta]      WAREZ AUDIO RELEASER v3 (MUSIC)     [/bold magenta]")
    logger.info("[bold magenta]==========================================[/bold magenta]")

    config = load_config()
    if discogs_id and not (config.get('discogs') or {}).get('token'):
        logger.warning("--discogs braucht ein Discogs-Token in der Config und wird übersprungen.")
    local_config = os.path.join(BASE_DIR, 'config', LOCAL_CONFIG)
    if os.path.exists(local_config):
        logger.info(f"Eigene Config geladen: {local_config}")
    else:
        logger.warning(f"Keine eigene Config gefunden, es gelten die Beispielwerte. Erwartet: {local_config}")

    # 3. Input-Pfad bestimmen (CLI hat Vorrang vor Config)
    input_path = os.path.abspath(args.input) if args.input else resolve_path(
        config.get('general', {}).get('input_dir', './input_music'))

    if not args.input and not os.path.exists(input_path):
        os.makedirs(input_path)
        logger.info(f"Input-Ordner angelegt: {input_path}. Lege dort dein Album ab und starte erneut.")
        sys.exit(0)

    if not os.path.isdir(input_path):
        logger.error(f"[red]Abbruch: Input-Ordner existiert nicht -> {input_path}[/red]")
        sys.exit(1)

    # 4. Verarbeitung starten
    if args.batch:
        logger.info(f"Starte [bold yellow]BATCH-MODUS (Rekursiv)[/bold yellow] in: {input_path}")

        valid_exts = ('.mp3', '.flac')
        album_dirs = set()

        output_dir = resolve_path(config.get('general', {}).get('output_dir', './releases'))

        for root, dirs, files in os.walk(input_path):
            # Fertige Releases nicht noch einmal verarbeiten
            dirs[:] = [d for d in dirs if os.path.join(root, d) != output_dir]
            for file in files:
                if file.lower().endswith(valid_exts):
                    album_dirs.add(root)
                    break

        album_dirs = sorted(album_dirs)

        if not album_dirs:
            logger.warning(f"Keine Ordner mit MP3/FLAC-Dateien in '{input_path}' gefunden.")
            sys.exit(0)

        logger.info(f"[cyan]Gefunden: {len(album_dirs)} Alben/Ordner zur Verarbeitung.[/cyan]")

        success_count = 0
        incomplete, failed = [], []
        for directory in album_dirs:
            try:
                missing = process_music_release(directory, delete_source=args.delete, source_override=args.source,
                                                overrides=overrides, check_only=args.check)
                if missing:
                    incomplete.append((directory, missing))
                success_count += 1
            except Exception as e:
                logger.error(f"Fehler bei Batch-Release '{os.path.basename(directory)}': {e}")
                failed.append(directory)

        logger.info(f"[bold green]Batch abgeschlossen! ({success_count}/{len(album_dirs)} erfolgreich)[/bold green]")
        if incomplete:
            logger.warning(f"Ohne vollständige Angaben ({len(incomplete)}):")
            for directory, missing in incomplete:
                logger.warning(f"  {escape(os.path.relpath(directory, input_path))}: {', '.join(missing)} fehlt")
        if failed:
            logger.error(f"Fehlgeschlagen ({len(failed)}):")
            for directory in failed:
                logger.error(f"  {escape(os.path.relpath(directory, input_path))}")
        if success_count < len(album_dirs):
            sys.exit(1)

    else:
        logger.info("Starte Standard-Modus (Einzelnes Release).")
        try:
            process_music_release(input_path, delete_source=args.delete, source_override=args.source,
                                  overrides=overrides, check_only=args.check)
        except Exception as e:
            logger.error(f"Kritischer Fehler bei Release-Verarbeitung: {e}")
            sys.exit(1)


if __name__ == "__main__":
    # Umgeleitete Ausgabe ist unter Windows sonst cp1252 und scheitert an Sonderzeichen
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding='utf-8', errors='replace')
    main()
