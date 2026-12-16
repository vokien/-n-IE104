"""Pipeline cap nhat du lieu hoi nghi tu CCF, WikiCFP va cac nguon GitHub.

Thuc hien thu thap, hop nhat vong nop bai, lam giau metadata, lam sach
du lieu va xuat ban atomic ra file conf.json theo schema chi dinh.
"""
from __future__ import annotations

import argparse
import copy
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from datetime import date, datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time
import zipfile
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
import cleaning as prep
import enricher
from http_client import WikiClient, CrawlPaused, SourceError, github_get
from multi_sources import load_all_curated_sources, integrate_curated_into_seed, normalize_acronym
import sources

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FIELDS = ('id', 'name', 'acronym', 'issn', 'eissn', 'publisher', 'core_rank',
          'subject_area', 'scope_keywords', 'scope', 'submission_deadlines', 'homepage_url')
POLICY_VERSION = 1


@contextmanager
def run_lock(state_dir):
    """Tao khoa doc quyen tren dia ben ngoai state_dir khi chay refresh.

    Args:
        state_dir (Path): Thu muc cache trang thai cua pipeline.

    Yields:
        None: Giu khoa trong suot phien chay va xoa khi thoat.
    """
    # Dat lock ben ngoai thu muc cache de tranh bi dong bo nham sang runner khac.
    state_dir.parent.mkdir(parents=True, exist_ok=True)
    lock = state_dir.with_name(state_dir.name + '.lock')
    try:
        with lock.open('x', encoding='utf-8') as stream:
            json.dump({'pid': os.getpid()}, stream)
    except FileExistsError as error:
        raise RuntimeError('Another refresh owns the lock; verify the process before removing ' + str(lock)) from error
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


def load(path):
    """Doc va giai ma file JSON UTF-8 tu duong dan chi dinh.

    Args:
        path (str | Path): Duong dan toi file JSON.

    Returns:
        Any: Du lieu Python da giai ma tu JSON.
    """
    return json.loads(Path(path).read_text(encoding='utf-8'))


def digest(path):
    """Tinh chuoi bam SHA-256 cho noi dung file.

    Args:
        path (str | Path): Duong dan file can tinh checksum.

    Returns:
        str: Chuoi hex SHA-256 dai 64 ky tu.
    """
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def validate_seed(seed):
    """Kiem tra phien ban schema, tinh duy nhat CORE ID va cau truc seed.

    Args:
        seed (dict): Noi dung doc tu file seed.json.

    Returns:
        list[dict]: Danh sach ban ghi records hop le trong seed.
    """
    if seed.get('schema_version') != 1 or seed.get('ranking_source') != 'ICORE2026':
        raise ValueError('Unexpected conference seed version')
    records = seed['records']
    if not records or len({r['core']['id'] for r in records}) != len(records):
        raise ValueError('Empty seed or duplicate CORE identity')
    prep.check_structure([r['venue'] for r in records], 'conference')
    for record in records:
        if record['core']['source'] != seed['ranking_source']:
            raise ValueError('Mixed ranking versions')
    return records


def deadline_day(timeline):
    """Lay ngay duong lich UTC cua han nop bai chinh trong mot vong timeline.

    Args:
        timeline (dict): Doi tuong vong nop bai trong submission_deadlines.

    Returns:
        date | None: Ngay han chot dang date, hoac None neu khong co/loi.
    """
    value = timeline.get('deadline')
    if value:
        try:
            stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
            if stamp.tzinfo:
                return stamp.astimezone(timezone.utc).date()
        except (ValueError, TypeError):
            pass
    value = timeline.get('deadline_dates', {}).get('deadline')
    try:
        return date.fromisoformat(value) if value else None
    except (ValueError, TypeError):
        return None


def unique_terms(terms):
    """Khu trung lap danh sach thuat ngu theo khoa chuan hoa giu thu tu dau.

    Args:
        terms (iterable[str]): Danh sach chuoi thuat ngu dau vao.

    Returns:
        list[str]: Danh sach thuat ngu da lam sach va loai bo trung lap.
    """
    result = {}
    for value in terms:
        if isinstance(value, str) and value.strip():
            result.setdefault(prep.key(value), prep.text(value))
    return list(result.values())


