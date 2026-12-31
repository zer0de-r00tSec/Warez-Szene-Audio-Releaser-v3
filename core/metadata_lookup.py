"""
Optionale Suche nach Label, Katalognummer und Genre.
Discogs kommt zuerst, wenn ein Token in der Config steht. Was dann noch fehlt, sucht MusicBrainz.

Reihenfolge bei MusicBrainz: 1. Album-ID aus den Tags, 2. CD-Erkennung über die Tracklängen,
3. Textsuche. Sie kommt zuletzt, weil MusicBrainz sie bei Last als Erstes abweist.
"""
import requests
from rich.markup import escape
from core import discogs_lookup
from core.config_loader import get_config
from core.logger import get_logger
from core.renamer import clean_scene_string, is_various
from core.title_match import is_same_release, split_episode
from core.web_query import get_json, log_hits

logger = get_logger()

API_URL = "https://musicbrainz.org/ws/2/"
MISSING = "N/A"
FIELDS = {"label": "Label", "catalog": "Katalognummer", "genre": "Genre"}
RELEASE_INFO = "artist-credits+labels+release-groups+genres"
MEDIA_FORMATS = {"CD": "CD", "VINYL": "Vinyl", "WEB": "Digital Media"}

def _query(url: str, params: dict, contact: str) -> dict:
    return get_json("MusicBrainz", url, {**params, "fmt": "json"}, contact)

def _phrase(text: str) -> str:
    return '"' + text.replace('\\', '\\\\').replace('"', '\\"') + '"'

def _same(a: str, b: str) -> bool:
    return clean_scene_string(a).casefold() == clean_scene_string(b).casefold()

def _credit(release: dict) -> str:
    return "".join(c.get("name", "") + c.get("joinphrase", "") for c in release.get("artist-credit", []))

def _disc_offsets(tracks: list) -> list:
    """
    Rechnet die Tracklängen in CD-Sektoren um (75 pro Sekunde, Start bei 150).
    Gibt die Startpunkte aller Tracks plus das CD-Ende zurück, oder [] bei Lücken.
    """
    disc = [t for t in tracks if t['disc_num'] == tracks[0]['disc_num']]
    if [int(t['track_num']) for t in disc] != list(range(1, len(disc) + 1)) or not all(t['length'] for t in disc):
        return []
    offsets = [150]
    for track in disc:
        offsets.append(offsets[-1] + round(track['length'] * 75))
    return offsets

def _find_by_disc(tracks: list, contact: str) -> list:
    """Erkennt eine CD an ihren Tracklängen, ganz ohne Textsuche."""
    offsets = _disc_offsets(tracks)
    if not offsets:
        return []
    toc = "+".join(map(str, [1, len(offsets) - 1, offsets[-1]] + offsets[:-1]))
    # Das "+" trennt hier die Werte und darf nicht kodiert werden
    result = _query(f"{API_URL}discid/-?toc={toc}", {"cdstubs": "no", "inc": RELEASE_INFO}, contact)
    releases = result.get("releases", [])
    log_hits("MusicBrainz-CD-Erkennung", [r.get("title", "") for r in releases])

    def lengths(points):
        # Der Vorlauf vor Track 1 fehlt nach dem Rippen, deshalb nur die Abstände vergleichen
        return [b - a for a, b in zip(points, points[1:])]

    def exact(release):
        return any(lengths(disc.get("offsets", []) + [disc.get("sectors")]) == lengths(offsets)
                   for medium in release.get("media", []) for disc in medium.get("discs") or [])

    # Ähnliche Längen können Zufall sein: Titel oder die exakten Sektoren müssen stimmen
    artist, album = tracks[0]['release_artist'], tracks[0]['album']
    same_title = [r for r in releases if _same(r.get("title", ""), album)
                  or is_same_release(r.get("title", ""), _credit(r), artist, album)]
    return [r for r in same_title if exact(r)] or same_title or [r for r in releases if exact(r)]

def _find_by_text(tracks: list, contact: str) -> list:
    """Textsuche. Titel, Artist und Trackzahl müssen stimmen."""
    artist, album = tracks[0]['release_artist'], tracks[0]['album']
    query = f"release:{_phrase(album)} AND artist:{_phrase(artist)}"
    short_title, episode = split_episode(album)
    if episode:
        # Hörspiele: Folgennummer und Artist sind oft anders eingetragen
        query = f"({query}) OR release:{_phrase(short_title)}"
    result = _query(API_URL + "release/",
                    {"query": query, "limit": 100}, contact)
    matches = []
    log_hits("MusicBrainz-Textsuche", [r.get("title", "") for r in result.get("releases", [])])
    for release in result.get("releases", []):
        credit, title = _credit(release), release.get("title", "")
        artist_ok = _same(credit, artist) or (is_various(credit) and is_various(artist))
        title_ok = artist_ok and _same(title, album) or is_same_release(title, credit, artist, album)
        if title_ok and release.get("track-count") == len(tracks):
            matches.append(release)
    return matches

def _narrow(releases: list, source: str, year: str, country: str) -> list:
    """Grenzt nach Medium, Jahr und Land ein. Ein Filter, der nichts übrig lässt, wird übersprungen."""
    medium = MEDIA_FORMATS.get(source.upper())
    filters = (
        # Eine CD hat oft eine andere Nummer als die LP
        lambda r: medium and any(medium in (m.get("format") or "") for m in r.get("media", [])),
        lambda r: (r.get("date") or "")[:4] == year,
        lambda r: country and r.get("country") == country,
    )
    for matches in filters:
        releases = [r for r in releases if matches(r)] or releases
    return releases

