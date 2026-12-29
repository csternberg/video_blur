# CLAUDE.md

Context for Claude Code (or any future assistant) working in this repo.
Read this before making changes — several parts of `blur_video.py` encode
hard-won fixes for non-obvious ffmpeg behavior, and it's easy to
accidentally regress them while refactoring.

## What this project is

`blur_video.py` is a single-file Python CLI that wraps `ffmpeg` to
obscure (blur/pixelate/median/solid-fill) a rectangular region — or the
whole frame — of one or more MP4 files. It supports time-windowed
effects, soft-edge feathering, a batch parameter-file mode for applying
several passes to every file, a short test-clip preview mode, dry-run,
and per-file error handling that skips problems instead of aborting a
whole batch.

User-facing docs live in `README.md` (quick start) and `blur_video.1`
(the full man page — the authoritative reference for every switch,
the parameter-file format, exit codes, and caveats). Keep both in sync
with the code; the man page in particular should be treated as the
spec, not an afterthought.

## Architecture at a glance

- **CLI**: `argparse`, with a custom `-H`/`-h` help (`add_help=False`)
  and `allow_abbrev=False` (needed so `-D` never gets ambiguously
  matched against `-DX`/`-DY`).
- **Prerequisites**: `ensure_module()` auto-`pip install`s
  `opencv-python` (video probing) and `imageio-ffmpeg` (bundles a
  portable ffmpeg binary) on demand. Dry-run mode (`-N`) never probes a
  video at all, so it doesn't need `opencv-python` — don't add a probe
  call to the dry-run path without checking that constraint still holds.
- **File discovery**: `-F` (glob) / `-R` (recursive walk) / `-C`
  (cwd only), common video extensions (`VIDEO_EXTS`), case-insensitive.
- **Effects**: `effect_params()` computes a scale-independent "intensity"
  (sigma / radius / block size / fill color) from the *original* box
  size; `effect_filter_string()` turns that into a concrete ffmpeg
  filter expression for a *given* crop size — which differs between the
  plain case (the box itself) and the feathered case (the box grown by
  the fade width). Keep this split intact: don't compute filter strings
  directly from the original box size, or feathered passes will use the
  wrong dimensions for pixelation's scale targets and solid fill's
  drawbox size.
- **Region resolution**: `-A` (whole frame) is represented internally as
  `region = None` and substituted to `(0, 0, width, height)` at
  filter-build time in `build_blur_args()`. Every pass — including
  whole-frame — goes through the identical
  crop → effect → [feather blend] → overlay pipeline. There is
  deliberately no separate "-vf" fast path anymore; it was removed
  because relying on every effect filter (`scale`, `boxblur`, `median`)
  supporting ffmpeg's `enable` timeline option directly was an
  unnecessary risk, whereas `overlay`'s `enable` is used everywhere and
  well-tested. Don't reintroduce a fast path without re-verifying
  timeline support per filter.
- **Feathering** (`-D`, or the per-line `D` field under `-I`):
  `attach_feather()` computes a grown crop plus a soft rectangular mask
  (built from `color` + `drawbox` + `boxblur`, blended via
  `maskedmerge`). This is the most fragile part of the codebase — see
  "Known ffmpeg gotchas" below before touching it.
- **Batch mode** (`-I`): `load_param_file()` parses and fully validates
  an 8-field-per-line file (`X;DX;Y;DY;M;D;S;E`) *before* any file is
  opened or any output written, so a malformed line aborts immediately
  with a specific line number rather than failing partway through a
  batch. All passes for one input file are chained into a single
  `filter_complex`/encode, not multiple sequential re-encodes.
- **Test mode** (`-T`): without `-I`, one original + one blurred 5s
  clip. With `-I`, one original + one blurred clip *per line*, each
  anchored at **that line's own `S`** (not a shared start time) so the
  preview shows the actual moment in the video where that pass applies.
  This was a deliberate correction during development — an earlier
  version anchored all previews at a single shared start time, which
  was wrong.
- **ffmpeg execution**: `run_ffmpeg()` streams `-progress pipe:1` for the
  live percent-complete indicator, and `run_ffmpeg_for_output()` wraps
  it to silently delete the output file on any failure or Ctrl-C
  (`except BaseException`, so `KeyboardInterrupt` is caught here too).
  All ffmpeg subprocess calls go through these two functions — don't
  add an ad hoc `subprocess.Popen` call for ffmpeg elsewhere.

## Known ffmpeg gotchas fixed here (do not regress these)

