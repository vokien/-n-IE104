"""
Chuan hoa du lieu, kiem tra schema va lam sach phong ve cho tap chi.

Xu ly cac truong hop bien trong data/jour.json va metadata Special
Issues thu thap tu ben ngoai.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone
from urllib.parse import urlsplit


ISSN_PATTERN = re.compile(r'^\d{4}-\d{3}[\dX]$', re.IGNORECASE)
VALID_RANKS = {'Q1', 'Q2', 'Q3', 'Q4'}
MAX_SCOPE_LENGTH = 1000
ALLOWED_KEYS = {
    'id', 'name', 'issn', 'eissn', 'publisher', 'scopus_rank',
    'h_index', 'citescore', 'citescore_year', 'sjr', 'sjr_year',
    'subject_area', 'scope_keywords', 'scope', 'homepage_url',
    'scopus_source_url', 'submission_deadlines'
}


class ValidationError(ValueError):
    """Ngoai le khi ban ghi tap chi vi pham rang buoc schema."""
    pass


def clean_text(value: any) -> str:
    """Chuan hoa khoang trang va chuoi Unicode dau vao.

    Args:
        value (any): Gia tri can lam sach (chuoi, so hoac None).

    Returns:
        str: Chuoi da chuan hoa NFC va loai bo ky tu dieu khien.
    """
    # Tra ve chuoi rong neu gia tri dau vao la None
    if value is None:
        return ''
    text = str(value)
    # Chuan hoa Unicode ve dang dung san NFC
    text = unicodedata.normalize('NFC', text)
    # Thay the ky tu dieu khien va ky tu do rong bang khoang trang
    text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200d\ufeff]', ' ', text)
    # Gop nhieu khoang trang lien tiep thanh mot khoang trang don
    return ' '.join(text.split()).strip()


def normalize_scope(
    value: any,
    max_length: int = MAX_SCOPE_LENGTH
) -> str | None:
    """Chuan hoa mo ta pham vi tap chi va cat gon theo ranh gioi tu.

    Args:
        value (any): Chuoi mo ta pham vi (scope) tho.
        max_length (int): Do dai toi da cho phep cua chuoi ket qua.

    Returns:
        str | None: Chuoi scope da lam sach, hoac None neu rong.
    """
    text = clean_text(value)
    if not text:
        return None
    # Giu nguyen neu do dai nam trong gioi han cho phep
    if len(text) <= max_length:
        return text
    # Chua 3 ky tu cho dau ba cham o cuoi chuoi
    cutoff = max(1, max_length - 3)
    # Cat tai khoang trang gan nhat de tranh dut ngang tu
    trimmed = text[:cutoff].rsplit(' ', 1)[0].rstrip(' ,;:-')
    # Phong truong hop khong co khoang trang nao truoc diem cat
    if not trimmed:
        trimmed = text[:cutoff].rstrip()
    return f"{trimmed}..."


def normalize_issn(value: any) -> str | None:
    """Kiem tra va dinh dang ma ISSN 8 ky tu theo mau XXXX-XXXX.

    Args:
        value (any): Ma ISSN tho (co the chua dau cach, gach noi).

    Returns:
        str | None: Ma ISSN hop le dang 1234-5678/1234-567X, hoac None.
    """
    if not value:
        return None
    raw = str(value).strip().upper()
    # Loai bo moi ky tu khong phai chu so hoac chu X
    cleaned = re.sub(r'[^0-9X]', '', raw)
    # Chi chap nhan ma du 8 ky tu va khop bieu thuc chinh quy ISSN
    if len(cleaned) == 8:
        formatted = f"{cleaned[:4]}-{cleaned[4:]}"
        if ISSN_PATTERN.match(formatted):
            return formatted
    return None


def normalize_rank(value: any, sjr: float = 0.0) -> str:
    """Chuan hoa xep hang Scopus ve mot trong bon nhom Q1, Q2, Q3, Q4.

    Args:
        value (any): Chuoi xep hang tho (vi du 'Q1', 'q2', 'Scopus Q3').
        sjr (float): Chi so SJR du phong khi thieu xep hang truc tiep.

    Returns:
        str: Xep hang chuan hoa ('Q1', 'Q2', 'Q3' hoac 'Q4').
    """
    if value:
        text = str(value).strip().upper()
        # Trich xuat nhom Q1-Q4 doc lap theo ranh gioi tu
        match = re.search(r'\b(Q[1-4])\b', text)
        if match:
            return match.group(1)
    # Uoc luong phan hang du phong dua theo nguong chi so SJR
    if sjr >= 0.7:
        return 'Q1'
    if sjr >= 0.4:
        return 'Q2'
    if sjr >= 0.2:
        return 'Q3'
    return 'Q4'


def safe_float(value: any, default: float = 0.0, digits: int = 3) -> float:
    """Chuyen doi gia tri hon hop thanh so thuc khong am an toan.

    Args:
        value (any): Gia tri dau vao (int, float, str hoac None).
        default (float): Gia tri mac dinh khi chuyen doi that bai.
        digits (int): So chu so thap phan can lam tron.

    Returns:
        float: So thuc khong am da lam tron, hoac default neu loi.
    """
    if value is None:
        return default
    if isinstance(value, (int, float)):
        # Loai bo gia tri am hoac NaN (value != value)
        if value < 0 or value != value:  # handle negative or NaN
            return default
        return round(float(value), digits)
    try:
        # Ho tro dau phay thap phan kieu chau Au: '1,23' -> 1.23
        text = str(value).strip().replace(',', '.')
        val = float(text)
        # Kiem tra lai gia tri am hoac NaN sau khi ep kieu
        if val < 0 or val != val:
            return default
        return round(val, digits)
    except (ValueError, TypeError):
        return default


def safe_int(value: any, default: int = 0) -> int:
    """Chuyen doi gia tri hon hop thanh so nguyen khong am an toan.

    Args:
        value (any): Gia tri dau vao (int, str hoac None).
        default (int): Gia tri mac dinh neu khong the phan tich.

    Returns:
        int: So nguyen >= 0, hoac default khi du lieu loi.
    """
    if value is None:
        return default
    if isinstance(value, int):
        # Dam bao ket qua khong am
        return max(0, value)
    try:
        # Chi lay phan nguyen truoc dau cham va loc bo ky tu phi so
        text = re.sub(r'\D', '', str(value).split('.')[0])
        return int(text) if text else default
    except (ValueError, TypeError):
        return default


def safe_url(value: any) -> str | None:
    """Kiem tra va chi giu lai URL su dung giao thuc http hoac https.

    Args:
        value (any): Duong dan URL can kiem tra.

    Returns:
        str | None: URL hop le da cat khoang trang, hoac None.
    """
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    try:
        parsed = urlsplit(text)
        # Tu choi scheme nguy hiem (javascript:, ftp:) hoac thieu host
        if parsed.scheme in ('http', 'https') and parsed.netloc:
            return text
    except Exception:
        pass
    return None


def unique_string_list(items: any) -> list[str]:
    """Loai bo phan tu trung lap va rong trong danh sach, giu thu tu.

    Args:
        items (any): Danh sach chuoi hoac mot chuoi don le.

    Returns:
        list[str]: Danh sach chuoi sach, khong trung lap (khong phan
            biet chu hoa/thuong).
    """
    if not items:
        return []
    # Boc chuoi don thanh danh sach mot phan tu de xu ly thong nhat
    if isinstance(items, str):
        items = [items]
    seen = set()
    result = []
    for item in items:
        text = clean_text(item)
        # So sanh theo chu thuong de tranh trung lap khac kieu viet hoa
        if text and text.lower() not in seen:
            seen.add(text.lower())
            result.append(text)
    return result


def normalize_deadline(dl: dict, current_year: int = 2026) -> dict | None:
    """Chuan hoa mot muc han nop Special Issue theo schema cua hoi nghi.

    Args:
        dl (dict): Doi tuong han nop tho chua deadline, comment, link.
        current_year (int): Nam mac dinh neu ban ghi thieu year.

    Returns:
        dict | None: Doi tuong deadline chuan AoE/ISO, hoac None.
    """
    if not isinstance(dl, dict):
        return None
    
    comment = clean_text(dl.get('comment', 'Special Issue'))
    link = safe_url(dl.get('link'))
    year = safe_int(dl.get('year'), default=current_year)
    
    raw_stamp = dl.get('deadline')
    date_str = None
    iso_stamp = None
    
    if raw_stamp:
        try:
            # Phan tich chuoi ngay YYYY-MM-DD hoac dinh dang ISO 8601
            stamp_str = str(raw_stamp).strip()
            # Neu chi co ngay YYYY-MM-DD, gan cuoi ngay theo mui gio AoE
            if re.match(r'^\d{4}-\d{2}-\d{2}$', stamp_str):
                date_str = stamp_str
                # Ap dung moc cuoi ngay AoE (UTC-12)
                iso_stamp = f"{date_str}T23:59:59-12:00"
            else:
                # Doi hau to Z sang +00:00 de tuong thich fromisoformat
                clean_stamp = stamp_str.replace('Z', '+00:00')
                dt = datetime.fromisoformat(clean_stamp)
                date_str = dt.strftime('%Y-%m-%d')
                iso_stamp = dt.isoformat()
        except Exception:
            pass

    # Du phong doc tu deadline_dates.deadline neu truong chinh bi thieu
    if not date_str and isinstance(dl.get('deadline_dates'), dict):
        fallback_date = dl['deadline_dates'].get('deadline')
        if fallback_date and re.match(r'^\d{4}-\d{2}-\d{2}$', str(fallback_date)):
            date_str = str(fallback_date)
            iso_stamp = f"{date_str}T23:59:59-12:00"

    # Bo qua neu khong trich xuat duoc ngay va timestamp hop le
    if not date_str or not iso_stamp:
        return None

    res = {
        'year': year,
        'deadline': iso_stamp,
        'comment': comment,
        'deadline_dates': {
            'deadline': date_str
        }
    }
    if link:
        res['link'] = link
    return res


def normalize_journal(record: dict, fallback_index: int = 1) -> dict:
    """Lam sach va kiem tra nghiem ngat mot ban ghi tap chi don le.

    Khong bao gio crash voi cac truong hop bien; tu dong gan gia tri
    mac dinh an toan cho cac truong phu.

    Args:
        record (dict): Ban ghi tap chi tho can chuan hoa.
        fallback_index (int): Chi so du phong de tao ma JOUR-xxxx.

    Returns:
        dict: Ban ghi tap chi da chuan hoa day du theo schema.

    Raises:
        ValidationError: Khi record sai kieu hoac thieu ten tap chi.
    """
    if not isinstance(record, dict):
        raise ValidationError('Journal record must be a dictionary')

    # 1. Dinh danh va ten tap chi
    jid = clean_text(record.get('id'))
    if not jid:
        jid = f"JOUR-{fallback_index:04d}"

    name = clean_text(record.get('name'))
    if not name:
        raise ValidationError(f'Journal {jid} is missing a valid name')

    # 2. ISSN va eISSN (uu tien dinh dang chuan, ho tro trich xuat mem)
    issn = normalize_issn(record.get('issn'))
    eissn = normalize_issn(record.get('eissn'))
    if not issn and not eissn:
        # Neu ca hai khong dat chuan, thu loc lay dung 8 ky tu 0-9/X
        raw_i = re.sub(r'[^0-9X]', '', str(record.get('issn') or ''))
        raw_e = re.sub(r'[^0-9X]', '', str(record.get('eissn') or ''))
        if len(raw_i) == 8:
            issn = f"{raw_i[:4]}-{raw_i[4:]}"
        elif len(raw_e) == 8:
            eissn = f"{raw_e[:4]}-{raw_e[4:]}"

    # 3. Nha xuat ban
    publisher = clean_text(record.get('publisher')) or 'Unknown Publisher'

    # 4. Cac chi so khoa hoc (SJR, CiteScore, H-index va nam cap nhat)
    sjr = safe_float(record.get('sjr'), default=0.0, digits=3)
    citescore = safe_float(record.get('citescore'), default=0.0, digits=1)
    h_index = safe_int(record.get('h_index'), default=0)
    
    current_year = 2026
    citescore_year = safe_int(record.get('citescore_year'), default=current_year - 1)
    sjr_year = safe_int(record.get('sjr_year'), default=current_year - 1)

    # 5. Phan hang Scopus (Q1 - Q4)
    scopus_rank = normalize_rank(record.get('scopus_rank'), sjr=sjr)

    # 6. Linh vuc, tu khoa va pham vi (scope)
    subject_area = unique_string_list(record.get('subject_area'))
    if not subject_area:
        subject_area = ['General Multidisciplinary']

    scope_keywords = unique_string_list(record.get('scope_keywords'))
    scope = normalize_scope(record.get('scope'))

    # 7. Cac duong dan URL tham chieu
    homepage_url = safe_url(record.get('homepage_url'))
    scopus_source_url = safe_url(record.get('scopus_source_url'))

    output = {
        'id': jid,
        'name': name,
        'issn': issn,
        'eissn': eissn,
        'publisher': publisher,
        'scopus_rank': scopus_rank,
        'h_index': h_index,
        'citescore': citescore,
        'citescore_year': citescore_year,
        'sjr': sjr,
        'sjr_year': sjr_year,
        'subject_area': subject_area,
        'scope_keywords': scope_keywords,
        'scope': scope,
        'homepage_url': homepage_url,
        'scopus_source_url': scopus_source_url,
    }

    # 8. Han nop Special Issues (neu co) - Lua chon B
    deadlines = record.get('submission_deadlines')
    if isinstance(deadlines, list) and deadlines:
        norm_deadlines = [normalize_deadline(dl, current_year) for dl in deadlines]
        valid_deadlines = [d for d in norm_deadlines if d is not None]
        if valid_deadlines:
            output['submission_deadlines'] = valid_deadlines

    return output


def normalize_all(records: list[dict]) -> tuple[list[dict], dict]:
    """Chuan hoa toan bo danh sach ban ghi tap chi va thong ke loi.

    Args:
        records (list[dict]): Danh sach cac ban ghi tap chi tho.

    Returns:
        tuple[list[dict], dict]: Bo doi (danh sach tap chi sach, bao cao
            chan doan gom so luong hop le, bi loai va phan bo Q1-Q4).
    """
    cleaned = []
    report = {
        'total_input': len(records),
        'accepted': 0,
        'rejected': 0,
        'rank_counts': {'Q1': 0, 'Q2': 0, 'Q3': 0, 'Q4': 0},
        'with_deadlines': 0,
        'errors': []
    }

    seen_ids = set()

    for idx, rec in enumerate(records, start=1):
        try:
            item = normalize_journal(rec, fallback_index=idx)
            # Dam bao ma dinh danh ID la duy nhat trong tap ket qua
            if item['id'] in seen_ids:
                item['id'] = f"{item['id']}-{idx}"
            seen_ids.add(item['id'])

            cleaned.append(item)
            report['accepted'] += 1
            report['rank_counts'][item['scopus_rank']] += 1
            if 'submission_deadlines' in item:
                report['with_deadlines'] += 1
        except Exception as e:
            # Ghi nhan ban ghi loi ma khong lam gian doan toan bo lo
            report['rejected'] += 1
            report['errors'].append({'index': idx, 'error': str(e)})

    return cleaned, report
