import re
from core.config_loader import get_config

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
        
    text = str(text).strip()
    
    # 1. Deutsche Umlaute und Sonderzeichen (falls in config aktiviert)
    if config.get('scene_rules', {}).get('replace_umlauts', True):
        replacements = {
            'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'ß': 'ss',
            'Ä': 'Ae', 'Ö': 'Oe', 'Ü': 'Ue', 
            '&': 'and', '+': 'and'
        }
        for old, new in replacements.items():
            text = text.replace(old, new)
            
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
    return text.strip('_').strip('-')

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
    
    # Tags bereinigen
    artist = clean_scene_string(track_data['artist'])
    album = clean_scene_string(track_data['album'])
    title = clean_scene_string(track_data['title'])
    year = clean_scene_string(track_data['year'])
    track_num = track_data['track_num']
    format_tag = track_data['format'].upper()
    
    # ---------------------------------------------------------
    # 1. Ordnername generieren
    # ---------------------------------------------------------
    # Wenn Auto-Erkennung sagt es ist ein Sampler, ODER der Tag "VA" ist
    if is_compilation or artist.lower() in ['various_artists', 'various', 'va']:
        artist_dir = "VA"
    else:
        artist_dir = artist
        
    dir_name = f"{artist_dir}-{album}-{source}-{format_tag}-{year}-{group}"
    
    # ---------------------------------------------------------
    # 2. Dateiname generieren
    # ---------------------------------------------------------
    ext = track_data['format'].lower()
    file_name = f"{track_num}-{artist}_-_{title}.{ext}".lower()
    
    return dir_name, file_name