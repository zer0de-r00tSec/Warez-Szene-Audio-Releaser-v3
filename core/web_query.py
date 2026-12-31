"""Gemeinsame JSON-Abfragen für MusicBrainz und Discogs."""
import time
import requests
from rich.markup import escape
from core.logger import get_logger

logger = get_logger()

MAX_TRIES = 5
# Beide Dienste erlauben im Schnitt etwa eine Anfrage pro Sekunde
MIN_INTERVAL = 1.1
_last_request = {}

def log_hits(search: str, titles: list):
    """Zeigt, was der Dienst geliefert hat, noch bevor unpassende Treffer aussortiert werden."""
    examples = ", ".join(f"'{escape(title)}'" for title in list(dict.fromkeys(titles))[:5])
    logger.info(f"{search}: {len(titles)} Treffer" + (f", z.B. {examples}" if titles else ""))

def get_json(service: str, url: str, params: dict, contact: str = "", headers: dict = None) -> dict:
    """
    Bei Überlast (HTTP 503), Limit (HTTP 429) oder Verbindungsabbruch wird wiederholt,
    im Abstand, den der Server mit Retry-After vorgibt (2 bis 10 Sekunden).
    """
    user_agent = "AudioReleaser/3.0" + (f" ( {contact} )" if contact else "")
    for attempt in range(1, MAX_TRIES + 1):
        pause = 2
        wait = _last_request.get(service, -MIN_INTERVAL) + MIN_INTERVAL - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            response = requests.get(url, params=params, headers={"User-Agent": user_agent, **(headers or {})}, timeout=8)
            if response.status_code not in (429, 503):
                response.raise_for_status()
                return response.json()
            retry_after = response.headers.get("Retry-After", "")
            if retry_after.isdecimal():
                pause = min(max(int(retry_after), 2), 10)
            # MusicBrainz nennt den Grund: "global"/"search-shed" = Server voll, sonst sind wir selbst gemeint
            reason = response.headers.get("X-RateLimit-Who", "")
            error = requests.HTTPError(f"Server lehnt ab (HTTP {response.status_code}"
                                       + (f", Grund: {reason})" if reason else ")"))
        except (requests.ConnectionError, requests.Timeout) as e:
            error = e
        finally:
            _last_request[service] = time.monotonic()
        if attempt < MAX_TRIES:
            logger.info(f"{service} antwortet nicht, Versuch {attempt} von {MAX_TRIES}...")
            logger.debug(f"{service}: {error}")
            time.sleep(pause)
    raise error
