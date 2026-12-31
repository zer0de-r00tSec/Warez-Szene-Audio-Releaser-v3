"""Zeigt vor dem Release, welche Tags gelesen wurden und was daran auffällt."""
from rich.markup import escape
from core.logger import get_logger

logger = get_logger()

# Umlaute in falschem Zeichensatz: "FÃ¼nf" statt "Fünf"
BROKEN_CHARS = ('Ã', 'â€', '├', '\ufffd')

def find_problems(tracks: list) -> list:
    problems = []
    for tag in ("Titel", "Artist", "Album", "Jahr", "Tracknummer"):
        files = [t['filename'] for t in tracks if tag in t['missing_tags']]
        if files:
            where = "in allen Dateien" if len(files) == len(tracks) else f"in {len(files)} von {len(tracks)}, z.B. {files[0]}"
            problems.append(f"{tag} fehlt {where}")

    albums = sorted({t['album'] for t in tracks})
    if len(albums) > 1:
        problems.append(f"Verschiedene Album-Tags: {', '.join(albums[:3])}")

    for disc in sorted({t['disc_num'] for t in tracks}):
        numbers = [int(t['track_num']) for t in tracks if t['disc_num'] == disc]
        if numbers != list(range(1, len(numbers) + 1)):
            problems.append(f"Tracknummern auf CD {disc} haben Lücken oder sind doppelt: {', '.join(map(str, numbers))}")

    for key in ('album', 'artist', 'title'):
        broken = next((t[key] for t in tracks if any(c in t[key] for c in BROKEN_CHARS)), None)
        if broken:
            problems.append(f"Falscher Zeichensatz im Tag: {broken}")
    return problems

def show(tracks: list, source: str, source_given: bool):
    first = tracks[0]
    logger.info(f"Tags: Artist '{escape(first['release_artist'])}', Album '{escape(first['album'])}', Jahr {first['year']}, "
                f"{len(tracks)} Tracks, Label '{escape(first['label'])}', Katalognummer '{escape(first['catalog'])}', "
                f"Genre '{escape(first['genre'])}'")
    for problem in find_problems(tracks):
        logger.warning(f"Tags prüfen: {escape(problem)}")
    if not source_given:
        logger.info(f"Source: {source} (aus der Config). Bei einer gerippten CD bitte -s CD angeben.")
