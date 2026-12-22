"""The noise meter as a picture: a dial, green to the limit and red over it."""
import base64
import math
from xml.sax.saxutils import escape

LOW, HIGH = 30, 90          # the ends of the dial, dB
GREEN, AMBER, RED = "#3ecf8e", "#ffb347", "#ff5c5c"
#: the dial is amber this many dB before the limit
NEAR = 5


def _point(db, radius):
    """Where ``db`` is on the dial: LOW to the left, HIGH to the right."""
    part = (min(HIGH, max(LOW, db)) - LOW) / (HIGH - LOW)
    angle = math.pi * (1 - part)
    return f"{300 + radius * math.cos(angle):.1f} {330 - radius * math.sin(angle):.1f}"


def _arc(a, b, colour):
    return (f'<path d="M{_point(a, 220)} A220 220 0 0 1 {_point(b, 220)}" stroke="{colour}" '
            'stroke-width="44" fill="none"/>')


def svg(db, limit, loud, about, title):
    """``about`` is a text with {db} in it, ``title`` what is watched."""
    colour = RED if loud or db > limit else AMBER if db > limit - NEAR else GREEN
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 520" font-family="sans-serif" text-anchor="middle">'
        '<rect width="600" height="520" fill="#101820"/>'
        + _arc(LOW, limit - NEAR, GREEN) + _arc(limit - NEAR, limit, AMBER) + _arc(limit, HIGH, RED)
        + f'<path d="M300 330 L{_point(db, 185)}" stroke="#fff" stroke-width="14" stroke-linecap="round"/>'
        '<circle cx="300" cy="330" r="20" fill="#fff"/>'
        f'<text x="300" y="425" font-size="62" font-weight="bold" fill="{colour}">'
        f'{escape(about.format(db=round(db)))}</text>'
        f'<text x="300" y="485" font-size="38" fill="#c7d0dc">{escape(title)}</text></svg>')


def picture(*args):
    """The same, as an address a screen can show."""
    return "data:image/svg+xml;base64," + base64.b64encode(svg(*args).encode("utf-8")).decode("ascii")
