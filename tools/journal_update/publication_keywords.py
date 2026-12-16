"""Collect and mine Crossref article titles for a journal pilot."""

import argparse
from calendar import monthrange
from collections import Counter, defaultdict
import html
import json
from pathlib import Path
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
PILOT = ('2169-3536', '2045-2322', '1932-6203', '0167-4048')
SAMPLED = {'2045-2322', '1932-6203'}
YEARS = range(2022, 2026)
PAGE_SIZE = 1000
STOP = set('''
a an the in of for and to with from on by at as between through during using
based via under over into toward towards is are be can their its how what
new novel improved efficient effective robust proposed approach method
methods study studies analysis effects effect impact performance
evaluation research application applications design system systems model
models results based case review evidence cross sectional correction
article retraction association associations risk factors among different
approaches framework strategy strategies comparison comparative
'''.split())
TITLE_SKIP = re.compile(r'^(?:correction|erratum|corrigendum|retraction|editorial)\b', re.I)
TOKEN = re.compile(r"[^\W\d_]+", re.UNICODE)


def fetch(issn, start, end, cursor):
    """Truy van mot trang ket qua bai bao Crossref cua tap chi theo ISSN.

    Args:
        issn (str): Ma ISSN hoac eISSN cua tap chi.
        start (str): Ngay bat dau khoang thoi gian (YYYY-MM-DD).
        end (str): Ngay ket thuc khoang thoi gian (YYYY-MM-DD).
        cursor (str): Con tro phan trang Crossref ('*' cho trang dau).

    Returns:
        dict: Phan 'message' JSON tu Crossref API.
    """
    params = urlencode({
        'filter': f'type:journal-article,from-pub-date:{start},until-pub-date:{end}',
        'select': 'DOI,title,ISSN',
        'rows': PAGE_SIZE,
        'cursor': cursor,
    })
    return request_crossref(f'journals/{issn}/works', params)


def request_crossref(endpoint, params):
    """Gui HTTP GET toi Crossref API co rate-limit va retry backoff khi loi.

    Args:
        endpoint (str): Duong dan API con tren api.crossref.org.
        params (str): Chuoi query da encode URL.

    Returns:
        dict: Du lieu 'message' trong phan hoi JSON.
    """
    url = f'https://api.crossref.org/{endpoint}?{params}'
    for attempt in range(5):
        # Giu nhip toi thieu ~1.05s moi request de tranh vuot nguong Crossref
        time.sleep(1.05)
        try:
            request = Request(url, headers={'User-Agent': 'IE104-journal-keyword-pilot/1.0'})
            with urlopen(request, timeout=45) as response:
                return json.load(response)['message']
        except HTTPError as exc:
            # Chi thu lai toi da 5 lan voi cac ma loi tam thoi (429, 5xx)
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 4:
                raise
            retry_after = exc.headers.get('Retry-After', '')
            time.sleep(max(2 ** attempt, int(retry_after) if retry_after.isdigit() else 0))
        except (URLError, TimeoutError):
            if attempt == 4:
                raise
            time.sleep(2 ** attempt)


def write_json(path, data):
    """Ghi du lieu JSON an toan (atomic write) qua file tam .tmp.

    Args:
        path (Path): Duong dan file JSON dich.
        data (Any): Du lieu tuan tu hoa duoc thanh JSON.
    """
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def merge_scope_keywords(venue, terms):
    """Gop them tu khoa moi vao scope_keywords, giu thu tu va khong trung lap.

    Args:
        venue (dict): Ban ghi venue can bo sung tu khoa.
        terms (Iterable[str]): Tap tu khoa moi can gop.

    Returns:
        bool: True neu co it nhat 1 tu khoa moi duoc them.
    """
    original = venue.get('scope_keywords') or []
    # So sanh khong phan biet hoa/thuong va khoang trang thua
    existing = {term.strip().casefold() for term in original}
    added = []
    for term in terms:
        key = term.strip().casefold()
        if key and key not in existing:
            added.append(term)
            existing.add(key)
    if added:
        venue['scope_keywords'] = original + added
    return bool(added)


def cache_path(cache, issn, year):
    """Tao duong dan file cache theo ISSN, nam va co lay mau dinh ky.

    Args:
        cache (Path): Thu muc cache.
        issn (str): Ma ISSN cua tap chi.
        year (int): Nam xuat ban.

    Returns:
        Path: Duong dan file JSON cache tuong ung.
    """
    suffix = '-sample' if issn in SAMPLED else ''
    return cache / f'{issn}-{year}{suffix}.json'


def collect(cache):
    """Thu thap tieu de bai bao Crossref cua cac tap chi pilot theo nam.

    Args:
        cache (Path): Thu muc luu file cache JSON tung nam.
    """
    cache.mkdir(parents=True, exist_ok=True)
    for issn in PILOT:
        for year in YEARS:
            path = cache_path(cache, issn, year)
            if path.exists():
                continue
            articles = {}
            windows = [(f'{year}-01-01', f'{year}-12-31')]
            # Tap chi co san luong qua lon duoc lay mau 4 thang dai dien moi nam
            if issn in SAMPLED:
                windows = [
                    (f'{year}-{month:02d}-01', f'{year}-{month:02d}-{monthrange(year, month)[1]}')
                    for month in (1, 4, 7, 10)
                ]
            for start, end in windows:
                cursor = '*'
                while True:
                    page = fetch(issn, start, end, cursor)
                    items = page['items']
                    for row in items:
                        if row.get('title') and row.get('DOI') and issn in row.get('ISSN', []):
                            articles[row['DOI'].lower()] = row['title'][0]
                    if issn in SAMPLED or len(items) < PAGE_SIZE:
                        break
                    cursor = page['next-cursor']
            write_json(path, articles)
            print(f'{issn} {year}: {len(articles)} unique titles', flush=True)