1. **stdout/stderr pipe deadlock.** Never open `stdout=PIPE` and
   `stderr=PIPE` as two separate pipes while only reading one. ffmpeg
   fills the unread pipe's OS buffer and blocks on it, which freezes
   the *entire* process — the output file stops growing and even
   Ctrl-C can't cleanly unstick it, because ffmpeg itself is wedged.
   This exact bug shipped once and was reported as "the script hangs
   and won't respond to Ctrl-C." Fix in place:
   `stderr=subprocess.STDOUT`, a single continuously-drained pipe.

2. **`maskedmerge` + an infinite-duration `color` source hangs forever.**
   The feather mask is built from `color=c=black:s=WxH[...]`. The
   `color` source filter defaults to infinite duration, and
   `maskedmerge` waits for *every* input to finish before it will
   finish itself. Always give the color source an explicit `:d=<secs>`
   (the code uses `max(duration, pass_end, 0.1)`). Confirmed by direct
   testing: without this, ffmpeg runs indefinitely with zero output.

3. **A filter-pad label used as input to two different filters directly
   is rejected** by (at least) ffmpeg 7.0.2 — and the resulting error
   message is misleading (`Invalid stream specifier: <label>`, which
   looks like a `-map` problem but isn't). Always explicit `split` a
   crop's output before feeding it to two downstream filters (used
   where the feathered crop feeds both the effect and the mask-merge).

4. **`boxblur`'s chroma-plane radius limit is roughly half the
   luma-plane limit** (chroma is half-resolution under standard 4:2:0
   subsampling, which is what virtually all real MP4s use). Passing one
   shared radius that's valid for luma can be silently rejected on
   chroma with `Invalid chroma_param radius value N, must be >= 0 and
   <= M`. Always build box blur filter strings through `boxblur_expr()`,
   which computes and clamps `luma_radius` and `chroma_radius`
   independently — never call `boxblur=` directly with one shared value.

