"""Lam sach du lieu venue offline dung chung cho pipeline va notebook.

Module cung cap cac buoc chuan hoa van ban, dinh danh, chi so, URL,
moc thoi gian va kiem dinh cau truc dau ra ma khong ghi de nguon goc.
"""
from __future__ import annotations

import copy
import hashlib
import ipaddress
import json
import math
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import pandas as pd

COMMON = ['id', 'name', 'issn', 'eissn', 'publisher', 'h_index',
          'citescore', 'citescore_year', 'sjr', 'sjr_year', 'subject_area',
          'scope_keywords', 'scope', 'homepage_url', 'scopus_source_url']
SCHEMAS = {'journal': set(COMMON + ['scopus_rank']),
           'conference': set(COMMON + ['acronym', 'core_rank', 'submission_deadlines']) -
                         {'h_index', 'citescore', 'citescore_year', 'sjr', 'sjr_year', 'scopus_source_url'}}
FILENAMES = {'journal': 'jour.json', 'conference': 'conf.json'}
NUMBERS = ('h_index', 'citescore', 'sjr', 'citescore_year', 'sjr_year')
ARRAYS = ('subject_area', 'scope_keywords', 'submission_deadlines')
MARKERS = {'', '?', '.', 'n/a', 'na', 'nan', 'nat', 'null', 'none', 'non'}
MEANINGS = {
    'id': 'Mã JOUR-XXXX hoặc CONF-XXX; giữ nguyên định danh đầu vào',
    'name': 'Tên đầy đủ của tạp chí hoặc hội nghị',
    'acronym': 'Tên viết tắt của hội nghị',
    'type': 'Loại venue: journal hoặc conference',
    'issn': 'ISSN bản in của nguồn xuất bản',
    'eissn': 'ISSN bản điện tử của nguồn xuất bản',
    'publisher': 'Nhà xuất bản tạp chí hoặc proceedings của hội nghị',
    'scopus_rank': 'Q1–Q4 theo SCImago SJR Best Quartile của journal',
    'core_rank': 'Hạng ICORE2026: A*, A, B, C, nhãn gốc như National: japan hoặc null',
    'h_index': 'H-index tích lũy của nguồn xuất bản khớp SCImago',
    'citescore': 'CiteScore của nguồn xuất bản theo Scopus',
    'citescore_year': 'Năm của CiteScore, dạng số nguyên hoặc null',
    'sjr': 'SJR; ưu tiên SCImago, Scopus là nguồn dự phòng',
    'sjr_year': 'Năm của SJR, dạng số nguyên hoặc null',
    'subject_area': 'Danh sách ngành theo nhãn ASJC của Scopus hoặc FoR của ICORE',
    'scope_keywords': 'Danh sách chủ đề có sẵn trong nguồn thu thập, không tự suy diễn',
    'scope': 'Mô tả ngắn về phạm vi, mục tiêu và chủ đề nghiên cứu của nguồn xuất bản',
    'submission_deadlines': 'Các kỳ/vòng và mốc thời gian; có timeline chưa chắc có hạn nộp bài',
    'homepage_url': 'Trang chủ tạp chí hoặc trang kỳ hội nghị; chỉ kiểm tra cú pháp URL',
    'scopus_source_url': 'Liên kết hồ sơ nguồn xuất bản trên Scopus',
}


def digest(path):
    """Tinh ma bam SHA-256 cho noi dung file tren dia.

    Args:
        path (str | Path): Duong dan toi file can bam.

    Returns:
        str: Chuoi hex SHA-256 dai 64 ky tu.
    """
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def text(value):
    """Chuan hoa Unicode NFC va gom nhieu khoang trang thanh mot dau cach.

    Args:
        value (str): Chuoi van ban dau vao.

    Returns:
        str: Chuoi da chuan hoa va cat khoang trang hai dau.
    """
    return re.sub(r'\s+', ' ', unicodedata.normalize('NFC', value)).strip()


def key(value):
    """Tao khoa so sanh chuan hoa NFKC va khong phan biet hoa thuong.

    Args:
        value (str): Chuoi van ban can tao khoa.

    Returns:
        str: Chuoi khoa da chuan hoa de phat hien trung lap.
    """
    return unicodedata.normalize('NFKC', text(value)).casefold()


