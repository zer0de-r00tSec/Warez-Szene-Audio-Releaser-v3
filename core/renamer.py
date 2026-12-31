import re
import unicodedata
from anyascii import anyascii
from core.config_loader import get_config

UMLAUTS = {'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'ß': 'ss', 'Ä': 'Ae', 'Ö': 'Oe', 'Ü': 'Ue'}

def to_ascii(text: str) -> str:
    """Schreibt Text in ASCII um, lässt Leer- und Satzzeichen aber stehen (für NFO und Playlist)."""
    text = unicodedata.normalize('NFC', str(text))
    for old, new in UMLAUTS.items():
        text = text.replace(old, new)
    # Zeilenumbrüche oder Tabs aus Tags würden das Layout zerreißen
    return ' '.join(anyascii(text).split())

def clean_scene_string(text: str) -> str:
    """
    Bereinigt einen String streng nach Scene-Rules:
    - Umlaute ersetzen (optional über Config)
    - Leerzeichen zu Unterstrichen
    - Unerlaubte Sonderzeichen entfernen
    """
    config = get_config()
    if not text:
        return "Unknown"
        
    # NFC: Auch zerlegte Umlaute (u + Trema, z.B. vom Mac) werden als ein Zeichen erkannt
    text = unicodedata.normalize('NFC', str(text)).strip()
    
    # 1. Deutsche Umlaute und Sonderzeichen (falls in config aktiviert)
    if config.get('scene_rules', {}).get('replace_umlauts', True):
        replacements = {
            **UMLAUTS,
            '&': 'and', '+': 'and'
        }
        for old, new in replacements.items():
            text = text.replace(old, new)
            
    # Alle übrigen Zeichen in ASCII umschreiben (é -> e, Кино -> Kino)
    text = anyascii(text)

    # 2. Leerzeichen durch Unterstriche ersetzen (Standard in der Szene)
    if config.get('scene_rules', {}).get('replace_spaces', True):
        text = text.replace(' ', '_')
    
    # 3. Knallharter Regex: Nur a-z, A-Z, 0-9, _, -, . und () sind erlaubt!
    # Alles andere wird ersatzlos gestrichen.
    text = re.sub(r'[^a-zA-Z0-9_\-\.\(\)]', '', text)
    
    # 4. Cleanup: Keine doppelten Unterstriche oder Bindestriche
    text = re.sub(r'_+', '_', text)
    text = re.sub(r'-+', '-', text)
    
    # 5. Führende oder anhängende Trennzeichen entfernen
    return text.strip('_-') or "Unknown"

def get_main_artist(artist: str) -> str:
    """Entfernt Gast-Artists: "X feat. Y" -> "X"."""
    main = re.split(r'\s+[\(\[]?(?:feat|ft|featuring)\b\.?\s', artist, maxsplit=1, flags=re.IGNORECASE)[0]
    return main.strip() or artist

def is_various(artist: str) -> bool:
    return clean_scene_string(artist).lower() in ('various_artists', 'various', 'va')

def generate_scene_names(track_data: dict, source_override: str = None, is_compilation: bool = False) -> tuple:
    """
    Generiert anhand der Audio-Tags den fertigen Ordner- und Dateinamen.
    """
    config = get_config()
    group = config.get('general', {}).get('group_name', 'R00tSec')
    
    # Wenn via CLI eine Source mitgegeben wurde, nimm diese, sonst Config-Fallback
    if source_override:
        source = source_override.upper()
    else:
        source = config.get('scene_rules', {}).get('default_source', 'WEB')
    
    source = clean_scene_string(source)
    group = clean_scene_string(group)

    # Tags bereinigen
    artist = clean_scene_string(track_data['artist'])
    release_artist = track_data.get('release_artist') or track_data['artist']
    album = clean_scene_string(track_data['album'])
    title = clean_scene_string(track_data['title'])
    year = clean_scene_string(track_data['year'])
    track_num = track_data['track_num']
    format_tag = track_data['format'].upper()
    
    # ---------------------------------------------------------
    # 1. Ordnername generieren
    # ---------------------------------------------------------
    # Wenn Auto-Erkennung sagt es ist ein Sampler, ODER der Tag "VA" ist
    if is_compilation or is_various(release_artist):
        artist_dir = "VA"
    else:
        artist_dir = clean_scene_string(release_artist)
        
    dir_name = f"{artist_dir}-{album}-{source}-{format_tag}-{year}-{group}"
    
    # ---------------------------------------------------------
    # 2. Dateiname generieren
    # ---------------------------------------------------------
    # Bei mehreren CDs steht die CD-Nummer vorne: 101, 102, ... 201, 202
    if track_data.get('multi_disc'):
        track_num = f"{track_data['disc_num']}{track_num}"
    ext = track_data['format'].lower()
    file_name = f"{track_num}-{artist}_-_{title}.{ext}".lower()
    
    return dir_name, file_name
