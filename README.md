# mpv YouTube & Twitch Chat Replay

> Experimental release (v0.3.0). Linux-first

Linux prototype for completed, processed YouTube livestreams. Uses mpv's Lua ASS OSD and a persistent Python worker built on yt-dlp. No full chat download, HORDE server, or local HTTP server is needed. Seeking uses the protocol described in [HORDE ADR 0036](https://jm-connell.github.io/horde/adr/0036-chat-replay-read-around-the-position/).

## Install / upgrade

Requires Linux (including `mktemp`), mpv with Lua scripting and Python 3.12 recommended (use a Python version supported by your installed yt-dlp). Install mpv and Python with your distribution package manager. Create a virtual environment if you do not already have one:

```sh
sudo apt install python3-venv
python3 -m venv ~/.venvs/chat-replay
~/.venvs/chat-replay/bin/pip install -U yt-dlp
```

Close mpv. Clone the repository into your scripts directory (use the destination name shown to keep the configuration and key-binding names stable):

```sh
mkdir -p ~/.config/mpv/scripts
git clone https://github.com/gladrik2/mpv-youtube-chat-replay.git ~/.config/mpv/scripts/mpv-youtube-chat
```

Disable competing chat scripts. Then:

```sh
mpv --msg-level=mpv_youtube_chat=v --start=3600 'https://www.youtube.com/watch?v=VIDEO_ID'
```

Press **Ctrl+j** to show/hide chat. Each newly opened video starts with chat off unless `auto_load=yes` is configured. The existing worker is not restarted on normal hide/show. `input.conf` can bind another key with `script-binding mpv_youtube_chat/youtube-chat-toggle`, or set `toggle_key` below. This is a separate binding from mpv's normal subtitle visibility toggle, so other subtitles remain independent.

## Twitch VODs (experimental)

Open a public Twitch VOD in mpv and press **Ctrl+j**, just as for YouTube:

```sh
mpv --start=3600 'https://www.twitch.tv/videos/VIDEO_ID'
```

Twitch chat uses a standard-library Python 3.10+ backend with no additional packages. The existing Python environment and yt-dlp remain necessary for YouTube. Twitch's documented-by-community GraphQL replay operation is unofficial and can fail or change. Live channels, clips and subscriber-only authentication are not supported. The client uses overlapping offset requests, deduplicates IDs in the overlay, and stops if pagination stalls rather than skipping a potentially crowded second. Requests are spaced by at least 0.5 seconds; access errors and rate limits stop retrieval. Real Twitch username colors are used where available; emotes are text only.

### End of replay

If a successful Twitch page reaches within 60 seconds of mpv's reported VOD duration and the next request returns exactly the generic GraphQL comments service error, the overlay treats this as a probable end of chat, retains cached messages, and stops prefetching. A verbose log records the decision. Seeking before the buffered window fetches chat again. This is a heuristic, not a guarantee that the final chat page was complete. Errors elsewhere, unknown duration, rate limits and access errors remain visible.

### Experimental timestamp correction

