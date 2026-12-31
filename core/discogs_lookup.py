"""Suche nach Label, Katalognummer und Genre bei Discogs (braucht ein persönliches Token)."""
import re
from core.renamer import clean_scene_string, is_various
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

def find_options(tracks: list, source: str, token: str, country: str) -> dict:
    """Gibt alle passenden Werte zurück: {'label': [...], 'catalog': [...], 'genre': [...]}"""
    first = tracks[0]
    artist = "Various" if is_various(first['release_artist']) else first['release_artist']

    results = []
    if first['barcode']:
        # Der Strichcode trifft die Ausgabe am genauesten
        results = _query(SEARCH_URL, {"type": "release", "barcode": first['barcode'], "per_page": 100}, token)["results"]
        log_hits("Discogs-Strichcode", [r.get("title", "") for r in results])
    if not results:
        params = {"type": "release", "artist": artist, "release_title": first['album'], "per_page": 100}
        if source.upper() in FORMATS:
            params["format"] = FORMATS[source.upper()]
        hits = _query(SEARCH_URL, params, token)["results"]
        log_hits("Discogs-Suche", [r.get("title", "") for r in hits])
        results = [r for r in hits if _matches(r, artist, first['album'])]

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
        found = [(_clean_values([l.get("name") for l in d.get("labels", [])]),
                  _clean_values([l.get("catno") for l in d.get("labels", [])]),
                  d.get("genres") or []) for d in same_count or details]
    else:
        # In der Suche stehen hinter dem Label auch Presswerke und Vertriebe, deshalb nur das erste
        found = [(_clean_values((r.get("label") or [])[:1]), _clean_values([r.get("catno")]),
                  r.get("genre") or []) for r in results]

    return {
        'label': sorted({label for label, _, _ in found if label}),
        'catalog': sorted({catalog for _, catalog, _ in found if catalog}),
        'genre': next(([genres[0]] for _, _, genres in found if genres), []),
    }
