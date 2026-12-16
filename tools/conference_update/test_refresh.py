"""Bo kiem thu tich hop cho pipeline refresh, WikiClient, robots va lich chay."""
import copy
from datetime import date, timedelta
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import yaml
import cleaning as prep
from http_client import WikiClient, SourceError, CrawlPaused, raw_request
from refresh import (ROOT, HERE, FIELDS, run, run_lock, load, validate_seed, clean_select,
                     build_rows, publish, deadline_day, merged_rounds, crawl_one)
from schedule import ANCHOR, is_due
import sources
from wiki_extract import extract


def record(number=1):
    """Tao mot ban ghi seed gia lap (core + venue) phuc vu kiem thu.

    Args:
        number (int): Chi so thu tu hoi nghi (1, 2 hoac 3).

    Returns:
        dict: Ban ghi seed co day du truong chuan cua CORE va venue.
    """
    word = ('Alpha', 'Beta', 'Gamma')[number - 1]
    name = 'Example Computing Symposium ' + word
    acronym = 'ECS' + word
    venue = dict(zip(FIELDS, [f'CONF-{number:03d}', name, acronym, None, None,
                  None, 'A', [], ['Machine learning'], None, [], 'https://example.org/conf']))
    return {'core': {'id': str(number), 'name': name, 'acronym': acronym,
                    'source': 'ICORE2026', 'rank': 'B', 'dblp_url': 'https://dblp.org/db/conf/ecs' + word},
            'venue': venue}


def ccf(record):
    """Tao mot ban ghi CCFDDL gia lap tuong ung voi ban ghi seed dau vao.

    Args:
        record (dict): Ban ghi seed chua metadata CORE cua hoi nghi.

    Returns:
        dict: Doi tuong ban ghi dinh dang CCFDDL voi han chot nam 2027 (AoE).
    """
    core = record['core']
    return {'source_file': 'conference/AI/ecs.yml', 'source_index': 0, 'data': {
        'title': core['acronym'], 'description': core['name'],
        'dblp': core['dblp_url'], 'rank': {'core': 'A*'}, 'confs': [
            {'year': 2027, 'id': core['acronym'] + '27', 'link': 'https://example.org/conf',
             'timezone': 'AoE', 'timeline': [{'deadline': '2027-01-01 23:59:59', 'comment': 'First round'}]}]}}


class FakeWiki:
    """Client WikiCFP gia lap phuc vu test luong crawl, pause va loi mang."""

    def __init__(self, fail_text=None, failure=SourceError):
        """Khoi tao FakeWiki voi tuy chon gay loi theo chuoi URL.

        Args:
            fail_text (str | None): Chuoi con trong URL se kich hoat loi.
            failure (type[Exception]): Lop ngoai le duoc nem khi gap fail_text.
        """
        self.stopped = threading.Event()
        self.requests = 0
        self.urls = []
        self.fail_text, self.failure = fail_text, failure

    def check(self):
        """Kiem tra co hieu dung va nem SourceError neu da bi danh dau stopped.

        Returns:
            None: Khong tra ve gia tri.
        """
        if self.stopped.is_set():
            raise SourceError('stopped')

    def fetch(self, url):
        """Gia lap tai trang WikiCFP va tra ve HTML tim kiem hop le.

        Args:
            url (str): URL dang duoc crawler yeu cau.

        Returns:
            str: Chuoi HTML gia lap trang ket qua tim kiem WikiCFP.
        """
        self.check()
        self.requests += 1
        self.urls.append(url)
        if self.fail_text and self.fail_text in url:
            raise self.failure('simulated source failure')
        return ('<html><title>WikiCFP : Call for Papers</title>'
                '<form action="/cfp/servlet/tool.search"><input name="q"></form>'
                '<p>Matched Call For Papers for query</p></html>')


