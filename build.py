#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["fonttools==4.60.1", "brotli==1.1.0", "uharfbuzz==0.51.6"]
# ///
"""Render projects.toml and icons/ into the SVG cards the README shows.

Text becomes outlines because an SVG in an <img> cannot load web fonts.
"""

import io
import re
import shutil
import tomllib
import urllib.request
from pathlib import Path

import uharfbuzz as hb
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.ttLib import TTFont

ROOT = Path(__file__).parent
OUT = ROOT / "cards"
FONT_URL = (
    "https://cdn.jsdelivr.net/npm/@fontsource-variable/source-sans-3@5.3.1"
    "/files/source-sans-3-latin-wght-normal.woff2"
)

THEMES = {
    "light": {"card": "#faf7f1", "line": "#1f1d1a", "line_opacity": 0.14, "ink": "#1f1d1a", "soft": "#59554f", "accent": "#c8431c"},
    "dark": {"card": "#1f1d1a", "line": "#f4efe6", "line_opacity": 0.16, "ink": "#f4efe6", "soft": "#b8b2a7", "accent": "#f58a66"},
}
TECH_COLORS = {
    "Rust": "#dea584", "TypeScript": "#3178c6", "C++": "#f34b7d",
    "Kotlin": "#a97bff", "Go": "#00add8", "Shell": "#89e051",
}  # fmt: skip
GLYPHS = {
    "play": '<path transform="translate(-6)" d="M7 4.2v15.6a1 1 0 0 0 1.5.86l13-7.8a1 1 0 0 0 0-1.72l-13-7.8A1 1 0 0 0 7 4.2Z" fill="{c}"/>',
    "github": '<path transform="scale(1.5)" fill="{c}" d="M8 0c4.42 0 8 3.58 8 8a8.013 8.013 0 0 1-5.45 7.59c-.4.08-.55-.17-.55-.38 0-.27.01-1.13.01-2.2 0-.75-.25-1.23-.54-1.48 1.78-.2 3.65-.88 3.65-3.95 0-.88-.31-1.59-.82-2.15.08-.2.36-1.02-.08-2.12 0 0-.67-.22-2.2.82-.64-.18-1.32-.27-2-.27-.68 0-1.36.09-2 .27-1.53-1.03-2.2-.82-2.2-.82-.44 1.1-.16 1.92-.08 2.12-.51.56-.82 1.28-.82 2.15 0 3.06 1.86 3.75 3.64 3.95-.23.2-.44.55-.51 1.07-.46.21-1.61.55-2.33-.66-.15-.24-.6-.83-1.23-.82-.67.01-.27.38.01.53.34.19.73.9.82 1.13.16.45.68 1.31 2.69.94 0 .67.01 1.3.01 1.49 0 .21-.15.45-.55.38A7.995 7.995 0 0 1 0 8c0-4.42 3.58-8 8-8Z"/>',
    "package": '<g fill="none" stroke="{c}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2.5 21 7.3v9.4L12 21.5 3 16.7V7.3Z"/><path d="M3.3 7.5 12 12l8.7-4.5M12 12v9.3M7.5 4.9l8.8 4.7"/></g>',
}
CARD_W, TILE_W, H, INSET = 400, 198, 140, 4
NARROW_W, SMALL_W, WIDE_W, BUTTON_H = 132, 136, 286, 70


def load_face():
    with urllib.request.urlopen(FONT_URL) as response:
        font = TTFont(io.BytesIO(response.read()))
    font.flavor = None
    buffer = io.BytesIO()
    font.save(buffer)
    return hb.Face(buffer.getvalue())


FACE = load_face()


class Text:
    """A line of text as outlines, with its width in pixels."""

    def __init__(self, string, size, weight, tracking=0.0):
        font = hb.Font(FACE)
        font.set_variations({"wght": weight})
        buffer = hb.Buffer()
        buffer.add_str(string)
        buffer.guess_segment_properties()
        hb.shape(font, buffer)
        if any(info.codepoint == 0 for info in buffer.glyph_infos):
            raise ValueError(f"The font lacks a character of {string!r}")
        self.scale = size / FACE.upem
        self.glyphs = []
        x = 0
        for info, pos in zip(buffer.glyph_infos, buffer.glyph_positions):
            pen = SVGPathPen(None, ntos=lambda v: f"{v:.0f}")
            font.draw_glyph_with_pen(info.codepoint, pen)
            self.glyphs.append((x + pos.x_offset, pen.getCommands()))
            x += pos.x_advance + tracking * FACE.upem
        self.width = x * self.scale

    def svg(self, x, y, fill):
        paths = "".join(f'<path transform="translate({gx:.0f})" d="{d}"/>' for gx, d in self.glyphs if d)
        return f'<g fill="{fill}" transform="translate({x:.1f} {y:.1f}) scale({self.scale:.5f} -{self.scale:.5f})">{paths}</g>'


def wrap(string, size, weight, max_width, max_lines):
    lines = [""]
    for word in string.split():
        candidate = f"{lines[-1]} {word}".strip()
        if Text(candidate, size, weight).width <= max_width:
            lines[-1] = candidate
        else:
            lines.append(word)
    if len(lines) > max_lines:
        raise ValueError(f"Too long for {max_lines} lines: {string!r}")
    return [Text(line, size, weight) for line in lines]