def _label_and_catalog(release: dict) -> tuple:
    """Alle Labels und Katalognummern einer Ausgabe."""
    labels, catalogs = [], []
    for info in release.get("label-info", []):
        label = (info.get("label") or {}).get("name")
        catalog = info.get("catalog-number")
        if label and label not in labels:
            labels.append(label)
        if catalog and catalog not in catalogs:
            catalogs.append(catalog)
    return " / ".join(labels), " / ".join(catalogs)

def _top_genre(release: dict, contact: str) -> str:
    """Das Genre mit den meisten Stimmen."""
    group = release.get("release-group") or {}
    # Die Textsuche liefert keine Genres mit, dann einzeln nachfragen
    if "genres" not in group and group.get("id"):
        group = _query(f"{API_URL}release-group/{group['id']}", {"inc": "genres"}, contact)
    genres = group.get("genres") or release.get("genres") or []
    return max(genres, key=lambda g: g.get("count", 0))["name"].title() if genres else ""

def _find_releases(tracks: list, source: str, contact: str, country: str) -> list:
    first = tracks[0]
    if first['musicbrainz_id']:
        # Der Ripper hat die genaue Ausgabe schon getaggt
        return [_query(f"{API_URL}release/{first['musicbrainz_id']}", {"inc": RELEASE_INFO}, contact)]
    releases = _find_by_disc(tracks, contact) if source.upper() == "CD" else []
    if not releases:
        if "Unknown_Album" == first['album'] or "Unknown_Artist" == first['release_artist']:
            logger.warning("MusicBrainz: Ohne Artist- und Album-Tag ist keine Textsuche möglich.")
            return []
        releases = _find_by_text(tracks, contact)
    return _narrow(releases, source, first['year'], country)

def _musicbrainz_options(tracks: list, source: str, contact: str, country: str, missing: list) -> dict:
    releases = _find_releases(tracks, source, contact, country)
    if not releases:
        return {}
    pairs = [_label_and_catalog(r) for r in releases]
    options = {
        'label': sorted({label for label, _ in pairs if label}),
        'catalog': sorted({catalog for _, catalog in pairs if catalog}),
    }
    if 'genre' in missing:
        try:
            genre = _top_genre(releases[0], contact)
            options['genre'] = [genre] if genre else []
        except requests.RequestException as e:
            logger.warning(f"MusicBrainz: Genre nicht abrufbar: {e}")
    return options

def _missing(tracks: list) -> list:
    return [key for key in FIELDS if tracks[0][key] == MISSING]

def missing_fields(tracks: list) -> list:
    return [FIELDS[key] for key in _missing(tracks)]

def _apply(service: str, options: dict, tracks: list):
    """Übernimmt nur eindeutige Werte."""
    for key in _missing(tracks):
        found = options.get(key, [])
        if len(found) == 1:
            for track in tracks:
                track[key] = found[0]
            logger.info(f"{service}: {FIELDS[key]} = {found[0]}")
        elif found:
            logger.warning(f"{service}: {FIELDS[key]} nicht eindeutig ({', '.join(found[:8])}). "
                           f"Mit --{key} kannst du den richtigen Wert angeben.")

def fill_missing_info(tracks: list, source: str):
    """
    Ergänzt fehlendes Label, Katalognummer und Genre. Vorhandene Angaben haben immer Vorrang.
    Passen mehrere Ausgaben mit verschiedenen Angaben, bleibt "N/A" stehen:
    lieber keine Angabe als eine falsche.
    """
    # Es genügt, wenn irgendein Track die Angabe im Tag hat
    for key in FIELDS:
        known = next((t[key] for t in tracks if t[key] != MISSING), MISSING)
        for track in tracks:
            if track[key] == MISSING:
                track[key] = known

    config = get_config()
    country = str((config.get('lookup') or {}).get('country') or '').strip().upper()
    token = str((config.get('discogs') or {}).get('token') or '').strip()
    musicbrainz = config.get('musicbrainz') or {}
    contact = str(musicbrainz.get('contact') or '').strip()

    services = []
    if token:
        services.append(("Discogs", lambda: discogs_lookup.find_options(tracks, source, token, country)))
    if musicbrainz.get('enabled', False):
        services.append(("MusicBrainz",
                         lambda: _musicbrainz_options(tracks, source, contact, country, _missing(tracks))))

    if not _missing(tracks):
        return
    names = ', '.join(FIELDS[key] for key in _missing(tracks))
    if not services:
        logger.info(f"Ohne Angabe: {names}. Nachschlagen ist aus (kein Discogs-Token, MusicBrainz nicht aktiviert).")
        return
    logger.info(f"Suche {names} bei {' und '.join(service for service, _ in services)}: "
                f"Artist '{escape(tracks[0]['release_artist'])}', Album '{escape(tracks[0]['album'])}', "
                f"Jahr {tracks[0]['year']}, {len(tracks)} Tracks, Source {source}")

    for service, find in services:
        if not _missing(tracks):
            return
        try:
            options = find()
        except requests.HTTPError as e:
            if e.response is not None and e.response.status_code == 401:
                logger.warning(f"{service}: Zugang abgelehnt, bitte das Token prüfen.")
            else:
                logger.warning(f"{service}: Abfrage fehlgeschlagen: {e}")
            continue
        except (requests.RequestException, ValueError, KeyError) as e:
            logger.warning(f"{service} nicht erreichbar: {e}")
            continue
        if not options:
            logger.warning(f"{service}: Keine passende Ausgabe gefunden.")
        _apply(service, options, tracks)