def missing(value):
    """Kiem tra gia tri co duoc coi la rong hoac thieu du lieu hay khong.

    Args:
        value (Any): Gia tri truong bat ky trong ban ghi.

    Returns:
        bool: True neu la None, chuoi rong hoac danh sach rong.
    """
    return value is None or value == '' or value == []


def change(row, field, value, reason, audit, path=None):
    """Cap nhat truong cua ban ghi va ghi log audit neu gia tri thay doi.

    Args:
        row (dict): Ban ghi hoac phan tu con dang duoc sua.
        field (str): Ten truong can cap nhat.
        value (Any): Gia tri moi sau lam sach.
        reason (str): Ly do thay doi de luu vao nhat ky audit.
        audit (dict): Tu dien luu vet thay doi va van de.
        path (str | None): Duong dan truong day du (neu la phan tu con).

    Returns:
        None: Cap nhat truc tiep row va audit['changes'].
    """
    before = row.get(field)
    # Kiem tra ca kieu du lieu (vi du int vs float/bool) lan gia tri.
    if type(before) is not type(value) or before != value:
        audit['changes'].append({'id': audit.get('current_id', row.get('id')),
                                 'field': path or field, 'before': copy.deepcopy(before),
                                 'after': copy.deepcopy(value), 'reason': reason})
        row[field] = value


def issue(audit, record_id, field, reason, value=None):
    """Ghi nhan mot canh bao/van de du lieu vao danh sach audit['issues'].

    Args:
        audit (dict): Tu dien audit cua phien lam sach.
        record_id (str): Ma dinh danh ban ghi gap van de.
        field (str): Ten truong hoac duong dan truong gap loi.
        reason (str): Ma ly do cua van de du lieu.
        value (Any): Gia tri goc gay ra van de (neu co).

    Returns:
        None: Them ban ghi van de vao audit['issues'].
    """
    audit['issues'].append({'id': record_id, 'field': field, 'reason': reason,
                            'value': copy.deepcopy(value)})


def load_input(path, kind):
    """Nap file JSON dau vao, kiem tra schema va khoi tao doi tuong audit.

    Args:
        path (str | Path): Duong dan file JSON (jour.json hoac conf.json).
        kind (str): Loai venue ('journal' hoac 'conference').

    Returns:
        tuple[list[dict], dict]: Cap (danh sach ban ghi, dict audit khoi tao).
    """
    path = Path(path)
    rows = json.loads(path.read_text(encoding='utf-8'))
    # Giu nguyen file cu tren dia nhung chap nhan va go truong 'type' cu neu khop.
    ignored = []
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, dict) and 'type' in row:
                if row['type'] != kind:
                    raise ValueError(f"Source type does not match selected schema: {row.get('id')}")
                row.pop('type')
                ignored = ['type']
    check_structure(rows, kind)
    return rows, {'input_path': str(path.resolve()), 'input_sha256': digest(path),
                  'kind': kind, 'ignored_input_fields': ignored, 'changes': [], 'issues': []}


def check_structure(rows, kind):
    """Kiem tra cau truc danh sach, schema tung ban ghi va dinh dang ID.

    Args:
        rows (list[dict]): Danh sach ban ghi can kiem tra.
        kind (str): Loai venue ('journal' hoac 'conference').

    Returns:
        None: Nem ValueError neu schema, ID hoac ten khong hop le.
    """
    if kind not in SCHEMAS or not isinstance(rows, list) or not rows:
        raise ValueError('Expected a nonempty journal or conference array')
    pattern = r'JOUR-\d{4,}' if kind == 'journal' else r'CONF-\d{3,}'
    seen = set()
    for row in rows:
        # Moi ban ghi phai khop chinh xac tap khoa cua schema tuong ung.
        if not isinstance(row, dict) or set(row) != SCHEMAS[kind]:
            raise ValueError('Unexpected venue schema')
        identifier = row['id']
        # ID phai dung dinh dang, so thu tu > 0 va khong trung lap.
        if (not isinstance(identifier, str) or not re.fullmatch(pattern, identifier)
                or int(identifier.split('-')[1]) == 0 or identifier in seen):
            raise ValueError(f'Invalid or duplicate ID: {identifier}')
        if not isinstance(row['name'], str) or not text(row['name']):
            raise ValueError(f'Invalid required metadata: {identifier}')
        seen.add(identifier)


