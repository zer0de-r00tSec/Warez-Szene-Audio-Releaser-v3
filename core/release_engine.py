import os
import shutil
from rich.markup import escape
from core.logger import get_logger
from core.config_loader import get_config, resolve_path
from core.media_parser import parse_audio_file
from core.renamer import generate_scene_names, get_main_artist, is_various
from core.sfv_hasher import create_sfv, calculate_crc32
from core.metadata_lookup import fill_missing_info, missing_fields
from core import tag_report
from core.playlist_maker import generate_playlists
from core.nfo_builder import create_nfo
from core.ftp_handler import upload_release
from core.notifier import announce_release

logger = get_logger()

def _prepare_tracks(tracks: list) -> bool:
    """
    Ergänzt Release-Artist und CD-Info in allen Tracks.
    Gibt True zurück, wenn es ein Sampler (VA) ist.
    """
    album_artists = {t['album_artist'].casefold(): t['album_artist'] for t in tracks if t['album_artist']}
    if len(album_artists) == 1:
        # Der Album-Artist-Tag sagt eindeutig, wem das Album gehört
        release_artist = next(iter(album_artists.values()))
        is_compilation = is_various(release_artist)
    else:
        # Gast-Artists ("feat.") machen aus einem Album keinen Sampler
        main_artists = {get_main_artist(t['artist']).casefold() for t in tracks}
        release_artist = get_main_artist(tracks[0]['artist'])
        is_compilation = len(main_artists) > 1 or is_various(release_artist)

    multi_disc = len({t['disc_num'] for t in tracks}) > 1
    for track in tracks:
        track['release_artist'] = "Various Artists" if is_compilation else release_artist
        track['multi_disc'] = multi_disc
    return is_compilation

def _assign_filenames(tracks: list):
    """Vergibt pro Track einen eindeutigen Namen, damit sich nichts überschreibt."""
    used = set()
    for track in tracks:
        _, filename = generate_scene_names(track)
        stem, ext = os.path.splitext(filename)
        counter = 2
        while filename in used:
            filename = f"{stem}_{counter}{ext}"
            counter += 1
        used.add(filename)
        track['new_filename'] = filename

def _delete_source(source_dir: str, tracks: list, release_path: str):
    """Löscht nur die Audio-Dateien, deren Kopien nachweislich identisch sind."""
    for track in tracks:
        _, source_crc = calculate_crc32(track['filepath'])
        _, copy_crc = calculate_crc32(os.path.join(release_path, track['new_filename']))
        if source_crc != copy_crc:
            raise RuntimeError(f"Kopie weicht vom Original ab, Quelle bleibt erhalten: {track['filename']}")

    for track in tracks:
        os.remove(track['filepath'])

    if os.listdir(source_dir):
        logger.info(f"Audio-Dateien gelöscht. Übrige Dateien bleiben in '{source_dir}'.")
    else:
        os.rmdir(source_dir)
        logger.info("Quellordner gelöscht.")

