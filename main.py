# main.py (Kivy Version)
import kivy
kivy.require('2.1.0')

# Japanese font support
from kivy.core.text import LabelBase, DEFAULT_FONT
from kivy.resources import resource_add_path
import os
if os.name == 'nt': # For Windows
    resource_add_path('C:/Windows/Fonts')
    LabelBase.register('meiryo', 'meiryo.ttc')
    LabelBase.register(DEFAULT_FONT, 'meiryo.ttc')


from kivy.app import App
from kivy.uix.screenmanager import ScreenManager, Screen, FadeTransition
from kivy.properties import ObjectProperty, StringProperty, ListProperty, BooleanProperty, NumericProperty
from kivy.clock import Clock, mainthread
from kivy.lang import Builder
from kivy.uix.recycleview.layout import LayoutSelectionBehavior
from kivy.uix.recycleboxlayout import RecycleBoxLayout
from kivy.uix.behaviors import FocusBehavior
from kivy.uix.recycleview.views import RecycleDataViewBehavior
from kivy.uix.boxlayout import BoxLayout

import tkinter as tk
from tkinter import filedialog

import threading
import queue
import json
import argparse
import logging
from pathlib import Path
import re

from image_downloader import ImageDownloader
from video_downloader import VideoDownloader
import os

# --- Kivy UI Helper Classes ---
class SelectableRecycleBoxLayout(FocusBehavior, LayoutSelectionBehavior, RecycleBoxLayout):
    ''' Adds selection and focus behaviour to the RecycleBoxLayout. '''

class SelectableRow(RecycleDataViewBehavior, BoxLayout):
    ''' Add selection support to the Label '''
    index = None
    selected = BooleanProperty(False)
    selectable = BooleanProperty(True)
    text = StringProperty('')

    def refresh_view_attrs(self, rv, index, data):
        ''' Catch and handle the view changes '''
        self.index = index
        # This is where the mapping from data dict to widget properties happens
        self.text = data.get('text', '')
        return super(SelectableRow, self).refresh_view_attrs(rv, index, data)

    def on_touch_down(self, touch):
        ''' Add selection on touch down '''
        if super(SelectableRow, self).on_touch_down(touch):
            return True
        if self.collide_point(*touch.pos) and self.selectable:
            return self.parent.select_with_touch(self.index, touch)

    def apply_selection(self, rv, index, is_selected):
        ''' Respond to the selection of items in the view. '''
        self.selected = is_selected

# --- Main Application Logic ---

def setup_logging(debug=False, debug_dir=None):
    log_level = logging.DEBUG if debug else logging.INFO
    handlers = [logging.StreamHandler()]
    if debug and debug_dir:
        debug_path = Path(debug_dir)
        debug_path.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(debug_path / "debug.log", mode='w', encoding='utf-8'))
    logging.basicConfig(level=log_level, format='%(asctime)s - %(levelname)s - %(message)s', handlers=handlers)

class LoginScreen(Screen): pass
class MainScreen(Screen): pass

