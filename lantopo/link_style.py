from __future__ import annotations


SPEED_STYLES = [
    ("10", "10 Mb/s", "#d96c75"),
    ("100", "100 Mb/s", "#e6b450"),
    ("1000", "1 Gb/s", "#4ac99b"),
    ("10000", "10 Gb/s+", "#4f92ff"),
    ("unknown", "Inconnue", "#6f8396"),
]


def speed_key(value: str) -> str:
    text = value.strip().lower().replace(" ", "")
    if not text:
        return "unknown"
    if any(token in text for token in ("10000", "10g", "10gb")):
        return "10000"
    if any(token in text for token in ("1000", "1g", "1gb")):
        return "1000"
    if "100" in text:
        return "100"
    if "10" in text:
        return "10"
    return "unknown"


def speed_color(value: str) -> str:
    key = speed_key(value)
    for style_key, _label, color in SPEED_STYLES:
        if style_key == key:
            return color
    return "#6f8396"
