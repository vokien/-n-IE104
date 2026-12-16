"""Bo tong hop va chong loi mang cho cac nguon hoi nghi bo sung.

Module tai va chuan hoa han chot CFP cung metadata tu cac kho GitHub
uy tin (ai-deadlines, sec-deadlines, se-deadlines) va DBLP API, dam bao
bat an toan moi loi mang ma khong lam gian doan pipeline chinh.
"""

from __future__ import annotations

import copy
import json
import logging
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit
import yaml

HERE = Path(__file__).resolve().parent
DEFAULT_CONF_PATH = HERE.parents[1] / 'data/conf.json'

logger = logging.getLogger(__name__)

HEADERS = {
    'User-Agent': 'IE104-Conference-Lifecycle/1.0 (+https://github.com/vokien/-n-IE104)',
    'Accept': 'application/json,text/yaml,text/html,*/*'
}

GITHUB_SOURCES = {
    'ai-deadlines': 'https://raw.githubusercontent.com/paperswithcode/ai-deadlines/gh-pages/_data/conferences.yml',
    'sec-deadlines': 'https://raw.githubusercontent.com/sec-deadlines/sec-deadlines/master/_data/conferences.yml',
    'se-deadlines': 'https://raw.githubusercontent.com/se-deadlines/se-deadlines.github.io/master/_data/conferences.yml'
}

DBLP_SEARCH_API = "https://dblp.org/search/venue/api?q={query}&format=json&h=5"

from sources import FOR_MAP, map_for_code, subjects_from_core

CCF_TAG_MAP: dict[str, list[str]] = {
    'ai': ['Artificial Intelligence', 'Machine Learning'],
    'db': ['Data Management and Data Science'],
    'dm': ['Data Management and Data Science'],
    'se': ['Software Engineering'],
    'sec': ['Cybersecurity and Privacy'],
    'nw': ['Distributed Computing and Systems Software'],
    'sys': ['Distributed Computing and Systems Software'],
    'arch': ['Distributed Computing and Systems Software'],
    'th': ['Theory of Computation'],
    'cg': ['Graphics, Augmented Reality and Games', 'Computer Vision and Multimedia'],
    'hci': ['Human-Centred Computing'],
}

SUBJECT_MAP = {
    'ai-deadlines': ['Artificial Intelligence', 'Machine Learning'],
    'sec-deadlines': ['Cybersecurity and Privacy', 'Computer Security'],
    'se-deadlines': ['Software Engineering', 'Information Systems']
}


def clean_str(val: any) -> str:
    """Lam sach chuoi van ban va gom nhieu khoang trang thanh mot dau cach.

    Args:
        val (Any): Gia tri dau vao can chuyen thanh chuoi sach.

    Returns:
        str: Chuoi da xoa khoang trang thua, hoac chuoi rong neu val la None.
    """
    if val is None:
        return ""
    return " ".join(str(val).split()).strip()


def normalize_acronym(val: any) -> str:
    """Chuan hoa ten viet tat hoi nghi de doi sanh (vi du 'NeurIPS 2026' -> 'NEURIPS').

    Args:
        val (Any): Ten viet tat goc co the kem nam hoac ky tu dac biet.

    Returns:
        str: Chuoi viet hoa chi gom chu cai va chu so, da bo nam 20xx.
    """
    text = clean_str(val).upper()
    # Loai bo nam 20xx va ky tu khong phai chu-so de tao khoa so sanh on dinh.
    text = re.sub(r'\b20\d{2}\b', '', text)
    text = re.sub(r'[^A-Z0-9]', '', text)
    return text


def safe_fetch(url: str, timeout: int = 15, max_retries: int = 2) -> bytes | None:
    """Tai du lieu tu URL co timeout va thu lai, khong bao gio nem ngoai le ra ngoai.

    Args:
        url (str): Dia chi URL can tai.
        timeout (int): Thoi gian cho toi da moi lan thu (giay).
        max_retries (int): So lan thu toi da khi gap loi mang.

    Returns:
        bytes | None: Noi dung bytes neu HTTP 200, nguoc lai tra ve None.
    """
    for attempt in range(1, max_retries + 1):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status == 200:
                    return resp.read()
        except Exception as e:
            logger.warning(f"Fetch {url} attempt {attempt} failed: {e}")
    return None


