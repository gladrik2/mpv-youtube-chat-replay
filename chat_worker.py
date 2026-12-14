#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Persistent, local file-IPC worker for mpv. No listening network socket."""
import argparse
import json
import os
from pathlib import Path
import time
from urllib.parse import urlsplit

from chat_replay import Replay, video_id


def atomic_json(path, obj):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding='utf-8')
    os.replace(tmp, path)


def execute(client, request):
    mode = request['mode']
    at = request['at_ms']
    if not isinstance(at, int) or not 0 <= at <= 10**11:
        raise ValueError('Invalid playback position')
    before = client.requests
    start = time.monotonic()
    if mode == 'seek':
        page = client.seek(at)
    elif mode == 'next':
        page = client.next()
    else:
        raise ValueError('Unknown request mode')
    return {**{k: v for k, v in page.items() if k != 'tokens'},
            'id': request['id'], 'mode': mode, 'at_ms': at,
            'has_next': bool(page['tokens'].get('next')),
            'has_seek': bool(client.seek_token),
            'requests': client.requests - before,
            'elapsed_s': round(time.monotonic() - start, 3)}


def serve(directory, make_client, idle_sleep=.1):
    directory = Path(directory)
    last = None
    client = None
    gate = directory / 'enabled'

    def wait_enabled():
        # Keep the initialized replay client, but do not start further network
        # operations until mpv shows chat again. An in-flight HTTP call may finish.
        while directory.is_dir():
            if gate.is_file():
                return
            time.sleep(idle_sleep)
        raise InterruptedError('Chat session closed')

    while directory.is_dir():
        if not gate.is_file():
            time.sleep(idle_sleep)
            continue
        try:
            req = json.loads((directory / 'request.json').read_text(encoding='utf-8'))
        except (FileNotFoundError, ValueError):
            time.sleep(idle_sleep)
            continue
        if req.get('id') == last:
            time.sleep(idle_sleep)
            continue
        last = req.get('id')
        try:
            if client is None:
                client = make_client()
                client.before_request = wait_enabled
                client.open()
            wait_enabled()
            result = execute(client, req)
        except InterruptedError:
            return
        except Exception as exc:
            # Do not repeatedly hit the service on failures or rate limits.
            result = {'id': last, 'error': str(exc)}
            kind = getattr(exc, 'error_kind', None)
            if kind is not None:
                result['error_kind'] = kind
        try:
            atomic_json(directory / 'response.json', result)
        except FileNotFoundError:
            return  # mpv closed the session during the request


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('video')
    p.add_argument('directory')
    p.add_argument('--cookies')
    p.add_argument('--twitch-sync', choices=('off', 'diagnose', 'auto'), default='off')
    args = p.parse_args()
    if urlsplit(args.video).hostname in ('twitch.tv', 'www.twitch.tv', 'm.twitch.tv'):
        if args.twitch_sync == 'off':
            from twitch_replay import Replay as TwitchReplay
            serve(args.directory, lambda: TwitchReplay(args.video))
        else:
            from twitch_sync import SynchronizedReplay
            serve(args.directory, lambda: SynchronizedReplay(args.video, sync_mode=args.twitch_sync))
        return
    import yt_dlp
    from yt_dlp.extractor.youtube import YoutubeBaseInfoExtractor
    opts = {'quiet': True, 'no_warnings': True, 'socket_timeout': 15,
            'retries': 0, 'extractor_retries': 0}
    if args.cookies:
        opts['cookiefile'] = args.cookies
    with yt_dlp.YoutubeDL(opts) as ydl:
        serve(args.directory, lambda: Replay(YoutubeBaseInfoExtractor(ydl), video_id(args.video)))


if __name__ == '__main__':
    main()
