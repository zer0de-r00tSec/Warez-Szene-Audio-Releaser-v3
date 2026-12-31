import os
from core.logger import get_logger
from core.config_loader import get_config
from core.renamer import to_ascii

logger = get_logger()

def generate_playlists(release_dir: str, parsed_tracks: list, release_name: str):
    """
    Erstellt eine Extended M3U (.m3u) und optional eine PLS (.pls) Playlist
    für das fertige Release.
    """
    config = get_config()
    
    # Pfade für die Playlist-Dateien
    m3u_path = os.path.join(release_dir, f"{release_name}.m3u")
    pls_path = os.path.join(release_dir, f"{release_name}.pls")
    
    # ---------------------------------------------------------
    # 1. M3U Generieren (Standard in der MP3/FLAC Szene)
    # ---------------------------------------------------------
    if config.get('meta_files', {}).get('generate_m3u', True):
        try:
            with open(m3u_path, "w", encoding="utf-8") as m3u:
                # Header für Extended M3U
                m3u.write("#EXTM3U\n")
                
                for track in parsed_tracks:
                    # Die Track-Länge in Sekunden, Artist und Titel
                    duration = track.get('duration_sec', -1)
                    artist = to_ascii(track.get('artist', 'Unknown'))
                    title = to_ascii(track.get('title', 'Unknown'))
                    
                    # WICHTIG: Wir nutzen 'new_filename' (den Scene-konformen Namen),
                    # da die Dateien bereits umbenannt im Ordner liegen!
                    filename = track.get('new_filename', track['filename'])
                    
                    # Format: #EXTINF:<Länge in Sekunden>,<Artist> - <Title>
                    m3u.write(f"#EXTINF:{duration},{artist} - {title}\n")
                    # Die eigentliche Datei (Relativer Pfad)
                    m3u.write(f"{filename}\n")
                    
            logger.info(f"M3U Playlist erstellt: {os.path.basename(m3u_path)}")
        except Exception as e:
            logger.error(f"Fehler beim Erstellen der M3U Playlist: {e}")
            raise

    # ---------------------------------------------------------
    # 2. PLS Generieren (Optional, oft in Web-Radios genutzt)
    # ---------------------------------------------------------
    if config.get('meta_files', {}).get('generate_pls', False):
        try:
            with open(pls_path, "w", encoding="utf-8") as pls:
                pls.write("[playlist]\n")
                
                # PLS zählt 1-basiert hoch
                for idx, track in enumerate(parsed_tracks, 1):
                    filename = track.get('new_filename', track['filename'])
                    artist = to_ascii(track.get('artist', 'Unknown'))
                    title = to_ascii(track.get('title', 'Unknown'))
                    duration = track.get('duration_sec', -1)
                    
                    pls.write(f"File{idx}={filename}\n")
                    pls.write(f"Title{idx}={artist} - {title}\n")
                    pls.write(f"Length{idx}={duration}\n")
                    
                pls.write(f"NumberOfEntries={len(parsed_tracks)}\n")
                pls.write("Version=2\n")
                
            logger.info(f"PLS Playlist erstellt: {os.path.basename(pls_path)}")
        except Exception as e:
            logger.error(f"Fehler beim Erstellen der PLS Playlist: {e}")
            raise