def merged_rounds(editions, report):
    """Hop nhat cac vong nop bai tu nhieu nguon ma van giu cac ky khac nhau.

    Uu tien giu moc CCF, bo sung cac moc con thieu tu vong WikiCFP khop
    duy nhat theo ngay phat hanh va ghi nhan xung dot neu co.

    Args:
        editions (list[dict]): Danh sach cac ky to chuc tu CCF/Curated/Seed/Wiki.
        report (dict): Tu dien bao cao ghi nhan so vong trung va xung dot.

    Returns:
        list[dict]: Danh sach cac vong nop bai da chuan hoa va khu trung lap.
    """
    result, seen = [], {}
    origins = []
    report.setdefault('cross_source_date_conflicts', [])

    def published_day(item):
        """Trich xuat phan ngay YYYY-MM-DD goc cua moc deadline.

        Args:
            item (dict): Vong nop bai da chuan hoa qua sources.rounds().

        Returns:
            str | None: Chuoi ngay 10 ky tu hoac None.
        """
        value = item.get('original_deadlines', {}).get('deadline')
        return str(value)[:10] if value else None

    def cycle_label(item):
        """Nhan dien nhan so vong/ky (1, 2, track...) tu comment cua vong.

        Args:
            item (dict): Vong nop bai can tach nhan chu ky.

        Returns:
            str | None: Ma chu ky/vong da chuan hoa hoac None neu khong co.
        """
        label = prep.key(str(item.get('comment') or ''))
        match = re.search(r'\b(first|second|third|fourth|\d+(?:st|nd|rd|th)?)\s*(?:round|cycle)\b|\b(?:round|cycle)\s*(\d+)\b', label)
        if match:
            value = match[1] or match[2]
            return {'first': '1', 'second': '2', 'third': '3', 'fourth': '4'}.get(value, re.sub(r'\D', '', value))
        if re.search(r'\b(?:track|round|cycle)\b', label):
            return re.sub(r'^wikicfp cfp text\s*:\s*', '', label)
        return None

    for edition in editions:
        for item in sources.rounds([edition]):
            # Neu la vong tu WikiCFP, thu ghep vao vong CCF tuong ung de bo sung moc thieu.
            if edition.get('_origin') == 'wiki' and published_day(item):
                matches = [i for i, existing in enumerate(result) if origins[i] == 'ccf'
                           and existing.get('year') == item.get('year')
                           and published_day(existing) == published_day(item)
                           and (not cycle_label(existing) or not cycle_label(item)
                                or cycle_label(existing) == cycle_label(item))]
                if len(matches) == 1:
                    existing = result[matches[0]]
                    for field in sources.TIME_FIELDS:
                        old_value = existing.get(field) or existing.get('deadline_dates', {}).get(field)
                        new_value = item.get(field) or item.get('deadline_dates', {}).get(field)
                        if not old_value and new_value:
                            existing[field] = item.get(field)
                            for bucket in ('deadline_dates', 'original_deadlines', 'utc_status'):
                                if field in item.get(bucket, {}):
                                    existing.setdefault(bucket, {})[field] = item[bucket][field]
                            zone = item.get('original_timezones', {}).get(field, item.get('original_timezone'))
                            existing.setdefault('original_timezones', {})[field] = zone
                        elif old_value and new_value:
                            # Ngay chi-ngay va ngay UTC theo AoE co the lech 1 ngay hop le;
                            # so sanh ngay goc phat hanh thay vi tao them vong gia.
                            old_day = str(existing.get('original_deadlines', {}).get(field, old_value))[:10]
                            new_day = str(item.get('original_deadlines', {}).get(field, new_value))[:10]
                            both_clock = (existing.get('utc_status', {}).get(field) == 'converted'
                                          and item.get('utc_status', {}).get(field) == 'converted')
                            if old_day != new_day or (both_clock and old_value != new_value):
                                report['cross_source_date_conflicts'].append({'year': item.get('year'),
                                    'field': field, 'ccf': old_value, 'wiki': new_value,
                                    'policy': 'retain_ccf_value'})
                    report['duplicate_rounds_removed'] += 1
                    continue
                if len(matches) > 1:
                    report['cross_source_date_conflicts'].append({'year': item.get('year'),
                        'published_day': published_day(item), 'policy': 'wiki_round_ambiguous_kept_separate'})
            # Giu nguyen cac track/vong phan biet du co chung han chot nop bai.
            timing = tuple((field, item.get(field), item.get('deadline_dates', {}).get(field))
                           for field in sources.TIME_FIELDS)
            identity = (item.get('year'), prep.key(str(item.get('comment') or '')),
                        item.get('link'), timing)
            if identity in seen:
                report['duplicate_rounds_removed'] += 1
                continue
            seen[identity] = len(result)
            result.append(item)
            origins.append(edition.get('_origin'))
    return result


