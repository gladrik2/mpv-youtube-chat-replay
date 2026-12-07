#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
# Chat replay approach adapted from HORDE (jm-connell and contributors);
# standalone implementation and modifications, 2026-12-06. See NOTICE.md.
"""Experimental random-access YouTube chat replay client.

Uses yt-dlp's Python networking helpers and the seek/replay protocol documented
by HORDE (ADR 0036). Does not import or require HORDE.
"""
import argparse
import json
import re
import sys
import time
from urllib.parse import parse_qs, quote, urlsplit


def get(obj, *keys):
    for key in keys:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(key)
    return obj


def video_id(value):
    if re.fullmatch(r'[A-Za-z0-9_-]{11}', value):
        return value
    u = urlsplit(value)
    host = (u.hostname or '').lower()
    parts = u.path.strip('/').split('/')
    if host == 'youtu.be':
        candidate = parts[0]
    elif host in ('youtube.com', 'www.youtube.com', 'm.youtube.com'):
        candidate = parse_qs(u.query).get('v', [''])[0] if u.path == '/watch' else (parts[1] if len(parts) > 1 and parts[0] in ('live', 'shorts', 'embed') else '')
    else:
        candidate = ''
    if not re.fullmatch(r'[A-Za-z0-9_-]{11}', candidate):
        raise ValueError('Expected a YouTube video ID or URL')
    return candidate


def seconds(value):
    fields = value.split(':')
    if len(fields) > 3:
        raise ValueError('Use seconds or HH:MM:SS')
    n = 0.0
    for f in fields:
        n = n * 60 + float(f)
    if not 0 <= n <= 10**8:
        raise ValueError('Invalid playback position')
    return round(n * 1000)


def text(obj):
    if not isinstance(obj, dict):
        return ''
    if isinstance(obj.get('simpleText'), str):
        return obj['simpleText']
    result = []
    for run in obj.get('runs') or []:
        if not isinstance(run, dict):
            continue
        if isinstance(run.get('text'), str):
            result.append(run['text'])
        elif isinstance(run.get('emoji'), dict):
            e = run['emoji']
            result.append((e.get('shortcuts') or [e.get('emojiId') or ''])[0])
    return ''.join(result)[:2000]


def unpack(data):
    lcc = get(data, 'continuationContents', 'liveChatContinuation')
    if not isinstance(lcc, dict):
        raise RuntimeError('YouTube response is missing liveChatContinuation')
    tokens = {}
    for c in lcc.get('continuations') or []:
        for key, name in [('playerSeekContinuationData', 'seek'), ('liveChatReplayContinuationData', 'next')]:
            token = get(c, key, 'continuation')
            if isinstance(token, str) and token:
                tokens[name] = token
    offsets, messages = [], {}
    for entry in lcc.get('actions') or []:
        replay = get(entry, 'replayChatItemAction') or {}
        try:
            offset = int(replay['videoOffsetTimeMsec'])
        except (ValueError, TypeError, KeyError):
            continue
        offsets.append(offset)
        for action in replay.get('actions') or []:
            item = get(action, 'addChatItemAction', 'item') or {}
            for renderer, kind in [('liveChatTextMessageRenderer', 'text'), ('liveChatPaidMessageRenderer', 'paid'), ('liveChatMembershipItemRenderer', 'membership'), ('liveChatPaidStickerRenderer', 'sticker')]:
                r = item.get(renderer)
                if not isinstance(r, dict) or not r.get('id'):
                    continue
                messages[r['id']] = dict(id=r['id'], offset_ms=offset, kind=kind, author=text(r.get('authorName')), message=text(r.get('message')) or text(r.get('headerPrimaryText')) or ('[sticker]' if kind == 'sticker' else ''), amount=text(r.get('purchaseAmountText')))
    return dict(items=sorted(messages.values(), key=lambda m: m['offset_ms']), first_ms=min(offsets, default=None), end_ms=max(offsets, default=None), tokens=tokens)