def fetch_yaml_source(source_name: str, url: str) -> list[dict]:
    """Tai va phan tich file YAML danh sach hoi nghi tu mot nguon GitHub.

    Args:
        source_name (str): Ten nguon (ai-deadlines, sec-deadlines, ...).
        url (str): URL raw cua file YAML.

    Returns:
        list[dict]: Danh sach ban ghi hoi nghi, hoac mang rong neu loi mang/cu phap.
    """
    raw = safe_fetch(url, timeout=20)
    if not raw:
        logger.warning(f"Source {source_name} unreachable; skipping gracefully.")
        return []
    try:
        data = yaml.safe_load(raw.decode('utf-8', errors='replace'))
        if isinstance(data, list):
            logger.info(f"Loaded {len(data)} conferences from {source_name}.")
            return data
    except Exception as e:
        logger.warning(f"Parsing {source_name} YAML failed: {e}")
    return []


def parse_deadline_entry(raw_dl: any, year: int, comment: str = "Submission Deadline", link: str = "") -> dict | None:
    """Chuyen doi chuoi han chot da dang sang cau truc submission_deadlines chuan.

    Args:
        raw_dl (Any): Chuoi han chot tho lay tu YAML (YYYY-MM-DD hoac ngay thang).
        year (int): Nam to chuc ky hoi nghi.
        comment (str): Chu thich loai moc hoac ten vong nop bai.
        link (str): Duong dan trang chu hoi nghi kem theo.

    Returns:
        dict | None: Doi tuong vong deadline chuan AoE (-12:00), hoac None
            neu gia tri rong/TBD hoac khong parse duoc ngay.
    """
    if not raw_dl:
        return None

    raw_str = clean_str(raw_dl)
    if not raw_str or raw_str.lower() in ('tbd', 'tba', 'unknown', 'none'):
        return None

    date_str = None
    iso_stamp = None

    # Thu khop dinh dang ngay ISO YYYY-MM-DD (hoac dung dau gach cheo).
    match = re.search(r'\b(202[5-9]|203[0-9])[-/](\d{1,2})[-/](\d{1,2})\b', raw_str)
    if match:
        y, m, d = match.groups()
        date_str = f"{y}-{int(m):02d}-{int(d):02d}"
        iso_stamp = f"{date_str}T23:59:59-12:00"  # Standard AoE UTC-12
    else:
        # Thu khop dinh dang ngay tieng Anh (vi du: 15 Jan 2026).
        m_match = re.search(r'\b(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+(202[5-9])\b', raw_str, re.I)
        if m_match:
            d_val, m_str, y_val = m_match.groups()
            months = {'jan': 1, 'feb': 2, 'mar': 3, 'apr': 4, 'may': 5, 'jun': 6,
                      'jul': 7, 'aug': 8, 'sep': 9, 'oct': 10, 'nov': 11, 'dec': 12}
            m_num = months[m_str[:3].lower()]
            date_str = f"{y_val}-{m_num:02d}-{int(d_val):02d}"
            iso_stamp = f"{date_str}T23:59:59-12:00"

    if not date_str:
        return None

    return {
        'deadline': iso_stamp,
        'comment': comment,
        'year': year,
        'timezone': 'UTC',
        'original_timezone': 'AoE',
        'original_deadlines': {
            'deadline': f"{date_str} 23:59:59"
        },
        'deadline_dates': {
            'deadline': date_str
        },
        'utc_status': {
            'deadline': 'converted'
        },
        'link': link
    }


_DBLP_CACHE = {}
_DBLP_BLOCKED = True  # Offline by default to prevent connection resets and rate limits


