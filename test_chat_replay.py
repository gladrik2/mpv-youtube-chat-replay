# SPDX-License-Identifier: AGPL-3.0-only
import json
import unittest
from chat_replay import Replay, unpack, seconds, video_id


def response(at, seek='seek', nxt='next'):
    return {'continuationContents': {'liveChatContinuation': {'continuations': [{'playerSeekContinuationData': {'continuation': seek}}, {'liveChatReplayContinuationData': {'continuation': nxt}}], 'actions': [{'replayChatItemAction': {'videoOffsetTimeMsec': str(at), 'actions': [{'addChatItemAction': {'item': {'liveChatTextMessageRenderer': {'id': str(at), 'authorName': {'simpleText': 'viewer'}, 'message': {'runs': [{'text': 'hello'}]}}}}}]}}]}}}


class FakeExtractor:
    _YT_INITIAL_PLAYER_RESPONSE_RE = 'unused'
    def __init__(self):
        self.calls = []
    def _download_webpage(self, url, *args, **kwargs):
        return 'chat' if 'live_chat_replay?' in url else 'watch'
    def extract_yt_initial_data(self, vid, page, **kwargs):
        if page == 'chat':
            return response(10000)
        return {'contents': {'twoColumnWatchNextResults': {'conversationBar': {'liveChatRenderer': {'continuations': [{'reloadContinuationData': {'continuation': 'initial'}}]}}}}}
    def _search_json(self, *args, **kwargs):
        return {'videoDetails': {'isLiveContent': True}}
    def extract_ytcfg(self, *args):
        return {'INNERTUBE_API_KEY': 'test', 'INNERTUBE_CONTEXT': {'client': {}}}
    def generate_api_headers(self, **kwargs):
        return {}
    def _download_json(self, url, vid, **kwargs):
        body = json.loads(kwargs['data'])
        self.calls.append(body)
        return response(int(body['currentPlayerState']['playerOffsetMs']) + 10000, 'updated', 'next2')


class ReplayTests(unittest.TestCase):
    def test_seek_and_next(self):
        ie = FakeExtractor()
        r = Replay(ie, 'abcdefghijk')
        self.assertEqual(r.seek(0)['end_ms'], 10000)
        self.assertEqual(r.requests, 2)
        self.assertEqual(r.seek(3600000)['end_ms'], 3610000)
        self.assertEqual(ie.calls[-1]['continuation'], 'seek')
        r.next()
        self.assertEqual(ie.calls[-1]['continuation'], 'next2')
        self.assertEqual(ie.calls[-1]['currentPlayerState']['playerOffsetMs'], '3605000')
        r.seek(600000)
        self.assertEqual(ie.calls[-1]['continuation'], 'updated')
        self.assertEqual(r.requests, 5)
    def test_no_seek(self):
        r = Replay(FakeExtractor(), 'abcdefghijk')
        r.open(); r.seek_token = None
        with self.assertRaisesRegex(RuntimeError, 'No seek token'):
            r.seek(3600000)
        self.assertEqual(r.requests, 2)
    def test_parse(self):
        self.assertEqual(unpack(response(10000))['items'][0]['message'], 'hello')
        with self.assertRaises(RuntimeError):
            unpack({})
    def test_inputs(self):
        self.assertEqual(seconds('1:00:00'), 3600000)
        self.assertEqual(video_id('https://youtu.be/abcdefghijk'), 'abcdefghijk')
        with self.assertRaises(ValueError):
            video_id('https://example.com/watch?v=abcdefghijk')

if __name__ == '__main__':
    unittest.main()
