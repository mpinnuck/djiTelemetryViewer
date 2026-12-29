import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, Mock, call, patch

from service.config import Config
from view.file_explorer import FileExplorer
from view.main_window import MainWindow
from view.video_panel import VideoPanel


class FileExplorerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        (self.directory / 'Folder').mkdir()
        (self.directory / 'b.MP4').touch()
        (self.directory / 'a.mp4').touch()
        (self.directory / 'other.srt').touch()
        (self.directory / '.hidden.mp4').touch()
        self.explorer = FileExplorer.__new__(FileExplorer)
        self.explorer._directory = ''
        self.explorer._entries = []
        self.explorer._sizes = {}
        self.explorer._descending = False
        self.explorer._quiet_selection = False
        self.explorer._path_var = Mock()
        self.explorer._sort_var = Mock()
        self.explorer.tree = Mock()
        self.explorer.tree.selection.return_value = ()
        self.explorer.tree.get_children.return_value = ()
        self.explorer._open_file = Mock()
        self.explorer._delete_files = Mock()
        self.explorer._context_menu = Mock()
        self.explorer._directory_changed = Mock()
        self.explorer._restart_dispatcher = Mock()

    def test_lists_folders_then_mp4s_and_opens_selection(self):
        self.explorer.show_directory(str(self.directory))
        self.assertEqual(self.explorer._entries,
                         [('Folder', True), ('a.mp4', False), ('b.MP4', False)])
        self.explorer.tree.selection.return_value = (1,)
        self.explorer._activate(None)
        self.explorer._open_file.assert_called_once_with(str(self.directory / 'a.mp4'))
        self.explorer.tree.selection.return_value = (0,)
        self.explorer._activate(None)
        self.assertEqual(self.explorer.directory, str(self.directory / 'Folder'))
        self.explorer._go_up()
        self.assertEqual(self.explorer.directory, str(self.directory))

    def test_selecting_one_file_opens_it_but_folders_and_multiple_do_not(self):
        self.explorer.show_directory(str(self.directory))
        for selection in ((), (0,), (1, 2)):
            self.explorer.tree.selection.return_value = selection
            self.explorer._on_selection_changed()
        self.explorer._open_file.assert_not_called()
        self.explorer.tree.selection.return_value = (1,)
        self.explorer._on_selection_changed()
        self.explorer._open_file.assert_called_once_with(str(self.directory / 'a.mp4'))

    def test_command_click_opens_remaining_single_selection(self):
        self.explorer.show_directory(str(self.directory))
        self.explorer.tree.identify_row.return_value = '2'
        self.explorer.tree.selection.return_value = ('1',)
        self.explorer._toggle_selection(Mock(x=25, y=45))
        self.explorer.tree.event_generate.assert_called_once_with('<<ToggleSelection>>', x=25, y=45)
        self.explorer._on_selection_changed()
        self.explorer._open_file.assert_called_once_with(str(self.directory / 'a.mp4'))

    def test_file_sizes_are_shown_in_their_own_column(self):
        self.assertEqual(self.explorer._format_size(0), '0.0 GB')
        self.assertEqual(self.explorer._format_size(200_000_000), '0.2 GB')
        self.assertEqual(self.explorer._format_size(1_000_000_000), '1.0 GB')
        self.assertEqual(self.explorer._format_size(1_500_000_000_000), '1500.0 GB')
        (self.directory / 'a.mp4').write_bytes(b'x' * 12)
        with (self.directory / 'b.MP4').open('wb') as file:
            file.truncate(200_000_000)
        self.explorer.show_directory(str(self.directory))
        self.explorer.tree.insert.assert_any_call('', 'end', iid='0', values=('Folder/', ''))
        self.explorer.tree.insert.assert_any_call('', 'end', iid='1', values=('a.mp4', '0.0 GB'))
        self.explorer.tree.insert.assert_any_call('', 'end', iid='2', values=('b.MP4', '0.2 GB'))
        with (self.directory / 'b.MP4').open('wb') as file:
            file.truncate(300_000_000)
        self.explorer.tree.insert.reset_mock()
        self.explorer._refresh()
        self.explorer.tree.insert.assert_any_call('', 'end', iid='2', values=('b.MP4', '0.3 GB'))

    def test_selected_file_deduplicates_current_load_but_supersedes_another(self):
        window = self.make_window_for_deletion(opened=True)
        window._vm.is_supported.return_value = True
        window.open_files = Mock()
        current = str(self.directory / 'a.mp4')
        other = str(self.directory / 'b.MP4')
        window._open_explorer_file(current)
        window.open_files.assert_not_called()
        window._loading_path = os.path.realpath(other)
        window._open_explorer_file(other)
        window.open_files.assert_not_called()
        window._open_explorer_file(current)
        window.open_files.assert_called_once_with([current])

    def test_selecting_missing_previously_open_file_reports_through_open_flow(self):
        window = self.make_window_for_deletion(opened=True)
        window._vm.is_supported.return_value = False
        window.open_files = Mock()
        path = str(self.directory / 'a.mp4')
        window._open_explorer_file(path)
        window.open_files.assert_called_once_with([path])

    def test_failed_directory_keeps_previous_listing(self):
        self.explorer.show_directory(str(self.directory))
        self.explorer._directory_changed.reset_mock()
        with patch('view.file_explorer.messagebox.showerror') as error:
            self.explorer.show_directory(str(self.directory / 'missing'))
        error.assert_called_once()
        self.assertEqual(self.explorer.directory, str(self.directory))
        self.assertEqual(len(self.explorer._entries), 3)
        self.explorer._directory_changed.assert_not_called()

    def test_file_size_error_preserves_listing_and_is_reported(self):
        self.explorer.show_directory(str(self.directory))
        entry = Mock(name='entry')
        entry.name = 'unreadable.mp4'
        entry.is_dir.return_value = False
        entry.is_file.return_value = True
        entry.stat.side_effect = PermissionError('unavailable')
        scan = MagicMock()
        scan.__enter__.return_value = [entry]
        with patch('view.file_explorer.os.scandir', return_value=scan), \
                patch('view.file_explorer.messagebox.showerror') as error:
            self.assertFalse(self.explorer.show_directory(str(self.directory)))
        error.assert_called_once_with('Cannot browse folder', 'unavailable')
        self.assertEqual(self.explorer._entries,
                         [('Folder', True), ('a.mp4', False), ('b.MP4', False)])

    @patch('view.file_explorer.filedialog.askdirectory')
    def test_folder_label_opens_picker_and_remembers_successful_selection(self, askdirectory):
        self.explorer.show_directory(str(self.directory))
        self.explorer._directory_changed.reset_mock()
        folder = self.directory / 'Folder'
        askdirectory.return_value = str(folder)
        self.assertEqual(self.explorer._choose_folder_from_label(None), 'break')
        askdirectory.assert_called_once_with(title='Choose a folder', initialdir=str(self.directory))
        self.explorer._restart_dispatcher.assert_called_once()
        self.assertEqual(self.explorer.directory, str(folder))
        self.explorer._directory_changed.assert_called_once_with(str(folder))

    @patch('view.file_explorer.filedialog.askdirectory', return_value='')
    def test_cancel_folder_picker_keeps_directory(self, askdirectory):
        self.explorer.show_directory(str(self.directory))
        self.explorer._directory_changed.reset_mock()
        self.explorer._choose_folder_from_label(None)
        self.assertEqual(self.explorer.directory, str(self.directory))
        self.explorer._directory_changed.assert_not_called()
        self.explorer._restart_dispatcher.assert_called_once()

    def test_explorer_directory_is_saved_separately_from_open_dialog_directory(self):
        config_path = self.directory / 'config.json'
        window = MainWindow.__new__(MainWindow)
        window.config = Config(config_path)
        window.config.set('last_mp4_dir', str(self.directory))
        folder = str(self.directory / 'Folder')
        window._remember_explorer_directory(folder)
        restored = Config(config_path)
        self.assertEqual(restored.get('last_explorer_dir'), folder)
        self.assertEqual(restored.get('last_mp4_dir'), str(self.directory))

    def test_sort_toggles_file_order_preserves_selection_and_survives_refresh(self):
        (self.directory / 'Another').mkdir()
        self.explorer.show_directory(str(self.directory))
        self.explorer.tree.selection.return_value = (2,)
        self.explorer._toggle_sort()
        self.assertEqual(self.explorer._entries, [
            ('Another', True), ('Folder', True), ('b.MP4', False), ('a.mp4', False)])
        self.explorer._sort_var.set.assert_called_with('Sort: Z-A')
        self.explorer.tree.selection_add.assert_called_with('3')
        self.explorer.tree.selection.return_value = (3,)
        self.explorer._activate(None)
        self.explorer._open_file.assert_called_once_with(str(self.directory / 'a.mp4'))
        self.explorer._refresh()
        self.assertEqual(self.explorer._entries[-2:], [('b.MP4', False), ('a.mp4', False)])
        self.explorer.tree.selection.return_value = ()
        self.explorer._toggle_sort()
        self.assertEqual(self.explorer._entries[-2:], [('a.mp4', False), ('b.MP4', False)])
        self.explorer._sort_var.set.assert_called_with('Sort: A-Z')

    def test_missing_remembered_folder_shows_parent_without_forgetting_it(self):
        self.explorer._show_initial_directory(str(self.directory / 'card' / 'DCIM'))
        self.assertEqual(self.explorer.directory, str(self.directory))
        self.explorer._directory_changed.assert_not_called()

    def test_sorting_does_not_open_the_highlighted_clip(self):
        self.explorer.show_directory(str(self.directory))
        self.explorer.tree.selection.return_value = ('1',)
        self.explorer._toggle_sort()
        self.explorer._on_selection_changed()
        self.explorer._open_file.assert_not_called()
        self.explorer._resume_selection_events()
        self.explorer._on_selection_changed()
        self.explorer._open_file.assert_called_once()

    def test_playback_keys_work_while_the_file_list_has_focus(self):
        window = MainWindow.__new__(MainWindow)
        window.root, window._vm, window._video = Mock(), Mock(), Mock()
        window._explorer = Mock()
        event = Mock(widget=window._explorer.tree)
        event.widget.winfo_toplevel.return_value = window.root
        self.assertEqual(window._step(event, 10), 'break')
        self.assertEqual(window._toggle_video(event), 'break')
        window._vm.step_selection.assert_called_once_with(10)
        window._video.toggle.assert_called_once()

    def test_sort_preserves_all_selected_files(self):
        self.explorer.show_directory(str(self.directory))
        self.explorer.tree.selection.return_value = (1, 2)
        self.explorer._toggle_sort()
        self.assertEqual(self.explorer.tree.selection_add.call_args_list,
                         [call('1'), call('2')])

    def test_selects_file_at_deleted_position_and_opens_it(self):
        self.explorer.show_directory(str(self.directory))
        deleted = self.directory / 'a.mp4'
        deleted.unlink()
        self.explorer.tree.selection.return_value = (1,)
        self.explorer.refresh_after_delete([str(deleted)])
        self.explorer.tree.selection_set.assert_called_once_with('1')
        self.explorer._open_file.assert_called_once_with(str(self.directory / 'b.MP4'))

    def test_deleting_last_file_selects_previous_file(self):
        self.explorer.show_directory(str(self.directory))
        deleted = self.directory / 'b.MP4'
        deleted.unlink()
        self.explorer.tree.selection.return_value = (1,)
        self.explorer.refresh_after_delete([str(deleted)])
        self.explorer.tree.selection_set.assert_called_once_with('1')
        self.explorer._open_file.assert_called_once_with(str(self.directory / 'a.mp4'))

    def test_batch_uses_first_deleted_position_in_current_sort_order(self):
        (self.directory / 'c.mp4').touch()
        (self.directory / 'd.mp4').touch()
        self.explorer._descending = True
        self.explorer.show_directory(str(self.directory))
        deleted = [self.directory / 'c.mp4', self.directory / 'a.mp4']
        for path in deleted:
            path.unlink()
        self.explorer.tree.selection.return_value = (2,)
        self.explorer.refresh_after_delete([str(path) for path in reversed(deleted)])
        self.explorer.tree.selection_set.assert_called_once_with('2')
        self.explorer._open_file.assert_called_once_with(str(self.directory / 'b.MP4'))

    def test_deleting_all_files_does_not_select_a_folder(self):
        self.explorer.show_directory(str(self.directory))
        paths = [self.directory / 'a.mp4', self.directory / 'b.MP4']
        for path in paths:
            path.unlink()
        self.explorer.refresh_after_delete([str(path) for path in paths])
        self.explorer.tree.selection_set.assert_not_called()
        self.explorer._open_file.assert_not_called()

    def test_failed_refresh_does_not_select_stale_entry(self):
        self.explorer.show_directory(str(self.directory))
        with patch('view.file_explorer.os.scandir', side_effect=OSError('unavailable')), \
                patch('view.file_explorer.messagebox.showerror') as error:
            self.explorer.refresh_after_delete([str(self.directory / 'a.mp4')])
        error.assert_called_once()
        self.explorer.tree.selection_set.assert_not_called()
        self.explorer._open_file.assert_not_called()

    def test_double_click_below_rows_does_not_open_selection(self):
        self.explorer.tree.identify_row.return_value = ''
        self.explorer._activate_clicked(Mock(y=40))
        self.explorer._open_file.assert_not_called()
        self.explorer.tree.selection_set.assert_not_called()

    def test_context_menu_targets_clicked_file_not_previous_selection(self):
        self.explorer.show_directory(str(self.directory))
        self.explorer.tree.selection.return_value = (1,)
        self.explorer.tree.identify_row.return_value = '2'
        self.explorer._show_context_menu(Mock(y=45, x_root=10, y_root=20))
        self.explorer.tree.selection_set.assert_called_once_with('2')
        self.explorer._context_menu.tk_popup.assert_called_once_with(10, 20)
        command = self.explorer._context_menu.entryconfigure.call_args.kwargs['command']
        command()
        self.explorer._delete_files.assert_called_once_with([str(self.directory / 'b.MP4')])

    def test_context_menu_preserves_selection_and_excludes_folders(self):
        self.explorer.show_directory(str(self.directory))
        self.explorer.tree.selection.return_value = (0, 1, 2)
        self.explorer.tree.identify_row.return_value = '1'
        self.explorer._show_context_menu(Mock(y=25, x_root=10, y_root=20))
        self.explorer.tree.selection_set.assert_not_called()
        command = self.explorer._context_menu.entryconfigure.call_args.kwargs['command']
        self.assertEqual(self.explorer._context_menu.entryconfigure.call_args.kwargs['label'],
                         'Delete 2 files')
        command()
        self.explorer._delete_files.assert_called_once_with(
            [str(self.directory / 'a.mp4'), str(self.directory / 'b.MP4')])

    def test_context_menu_ignores_folders_and_blank_space(self):
        self.explorer.show_directory(str(self.directory))
        self.explorer.tree.identify_row.side_effect = ['0', '']
        self.explorer._show_context_menu(Mock(y=5))
        self.explorer._show_context_menu(Mock(y=25))
        self.explorer._context_menu.tk_popup.assert_not_called()

    def make_window_for_deletion(self, opened=False):
        window = MainWindow.__new__(MainWindow)
        window._loading_path = ''
        window._vm = Mock()
        window._vm.loaded = opened
        window._vm.filepath = str(self.directory / 'a.mp4')
        window._dispatcher = Mock()
        window._video = Mock()
        window._explorer = Mock()
        window._explorer.directory = str(self.directory)
        window._status_var = Mock()
        return window

    @patch('view.main_window.send2trash')
    @patch('view.main_window.messagebox.askyesno', return_value=True)
    def test_delete_open_clip_stops_video_and_refreshes(self, confirm, trash):
        window = self.make_window_for_deletion(opened=True)
        path = str(self.directory / 'a.mp4')
        window._delete_files([path])
        confirm.assert_called_once()
        trash.assert_called_once_with(path)
        window._video.stop.assert_called_once()
        window._video.clear.assert_called_once()
        window._explorer.refresh_after_delete.assert_called_once_with([path])

    @patch('view.main_window.send2trash')
    @patch('view.main_window.messagebox.askyesno', return_value=False)
    def test_cancel_does_not_delete_or_stop_video(self, confirm, trash):
        window = self.make_window_for_deletion(opened=True)
        window._delete_files([str(self.directory / 'a.mp4'), str(self.directory / 'b.MP4')])
        trash.assert_not_called()
        window._video.stop.assert_not_called()

    @patch('view.main_window.messagebox.showerror')
    @patch('view.main_window.send2trash', side_effect=OSError('Trash unavailable'))
    @patch('view.main_window.messagebox.askyesno', return_value=True)
    def test_trash_error_is_reported_without_clearing_video(self, confirm, trash, error):
        window = self.make_window_for_deletion(opened=True)
        window._delete_files([str(self.directory / 'a.mp4')])
        error.assert_called_once_with('Cannot delete clips', 'a.mp4: Trash unavailable')
        window._video.clear.assert_not_called()
        window._explorer.refresh_after_delete.assert_not_called()

    @patch('view.main_window.messagebox.showinfo')
    @patch('view.main_window.send2trash')
    def test_loading_clip_cannot_be_deleted(self, trash, info):
        window = self.make_window_for_deletion()
        path = str(self.directory / 'a.mp4')
        window._loading_path = os.path.realpath(path)
        window._delete_files([path, str(self.directory / 'b.MP4')])
        info.assert_called_once()
        trash.assert_not_called()

    @patch('view.main_window.send2trash')
    @patch('view.main_window.messagebox.askyesno', return_value=True)
    def test_batch_moves_every_selected_file(self, confirm, trash):
        window = self.make_window_for_deletion()
        paths = [str(self.directory / 'a.mp4'), str(self.directory / 'b.MP4')]
        window._delete_files(paths)
        self.assertEqual(trash.call_args_list, [call(path) for path in paths])
        self.assertIn('2 clips', confirm.call_args.args[1])
        window._explorer.refresh_after_delete.assert_called_once_with(paths)
        window._status_var.set.assert_called_with('Moved 2 of 2 clips to the Trash.')

    @patch('view.main_window.send2trash')
    @patch('view.main_window.messagebox.askyesno', return_value=True)
    def test_batch_also_trashes_matching_srt_files(self, confirm, trash):
        upper = self.directory / 'a.SRT'
        lower = self.directory / 'b.srt'
        upper.touch()
        lower.touch()
        paths = [str(self.directory / 'a.mp4'), str(self.directory / 'b.MP4')]
        window = self.make_window_for_deletion()
        window._delete_files(paths)
        self.assertEqual(trash.call_args_list,
                         [call(paths[0]), call(str(upper)), call(paths[1]), call(str(lower))])
        self.assertIn('2 matching SRT', confirm.call_args.args[1])

    @patch('view.main_window.send2trash')
    @patch('view.main_window.messagebox.askyesno', return_value=False)
    def test_cancel_keeps_matching_srt(self, confirm, trash):
        (self.directory / 'a.SRT').touch()
        window = self.make_window_for_deletion()
        window._delete_files([str(self.directory / 'a.mp4')])
        self.assertIn('1 matching SRT', confirm.call_args.args[1])
        trash.assert_not_called()

    @patch('view.main_window.messagebox.showerror')
    @patch('view.main_window.send2trash', side_effect=[OSError('clip error'), None, None])
    @patch('view.main_window.messagebox.askyesno', return_value=True)
    def test_srt_is_kept_if_its_clip_cannot_be_trashed(self, confirm, trash, error):
        upper = self.directory / 'a.SRT'
        lower = self.directory / 'b.srt'
        upper.touch()
        lower.touch()
        paths = [str(self.directory / 'a.mp4'), str(self.directory / 'b.MP4')]
        window = self.make_window_for_deletion()
        window._delete_files(paths)
        self.assertEqual(trash.call_args_list, [call(paths[0]), call(paths[1]), call(str(lower))])
        error.assert_called_once_with('Cannot delete clips', 'a.mp4: clip error')
        window._status_var.set.assert_called_with('Moved 1 of 2 clips to the Trash.')

    @patch('view.main_window.messagebox.showerror')
    @patch('view.main_window.send2trash', side_effect=[None, OSError('subtitle error')])
    @patch('view.main_window.messagebox.askyesno', return_value=True)
    def test_srt_trash_failure_is_reported(self, confirm, trash, error):
        subtitle = self.directory / 'a.SRT'
        subtitle.touch()
        clip = str(self.directory / 'a.mp4')
        window = self.make_window_for_deletion()
        window._delete_files([clip])
        self.assertEqual(trash.call_args_list, [call(clip), call(str(subtitle))])
        error.assert_called_once_with('Cannot delete clips', 'a.SRT: subtitle error')
        window._explorer.refresh_after_delete.assert_called_once_with([clip])

    @patch('view.main_window.messagebox.showerror')
    @patch('view.main_window.send2trash')
    @patch('view.main_window.os.scandir', side_effect=OSError('folder unavailable'))
    def test_subtitle_search_failure_aborts_deletion(self, scan, trash, error):
        window = self.make_window_for_deletion()
        window._delete_files([str(self.directory / 'a.mp4')])
        error.assert_called_once_with('Cannot find SRT files', 'folder unavailable')
        trash.assert_not_called()

    @patch('view.main_window.messagebox.showerror')
    @patch('view.main_window.send2trash', side_effect=[None, OSError('Trash unavailable')])
    @patch('view.main_window.messagebox.askyesno', return_value=True)
    def test_partial_batch_failure_reports_error_and_refreshes(self, confirm, trash, error):
        window = self.make_window_for_deletion(opened=True)
        paths = [str(self.directory / 'a.mp4'), str(self.directory / 'b.MP4')]
        window._delete_files(paths)
        self.assertEqual([call.args[0] for call in trash.call_args_list], paths)
        self.assertIn('2 clips', confirm.call_args.args[1])
        error.assert_called_once_with('Cannot delete clips', 'b.MP4: Trash unavailable')
        window._video.stop.assert_called_once()
        window._video.clear.assert_called_once()
        window._explorer.refresh_after_delete.assert_called_once_with([paths[0]])
        window._status_var.set.assert_called_with('Moved 1 of 2 clips to the Trash.')

    def test_clearing_open_video_discards_pending_frames(self):
        video = VideoPanel.__new__(VideoPanel)
        video._lock = threading.Lock()
        video._token = 1
        video._proc = None
        video._playing = True
        video._button = Mock()
        video._canvas = Mock()
        video._canvas.winfo_width.return_value = 640
        video._canvas.winfo_height.return_value = 360
        video._path = str(self.directory / 'a.mp4')
        video._image = Mock()
        video._wanted = (video._path, 1.0, 1)
        video.clear()
        video.show_time(2.0)
        video._grabbed(1, Mock())
        self.assertEqual(video._path, '')
        self.assertIsNone(video._wanted)
        self.assertIsNone(video._image)
        self.assertFalse(video._playing)

    def test_window_adds_explorer_width_and_saves_content_width(self):
        window = MainWindow.__new__(MainWindow)
        window.root = Mock()
        window.root.winfo_screenwidth.return_value = 2000
        window.root.winfo_screenheight.return_value = 1000
        window.config = Mock()
        window.config.get.side_effect = lambda key, default=None: {
            'window_width': 1400, 'window_height': 900}.get(key, default)
        with patch('view.main_window.apply_theme'):
            window._setup_window()
        window.root.geometry.assert_called_once_with('1770x900+115+33')
        window.root.winfo_width.return_value = 1770
        window.root.winfo_height.return_value = 900
        window._video = Mock()
        window._temp_files = []
        window._dispatcher = Mock()
        window._on_close()
        window.config.set.assert_any_call('window_width', 1400)

    def test_screen_limited_width_does_not_overwrite_preference(self):
        window = MainWindow.__new__(MainWindow)
        window.root = Mock()
        window.root.winfo_width.return_value = 1200
        window.root.winfo_screenwidth.return_value = 1200
        window.config = Mock()
        window.config.get.return_value = 1400
        window._video = Mock()
        window._temp_files = []
        window._dispatcher = Mock()
        window._on_close()
        self.assertNotIn(('window_width', 1200 - FileExplorer.WIDTH),
                         [call.args for call in window.config.set.call_args_list])


if __name__ == '__main__':
    unittest.main()
