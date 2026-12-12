# SPDX-License-Identifier: AGPL-3.0-only
"""Experimental, conservative wall-clock correction for Twitch VOD replay."""
from datetime import datetime
from statistics import median

from twitch_replay import Replay, ReplayError, MAX_OFFSET


def utc_ms(value):
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if stamp.tzinfo is None or stamp.utcoffset() is None:
            return None
        return round(stamp.timestamp() * 1000)
    except (ValueError, OverflowError, OSError):
        return None


def estimate(video_created_at, samples):
    """Return (signed estimate in ms or None, diagnostic). Samples are unique IDs."""
    start = utc_ms(video_created_at)
    if start is None:
        return None, 'missing or invalid VOD creation time'
    residuals = []
    for raw_ms, created_at in samples:
        wall = utc_ms(created_at)
        if wall is not None:
            residuals.append((raw_ms, raw_ms - (wall - start)))
    if len(residuals) < 5:
        return None, f'only {len(residuals)} usable messages; need at least 5'
    center = median(r for _, r in residuals)
    agreeing = [(raw, r) for raw, r in residuals if abs(r - center) <= 2000]
    if len(agreeing) < 5 or len(agreeing) * 5 < len(residuals) * 4:
        return None, 'message timestamps disagree; no stable correction'
    if max(raw for raw, _ in agreeing) - min(raw for raw, _ in agreeing) < 3000:
        return None, 'agreeing messages span less than 3 seconds'
    correction = round(median(r for _, r in agreeing) / 1000) * 1000
    return correction, f'{len(agreeing)}/{len(residuals)} messages agree'


class SynchronizedReplay(Replay):
    def __init__(self, vod, *, sync_mode='off', **kwargs):
        super().__init__(vod, **kwargs)
        if sync_mode not in ('off', 'diagnose', 'auto'):
            raise ValueError('twitch_sync must be off, diagnose, or auto')
        self.sync_mode = sync_mode
        self.calibrated = sync_mode == 'off'
        self.correction_ms = 0

    def _metadata(self):
        # Same throttled, visibility-gated transport as chat requests.
        result, _ = self.request({'query': 'query { video(id: "' + self.vod + '") { createdAt broadcastType } }'})
        if isinstance(result, list) and len(result) == 1:
            result = result[0]
        if isinstance(result, dict) and (result.get('errors') or result.get('error')):
            raise ReplayError('Twitch metadata query failed; try twitch_sync=off (no automatic retries)')
        data = result.get('data') if isinstance(result, dict) else None
        video = data.get('video') if isinstance(data, dict) else None
        return video if isinstance(video, dict) else {}

    def _output(self, page):
        # Never mutate the raw page or pagination cursor.
        out = dict(page)
        for key in ('first_ms', 'end_ms'):
            if out.get(key) is not None:
                out[key] -= self.correction_ms
        out['items'] = [dict(m, offset_ms=m['offset_ms'] - self.correction_ms) for m in page['items']]
        return out

    def seek(self, at_ms):
        if self.calibrated:
            return self._output(super().seek(min(MAX_OFFSET * 1000, at_ms + self.correction_ms)))
        metadata = self._metadata()
        raw = super().seek(at_ms)
        shift, detail = estimate(metadata.get('createdAt'), self.current.creation_samples)
        archive = str(metadata.get('broadcastType', '')).lower() == 'archive'
        if shift is None:
            note = 'Twitch sync: no correction estimate (' + detail + ')'
        else:
            note = f'Twitch sync: estimated raw offset error {shift/1000:+.0f}s ({detail})'
        # Follow the reference's one-sided correction. Bound large shifts because
        # Twitch has also returned wall times with incorrect timezone labeling.
        if self.sync_mode == 'auto' and archive and shift is not None and 5000 <= shift <= 600000:
            self.correction_ms = shift
            raw = super().seek(min(MAX_OFFSET * 1000, at_ms + shift))
            note += f'; applied, chat advanced {shift/1000:.0f}s'
        else:
            note += '; not applied'
            if self.sync_mode == 'auto' and not archive:
                note += ' (not confirmed archive)'
        self.calibrated = True
        out = self._output(raw)
        out['warnings'] = [*raw.get('warnings', []), note]
        return out

    def next(self):
        return self._output(super().next())
