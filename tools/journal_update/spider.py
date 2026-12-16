"""
HTTP client va trinh thu thap du lieu tap chi dua tren Scrapling.

Cung cap co che gioi han toc do (rate limit), tu dong thu lai theo
ham mu (exponential backoff) va doi tuong phan hoi du phong an toan.
"""

from __future__ import annotations

import logging
import time
from urllib.parse import urlsplit

try:
    from scrapling.fetchers import Fetcher
    SCRAPLING_AVAILABLE = True
except ImportError:
    SCRAPLING_AVAILABLE = False
    Fetcher = None

logger = logging.getLogger(__name__)


class SpiderError(Exception):
    """Ngoai le khi trinh thu thap gap loi nghiem trong hoac bi chan."""
    pass


class JournalSpider:
    """Trinh thu thap nhe xay dung tren nen Scrapling Fetcher.

    Ho tro gioi han toc do truy van, tu dong chuyen sang urllib khi
    thieu Scrapling va thu lai khi gap loi mang tam thoi.
    """

    def __init__(self, delay: float = 1.0, max_retries: int = 3, fetcher_cls=None):
        """Khoi tao spider voi tham so gioi han toc do va thu lai.

        Args:
            delay (float): Thoi gian cho toi thieu giua 2 request (s).
            max_retries (int): So lan thu lai toi da khi that bai.
            fetcher_cls (any): Lop Fetcher tuy chon de inject khi test.

        Returns:
            None: Ham khoi tao khong tra ve gia tri.
        """
        # Ep delay toi thieu 0.2s de tranh gui request qua don dap
        self.delay = max(0.2, delay)
        self.max_retries = max_retries
        self._last_request_time = 0.0
        # Uu tien fetcher truyen vao, nguoc lai dung Scrapling neu co
        self.fetcher = fetcher_cls or (Fetcher if SCRAPLING_AVAILABLE else None)

    def _throttle(self):
        """Ap dat khoang nghi giua cac request tuan tu de tranh bi chan.

        Args:
            Khong co.

        Returns:
            None: Cap nhat moc thoi gian gui request cuoi cung.
        """
        # Tinh thoi gian da troi qua ke tu request gan nhat
        elapsed = time.monotonic() - self._last_request_time
        if elapsed < self.delay:
            time.sleep(self.delay - elapsed)
        self._last_request_time = time.monotonic()

    def fetch(self, url: str, headers: dict | None = None, timeout: int = 15):
        """Tai noi dung URL voi co che backoff luy thua theo so lan thu.

        Args:
            url (str): Duong dan HTTP/HTTPS can truy van.
            headers (dict | None): Header HTTP bo sung (neu co).
            timeout (int): Thoi gian cho toi da cho moi lan goi (giay).

        Returns:
            any: Phan hoi cua Scrapling hoac MockResponse du phong.

        Raises:
            SpiderError: Khi URL sai giao thuc, bi HTTP 401/403/429 hoac
                het so lan thu lai ma van that bai.
        """
        # Ap dung gioi han toc do truoc moi lan gui request
        self._throttle()

        parsed = urlsplit(url)
        # Tu choi ngay URL khong dung http/https hoac thieu domain
        if parsed.scheme not in ('http', 'https') or not parsed.netloc:
            raise SpiderError(f"Invalid URL schema: {url}")

        default_headers = {
            'User-Agent': 'ScopusVenueBot/1.0 (+https://github.com/vokien/-n-IE104; educational project)',
            'Accept': 'text/html,application/xhtml+xml,application/json,application/xml;q=0.9,*/*;q=0.8'
        }
        if headers:
            default_headers.update(headers)

        last_error = None
        for attempt in range(1, self.max_retries + 1):
            try:
                if self.fetcher:
                    fetch_kwargs = {'timeout': timeout}
                    if headers:
                        fetch_kwargs['headers'] = headers
                    response = self.fetcher.get(url, **fetch_kwargs)
                    status = getattr(response, 'status', getattr(response, 'status_code', 200))
                    # Dung ngay khi bi tu choi truy cap hoac rate limit
                    if status in (401, 403, 429):
                        raise SpiderError(f"Access denied or rate limited (HTTP {status}) at {url}")
                    return response
                else:
                    # Du phong bang urllib chuan neu thieu Scrapling
                    import urllib.request
                    req = urllib.request.Request(url, headers=default_headers)
                    with urllib.request.urlopen(req, timeout=timeout) as resp:
                        content = resp.read()
                        return MockResponse(content=content, status=resp.status, url=url)
            except SpiderError:
                # Chuyen tiep SpiderError ngay ma khong thu lai vo ich
                raise
            except Exception as e:
                # Ghi nhan loi mang va cho theo ham mu 2^(attempt-1)
                last_error = e
                backoff = self.delay * (2 ** (attempt - 1))
                time.sleep(backoff)

        raise SpiderError(f"Failed to fetch {url} after {self.max_retries} attempts: {last_error}")


class MockResponse:
    """Lop phan hoi gia lap mo phong giao dien Response Scrapling."""

    def __init__(self, content: bytes, status: int, url: str):
        """Khoi tao doi tuong phan hoi gia lap tu du lieu byte tho.

        Args:
            content (bytes): Noi dung phan hoi dang byte.
            status (int): Ma trang thai HTTP.
            url (str): Duong dan URL tuong ung voi phan hoi.

        Returns:
            None: Ham khoi tao khong tra ve gia tri.
        """
        self.content = content
        self.body = content
        # Giai ma UTF-8 an toan, thay the byte loi de tranh crash
        self.text = content.decode('utf-8', errors='replace')
        self.status = status
        self.url = url

    def json(self):
        """Phan tich noi dung phan hoi dang chuoi thanh doi tuong JSON.

        Args:
            Khong co.

        Returns:
            any: Du lieu Python da giai ma tu JSON.
        """
        import json
        return json.loads(self.text)
