import tkinter as tk
from tkinter import messagebox
from tkinter import filedialog
from tkinter import ttk # Import ttk
import threading
import queue
import json
import argparse
import logging
from pathlib import Path
import re
from gallery import ImageGalleryWindow
from image_downloader import ImageDownloader
from video_downloader import VideoDownloader
import os

def setup_logging(debug=False, debug_dir=None):
    """Sets up basic logging."""
    log_level = logging.DEBUG if debug else logging.INFO
    handlers = []
    
    # Console handler
    stream_handler = logging.StreamHandler()
    stream_handler.setLevel(log_level)
    stream_handler.setFormatter(logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s'))
    handlers.append(stream_handler)
    
    # File handler for debug mode if a directory is specified
    if debug and debug_dir:
        debug_path = Path(debug_dir)
        debug_path.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(debug_path / "debug.log", mode='w', encoding='utf-8')
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(name)s - %(message)s'))
        handlers.append(file_handler)
        
    logging.basicConfig(level=logging.DEBUG if debug else logging.INFO,
                        handlers=handlers)

class App(tk.Tk):
    CONFIG_FILE = "config.json"

    THEMES = {
        "light": {
            "bg": "#F0F0F0", "fg": "#000000", "entry_bg": "#FFFFFF",
            "list_bg": "#FFFFFF", "list_fg": "#000000",
            "btn_bg": "#E1E1E1", "btn_fg": "#000000",
            "disabled_fg": "#A3A3A3", "accent": "#DDDDDD"
        },
        "dark": {
            "bg": "#2E2E2E", "fg": "#FFFFFF", "entry_bg": "#3C3C3C",
            "list_bg": "#3C3C3C", "list_fg": "#FFFFFF",
            "btn_bg": "#505050", "btn_fg": "#FFFFFF",
            "disabled_fg": "#7A7A7A", "accent": "#424242"
        }
    }

    def __init__(self):
        super().__init__()
        self.title("Amatsu-sama FC Downloader")
        self.geometry("400x300")

        self.report_callback_exception = self._handle_exception
        self.protocol("WM_DELETE_WINDOW", self.on_closing)

        # --- Load Config ---
        self.app_config = self._load_config()
        ffmpeg_path = self.app_config.get("ffmpeg_path")
        self.download_path = Path(self.app_config.get("download_path", "amatsusama-fc"))
        self.current_theme = self.app_config.get("theme", "light")
        # Ensure the base download directory for the app exists
        self.app_download_base_path = self.download_path
        if self.app_download_base_path.name.lower() != "amatsusama-fc":
            self.app_download_base_path = self.app_download_base_path / "amatsusama-fc"

        # 画像用と動画用のダウンローダーを個別にインスタンス化
        self.image_downloader = ImageDownloader(ffmpeg_path=ffmpeg_path)
        self.video_downloader = VideoDownloader(ffmpeg_path=ffmpeg_path)
        self.albums = []
        self.videos = [] # Add videos list
        self.total_downloads = 0
        self.active_downloads = 0
        self.download_semaphore = threading.Semaphore(4) # 同時ダウンロード数を4に制限
        
        # --- Widgets ---
        self.login_frame = None
        self.path_frame = None # Frame for path selection
        self.notebook = None # Replaces main_frame
        self.status_bar = None
        self.id_entry = None
        self.password_entry = None
        self.login_button = None
        
        # Photo widgets
        self.album_listbox = None
        self.download_button = None
        self.download_all_button = None
        self.view_button = None

        # Video widgets
        self.video_listbox = None
        self.download_video_button = None
        self.download_all_videos_button = None

        # Progress Bar widgets
        self.progress_frame = None
        self.current_progress_var = tk.DoubleVar()
        self.total_progress_var = tk.DoubleVar()
        self.current_progress_label = tk.StringVar()

        self.path_label_var = tk.StringVar()
        self.hide_downloaded_var = tk.BooleanVar(value=False)
        # --- Threading Queues ---
        self.login_queue = queue.Queue()
        self.album_queue = queue.Queue()
        self.video_queue = queue.Queue() # Add video queue
        self.download_queue = queue.Queue()
        self.startup_queue = queue.Queue()

        self._create_widgets()
        self.id_entry.insert(0, self.app_config.get("username", ""))
        self.password_entry.insert(0, self.app_config.get("password", ""))
        
        self.apply_theme(self.current_theme) # Apply theme after creating widgets
        self._start_session_check_thread()
        self.process_startup_queue()
        self.process_login_queue()
        self.process_album_queue()
        self.process_video_queue() # Process video queue
        self.process_download_queue()

    def _load_config(self):
        """Loads the full configuration from the JSON file."""
        try:
            with open(self.CONFIG_FILE, "r") as f:
                config = json.load(f)
                return config
        except (FileNotFoundError, json.JSONDecodeError):
            # Return a default config dictionary if file is not found or invalid
            return {
                "download_path": "amatsusama-fc",
                "ffmpeg_path": None,
                "theme": "light",
                "username": "",
                "password": ""
            }

    def _save_config(self):
        """Saves the full configuration to the JSON file."""
        try:
            self.app_config["theme"] = self.current_theme
            self.app_config["download_path"] = str(self.download_path)
            self.app_config["username"] = self.id_entry.get()
            self.app_config["password"] = self.password_entry.get()
            # You could add other settings to self.config here as well
            
            with open(self.CONFIG_FILE, "w") as f:
                json.dump(self.app_config, f, indent=4)
        except IOError as e:
            logging.error(f"Error saving config file: {e}")
            messagebox.showwarning("保存エラー", f"設定ファイルへの保存に失敗しました:\n{e}")

    def switch_theme(self, theme_name):
        """Switches the application theme and saves the setting."""
        if theme_name in self.THEMES:
            self.current_theme = theme_name
            self.apply_theme(theme_name)
            self._save_config()

    def apply_theme(self, theme_name):
        """Applies the selected theme to all widgets."""
        theme = self.THEMES.get(theme_name, self.THEMES["light"])
        
        # Apply to root window
        self.config(bg=theme["bg"])

        # Configure ttk styles
        style = ttk.Style(self)
        style.theme_use('clam') # A good base theme for customization
        style.configure('.', background=theme["bg"], foreground=theme["fg"], fieldbackground=theme["entry_bg"])
        style.configure('TFrame', background=theme["bg"])
        style.configure('TLabel', background=theme["bg"], foreground=theme["fg"])
        style.configure('TButton', background=theme["btn_bg"], foreground=theme["btn_fg"])
        style.map('TButton', background=[('active', theme["accent"]), ('disabled', theme["bg"])])
        style.configure('TNotebook', background=theme["bg"])
        style.configure('TNotebook.Tab', background=theme["accent"], foreground=theme["fg"])
        style.map('TNotebook.Tab', background=[('selected', theme["bg"])])
        style.configure('TCheckbutton', background=theme["bg"], foreground=theme["fg"])
        style.map('TCheckbutton', background=[('active', theme["bg"])])
        style.configure('Horizontal.TProgressbar', background=theme["btn_bg"])

        # Recursively apply to all standard tk widgets
        self._apply_to_children(self, theme)

    def _apply_to_children(self, parent, theme):
        for widget in parent.winfo_children():
            widget_class = widget.winfo_class()
            
            if 'ttk' not in widget_class.lower():
                try: widget.config(bg=theme["bg"], fg=theme["fg"])
                except tk.TclError: pass # Some widgets don't have bg/fg

                if widget_class in ('Entry', 'Text'):
                    widget.config(bg=theme["entry_bg"], fg=theme["fg"], insertbackground=theme["fg"])
                elif widget_class == 'Listbox':
                    widget.config(bg=theme["entry_bg"], fg=theme["fg"])
                if widget_class == 'Button' or widget_class == 'Checkbutton':
                    widget.config(activebackground=theme["accent"], activeforeground=theme["fg"], highlightbackground=theme["bg"])
                    widget.config(disabledforeground=theme["disabled_fg"])
            
            self._apply_to_children(widget, theme)

    def _get_item_status(self, item, item_type):
        """Checks if an album or video is already downloaded."""
        title = item['title']
        
        if item_type == 'photo':
            search_path = self.app_download_base_path / "photos"
        elif item_type == 'video':
            search_path = self.app_download_base_path / "videos"
        else:
            item['status'] = '不明'
            return "[不明]"

        # Use the exact same sanitization logic as the downloaders
        sanitized_title_to_find = "".join(c for c in title if c.isalnum() or c in (' ', '_')).rstrip()

        logging.debug(f"--- Status Check for: '{title}' ---")
        logging.debug(f"Item Type: {item_type}, Search Path: {search_path}")
        logging.debug(f"Sanitized Title to Find: '{sanitized_title_to_find}'")

        if not search_path.is_dir():
            logging.debug("Search path does not exist. Marking as [未].")
            item['status'] = '未'
            return "[未]"

        for existing_dir in search_path.iterdir():
            if existing_dir.is_dir():
                # The name on disk should already be sanitized by the downloader.
                dir_name = existing_dir.name
                
                logging.debug(f"Comparing '{sanitized_title_to_find}' with existing dir '{dir_name}'")
                
                if dir_name == sanitized_title_to_find:
                    if any(existing_dir.iterdir()):
                        logging.debug(f"Found matching, non-empty directory. Marking as [済].")
                        item['status'] = '済'
                        return "[済]"
                    else:
                        logging.debug(f"Found matching directory, but it's empty. Marking as [未].")

        logging.debug(f"No matching directory found for '{sanitized_title_to_find}'. Marking as [未].")
        item['status'] = '未'
        return "[未]"

    def _start_session_check_thread(self):
        self.status_bar.config(text="セッションを確認中...") # pyright: ignore[reportOptionalMemberAccess]
        threading.Thread(target=self.run_session_check, daemon=True).start()

    def run_session_check(self):
        try:
            is_logged_in = self.image_downloader.is_logged_in()
            self.startup_queue.put(is_logged_in)
        except Exception as e:
            self.startup_queue.put(e)
            
    def process_startup_queue(self):
        try:
            result = self.startup_queue.get_nowait()
            if result is True:
                self.status_bar.config(text="既存のセッションでログインしました。")
                self.show_main_view()
            elif isinstance(result, Exception):
                self.status_bar.config(text="セッションの確認中にエラーが発生しました。")
            else: # result is False
                self.status_bar.config(text="ログインが必要です。")
        except queue.Empty:
            self.after(100, self.process_startup_queue)
            
    def _create_widgets(self):
        # --- Menu Bar ---
        menubar = tk.Menu(self)
        self.config(menu=menubar)

        view_menu = tk.Menu(menubar, tearoff=0)
        menubar.add_cascade(label="表示", menu=view_menu)
        theme_menu = tk.Menu(view_menu, tearoff=0)
        theme_menu.add_command(label="ライト", command=lambda: self.switch_theme("light"))
        theme_menu.add_command(label="ダーク", command=lambda: self.switch_theme("dark"))
        view_menu.add_cascade(label="テーマ", menu=theme_menu)

        # --- Login Frame ---
        self.login_frame = tk.Frame(self, padx=10, pady=10)
        self.login_frame.pack(expand=True)
        tk.Label(self.login_frame, text="ログインID:").grid(row=0, column=0, sticky="w", pady=5)
        self.id_entry = tk.Entry(self.login_frame, width=30)
        self.id_entry.grid(row=0, column=1, sticky="ew")
        tk.Label(self.login_frame, text="パスワード:").grid(row=1, column=0, sticky="w", pady=5)
        self.password_entry = tk.Entry(self.login_frame, show="*", width=30)
        self.password_entry.grid(row=1, column=1, sticky="ew")
        self.login_button = tk.Button(self.login_frame, text="ログイン", command=self._start_login_thread)
        self.login_button.grid(row=2, column=0, columnspan=2, pady=10)

        # --- Notebook for Main View (initially hidden) ---
        self.notebook = ttk.Notebook(self)
        
        photo_tab = ttk.Frame(self.notebook, padding=10)
        video_tab = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(photo_tab, text='写真 (Albums)')
        self.notebook.add(video_tab, text='動画 (Videos)')

        # --- Common Path Frame (initially hidden) ---
        self.path_frame = tk.Frame(self) 
        tk.Label(self.path_frame, text="保存先:").pack(side="left")
        self.path_label_var.set(f"現在のパス: {self.download_path.resolve()}")
        path_display_label = tk.Label(self.path_frame, textvariable=self.path_label_var, anchor="w", fg="dim gray")
        path_display_label.pack(side="left", fill="x", expand=True, padx=5)
        change_path_button = tk.Button(self.path_frame, text="保存先を変更", command=self.change_download_path)
        change_path_button.pack(side="right")
        # Add a button to configure ffmpeg path
        ffmpeg_button = tk.Button(self.path_frame, text="ffmpegパスを設定", command=self.change_ffmpeg_path)
        ffmpeg_button.pack(side="right", padx=5)

        # --- Photo Tab Widgets ---
        photo_filter_frame = tk.Frame(photo_tab)
        photo_filter_frame.pack(fill="x", pady=(0, 5))
        hide_downloaded_check = tk.Checkbutton(
            photo_filter_frame,
            text="ダウンロード済みを隠す",
            variable=self.hide_downloaded_var,
            command=self._refilter_lists
        )
        hide_downloaded_check.pack(side="left")

        
        photo_list_frame = tk.Frame(photo_tab)
        photo_list_frame.pack(pady=10, fill="both", expand=True)
        self.album_listbox = tk.Listbox(photo_list_frame, selectmode=tk.EXTENDED)
        self.album_listbox.pack(side=tk.LEFT, fill="both", expand=True)
        photo_scrollbar = tk.Scrollbar(photo_list_frame, orient="vertical", command=self.album_listbox.yview)
        photo_scrollbar.pack(side=tk.RIGHT, fill="y")
        self.album_listbox.config(yscrollcommand=photo_scrollbar.set)
        
        photo_button_frame = tk.Frame(photo_tab)
        photo_button_frame.pack(pady=5)
        self.view_button = tk.Button(photo_button_frame, text="選択したアルバムを閲覧", command=self.open_gallery_window)
        self.view_button.pack(side="left", padx=5)
        self.view_button.config(state="disabled")
        self.download_button = tk.Button(photo_button_frame, text="選択したアルバムをダウンロード", command=self.prepare_download)
        self.download_button.pack(side="left", padx=5)
        self.download_button.config(state="disabled")
        self.download_all_button = tk.Button(photo_button_frame, text="全アルバムをダウンロード", command=self.prepare_all_download)
        self.download_all_button.pack(side="left", padx=5)
        self.download_all_button.config(state="disabled")

        # --- Video Tab Widgets ---
        video_filter_frame = tk.Frame(video_tab)
        video_filter_frame.pack(fill="x", pady=(0, 5))
        hide_downloaded_check_video = tk.Checkbutton(
            video_filter_frame,
            text="ダウンロード済みを隠す",
            variable=self.hide_downloaded_var,
            command=self._refilter_lists
        )
        hide_downloaded_check_video.pack(side="left")

        # --- Video Tab Widgets ---
        video_list_frame = tk.Frame(video_tab)
        video_list_frame.pack(pady=10, fill="both", expand=True)
        self.video_listbox = tk.Listbox(video_list_frame, selectmode=tk.EXTENDED)
        self.video_listbox.pack(side=tk.LEFT, fill="both", expand=True)
        video_scrollbar = tk.Scrollbar(video_list_frame, orient="vertical", command=self.video_listbox.yview)
        video_scrollbar.pack(side=tk.RIGHT, fill="y")
        self.video_listbox.config(yscrollcommand=video_scrollbar.set)

        video_button_frame = tk.Frame(video_tab)
        video_button_frame.pack(pady=5)
        self.download_video_button = tk.Button(video_button_frame, text="選択した動画をダウンロード", command=self.prepare_video_download)
        self.download_video_button.pack(side="left", padx=5)
        self.download_video_button.config(state="disabled")
        self.download_all_videos_button = tk.Button(video_button_frame, text="全動画をダウンロード", command=self.prepare_all_videos_download)
        self.download_all_videos_button.pack(side="left", padx=5)
        self.download_all_videos_button.config(state="disabled")

        # --- Progress Bar Frame (initially hidden) ---
        self.progress_frame = tk.Frame(self)
        
        tk.Label(self.progress_frame, text="現在のアルバム:").pack(anchor='w', padx=10)
        current_progress_bar = ttk.Progressbar(self.progress_frame, variable=self.current_progress_var, maximum=100)
        current_progress_bar.pack(fill='x', padx=10, pady=(0, 5))
        tk.Label(self.progress_frame, textvariable=self.current_progress_label).pack(anchor='w', padx=10)
        tk.Label(self.progress_frame, text="全体の進捗:").pack(anchor='w', padx=10, pady=(10, 0))
        total_progress_bar = ttk.Progressbar(self.progress_frame, variable=self.total_progress_var, maximum=100)
        total_progress_bar.pack(fill='x', padx=10, pady=(0, 5))

        # --- Status Bar ---
        self.status_bar = tk.Label(self, text="準備完了", bd=1, relief=tk.SUNKEN, anchor=tk.W)
        self.status_bar.pack(side=tk.BOTTOM, fill=tk.X)

    def change_download_path(self):
        new_path = filedialog.askdirectory(
            title="保存先フォルダを選択",
            initialdir=self.download_path
        )
        if new_path:
            self.download_path = Path(new_path)
            # Update the derived app base path as well
            self.app_download_base_path = self.download_path
            if self.app_download_base_path.name.lower() != "amatsusama-fc":
                self.app_download_base_path = self.app_download_base_path / "amatsusama-fc"

            self._save_config() # Save the new path
            self.path_label_var.set(f"現在のパス: {self.download_path.resolve()}")
            messagebox.showinfo("保存先変更", f"保存先が以下に変更されました:\n{self.download_path.resolve()}")

    def change_ffmpeg_path(self):
        """Opens a file dialog to select the ffmpeg executable and saves it to config."""
        # On Windows, executables can be .exe, .bat, .cmd. On Linux/macOS, they might not have an extension.
        filetypes = [("Executable files", "*.exe"), ("All files", "*.*")] if os.name == 'nt' else [("All files", "*.*")]
        
        new_path = filedialog.askopenfilename(
            title="ffmpegの実行ファイルを選択",
            filetypes=filetypes
        )
        if new_path:
            self.app_config["ffmpeg_path"] = new_path
            self.video_downloader.ffmpeg_path = new_path # Update downloader instance
            self.image_downloader.ffmpeg_path = new_path # Also for image_downloader if it uses it
            self._save_config()
            messagebox.showinfo("ffmpeg設定", f"ffmpegのパスが以下に設定されました:\n{new_path}")


    def _start_login_thread(self):
        user_id = self.id_entry.get()
        password = self.password_entry.get()
        if not user_id or not password:
            messagebox.showerror("エラー", "IDとパスワードを入力してください。")
            return

        self.status_bar.config(text=f"ログイン試行中: {user_id}")
        self._save_config()
        self.login_button.config(state="disabled")
        threading.Thread(target=self.run_login, args=(user_id, password), daemon=True).start()

    def run_login(self, user_id, password):
        try:
            # image_downloaderでログイン処理を行う
            success = self.image_downloader.login(user_id, password)
            self.login_queue.put(success)
        except Exception as e:
            self.login_queue.put(e)

    def process_login_queue(self):
        try:
            result = self.login_queue.get_nowait()
            self.login_button.config(state="normal")

            if result is True:
                self.status_bar.config(text="ログイン成功")
                # image_downloaderでログインした後、そのセッション情報をファイルから
                # video_downloaderにも読み込ませる
                self.video_downloader.load_cookies()
                self.show_main_view()
            elif isinstance(result, Exception):
                messagebox.showerror("ログインエラー", f"エラーが発生しました: {result}")
                self.status_bar.config(text="ログインエラー")
            else: # result is False
                messagebox.showerror("ログイン失敗", "IDまたはパスワードが正しくありません。")
                self.status_bar.config(text="ログイン失敗")
        except queue.Empty:
            pass
        finally:
            self.after(100, self.process_login_queue)

    def show_main_view(self):
        self.geometry("800x600")
        self.login_frame.pack_forget()
        # Pack the path frame and then the notebook
        self.path_frame.pack(fill="x", padx=10, pady=(10, 0))
        self.progress_frame.pack(fill='x', pady=10)
        self.notebook.pack(expand=True, fill="both", padx=10, pady=10)
        self._start_album_fetch_thread()
        self._start_video_fetch_thread()

    def _start_album_fetch_thread(self):
        self.status_bar.config(text="アルバム一覧を取得中...")
        threading.Thread(target=self.run_album_fetch, daemon=True).start()

    def _start_video_fetch_thread(self):
        self.status_bar.config(text="動画一覧を取得中...")
        threading.Thread(target=self.run_video_fetch, daemon=True).start()

    def run_video_fetch(self):
        try:
            videos = self.video_downloader.get_videos()
            self.video_queue.put(videos)
        except Exception as e:
            self.video_queue.put(e)

    def process_video_queue(self):
        try:
            result = self.video_queue.get_nowait()
            if isinstance(result, list):
                self.videos = result
                # Set initial status for each item once.
                for item in self.videos:
                    self._get_item_status(item, 'video')
                self._refilter_lists() # Populate and filter list
                
                if self.videos:
                    self.status_bar.config(text=f"動画一覧の取得完了")
                    self.download_video_button.config(state="normal")
                    self.download_all_videos_button.config(state="normal")
                else:
                    self.status_bar.config(text="動画が見つかりませんでした。")

            elif isinstance(result, str):
                self.status_bar.config(text=result)
                messagebox.showinfo("情報", result)
            
            elif isinstance(result, Exception):
                messagebox.showerror("エラー", f"動画の取得中にエラーが発生しました: {result}")
                self.status_bar.config(text="動画取得エラー")
        except queue.Empty:
            pass
        finally:
            self.after(100, self.process_video_queue)

    def run_album_fetch(self):
        try:
            albums = self.image_downloader.get_albums()
            self.album_queue.put(albums)
        except Exception as e:
            self.album_queue.put(e)

    def process_album_queue(self):
        try:
            result = self.album_queue.get_nowait()
            if isinstance(result, list):
                self.albums = result
                # Set initial status for each item once.
                for item in self.albums:
                    self._get_item_status(item, 'photo')
                self._refilter_lists() # Populate and filter list
                
                if self.albums:
                    self.status_bar.config(text=f"{len(self.albums)}個のアルバムを発見")
                    self.download_button.config(state="normal")
                    self.view_button.config(state="normal")
                    self.download_all_button.config(state="normal")
                else:
                    self.status_bar.config(text="アルバムが見つかりませんでした。")

            elif isinstance(result, str):
                self.status_bar.config(text=result)
                messagebox.showinfo("情報", result)
                self.download_button.config(state="normal")
                self.view_button.config(state="normal")
            
            elif isinstance(result, Exception):
                messagebox.showerror("エラー", f"アルバムの取得中にエラーが発生しました: {result}")
                self.status_bar.config(text="アルバム取得エラー")
                self.download_button.config(state="normal")
                self.view_button.config(state="normal")
        except queue.Empty:
            pass
        finally:
            self.after(100, self.process_album_queue)

    def _refilter_lists(self):
        """Clears and repopulates the listboxes based on the current filter state."""
        hide_downloaded = self.hide_downloaded_var.get()

        # Refilter albums
        self.album_listbox.delete(0, tk.END)
        filtered_albums = [item for item in self.albums if not (hide_downloaded and item.get('status') == '済')]
        for item in filtered_albums:
            status_prefix = f"[{item.get('status', '不明')}]"
            self.album_listbox.insert(tk.END, f"{status_prefix} {item['title']}")
        logging.info(f"Refiltered album list. Showing {len(filtered_albums)} of {len(self.albums)}.")

        # Refilter videos
        self.video_listbox.delete(0, tk.END)
        filtered_videos = [item for item in self.videos if not (hide_downloaded and item.get('status') == '済')]
        for item in filtered_videos:
            status_prefix = f"[{item.get('status', '不明')}]"
            self.video_listbox.insert(tk.END, f"{status_prefix} {item['title']}")
        logging.info(f"Refiltered video list. Showing {len(filtered_videos)} of {len(self.videos)}.")


    def prepare_all_download(self):
        if not self.albums:
            messagebox.showinfo("情報", "アルバムが見つかりません。")
            return
        
        albums_to_download = [album for album in self.albums if album.get('status') != '済']
        
        if not albums_to_download:
            messagebox.showinfo("情報", "ダウンロード対象の新しいアルバムがありません。")
            return

        if not messagebox.askyesno("確認", f"{len(self.albums)}個中{len(albums_to_download)}個の未ダウンロードのアルバムをダウンロードしますか？"):
            return

        self.download_button.config(state="disabled")
        self.view_button.config(state="disabled")
        self.album_listbox.config(state="disabled")
        self.download_all_button.config(state="disabled")

        self._reset_progress()
        self.total_downloads = len(albums_to_download)
        self.active_downloads = self.total_downloads

        for album_info in albums_to_download:
            threading.Thread(target=self.run_download, args=(album_info, self.download_path), daemon=True).start()

    def prepare_download(self):
        selected_indices = self.album_listbox.curselection()
        if not selected_indices:
            messagebox.showinfo("情報", "アルバムが選択されていません。")
            return

        self.download_button.config(state="disabled")
        self.view_button.config(state="disabled")
        self.album_listbox.config(state="disabled")
        self.download_all_button.config(state="disabled")

        # Get the actual album objects based on the titles in the listbox,
        # because the indices might not match self.albums if filtered.
        selected_albums = []
        title_pattern = re.compile(r"\[(済|未|不明)\] (.*)")
        for i in selected_indices:
            match = title_pattern.match(self.album_listbox.get(i))
            if match:
                title = match.group(2)
                # Find the corresponding album in the master list
                album = next((a for a in self.albums if a['title'] == title), None)
                if album:
                    selected_albums.append(album)
        
        # Filter out already downloaded albums
        albums_to_download = [album for album in selected_albums if album.get('status') != '済']

        if not albums_to_download:
            messagebox.showinfo("情報", "選択されたアルバムはすべてダウンロード済みです。")
            self.download_button.config(state="normal")
            self.view_button.config(state="normal")
            self.album_listbox.config(state="normal")
            self.download_all_button.config(state="normal")
            return

        self._reset_progress()
        self.total_downloads = len(albums_to_download)
        self.active_downloads = self.total_downloads

        for album_info in albums_to_download:
            # image_urlsを渡さずにダウンロードスレッドを開始
            threading.Thread(target=self.run_download, args=(album_info, self.download_path), daemon=True).start()

    def run_download(self, album, path):
        self.download_semaphore.acquire()
        try:
            # downloader.download_album に image_urls=None を渡してURL取得から任せる
            self.image_downloader.download_album(album, self.app_download_base_path,
                                                 progress_callback=lambda msg: self.download_queue.put(msg),
                                                 image_urls=None)
        except Exception as e:
            self.download_queue.put(f"Error downloading {album['title']}: {e}")
        finally:
            self.download_queue.put(None) # 1アルバムのダウンロード完了通知
            self.download_semaphore.release()

    def prepare_video_download(self):
        selected_indices = self.video_listbox.curselection()
        if not selected_indices:
            messagebox.showinfo("情報", "動画が選択されていません。")
            return

        self._disable_all_download_buttons()
        self._reset_progress()

        videos_to_download = []
        title_pattern = re.compile(r"\[(済|未)\] (.*)")
        for i in selected_indices:
            match = title_pattern.match(self.video_listbox.get(i))
            if match:
                title = match.group(2)
                # Find the corresponding video in the master list
                video = next((v for v in self.videos if v['title'] == title), None)
                if video:
                    videos_to_download.append(video)


        self.total_downloads = len(videos_to_download)
        self.active_downloads = self.total_downloads

        for video_info in videos_to_download:
            # 動画は個別の進捗バーがないため、run_download_genericを使用
            threading.Thread(target=self.run_video_download, args=(video_info, self.download_path), daemon=True).start()

    def prepare_all_videos_download(self):
        if not self.videos:
            messagebox.showinfo("情報", "動画が見つかりません。")
            return
        
        if not messagebox.askyesno("確認", f"{len(self.videos)}個すべての動画をダウンロードしますか？"):
            return

        self._disable_all_download_buttons()
        self._reset_progress()

        videos_to_download = self.videos
        self.total_downloads = len(videos_to_download)
        self.active_downloads = self.total_downloads

        for video_info in videos_to_download:
            threading.Thread(target=self.run_video_download, args=(video_info, self.download_path), daemon=True).start()

    def run_video_download(self, video, path):
        self.download_semaphore.acquire()
        try:
            self.video_downloader.download_video_album(video, self.app_download_base_path,
                                                       progress_callback=lambda msg: self.download_queue.put(msg))
        except Exception as e:
            self.download_queue.put(f"Error downloading {video['title']}: {e}")
        finally:
            self.download_queue.put(None)
            self.download_semaphore.release()

    def process_download_queue(self):
        try:
            msg = self.download_queue.get_nowait()
            if msg is None: # Sentinel value for a completed album/video download job
                self.active_downloads -= 1
                
                # 全体の進捗を更新
                if self.total_downloads > 0:
                    progress_percent = ((self.total_downloads - self.active_downloads) / self.total_downloads) * 100
                    self.total_progress_var.set(progress_percent)

                if self.active_downloads <= 0:
                    self.active_downloads = 0 # Reset to be safe
                    self.total_downloads = 0
                    self.status_bar.config(text="すべてのダウンロードが完了しました。")
                    self.current_progress_label.set("")
                    messagebox.showinfo("完了", "すべてのダウンロードが完了しました。")
                    self._enable_all_download_buttons()
            
            elif isinstance(msg, dict):
                if msg['type'] == 'start_album':
                    self.current_progress_var.set(0)
                    self.current_progress_label.set(f"アルバム: {msg['title']} (0 / {msg['total']})")
                elif msg['type'] == 'finish_album':
                    # 現在のアルバムのプログレスバーを100%にする
                    self.current_progress_var.set(100)
                    self.status_bar.config(text=f"アルバム '{msg['title']}' のダウンロード完了")
                    # Update the status in the listbox
                    if msg['status'] != 'failure':
                        # Update the master list's status
                        for item in self.albums:
                            if item['title'] == msg['title']: item['status'] = '済'
                        for item in self.videos:
                            if item['title'] == msg['title']: item['status'] = '済'
                        
                        # If hiding downloaded items, just remove it. Otherwise, update it.
                        if self.hide_downloaded_var.get():
                            self._refilter_lists()
                        else:
                            # Find and update the specific entry in each listbox
                            for i in range(self.album_listbox.size()):
                                if msg['title'] in self.album_listbox.get(i):
                                    self.album_listbox.delete(i)
                                    self.album_listbox.insert(i, f"[済] {msg['title']}")
                            for i in range(self.video_listbox.size()):
                                if msg['title'] in self.video_listbox.get(i):
                                    self.video_listbox.delete(i)
                                    self.video_listbox.insert(i, f"[済] {msg['title']}")

                elif msg['type'] == 'progress':
                    # When a video album starts, the label might not be set yet.
                    # The 'start_album' message sets it.
                    if not self.current_progress_label.get() and 'title' in msg:
                        self.current_progress_label.set(f"アルバム: {msg['title']} (0 / {msg.get('total', 0)})")
                        self.current_progress_var.set(0)
                        return # Avoid processing progress further until label is set

                    # 現在のアルバムの進捗を更新
                    label_text = self.current_progress_label.get()
                    try:
                        # ラベルから総数を取得してパーセンテージを計算
                        total_str = label_text.split('/')[-1].strip().replace(')', '')
                        total = int(total_str)
                        if total > 0:
                            percent = (msg['current'] / total) * 100
                            self.current_progress_var.set(percent)
                            self.current_progress_label.set(label_text.replace(f"({msg['current']-1} /", f"({msg['current']} /"))
                    except (ValueError, IndexError):
                        pass # ラベルの解析に失敗した場合は何もしない
                elif msg['type'] == 'message':
                    self.status_bar.config(text=msg['text'])
                elif msg['type'] == 'error':
                    self.status_bar.config(text=msg['text'])
            else:
                self.status_bar.config(text=msg)
        except queue.Empty:
            pass
        finally:
            self.after(100, self.process_download_queue)
    
    def _disable_all_download_buttons(self):
        """Helper to disable all download-related buttons."""
        self.download_button.config(state="disabled")
        self.download_all_button.config(state="disabled")
        self.view_button.config(state="disabled")
        self.album_listbox.config(state="disabled")
        self.download_video_button.config(state="disabled")
        self.download_all_videos_button.config(state="disabled")
        self.video_listbox.config(state="disabled")

    def _enable_all_download_buttons(self):
        """Helper to enable all download-related buttons."""
        self.download_button.config(state="normal")
        self.download_all_button.config(state="normal")
        self.view_button.config(state="normal")
        self.album_listbox.config(state="normal")
        self.download_video_button.config(state="normal")
        self.download_all_videos_button.config(state="normal")
        self.video_listbox.config(state="normal")

    def _reset_progress(self):
        """Resets all progress bars and labels."""
        self.total_progress_var.set(0)
        self.current_progress_var.set(0)
        self.current_progress_label.set("")

    def open_gallery_window(self):
        selected_indices = self.album_listbox.curselection()
        if len(selected_indices) != 1:
            messagebox.showinfo("情報", "閲覧するアルバムを1つだけ選択してください。")
            return
            
        album_dir = filedialog.askdirectory(
            title="閲覧したいダウンロード済みアルバムのフォルダを選択してください",
            initialdir=self.download_path
            )
        if not album_dir:
            return

        ImageGalleryWindow(self, album_dir)

    def on_closing(self):
        """
        Handles the window closing event to ensure clean shutdown.
        """
        if messagebox.askokcancel("終了", "アプリケーションを終了しますか？"):
            logging.info("Closing application and cleaning up resources...")
            # Close the selenium driver if it's running
            self.image_downloader.close()
            self.video_downloader.close()
            self.destroy()

    def _handle_exception(self, exc, val, tb):
        """
        Handles uncaught exceptions in the Tkinter event loop to prevent crashing.
        Logs the exception and shows an error message to the user.
        """
        err_msg = (
            "予期せぬエラーが発生しました。\n"
            "アプリケーションは動作を継続しようとしますが、不安定になる可能性があります。\n\n"
            "エラーの詳細:\n"
            f"{val}"
        )
        # Log the full traceback to the console/log file
        logging.critical("Unhandled exception in Tkinter callback", exc_info=(exc, val, tb))
        messagebox.showerror("予期せぬエラー", err_msg)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Amatsu-sama FC Downloader")
    parser.add_argument("--debug", action="store_true", help="Enable debug logging to the console.")
    parser.add_argument("--debug-dir", type=str, help="Enable debug logging to a file in the specified directory.")
    args = parser.parse_args()

    # If --debug-dir is provided, --debug is implied
    is_debug_mode = args.debug or args.debug_dir is not None
    setup_logging(debug=is_debug_mode, debug_dir=args.debug_dir)

    app = App()
    app.mainloop()
