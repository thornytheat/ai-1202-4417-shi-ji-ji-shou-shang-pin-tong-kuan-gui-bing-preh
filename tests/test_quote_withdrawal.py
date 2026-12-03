from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from stallresale.desk import ResaleDesk
from stallresale.fixtures import load_scenario, load_settings, stage_initial
from stallresale.server import ROOT_ROUTE, Service
from stallresale.storage import Problem

REPO_ROOT = Path(__file__).resolve().parents[1]
NORTH_KEY = ['resale-north', 1780000240, 1780000265, 2, 'registered']


def withdrawal_doc(**overrides):
    document = {
        'withdrawal_id': 'WD-north-1',
        'identifier': 'resale-north',
        'reason': 'measured_quote_retracted',
        'effective_at': 1780000500,
        'target': {'sampled': 1780000240, 'received': 1780000265,
                   'schema': 2, 'origin': 'registered'},
    }
    document.update(overrides)
    return document


def new_west_quote():
    return {
        'expected_generation': 1,
        'effective_at': 1780000550,
        'rows': [{
            'identifier': 'resale-west', 'field': 'price_cents',
            'sampled': 1780000540, 'received': 1780000560,
            'schema': 2, 'unit': 'cent', 'value': 4500.0, 'origin': 'registered',
        }],
    }


def ask(site, route, body=None, token=None):
    headers = {'Content-Type': 'application/json'}
    if token is not None:
        headers['Authorization'] = 'Bearer ' + token
    request = Request(site + route, data=json.dumps(body).encode() if body is not None else None,
                      headers=headers)
    try:
        with urlopen(request, timeout=5) as result:
            return result.status, json.load(result)
    except HTTPError as error:
        with error:
            return error.code, json.load(error)


