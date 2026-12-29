# blur_video

Obscure a rectangular region (or the entire frame) of one or more videos
(`.mp4 .mov .mkv .avi .m4v .wmv .webm`) — Gaussian blur, pixelation, box blur, a median filter, or a solid
fill — powered by ffmpeg.

## Features

- Region or whole-frame effects, five modes: `G` Gaussian, `P` pixelate,
  `B` box blur, `M` median, `S` solid fill
- Optional soft-edge feathering (`-D`) with a linear falloff at the border
- Time-windowed effects (`-S` / `-E`)
- Batch mode (`-I`): apply several independently-configured passes to
  every matched file from one parameter file, chained into a single encode;
  the list can also name its files (`FILE;...`), so no `-F/-R/-C` is needed
- Companion tool `framerect.py`: mark the rectangles with the mouse and
  write that parameter file for you (see below)
- 5-second test-clip preview (`-T`) before committing to a full run
- Dry-run mode (`-N`)
- Recursive / current-folder / wildcard file selection (`-R` / `-C` / `-F`)
- Installs its own Python prerequisites on first run (`opencv-python`,
  `imageio-ffmpeg` — the latter bundles ffmpeg itself, so no separate
  system ffmpeg install is required)
- Graceful per-file error handling with an on-demand error log
  (`blur_errors.log`, only created if something actually fails)
- Clean Ctrl-C interruption — no partial output files left behind

## Requirements

- Python 3.8+
- Internet access on first run only, so `pip` can fetch `opencv-python`
  and `imageio-ffmpeg` if they aren't already installed. To pre-install:

  ```bash
  pip install -r requirements.txt
  ```

## Quick start

```bash
# Blur a fixed region for the whole video
python blur_video.py -F movie.mp4 -X 100 -Y 50 -DX 300 -DY 200 -M G 70

# Pixelate the whole frame from 10s to 20s
python blur_video.py -F movie.mp4 -A -S 10 -E 20 -M P 90

# Preview a soft-edged box blur before running for real
python blur_video.py -F movie.mp4 -X 100 -Y 50 -DX 300 -DY 200 -M B 70 -D 12 -T

# Apply several different blurred regions to every video in a folder
python blur_video.py -C -I examples/passes.txt

# Mark the rectangles with the mouse, then blur exactly those
python framerect.py -r -o rects.txt
python blur_video.py -I rects.txt
```

## framerect.py — mark rectangles with the mouse

Shows a video frame, lets you drag rectangles, and writes them as a
`blur_video.py -I` parameter file. Needs `opencv-python` (also used by
blur_video).

```bash
python framerect.py movie.mp4 -t 12.5          # one video, frame at 12.5 s
python framerect.py -c -o rects.txt            # all videos in this folder, one at a time
python framerect.py -r -o rects.txt -m G70 -d 6   # ... and sub folders; blur mode G70, 6 px fade
```

| Switch | Meaning |
|---|---|
| `VIDEO` | A single video (omit with `-c` / `-r`) |
| `-c`, `--current` | All videos in the current folder |
| `-r`, `--recursive` | All videos in the current folder and sub folders |
| `-t S`, `--time S` | Frame time in seconds shown first (default 0) |
| `-o FILE`, `--output FILE` | Write the list to FILE (default: print to screen) |
| `-w`, `--overwrite` | Overwrite FILE (default: `FILE_01`, `FILE_02`, ...) |
| `-m Gnn`, `--mode Gnn` | Mode letter + strength for the M column, e.g. `G70`, `P45` |
| `-d PX`, `--fade PX` | Fade width for the D column |
| `-h`, `--help` / `-v`, `--version` | Help / version |

Switches are case-insensitive. Unreadable or invalid videos are skipped with a message.

Output, one line per rectangle (the `blur_video.py -I` format, see below):

```
(path/)video-filename;x;dx;y;dy;M;D;S;E;t
```

`path/` is relative to the current folder (`/` separators); `x,y` = upper-left corner, `dx` = width,
`dy` = height in pixels of the original frame; `M`, `D` from `-m`, `-d` (blank by default);
`S`, `E` blank; `t` = time in seconds of the frame the rectangle was marked on.

In the window (a banner shows the video name and folder; `h` or `?` shows this list on screen):

| Input | Action |
|---|---|
| left-drag | Mark a rectangle |
| right/middle-drag, `i` `k` `j` `l` | Pan the view (when zoomed) |
| mouse wheel, `z` / `x` / `0` | Zoom in / out / back to fit |
| `Enter` / `Space` | Record the rectangle (several per video allowed) |
| `u` | Undo the last recorded rectangle of this video |
| `n` | Next video (writes this video's rectangles) |
| `s` | Skip video (nothing written for it) |
| `b` | Single video only: write the rectangles and run `blur_video.py -I` on them |
| `Left` / `Right`, `,` / `.` | Step time -/+ 1 s, -/+ 1 frame |
| `Esc` / `c` | Cancel and stop (current video's unsaved rectangles are discarded) |

Keys are case-insensitive. Lines are written when you press `n` (or `b`), so earlier videos survive a cancel.

## Parameter file format (`-I`)

One pass per line, `;`-separated, blank lines and `#` comments ignored:

```
[FILE;]X;DX;Y;DY;M;D;S;E[;T]
```

`FILE` (optional) restricts the pass to that video, so a list can cover many videos and
`-F/-R/-C` can be omitted; without it the pass applies to every matched file. `M` = mode letter +
strength (`G70`; blank = `G50`), `D` = fade px, `S`/`E` = start/end seconds, `T` = frame time
(accepted, ignored). Details: the man page.

Other lines: `# ...` comment; `- ...` ignored line; a line starting with `--` begins an ignored block
that ends at the next `--` line; `#Switches -M G70 -D 6 -S 5 -E 10` gives default mode/fade/start/end
for the following lines whose own field is blank (until the next `#Switches`). Handled by
`blur_video.py` only; framerect writes plain lines.

## Full reference

Every switch, the parameter-file format, exit codes, and known caveats
are documented in the man page:

```bash
man ./blur_video.1
```

(or open `blur_video.1` directly if `man` isn't installed).

## License

[MIT](LICENSE) — edit the copyright line to your name.
