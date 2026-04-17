import os
from mutagen.mp3 import MP3
from mutagen.flac import FLAC
from mutagen.easyid3 import EasyID3
from core.logger import get_logger

logger = get_logger()

def parse_audio_file(file_path: str) -> dict:
    """
    Liest die Metadaten (Tags) und technischen Details einer MP3- oder FLAC-Datei aus.
    Gibt ein Dictionary mit allen relevanten Infos für die NFO und das Renaming zurück.
    """
    ext = os.path.splitext(file_path)[1].lower()
    data = {
        "filename": os.path.basename(file_path),
        "filepath": file_path,
        "track_num": "00",
        "artist": "Unknown_Artist",
        "title": "Unknown_Title",
        "album": "Unknown_Album",
        "year": "0000",
        "genre": "Unknown_Genre",
        "duration_sec": 0,
        "bitrate": "Unknown",
        "sample_rate": "Unknown",
        "format": ext.strip('.') # 'mp3' oder 'flac'
    }

    try:
        if ext == ".mp3":
            # MP3s nutzen ID3-Tags
            audio = MP3(file_path, ID3=EasyID3)
            data["duration_sec"] = int(audio.info.length)
            
            # Bitrate in kbps (CBR / VBR Erkennung ist komplexer, wir runden hier auf klassische Werte)
            bitrate_kbps = round(audio.info.bitrate / 1000)
            data["bitrate"] = f"{bitrate_kbps}kbps"
            data["sample_rate"] = f"{audio.info.sample_rate}Hz"
            
            # Tags (Mutagen gibt immer Listen zurück, wir nehmen das erste Element)
            data["title"] = audio.get("title", [data["title"]])[0]
            data["artist"] = audio.get("artist", [data["artist"]])[0]
            data["album"] = audio.get("album", [data["album"]])[0]
            data["year"] = audio.get("date", [data["year"]])[0][:4] # Nur das Jahr (YYYY)
            data["genre"] = audio.get("genre", [data["genre"]])[0]
            
            # Tracknummer sicher formatieren (z.B. "1/12" -> "01")
            track_raw = audio.get("tracknumber", ["00"])[0]
            data["track_num"] = track_raw.split("/")[0].zfill(2)

            # Für MP3 (ID3) - TPUB = Publisher/Label
            data["label"] = audio.get("organization", ["N/A"])[0] 
            data["catalog"] = audio.get("catalognumber", ["N/A"])[0] 

        elif ext == ".flac":
            # FLAC nutzt Vorbis Comments
            audio = FLAC(file_path)
            data["duration_sec"] = int(audio.info.length)
            data["bitrate"] = "Lossless"
            data["sample_rate"] = f"{audio.info.sample_rate}Hz"
            
            data["title"] = audio.get("title", [data["title"]])[0]
            data["artist"] = audio.get("artist", [data["artist"]])[0]
            data["album"] = audio.get("album", [data["album"]])[0]
            data["year"] = audio.get("date", [data["year"]])[0][:4]
            data["genre"] = audio.get("genre", [data["genre"]])[0]
            
            track_raw = audio.get("tracknumber", ["00"])[0]
            data["track_num"] = track_raw.split("/")[0].zfill(2)

        else:
            logger.warning(f"Nicht unterstütztes Audio-Format: {ext}")

    except Exception as e:
        logger.error(f"Fehler beim Parsen der Metadaten von '{file_path}': {e}")

    return data
