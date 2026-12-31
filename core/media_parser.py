import os
import re
from mutagen.mp3 import MP3
from mutagen.flac import FLAC
from mutagen.easyid3 import EasyID3
from core.logger import get_logger

logger = get_logger()

def _first_tag(audio, keys: tuple, default: str) -> str:
    """Liefert den ersten nicht-leeren Tag-Wert aus einer Liste möglicher Schlüssel."""
    for key in keys:
        for value in audio.get(key, []):
            value = str(value).strip()
            if value:
                return value
    return default

def _leading_number(text: str) -> int:
    """Holt die führende Zahl aus einem Tag ("1/12" -> 1), sonst 0."""
    match = re.match(r'\s*([0-9]+)', text)
    return int(match.group(1)) if match else 0

def parse_audio_file(file_path: str) -> dict:
    """
    Liest die Metadaten (Tags) und technischen Details einer MP3- oder FLAC-Datei aus.
    Gibt ein Dictionary mit allen relevanten Infos für die NFO und das Renaming zurück.
    Wirft einen ValueError, wenn die Datei nicht gelesen werden kann.
    """
    stem = os.path.splitext(os.path.basename(file_path))[0]
    ext = os.path.splitext(file_path)[1].lower()
    data = {
        "filename": os.path.basename(file_path),
        "filepath": file_path,
        "track_num": "00",
        "disc_num": 1,
        "album_artist": "",
        "artist": "Unknown_Artist",
        "title": stem,
        "album": "Unknown_Album",
        "year": "0000",
        "genre": "N/A",
        "label": "N/A",
        "catalog": "N/A",
        "duration_sec": 0,
        "length": 0.0,
        "bitrate_kbps": 0,
        "bit_depth": None,
        "musicbrainz_id": "",
        "barcode": "",
        "discogs_id": "",
        "missing_tags": [],
        "sample_rate": "Unknown",
        "format": ext.strip('.') # 'mp3' oder 'flac'
    }

    try:
        if ext == ".mp3":
            audio = MP3(file_path, ID3=EasyID3)
        elif ext == ".flac":
            audio = FLAC(file_path)
            data["bit_depth"] = audio.info.bits_per_sample
        else:
            raise ValueError(f"Nicht unterstütztes Audio-Format: {ext}")

        data["duration_sec"] = int(audio.info.length)
        data["length"] = audio.info.length  # ungerundet, für die CD-Erkennung
        data["sample_rate"] = f"{audio.info.sample_rate / 1000:g} kHz"
        data["bitrate_kbps"] = audio.info.bitrate / 1000

        data["missing_tags"] = [name for name, keys in (
            ("Titel", ("title",)), ("Artist", ("artist",)), ("Album", ("album",)),
            ("Jahr", ("date", "year")), ("Tracknummer", ("tracknumber",))) if not _first_tag(audio, keys, "")]

        data["title"] = _first_tag(audio, ("title",), data["title"])
        data["artist"] = _first_tag(audio, ("artist",), data["artist"])
        data["album_artist"] = _first_tag(audio, ("albumartist", "album artist"), "")
        data["album"] = _first_tag(audio, ("album",), data["album"])
        data["genre"] = _first_tag(audio, ("genre",), data["genre"])
        # MP3: TPUB = "organization". Bei FLAC ist je nach Ripper auch "label" oder "publisher" üblich.
        data["label"] = _first_tag(audio, ("organization", "label", "publisher"), "N/A")
        data["catalog"] = _first_tag(audio, ("catalognumber", "labelno"), "N/A")

        discogs_id = _first_tag(audio, ("discogs_release_id",), "")
        data["discogs_id"] = discogs_id if discogs_id.isdecimal() else ""
        data["barcode"] = _first_tag(audio, ("barcode", "upc"), "")
        data["musicbrainz_id"] = _first_tag(audio, ("musicbrainz_albumid",), "")

        # Nur das Jahr (YYYY), auch bei Schreibweisen wie "01.02.2001"
        year = re.search(r'[0-9]{4}', _first_tag(audio, ("date", "year"), ""))
        if year:
            data["year"] = year.group(0)

        # Ohne Tracknummer-Tag hilft oft der Dateiname ("03 - Titel.mp3")
        track_num = _leading_number(_first_tag(audio, ("tracknumber",), ""))
        if not track_num:
            prefix = re.match(r'([0-9]{1,2})(?=[ ._-])', stem)
            track_num = int(prefix.group(1)) if prefix else 0
        data["track_num"] = f"{track_num:02d}"
        data["disc_num"] = _leading_number(_first_tag(audio, ("discnumber",), "")) or 1

    except Exception as e:
        raise ValueError(f"Datei nicht lesbar: '{file_path}': {e}") from e

    return data