def build_rows(records, ccf_records, wiki, report, curated_deadlines=None):
    """Tong hop danh sach ban ghi hoi nghi tu seed, CCF, curated repos va WikiCFP.

    Args:
        records (list[dict]): Danh sach ban ghi seed da kiem dinh.
        ccf_records (list[dict]): Danh sach hoi nghi doc tu kho CCFDDL.
        wiki (dict): Anh xa CORE ID -> danh sach su kien WikiCFP da xac minh.
        report (dict): Tu dien bao cao thong ke va xung dot.
        curated_deadlines (dict | None): Han chot theo acronym tu GitHub repos.

    Returns:
        list[dict]: Danh sach ban ghi hoi nghi dung thu tu truong FIELDS.
    """
    core = [r['core'] for r in records]
    matched = {}
    report['ccf_matches'] = []
    curated_deadlines = curated_deadlines or {}
    # Doi sanh tung hoi nghi CCFDDL voi bang xep hang CORE.
    for entry in ccf_records:
        hit, method, candidates = sources.match_record(entry, core)
        report['ccf_matches'].append({'title': entry['data']['title'],
            'core_id': hit['id'] if hit else None, 'method': method,
            'candidates': [r['id'] for r in candidates]})
        if hit:
            matched.setdefault(hit['id'], []).extend(copy.deepcopy(entry['data']['confs']))
    rows = []
    report['duplicate_rounds_removed'] = 0
    report['wiki_date_conflicts'] = []
    for record in records:
        key, venue = record['core']['id'], copy.deepcopy(record['venue'])
        venue['core_rank'] = sources.core_rank(record['core']['rank'])
        if not venue.get('subject_area'):
            venue['subject_area'] = sources.subjects_from_core(record['core']) or enricher.subjects_from_core(record['core'])
        if not venue.get('subject_area'):
            venue['subject_area'] = ['Computer Science']
        venue.setdefault('scope', None)
        events = wiki.get(key, [])
        # Xac minh lai danh tinh su kien khi doc tu checkpoint cu.
        events = [e for e in events if verified_event(record, e)]
        sorted_events = sorted(events, key=lambda e: e.get('year') or 0, reverse=True)
        venue['scope_keywords'] = unique_terms(venue['scope_keywords'] +
            [term for e in sorted_events for term in e.get('scope_keywords', [])])
        if not venue.get('scope'):
            for e in sorted_events:
                if e.get('scope'):
                    venue['scope'] = e['scope']
                    break

        # Uu tien 1: Han chot tu CCFDDL.
        ccf_rounds = [dict(e, _origin='ccf') for e in matched.get(key, [])]

        # Uu tien 2: Kho GitHub curated (AI-deadlines, Sec-deadlines, SE-deadlines).
        acr_key = normalize_acronym(venue.get('acronym') or record['core'].get('acronym') or '')
        curated_rounds = [dict(e, _origin='curated') for e in curated_deadlines.get(acr_key, [])]

        # Han chot san co trong seed / kham pha truoc do.
        seed_rounds = [dict(e, _origin='seed') for e in venue.get('submission_deadlines', [])]

        # Uu tien 3: Cac ky thu thap tu WikiCFP.
        wiki_rounds = [dict(e, _origin='wiki') for e in events]

        editions = ccf_rounds + curated_rounds + seed_rounds + wiki_rounds
        venue['submission_deadlines'] = merged_rounds(editions, report)
        # Chi cap nhat homepage_url theo ky moi nhat neu tat ca nguon thong nhat 1 URL.
        usable = [e for e in editions if prep.clean_url(e.get('link')) and isinstance(e.get('year'), int)]
        if usable:
            latest = max(e['year'] for e in usable)
            urls = {prep.clean_url(e['link']) for e in usable if e['year'] == latest}
            # Khong chon bua mot URL khi co nhieu ung vien xung dot.
            if len(urls) == 1:
                venue['homepage_url'] = next(iter(urls))
        report['wiki_date_conflicts'].extend({'core_id': key, 'event_id': e['id'], 'conflicts': e['date_conflicts']}
            for e in events if e.get('date_conflicts'))
        rows.append({field: venue[field] for field in FIELDS})
    return rows


def verified_event(record, event):
    """Kiem tra su kien WikiCFP co khop voi thong tin core hoac venue khong.

    Args:
        record (dict): Ban ghi seed chua cap 'core' va 'venue'.
        event (dict): Thong tin su kien WikiCFP (gom name va label).

    Returns:
        bool: True neu khop voi it nhat mot trong hai mo ta core/venue.
    """
    return any(sources.wiki_identity(candidate, event.get('name', ''), event.get('label', ''))
               for candidate in (record['core'], record['venue']))


