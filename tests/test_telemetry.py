"""
Run from the project folder:  python3 -m unittest discover -s tests
"""

import csv
import json
import os
import sys
import tempfile
import unittest
import xml.dom.minidom
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

sys.path[:0] = [str(Path(__file__).resolve().parent.parent), str(Path(__file__).resolve().parent)]

from export.hud_exporter import HudConfig, _ms_to_ass, build_hud_frames, burn_hud, write_ass  # noqa: E402
from model.flight_stats import FlightStats                          # noqa: E402
from model.telemetry_parser import TelemetryParser                  # noqa: E402
from service.config import Config, _app_data_dir                    # noqa: E402
from service.terrain_service import HagCalculator                   # noqa: E402
from synthetic_clip import sample, write_clip                       # noqa: E402
from view.main_window import MainWindow                             # noqa: E402
from viewmodel.telemetry_view_model import TelemetryViewModel       # noqa: E402

NAME = 'DJI_20260916120932_0001_D.MP4'


class TelemetryTests(unittest.TestCase):

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.clip = self.dir / NAME

    def write(self, count=600, **kw):
        options = dict(rel_alt=59.8, abs_alt=-44.372, vel=(-3.0, -4.0, 1.5),
                       attitude=(-14.8, 5.0, -110.6), gimbal=(-47.8, 156.8))
        options.update(kw)
        write_clip(self.clip, [sample(i, lat=-33.7 if i >= 60 else None, lon=151.1, **options)
                               for i in range(count)])

    def test_values(self):
        self.write()
        frames = TelemetryParser(10).parse(str(self.clip))
        self.assertEqual(len(frames), 100)                          # 10 s at 10 Hz
        first, last = frames[0], frames[-1]
        self.assertFalse(first.has_fix)
        self.assertAlmostEqual(last.latitude, -33.7, 7)
        self.assertAlmostEqual(last.longitude, 151.1, 7)
        self.assertAlmostEqual(last.rel_alt, 59.8, 2)
        self.assertAlmostEqual(last.abs_alt, -44.372, 3)
        self.assertAlmostEqual(last.speed_ms, 5.0, 4)
        self.assertAlmostEqual(last.climb_ms, -1.5, 4)
        self.assertAlmostEqual(last.track, 233.13, 2)
        self.assertAlmostEqual(last.heading, 249.4, 4)
        self.assertEqual((last.pitch, last.roll), (-14.8, 5.0))
        self.assertEqual((last.gimbal_pitch, last.gimbal_yaw), (-47.8, 156.8))
        self.assertEqual((last.iso, last.shutter, last.fnum, last.color_temp, last.lens),
                         (730, '1/667', 1.8, 6472, 'Wide'))
        self.assertAlmostEqual(last.video_time, 9.91, 2)

    def test_start_time_prefers_srt(self):
        self.write(60)
        self.assertEqual(TelemetryParser.start_time(str(self.clip)), datetime(2026, 9, 16, 12, 9, 32))
        self.clip.with_suffix('.SRT').write_text('1\n00:00:00,000 --> 00:00:00,016\n2026-09-16 12:09:32.603\n')
        self.assertEqual(TelemetryParser.start_time(str(self.clip)).microsecond, 603000)
        self.assertIsNone(TelemetryParser.start_time(str(self.dir / 'holiday.mp4')))

    def test_unusable_files(self):
        self.clip.write_bytes(b'\0\0\0\x10ftypisom\0\0\0\0')
        with self.assertRaisesRegex(ValueError, 'complete MP4'):
            TelemetryParser().parse(str(self.clip))
        write_clip(self.clip, [b'x'], tag=b'mp4a')
        with self.assertRaisesRegex(ValueError, 'No DJI telemetry'):
            TelemetryParser().parse(str(self.clip))

    def test_32_bit_chunk_offsets(self):
        write_clip(self.clip, [sample(i, rel_alt=i) for i in range(50)], use_co64=False)
        frames = TelemetryParser(0).parse(str(self.clip))
        self.assertEqual([round(f.rel_alt) for f in frames], list(range(50)))

    def test_hag_uses_the_end_that_is_near_the_ground(self):
        def frames(alts):
            write_clip(self.clip, [sample(i, lat=-33.7, lon=151.1, rel_alt=a) for i, a in enumerate(alts)])
            return TelemetryParser(0).parse(str(self.clip))
        takeoff = HagCalculator(frames([0, 50, 50]), [100.0, 120.0, 90.0])
        self.assertEqual([round(v) for v in takeoff.values], [0, 30, 60])
        landing = HagCalculator(frames([50, 50, 1]), [100.0, 120.0, 90.0])
        self.assertEqual([round(v) for v in landing.values], [40, 20, 1])
        self.assertFalse(landing.approximate)
        self.assertTrue(HagCalculator(frames([50, 50, 50]), [100.0, 120.0, 90.0]).approximate)

    def test_view_model_and_exports(self):
        self.write()
        config = Config(self.dir / 'config.json')
        vm = TelemetryViewModel(config, lambda f: f())
        frames = TelemetryParser(10).parse(str(self.clip))
        vm.filepath, vm.frames = str(self.clip), frames
        vm.times, vm.stats = [f.video_time for f in frames], FlightStats(frames)
        self.assertIn('Clip start', vm.summary_text())
        vm.select_time(5.02)
        self.assertAlmostEqual(vm.selected_frame.video_time, 5.0, 1)
        self.assertIn('SPD  18.0 km/h', vm.readout_text())
        vm.select_time(999)
        self.assertEqual(vm.selected, len(frames) - 1)
        for key in vm.CHARTS:
            config.set('third_chart', key)
            self.assertTrue(all(len(v) == len(frames) for _, v in vm.third_series()))
        vm.export_csv(str(self.dir / 'a.csv'))
        with open(self.dir / 'a.csv', newline='') as file:
            rows = list(csv.DictReader(file))
        self.assertEqual((len(rows), rows[0]['latitude'], rows[-1]['latitude']), (100, '', '-33.7000000'))
        vm.export_kml(str(self.dir / 'a.kml'))
        xml.dom.minidom.parse(str(self.dir / 'a.kml'))

    def test_readout_colours_only_telemetry_labels(self):
        self.write(60)
        vm = TelemetryViewModel(Config(self.dir / 'config.json'), lambda f: f())
        vm.frames = TelemetryParser(10).parse(str(self.clip))
        window = MainWindow.__new__(MainWindow)
        window._vm = vm
        window._readout = Mock()

        window._show_readout()
        window._readout.tag_add.assert_not_called()
        window._readout.reset_mock()

        vm.select_index(0)
        window._show_readout()
        text = vm.readout_text()
        window._readout.insert.assert_called_once_with('end', text)
        spans = [call.args[1:] for call in window._readout.tag_add.call_args_list]
        labels = [text[int(start.split('+')[1].split()[0]):int(end.split('+')[1].split()[0])]
                  for start, end in spans]
        self.assertEqual(labels, ['ALT', 'HAG', 'SPD', 'V/S', 'HDG', 'TRK', 'PITCH', 'ROLL', 'CAM'])

    def test_loading_popup_is_shown_until_the_load_finishes_or_fails(self):
        window = MainWindow.__new__(MainWindow)
        for name in ('root', '_explorer', '_vm', '_dispatcher', '_loading_popup',
                     '_progress_bar', '_progress_var', '_status_var', '_show_clip'):
            setattr(window, name, Mock())
        window._load(str(self.clip))
        window._loading_popup.place.assert_called_once()
        window._loading_popup.place_forget.assert_not_called()

        window._show_clip.side_effect = RuntimeError('drawing failed')
        with self.assertRaises(RuntimeError):
            window._on_load_complete()
        window._loading_popup.place_forget.assert_called_once()

        with patch('view.main_window.messagebox.showerror'):
            window._on_load_error('bad file')
        self.assertEqual(window._loading_popup.place_forget.call_count, 2)

    def test_config_round_trip(self):
        path = self.dir / 'sub' / 'config.json'
        config = Config(path)
        config.set('alt_type', 'abs')
        config.save_config()
        self.assertEqual(Config(path).get('alt_type'), 'abs')
        path.write_text('not json')
        with self.assertLogs(level='WARNING'):
            self.assertEqual(Config(path).get('alt_type'), 'rel')

    def test_application_data_directory_by_platform(self):
        with patch('service.config.Path.home', return_value=self.dir):
            with patch('service.config.sys.platform', 'darwin'):
                self.assertEqual(_app_data_dir(),
                                 self.dir / 'Library/Application Support/DJI Telemetry Viewer')
            with patch('service.config.sys.platform', 'win32'), \
                    patch.dict(os.environ, {'APPDATA': str(self.dir / 'roaming')}):
                self.assertEqual(_app_data_dir(), self.dir / 'roaming/DJI Telemetry Viewer')
            with patch('service.config.sys.platform', 'linux'), \
                    patch.dict(os.environ, {'XDG_DATA_HOME': str(self.dir / 'xdg')}):
                self.assertEqual(_app_data_dir(), self.dir / 'xdg/DJI Telemetry Viewer')
            with patch('service.config.sys.platform', 'linux'), patch.dict(os.environ, {}, clear=True):
                self.assertEqual(_app_data_dir(), self.dir / '.local/share/DJI Telemetry Viewer')
            with patch('service.config.sys.platform', 'linux'), \
                    patch.dict(os.environ, {'XDG_DATA_HOME': 'relative'}), \
                    self.assertLogs(level='WARNING'):
                self.assertEqual(_app_data_dir(), self.dir / '.local/share/DJI Telemetry Viewer')

    def test_config_default_path_round_trip(self):
        new = self.dir / 'appdata/config.json'
        with patch.object(Config, 'DEFAULT_PATH', new):
            config = Config()
            config.set('alt_type', 'abs')
            config.set('last_explorer_dir', '/clips')
            config.save_config()
            self.assertEqual(json.loads(new.read_text())['last_explorer_dir'], '/clips')
            self.assertEqual(Config().get('alt_type'), 'abs')
            self.assertEqual(Config(self.dir / 'custom.json').get('alt_type'), 'rel')

    def test_config_save_failure_is_logged(self):
        with patch.object(Config, 'DEFAULT_PATH', self.dir / 'appdata/config.json'), \
                patch.object(Path, 'write_text', side_effect=PermissionError('not writable')), \
                self.assertLogs(level='WARNING') as logs:
            config = Config()
            config.save_config()
        self.assertIn('not writable', logs.output[0])

    def test_hud(self):
        self.write()
        hud = build_hud_frames(TelemetryParser(10).parse(str(self.clip)))
        cfg = HudConfig(show_vspeed=True, show_gimbal_pitch=True, font_colour='FF8000')
        write_ass(hud, cfg, str(self.dir / 'a.ass'))
        text = (self.dir / 'a.ass').read_text(encoding='utf-8')
        self.assertIn('HDG 249° W ', text)
        self.assertIn('CAM -48°', text)
        self.assertIn('&H000080FF', text)                           # ASS is blue-green-red
        self.assertEqual(_ms_to_ass(59.999), '0:01:00.00')
        with self.assertRaisesRegex(ValueError, 'overwrite'):
            burn_hud(str(self.clip), 'a.ass', os.path.join(self.dir, '.', NAME))


if __name__ == '__main__':
    unittest.main()
