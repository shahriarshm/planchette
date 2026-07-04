"""CLI banner: the icon + wordmark with an oh-my-logo-style diagonal gradient."""
import os
import sys
from importlib.metadata import PackageNotFoundError, version

MARK = """
      ▄▄▄▄▄▄▄▄▄
    ▄█████ █████▄
   ██████   ██████
  ████         ████
  ███████   ███████
   ▀██████ ██████▀
    ▀███████████▀
     ▀█████████▀
      ▀███████▀
       ▀█████▀
        ▀███▀
         ▀█▀
          ▀
""".strip("\n")

# small mark for tight spots (agent panel log); block/space chars only —
# the panel's log renderer recognizes art lines by exactly that charset
MINI = """
  ▄▄▄▄▄▄▄
 ████ ████
███     ███
 ████ ████
  ▀█████▀
   ▀███▀
    ▀█▀
     ▀
""".strip("\n")

# 3x5 block font, only the letters the wordmark needs
_FONT = {
    "P": ["###", "#.#", "###", "#..", "#.."],
    "L": ["#..", "#..", "#..", "#..", "###"],
    "A": [".#.", "#.#", "###", "#.#", "#.#"],
    "N": ["###", "#.#", "#.#", "#.#", "#.#"],
    "C": ["###", "#..", "#..", "#..", "###"],
    "H": ["#.#", "#.#", "###", "#.#", "#.#"],
    "E": ["###", "#..", "###", "#..", "###"],
    "T": ["###", ".#.", ".#.", ".#.", ".#."],
}

_GOLD = (227, 184, 119)     # gradient start
_VIOLET = (154, 127, 232)   # gradient end


def _word(text: str) -> list[str]:
    return [" ".join(_FONT[ch][row] for ch in text).replace(".", " ").replace("#", "█")
            for row in range(5)]


def mini_logo() -> str:
    """MINI mark with the wordmark on its right — the agent panel's header.
    Block/space chars only, so the panel's art detection styles every row."""
    rows = [r.ljust(14) for r in MINI.split("\n")]
    for i, wl in enumerate(_word("PLANCHETTE")):
        rows[1 + i] += wl
    return "\n".join(r.rstrip() for r in rows)


def _version() -> str:
    try:
        return version("planchette")
    except PackageNotFoundError:
        return "dev"


def render(color: bool, unicode_ok: bool = True) -> str:
    mark = MARK.split("\n")
    pad = max(len(ln) for ln in mark) + 3
    rows = [ln.ljust(pad) for ln in mark]
    for i, wl in enumerate(_word("PLANCHETTE")):
        rows[3 + i] += wl
    rows[9] += f"v{_version()} — point at any window, let an agent drive it"
    rows[10] += "start: planchette pick"
    if not unicode_ok:
        rows = [r.replace("█", "#").replace("▄", "#").replace("▀", "#").replace("—", "-")
                for r in rows]
    if not color:
        return "\n".join(r.rstrip() for r in rows)

    h, w = len(rows), max(len(r) for r in rows)
    out = []
    for y, row in enumerate(rows):
        line = []
        for x, ch in enumerate(row.rstrip()):
            if ch == " ":
                line.append(ch)
                continue
            t = (x / (w - 1) + y / (h - 1)) / 2  # diagonal, per char
            r, g, b = (round(a + (z - a) * t) for a, z in zip(_GOLD, _VIOLET))
            line.append(f"\x1b[38;2;{r};{g};{b}m{ch}")
        out.append("".join(line) + "\x1b[0m")
    return "\n".join(out)


def print_banner(stream=None) -> None:
    stream = stream or sys.stdout
    color = ((stream.isatty() or os.environ.get("FORCE_COLOR"))
             and not os.environ.get("NO_COLOR"))
    unicode_ok = "utf" in (getattr(stream, "encoding", "") or "").lower()
    print(render(bool(color), unicode_ok), file=stream)
