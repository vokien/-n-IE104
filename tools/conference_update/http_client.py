"""Bo client HTTP co gioi han thoi gian, dieu tiet toc do va cache.

Module cung cap ham goi tien trinh con http_worker.py va lop WikiClient
de thu thap trang WikiCFP tuan thu robots.txt, rate limit va checkpoint.
"""
import base64
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
from urllib.parse import urljoin, urlsplit
from robots import Robots

from sources import write_json

AGENT = 'IE104-Conference-Update/1.0'
BLOCKED = {401, 403, 429}


class SourceError(RuntimeError):
    """Ngoai le khi nguon du lieu bi chan, loi mang hoac phan hoi loi."""

    pass


class CrawlPaused(RuntimeError):
    """Ngoai le tam dung crawl khi cham ngan sach thoi gian chay."""

    pass


def raw_request(url, timeout=180):
    """Gui mot request HTTP qua tien trinh con http_worker.py doc lap.

    Args:
        url (str): URL nguon can tai.
        timeout (float): Thoi gian cho toi da tinh bang giay.

    Returns:
        tuple[dict, bytes]: Cap (metadata phan hoi, du lieu body dang bytes).
    """
    try:
        # Chay http_worker.py trong subprocess rieng de co the ngat khi qua han.
        response = subprocess.run([sys.executable, str(Path(__file__).with_name('http_worker.py'))],
                                  input=json.dumps({'url': url}), text=True, encoding='utf-8',
                                  capture_output=True, check=True, timeout=timeout)
    except subprocess.TimeoutExpired as error:
        raise SourceError('HTTP operation exceeded 180 seconds') from error
    except subprocess.CalledProcessError as error:
        raise SourceError('HTTP worker failed') from error
    result = json.loads(response.stdout)
    # Giai ma body tu chuoi base64 va loai khoi dict metadata.
    body = base64.b64decode(result.pop('body', ''))
    if result['status'] == 'network_error':
        raise SourceError('Network error: ' + result['error_type'] + '/' + str(result.get('reason_type'))
                          + '; errno=' + str(result.get('errno')))
    return result, body


def github_get(url):
    """Tai noi dung tu URL thuoc GitHub va bat buoc ma HTTP 200.

    Args:
        url (str): URL API hoac raw content tren GitHub.

    Returns:
        bytes: Du lieu nhi phan cua phan hoi HTTP 200.
    """
    meta, body = raw_request(url)
    if meta['status'] != 200:
        raise SourceError(f'GitHub source HTTP {meta["status"]}')
    return body


