#!/usr/bin/env python3
"""framerect - mark rectangles on video frames with the mouse and record their coordinates.

Companion of blur_video.py. Shows a frame of one video (or of every video in the
current folder / below it), lets you drag rectangles with the mouse and writes,
per rectangle, one line in blur_video's parameter-file (-I) format:

    (path/)video-filename;x;dx;y;dy;M;D;S;E;t

x,y = upper-left corner, dx = width, dy = height (pixels, relative to the
original video frame), M = blur mode+strength (-m, blank = default), D = fade
(-d), S/E blank, t = time in seconds of the frame shown. The list can be fed
straight to:  python blur_video.py -I list.txt
See README.md for details.
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile

import cv2
import numpy as np

__version__ = "1.1.0"

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".m4v", ".wmv", ".webm"}
WIN = "framerect"
BLUR_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "blur_video.py")
MAX_W, MAX_H = 1600, 900
ZOOMS = [1, 2, 4, 8]

KEYS_LEFT = {2424832, 65361}
KEYS_RIGHT = {2555904, 65363}

HELP_LINES = [
    "Mouse: left-drag = mark rectangle, right/middle-drag = pan (when zoomed)",
    "Mouse wheel : zoom in / out at the mouse position",
    "Enter / Space : record rectangle",
    "u : undo last recorded rectangle of this video",
    "n : next video (writes this video's rectangles)",
    "b : (single video) write rectangles and run blur_video on it",
    "s : skip video (nothing written for it)",
    "z : zoom in (2x, 4x, 8x)    x : zoom out    0 : back to fit",
    "i / k / j / l : pan up / down / left / right (when zoomed)",
    "Left / Right : -/+ 1 second      , / . : -/+ 1 frame",
    "Esc / c : cancel and stop (this video's unsaved rectangles are lost)",
    "h or ? : show / hide this help",
]


# --------------------------------------------------------------------------
# command line
# --------------------------------------------------------------------------
def normalize_argv(argv):
    """Make switches case-insensitive: lower-case every token that looks like a switch."""
    out = []
    for a in argv:
        if a.startswith("-") and len(a) > 1 and not a[1].isdigit():
            name, eq, val = a.partition("=")
            out.append(name.lower() + eq + val)
        else:
            out.append(a)
    return out


def build_parser():
    ap = argparse.ArgumentParser(
        prog="framerect.py", add_help=False, allow_abbrev=False,
        description="Mark rectangles on video frames and record x, dx, y, dy, t.",
        epilog="Switches are case-insensitive (-C == -c, --OverWrite == --overwrite). "
               "Keys in the window: Enter/Space record, n next video, s skip video, "
               "z zoom, u undo, Left/Right and ,/. step time, Esc/c cancel, h help.")
    ap.add_argument("video", nargs="?", help="a single video file (omit when using -c or -r)")
    ap.add_argument("-c", "--current", action="store_true",
                    help="process all videos in the current folder, one at a time")
    ap.add_argument("-r", "--recursive", action="store_true",
                    help="process all videos in the current folder and all sub folders")
    ap.add_argument("-t", "--time", type=float, default=0.0, metavar="S",
                    help="time in seconds of the frame to show first (default 0)")
    ap.add_argument("-o", "--output", metavar="FILE",
                    help="write lines 'path/video;x;dx;y;dy;M;D;S;E;t' (blur_video -I format) "
                         "to FILE (default: print to screen)")
    ap.add_argument("-w", "--overwrite", action="store_true",
                    help="overwrite FILE if it exists (default: use FILE_01, FILE_02, ...)")
    ap.add_argument("-m", "--mode", metavar="Gnn",
                    help="blur mode letter + strength 0-100 written to the M column, "
                         "e.g. G70, P45, B60, M20, S0 (default: blank = blur_video's G50)")
    ap.add_argument("-d", "--fade", type=int, metavar="PX",
                    help="fade width in pixels written to the D column (default: blank)")
    ap.add_argument("-h", "--help", action="help", help="show this help and exit")
    ap.add_argument("-v", "--version", action="version", version=f"%(prog)s {__version__}",
                    help="show version and exit")
    return ap


# --------------------------------------------------------------------------
# files
# --------------------------------------------------------------------------
def is_video_name(name):
    return os.path.splitext(name)[1].lower() in VIDEO_EXTS


def find_videos(recursive):
    """Videos in the current folder (and below if recursive), sorted."""
    found = []
    if recursive:
        for root, dirs, files in os.walk("."):
            dirs.sort()
            found += [os.path.join(root, f) for f in sorted(files) if is_video_name(f)]
    else:
        found = [f for f in sorted(os.listdir(".")) if is_video_name(f) and os.path.isfile(f)]
    return [os.path.normpath(p) for p in found]


def rel_display(path):
    try:
        return os.path.relpath(path).replace(os.sep, "/")
    except ValueError:  # different drive on Windows
        return os.path.abspath(path).replace(os.sep, "/")


def format_line(path, x, dx, y, dy, t, mode="", fade=""):
    """One list line in blur_video's -I format: FILE;X;DX;Y;DY;M;D;S;E;T."""
    return f"{rel_display(path)};{x};{dx};{y};{dy};{mode};{fade};;;{t:.3f}"


