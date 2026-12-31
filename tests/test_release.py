"""Tests für den Release-Ablauf. Laufen offline mit künstlich erzeugten Audio-Dateien."""
import contextlib
import io
import logging
import os
import re
import struct
import sys
import tempfile
import unittest
from unittest import mock

import yaml
from mutagen.easyid3 import EasyID3
from mutagen.flac import FLAC

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import main
from core import config_loader, discogs_lookup, metadata_lookup, nfo_builder, release_engine, tag_report, web_query
from core.title_match import is_same_release
from core.renamer import clean_scene_string, get_main_artist


def make_mp3(path, frames=50, **tags):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write((b'\xff\xfb\x90\x00' + b'\0' * 413) * frames)
    if tags:
        id3 = EasyID3()
        for key, value in tags.items():
            id3[key] = value
        id3.save(path)


def make_flac(path, **tags):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fields = (44100 << 44) | (1 << 41) | (15 << 36) | 441000
    info = struct.pack('>HH', 4096, 4096) + b'\0' * 6 + fields.to_bytes(8, 'big') + b'\0' * 16
    with open(path, 'wb') as f:
        f.write(b'fLaC\x80\0\0\x22' + info)
    flac = FLAC(path)
    for key, value in tags.items():
        flac[key] = value
    flac.save()


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        # Simulierte Fehler sollen im Testlauf nicht wie echte aussehen
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = os.path.join(tmp.name, 'album')
        self.out = os.path.join(tmp.name, 'out')
        os.makedirs(self.src)
        config = {'general': {'output_dir': self.out, 'group_name': 'GRP'}}
        patcher = mock.patch.object(config_loader, '_config_cache', config)
        patcher.start()
        self.addCleanup(patcher.stop)

    def path(self, *parts):
        return os.path.join(self.src, *parts)

    def run_release(self, src=None, **kwargs):
        """Startet ein Release und gibt (Ordnername, Audio-Dateien) zurück."""
        before = set(os.listdir(self.out)) if os.path.isdir(self.out) else set()
        release_engine.process_music_release(src or self.src, **kwargs)
        (name,) = set(os.listdir(self.out)) - before
        files = sorted(os.listdir(os.path.join(self.out, name)))
        return name, [f for f in files if f.endswith(('.mp3', '.flac'))]

    def read(self, name, ext):
        with open(os.path.join(self.out, name, name + ext), encoding='utf-8') as f:
            return f.read()

    # --- Datenverlust ---
    def test_untagged_files_do_not_overwrite_each_other(self):
        for i in (1, 2, 3):
            make_mp3(self.path(f'Track{i}.mp3'), frames=50 + i)
        name, files = self.run_release()
        self.assertEqual(len(files), 3)
        self.assertEqual(self.read(name, '.sfv').count('.mp3'), 3)

    def test_identical_tags_get_unique_names(self):
        for i in (1, 2):
            make_mp3(self.path(f'{i}.mp3'), title='A', artist='X', album='Y', tracknumber='1')
        self.assertEqual(self.run_release()[1], ['01-x_-_a.mp3', '01-x_-_a_2.mp3'])

    def test_unreadable_file_aborts_and_keeps_source(self):
        make_mp3(self.path('1.mp3'), title='A', artist='X', album='Y', tracknumber='1')
        with open(self.path('2.mp3'), 'w') as f:
            f.write('kaputt')
        with self.assertRaises(ValueError):
            self.run_release(delete_source=True)
        self.assertEqual(sorted(os.listdir(self.src)), ['1.mp3', '2.mp3'])
        self.assertFalse(os.path.exists(self.out))

    def test_delete_keeps_other_files(self):
        make_mp3(self.path('1.mp3'), title='A', artist='X', album='Y')
        with open(self.path('booklet.pdf'), 'w') as f:
            f.write('x')
        self.run_release(delete_source=True)
        self.assertEqual(os.listdir(self.src), ['booklet.pdf'])

    def test_delete_removes_empty_folder(self):
        make_mp3(self.path('1.mp3'), title='A', artist='X', album='Y')
        self.run_release(delete_source=True)
        self.assertFalse(os.path.exists(self.src))

    def test_delete_refused_when_copy_differs(self):
        make_mp3(self.path('1.mp3'), title='A', artist='X', album='Y')

        def broken_copy(_src, dst):
            with open(dst, 'wb') as f:
                f.write(b'x')

        with mock.patch.object(release_engine.shutil, 'copy2', broken_copy):
            with self.assertRaises(RuntimeError):
                self.run_release(delete_source=True)
        self.assertEqual(os.listdir(self.src), ['1.mp3'])

    def test_failure_leaves_no_partial_release(self):
        make_mp3(self.path('1.mp3'), title='A', artist='X', album='Y')
        with mock.patch.object(release_engine, 'create_nfo', side_effect=OSError('voll')):
            with self.assertRaises(OSError):
                self.run_release(delete_source=True)
        self.assertEqual(os.listdir(self.out), [])
        self.assertEqual(os.listdir(self.src), ['1.mp3'])

    def test_existing_release_is_not_touched(self):
        make_mp3(self.path('1.mp3'), title='A', artist='X', album='Y')
        name, files = self.run_release()
        with self.assertRaises(FileExistsError):
            release_engine.process_music_release(self.src)
        self.assertIn(files[0], os.listdir(os.path.join(self.out, name)))

    # --- Namen ---
    def test_names_are_plain_ascii(self):
        cases = {
            'Tést': 'Test', 'Süß': 'Suess', 'Su\u0308d': 'Sued', 'Ærø': 'Aero',
            'Кино': 'Kino', 'A:B?*"<>|C': 'ABC', '???': 'Unknown', '-_x_-': 'x',
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(clean_scene_string(raw), expected)
        for raw in ('Привет', '東京', 'Ελλάδα', 'Łódź', '“Zitat” – …', 'I\u0307'):
            with self.subTest(raw=raw):
                self.assertRegex(clean_scene_string(raw), r'^[A-Za-z0-9_.()-]+$')

    def test_all_output_names_are_windows_safe(self):
        make_mp3(self.path('1.mp3'), title='Où: ça?', artist='Мумий Тролль', album='Ñu "X"', tracknumber='A:1')
        name, _ = self.run_release()
        for entry in [name] + os.listdir(os.path.join(self.out, name)):
            self.assertTrue(re.fullmatch(r'[A-Za-z0-9_.()-]+', entry), entry)

    # --- Sampler, Doppel-CD, Tags ---
    def test_feat_is_not_a_sampler(self):
        make_mp3(self.path('1.mp3'), title='A', artist='X feat. Y', album='Alb', tracknumber='1')
        make_mp3(self.path('2.mp3'), title='B', artist='X', album='Alb', tracknumber='2')
        self.assertTrue(self.run_release()[0].startswith('X-Alb-'))

    def test_main_artist(self):
        for raw in ('X feat. Y', 'X ft Y', 'X (Featuring Y)', 'X [feat. Y]'):
            self.assertEqual(get_main_artist(raw), 'X')
        for raw in ('Daft Punk', 'Little Feat', 'Defeater'):
            self.assertEqual(get_main_artist(raw), raw)

    def test_different_artists_are_a_sampler(self):
        make_mp3(self.path('1.mp3'), title='A', artist='X', album='Alb', tracknumber='1')
        make_mp3(self.path('2.mp3'), title='B', artist='Z', album='Alb', tracknumber='2')
        name, _ = self.run_release()
        self.assertTrue(name.startswith('VA-Alb-'))
        self.assertIn('Various Artists', self.read(name, '.nfo'))

    def test_album_artist_wins(self):
        for i, artist in enumerate(('X', 'X & Z'), 1):
            make_flac(self.path(f'{i}.flac'), title='A', artist=artist, albumartist='X', album='Alb', tracknumber=str(i))
        self.assertTrue(self.run_release()[0].startswith('X-Alb-'))

    def test_two_discs_stay_in_order(self):
        for disc in '12':
            for track in '12':
                make_mp3(self.path(f'{track}-{disc}.mp3'), title=f'D{disc}T{track}', artist='X', album='Alb',
                         tracknumber=track, discnumber=f'{disc}/2')
        name, files = self.run_release()
        expected = ['101-x_-_d1t1.mp3', '102-x_-_d1t2.mp3', '201-x_-_d2t1.mp3', '202-x_-_d2t2.mp3']
        self.assertEqual(files, expected)
        self.assertEqual([l for l in self.read(name, '.m3u').splitlines() if l[0] != '#'], expected)

    def test_flac_label_and_catalog_in_nfo(self):
        make_flac(self.path('1.flac'), title='A', artist='X', album='Alb', label='MeinLabel', catalognumber='CAT1')
        nfo = self.read(self.run_release()[0], '.nfo')
        self.assertIn('MeinLabel', nfo)
        self.assertIn('CAT1', nfo)

    # --- NFO ---
    def use_template(self, raw):
        path = os.path.join(os.path.dirname(self.src), 'template.nfo')
        with open(path, 'wb') as f:
            f.write(raw)
        config_loader._config_cache['meta_files'] = {'nfo_template_path': path}

    def read_bytes(self, name):
        with open(os.path.join(self.out, name, name + '.nfo'), 'rb') as f:
            return f.read()

    def test_nfo_and_playlist_are_transliterated(self):
        make_flac(self.path('1.flac'), title='Süß & é', artist='Fünf Freunde', album='Größe', tracknumber='1')
        name, _ = self.run_release()
        for ext in ('.nfo', '.m3u'):
            self.assertIn('Fuenf Freunde - Suess & e', self.read(name, ext))
        self.assertIn('Groesse', self.read(name, '.nfo'))

    def test_real_bitrate_and_sample_rate(self):
        make_flac(self.path('1.flac'), title='A', artist='X', album='Y')
        nfo = self.read(self.run_release()[0], '.nfo')
        self.assertRegex(nfo, r'BITRATE\.+: 16 bit / [0-9]+ kbps \(Lossless\)')
        self.assertIn(': 44.1 kHz', nfo)

    def test_bitrate_is_weighted_average(self):
        tracks = [{'duration_sec': 300, 'bitrate_kbps': 900, 'bit_depth': 24},
                  {'duration_sec': 100, 'bitrate_kbps': 500, 'bit_depth': 16}]
        self.assertEqual(nfo_builder._format_bitrate(tracks), '16/24 bit / 800 kbps (Lossless)')
        self.assertEqual(nfo_builder._format_bitrate([{'duration_sec': 0, 'bitrate_kbps': 320, 'bit_depth': None}]),
                         '320 kbps')

    def test_template_art_is_copied_exactly(self):
        art = '  \u2591\u2592\u2593\u2588  {x} {} }{  /\\  %s  \n\n   \u2554\u2550\u2557   \n'
        make_mp3(self.path('1.mp3'), title='A', artist='X', album='Y')
        for encoding in ('utf-8', 'cp437'):
            for newline in ('\n', '\r\n'):
                with self.subTest(encoding=encoding, newline=newline):
                    self.use_template(art.replace('\n', newline).encode(encoding))
                    name, _ = self.run_release()
                    self.assertEqual(self.read_bytes(name), art.replace('\n', '\r\n').encode('cp437'))
                    release_engine.shutil.rmtree(os.path.join(self.out, name))

    def test_frame_stays_aligned(self):
        make_mp3(self.path('1.mp3'), title='Kurz', artist='X', album='Y', tracknumber='1')
        make_mp3(self.path('2.mp3'), title='{artist} ' + 'lang ' * 30, artist='X', album='Y', tracknumber='2')
        self.use_template('|{artist:40}|\n|{album:^40}|\n|{tracklist_formatted:40}|'.encode())
        lines = self.read_bytes(self.run_release()[0]).decode('ascii').split('\r\n')
        self.assertEqual([len(l) for l in lines], [42] * 4)
        self.assertTrue(all(l.endswith('[00:01]|') for l in lines[2:]), lines)
        self.assertIn('{artist}', lines[3])

    def test_times_line_up_without_fixed_width(self):
        make_mp3(self.path('1.mp3'), title='Kurz', artist='X', album='Y', tracknumber='1')
        make_mp3(self.path('2.mp3'), title='lang ' * 20, artist='X', album='Y', tracknumber='2')
        lines = [l for l in self.read(self.run_release()[0], '.nfo').splitlines() if l.endswith('[00:01]')]
        self.assertEqual(len(lines), 2)
        self.assertEqual(len({len(l) for l in lines}), 1)

    # --- MusicBrainz ---
    @staticmethod
    def mb_release(label, catalog, title='Alb', artist='X', count=1, date='2001-05-01'):
        return {'title': title, 'track-count': count, 'date': date, 'artist-credit': [{'name': artist}],
                'label-info': [{'catalog-number': catalog, 'label': {'name': label}}]}

    def lookup(self, answer, enabled=True, **tags):
        """Release mit simulierter API-Antwort. Gibt (NFO-Text, Mock) zurück."""
        make_flac(self.path('1.flac'), **{'title': 'A', 'artist': 'X', 'album': 'Alb', 'date': '2001', **tags})
        config_loader._config_cache['musicbrainz'] = {'enabled': enabled}
        with mock.patch.object(metadata_lookup, '_query', **answer) as query:
            name, _ = self.run_release()
        return self.read(name, '.nfo'), query

    def test_lookup_fills_missing_values(self):
        releases = [self.mb_release('Lbl', 'C1'), self.mb_release('Lbl', 'C1'),
                    self.mb_release('Falsch', 'F1', count=9), self.mb_release('Falsch', 'F2', artist='Z'),
                    self.mb_release('Falsch', 'F3', date='1999')]
        nfo, _ = self.lookup({'return_value': {'releases': releases}})
        self.assertRegex(nfo, r'LABEL\.+: Lbl')
        self.assertRegex(nfo, r'CATALOG\.NR\.: C1')

    def test_lookup_keeps_na_when_ambiguous(self):
        nfo, _ = self.lookup({'return_value': {'releases': [self.mb_release('Lbl', 'C1'), self.mb_release('Lbl', 'C2')]}})
        self.assertRegex(nfo, r'LABEL\.+: Lbl')
        self.assertRegex(nfo, r'CATALOG\.NR\.: N/A')

    def test_lookup_prefers_matching_medium(self):
        config_loader._config_cache['scene_rules'] = {'default_source': 'CD'}
        releases = [{**self.mb_release('Lbl', 'CD1'), 'media': [{'format': 'CD'}]},
                    {**self.mb_release('Lbl', 'LP1'), 'media': [{'format': '12" Vinyl'}]}]
        nfo, _ = self.lookup({'return_value': {'releases': releases}})
        self.assertRegex(nfo, r'CATALOG\.NR\.: CD1')

    def test_lookup_uses_tagged_release_id(self):
        nfo, query = self.lookup({'return_value': self.mb_release('Lbl', 'C1')}, musicbrainz_albumid='abc-123')
        self.assertTrue(query.call_args.args[0].endswith('/release/abc-123'))
        self.assertIn('C1', nfo)

    def test_lookup_failure_does_not_stop_release(self):
        nfo, _ = self.lookup({'side_effect': metadata_lookup.requests.ConnectionError('offline')})
        self.assertRegex(nfo, r'LABEL\.+: N/A')

    def test_cd_is_found_by_track_lengths(self):
        config_loader._config_cache['scene_rules'] = {'default_source': 'CD'}
        # Der Test-Track ist exakt 10 s lang: 750 Sektoren ab 150
        exact = {'media': [{'format': 'CD', 'discs': [{'offsets': [150], 'sectors': 900}]}]}
        near = {'media': [{'format': 'CD', 'discs': [{'offsets': [150], 'sectors': 905}]}]}
        genres = {'release-group': {'genres': [{'name': 'pop', 'count': 1}, {'name': 'hip hop', 'count': 5}]}}
        releases = [{**self.mb_release('Lbl', 'NAH'), **near}, {**self.mb_release('Lbl', 'EXAKT'), **exact, **genres}]
        nfo, query = self.lookup({'return_value': {'releases': releases}}, tracknumber='1')
        self.assertTrue(query.call_args.args[0].endswith('discid/-?toc=1+1+900+150'))
        query.assert_called_once()
        self.assertRegex(nfo, r'CATALOG\.NR\.: EXAKT')
        self.assertRegex(nfo, r'GENRE\.+: Hip Hop')

    def test_foreign_disc_with_similar_lengths_is_ignored(self):
        config_loader._config_cache['scene_rules'] = {'default_source': 'CD'}
        answers = [{'releases': [self.mb_release('Falsch', 'F1', title='Anderes')]}, {'releases': []}]
        nfo, query = self.lookup({'side_effect': answers}, tracknumber='1')
        self.assertEqual(query.call_count, 2)
        self.assertRegex(nfo, r'LABEL\.+: N/A')

    def test_genre_is_fetched_after_text_search(self):
        release = {**self.mb_release('Lbl', 'C1'), 'release-group': {'id': 'rg1'}}
        nfo, _ = self.lookup({'side_effect': [{'releases': [release]}, {'genres': [{'name': 'rock', 'count': 2}]}]})
        self.assertRegex(nfo, r'GENRE\.+: Rock')

    def test_country_is_preferred(self):
        releases = [{'country': 'DE', 'id': 1}, {'country': 'US', 'id': 2}]
        self.assertEqual(metadata_lookup._narrow(releases, 'CD', '2001', 'US'), releases[1:])
        self.assertEqual(metadata_lookup._narrow(releases, 'CD', '2001', 'FR'), releases)

    def test_manual_values_win(self):
        make_flac(self.path('1.flac'), title='A', artist='X', album='Alb', label='Tag')
        name, _ = self.run_release(overrides={'label': 'Hand', 'catalog': 'H1', 'genre': None})
        nfo = self.read(name, '.nfo')
        self.assertRegex(nfo, r'LABEL\.+: Hand')
        self.assertRegex(nfo, r'CATALOG\.NR\.: H1')

    def test_sfv_comment_comes_from_config(self):
        make_mp3(self.path('1.mp3'), title='A', artist='X', album='Y')
        for comment, expected in (('', []), ('Gr\u00fc\u00dfe', ['; Gruesse']), (None, [])):
            config_loader._config_cache['meta_files'] = {'sfv_comment': comment}
            name, _ = self.run_release()
            lines = self.read(name, '.sfv').splitlines()
            self.assertEqual([l for l in lines if l.startswith(';')], expected)
            release_engine.shutil.rmtree(self.out)

    def test_query_retries_when_server_is_busy(self):
        busy, ok = mock.Mock(status_code=503, headers={'Retry-After': '1'}), mock.Mock(status_code=200)
        ok.json.return_value = {'releases': []}
        with mock.patch.object(web_query.time, 'sleep'), mock.patch.object(web_query.requests, 'get') as get:
            get.side_effect = [busy, web_query.requests.ConnectionError('weg'), ok]
            self.assertEqual(web_query.get_json('Test', 'url', {}), {'releases': []})
            get.side_effect = [busy] * web_query.MAX_TRIES
            with self.assertRaises(web_query.requests.RequestException):
                web_query.get_json('Test', 'url', {})

    # --- Discogs ---
    def discogs(self, results, details=None, mb=None, **tags):
        """Release mit simulierter Discogs-Antwort. Gibt (NFO-Text, Discogs-Mock, MusicBrainz-Mock) zurück."""
        config_loader._config_cache['discogs'] = {'token': 'geheim'}

        def answer(url, _params, _token):
            if url == discogs_lookup.SEARCH_URL:
                if isinstance(results, Exception):
                    raise results
                return {'results': results}
            return details[int(url.rsplit('/', 1)[1])]

        with mock.patch.object(discogs_lookup, '_query', side_effect=answer) as query:
            nfo, mb_query = self.lookup({'return_value': {'releases': mb or []}}, **tags)
        return nfo, query, mb_query

    @staticmethod
    def dc_release(label, catno, count=1):
        return {'labels': [{'name': label, 'catno': catno}], 'genres': ['Rock', 'Pop'],
                'tracklist': [{'type_': 'heading'}] + [{'type_': 'track'}] * count}

    def test_discogs_fills_everything_without_musicbrainz(self):
        results = [{'id': 1, 'title': 'X (2) - Alb', 'year': '2001'}, {'id': 2, 'title': 'X - Alb', 'year': '2001'},
                   {'id': 3, 'title': 'X - Alb Remixes', 'year': '2001'}, {'id': 4, 'title': 'X - Alb', 'year': '1990'}]
        details = {1: self.dc_release('Lbl (3)', 'D1'), 2: self.dc_release('Falsch', 'F1', count=9)}
        nfo, _, mb_query = self.discogs(results, details)
        self.assertRegex(nfo, r'LABEL\.+: Lbl\r?\n')
        self.assertRegex(nfo, r'CATALOG\.NR\.: D1')
        self.assertRegex(nfo, r'GENRE\.+: Rock')
        mb_query.assert_not_called()

    def test_musicbrainz_fills_what_discogs_left_open(self):
        results = [{'id': 1, 'title': 'X - Alb'}, {'id': 2, 'title': 'X - Alb'}]
        details = {1: self.dc_release('Lbl', 'D1'), 2: self.dc_release('Lbl', 'D2')}
        nfo, _, _ = self.discogs(results, details, mb=[self.mb_release('Anders', 'D2')])
        self.assertRegex(nfo, r'LABEL\.+: Lbl')
        self.assertRegex(nfo, r'CATALOG\.NR\.: D2')

    def test_invalid_discogs_token_falls_back_to_musicbrainz(self):
        error = web_query.requests.HTTPError('401', response=mock.Mock(status_code=401))
        nfo, _, _ = self.discogs(error, mb=[self.mb_release('Lbl', 'C1')])
        self.assertRegex(nfo, r'LABEL\.+: Lbl')

    def test_discogs_searches_by_barcode(self):
        _, query, _ = self.discogs([{'id': 1, 'title': 'x'}], {1: self.dc_release('Lbl', 'D1')}, barcode='0724')
        self.assertEqual(query.call_args_list[0].args[1]['barcode'], '0724')

    def test_radio_play_is_found_without_episode_and_artist(self):
        results = [{'id': 1, 'title': 'Enid Blyton - F\u00fcnf Freunde Und Die Spur Der Diebe'},
                   {'id': 2, 'title': 'Enid Blyton - F\u00fcnf Freunde Und Die Spur Der Wölfe'}]
        # Echte Angaben von discogs.com/release/38070366
        details = {1: {'labels': [{'name': 'Europa', 'catno': '19958 44004 2'},
                                  {'name': 'Sony Music', 'catno': '19958 44004 2'}],
                       'genres': ['Non-Music', "Children's"], 'styles': ['Radioplay'], 'tracklist': []}}
        nfo, query, _ = self.discogs(results, details, artist='F\u00fcnf Freunde',
                                     album='Folge 172: und die Spur der Diebe')
        self.assertEqual(query.call_args_list[1].args[1]['q'], 'F\u00fcnf Freunde und die Spur der Diebe')
        self.assertRegex(nfo, r'LABEL\.+: Europa / Sony Music')
        self.assertRegex(nfo, r'CATALOG\.NR\.: 19958 44004 2')
        self.assertRegex(nfo, r'GENRE\.+: Radioplay')

    def test_relaxed_match_rejects_wrong_releases(self):
        tags = ('F\u00fcnf Freunde', 'Folge 172: und die Spur der Diebe')
        for title, credit, expected in (
                ('F\u00fcnf Freunde Und Die Spur Der Diebe', 'Enid Blyton', True),
                ('F\u00fcnf Freunde (172) Und Die Spur Der Diebe', 'Enid Blyton', True),
                ('Folge 172: Und Die Spur Der Diebe', 'F\u00fcnf Freunde', True),
                ('F\u00fcnf Freunde Folge 17: Und Die Spur Der Diebe', 'Enid Blyton', False),
                ('F\u00fcnf Freunde Und Die Spur Der Diebe 2', 'Enid Blyton', False),
                ('Und Die Spur Der Diebe', 'Jemand Anders', False),
                ('F\u00fcnf Freunde', 'Enid Blyton', False)):
            with self.subTest(title=title):
                self.assertEqual(is_same_release(title, credit, *tags), expected)
        # Nur "Folge 3" als Album: ohne Nummer wäre jede Folge ein Treffer
        self.assertFalse(is_same_release('X Folge 4', 'Y', 'X', 'Folge 3'))
        self.assertFalse(is_same_release('X', 'Y', 'X', 'Folge 3'))
        self.assertTrue(is_same_release('X Folge 3', 'Y', 'X', 'Folge 3'))

    def test_relaxed_match_accepts_odd_tags(self):
        for artist, album in (('F\u00fcnf Freunde', 'F\u00fcnf Freunde - Folge 172: und die Spur der Diebe'),
                              ('F\u00fcnf Freunde', '172/und die Spur der Diebe'),
                              ('Enid Blyton', 'F\u00fcnf Freunde 172: und die Spur der Diebe'.replace(' 172:', '')),
                              ('F\u00fcnf Freunde, Enid Blyton', 'Folge 172: und die Spur der Diebe')):
            with self.subTest(artist=artist, album=album):
                self.assertTrue(is_same_release('F\u00fcnf Freunde Und Die Spur Der Diebe', 'Enid Blyton', artist, album))

    def test_wrong_source_still_finds_the_cd(self):
        """Mit Source WEB liefert der Format-Filter nichts, die lockere Suche aber die CD."""
        config_loader._config_cache['discogs'] = {'token': 'geheim'}
        make_flac(self.path('1.flac'), title='A', artist='X', album='Alb')
        hit = {'id': 1, 'title': 'X - Alb', 'format': ['CD', 'Album']}

        def answer(url, params, _token):
            if url != discogs_lookup.SEARCH_URL:
                return self.dc_release('Lbl', 'D1')
            return {'results': [] if params.get('format') == 'File' else [hit]}

        logging.disable(logging.NOTSET)
        with mock.patch.object(discogs_lookup, '_query', side_effect=answer), self.assertLogs('Releaser') as log:
            name, _ = self.run_release()
        self.assertIn('D1', self.read(name, '.nfo'))
        self.assertIn('nur als CD', '\n'.join(log.output))
        self.assertIn("format='File'", '\n'.join(log.output))
        self.assertNotIn('geheim', '\n'.join(log.output))

    def test_similar_hits_are_suggested_but_not_used(self):
        logging.disable(logging.NOTSET)
        with self.assertLogs('Releaser') as log:
            nfo, _, _ = self.discogs([{'id': 77, 'title': 'X - Alb Remixes'}])
        self.assertIn('--discogs 77', '\n'.join(log.output))
        self.assertRegex(nfo, r'LABEL\.+: N/A')

    def test_check_creates_and_deletes_nothing(self):
        make_mp3(self.path('1.mp3'), title='A', artist='X', album='Y')
        release_engine.process_music_release(self.src, delete_source=True, check_only=True)
        self.assertFalse(os.path.exists(self.out))
        self.assertEqual(os.listdir(self.src), ['1.mp3'])

    def test_tag_problems_are_reported(self):
        make_mp3(self.path('1.mp3'), title='A', artist='X', album='F\u00c3\u00bcnf', tracknumber='1', date='2001')
        make_mp3(self.path('2.mp3'), artist='X', album='Y', tracknumber='4', date='2001')
        tracks = [release_engine.parse_audio_file(self.path(f)) for f in ('1.mp3', '2.mp3')]
        text = '\n'.join(tag_report.find_problems(tracks))
        for part in ('Titel fehlt in 1 von 2, z.B. 2.mp3', 'Verschiedene Album-Tags', '1, 4', 'Falscher Zeichensatz'):
            self.assertIn(part, text)
        self.assertNotIn('Jahr', text)
        self.assertEqual(tag_report.find_problems(tracks[:1]), ['Falscher Zeichensatz im Tag: F\u00c3\u00bcnf'])

    def test_discogs_link(self):
        for text in ('38070366', 'https://www.discogs.com/release/38070366', 'r38070366',
                     'https://www.discogs.com/de/release/38070366-Enid-Blyton-F%C3%BCnf-Freunde'):
            self.assertEqual(discogs_lookup.parse_release_id(text), '38070366')
        for text in ('https://www.discogs.com/master/123', 'https://example.com/release/1', 'abc'):
            with self.assertRaises(ValueError):
                discogs_lookup.parse_release_id(text)
        config_loader._config_cache['discogs'] = {'token': 'geheim'}
        make_mp3(self.path('1.mp3'), title='A', artist='X', album='Ganz anders')
        with mock.patch.object(discogs_lookup, '_query', return_value=self.dc_release('Lbl', 'D1')) as query:
            name, _ = self.run_release(overrides={'discogs_id': '5'})
        query.assert_called_once_with(discogs_lookup.RELEASE_URL + '5', {}, 'geheim')
        self.assertIn('D1', self.read(name, '.nfo'))

    def test_discogs_token_is_not_in_the_url(self):
        with mock.patch.object(web_query.requests, 'get') as get:
            get.return_value.status_code = 200
            discogs_lookup._query('https://example.invalid', {'a': 'b'}, 'geheim')
        self.assertNotIn('geheim', str(get.call_args.args) + str(get.call_args.kwargs['params']))
        self.assertEqual(get.call_args.kwargs['headers']['Authorization'], 'Discogs token=geheim')

    def test_local_config_overrides_and_is_ignored_by_git(self):
        base = os.path.join(os.path.dirname(self.src), 'project')
        os.makedirs(os.path.join(base, 'config'))
        for name, text in (('config.example.yml', 'discogs: {token: "", x: 1}\nftp: {port: 22}'),
                           ('config.local.yml', 'discogs: {token: abc}')):
            with open(os.path.join(base, 'config', name), 'w', encoding='utf-8') as f:
                f.write(text)
        with mock.patch.object(config_loader, 'BASE_DIR', base), mock.patch.object(config_loader, '_config_cache', None):
            self.assertEqual(config_loader.load_config(), {'discogs': {'token': 'abc', 'x': 1}, 'ftp': {'port': 22}})
        with open(os.path.join(config_loader.BASE_DIR, '.gitignore'), encoding='utf-8') as f:
            self.assertIn('/config/*.yml', f.read().splitlines())

    def test_lookup_not_used_when_disabled_or_tagged(self):
        _, query = self.lookup({'return_value': {}}, enabled=False)
        query.assert_not_called()
        release_engine.shutil.rmtree(self.out)
        nfo, query = self.lookup({'return_value': {}}, label='Eigenes', catalognumber='E1', genre='Rock')
        query.assert_not_called()
        self.assertIn('Eigenes', nfo)

    def test_lookup_reports_what_it_searches(self):
        logging.disable(logging.NOTSET)
        with self.assertLogs('Releaser', 'INFO') as log:
            self.lookup({'return_value': {'releases': [self.mb_release('Lbl', 'C1', title='Anderes')]}})
        text = '\n'.join(log.output)
        self.assertIn("Artist 'X', Album 'Alb'", text)
        self.assertIn("1 Treffer, z.B. 'Anderes'", text)
        with self.assertLogs('Releaser', 'INFO') as log:
            release_engine.shutil.rmtree(self.out)
            self.lookup({'return_value': {}}, enabled=False)
        self.assertIn('Nachschlagen ist aus', '\n'.join(log.output))

    # --- Start ---
    def test_works_from_other_directory(self):
        make_mp3(self.path('1.mp3'), title='A', artist='X', album='Y')
        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(tempfile.gettempdir())
        self.assertIn('TRACKLIST', self.read(self.run_release()[0], '.nfo'))

    def test_batch_lists_incomplete_and_failed_albums(self):
        make_mp3(self.path('voll', '1.mp3'), title='A', artist='X', album='V', genre='Rock',
                 organization='L', catalognumber='C')
        make_mp3(self.path('halb', '1.mp3'), title='A', artist='X', album='H', genre='Rock')
        os.makedirs(self.path('kaputt'))
        with open(self.path('kaputt', '1.mp3'), 'w') as f:
            f.write('x')
        logging.disable(logging.NOTSET)
        with mock.patch.object(main, 'setup_logger', return_value=logging.getLogger('Releaser')), \
                mock.patch.object(sys, 'argv', ['main.py', '-b', '-i', self.src]), \
                self.assertLogs('Releaser') as log, self.assertRaises(SystemExit):
            main.main()
        summary = '\n'.join(log.output).split('Batch abgeschlossen')[1]
        self.assertIn('halb: Label, Katalognummer fehlt', summary)
        self.assertIn('kaputt', summary.split('Fehlgeschlagen (1)')[1])
        self.assertNotIn('voll:', summary)

    def test_batch_skips_output_and_reports_failure(self):
        config_loader._config_cache['general']['output_dir'] = self.path('out')
        make_mp3(self.path('ok', '1.mp3'), title='A', artist='X', album='Y')
        make_mp3(self.path('out', 'alt', '1.mp3'), title='B', artist='X', album='Z')
        with mock.patch.object(main, 'process_music_release') as process, \
                mock.patch.object(main, 'setup_logger'), \
                mock.patch.object(sys, 'argv', ['main.py', '-b', '-i', self.src]), \
                contextlib.redirect_stdout(io.StringIO()):
            main.main()
            self.assertEqual([c.args[0] for c in process.call_args_list], [self.path('ok')])
            process.side_effect = ValueError('kaputt')
            with self.assertRaises(SystemExit):
                main.main()

    def test_announce_is_off_by_default(self):
        with open(os.path.join(config_loader.BASE_DIR, 'config', config_loader.EXAMPLE_CONFIG), encoding='utf-8') as f:
            self.assertFalse(yaml.safe_load(f)['announce']['global_enable'])


if __name__ == '__main__':
    unittest.main()