class TestQuoteWithdrawalFlow(unittest.TestCase):
    def setUp(self):
        self.sample = load_scenario()
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.now = self.sample['query']['at']
        self.desk = ResaleDesk(Path(self.temp.name) / 'quote.sqlite3', load_settings(), lambda: self.now)
        self.assertTrue(stage_initial(self.desk, self.sample))

    def search(self, **overrides):
        document = dict(self.sample['query'])
        document.update(overrides)
        return self.desk.search(document, 'reader')

    def withdraw(self, document=None):
        return self.desk.manage('quote_withdrawal', document or withdrawal_doc())

    def withdrawal_count(self):
        with self.desk.ledger.transaction() as tx:
            return tx.sql.execute('SELECT COUNT(*) AS c FROM quote_withdrawals').fetchone()['c']

    def test_initial_receipt_uses_representative_measured_basis(self):
        result = self.search()
        head = result['display_groups'][0]
        self.assertEqual(head['identifier'], 'resale-north')
        self.assertEqual(head['signals']['value'], 2500.0)
        self.assertEqual(head['quote_basis']['kind'], 'representative_measured')
        self.assertEqual(result['quote_basis']['slots'][0]['kind'], 'representative_measured')

    def test_withdrawal_reissues_slot_with_condition_aligned_basis(self):
        first = self.search()
        ack = self.withdraw()
        self.assertFalse(ack['duplicate'])
        self.assertEqual(ack['withdrawn']['unique_key'], NORTH_KEY)
        self.assertEqual(ack['withdrawn']['quote']['value'], 2500.0)

        self.now = 1780000680
        second = self.search(request_id='after-withdrawal', at=self.now)
        self.assertEqual(second['outcome'], 'display_grouped')
        self.assertEqual([group['identifier'] for group in second['display_groups']],
                         ['resale-north', 'resale-west'])
        head = second['display_groups'][0]
        # The slot is re-issued for the still-sellable representative instead of being stopped.
        self.assertEqual(head['identifier'], 'resale-north')
        basis = head['quote_basis']
        self.assertEqual(basis['kind'], 'same_style_condition_adjusted')
        self.assertEqual(basis['label'], '同款同簇实测报价（按品相校正）')
        # resale-central measured 2100 (legacy 21 yuan); quality gap 0.92-0.83 = 0.09,
        # default elasticity 1.0 aligns it to the representative grade: 2100 * 1.09 = 2289.
        self.assertEqual(basis['quote_cents'], 2289.0)
        self.assertEqual(head['signals']['value'], 2289.0)
        alignment = basis['condition_adjustment']
        self.assertEqual(alignment['method'], 'linear_quality_alignment')
        peer = alignment['peers'][0]
        self.assertEqual(peer['identifier'], 'resale-central')
        self.assertEqual(peer['raw_quote_cents'], 2100.0)
        self.assertEqual(peer['aligned_quote_cents'], 2289.0)
        self.assertEqual(basis['evidence'][0]['identifier'], 'resale-central')
        self.assertEqual(basis['evidence'][0]['value_cents'], 2100.0)
        # The new receipt declares the basis at receipt level and the retrieval key moved.
        self.assertEqual(second['quote_basis']['policy'], 'condition_aligned_same_style_v1')
        self.assertEqual(second['quote_basis']['slots'][0]['quote_cents'], 2289.0)
        self.assertNotEqual(first['binding']['retrieval_key'], second['binding']['retrieval_key'])
        self.assertEqual(second['binding']['query_editions']['quote_withdrawals']['generation'], 1)

    def test_signed_receipt_remains_queryable_with_the_then_quote(self):
        first = self.search()
        self.withdraw()
        old = self.desk.receipt('reader', 'first-look')
        self.assertEqual(old['request_id'], 'first-look')
        old_head = old['display_groups'][0]
        self.assertEqual(old_head['signals']['value'], 2500.0)
        self.assertEqual(old_head['quote_basis']['kind'], 'representative_measured')
        with self.desk.ledger.transaction() as tx:
            _digest, stored = tx.receipt('reader', 'first-look')
        self.assertEqual(stored['display_groups'][0]['signals']['value'], 2500.0)
        # The earlier receipt object is identical to the signed snapshot returned on search.
        self.assertEqual(old, first)

    def test_same_withdrawal_number_verbatim_retry_applies_once(self):
        document = withdrawal_doc()
        once = self.withdraw(document)
        twice = self.withdraw(dict(document))
        self.assertFalse(once['duplicate'])
        self.assertTrue(twice['duplicate'])
        self.assertEqual(twice['withdrawn']['unique_key'], once['withdrawn']['unique_key'])
        self.assertEqual(self.withdrawal_count(), 1)
        with self.assertRaises(Problem) as conflict:
            self.withdraw(withdrawal_doc(reason='a-different-document'))
        self.assertEqual(conflict.exception.code, 'withdrawal_conflict')
        self.assertEqual(conflict.exception.status, 409)
        self.assertEqual(self.withdrawal_count(), 1)

    def test_concurrent_withdrawal_and_valid_measurement_both_take_effect(self):
        document = withdrawal_doc(withdrawal_id='WD-concurrent')
        with ThreadPoolExecutor(max_workers=2) as pool:
            withdrawal_future = pool.submit(self.desk.manage, 'quote_withdrawal', document)
            observation_future = pool.submit(self.desk.manage, 'observations', new_west_quote())
            ack = withdrawal_future.result()
            observation = observation_future.result()
        self.assertFalse(ack['duplicate'])
        self.assertEqual(observation['edition']['generation'], 2)
        self.assertEqual(observation['stored'], 5)
        self.assertEqual(observation['rejected'], [])
        self.assertEqual(self.withdrawal_count(), 1)

        self.now = 1780000700
        result = self.search(request_id='concurrent-after', at=self.now)
        groups = {group['identifier']: group for group in result['display_groups']}
        # The concurrently submitted valid quote is live for resale-west.
        self.assertEqual(groups['resale-west']['signals']['value'], 4500.0)
        self.assertEqual(groups['resale-west']['signals']['observations'],
                         [['registered', 1780000540]])
        # The withdrawal of resale-north's quote is also in effect.
        self.assertEqual(groups['resale-north']['quote_basis']['kind'],
                         'same_style_condition_adjusted')

    def test_concurrent_retries_of_one_withdrawal_number_have_single_effect(self):
        document = withdrawal_doc(withdrawal_id='WD-race')
        with ThreadPoolExecutor(max_workers=4) as pool:
            replies = list(pool.map(lambda _: self.desk.manage('quote_withdrawal', dict(document)),
                                    range(4)))
        self.assertEqual(self.withdrawal_count(), 1)
        self.assertEqual(sum(1 for reply in replies if not reply['duplicate']), 1)
        self.assertTrue(all(reply['withdrawn']['identifier'] == 'resale-north' for reply in replies))

    def test_withdrawing_last_cluster_measurements_uses_labeled_catalog_basis(self):
        self.search()
        self.withdraw(withdrawal_doc())
        self.withdraw(withdrawal_doc(withdrawal_id='WD-central', identifier='resale-central',
                                     effective_at=1780000700, target=None))
        self.now = 1780000800
        result = self.search(request_id='all-withdrawn', at=self.now)
        head = result['display_groups'][0]
        self.assertEqual(head['identifier'], 'resale-north')
        self.assertEqual(head['quote_basis']['kind'], 'catalog_fallback')
        self.assertEqual(head['quote_basis']['quote_cents'], 4000.0)
        self.assertEqual(head['signals']['value'], 4000.0)
        self.assertIn('cluster_has_no_live_measurement', head['quote_basis']['warning'])

    def test_withdrawal_is_invisible_before_its_effective_time(self):
        self.search()
        self.withdraw()
        self.now = 1780000499
        early = self.search(request_id='before-effective', at=self.now)
        head = early['display_groups'][0]
        self.assertEqual(head['quote_basis']['kind'], 'representative_measured')
        self.assertEqual(head['signals']['value'], 2500.0)

    def test_coordinate_less_withdrawal_targets_latest_measurement(self):
        ack = self.withdraw({'withdrawal_id': 'WD-latest', 'identifier': 'resale-north',
                             'effective_at': 1780000500})
        self.assertEqual(ack['withdrawn']['unique_key'], NORTH_KEY)

    def test_unknown_target_is_a_typed_404(self):
        with self.assertRaises(Problem) as raised:
            self.withdraw({'withdrawal_id': 'WD-missing', 'identifier': 'resale-ghost',
                           'effective_at': 1})
        self.assertEqual(raised.exception.code, 'withdrawal_target_missing')
        self.assertEqual(raised.exception.status, 404)

    def test_module_service_entry_points_share_the_ledger(self):
        with self.desk.ledger.transaction(writing=True) as tx:
            ack = self.desk.features.withdraw(tx, withdrawal_doc(withdrawal_id='WD-module'))
        self.assertFalse(ack['duplicate'])
        self.assertEqual(self.withdrawal_count(), 1)
        ack2 = self.desk.withdraw_quote(withdrawal_doc(withdrawal_id='WD-desk-method'))
        self.assertFalse(ack2['duplicate'])
        self.assertEqual(self.withdrawal_count(), 2)

    def test_flat_coordinates_and_field_aliases_are_accepted(self):
        document = {
            'withdrawal_no': 'WD-flat',
            'consignment_ref': 'resale-north',
            'at': 1780000500,
            'field': 'price_cents',
            'sampled': 1780000240, 'received': 1780000265,
            'schema': 2, 'origin': 'registered',
        }
        ack = self.desk.withdraw_quote(document)
        self.assertFalse(ack['duplicate'])
        self.assertEqual(ack['effective_at'], 1780000500)
        self.assertEqual(ack['withdrawn']['unique_key'], NORTH_KEY)

    def test_singular_module_alias_shares_the_implementation(self):
        from stallresale.quote_withdrawal.service import QuoteWithdrawalService as Alias
        from stallresale.quote_withdrawals.service import QuoteWithdrawalService as Primary
        self.assertIs(Alias, Primary)


