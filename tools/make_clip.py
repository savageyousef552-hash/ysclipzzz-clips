#!/usr/bin/env python3
"""Turn a streamer clip into a vertical 9:16 video for TikTok.

Style (matched to the reference clips in examples/):
  - the clip fills the full width of the frame, cropped in from the sides
  - blurred bars of the same video above and below it
  - one caption in black capitals on white rounded boxes, usually ending in an
    emoji, shown for the whole video
  - the clip keeps its own audio

Examples:
  python3 tools/make_clip.py --url https://clips.twitch.tv/SomeClip \
      --streamer "StreamerName" --title "he did not expect that 😭"

  python3 tools/make_clip.py --file clips/raw/my_clip.mp4 \
      --streamer "StreamerName" --title "chat lost it 😂" --start 0:12 --end 0:41

Output goes to clips/ready/, and a note for the video is written to Videos/
so it shows up in Obsidian.
"""
import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
RAW = ROOT / "clips" / "raw"
READY = ROOT / "clips" / "ready"
NOTES = ROOT / "Videos"

W, H = 1080, 1920
CAPTION_SIZE = 58          # font size at 1080 wide, measured from the examples
CAPTION_MAX_WIDTH = 860    # widest a caption line may get before wrapping
CREDIT_FONT = next(
    (font for font in (
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ) if Path(font).exists()),
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)
CREDIT_SIZE = 36
MAX_BYTES = int(9.3 * 1024 * 1024)   # the Chrome uploader rejects 10 MB and up


def find_bin(name):
    """Locate ffmpeg, ffprobe or yt-dlp, preferring the full Homebrew build."""
    for candidate in (
        f"/opt/homebrew/opt/ffmpeg-full/bin/{name}",
        f"/opt/homebrew/bin/{name}",
    ):
        if Path(candidate).exists():
            return candidate
    found = shutil.which(name)
    if not found:
        sys.exit(f"Could not find {name}. Is it installed?")
    return found


def caption_tool():
    """The command that draws the caption image.

    On the Mac it is a small Swift program, built when needed. Anywhere else
    (the cloud runs Linux) it is caption.py, which draws the same picture with
    Pillow. Setting YS_CAPTION=py forces the Python one, for testing.
    """
    source, binary = TOOLS / "caption.swift", TOOLS / "caption"
    use_swift = (sys.platform == "darwin" and os.environ.get("YS_CAPTION") != "py"
                 and source.exists())
    if not use_swift:
        return [sys.executable, str(TOOLS / "caption.py")]
    if not binary.exists() or binary.stat().st_mtime < source.stat().st_mtime:
        run(["swiftc", "-O", str(source), "-o", str(binary)])
    return [str(binary)]


def seconds(value):
    """Accept 83, 83.5, 1:23 or 1:02:03 and return seconds as a float."""
    if value is None:
        return None
    total = 0.0
    for part in str(value).split(":"):
        total = total * 60 + float(part)
    return total


def slugify(text):
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return slug[:60] or "clip"


def run(cmd):
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        sys.stderr.write(result.stderr[-3000:])
        sys.exit(f"\nCommand failed: {cmd[0]}")
    return result.stdout


def download(url, name):
    """Download a clip with yt-dlp and return the path of the saved file."""
    RAW.mkdir(parents=True, exist_ok=True)
    ffmpeg_dir = str(Path(find_bin("ffmpeg")).parent)
    out = run([
        find_bin("yt-dlp"),
        "--no-playlist",
        "-f", "bv*[height<=1080]+ba/b[height<=1080]/b",
        "--merge-output-format", "mp4",
        "--ffmpeg-location", ffmpeg_dir,
        "-o", str(RAW / f"{name}.%(ext)s"),
        "--print", "after_move:filepath",
        url,
    ])
    return Path(out.strip().splitlines()[-1])


def duration_of(path):
    out = run([
        find_bin("ffprobe"), "-v", "error",
        "-show_entries", "format=duration", "-of", "json", str(path),
    ])
    return float(json.loads(out)["format"]["duration"])


def size_of(path):
    out = run([
        find_bin("ffprobe"), "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height", "-of", "json", str(path),
    ])
    stream = json.loads(out)["streams"][0]
    return int(stream["width"]), int(stream["height"])


def quote(path):
    """Quote a path for use inside an ffmpeg filter graph."""
    return "'" + str(path).replace("'", r"'\''") + "'"


