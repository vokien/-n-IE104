"""Bo sung metadata hoi nghi qua anh xa ICORE FoR va OpenAlex Sources API."""
from __future__ import annotations

import json
import logging
import re
import unicodedata
import urllib.request
from pathlib import Path
from urllib.parse import quote

from bs4 import BeautifulSoup

try:
    from scrapling.fetchers import Fetcher as ScraplingFetcher
except ImportError:  # pragma: no cover - fallback when scrapling is unavailable
    ScraplingFetcher = None

logger = logging.getLogger(__name__)

ICORE_LIST_URL = 'https://portal.core.edu.au/conf-ranks/'
ICORE_DETAIL_URL = 'https://portal.core.edu.au/conf-ranks/{core_id}/'
OPENALEX_SOURCES_URL = (
    'https://api.openalex.org/sources?search={query}&filter=type:conference'
    '&per-page=5&mailto=ie104@uit.edu.vn'
)
OPENALEX_SOURCES_FALLBACK_URL = (
    'https://api.openalex.org/sources?search={query}&per-page=5&mailto=ie104@uit.edu.vn'
)

POLITE_HEADERS = {
    'User-Agent': 'IE104-Conference-Lifecycle/1.0 (+https://github.com/vokien/-n-IE104; mailto:ie104@uit.edu.vn)',
    'Accept': 'application/json,text/html,*/*',
}

# Bang anh xa ma Field of Research (FoR) ANZSRC 2020 + 2008 va ICORE -> ten nganh.
FOR_CODE_MAP: dict[str, str] = {
    # ANZSRC 2020 Nhom 46: Khoa hoc Thong tin va Tinh toan
    '46': 'Computer Science',
    '4600': 'Computer Science',
    '4601': 'Applied Computing',
    '4602': 'Artificial Intelligence',
    '4603': 'Computer Vision and Multimedia',
    '4604': 'Cybersecurity and Privacy',
    '4605': 'Data Management and Data Science',
    '4606': 'Distributed Computing and Systems Software',
    '4607': 'Graphics, Augmented Reality and Games',
    '4608': 'Human-Centred Computing',
    '4609': 'Information Systems',
    '4610': 'Machine Learning',
    '4611': 'Natural Language Processing',
    '4612': 'Software Engineering',
    '4613': 'Theory of Computation',
    '4699': 'Other Information and Computing Sciences',
    # Ma ICORE cu / lien nganh
    'CSE': 'Computer Systems Engineering',
    # ANZSRC 2020 Nhom 40: Ky thuat (gan voi KHMT)
    '40': 'Engineering',
    '4006': 'Communications Engineering',
    '4007': 'Control Engineering, Mechatronics and Robotics',
    '4008': 'Electrical Engineering',
    '4009': 'Electronics, Sensors and Digital Hardware',
    '4010': 'Engineering Practice and Education',
    '4016': 'Materials Engineering',
    '4017': 'Mechanical Engineering',
    '4099': 'Other Engineering',
    # ANZSRC 2020 Nhom 49: Khoa hoc Toan hoc
    '49': 'Mathematical Sciences',
    '4901': 'Applied Mathematics',
    '4902': 'Mathematical Physics',
    '4903': 'Numerical and Computational Mathematics',
    '4904': 'Pure Mathematics',
    '4905': 'Statistics',
    '4999': 'Other Mathematical Sciences',
    # Cac nhom nganh lan can ANZSRC 2020
    '31': 'Biological Sciences',
    '3102': 'Bioinformatics and Computational Biology',
    '42': 'Health Sciences',
    '4203': 'Health Services and Systems',
    '47': 'Language, Communication and Culture',
    '4704': 'Linguistics',
    # ANZSRC 2008 Nhom 08: Khoa hoc Thong tin va Tinh toan
    '08': 'Information and Computing Sciences',
    '0800': 'Information and Computing Sciences',
    '0801': 'Artificial Intelligence and Image Processing',
    '0802': 'Computation Theory and Mathematics',
    '0803': 'Computer Software',
    '0804': 'Data Format',
    '0805': 'Distributed Computing',
    '0806': 'Information Systems',
    '0807': 'Library and Information Studies',
    '0899': 'Other Information and Computing Sciences',
    # ANZSRC 2008 Nhom 01 & 10 (Toan hoc & Cong nghe)
    '01': 'Mathematical Sciences',
    '0102': 'Applied Mathematics',
    '0103': 'Numerical and Computational Mathematics',
    '0104': 'Statistics',
    '10': 'Technology',
    '1005': 'Communications Technologies',
    '1006': 'Computer Hardware',
}