class TestQuoteWithdrawalHttp(unittest.TestCase):
    def setUp(self):
        self.sample = load_scenario()
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.now = self.sample['query']['at']
        self.desk = ResaleDesk(Path(self.temp.name) / 'http.sqlite3', load_settings(), lambda: self.now)
        stage_initial(self.desk, self.sample)
        self.service = Service(('127.0.0.1', 0), self.desk, 'operator-key', {'staff': 'reader-key'})
        self.thread = Thread(target=self.service.serve_forever, args=(0.01,), daemon=True)
        self.thread.start()
        self.site = 'http://127.0.0.1:' + str(self.service.server_port)

    def tearDown(self):
        self.service.shutdown()
        self.thread.join(timeout=2)

    def test_http_withdrawal_receipt_history_and_reissue(self):
        status, first = ask(self.site, ROOT_ROUTE, self.sample['query'])
        self.assertEqual(status, 200)
        self.assertEqual(first['display_groups'][0]['signals']['value'], 2500.0)

        document = withdrawal_doc()
        code, unauthorized = ask(self.site, '/api/admin/quote_withdrawal', document, token='reader-key')
        self.assertEqual(code, 403)
        self.assertEqual(unauthorized['error'], 'operator_required')

        code, ack = ask(self.site, '/api/admin/quote_withdrawal', document, token='operator-key')
        self.assertEqual(code, 200)
        self.assertFalse(ack['duplicate'])
        code, replay = ask(self.site, '/api/admin/quote_withdrawal', dict(document), token='operator-key')
        self.assertEqual(code, 200)
        self.assertTrue(replay['duplicate'])

        # The signed receipt is still served with the quote as signed.
        code, old = ask(self.site, ROOT_ROUTE + '/receipt?request_id=first-look')
        self.assertEqual(code, 200)
        self.assertEqual(old['display_groups'][0]['signals']['value'], 2500.0)
        self.assertEqual(old['display_groups'][0]['quote_basis']['kind'], 'representative_measured')

        self.now = 1780000680
        code, second = ask(self.site, ROOT_ROUTE,
                           dict(self.sample['query'], request_id='http-after', at=self.now))
        self.assertEqual(code, 200)
        head = second['display_groups'][0]
        self.assertEqual(head['identifier'], 'resale-north')
        self.assertEqual(head['quote_basis']['kind'], 'same_style_condition_adjusted')
        self.assertEqual(head['quote_basis']['quote_cents'], 2289.0)

        code, readback = ask(self.site, ROOT_ROUTE + '/receipt?request_id=http-after')
        self.assertEqual(code, 200)
        self.assertEqual(readback['quote_basis']['slots'][0]['kind'],
                         'same_style_condition_adjusted')

        code, missing = ask(self.site, '/api/admin/quote_withdrawal',
                           {'withdrawal_id': 'WD-bad', 'identifier': 'resale-ghost',
                            'effective_at': 1}, token='operator-key')
        self.assertEqual(code, 404)
        self.assertEqual(missing['error'], 'withdrawal_target_missing')