def title_phrases(title):
    """Trich xuat tap cum tu 1-3 tu co nghia tu tieu de bai bao.

    Args:
        title (str): Tieu de bai bao goc (co the chua the HTML/entity).

    Returns:
        set[str]: Tap cac n-gram da loc bo stopwords va token ngan < 3 ky tu.
    """
    # Giai ma HTML va loai bo the rac, bo qua bai dang chinh sua/rut bai
    title = html.unescape(re.sub(r'<[^>]+>', ' ', title)).casefold().strip()
    if TITLE_SKIP.match(title):
        return set()
    phrases = set()
    # Cat theo dau cau va chu so de khong noi ghep tu qua ranh gioi menh de
    for segment in re.split(r'[:;,.!?()/–—]|\d+', title):
        words = TOKEN.findall(segment)
        for index, word in enumerate(words):
            if len(word) < 3 or word in STOP:
                continue
            for length in range(1, 4):
                chunk = words[index:index + length]
                if len(chunk) != length or any(len(token) < 3 or token in STOP for token in chunk):
                    break
                phrases.add(' '.join(chunk))
    return phrases


def mine_titles(titles_by_year):
    """Dem tan suat n-gram va luu bang chung DOI theo tung nam xuat ban.

    Args:
        titles_by_year (dict[int, dict[str, str]]): Map nam -> {doi: title}.

    Returns:
        tuple[int, dict]: (tong so bai bao khong trung, dict cum tu dat nguong).
    """
    counts = Counter()
    examples = defaultdict(dict)
    seen = set()
    for year, titles in sorted(titles_by_year.items()):
        for doi, title in sorted(titles.items()):
            # Khong dem trung cung mot DOI neu xuat hien o nhieu nam
            if doi in seen:
                continue
            seen.add(doi)
            for phrase in title_phrases(title):
                counts[phrase] += 1
                dois = examples[phrase].setdefault(year, [])
                if len(dois) < 3:
                    dois.append(doi)
    # Chi giu cum tu xuat hien o >= 3 bai bao va toi thieu 2 nam khac nhau
    return len(seen), {
        phrase: {'article_count': counts[phrase], 'doi_examples_by_year': examples[phrase]}
        for phrase in sorted(counts, key=lambda term: (-counts[term], term))
        if counts[phrase] >= 3 and len(examples[phrase]) >= 2
    }


def candidates(cache, issn):
    """Doc cache tieu de cac nam cua 1 ISSN va goi mine_titles().

    Args:
        cache (Path): Thu muc cache JSON.
        issn (str): Ma ISSN cua tap chi.

    Returns:
        tuple[int, dict]: Ket qua tu mine_titles().
    """
    titles_by_year = {
        year: json.loads(cache_path(cache, issn, year).read_text(encoding='utf-8'))
        for year in YEARS
    }
    return mine_titles(titles_by_year)


def publish(cache, reviewed_path):
    """Doi chieu danh sach tu khoa da duyet voi corpus va cap nhat jour.json.

    Args:
        cache (Path): Thu muc cache tieu de Crossref.
        reviewed_path (Path): Duong dan file JSON chua tu khoa da kiem duyet.
    """
    reviewed = json.loads(reviewed_path.read_text(encoding='utf-8'))
    if set(reviewed) != set(PILOT):
        raise ValueError('The reviewed list must cover the four pilot ISSNs.')
    journals_path = ROOT / 'data' / 'jour.json'
    journals = json.loads(journals_path.read_text(encoding='utf-8'))
    evidence = {'source': 'Crossref', 'years': list(YEARS), 'journals': {}}
    for issn, keywords in reviewed.items():
        matches = [row for row in journals if issn in (row.get('issn'), row.get('eissn'))]
        if len(matches) != 1:
            raise ValueError(f'Expected a unique journal for {issn}.')
        if not 1 <= len(keywords) <= 25 or len(set(keywords)) != len(keywords):
            raise ValueError(f'Expected 1–25 unique reviewed terms for {issn}.')
        count, phrases = candidates(cache, issn)
        unknown = set(keywords) - phrases.keys()
        if unknown:
            raise ValueError(f'{issn}: terms below the evidence threshold: {sorted(unknown)}')
        journal = matches[0]
        legacy = journal.pop('publication_keywords', [])
        merge_scope_keywords(journal, [*legacy, *keywords])
        evidence['journals'][issn] = {
            'name': journal['name'],
            'crossref_titles': count,
            'coverage': ('up to 1000 records in each January, April, July and October'
                         if issn in SAMPLED else 'full calendar years'),
            'keywords': {keyword: phrases[keyword] for keyword in keywords},
        }
    write_json(Path(__file__).with_name('publication_keyword_evidence.json'), evidence)
    write_json(journals_path, journals)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache', type=Path, default=ROOT / '.cache' / 'crossref-publications')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--mine', action='store_true', help='Mine cached titles without network access')
    mode.add_argument('--publish', type=Path, metavar='REVIEWED_JSON',
                      help='Apply reviewed ISSN-to-keyword lists and export DOI evidence')
    args = parser.parse_args()
    if args.publish:
        publish(args.cache, args.publish)
    elif args.mine:
        for issn in PILOT:
            count, phrases = candidates(args.cache, issn)
            write_json(args.cache / f'{issn}-candidates.json', {'titles': count, 'phrases': phrases})
    else:
        collect(args.cache)