def process_music_release(source_dir: str, delete_source: bool = False, source_override: str = None,
                          overrides: dict = None, check_only: bool = False):
    """
    Hauptfunktion: Verarbeitet einen Ordner voller roher Audio-Dateien zu einem fertigen Scene-Release.
    overrides: von Hand angegebene Werte (label, catalog, genre), sie gehen vor Tags und Online-Suche.
    check_only: nur Tags und Suche zeigen, nichts anlegen.
    Gibt die Namen der Angaben zurück, die offen geblieben sind, z.B. ['Katalognummer'].
    """
    logger.info(f"[bold cyan]=== Starte Musik-Release für Ordner: '{os.path.basename(source_dir)}' ===[/bold cyan]")
    
    config = get_config()
    output_base_dir = resolve_path(config.get('general', {}).get('output_dir', './releases'))
    
    # 1. Alle Audio-Dateien im Ordner finden
    valid_exts = ('.mp3', '.flac')
    audio_files = sorted(f for f in os.listdir(source_dir) if f.lower().endswith(valid_exts))
    
    if not audio_files:
        raise ValueError(f"Keine MP3- oder FLAC-Dateien in '{source_dir}' gefunden.")

    # 2. Metadaten aller Tracks parsen
    logger.info("[yellow]Schritt 1:[/yellow] Lese Audio-Tags (Mutagen)...")
    parsed_tracks = []
    for file in audio_files:
        file_path = os.path.join(source_dir, file)
        track_data = parse_audio_file(file_path)
        parsed_tracks.append(track_data)
        
    # Sortiere nach CD und Tracknummer
    parsed_tracks = sorted(parsed_tracks, key=lambda k: (k['disc_num'], int(k['track_num'])))

    # === NEU: Sampler (VA) Erkennung ===
    for track in parsed_tracks:
        track.update({key: value for key, value in (overrides or {}).items() if value})

    is_compilation = _prepare_tracks(parsed_tracks)
    _assign_filenames(parsed_tracks)
    # Fertige Source (CLI-Override oder Config-Standard)
    final_source = source_override.upper() if source_override else config.get('scene_rules', {}).get('default_source', 'WEB')
    tag_report.show(parsed_tracks, final_source, source_given=bool(source_override))
    fill_missing_info(parsed_tracks, final_source)

    if is_compilation:
        logger.info("[cyan]Sampler erkannt![/cyan]")

    # 3. Den Namen des Scene-Ordners generieren (Wir nehmen die Tags vom ersten Track)
    # Wenn es verschiedene Artists gibt, greift unser "VA"-Fallback aus dem Renamer!
    release_dir_name, _ = generate_scene_names(parsed_tracks[0], source_override, is_compilation)
    logger.info(f"Generierter Scene-Name: [bold white]{release_dir_name}[/bold white]")
    if check_only:
        first = parsed_tracks[0]
        logger.info(f"In der NFO stünde: Label '{escape(first['label'])}', Katalognummer '{escape(first['catalog'])}', "
                    f"Genre '{escape(first['genre'])}'")
        logger.info("Nur geprüft, es wurde nichts angelegt.")
        return missing_fields(parsed_tracks)

    release_path = os.path.join(output_base_dir, release_dir_name)
    # Nie in einen vorhandenen Ordner schreiben, sonst mischen sich zwei Releases
    if os.path.exists(release_path):
        raise FileExistsError(f"Zielordner existiert bereits, bitte erst entfernen: {release_path}")
    os.makedirs(release_path)

    try:
        logger.info(f"[yellow]Schritt 2:[/yellow] Zielordner erstellt: {release_path}")

        # 4. Dateien umbenennen und in den neuen Ordner kopieren
        logger.info("[yellow]Schritt 3:[/yellow] Kopiere und benenne Audio-Dateien um...")
        renamed_files_paths = []

        for track in parsed_tracks:
            new_filename = track['new_filename']
            old_path = track['filepath']
            new_path = os.path.join(release_path, new_filename)

            shutil.copy2(old_path, new_path)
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
            # Übergeben an create_nfo
            create_nfo(release_path, release_dir_name, parsed_tracks, final_source)
    except BaseException:
        # Kein halbfertiges Release liegen lassen (den Ordner haben wir selbst angelegt)
        shutil.rmtree(release_path, ignore_errors=True)
        raise

    # 8. FTP Upload
    logger.info("[yellow]Schritt 7:[/yellow] FTP Upload...")
    # upload_release(release_path, release_dir_name)  # Auskommentiert, bis wir FTP anpassen

    # 9. Announce
    logger.info("[yellow]Schritt 8:[/yellow] Sende Announcements...")
    announce_release(release_dir_name)

    # 10. Source Auto-Delete
    if delete_source:
        logger.info(f"[yellow]Autodelete aktiv:[/yellow] Prüfe Kopien und lösche Audio-Dateien in '{source_dir}'...")
        _delete_source(source_dir, parsed_tracks, release_path)

    logger.info(f"[bold green]=== Release '{release_dir_name}' erfolgreich abgeschlossen! ===[/bold green]")
    return missing_fields(parsed_tracks)
