import os
import shutil
from core.logger import get_logger
from core.config_loader import get_config
from core.media_parser import parse_audio_file
from core.renamer import generate_scene_names
from core.sfv_hasher import create_sfv
from core.playlist_maker import generate_playlists
from core.nfo_builder import create_nfo
from core.ftp_handler import upload_release
from core.notifier import announce_release

logger = get_logger()

def process_music_release(source_dir: str, delete_source: bool = False, source_override: str = None):
    """
    Hauptfunktion: Verarbeitet einen Ordner voller roher Audio-Dateien zu einem fertigen Scene-Release.
    """
    logger.info(f"[bold cyan]=== Starte Musik-Release für Ordner: '{os.path.basename(source_dir)}' ===[/bold cyan]")
    
    config = get_config()
    output_base_dir = config.get('general', {}).get('output_dir', './releases')
    
    # 1. Alle Audio-Dateien im Ordner finden
    valid_exts = ('.mp3', '.flac')
    audio_files = [f for f in os.listdir(source_dir) if f.lower().endswith(valid_exts)]
    
    if not audio_files:
        logger.error(f"Keine MP3 oder FLAC Dateien in {source_dir} gefunden. Abbruch!")
        return

    # 2. Metadaten aller Tracks parsen
    logger.info("[yellow]Schritt 1:[/yellow] Lese Audio-Tags (Mutagen)...")
    parsed_tracks = []
    for file in audio_files:
        file_path = os.path.join(source_dir, file)
        track_data = parse_audio_file(file_path)
        parsed_tracks.append(track_data)
        
    # Sortiere die Tracks nach Tracknummer
    parsed_tracks = sorted(parsed_tracks, key=lambda k: k['track_num'])

    # === NEU: Sampler (VA) Erkennung ===
    # Wir sammeln alle Artists. Wenn es mehr als 1 Artist im Album gibt, ist es ein Sampler!
    unique_artists = set(track['artist'] for track in parsed_tracks)
    is_compilation = len(unique_artists) > 1

    if is_compilation:
        logger.info(f"[cyan]Sampler erkannt! ({len(unique_artists)} verschiedene Artists)[/cyan]")

    # 3. Den Namen des Scene-Ordners generieren (Wir nehmen die Tags vom ersten Track)
    # Wenn es verschiedene Artists gibt, greift unser "VA"-Fallback aus dem Renamer!
    release_dir_name, _ = generate_scene_names(parsed_tracks[0], source_override, is_compilation)
    logger.info(f"Generierter Scene-Name: [bold white]{release_dir_name}[/bold white]")
    
    release_path = os.path.join(output_base_dir, release_dir_name)
    os.makedirs(release_path, exist_ok=True)
    logger.info(f"[yellow]Schritt 2:[/yellow] Zielordner erstellt: {release_path}")

    # 4. Dateien umbenennen und in den neuen Ordner kopieren
    logger.info("[yellow]Schritt 3:[/yellow] Kopiere und benenne Audio-Dateien um...")
    renamed_files_paths = []
    
    for track in parsed_tracks:
        _, new_filename = generate_scene_names(track)
        old_path = track['filepath']
        new_path = os.path.join(release_path, new_filename)
        
        shutil.copy2(old_path, new_path)
        track['new_filename'] = new_filename  # Speichern wir für M3U und NFO!
        renamed_files_paths.append(new_path)
        logger.debug(f"Kopiert: {new_filename}")

    # Optional: Cover Art kopieren, falls in Config erlaubt
    if config.get('scene_rules', {}).get('allow_cover_art', False):
        for img in ['cover.jpg', 'folder.jpg', 'front.jpg']:
            img_path = os.path.join(source_dir, img)
            if os.path.exists(img_path):
                shutil.copy2(img_path, os.path.join(release_path, img))
                logger.info(f"Cover-Art kopiert: {img}")
                break

    # 5. SFV Erstellen (Übergibt die Dateipfade der neuen, kopierten Dateien)
    logger.info("[yellow]Schritt 4:[/yellow] Berechne CRC32-Hashes (.sfv)...")
    if config.get('meta_files', {}).get('generate_sfv', True):
        # sfv_hasher erwartet (Zielordner, Ordnername, Liste der Dateipfade)
        create_sfv(release_path, release_dir_name, renamed_files_paths)

    # 6. Playlisten generieren (.m3u / .pls)
    logger.info("[yellow]Schritt 5:[/yellow] Erstelle Playlisten (.m3u)...")
    generate_playlists(release_path, parsed_tracks, release_dir_name)

    # 7. NFO Bauen
    logger.info("[yellow]Schritt 6:[/yellow] Generiere NFO...")
    if config.get('meta_files', {}).get('generate_nfo', True):
        # Wir ermitteln die fertige Source (CLI-Override oder Config-Standard)
        final_source = source_override.upper() if source_override else config.get('scene_rules', {}).get('default_source', 'WEB')
        # Übergeben an create_nfo
        create_nfo(release_path, release_dir_name, parsed_tracks, final_source)

    # 8. FTP Upload
    logger.info("[yellow]Schritt 7:[/yellow] FTP Upload...")
    # upload_release(release_path, release_dir_name)  # Auskommentiert, bis wir FTP anpassen

    # 9. Announce
    logger.info("[yellow]Schritt 8:[/yellow] Sende Announcements...")
    announce_release(release_dir_name)

    # 10. Source Auto-Delete
    if delete_source:
        logger.info(f"[yellow]Autodelete aktiv:[/yellow] Lösche Quelldaten '{source_dir}'...")
        try:
            shutil.rmtree(source_dir)
        except Exception as e:
            logger.error(f"[red]Fehler beim Löschen der Quelle:[/red] {e}")

    logger.info(f"[bold green]=== Release '{release_dir_name}' erfolgreich abgeschlossen! ===[/bold green]")
