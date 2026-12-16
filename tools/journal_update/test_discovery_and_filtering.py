"""
Bo kiem thu don vi cho chuc nang kham pha va loc tap chi moi.

Kiem chung cap phat ID tuan tu, lap khoang trong ID, chong trung theo
ten va ISSN cung nhu loc trang thai is_active tu OpenAlexSource.
"""

import sys
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from sources import OpenAlexSource
from normalizer import normalize_all


class FakeSpider:
    """Spider gia lap tra ve payload co dinh de kiem thu ngoai tuyen."""

    def __init__(self, payload):
        """Khoi tao spider gia voi payload JSON co dinh.

        Args:
            payload (dict): Du lieu JSON gia lap tra ve khi goi fetch().

        Returns:
            None: Ham khoi tao khong tra ve gia tri.
        """
        self.payload = payload

    def fetch(self, url, timeout=10):
        """Gia lap thao tac tai du lieu tu URL va tra ve doi tuong Resp.

        Args:
            url (str): Duong dan can truy van (khong dung trong mock).
            timeout (int): Thoi gian cho gia lap (giay).

        Returns:
            Resp: Doi tuong phan hoi gia lap ho tro phuong thuc json().
        """
        class Resp:
            """Doi tuong phan hoi toi gian boc du lieu JSON gia lap."""

            def __init__(self, data):
                """Luu tru du lieu payload ben trong doi tuong phan hoi.

                Args:
                    data (dict): Du lieu JSON se tra ve khi goi json().

                Returns:
                    None: Ham khoi tao khong tra ve gia tri.
                """
                self._data = data

            def json(self):
                """Tra ve du lieu JSON da luu.

                Args:
                    Khong co.

                Returns:
                    dict: Payload JSON gia lap.
                """
                return self._data
        return Resp(self.payload)