def normalize_missing(rows, audit):
    """Chuan hoa cac dau hieu gia tri thieu (N/A, null, nan...) thanh []/None.

    Args:
        rows (list[dict]): Danh sach ban ghi can chuan hoa.
        audit (dict): Tu dien audit ghi nhan thay doi.

    Returns:
        None: Cap nhat truc tiep danh sach rows.
    """
    for row in rows:
        for field, value in list(row.items()):
            if field in ('id', 'name', 'type', 'acronym'):
                continue
            is_marker = isinstance(value, str) and value.strip().casefold() in MARKERS
            if value is None or is_marker:
                change(row, field, [] if field in ARRAYS else None, 'missing_value', audit)


def normalize_text(rows, audit):
    """Chuan hoa Unicode va khoang trang cho cac truong van ban chinh.

    Args:
        rows (list[dict]): Danh sach ban ghi can chuan hoa.
        audit (dict): Tu dien audit ghi nhan thay doi.

    Returns:
        None: Cap nhat truc tiep cac truong van ban trong rows.
    """
    for row in rows:
        for field in ('name', 'acronym', 'publisher', 'scope'):
            if field in row and row[field] is not None:
                if not isinstance(row[field], str):
                    raise ValueError(f"{row['id']}: {field} must be text")
                cleaned = text(row[field])
                change(row, field, cleaned or None, 'unicode_whitespace', audit)


def valid_issn(value):
    """Kiem tra ma ISSN 8 ky tu bang thuat toan checksum modulo 11.

    Args:
        value (str): Chuoi ISSN da bo dau gach ngang (8 ky tu).

    Returns:
        bool: True neu dung dinh dang va dung chu so kiem tra (checksum).
    """
    if not re.fullmatch(r'\d{7}[\dX]', value):
        return False
    # Nhan 7 chu so dau voi trong so giam dan tu 8 den 2, cong chu so cuoi (X=10).
    total = sum(int(c) * w for c, w in zip(value[:7], range(8, 1, -1)))
    return (total + (10 if value[-1] == 'X' else int(value[-1]))) % 11 == 0


def normalize_identifiers(rows, audit):
    """Chuan hoa ma ISSN/eISSN va xep hang scopus_rank/core_rank.

    Args:
        rows (list[dict]): Danh sach ban ghi can chuan hoa.
        audit (dict): Tu dien audit ghi nhan thay doi va loi checksum/rank.

    Returns:
        None: Cap nhat truc tiep cac truong dinh danh va xep hang.
    """
    for row in rows:
        # Chuan hoa ISSN va eISSN ve dang XXXX-XXXX hoac None neu sai checksum.
        for field in ('issn', 'eissn'):
            value = row[field]
            if value is None:
                continue
            compact = re.sub(r'[-\s]', '', str(value)).upper()
            cleaned = compact[:4] + '-' + compact[4:] if valid_issn(compact) else None
            if cleaned is None:
                issue(audit, row['id'], field, 'invalid_issn_checksum', value)
            change(row, field, cleaned, 'issn_format_or_invalid', audit)
        # Chuan hoa hang Q1-Q4 cho journal hoac A*/A/B/C/nhan dac thu cho conference.
        rank_field = 'scopus_rank' if audit['kind'] == 'journal' else 'core_rank'
        value = row[rank_field]
        if value is None:
            continue
        rank = text(str(value)).upper()
        if rank_field == 'scopus_rank':
            cleaned = rank if rank in {'Q1', 'Q2', 'Q3', 'Q4'} else None
        else:
            cleaned = (rank if rank in {'A*', 'A', 'B', 'C'} else
                       None if re.match(r'^un[\s_-]*ranked\b', rank, flags=re.I) else text(str(value)))
        if cleaned is None:
            issue(audit, row['id'], rank_field, 'unranked_or_invalid', value)
        change(row, rank_field, cleaned, 'rank_format', audit)


