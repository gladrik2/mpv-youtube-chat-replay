#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Twitch VOD chat replay client. Standard library only."""
import json
import math
import re
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

# Public web application identifier, not an OAuth token. See NOTICE.md.
ENDPOINT = 'https://gql.twitch.tv/gql'
CLIENT_ID = 'kimne78kx3ncx6brgo4mv6wki5h1ko'
OPERATION = 'VideoCommentsByOffsetOrCursor'
QUERY_HASH = 'b70a3591ff0f4e0313d126c6a1502d79a1c02baebb288227c582044aa76adf6a'
MAX_OFFSET = 2**31 - 1


class ReplayError(Exception):
    pass


class CommentsServiceError(ReplayError):
    """Twitch's generic comments service error; not necessarily end of replay."""
    error_kind = 'twitch_comments_service'


def video_id(value):
    value = value.strip()
    if re.fullmatch(r'[0-9]{1,20}', value):
        return value
    u = urlsplit(value)
    if u.scheme in ('http', 'https') and u.hostname in ('twitch.tv', 'www.twitch.tv', 'm.twitch.tv'):
        m = re.fullmatch(r'/videos/([0-9]{1,20})/?', u.path)
        if m:
            return m[1]
    raise ValueError('Use a numeric VOD ID or https://www.twitch.tv/videos/ID (not a live channel or clip)')


def payload(vod, seconds):
    return {'operationName': OPERATION,
            'variables': {'videoID': vod, 'contentOffsetSeconds': seconds},
            'extensions': {'persistedQuery': {'version': 1, 'sha256Hash': QUERY_HASH}}}


def request_page(body, *, timeout=15, client_id=CLIENT_ID):
    req = Request(ENDPOINT, data=json.dumps(body).encode('utf-8'), method='POST',
                  headers={'Client-ID': client_id, 'Content-Type': 'application/json',
                           'Accept': 'application/json', 'User-Agent': 'mpv-chat-replay-probe/0.1'})
    try:
        with urlopen(req, timeout=timeout) as response:
            raw = response.read(4*1024*1024+1)
    except HTTPError as e:
        if e.code in (401, 403, 429):
            after = e.headers.get('Retry-After') if e.headers else None
            raise ReplayError(f'HTTP {e.code}: access denied or rate limited; stopping.' +
                              (f' Retry-After: {after}' if after else '')) from None
        raise ReplayError(f'HTTP {e.code}; stopping without retry') from None
    except (URLError, TimeoutError, OSError) as e:
        raise ReplayError(f'Network request failed: {e}') from None
    if len(raw) > 4*1024*1024:
        raise ReplayError('Response exceeds 4 MiB safety limit')
    try:
        return json.loads(raw), len(raw)
    except (UnicodeError, ValueError):
        raise ReplayError('Twitch returned invalid JSON') from None


@dataclass
class Page:
    requested_s: int
    items: list
    first_ms: int | None
    end_ms: int | None
    has_next: bool
    raw_count: int
    duplicate_count: int
    reordered: bool
    warnings: list
    elapsed_s: float = 0
    response_bytes: int = 0
    creation_samples: list = field(default_factory=list)


