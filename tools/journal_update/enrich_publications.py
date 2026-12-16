"""Prepare Crossref keyword updates for the directory, with resumable batches."""

import argparse
from collections import Counter, defaultdict
import gzip
import json
from pathlib import Path
import re
import time
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode

from publication_keywords import ROOT, YEARS, merge_scope_keywords, mine_titles, request_crossref, write_json

MINOR_WORDS = set('''about across after against all also before cost general generic
international large low high long short real using towards toward survey
editorial overview introduction advances recent modern practical basic different
future directions pilot literature literature-review current special issue'''.split())
ISSN = re.compile(r'\d{4}-\d{3}[\dX]', re.I)
FILES = {'journal': 'jour.json', 'conference': 'conf.json'}
CHECKPOINT_ID = re.compile(r'(?:JOUR-\d{4,}|CONF-\d{3,})')


def transfer_checkpoint(cache, archive, exporting):
    """Xuat hoac nhap file nen gzip chua du lieu checkpoint cac venue.

    Args:
        cache (Path): Thu muc luu cac tep JSON cache theo tung ID.
        archive (Path): Duong dan tep nen .json.gz dich hoac nguon.
        exporting (bool): True de xuat tu cache ra gzip, False de nhap.
    """
    if exporting:
        # Gom tat ca ban ghi hop le tu cache va dong goi thanh 1 JSON nen
        records = {
            path.stem: json.loads(path.read_text(encoding='utf-8'))
            for path in sorted(cache.glob('*.json'))
            if CHECKPOINT_ID.fullmatch(path.stem)
        }
        if not records:
            raise ValueError('No processed venues to export.')
        with gzip.open(archive, 'wt', encoding='utf-8') as stream:
            json.dump(records, stream, ensure_ascii=False, separators=(',', ':'))
    else:
        # Giai nen gzip va khoi phuc tung tep JSON chua ton tai vao cache
        with gzip.open(archive, 'rt', encoding='utf-8') as stream:
            records = json.load(stream)
        cache.mkdir(parents=True, exist_ok=True)
        for venue_id, record in records.items():
            if not CHECKPOINT_ID.fullmatch(venue_id):
                raise ValueError(f'Invalid checkpoint ID: {venue_id}')
            path = cache / f'{venue_id}.json'
            if not path.exists():
                write_json(path, record)
    print(f'Checkpoint contains {len(records)} processed venues.', flush=True)


def venue_identity(kind, venue):
    """Tao khoa dinh danh danh sach de phat hien thay doi thong tin venue.

    Args:
        kind (str): Loai venue ('journal' hoac 'conference').
        venue (dict): Ban ghi thong tin venue.

    Returns:
        list: Danh sach truong dinh danh phuc vu doi chieu cache.
    """
    return [kind, venue['name'], venue.get('acronym'), venue.get('issn'), venue.get('eissn')]


def event_key(value, acronym):
    """Chuan hoa ten hoi nghi de so khop su kien Crossref chinh xac.

    Args:
        value (str): Ten hoi nghi hoac container-title can chuan hoa.
        acronym (str | None): Ten viet tat hoi nghi neu co.

    Returns:
        str: Chuoi khoa da loai nam, lan to chuc, tien to IEEE/ACM.
    """
    value = unicodedata.normalize('NFKC', value).casefold()
    # Loai bo tien to mo dau va nam hoac so lan to chuc (vd: 2024, 32nd)
    value = re.sub(r'^(?:proceedings of |the )+', '', value)
    value = re.sub(r'\b(?:19\d{2}|20\d{2}|\d+(?:st|nd|rd|th))\b', ' ', value)
    if acronym:
        value = re.sub(r'\(\s*' + re.escape(acronym.casefold()) + r'\s*\)', ' ', value)
    value = value.replace('&', ' and ')
    key = ' '.join(re.findall(r'[^\W_]+', value))
    return re.sub(r'^(?:the |ieee cvf |ieee acm |ieee |acm )+', '', key)


def trusted_event(work, venue):
    """Kiem tra bai bao hoi nghi tu Crossref co thuoc su kien chinh khong.

    Args:
        work (dict): Ban ghi bai bao tu Crossref.
        venue (dict): Ban ghi hoi nghi muc tieu.

    Returns:
        bool: True neu ten su kien khop va co it nhat 3 tu dinh danh.
    """
    event = work.get('event') or {}
    names = [event['name']] if event.get('name') else work.get('container-title', [])
    key = event_key(venue['name'], venue.get('acronym'))
    # Tranh khop nham cac hoi nghi co ten qua ngan hoac workshop le
    return len(key.split()) >= 3 and any(
        event_key(name, venue.get('acronym')) == key for name in names
    )


