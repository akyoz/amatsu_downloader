import logging
from pathlib import Path
import os
import re
import shutil
import time

from bs4 import BeautifulSoup
import requests
import yt_dlp
from yt_dlp.utils import DownloadError
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

from base_downloader import BaseDownloader
from loggers import YtdlpLogger

class VideoDownloader(BaseDownloader):
    VIDEO_URL = f"{BaseDownloader.BASE_URL}/posts/movie"

    def __init__(self, ffmpeg_path=None):
        super().__init__(ffmpeg_path)

    def get_videos(self):
        """Fetches the list of videos from all pages. Returns a list of dicts or None."""
        all_videos = []
        page = 1
        try:
            while True:
                logging.info(f"Fetching videos from page {page}...")
                response = self.session.get(f"{self.VIDEO_URL}?page={page}")
                
                if response.status_code == 404:
                    logging.info(f"Page {page} not found. Reached end of videos.")
                    break
                
                response.raise_for_status()

                soup = BeautifulSoup(response.text, "html.parser")
                page_videos = []
                for item in soup.select(".post-item-type_c1"):
                    link_tag = item.find("a")
                    title_tag = item.find("p", class_="post-title")

                    if link_tag and title_tag and link_tag.has_attr('href'):
                        title = title_tag.text.strip()
                        url = link_tag['href']
                        if not url.startswith(self.BASE_URL):
                            url = self.BASE_URL + url
                        page_videos.append({'title': title, 'url': url})
                
                if not page_videos:
                    logging.info("No more videos found on this page. Stopping.")
                    break
                
                all_videos.extend(page_videos)
                page += 1

            logging.info(f"Found {len(all_videos)} videos in total.")
            return all_videos
        except Exception as e:
            logging.error(f"An error occurred while fetching videos: {e}", exc_info=True)
            return None

    def download_video_album(self, video_album, base_path, progress_callback=print):
        """Downloads all videos from a single video album page using yt-dlp and reports status."""
        album_title = video_album['title']
        album_page_url = video_album['url']

        safe_album_title = "".join(c for c in album_title if c.isalnum() or c in (' ', '_')).rstrip()
        video_album_dir = Path(base_path) / "videos" / safe_album_title
        video_album_dir.mkdir(parents=True, exist_ok=True)
        downloaded_count = 0
        skipped_count = 0
        total_videos = 0
        temp_cookie_file = None
        
        try:
            progress_callback({'type': 'message', 'text': f"Seleniumでページを読み込み中: '{album_title}'..."})
            driver = self._init_selenium_driver()

            # First, navigate to the base domain to be able to set cookies for it.
            driver.get(self.BASE_URL)
            
            # Transfer cookies from the requests session to the Selenium driver.
            # This ensures that the Selenium browser is also logged in.
            logging.info(f"Transferring {len(self.session.cookies)} cookies to Selenium.")
            progress_callback({'type': 'message', 'text': "Seleniumにログイン情報を設定中..."})
            for cookie in self.session.cookies:
                cookie_dict = {
                    'name': cookie.name,
                    'value': cookie.value,
                    'domain': cookie.domain,
                    'path': cookie.path,
                    'secure': cookie.secure,
                }
                if cookie.expires:
                    cookie_dict['expiry'] = cookie.expires
                driver.add_cookie(cookie_dict)

            # Now, navigate to the actual video page with the login session active.
            progress_callback({'type': 'message', 'text': "動画ページに移動します..."})
            driver.get(album_page_url)

            try:
                # Wait for the specific Vimeo iframe to be present in the page.
                WebDriverWait(driver, 20).until(
                    EC.presence_of_element_located((By.CSS_SELECTOR, "iframe[src*='player.vimeo.com']"))
                )
                time.sleep(2) # A small extra wait for stability
                progress_callback({'type': 'message', 'text': "ページ読み込み完了、動画情報を解析中..."})
            except Exception as e:
                logging.warning(f"Timed out waiting for iframe on {album_page_url}. Proceeding anyway. Error: {e}")
                progress_callback({'type': 'message', 'text': "動画の読み込みに時間がかかっています。処理を続行します..."})

            page_source = driver.page_source
            soup = BeautifulSoup(page_source, "html.parser")
            
            iframe_tags = soup.find_all("iframe", src=re.compile(r"player\.vimeo\.com/video/"))
            total_videos = len(iframe_tags)
            progress_callback({'type': 'start_album', 'title': album_title, 'total': total_videos})

            if not iframe_tags:
                progress_callback({'type': 'message', 'text': f"動画が見つかりませんでした: '{album_title}'."})
            else:
                # Create a temporary cookie file for yt-dlp to use the current session's cookies.
                temp_cookie_file = video_album_dir / "temp_cookie.txt"
                progress_callback({'type': 'message', 'text': "yt-dlp用のクッキーファイルを作成中..."})
                with open(temp_cookie_file, 'w', encoding='utf-8') as f:
                    f.write("# Netscape HTTP Cookie File\n")
                    f.write("# Generated by Amatsu Downloader\n\n")
                    for c in self.session.cookies:
                        domain = c.domain
                        include_subdomains = 'TRUE' if c.domain.startswith('.') else 'FALSE'
                        path = c.path
                        is_secure = 'TRUE' if c.secure else 'FALSE'
                        expires = str(int(c.expires)) if c.expires is not None else '0'
                        name = c.name
                        value = c.value if c.value is not None else ''
                        f.write(f"{domain}\t{include_subdomains}\t{path}\t{is_secure}\t{expires}\t{name}\t{value}\n")

                for i, iframe_tag in enumerate(iframe_tags):
                    try:
                        vimeo_url = iframe_tag.get('src')
                        if not vimeo_url:
                            progress_callback({'type': 'error', 'text': f"動画URLが見つかりません (アルバム: '{album_title}')。"})
                            progress_callback({'type': 'progress', 'current': i + 1})
                            continue
                        
                        logging.info(f"Passing URL to yt-dlp: {vimeo_url}")
                        progress_callback({'type': 'message', 'text': f"yt-dlpでダウンロードを開始します..."})

                        # Construct a unique filename for each video
                        # Sanitize title and add video ID from URL
                        video_id = vimeo_url.split('/')[-1].split('?')[0]
                        safe_video_title = "".join(c for c in album_title if c.isalnum() or c in (' ', '_', '-')).rstrip()
                        output_template = os.path.join(video_album_dir, f'{safe_video_title}_{video_id}.%(ext)s')

                        def my_hook(d):
                            if d['status'] == 'finished':
                                progress_callback({'type': 'message', 'text': f"ダウンロード完了: {Path(d['filename']).name}"})

                        # ffmpegのパスを決定し、yt-dlpに設定する
                        ffmpeg_location = self.ffmpeg_path or shutil.which('ffmpeg')

                        ydl_opts = {
                            'verbose': True,
                            'logger': YtdlpLogger(progress_callback),
                            'cookiefile': str(temp_cookie_file),
                            'http_headers': {
                                'User-Agent': self.session.headers['User-Agent'],
                                'Referer': album_page_url
                            },
                            'proxy': '', # Disable proxy
                            'outtmpl': output_template,
                            'retries': 5,
                            'progress_hooks': [my_hook],
                            'noplaylist': True, # URLを単一の動画として扱う
                        }

                        if ffmpeg_location:
                            logging.info(f"ffmpegのパスを使用します: {ffmpeg_location}")
                            ydl_opts['ffmpeg_location'] = ffmpeg_location
                        else:
                            logging.warning("ffmpegが見つかりませんでした。config.jsonにパスを指定するか、環境変数のPATHに追加してください。")

                        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                            ydl.download([str(vimeo_url)])
                        
                        downloaded_count += 1
                        # The progress_callback for finishing is now handled by the hook
                        # progress_callback({'type': 'message', 'text': f"Finished downloading video {i+1}/{total_videos} for '{album_title}'."})
                        progress_callback({'type': 'progress', 'current': i + 1})

                    except DownloadError as e:
                        # Check if the error is about the file already being downloaded
                        if 'already been downloaded' in str(e):
                            skipped_count += 1
                            progress_callback({'type': 'message', 'text': f"Skipping video {i+1}/{total_videos} in '{album_title}' (already downloaded)."})
                        else:
                            logging.error(f"Failed to download a video in '{album_title}' with yt-dlp: {e}", exc_info=True)
                            progress_callback({'type': 'error', 'text': f"Failed to download a video from {vimeo_url}: {e}"})
                        
                        progress_callback({'type': 'progress', 'current': i + 1})
                        continue
                    except Exception as e:
                        logging.critical(f"An unexpected error occurred in yt-dlp for {vimeo_url}: {e}", exc_info=True)
                        progress_callback({'type': 'error', 'text': f"yt-dlpで予期せぬエラーが発生: {e}"})
                        
                        progress_callback({'type': 'progress', 'current': i + 1})
                        continue
        except (requests.exceptions.RequestException, AttributeError, RuntimeError) as e:
            logging.error(f"Failed to process video album '{album_title}': {e}", exc_info=True)
            progress_callback({'type': 'error', 'text': f"Failed to process video album '{album_title}': {e}"})
        finally:
            # Clean up the temporary cookie file
            if temp_cookie_file and temp_cookie_file.exists():
                try:
                    temp_cookie_file.unlink()
                    logging.info(f"Removed temporary cookie file: {temp_cookie_file}")
                except OSError as e:
                    logging.error(f"Error removing temporary cookie file {temp_cookie_file}: {e}")

        success_count = downloaded_count + skipped_count
        final_status = 'success'
        if total_videos == 0:
            final_text = f"No videos found in album '{album_title}'."
            final_status = 'neutral'
        elif success_count == 0:
            final_text = f"All {total_videos} video downloads failed for album '{album_title}'."
            final_status = 'failure'
            progress_callback({'type': 'error', 'text': final_text})
        else:
            final_text = (f"Finished '{album_title}': "
                          f"{downloaded_count} downloaded, {skipped_count} skipped, {total_videos - success_count} failed.")
            progress_callback({'type': 'message', 'text': final_text})

        progress_callback({'type': 'finish_album', 'title': album_title, 'status': final_status, 'text': final_text})