def detect_publisher_from_metadata(name: str, link: str) -> str | None:
    """Suy doan nha xuat ban hoc thuat uy tin tu ten hoi nghi va URL.

    Args:
        name (str): Ten day du cua hoi nghi.
        link (str): URL trang chu cua hoi nghi.

    Returns:
        str | None: Ten nha xuat ban (IEEE, ACM, Springer...) hoac None.
    """
    combined = f"{name} {link}".lower()
    if 'ieee' in combined:
        return 'IEEE'
    if 'acm' in combined or 'sigcomm' in combined or 'sigsac' in combined or 'sigkdd' in combined or 'sigmod' in combined:
        return 'ACM'
    if 'usenix' in combined:
        return 'USENIX'
    if 'springer' in combined or 'lncs' in combined:
        return 'Springer'
    if 'elsevier' in combined or 'sciencedirect' in combined:
        return 'Elsevier'
    if 'aaai' in combined:
        return 'AAAI'
    if 'neurips' in combined or 'nips' in combined:
        return 'Neural Information Processing Systems'
    if 'pmlr' in combined or 'icml' in combined or 'aistats' in combined or 'colt' in combined:
        return 'PMLR'
    return None


def enrich_with_dblp(acronym: str, title: str) -> dict:
    """Truy van DBLP Venue API de bo sung publisher va dblp_url (co cache).

    Args:
        acronym (str): Ten viet tat hoi nghi.
        title (str): Ten day du hoi nghi (dung khi acronym qua ngan).

    Returns:
        dict: Dict chua publisher va dblp_url neu tim thay, hoac dict rong.
    """
    global _DBLP_BLOCKED
    # Bo qua neu dang bat che do offline de tranh bi chan rate-limit.
    if _DBLP_BLOCKED:
        return {}

    query = acronym if len(acronym) >= 3 else title
    if not query or len(query) < 3:
        return {}

    if query in _DBLP_CACHE:
        return _DBLP_CACHE[query]

    url = DBLP_SEARCH_API.format(query=quote(query))
    raw = safe_fetch(url, timeout=5, max_retries=1)
    if not raw:
        return {}

    try:
        data = json.loads(raw.decode('utf-8', errors='replace'))
        hits = data.get('result', {}).get('hits', {}).get('hit', [])
        for hit in hits:
            info = hit.get('info', {})
            venue_acronym = clean_str(info.get('acronym')).upper()
            if venue_acronym == acronym.upper() or acronym.upper() in clean_str(info.get('venue')).upper():
                res = {
                    'publisher': clean_str(info.get('publisher')) or None,
                    'dblp_url': clean_str(info.get('url')) or None
                }
                _DBLP_CACHE[query] = res
                return res
    except Exception:
        pass
    _DBLP_CACHE[query] = {}
    return {}


