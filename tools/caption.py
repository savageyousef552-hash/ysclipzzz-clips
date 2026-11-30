#!/usr/bin/env python3
"""Draws a TikTok-style caption: black text on white rounded boxes, one box per
line, centred, on a transparent background. Emoji render in full colour.

This is the same picture tools/caption.swift draws on the Mac, done with Pillow
so it also runs on Linux (the cloud).

usage: caption.py <out.png> <font size> <canvas width> <max text width> <text>
Prints the size of the image it wrote, as "width height".
"""
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
SMOOTH = 4            # the boxes are drawn this many times bigger, then shrunk
EMOJI_SCALE = 1.08    # emoji size compared with the letters
EMOJI_GAP = 0.03      # space on each side of an emoji, as a share of font size
EMOJI_MIN_WIDTH = 1.1 # narrow emoji still take this much room, like on the Mac

# One emoji as people see it: a flag, or a symbol with any skin tone, variation
# mark or joined-on symbols that belong to it.
_PIECE = "[☀-➿⬀-⯿\U0001F000-\U0001FAFF]"
_MARK = "[️\U0001F3FB-\U0001F3FF]"
EMOJI = re.compile(
    "[\U0001F1E6-\U0001F1FF]{2}"
    f"|{_PIECE}{_MARK}*(?:‍{_PIECE}{_MARK}*)*"
)


def text_font(size):
    """The semibold sans the captions use. Inter is the closest free match to
    the Mac system font; the others are fallbacks that are always installed."""
    fonts = Path("/usr/share/fonts")
    candidates = sorted((HERE / "fonts").glob("*.[ot]tf"))
    if fonts.is_dir():
        # Inter Display is the tighter cut made for big text, closest to the Mac.
        candidates += sorted(fonts.rglob("InterDisplay-SemiBold.[ot]tf"))
        candidates += sorted(fonts.rglob("Inter-SemiBold.[ot]tf"))
        candidates += sorted(fonts.rglob("Inter*Variable*.ttf"))
    candidates += [
        Path("/System/Library/Fonts/SFNS.ttf"),
        fonts / "truetype/liberation/LiberationSans-Bold.ttf",
        fonts / "truetype/liberation2/LiberationSans-Bold.ttf",
        fonts / "truetype/dejavu/DejaVuSans-Bold.ttf",
        Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
    ]
    for path in candidates:
        if not path.exists():
            continue
        try:
            font = ImageFont.truetype(str(path), size)
        except OSError:
            continue
        try:
            # Fonts with adjustable weight: ask for semibold (600).
            axes = font.get_variation_axes()
            font.set_variation_by_axes([
                600 if "eight" in str(axis.get("name", "")) else axis["default"]
                for axis in axes
            ])
        except (OSError, AttributeError, KeyError, TypeError):
            pass
        sys.stderr.write(f"caption font: {path}\n")
        return font
    sys.exit("No usable font found for the caption.")


def emoji_font():
    """Colour emoji fonts only come in fixed sizes, so load one and scale."""
    for path, native in (
        ("/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf", 109),
        ("/System/Library/Fonts/Apple Color Emoji.ttc", 160),
        ("/System/Library/Fonts/Apple Color Emoji.ttc", 96),
    ):
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, native), native
            except OSError:
                continue
    return None, 0


