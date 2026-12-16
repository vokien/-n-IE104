"""
Bo dieu phoi chinh cho quy trinh cap nhat tap chi va Special Issues.

Thuc hien truy van theo lo (batch), ghi file nguyen tu (atomic replace)
va luu checkpoint de phuc hoi khi vuot ngan sach thoi gian.
"""

from __future__ import annotations

import argparse
import copy
import json
import logging
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DEFAULT_DATA = ROOT / 'data' / 'jour.json'

if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from normalizer import (
    normalize_all, normalize_journal, clean_text, unique_string_list
)
from sources import (
    OpenAlexSource, SpecialIssueSource, SCImagoSource,
    WIKICFP_SEARCH_URL, extract_response_text
)
from spider import JournalSpider, SpiderError

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)


def chunk_list(items: list, size: int):
    """Chia danh sach thanh cac doan nho co kich thuoc co dinh.

    Args:
        items (list): Danh sach phan tu can chia lo.
        size (int): So luong phan tu toi da trong moi lo.

    Returns:
        Iterator[list]: Trinh sinh tra ve tung lo con theo thu tu.
    """
    # Cat danh sach theo buoc nhay size tu dau den cuoi
    for i in range(0, len(items), size):
        yield items[i:i + size]


def atomic_write_json(target_path: Path, data: any):
    """Ghi JSON vao file tam cung thu muc roi thay the nguyen tu.

    Args:
        target_path (Path): Duong dan file JSON dich.
        data (any): Du lieu co the tuan tu hoa sang JSON.

    Returns:
        None: Ghi va thay the file dich an toan.
    """
    target_path = Path(target_path)
    # Bao dam thu muc cha ton tai truoc khi tao file tam
    target_path.parent.mkdir(parents=True, exist_ok=True)
    # Tao file tam cung thu muc de thao tac move la atomic tren cung FS
    temp_fd, temp_file = tempfile.mkstemp(dir=target_path.parent, prefix='jour_tmp_', suffix='.json')
    try:
        with os.fdopen(temp_fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write('\n')
        shutil.move(temp_file, target_path)
    finally:
        # Don dep file tam neu co loi xay ra truoc khi move hoan tat
        if os.path.exists(temp_file):
            try:
                os.remove(temp_file)
            except OSError:
                pass


def write_journal_gh_output(status: str, completed: int | None = None, total: int | None = None, target: Path | str | None = None):
    """Ghi trang thai va tien do chay ra file output cua GitHub Actions.

    Args:
        status (str): Trang thai chay ('paused' hoac 'complete').
        completed (int | None): So lo hoac ban ghi da xu ly.
        total (int | None): Tong so lo hoac ban ghi muc tieu.
        target (Path | str | None): Duong dan file output tuy chon.

    Returns:
        None: Bo qua em neu khong co bien moi truong GITHUB_OUTPUT.
    """
    # Uu tien duong dan chi dinh, neu khong thi doc tu GITHUB_OUTPUT
    output_target = target or os.environ.get('GITHUB_OUTPUT')
    if output_target:
        try:
            with open(output_target, 'a', encoding='utf-8') as stream:
                stream.write(f"status={status}\n")
                if completed is not None:
                    stream.write(f"completed_count={completed}\n")
                if total is not None:
                    stream.write(f"total_count={total}\n")
        except OSError:
            pass


def refresh_journals(
    input_file: Path = DEFAULT_DATA,
    output_file: Path = DEFAULT_DATA,
    state_dir: Path | None = None,
    batch_size: int = 50,
    limit: int | None = None,
    dry_run: bool = False,
    skip_openalex: bool = False,
    skip_special_issues: bool = False,
    skip_discovery: bool = False,
    skip_sjr: bool = False,
    discover_limit: int = 15,
    sjr_scope_limit: int = 30,
    spider: JournalSpider | None = None,
    max_minutes: int = 25,
    github_output: Path | str | None = None
) -> dict:
    """Thuc thi tron ven pipeline lam moi du lieu tap chi.

    Pipeline gom 6 pha: cap nhat chi so OpenAlex theo lo, loc tap chi
    ngung hoat dong, kham pha tap chi moi, bo sung SJR/Scope tu SCImago,
    thu thap Special Issues va chuan hoa du lieu dau ra.

    Args:
        input_file (Path): Duong dan file jour.json dau vao.
        output_file (Path): Duong dan file jour.json dau ra.
        state_dir (Path | None): Thu muc luu checkpoint va report.
        batch_size (int): So luong ISSN trong moi truy van OpenAlex.
        limit (int | None): Gioi han N ban ghi dau tien de thu nghiem.
        dry_run (bool): Neu True thi khong ghi de file output_file.
        skip_openalex (bool): Bo qua buoc cap nhat chi so tu OpenAlex.
        skip_special_issues (bool): Bo qua buoc thu thap Special Issues.
        skip_discovery (bool): Bo qua buoc tim kiem tap chi moi.
        skip_sjr (bool): Bo qua buoc doi chieu SCImago SJR va Scope.
        discover_limit (int): So tap chi moi toi da them trong mot lan.
        sjr_scope_limit (int): So trang chi tiet SJR crawl toi da.
        spider (JournalSpider | None): Spider tuy chon (hoac mock).
        max_minutes (int): Ngan sach thoi gian toi da (phut).
        github_output (Path | str | None): Duong dan file GITHUB_OUTPUT.

    Returns:
        dict: Bao cao tong hop trang thai ('success' hoac 'paused') va
            cac so lieu thong ke cua phien chay.

    Raises:
        FileNotFoundError: Khi tep input_file khong ton tai.
    """
    start_time = time.time()
    # Tinh moc deadline theo phut de ho tro pause/resume an toan
    deadline = start_time + max_minutes * 60
    input_file = Path(input_file)
    output_file = Path(output_file)

    if state_dir is None:
        state_dir = ROOT / '.cache' / 'journal_update'
    state_dir = Path(state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)

    checkpoint_file = state_dir / 'checkpoint.json'
    report_file = state_dir / 'report.json'

    if not input_file.exists():
        raise FileNotFoundError(f"Input journal file not found: {input_file}")

    # Nap checkpoint cu neu co de tiep tuc phien bi tam dung truoc do
    checkpoint = {}
    if checkpoint_file.exists():
        try:
            checkpoint = json.loads(checkpoint_file.read_text(encoding='utf-8'))
        except Exception as e:
            logger.warning(f"Could not load checkpoint: {e}")

    is_resumed = (checkpoint.get('run_status') == 'paused')

    logger.info(f"Loading journals from {input_file}...")
    raw_journals = json.loads(input_file.read_text(encoding='utf-8'))
    total_journals = len(raw_journals)
    logger.info(f"Loaded {total_journals} journal records.")

    # Cat theo limit neu dang chay che do kiem thu nhanh
    records_to_process = raw_journals[:limit] if limit else raw_journals

    if spider is None:
        spider = JournalSpider(delay=0.5, max_retries=3)

    metrics_updated = checkpoint.get('metrics_updated', 0) if is_resumed else 0
    special_issues_found = 0
    special_issues_matched = 0

    # 1. Cap nhat chi so khoa hoc qua OpenAlex theo che do batch
    all_openalex_metrics = checkpoint.get('all_openalex_metrics', {}) if is_resumed else {}
    start_batch_idx = checkpoint.get('openalex_batch_idx', 0) if is_resumed else 0

    if not skip_openalex:
        logger.info("Starting OpenAlex batch metric update...")
        # Lap chi muc map ISSN/eISSN -> danh sach tap chi can cap nhat
        issn_map = {}
        for r in records_to_process:
            for field in ('issn', 'eissn'):
                val = r.get(field)
                if val:
                    issn_map.setdefault(val, []).append(r)

        issn_list = list(issn_map.keys())
        chunks = list(chunk_list(issn_list, batch_size))
        logger.info(f"Querying OpenAlex for {len(issn_list)} ISSNs across {len(chunks)} batches (resuming from batch {start_batch_idx})...")

        for idx, chunk in enumerate(chunks, 1):
            # Bo qua cac batch da xong trong phien truoc khi resume
            if idx <= start_batch_idx:
                continue

            # Kiem tra ngan sach thoi gian; luu checkpoint neu het gio
            if time.time() >= deadline:
                logger.info(f"[PAUSED] Time slice budget reached ({max_minutes}m) at OpenAlex batch {idx-1}/{len(chunks)}.")
                cp_data = {
                    'run_status': 'paused',
                    'phase': 'openalex',
                    'openalex_batch_idx': idx - 1,
                    'total_batches': len(chunks),
                    'all_openalex_metrics': all_openalex_metrics,
                    'records_to_process': records_to_process,
                    'metrics_updated': metrics_updated
                }
                atomic_write_json(checkpoint_file, cp_data)
                write_journal_gh_output('paused', completed=idx - 1, total=len(chunks), target=github_output)
                return {
                    'status': 'paused',
                    'run_status': 'paused',
                    'phase': 'openalex',
                    'completed_batches': idx - 1,
                    'total_batches': len(chunks),
                    'metrics_updated': metrics_updated
                }

            batch_url = OpenAlexSource.build_batch_url(chunk)
            if not batch_url:
                continue
            try:
                resp = spider.fetch(batch_url, timeout=12)
                payload = resp.json() if hasattr(resp, 'json') else json.loads(getattr(resp, 'text', '{}'))
                parsed_metrics = OpenAlexSource.parse_response(payload)
                all_openalex_metrics.update(parsed_metrics)

                for matched_issn, info in parsed_metrics.items():
                    for target_rec in issn_map.get(matched_issn, []):
                        # Hop nhat chi so neu gia tri moi hop le
                        if info.get('citescore') and info['citescore'] > 0:
                            target_rec['citescore'] = info['citescore']
                            target_rec['citescore_year'] = 2026
                        if info.get('h_index') and info['h_index'] > 0:
                            target_rec['h_index'] = info['h_index']
                        # Chi dien homepage_url neu ban ghi dang thieu
                        if info.get('homepage_url') and not target_rec.get('homepage_url'):
                            target_rec['homepage_url'] = info['homepage_url']
                        kw_source = info.get('scope_keywords') or info.get('topics_keywords')
                        if kw_source:
                            existing_kw = target_rec.get('scope_keywords') or []
                            merged_kw = unique_string_list(
                                existing_kw + kw_source
                            )
                            # Gioi han tu khoa toi thieu 15 muc hoac giu do dai hien co
                            target_rec['scope_keywords'] = merged_kw[:max(15, len(existing_kw))]
                        sa_source = info.get('subject_area') or info.get('subject_areas')
                        if sa_source:
                            existing_sa = target_rec.get('subject_area') or []
                            # Thay the linh vuc mac dinh chung chung
                            if (
                                not existing_sa
                                or existing_sa == ['General Multidisciplinary']
                            ):
                                target_rec['subject_area'] = (
                                    sa_source[:4]
                                )
                            else:
                                target_rec['subject_area'] = unique_string_list(
                                    existing_sa + sa_source
                                )[:4]
                        # Chi dien scope OpenAlex khi chua co scope san
                        if info.get('scope') and not target_rec.get('scope'):
                            target_rec['scope'] = info['scope']
                        metrics_updated += 1
            except Exception as e:
                logger.warning(f"Batch {idx}/{len(chunks)} failed gracefully: {e}")

    # 2. Loc bo cac tap chi da ngung hoat dong hoac ngung xuat ban
    records_to_process, inactive_journals = OpenAlexSource.filter_inactive_journals(records_to_process, all_openalex_metrics)
    if inactive_journals:
        logger.info(f"Filtered out {len(inactive_journals)} inactive/discontinued journals.")

    # 3. Kham pha them tap chi binh duyet moi tu OpenAlex
    discovered_journals = []
    if not skip_discovery:
        logger.info("Discovering novel peer-reviewed journals via OpenAlex...")
        discovered_journals = OpenAlexSource.discover_new_journals(spider, records_to_process, max_to_add=discover_limit)
        if discovered_journals:
            records_to_process.extend(discovered_journals)
            logger.info(f"Appended {len(discovered_journals)} newly discovered journals.")

    # 3b. Bo sung chi so SJR va Scope tu SCImago (CSV + trang chi tiet)
    sjr_matched = 0
    sjr_scope_stats = {
        'cached_applied': 0,
        'newly_fetched': 0,
        'blocked': False,
        'errors': 0,
    }
    if not skip_sjr and time.time() < deadline:
        logger.info("Fetching SCImago SJR catalog and enriching journal scopes...")
        try:
            sjr_rows = SCImagoSource.fetch_sjr_catalog(spider)
            if sjr_rows:
                sjr_id_map = SCImagoSource.match_sjr_to_journals(
                    records_to_process, sjr_rows
                )
                sjr_matched = len(sjr_id_map)
                logger.info(
                    f"Matched {sjr_matched} journals with SCImago catalog "
                    f"({len(sjr_rows)} entries)."
                )
                if sjr_id_map:
                    sjr_cache_file = state_dir / 'sjr_scope_cache.json'
                    # Cap nhat Scope tu cache va crawl them theo limit
                    sjr_scope_stats = SCImagoSource.enrich_sjr_scopes_incremental(
                        spider,
                        records_to_process,
                        sjr_id_map,
                        sjr_cache_file,
                        limit=sjr_scope_limit,
                    )
                    logger.info(
                        "SCImago scope enrichment: "
                        f"cached={sjr_scope_stats['cached_applied']}, "
                        f"fetched={sjr_scope_stats['newly_fetched']}, "
                        f"blocked={sjr_scope_stats['blocked']}"
                    )
        except Exception as e:
            logger.warning(f"SCImago SJR enrichment skipped gracefully: {e}")

    # Kiem tra lai ngan sach thoi gian truoc pha thu thap Special Issues
    if not skip_special_issues and time.time() >= deadline:
        logger.info(f"[PAUSED] Time slice budget reached ({max_minutes}m) before Special Issues.")
        cp_data = {
            'run_status': 'paused',
            'phase': 'special_issues',
            'openalex_batch_idx': len(chunks) if 'chunks' in locals() else 0,
            'total_batches': len(chunks) if 'chunks' in locals() else 0,
            'all_openalex_metrics': all_openalex_metrics,
            'records_to_process': records_to_process,
            'metrics_updated': metrics_updated
        }
        atomic_write_json(checkpoint_file, cp_data)
        write_journal_gh_output('paused', completed=len(records_to_process), total=len(records_to_process), target=github_output)
        return {
            'status': 'paused',
            'run_status': 'paused',
            'phase': 'special_issues',
            'metrics_updated': metrics_updated
        }

    # 4. Thu thap va khop Special Issues (Lua chon B)
    if not skip_special_issues:
        logger.info("Crawling Special Issues Call-for-Papers...")
        current_year = time.strftime('%Y')
        search_url = WIKICFP_SEARCH_URL.format(year=current_year)
        try:
            resp = spider.fetch(search_url, timeout=15)
            html_text = extract_response_text(resp)
            issues = SpecialIssueSource.extract_from_html(html_text)
            special_issues_found = len(issues)
            logger.info(f"Extracted {special_issues_found} Special Issue CFP candidates.")

            matched = SpecialIssueSource.match_to_journals(records_to_process, issues)
            special_issues_matched = matched
            logger.info(f"Successfully matched {matched} Special Issues to journals.")
        except Exception as e:
            logger.warning(f"Special Issues extraction paused: {e}")

    # 5. Cong chuan hoa phong ve va xac thuc schema dau ra
    logger.info("Running defensive normalization and schema verification...")
    cleaned_journals, norm_report = normalize_all(records_to_process)

    # 6. Ghi de nguyen tu file dich (bo qua neu dang bat che do dry-run)
    if not dry_run:
        logger.info(f"Writing {len(cleaned_journals)} verified journals to {output_file}...")
        atomic_write_json(output_file, cleaned_journals)
    else:
        logger.info("Dry-run mode active; skipping file overwrite.")

    elapsed = round(time.time() - start_time, 2)
    final_report = {
        'status': 'success',
        'run_status': 'complete',
        'elapsed_seconds': elapsed,
        'total_input': total_journals,
        'processed': len(records_to_process),
        'metrics_updated': metrics_updated,
        'sjr_matched': sjr_matched,
        'sjr_scopes_applied': sjr_scope_stats['cached_applied'],
        'sjr_scopes_fetched': sjr_scope_stats['newly_fetched'],
        'sjr_blocked': sjr_scope_stats['blocked'],
        'special_issues_found': special_issues_found,
        'special_issues_matched': special_issues_matched,
        'discovered_count': len(discovered_journals),
        'inactive_dropped': len(inactive_journals),
        'rank_distribution': norm_report['rank_counts'],
        'journals_with_deadlines': norm_report['with_deadlines'],
        'dry_run': dry_run
    }

    # Luu trang thai hoan tat vao checkpoint, report, GitHub output
    atomic_write_json(checkpoint_file, {'run_status': 'complete', 'phase': 'complete', 'updated_at': time.time()})
    atomic_write_json(report_file, final_report)
    write_journal_gh_output('complete', completed=len(cleaned_journals), total=total_journals, target=github_output)
    logger.info(f"Refresh completed successfully in {elapsed}s.")
    return final_report


def main():
    """Diem vao CLI phan tich tham so va chay refresh_journals.

    Args:
        Khong co.

    Returns:
        None: In bao cao JSON ra stdout va thoat voi ma trang thai 0.
    """
    # Cau hinh bo phan tich tham so dong lenh cho tac vu cap nhat
    parser = argparse.ArgumentParser(description="Automated Journal Data and Special Issues Refresher")
    parser.add_argument('--input', type=Path, default=DEFAULT_DATA, help="Path to input jour.json")
    parser.add_argument('--output', type=Path, default=DEFAULT_DATA, help="Path to output jour.json")
    parser.add_argument('--state-dir', type=Path, default=None, help="Directory for checkpoint and report")
    parser.add_argument('--batch-size', type=int, default=50, help="Batch size for OpenAlex queries")
    parser.add_argument('--limit', type=int, default=None, help="Process only first N journals (testing)")
    parser.add_argument('--dry-run', action='store_true', help="Run without overwriting output file")
    parser.add_argument('--skip-openalex', action='store_true', help="Skip OpenAlex metrics update")
    parser.add_argument('--skip-special-issues', action='store_true', help="Skip Special Issues crawling")
    parser.add_argument('--skip-discovery', action='store_true', help="Skip novel journal discovery")
    parser.add_argument('--skip-sjr', action='store_true', help="Skip SCImago SJR catalog and scope crawl")
    parser.add_argument('--discover-limit', type=int, default=15, help="Maximum new journals to discover per run")
    parser.add_argument('--sjr-scope-limit', type=int, default=30, help="Maximum SJR detail pages to crawl per run")
    parser.add_argument('--max-minutes', type=int, default=25, help="Time slice budget in minutes")
    parser.add_argument('--github-output', type=Path, default=None, help="Path to GITHUB_OUTPUT file")

    args = parser.parse_args()
    # Thuc thi pipeline voi cac tham so da phan tich
    report = refresh_journals(
        input_file=args.input,
        output_file=args.output,
        state_dir=args.state_dir,
        batch_size=args.batch_size,
        limit=args.limit,
        dry_run=args.dry_run,
        skip_openalex=args.skip_openalex,
        skip_special_issues=args.skip_special_issues,
        skip_discovery=args.skip_discovery,
        skip_sjr=args.skip_sjr,
        discover_limit=args.discover_limit,
        sjr_scope_limit=args.sjr_scope_limit,
        max_minutes=args.max_minutes,
        github_output=args.github_output
    )
    print(json.dumps(report, indent=2))
    # Thoat sach voi ma 0 cho ca hai truong hop paused va complete
    if report.get('status') == 'paused' or report.get('run_status') == 'paused':
        sys.exit(0)
    sys.exit(0)


if __name__ == '__main__':
    main()