_STOP_WORDS = frozenset({
    'a', 'an', 'and', 'of', 'on', 'the', 'for', 'in', 'to', 'with',
    'international', 'conference', 'symposium', 'workshop', 'annual',
    'joint', 'proceedings', 'proceeding', 'society', 'technical', 'meeting',
    'congress', 'colloquium', 'summit', 'forum', 'track', 'series',
    'ieee', 'acm', 'ifip', 'usenix', 'sigplan', 'sigmod', 'sigcomm',
    'sigsac', 'sigir', 'sigchi', 'sigkdd', 'sigact', 'sigarch', 'sigsoft',
    'iacr', 'vldb', 'tc13', 'european', 'asian', 'pacific',
})

_ORGS = frozenset({'ieee', 'acm', 'ifip', 'usenix'})


def _clean_text(value: str | None) -> str:
    """Chuan hoa Unicode NFC va gom khoang trang thanh mot dau cach.

    Args:
        value (str | None): Chuoi van ban can lam sach.

    Returns:
        str: Chuoi sach, hoac chuoi rong neu value la None/rong.
    """
    if not value:
        return ''
    return re.sub(r'\s+', ' ', unicodedata.normalize('NFC', str(value))).strip()


def _dedupe_terms(terms: list[str]) -> list[str]:
    """Khu trung lap danh sach thuat ngu khong phan biet hoa thuong.

    Args:
        terms (list[str]): Danh sach chuoi thuat ngu dau vao.

    Returns:
        list[str]: Danh sach thuat ngu sach giu nguyen thu tu xuat hien dau.
    """
    seen: dict[str, str] = {}
    for term in terms:
        cleaned = _clean_text(term)
        if cleaned:
            seen.setdefault(cleaned.casefold(), cleaned)
    return list(seen.values())


