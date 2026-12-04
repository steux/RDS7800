#!/usr/bin/env python3
"""
Track builder for Highline Havoc (Atari 7800).

Every track is an original design: a closed centerline (tile coordinates on a 64x64 map of 8x8
tiles) whose nodes carry a height level (0 = ground, 1 = middle, 2 = high, 8 pixels per level).
Consecutive nodes on different levels are joined by a ramp. Where two road sections cross on
different levels, the upper one is a bridge over the lower one.

The world is drawn with an oblique "Marble Madness" projection: a surface at height h (pixels)
is drawn h lines higher on the screen, and the south-facing wall below its edge is visible.
The builder renders every track pixel by pixel (painter's algorithm, north to south), cuts the
picture into 8x8 tiles and keeps the distinct ones as the track's own character set (at most
128 tiles). It emits, for every track, in its own ROM bank:

  - the character set (8 x 256 bytes, sprites7800 format, at the start of the bank)
  - the screen map (64 x 64 character codes)
  - the collision map (64 x 64 bytes: type in the low nibble, height / 4 in the high nibble)

plus the per-track tables (palette, waypoints, start grid, crates, names) in src/gen/tracks.c,
and previews in resources/track_N.png.
"""
import math
import os
import random
import subprocess
import sys

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(ROOT, "resources")
GEN = os.path.join(ROOT, "src", "gen")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import gen_assets as A  # noqa: E402  (overlay tile art, glyph slots)

W = H = 64
LEVEL = 16                  # pixels per height level (two tiles: keeps the tiles aligned)

# Collision types (must match the T_* defines in cars.c)
T_GRASS, T_ROAD, T_WATER, T_PIT, T_SOLID, T_DIRT, T_BOOST, T_FINISH, T_KICKER, \
    T_BRIDGE, T_UNDER = range(11)
TYPE_NAMES = ["GRASS", "ROAD", "WATER", "PIT", "SOLID", "DIRT", "BOOST", "FINISH", "KICKER",
              "BRIDGE", "UNDER"]

# Colour indices of the 160A palette
BG, C1, C2, C3 = 0, 1, 2, 3


class Cell:
    __slots__ = ("road", "h", "seg", "under", "diag", "over", "struct", "sh")

    def __init__(self):
        self.road = False       # road surface on this tile
        self.h = 0.0            # surface height at the tile centre (pixels)
        self.seg = None         # ramp segment (index) or None
        self.under = None       # height of a lower road passing under (bridges)
        self.diag = None        # corner fill ("NE", "NW", "SE", "SW") of a smoothing triangle
        self.over = None        # flat overlay on the surface: J W P B F D
        self.struct = None      # scenery structure: T (tree) X (block) S (stand) O (tires)
        self.sh = 0             # structure height