def crawl_one(record, client):
    """Tim kiem va thu thap tat ca ky hoi nghi hop le tren WikiCFP cho 1 ban ghi.

    Args:
        record (dict): Ban ghi seed cua hoi nghi muc tieu.
        client (WikiClient): Client HTTP quan ly rate-limit, robots va cache.

    Returns:
        list[dict]: Danh sach su kien WikiCFP da xac minh danh tinh.
    """
    queries = list(dict.fromkeys([record['core']['name'], record['core']['acronym'],
                                 record['venue']['name'], record['venue']['acronym']]))
    accepted = {}
    for query in queries:
        pages, visited, seen_events = [sources.search_url(query)], set(), set()
        while pages:
            client.check()
            url = pages.pop(0)
            if url in visited:
                continue
            if len(visited) >= 300:
                raise SourceError('WikiCFP pagination exceeds safety limit; no partial publish')
            html = client.fetch(url)
            # Ngan trang bao tri/loi HTML bi hieu nham la ket qua tim kiem rong hop le.
            soup = BeautifulSoup(html, 'html.parser')
            valid_form = any('tool.search' in str(form.get('action', '')) and form.find('input', attrs={'name': 'q'})
                             for form in soup.find_all('form'))
            if (not soup.title or 'wikicfp' not in soup.title.get_text().casefold()
                    or not valid_form or not re.search(r'Matched\s+Call\s+For\s+Papers\s+for', soup.get_text(' ', strip=True), re.I)):
                raise SourceError('Unrecognized WikiCFP search HTML')
            candidates, pagination = sources.wiki_search(html, url)
            visited.add(url)
            for candidate in candidates:
                event_url = sources.event_url(candidate['url'])
                if not event_url or event_url in seen_events or not verified_event(record, candidate):
                    continue
                seen_events.add(event_url)
                event = sources.wiki_event(client.fetch(event_url), event_url)
                if verified_event(record, event):
                    accepted[event['id']] = event
            for target in pagination:
                canonical = sources.canonical_search(target, query)
                if canonical and canonical not in visited and canonical not in pages:
                    pages.append(canonical)
    return list(accepted.values())


def fetch_ccf(directory):
    """Tai snapshot kho ccfddl/ccf-deadlines kem kiem tra SHA-256 va giai nen YAML.

    Args:
        directory (Path): Thu muc luu snapshot.zip, commit.json va raw YAML.

    Returns:
        tuple[list[dict], dict]: Cap (danh sach ban ghi CCF, metadata commit).
    """
    directory.mkdir(parents=True, exist_ok=True)
    archive = directory / 'snapshot.zip'
    metadata = directory / 'commit.json'
    if not archive.exists() or not metadata.exists():
        commit = json.loads(github_get('https://api.github.com/repos/ccfddl/ccf-deadlines/commits/main'))
        sha = commit['sha']
        if not re.fullmatch(r'[0-9a-f]{40}', sha):
            raise SourceError('Unexpected CCF commit identity')
        body = github_get(f'https://codeload.github.com/ccfddl/ccf-deadlines/zip/{sha}')
        temporary = directory / 'snapshot.download'
        temporary.write_bytes(body)
        # Kiem tra tinh toan ven va gioi han dung luong giai nen toi da 96 MB.
        with zipfile.ZipFile(temporary) as zipped:
            if sum(item.file_size for item in zipped.infolist()) > 96 * 1024 * 1024 or zipped.testzip():
                raise SourceError('Invalid/oversize CCF archive')
        temporary.replace(archive)
        sources.write_json(metadata, {'sha': sha, 'archive_sha256': digest(archive),
            'downloaded_at': datetime.now(timezone.utc).isoformat(), 'url': commit['html_url']})
    info = load(metadata)
    if digest(archive) != info['archive_sha256']:
        raise SourceError('CCF checkpoint archive checksum mismatch')
    entries, _categories = sources.read_ccf(archive, directory / 'raw')
    return entries, info


def clean_select(rows, cutoff, report):
    """Chay pipeline lam sach, loc bo vong deadline qua han va kiem tra bat buoc.

    Args:
        rows (list[dict]): Danh sach ban ghi hoi nghi truoc khi lam sach.
        cutoff (date): Moc ngay cat bo cac han nop bai cu (chi giu day > cutoff).
        report (dict): Tu dien bao cao ghi nhan thay doi, loi va ban ghi bi loai.

    Returns:
        list[dict]: Danh sach ban ghi dat chuan cuoi cung san sang xuat ban.
    """
    # Chay bo lam sach giong notebook 14 truoc khi loc theo ngay han chot.
    with tempfile.TemporaryDirectory(prefix='ie104-conf-') as work:
        raw = Path(work) / 'conf_raw.json'
        sources.write_json(raw, rows)
        original, audit = prep.load_input(raw, 'conference')
        cleaned = prep.run_cleaning(original, audit)
    removed = 0
    for row in cleaned:
        old = row['submission_deadlines']
        row['submission_deadlines'] = [t for t in old if (day := deadline_day(t)) is not None and day > cutoff]
        removed += len(old) - len(row['submission_deadlines'])
    # Loc bat buoc scope_keywords va submission_deadlines sau khi cat deadline cu.
    from selection import filter_required
    retained, dropped = filter_required(cleaned, ['scope_keywords', 'submission_deadlines'])
    report.update(input_conferences=len(rows), retained_conferences=len(retained),
                  retained_rounds=sum(len(r['submission_deadlines']) for r in retained),
                  removed_past_or_unknown_rounds=removed, dropped_conferences=dropped,
                  changes=audit['changes'], issues=audit['issues'])
    assert_final(retained, cutoff)
    return retained