class Caption:
    def __init__(self, size):
        self.size = size
        self.font = text_font(round(size))
        self.emoji, self.native = emoji_font()
        self.cache = {}

    def glyph(self, cluster):
        """One emoji as a small picture at caption size, or None."""
        if cluster in self.cache:
            return self.cache[cluster]
        picture = None
        if self.emoji:
            n = self.native
            sheet = Image.new("RGBA", (n * 4, n * 3), (0, 0, 0, 0))
            try:
                ImageDraw.Draw(sheet).text((n, n), cluster, font=self.emoji,
                                           embedded_color=True)
                box = sheet.getbbox()
            except (OSError, ValueError):
                box = None
            if box:
                ratio = self.size * EMOJI_SCALE / n
                cut = sheet.crop(box)
                small = cut.resize(
                    (max(1, round(cut.width * ratio)), max(1, round(cut.height * ratio))),
                    Image.LANCZOS)
                # Centre it in a slot of a set width so narrow emoji do not
                # crowd the word before them.
                slot = max(small.width, round(self.size * EMOJI_MIN_WIDTH))
                picture = Image.new("RGBA", (slot, small.height), (0, 0, 0, 0))
                picture.paste(small, ((slot - small.width) // 2, 0))
        self.cache[cluster] = picture
        return picture

    def runs(self, line):
        """Split a line into ('text', str) and ('emoji', picture) pieces."""
        pieces, at = [], 0
        for match in EMOJI.finditer(line):
            picture = self.glyph(match.group())
            if picture is None:
                continue          # no emoji font: leave it to the text font
            if match.start() > at:
                pieces.append(("text", line[at:match.start()]))
            pieces.append(("emoji", picture))
            at = match.end()
        if at < len(line):
            pieces.append(("text", line[at:]))
        return pieces

    def width(self, line):
        gap = self.size * EMOJI_GAP
        total = 0.0
        for kind, piece in self.runs(line):
            total += self.font.getlength(piece) if kind == "text" else piece.width + gap * 2
        return total

    def wrap(self, text, limit, hard_limit):
        """Greedy word wrap by measured width, the way TikTok's text tool wraps.

        An emoji never drops to a line of its own: it stays with the words
        before it as long as the line still fits on the canvas (hard_limit).
        """
        lines, current = [], ""
        for word in text.split():
            candidate = word if not current else current + " " + word
            only_emoji = bool(current) and not EMOJI.sub("", word)
            if (not current or self.width(candidate) <= limit
                    or (only_emoji and self.width(candidate) <= hard_limit)):
                current = candidate
            else:
                lines.append(current)
                current = word
        if current:
            lines.append(current)
        return lines or [" "]

    def draw(self, text, canvas_w, limit):
        size = self.size
        pitch = round(size * 1.32)
        pad_x = round(size * 0.42)
        lines = self.wrap(text, limit, canvas_w - pad_x * 2 - 8)
        radius = round(size * 0.30)
        margin = 4
        canvas_h = len(lines) * pitch + margin * 2
        text_widths = [self.width(line) for line in lines]
        widths = [w + pad_x * 2 for w in text_widths]

        # Boxes first. A box grows into a neighbour that is at least as wide, so
        # the joins between lines stay solid and only outside corners look round.
        k = SMOOTH
        big = Image.new("RGBA", (canvas_w * k, canvas_h * k), (0, 0, 0, 0))
        pen = ImageDraw.Draw(big)
        for i, w in enumerate(widths):
            top = margin + i * pitch
            bottom = top + pitch
            if i > 0 and widths[i - 1] >= w:
                top -= radius
            if i < len(widths) - 1 and widths[i + 1] >= w:
                bottom += radius
            left = (canvas_w - w) / 2
            pen.rounded_rectangle(
                [left * k, top * k, (left + w) * k - 1, bottom * k - 1],
                radius=radius * k, fill=(255, 255, 255, 255))
        image = big.resize((canvas_w, canvas_h), Image.LANCZOS)

        pen = ImageDraw.Draw(image)
        ascent, descent = self.font.getmetrics()
        gap = size * EMOJI_GAP
        for i, line in enumerate(lines):
            line_top = margin + i * pitch
            baseline = line_top + (pitch - (ascent + descent)) / 2 + ascent
            x = (canvas_w - text_widths[i]) / 2
            for kind, piece in self.runs(line):
                if kind == "text":
                    pen.text((x, baseline), piece, font=self.font,
                             fill=(0, 0, 0, 255), anchor="ls")
                    x += self.font.getlength(piece)
                else:
                    y = line_top + (pitch - piece.height) / 2
                    image.alpha_composite(piece, (round(x + gap), round(y)))
                    x += piece.width + gap * 2
        return image


def main():
    try:
        out, size, canvas_w, limit, text = (
            sys.argv[1], float(sys.argv[2]), int(float(sys.argv[3])),
            float(sys.argv[4]), sys.argv[5])
    except (IndexError, ValueError):
        sys.exit("usage: caption.py <out.png> <font size> <canvas width> <max text width> <text>")
    image = Caption(size).draw(text, canvas_w, limit)
    image.save(out)
    print(f"{image.width} {image.height}")


if __name__ == "__main__":
    main()