def truncate(string, size, weight, max_width):
    text = Text(string, size, weight)
    while text.width > max_width:
        string = string[:-1]
        text = Text(string.rstrip("-_./") + "…", size, weight)
    return text


def icon(slug, x, y, size):
    source = (ROOT / "icons" / f"{slug}.svg").read_text()
    view_box = re.search(r'viewBox="([^"]+)"', source)[1]
    inner = re.search(r"<svg[^>]*>(.*)</svg>", source, re.DOTALL)[1]
    return f'<svg x="{x}" y="{y}" width="{size}" height="{size}" viewBox="{view_box}">{inner}</svg>'


def document(width, height, body):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">{body}</svg>\n'
    )


def panel(width, theme, height=H, inset=INSET, radius=18):
    return (
        f'<rect x="{inset + 0.5}" y="{inset + 0.5}" width="{width - 2 * inset - 1}" height="{height - 2 * inset - 1}" rx="{radius}" '
        f'fill="{theme["card"]}" stroke="{theme["line"]}" stroke-opacity="{theme["line_opacity"]}"/>'
    )


def card(spec, theme):
    left, right = 110, CARD_W - 24
    name = Text(spec["name"], 20, 650, -0.01)
    lines = wrap(spec["text"], 15.5, 400, right - left, 2)
    tech = Text(spec["tech"], 13.5, 400) if "tech" in spec else None
    label = truncate(spec["label"], 14, 600, right - left - (tech.width + 28 if tech else 0))
    if name.width > right - left:
        raise ValueError(f"{spec['slug']}: name is too wide")

    y = (H - (20 + 21 * len(lines) + 24)) / 2 + 15
    body = [panel(CARD_W, theme), icon(spec["slug"], 24, (H - 68) / 2, 68), name.svg(left, y, theme["ink"])]
    for line in lines:
        y += 21
        body.append(line.svg(left, y + 2, theme["soft"]))
    y += 27
    body.append(label.svg(left, y, theme["accent"]))
    if tech:
        x = right - tech.width
        body.append(f'<circle cx="{x - 10:.1f}" cy="{y - 4.5:.1f}" r="5" fill="{TECH_COLORS[spec["tech"]]}"/>')
        body.append(tech.svg(x, y, theme["soft"]))
    return document(CARD_W, H, "".join(body))


ARROW = '<path d="M-10 0h9v9M-1 0l-11 11" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" transform="translate({x} {y})"/>'


def fit(string, size, weight, max_width):
    text = Text(string, size, weight, -0.01 if weight > 400 else 0)
    if text.width > max_width:
        raise ValueError(f"Too wide for its tile: {string!r}")
    return text


def tile(spec, theme, width=TILE_W, left=24, name_size=18, text_size=14.5):
    glyph = GLYPHS[spec["glyph"]].format(c=theme["accent"])
    space = width - 2 * left
    return document(
        width,
        H,
        panel(width, theme)
        + f'<g transform="translate({left} 27)">{glyph}</g>'
        + ARROW.format(c=theme["soft"], x=width - left + 1, y=30)
        + fit(spec["name"], name_size, 650, space).svg(left, 88, theme["ink"])
        + fit(spec["text"], text_size, 400, space).svg(left, 109, theme["soft"]),
    )


def button(spec, theme, width):
    left = 15
    space = width - 2 * left
    glyph = GLYPHS[spec["glyph"]].format(c=theme["accent"])
    arrow = ARROW.format(c=theme["soft"], x=width - left - 4, y=22) if width > SMALL_W else ""
    return document(
        width,
        BUTTON_H,
        panel(width, theme, BUTTON_H, 3, 14)
        + f'<g transform="translate({left} 17) scale(0.7)">{glyph}</g>'
        + arrow
        + fit(spec["name"], 15, 650, space - 24).svg(left + 24, 31, theme["ink"])
        + fit(spec["text"], 12.5, 400, space).svg(left, 53, theme["soft"]),
    )


def header(theme):
    title = Text("Samuel Bachmann", 60, 620, -0.035)
    size, gap, height = 66, 20, 90
    width = round(size + gap + title.width)
    return document(width, height, icon("samuelba", 0, 12, size) + title.svg(size + gap, 65, theme["ink"]))


def main():
    specs = tomllib.loads((ROOT / "projects.toml").read_text())
    images = {}
    for theme_name, theme in THEMES.items():
        images[f"header-{theme_name}"] = header(theme)
        for spec in specs["card"]:
            images[f"{spec['slug']}-{theme_name}"] = card(spec, theme)
        for spec in specs["tile"]:
            images[f"{spec['slug']}-{theme_name}"] = tile(spec, theme)
    for spec in specs["tile"]:
        images[f"{spec['slug']}-small"] = button(spec, THEMES["dark"], SMALL_W)
        images[f"{spec['slug']}-wide"] = button(spec, THEMES["dark"], WIDE_W)
        images[f"{spec['slug']}-narrow"] = tile(spec, THEMES["dark"], NARROW_W, 14, 15.5, 12)
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir()
    for name, svg in images.items():
        (OUT / f"{name}.svg").write_text(svg)
    print(f"Wrote {len(images)} images to {OUT}")


if __name__ == "__main__":
    main()
