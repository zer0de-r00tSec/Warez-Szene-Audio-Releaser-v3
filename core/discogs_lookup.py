"""Suche nach Label, Katalognummer und Genre bei Discogs (braucht ein persönliches Token)."""
import re
from core.renamer import clean_scene_string, is_various
from core.title_match import is_same_release, split_episode
from core.web_query import get_json, log_hits

SEARCH_URL = "https://api.discogs.com/database/search"
RELEASE_URL = "https://api.discogs.com/releases/"
FORMATS = {"CD": "CD", "VINYL": "Vinyl", "WEB": "File"}
COUNTRIES = {"DE": "Germany", "AT": "Austria", "CH": "Switzerland", "GB": "UK", "US": "US", "FR": "France",
             "NL": "Netherlands", "IT": "Italy", "ES": "Spain", "JP": "Japan"}
# So viele Ausgaben werden einzeln geöffnet, um die Trackzahl zu vergleichen
MAX_DETAILS = 8

def _query(url: str, params: dict, token: str) -> dict:
    # Das Token gehört in den Header, in der URL stünde es bei Fehlern im Log
    return get_json("Discogs", url, params, headers={"Authorization": f"Discogs token={token}"})

def _clean_values(values: list) -> str:
    """Doppelte und leere Werte entfernen, "Virgin (2)" -> "Virgin"."""
    cleaned = [re.sub(r' \([0-9]+\)$', '', v or '').strip() for v in values]
    return " / ".join(dict.fromkeys(v for v in cleaned if v and v.lower() != 'none'))

def _matches(result: dict, artist: str, album: str) -> bool:
    """Treffer heißen "Artist - Titel"."""
    title = clean_scene_string(result.get("title", "")).casefold()
    return (title.startswith(clean_scene_string(artist).casefold())
            and title.endswith("_-_" + clean_scene_string(album).casefold()))

def _matches_relaxed(result: dict, artist: str, album: str) -> bool:
    credit, _, title = result.get("title", "").partition(" - ")
    return is_same_release(title, re.sub(r' \([0-9]+\)$|\*$', '', credit), artist, album)

def _search(params: dict, source: str, token: str) -> list:
    params = {"type": "release", "per_page": 100, **params}
    if source.upper() in FORMATS:
        params["format"] = FORMATS[source.upper()]
    hits = _query(SEARCH_URL, params, token)["results"]
    log_hits("Discogs-Suche", [r.get("title", "") for r in hits])
    return hits

def _genre(release: dict) -> str:
    """Bei Hörspielen sagt der Stil ("Radioplay") mehr als das Genre "Non-Music"."""
    genres = release.get("genres") or release.get("genre") or []
    styles = release.get("styles") or release.get("style") or []
    if genres[:1] == ["Non-Music"]:
        genres = styles + genres
    return genres[0] if genres else ""

def _values(details: dict) -> tuple:
    labels = details.get("labels", [])
    return (_clean_values([l.get("name") for l in labels]), _clean_values([l.get("catno") for l in labels]),
            _genre(details))

def parse_release_id(text: str) -> str:
    """Nimmt eine Release-ID oder einen Discogs-Link an, sonst ValueError."""
    match = re.fullmatch(r'\s*(?:https?://(?:www\.)?discogs\.com/(?:[a-z-]+/)?release/)?r?([0-9]+)(?:[-/?#].*)?\s*', text)
    if not match:
        raise ValueError("Erwartet wird ein Link wie https://www.discogs.com/release/123 oder nur die Nummer. "
                         "Links mit /master/ gelten für alle Ausgaben, nicht für eine bestimmte.")
    return match[1]

def _find_results(first: dict, source: str, token: str) -> list:
    artist = "Various" if is_various(first['release_artist']) else first['release_artist']
    album = first['album']

    if first['barcode']:
        # Der Strichcode trifft die Ausgabe am genauesten
        hits = _query(SEARCH_URL, {"type": "release", "barcode": first['barcode'], "per_page": 100}, token)["results"]
        log_hits("Discogs-Strichcode", [r.get("title", "") for r in hits])
        if hits:
            return hits

    hits = _search({"artist": artist, "release_title": album}, source, token)
    results = [r for r in hits if _matches(r, artist, album)]
    if results:
        return results

    # Zweiter Versuch für Hörspiele: ohne Folgennummer und ohne festen Artist
    hits = _search({"q": f"{artist} {split_episode(album)[0]}"}, source, token)
    return [r for r in hits if _matches_relaxed(r, artist, album)]

def find_options(tracks: list, source: str, token: str, country: str) -> dict:
    """Gibt alle passenden Werte zurück: {'label': [...], 'catalog': [...], 'genre': [...]}"""
    first = tracks[0]
    if first.get('discogs_id'):
        # Von Hand angegeben oder getaggt, dann ist nichts zu suchen
        found = [_values(_query(f"{RELEASE_URL}{first['discogs_id']}", {}, token))]
    else:
        results = _find_results(first, source, token)
        # Ein Filter, der nichts übrig lässt, wird übersprungen
        results = [r for r in results if str(r.get("year", "")) == first['year']] or results
        wanted = COUNTRIES.get(country, country)
        results = [r for r in results if wanted and r.get("country") == wanted] or results
        if not results:
            return {}

        if len(results) <= MAX_DETAILS:
            details = [_query(f"{RELEASE_URL}{r['id']}", {}, token) for r in results]
            same_count = [d for d in details
                          if sum(t.get("type_") == "track" for t in d.get("tracklist", [])) == len(tracks)]
            found = [_values(d) for d in same_count or details]
        else:
            # In der Suche stehen hinter dem Label auch Presswerke und Vertriebe, deshalb nur das erste
            found = [(_clean_values((r.get("label") or [])[:1]), _clean_values([r.get("catno")]), _genre(r))
                     for r in results]

    return {
        'label': sorted({label for label, _, _ in found if label}),
        'catalog': sorted({catalog for _, catalog, _ in found if catalog}),
        'genre': next(([genre] for _, _, genre in found if genre), []),
    }
