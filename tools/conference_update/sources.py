"""Cac ham phan tich, doi sanh nguon CORE, CCF va WikiCFP thuan tuy."""
import copy
import csv
import json
import re
import unicodedata
import zipfile
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path, PurePosixPath
from urllib.parse import urlencode, urljoin, urlparse, parse_qs
from zoneinfo import ZoneInfo
import yaml
from bs4 import BeautifulSoup
from wiki_extract import extract as extract_wiki_cfp

PORTAL = 'https://portal.core.edu.au'
BASE = 'http://www.wikicfp.com'
CORE_COLUMNS = ('id', 'name', 'acronym', 'source', 'rank', 'dblp', 'primary_for', 'secondary_for', 'tertiary_for')
STOP_WORDS = set('a an and of on the for in international conference symposium workshop annual ieee acm ifip usenix joint proceedings'.split())
STOP = set('the a an of on and for in annual international conference symposium ieee acm ifip proceedings proceeding society computer technical report'.split())
TIME_FIELDS = ('deadline', 'abstract_deadline', 'decision_deadline', 'camera_ready_deadline', 'rebuttal_deadline')

FOR_MAP: dict[str, str] = {
    # Nganh ANZSRC 2020 Nhom 46: Khoa hoc Thong tin va Tinh toan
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
    # Nganh ANZSRC 2008 Nhom 08 (ban cu)
    '08': 'Computer Science',
    '0800': 'Computer Science',
    '0801': 'Artificial Intelligence and Image Processing',
    '0802': 'Computation Theory and Mathematics',
    '0803': 'Computer Software',
    '0804': 'Data Format',
    '0805': 'Distributed Computing',
    '0806': 'Information Systems',
    '0807': 'Library and Information Studies',
    '0899': 'Other Information and Computing Sciences',
    # Lien nganh / Ky thuat
    'CSE': 'Computer Systems Engineering',
    '40': 'Engineering',
    '4006': 'Communications Engineering',
    '4007': 'Control Engineering, Mechatronics and Robotics',
    '4008': 'Electrical Engineering',
    '4009': 'Electronics, Sensors and Digital Hardware',
    # Toan hoc & Thong ke
    '49': 'Mathematical Sciences',
    '4901': 'Applied Mathematics',
    '4903': 'Numerical and Computational Mathematics',
    '4905': 'Statistics',
    # Ngon ngu hoc
    '47': 'Linguistics and Language',
    '4704': 'Linguistics',
}


def map_for_code(code: str) -> str | None:
    """Anh xa ma nganh ANZSRC/FoR sang ten nganh chuan tieng Anh.

    Args:
        code (str): Ma nganh FoR (2 hoac 4 chu so, hoac ma chu nhu CSE).

    Returns:
        str | None: Ten nganh chuan trong FOR_MAP, hoac None neu khong khop.
    """
    cleaned = str(code or '').strip().upper()
    if not cleaned:
        return None
    if cleaned in FOR_MAP:
        return FOR_MAP[cleaned]
    # Neu ma 4 chu so khong co chi tiet, lui ve ma nhom 2 chu so dau.
    if len(cleaned) == 4 and cleaned[:2] in FOR_MAP:
        return FOR_MAP[cleaned[:2]]
    return None


def subjects_from_core(core: dict) -> list[str]:
    """Trich xuat va anh xa cac ma FoR cua ban ghi CORE thanh ten nganh.

    Args:
        core (dict): Ban ghi hoi nghi doc tu file CSV CORE.

    Returns:
        list[str]: Danh sach ten nganh da khu trung lap theo thu tu uu tien.
    """
    if not isinstance(core, dict):
        return []
    subjects: list[str] = []
    seen: set[str] = set()
    for field in ('primary_for', 'secondary_for', 'tertiary_for'):
        val = str(core.get(field) or '').strip()
        if not val:
            continue
        for token in re.split(r'[\s,;]+', val):
            label = map_for_code(token)
            if label and label.casefold() not in seen:
                seen.add(label.casefold())
                subjects.append(label)
    return subjects


class SourceLoader(yaml.SafeLoader):
    """Bo nap YAML an toan tat tu dong parse timestamp thanh doi tuong date."""

    pass