def build(src, dest, title, credit, start, end, fill, focus, text_pos, cam=None):
    start = start or 0.0
    total = duration_of(src)
    end = min(end, total) if end else total
    length = end - start
    if length <= 0:
        sys.exit("The end time has to be after the start time.")

    # Blur at quarter size, then scale up: same look, much faster.
    background = ("scale=270:480:force_original_aspect_ratio=increase,"
                  f"crop=270:480,boxblur=12:3,scale={W}:{H},setsar=1[bg]")

    if cam:
        # Game clips: the streamer's face cam on top, the gameplay under it.
        cx, cy, cw, ch = cam
        src_w, src_h = size_of(src)
        cam_h = int(W * (ch * src_h) / (cw * src_w) / 2) * 2
        band_h = max(int(H * fill / 2) * 2, cam_h + 600)
        band_h = min(band_h, H - 200)
        game_h = band_h - cam_h
        band_top = (H - band_h) // 2
        seam = band_top + cam_h
        chain = [
            "[0:v]split=3[bgsrc][camsrc][gamesrc]",
            "[bgsrc]" + background,
            f"[camsrc]crop=iw*{cw}:ih*{ch}:iw*{cx}:ih*{cy},"
            f"scale={W}:{cam_h},setsar=1[cam]",
            f"[gamesrc]scale={W}:{game_h}:force_original_aspect_ratio=increase,"
            f"crop={W}:{game_h}:(iw-{W})*{focus}:(ih-{game_h})/2,setsar=1[game]",
            "[cam][game]vstack=inputs=2[fg]",
            f"[bg][fg]overlay=0:{band_top}[base]",
        ]
    else:
        # The clip is scaled to cover a band across the middle of the frame
        # and cropped to it, so it always fills the full width.
        band_h = int(H * fill / 2) * 2
        band_top = (H - band_h) // 2
        seam = None
        chain = [
            "[0:v]split=2[bgsrc][fgsrc]",
            "[bgsrc]" + background,
            f"[fgsrc]scale={W}:{band_h}:force_original_aspect_ratio=increase,"
            f"crop={W}:{band_h}:(iw-{W})*{focus}:(ih-{band_h})/2,setsar=1[fg]",
            f"[bg][fg]overlay=0:{band_top}[base]",
        ]

    with tempfile.TemporaryDirectory() as workdir:
        inputs = ["-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(src)]
        last = "base"

        if title:
            caption_png = Path(workdir) / "caption.png"
            size = run([*caption_tool(), str(caption_png), str(CAPTION_SIZE),
                        str(W), str(CAPTION_MAX_WIDTH), title])
            caption_h = int(size.split()[1])
            if text_pos is not None:
                caption_y = int(H * text_pos - caption_h / 2)
            elif seam is not None:
                # Sit across the line between the face cam and the gameplay.
                caption_y = int(seam - caption_h / 2)
            else:
                # Top of the clip, above the person.
                caption_y = int(H * 0.175 - caption_h / 2)
            inputs += ["-i", str(caption_png)]
            chain.append(f"[{last}][1:v]overlay=0:{caption_y}[captioned]")
            last = "captioned"

        if credit:
            credit_file = Path(workdir) / "credit.txt"
            credit_file.write_text(credit, encoding="utf-8")
            chain.append(
                f"[{last}]drawtext=fontfile={quote(CREDIT_FONT)}:"
                f"textfile={quote(credit_file)}:expansion=none:"
                f"fontsize={CREDIT_SIZE}:fontcolor=white:borderw=4:bordercolor=black:"
                f"x=(w-text_w)/2:y={band_top + band_h + 30}[credited]"
            )
            last = "credited"

        READY.mkdir(parents=True, exist_ok=True)

        def encode(video_args):
            run([
                find_bin("ffmpeg"), "-y", "-v", "error", *inputs,
                "-filter_complex", ";".join(chain),
                "-map", f"[{last}]", "-map", "0:a?",
                "-c:v", "libx264", *video_args,
                "-profile:v", "high", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "128k",
                "-movflags", "+faststart",
                str(dest),
            ])

        encode(["-preset", "medium", "-crf", "20"])
        # The uploader takes files under 10 MB. If the first pass came out
        # bigger, redo it at 30 fps with a bitrate that fits.
        if dest.stat().st_size > MAX_BYTES:
            video_kbps = int(MAX_BYTES * 8 / length / 1000 * 0.95) - 128
            encode(["-preset", "slow", "-r", "30",
                    "-b:v", f"{video_kbps}k", "-maxrate", f"{video_kbps}k",
                    "-bufsize", f"{video_kbps * 2}k"])
    return length


def clip_key(link):
    """The part of a clip link that names the clip, whatever form the link has."""
    return str(link).split("?")[0].rstrip("/").split("/")[-1]


def already_used(link):
    """The note that already used this source clip, or None."""
    key = clip_key(link)
    if not key or not NOTES.is_dir():
        return None
    for note in sorted(NOTES.glob("*.md")):
        for line in note.read_text(encoding="utf-8").splitlines():
            if line.startswith("source:") and key in line:
                return note
    return None


def write_note(dest, args, title, length):
    """A note per video, so Obsidian shows what exists and what has been posted."""
    NOTES.mkdir(parents=True, exist_ok=True)
    today = datetime.date.today().isoformat()
    note = NOTES / f"{today} {dest.stem}.md"
    origin = args.source or args.url or args.file
    tags = " ".join(f"#{t.lstrip('#')}" for t in (args.tags or "").split() if t)
    note.write_text(
        "---\n"
        f"streamer: \"{args.streamer}\"\n"
        f"source: \"{origin}\"\n"
        f"file: \"{dest.relative_to(ROOT)}\"\n"
        f"length_seconds: {length:.0f}\n"
        f"made: {today}\n"
        "status: ready\n"
        "tiktok_posted: false\n"
        "---\n\n"
        f"# {title or dest.stem}\n\n"
        f"- **Streamer:** {args.streamer}\n"
        f"- **Source clip:** {origin}\n"
        f"- **Video file:** `{dest.relative_to(ROOT)}`\n"
        f"- **Length:** {length:.0f} seconds\n"
        f"- **On-screen text:** {title}\n\n"
        "## TikTok caption\n"
        f"{args.caption or title} {tags}\n\n"
        "## Posted\n"
        "- [ ] TikTok\n",
        encoding="utf-8",
    )
    return note


def main():
    parser = argparse.ArgumentParser(description="Make a vertical TikTok video from a streamer clip.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--url", help="link to the clip (Twitch, Kick, YouTube)")
    source.add_argument("--file", help="a video file already on this Mac")
    parser.add_argument("--streamer", required=True, help="streamer name, for the note and credit")
    parser.add_argument("--title", default="", help="text shown on the video; end it with an emoji")
    parser.add_argument("--keep-case", action="store_true",
                        help="keep the title as typed instead of ALL CAPS")
    parser.add_argument("--caption", default="", help="TikTok caption (defaults to the title)")
    parser.add_argument("--tags", default="", help="hashtags separated by spaces")
    parser.add_argument("--start", help="where to start, like 0:12")
    parser.add_argument("--end", help="where to stop, like 0:41")
    parser.add_argument("--fill", type=float, default=None,
                        help="how much of the screen height the clip takes; higher zooms in more "
                             "(default 0.72, or 0.84 with --cam)")
    parser.add_argument("--focus", type=float, default=0.5,
                        help="which part to keep when cropping: 0 left, 0.5 middle, 1 right")
    parser.add_argument("--text-pos", type=float, default=None,
                        help="where the caption sits: 0 top of the screen, 1 bottom "
                             "(default: top of the clip, or between face cam and gameplay)")
    parser.add_argument("--cam",
                        help="for game clips: where the streamer's face cam is in the source, "
                             "as x,y,width,height in fractions of the frame, e.g. 0,0.427,0.202,0.225. "
                             "Puts the face cam on top and the gameplay under it")
    parser.add_argument("--credit", action="store_true",
                        help="also print 'Clip from <streamer>' under the clip")
    parser.add_argument("--source", help="original link, for the note, when using --file")
    parser.add_argument("--name", help="file name for the result (defaults to streamer + title)")
    parser.add_argument("--no-note", action="store_true", help="do not write an Obsidian note")
    parser.add_argument("--allow-reuse", action="store_true",
                        help="make the clip even if its source was used before (tests only)")
    args = parser.parse_args()

    # Never make the same source clip twice: it would be posted twice.
    origin = args.source or args.url
    if origin and not args.no_note and not args.allow_reuse:
        used = already_used(origin)
        if used:
            sys.exit(f"STOP: this source clip was already used ({used.name}). "
                     "Pick a different clip; do not make this one again.")

    title = args.title if args.keep_case else args.title.upper()
    name = slugify(args.name or f"{args.streamer} {args.title}")
    src = download(args.url, name) if args.url else Path(args.file).expanduser().resolve()
    if not src.exists():
        sys.exit(f"Cannot find {src}")

    dest = READY / f"{name}.mp4"
    credit = f"Clip from {args.streamer}" if args.credit else ""
    cam = None
    if args.cam:
        cam = tuple(float(part) for part in args.cam.split(","))
        if len(cam) != 4 or not all(0 <= part <= 1 for part in cam):
            sys.exit("--cam needs four fractions between 0 and 1: x,y,width,height")
    text_pos = None if args.text_pos is None else min(0.95, max(0.05, args.text_pos))
    fill = args.fill if args.fill is not None else (0.84 if cam else 0.72)
    length = build(src, dest, title, credit, seconds(args.start), seconds(args.end),
                   min(1.0, max(0.3, fill)), min(1.0, max(0.0, args.focus)),
                   text_pos, cam)
    print(f"Video: {dest}  ({length:.0f}s)")
    if not args.no_note:
        print(f"Note:  {write_note(dest, args, title, length)}")


if __name__ == "__main__":
    main()