Twitch may report chat offsets inconsistent with the VOD and message creation times. Inspired by [TwitchDownloader #1347](https://github.com/lay295/TwitchDownloader/pull/1347), this optional mode compares those clocks once per worker session. It takes at least five agreeing unique messages (at least 80% of usable samples, within two seconds of the median, spanning at least three seconds). Only confirmed archives with a positive estimate of 5–600 seconds are corrected automatically. The estimate is rounded to seconds; seek targets are shifted in the opposite direction from displayed timestamps, while pagination retains raw API offsets.

```sh
mpv --script-opts-add=mpv-youtube-chat-twitch_sync=auto 'https://www.twitch.tv/videos/VIDEO_ID'
```

Modes: `off` (default, no additional API calls), `diagnose` (report estimate, no correction), `auto` (apply qualifying positive correction). Look for `Twitch sync:` in the terminal. Opting in adds one metadata request and, if corrected, one extra seek request when chat is first enabled. Requests are gated and throttled as usual. Reopen the VOD to recalibrate. Missing or inconsistent timestamps produce no correction; metadata API errors stop the worker, so reopen with `off` if necessary. Wall-clock timestamps can themselves be wrong (see [TwitchDownloader #1342](https://github.com/lay295/TwitchDownloader/pull/1342)); a consistent estimate is not proof of video synchronization. Negative offsets, highlights, large shifts, missing video segments and mpv clock drift are not automatically corrected. No YouTube behavior changes.

## Configuration

Optional `~/.config/mpv/script-opts/mpv-youtube-chat.conf` (all shown settings are defaults except the example Python path):

```ini
# python=/home/YOUR_USERNAME/.venvs/chat-replay/bin/python
# cookies=/absolute/path/to/cookies.txt
auto_load=no
toggle_key=Ctrl+j
font_name=Arial
font_size=23
lines=10
line_height=29
panel_width=420
padding=14
margin_top=36
margin_right=36
background_opacity=0.15
corner_radius=9
scroll_ms=170
wrap_scale=1.0
linger=0
lookback=60
prefetch=60
twitch_lookback=15
twitch_prefetch=30
twitch_sync=off
poll=0.033
max_history=30000
```

- `background_opacity`: 0 = no panel, 0.15 = subtle, 0.73 = dark panel, 1 = opaque.
- Layout values are on the 1920×1080 reference canvas. Increase font/line height together for larger chat. `lines` counts wrapped lines. `scroll_ms=0` disables animation. `linger=0` keeps old lines until displaced; a positive value expires messages after that many video seconds.
- `wrap_scale`: adjusts measured text width without changing font size. Default 1.0; use 0.97 for slightly later wrapping or 1.05 for earlier wrapping if your local font differs.
- `lookback` and `prefetch` are YouTube video seconds; Twitch uses `twitch_lookback` and `twitch_prefetch` instead. `poll` is the active rendering timer interval in real seconds.
- The old `x`, `y`, and `wrap_chars` options are accepted but ignored; margins and panel width replace them.

## Visibility and network behavior

| State | Behavior |
|---|---|
| New video, off | No chat worker or chat API requests. |
| First enable | Start worker, initialize selected replay client, seek near current position. |
| Enabled | Render from the timestamped buffer and prefetch when needed. |
| Hide | Clear overlay, stop timer, retain current buffer, continuation tokens, and worker. |
| Hidden | No new chat requests are scheduled. The worker checks an enable marker before starting each high-level chat HTTP operation. A request already in progress may finish; its result is not merged into the Lua cache until chat is re-enabled. |
| Resume within buffer | Display cached chat immediately; no new seek. Prefetch if needed. |
| Resume outside buffer | Request new playback region; distant seeks replace the old buffer. |
| Close/change video | Tear down worker and session. |

The marker gates only this plugin's chat requests, not mpv's own video streaming. The worker remains idle while hidden. An HTTP operation that has already started is not forcibly interrupted, and there is a small race between checking the marker and starting a request. If the worker fails, disable/re-enable to retry (avoid immediate retries on rate limits).

## Limits and testing

The cache is in memory and holds a single contiguous playback window, with a soft message cap. It is not a persistent disk cache. Coverage is inferred from chat timestamps; sparse or irregular pages may temporarily leave gaps. Chat actions such as deletions, moderation and emoji images are not rendered. Top Chat vs unfiltered Live Chat is not yet selectable. yt-dlp's private APIs may change.

```sh
python3 -m unittest -v
lua test_overlay.lua
```

Python tests mock YouTube networking, including hiding between HTTP calls and preserving a single client through repeated requests. Lua tests mock mpv and cover default-off behavior, rendering, scroll timing, seeking, hidden-state gating, resuming from cache, pending responses and cleanup. Earlier generated ASS drawing events were also checked with FFmpeg/libass. Test fixtures in this repository are synthetic.

## Privacy and service limits

The worker contacts YouTube or Twitch only for chat when enabled (an in-flight request can
finish after hiding). Playback itself still uses mpv's normal networking. Chat
messages are held in memory and briefly exchanged through a private temporary
session directory. Session files are removed on normal teardown; a crash may
leave temporary files behind. Optional cookies are sensitive: never commit them,
share them in issue reports, or paste them into public logs. Use chat replay only
for videos you are authorized to access, respect the applicable YouTube and Twitch terms and
rate limits, and do not use this tool to evade access restrictions. An open-source
license grants rights to the code, not to either platform's services or chat content.

## License and credits

AGPL-3.0-only for the plugin source; separate font advance-width data is OFL-1.1.
See [LICENSE](LICENSE) and [NOTICE.md](NOTICE.md) for upstream acknowledgments,
license details and the notices for HORDE, BanchouBoo/mpv-youtube-chat, Arimo and
yt-dlp. This is an independent project, not affiliated with YouTube, mpv or the
upstream projects.
