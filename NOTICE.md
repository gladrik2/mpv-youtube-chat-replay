# Attribution and licensing

The plugin source is provided under the GNU Affero General Public License,
version 3 only (AGPL-3.0-only); see [LICENSE](LICENSE). Upstream rights and
notices are retained. New contributions are offered under that license to the
extent copyright subsists in them. The separate font-derived data file described
below is under OFL-1.1, not AGPL.

## HORDE

- Upstream: https://github.com/jm-connell/horde (jm-connell and contributors).
- License: AGPL-3.0; upstream license is identical to this project's `LICENSE`.
- Design reference: https://jm-connell.github.io/horde/adr/0036-chat-replay-read-around-the-position/.
- Relevant implementation: `backend/app/services/chat_replay/youtube.py`,
  `parse.py`, and `service.py`.
- Adapted in December 2026 into `chat_replay.py`, using a persistent yt-dlp
  extractor, a compact parser, standalone CLI, and a separate file-IPC worker.
  No HORDE server, web UI or database code is distributed here.
- Upstream copyright belongs to its respective contributors. See upstream
  repository history. The source of this adaptation, including build/run
  instructions and tests, is provided here. If distributing changes, retain
  the applicable notices and provide corresponding source under the AGPL.

## BanchouBoo/mpv-youtube-chat

- Upstream: https://github.com/BanchouBoo/mpv-youtube-chat.
- Copyright (c) 2022 Boo. MIT license; full notice in
  [LICENSES/MIT-Boo.txt](LICENSES/MIT-Boo.txt).
- Inspiration for the mpv ASS overlay and chat presentation. The renderer in
  this project uses a different implementation and a streaming backend rather
  than downloading and parsing a complete replay. The MIT notice is retained
  as a precaution in light of the upstream source consulted during development.

## Arimo advance-width data

- Upstream: https://github.com/googlefonts/arimo. The exact numeric data matches
  Arimo Regular/Bold version 1.33 (Debian `fonts-croscore`), with embedded
  copyright `Copyright 2010 Google Inc. All Rights Reserved.` and SIL Open Font
  License 1.1.
- `font_metrics.lua` contains only the advance widths of printable ASCII
  characters, rounded to thousandths of an em. This data is separately marked
  OFL-1.1 as a conservative measure. See [LICENSES/OFL-Arimo.txt](LICENSES/OFL-Arimo.txt).
  No font software binaries, glyph outlines, or Arial font files are included.
- The plugin requests Arial at rendering time; mpv/libass may substitute a
  locally installed font. No endorsement by any font author is implied.

## Runtime dependencies (not bundled)

- [yt-dlp](https://github.com/yt-dlp/yt-dlp): upstream source under the Unlicense;
  notice in [LICENSES/Unlicense-yt-dlp.txt](LICENSES/Unlicense-yt-dlp.txt).
  Installed separately, with its own third-party dependency licenses.
- [mpv](https://github.com/mpv-player/mpv): normally GPL-2.0-or-later, or
  LGPL-2.1-or-later depending on build. Installed separately; its Lua scripting
  API is used, but mpv binaries/source are not bundled.
- Python, Lua, libass and other components supplied by the user's environment
  retain their own licenses. This repository does not redistribute them.

No original livestream chat archives, real chat test samples, cookies,
credentials, video recordings, user screenshots or font binaries are included.

### Reproducing the advance-width data

Given locally installed Arimo 1.33 regular and bold fonts, the data can be
recomputed with `fontTools.ttLib.TTFont`: for each Unicode code point 32–126,
look up the glyph using `getBestCmap()`, read its advance from the `hmtx`
table, multiply by 1000 and divide by `head.unitsPerEm`, then round to the
nearest integer. FontTools is only needed to regenerate the table, not to run
the plugin. The two existing arrays match that calculation exactly.

## Twitch VOD replay

The Twitch backend is adapted from this project's independently written AGPL-3.0-only standalone probe. Public protocol references (not bundled implementations or dependencies):

- https://github.com/ihabunek/twitch-dl/blob/master/twitchdl/twitch.py — persisted operation name, query hash and variables.
- https://github.com/lay295/TwitchDownloader/blob/master/TwitchDownloaderCore/TwitchHelper.cs — public web application identifier and endpoint.
- https://github.com/Peter3324w/slipstream#chat-replay — reported offset-page overlap and request sizes.

No Twitch credentials or real chat fixtures are distributed.

### Experimental timestamp synchronization

Independent implementation of the timestamp-comparison idea in TwitchDownloader PRs [#1347](https://github.com/lay295/TwitchDownloader/pull/1347) and [#1342](https://github.com/lay295/TwitchDownloader/pull/1342). The new code uses multi-message agreement, bounded opt-in correction and inverse seek mapping; no C# source is copied. The video metadata fields are documented by the public protocol implementations cited above.