def unique_path(path):
    """path, or path with _01, _02, ... before the extension if it already exists."""
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    i = 1
    while os.path.exists(f"{base}_{i:02d}{ext}"):
        i += 1
    return f"{base}_{i:02d}{ext}"


# --------------------------------------------------------------------------
# one video, one window
# --------------------------------------------------------------------------
class VideoError(Exception):
    pass


class Viewer:
    def __init__(self, path, index, total, start_time, can_blur=False):
        self.path, self.index, self.total = path, index, total
        self.can_blur = can_blur
        self.cap = cv2.VideoCapture(path)
        if not self.cap.isOpened():
            raise VideoError("cannot open file")
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 0
        if not self.fps > 0:
            self.cap.release()
            raise VideoError("unknown frame rate (not a valid video?)")
        n = self.cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
        self.nframes = int(n) if n > 0 else 0
        self.idx = int(round(start_time * self.fps))
        if self.nframes and self.idx >= self.nframes:
            self.cap.release()
            raise VideoError(f"video is shorter than the requested time ({self.nframes / self.fps:.2f} s)")
        self.frame = self._read(self.idx)
        if self.frame is None:
            self.cap.release()
            raise VideoError(f"cannot read a frame at {start_time} s")
        self.fh, self.fw = self.frame.shape[:2]
        self.fit = min(1.0, MAX_W / self.fw, MAX_H / self.fh)
        self.dw, self.dh = max(1, int(self.fw * self.fit)), max(1, int(self.fh * self.fit))
        self.zoom_i = 0
        self.ox = self.oy = 0.0
        self.rect = None      # (x0, y0, x1, y1) in frame coords, may be un-normalised
        self.drag = None
        self.pan = None
        self.mouse = None     # last mouse position, frame coords
        self.mouse_px = None  # last mouse position, window coords
        self.recs = []        # (x, dx, y, dy, t)
        self.msg = ""
        self.show_help = False
        self.dirty = True
        self.base = None

    # ---- geometry -------------------------------------------------------
    @property
    def scale(self):
        return self.fit * ZOOMS[self.zoom_i]

    def to_frame(self, px, py):
        s = self.scale
        fx = min(max(self.ox + px / s, 0), self.fw)
        fy = min(max(self.oy + py / s, 0), self.fh)
        return fx, fy

    def to_screen(self, fx, fy):
        s = self.scale
        return int(round((fx - self.ox) * s)), int(round((fy - self.oy) * s))

    def clamp_origin(self):
        s = self.scale
        self.ox = max(0.0, min(self.ox, self.fw - self.dw / s))
        self.oy = max(0.0, min(self.oy, self.fh - self.dh / s))

    def int_rect(self):
        """Current rectangle as ints (x, dx, y, dy) clamped to the frame, or None."""
        if self.rect is None:
            return None
        x0, y0, x1, y1 = self.rect
        xa, xb = sorted((x0, x1))
        ya, yb = sorted((y0, y1))
        xa, xb = int(round(xa)), int(round(xb))
        ya, yb = int(round(ya)), int(round(yb))
        xa, xb = max(0, xa), min(self.fw, xb)
        ya, yb = max(0, ya), min(self.fh, yb)
        if xb - xa < 1 or yb - ya < 1:
            return None
        return xa, xb - xa, ya, yb - ya

    # ---- video ----------------------------------------------------------
    def _read(self, idx):
        self.cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ok, fr = self.cap.read()
        return fr if ok else None

    def step(self, delta_frames):
        new = max(0, self.idx + delta_frames)
        if self.nframes:
            new = min(new, self.nframes - 1)
        if new == self.idx:
            return
        fr = self._read(new)
        if fr is None:
            self.msg = "cannot read that frame"
            return
        self.idx, self.frame, self.dirty = new, fr, True

    @property
    def t(self):
        return self.idx / self.fps

    # ---- mouse ----------------------------------------------------------
    def on_mouse(self, ev, x, y, flags, _param=None):
        fx, fy = self.to_frame(x, y)
        self.mouse = (fx, fy)
        self.mouse_px = (x, y)
        if ev == cv2.EVENT_MOUSEWHEEL:
            try:
                d = cv2.getMouseWheelDelta(flags)
            except (AttributeError, cv2.error):
                d = flags >> 16
                d = d - 65536 if d > 32767 else d
            self.zoom_to(self.zoom_i + (1 if d > 0 else -1), x, y)
        elif ev == cv2.EVENT_LBUTTONDOWN:
            self.drag = (fx, fy)
            self.rect = (fx, fy, fx, fy)
        elif ev == cv2.EVENT_MOUSEMOVE and self.drag and flags & cv2.EVENT_FLAG_LBUTTON:
            self.rect = (*self.drag, fx, fy)
        elif ev == cv2.EVENT_LBUTTONUP and self.drag:
            self.rect = (*self.drag, fx, fy)
            self.drag = None
            if self.int_rect() is None:
                self.rect = None
        elif ev in (cv2.EVENT_RBUTTONDOWN, cv2.EVENT_MBUTTONDOWN):
            self.pan = (x, y, self.ox, self.oy)
        elif (ev == cv2.EVENT_MOUSEMOVE and self.pan
              and flags & (cv2.EVENT_FLAG_RBUTTON | cv2.EVENT_FLAG_MBUTTON)):
            x0, y0, ox0, oy0 = self.pan
            s = self.scale
            self.ox, self.oy = ox0 - (x - x0) / s, oy0 - (y - y0) / s
            self.clamp_origin()
            self.dirty = True
        elif ev in (cv2.EVENT_RBUTTONUP, cv2.EVENT_MBUTTONUP):
            self.pan = None

    def zoom_to(self, i, px=None, py=None):
        """Set zoom level i (clamped), keeping the frame point under window position (px, py) fixed."""
        i = max(0, min(len(ZOOMS) - 1, i))
        if i == self.zoom_i:
            return
        if px is None:
            px, py = self.mouse_px if self.mouse_px else (self.dw // 2, self.dh // 2)
        fx, fy = self.to_frame(px, py)
        self.zoom_i = i
        s = self.scale
        self.ox, self.oy = fx - px / s, fy - py / s
        self.clamp_origin()
        self.dirty = True

    def pan_by(self, dx_view, dy_view):
        """Move the field of view by a fraction of the visible area."""
        if self.zoom_i == 0:
            return
        s = self.scale
        self.ox += dx_view * self.dw / s
        self.oy += dy_view * self.dh / s
        self.clamp_origin()
        self.dirty = True

    # ---- drawing --------------------------------------------------------
    def _base_image(self):
        if self.base is not None and not self.dirty:
            return self.base
        s = self.scale
        if self.zoom_i == 0:
            img = self.frame if self.fit == 1.0 else cv2.resize(
                self.frame, (self.dw, self.dh), interpolation=cv2.INTER_AREA)
        else:
            m = np.float32([[s, 0, -self.ox * s], [0, s, -self.oy * s]])
            img = cv2.warpAffine(self.frame, m, (self.dw, self.dh),
                                 flags=cv2.INTER_NEAREST if s >= 4 else cv2.INTER_LINEAR)
        self.base, self.dirty = img, False
        return img

    @staticmethod
    def _fit_text(text, max_w, scale=0.55):
        font = cv2.FONT_HERSHEY_SIMPLEX
        if cv2.getTextSize(text, font, scale, 1)[0][0] <= max_w:
            return text
        while len(text) > 4 and cv2.getTextSize("..." + text, font, scale, 1)[0][0] > max_w:
            text = text[1:]
        return "..." + text

    def _bar(self, img, y0, y1, lines):
        ov = img.copy()
        cv2.rectangle(ov, (0, y0), (img.shape[1], y1), (0, 0, 0), -1)
        cv2.addWeighted(ov, 0.6, img, 0.4, 0, img)
        for i, line in enumerate(lines):
            cv2.putText(img, self._fit_text(line, img.shape[1] - 12), (6, y0 + 18 + 20 * i),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)

    def compose(self):
        img = self._base_image().copy()
        for x, dx, y, dy, _t in self.recs:
            cv2.rectangle(img, self.to_screen(x, y), self.to_screen(x + dx, y + dy), (0, 200, 0), 2)
        if self.rect is not None:
            x0, y0, x1, y1 = self.rect
            cv2.rectangle(img, self.to_screen(x0, y0), self.to_screen(x1, y1), (0, 0, 255), 2)
        name = os.path.basename(self.path)
        folder = os.path.dirname(os.path.abspath(self.path))
        self._bar(img, 0, 44, [f"[{self.index}/{self.total}] {name}", folder])
        r = self.int_rect()
        rtxt = f"x={r[0]} dx={r[1]} y={r[2]} dy={r[3]}" if r else "no rectangle"
        status = (f"t={self.t:.3f}s  frame {self.idx}  zoom {ZOOMS[self.zoom_i]}x  |  {rtxt}  |  "
                  f"recorded: {len(self.recs)}  |  h = help")
        lines = [self.msg, status] if self.msg else [status]
        h = 6 + 20 * len(lines)
        self._bar(img, img.shape[0] - h, img.shape[0], lines)
        if self.show_help:
            lines = [h for h in HELP_LINES if self.can_blur or not h.startswith("b :")]
            self._bar(img, 60, 60 + 8 + 20 * len(lines), lines)
        return img

    # ---- interaction ----------------------------------------------------
    def run(self):
        """Returns 'next', 'skip' or 'cancel'."""
        cv2.namedWindow(WIN, cv2.WINDOW_AUTOSIZE)
        cv2.setMouseCallback(WIN, self.on_mouse)
        while True:
            cv2.imshow(WIN, self.compose())
            k = cv2.waitKeyEx(30)
            try:
                if cv2.getWindowProperty(WIN, cv2.WND_PROP_VISIBLE) < 1:
                    return "cancel"
            except cv2.error:
                return "cancel"
            if k < 0:
                continue
            self.msg = ""
            if k in KEYS_LEFT:
                self.step(-int(round(self.fps)))
                continue
            if k in KEYS_RIGHT:
                self.step(int(round(self.fps)))
                continue
            ch = chr(k & 0xFF).lower() if 0 < (k & 0xFF) < 256 and k < 256 else ""
            if k in (13, 10, 32):
                r = self.int_rect()
                if r is None:
                    self.msg = "Draw a rectangle first"
                else:
                    self.recs.append((*r, self.t))
                    self.rect = None
                    self.msg = f"Recorded x={r[0]} dx={r[1]} y={r[2]} dy={r[3]}"
            elif ch == "n":
                return "next"
            elif ch == "b" and self.can_blur:
                r = self.int_rect()
                if r is not None:
                    self.recs.append((*r, self.t))
                    self.rect = None
                if not self.recs:
                    self.msg = "Record a rectangle first"
                else:
                    return "blur"
            elif ch == "s":
                return "skip"
            elif k == 27 or ch == "c":
                return "cancel"
            elif ch == "z":
                self.zoom_to(self.zoom_i + 1)
            elif ch == "x":
                self.zoom_to(self.zoom_i - 1)
            elif ch == "0":
                self.zoom_to(0)
            elif ch in ("i", "k", "j", "l"):
                self.pan_by({"j": -0.25, "l": 0.25}.get(ch, 0), {"i": -0.25, "k": 0.25}.get(ch, 0))
            elif ch == "u":
                if self.recs:
                    self.recs.pop()
                    self.msg = "Last rectangle removed"
            elif ch == ",":
                self.step(-1)
            elif ch == ".":
                self.step(1)
            elif ch in ("h", "?"):
                self.show_help = not self.show_help

    def close(self):
        self.cap.release()


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def hand_off(lines, out, out_path):
    """Run blur_video.py on a list file holding `lines`. Returns its exit code."""
    cv2.destroyAllWindows()
    tmp = None
    if out:
        out.flush()
        list_path = out_path
    else:
        fd, tmp = tempfile.mkstemp(prefix="framerect_", suffix=".txt")
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(lines) + "\n")
        list_path = tmp
    cmd = [sys.executable, BLUR_SCRIPT, "-I", list_path]
    print("running: " + " ".join(cmd), file=sys.stderr)
    try:
        return subprocess.call(cmd)
    finally:
        if tmp:
            os.remove(tmp)