def normalize_numbers(rows, audit):
    """Chuan hoa cac chi so so hoc (h_index, citescore, sjr va nam) va tinh dong bo.

    Args:
        rows (list[dict]): Danh sach ban ghi can chuan hoa.
        audit (dict): Tu dien audit ghi nhan thay doi va chi so khong hop le.

    Returns:
        None: Cap nhat cac truong so va xoa nam neu chi so tuong ung la None.
    """
    for row in rows:
        for field in NUMBERS:
            if field not in row:
                continue
            value = row[field]
            if value is None:
                continue
            try:
                # Tu choi boolean vi trong Python bool la lop con cua int.
                if isinstance(value, bool):
                    raise ValueError('Boolean is not a metric')
                numeric = float(value)
                if not math.isfinite(numeric) or numeric < 0:
                    raise ValueError('Nonfinite or negative metric')
                if field == 'h_index' or field.endswith('_year'):
                    if not numeric.is_integer() or (field.endswith('_year') and not 1000 <= numeric <= 9999):
                        raise ValueError('Invalid integer/year')
                    cleaned = int(numeric)
                else:
                    cleaned = numeric
            except (ValueError, TypeError, OverflowError):
                cleaned = None
                issue(audit, row['id'], field, 'invalid_number', value)
            change(row, field, cleaned, 'numeric_type_or_invalid', audit)
        # Dam bao nam chi ton tai khi chi so citescore/sjr tuong ung khac None.
        for metric in ('citescore', 'sjr'):
            if metric not in row:
                continue
            year = metric + '_year'
            if row[metric] is None and row[year] is not None:
                change(row, year, None, 'year_without_metric', audit)
            elif row[metric] is not None and row[year] is None:
                issue(audit, row['id'], year, 'metric_without_year', row[metric])


def normalize_lists(rows, audit):
    """Lam sach va khu trung lap cho subject_area va scope_keywords.

    Args:
        rows (list[dict]): Danh sach ban ghi can chuan hoa.
        audit (dict): Tu dien audit ghi nhan thay doi va phan tu loi kieu.

    Returns:
        None: Cap nhat mang chuoi da chuan hoa va khu trung theo key().
    """
    for row in rows:
        for field in ('subject_area', 'scope_keywords'):
            if field not in row:
                continue
            values = row[field]
            if not isinstance(values, list):
                raise ValueError(f"{row['id']}: {field} must be an array")
            seen, cleaned = set(), []
            for value in values:
                if not isinstance(value, str):
                    issue(audit, row['id'], field, 'nontext_list_element', value)
                    continue
                term = text(value)
                normalized = key(term)
                if term and normalized not in seen:
                    seen.add(normalized)
                    cleaned.append(term)
            change(row, field, cleaned, 'list_cleanup_deduplication', audit)


def valid_url(value):
    """Kiem tra cu phap URL HTTP/HTTPS hop le (host IDNA/IP, port, khong userinfo).

    Args:
        value (str): Chuoi URL can kiem tra.

    Returns:
        bool: True neu URL dat chuan cu phap an toan.
    """
    try:
        parts = urlsplit(value)
        if parts.scheme not in ('http', 'https') or not parts.hostname or re.search(r'\s', value):
            return False
        if parts.username or parts.password:
            return False
        parts.port  # Kiem tra cu phap so cong neu co.
        host = parts.hostname.encode('idna').decode('ascii')
        try:
            ipaddress.ip_address(host)
            return True
        except ValueError:
            # Xac thuc tung nhan ten mien theo RFC 1035/1123.
            return ('.' in host and all(re.fullmatch(r'[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?', x)
                                        for x in host.rstrip('.').split('.')))
    except (ValueError, UnicodeError):
        return False


def clean_url(value):
    """Lam sach ky tu an va khoi phuc URL duy nhat neu co trong chuoi nhieu.

    Args:
        value (Any): Gia tri URL dau vao.

    Returns:
        str | None: URL hop le hoac None neu khong the phuc hoi duy nhat.
    """
    if value is None:
        return None
    if not isinstance(value, str):
        return None
    cleaned = unicodedata.normalize('NFC', value).strip()
    # Loai bo soft hyphen, zero-width space va BOM thuong lan vao URL.
    cleaned = cleaned.translate({ord(c): None for c in '\u00ad\u200b\ufeff'})
    if valid_url(cleaned):
        return cleaned
    candidates = {s for s in re.findall(r'https?://[^\s<>"\']+', cleaned) if valid_url(s)}
    # Khong tu dien ten mien; chi lay lai neu tim thay dung 1 URL day du trong nguon.
    return next(iter(candidates)) if len(candidates) == 1 else None