class DownloaderApp(App):
    CONFIG_FILE = "config.json"
    
    # --- Kivy Properties for UI Binding ---
    status_text = StringProperty("ログイン情報を入力してください")
    download_path_text = StringProperty("")
    current_progress_label_text = StringProperty("")
    current_progress = NumericProperty(0)
    total_progress = NumericProperty(0)
    
    album_data = ListProperty([])
    video_data = ListProperty([])
    
    # --- Internal State ---
    albums = [] # Holds the full album dicts
    videos = [] # Holds the full video dicts
    total_downloads = 0
    active_downloads = 0
    download_semaphore = threading.Semaphore(4) # Limit concurrent downloads to 4


    # --- Threading Queues ---
    login_queue = queue.Queue()
    startup_queue = queue.Queue()
    album_queue = queue.Queue()
    video_queue = queue.Queue()
    download_queue = queue.Queue()

    def build(self):
        self.title = "Amatsu-sama FC Downloader"
        # Kivy automatically loads 'downloader.kv' because its name matches
        # the App class name ('DownloaderApp' -> 'downloader.kv').
        # Returning a widget from here would prevent the automatic loading.
        # By doing nothing, Kivy's default behavior will take over and
        # load our .kv file as the root.


    def on_start(self):
        self.app_config = self._load_config()
        ffmpeg_path = self.app_config.get("ffmpeg_path")
        self.download_path = Path(self.app_config.get("download_path", "amatsusama-fc"))
        self.download_path_text = str(self.download_path.resolve())

        self.app_download_base_path = self.download_path
        if self.app_download_base_path.name.lower() != "amatsusama-fc":
            self.app_download_base_path = self.app_download_base_path / "amatsusama-fc"

        self.image_downloader = ImageDownloader(ffmpeg_path=ffmpeg_path)
        self.video_downloader = VideoDownloader(ffmpeg_path=ffmpeg_path)

        # Pre-fill login details
        login_screen = self.root.get_screen('login')
        login_screen.ids.id_input.text = self.app_config.get('username', '')
        login_screen.ids.password_input.text = self.app_config.get('password', '')

        Clock.schedule_interval(self.process_login_queue, 0.1)
        Clock.schedule_interval(self.process_album_queue, 0.1)
        Clock.schedule_interval(self.process_video_queue, 0.1)
        Clock.schedule_interval(self.process_download_queue, 0.1)

        self._start_session_check_thread()
        Clock.schedule_once(self.process_startup_queue, 1)

    def on_stop(self):
        logging.info("Closing application and cleaning up resources...")
        if hasattr(self, 'image_downloader'): self.image_downloader.close()
        if hasattr(self, 'video_downloader'): self.video_downloader.close()

    # --- Queue Processing ---
    def process_download_queue(self, dt):
        if not self.root: # If the root is gone, the app is shutting down.
            return
        try:
            msg = self.download_queue.get_nowait()
            if msg is None:  # A download job finished
                self.active_downloads -= 1
                if self.total_downloads > 0:
                    progress_percent = ((self.total_downloads - self.active_downloads) / self.total_downloads) * 100
                    self.total_progress = progress_percent

                if self.active_downloads <= 0:
                    self.active_downloads = 0
                    self.total_downloads = 0
                    self.status_text = "すべてのダウンロードが完了しました。"
                    self.current_progress_label_text = ""
            elif isinstance(msg, dict):
                if msg['type'] == 'start_album':
                    self.current_progress = 0
                    self.current_progress_label_text = f"アルバム: {msg['title']} (0 / {msg['total']})"
                elif msg['type'] == 'finish_album':
                    self.current_progress = 100
                    self.status_text = f"アルバム '{msg['title']}' のダウンロード完了"
                    if msg.get('status') != 'failure':
                        for item in self.albums:
                            if item['title'] == msg['title']: item['status'] = '済'
                        for item in self.videos:
                            if item['title'] == msg['title']: item['status'] = '済'
                        self._refilter_lists()
                elif msg['type'] == 'progress':
                    if msg.get('total', 0) > 0:
                        percent = (msg['current'] / msg['total']) * 100
                        self.current_progress = percent
                        self.current_progress_label_text = f"アルバム: {msg['title']} ({msg['current']} / {msg['total']})"
                elif msg['type'] == 'message':
                    self.status_text = msg['text']
                elif msg['type'] == 'error':
                    self.status_text = msg['text']
            else: # Simple string message
                self.status_text = str(msg)
        except queue.Empty:
            pass

    # --- Config Management ---
    def _load_config(self):
        try:
            with open(self.CONFIG_FILE, "r") as f: return json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            return {"download_path": "amatsusama-fc", "ffmpeg_path": None, "username": "", "password": ""}

    def _save_config(self):
        try:
            self.app_config["download_path"] = str(self.download_path)
            login_screen = self.root.get_screen('login')
            self.app_config["username"] = login_screen.ids.id_input.text
            self.app_config["password"] = login_screen.ids.password_input.text
            with open(self.CONFIG_FILE, "w") as f: json.dump(self.app_config, f, indent=4)
        except IOError as e:
            logging.error(f"Error saving config file: {e}")

    def change_download_path(self):
        """Opens a dialog to change the download path."""
        root = tk.Tk()
        root.withdraw() # Hide the main window
        new_path = filedialog.askdirectory(
            title="保存先フォルダを選択",
            initialdir=self.download_path
        )
        root.destroy()
        if new_path:
            self.download_path = Path(new_path)
            self.app_download_base_path = self.download_path
            if self.app_download_base_path.name.lower() != "amatsusama-fc":
                self.app_download_base_path = self.app_download_base_path / "amatsusama-fc"
            self.download_path_text = str(self.download_path.resolve())
            self._save_config()
            logging.info(f"Download path changed to: {self.download_path}")

    def change_ffmpeg_path(self):
        """Opens a dialog to change the ffmpeg path."""
        root = tk.Tk()
        root.withdraw() # Hide the main window
        new_path = filedialog.askopenfilename(
            title="ffmpegの実行ファイルを選択",
            filetypes=[("Executable files", "*.exe"), ("All files", "*.*")] if os.name == 'nt' else [("All files", "*.*")]
        )
        root.destroy()
        if new_path:
            self.app_config["ffmpeg_path"] = new_path
            self.video_downloader.ffmpeg_path = new_path
            self.image_downloader.ffmpeg_path = new_path
            self._save_config()
            logging.info(f"ffmpeg path changed to: {new_path}")

    # --- Session & Login ---
    def _start_session_check_thread(self):
        self.status_text = "セッションを確認中..."
        threading.Thread(target=self.run_session_check, daemon=True).start()

    def run_session_check(self):
        try:
            self.startup_queue.put(self.image_downloader.is_logged_in())
        except Exception as e:
            self.startup_queue.put(e)

    @mainthread
    def process_startup_queue(self, dt):
        try:
            result = self.startup_queue.get_nowait()
            if result is True:
                self.status_text = "既存のセッションでログインしました。"
                self.root.current = 'main'
                self._post_login_fetch()
            elif isinstance(result, Exception):
                self.status_text = "セッションの確認中にエラーが発生しました。"
            else:
                self.status_text = "ログインが必要です。"
        except queue.Empty:
            Clock.schedule_once(self.process_startup_queue, 1)

    def login(self):
        login_screen = self.root.get_screen('login')
        user_id = login_screen.ids.id_input.text
        password = login_screen.ids.password_input.text
        if not user_id or not password:
            self.status_text = "IDとパスワードを入力してください。"
            return
        self.status_text = f"ログイン試行中: {user_id}"
        self._save_config() # Save credentials
        login_screen.ids.login_button.disabled = True
        threading.Thread(target=self.run_login, args=(user_id, password), daemon=True).start()

    def run_login(self, user_id, password):
        try:
            self.login_queue.put(self.image_downloader.login(user_id, password))
        except Exception as e:
            self.login_queue.put(e)

    def process_login_queue(self, dt):
        try:
            result = self.login_queue.get_nowait()
            login_screen = self.root.get_screen('login')
            login_screen.ids.login_button.disabled = False

            if result is True:
                self.status_text = "ログイン成功"
                self.video_downloader.load_cookies()
                self.root.current = 'main'
                self._post_login_fetch()
            elif isinstance(result, Exception):
                self.status_text = f"エラー: {result}"
            else:
                self.status_text = "IDまたはパスワードが正しくありません。"
        except queue.Empty:
            pass

    def _post_login_fetch(self):
        self._start_album_fetch_thread()
        self._start_video_fetch_thread()

    # --- Data Fetching (Albums) ---
    def _start_album_fetch_thread(self):
        self.status_text = "アルバム一覧を取得中..."
        threading.Thread(target=self.run_album_fetch, daemon=True).start()

    def run_album_fetch(self):
        try:
            self.album_queue.put(self.image_downloader.get_albums())
        except Exception as e:
            self.album_queue.put(e)

    def process_album_queue(self, dt):
        try:
            result = self.album_queue.get_nowait()
            if isinstance(result, list):
                self.albums = result
                for item in self.albums:
                    self._get_item_status(item, 'photo')
                self._refilter_lists()
                self.status_text = f"{len(self.albums)}個のアルバムを発見"
            elif isinstance(result, Exception):
                self.status_text = f"アルバム取得エラー: {result}"
        except queue.Empty:
            pass

    # --- Data Fetching (Videos) ---
    def _start_video_fetch_thread(self):
        self.status_text = "動画一覧を取得中..."
        threading.Thread(target=self.run_video_fetch, daemon=True).start()

    def run_video_fetch(self):
        try:
            self.video_queue.put(self.video_downloader.get_videos())
        except Exception as e:
            self.video_queue.put(e)

    def process_video_queue(self, dt):
        try:
            result = self.video_queue.get_nowait()
            if isinstance(result, list):
                self.videos = result
                for item in self.videos:
                    self._get_item_status(item, 'video')
                self._refilter_lists()
                self.status_text = f"{len(self.albums)}個のアルバムと{len(self.videos)}個の動画を発見"
            elif isinstance(result, Exception):
                self.status_text = f"動画取得エラー: {result}"
        except queue.Empty:
            pass

    # --- Download Logic ---
    def prepare_album_download(self):
        selected_nodes = self.root.get_screen('main').ids.album_rv_layout.selected_nodes
        if not selected_nodes:
            self.status_text = "アルバムが選択されていません。"
            return
            
        albums_to_download = []
        title_pattern = re.compile(r"\[(済|未|不明)\] (.*)")
        for node_index in selected_nodes:
            # The data is a dict {'text': '[Status] Title'}
            node_text = self.album_data[node_index]['text']
            match = title_pattern.match(node_text)
            if match:
                title = match.group(2)
                album = next((a for a in self.albums if a['title'] == title), None)
                if album:
                    albums_to_download.append(album)

        self._start_downloads(albums_to_download)

    def prepare_all_albums_download(self):
        if not self.albums:
            self.status_text = "ダウンロードするアルバムがありません。"
            return
        self._start_downloads(self.albums)

    def _start_downloads(self, albums_to_download):
        self.total_downloads = len(albums_to_download)
        self.active_downloads = self.total_downloads
        self.total_progress = 0
        self.current_progress = 0
        self.current_progress_label_text = ""
        
        for album_info in albums_to_download:
            threading.Thread(target=self.run_download, args=(album_info,), daemon=True).start()

    def run_download(self, album):
        self.download_semaphore.acquire()
        try:
            self.image_downloader.download_album(
                album, 
                self.app_download_base_path,
                progress_callback=lambda msg: self.download_queue.put(msg),
                image_urls=None
            )
        except Exception as e:
            logging.error(f"Error downloading {album.get('title', 'Unknown')}: {e}")
            self.download_queue.put(f"Error: {e}")
        finally:
            self.download_queue.put(None) # Sentinel for job completion
            self.download_semaphore.release()

    def prepare_video_download(self):
        selected_nodes = self.root.get_screen('main').ids.video_rv_layout.selected_nodes
        if not selected_nodes:
            self.status_text = "動画が選択されていません。"
            return
            
        videos_to_download = []
        title_pattern = re.compile(r"\[(済|未|不明)\] (.*)")
        for node_index in selected_nodes:
            node_text = self.video_data[node_index]['text']
            match = title_pattern.match(node_text)
            if match:
                title = match.group(2)
                video = next((v for v in self.videos if v['title'] == title), None)
                if video:
                    videos_to_download.append(video)

        self._start_video_downloads(videos_to_download)

    def prepare_all_videos_download(self):
        if not self.videos:
            self.status_text = "ダウンロードする動画がありません。"
            return
        self._start_video_downloads(self.videos)

    def _start_video_downloads(self, videos_to_download):
        self.total_downloads = len(videos_to_download)
        self.active_downloads = self.total_downloads
        self.total_progress = 0
        self.current_progress = 0
        self.current_progress_label_text = ""
        
        for video_info in videos_to_download:
            threading.Thread(target=self.run_video_download, args=(video_info,), daemon=True).start()

    def run_video_download(self, video):
        self.download_semaphore.acquire()
        try:
            self.video_downloader.download_video_album(
                video, 
                self.app_download_base_path,
                progress_callback=lambda msg: self.download_queue.put(msg)
            )
        except Exception as e:
            logging.error(f"Error downloading {video.get('title', 'Unknown')}: {e}")
            self.download_queue.put(f"Error: {e}")
        finally:
            self.download_queue.put(None) # Sentinel for job completion
            self.download_semaphore.release()

    # --- UI Helpers ---
    def _get_item_status(self, item, item_type):
        title = item['title']
        
        if item_type == 'photo':
            search_path = self.app_download_base_path / 'photos'
        elif item_type == 'video':
            search_path = self.app_download_base_path / 'videos'
        else:
            # Fallback or for other types, though we only have photo and video
            search_path = self.app_download_base_path

        sanitized_title = "".join(c for c in title if c.isalnum() or c in (' ', '_')).rstrip()
        
        item['status'] = '未'
        if search_path.is_dir():
            for existing_dir in search_path.iterdir():
                if existing_dir.is_dir() and existing_dir.name == sanitized_title:
                    if any(existing_dir.iterdir()):
                        item['status'] = '済'
                    break

    def _refilter_lists(self):
        main_screen = self.root.get_screen('main')
        if not main_screen: return
        
        # Update album data for RecycleView
        hide_downloaded_albums = main_screen.ids.hide_downloaded_cb.active
        filtered_albums = [item for item in self.albums if not (hide_downloaded_albums and item.get('status') == '済')]
        self.album_data = [{'text': f"[{item.get('status', '不明')}] {item['title']}"} for item in filtered_albums]

        # Update video data for RecycleView
        hide_downloaded_videos = main_screen.ids.hide_downloaded_cb_video.active
        filtered_videos = [item for item in self.videos if not (hide_downloaded_videos and item.get('status') == '済')]
        self.video_data = [{'text': f"[{item.get('status', '不明')}] {item['title']}"} for item in filtered_videos]

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Amatsu-sama FC Downloader")
    parser.add_argument("--debug", action="store_true", help="Enable debug logging.")
    parser.add_argument("--debug-dir", type=str, help="Enable debug logging to file.")
    args = parser.parse_args()
    setup_logging(debug=args.debug or args.debug_dir, debug_dir=args.debug_dir)
    DownloaderApp().run()
