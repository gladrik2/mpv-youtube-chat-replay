# SPDX-License-Identifier: AGPL-3.0-only
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from twitch_sync import estimate, utc_ms, SynchronizedReplay
from twitch_replay import ReplayError

START = datetime(2026, 1, 1, tzinfo=timezone.utc)


def samples(shift, n=10, step=1000):
    return [(3600000+i*step, (START+timedelta(milliseconds=3600000+i*step-shift)).isoformat()) for i in range(n)]


class SyncTests(unittest.TestCase):
    def test_positive_negative_and_zero(self):
        for shift in (120000, -90000, 0):
            with self.subTest(shift=shift):
                self.assertEqual(estimate(START.isoformat(), samples(shift))[0], shift)

    def test_outlier(self):
        rows = samples(90000)
        rows[-1] = (rows[-1][0], START.isoformat())
        self.assertEqual(estimate(START.isoformat(), rows)[0], 90000)

    def test_disagreement(self):
        self.assertIsNone(estimate(START.isoformat(), samples(0, 5)+samples(120000, 5))[0])

    def test_insufficient(self):
        self.assertIsNone(estimate(START.isoformat(), samples(120000, 4))[0])
        self.assertIsNone(estimate(START.isoformat(), samples(120000, 10, 0))[0])

    def test_timezone(self):
        self.assertEqual(utc_ms('2026-01-01T00:00:00Z'), utc_ms('2025-12-31T18:00:00-06:00'))
        self.assertIsNone(utc_ms('2026-01-01T00:00:00'))
        self.assertIsNone(utc_ms('invalid'))

    def test_missing_metadata(self):
        self.assertIsNone(estimate(None, samples(120000))[0])

    def test_output_not_mutated(self):
        client = SynchronizedReplay('123', sync_mode='off')
        client.correction_ms = 120000
        raw = {'first_ms': 123000, 'end_ms': 124000, 'items': [{'id': 'x', 'offset_ms': 123000}]}
        out = client._output(raw)
        self.assertEqual((out['first_ms'], out['end_ms'], out['items'][0]['offset_ms']), (3000, 4000, 3000))
        self.assertEqual(raw['items'][0]['offset_ms'], 123000)

    def fake(self, mode, shift=120000, broadcast='ARCHIVE', metadata=True):
        calls, gates = [], []
        def transport(body):
            if 'query' in body:
                calls.append('metadata')
                return {'data': {'video': {'createdAt': START.isoformat() if metadata else None, 'broadcastType': broadcast}}}, 100
            at = body['variables']['contentOffsetSeconds']
            calls.append(at)
            edges = []
            for i in range(10):
                raw = at+i
                stamp = (START+timedelta(milliseconds=raw*1000-shift)).isoformat()
                edges.append({'node': {'id': str(raw), 'contentOffsetSeconds': raw, 'createdAt': stamp,
                              'commenter': {'displayName': 'Viewer'}, 'message': {'fragments': [{'text': 'demo'}]}}})
            return {'data': {'video': {'comments': {'edges': edges, 'pageInfo': {'hasNextPage': True}}}}}, 100
        c = SynchronizedReplay('123', sync_mode=mode, transport=transport)
        c.before_request = lambda: gates.append(True)
        return c, calls, gates

    @patch('twitch_replay.time.sleep')
    def test_auto_seek_and_next_raw_clock(self, sleep):
        c, calls, gates = self.fake('auto')
        first = c.seek(3600000)
        self.assertEqual(calls, ['metadata', 3600, 3720])
        self.assertEqual(first['first_ms'], 3600000)
        self.assertEqual(first['items'][0]['offset_ms'], 3600000)
        self.assertEqual(c.current.end_ms, 3729000)
        self.assertEqual(c.next()['first_ms'], 3609000)
        self.assertEqual(c.seek(1800000)['first_ms'], 1800000)
        self.assertEqual(calls, ['metadata', 3600, 3720, 3729, 1920])
        self.assertEqual(len(gates), c.requests)
        self.assertEqual(c.requests, 5)

    @patch('twitch_replay.time.sleep')
    def test_diagnose_and_off(self, sleep):
        for mode, expected in [('off', [3600]), ('diagnose', ['metadata', 3600])]:
            c, calls, gates = self.fake(mode)
            page = c.seek(3600000)
            self.assertEqual(calls, expected)
            self.assertEqual(c.correction_ms, 0)
            self.assertEqual(page['first_ms'], 3600000)

    @patch('twitch_replay.time.sleep')
    def test_unqualified_auto(self, sleep):
        for shift, kind, metadata in [(-120000, 'ARCHIVE', True), (3600000, 'ARCHIVE', True),
                                      (3000, 'ARCHIVE', True), (120000, 'HIGHLIGHT', True),
                                      (120000, 'ARCHIVE', False)]:
            c, calls, _ = self.fake('auto', shift, kind, metadata)
            c.seek(3600000)
            self.assertEqual(c.correction_ms, 0)
            self.assertEqual(calls, ['metadata', 3600])

    def test_metadata_error_stops(self):
        calls = []
        def transport(body):
            calls.append(body)
            return {'errors': [{'message': 'denied'}]}, 100
        c = SynchronizedReplay('123', sync_mode='auto', transport=transport)
        with self.assertRaises(ReplayError):
            c.seek(3600000)
        self.assertEqual(len(calls), 1)


if __name__ == '__main__':
    unittest.main()