def normalize_urls(rows, audit):
    """Chuan hoa truong homepage_url va scopus_source_url trong danh sach ban ghi.

    Args:
        rows (list[dict]): Danh sach ban ghi can chuan hoa.
        audit (dict): Tu dien audit ghi nhan thay doi va URL khong phuc hoi duoc.

    Returns:
        None: Cap nhat truc tiep cac truong URL trong rows.
    """
    for row in rows:
        for field in ('homepage_url', 'scopus_source_url'):
            if field not in row:
                continue
            value = row[field]
            cleaned = clean_url(value)
            if value is not None and cleaned is None:
                issue(audit, row['id'], field, 'unrecoverable_url', value)
            change(row, field, cleaned, 'url_syntax', audit)


def utc_timestamp(value):
    """Chuan hoa chuoi ngay-gio co mui gio ve dinh dang ISO-8601 UTC (hau to Z).

    Args:
        value (str): Chuoi thoi gian day du co kem thong tin mui gio.

    Returns:
        str: Chuoi UTC chuan dang YYYY-MM-DDTHH:MM:SSZ.
    """
    if not isinstance(value, str) or not re.match(r'^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}', value):
        raise ValueError('Full date/time is required')
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        raise ValueError('Timezone is required')
    return parsed.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


def fixed_offset_timestamp(value, zone):
    """Quy doi thoi gian chua co tzinfo sang UTC dua theo chuoi offset co dinh.

    Args:
        value (str): Chuoi ngay gio goc (co the chua co offset).
        zone (str): Chuoi mui gio dang UTC/GMT hoac UTC+/-H[:MM].

    Returns:
        str | None: Chuoi UTC dang YYYY-MM-DDTHH:MM:SSZ hoac None neu khong doi duoc.
    """
    if not isinstance(value, str) or not re.match(r'^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}', value):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if parsed.tzinfo is not None:
            return utc_timestamp(value)
        match = re.fullmatch(r'(?:UTC|GMT)?([+-])(\d{1,2})(?::?(\d{2}))?', str(zone).strip(), re.I)
        if zone in ('UTC', 'GMT'):
            offset = 0
        elif match:
            hours, minutes = int(match[2]), int(match[3] or 0)
            # Kiem tra bien hop le cua offset mui gio (toi da +/-14:00).
            if hours > 14 or minutes > 59 or (hours == 14 and minutes):
                return None
            offset = (hours * 60 + minutes) * (1 if match[1] == '+' else -1)
        else:
            return None
        parsed = parsed.replace(tzinfo=timezone(timedelta(minutes=offset)))
        return parsed.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')
    except (ValueError, TypeError, OverflowError):
        return None


def normalize_timelines(rows, audit):
    """Chuan hoa URL, moc UTC va trang thai chuyen doi mui gio cua cac vong nop bai.

    Args:
        rows (list[dict]): Danh sach ban ghi hoi nghi.
        audit (dict): Tu dien audit ghi nhan thay doi va mui gio chua giai quyet.

    Returns:
        None: Cap nhat truc tiep mang submission_deadlines trong rows.
    """
    if audit['kind'] != 'conference':
        return
    for row in rows:
        if not isinstance(row['submission_deadlines'], list):
            raise ValueError('submission_deadlines must be an array')
        for i, timeline in enumerate(row['submission_deadlines']):
            if not isinstance(timeline, dict):
                raise ValueError('A timeline round must be an object')
            audit['current_id'] = row['id']
            prefix = f'submission_deadlines[{i}]'
            # Lam sach URL dinh kem cua vong nop bai neu co.
            if 'link' in timeline:
                cleaned = clean_url(timeline['link'])
                if timeline['link'] is not None and cleaned is None:
                    issue(audit, row['id'], prefix + '.link', 'unrecoverable_url', timeline['link'])
                change(timeline, 'link', cleaned, 'url_syntax', audit, prefix + '.link')
            statuses = timeline.get('utc_status', {})
            dates = timeline.get('deadline_dates', {})
            originals = timeline.get('original_deadlines', {})
            for field, status in list(statuses.items()):
                if status == 'converted':
                    # Xac minh va dinh dang lai chuoi UTC da chuyen doi.
                    try:
                        cleaned = utc_timestamp(timeline.get(field))
                    except (ValueError, TypeError):
                        raise ValueError(f"{row['id']}: invalid converted timestamp in {prefix}.{field}")
                    change(timeline, field, cleaned, 'utc_format', audit, prefix + '.' + field)
                elif status == 'date_only':
                    # Voi moc chi co ngay, kiem tra dinh dang ISO va dam bao timestamp la None.
                    date.fromisoformat(dates[field])
                    if timeline.get(field) is not None:
                        raise ValueError('Date-only timestamp must remain null')
                elif status in ('unsupported_timezone', 'missing_timezone'):
                    # Thu quy doi lai bang offset co dinh neu chuoi zone hop le.
                    zone = timeline.get('original_timezones', {}).get(field, timeline.get('original_timezone'))
                    cleaned = fixed_offset_timestamp(originals.get(field), zone)
                    if cleaned:
                        change(timeline, field, cleaned, 'explicit_fixed_timezone_to_utc', audit, prefix + '.' + field)
                        change(statuses, field, 'converted', 'explicit_fixed_timezone_to_utc', audit,
                               prefix + '.utc_status.' + field)
                    else:
                        issue(audit, row['id'], prefix + '.' + field, 'unresolved_timezone', originals.get(field))
            if any(s == 'converted' for s in statuses.values()):
                change(timeline, 'timezone', 'UTC', 'utc_format', audit, prefix + '.timezone')
    audit.pop('current_id', None)


