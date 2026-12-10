"""Drawing helpers on top of fenn.py: a canvas that collects shapes, colours, gradients made of
bands, rounded shapes of any corners, and "layers" (a picture with a canvas drawn over it that
takes the clicks, because Fenn pictures themselves are not clickable)."""

import math

import fenn

_WIDTHS = {
    " ": 0.27, ".": 0.27, ",": 0.27, ":": 0.28, "%": 0.82, "/": 0.36, "-": 0.36, "'": 0.22, "·": 0.27,
    "i": 0.25, "l": 0.25, "j": 0.25, "t": 0.34, "f": 0.33, "r": 0.36, "m": 0.83, "w": 0.75,
    "I": 0.28, "M": 0.84, "W": 0.92, "!": 0.27, "(": 0.33, ")": 0.33,
}


def text_width(text, size, bold=False):
    """Rough width of a canvas label in points (Fenn gives no text metrics)."""
    w = 0.0
    for ch in str(text):
        if ch in _WIDTHS:
            w += _WIDTHS[ch]
        elif ch.isdigit():
            w += 0.58
        elif ch.isupper():
            w += 0.66
        elif ord(ch) > 0x2E80:
            w += 1.0
        else:
            w += 0.53
    return w * size * (1.07 if bold else 1.0)


def fit(text, size, width, bold=False):
    """text cut with an ellipsis so that it fits `width` points."""
    text = str(text)
    if text_width(text, size, bold) <= width:
        return text
    while len(text) > 1 and text_width(text + "…", size, bold) > width:
        text = text[:-1]
    return text.rstrip() + "…"


def hex6(color, fallback="#66C0F4"):
    c = str(color or "").strip().lstrip("#")
    return "#" + c[:6].upper() if len(c) >= 6 and all(x in "0123456789abcdefABCDEF" for x in c[:6]) else fallback


def _rgb(color):
    c = hex6(color)
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)


def mix(a, b, t):
    """Blend of two colours: t = 0 gives a, t = 1 gives b."""
    ra, rb = _rgb(a), _rgb(b)
    return "#" + "".join(f"{round(x + (y - x) * t):02X}" for x, y in zip(ra, rb))


def alpha(color, a):
    """color with alpha (0-255) as #RRGGBBAA."""
    return f"{hex6(color)}{max(0, min(255, int(a))):02X}"


def _r(v):
    return round(float(v), 1)


def rounded_points(x, y, w, h, radii, steps=5):
    """Corner points of a rectangle with its own radius at each corner (tl, tr, br, bl): a convex
    polygon, so Fenn fills it correctly."""
    if isinstance(radii, (int, float)):
        radii = (radii,) * 4
    tl, tr, br, bl = (max(0.0, min(r, w / 2, h / 2)) for r in radii)
    pts = []

    def corner(cx, cy, r, a0):
        if r <= 0.01:
            pts.append((cx, cy))
            return
        for i in range(steps + 1):
            a = math.radians(a0 + 90 * i / steps)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))

    corner(x + tl, y + tl, tl, 180)
    corner(x + w - tr, y + tr, tr, 270)
    corner(x + w - br, y + h - br, br, 0)
    corner(x + bl, y + h - bl, bl, 90)
    return pts


class Canvas:
    """Collects shapes; .node(id) gives the fenn canvas. y of a text or glyph is its vertical
    centre. `regions` remembers clickable areas so a click's (x, y) can be mapped to an action."""

    def __init__(self, width, height):
        self.w = width
        self.h = height
        self.shapes = []
        self.regions = []

    def rect(self, x, y, w, h, fill=None, radius=0, stroke=None, width=1):
        self.shapes.append(fenn.rect(_r(x), _r(y), _r(w), _r(h), fill=fill, radius=radius or None,
                                     stroke=stroke, width=width if stroke else None))

    def rrect(self, x, y, w, h, radii, fill):
        """A filled rectangle with its own radius at each corner (tl, tr, br, bl)."""
        self.polygon(rounded_points(x, y, w, h, radii), fill)

    def circle(self, x, y, r, fill=None, stroke=None, width=1):
        self.shapes.append(fenn.circle(_r(x), _r(y), _r(r), fill=fill, stroke=stroke,
                                       width=width if stroke else None))

    def line(self, points, color, width=2):
        self.shapes.append(fenn.line([(_r(x), _r(y)) for x, y in points], color=color, width=width))

    def arc(self, x, y, r, start, end, color, width=2):
        self.shapes.append(fenn.arc(_r(x), _r(y), _r(r), _r(start), _r(end), color=color, width=width))

    def text(self, x, y, value, size=13, color="text", anchor="start", bold=False):
        self.shapes.append(fenn.label(_r(x), _r(y), value, size=size, color=color, anchor=anchor,
                                      bold=bold or None))

    def polygon(self, points, fill):
        self.shapes.append(fenn.polygon([(round(float(x), 2), round(float(y), 2)) for x, y in points], fill=fill))

    def glyph(self, x, y, name, size=14, color="text", fill=False):
        self.shapes.append(fenn.glyph(_r(x), _r(y), name, size, color, fill or None))

    def region(self, x, y, w, h, action):
        self.regions.append((x, y, w, h, action))

    def hit(self, px, py):
        """The action of the topmost region under a click, or None."""
        for x, y, w, h, action in reversed(self.regions):
            if x <= px <= x + w and y <= py <= y + h:
                return action
        return None

    def node(self, id=None, tooltip=None):
        return fenn.canvas(self.h, self.shapes, width=self.w, id=id, tooltip=tooltip)


