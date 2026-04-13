from bs4 import BeautifulSoup
import requests
from pathlib import Path
from urllib.parse import urlparse
import re
import shutil
import json
import pickle
import logging
from typing import Any
import time
import re
import os


from selenium import webdriver
from selenium.webdriver.chrome.service import Service as ChromeService
from webdriver_manager.chrome import ChromeDriverManager
from selenium.webdriver.chrome.options import Options as ChromeOptions
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.by import By

class BaseDownloader:
    BASE_URL = "https://www.amatsusama-fc.com"
    LOGIN_URL = f"{BASE_URL}/login"
    MYPAGE_URL = f"{BASE_URL}/mypage"
    COOKIE_FILE = Path("session.cookie")

    def __init__(self, ffmpeg_path=None):
        self.session = requests.Session()
        self.session.proxies = {"http": "", "https": ""}
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/110.0.0.0 Safari/537.36"
        })
        self.load_cookies()
        self.driver = None
        self.ffmpeg_path = ffmpeg_path

    def load_cookies(self):
        """Loads session cookies from a file."""
        if self.COOKIE_FILE.exists():
            try:
                with open(self.COOKIE_FILE, 'rb') as f:
                    self.session.cookies.update(pickle.load(f))
                logging.info("Loaded cookies from file.")
                return True
            except (pickle.UnpicklingError, EOFError) as e:
                logging.warning(f"Could not load cookies: {e}. Starting a new session.")
                return False
        return False

    def save_cookies(self):
        """Saves session cookies to a file."""
        try:
            with open(self.COOKIE_FILE, 'wb') as f:
                pickle.dump(self.session.cookies, f)
            logging.info("Saved session cookies to file.")
        except Exception as e:
            logging.error(f"Could not save cookies: {e}")

    def close(self):
        """Clean up resources, like the Selenium driver."""
        if self.driver:
            logging.info("Closing Selenium WebDriver.")
            self.driver.quit()
            self.driver = None

    def _init_selenium_driver(self):
        """Initializes and returns a Selenium WebDriver instance."""
        if self.driver:
            return self.driver
        
        # Unset proxy environment variables before initializing the driver
        for k in list(os.environ.keys()):
            if k.lower().endswith('_proxy'):
                del os.environ[k]

        logging.info("Initializing Selenium WebDriver...")
        try:
            chrome_options = ChromeOptions()
            chrome_options.add_argument("--headless=new")
            chrome_options.add_argument("--disable-gpu")
            chrome_options.add_argument("--no-sandbox")
            chrome_options.add_argument("--disable-dev-shm-usage")
            chrome_options.add_argument("--disable-blink-features=AutomationControlled")
            chrome_options.add_argument('--proxy-server="direct://"')
            chrome_options.add_argument('--proxy-bypass-list=*')
            chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
            chrome_options.add_experimental_option('useAutomationExtension', False)
            
            service = ChromeService(ChromeDriverManager().install())
            driver = webdriver.Chrome(service=service, options=chrome_options)
            
            driver.execute_cdp_cmd('Network.setUserAgentOverride', {
                "userAgent": self.session.headers['User-Agent']
            })
            
            self.driver = driver
            return self.driver
        except Exception as e:
            raise RuntimeError(f"Selenium WebDriverの初期化に失敗しました。Chromeがインストールされているか確認してください。エラー: {e}")

    def is_logged_in(self):
        """Checks if the current session is logged in."""
        if not self.COOKIE_FILE.exists():
            return False
        try:
            response = self.session.get(self.MYPAGE_URL, allow_redirects=False)
            response.raise_for_status()
            # If we get a 200 OK and are not on the login page, we are logged in.
            if response.status_code == 200 and "login" not in response.url:
                logging.info("Session is still valid.")
                return True
            logging.info("Session is invalid or expired.")
            return False
        except requests.exceptions.RequestException as e:
            logging.warning(f"Could not verify session: {e}")
            return False

    def login(self, username, password):
        """Logs into the website and returns True on success, False on failure."""
        try:
            response = self.session.get(self.LOGIN_URL)
            response.raise_for_status()
            soup = BeautifulSoup(response.text, "html.parser")
            csrf_input = soup.find("input", {"name": "_csrf_token"})
            if not csrf_input or not csrf_input.has_attr('value'):
                raise ValueError("CSRFトークンが見つかりません。ログインページの構造が変更された可能性があります。")
            csrf_token = csrf_input['value']
            payload = {
                "_username": username,
                "_password": password,
                "_csrf_token": csrf_token,
                "_remember_me": "on",
                "_submit": ""
            }
            login_response = self.session.post(self.LOGIN_URL, data=payload, allow_redirects=True)
            login_response.raise_for_status()
            if login_response.url == self.LOGIN_URL or "ログイン" in login_response.text:
                logging.warning("Login failed: credentials may be incorrect.")
                return False
            
            logging.info("Login successful!")
            self.save_cookies() # Save cookies on successful login
            return True
        except (requests.exceptions.RequestException, KeyError, TypeError, ValueError) as e:
            logging.error(f"An error occurred during login: {e}", exc_info=True)
            return False
