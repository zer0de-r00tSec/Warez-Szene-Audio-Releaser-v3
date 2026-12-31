"""Optionale Suche nach Label und Katalognummer über die MusicBrainz-API."""
import time
import requests
from core.config_loader import get_config
from core.logger import get_logger
from core.renamer import clean_scene_string, is_various

logger = get_logger()

API_URL = "https://musicbrainz.org/ws/2/release/"
MISSING = "N/A"
RETRY_PAUSES = (2, 4, 8, 0)
MEDIA_FORMATS = {"CD": "CD", "VINYL": "Vinyl", "WEB": "Digital Media"}
_last_request = 0.0

def _query(url: str, params: dict, contact: str) -> dict:
    """
    MusicBrainz erlaubt im Schnitt eine Anfrage pro Sekunde und IP.
    Bei Überlast (HTTP 503) oder Verbindungsabbruch wird mit wachsender Pause wiederholt.
    """
    global _last_request
    user_agent = "AudioReleaser/3.0" + (f" ( {contact} )" if contact else "")
    for pause in RETRY_PAUSES:
        wait = _last_request + 1.1 - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            response = requests.get(url, params={**params, "fmt": "json"},
                                    headers={"User-Agent": user_agent}, timeout=10)
            if response.status_code != 503:
                response.raise_for_status()
                return response.json()
            error = requests.HTTPError("Server überlastet (HTTP 503)")
        except requests.ConnectionError as e:
            error = e
        finally:
            _last_request = time.monotonic()
        logger.debug(f"MusicBrainz: neuer Versuch in {pause}s ({error})")
        time.sleep(pause)
    raise error

def _phrase(text: str) -> str:
    return '"' + text.replace('\\', '\\\\').replace('"', '\\"') + '"'

def _same(a: str, b: str) -> bool:
    return clean_scene_string(a).casefold() == clean_scene_string(b).casefold()

def _find_releases(tracks: list, source: str, contact: str) -> list:
    """Sucht passende Ausgaben. Titel, Artist und Trackzahl müssen stimmen."""
    first = tracks[0]
    artist, album = first['release_artist'], first['album']
    result = _query(API_URL, {"query": f"release:{_phrase(album)} AND artist:{_phrase(artist)}", "limit": 100}, contact)

    matches = []
    for release in result.get("releases", []):
        credit = "".join(c.get("name", "") + c.get("joinphrase", "") for c in release.get("artist-credit", []))
        artist_ok = _same(credit, artist) or (is_various(credit) and is_various(artist))
        if artist_ok and _same(release.get("title", ""), album) and release.get("track-count") == len(tracks):
            matches.append(release)

    # Nur Ausgaben auf dem passenden Medium, eine CD hat oft eine andere Nummer als die LP
    medium = MEDIA_FORMATS.get(source.upper())
    if medium:
        matches = [r for r in matches
                   if any(medium in (m.get("format") or "") for m in r.get("media", []))] or matches

    # Das Jahr grenzt die Ausgabe ein, falls es im Tag steht
    same_year = [r for r in matches if r.get("date", "")[:4] == first['year']]
    return same_year or matches

def _values(release: dict) -> tuple:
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

def fill_label_and_catalog(tracks: list, source: str):
    """
    Ergänzt fehlende Angaben. Vorhandene Tags haben immer Vorrang.
    Passen mehrere Ausgaben mit verschiedenen Angaben, bleibt "N/A" stehen:
    lieber keine Angabe als eine falsche.
    """
    # Es genügt, wenn irgendein Track die Angabe im Tag hat
    for key in ('label', 'catalog'):
        known = next((t[key] for t in tracks if t[key] != MISSING), MISSING)
        for track in tracks:
            track[key] = known

    first = tracks[0]
    config = get_config().get('musicbrainz') or {}
    if not config.get('enabled', False) or MISSING not in (first['label'], first['catalog']):
        return

    contact = str(config.get('contact') or '').strip()
    try:
        if first['musicbrainz_id']:
            # Der Ripper hat die genaue Ausgabe schon getaggt
            releases = [_query(API_URL + first['musicbrainz_id'], {"inc": "labels"}, contact)]
        elif "Unknown_Album" == first['album'] or "Unknown_Artist" == first['release_artist']:
            logger.warning("MusicBrainz: Ohne Artist- und Album-Tag ist keine Suche möglich.")
            return
        else:
            releases = _find_releases(tracks, source, contact)
    except (requests.RequestException, ValueError) as e:
        logger.warning(f"MusicBrainz nicht erreichbar, Release läuft ohne die Daten weiter: {e}")
        return

    if not releases:
        logger.warning("MusicBrainz: Keine passende Ausgabe gefunden.")
        return

    found = [_values(r) for r in releases]
    for index, (key, name) in enumerate((('label', 'Label'), ('catalog', 'Katalognummer'))):
        if first[key] != MISSING:
            continue
        options = sorted({values[index] for values in found if values[index]})
        if len(options) == 1:
            for track in tracks:
                track[key] = options[0]
            logger.info(f"MusicBrainz: {name} = {options[0]}")
        elif options:
            logger.warning(f"MusicBrainz: {name} nicht eindeutig ({', '.join(options[:8])}). "
                           "Trage den richtigen Wert in die Tags ein.")