class TestJournalDiscoveryAndFilter(unittest.TestCase):
    """Tap hop cac ca kiem thu kham pha va loc tap chi moi/ngung."""

    def test_discover_new_journals_allocates_sequential_ids(self):
        """Kiem tra cap phat ID JOUR-xxxx tuan tu cho tap chi moi.

        Args:
            Khong co.

        Returns:
            None: Xac nhan ma ID, ISSN, NXB va phan hang SJR suy dien.
        """
        # Du lieu hien co da chiem ID JOUR-0001
        existing = [
            {'id': 'JOUR-0001', 'name': 'IEEE Transactions on Software Engineering', 'issn': '0098-5589', 'eissn': None}
        ]
        mock_payload = {
            'results': [
                {
                    'display_name': 'ACM Transactions on Privacy and Security',
                    'issn': ['2471-2566', '2471-2574'],
                    'host_organization_name': 'Association for Computing Machinery',
                    'works_count': 500,
                    'homepage_url': 'https://tops.acm.org',
                    'summary_stats': {'2yr_mean_citedness': 3.5, 'h_index': 45},
                    'x_concepts': [{'display_name': 'Computer Security'}]
                }
            ]
        }
        spider = FakeSpider(mock_payload)
        discovered = OpenAlexSource.discover_new_journals(spider, existing, max_to_add=5)
        self.assertEqual(len(discovered), 1)
        item = discovered[0]
        self.assertEqual(item['id'], 'JOUR-0002')
        self.assertEqual(item['name'], 'ACM Transactions on Privacy and Security')
        self.assertEqual(item['issn'], '2471-2566')
        self.assertEqual(item['eissn'], '2471-2574')
        self.assertEqual(item['publisher'], 'Association for Computing Machinery')
        # SJR = 3.5 * 0.18 = 0.63 nam trong nguong [0.4, 0.7) nen la Q2
        self.assertEqual(item['scopus_rank'], 'Q2')  # derived from sjr = 3.5 * 0.18 = 0.63 -> Q2

    def test_discover_new_journals_gap_recovery(self):
        """Kiem tra co che lap day khoang trong ID JOUR-xxxx bi khuyet.

        Args:
            Khong co.

        Returns:
            None: Xac nhan JOUR-0002 va JOUR-0004 duoc cap dung.
        """
        # Thieu JOUR-0002 giua JOUR-0001 va JOUR-0003
        existing = [
            {'id': 'JOUR-0001', 'name': 'Journal A', 'issn': '1111-1111', 'eissn': None},
            {'id': 'JOUR-0003', 'name': 'Journal C', 'issn': '3333-3333', 'eissn': None}
        ]
        mock_payload = {
            'results': [
                {
                    'display_name': 'Journal B',
                    'issn': ['2222-2222'],
                    'host_organization_name': 'Publisher B',
                    'works_count': 300,
                    'homepage_url': 'https://example.com/b',
                    'summary_stats': {'2yr_mean_citedness': 2.0, 'h_index': 20},
                    'x_concepts': [{'display_name': 'Computer Science'}]
                },
                {
                    'display_name': 'Journal D',
                    'issn': ['4444-4444'],
                    'host_organization_name': 'Publisher D',
                    'works_count': 400,
                    'homepage_url': 'https://example.com/d',
                    'summary_stats': {'2yr_mean_citedness': 2.5, 'h_index': 25},
                    'x_concepts': [{'display_name': 'Computer Science'}]
                }
            ]
        }
        spider = FakeSpider(mock_payload)
        discovered = OpenAlexSource.discover_new_journals(spider, existing, max_to_add=5)
        self.assertEqual(len(discovered), 2)
        # Tap chi moi thu nhat phai lap khoang trong JOUR-0002
        self.assertEqual(discovered[0]['id'], 'JOUR-0002')
        self.assertEqual(discovered[0]['name'], 'Journal B')
        # Tap chi moi thu hai tiep tuc tang len JOUR-0004
        self.assertEqual(discovered[1]['id'], 'JOUR-0004')
        self.assertEqual(discovered[1]['name'], 'Journal D')

    def test_discover_new_journals_deduplication_by_normalized_name(self):
        """Kiem tra bo qua ung vien trung ten sau khi chuan hoa.

        Args:
            Khong co.

        Returns:
            None: Xac nhan khong them tap chi trung ten du khac ISSN.
        """
        existing = [
            {'id': 'JOUR-0001', 'name': 'ACM Transactions on Privacy and Security', 'issn': '0000-0000'}
        ]
        # Ten ung vien khac kieu chu va co khoang trang thua hai dau
        mock_payload = {
            'results': [
                {
                    'display_name': '  acm TRANSACTIONS on privacy and security  ',
                    'issn': ['9999-9999'],
                    'host_organization_name': 'Another Publisher',
                    'works_count': 500,
                    'homepage_url': 'https://example.com/fake',
                    'summary_stats': {'2yr_mean_citedness': 3.0, 'h_index': 30},
                    'x_concepts': [{'display_name': 'Security'}]
                }
            ]
        }
        spider = FakeSpider(mock_payload)
        discovered = OpenAlexSource.discover_new_journals(spider, existing, max_to_add=5)
        self.assertEqual(len(discovered), 0, "Journal with duplicate normalized name must be skipped")

    def test_discover_new_journals_deduplication_by_issn(self):
        """Kiem tra bo qua ung vien trung ISSN du khac ten tap chi.

        Args:
            Khong co.

        Returns:
            None: Xac nhan ung vien trung ISSN bi loai bo.
        """
        existing = [
            {'id': 'JOUR-0001', 'name': 'Original Name', 'issn': '2471-2566'}
        ]
        mock_payload = {
            'results': [
                {
                    'display_name': 'Different Name Entirely',
                    'issn': ['2471-2566'],
                    'host_organization_name': 'Publisher',
                    'works_count': 500,
                    'homepage_url': 'https://example.com/orig',
                    'summary_stats': {'2yr_mean_citedness': 3.0, 'h_index': 30},
                    'x_concepts': [{'display_name': 'Security'}]
                }
            ]
        }
        spider = FakeSpider(mock_payload)
        discovered = OpenAlexSource.discover_new_journals(spider, existing, max_to_add=5)
        self.assertEqual(len(discovered), 0, "Journal with duplicate ISSN must be skipped")

    def test_discover_new_journals_empty_existing(self):
        """Kiem tra cap ma tu JOUR-0001 khi danh sach ban dau rong.

        Args:
            Khong co.

        Returns:
            None: Xac nhan tap chi dau tien duoc gan ID JOUR-0001.
        """
        existing = []
        mock_payload = {
            'results': [
                {
                    'display_name': 'First Journal Ever',
                    'issn': ['1234-5678'],
                    'host_organization_name': 'Publisher Alpha',
                    'works_count': 500,
                    'homepage_url': 'https://example.com/alpha',
                    'summary_stats': {'2yr_mean_citedness': 4.0, 'h_index': 40},
                    'x_concepts': [{'display_name': 'AI'}]
                }
            ]
        }
        spider = FakeSpider(mock_payload)
        discovered = OpenAlexSource.discover_new_journals(spider, existing, max_to_add=5)
        self.assertEqual(len(discovered), 1)
        self.assertEqual(discovered[0]['id'], 'JOUR-0001')

    def test_filter_inactive_journals(self):
        """Kiem tra loc tap chi ngung hoat dong theo is_active=False.

        Args:
            Khong co.

        Returns:
            None: Xac nhan phan tach dung nhom active va inactive.
        """
        journals = [
            {'id': 'JOUR-0001', 'name': 'Active Journal', 'issn': '1111-1111'},
            {'id': 'JOUR-0002', 'name': 'Defunct Journal', 'issn': '2222-2222'}
        ]
        metrics = {
            '1111-1111': {'is_active': True, 'citescore': 2.0},
            '2222-2222': {'is_active': False, 'citescore': 0.0}
        }
        active, inactive = OpenAlexSource.filter_inactive_journals(journals, metrics)
        self.assertEqual(len(active), 1)
        self.assertEqual(active[0]['id'], 'JOUR-0001')
        self.assertEqual(len(inactive), 1)
        self.assertEqual(inactive[0]['id'], 'JOUR-0002')


if __name__ == '__main__':
    unittest.main()