def band_fill(c, x, y, w, h, vertical, color, a0, a1, steps=8, radii=(0, 0, 0, 0)):
    """A fade of `color` from alpha a0 (at the top / left) to a1 (at the bottom / right) over the
    rectangle. Fenn has no gradients and two touching translucent shapes show a light seam where
    they meet, so each step is a shape that runs from the darker end up to its own boundary: the
    darkness is the layers piled up, and every edge is a single soft step. Rounded corners
    (tl, tr, br, bl) are respected where the shape touches them."""
    tl, tr, br, bl = radii
    dark_start = a0 >= a1
    # darkness wanted in step i (0..1), and the alpha of the layer that adds it
    want = [(a0 + (a1 - a0) * (i + .5) / steps) / 255 for i in range(steps)]
    order = range(steps - 1, -1, -1) if dark_start else range(steps)
    prev = 0.0
    layers_ = {}
    for i in order:                           # from the lighter end towards the darker end
        d = min(want[i], .995)
        layers_[i] = 0.0 if d <= prev else 1 - (1 - d) / (1 - prev)
        prev = max(prev, d)
    for i in range(steps):
        al = layers_[i]
        if al <= 0.03:
            continue
        t0, t1 = i / steps, (i + 1) / steps
        if dark_start:          # covers from the start edge to the end of step i
            lo, hi = 0.0, t1
        else:                   # covers from the start of step i to the end edge
            lo, hi = t0, 1.0
        if vertical:
            rect = (x, y + h * lo, w, h * (hi - lo))
            rad = (tl if lo == 0 else 0, tr if lo == 0 else 0, br if hi == 1 else 0, bl if hi == 1 else 0)
        else:
            rect = (x + w * lo, y, w * (hi - lo), h)
            rad = (tl if lo == 0 else 0, tr if hi == 1 else 0, br if hi == 1 else 0, bl if lo == 0 else 0)
        fill = alpha(color, al * 255)
        if any(rad):
            c.rrect(*rect, rad, fill)
        else:
            c.rect(*rect, fill=fill)


def gradient_rrect(c, x, y, w, h, radius, stops, steps=8, vertical=True):
    """A solid (opaque) gradient between colour stops [(0, "#..."), (1, "#...")], as bands."""
    def at(t):
        for (p0, c0), (p1, c1) in zip(stops, stops[1:]):
            if t <= p1:
                return mix(c0, c1, 0 if p1 == p0 else (t - p0) / (p1 - p0))
        return stops[-1][1]

    for i in range(steps):
        t0, t1 = i / steps, (i + 1) / steps
        col = at((t0 + t1) / 2)
        if vertical:
            y0, y1 = y + h * t0, y + h * t1
            rad = (radius if i == 0 else 0, radius if i == 0 else 0,
                   radius if i == steps - 1 else 0, radius if i == steps - 1 else 0)
            c.rrect(x, y0, w, y1 - y0 + (.5 if i < steps - 1 else 0), rad, col)
        else:
            x0, x1 = x + w * t0, x + w * t1
            rad = (radius if i == 0 else 0, radius if i == steps - 1 else 0,
                   radius if i == steps - 1 else 0, radius if i == 0 else 0)
            c.rrect(x0, y, x1 - x0 + (.5 if i < steps - 1 else 0), h, rad, col)


# --- layers ----------------------------------------------------------------------------------

def _gap_v(h):
    """An empty strip h points tall (a Fenn spacer is a square, so it would also widen the column)."""
    return fenn.canvas(round(h, 1), [], width=1)


def _gap_h(w):
    return fenn.canvas(1, [], width=round(w, 1))


def place(image, x, y, w, h, total_w, total_h):
    """`image` (a fenn.image) at (x, y) inside a transparent box of total_w x total_h."""
    rest = total_h - y - h
    column = ([_gap_v(y)] if y > 0.05 else []) + [fenn.row(([_gap_h(x)] if x > 0.05 else []) + [image], gap=0)]
    if rest > 0.05:
        column.append(_gap_v(rest))
    return fenn.column(column, gap=0)


def layers(height, *nodes):
    """Nodes of the same height drawn on top of each other (the last is the top and takes the
    clicks): a negative gap pulls each one back over the one before it."""
    return fenn.column(list(nodes), gap=-height)