SourceLoader.yaml_implicit_resolvers = {
    key: [(tag, pattern) for tag, pattern in value if tag != 'tag:yaml.org,2002:timestamp']
    for key, value in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


def write_json(path, data):
    """Ghi du lieu JSON ra dia an toan (atomic replace qua file .tmp).

    Args:
        path (str | Path): Duong dan file JSON dich.
        data (Any): Du lieu co the tuan tu hoa JSON.

    Returns:
        None: Ghi xong file theo co che tao file tam roi doi ten.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def read_core(path):
    """Doc va kiem tra file CSV bang xep hang ICORE2026.

    Args:
        path (str | Path): Duong dan file CSV xuat tu cong CORE.

    Returns:
        list[dict]: Danh sach ban ghi hoi nghi CORE kem portal_url.
    """
    rows = []
    with Path(path).open(encoding='utf-8-sig', newline='') as handle:
        for number, values in enumerate(csv.reader(handle), 1):
            if not values:
                continue
            if len(values) != len(CORE_COLUMNS) or not values[0].isdigit():
                raise ValueError(f'Unexpected CORE export layout at row {number}: {values}')
            row = dict(zip(CORE_COLUMNS, values))
            if row['source'] != 'ICORE2026':
                raise ValueError(f"Wrong ranking source: {row['source']}")
            row['portal_url'] = f"{PORTAL}/conf-ranks/{row['id']}/"
            rows.append(row)
    if not rows or len({r['id'] for r in rows}) != len(rows):
        raise ValueError('Empty CORE input or duplicate portal IDs')
    return rows


def construct_mapping(loader, node, deep=False):
    """Dung dict tu YAML mapping va bao loi neu co khoa trung lap.

    Args:
        loader (yaml.Loader): Doi tuong YAML loader dang chay.
        node (yaml.MappingNode): Nut mapping trong cay cu phap YAML.
        deep (bool): Co giai ma sau cac nut con hay khong.

    Returns:
        dict: Tu dien da dung sau khi kiem tra khong trung khoa.
    """
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in result:
            raise ValueError(f'Duplicate YAML key: {key}')
        result[key] = loader.construct_object(value_node, deep=deep)
    return result


def read_ccf(archive, raw_directory):
    """Giai nen va doc du lieu hoi nghi/danh muc tu kho luu tru CCFDDL zip.

    Args:
        archive (str | Path): Duong dan file zip tai ve tu GitHub CCFDDL.
        raw_directory (str | Path): Thu muc luu tru cac file YAML goc.

    Returns:
        tuple[list[dict], list[dict]]: Cap (danh sach ban ghi hoi nghi,
            danh sach danh muc tu types.yml).
    """
    records, categories = [], []
    raw_directory = Path(raw_directory)
    raw_directory.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as zipped:
        for member in sorted(zipped.namelist()):
            # Cat bo thu muc goc cua archive GitHub (<repo>-<sha>/...).
            relative = member.split('/', 1)[-1]
            path = PurePosixPath(relative)
            # Chan duong dan leo thang thu muc (path traversal).
            if '..' in path.parts or path.is_absolute():
                raise ValueError('Unsafe GitHub archive path')
            if relative in ('LICENSE', 'README.md'):
                destination = raw_directory.parent / relative
                destination.write_bytes(zipped.read(member))
                continue
            if not relative.startswith('conference/') or not relative.endswith(('.yml', '.yaml')):
                continue
            data = zipped.read(member)
            destination = raw_directory / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(data)
            loaded = yaml.load(data, Loader=SourceLoader)
            if not isinstance(loaded, list) or not all(isinstance(r, dict) for r in loaded):
                raise ValueError(f'Unexpected YAML structure: {relative}')
            if path.name == 'types.yml':
                categories = loaded
                continue
            for number, record in enumerate(loaded):
                if not all(k in record for k in ('title', 'description', 'dblp', 'confs')):
                    raise ValueError(f'Missing required metadata: {relative}')
                if not isinstance(record['confs'], list):
                    raise ValueError(f'Expected list of editions: {relative}')
                records.append({'source_file': relative, 'source_index': number, 'data': record})
    if not records or not categories:
        raise ValueError('Empty conference or subject-category input')
    return records, categories


def normalize(value):
    """Chuan hoa NFKD, chuyen chu thuong va chi giu lai ky tu chu-so.

    Args:
        value (Any): Gia tri can chuan hoa.

    Returns:
        str: Chuoi chu-so lien nhau phuc vu so khop dinh danh.
    """
    return ''.join(c for c in unicodedata.normalize('NFKD', str(value)).casefold() if c.isalnum())


def acronym_keys(value):
    """Sinh tap khoa viet tat co the co tu chuoi acronym goc.

    Args:
        value (str): Ten viet tat hoi nghi (co the kem tien to IEEE/ACM...).

    Returns:
        set[str]: Tap cac bien the viet tat da chuan hoa (khong chua rong).
    """
    value = str(value).strip()
    result = {normalize(value)}
    # Bo tien to to chuc (IEEE/ACM/IFIP/USENIX) va phan ghi chu trong ngoac.
    stripped = re.sub(r'^(?:(?:IEEE|ACM|IFIP|USENIX)[\s/_-]+)+', '', value, flags=re.I)
    result.add(normalize(stripped))
    result.add(normalize(re.sub(r'\([^)]*\)', '', stripped)))
    return result - {''}


def dblp_key(value):
    """Trich xuat cap (loai, slug) chuan cua DBLP tu URL hoac duong dan.

    Args:
        value (str | None): URL hoac slug DBLP (vi du conf/icml).

    Returns:
        tuple[str, str] | None: Cap ('conf'|'journals', slug chu thuong)
            hoac None neu khong phan tich duoc.
    """
    if not value:
        return None
    value = str(value).strip().strip('/')
    if '://' in value:
        path = urlparse(value).path
        match = re.fullmatch(r'/db/(conf|journals)/([^/]+)(?:/|/index\.html)?', path)
        return (match[1], match[2].casefold()) if match else None
    if '/' not in value:
        return ('conf', value.casefold())
    match = re.match(r'(?:db/)?(conf|journals)/([^/]+)', value)
    return (match[1], match[2].casefold()) if match else None


def name_tokens(value):
    """Tach tap tu khoa dac trung cua ten hoi nghi (bo stop words).

    Args:
        value (str): Ten day du cua hoi nghi.

    Returns:
        frozenset[str]: Tap tu khoa thuong da loai bo ghi chu ngoac va tu dung.
    """
    # Bo ghi chu doi ten/don vi to chuc trong ngoac khi tao khoa so khop ten.
    value = re.sub(r'\([^)]*\)', '', str(value).casefold())
    return frozenset(re.findall(r'[a-z0-9]+', value)) - STOP_WORDS


def organizations(value):
    """Trich xuat tap ten to chuc lon (ieee, acm, ifip, usenix) trong ten.

    Args:
        value (str): Ten hoac mo ta hoi nghi.

    Returns:
        set[str]: Tap ten to chuc tim thay (chu thuong).
    """
    return set(re.findall(r'\b(?:ieee|acm|ifip|usenix)\b', str(value).casefold()))


def compatible_names(left, right):
    """Kiem tra hai ten hoi nghi co xung dot ve to chuc chu quan hay khong.

    Args:
        left (str): Ten hoi nghi thu nhat.
        right (str): Ten hoi nghi thu hai.

    Returns:
        bool: False neu ca hai deu ghi ro to chuc nhung hoan toan khac nhau.
    """
    a, b = organizations(left), organizations(right)
    return not (a and b and a.isdisjoint(b))


def match_record(record, core):
    """Ghep noi ban ghi CCFDDL voi bang xep hang CORE theo quy tac an toan.

    Uu tien dinh danh DBLP co xac minh chong trung, sau do toi ten chinh
    xac cho cac acronym trung lap; tuyet doi khong tu ghep mo ho.

    Args:
        record (dict): Ban ghi hoi nghi doc tu YAML CCFDDL.
        core (list[dict]): Danh sach ban ghi CORE da bo sung dblp_url.

    Returns:
        tuple[dict | None, str, list[dict]]: Bo (ban ghi CORE khop hoac None,
            ma phuong thuc khop, danh sach ung vien can ra soat neu mo ho).
    """
    data = record['data']
    key = dblp_key(data.get('dblp'))
    acronyms = [r for r in core if acronym_keys(data['title']) & acronym_keys(r['acronym'])]
    names = [r for r in core if name_tokens(data['description']) and
             name_tokens(data['description']) == name_tokens(r['name']) and
             compatible_names(data['description'], r['name'])]
    identity = [r for r in core if key and dblp_key(r.get('dblp_url')) == key]
    # Slug DBLP co the bi dung chung hoac sai lech; bat buoc co them ho tro tu
    # acronym hoac ten day du de tranh gan nham hoi nghi anh em.
    supported = [r for r in identity if r in acronyms or r in names]
    if len(supported) == 1:
        return supported[0], 'exact_dblp_supported_by_identity', []
    if len(supported) > 1:
        return None, 'ambiguous_dblp', supported
    # Truong hop khop dong thoi ca acronym va ten day du.
    narrowed = [r for r in acronyms if r in names]
    if len(narrowed) == 1:
        row = narrowed[0]
        other = dblp_key(row.get('dblp_url'))
        method = 'exact_acronym_and_name_dblp_conflict' if key and other and key != other else 'exact_acronym_and_name'
        return row, method, []
    # Truong hop khop duy nhat theo ten day du (kiem tra khong xung dot DBLP).
    if len(names) == 1:
        row = names[0]
        other = dblp_key(row.get('dblp_url'))
        if key and other and key != other:
            return None, 'name_match_dblp_conflict', [row]
        return row, 'exact_name', []
    # Truong hop khop duy nhat theo acronym va do phu tu khoa ten >= 60%.
    if len(acronyms) == 1:
        row = acronyms[0]
        other = dblp_key(row.get('dblp_url'))
        if key and other and key != other:
            return None, 'acronym_match_dblp_conflict', [row]
        a, b = name_tokens(data['description']), name_tokens(row['name'])
        overlap = len(a & b) / max(1, min(len(a), len(b)))
        if overlap >= 0.6 and compatible_names(data['description'], row['name']):
            return row, 'unique_acronym_supported_by_name', []
        return None, 'acronym_needs_identity_review', [row]
    if acronyms or names:
        return None, 'ambiguous_name_or_acronym', acronyms or names
    if identity:
        return None, 'dblp_match_needs_identity_review', identity
    return None, 'not_matched', []


SourceLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, construct_mapping)


@lru_cache(maxsize=8192)
def name_key(value, acronym=''):
    """Tao tap tu khoa ten hoi nghi cho doi sanh WikiCFP (loai nam, thu tu, acronym).

    Args:
        value (str): Ten hoi nghi can tao khoa.
        acronym (str): Ten viet tat can loai bo khoi tap tu khoa.

    Returns:
        frozenset[str]: Tap tu khoa da luu cache LRU.
    """
    text = re.sub(r'\([^)]*\)', ' ', str(value).casefold())
    text = re.sub(r'\b(?:19|20)\d{2}\b|\b\d+(?:st|nd|rd|th)\b', ' ', text)
    words = re.findall(r'[a-z0-9]+', text)
    acronym_words = set(re.findall(r'[a-z0-9]+', acronym.casefold()))
    return frozenset(w for w in words if w not in STOP and w not in acronym_words)


def wiki_search(html, page_url):
    """Phan tich trang ket qua tim kiem WikiCFP lay su kien va trang tiep theo.

    Args:
        html (str): Ma HTML cua trang tool.search tren WikiCFP.
        page_url (str): URL cua trang tim kiem hien tai de resolve link tuong doi.

    Returns:
        tuple[list[dict], list[str]]: Cap (danh sach su kien tim thay,
            danh sach URL cac trang phan trang ke tiep).
    """
    soup = BeautifulSoup(html, 'html.parser')
    events = []
    # Moi su kien tren bang ket qua WikiCFP co 2 cot voi cot dau rowspan=2.
    for link in soup.select('a[href*="event.showcfp"]'):
        tr = link.find_parent('tr')
        cells = tr.find_all('td', recursive=False) if tr else []
        if len(cells) != 2 or cells[0].get('rowspan') != '2':
            continue
        title = cells[1].get_text(' ', strip=True)
        label = link.get_text(' ', strip=True)
        events.append({'label': label, 'name': title, 'url': urljoin(page_url, link['href'])})
    pages = []
    for link in soup.select('a[href*="tool.search"]'):
        target = urljoin(page_url, link['href'])
        if 'page' in parse_qs(urlparse(target).query) and target != page_url:
            pages.append(target)
    return events, list(dict.fromkeys(pages))


def wiki_identity(venue, title, label):
    """Kiem tra su kien WikiCFP co khop chinh xac voi hoi nghi muc tieu khong.

    Args:
        venue (dict): Thong tin hoi nghi muc tieu (chua acronym va name).
        title (str): Tieu de day du cua su kien tren WikiCFP.
        label (str): Nhan ngan kem nam cua su kien tren WikiCFP.

    Returns:
        bool: True neu khop acronym, bo tu khoa ten va khong phai workshop/special issue.
    """
    # Loai tru special issue, tap chi, chuong sach hoac workshop/track phu.
    if re.search(r'special\s+issue|\[journals?\]|call\s+for\s+chapters|(?:^|\s)(?:workshop|track)\s+(?:at|of)', title, re.I):
        return False
    label_without_year = re.sub(r'\b(?:19|20)\d{2}\b|\b\d+(?:st|nd|rd|th)\b', '', label)
    normalize = lambda s: ''.join(re.findall('[a-z0-9]+', s.casefold()))
    if normalize(label_without_year) != normalize(venue['acronym']):
        return False
    return (name_key(title, venue['acronym']) == name_key(venue['name'], venue['acronym'])
            and len(name_key(title, venue['acronym'])) >= 2
            and compatible_names(title, venue['name']))


def date_value(text):
    """Chuyen doi chuoi ngay trong bang tom tat WikiCFP sang ISO YYYY-MM-DD.

    Args:
        text (str): Chuoi ngay lay tu o bang HTML WikiCFP.

    Returns:
        str | None: Chuoi ngay ISO YYYY-MM-DD hoac None neu khong parse duoc.
    """
    text = re.sub(r'\([^)]*\)', '', text).strip()
    for pattern in ('%b %d, %Y', '%B %d, %Y', '%Y-%m-%d'):
        try:
            return datetime.strptime(text, pattern).date().isoformat()
        except ValueError:
            pass
    return None


def wiki_event(html, url):
    """Trich xuat day du thong tin ky hoi nghi tu trang chi tiet WikiCFP.

    Args:
        html (str): Ma HTML cua trang event.showcfp.
        url (str): URL goc cua su kien WikiCFP.

    Returns:
        dict: Ban ghi ky hoi nghi gom timeline, scope, scope_keywords,
            dia diem, ngay to chuc, bang chung va metadata nguon.
    """
    soup = BeautifulSoup(html, 'html.parser')
    headline = soup.find('h2') or soup.find('h1') or soup.title
    title = headline.get_text(' ', strip=True) if headline else ''
    parts = title.split(':', 1)
    label, name = (parts[0].strip(), parts[1].strip()) if len(parts) == 2 else ('', title)
    fields = {}
    # Doc bang thuoc tinh 2 cot cua trang WikiCFP (When, Where, cac Deadline...).
    for tr in soup.find_all('tr'):
        cells = tr.find_all(['th', 'td'], recursive=False)
        if len(cells) == 2:
            key = cells[0].get_text(' ', strip=True)
            if key in ('When', 'Where', 'Submission Deadline', 'Abstract Registration Due', 'Notification Due', 'Final Version Due', 'Rebuttal Deadline'):
                fields[key] = cells[1].get_text(' ', strip=True)
    mapping = {'Submission Deadline': 'deadline', 'Abstract Registration Due': 'abstract_deadline',
               'Notification Due': 'decision_deadline', 'Final Version Due': 'camera_ready_deadline', 'Rebuttal Deadline': 'rebuttal_deadline'}
    timeline = {}
    for source, target in mapping.items():
        if source in fields:
            timeline[target] = date_value(fields[source])
    # Chi chap nhan link trang chu ngoai WikiCFP neu tim thay dung 1 URL duy nhat.
    links = [a.get('href') for a in soup.select('a[href]')
             if a.get_text(' ', strip=True).startswith(('http://', 'https://'))
             and urlparse(a.get('href', '')).hostname not in ('www.wikicfp.com', 'wikicfp.com')]
    years = re.findall(r'\b((?:19|20)\d{2})\b', label)
    extra = extract_wiki_cfp(html, timeline)
    return {'label': label, 'name': name, 'year': int(years[-1]) if years else None,
            'id': 'wikicfp-' + parse_qs(urlparse(url).query)['eventid'][0],
            'link': links[0] if len(set(links)) == 1 else None,
            'timeline': extra['timeline'], 'timezone': None,
            'scope': extra.get('scope'),
            'scope_keywords': extra['scope_keywords'], 'keyword_evidence': extra['keyword_evidence'],
            'date_evidence': extra['date_evidence'], 'date_conflicts': extra['date_conflicts'],
            'date': fields.get('When'), 'place': fields.get('Where'), 'cfp_url': url,
            'raw_fields': fields, 'date_precision': 'calendar_date_only',
            'note': 'No clock time or timezone inferred from date-only HTML fields'}


def core_rank(value):
    """Chuan hoa nhan xep hang CORE theo quy tac chuan (khong dung danh sach quoc gia).

    Args:
        value (Any): Chuoi xep hang CORE dau vao.

    Returns:
        str | None: A*, A, B, C, nhan goc da don khoang trang, hoac None neu unranked.
    """
    label = unicodedata.normalize('NFKC', str(value or '')).strip()
    standard = re.sub(r'\s+', '', label).upper()
    if standard in ('A*', 'A', 'B', 'C'):
        return standard
    if not label or re.match(r'^un[\s_-]*ranked\b', label, flags=re.I):
        return None
    return re.sub(r'\s+', ' ', label)


def utc_deadline(value, source_timezone):
    """Quy doi mot moc han chot sang UTC, tach rieng ngay va trang thai chuyen doi.

    Khong bao gio tu suy doan gio cho cac moc chi co ngay duong lich.

    Args:
        value (Any): Chuoi ngay hoac ngay-gio goc tu nguon.
        source_timezone (str | None): Ten mui gio nguon (AoE, PT, UTC+X).

    Returns:
        tuple[str | None, str | None, str]: Bo (timestamp UTC hoac None,
            ngay ISO neu la date_only, ma trang thai utc_status).
    """
    if value is None or str(value).strip().upper() in ('', 'TBD'):
        return None, None, 'unpublished'
    text = str(value).strip()
    # Truong hop chi co ngay YYYY-MM-DD: giu nguyen ngay va de timestamp la None.
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', text):
        try:
            datetime.strptime(text, '%Y-%m-%d')
        except ValueError:
            return None, None, 'invalid_date'
        return None, text, 'date_only'
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:\d{2})?', text):
        return None, None, 'invalid_datetime'
    try:
        local = datetime.fromisoformat(text.replace('Z', '+00:00'))
    except ValueError:
        return None, None, 'invalid_datetime'
    if local.tzinfo is None:
        zone = str(source_timezone or '').strip()
        if zone == 'PT':
            # Nguon CCF dinh nghia PT la gio Thai Binh Duong My co DST (khong co dinh UTC-8).
            pacific = ZoneInfo('America/Los_Angeles')
            # Kiem tra ca fold=0 va fold=1 de phat hien gio bi lap hoac khong ton tai khi doi gio DST.
            candidates = {local.replace(tzinfo=pacific, fold=fold).astimezone(timezone.utc)
                          for fold in (0, 1)
                          if local.replace(tzinfo=pacific, fold=fold).astimezone(timezone.utc)
                          .astimezone(pacific).replace(tzinfo=None) == local}
            if len(candidates) != 1:
                return None, None, 'ambiguous_local_time' if candidates else 'nonexistent_local_time'
            local = candidates.pop()
        else:
            if zone in ('UTC', 'AoE'):
                offset = 0 if zone == 'UTC' else -12
            else:
                match = re.fullmatch(r'UTC([+-]\d{1,2})', zone)
                if not match or abs(int(match[1])) > 14:
                    return None, None, 'missing_timezone' if not zone else 'unsupported_timezone'
                offset = int(match[1])
            local = local.replace(tzinfo=timezone(timedelta(hours=offset)))
    return local.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z'), None, 'converted'


def rounds(editions):
    """Chuyen danh sach cac ky hoi nghi thanh mang vong nop bai da chuan hoa UTC.

    Args:
        editions (list[dict]): Danh sach cac ky to chuc theo nam cua hoi nghi.

    Returns:
        list[dict]: Danh sach cac vong nop bai phang hoa kem original_deadlines,
            deadline_dates va utc_status.
    """
    result = []
    for edition in editions:
        for timeline in edition.get('timeline', []):
            item = copy.deepcopy(timeline)
            per_field_zones = item.pop('source_timezones', {})
            originals = {key: copy.deepcopy(timeline[key]) for key in TIME_FIELDS if key in timeline}
            dates, statuses = {}, {}
            # Quy doi tung moc thoi gian va luu trang thai chuyen doi rieng.
            for key, value in originals.items():
                item[key], calendar_date, statuses[key] = utc_deadline(value, per_field_zones.get(key, edition.get('timezone')))
                if calendar_date is not None:
                    dates[key] = calendar_date
            item.update({'year': edition.get('year'), 'edition_id': edition.get('id'),
                         'timezone': 'UTC', 'original_timezone': edition.get('timezone'),
                         'original_deadlines': originals, 'deadline_dates': dates, 'utc_status': statuses,
                         'link': edition.get('link'),
                         'date': edition.get('date'), 'place': edition.get('place')})
            if per_field_zones:
                item['original_timezones'] = per_field_zones
            result.append(item)
    return result


def search_url(query):
    """Tao URL tim kiem WikiCFP cho cac su kien tu nam hien tai tro di.

    Args:
        query (str): Tu khoa tim kiem (thuong la acronym hoi nghi).

    Returns:
        str: URL trang 1 cua truy van WikiCFP voi tham so year=f.
    """
    # Tham so year=f chi lay su kien tu nam hien tai tro di, tranh tai lai du lieu cu.
    return BASE + '/cfp/servlet/tool.search?' + urlencode({'q': query, 'year': 'f', 'page': 1})


def canonical_search(url, query):
    """Chuan hoa va xac thuc URL phan trang tim kiem WikiCFP khop voi truy van.

    Args:
        url (str): URL tim thay trong lien ket phan trang HTML.
        query (str): Tu khoa tim kiem goc dang duoc chay.

    Returns:
        str | None: URL chuan hoa hoac None neu URL lech domain/tham so.
    """
    p = urlparse(url); params = parse_qs(p.query)
    if p.hostname not in ('wikicfp.com', 'www.wikicfp.com') or not p.path.endswith('tool.search'):
        return None
    if params.get('q', [query])[0] != query or params.get('year', ['f'])[0] != 'f':
        return None
    page = params.get('page', ['1'])[0]
    if not page.isdigit() or int(page) < 1:
        return None
    return BASE + '/cfp/servlet/tool.search?' + urlencode({'q': query, 'year': 'f', 'page': int(page)})


def event_url(url):
    """Chuan hoa va xac thuc URL trang chi tiet su kien WikiCFP.

    Args:
        url (str): URL su kien trich xuat tu ket qua tim kiem.

    Returns:
        str | None: URL dang chuan voi eventid hop le, hoac None neu sai.
    """
    p = urlparse(url); ids = parse_qs(p.query).get('eventid', [])
    if p.hostname not in ('wikicfp.com', 'www.wikicfp.com') or not p.path.endswith('event.showcfp') or not ids or not ids[0].isdigit():
        return None
    return BASE + '/cfp/servlet/event.showcfp?' + urlencode({'eventid': ids[0]})