def fetch_venue(kind, venue):
    """Truy van Crossref va khai pha toi da 20 cum tu khoa cho 1 venue.

    Args:
        kind (str): Loai venue ('journal' hoac 'conference').
        venue (dict): Thong tin venue can truy van va khai pha tu khoa.

    Returns:
        tuple[str, int, dict]: (trang thai, so bai bao, tu khoa da chon).
    """
    # Tranh trung lap va kiem tra dinh dang ISSN cho tap chi
    issns = list(dict.fromkeys(
        value.upper() for key in ('eissn', 'issn')
        if (value := venue.get(key)) and ISSN.fullmatch(value)
    ))
    if kind == 'journal' and not issns:
        return 'missing_issn', 0, {}

    options = {
        'filter': f'from-pub-date:{YEARS.start}-01-01,until-pub-date:{YEARS[-1]}-12-31',
        'rows': 500,
    }
    groups = defaultdict(dict)
    # Cau hinh bo loc rieng cho tap chi (ISSN) vs hoi nghi (container-title)
    if kind == 'journal':
        options['filter'] += ',type:journal-article,issn:' + '|'.join(issns)
        options['select'] = 'DOI,title,ISSN,published'
    else:
        options['filter'] += ',type:proceedings-article'
        options['query.container-title'] = venue['name']
        options['select'] = 'DOI,title,published,event,container-title'
    for work in request_crossref('works', urlencode(options))['items']:
        date = (work.get('published') or {}).get('date-parts', [[]])[0]
        title = work.get('title') or []
        doi = work.get('DOI')
        if not (date and date[0] in YEARS and title and doi):
            continue
        if kind == 'journal' and not set(issns).intersection(work.get('ISSN', [])):
            continue
        if kind == 'conference' and not trusted_event(work, venue):
            continue
        groups[date[0]][doi.lower()] = title[0]

    # Khai pha n-gram va giu cum >= 2 tu khong chua tu pho thong qua chung
    count, candidates = mine_titles(groups)
    candidates = {
        phrase: proof for phrase, proof in candidates.items()
        if len(phrase.split()) >= 2 and not MINOR_WORDS.intersection(phrase.split())
    }
    ordered = sorted(candidates, key=lambda phrase: (-candidates[phrase]['article_count'], phrase))
    selected = {}
    for phrase in ordered:
        # Loai bo cum con hoac cum bao trum da co trong danh sach chon
        if any(f' {phrase} ' in f' {prior} ' or f' {prior} ' in f' {phrase} '
               for prior in selected):
            continue
        selected[phrase] = candidates[phrase]
        if len(selected) == 20:
            break
    return ('enriched' if selected else 'insufficient_evidence'), count, selected


def run(data_dir, output, cache, max_minutes, limit, kind='all'):
    """Chay quy trinh thu thap bang chung Crossref co gioi han thoi gian/luot.

    Args:
        data_dir (Path): Thu muc chua du lieu goc conf.json / jour.json.
        output (Path): Thu muc luu ket qua va bao cao bang chung.
        cache (Path): Thu muc cache theo tung venue ID de resume.
        max_minutes (float): Gioi han thoi gian chay (phut).
        limit (int): So luot truy van moi toi da (0 la khong gioi han).
        kind (str): Loai venue xu ly ('all', 'journal', 'conference').
    """
    directories = {
        selected: json.loads((data_dir / file).read_text(encoding='utf-8'))
        for selected, file in FILES.items() if kind in ('all', selected)
    }
    cache.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    pilot_path = Path(__file__).with_name('publication_keyword_evidence.json')
    pilot = json.loads(pilot_path.read_text(encoding='utf-8'))['journals']
    evidence = {}
    deadline = time.monotonic() + max_minutes * 60
    attempted = 0
    interrupted = False
    for kind in ('conference', 'journal'):
        for venue in directories.get(kind, []):
            identity = venue_identity(kind, venue)
            path = cache / (venue['id'] + '.json')
            record = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
            # Uu tien dung ket qua pilot da kiem dinh neu trung khop tap chi
            if kind == 'journal':
                curated = pilot.get(venue.get('eissn')) or pilot.get(venue.get('issn'))
                if curated and curated['name'] == venue['name']:
                    record = {'identity': identity, 'status': 'already_enriched',
                              'titles': curated['crossref_titles'], 'keywords': curated['keywords']}
            # Chi truy van API neu cache thieu hoac danh tinh venue thay doi
            if record.get('identity') != identity:
                if interrupted or time.monotonic() >= deadline or (limit and attempted >= limit):
                    record = {'status': 'pending'}
                else:
                    attempted += 1
                    try:
                        status, count, terms = fetch_venue(kind, venue)
                    except (HTTPError, URLError, TimeoutError) as exc:
                        interrupted = True
                        print(f'Crossref stopped at {venue["id"]}: {exc}', flush=True)
                        record = {'status': 'retry'}
                    else:
                        record = {'identity': identity, 'status': status,
                                  'titles': count, 'keywords': terms}
                        write_json(path, record)
                    if attempted % 100 == 0:
                        print(f'{attempted} venues queried in this run', flush=True)
            if record.get('keywords'):
                merge_scope_keywords(venue, record['keywords'])
            evidence[venue['id']] = {'name': venue['name'], 'kind': kind, **record}

    # Xuat tong hop ket qua theo loai va bao cao bang chung JSON
    summary = {
        kind: dict(Counter(row['status'] for row in evidence.values() if row['kind'] == kind))
        for kind in directories
    }
    for kind, rows in directories.items():
        write_json(output / FILES[kind], rows)
    write_json(output / 'publication_keyword_report.json', {
        'source': 'Crossref', 'years': list(YEARS), 'max_records_per_venue': 500,
        'summary': summary, 'venues': evidence,
    })
    print(json.dumps(summary), flush=True)