def load_all_curated_sources(today_cutoff: str = "2026-01-01") -> tuple[dict[str, list[dict]], list[dict]]:
    """Tai va tong hop han nop bai tu cac kho GitHub curated.

    Thu thap du lieu tu ai-deadlines, sec-deadlines va se-deadlines.

    Args:
        today_cutoff (str): Moc ngay ISO YYYY-MM-DD de loc cac han nop bai
            con hieu luc.

    Returns:
        tuple[dict[str, list[dict]], list[dict]]: Cap (aggregated_deadlines
            anh xa acronym chuan -> danh sach vong deadline, curated_venues
            chua metadata hoi nghi de kham pha hoi nghi moi).
    """
    aggregated_deadlines: dict[str, list[dict]] = {}
    curated_venues: list[dict] = []
    seen_venues: set[str] = set()

    for source_name, url in GITHUB_SOURCES.items():
        records = fetch_yaml_source(source_name, url)
        subjects = SUBJECT_MAP.get(source_name, ['Computer Science'])

        for item in records:
            # Cac kho GitHub khac nhau dung ten truong title/name/description khac nhau.
            raw_title = item.get('title') or item.get('name') or ''
            raw_desc = item.get('description') or ''
            link = clean_str(item.get('link'))
            year = int(item.get('year') or datetime.now(timezone.utc).year)

            # Trich xuat va chuan hoa ten viet tat (acronym) cua hoi nghi.
            acronym_cand = item.get('name') if 'description' in item else item.get('title')
            if not acronym_cand:
                acronym_cand = item.get('id', '')
            norm_acronym = normalize_acronym(acronym_cand)

            if not norm_acronym:
                continue

            full_name = clean_str(raw_desc if raw_desc else raw_title)
            if not full_name:
                full_name = norm_acronym

            # Chuan hoa han chot nop bai (co the la chuoi don hoac danh sach).
            raw_dl = item.get('deadline')
            dl_list = raw_dl if isinstance(raw_dl, list) else [raw_dl]

            all_rounds = []
            valid_rounds = []
            for idx, dl_item in enumerate(dl_list, 1):
                comment = f"Round {idx} ({source_name})" if len(dl_list) > 1 else f"Submission ({source_name})"
                entry = parse_deadline_entry(dl_item, year, comment=comment, link=link)
                if entry:
                    all_rounds.append(entry)
                    if entry['deadline_dates']['deadline'] >= today_cutoff:
                        valid_rounds.append(entry)

            # Bo sung han dang ky tom tat (abstract_deadline) neu nguon co cung cap.
            raw_abs = item.get('abstract_deadline')
            if raw_abs:
                abs_entry = parse_deadline_entry(raw_abs, year, comment="Abstract Registration", link=link)
                if abs_entry:
                    all_rounds.insert(0, abs_entry)
                    if abs_entry['deadline_dates']['deadline'] >= today_cutoff:
                        valid_rounds.insert(0, abs_entry)

            if valid_rounds:
                aggregated_deadlines.setdefault(norm_acronym, []).extend(valid_rounds)

            # Kham pha hoi nghi: giu lai thong tin venue de doi chieu dinh danh vao seed.
            tags = item.get('tags') or []
            if isinstance(tags, str):
                tags = [tags]
            matched_subjects = list(subjects)
            sub_val = clean_str(item.get('sub') or '').lower()
            if sub_val in CCF_TAG_MAP:
                matched_subjects = list(dict.fromkeys(matched_subjects + CCF_TAG_MAP[sub_val]))
            for tag in tags:
                tag_lower = clean_str(tag).lower()
                if tag_lower in CCF_TAG_MAP:
                    matched_subjects = list(dict.fromkeys(matched_subjects + CCF_TAG_MAP[tag_lower]))

            keywords = [full_name, norm_acronym] + list(tags)
            if item.get('sub'):
                keywords.append(clean_str(item.get('sub')))

            venue_info = {
                'acronym': clean_str(acronym_cand).replace(' 2025', '').replace(' 2026', '').replace(' 2027', ''),
                'norm_acronym': norm_acronym,
                'name': full_name,
                'homepage_url': link or None,
                'subject_area': matched_subjects,
                'scope_keywords': [k for k in dict.fromkeys(keywords) if k],
                'submission_deadlines': valid_rounds if valid_rounds else all_rounds,
                'source': source_name
            }

            if norm_acronym not in seen_venues:
                seen_venues.add(norm_acronym)
                curated_venues.append(venue_info)

    logger.info(f"Aggregated curated deadlines for {len(aggregated_deadlines)} acronyms; {len(curated_venues)} venues.")
    return aggregated_deadlines, curated_venues


