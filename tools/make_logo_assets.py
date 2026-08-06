from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
PNG_PATH = ASSETS / "nettopo_logo.png"
ICO_PATH = ASSETS / "nettopo_logo.ico"


def lerp(a: int, b: int, t: float) -> int:
    return round(a + (b - a) * max(0.0, min(1.0, t)))


def blend(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(lerp(a, b, t) for a, b in zip(c1, c2))


def color_ramp(t: float) -> tuple[int, int, int]:
    purple = (155, 92, 255)
    blue = (39, 110, 241)
    cyan = (34, 211, 238)
    if t < 0.5:
        return blend(purple, blue, t / 0.5)
    return blend(blue, cyan, (t - 0.5) / 0.5)


def rounded_rect_mask(x: float, y: float, left: float, top: float, right: float, bottom: float, radius: float) -> bool:
    if left + radius <= x <= right - radius and top <= y <= bottom:
        return True
    if left <= x <= right and top + radius <= y <= bottom - radius:
        return True
    centers = [
        (left + radius, top + radius),
        (right - radius, top + radius),
        (left + radius, bottom - radius),
        (right - radius, bottom - radius),
    ]
    return any((x - cx) ** 2 + (y - cy) ** 2 <= radius ** 2 for cx, cy in centers)


def line_distance(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> tuple[float, float]:
    dx = bx - ax
    dy = by - ay
    if dx == 0 and dy == 0:
        return math.hypot(px - ax, py - ay), 0.0
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy)), t


def over(
    bottom: tuple[int, int, int, int],
    top: tuple[int, int, int, int],
) -> tuple[int, int, int, int]:
    br, bg, bb, ba = bottom
    tr, tg, tb, ta = top
    top_a = ta / 255
    bottom_a = ba / 255
    out_a = top_a + bottom_a * (1 - top_a)
    if out_a <= 0:
        return (0, 0, 0, 0)
    return (
        round((tr * top_a + br * bottom_a * (1 - top_a)) / out_a),
        round((tg * top_a + bg * bottom_a * (1 - top_a)) / out_a),
        round((tb * top_a + bb * bottom_a * (1 - top_a)) / out_a),
        round(out_a * 255),
    )


def render(size: int) -> bytes:
    pixels: list[tuple[int, int, int, int]] = []
    scale = size / 256
    midnight = (2, 6, 23)
    deep_blue = (11, 42, 95)
    node_fill = (7, 27, 53)
    white_cyan = (223, 250, 255)
    white_violet = (239, 231, 255)
    nodes = [(128, 60), (77, 116), (180, 116), (128, 196)]
    links = [
        (77, 116, 128, 60),
        (128, 60, 180, 116),
        (77, 116, 180, 116),
        (77, 116, 128, 196),
        (180, 116, 128, 196),
    ]

    for y in range(size):
        for x in range(size):
            sx = x / scale
            sy = y / scale
            pixel = (0, 0, 0, 0)
            if rounded_rect_mask(sx, sy, 16, 16, 240, 240, 52):
                bg_t = (sx * 0.25 + sy * 0.75) / 256
                pixel = (*blend(deep_blue, midnight, bg_t), 255)

            for ax, ay, bx, by in links:
                distance, t = line_distance(sx, sy, ax, ay, bx, by)
                ramp_t = ((ax + (256 - ay)) * (1 - t) + (bx + (256 - by)) * t) / 512
                color = color_ramp(ramp_t)
                if distance <= 15:
                    pixel = over(pixel, (*color, 42))
                if distance <= 8:
                    pixel = over(pixel, (*color, 255))

            for cx, cy in nodes:
                dist = math.hypot(sx - cx, sy - cy)
                ramp_t = (cx + (256 - cy)) / 512
                color = color_ramp(ramp_t)
                if dist <= 30:
                    pixel = over(pixel, (*color, 48))
                if dist <= 29:
                    pixel = over(pixel, (*color, 255))
                if dist <= 19:
                    pixel = over(pixel, (*node_fill, 255))
                if dist <= 8:
                    dot = white_cyan if cx >= 128 else white_violet
                    pixel = over(pixel, (*dot, 255))
            pixels.append(pixel)

    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            row.extend(pixels[y * size + x])
        rows.append(bytes(row))
    raw = b"".join(rows)
    chunks = [
        png_chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)),
        png_chunk(b"IDAT", zlib.compress(raw, 9)),
        png_chunk(b"IEND", b""),
    ]
    return b"\x89PNG\r\n\x1a\n" + b"".join(chunks)


def png_chunk(kind: bytes, payload: bytes) -> bytes:
    return (
        struct.pack(">I", len(payload))
        + kind
        + payload
        + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
    )


def write_ico(png_bytes: bytes) -> None:
    header = struct.pack("<HHH", 0, 1, 1)
    directory = struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(png_bytes), 6 + 16)
    ICO_PATH.write_bytes(header + directory + png_bytes)


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    png = render(256)
    write_bytes_if_possible(PNG_PATH, png)
    write_ico_if_possible(png)
    print(f"Logo genere: {PNG_PATH}")
    print(f"Icone generee: {ICO_PATH}")


def write_bytes_if_possible(path: Path, content: bytes) -> None:
    try:
        path.write_bytes(content)
    except PermissionError:
        if path.exists():
            print(f"Fichier verrouille conserve: {path}")
            return
        raise


def write_ico_if_possible(png_bytes: bytes) -> None:
    try:
        write_ico(png_bytes)
    except PermissionError:
        if ICO_PATH.exists():
            print(f"Fichier verrouille conserve: {ICO_PATH}")
            return
        raise


if __name__ == "__main__":
    main()