def frame(rows):
    """Chuyen danh sach ban ghi thanh pandas DataFrame voi kieu nullable chuan.

    Args:
        rows (list[dict]): Danh sach ban ghi sau lam sach.

    Returns:
        pd.DataFrame: Bang du lieu voi kieu Int64 cho so nguyen/nam va Float64
            cho chi so thuc.
    """
    result = pd.DataFrame(rows)
    for field in NUMBERS:
        if field not in result:
            continue
        result[field] = pd.array(result[field], dtype='Int64' if field == 'h_index' or field.endswith('_year') else 'Float64')
    return result


def profile(rows):
    """Tinh thong ke mo ta, ti le thieu, ngoai lai IQR va trung lap cua tap du lieu.

    Args:
        rows (list[dict]): Danh sach ban ghi can thong ke.

    Returns:
        dict: Bao cao profile gom so luong ban ghi, missing, thong ke so,
            outliers, duplicate_names, duplicate_terms va thong ke timelines.
    """
    result = {'records': len(rows), 'field_count': len(rows[0]), 'fields': list(rows[0]),
              'missing': {f: sum(missing(r[f]) for r in rows) for f in rows[0]},
              'numeric': {}, 'outliers': [], 'duplicate_names': [], 'duplicate_terms': {}}
    # Phat hien cac ten trung lap sau khi chuan hoa key().
    names = defaultdict(list)
    for row in rows:
        names[key(row['name'])].append(row['id'])
    result['duplicate_names'] = [{'name_key': k, 'ids': ids} for k, ids in names.items() if len(ids) > 1]
    # Dem tong so tu khoa/nganh bi trung lap trong cung mot ban ghi.
    for field in ('subject_area', 'scope_keywords'):
        if field not in rows[0]:
            continue
        result['duplicate_terms'][field] = sum(len(terms) - len({key(v) for v in terms if isinstance(v, str) and text(v)})
            for r in rows if isinstance((terms := r[field]), list))
    # Tinh phan vi Q1, Q3 va bien ngoai lai IQR cho tung truong so.
    for field in NUMBERS:
        if field not in rows[0]:
            continue
        values = pd.to_numeric(pd.Series([r[field] for r in rows]), errors='coerce').dropna()
        values = values[values.map(math.isfinite)]
        if values.empty:
            result['numeric'][field] = None
            continue
        q1, q3 = float(values.quantile(.25)), float(values.quantile(.75))
        lower, upper = q1 - 1.5 * (q3 - q1), q3 + 1.5 * (q3 - q1)
        result['numeric'][field] = {'count': int(values.count()), 'min': float(values.min()),
            'max': float(values.max()), 'mean': float(values.mean()), 'median': float(values.median()),
            'q1': q1, 'q3': q3, 'iqr_lower': lower, 'iqr_upper': upper}
        if field in ('citescore', 'sjr', 'h_index'):
            for row in rows:
                try:
                    value = float(row[field])
                except (ValueError, TypeError):
                    continue
                if math.isfinite(value) and (value < lower or value > upper):
                    result['outliers'].append({'id': row['id'], 'field': field, 'value': value})
    # Thong ke rieng cho lich han chot cua tap hoi nghi.
    if 'submission_deadlines' in rows[0]:
        result['timelines'] = {
            'conferences_with_timeline': sum(bool(r['submission_deadlines']) for r in rows),
            'conferences_with_submission_deadline': sum(any(t.get('deadline') or t.get('deadline_dates', {}).get('deadline')
                for t in r['submission_deadlines']) for r in rows),
            'rounds': sum(len(r['submission_deadlines']) for r in rows),
            'primary_deadline_status': dict(Counter(t.get('utc_status', {}).get('deadline', 'not_provided')
                for r in rows for t in r['submission_deadlines'])),
        }
    return result


