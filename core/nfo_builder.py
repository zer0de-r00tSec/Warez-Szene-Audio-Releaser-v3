import os
from core.logger import get_logger
from core.config_loader import get_config, resolve_path

logger = get_logger()

def _format_time(seconds: int) -> str:
    """Wandelt Sekunden in MM:SS um (z.B. 195 -> 03:15)."""
    mins = seconds // 60
    secs = seconds % 60
    return f"{mins:02d}:{secs:02d}"

def create_nfo(release_dir: str, release_name: str, parsed_tracks: list, final_source: str = "WEB"):
    """
    Generiert die Scene-NFO anhand der ausgelesenen Audio-Metadaten.
    """
    config = get_config()
    template_path = resolve_path(config.get('meta_files', {}).get('nfo_template_path', './templates/music.nfo'))
    
    # Nutzt jetzt final_source statt des Hardcodes
    source = final_source
    
    nfo_path = os.path.join(release_dir, f"{release_name}.nfo")
    
    if not os.path.exists(template_path):
        raise FileNotFoundError(f"NFO-Template nicht gefunden unter: {template_path}")

    # 1. Globale Album-Daten aus dem ersten Track ziehen
    first_track = parsed_tracks[0]
    
    # Hier holen wir Label und Cat-Nr (wir tun so, als hätte der Parser sie gefunden. 
    # Wenn nicht, schreiben wir "N/A" rein)
    label = first_track.get('label', 'N/A')
    catalog = first_track.get('catalog', 'N/A')

    # 2. Berechne Gesamtlaufzeit und Dateigröße
    total_seconds = sum(track['duration_sec'] for track in parsed_tracks)
    total_duration_min = _format_time(total_seconds)
    
    # Größe in Megabyte berechnen
    total_bytes = sum(os.path.getsize(track['filepath']) for track in parsed_tracks)
    total_size_mb = round(total_bytes / (1024 * 1024), 2)

    # 3. Baue die dynamische Tracklist auf
    # Format: "01. Artist - Track Title   [03:45]"
    tracklist_lines = []
    for track in parsed_tracks:
        t_num = track['track_num']
        if track.get('multi_disc'):
            t_num = f"{track['disc_num']}{t_num}"
        t_artist = track['artist']
        t_title = track['title']
        t_time = _format_time(track['duration_sec'])
        
        # Zeile schön formatieren mit etwas Abstand vor der Zeit
        line = f"    {t_num}. {t_artist} - {t_title}"
        # Füllt mit Leerzeichen auf, damit die Zeiten rechtsbündig untereinander stehen
        line = f"{line:<50} [{t_time}]" 
        tracklist_lines.append(line)
        
    tracklist_formatted = "\n".join(tracklist_lines)

    # 4. Daten in das Dictionary für das Template packen
    nfo_data = {
        "artist": first_track.get('release_artist') or first_track['artist'],
        "album": first_track['album'],
        "genre": first_track['genre'],
        "year": first_track['year'],
        "label": label,
        "catalog": catalog,
        "source": source,
        "format": first_track['format'].upper(),
        "bitrate": first_track['bitrate'],
        "sample_rate": first_track['sample_rate'],
        "total_size_mb": total_size_mb,
        "total_duration_min": total_duration_min,
        "tracklist_formatted": tracklist_formatted
    }

    # 5. Template einlesen, Platzhalter ersetzen und NFO speichern
    try:
        with open(template_path, 'r', encoding='utf-8') as tf:
            nfo_content = tf.read()
            
        # Ersetze alle {platzhalter} mit den Werten aus nfo_data
        nfo_content = nfo_content.format(**nfo_data)
        
        with open(nfo_path, 'w', encoding='utf-8') as nfo_file:
            nfo_file.write(nfo_content)
            
        logger.info(f"NFO erfolgreich generiert: {os.path.basename(nfo_path)}")
        
    except KeyError as e:
        raise ValueError(f"Fehlerhafter Platzhalter im NFO-Template: {e}") from e
