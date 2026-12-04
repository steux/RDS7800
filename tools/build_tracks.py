#!/usr/bin/env python3
"""
Track builder for Highline Havoc (Atari 7800).

Every track is an original design described as a closed centerline (tile coordinates, 64x64
map of 8x8 tiles) whose segments carry a level: ground road, raised road ("highline"), ramps,
bridges over an underpass, jump kickers with a hazard gap, boost pads... The builder rasterizes
the road band, auto-tiles curbs / rims / wall faces / diagonals, and emits:

  src/gen/tracks.c      maps (4 KB each, 256-aligned, in switchable banks) + per-track tables
  resources/track_N.png previews (2.5D tiles rendered with the track palette)
"""
import math
import os
import random
import sys

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import gen_assets as A  # noqa: E402  (tile slots, tiles, types)

W = H = 64

GROUND, ROAD, HIGH, RAMP, BRIDGE = ".", "#", "H", "R", "="


class Track:
    def __init__(self, name, palette, laps=3):
        self.name = name
        self.palette = palette          # (background, c1 road, c2 light, c3 dark) as 7800 colors
        self.laps = laps
        self.cells = [[GROUND] * W for _ in range(H)]
        self.over = {}                  # (x, y) -> special overlay char (J, W, P, B, F, T, X, O, S, D)
        self.nodes = []                 # centerline nodes (x, y) in tile units
        self.crates = []
        self.seed = 1

    # ------------------------------------------------------------------ rasterization helpers
    def band(self, p0, p1, width, kind):
        (x0, y0), (x1, y1) = p0, p1
        L = math.hypot(x1 - x0, y1 - y0)
        n = max(2, int(L * 4))
        r = width / 2.0
        for i in range(n + 1):
            t = i / n
            cx, cy = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
            for y in range(int(cy - r - 1), int(cy + r + 2)):
                for x in range(int(cx - r - 1), int(cx + r + 2)):
                    if 0 <= x < W and 0 <= y < H:
                        if (x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2 <= r * r:
                            self.paint(x, y, kind)

    def paint(self, x, y, kind):
        cur = self.cells[y][x]
        if kind == ROAD:
            if cur == GROUND:
                self.cells[y][x] = ROAD
            elif cur == HIGH:
                self.cells[y][x] = BRIDGE   # ground road meets a raised deck: underpass
        elif kind == HIGH:
            if cur == ROAD:
                self.cells[y][x] = BRIDGE
            elif cur in (GROUND, RAMP):
                self.cells[y][x] = HIGH
        elif kind == RAMP:
            if cur in (GROUND, ROAD):
                self.cells[y][x] = RAMP
        elif kind == "force_ground":
            self.cells[y][x] = ROAD

    def path(self, segs, width=4.0):
        """segs: list of (x, y, kind) nodes; kind applies to the segment that ENDS at that node."""
        pts = [(x, y) for (x, y, k) in segs]
        kinds = [k for (x, y, k) in segs]
        for i in range(len(segs)):
            a = segs[i - 1]
            b = segs[i]
            self.band((a[0], a[1]), (b[0], b[1]), width, b[2])
        # waypoints: subdivide each segment so waypoints are at most ~5 tiles apart
        nodes = []
        levels = []
        for i in range(len(pts)):
            a, b = pts[i], pts[(i + 1) % len(pts)]
            kind = kinds[(i + 1) % len(pts)]
            L = math.hypot(b[0] - a[0], (b[1] - a[1]) * 2)
            n = max(1, int(math.ceil(L / 9.0)))
            for j in range(n):
                t = j / n
                nodes.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
                prev = kinds[i]
                lv = 1 if (kind == HIGH and (j > 0 or prev in (HIGH, RAMP))) else 0
                if kind == RAMP:
                    lv = 2
                levels.append(lv)
        self.nodes = nodes
        self.levels = levels
        self.segs = segs

    def finish_and_grid(self, segs):
        """Finish line across node 0 (perpendicular to the first segment) and a 2x2 start grid behind it."""
        x0, y0, _ = segs[0]
        x1, y1, _ = segs[1]
        dx, dy = x1 - x0, (y1 - y0)
        L = math.hypot(dx, dy)
        ux, uy = dx / L, dy / L
        if abs(ux) >= abs(uy):      # mostly horizontal: vertical finish line
            for yy in range(int(round(y0 - 2)), int(round(y0 + 2)) + 1):
                if self.cells[yy][int(x0)] in (ROAD, HIGH, BRIDGE):
                    self.over[(int(x0), yy)] = "F"
        else:
            for xx in range(int(round(x0 - 2)), int(round(x0 + 2)) + 1):
                if self.cells[int(y0)][xx] in (ROAD, HIGH, BRIDGE):
                    self.over[(xx, int(y0))] = "F"
        # start grid: 2 rows of 2 cars behind the line (pixel coordinates)
        px, py = x0 * 8 + 4, y0 * 8 + 4
        fx, fy = ux * 8 * 1.0, uy * 8 * 1.0      # one tile along the path (x in fat px)
        rx, ry = -uy * 8 * 1.2, ux * 8 * 1.2
        self.grid = []
        for (back, side) in [(1.2, -0.8), (1.2, 0.8), (2.8, -0.8), (2.8, 0.8)]:
            self.grid.append((px - fx * back + rx * side, py - fy * back + ry * side))
        ang = math.atan2(dy, dx * 1.87)
        self.start_dir = int(round(ang / (2 * math.pi) * 64)) % 64

    def put(self, x, y, ch, w=1, h=1):
        for yy in range(y, y + h):
            for xx in range(x, x + w):
                self.over[(xx, yy)] = ch

    # ------------------------------------------------------------------ auto-tiling
    def level(self, x, y):
        if not (0 <= x < W and 0 <= y < H):
            return None
        return self.cells[y][x]

    def build(self):
        self.finish_and_grid(self.segs)
        rnd = random.Random(self.seed)
        S = A.S
        tile = [[S["GRASS"]] * W for _ in range(H)]
        raised = lambda c: c in (HIGH, BRIDGE)
        road_like = lambda c: c in (ROAD, RAMP, BRIDGE)
        # faces first: which cells sit directly south of raised cells
        face = [[False] * W for _ in range(H)]
        for y in range(H - 1):
            for x in range(W):
                c = self.cells[y][x]
                below = self.cells[y + 1][x]
                if raised(c) and not raised(below) and below != RAMP:
                    face[y + 1][x] = True
        for y in range(H):
            for x in range(W):
                c = self.cells[y][x]
                if face[y][x]:
                    left = x > 0 and face[y][x - 1]
                    right = x < W - 1 and face[y][x + 1]
                    if c == ROAD:
                        tile[y][x] = S["UNDERFACE"] if self.cells[y - 1][x] == BRIDGE else S["FACE_ROAD_M"]
                    elif left and right:
                        tile[y][x] = S["FACE_M"]
                    elif left:
                        tile[y][x] = S["FACE_R"]
                    elif right:
                        tile[y][x] = S["FACE_L"]
                    else:
                        tile[y][x] = S["FACE_LR"]
                    continue
                if c == GROUND:
                    r = rnd.random()
                    tile[y][x] = S["GRASS_T1"] if r < 0.12 else S["GRASS_T2"] if r < 0.22 else S["GRASS"]
                    # diagonal smoothing: grass cell between two road neighbours
                    n = self.level(x, y - 1) == ROAD
                    s = self.level(x, y + 1) == ROAD
                    e = self.level(x + 1, y) == ROAD
                    w = self.level(x - 1, y) == ROAD
                    if s and e and not n and not w:
                        tile[y][x] = S["DIAG_SE"]
                    elif s and w and not n and not e:
                        tile[y][x] = S["DIAG_SW"]
                    elif n and e and not s and not w:
                        tile[y][x] = S["DIAG_NE"]
                    elif n and w and not s and not e:
                        tile[y][x] = S["DIAG_NW"]
                elif c == ROAD:
                    m = 0
                    if not road_like(self.level(x, y - 1) or ".") and not face[y - 1][x] if y > 0 else True:
                        m |= 1
                    if not road_like(self.level(x + 1, y) or "."):
                        m |= 2
                    if not road_like(self.level(x, y + 1) or "."):
                        m |= 4
                    if not road_like(self.level(x - 1, y) or "."):
                        m |= 8
                    tile[y][x] = S["ROAD"] + m
                elif c == HIGH:
                    m = 0
                    if not raised(self.level(x, y - 1) or ".") and self.level(x, y - 1) != RAMP:
                        m |= 1
                    if not raised(self.level(x + 1, y) or ".") and self.level(x + 1, y) != RAMP:
                        m |= 2
                    if not raised(self.level(x - 1, y) or ".") and self.level(x - 1, y) != RAMP:
                        m |= 4
                    tile[y][x] = S["HIGH"] + m
                elif c == BRIDGE:
                    tile[y][x] = S["BRIDGE"]
                elif c == RAMP:
                    l = self.level(x - 1, y) == RAMP
                    r = self.level(x + 1, y) == RAMP
                    tile[y][x] = S["RAMP_M"] if (l and r) else S["RAMP_R"] if l else S["RAMP_L"] if r else S["RAMP_M"]
        # overlays (hazards, decorations)
        for (x, y), ch in self.over.items():
            onhigh = self.cells[y][x] in (HIGH, BRIDGE)
            t = {
                "J": S["KICKER"], "W": None, "P": S["PIT"], "B": S["BOOST"],
                "F": S["HIGH_FINISH"] if onhigh else S["FINISH"], "T": S["TREE"], "X": S["BLOCK_TOP"],
                "O": S["TIRES"], "S": S["STAND"], "D": S["DIRT"],
            }[ch]
            if ch == "W":
                t = S["WATER1"] if (x + y) % 2 == 0 else S["WATER2"]
            tile[y][x] = t
            if ch == "X" and (x, y + 1) not in self.over:
                tile[y + 1][x] = S["BLOCK_FACE"]
        self.tile = tile
        return tile


# ---------------------------------------------------------------------------------------------
# Original track designs
# ---------------------------------------------------------------------------------------------
def track_meadow():
    t = Track("MEADOW LOOP", (0xC5, 0x06, 0x0D, 0x02))
    t.seed = 11
    t.path([
        (12, 52, ROAD), (40, 52, ROAD), (52, 46, ROAD), (54, 34, ROAD),
        (54, 26, RAMP), (52, 14, HIGH), (40, 9, HIGH), (24, 9, HIGH), (14, 14, HIGH),
        (11, 22, RAMP), (9, 32, ROAD), (9, 44, ROAD),
    ])
    # finish line across the bottom straight
    t.put(31, 50, "B", 1, 5)
    # jump with a pond on the west straight (cars drive south there)
    for x in range(7, 12):
        t.put(x, 34, "J")
        t.put(x, 36, "W", 1, 2)
    for (x, y) in [(20, 22), (30, 26), (38, 20), (26, 36), (34, 40), (44, 30), (18, 40), (60, 50), (3, 6), (58, 4)]:
        t.put(x, y, "T")
    for x in range(14, 40, 2):
        t.put(x, 57, "S")
    t.crates = [(26, 52), (54, 40), (32, 9), (9, 28)]
    return t


def track_figure8():
    t = Track("FIGURE EIGHT", (0x24, 0x04, 0x1C, 0x00))
    t.seed = 22
    # raised east-west crossing deck over the north-south ground road
    t.path([
        (8, 50, ROAD), (24, 50, ROAD), (32, 44, ROAD), (32, 36, ROAD), (32, 24, ROAD),
        (36, 16, ROAD), (48, 12, ROAD), (56, 18, ROAD), (56, 26, ROAD),
        (50, 30, RAMP), (42, 30, HIGH), (22, 30, HIGH), (14, 30, RAMP),
        (8, 36, ROAD), (5, 44, ROAD),
    ])
    t.put(40, 10, "B", 1, 5)
    for (x, y) in [(44, 40), (50, 44), (56, 50), (16, 18), (44, 22), (20, 40), (14, 12), (24, 20), (10, 58), (60, 6)]:
        t.put(x, y, "T")
    for x in range(40, 62, 2):
        t.put(x, 58, "O")
    t.crates = [(28, 47), (52, 14), (30, 30), (6, 42)]
    return t


def track_canyon():
    t = Track("CANYON JUMP", (0x34, 0x08, 0x2D, 0x00))
    t.seed = 33
    t.path([
        (6, 56, ROAD), (30, 56, ROAD), (40, 50, ROAD), (58, 50, ROAD), (58, 38, ROAD),
        (48, 32, ROAD), (36, 32, RAMP), (26, 32, HIGH), (14, 28, HIGH), (10, 20, RAMP),
        (14, 10, ROAD), (30, 6, ROAD), (46, 6, ROAD), (56, 12, ROAD), (52, 20, ROAD),
        (30, 20, ROAD), (20, 40, ROAD), (8, 44, ROAD),
    ], width=4.0)
    # canyon gaps with kickers
    for y in range(4, 9):
        t.put(36, y, "J")
        t.put(38, y, "P", 2, 1)
    for x in range(56, 61):
        t.put(x, 44, "J")
        t.put(x, 41, "W", 1, 2)
    for (x, y) in [(20, 48), (46, 42), (4, 30), (60, 28), (40, 14), (24, 26)]:
        t.put(x, y, "X")
    t.put(44, 18, "B", 1, 5)
    t.crates = [(34, 56), (58, 46), (20, 30), (22, 6)]
    return t


def track_skyway():
    t = Track("SKYWAY", (0x94, 0x06, 0x0F, 0x00))
    t.seed = 44
    t.path([
        (10, 54, ROAD), (28, 54, ROAD), (34, 50, RAMP), (44, 46, HIGH), (56, 40, HIGH),
        (58, 28, HIGH), (54, 18, HIGH), (44, 12, HIGH), (34, 12, RAMP), (24, 14, ROAD),
        (24, 26, ROAD), (36, 30, ROAD), (40, 38, ROAD), (28, 42, ROAD), (14, 40, ROAD),
        (8, 30, ROAD), (8, 18, ROAD), (4, 8, ROAD), (2, 30, ROAD), (4, 46, ROAD),
    ], width=4.0)
    for x in range(22, 27):
        t.put(x, 20, "B")
    for (x, y) in [(16, 30), (30, 22), (48, 30), (44, 56), (60, 60), (14, 4)]:
        t.put(x, y, "T")
    t.crates = [(22, 54), (58, 34), (24, 20), (8, 24)]
    return t


TRACKS = [track_meadow, track_figure8, track_canyon, track_skyway]


def render_preview(t, path):
    pal7800 = {}
    # rough NTSC palette for previews only
    def col(c):
        hue, lum = c >> 4, c & 15
        if hue == 0:
            v = int(lum * 17)
            return (v, v, v)
        ang = (hue - 1) / 15.0 * 2 * math.pi + 2.0
        r = lum * 14 + 30 * math.cos(ang)
        g = lum * 14 + 30 * math.cos(ang - 2.1)
        b = lum * 14 + 30 * math.cos(ang + 2.1)
        return tuple(max(0, min(255, int(v))) for v in (r, g, b))
    pal = [col(c) for c in t.palette]
    img = Image.new("RGB", (W * 8 * 2, H * 8))
    px = img.load()
    for ty in range(H):
        for tx in range(W):
            tl = A.tiles[t.tile[ty][tx]]
            for y in range(8):
                for x in range(8):
                    c = pal[tl[y][x]]
                    px[(tx * 8 + x) * 2, ty * 8 + y] = c
                    px[(tx * 8 + x) * 2 + 1, ty * 8 + y] = c
    # waypoints
    for i, (x, y) in enumerate(t.nodes):
        for d in range(-2, 3):
            xx, yy = int(x * 16) + d, int(y * 8)
            if 0 <= xx < img.width and 0 <= yy < img.height:
                px[xx, yy] = (255, 0, 0) if i else (255, 255, 0)
    img.save(path)


def emit(tracks, out):
    f = open(out, "w")
    f.write("// Generated by tools/build_tracks.py - original track designs for Highline Havoc\n\n")
    for i, t in enumerate(tracks):
        bank = 1 + i // 3
        f.write(f"// Track {i}: {t.name}\n")
        f.write(f"bank{bank} aligned(256) const char track{i}_map[4096] = {{\n")
        f.write(",\n".join("    " + ", ".join(str(t.tile[y][x] * 2) for x in range(W)) for y in range(H)))
        f.write("\n};\n\n")
    n = len(tracks)
    f.write(f"#define NB_TRACKS {n}\n")
    f.write("const char track_bank[NB_TRACKS] = {" + ", ".join(str(1 + i // 3) for i in range(n)) + "};\n")
    f.write("char * const track_maps[NB_TRACKS] = {" + ", ".join(f"track{i}_map" for i in range(n)) + "};\n")
    for k, name in enumerate(["bg", "c1", "c2", "c3"]):
        f.write(f"const char track_{name}[NB_TRACKS] = {{" + ", ".join(f"0x{t.palette[k]:02x}" for t in tracks) + "};\n")
    # waypoints in pixel coordinates (x in fat pixels / 2 so it fits 8 bits, y in lines / 2)
    for i, t in enumerate(tracks):
        xs = [int(round(x * 8 / 2)) for (x, y) in t.nodes]
        ys = [int(round(y * 8 / 2)) for (x, y) in t.nodes]
        f.write(f"const char track{i}_wpx[{len(xs)}] = {{" + ", ".join(map(str, xs)) + "};\n")
        f.write(f"const char track{i}_wpy[{len(ys)}] = {{" + ", ".join(map(str, ys)) + "};\n")
    f.write("char * const track_wpx[NB_TRACKS] = {" + ", ".join(f"track{i}_wpx" for i in range(n)) + "};\n")
    f.write("char * const track_wpy[NB_TRACKS] = {" + ", ".join(f"track{i}_wpy" for i in range(n)) + "};\n")
    for i, t in enumerate(tracks):
        f.write(f"const char track{i}_wpl[{len(t.levels)}] = {{" + ", ".join(map(str, t.levels)) + "};\n")
    f.write("char * const track_wpl[NB_TRACKS] = {" + ", ".join(f"track{i}_wpl" for i in range(n)) + "};\n")
    for i, t in enumerate(tracks):
        f.write(f"const char track{i}_gx[4] = {{" + ", ".join(str(int(round(x / 2))) for (x, y) in t.grid) + "};\n")
        f.write(f"const char track{i}_gy[4] = {{" + ", ".join(str(int(round(y / 2))) for (x, y) in t.grid) + "};\n")
    f.write("char * const track_gx[NB_TRACKS] = {" + ", ".join(f"track{i}_gx" for i in range(n)) + "};\n")
    f.write("char * const track_gy[NB_TRACKS] = {" + ", ".join(f"track{i}_gy" for i in range(n)) + "};\n")
    f.write("const char track_sdir[NB_TRACKS] = {" + ", ".join(str(t.start_dir) for t in tracks) + "};\n")
    f.write("const char track_nbwp[NB_TRACKS] = {" + ", ".join(str(len(t.nodes)) for t in tracks) + "};\n")
    # crates (tile coordinates -> half pixel coordinates)
    for i, t in enumerate(tracks):
        f.write(f"const char track{i}_crx[4] = {{" + ", ".join(str(x * 4 + 2) for (x, y) in t.crates) + "};\n")
        f.write(f"const char track{i}_cry[4] = {{" + ", ".join(str(y * 4 + 2) for (x, y) in t.crates) + "};\n")
    f.write("char * const track_crx[NB_TRACKS] = {" + ", ".join(f"track{i}_crx" for i in range(n)) + "};\n")
    f.write("char * const track_cry[NB_TRACKS] = {" + ", ".join(f"track{i}_cry" for i in range(n)) + "};\n")
    # names (screen codes = glyph map bytes), 12 characters each
    gl = {ch: (A.GLYPH_SLOT[ch] * 2) for ch in A.GLYPHS}
    for i, t in enumerate(tracks):
        nm = t.name.center(14)[:14]
        f.write(f"const char track{i}_name[14] = {{" + ", ".join(str(gl[c]) for c in nm) + "}; // " + nm + "\n")
    f.write("char * const track_names[NB_TRACKS] = {" + ", ".join(f"track{i}_name" for i in range(n)) + "};\n")
    f.close()


def main():
    tracks = []
    for i, fn in enumerate(TRACKS):
        t = fn()
        t.build()
        render_preview(t, os.path.join(ROOT, "resources", f"track_{i}.png"))
        tracks.append(t)
        print(f"track {i}: {t.name}, {len(t.nodes)} waypoints")
    emit(tracks, os.path.join(ROOT, "src", "gen", "tracks.c"))


if __name__ == "__main__":
    main()