def integrate_curated_into_seed(
    seed_records: list[dict],
    curated_venues: list[dict],
    today_cutoff: str = "2026-01-01",
    conf_path: Path | str | None = None
) -> tuple[list[dict], dict]:
    """Doi soat va tich hop cac hoi nghi tu nguon curated vao danh sach seed.

    1. Neu hoi nghi da co trong seed, bao toan metadata CORE goc.
    2. Kiem tra dinh danh cheo qua ca seed lan file conf.json hien tai.
    3. Tai su dung ID cu neu da tung cap, hoac cap ID trong nho nhat (gap ID)
       hoac max(used_ids) + 1.

    Args:
        seed_records (list[dict]): Danh sach ban ghi seed hien co.
        curated_venues (list[dict]): Danh sach hoi nghi thu thap tu GitHub.
        today_cutoff (str): Moc ngay tham chieu hien tai.
        conf_path (Path | str | None): Duong dan toi conf.json de tra cuu ID cu.

    Returns:
        tuple[list[dict], dict]: Cap (danh sach ban ghi seed da cap nhat,
            bao cao thong ke so hoi nghi moi/trung).
    """
    updated_records = list(seed_records)

    seed_venue_ids = set()
    seed_acronyms = set()
    seed_names = set()

    existing_identity_map: dict[tuple[str, str], str] = {}
    acronym_to_id: dict[str, str] = {}
    name_to_id: dict[str, str] = {}

    all_venues: list[dict] = []
    used_core_ids: set[int] = set()

    for r in seed_records:
        v = r['venue']
        c = r['core']
        all_venues.append(v)

        # Bo sung subject_area con thieu tu cac ma FoR trong ban ghi CORE.
        if not v.get('subject_area'):
            sa = subjects_from_core(c)
            if sa:
                v['subject_area'] = sa

        c_id = c.get('id', '')
        if str(c_id).isdigit():
            used_core_ids.add(int(c_id))

        vid = v.get('id')
        if vid:
            seed_venue_ids.add(vid)

        v_acr = normalize_acronym(v.get('acronym'))
        c_acr = normalize_acronym(c.get('acronym'))
        v_name = clean_str(v.get('name')).lower()
        c_name = clean_str(c.get('name')).lower()

        if v_acr:
            seed_acronyms.add(v_acr)
            if vid:
                acronym_to_id[v_acr] = vid
        if c_acr:
            seed_acronyms.add(c_acr)
            if vid:
                acronym_to_id[c_acr] = vid
        if v_name:
            seed_names.add(v_name)
            if vid:
                name_to_id[v_name] = vid
        if c_name:
            seed_names.add(c_name)
            if vid:
                name_to_id[c_name] = vid

        if vid:
            if v_acr and v_name:
                existing_identity_map[(v_acr, v_name)] = vid
            if c_acr and c_name:
                existing_identity_map[(c_acr, c_name)] = vid

    # Doc them file conf.json cong khai (neu co) de ghi nhan cac ID da tung phat hanh.
    if conf_path is not None:
        cp = Path(conf_path)
        if cp.exists():
            try:
                conf_data = json.loads(cp.read_text(encoding='utf-8'))
                if isinstance(conf_data, list):
                    for v in conf_data:
                        all_venues.append(v)
                        vid = v.get('id')
                        acr = normalize_acronym(v.get('acronym'))
                        nm = clean_str(v.get('name')).lower()
                        if vid:
                            if acr:
                                acronym_to_id.setdefault(acr, vid)
                            if nm:
                                name_to_id.setdefault(nm, vid)
                            if acr and nm:
                                existing_identity_map.setdefault((acr, nm), vid)
            except Exception as e:
                logger.warning(f"Could not load conf file from {conf_path}: {e}")

    # Tap hop tat ca chi so ID dang su dung trong ca seed va conf.json.
    used_ids: set[int] = set()
    for v in all_venues:
        vid = str(v.get('id', ''))
        m = re.match(r'^CONF-(\d+)$', vid)
        if m:
            used_ids.add(int(m.group(1)))

    # Tim cac ID trong (gap) do tung loai bo hoi nghi truoc day.
    gap_ids: list[int] = []
    if used_ids:
        max_id = max(used_ids)
        gap_ids = sorted(set(range(1, max_id + 1)) - used_ids)

    stats = {
        'new_venues_discovered': 0,
        'new_venues_added': [],
        'existing_venues_matched': 0
    }

    for cv in curated_venues:
        norm_acr = cv['norm_acronym']
        norm_name = clean_str(cv['name']).lower()

        # Kiem tra xem hoi nghi da ton tai trong danh sach seed hay chua.
        matched_rec = None
        for r in updated_records:
            v_acr = normalize_acronym(r['venue'].get('acronym'))
            c_acr = normalize_acronym(r['core'].get('acronym'))
            v_name_cand = clean_str(r['venue'].get('name')).lower()
            c_name_cand = clean_str(r['core'].get('name')).lower()
            if (norm_acr and (norm_acr == v_acr or norm_acr == c_acr)) or (norm_name and (norm_name == v_name_cand or norm_name == c_name_cand)):
                matched_rec = r
                break

        if matched_rec is not None or ((norm_acr, norm_name) in existing_identity_map and existing_identity_map[(norm_acr, norm_name)] in seed_venue_ids) or norm_acr in seed_acronyms or norm_name in seed_names:
            stats['existing_venues_matched'] += 1
            if matched_rec is not None:
                mv = matched_rec.get('venue', {})
                if not mv.get('subject_area') and cv.get('subject_area'):
                    mv['subject_area'] = list(cv['subject_area'])
                if cv.get('scope_keywords'):
                    existing_kw = mv.get('scope_keywords') or []
                    mv['scope_keywords'] = list(dict.fromkeys(existing_kw + cv['scope_keywords']))
            continue

        # Tai su dung CONF-XXX da co trong registry cong khai neu khop dinh danh.
        existing_conf_id = (
            existing_identity_map.get((norm_acr, norm_name))
            or acronym_to_id.get(norm_acr)
            or name_to_id.get(norm_name)
        )

        if existing_conf_id:
            new_conf_id = existing_conf_id
            m = re.match(r'^CONF-(\d+)$', new_conf_id)
            if m:
                num = int(m.group(1))
                used_ids.add(num)
                if num in gap_ids:
                    gap_ids.remove(num)
        else:
            # Cap ID trong nho nhat neu co, nguoc lai tang tuan tu tu max(used_ids).
            if gap_ids:
                gap_id = gap_ids.pop(0)
                used_ids.add(gap_id)
                new_conf_id = f"CONF-{gap_id:03d}"
            else:
                next_id = max(used_ids) + 1 if used_ids else 1
                used_ids.add(next_id)
                new_conf_id = f"CONF-{next_id:03d}"

        next_core = max(used_core_ids) + 1 if used_core_ids else 1
        used_core_ids.add(next_core)
        new_core_id = str(next_core)

        # Nhan dien nha xuat ban tu metadata hoac qua DBLP (neu cho phep goi mang).
        detected_pub = detect_publisher_from_metadata(cv['name'], cv.get('homepage_url') or '')
        dblp_meta = {}
        if not detected_pub and not _DBLP_BLOCKED:
            dblp_meta = enrich_with_dblp(cv['acronym'], cv['name'])
        pub = detected_pub or dblp_meta.get('publisher')

        new_record = {
            'core': {
                'id': new_core_id,
                'name': cv['name'],
                'acronym': cv['acronym'],
                'source': 'ICORE2026',
                'rank': 'Unranked',
                'dblp': 'Yes' if dblp_meta.get('dblp_url') else 'No',
                'primary_for': '4600',
                'secondary_for': '',
                'tertiary_for': '',
                'portal_url': cv['homepage_url'] or f"https://dblp.org/db/conf/{cv['acronym'].lower()}",
                'note': f"Discovered via {cv['source']}",
                'note_links': [],
                'note_images': [],
                'dblp_url': dblp_meta.get('dblp_url'),
                'comments_count': 0,
                'average_rating': None
            },
            'venue': {
                'id': new_conf_id,
                'name': cv['name'],
                'acronym': cv['acronym'],
                'issn': None,
                'eissn': None,
                'publisher': pub,
                'core_rank': None,  # None means Unranked per cleaning.py policy
                'subject_area': cv['subject_area'],
                'scope_keywords': cv['scope_keywords'],
                'scope': cv.get('scope'),
                'submission_deadlines': cv['submission_deadlines'],
                'homepage_url': cv['homepage_url']
            }
        }

        updated_records.append(new_record)
        seed_venue_ids.add(new_conf_id)
        if norm_acr:
            seed_acronyms.add(norm_acr)
            acronym_to_id[norm_acr] = new_conf_id
        if norm_name:
            seed_names.add(norm_name)
            name_to_id[norm_name] = new_conf_id
        if norm_acr and norm_name:
            existing_identity_map[(norm_acr, norm_name)] = new_conf_id

        stats['new_venues_discovered'] += 1
        stats['new_venues_added'].append({
            'id': new_conf_id,
            'acronym': cv['acronym'],
            'name': cv['name'],
            'deadlines_count': len(cv['submission_deadlines'])
        })

    logger.info(f"Integrated {stats['new_venues_discovered']} new conferences into seed catalog.")
    return updated_records, stats
