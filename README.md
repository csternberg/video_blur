# blur_video

Obscure rectangular regions (or the entire frame) of videos — Gaussian blur, pixelation, box blur,
a median filter, or a solid fill — powered by ffmpeg. Works on `.mp4 .mov .mkv .avi .m4v .wmv .webm`.

The suite has two scripts that share one list-file format:

| Script | Role |
|---|---|
| **`blur_video.py`** | The main app. Blurs the given regions of one or many videos. |
| `framerect.py` | Accessory. Shows video frames, lets you mark the rectangles with the mouse, and writes the list file for `blur_video.py -I` (or runs it for you). |

Typical workflow:

```bash
python framerect.py -r -o rects.txt       # mark rectangles on every video below here
python blur_video.py -I rects.txt -T      # check: 5 s samples starting at each marked frame
python blur_video.py -I rects.txt         # blur for real
```

## Contents

- [Requirements](#requirements)
- [Quick start](#quick-start)
- [blur_video.py](#blur_videopy) — switches, effects, test mode, errors
- [The list file](#the-list-file--i) — format shared by both tools
- [framerect.py](#framerectpy) — switches, keys, output
- [Man pages](#man-pages) · [Examples](#examples) · [License](#license)

## Requirements

- Python 3.8+
- `opencv-python` and `imageio-ffmpeg` (the latter bundles ffmpeg, so no separate ffmpeg install).
  Both scripts need `opencv-python`; `blur_video.py` installs missing packages with `pip` on first run
  (internet needed once). To pre-install: `pip install -r requirements.txt`.

## Quick start

```bash
# Blur a fixed region for the whole video
python blur_video.py -F movie.mp4 -X 100 -Y 50 -DX 300 -DY 200 -M G 70

# Pixelate the whole frame from 10 s to 20 s
python blur_video.py -F movie.mp4 -A -S 10 -E 20 -M P 90

# Preview a soft-edged box blur on a 5 s clip before running for real
python blur_video.py -F movie.mp4 -X 100 -Y 50 -DX 300 -DY 200 -M B 70 -D 12 -T

# Several regions on every video in a folder, from a list file
python blur_video.py -C -I examples/passes.txt

# Mark the rectangles with the mouse, then blur exactly those
python framerect.py -r -o rects.txt
python blur_video.py -I rects.txt
```

## blur_video.py

All switches are **case-insensitive** (`-i` = `-I`, `-dx` = `-DX`, `--HELP` = `--help`).

### Choosing the videos (exactly one, unless `-I` names its files)

| Switch | Meaning |
|---|---|
| `-F mm` | One file or a wildcard pattern, e.g. `"movie*.mp4"` (quote it) |
| `-C` | All videos in the current folder |
| `-R` | All videos in the current folder and all sub folders |

With `-I listfile` whose every line names a `FILE`, none of these is needed — the videos come from the list.

### Choosing the region and effect (without `-I`)

| Switch | Meaning |
|---|---|
| `-A` | Blur the entire frame (not with `-X/-Y/-DX/-DY`, `-D` or `-I`) |
| `-X xx`, `-Y yy` | Upper-left corner of the region (both required unless `-A`/`-I`) |
| `-DX xx1`, `-DY yy1` | Width / height of the region (blank = to the frame edge; clamped to the frame) |
| `-M mode gg` | Effect and strength 0–100 (default `G 50`), see below |
| `-D dd` | Fade: grow the box by `dd` px per side with the effect ramping from full to 0 (soft edge). Not with `-A` |
| `-S ss`, `-E ee` | Start / end time in seconds of the effect (default: whole video) |

Effect modes (`-M`):

| Mode | Effect | Strength `gg` means |
|---|---|---|
| `G` | Gaussian blur | blur radius (100 = fully flattened) |
| `P` | Pixelate / mosaic | block coarseness (100 = huge blocks) |
| `B` | Box blur | blur radius, blockier than Gaussian |
| `M` | Median filter | smoothing radius (capped for speed) |
| `S` | Solid fill | brightness: 0 black … 100 white (always opaque) |

### Other switches

| Switch | Meaning |
|---|---|
| `-I ii` | Read the passes from list file `ii` instead of the command line ([format](#the-list-file--i)). `-X -Y -DX -DY -M -D -S -E` on the command line are then ignored |
| `-O ff` | Output folder (default: next to each source). Existing names are never overwritten: `_00`, `_01`, … is appended |
| `-T` | **Test mode**: instead of the full video, make a 5 s clip. Without `-I`: an original and a blurred clip starting at `-S` (or 0). With `-I`: an original and a blurred clip **per list line**, each starting at that line's `T` (the frame time marked in framerect), else its `S`, else 0 |
| `-N` | Dry run: show what would happen; no video is opened and nothing is written |
| `-H`, `-h`, `--help` | Help |
| `-V`, `--version` | Version |

Output is `name_blurred.ext` (test clips: `name_test-orig…`, `name_test_blurred…`), always H.264.
`.wmv` and `.webm` sources are written as `.mp4`.

### Errors and interruption

Unreadable, empty or invalid video files (and unwritable output folders) are skipped with a message;
the run continues. Skipped files are logged to `blur_errors.log` in the current folder — created only
if something fails. Ctrl-C stops cleanly and removes the file being written. Exit status: `0` done
(check the "N failed" summary), `1` no files matched / bad list file, `2` bad switch combination,
`130` interrupted.

## The list file (`-I`)

One pass (rectangle) per line, fields separated by `;`:

```
[FILE;]X;DX;Y;DY;M;D;S;E[;T]
```

| Field | Meaning | Blank means |
|---|---|---|
| `FILE` (optional) | Video this line applies to, relative to the current folder or absolute. Recognised by the first field not being a whole number | applies to every selected video |
| `X`, `Y` | Upper-left corner in pixels (required) | — |
| `DX`, `DY` | Width, height in pixels | to the frame edge |
| `M` | Mode letter + strength with no separator: `G70`, `P45`, `B60`, `M20`, `S0` | `G50` |
| `D` | Fade width in px | hard edge |
| `S`, `E` | Start / end time of the effect in seconds | 0 / end of video |
| `T` (optional) | Frame time (s) the rectangle was marked on; doesn't affect blurring, but with `-T` it is where the 5 s sample starts | — |

Other lines:

| Line | Meaning |
|---|---|
| blank, or starting with `#` | comment |
| starting with `-` | ignored line |
| starting with `--` | begins an ignored block that ends at the next line starting with `--` |
| `#Switches -M G70 -D 6 -S 5 -E 10` | defaults for blank `M`/`D`/`S`/`E` of the following lines, until the next `#Switches` (which replaces it; a bare `#Switches` clears it). A non-blank field on a line always wins |

All passes that apply to a video (its own `FILE` lines plus lines without `FILE`) are chained into **one**
encode, wherever they stand in the list; later lines are drawn on top of earlier ones where they overlap.
A video with no applicable line is skipped. The whole file is validated before anything runs.
See [`blur_video.5`](blur_video.5) for the full specification and [`examples/`](examples).

## framerect.py

Shows a frame of a video — or of every video in the folder, one at a time — and lets you drag
rectangles with the mouse. Coordinates are always in pixels of the original frame, regardless of
window scaling or zoom. Switches are case-insensitive.

```bash
python framerect.py movie.mp4 -t 12.5             # one video, first frame shown at 12.5 s
python framerect.py -c -o rects.txt               # all videos in this folder
python framerect.py -r -o rects.txt -m G70 -d 6   # ... and below; write mode G70 and 6 px fade
```

| Switch | Meaning |
|---|---|
| `VIDEO` | A single video (omit with `-c` / `-r`) |
| `-c`, `--current` | All videos in the current folder, one at a time |
| `-r`, `--recursive` | ... and all sub folders |
| `-t S`, `--time S` | Time (s) of the frame shown first (default 0). Videos shorter than that are skipped |
| `-o FILE`, `--output FILE` | Write the list to `FILE` (default: print it when finished). The file is kept up to date each time you leave a video with `n` or `p` |
| `-w`, `--overwrite` | Overwrite `FILE` (default: `FILE_01`, `FILE_02`, … before the extension) |
| `-m Gnn`, `--mode Gnn` | Mode + strength for the `M` column of every line, e.g. `G70` |
| `-d PX`, `--fade PX` | Fade width for the `D` column |
| `-h`, `--help`, `-v`, `--version` | Help / version |

Invalid or unreadable videos are skipped with a message.

Output is one line per rectangle in the list-file format; `framerect.py` fills `FILE`, `X`, `DX`, `Y`,
`DY`, `M`, `D` and `T`, and leaves `S` and `E` blank:

```
(path/)video-filename;x;dx;y;dy;M;D;;;t
```

`path/` is relative to the current folder with `/` separators; `t` is the time of the frame that
was displayed when you recorded the rectangle.

### In the window

A bar above the video shows `[i/N]`, the video name and its folder; a bar below it shows time, frame,
zoom, the rectangle, the step size and how many rectangles are recorded. Both bars are outside the picture
(narrow videos are padded with black so the text always fits). Recorded rectangles are green,
the one you are marking is red. `h` / `?` shows the key list on screen.

| Input | Action |
|---|---|
| left-drag | Mark a rectangle |
| `Enter` / `Space` | Record the rectangle (several per video are allowed) |
| `u` | Undo the last recorded rectangle of this video |
| `n` | Next video (keeps and writes this video's rectangles; on the last video: finish) |
| `p` | Previous video (keeps this video's rectangles; the earlier rectangles of that video come back and can be changed) |
| `s` | Skip the video — nothing is written for it |
| `b` | Single video only: write the rectangles and run `blur_video.py -I` on them |
| `Left` / `Right` | Go back / forward **N seconds** |
| `,` / `.` | Go back / forward **N frames** |
| `1` … `9`, `0` | Set the step **N** (1–9; `0` = 10) for the two rows above; default 1 |
| `z` / `x` / `f` | Zoom in (2×, 4×, 8×) / zoom out / back to fit; keeps the point under the mouse |
| wheel | Zoom in / out at the mouse |
| right- or middle-drag, `i` `k` `j` `l` | Pan the view when zoomed |
| `Esc` / `c` | Cancel and stop (the current video's unsaved rectangles are discarded) |
| `h` / `?` | Show / hide the key help |

Keys are case-insensitive; closing the window also cancels. Seeking is by frame number
(time = frame / fps), so for some codecs a frame can be a few frames off; the time written is that of
the frame actually shown.

## Man pages

| Page | Topic |
|---|---|
| [`blur_video.1`](blur_video.1) | `blur_video.py`: every switch, effects, test mode, errors, exit codes |
| [`blur_video.5`](blur_video.5) | The list-file format (shared by both tools) |
| [`framerect.1`](framerect.1) | `framerect.py`: switches, keys, output |

View with `man ./blur_video.1` (or open the file in a text editor if `man` isn't installed).

## Examples

| File | Shows |
|---|---|
| [`examples/passes.txt`](examples/passes.txt) | Lines without `FILE`: applied to every video selected with `-F/-R/-C` |
| [`examples/framerect_output.txt`](examples/framerect_output.txt) | What `framerect.py` writes: `FILE` and `T` set, several rectangles per video |
| [`examples/advanced.txt`](examples/advanced.txt) | Comments, ignored lines, `--` blocks and `#Switches` defaults |

## License

[MIT](LICENSE) — edit the copyright line to your name.
