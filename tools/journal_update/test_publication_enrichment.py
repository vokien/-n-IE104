import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs

import enrich_publications as enrichment


class PublicationEnrichmentTests(unittest.TestCase):
    def test_conference_requires_main_event_and_distinct_dois(self):
        venue = {'name': 'Conference on Computer Vision and Pattern Recognition', 'acronym': 'CVPR'}
        works = [
            {'DOI': f'10.1109/example.{index}', 'title': ['Neural rendering in motion'],
             'event': {'name': f'{year} IEEE/CVF {venue["name"]} (CVPR)'},
             'published': {'date-parts': [[year]]}}
            for index, year in enumerate((2022, 2024, 2024))
        ]
        works.append({**works[0], 'DOI': '10.1109/workshop',
                      'event': {'name': f'{venue["name"]} Workshops (CVPR)'}})
        works.append(works[0])
        with patch.object(enrichment, 'request_crossref', return_value={'items': works}):
            status, count, keywords = enrichment.fetch_venue('conference', venue)
        self.assertEqual((status, count), ('enriched', 3))
        self.assertEqual(keywords['neural rendering']['article_count'], 3)

    def test_journal_matches_issn_and_keeps_checkpoint(self):
        venue = {'id': 'JOUR-0001', 'name': 'Example Journal', 'eissn': '1234-567X',
                 'scope_keywords': ['Marine Biology', 'SEAGRASS RESTORATION']}
        works = [
            {'DOI': f'10.1234/example.{index}', 'title': ['Seagrass restoration'],
             'ISSN': [issn], 'published': {'date-parts': [[year]]}}
            for index, (issn, year) in enumerate((
                ('1234-567X', 2022), ('1234-567X', 2023), ('1234-567X', 2024), ('0000-0000', 2025)
            ))
        ]
        with TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / 'output'
            cache = root / 'cache'
            enrichment.write_json(root / 'jour.json', [venue])
            enrichment.write_json(root / 'conf.json', [])
            with patch.object(enrichment, 'request_crossref', return_value={'items': works}) as api:
                enrichment.run(root, output, cache, 1, 0)
                enrichment.run(root, output, cache, 1, 0)
                api.assert_called_once()
                self.assertIn('issn:1234-567X', parse_qs(api.call_args.args[1])['filter'][0])
            report = output / 'publication_keyword_report.json'
            evidence = json.loads(report.read_text(encoding='utf-8'))['venues'][venue['id']]
            self.assertEqual(evidence['titles'], 3)
            self.assertEqual(json.loads((root / 'jour.json').read_text()), [venue])
            enrichment.apply_report(root, report)
            self.assertEqual(json.loads((root / 'jour.json').read_text()), [venue])
            fresh = {**venue, 'scope_keywords': ['Marine Biology']}
            enrichment.write_json(root / 'jour.json', [fresh])
            enrichment.apply_report(root, report)
            self.assertEqual(json.loads((root / 'jour.json').read_text())[0]['scope_keywords'],
                             ['Marine Biology', 'seagrass restoration'])
            renamed = {**venue, 'name': 'Different Journal'}
            enrichment.write_json(root / 'jour.json', [renamed])
            enrichment.apply_report(root, report)
            self.assertEqual(json.loads((root / 'jour.json').read_text()), [renamed])