class WikiClient:
    """Client thu thap WikiCFP an toan luong, co rate gate va cache dia."""

    def __init__(self, directory, deadline, delay=5, request=raw_request):
        """Khoi tao WikiClient voi thu muc cache va han muc thoi gian.

        Args:
            directory (str | Path): Thu muc luu file cache HTML tung URL.
            deadline (float): Moc time.monotonic() toi da cho ca phien.
            delay (float): Khoang tre toi thieu giua 2 request (it nhat 5s).
            request (callable): Ham thuc thi HTTP tra ve (meta, body).
        """
        self.directory = Path(directory)
        self.deadline = deadline
        self.delay = max(5, delay)
        self.request = request
        # gate khoa nhip request toan cuc; guard bao ve cache robots/locks.
        self.gate = threading.Lock()
        self.guard = threading.Lock()
        self.robots = {}
        self.locks = {}
        self.last_start = 0
        self.stopped = threading.Event()
        self.requests = 0

    def check(self):
        """Kiem tra co dung khan cap hoac vuot han thoi gian phien khong.

        Returns:
            None: Nem SourceError hoac CrawlPaused neu khong the tiep tuc.
        """
        if self.stopped.is_set():
            raise SourceError('WikiCFP stopped after a source error')
        if time.monotonic() >= self.deadline:
            raise CrawlPaused('Job budget reached; checkpoint retained')

    def _request(self, url, end):
        """Thuc hien mot luot tai URL sau khi cho du rate-limit va kiem tra chan.

        Args:
            url (str): URL can tai tren WikiCFP.
            end (float): Moc time.monotonic() toi da cho thao tac trang nay.

        Returns:
            tuple[dict, str]: Cap (metadata HTTP, noi dung HTML da giai ma).
        """
        self.check()
        with self.gate:
            self.check()
            # Tinh thoi gian can cho de dam bao gian cach toi thieu self.delay.
            wait = max(0, self.delay - (time.monotonic() - self.last_start))
            if time.monotonic() + wait >= min(end, self.deadline):
                raise CrawlPaused('Rate-limit wait exceeds remaining budget')
            if self.stopped.wait(wait):
                raise SourceError('WikiCFP stopped')
            self.last_start = time.monotonic()
            self.requests += 1
        # Tinh thoi gian con lai cho request thuc te.
        remaining = min(end, self.deadline) - time.monotonic()
        if remaining <= 0:
            raise CrawlPaused('Job budget reached')
        meta, body = self.request(url, timeout=min(180, remaining))
        # Dung ngay lap tuc neu gap ma chan (401/403/429), khong vuot rao.
        if meta['status'] in BLOCKED:
            self.stopped.set()
            raise SourceError(f'WikiCFP blocked: HTTP {meta["status"]}; no bypass/retry')
        try:
            html = body.decode(meta.get('charset', 'utf-8'), errors='replace')
        except LookupError:
            html = body.decode('utf-8', errors='replace')
        # Phat hien trang thu thach CAPTCHA/Cloudflare va dung crawl ngay.
        if re.search(r'<title[^>]*>\s*(?:just a moment|access denied|captcha)|verify you are human|id=["\']challenge-form', html[:200000], re.I):
            self.stopped.set()
            raise SourceError('WikiCFP CAPTCHA/challenge; no bypass/retry')
        return meta, html

    def _allowed(self, url, end):
        """Tai va kiem tra quy tac robots.txt cho origin cua URL.

        Args:
            url (str): URL can kiem tra quyen thu thap.
            end (float): Moc time.monotonic() toi da cho thao tac.

        Returns:
            None: Nem SourceError neu robots.txt khong xac minh duoc hoac cam.
        """
        parsed = urlsplit(url)
        origin = f'{parsed.scheme}://{parsed.netloc}'
        # Chi tai robots.txt mot lan cho moi origin truoc luot tai trang dau.
        with self.guard:
            if origin not in self.robots:
                meta, text = self._request(origin + '/robots.txt', end)
                # Cho phep toi da 3 buoc redirect noi bo toi /robots.txt.
                for _ in range(3):
                    if meta['status'] not in (301, 302, 303, 307, 308):
                        break
                    target = urljoin(origin + '/robots.txt', meta.get('location') or '')
                    p = urlsplit(target)
                    if p.hostname not in ('www.wikicfp.com', 'wikicfp.com') or not p.path.endswith('/robots.txt'):
                        raise SourceError('Unverified robots redirect')
                    meta, text = self._request(target, end)
                robot = Robots(origin + '/robots.txt')
                # Neu 404/410 thi mac dinh cho phep; neu 200 phai la text thuan.
                if meta['status'] in (404, 410):
                    robot.parse(['User-agent: *', 'Allow: /'])
                elif meta['status'] == 200 and not text.lstrip().lower().startswith(('<html', '<!doctype')):
                    robot.parse(text.splitlines())
                else:
                    raise SourceError('Cannot verify WikiCFP robots.txt')
                # Cap nhat do tre toi thieu tu crawl-delay va request-rate.
                try:
                    crawl_delay = robot.crawl_delay(AGENT) or 0
                except (AttributeError, Exception):
                    crawl_delay = 0
                try:
                    rate = robot.request_rate(AGENT)
                except (AttributeError, Exception):
                    rate = None
                self.delay = max(self.delay, crawl_delay, rate.seconds / rate.requests if rate and rate.requests else 0)
                self.robots[origin] = robot
            allowed = self.robots[origin].can_fetch(AGENT, url)
        if not allowed:
            self.stopped.set()
            raise SourceError('WikiCFP robots disallows this URL')

    def fetch(self, url):
        """Lay noi dung HTML cua trang WikiCFP tu cache hoac qua mang.

        Args:
            url (str): URL trang WikiCFP can tai.

        Returns:
            str: Noi dung HTML da duoc kiem tra va luu cache theo SHA-256.
        """
        self.check()
        end = min(time.monotonic() + 180, self.deadline)
        parsed = urlsplit(url)
        # Xac thuc URL thuoc ten mien WikiCFP va khong chua thong tin dang nhap.
        if (parsed.hostname not in ('www.wikicfp.com', 'wikicfp.com') or parsed.username
                or parsed.password or parsed.scheme not in ('http', 'https')):
            raise SourceError('Unexpected WikiCFP URL')
        # Lay lock rieng cho tung URL de tranh tai trung lap khi da luong.
        with self.guard:
            lock = self.locks.setdefault(url, threading.Lock())
        if not lock.acquire(timeout=max(0, end - time.monotonic())):
            raise SourceError('Page cache lock exceeded the 180-second operation cap')
        try:
            cache = self.directory / (hashlib.sha256(url.encode()).hexdigest() + '.json')
            # Tra ve ngay neu cache da ton tai va khop dung URL goc.
            if cache.exists():
                record = json.loads(cache.read_text(encoding='utf-8'))
                if record.get('url') == url:
                    return record['html']
            # Toan bo thao tac trang (robots, redirect, rate wait) dung chung 1 han muc.
            current = url
            for _ in range(4):
                self._allowed(current, end)
                meta, html = self._request(current, end)
                # Xu ly toi da 3 lan chuyen huong trong cung domain WikiCFP.
                if meta['status'] in (301, 302, 303, 307, 308):
                    current = urljoin(current, meta.get('location') or '')
                    if urlsplit(current).hostname not in ('www.wikicfp.com', 'wikicfp.com'):
                        raise SourceError('WikiCFP redirected outside its domain')
                    continue
                if meta['status'] != 200:
                    raise SourceError(f'WikiCFP HTTP {meta["status"]}')
                if not html.strip() or 'html' not in meta.get('content_type', '').lower():
                    raise SourceError('WikiCFP returned non-HTML/empty response')
                # Luu ket qua thanh cong vao cache truoc khi tra ve.
                write_json(cache, {'url': url, 'html': html})
                return html
            raise SourceError('Too many WikiCFP redirects')
        finally:
            lock.release()
