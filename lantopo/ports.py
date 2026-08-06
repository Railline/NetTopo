from __future__ import annotations

import re


PORT_PREFIX_ALIASES = (
    ("twentyfivegigabitethernet", "twe"),
    ("hundredgigabitethernet", "hu"),
    ("fortygigabitethernet", "fo"),
    ("tengigabitethernet", "te"),
    ("gigabitethernet", "gi"),
    ("fastethernet", "fa"),
    ("port-channel", "po"),
    ("portchannel", "po"),
    ("ethernet", "eth"),
)


def port_key(value: str) -> str:
    text = re.sub(r"\s+", "", str(value).strip().lower())
    for full_name, abbreviation in PORT_PREFIX_ALIASES:
        if text.startswith(full_name):
            return abbreviation + text[len(full_name):]
    return text
