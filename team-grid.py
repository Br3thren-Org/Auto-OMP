"""Even tmux layouts for a grid of 1 to 32 tiles (for the live view: autoteam/view.py, which imports this).

  layout(width, height, tiles)    a layout for `tmux select-layout`, or None when the tiles can't fit

tmux's own `tiled` layout always uses a near-square grid and stretches whatever is left over on the
last row, so 15 tiles end in two slivers and one huge one. Here every row gets the same number of
tiles, or one fewer, and the shape that gives the smallest tile the most room wins.
"""
TILE_W, TILE_H = 80, 24  # the screen a tile would like to show


def split(total, parts):
    """total cells in parts that differ by at most one."""
    return [total // parts + (i < total % parts) for i in range(parts)]


def sizes(w, h, counts):
    """Tile widths per row and row heights, or None if a tile would vanish. Tiles are separated by
    one cell; the top row is one higher because its title line comes out of it."""
    rows = len(counts)
    inner = h - rows  # rows - 1 separators and the top title
    if inner < rows or any(w - (c - 1) < 2 * c for c in counts):
        return None
    heights = split(inner, rows)
    heights[0] += 1
    return [split(w - (c - 1), c) for c in counts], heights


def shape(w, h, n):
    """Tiles per row, top to bottom."""
    best = None
    for rows in range(1, n + 1):
        counts = split(n, rows)
        got = sizes(w, h, counts)
        if not got:
            continue
        widths, heights = got
        room = min(min(map(min, widths)) / TILE_W, min(heights[1:] + [heights[0] - 1]) / TILE_H, 1)
        score = room * (1 if n % rows == 0 else 0.75)  # equal tiles are worth some room
        if best is None or score > best[0] + 1e-9:
            best = (score, counts)
    return best and best[1]


def checksum(s):
    c = 0
    for ch in s:
        c = ((c >> 1) + ((c & 1) << 15) + ord(ch)) & 0xFFFF
    return c


def shares(sizes):
    """Sizes as psmux keeps them, in whole percents: as many as give each its size again when they are rounded down, and the last one the rest."""
    out = []
    for size in sizes[:-1]:
        out.append(min(-(-100 * size // sum(sizes)), 100 - sum(out)))
    return [*out, 100 - sum(out)]


def layout(w, h, n, hints=0):
    """hints: lines below the tiles, for psmux (system/windows.py), which takes percents, and whose titles are part of every tile alike."""
    counts = shape(w, h - 2 * hints, n)
    if not counts:
        return None
    if hints:
        rows, pane = [], 0
        for high, c in zip(shares(split(h - len(counts) - hints, len(counts)) + [hints]), [*counts, 1]):
            cells = [f"{wide}x{high},0,0,{pane + i}" for i, wide in enumerate(shares(split(w - (c - 1), c)))]
            rows.append(cells[0] if c == 1 else f"100x{high},0,0{{{','.join(cells)}}}")
            pane += c
        body = f"100x100,0,0[{','.join(rows)}]"
        return f"{checksum(body):04x},{body}"
    widths, heights = sizes(w, h, counts)
    pane, y, rows = 0, 0, []
    for ws, rh in zip(widths, heights):
        x, cells = 0, []
        for cw in ws:
            cells.append(f"{cw}x{rh},{x},{y},{pane}")
            x, pane = x + cw + 1, pane + 1
        rows.append(cells[0] if len(cells) == 1 else f"{w}x{rh},0,{y}{{{','.join(cells)}}}")
        y += rh + 1
    body = rows[0] if len(rows) == 1 else f"{w}x{h},0,0[{','.join(rows)}]"
    return f"{checksum(body):04x},{body}"