class Track:
    def __init__(self, name, palette):
        self.name = name
        self.palette = palette          # (background, c1 road, c2 light, c3 dark) as 7800 colours
        self.cells = [[Cell() for _ in range(W)] for _ in range(H)]
        self.crates = []
        self.seed = 1
        self.segs = []

    # ------------------------------------------------------------------ path rasterization
    def path(self, nodes, width=4.0):
        """nodes: closed list of (x, y, level). The segment ending at a node goes from the
        previous node's level to this node's level (a ramp when they differ)."""
        n = len(nodes)
        self.nodes_def = nodes
        self.segs = []
        for i in range(n):
            a, b = nodes[i - 1], nodes[i]
            self.segs.append(((a[0], a[1]), (b[0], b[1]), a[2] * LEVEL, b[2] * LEVEL))
        for i, (p0, p1, h0, h1) in enumerate(self.segs):
            L = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            if h0 != h1:
                assert L >= 8 * abs(h1 - h0) / LEVEL - 0.01, f"{self.name}: ramp {i} too steep ({L:.1f} tiles)"
            self.band(i, width)
        # waypoints: subdivide each segment so waypoints are at most ~4.5 tiles apart
        self.wp = []
        for i in range(n):
            p0, p1, h0, h1 = self.segs[(i + 1) % n]
            L = math.hypot(p1[0] - p0[0], (p1[1] - p0[1]) * 2)
            k = max(1, int(math.ceil(L / 9.0)))
            for j in range(k):
                t = j / k
                self.wp.append((p0[0] + (p1[0] - p0[0]) * t, p0[1] + (p1[1] - p0[1]) * t,
                                h0 + (h1 - h0) * t))

    def seg_t(self, si, x, y):
        (x0, y0), (x1, y1), h0, h1 = self.segs[si]
        dx, dy = x1 - x0, y1 - y0
        L2 = dx * dx + dy * dy
        t = ((x - x0) * dx + (y - y0) * dy) / L2
        return max(0.0, min(1.0, t))

    def seg_h(self, si, x, y):
        (x0, y0), (x1, y1), h0, h1 = self.segs[si]
        return h0 + (h1 - h0) * self.seg_t(si, x, y)

    def band(self, si, width):
        (x0, y0), (x1, y1), h0, h1 = self.segs[si]
        L = math.hypot(x1 - x0, y1 - y0)
        steps = max(2, int(L * 4))
        r = width / 2.0
        done = set()
        for i in range(steps + 1):
            t = i / steps
            cx, cy = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
            for y in range(int(cy - r - 1), int(cy + r + 2)):
                for x in range(int(cx - r - 1), int(cx + r + 2)):
                    if (x, y) in done or not (0 <= x < W and 0 <= y < H):
                        continue
                    if (x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2 <= r * r:
                        done.add((x, y))
                        self.paint(x, y, si)

    def paint(self, x, y, si):
        c = self.cells[y][x]
        (x0, y0), (x1, y1), h0, h1 = self.segs[si]
        h = self.seg_h(si, x + 0.5, y + 0.5)
        if not c.road:
            c.road, c.h, c.seg = True, h, (si if h0 != h1 else None)
            return
        if abs(c.h - h) <= 3:
            # joint between consecutive segments: keep the flat one (or the highest ramp)
            if c.seg is not None and h0 == h1:
                c.h, c.seg = h, None
            elif c.seg is not None and h > c.h:
                c.h, c.seg = h, si
            return
        # crossing on different levels: bridge
        if h > c.h:
            c.under = c.h
            c.h, c.seg = h, (si if h0 != h1 else None)
        else:
            c.under = h if c.under is None else min(c.under, h)

    def put(self, x, y, ch, w=1, h=1):
        for yy in range(y, y + h):
            for xx in range(x, x + w):
                c = self.cells[yy][xx]
                if ch in "TXSO":
                    c.struct = ch
                    c.sh = {"T": 8, "X": 8, "S": 16, "O": 4}[ch]
                elif c.road:
                    c.over = ch         # flat overlays only go on the road

    # ------------------------------------------------------------------ finish line / start grid
    def finish_and_grid(self):
        x0, y0, _ = self.nodes_def[0]
        x1, y1, _ = self.nodes_def[1]
        dx, dy = x1 - x0, y1 - y0
        L = math.hypot(dx, dy)
        ux, uy = dx / L, dy / L
        if abs(ux) >= abs(uy):
            for yy in range(int(round(y0 - 2)), int(round(y0 + 2)) + 1):
                if self.cells[yy][int(x0)].road:
                    self.cells[yy][int(x0)].over = "F"
        else:
            for xx in range(int(round(x0 - 2)), int(round(x0 + 2)) + 1):
                if self.cells[int(y0)][xx].road:
                    self.cells[int(y0)][xx].over = "F"
        px, py = x0 * 8 + 4, y0 * 8 + 4
        fx, fy = ux * 8, uy * 8
        rx, ry = -uy * 8 * 1.2, ux * 8 * 1.2
        self.grid = []
        for (back, side) in [(1.2, -0.8), (1.2, 0.8), (2.8, -0.8), (2.8, 0.8)]:
            self.grid.append((px - fx * back + rx * side, py - fy * back + ry * side))
        ang = math.atan2(dy, dx * 1.87)
        self.start_dir = int(round(ang / (2 * math.pi) * 64)) % 64

    # ------------------------------------------------------------------ smoothing triangles
    def smooth(self):
        """A non-road tile between two orthogonal road neighbours on the same flat level gets a
        diagonal half of road (45 degree corners)."""
        def rd(x, y):
            if 0 <= x < W and 0 <= y < H:
                c = self.cells[y][x]
                if c.road and c.seg is None and c.under is None:
                    return c
            return None
        add = []
        for y in range(H):
            for x in range(W):
                c = self.cells[y][x]
                if c.road or c.struct:
                    continue
                n, s, e, w = rd(x, y - 1), rd(x, y + 1), rd(x + 1, y), rd(x - 1, y)
                for (a, b, k) in [(s, e, "SE"), (s, w, "SW"), (n, e, "NE"), (n, w, "NW")]:
                    others = [o for o in (n, s, e, w) if o is not a and o is not b]
                    if a and b and abs(a.h - b.h) < 0.5 and not any(others):
                        add.append((x, y, k, a.h))
                        break
        for (x, y, k, h) in add:
            c = self.cells[y][x]
            c.diag, c.h = k, h

    # ------------------------------------------------------------------ per pixel world model
    def surface(self, wx, wy):
        """(kind, height) of the top surface at world pixel (wx, wy), or None for plain ground.
        kind: 'road', 'ramp', an overlay letter, a structure letter."""
        if not (0 <= wx < W * 8 and 0 <= wy < H * 8):
            return None
        tx, ty = wx >> 3, wy >> 3
        c = self.cells[ty][tx]
        lx, ly = wx & 7, wy & 7
        if c.struct:
            if c.struct == "T":
                # round crown
                if (lx - 3.5) ** 2 * 1.0 + (ly - 3.5) ** 2 * 0.9 <= 13:
                    return ("T", c.sh)
                return ("G", 0)
            return (c.struct, c.sh)
        if c.diag:
            inside = {"SE": lx + ly >= 7, "SW": ly >= lx, "NE": lx >= ly, "NW": lx + ly <= 7}[c.diag]
            if inside:
                return ("road", c.h)
            return ("G", 0)
        if c.road:
            if c.seg is not None:
                h = self.seg_h(c.seg, (wx + 0.5) / 8.0, (wy + 0.5) / 8.0)
                return ("ramp", h)
            if c.over:
                return (c.over, c.h)
            return ("road", c.h)
        if c.over:
            return (c.over, 0)
        return ("G", 0)

    # ------------------------------------------------------------------ rendering
    def render(self):
        SW, SH = W * 8, H * 8
        img = [[BG] * SW for _ in range(SH)]
        owner = [[None] * SW for _ in range(SH)]       # world tile that drew each top pixel
        surf = [[self.surface(wx, wy) for wx in range(SW)] for wy in range(SH)]

        def hgt(wx, wy):
            if 0 <= wx < SW and 0 <= wy < SH:
                s = surf[wy][wx]
                return s[1]
            return 0

        def is_road(s):
            return s is not None and s[0] not in ("G", "T", "X", "S", "O")

        for wy in range(SH):
            for wx in range(SW):
                kind, h = surf[wy][wx]
                hi = int(round(h))
                sy = wy - hi
                col = self.colour(kind, wx, wy, h, surf, is_road)
                # cast shadow (light from the west): darken with a screen-space checker
                if col in (BG, C1) and kind in ("G", "road"):
                    for d in range(1, 17):
                        if hgt(wx - d, wy) - h >= 2 * d:
                            if (wx + sy) % 2 == 0:
                                col = C3
                            break
                # wall face down to the ground (only visible where the south neighbour is lower)
                hs = int(round(hgt(wx, wy + 1)))
                if hi > hs:
                    tx, ty = wx >> 3, wy >> 3
                    c = self.cells[ty][tx]
                    tunnel = c.under is not None
                    for d in range(1, hi - hs + 1):
                        yy = sy + d
                        if 0 <= yy < SH:
                            fc = self.face_colour(kind, wx, d, hi - hs, tunnel, c)
                            if fc is not None:
                                img[yy][wx] = fc
                if 0 <= sy < SH and col is not None:
                    img[sy][wx] = col
                    owner[sy][wx] = (wx >> 3, wy >> 3)
        self.img = img
        self.owner = owner
        self.surf = surf

    def colour(self, kind, wx, wy, h, surf, is_road):
        lx, ly = wx & 7, wy & 7
        if kind == "G":
            return BG
        if kind in ("road", "ramp"):
            # curbs / rims where the neighbour is not road at the same height
            edge = False
            for (dx, dy) in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                xx, yy = wx + dx, wy + dy
                if 0 <= xx < W * 8 and 0 <= yy < H * 8:
                    s = surf[yy][xx]
                    if not is_road(s) or abs(s[1] - h) > 1.5:
                        edge = True
                        break
            if edge:
                return C2
            if kind == "ramp":
                # ribbed surface, ribs in screen space so that the inside of a ramp costs one tile
                sy = wy - int(round(h))
                return C3 if (sy % 4) == 0 else C1
            return C1
        if kind in ("J", "W", "P", "B", "F", "D"):
            slot = {"J": "KICKER", "P": "PIT", "B": "BOOST", "F": "FINISH", "D": "DIRT"}.get(kind)
            if kind == "W":
                slot = "WATER1" if ((wx >> 3) + (wy >> 3)) % 2 == 0 else "WATER2"
            return A.tiles[A.S[slot]][ly][lx]
        if kind == "T":
            # crown: dark with light speckles up-left
            if (lx + ly) % 3 == 0 and lx + ly < 7:
                return C2
            return C3
        if kind == "X":
            # crate stack: light top with dark cross
            if lx in (0, 7) or ly in (0, 7):
                return C3
            return C3 if lx == ly or lx == 7 - ly else C2
        if kind == "S":
            # grandstand seen from above: rows of seats
            return C2 if ly % 2 == 0 else C1
        if kind == "O":
            # tire wall: rings
            return C3 if (lx % 4 in (0, 3)) or ly in (0, 7) else C1
        return C1

    def face_colour(self, kind, wx, d, hface, tunnel, cell):
        if kind == "T":
            # trunk only
            return C3 if (wx & 7) in (3, 4) else None_colour()
        if tunnel:
            return C3
        if kind == "S":
            return C2 if (d % 4 == 2 and (wx % 4) != 0) else C3
        if d == 1:
            return C1                   # lip under the rim
        if (wx & 7) == 0:
            return C1                   # pilasters
        return C3

    # ------------------------------------------------------------------ outputs
    def build(self):
        self.smooth()
        self.finish_and_grid()
        self.render()
        self.make_tiles()
        self.make_collision()

    def make_tiles(self):
        rnd = random.Random(self.seed)
        img = self.img
        # texture pure ground / pure road tiles (few variants, so they stay cheap)
        tiles = {}
        order = []
        smap = [[0] * W for _ in range(H)]
        ground_var = [A.tiles[A.S["GRASS"]], A.tiles[A.S["GRASS_T1"]], A.tiles[A.S["GRASS_T2"]]]
        for ty in range(H):
            for tx in range(W):
                t = tuple(tuple(img[ty * 8 + y][tx * 8 + x] for x in range(8)) for y in range(8))
                if all(v == BG for row in t for v in row):
                    r = rnd.random()
                    g = ground_var[1] if r < 0.12 else ground_var[2] if r < 0.22 else ground_var[0]
                    t = tuple(tuple(row) for row in g)
                elif all(v == C1 for row in t for v in row):
                    r = rnd.random()
                    if r < 0.3:
                        t = tuple(tuple(C3 if (x, y) in ((2, 3), (6, 6)) else C1 for x in range(8)) for y in range(8))
                if t not in tiles:
                    tiles[t] = len(order)
                    order.append(t)
                smap[ty][tx] = t
        # reduce to 128 distinct tiles: merge the rarest into the most similar
        count = {}
        for ty in range(H):
            for tx in range(W):
                count[smap[ty][tx]] = count.get(smap[ty][tx], 0) + 1
        self.unique_before = len(order)
        keep = sorted(order, key=lambda t: -count[t])
        remap = {}
        while len(keep) > 128:
            victim = keep.pop()
            best = min(keep, key=lambda k: sum(a != b for ra, rb in zip(victim, k) for a, b in zip(ra, rb)))
            remap[victim] = best
        def final(t):
            while t in remap:
                t = remap[t]
            return t
        index = {t: i for i, t in enumerate(keep)}
        self.charset = keep
        self.smap = [[index[final(smap[ty][tx])] for tx in range(W)] for ty in range(H)]

    def make_collision(self):
        coll = [[0] * W for _ in range(H)]
        # visibility of every world tile's own top surface (for hiding cars behind structures)
        visible = {}
        total = {}
        SW, SH = W * 8, H * 8
        for wy in range(SH):
            for wx in range(SW):
                k = (wx >> 3, wy >> 3)
                total[k] = total.get(k, 0) + 1
        for sy in range(SH):
            for sx in range(SW):
                o = self.owner[sy][sx]
                if o is not None:
                    visible[o] = visible.get(o, 0) + 1
        for ty in range(H):
            for tx in range(W):
                c = self.cells[ty][tx]
                h = 0
                if c.struct:
                    t = T_SOLID
                    h = c.sh
                elif c.road or c.diag:
                    h = c.h
                    t = T_ROAD
                    if c.over:
                        t = {"J": T_KICKER, "W": T_WATER, "P": T_PIT, "B": T_BOOST, "F": T_FINISH,
                             "D": T_DIRT}[c.over]
                    if c.under is not None:
                        t = T_BRIDGE        # the road under a bridge is always on the ground
                    elif visible.get((tx, ty), 0) < 0.5 * total[(tx, ty)] and t == T_ROAD:
                        t = T_UNDER
                else:
                    t = T_GRASS
                    if c.over:
                        t = {"J": T_KICKER, "W": T_WATER, "P": T_PIT, "B": T_BOOST, "F": T_FINISH,
                             "D": T_DIRT}[c.over]
                hq = int(round(h / 4.0))
                assert 0 <= hq < 16
                coll[ty][tx] = t | (hq << 4)
        self.coll = coll


def None_colour():
    return None


# ---------------------------------------------------------------------------------------------
# Original track designs (levels: 0 ground, 1 middle, 2 high)
# ---------------------------------------------------------------------------------------------
# Ramps must run straight north-south or east-west: they then cost few tiles.
def track_meadow():
    t = Track("MEADOW LOOP", (0xC5, 0x06, 0x0D, 0x02))
    t.seed = 11
    t.path([
        (12, 52, 0), (40, 52, 0), (52, 47, 0), (55, 40, 0),
        (55, 30, 1), (53, 18, 1), (42, 12, 1), (22, 12, 1), (12, 16, 1),
        (10, 22, 1), (10, 32, 0), (9, 45, 0),
    ])
    # jump over a pond on the west straight (cars drive south there)
    for x in range(7, 13):
        t.put(x, 36, "J")
        t.put(x, 38, "W", 1, 2)
    for (x, y) in [(22, 26), (30, 30), (38, 24), (26, 40), (34, 44), (44, 34), (18, 44), (60, 50), (3, 6), (58, 4)]:
        t.put(x, y, "T")
    t.put(14, 58, "S", 26, 2)
    t.crates = [(26, 52), (55, 44), (32, 12), (10, 28)]
    return t


def track_figure8():
    t = Track("FIGURE EIGHT", (0x24, 0x04, 0x1C, 0x00))
    t.seed = 22
    # a raised east-west deck crosses over the north-south ground road
    t.path([
        (8, 52, 0), (24, 52, 0), (32, 46, 0), (32, 36, 0), (32, 24, 0),
        (36, 16, 0), (48, 12, 0), (57, 16, 0), (60, 24, 0), (58, 32, 0),
        (48, 32, 1), (40, 32, 1), (24, 32, 1), (14, 32, 0),
        (7, 38, 0), (5, 46, 0),
    ])
    t.put(40, 10, "B", 1, 5)
    for (x, y) in [(44, 42), (50, 46), (56, 52), (16, 20), (44, 22), (20, 44), (14, 12), (24, 20), (10, 58), (60, 6)]:
        t.put(x, y, "T")
    for x in range(40, 62, 2):
        t.put(x, 58, "O")
    t.crates = [(28, 49), (52, 14), (36, 32), (6, 42)]
    return t


def track_canyon():
    t = Track("CANYON JUMP", (0x34, 0x08, 0x2D, 0x00))
    t.seed = 33
    t.path([
        (6, 56, 0), (30, 56, 0), (40, 50, 0), (58, 50, 0), (58, 40, 0), (58, 34, 0),
        (48, 34, 1), (38, 34, 1), (28, 34, 2), (16, 34, 2), (10, 28, 2), (10, 22, 2),
        (10, 6, 0), (30, 6, 0), (46, 6, 0), (56, 12, 0), (52, 20, 0),
        (30, 20, 0), (20, 40, 0), (8, 44, 0),
    ], width=4.0)
    # pit jump on the top straight (eastwards) and water jump on the east side (northwards)
    for y in range(3, 10):
        t.put(36, y, "J")
        t.put(38, y, "P", 2, 1)
    for x in range(55, 62):
        t.put(x, 47, "J")
        t.put(x, 44, "W", 1, 2)
    for (x, y) in [(20, 50), (46, 42), (4, 34), (60, 28), (40, 14), (34, 26)]:
        t.put(x, y, "X")
    t.put(44, 18, "B", 1, 5)
    t.crates = [(34, 56), (58, 48), (22, 34), (22, 6)]
    return t


def track_skyway():
    t = Track("SKYWAY", (0x94, 0x06, 0x0F, 0x00))
    t.seed = 44
    t.path([
        (8, 56, 0), (24, 56, 0), (34, 56, 1), (46, 56, 1), (52, 52, 1), (56, 46, 1),
        (56, 36, 2), (56, 24, 2), (52, 16, 2), (42, 12, 2), (32, 12, 1), (22, 14, 1),
        (20, 20, 1), (20, 30, 0), (22, 40, 0), (16, 46, 0), (8, 48, 0),
    ], width=4.0)
    # a gap in the high road with a kicker before it (northwards)
    for x in range(53, 60):
        t.put(x, 31, "J")
        t.put(x, 28, "P", 1, 1)
    for x in range(14, 19):
        t.put(x, 46, "B")
    for (x, y) in [(16, 30), (34, 30), (44, 30), (40, 40), (60, 60), (14, 4), (4, 30), (60, 8)]:
        t.put(x, y, "T")
    t.crates = [(18, 56), (56, 20), (20, 24), (12, 47)]
    return t


TRACKS = [track_meadow, track_figure8, track_canyon, track_skyway]


def ntsc(c):
    hue, lum = c >> 4, c & 15
    if hue == 0:
        v = int(lum * 17)
        return (v, v, v)
    ang = (hue - 1) / 15.0 * 2 * math.pi + 2.0
    r = lum * 14 + 30 * math.cos(ang)
    g = lum * 14 + 30 * math.cos(ang - 2.1)
    b = lum * 14 + 30 * math.cos(ang + 2.1)
    return tuple(max(0, min(255, int(v))) for v in (r, g, b))


def render_preview(t, path):
    pal = [ntsc(c) for c in t.palette]
    img = Image.new("RGB", (W * 8 * 2, H * 8))
    px = img.load()
    for ty in range(H):
        for tx in range(W):
            tl = t.charset[t.smap[ty][tx]]
            for y in range(8):
                for x in range(8):
                    c = pal[tl[y][x]]
                    px[(tx * 8 + x) * 2, ty * 8 + y] = c
                    px[(tx * 8 + x) * 2 + 1, ty * 8 + y] = c
    for i, (x, y, h) in enumerate(t.wp):
        for d in range(-2, 3):
            xx, yy = int(x * 16) + d, int(y * 8 - h)
            if 0 <= xx < img.width and 0 <= yy < img.height:
                px[xx, yy] = (255, 0, 0) if i else (255, 255, 0)
    img.save(path)


def write_charset(t, i, bank):
    """Character set of track i as a sprites7800 sheet (8 sprites of 16 tiles), converted to C."""
    img = Image.new("RGB", (128 * 16, 8), (0, 0, 0))
    px = img.load()
    for s, tl in enumerate(t.charset):
        for y in range(8):
            for x in range(8):
                c = A.RGB[tl[y][x]]
                px[s * 16 + 2 * x, y] = c
                px[s * 16 + 2 * x + 1, y] = c
    name = f"track{i}_chars"
    img.save(os.path.join(RES, f"{name}.png"))
    with open(os.path.join(RES, f"{name}.yaml"), "w") as f:
        f.write(f"# Generated by tools/build_tracks.py - character set of track {i}\n")
        f.write("palettes:\n  - name: idx\n    colors:\n    - [255, 0, 0]\n    - [0, 255, 0]\n    - [0, 0, 255]\n")
        f.write(f"sprite_sheets:\n  - image: {name}.png\n    default_height: 8\n    sprites:\n")
        for k in range(8):
            f.write(f"      - name: trk{i}c{k}\n        top: 0\n        left: {k * 256}\n        width: 256\n"
                    f"        height: 8\n        holeydma: false\n        palette: idx\n        bank: {bank}\n")
    out = subprocess.run(["sprites7800", f"{name}.yaml"], cwd=RES, capture_output=True, text=True, check=True)
    return out.stdout


def emit(tracks, out):
    f = open(out, "w")
    f.write("// Generated by tools/build_tracks.py - original track designs for Highline Havoc\n\n")
    f.write("// Collision types (low nibble of the collision map, high nibble = height / 4)\n")
    for k, nm in enumerate(TYPE_NAMES):
        f.write(f"#define T_{nm} {k}\n")
    f.write("\n")
    n = len(tracks)
    for i, t in enumerate(tracks):
        bank = 1 + i
        f.write(f"// Track {i}: {t.name} ({len(t.charset)} tiles, {t.unique_before} before merging)\n")
        # the character set comes first so that it sits at $8000 (never in a holey DMA area)
        f.write(write_charset(t, i, bank))
        f.write(f"bank{bank} aligned(256) const char track{i}_coll[4096] = {{\n")
        f.write(",\n".join("    " + ", ".join(str(t.coll[y][x]) for x in range(W)) for y in range(H)))
        f.write("\n};\n")
        f.write(f"bank{bank} aligned(256) const char track{i}_map[4096] = {{\n")
        f.write(",\n".join("    " + ", ".join(str(t.smap[y][x] * 2) for x in range(W)) for y in range(H)))
        f.write("\n};\n\n")
    f.write(f"#define NB_TRACKS {n}\n")
    f.write("const char track_bank[NB_TRACKS] = {" + ", ".join(str(1 + i) for i in range(n)) + "};\n")
    f.write("char * const track_maps[NB_TRACKS] = {" + ", ".join(f"track{i}_map" for i in range(n)) + "};\n")
    f.write("char * const track_colls[NB_TRACKS] = {" + ", ".join(f"track{i}_coll" for i in range(n)) + "};\n")
    f.write("char * const track_chars[NB_TRACKS] = {" + ", ".join(f"trk{i}c0" for i in range(n)) + "};\n")
    for k, name in enumerate(["bg", "c1", "c2", "c3"]):
        f.write(f"const char track_{name}[NB_TRACKS] = {{" + ", ".join(f"0x{t.palette[k]:02x}" for t in tracks) + "};\n")
    # waypoints (x in fat pixels / 2, y in lines / 2, height in pixels)
    for i, t in enumerate(tracks):
        xs = [int(round(x * 8 / 2)) for (x, y, h) in t.wp]
        ys = [int(round(y * 8 / 2)) for (x, y, h) in t.wp]
        hs = [int(round(h)) for (x, y, h) in t.wp]
        f.write(f"const char track{i}_wpx[{len(xs)}] = {{" + ", ".join(map(str, xs)) + "};\n")
        f.write(f"const char track{i}_wpy[{len(ys)}] = {{" + ", ".join(map(str, ys)) + "};\n")
        f.write(f"const char track{i}_wph[{len(hs)}] = {{" + ", ".join(map(str, hs)) + "};\n")
    for nm in ("wpx", "wpy", "wph"):
        f.write(f"char * const track_{nm}[NB_TRACKS] = {{" + ", ".join(f"track{i}_{nm}" for i in range(n)) + "};\n")
    for i, t in enumerate(tracks):
        f.write(f"const char track{i}_gx[4] = {{" + ", ".join(str(int(round(x / 2))) for (x, y) in t.grid) + "};\n")
        f.write(f"const char track{i}_gy[4] = {{" + ", ".join(str(int(round(y / 2))) for (x, y) in t.grid) + "};\n")
    f.write("char * const track_gx[NB_TRACKS] = {" + ", ".join(f"track{i}_gx" for i in range(n)) + "};\n")
    f.write("char * const track_gy[NB_TRACKS] = {" + ", ".join(f"track{i}_gy" for i in range(n)) + "};\n")
    f.write("const char track_sdir[NB_TRACKS] = {" + ", ".join(str(t.start_dir) for t in tracks) + "};\n")
    f.write("const char track_nbwp[NB_TRACKS] = {" + ", ".join(str(len(t.wp)) for t in tracks) + "};\n")
    for i, t in enumerate(tracks):
        f.write(f"const char track{i}_crx[4] = {{" + ", ".join(str(x * 4 + 2) for (x, y) in t.crates) + "};\n")
        f.write(f"const char track{i}_cry[4] = {{" + ", ".join(str(y * 4 + 2) for (x, y) in t.crates) + "};\n")
    f.write("char * const track_crx[NB_TRACKS] = {" + ", ".join(f"track{i}_crx" for i in range(n)) + "};\n")
    f.write("char * const track_cry[NB_TRACKS] = {" + ", ".join(f"track{i}_cry" for i in range(n)) + "};\n")
    gl = {ch: (A.GLYPH_SLOT[ch] * 2) for ch in A.GLYPHS}
    for i, t in enumerate(tracks):
        nm = t.name.center(14)[:14]
        f.write(f"const char track{i}_name[14] = {{" + ", ".join(str(gl[c]) for c in nm) + "}; // " + nm + "\n")
    f.write("char * const track_names[NB_TRACKS] = {" + ", ".join(f"track{i}_name" for i in range(n)) + "};\n")
    f.close()


def main():
    only = [int(a) for a in sys.argv[1:]]
    tracks = []
    for i, fn in enumerate(TRACKS):
        t = fn()
        t.build()
        render_preview(t, os.path.join(RES, f"track_{i}.png"))
        tracks.append(t)
        print(f"track {i}: {t.name}, {len(t.wp)} waypoints, {t.unique_before} distinct tiles -> {len(t.charset)}")
    emit(tracks, os.path.join(GEN, "tracks.c"))


if __name__ == "__main__":
    main()