def fetch_with_scrapling(url: str, timeout: int = 15, headers: dict[str, str] | None = None) -> bytes | None:
    """Tai du lieu tu URL qua scrapling.fetchers.Fetcher voi urllib du phong.

    Args:
        url (str): Dia chi URL can tai.
        timeout (int): Thoi gian cho toi da (giay).
        headers (dict[str, str] | None): Header bo sung ghi de POLITE_HEADERS.

    Returns:
        bytes | None: Du lieu bytes neu HTTP 200, hoac None neu loi.
    """
    req_headers = dict(POLITE_HEADERS)
    if headers:
        req_headers.update(headers)

    # Uu tien ScraplingFetcher neu thu vien scrapling da duoc cai dat.
    if ScraplingFetcher is not None:
        try:
            resp = ScraplingFetcher.get(url, headers=req_headers, timeout=timeout)
            status = getattr(resp, 'status', None)
            if status == 200:
                body = getattr(resp, 'body', b'')
                if isinstance(body, str):
                    return body.encode('utf-8')
                if isinstance(body, (bytes, bytearray)):
                    return bytes(body)
        except Exception as exc:
            logger.debug('Scrapling fetch failed for %s: %s', url, exc)

    # Du phong bang urllib chuan neu scrapling khong co hoac that bai.
    try:
        req = urllib.request.Request(url, headers=req_headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                return resp.read()
    except Exception as exc:
        logger.debug('Fallback urllib fetch failed for %s: %s', url, exc)
    return None


def parse_for_codes(core_record: dict) -> list[str]:
    """Trich xuat danh sach ma FoR khong trung lap tu ban ghi ICORE.

    Args:
        core_record (dict): Ban ghi CORE chua primary_for/secondary_for/tertiary_for.

    Returns:
        list[str]: Danh sach ma FoR viet hoa theo thu tu uu tien.
    """
    if not isinstance(core_record, dict):
        return []
    codes: list[str] = []
    seen: set[str] = set()
    for key in ('primary_for', 'secondary_for', 'tertiary_for'):
        raw = str(core_record.get(key) or '').strip()
        if not raw:
            continue
        for token in re.split(r'[\s,;]+', raw):
            code = token.strip().upper()
            if code and code not in seen:
                seen.add(code)
                codes.append(code)
    return codes


def subjects_from_core(core_record: dict, for_map: dict[str, str] | None = None) -> list[str]:
    """Anh xa cac ma FoR trong ban ghi CORE thanh ten nganh tieng Anh chuan.

    Args:
        core_record (dict): Ban ghi CORE dau vao.
        for_map (dict[str, str] | None): Bang anh xa bo sung ghi de FOR_CODE_MAP.

    Returns:
        list[str]: Danh sach ten nganh da khu trung lap.
    """
    mapping = FOR_CODE_MAP if for_map is None else {**FOR_CODE_MAP, **for_map}
    subjects: list[str] = []
    for code in parse_for_codes(core_record):
        label = mapping.get(code)
        # Lui ve ma nhom 2 chu so dau neu ma 4 chu so khong co trong bang.
        if not label and len(code) == 4 and code[:2] in mapping:
            label = mapping[code[:2]]
        if label:
            subjects.append(label)
    return _dedupe_terms(subjects)


def parse_icore_detail_html(html: str) -> dict:
    """Phan tich ma va nhan Field Of Research tu trang chi tiet ICORE HTML.

    Args:
        html (str): Ma nguon HTML cua trang chi tiet hoi nghi ICORE.

    Returns:
        dict: Dict gom for_codes, for_labels (code -> label) va subjects.
    """
    soup = BeautifulSoup(html, 'html.parser')
    for_labels: dict[str, str] = {}
    for_codes: list[str] = []

    text = soup.get_text('\n', strip=True)
    pattern = re.compile(r'Field Of Research:\s*([A-Za-z0-9]+)\s*-\s*([^\n†]+)', re.I)
    for match in pattern.finditer(text):
        code = match.group(1).strip().upper()
        label = _clean_text(match.group(2).rstrip('† '))
        if code and label:
            for_labels.setdefault(code, label)
            if code not in for_codes:
                for_codes.append(code)

    return {
        'for_codes': for_codes,
        'for_labels': for_labels,
        'subjects': _dedupe_terms([for_labels[c] for c in for_codes]),
    }


def fetch_icore_conference_info(
    core_id: str | int,
    fetcher=None,
    timeout: int = 15,
) -> dict | None:
    """Tai va phan tich metadata FoR cho mot ma hoi nghi ICORE cu the.

    Args:
        core_id (str | int): Ma so ID cua hoi nghi tren cong ICORE.
        fetcher (callable | None): Ham tai URL tuy chon (mac dinh fetch_with_scrapling).
        timeout (int): Thoi gian cho HTTP (giay).

    Returns:
        dict | None: Thong tin FoR kem core_id va portal_url, hoac None neu loi.
    """
    cid = str(core_id or '').strip()
    if not cid.isdigit():
        return None
    fetch_fn = fetcher or fetch_with_scrapling
    url = ICORE_DETAIL_URL.format(core_id=cid)
    raw = fetch_fn(url, timeout=timeout)
    if not raw:
        return None
    html = raw.decode('utf-8', errors='replace') if isinstance(raw, (bytes, bytearray)) else str(raw)
    parsed = parse_icore_detail_html(html)
    if not parsed['for_codes']:
        return None
    parsed['core_id'] = cid
    parsed['portal_url'] = url
    return parsed


def fetch_icore_subjects_map(
    core_ids: list[str | int] | None = None,
    fetcher=None,
    timeout: int = 15,
    limit: int = 10,
) -> dict[str, str]:
    """Tra ve bang anh xa ma FoR -> ten nganh, co bo sung truc tiep tu ICORE.

    Args:
        core_ids (list[str | int] | None): Danh sach ID ICORE can tra cuu them.
        fetcher (callable | None): Ham tai URL tuy chon.
        timeout (int): Thoi gian cho moi request (giay).
        limit (int): So luong trang chi tiet ICORE toi da duoc tai them.

    Returns:
        dict[str, str]: Bang anh xa ma FoR -> ten nganh day du nhat.
    """
    mapping = dict(FOR_CODE_MAP)
    fetch_fn = fetcher or fetch_with_scrapling
    try:
        raw = fetch_fn(ICORE_LIST_URL, timeout=timeout)
        if raw:
            html = raw.decode('utf-8', errors='replace') if isinstance(raw, (bytes, bytearray)) else str(raw)
            parsed = parse_icore_detail_html(html)
            for code, label in parsed['for_labels'].items():
                mapping.setdefault(code, label)
    except Exception as exc:
        logger.debug('ICORE list fetch failed: %s', exc)

    # Tai them toi da `limit` trang chi tiet de cap nhat cac ma FoR moi neu co.
    for cid in (core_ids or [])[:max(0, limit)]:
        try:
            info = fetch_icore_conference_info(cid, fetcher=fetch_fn, timeout=timeout)
            if info:
                for code, label in info['for_labels'].items():
                    mapping.setdefault(code, label)
        except Exception as exc:
            logger.debug('ICORE detail fetch failed for %s: %s', cid, exc)

    return mapping


def fill_subject_areas_from_core(records: list[dict], extra_for_map: dict[str, str] | None = None) -> int:
    """Dien truong venue['subject_area'] dang rong tu cac ma FoR cua CORE.

    Args:
        records (list[dict]): Danh sach ban ghi seed (chua 'venue' va 'core').
        extra_for_map (dict[str, str] | None): Bang FoR bo sung neu co.

    Returns:
        int: So luong ban ghi da duoc dien them subject_area.
    """
    filled = 0
    for record in records:
        venue = record.get('venue')
        core = record.get('core')
        if not isinstance(venue, dict) or not isinstance(core, dict):
            continue
        if venue.get('subject_area'):
            continue
        subjects = subjects_from_core(core, extra_for_map)
        if subjects:
            venue['subject_area'] = subjects
            filled += 1
    return filled


def _norm_alnum(value: str | None) -> str:
    """Chuan hoa NFKD, chu thuong va chi giu ky tu chu-so.

    Args:
        value (str | None): Chuoi dau vao.

    Returns:
        str: Chuoi chu-so lien nhau de so khop dinh danh.
    """
    return ''.join(c for c in unicodedata.normalize('NFKD', str(value or '')).casefold() if c.isalnum())


def _title_tokens(value: str | None, acronym: str = '') -> frozenset[str]:
    """Tach tap tu khoa co nghia tu ten hoi nghi (loai stop words va acronym).

    Args:
        value (str | None): Ten hoi nghi can tach tu.
        acronym (str): Ten viet tat can bo qua khi so sanh phan ten day du.

    Returns:
        frozenset[str]: Tap tu khoa dai >= 2 ky tu khong nam trong stop words.
    """
    text = unicodedata.normalize('NFKD', str(value or '')).casefold()
    text = re.sub(r'\([^)]*\)', ' ', text)
    text = re.sub(r'\b(?:19|20)\d{2}\b|\b\d+(?:st|nd|rd|th)\b', ' ', text)
    acr_tokens = set(re.findall(r'[a-z0-9]+', str(acronym or '').casefold()))
    tokens = [
        tok for tok in re.findall(r'[a-z0-9]+', text)
        if tok not in _STOP_WORDS and tok not in acr_tokens and len(tok) > 1
    ]
    return frozenset(tokens)


def _token_overlap_score(left: frozenset[str], right: frozenset[str]) -> tuple[int, float]:
    """Tinh so tu khop va ty le giao nhau giua hai tap tu khoa tieu de.

    Args:
        left (frozenset[str]): Tap tu khoa cua venue muc tieu.
        right (frozenset[str]): Tap tu khoa cua ung vien OpenAlex.

    Returns:
        tuple[int, float]: Cap (so tu khop, ty le khop tren tap nho hon).
    """
    if not left or not right:
        return 0, 0.0
    matched = 0
    for tok in left:
        if tok in right:
            matched += 1
            continue
        # Chap nhan bien the chia tu nhe nhu "function" voi "functional".
        if len(tok) >= 5 and any(
            len(other) >= 5 and (tok.startswith(other) or other.startswith(tok))
            for other in right
        ):
            matched += 1
    ratio = matched / max(1, min(len(left), len(right)))
    return matched, ratio


def _orgs_compatible(left: str, right: str) -> bool:
    """Kiem tra hai ten co xung dot ve to chuc chu quan (IEEE/ACM/IFIP/USENIX).

    Args:
        left (str): Ten hoi nghi goc.
        right (str): Ten nguon ung vien.

    Returns:
        bool: False neu ca hai neu ten to chuc khac biet hoan toan.
    """
    left_orgs = set(re.findall(r'\b(?:ieee|acm|ifip|usenix)\b', left.casefold()))
    right_orgs = set(re.findall(r'\b(?:ieee|acm|ifip|usenix)\b', right.casefold()))
    return not (left_orgs and right_orgs and left_orgs.isdisjoint(right_orgs))


def is_strict_openalex_match(venue: dict, candidate: dict) -> bool:
    """Kiem tra nghiem ngat mot ung vien OpenAlex co khop voi hoi nghi khong.

    Args:
        venue (dict): Thong tin hoi nghi muc tieu (name, acronym).
        candidate (dict): Doi tuong source tra ve tu OpenAlex API.

    Returns:
        bool: True neu dat chuan khop ten chuan hoa, hoac acronym + do phu tu khoa.
    """
    if not isinstance(candidate, dict):
        return False
    cand_type = str(candidate.get('type') or '').casefold()
    # Loai bo kho luu tru, nen tang ebook hoac nguon metadata khong phai hoi nghi/tap chi.
    if cand_type in {'repository', 'ebook platform', 'metadata'}:
        return False

    v_name = _clean_text(venue.get('name'))
    v_acr = _clean_text(venue.get('acronym'))
    v_acr_norm = _norm_alnum(re.sub(r'\b(?:19|20)\d{2}\b', '', v_acr))
    v_tokens = _title_tokens(v_name, v_acr)

    cand_titles = [candidate.get('display_name'), candidate.get('abbreviated_title')]
    cand_titles.extend(candidate.get('alternate_titles') or [])
    cand_titles = [_clean_text(t) for t in cand_titles if _clean_text(t)]
    if not cand_titles:
        return False

    display = cand_titles[0]
    if not _orgs_compatible(v_name, display):
        return False

    # Kiem tra xem acronym co xuat hien doc lap hoac trong ngoac/viet tat khong.
    acr_matched = False
    if v_acr_norm and len(v_acr_norm) >= 2:
        for title in cand_titles:
            if _norm_alnum(title) == v_acr_norm:
                acr_matched = True
                break
            parens = re.findall(r'\(([^)]+)\)', title)
            if any(_norm_alnum(p) == v_acr_norm for p in parens):
                acr_matched = True
                break
            words = re.findall(r'[A-Za-z0-9&+.-]+', title)
            if any(_norm_alnum(w) == v_acr_norm for w in words):
                acr_matched = True
                break

    best_matched, best_ratio = 0, 0.0
    exact_norm_title = False
    v_name_norm = _norm_alnum(re.sub(r'\([^)]*\)', '', v_name))
    for title in cand_titles:
        t_norm = _norm_alnum(re.sub(r'\([^)]*\)', '', title))
        if v_name_norm and t_norm == v_name_norm:
            exact_norm_title = True
            break
        c_tokens = _title_tokens(title, v_acr)
        matched, ratio = _token_overlap_score(v_tokens, c_tokens)
        if (ratio, matched) > (best_ratio, best_matched):
            best_matched, best_ratio = matched, ratio

    if exact_norm_title:
        return True
    if acr_matched:
        if not v_tokens:
            return True
        return best_matched >= 1 and best_ratio >= 0.5
    return best_matched >= 2 and best_ratio >= 0.75


def extract_openalex_enrichment(source_obj: dict) -> dict:
    """Trich xuat topics/concepts lam scope_keywords va subfields lam subject_areas.

    Args:
        source_obj (dict): Doi tuong source da xac minh khop tu OpenAlex API.

    Returns:
        dict: Dict gom openalex_id, display_name, type, scope_keywords (toi da 10)
            va subject_areas (toi da 4).
    """
    # Sap xep topics giam dan theo tan suat xuat hien (count).
    topics_raw = sorted(
        [t for t in (source_obj.get('topics') or []) if isinstance(t, dict) and t.get('display_name')],
        key=lambda t: t.get('count') or 0,
        reverse=True,
    )
    keywords: list[str] = []
    subjects: list[str] = []

    for topic in topics_raw[:8]:
        keywords.append(topic['display_name'])
        subfield = topic.get('subfield')
        if isinstance(subfield, dict) and subfield.get('display_name'):
            subjects.append(subfield['display_name'])

    # Bo sung them tu x_concepts theo diem so (score) neu van thieu tu khoa.
    concepts_raw = sorted(
        [c for c in (source_obj.get('x_concepts') or []) if isinstance(c, dict) and c.get('display_name')],
        key=lambda c: c.get('score') or 0,
        reverse=True,
    )
    for concept in concepts_raw:
        level = concept.get('level')
        if level is None or level >= 1:
            keywords.append(concept['display_name'])
        if level == 1:
            subjects.append(concept['display_name'])
        if len(keywords) >= 12:
            break

    return {
        'openalex_id': source_obj.get('id'),
        'display_name': _clean_text(source_obj.get('display_name')),
        'type': source_obj.get('type'),
        'scope_keywords': _dedupe_terms(keywords)[:10],
        'subject_areas': _dedupe_terms(subjects)[:4],
    }


def query_openalex_source(venue: dict, fetcher=None, timeout: int = 15) -> tuple[dict | None, int]:
    """Truy van OpenAlex Sources API tim nguon khop nghiem ngat cho hoi nghi.

    Args:
        venue (dict): Ban ghi hoi nghi can tra cuu.
        fetcher (callable | None): Ham tai URL tuy chon.
        timeout (int): Thoi gian cho HTTP (giay).

    Returns:
        tuple[dict | None, int]: Cap (doi tuong source khop tot nhat hoac None,
            so luot goi HTTP da thuc hien).
    """
    fetch_fn = fetcher or fetch_with_scrapling
    acronym = _clean_text(venue.get('acronym'))
    name = _clean_text(venue.get('name'))

    # Xay dung danh sach truy van theo thu tu uu tien: acronym -> ten (bo loc) -> ten (khong bo loc).
    queries: list[tuple[str, str]] = []
    if len(acronym) >= 3:
        queries.append((acronym, OPENALEX_SOURCES_URL))
    if name and name.casefold() != acronym.casefold():
        queries.append((name, OPENALEX_SOURCES_URL))
    if name:
        queries.append((name, OPENALEX_SOURCES_FALLBACK_URL))

    calls = 0
    seen_urls: set[str] = set()
    for query_text, template in queries:
        url = template.format(query=quote(query_text))
        if url in seen_urls:
            continue
        seen_urls.add(url)
        calls += 1
        raw = fetch_fn(url, timeout=timeout)
        if not raw:
            continue
        try:
            payload = json.loads(raw.decode('utf-8', errors='replace') if isinstance(raw, (bytes, bytearray)) else raw)
        except (ValueError, UnicodeDecodeError):
            continue
        results = payload.get('results') or []
        matches = [c for c in results if is_strict_openalex_match(venue, c)]
        if matches:
            # Uu tien nguon co type='conference' va works_count cao nhat.
            matches.sort(
                key=lambda c: (
                    1 if str(c.get('type') or '').casefold() == 'conference' else 0,
                    c.get('works_count') or 0,
                ),
                reverse=True,
            )
            return matches[0], calls

    return None, calls


def synthesize_academic_scope(
    name: str | None,
    acronym: str | None,
    subject_areas: list[str] | None,
    topics: list[str] | None,
    limit: int = 480,
) -> str | None:
    """Tong hop mo ta scope hoc thuat ngan chi tu metadata da xac minh.

    Args:
        name (str | None): Ten day du cua hoi nghi.
        acronym (str | None): Ten viet tat cua hoi nghi.
        subject_areas (list[str] | None): Danh sach linh vuc nghien cuu.
        topics (list[str] | None): Danh sach tu khoa chu de.
        limit (int): Do dai ky tu toi da cho mo ta scope.

    Returns:
        str | None: Cau mo ta scope chuan hoa, hoac None neu thieu du lieu nen.
    """
    clean_name = _clean_text(name)
    clean_acr = _clean_text(acronym)
    subjects = _dedupe_terms(list(subject_areas or []))
    topic_list = _dedupe_terms(list(topics or []))

    # Loai bo ten hoi nghi hoac acronym bi lap lai trong danh sach tu khoa.
    filtered_topics = [
        t for t in topic_list
        if t.casefold() not in {clean_name.casefold(), clean_acr.casefold()}
    ]
    if not clean_name or (not subjects and len(filtered_topics) < 2):
        return None

    has_acr_in_name = bool(clean_acr and re.search(rf'\b{re.escape(clean_acr)}\b', clean_name, re.I))
    title_part = f'{clean_name} ({clean_acr})' if clean_acr and not has_acr_in_name else clean_name
    if subjects and filtered_topics:
        subj_str = ', '.join(subjects[:3])
        topics_str = ', '.join(filtered_topics[:5])
        sentence = (
            f'{title_part} is an academic research conference in {subj_str}, '
            f'covering topics including {topics_str}.'
        )
    elif subjects:
        subj_str = ', '.join(subjects[:4])
        sentence = f'{title_part} is an academic research conference focusing on {subj_str}.'
    else:
        topics_str = ', '.join(filtered_topics[:6])
        sentence = f'{title_part} is an academic research conference covering {topics_str}.'

    sentence = _clean_text(sentence)
    if len(sentence) <= limit:
        return sentence
    # Giam dan so luong chu de de cau mo ta tron nghia ma khong vuot gioi han ky tu.
    for keep_topics in range(min(4, len(filtered_topics)), 0, -1):
        topics_str = ', '.join(filtered_topics[:keep_topics])
        if subjects:
            candidate = (
                f'{title_part} is an academic research conference in {", ".join(subjects[:2])}, '
                f'covering topics including {topics_str}.'
            )
        else:
            candidate = f'{title_part} is an academic research conference covering {topics_str}.'
        candidate = _clean_text(candidate)
        if len(candidate) <= limit:
            return candidate
    cut = sentence[:limit - 4].rsplit(' ', 1)[0].rstrip(' ,;:-')
    return f'{cut}.'


def _load_cache(cache_path: Path | None) -> dict:
    """Nap file cache enrichment OpenAlex tu dia neu ton tai va hop le.

    Args:
        cache_path (Path | None): Duong dan file JSON cache.

    Returns:
        dict: Doi tuong cache theo schema ie104-enrichment-cache-v1.
    """
    if cache_path and cache_path.exists():
        try:
            data = json.loads(cache_path.read_text(encoding='utf-8'))
            if isinstance(data, dict) and isinstance(data.get('openalex'), dict):
                return data
        except (ValueError, OSError):
            pass
    return {'schema': 'ie104-enrichment-cache-v1', 'openalex': {}}


def _save_cache(cache_path: Path | None, cache: dict) -> None:
    """Ghi file cache enrichment OpenAlex an toan qua file tam .json.tmp.

    Args:
        cache_path (Path | None): Duong dan file JSON cache dich.
        cache (dict): Du lieu cache can luu.

    Returns:
        None: Khong tra ve gia tri.
    """
    if not cache_path:
        return
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_path.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    tmp.replace(cache_path)


def enrich_conferences(
    rows: list[dict],
    core_by_id: dict[str, dict] | None = None,
    state_dir: Path | str | None = None,
    enrich_limit: int = 40,
    enable_network: bool = True,
    fetcher=None,
    priority_ids: set[str] | None = None,
    for_map: dict[str, str] | None = None,
) -> dict:
    """Bo sung subject_area, tu khoa OpenAlex va scope cho danh sach hoi nghi.

    Thuc hien cap nhat tai cho (in-place) theo 3 buoc: (1) anh xa ma FoR
    cua ICORE, (2) tra cuu OpenAlex co cache va gioi han enrich_limit,
    (3) tong hop scope neu van thieu.

    Args:
        rows (list[dict]): Danh sach ban ghi hoi nghi can lam giau.
        core_by_id (dict[str, dict] | None): Anh xa CONF-ID -> ban ghi CORE.
        state_dir (Path | str | None): Thu muc luu file enrichment_cache.json.
        enrich_limit (int): Ngan sach so cuoc goi mang OpenAlex toi da.
        enable_network (bool): Cho phep truy van OpenAlex qua mang hay khong.
        fetcher (callable | None): Ham tai URL tuy chon phuc vu kiem thu.
        priority_ids (set[str] | None): Tap ID hoi nghi uu tien lam giau truoc.
        for_map (dict[str, str] | None): Bang anh xa FoR bo sung neu co.

    Returns:
        dict: Thong ke so ban ghi duoc bo sung tu FoR, cache, mang va scope.
    """
    core_by_id = core_by_id or {}
    cache_path = Path(state_dir) / 'enrichment_cache.json' if state_dir else None
    cache = _load_cache(cache_path)
    oa_cache: dict[str, dict] = cache.setdefault('openalex', {})
    cache_dirty = False

    stats = {
        'subject_area_filled_from_for': 0,
        'openalex_cache_hits': 0,
        'openalex_network_queries': 0,
        'openalex_matched': 0,
        'scope_synthesized': 0,
        'network_budget_used': 0,
        'enrich_limit': enrich_limit,
    }

    # Buoc 1: Anh xa offline ma FoR -> subject_area cho ban ghi thieu nganh.
    for row in rows:
        core = core_by_id.get(row.get('id'))
        if core and not row.get('subject_area'):
            mapped = subjects_from_core(core, for_map)
            if mapped:
                row['subject_area'] = mapped
                stats['subject_area_filled_from_for'] += 1

    # Buoc 2: Uu tien cac hoi nghi con han hoac thieu scope / < 5 tu khoa.
    priority_set = set(priority_ids or ())
    candidates = [
        row for row in rows
        if not row.get('scope') or len(row.get('scope_keywords') or []) < 5 or not row.get('subject_area')
    ]
    candidates.sort(
        key=lambda r: (
            0 if r.get('id') in priority_set else 1,
            0 if len(r.get('scope_keywords') or []) < 5 else 1,
            0 if not r.get('scope') else 1,
            str(r.get('id') or ''),
        )
    )

    budget_remaining = max(0, int(enrich_limit))

    for row in candidates:
        vid = str(row.get('id') or '')
        cached = oa_cache.get(vid)
        oa_info = None

        # Su dung ket qua cache truoc; chi goi mang khi chua cache va con budget.
        if isinstance(cached, dict):
            stats['openalex_cache_hits'] += 1
            if cached.get('matched'):
                oa_info = cached
        elif enable_network and budget_remaining > 0:
            source_obj, calls_used = query_openalex_source(row, fetcher=fetcher)
            budget_remaining -= calls_used
            stats['openalex_network_queries'] += 1
            stats['network_budget_used'] += calls_used
            if source_obj:
                oa_info = extract_openalex_enrichment(source_obj)
                oa_info['matched'] = True
            else:
                oa_info = {'matched': False}
            oa_cache[vid] = oa_info
            cache_dirty = True

        if oa_info and oa_info.get('matched'):
            stats['openalex_matched'] += 1
            new_kw = oa_info.get('scope_keywords') or []
            if new_kw:
                row['scope_keywords'] = _dedupe_terms(list(row.get('scope_keywords') or []) + list(new_kw))
            if not row.get('subject_area') and oa_info.get('subject_areas'):
                row['subject_area'] = _dedupe_terms(list(oa_info['subject_areas']))

    # Buoc 3: Tong hop mo ta scope hoc thuat tu cac truong da xac minh neu van thieu.
    for row in rows:
        if not row.get('scope'):
            synth = synthesize_academic_scope(
                row.get('name'),
                row.get('acronym'),
                row.get('subject_area'),
                row.get('scope_keywords'),
            )
            if synth:
                row['scope'] = synth
                stats['scope_synthesized'] += 1

    if cache_dirty:
        _save_cache(cache_path, cache)

    return stats
