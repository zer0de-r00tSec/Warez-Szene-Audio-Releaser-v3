"""
Toleranter Titelvergleich für Hörspiele und Serien.
Tags wie "Fünf Freunde" + "Folge 172: und die Spur der Diebe" heißen anderswo
"Enid Blyton - Fünf Freunde Und Die Spur Der Diebe".
"""
import re
from core.renamer import to_ascii

EPISODE = re.compile(r'\b(?:folge|episode|nr)\b[ .:_#-]*0*([0-9]+)', re.IGNORECASE)

def _words(text: str) -> list:
    return re.findall(r'[a-z0-9]+', to_ascii(text).lower())

def split_episode(album: str) -> tuple:
    """"Folge 172: und die Spur der Diebe" -> ("und die Spur der Diebe", "172")"""
    match = EPISODE.search(album)
    if not match:
        return album, ""
    rest = (album[:match.start()] + " " + album[match.end():]).strip(" .:,;_-/()[]")
    # "Folge 172" allein ist ohne die Nummer nicht mehr zu unterscheiden
    return (rest, match[1]) if _words(rest) else (album, "")

def is_same_release(title: str, credit: str, artist: str, album: str) -> bool:
    """
    Der Titel muss Wort für Wort stimmen. Erlaubt ist nur, dass die Folgennummer fehlt
    oder dass der Serienname im Titel statt beim Artist steht.
    """
    wanted, episode = split_episode(album)
    found, found_episode = split_episode(title)
    if not episode:
        # Ohne Nummer im Tag muss auch der gefundene Titel vollständig stimmen
        found = title
    elif found_episode and episode != found_episode:
        return False

    wanted_words, artist_words, found_words = _words(wanted), _words(artist), _words(found)
    if episode:
        # Die Nummer kann auch ohne "Folge" dastehen: "Fünf Freunde 172 - Und Die ..."
        found_words = [w for w in found_words if w.lstrip('0') != episode]
    if not wanted_words:
        return False
    if found_words == artist_words + wanted_words:
        return True
    return found_words == wanted_words and _words(credit) == artist_words
