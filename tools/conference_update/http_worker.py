"""Tien trinh con thuc thi dung mot request HTTP co the bi ngat an toan.

Worker nay khong tu dong chuyen huong (redirect) va khong thu lai (retry)
nham kiem soat chat che danh sach domain cho phep va thoi gian cho.
"""
import base64
import ipaddress
import json
import os
import socket
import sys
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

AGENT = 'IE104-Conference-Update/1.0'
MAX_BYTES = 24 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    """Bo xu ly ngan urllib tu dong theo doi ma chuyen huong HTTP."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        """Tra ve None de dung viec chuyen huong va tra ma 3xx ve caller.

        Args:
            req (Request): Doi tuong request goc.
            fp: Luong phan hoi HTTP hien tai.
            code (int): Ma trang thai HTTP (301, 302, ...).
            msg (str): Thong diep trang thai tu server.
            headers: Header phan hoi cua server.
            newurl (str): URL dich trong header Location.

        Returns:
            None: Luon tra ve None de chan redirect tu dong.
        """
        return None


def request(url):
    """Thuc hien mot HTTP GET an toan toi danh sach ten mien duoc duyet.

    Kiem tra scheme, cong, ten mien cho phep, xac minh dia chi IP cong
    khai (chong SSRF), gioi han dung luong 24 MB va timeout doc body 165s.

    Args:
        url (str): Dia chi URL can tai du lieu.

    Returns:
        dict: Thong tin phan hoi gom status, location, charset,
            content_type va body duoc ma hoa base64.
    """
    parsed = urlsplit(url)
    # Chi cho phep HTTP/HTTPS, khong userinfo, cong chuan va domain whitelist.
    if (parsed.scheme not in ('http', 'https') or parsed.username or parsed.password
            or parsed.port not in (None, 80, 443) or parsed.hostname not in
            {'api.github.com', 'codeload.github.com', 'raw.githubusercontent.com', 'wikicfp.com', 'www.wikicfp.com', 'dblp.org'}):
        raise ValueError('Unapproved source URL')
    # Bat buoc HTTPS voi tat ca ten mien thuoc GitHub.
    if parsed.hostname.endswith('github.com') and parsed.scheme != 'https':
        raise ValueError('GitHub API requires HTTPS')
    # Phan giai DNS va chan moi IP noi bo/rieng tu de phong SSRF.
    addresses = socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == 'https' else 80))
    if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
        raise ValueError('Non-public destination')
    headers = {'User-Agent': AGENT, 'Accept-Encoding': 'identity'}
    # Khong bao gio gui token GitHub sang WikiCFP, codeload hoac redirect.
    if parsed.hostname == 'api.github.com':
        headers['Accept'] = 'application/vnd.github+json'
        token = os.environ.get('GH_TOKEN', '').strip()
        if token:
            headers['Authorization'] = 'Bearer ' + token
    try:
        # Mo ket noi voi NoRedirect va timeout thiet lap ket noi 30 giay.
        response = build_opener(NoRedirect()).open(Request(url, headers=headers), timeout=30)
    except HTTPError as error:
        # Giu lai doi tuong HTTPError de doc status/headers nhu phan hoi thuong.
        response = error
    with response:
        chunks, size = [], 0
        # Dat moc timeout tong cho qua trinh doc phan than phan hoi (165 giay).
        end = time.monotonic() + 165
        while True:
            if time.monotonic() >= end:
                raise TimeoutError('Response body timeout')
            # Doc tung khoi 64 KB de kiem soat bo nho va thoi gian cho.
            chunk = response.read1(64 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_BYTES:
                raise ValueError('Response too large')
            chunks.append(chunk)
        return {'status': response.code, 'location': response.headers.get('Location'),
                'charset': response.headers.get_content_charset() or 'utf-8',
                'content_type': response.headers.get('Content-Type', ''),
                'body': base64.b64encode(b''.join(chunks)).decode('ascii')}


if __name__ == '__main__':
    try:
        # Nhan URL qua stdin dang JSON tu tien trinh cha.
        result = request(json.load(sys.stdin)['url'])
    except Exception as error:
        # Tranh in header request, token hoac chi tiet ngoai le day du.
        reason = getattr(error, 'reason', error)
        result = {'status': 'network_error', 'error_type': type(error).__name__,
                  'reason_type': type(reason).__name__, 'errno': getattr(reason, 'errno', None)}
    print(json.dumps(result))
