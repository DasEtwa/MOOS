"""Regenerate the original MOOS preview PNG marks using only the standard library."""
from math import atan2, cos, hypot, pi, sin, sqrt
from pathlib import Path
import struct
import zlib

HERE = Path(__file__).parent / "theme"
WHITE = (233, 245, 237)
GREEN = (126, 223, 153)
LIGHT = (167, 234, 162)


def stroke(x, y, x1, y1, x2, y2, radius):
    dx, dy = x2 - x1, y2 - y1
    t = min(1, max(0, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy)))
    return hypot(x - x1 - t * dx, y - y1 - t * dy) < radius


def leaf(x, y, tip, base, spread):
    dx, dy = base[0] - tip[0], base[1] - tip[1]
    length = hypot(dx, dy)
    ux, uy = dx / length, dy / length
    along = ((x - tip[0]) * ux + (y - tip[1]) * uy) / length
    across = (y - tip[1]) * ux - (x - tip[0]) * uy
    return 0 < along < 1 and abs(across) < spread * sin(pi * along) ** 0.9


def sprout(x, y):
    if leaf(x, y, (0.90, 0.13), (0.49, 0.55), 0.11):
        return LIGHT
    if leaf(x, y, (0.12, 0.24), (0.51, 0.61), 0.11):
        return GREEN
    if stroke(x, y, 0.50, 0.88, 0.50, 0.58, 0.028) or stroke(x, y, 0.50, 0.58, 0.63, 0.39, 0.028):
        return GREEN
    return None


def power(x, y):
    radius = hypot(x - 0.5, y - 0.53)
    if 0.26 < radius < 0.34 and (y >= 0.47 or abs(x - 0.5) > 0.14):
        return WHITE
    return WHITE if stroke(x, y, 0.50, 0.15, 0.50, 0.48, 0.041) else None


def settings(x, y):
    dx, dy = x - 0.5, y - 0.5
    radius = hypot(dx, dy)
    edge = 0.31 + 0.055 * max(0, cos(8 * atan2(dy, dx))) ** 0.5
    return WHITE if 0.14 < radius < edge else None


def arrow(x, y):
    for line in [(0.20, 0.50, 0.78, 0.50), (0.56, 0.28, 0.78, 0.50), (0.56, 0.72, 0.78, 0.50)]:
        if stroke(x, y, *line, 0.039):
            return WHITE
    return None


def search(x, y):
    if 0.19 < hypot(x - 0.42, y - 0.42) < 0.26:
        return WHITE
    return WHITE if stroke(x, y, 0.58, 0.58, 0.80, 0.80, 0.039) else None


def folder(x, y):
    if 0.13 < x < 0.87 and 0.38 < y < 0.75:
        return WHITE if not (0.20 < x < 0.80 and 0.45 < y < 0.68) else None
    if 0.13 < x < 0.47 and 0.27 < y <= 0.38:
        return WHITE
    return None


def network(x, y):
    dx, dy = x - 0.5, y - 0.76
    radius = hypot(dx, dy)
    if radius < 0.066 or (dy < -abs(dx) * 0.88 and
                          any(abs(radius - r) < 0.043 for r in (0.21, 0.37, 0.53))):
        return WHITE
    return None


def ethernet(x, y):
    outline = (
        (0.22, 0.65, 0.22, 0.35), (0.22, 0.35, 0.78, 0.35),
        (0.78, 0.35, 0.78, 0.65), (0.78, 0.65, 0.22, 0.65),
        (0.37, 0.16, 0.37, 0.35), (0.63, 0.16, 0.63, 0.35),
        (0.50, 0.65, 0.50, 0.88),
    )
    return WHITE if any(stroke(x, y, *line, 0.046) for line in outline) else None


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def render(name, size, sample):
    raw = bytearray()
    for y in range(size):
        raw.append(0)
        for x in range(size):
            colors = [
                color for ky in range(4) for kx in range(4)
                if (color := sample((x + (kx + 0.5) / 4) / size, (y + (ky + 0.5) / 4) / size))
            ]
            raw.extend((*[sum(c[i] for c in colors) // len(colors) for i in range(3)], round(255 * len(colors) / 16)) if colors else (0, 0, 0, 0))
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    (HERE / f"{name}.png").write_bytes(
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
    )


if __name__ == "__main__":
    for name, size, sample in [("sprout", 96, sprout), ("power", 32, power), ("settings", 32, settings), ("arrow", 32, arrow), ("search", 32, search), ("folder", 32, folder), ("network", 20, network), ("ethernet", 20, ethernet)]:
        render(name, size, sample)