def apply_report(data_dir, report_path, kind='all'):
    """Ap dung bang chung tu khoa da kiem dinh vao du lieu chinh conf/jour.

    Args:
        data_dir (Path): Thu muc chua conf.json / jour.json hien hanh.
        report_path (Path): Duong dan file publication_keyword_report.json.
        kind (str): Loai venue ap dung ('all', 'journal', 'conference').
    """
    report = json.loads(report_path.read_text(encoding='utf-8'))
    if report.get('source') != 'Crossref' or report.get('years') != list(YEARS):
        raise ValueError('Unexpected evidence source or year range.')
    updates = {}
    for selected, filename in FILES.items():
        if kind not in ('all', selected):
            continue
        path = data_dir / filename
        rows = json.loads(path.read_text(encoding='utf-8'))
        count = 0
        for venue in rows:
            record = report['venues'].get(venue['id'], {})
            # Chi cap nhat khi identity trung khop va trang thai la enriched
            if record.get('identity') != venue_identity(selected, venue):
                continue
            if record.get('status') != 'enriched':
                continue
            keywords = record['keywords']
            if not isinstance(keywords, dict) or not 1 <= len(keywords) <= 20:
                raise ValueError(f'Invalid keywords for {venue["id"]}')
            # Kiem tra chat che bang chung DOI qua it nhat 2 nam, >= 3 bai bao
            for term, proof in keywords.items():
                examples = proof['doi_examples_by_year']
                dois = {doi for group in examples.values() for doi in group}
                if (not 2 <= len(term.split()) <= 3 or proof['article_count'] < 3
                        or len(examples) < 2 or len(dois) < 3
                        or any(not re.fullmatch(r'10\.\d{4,9}/\S+', doi) for doi in dois)):
                    raise ValueError(f'Invalid DOI evidence for {venue["id"]}: {term}')
            count += merge_scope_keywords(venue, keywords)
        if count:
            updates[path] = rows
        print(f'{filename}: {count} venues to update')
    for path, rows in updates.items():
        write_json(path, rows)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=ROOT / 'data')
    parser.add_argument('--kind', choices=('all', *FILES), default='all')
    parser.add_argument('--output', type=Path, default=ROOT / '.cache' / 'publication-update-output')
    parser.add_argument('--cache', type=Path, default=ROOT / '.cache' / 'publication-update-v2')
    parser.add_argument('--max-minutes', type=float, default=20)
    parser.add_argument('--limit', type=int, default=0, help='Maximum new queries (0 means no count limit)')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--apply-report', type=Path, help='Apply reviewed evidence to current venue identities')
    mode.add_argument('--export-checkpoint', type=Path, help='Export processed venue evidence to a gzip file')
    mode.add_argument('--import-checkpoint', type=Path, help='Fill missing cache entries from a gzip file')
    args = parser.parse_args()
    if archive := args.export_checkpoint or args.import_checkpoint:
        transfer_checkpoint(args.cache, archive, exporting=bool(args.export_checkpoint))
        raise SystemExit(0)
    if args.apply_report:
        apply_report(args.data_dir, args.apply_report, args.kind)
        raise SystemExit(0)
    if args.output.resolve() == args.data_dir.resolve():
        parser.error('Use a separate output directory for review.')
    if args.limit < 0 or args.max_minutes < 0:
        parser.error('Limits must be nonnegative.')
    run(args.data_dir, args.output, args.cache, args.max_minutes, args.limit, args.kind)