class Replay:
    def __init__(self, extractor, vid):
        self.ie, self.vid = extractor, vid
        self.seek_token = None
        self.first = None
        self.requests = 0
        self.current = None
        # Worker may pause before each network operation; CLI uses a no-op.
        self.before_request = lambda: None

    def open(self):
        self.before_request()
        self.requests += 1
        page = self.ie._download_webpage('https://www.youtube.com/watch?v=' + self.vid, self.vid, note=False)
        data = self.ie.extract_yt_initial_data(self.vid, page, fatal=False)
        player = self.ie._search_json(self.ie._YT_INITIAL_PLAYER_RESPONSE_RE, page, 'player response', self.vid, default={})
        details = get(player, 'videoDetails') or {}
        if any(details.get(k) is True for k in ('isLive', 'isPostLiveDvr', 'isUpcoming')):
            raise RuntimeError('Only completed and processed streams are supported')
        continuations = get(data, 'contents', 'twoColumnWatchNextResults', 'conversationBar', 'liveChatRenderer', 'continuations') or []
        token = next((t for c in continuations if (t := get(c, 'reloadContinuationData', 'continuation'))), None)
        if not token:
            raise RuntimeError('No chat replay token found; chat may be unavailable')
        cfg = self.ie.extract_ytcfg(self.vid, page)
        self.context = get(cfg, 'INNERTUBE_CONTEXT')
        key = get(cfg, 'INNERTUBE_API_KEY')
        if not isinstance(self.context, dict) or not key:
            raise RuntimeError('Missing InnerTube configuration')
        self.api_url = 'https://www.youtube.com/youtubei/v1/live_chat/get_live_chat_replay?key=' + quote(key, safe='')
        self.headers = dict(self.ie.generate_api_headers(ytcfg=cfg, visitor_data=get(self.context, 'client', 'visitorData')))
        self.headers['Content-Type'] = 'application/json'
        self.before_request()
        self.requests += 1
        page = self.ie._download_webpage('https://www.youtube.com/live_chat_replay?continuation=' + quote(token, safe=''), self.vid, note=False)
        self.first = unpack(self.ie.extract_yt_initial_data(self.vid, page, fatal=False))
        self.seek_token = self.first['tokens'].get('seek')
        return self.first

    def request(self, token, at_ms):
        payload = dict(context=self.context, continuation=token, currentPlayerState={'playerOffsetMs': str(max(0, at_ms))})
        self.before_request()
        self.requests += 1
        data = self.ie._download_json(self.api_url, self.vid, note=False, data=json.dumps(payload).encode(), headers=self.headers)
        page = unpack(data)
        self.seek_token = page['tokens'].get('seek') or self.seek_token
        return page

    def seek(self, at_ms):
        if self.first is None:
            self.open()
        end = self.first['end_ms']
        if end is not None and at_ms <= end:
            self.current = self.first
        elif not self.seek_token:
            raise RuntimeError('No seek token returned; refusing full sequential download')
        else:
            self.current = self.request(self.seek_token, at_ms)
        return self.current

    def next(self):
        if self.current is None:
            raise RuntimeError('Seek before requesting the next page')
        token = self.current['tokens'].get('next')
        end = self.current['end_ms']
        if not token or end is None:
            raise RuntimeError('No usable next-page continuation')
        self.current = self.request(token, max(0, end - 5000))
        return self.current


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('video')
    p.add_argument('--at', action='append', default=[], help='Seconds or HH:MM:SS; repeat to test several seeks')
    p.add_argument('--next', type=int, default=0, help='Extra pages after each seek (0–10)')
    p.add_argument('--cookies', help='Netscape-format cookie file (optional)')
    p.add_argument('--json', action='store_true', help='One JSON result per page, no tokens')
    a = p.parse_args()
    if not 0 <= a.next <= 10:
        p.error('--next must be between 0 and 10')
    try:
        vid = video_id(a.video)
        positions = [seconds(v) for v in (a.at or ['0'])]
        import yt_dlp
        from yt_dlp.extractor.youtube import YoutubeBaseInfoExtractor
        opts = {'quiet': True, 'no_warnings': True, 'socket_timeout': 20, 'retries': 0, 'extractor_retries': 0}
        if a.cookies:
            opts['cookiefile'] = a.cookies
        with yt_dlp.YoutubeDL(opts) as ydl:
            client = Replay(YoutubeBaseInfoExtractor(ydl), vid)
            start = time.monotonic()
            first = client.open()
            print(f'Opened in {time.monotonic()-start:.2f}s; seek token: {bool(client.seek_token)}', file=sys.stderr)
            for position in positions:
                seen = set()
                for page_no in range(a.next + 1):
                    start, before = time.monotonic(), client.requests
                    page = client.seek(position) if page_no == 0 else client.next()
                    result = {k: v for k, v in page.items() if k != 'tokens'}
                    result['items'] = [m for m in page['items'] if m['id'] not in seen]
                    seen.update(m['id'] for m in result['items'])
                    result.update(requested_ms=position, page=page_no, elapsed_s=round(time.monotonic()-start, 3), requests=client.requests-before, has_next=bool(page['tokens'].get('next')), has_seek=bool(client.seek_token))
                    if a.json:
                        print(json.dumps(result, ensure_ascii=False), flush=True)
                    else:
                        print(f"\nRequested {position/1000:g}s | returned {page['first_ms']}..{page['end_ms']} ms | {result['requests']} request(s) | {result['elapsed_s']}s", flush=True)
                        for m in result['items']:
                            print(f"{m['offset_ms']/1000:9.3f} {m['author']}: {m['message']}")
                    if not result['has_next'] or page['end_ms'] is None:
                        break
    except Exception as exc:
        print(f'Chat replay failed: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