def assert_final(rows, cutoff):
    """Kiem dinh lan cuoi cau truc, thu tu truong va tinh hop le cua han chot.

    Args:
        rows (list[dict]): Danh sach ban ghi chuan bi xuat ban.
        cutoff (date): Moc ngay toi thieu cho moi vong nop bai dau ra.

    Returns:
        None: Nem ValueError neu phat hien bat ky vi pham nao.
    """
    prep.check_structure(rows, 'conference')
    if any(tuple(row) != FIELDS for row in rows):
        raise ValueError('Unexpected conference field order')
    for row in rows:
        if not row['scope_keywords'] or not row['submission_deadlines']:
            raise ValueError('Required keywords/deadlines missing')
        for timeline in row['submission_deadlines']:
            if (day := deadline_day(timeline)) is None or day <= cutoff:
                raise ValueError('Past/unknown submission deadline in output')
    json.dumps(rows, ensure_ascii=False, allow_nan=False)


def publish(rows, output, seed_records):
    """Kiem tra tinh nhat quan ID voi seed va ghi atomic ra file output.

    Args:
        rows (list[dict]): Danh sach ban ghi hoi nghi da kiem dinh.
        output (Path): Duong dan file JSON dich (data/conf.json).
        seed_records (list[dict]): Danh sach ban ghi goc trong seed.

    Returns:
        bool: True neu noi dung file thay doi va da ghi moi, False neu khong doi.
    """
    registry = {r['venue']['id']: r['venue'] for r in seed_records}
    # Bao ve tinh bat bien cua ID cong khai: ID cu phai khop ten/acronym trong seed.
    if output.exists():
        previous_rows = load(output)
        prep.check_structure(previous_rows, 'conference')
        previous_by_id = {row['id']: row for row in previous_rows}
        for previous in previous_rows:
            seeded = registry.get(previous['id'])
            if not seeded or (prep.key(previous['name']), prep.key(previous['acronym'])) != (prep.key(seeded['name']), prep.key(seeded['acronym'])):
                raise ValueError('Existing public ID differs from seed; reconcile before publishing')
        for row in rows:
            previous = previous_by_id.get(row['id'])
            if previous:
                row['scope_keywords'] = unique_terms(row['scope_keywords'] + previous['scope_keywords'])
    content = json.dumps(rows, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    if output.exists() and output.read_text(encoding='utf-8') == content:
        return False
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix('.json.tmp')
    temporary.write_text(content, encoding='utf-8')
    temporary.replace(output)
    return True


def write_github_output(status: str, completed_count: int | None = None, total_count: int | None = None, target_path: Path | str | None = None):
    """Ghi trang thai va tien do chay vao file GITHUB_OUTPUT neu co.

    Args:
        status (str): Trang thai chay ('complete', 'paused', ...).
        completed_count (int | None): So hoi nghi da xu ly xong.
        total_count (int | None): Tong so hoi nghi trong seed.
        target_path (Path | str | None): Duong dan ghi de bien moi truong GITHUB_OUTPUT.

    Returns:
        None: Bo qua loi OSError neu khong ghi duoc.
    """
    output_target = target_path or os.environ.get('GITHUB_OUTPUT')
    if output_target:
        try:
            with open(output_target, 'a', encoding='utf-8') as stream:
                stream.write(f"status={status}\n")
                if completed_count is not None:
                    stream.write(f"completed_count={completed_count}\n")
                if total_count is not None:
                    stream.write(f"total_count={total_count}\n")
        except OSError:
            pass


def find_smart_delta_ids(records, ccf_records, curated_deadlines, cutoff):
    """Xac dinh cac CORE ID da co han nop bai tuong lai tu CCF hoac curated repos.

    Giam tai crawl WikiCFP cho nhung hoi nghi da co du lieu han chot moi.

    Args:
        records (list[dict]): Danh sach ban ghi seed.
        ccf_records (list[dict]): Danh sach ban ghi CCFDDL.
        curated_deadlines (dict): Han chot theo acronym tu GitHub curated repos.
        cutoff (date): Moc ngay toi thieu de xem la con hieu luc.

    Returns:
        set[str]: Tap CORE ID co the bo qua WikiCFP trong dot Smart Delta.
    """
    active_ids = set()
    core_list = [r['core'] for r in records]
    for entry in ccf_records:
        hit, method, candidates = sources.match_record(entry, core_list)
        if hit:
            for conf in entry['data'].get('confs', []):
                for item in sources.rounds([conf]):
                    d = deadline_day(item)
                    if d is not None and d >= cutoff:
                        active_ids.add(hit['id'])
                        break

    curated_deadlines = curated_deadlines or {}
    for record in records:
        key = record['core']['id']
        if key in active_ids:
            continue
        venue = record.get('venue', {})
        acr_key = normalize_acronym(venue.get('acronym') or record['core'].get('acronym') or '')
        for item in curated_deadlines.get(acr_key, []):
            d = deadline_day(item)
            if d is None and 'timeline' in item:
                for r in sources.rounds([item]):
                    d = deadline_day(r)
                    if d is not None and d >= cutoff:
                        break
            if d is not None and d >= cutoff:
                active_ids.add(key)
                break
    return active_ids


def _run(seed_path, state_dir, output, cutoff, workers=4, max_minutes=45, request_client=None, ccf_fetch=fetch_ccf, smart_delta=True, github_output=None, enrich=None, enrich_limit=40, enrich_fetcher=None):
    """Dieu phoi toan bo quy trinh cap nhat hoi nghi co ho tro checkpoint/resume.

    Bao gom nap seed, tai curated GitHub, kiem tra fingerprint cache, tai CCF,
    crawl song song WikiCFP co Smart Delta, fallback khi dut mang, lam giau
    metadata, lam sach va xuat ban atomic.

    Args:
        seed_path (Path): Duong dan file seed.json.
        state_dir (Path): Thu muc luu checkpoint va bao cao report.json.
        output (Path): Duong dan file JSON dich (data/conf.json).
        cutoff (date): Moc ngay cat han chot.
        workers (int): So luong luong crawl WikiCFP song song.
        max_minutes (int): Ngan sach thoi gian toi da (phut) cho mot phien.
        request_client (WikiClient | None): Client gia lap/tuy chon khi test.
        ccf_fetch (callable): Ham tai du lieu CCFDDL.
        smart_delta (bool): Bat/tat bo qua WikiCFP voi hoi nghi da co han CCF/Curated.
        github_output (Path | None): Duong dan ghi output cho GitHub Actions.
        enrich (bool | None): Bat/tat buoc goi mang OpenAlex khi lam giau.
        enrich_limit (int): Gioi han luot goi OpenAlex API.
        enrich_fetcher (callable | None): Ham tai tuy chon cho enricher.

    Returns:
        dict: Bao cao ket qua trang thai 'complete' hoac 'paused'.
    """
    records = validate_seed(load(seed_path))

    # Nap du lieu GitHub curated (AI, Sec, SE) va dong bo hoi nghi moi vao seed.
    curated_deadlines = {}
    disc_stats = {'new_venues_discovered': 0, 'new_venues_added': [], 'existing_venues_matched': 0}
    if request_client is None:
        print("Fetching curated deadlines and novel conferences from GitHub repositories...", flush=True)
        curated_deadlines, curated_venues = load_all_curated_sources(cutoff.isoformat())
        records, disc_stats = integrate_curated_into_seed(records, curated_venues, cutoff.isoformat(), conf_path=output)
        if disc_stats['new_venues_discovered'] > 0:
            print(f"Discovered {disc_stats['new_venues_discovered']} new conferences for current refresh cycle.", flush=True)
            seed_data = load(seed_path)
            seed_data['records'] = records
            seed_path.write_text(json.dumps(seed_data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            print(f"Synchronized {len(records)} records into {seed_path}.", flush=True)

    # Tinh fingerprint tu seed va ma nguon de tu dong lam moi cache khi code/seed doi.
    fingerprint = hashlib.sha256((digest(seed_path) + ''.join(digest(HERE / name) for name in
        ('refresh.py', 'sources.py', 'wiki_extract.py', 'cleaning.py', 'selection.py', 'http_client.py', 'http_worker.py', 'robots.py', 'multi_sources.py', 'enricher.py'))).encode()).hexdigest()
    state_dir.mkdir(parents=True, exist_ok=True)
    owner = state_dir / 'owner.json'
    owner_value = {'schema': 'ie104-conference-update-cache-v1'}
    if owner.exists():
        if load(owner) != owner_value:
            raise ValueError('Unexpected cache owner')
    elif any(state_dir.iterdir()):
        raise ValueError('Refuse to use a nonempty directory without a conference cache owner')
    else:
        sources.write_json(owner, owner_value)
    state_file = state_dir / 'state.json'
    state = load(state_file) if state_file.exists() else {}
    if state.get('fingerprint') != fingerprint or state.get('run_status') == 'complete':
        # Chu ky truoc da hoan tat hoac ma/seed doi -> xoa cache cu tranh dung trang cu.
        for name in ('pages', 'ccf'):
            child = state_dir / name
            if child.exists():
                if child.is_symlink() or not child.resolve().is_relative_to(state_dir.resolve()):
                    raise ValueError('Unsafe cache cleanup path')
                shutil.rmtree(child)
        (state_dir / 'report.json').unlink(missing_ok=True)
        state = {'fingerprint': fingerprint, 'cycle_date': cutoff.isoformat(),
                 'run_status': 'running', 'wiki': {}, 'completed_ids': [], 'error': None}
    state.update(run_status='running', error=None, cutoff_date=cutoff.isoformat())
    sources.write_json(state_file, state)
    end = time.monotonic() + max_minutes * 60
    client = request_client or WikiClient(state_dir / 'pages', end)
    try:
        ccf_entries, ccf_info = ccf_fetch(state_dir / 'ccf')
        state['ccf_commit'] = ccf_info
        sources.write_json(state_file, state)
        completed = set(state.get('completed_ids', []))

        # Smart Delta: Bo qua crawl WikiCFP voi hoi nghi da co han moi tu CCF/Curated.
        if smart_delta:
            delta_ids = find_smart_delta_ids(records, ccf_entries, curated_deadlines, cutoff)
            newly_bypassed = 0
            for key in delta_ids:
                if key not in completed:
                    completed.add(key)
                    state['wiki'].setdefault(key, [])
                    newly_bypassed += 1
            if newly_bypassed > 0:
                state['completed_ids'] = sorted(completed)
                sources.write_json(state_file, state)
                print(f"[SMART DELTA] Bypassed WikiCFP for {newly_bypassed} conferences with active CCF/Curated deadlines (total {len(delta_ids)} active).", flush=True)

        jobs = iter([record for record in records if record['core']['id'] not in completed])
        print(f'WikiCFP resume {len(completed)}/{len(records)}; cycle={state["cycle_date"]}', flush=True)
        error = None
        try:
            with ThreadPoolExecutor(max_workers=workers) as executor:
                pending = {}

                def submit_one():
                    """Day them mot tac vu crawl_one vao ThreadPoolExecutor neu con job.

                    Returns:
                        None: Cap nhat map pending voi future -> CORE ID.
                    """
                    job = next(jobs, None)
                    if job:
                        pending[executor.submit(crawl_one, job, client)] = job['core']['id']

                for _ in range(workers):
                    submit_one()
                while pending:
                    done, _ = wait(pending, timeout=1, return_when=FIRST_COMPLETED)
                    for future in done:
                        key = pending.pop(future)
                        try:
                            events = future.result()
                            state['wiki'][key] = events
                            completed.add(key)
                            state['completed_ids'] = sorted(completed)
                            sources.write_json(state_file, state)
                            print(f'WikiCFP {len(completed)}/{len(records)} CORE:{key}: {len(events)} verified editions', flush=True)
                        except Exception as exc:
                            error = error or exc
                            client.stopped.set()
                    if error is None:
                        for _ in done:
                            submit_one()
        except CrawlPaused as exc:
            error = error or exc
        except Exception as exc:
            error = error or exc

        if error:
            # Neu cham gioi han thoi gian (CrawlPaused), luu checkpoint va thoat mem.
            if isinstance(error, CrawlPaused):
                state.update(run_status='paused', error=str(error))
                state['completed_ids'] = sorted(completed)
                sources.write_json(state_file, state)
                print(f"[PAUSED] Time slice budget reached ({max_minutes}m). Progress: {len(completed)}/{len(records)}. Checkpoint retained.", flush=True)
                write_github_output('paused', len(completed), len(records), github_output)
                return {
                    'status': 'paused',
                    'cutoff_date': cutoff.isoformat(),
                    'completed_count': len(completed),
                    'total_count': len(records)
                }

            # Neu dut mang hoac timeout WikiCFP, chuyen sang che do offline_fallback.
            is_network_outage = False
            err_str = str(error).lower()
            if any(term in err_str for term in ('network error', 'timeout', 'timed out', 'connection refused', 'wikicfp stopped', 'errno')):
                is_network_outage = True
                print(f"[RESILIENCE] WikiCFP network outage/timeout detected ({error}). Gracefully falling back to Curated & CCF sources.", flush=True)
            else:
                raise error
        else:
            is_network_outage = False

        if not is_network_outage:
            if len(completed) != len(records):
                raise SourceError('Incomplete WikiCFP input; refuse to publish')
            if len(records) >= 100 and not any(state['wiki'].values()):
                raise SourceError('No verified WikiCFP events for the entire catalogue; inspect parser/source before publishing')

        report = {
            'status': 'complete',
            'cutoff_date': cutoff.isoformat(),
            'comparison': 'deadline calendar date > cutoff',
            'calendar_policy': 'UTC for timestamps; published date for date-only values',
            'ranking_source': 'ICORE2026',
            'ccf_commit': ccf_info,
            'curated_sources_loaded': True,
            'discovered_conferences': disc_stats,
            'wiki_complete_for_input': not is_network_outage and len(completed) == len(records),
            'wiki_status': 'offline_fallback' if is_network_outage else 'online',
            'wiki_processed': len(completed),
            'wiki_requests_this_run': client.requests,
            'seed_sha256': digest(seed_path)
        }
        rows = build_rows(records, ccf_entries, state['wiki'], report, curated_deadlines)
        # Lam giau metadata (FoR + OpenAlex + scope) truoc khi chay pipeline lam sach.
        do_enrich = (request_client is None) if enrich is None else bool(enrich)
        core_by_id = {r['venue']['id']: r['core'] for r in records}
        priority_ids = {
            row['id'] for row in rows
            if any((day := deadline_day(t)) is not None and day > cutoff for t in row.get('submission_deadlines', []))
        }
        report['enrichment'] = enricher.enrich_conferences(
            rows,
            core_by_id=core_by_id,
            state_dir=state_dir,
            enrich_limit=enrich_limit,
            enable_network=do_enrich,
            fetcher=enrich_fetcher,
            priority_ids=priority_ids,
        )
        rows = clean_select(rows, cutoff, report)
        # Bao cao report.json phai ghi thanh cong truoc khi cham vao du lieu cong khai.
        sources.write_json(state_dir / 'report.json', report)
        report['changed'] = publish(rows, output, records)
        sources.write_json(state_dir / 'report.json', report)
        state.update(run_status='complete', error=None)
        sources.write_json(state_file, state)
        write_github_output('complete', len(completed), len(records), github_output)
        print(f"[COMPLETE] Conference refresh completed: {len(completed)}/{len(records)} records processed.", flush=True)
        print(json.dumps({k: report[k] for k in ('cutoff_date', 'input_conferences', 'retained_conferences', 'retained_rounds', 'changed', 'status')}, indent=2))
        return report
    except CrawlPaused as exc:
        state.update(run_status='paused', error=str(exc))
        sources.write_json(state_file, state)
        print(f"[PAUSED] Time slice budget reached ({max_minutes}m). Progress: {len(state.get('completed_ids', []))}/{len(records)}. Checkpoint retained.", flush=True)
        write_github_output('paused', len(state.get('completed_ids', [])), len(records), github_output)
        return {
            'status': 'paused',
            'cutoff_date': cutoff.isoformat(),
            'completed_count': len(state.get('completed_ids', [])),
            'total_count': len(records)
        }
    except Exception as exc:
        state.update(run_status='failed', error=str(exc))
        sources.write_json(state_file, state)
        raise


def run(seed_path, state_dir, output, cutoff, **kwargs):
    """Chay _run trong ngu canh khoa doc quyen run_lock(state_dir).

    Args:
        seed_path (Path): Duong dan file seed.json.
        state_dir (Path): Thu muc cache trang thai.
        output (Path): Duong dan file JSON dich.
        cutoff (date): Moc ngay cat han chot.
        **kwargs: Cac tham so bo sung chuyen tiep cho _run().

    Returns:
        dict: Bao cao ket qua tu _run().
    """
    with run_lock(state_dir):
        return _run(seed_path, state_dir, output, cutoff, **kwargs)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seed', type=Path, default=HERE / 'seed.json')
    parser.add_argument('--state-dir', type=Path, default=ROOT / '.cache/conference-update')
    parser.add_argument('--output', type=Path, default=ROOT / 'data/conf.json')
    parser.add_argument('--after', type=date.fromisoformat)
    parser.add_argument('--workers', type=int, default=4, choices=range(1, 5))
    parser.add_argument('--max-minutes', type=int, default=45, choices=range(1, 281))
    parser.add_argument('--smart-delta', action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument('--enrich', action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument('--enrich-limit', type=int, default=40)
    parser.add_argument('--github-output', type=Path, default=None)
    args = parser.parse_args()
    # Chan xuat ban ra bat ky file nao khac ngoai data/conf.json.
    if args.output.resolve() != (ROOT / 'data/conf.json').resolve():
        parser.error('Only data/conf.json may be published by this entry point')
    try:
        report = run(args.seed.resolve(), args.state_dir.resolve(), args.output.resolve(),
                     args.after or datetime.now(ZoneInfo('Asia/Ho_Chi_Minh')).date(),
                     workers=args.workers, max_minutes=args.max_minutes,
                     smart_delta=args.smart_delta, github_output=args.github_output,
                     enrich=args.enrich, enrich_limit=max(0, args.enrich_limit))
        if report and report.get('status') == 'paused':
            sys.exit(0)
        sys.exit(0)
    except Exception as error:
        print(f'Conference update failed; public data kept unless publication completed: {error}', flush=True)
        raise SystemExit(1)
