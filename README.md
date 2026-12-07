# mpv YouTube Chat Replay

> Experimental release (v0.3.0). Linux-first; contributions and bug reports welcome.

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

If that directory already contains an older non-Git version, move it outside the scripts directory before cloning. If it is already a clone of this repository, use `git -C ~/.config/mpv/scripts/mpv-youtube-chat pull --ff-only` to update.

Remove or edit any old `~/.config/mpv/script-opts/mpv-youtube-chat.conf` that sets `auto_load=yes`, `font_size=22`, `lines=8`, `linger=40` or `poll=0.2` if you want the new defaults. Back up custom settings first. Disable competing chat scripts. Then:

```sh
mpv --msg-level=mpv_youtube_chat=v --start=3600 'https://www.youtube.com/watch?v=VIDEO_ID'
```

Press **Ctrl+j** to show/hide chat. Each newly opened video starts with chat off unless `auto_load=yes` is configured. The existing worker is not restarted on normal hide/show. `input.conf` can bind another key with `script-binding mpv_youtube_chat/youtube-chat-toggle`, or set `toggle_key` below. This is a separate binding from mpv's normal subtitle visibility toggle, so other subtitles remain independent.

## Default overlay

The overlay uses Arial 23, bold colored names, 29-pixel line spacing, a 420×320 rounded panel, a thin text outline, off-white text, 170 ms upward scrolling and a 1920×1080 reference canvas. Usernames receive stable colors, and the panel is placed 36 units from the top and right. The dark panel defaults to 15% opacity. The newest message enters from below and older lines scroll upward; the latest ten wrapped lines remain until displaced by new chat. The overlay uses Arial-compatible ASCII advance widths calibrated for libass, with approximate widths for other characters and clips the text to the panel. It is relative to the mpv OSD canvas rather than the encoded video itself; very nonstandard window aspect ratios may differ from ordinary ASS subtitle placement.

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
poll=0.033
max_history=30000
```

- `background_opacity`: 0 = no panel, 0.15 = subtle, 0.73 = dark panel, 1 = opaque.
- Layout values are on the 1920×1080 reference canvas. Increase font/line height together for larger chat. `lines` counts wrapped lines. `scroll_ms=0` disables animation. `linger=0` keeps old lines until displaced; a positive value expires messages after that many video seconds.
- `wrap_scale`: adjusts measured text width without changing font size. Default 1.0; use 0.97 for slightly later wrapping or 1.05 for earlier wrapping if your local font differs.
- `lookback` and `prefetch` are video seconds. `poll` is the active rendering timer interval in real seconds.
- The old `x`, `y`, and `wrap_chars` options are accepted but ignored; margins and panel width replace them.

## Visibility and network behavior

| State | Behavior |
|---|---|
| New video, off | No chat worker or chat API requests. |
| First enable | Start worker, initialize YouTube replay client, seek near current position. |
| Enabled | Render from the timestamped buffer and prefetch when needed. |
| Hide | Clear overlay, stop timer, retain current buffer, continuation tokens, and worker. |
| Hidden | No new chat requests are scheduled. The worker checks an enable marker before starting each high-level YouTube HTTP operation. A request already in progress may finish; its result is not merged into the Lua cache until chat is re-enabled. |
| Resume within buffer | Display cached chat immediately; no new seek. Prefetch if needed. |
| Resume outside buffer | Request new playback region; distant seeks replace the old buffer. |
| Close/change video | Tear down worker and session. |

The marker gates only this plugin's chat requests, not mpv's own video streaming. The worker remains idle while hidden. An HTTP operation that has already started is not forcibly interrupted, and there is a small race between checking the marker and starting a request. If the worker fails, disable/re-enable to retry (avoid immediate retries on rate limits).

## Limits and testing

The cache is in memory and holds a single contiguous playback window, with a soft message cap. It is not a persistent disk cache. Coverage is inferred from chat timestamps; sparse or irregular pages may temporarily leave gaps. Chat actions such as deletions, moderation and emoji images are not rendered. Top Chat vs unfiltered Live Chat is not yet selectable. yt-dlp's private APIs may change. Actual mpv playback with this revision has not been tested by the author; the original replay client was tested on a real YouTube video and earlier overlay versions were tested in mpv.

```sh
python3 -m unittest -v
lua test_overlay.lua
```

Python tests mock YouTube networking, including hiding between HTTP calls and preserving a single client through repeated requests. Lua tests mock mpv and cover default-off behavior, rendering, scroll timing, seeking, hidden-state gating, resuming from cache, pending responses and cleanup. Earlier generated ASS drawing events were also checked with FFmpeg/libass. Test fixtures in this repository are synthetic.

## Privacy and service limits

The worker contacts YouTube only for chat when enabled (an in-flight request can
finish after hiding). Playback itself still uses mpv's normal networking. Chat
messages are held in memory and briefly exchanged through a private temporary
session directory. Session files are removed on normal teardown; a crash may
leave temporary files behind. Optional cookies are sensitive: never commit them,
share them in issue reports, or paste them into public logs. Use chat replay only
for videos you are authorized to access, respect YouTube's applicable terms and
rate limits, and do not use this tool to evade access restrictions. An open-source
license grants rights to the code, not to YouTube's services or chat content.

## License and credits

AGPL-3.0-only for the plugin source; separate font advance-width data is OFL-1.1.
See [LICENSE](LICENSE) and [NOTICE.md](NOTICE.md) for upstream acknowledgments,
license details and the notices for HORDE, BanchouBoo/mpv-youtube-chat, Arimo and
yt-dlp. This is an independent project, not affiliated with YouTube, mpv or the
upstream projects.
