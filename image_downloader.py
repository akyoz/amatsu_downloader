import logging
from pathlib import Path
from urllib.parse import urlparse
import time

from bs4 import BeautifulSoup
import requests

from base_downloader import BaseDownloader

class ImageDownloader(BaseDownloader):
    PHOTO_URL = f"{BaseDownloader.BASE_URL}/posts/photo"

    def __init__(self, ffmpeg_path=None):
        super().__init__(ffmpeg_path)

    def get_albums(self):
        """Fetches the list of photo albums from all pages. Returns a list of dicts or None."""
        all_albums = []
        page = 1
        try:
            while True:
                logging.info(f"Fetching albums from page {page}...")
                response = self.session.get(f"{self.PHOTO_URL}?page={page}")
                
                if response.status_code == 404:
                    logging.info(f"Page {page} not found. Reached end of albums.")
                    break
                
                response.raise_for_status()

                soup = BeautifulSoup(response.text, "html.parser")
                page_albums = []
                # Find all album items on the current page
                for item in soup.select(".post-item-type_c1"):
                    link_tag = item.find("a")
                    title_tag = item.find("p", class_="post-title")

                    if link_tag and title_tag and link_tag.has_attr('href'):
                        title = title_tag.text.strip()
                        # Make sure URL is absolute
                        url = link_tag['href']
                        if not url.startswith(self.BASE_URL):
                            url = self.BASE_URL + url
                        page_albums.append({'title': title, 'url': url})
                
                if not page_albums:
                    # No more albums found, break the loop
                    logging.info("No more albums found on this page. Stopping.")
                    break
                
                all_albums.extend(page_albums)
                page += 1

            logging.info(f"Found {len(all_albums)} albums in total.")
            return all_albums
        except Exception as e:
            logging.error(f"An error occurred while fetching albums: {e}", exc_info=True)
            return None

    def get_image_urls(self, album_url):
        """Fetches all image URLs from a single album page."""
        all_image_urls = []
        try:
            logging.info(f"Fetching images from: {album_url}")

            response = self.session.get(album_url)
            response.raise_for_status()

            soup = BeautifulSoup(response.text, "html.parser")

            # Find all list items in the gallery, get their data-src attribute
            for li_tag in soup.select("#lightgallery li"):
                if li_tag.has_attr('data-src'):
                    src = li_tag['data-src']
                    if src:  # Check if the src is not empty
                        all_image_urls.append(src)
            
            if not all_image_urls:
                logging.warning(f"No images found for album: {album_url}. The album may be empty or selectors are outdated.")

            # Remove duplicates and sort
            unique_urls = sorted(list(set(all_image_urls)))
            logging.info(f"Found {len(unique_urls)} unique images for album: {album_url}")
            return unique_urls
        except Exception as e:
            logging.error(f"Error fetching image URLs from {album_url}: {e}", exc_info=True)
            return []

    def download_album(self, album, base_path, progress_callback=print, image_urls=None):
        """Downloads all images from a single album and reports final status."""
        album_title = album['title']
        
        # Sanitize album title for directory name
        safe_title = "".join(c for c in album_title if c.isalnum() or c in (' ', '_')).rstrip()
        album_path = Path(base_path) / "photos" / safe_title
        album_path.mkdir(parents=True, exist_ok=True)

        if image_urls is None:
            progress_callback({'type': 'message', 'text': f"Fetching image list for '{album_title}'..."})
            album_url = album['url']
            image_urls = self.get_image_urls(album_url)
        
        if not image_urls:
            error_text = f"No images found for '{album_title}'. Album might be empty or inaccessible."
            progress_callback({'type': 'error', 'text': error_text})
            progress_callback({'type': 'finish_album', 'title': album_title, 'status': 'failure', 'text': 'No images found.'})
            return
        
        total_images = len(image_urls)
        downloaded_count = 0
        skipped_count = 0

        # アルバムのダウンロード開始と総ファイル数を通知
        progress_callback({'type': 'start_album', 'title': album_title, 'total': total_images})

        for i, img_url in enumerate(image_urls):
            try:
                # Ensure URL is absolute
                if not img_url.startswith(('http://', 'https://')):
                    img_url = self.BASE_URL + img_url

                # Parse URL to get a clean filename
                path = urlparse(img_url).path
                filename = Path(path).name
                if not filename:
                    progress_callback({'type': 'message', 'text': f"Could not determine filename for {img_url}"})
                    progress_callback({'type': 'progress', 'current': i + 1}) # Ensure progress bar moves
                    continue
                filepath = album_path / filename

                if filepath.exists():
                    skipped_count += 1
                    progress_callback({'type': 'message', 'text': f"Skipping '{album_title}' ({i+1}/{total_images}): {filename} (already exists)"})
                    # スキップした場合も進捗は更新
                    progress_callback({'type': 'progress', 'current': i + 1})
                    continue
                
                progress_callback({'type': 'message', 'text': f"Downloading '{album_title}' ({i+1}/{total_images}): {filename}"})
                with self.session.get(img_url, stream=True) as r:
                    r.raise_for_status()
                    with open(filepath, 'wb') as f:
                        for chunk in r.iter_content(chunk_size=8192):
                            f.write(chunk)
                
                downloaded_count += 1
                # ダウンロード成功後に進捗を更新
                progress_callback({'type': 'progress', 'current': i + 1})

            except requests.exceptions.RequestException as e:
                progress_callback({'type': 'error', 'text': f"Failed to download {img_url}: {e}"})
                # Ensure progress bar moves on failure as well
                progress_callback({'type': 'progress', 'current': i + 1})
        
        success_count = downloaded_count + skipped_count
        if total_images > 0 and success_count == 0:
            final_text = f"All {total_images} image downloads failed for album '{album_title}'."
            final_status = 'failure'
            progress_callback({'type': 'error', 'text': final_text})
        else:
            final_text = (f"Finished '{album_title}': "
                          f"{downloaded_count} downloaded, {skipped_count} skipped, {total_images - success_count} failed.")
            final_status = 'success'
            progress_callback({'type': 'message', 'text': final_text})

        progress_callback({'type': 'finish_album', 'title': album_title, 'status': final_status, 'text': final_text})