def validate(rows, kind, original):
    """Kiem dinh toan ven du lieu sau lam sach so voi tap goc va rang buoc schema.

    Args:
        rows (list[dict]): Danh sach ban ghi da qua tat ca buoc lam sach.
        kind (str): Loai venue ('journal' hoac 'conference').
        original (list[dict]): Danh sach ban ghi goc truoc khi lam sach.

    Returns:
        None: Nem AssertionError/ValueError neu vi pham bat ky rang buoc nao.
    """
    check_structure(rows, kind)
    # Bao dam thu tu, so luong va danh sach ID khong bi thay doi.
    if [r['id'] for r in rows] != [r['id'] for r in original]:
        raise ValueError('Venue order, count or IDs changed')
    for row, source in zip(rows, original):
        for field in NUMBERS:
            if field not in row:
                continue
            value = row[field]
            if value is not None:
                assert not isinstance(value, bool) and isinstance(value, (int, float))
                assert math.isfinite(value) and value >= 0
                if field == 'h_index' or field.endswith('_year'):
                    assert type(value) is int
        for field in ('subject_area', 'scope_keywords'):
            if field not in row:
                continue
            assert isinstance(row[field], list)
            assert all(isinstance(v, str) and text(v) == v and v for v in row[field])
            assert len(row[field]) == len({key(v) for v in row[field]})
        if 'scope' in row:
            assert row['scope'] is None or (isinstance(row['scope'], str) and text(row['scope']) == row['scope'] and bool(row['scope']))
        for field in ('issn', 'eissn'):
            assert row[field] is None or (re.fullmatch(r'\d{4}-\d{3}[\dX]', row[field]) and valid_issn(row[field].replace('-', '')))
        for field in ('homepage_url', 'scopus_source_url'):
            if field not in row:
                continue
            assert row[field] is None or valid_url(row[field])
        rank_field = 'scopus_rank' if kind == 'journal' else 'core_rank'
        if kind == 'journal':
            assert row[rank_field] in {'Q1', 'Q2', 'Q3', 'Q4', None}
        else:
            assert row[rank_field] is None or (isinstance(row[rank_field], str)
                and text(row[rank_field]) == row[rank_field] and bool(row[rank_field])
                and not re.match(r'^un[\s_-]*ranked\b', row[rank_field], flags=re.I))
        if kind == 'conference':
            # Bao toan cac truong thoi gian goc va kiem tra chuan UTC/date_only.
            assert len(row['submission_deadlines']) == len(source['submission_deadlines'])
            for timeline, raw in zip(row['submission_deadlines'], source['submission_deadlines']):
                for field in ('original_deadlines', 'original_timezone', 'original_timezones'):
                    assert timeline.get(field) == raw.get(field)
                for field, status in timeline.get('utc_status', {}).items():
                    if status == 'converted':
                        assert timeline[field] == utc_timestamp(timeline[field])
                        assert timeline.get('timezone') == 'UTC'
                    elif status == 'date_only':
                        assert timeline.get(field) is None
                        date.fromisoformat(timeline['deadline_dates'][field])
    # Xac minh du lieu co the tuan tu hoa JSON nghiem ngat (khong NaN/Infinity).
    json.dumps(rows, ensure_ascii=False, allow_nan=False)


def run_cleaning(original, audit):
    """Chay tuan tu toan bo pipeline lam sach va kiem dinh tren ban sao du lieu.

    Args:
        original (list[dict]): Danh sach ban ghi dau vao chua sua doi.
        audit (dict): Tu dien audit dung de ghi lai log thay doi va van de.

    Returns:
        list[dict]: Danh sach ban ghi da lam sach va vuot qua validate().
    """
    rows = copy.deepcopy(original)
    for step in (normalize_missing, normalize_text, normalize_identifiers,
                 normalize_numbers, normalize_lists, normalize_urls, normalize_timelines):
        step(rows, audit)
    validate(rows, audit['kind'], original)
    return rows


