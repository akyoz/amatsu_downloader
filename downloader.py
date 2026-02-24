import requests
from bs4 import BeautifulSoup
import os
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
import yt_dlp
from yt_dlp.utils import DownloadError

from selenium import webdriver
from selenium.webdriver.chrome.service import Service as ChromeService
from webdriver_manager.chrome import ChromeDriverManager
from selenium.webdriver.chrome.options import Options as ChromeOptions
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.by import By

from loggers import YtdlpLogger