def parse_page(result, requested_s):
    if isinstance(result, list) and len(result) == 1:
        result = result[0]
    if not isinstance(result, dict):
        raise ReplayError('Unexpected GraphQL response')
    if result.get('errors') or result.get('error'):
        errors = result.get('errors') or result.get('error')
        error_type = ReplayError
        if (not result.get('error') and isinstance(errors, list) and len(errors) == 1
                and isinstance(errors[0], dict)
                and errors[0].get('message') == 'service error'
                and errors[0].get('path') == ['video', 'comments']
                and not errors[0].get('extensions')):
            error_type = CommentsServiceError
        raise error_type('GraphQL error; stopping: '+json.dumps(errors, ensure_ascii=False)[:1000])
    data = result.get('data')
    video = data.get('video') if isinstance(data, dict) else None
    if not isinstance(video, dict):
        raise ReplayError('VOD not available (expired, restricted, nonexistent, or missing data)')
    comments = video.get('comments')
    if not isinstance(comments, dict):
        raise ReplayError('Chat unavailable or empty API response; not treating this as end of replay')
    edges, info = comments.get('edges'), comments.get('pageInfo')
    if not isinstance(edges, list) or not isinstance(info, dict) or type(info.get('hasNextPage')) is not bool:
        raise ReplayError('Unexpected comments schema or missing pagination status')
    has_next = info['hasNextPage']
    if not edges and has_next:
        raise ReplayError('Empty page with more pages advertised; stopping (possible throttling)')
    items, seen, offsets, warnings, creation_samples = [], set(), [], [], []
    for edge in edges:
        node = edge.get('node') if isinstance(edge, dict) else None
        if not isinstance(node, dict):
            raise ReplayError('Malformed comment node; refusing to silently lose messages')
        key, offset = node.get('id'), node.get('contentOffsetSeconds')
        if not isinstance(key, str) or not key or type(offset) not in (int, float) or not math.isfinite(offset) or not 0 <= offset <= MAX_OFFSET:
            raise ReplayError('Comment missing valid ID or timestamp')
        ms = round(offset*1000)
        offsets.append(ms)
        if key in seen:
            continue
        seen.add(key)
        creation_samples.append((ms, node.get('createdAt')))
        author = node.get('commenter') or {}
        msg = node.get('message') or {}
        if not isinstance(author, dict) or not isinstance(msg, dict):
            raise ReplayError('Malformed commenter or message')
        fragments = msg.get('fragments')
        if not isinstance(fragments, list) or any(not isinstance(f, dict) or not isinstance(f.get('text'), str) for f in fragments):
            raise ReplayError('Missing or malformed text fragments')
        color = msg.get('userColor')
        items.append({'id': key, 'offset_ms': ms,
                      'author': author.get('displayName') or author.get('login') or '[unknown]',
                      'message': ''.join(f['text'] for f in fragments), 'kind': 'text',
                      'color': color if isinstance(color, str) and re.fullmatch(r'#[0-9a-fA-F]{6}', color) else None})
    reordered = offsets != sorted(offsets)
    if reordered:
        warnings.append('Server returned out-of-order offsets; sorted stably by timestamp.')
    if not edges:
        warnings.append('Empty terminal page reported by server; cannot independently verify completeness.')
    items.sort(key=lambda item: item['offset_ms'])
    return Page(requested_s, items, min(offsets, default=None), max(offsets, default=None), has_next,
                len(edges), len(edges)-len(items), reordered, warnings,
                creation_samples=creation_samples)


class Replay:
    """One-page worker backend; Lua owns the deduplicated region cache."""

    def __init__(self, vod, *, transport=None, min_interval=.5, timeout=15, client_id=CLIENT_ID):
        self.vod = video_id(vod)
        self.transport = transport or (lambda body: request_page(body, timeout=timeout, client_id=client_id))
        self.min_interval = max(.5, min_interval)
        self.requests = 0
        self.last_request = None
        self.current = None
        self.seek_token = True  # direct offset seeking needs no token
        self.before_request = lambda: None

    def open(self):
        # Twitch needs no bootstrap HTTP request.
        pass

    def request(self, body):
        if self.last_request is not None:
            time.sleep(max(0, self.min_interval-(time.monotonic()-self.last_request)))
        self.before_request()
        self.last_request = time.monotonic()
        self.requests += 1
        return self.transport(body)

    def fetch(self, seconds):
        if not 0 <= seconds <= MAX_OFFSET:
            raise ReplayError('Offset outside GraphQL Int range')
        raw, size = self.request(payload(self.vod, seconds))
        page = parse_page(raw, seconds)
        page.elapsed_s = round(time.monotonic()-self.last_request, 3)
        page.response_bytes = size
        return page

    def _page(self, page):
        self.current = page
        return dict(items=page.items, first_ms=page.first_ms, end_ms=page.end_ms,
                    warnings=page.warnings, tokens={'next': True} if page.has_next else {})

    def seek(self, at_ms):
        return self._page(self.fetch(at_ms // 1000))

    def next(self):
        prev = self.current
        if prev is None or not prev.has_next or prev.end_ms is None:
            raise ReplayError('No usable next Twitch page')
        page = self.fetch(prev.end_ms // 1000)
        if page.has_next and (page.end_ms is None or page.end_ms <= prev.end_ms):
            # Preserve the newly returned rows, but stop rather than skip the
            # boundary second or repeatedly request a stalled page.
            page.warnings.append('Twitch pagination stalled; chat completeness uncertain. Toggle chat to retry.')
            result = self._page(page)
            result['stalled'] = True
            return result
        if page.first_ms is not None and page.first_ms > prev.end_ms:
            page.warnings.append('No timestamp overlap with prior page; gap or sparse chat possible.')
        return self._page(page)