5. **ffmpeg's own `-progress` machine-readable output can flood a naive
   "last N lines" error buffer**, burying the real error under a final
   block of `key=N/A` lines (`out_time_us=N/A`, `speed=N/A`, etc.).
   `_is_progress_line()` filters these known keys out of the rolling
   error-tail buffer (`run_ffmpeg`'s `tail` deque) so genuine
   diagnostics survive to be shown to the user. If you add new
   `-progress`-driven parsing, extend `_PROGRESS_KEYS` rather than
   assuming the tail buffer is clean.

## How this was tested during development

There is no automated test suite yet. Verification was done manually:

- `python3 -m py_compile blur_video.py` for a fast syntax check after
  every edit — cheap, do this first, always.
- A small synthetic test video generated with ffmpeg's own `testsrc` +
  `sine` sources (has both video and audio, and produces verbose
  libx264 log output — deliberately, since verbose logging is exactly
  what originally triggered the pipe-deadlock bug above).
- Every manual test run was wrapped in `timeout N` — given the history
  of genuine hangs in this codebase, **never invoke this script during
  development without a timeout guard**, or a regression can stall a
  whole session.
- Each of the five modes (G/P/B/M/S) tested individually, each combined
  with feathering, whole-frame (`-A`), the `-I` batch file (including
  per-line `M`/`D`), and `-T` combined with `-I`.
- Rejection paths tested explicitly: `-D` with `-A`, `-A` with `-I`, and
  an invalid `-M` mode letter.

If you add a real test suite, prioritize (in this order): the
`run_ffmpeg` pipe-handling path (hardest to get right, easiest to
silently break), `boxblur_expr()` at extreme strengths on small regions,
and `load_param_file()`'s line-validation error messages.

## Style / conventions

- Single-file script, stdlib `argparse`, no external CLI framework —
  keep it that way unless there's a strong reason to split it up.
- Per-file errors are caught, logged to `blur_errors.log` (created
  lazily via `LazyFileHandler` — only on the *first* real error, so a
  clean run leaves no log file behind), and the run continues to the
  next file. `KeyboardInterrupt` is explicitly re-raised past this
  per-file `except Exception` so Ctrl-C aborts the whole run rather than
  just skipping the current file.
- Output filenames never overwrite: `unique_output_path()` appends
  `_00`, `_01`, ... until a name is free.

## Companion tool: framerect.py (same repo since 1.1.0; both scripts 1.2.0)

`framerect.py` (single file, same folder) lets the user mark rectangles on video frames with the
mouse and writes them as a `-I` parameter file; with `b` (single video) it runs
`blur_video.py -I <list>` itself. Both scripts stay standalone single files; the **shared format**
is the contract between them and must be changed in both places (plus README and man page):

    [FILE;]X;DX;Y;DY;M;D;S;E[;T]

- `FILE` optional, detected by the first field not being a whole number; relative to cwd. Lines with
  FILE apply only to that file; without it to every matched file (legacy). With FILE on every line,
  `-F/-R/-C` may be omitted (files come from the list: `files_named_in()`, `passes_for_file()`).
- `T` = frame time written by framerect. It does not affect blurring; with `-I list -T` it is where each
  line's 5 s sample clip starts (T, else S, else 0). `resolve_passes()` must carry `"t"` through
  (it once dropped it, so the samples always started at 0).
- List-file extras (blur_video only; framerect neither reads nor writes them): `#` comment, `-` ignored line,
  `--` ... `--` ignored block (unclosed = warning, rest ignored), `#Switches -M G70 -D 6 -S 5 -E 10`
  = defaults for blank M/D/S/E of following lines until the next `#Switches` (replaces fully; non-blank
  line fields win). See `load_param_file()` / `parse_switches_line()`; keep man page, README, docstring in sync.
- framerect writes `FILE;x;dx;y;dy;M;D;;;t` (`format_line()`); M/D come from `-m/-d`, S/E blank.
- Video extensions are shared by decision: `.mp4 .mov .mkv .avi .m4v .wmv .webm`
  (`VIDEO_EXTS` in both). blur_video always encodes H.264, so `.wmv`/`.webm` sources get an `.mp4`
  output (`OUTPUT_EXT_MAP`).

framerect design notes: custom OpenCV window (`Viewer`), no `selectROI`; window = name/path bar on top + video area (black padding so
the bars always fit; video centred, `pad_l`/`pad_t`) + status bar below, so nothing overlays the frame
(mouse x/y are shifted by `pad_l`, `BANNER_H + pad_t`; clicks outside the video are ignored); case-insensitive switches via
`normalize_argv()`; coordinates always in original-frame pixels; records buffered per video and committed on `n`/`p`/`b` (kept in `results`, keyed by video index; the
`-o` file is rewritten in full each time, stdout output is printed at the end); `p` goes back to the previous
openable video and restores its rectangles; `s` discards; Esc/c stops and discards the current video's unsaved ones; zoom `z`/`x`/`0`/wheel
keeps the point under the mouse fixed, pan with right/middle-drag or `ijkl`; time with Left/Right (1 s) and
`,`/`.` (1 frame). Tested headlessly only (monkeypatched `cv2.imshow/waitKeyEx/setMouseCallback` on
generated MJPG .avi files); the real window should be checked by hand after drawing/zoom changes.

## Docs map

- `README.md`: the whole suite (blur_video switches, list-file format summary, framerect switches/keys).
- `blur_video.1` (blur_video.py), `blur_video.5` (list-file format, the spec), `framerect.1`.
- `examples/`: `passes.txt` (no FILE), `framerect_output.txt` (FILE+T), `advanced.txt` (comments, `-`, `--`, `#Switches`).
- Any change to the list format or a switch means: code docstring/help, man page(s), README, examples.
- Switches of both scripts are case-insensitive (`normalize_argv()` in each; blur_video upper-cases `-x`
  style switches, lower-cases `--long` ones).

## Status (2026-12-29)

- Done and tested (dry runs, one real ffmpeg run, headless simulated framerect sessions): blur_video 1.1.0
  list format `[FILE;]X;DX;Y;DY;M;D;S;E[;T]`, files named in the list, common video extensions,
  `#` / `-` / `--` ... `--` / `#Switches` list-file rules; framerect 1.1.0 (multi-video `-c/-r`, `-o/-w`,
  `-m/-d`, zoom/pan, time stepping, banner, `b` hand-off to blur_video).
- The user tested the real framerect window and the blur hand-off by hand (2026-12-29) and reported
  that it works; pushed as c2bba3c. Afterwards (1.2.0): `-T` sample clips start
  at the line's T, case-insensitive blur_video switches, framerect step size keys `1`-`9`,`0` (N seconds /
  N frames; zoom-fit moved from `0` to `f`), new man pages, README rewrite, new examples, framerect bars outside the video (black padding), `p` = previous video.
  Verified headlessly only (simulated keys/mouse and rendered frames); hand-test the real window after changes.
- Decisions to keep: with `-I`, command-line `-M/-D/-S/-E/-X/-Y/-DX/-DY` stay ignored (a bare `#Switches`
  resets to built-ins G50 / no fade / 0 / end of video, not to the command line); `#Switches` is
  blur_video-only, framerect keeps writing per-line M/D from `-m/-d`; `T` is parsed but ignored.
- The old `Spotfind` folder (`C:\Users\stage\Documents\repos\Spotfind`) is the superseded v1.0.0 copy plus the
  user's notes file `framerect.txt`; deletable.

## Open items / possible future work

- Processing is strictly sequential — no parallelism across files.
- No automated tests (see above).
- framerect: `--frame N` as alternative to `--time`; optional S/E columns; ffmpeg `crop=` output.