def main(argv=None):
    ap = build_parser()
    args = ap.parse_args(normalize_argv(sys.argv[1:] if argv is None else argv))

    if args.video and (args.current or args.recursive):
        ap.error("give either a VIDEO or -c/-r, not both")
    if not args.video and not (args.current or args.recursive):
        ap.error("give a VIDEO, or use -c / -r to process a folder")
    if args.time < 0:
        ap.error("-t must not be negative")
    mode = ""
    if args.mode:
        m = re.fullmatch(r"([GPBMSgpbms])(\d+(?:\.\d+)?)", args.mode.strip())
        if not m or not 0 <= float(m.group(2)) <= 100:
            ap.error("-m must be a mode letter G,P,B,M,S followed by 0-100, e.g. G70")
        mode = m.group(1).upper() + m.group(2)
    if args.fade is not None and args.fade < 0:
        ap.error("-d must not be negative")
    fade = "" if not args.fade else str(args.fade)
    can_blur = bool(args.video) and os.path.isfile(BLUR_SCRIPT)

    if args.video:
        if not os.path.isfile(args.video):
            sys.exit(f"error: '{args.video}' not found")
        videos = [args.video]
    else:
        videos = find_videos(args.recursive)
        if not videos:
            sys.exit("no video files found")

    out = None
    out_path = None
    if args.output:
        out_path = args.output if args.overwrite else unique_path(args.output)
        try:
            out = open(out_path, "w", encoding="utf-8", newline="\n")
        except OSError as e:
            sys.exit(f"error: cannot write '{args.output}': {e}")
        print(f"writing to {out_path}", file=sys.stderr)

    written = 0
    status = 0
    try:
        for i, path in enumerate(videos, 1):
            try:
                viewer = Viewer(path, i, len(videos), args.time, can_blur)
            except (VideoError, cv2.error) as e:
                print(f"skipping {rel_display(path)}: {e}", file=sys.stderr)
                continue
            try:
                action = viewer.run()
            finally:
                viewer.close()
            if action == "cancel":
                print("cancelled", file=sys.stderr)
                status = 1
                break
            if action in ("next", "blur"):
                lines = [format_line(path, x, dx, y, dy, t, mode, fade) for x, dx, y, dy, t in viewer.recs]
                for line in lines:
                    if out:
                        out.write(line + "\n")
                        out.flush()
                    else:
                        print(line, flush=True)
                    written += 1
                if action == "blur":
                    status = hand_off(lines, out, out_path)
                    break
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        status = 1
    finally:
        cv2.destroyAllWindows()
        if out:
            out.close()
    print(f"{written} rectangle(s) recorded" + (f" in {out_path}" if out_path else ""), file=sys.stderr)
    return status


if __name__ == "__main__":
    sys.exit(main())
