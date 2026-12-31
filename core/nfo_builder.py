import os
import re
from core.logger import get_logger
from core.config_loader import get_config, resolve_path
from core.renamer import to_ascii

logger = get_logger()

def _format_time(seconds: int) -> str:
    """Wandelt Sekunden in MM:SS um (z.B. 195 -> 03:15)."""
    mins = seconds // 60
    secs = seconds % 60
    return f"{mins:02d}:{secs:02d}"

def _format_bitrate(tracks: list) -> str:
    """Durchschnittliche Bitrate über die Spielzeit, bei FLAC zusätzlich die Bittiefe."""
    weights = [track['duration_sec'] or 1 for track in tracks]
    kbps = round(sum(t['bitrate_kbps'] * w for t, w in zip(tracks, weights)) / sum(weights))
    depths = sorted({track['bit_depth'] for track in tracks if track['bit_depth']})
    if not depths:
        return f"{kbps} kbps"
    return f"{'/'.join(map(str, depths))} bit / {kbps} kbps (Lossless)"

def _read_template(path: str) -> str:
    """Liest UTF-8 oder, wie bei klassischen NFOs üblich, CP437."""
    with open(path, 'rb') as f:
        raw = f.read()
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        text = raw.decode('cp437')
    return text.replace('\r\n', '\n')

def _fit(text: str, align: str, width: str) -> str:
    """Bringt einen Wert auf exakt die gewünschte Breite. Ohne Breite bleibt er, wie er ist."""
    return f"{text[:int(width)]:{align or '<'}{int(width)}}" if width else text

def _track_lines(tracks: list, width: int) -> list:
    """Baut die Tracklist, alle Zeiten stehen in derselben Spalte."""
    rows = []
    for track in tracks:
        num = track['track_num']
        if track.get('multi_disc'):
            num = f"{track['disc_num']}{num}"
        rows.append((f"    {num}. {to_ascii(track['artist'])} - {to_ascii(track['title'])}",
                     f" [{_format_time(track['duration_sec'])}]"))
    time_width = max(len(time) for _, time in rows)
    # Ohne feste Breite richtet sich die Spalte nach dem längsten Titel
    text_width = max(width - time_width, 0) if width else max(50, *(len(text) for text, _ in rows))
    return [f"{text[:text_width]:<{text_width}}{time:>{time_width}}" for text, time in rows]

def _render(template: str, values: dict, tracks: list) -> str:
    """Ersetzt nur bekannte Platzhalter. Alles andere, auch { } in der ASCII-Art, bleibt unverändert."""
    names = '|'.join(values)
    placeholder = re.compile(r'\{(' + names + r')(?::([<>^]?)([0-9]+))?\}')
    tracklist = re.compile(r'\{tracklist_formatted(?::([0-9]+))?\}')

    lines = []
    for line in template.split('\n'):
        match = tracklist.search(line)
        # Erst die Vorlage füllen, dann die Tracks einsetzen: Titel mit "{artist}" bleiben so Text
        parts = [line[:match.start()], line[match.end():]] if match else [line]
        parts = [placeholder.sub(lambda m: _fit(values[m[1]], m[2], m[3]), part) for part in parts]
        if match:
            lines += [parts[0] + row + parts[1] for row in _track_lines(tracks, int(match[1] or 0))]
        else:
            lines += parts
    return '\n'.join(lines)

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

    # 3. Daten für das Template packen
    values = {
        "artist": first_track.get('release_artist') or first_track['artist'],
        "album": first_track['album'],
        "genre": first_track['genre'],
        "year": first_track['year'],
        "label": label,
        "catalog": catalog,
        "source": source,
        "format": first_track['format'].upper(),
        "bitrate": _format_bitrate(parsed_tracks),
        "sample_rate": first_track['sample_rate'],
        "total_size_mb": total_size_mb,
        "total_duration_min": total_duration_min
    }
    values = {key: to_ascii(value) for key, value in values.items()}

    # 4. Template füllen und als Bytes schreiben, damit kein Zeichen unbemerkt verändert wird
    content = _render(_read_template(template_path), values, parsed_tracks)
    encoding = config.get('meta_files', {}).get('nfo_encoding', 'cp437')
    data = content.replace('\n', '\r\n').encode(encoding, errors='replace')
    if data.decode(encoding).replace('\r\n', '\n') != content:
        logger.warning(f"NFO: Das Template enthält Zeichen, die es in {encoding} nicht gibt. Sie wurden durch '?' ersetzt.")

    with open(nfo_path, 'wb') as nfo_file:
        nfo_file.write(data)

    logger.info(f"NFO erfolgreich generiert: {os.path.basename(nfo_path)}")
