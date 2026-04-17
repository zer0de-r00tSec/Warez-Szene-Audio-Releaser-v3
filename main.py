import os
import sys
import argparse
from core.config_loader import load_config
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
        help="Autodelete: Löscht den Quellordner nach erfolgreichem Release!"
    )

    parser.add_argument(
        "-s", "--source",
        type=str,
        help="Überschreibe die Source (z.B. CD, VINYL, WEB)",
        default=None
    )

    parser.add_argument(
        "-q", "--quiet",
        action="store_true",
        help="Deaktiviert die bunte Konsolenausgabe (nur log-Datei)"
    )

    args = parser.parse_args()

    # 2. Logger und Config initialisieren
    logger = setup_logger(silent_cli=args.quiet)

    logger.info("[bold magenta]==========================================[/bold magenta]")
    logger.info("[bold magenta]      WAREZ AUDIO RELEASER v3 (MUSIC)     [/bold magenta]")
    logger.info("[bold magenta]==========================================[/bold magenta]")

    config = load_config()

    # 3. Input-Pfad bestimmen (CLI hat Vorrang vor Config)
    input_path = args.input if args.input else config.get('general', {}).get('input_dir', './input_music')
    input_path = os.path.abspath(input_path)

    if not os.path.exists(input_path):
        logger.error(f"[red]Abbruch: Input-Pfad existiert nicht -> {input_path}[/red]")
        sys.exit(1)

    # 4. Verarbeitung starten
    if args.batch:
        logger.info(f"Starte [bold yellow]BATCH-MODUS (Rekursiv)[/bold yellow] in: {input_path}")

        valid_exts = ('.mp3', '.flac')
        album_dirs = set()

        for root, dirs, files in os.walk(input_path):
            for file in files:
                if file.lower().endswith(valid_exts):
                    album_dirs.add(root)
                    break

        album_dirs = list(album_dirs)

        if not album_dirs:
            logger.warning(f"Keine Ordner mit MP3/FLAC-Dateien in '{input_path}' gefunden.")
            sys.exit(0)

        logger.info(f"[cyan]Gefunden: {len(album_dirs)} Alben/Ordner zur Verarbeitung.[/cyan]")

        success_count = 0
        for directory in album_dirs:
            try:
                process_music_release(directory, delete_source=args.delete, source_override=args.source)
                success_count += 1
            except Exception as e:
                logger.error(f"Fehler bei Batch-Release '{os.path.basename(directory)}': {e}")

        logger.info(f"[bold green]Batch abgeschlossen! ({success_count}/{len(album_dirs)} erfolgreich)[/bold green]")

    else:
        logger.info("Starte Standard-Modus (Einzelnes Release).")
        try:
            process_music_release(input_path, delete_source=args.delete, source_override=args.source)
        except Exception as e:
            logger.error(f"Kritischer Fehler bei Release-Verarbeitung: {e}")
            sys.exit(1)


if __name__ == "__main__":
    os.environ['PYTHONIOENCODING'] = 'utf-8'
    main()