class ConferenceUpdateTests(unittest.TestCase):
    """Tap kiem thu toan dien cho pipeline cap nhat hoi nghi IE104."""

    def test_schedule_every_three_days_across_months_years_and_leap_day(self):
        """Kiem tra chu ky 3 ngay cua is_due xuyen qua thang, nam va nam nhuan.

        Returns:
            None: Xac minh khoang cach giua hai ngay due lien tiep luon la 3 ngay.
        """
        due = [ANCHOR + timedelta(days=n) for n in range(1700) if is_due(ANCHOR + timedelta(days=n))]
        self.assertTrue(all((b - a).days == 3 for a, b in zip(due, due[1:])))
        self.assertFalse(is_due(ANCHOR - timedelta(days=1)))
        self.assertTrue(is_due(date(2026, 11, 9)))
        self.assertFalse(is_due(date(2026, 11, 10)))

    def test_real_seed_covers_all_core_and_preserves_every_public_id(self):
        """Kiem tra seed.json that bao phu du CORE va bao toan ID trong conf.json.

        Returns:
            None: Xac minh tung ban ghi trong data/conf.json khop ten/acronym seed.
        """
        records = validate_seed(load(HERE / 'seed.json'))
        self.assertGreaterEqual(len(records), 992)
        registry = {r['venue']['id']: r['venue'] for r in records}
        for row in load(ROOT / 'data/conf.json'):
            self.assertIn(row['id'], registry)
            self.assertEqual(row['name'].strip(), registry[row['id']]['name'].strip())
            self.assertEqual(row['acronym'].strip(), registry[row['id']]['acronym'].strip())
            self.assertEqual(set(row), set(FIELDS))

    def test_ccf_identity_same_acronym_wrong_dblp_not_joined(self):
        """Kiem tra khong tu ghep CCF voi CORE khi trung acronym nhung khac DBLP.

        Returns:
            None: Xac minh match_record tra ve None.
        """
        r = record()
        item = ccf(r)
        wrong = dict(r['core'], name='Different Security Symposium', dblp_url='https://dblp.org/db/conf/wrong')
        self.assertIsNone(sources.match_record(item, [wrong])[0])

    def test_core_rank_has_priority_over_ccf_rank(self):
        """Kiem tra xep hang core_rank lay tu CORE thay vi rank cua CCF.

        Returns:
            None: Xac minh core_rank la 'B' va khong co scopus_rank.
        """
        r = record()
        rows = build_rows([r], [ccf(r)], {}, {})
        self.assertEqual(rows[0]['core_rank'], 'B')
        self.assertNotIn('scopus_rank', rows[0])

    def test_yaml_preserves_date_strings_and_rejects_duplicate_keys(self):
        """Kiem tra SourceLoader giu ngay dang chuoi va chan khoa YAML trung.

        Returns:
            None: Xac minh deadline khong bi ep kieu date va nem ValueError khi trung.
        """
        self.assertEqual(yaml.load('deadline: 2027-01-01\n', Loader=sources.SourceLoader)['deadline'], '2027-01-01')
        with self.assertRaises(ValueError):
            yaml.load('deadline: a\ndeadline: b\n', Loader=sources.SourceLoader)

    def test_aoe_pt_dst_and_no_timezone_guess(self):
        """Kiem tra quy doi UTC cho AoE, PT (co DST), date_only va thieu mui gio.

        Returns:
            None: Xac minh gio UTC chinh xac va khong suy doan gio khi thieu zone.
        """
        self.assertEqual(sources.utc_deadline('2027-01-01 23:59:59', 'AoE')[0], '2027-01-02T11:59:59Z')
        self.assertEqual(sources.utc_deadline('2027-07-01 23:59:59', 'PT')[0], '2027-07-02T06:59:59Z')
        self.assertEqual(sources.utc_deadline('2027-01-01 23:59:59', None)[2], 'missing_timezone')
        self.assertEqual(sources.utc_deadline('2027-01-01', None), (None, '2027-01-01', 'date_only'))
        self.assertEqual(sources.utc_deadline('2026-11-01 01:30:00', 'PT')[2], 'ambiguous_local_time')

    def test_wiki_multiple_cycles_all_milestones_and_literal_topics(self):
        """Kiem tra tach nhieu vong nop bai va trich xuat danh sach chu de WikiCFP.

        Returns:
            None: Xac minh 2 vong rieng biet, du cac moc phu va scope_keywords.
        """
        html = '''<div class="cfp">Topics of interest:<br>Machine learning<br>Robotics<br>
        Important dates<br>First round<br>Abstract deadline: January 1, 2027<br>
        Paper submission deadline: January 3, 2027<br>Notification: February 2, 2027<br>
        Second round<br>Submission deadline: May 3, 2027<br>Camera-ready: June 2, 2027</div>'''
        found = extract(html, {'deadline': '2027-05-03'})
        self.assertEqual(len(found['timeline']), 2)
        self.assertEqual(found['timeline'][0]['abstract_deadline'], '2027-01-01')
        self.assertEqual(found['timeline'][1]['camera_ready_deadline'], '2027-06-02')
        self.assertEqual(found['scope_keywords'], ['Machine learning', 'Robotics'])
        self.assertIsNone(found['scope'])

    def test_wiki_extract_scope_strips_noise_and_truncates_cleanly(self):
        """Kiem tra trich xuat scope loai bo URL, email, ngay thang va ban to chuc.

        Returns:
            None: Xac minh doan scope sach va nam trong khoang [50, 480] ky tu.
        """
        html = '''<div class="cfp">
        ========================================<br>
        Call for Papers: Example Conf 2027<br>
        https://example.org/conf2027<br>
        contact@example.org<br>
        ## Aims and Scope<br>
        The International Symposium on Distributed Systems explores scalable fault-tolerant architectures,
        consensus algorithms, and cloud-native storage systems across modern data centers.<br><br>
        Submissions are due January 15, 2027 and should follow double-blind formatting rules
        for peer review by the international program committee.<br><br>
        Important dates<br>
        Submission deadline: January 15, 2027<br>
        Topics of interest:<br>
        Distributed systems<br>
        Program Committee<br>
        Alice Smith (MIT), Bob Lee (Stanford)<br>
        Copyright 2027 Example Society. All rights reserved.
        </div>'''
        found = extract(html, {'deadline': '2027-01-15'})
        scope = found['scope']
        self.assertIsNotNone(scope)
        self.assertIn('scalable fault-tolerant architectures', scope)
        self.assertNotIn('https://', scope)
        self.assertNotIn('contact@example.org', scope)
        self.assertNotIn('January 15, 2027', scope)
        self.assertNotIn('Alice Smith', scope)
        self.assertNotIn('Copyright', scope)
        self.assertLessEqual(len(scope), 480)
        self.assertGreaterEqual(len(scope), 50)

    def test_wiki_extract_scope_handles_missing_cfp_and_truncation(self):
        """Kiem tra extract_scope khi dau vao None va khi van ban vuot qua 480 ky tu.

        Returns:
            None: Xac minh tra ve None voi None va cat ngan <= 480 ky tu.
        """
        from wiki_extract import extract_scope
        self.assertIsNone(extract_scope(None))
        long_para = ' '.join(['Distributed systems research'] * 30) + '.'
        soup = sources.BeautifulSoup(f'<div class="cfp"><p>{long_para}</p></div>', 'html.parser')
        scope = extract_scope(soup.select_one('div.cfp'))
        self.assertIsNotNone(scope)
        self.assertLessEqual(len(scope), 480)

    def test_wiki_does_not_infer_midnight_from_rdf_or_unlabelled_dates(self):
        """Kiem tra khong suy dien 00:00:00 tu the RDF hoac ngay khong gan nhan gio.

        Returns:
            None: Xac minh deadline timestamp la None va chi giu deadline_dates.
        """
        found = extract('<span content="2027-01-01T00:00:00">January 1, 2027</span>', {'deadline': '2027-01-01'})
        timeline = sources.rounds([{'timeline': found['timeline']}])[0]
        self.assertIsNone(timeline['deadline'])
        self.assertEqual(timeline['deadline_dates']['deadline'], '2027-01-01')

    def test_wiki_identity_rejects_special_issue_and_wrong_full_title(self):
        """Kiem tra wiki_identity loai bo special issue va hoi nghi khac ten.

        Returns:
            None: Xac minh ca hai truong hop deu tra ve False.
        """
        r = record()['core']
        self.assertFalse(sources.wiki_identity(r, 'Special issue ' + r['name'], r['acronym'] + ' 2027'))
        self.assertFalse(sources.wiki_identity(r, 'Other Computing Conference', r['acronym'] + ' 2027'))

    def test_canonical_links_cannot_switch_query_or_domain(self):
        """Kiem tra chuan hoa link tim kiem va event WikiCFP chong doi domain/tham so.

        Returns:
            None: Xac minh URL sai domain/query bi tu choi va event_url bo param thua.
        """
        self.assertIn('year=f', sources.search_url('AI'))
        self.assertIsNone(sources.canonical_search('http://www.wikicfp.com/cfp/servlet/tool.search?q=AI&year=a&page=2', 'AI'))
        self.assertIsNone(sources.canonical_search('https://evil.example/tool.search?q=AI&page=2', 'AI'))
        self.assertIsNone(sources.canonical_search('http://www.wikicfp.com/cfp/servlet/tool.search?q=OTHER&page=2', 'AI'))
        self.assertEqual(sources.event_url('http://www.wikicfp.com/cfp/servlet/event.showcfp?eventid=12&copyownerid=3'),
                         'http://www.wikicfp.com/cfp/servlet/event.showcfp?eventid=12')

    def test_merge_keeps_more_wiki_rounds_same_year_and_complements_ccf(self):
        """Kiem tra merged_rounds bo sung moc thieu tu WikiCFP va giu vong khac ngay.

        Returns:
            None: Xac minh gop vong trung ngay, giu vong thu 2 va bo sung abstract_deadline.
        """
        base = ccf(record())['data']['confs'][0]
        base['_origin'] = 'ccf'
        wiki = {'year': 2027, 'id': 'wikicfp-12', '_origin': 'wiki', 'timeline': [
            {'deadline': '2027-01-01', 'abstract_deadline': '2026-12-25'},
            {'deadline': '2027-05-01'}]}
        report = {'duplicate_rounds_removed': 0}
        rows = merged_rounds([base, wiki], report)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['deadline'], '2027-01-02T11:59:59Z')
        self.assertEqual(rows[0]['deadline_dates']['abstract_deadline'], '2026-12-25')
        self.assertEqual(report['duplicate_rounds_removed'], 1)

    def test_distinct_cycle_with_same_date_is_not_collapsed(self):
        """Kiem tra khong gop nham 2 chu ky khac nhau du trung ngay deadline.

        Returns:
            None: Xac minh ca First round va Second round deu duoc giu lai.
        """
        base = dict(ccf(record())['data']['confs'][0], _origin='ccf')
        wiki = {'year': 2027, '_origin': 'wiki', 'timeline': [
            {'deadline': '2027-01-01', 'comment': 'WikiCFP CFP text: Second round'}]}
        report = {'duplicate_rounds_removed': 0}
        self.assertEqual(len(merged_rounds([base, wiki], report)), 2)

    def test_conflicting_explicit_clocks_are_reported_and_ccf_retained(self):
        """Kiem tra giu moc CCF va ghi bao cao khi WikiCFP lech gio tuong minh.

        Returns:
            None: Xac minh chi con 1 vong, giu gio CCF va ghi nhan 1 xung dot.
        """
        base = dict(ccf(record())['data']['confs'][0], _origin='ccf')
        wiki = {'year': 2027, '_origin': 'wiki', 'timezone': 'AoE', 'timeline': [
            {'deadline': '2027-01-01 22:59:59'}]}
        report = {'duplicate_rounds_removed': 0}
        result = merged_rounds([base, wiki], report)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['deadline'], '2027-01-02T11:59:59Z')
        self.assertEqual(len(report['cross_source_date_conflicts']), 1)

    def test_cleaning_dedupes_keywords_and_subjects_before_filtering(self):
        """Kiem tra clean_select khu trung lap tu khoa/nganh va don khoang trang.

        Returns:
            None: Xac minh loai trung lap hoa-thuong va NBSP trong publisher.
        """
        r = record()['venue']
        r.update(scope_keywords=['Machine learning', ' machine LEARNING ', 'Robotics'],
                 subject_area=['AI', ' AI '], publisher='Example\u00a0Press',
                 submission_deadlines=sources.rounds(ccf(record())['data']['confs']))
        cleaned = clean_select([r], date(2026, 11, 6), {})[0]
        self.assertEqual(cleaned['scope_keywords'], ['Machine learning', 'Robotics'])
        self.assertEqual(cleaned['subject_area'], ['AI'])
        self.assertEqual(cleaned['publisher'], 'Example Press')

    def test_filter_is_strictly_after_today_and_keeps_utc_calendar_policy(self):
        """Kiem tra loc ngay han chot lon hon han moc cutoff theo lich UTC.

        Returns:
            None: Xac minh moc AoE quy doi sang Nov 6 bi loai, con Nov 7 duoc giu.
        """
        r = record()['venue']
        editions = [{'year': 2026, 'timezone': 'AoE', 'timeline': [
            {'deadline': '2026-11-05 23:59:59'},  # Ngay UTC la 6/11: bi loai.
            {'deadline': '2026-11-06 23:59:59'},  # Ngay UTC la 7/11: duoc giu.
            {'deadline': '2026-11-06'}, {'deadline': '2026-11-07'},
            {'abstract_deadline': '2027-01-01'}]}]
        r['submission_deadlines'] = sources.rounds(editions)
        out = clean_select([r], date(2026, 11, 6), {})
        self.assertEqual(len(out[0]['submission_deadlines']), 2)
        self.assertTrue(all(deadline_day(t) == date(2026, 11, 7) for t in out[0]['submission_deadlines']))

    def test_missing_keywords_or_no_valid_submission_are_dropped(self):
        """Kiem tra loai bo ban ghi thieu scope_keywords hoac submission_deadlines.

        Returns:
            None: Xac minh chi CONF-001 dat chuan va 2 ban ghi bi ghi vao dropped.
        """
        rows = [record(i)['venue'] for i in (1, 2, 3)]
        for r in rows:
            r['submission_deadlines'] = sources.rounds(ccf(record())['data']['confs'])
        rows[1]['scope_keywords'] = []
        rows[2]['submission_deadlines'] = []
        report = {}
        result = clean_select(rows, date(2026, 11, 6), report)
        self.assertEqual([r['id'] for r in result], ['CONF-001'])
        self.assertEqual(len(report['dropped_conferences']), 2)

    def test_empty_result_refuses_to_replace_output(self):
        """Kiem tra clean_select nem ValueError khi khong con ban ghi nao hop le.

        Returns:
            None: Ngan chan ghi de file dau ra rong.
        """
        with self.assertRaisesRegex(ValueError, 'No venue remains'):
            clean_select([record()['venue']], date(2026, 11, 6), {})

    def test_publish_preserves_registry_and_does_not_change_journal_or_version_files(self):
        """Kiem tra publish ghi atomic, chong doi ID cong khai va khong sua file khac.

        Returns:
            None: Xac minh True khi thay doi, False khi trung va ValueError khi sai ten.
        """
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            journal = directory / 'jour.json'
            journal.write_text('unchanged', encoding='utf-8')
            r = record()
            output = directory / 'conf.json'
            self.assertTrue(publish([r['venue']], output, [r]))
            self.assertFalse(publish([r['venue']], output, [r]))
            self.assertEqual(sorted(p.name for p in directory.iterdir()), ['conf.json', 'jour.json'])
            self.assertEqual(journal.read_text(), 'unchanged')
            altered = copy.deepcopy(r)
            altered['venue']['name'] = 'Different Conference'
            with self.assertRaisesRegex(ValueError, 'Existing public ID'):
                publish([altered['venue']], output, [altered])

    def test_network_failure_checkpoint_resume_and_repeat_are_safe(self):
        """Kiem tra co che checkpoint/resume khi gap loi giua chung va chay lai idempotent.

        Returns:
            None: Xac minh du lieu cong khai giu nguyen khi loi, chi crawl phan thieu khi resume.
        """
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            records = [record(i) for i in (1, 2, 3)]
            seed = folder / 'seed.json'
            sources.write_json(seed, {'schema_version': 1, 'ranking_source': 'ICORE2026', 'records': records})
            output = folder / 'conf.json'
            sources.write_json(output, [r['venue'] for r in records])
            before = output.read_bytes()
            fetch = lambda _: ([ccf(r) for r in records], {'sha': 'test'})
            with self.assertRaises(SourceError):
                run(seed, folder / 'state', output, date(2026, 11, 6), workers=1,
                    request_client=FakeWiki('Gamma'), ccf_fetch=fetch, smart_delta=False)
            self.assertEqual(output.read_bytes(), before)
            checkpoint = load(folder / 'state/state.json')
            self.assertEqual(checkpoint['completed_ids'], ['1', '2'])
            resumed = FakeWiki()
            report = run(seed, folder / 'state', output, date(2026, 11, 9), workers=1,
                         request_client=resumed, ccf_fetch=fetch, smart_delta=False)
            self.assertEqual(report['retained_conferences'], 3)
            self.assertTrue(report['changed'])
            self.assertTrue(all('Gamma' in url for url in resumed.urls))
            self.assertEqual(load(folder / 'state/state.json')['run_status'], 'complete')
            again = run(seed, folder / 'state', output, date(2026, 11, 9), workers=1,
                        request_client=FakeWiki(), ccf_fetch=fetch, smart_delta=False)
            self.assertFalse(again['changed'])

    def test_lock_refuses_second_coordinator(self):
        """Kiem tra run_lock ngan tien trinh thu hai chay song song va xoa lock khi thoat.

        Returns:
            None: Xac minh nem RuntimeError va xoa file .lock sau khi xong.
        """
        with tempfile.TemporaryDirectory() as tmp:
            with run_lock(Path(tmp) / 'state'):
                with self.assertRaisesRegex(RuntimeError, 'Another refresh'):
                    with run_lock(Path(tmp) / 'state'):
                        self.fail('Must not enter')
            self.assertFalse((Path(tmp) / 'state.lock').exists())

    def test_raw_http_timeout_kills_worker_instead_of_hanging(self):
        """Kiem tra raw_request nem SourceError khi tien trinh con vuot timeout.

        Returns:
            None: Xac minh tham so timeout duoc truyen xuong subprocess.run.
        """
        with patch('http_client.subprocess.run', side_effect=subprocess.TimeoutExpired('worker', 1)) as call:
            with self.assertRaises(SourceError):
                raw_request('http://www.wikicfp.com', timeout=1)
            self.assertEqual(call.call_args.kwargs['timeout'], 1)

    def test_crawl_follows_pagination_and_detail_and_rejects_wrong_identity(self):
        """Kiem tra crawl_one theo phan trang, vao trang chi tiet va lay dung su kien.

        Returns:
            None: Xac minh da truy cap page=2 va trich xuat dung keyword/deadline.
        """
        r = record()
        first = sources.search_url(r['core']['name'])
        page2 = first.replace('page=1', 'page=2')
        event_url = sources.event_url('http://www.wikicfp.com/cfp/servlet/event.showcfp?eventid=55')
        detail = ('<h2>' + r['core']['acronym'] + ' 2027: ' + r['core']['name'] + '</h2>'
                  '<div class="cfp">Topics of interest:<br>Robotics<br>Important dates<br>'
                  'Submission deadline: January 20, 2027</div>')
        default = FakeWiki().fetch(first)
        page = ('<html><title>WikiCFP</title><form action="/cfp/servlet/tool.search"><input name="q"></form>'
                '<p>Matched Call For Papers for query</p><table><tr><td rowspan="2"><a href="' + event_url + '">'
                + r['core']['acronym'] + ' 2027</a></td><td>' + r['core']['name'] + '</td></tr></table>'
                '<a href="' + page2 + '">Next</a></html>')
        client = FakeWiki()

        def fetch(url):
            """Ham tra ve HTML gia lap tuong ung cho trang 1, trang chi tiet hoac mac dinh.

            Args:
                url (str): URL duoc crawl_one yeu cau.

            Returns:
                str: Noi dung HTML tuong ung voi URL.
            """
            client.urls.append(url)
            return page if url == first else detail if url == event_url else default

        client.fetch = fetch
        result = crawl_one(r, client)
        self.assertIn(page2, client.urls)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['scope_keywords'], ['Robotics'])
        self.assertEqual(result[0]['timeline'][0]['deadline'], '2027-01-20')

    def test_shared_title_error_page_is_not_a_successful_empty_search(self):
        """Kiem tra trang bao tri co title WikiCFP van bi tu choi la HTML khong hop le.

        Returns:
            None: Xac minh nem SourceError thay vi tra ve danh sach rong.
        """
        client = FakeWiki()
        client.fetch = lambda _: '<html><title>WikiCFP</title><p>Maintenance</p></html>'
        with self.assertRaisesRegex(SourceError, 'Unrecognized'):
            crawl_one(record(), client)

    def test_run_budget_pause_preserves_output_and_does_not_complete_record(self):
        """Kiem tra tam dung khi cham han thoi gian giu nguyen output va ghi paused.

        Returns:
            None: Xac minh status='paused', conf.json khong doi va ghi github_output.
        """
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            r = record()
            seed = folder / 'seed.json'
            sources.write_json(seed, {'schema_version': 1, 'ranking_source': 'ICORE2026', 'records': [r]})
            output = folder / 'conf.json'
            sources.write_json(output, [r['venue']])
            before = output.read_bytes()
            gh_out = folder / 'gh_out.txt'
            report = run(seed, folder / 'state', output, date(2026, 11, 6), workers=1,
                         request_client=FakeWiki('Alpha', CrawlPaused),
                         ccf_fetch=lambda _: ([ccf(r)], {'sha': 'test'}),
                         smart_delta=False, github_output=gh_out)
            self.assertEqual(report['status'], 'paused')
            self.assertEqual(output.read_bytes(), before)
            state = load(folder / 'state/state.json')
            self.assertEqual(state['run_status'], 'paused')
            self.assertEqual(state['completed_ids'], [])
            self.assertIn('status=paused', gh_out.read_text())

    def test_smart_delta_bypasses_records_with_active_ccf_or_curated_deadlines(self):
        """Kiem tra Smart Delta bo qua WikiCFP cho hoi nghi da co han CCF con hieu luc.

        Returns:
            None: Xac minh r1 vao completed_ids va WikiClient chi truy van r2 (Beta).
        """
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            r1 = record(1)  # Se co han chot con hieu luc tu CCF.
            r2 = record(2)  # Khong co han chot tu CCF.
            records = [r1, r2]
            seed = folder / 'seed.json'
            sources.write_json(seed, {'schema_version': 1, 'ranking_source': 'ICORE2026', 'records': records})
            output = folder / 'conf.json'
            sources.write_json(output, [r['venue'] for r in records])

            # CCF chi cung cap han chot con hieu luc cho r1.
            fetch = lambda _: ([ccf(r1)], {'sha': 'test'})
            wiki_client = FakeWiki()

            report = run(seed, folder / 'state', output, date(2026, 11, 6), workers=1,
                         request_client=wiki_client, ccf_fetch=fetch, smart_delta=True)

            self.assertEqual(report['status'], 'complete')
            state = load(folder / 'state/state.json')
            self.assertEqual(state['run_status'], 'complete')
            # r1 phai nam trong completed_ids nho Smart Delta.
            self.assertIn('1', state['completed_ids'])
            # WikiCFP chi duoc goi cho r2 (Beta), khong bao gio goi r1 (Alpha).
            self.assertTrue(all('Alpha' not in url for url in wiki_client.urls))

    def test_complete_writes_github_output(self):
        """Kiem tra ghi status=complete vao file github_output khi pipeline xong.

        Returns:
            None: Xac minh bao cao complete va noi dung file gh_out.
        """
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            r = record(1)
            seed = folder / 'seed.json'
            sources.write_json(seed, {'schema_version': 1, 'ranking_source': 'ICORE2026', 'records': [r]})
            output = folder / 'conf.json'
            sources.write_json(output, [r['venue']])
            gh_out = folder / 'gh_out.txt'
            report = run(seed, folder / 'state', output, date(2026, 11, 6), workers=1,
                         request_client=FakeWiki(), ccf_fetch=lambda _: ([ccf(r)], {'sha': 'test'}),
                         smart_delta=True, github_output=gh_out)
            self.assertEqual(report['status'], 'complete')
            self.assertIn('status=complete', gh_out.read_text())

    def test_unowned_directory_is_never_cleaned(self):
        """Kiem tra khong xoa thu muc khong rong chua co file owner.json hop le.

        Returns:
            None: Xac minh nem ValueError va file keep.txt van con nguyen.
        """
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            seed = folder / 'seed.json'
            sources.write_json(seed, {'schema_version': 1, 'ranking_source': 'ICORE2026', 'records': [record()]})
            state = folder / 'state'
            state.mkdir()
            unrelated = state / 'keep.txt'
            unrelated.write_text('keep')
            with self.assertRaisesRegex(ValueError, 'without a conference cache owner'):
                run(seed, state, folder / 'conf.json', date(2026, 11, 6))
            self.assertEqual(unrelated.read_text(), 'keep')

    def test_robots_block_prevents_page_request(self):
        """Kiem tra WikiClient dung ngay va khong tai trang khi robots.txt cam.

        Returns:
            None: Xac minh nem SourceError va chi goi dung 1 request (/robots.txt).
        """
        calls = []

        def request(url, timeout):
            """Ham request gia lap tra ve robots.txt cam duong dan /cfp.

            Args:
                url (str): URL duoc WikiClient goi.
                timeout (float): Thoi gian cho (giay).

            Returns:
                tuple[dict, bytes]: Phan hoi HTTP 200 chua noi dung robots.txt.
            """
            calls.append(url)
            return {'status': 200, 'charset': 'utf-8'}, b'User-agent: *\nDisallow: /cfp\n'

        with tempfile.TemporaryDirectory() as tmp:
            client = WikiClient(tmp, time.monotonic() + 300, request=request)
            with self.assertRaisesRegex(SourceError, 'robots disallows'):
                client.fetch(sources.search_url('AI'))
            self.assertEqual(len(calls), 1)

    def test_403_and_challenge_stop_without_retry(self):
        """Kiem tra dung crawl khong retry khi gap 401/403/429 hoac trang CAPTCHA.

        Returns:
            None: Xac minh ca 4 ma/mau deu dung sau 2 request va chan luot sau.
        """
        for status, body in [(401, b'Unauthorized'), (403, b'Forbidden'), (429, b'Too many requests'),
                             (200, b'<title>Just a moment</title>')]:
            with self.subTest(status=status), tempfile.TemporaryDirectory() as tmp:
                calls = []

                def request(url, timeout):
                    """Ham request gia lap tra ve Allow: / cho robots va ma loi cho trang.

                    Args:
                        url (str): URL duoc WikiClient goi.
                        timeout (float): Thoi gian cho (giay).

                    Returns:
                        tuple[dict, bytes]: Phan hoi gia lap tuong ung voi test case.
                    """
                    calls.append(url)
                    if url.endswith('robots.txt'):
                        return {'status': 200}, b'User-agent: *\nAllow: /\n'
                    return {'status': status, 'content_type': 'text/html'}, body

                client = WikiClient(tmp, time.monotonic() + 300, request=request)
                # Bo qua thoi gian ngu thuc te nhung van giu khoa gate va co che dung.
                with patch.object(client.stopped, 'wait', return_value=False):
                    with self.assertRaises(SourceError):
                        client.fetch(sources.search_url('AI'))
                    with self.assertRaises(SourceError):
                        client.fetch(sources.search_url('OTHER'))
                self.assertEqual(len(calls), 2)

    def test_successful_page_cache_resumes_without_network_and_robots_uses_longest_rule(self):
        """Kiem tra cache dia tai su dung khi resume va quy tac robots longest-match.

        Returns:
            None: Xac minh Allow dai hon thang Disallow /* va lan 2 khong goi mang.
        """
        calls = []

        def request(url, timeout):
            """Ham request gia lap robots longest-match va trang HTML hop le.

            Args:
                url (str): URL duoc WikiClient goi.
                timeout (float): Thoi gian cho (giay).

            Returns:
                tuple[dict, bytes]: Phan hoi robots.txt hoac HTML trang ket qua.
            """
            calls.append(url)
            if url.endswith('robots.txt'):
                return {'status': 200}, b'User-agent: *\nDisallow: /cfp/*\nAllow: /cfp/servlet/tool.search\n'
            return {'status': 200, 'content_type': 'text/html'}, b'<html>cached page</html>'

        with tempfile.TemporaryDirectory() as tmp:
            client = WikiClient(tmp, time.monotonic() + 300, request=request)
            with patch.object(client.stopped, 'wait', return_value=False):
                first = client.fetch(sources.search_url('AI'))
            self.assertEqual(len(calls), 2)
            resumed = WikiClient(tmp, time.monotonic() + 300, request=request)
            self.assertEqual(resumed.fetch(sources.search_url('AI')), first)
            self.assertEqual(len(calls), 2)

    def test_workflow_only_stages_conf_and_runs_tests_before_refresh(self):
        """Kiem tra cau hinh GitHub Actions workflow chay test truoc khi refresh.

        Returns:
            None: Xac minh cron, job dependency, PR branch va danh sach file stage.
        """
        workflow = yaml.load((ROOT / '.github/workflows/update-conferences.yml').read_text(encoding='utf-8'), Loader=yaml.BaseLoader)
        self.assertEqual(workflow['on']['schedule'][0]['cron'], '17 20 * * *')
        jobs = workflow['jobs']
        self.assertIn('validate', jobs['refresh']['needs'])
        pr = next(s for s in jobs['refresh']['steps'] if s.get('id') == 'pr')
        self.assertIn('data/conf.json', pr['with']['add-paths'])
        self.assertIn('tools/conference_update/seed.json', pr['with']['add-paths'])
        self.assertEqual(pr['with']['branch'], 'automation/update-conferences')
        self.assertTrue(pr['if'].startswith('success()'))
        self.assertIn('complete', pr['if'])
        self.assertNotIn('branch-suffix', pr['with'])


if __name__ == '__main__':
    unittest.main()