class TestQuoteWithdrawalCli(unittest.TestCase):
    def test_cli_load_withdrawal_is_idempotent(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        db = root / 'cli.sqlite3'
        env = {'PYTHONPATH': str(REPO_ROOT / 'src'), 'PATH': '/usr/bin:/bin'}
        seed = subprocess.run([sys.executable, '-m', 'stallresale', '--db', str(db), 'seed'],
                             capture_output=True, text=True, env=env, timeout=20, cwd=REPO_ROOT)
        self.assertEqual(seed.returncode, 0, seed.stderr)
        document = root / 'withdrawal.json'
        document.write_text(json.dumps(withdrawal_doc()), encoding='utf-8')
        command = [sys.executable, '-m', 'stallresale', '--db', str(db),
                   'load', 'quote_withdrawal', str(document)]
        once = subprocess.run(command, capture_output=True, text=True, env=env, timeout=20, cwd=REPO_ROOT)
        self.assertEqual(once.returncode, 0, once.stderr)
        first = json.loads(once.stdout)
        self.assertFalse(first['duplicate'])
        twice = subprocess.run(command, capture_output=True, text=True, env=env, timeout=20, cwd=REPO_ROOT)
        self.assertEqual(twice.returncode, 0, twice.stderr)
        second = json.loads(twice.stdout)
        self.assertTrue(second['duplicate'])


if __name__ == '__main__':
    unittest.main()
