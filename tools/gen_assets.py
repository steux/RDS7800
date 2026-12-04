#!/usr/bin/env python3
"""
Procedural art generator for Highline Havoc (Atari 7800).

All graphics are original and drawn by code. This script writes:
  resources/tiles.png + resources/tiles.yaml     (background tileset, 160A, 8 lines)
  resources/sprites.png + resources/sprites.yaml (cars, shadows, items, fx, 160A, 16-line holey DMA)
  src/gen/tile_types.c                            (gameplay type for every tile slot)
  src/gen/tile_slots.h                            (tile slot numbers used by code and track builder)

The PNG files use "320 format" (each 160A fat pixel is 2 png pixels wide), as expected by
sprites7800 from tools7800. Colors are mapped through YAML palettes:
  index 1 -> (255, 0, 0), index 2 -> (0, 255, 0), index 3 -> (0, 0, 255), index 0 -> black.
"""
import math
import os
import sys
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(ROOT, "resources")
GEN = os.path.join(ROOT, "src", "gen")

RGB = {0: (0, 0, 0), 1: (255, 0, 0), 2: (0, 255, 0), 3: (0, 0, 255)}

# ---------------------------------------------------------------------------------------------
# Tile slots (128 slots of 8x8 fat pixels; the map stores slot * 2 because of 2-byte characters)
# ---------------------------------------------------------------------------------------------
S = {}
S["GRASS"] = 0
S["GRASS_T1"] = 1
S["GRASS_T2"] = 2
S["ROAD"] = 3           # 3..18 : road + curb mask (N=1, E=2, S=4, W=8)
S["HIGH"] = 19          # 19..26: raised road + rim mask (N=1, E=2, W=4)
S["FACE_L"] = 27
S["FACE_M"] = 28
S["FACE_R"] = 29
S["FACE_LR"] = 30
S["RAMP_M"] = 31
S["RAMP_L"] = 32
S["RAMP_R"] = 33
S["KICKER"] = 34
S["FINISH"] = 35
S["WATER1"] = 36
S["WATER2"] = 37
S["PIT"] = 38
S["TREE"] = 39
S["BLOCK_TOP"] = 40
S["BLOCK_FACE"] = 41
S["DIRT"] = 42
S["BOOST"] = 43
S["DIAG_SE"] = 44       # road fills the south-east half
S["DIAG_SW"] = 45
S["DIAG_NE"] = 46
S["DIAG_NW"] = 47
S["TIRES"] = 48
S["STAND"] = 49
S["HIGH_FINISH"] = 50
S["FACE_ROAD_M"] = 51   # wall face standing on road (shadow on asphalt)
S["BRIDGE"] = 52        # raised road plank deck over an underpass
S["UNDERFACE"] = 53     # wall face with an underpass opening (ground road goes under)
S["GLYPH"] = 64         # 64.. glyphs

GLYPHS = " 0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ:/.-!"
EXTRA_GLYPHS = ["BAR_FULL", "BAR_EMPTY", "ICON_OIL", "ICON_MINE", "ICON_MISSILE",
                "ICON_TURBO", "ICON_REPAIR", "ICON_NONE", "BAR_HALF", "FLAG"]

# Gameplay types (must match the T_* defines in the game code)
T = dict(GRASS=0, ROAD=1, HIGH=2, FACE=3, RAMP=4, KICKER=5, WATER=6, PIT=7, SOLID=8,
         DIRT=9, BOOST=10, FINISH=11, BRIDGE=12, UNDER=13)

tiles = [None] * 128
types = [T["SOLID"]] * 128


def blank(c=0):
    return [[c] * 8 for _ in range(8)]


def put(t, slot, typ):
    tiles[slot] = t
    types[slot] = T[typ]


def dots(t, pts, c):
    for (x, y) in pts:
        t[y][x] = c
    return t


# Grass ------------------------------------------------------------------------------------------
put(blank(), S["GRASS"], "GRASS")
put(dots(blank(), [(1, 2), (5, 6), (6, 1)], 3), S["GRASS_T1"], "GRASS")
put(dots(blank(), [(2, 5), (6, 3), (3, 0)], 3), S["GRASS_T2"], "GRASS")


# Road with curbs ----------------------------------------------------------------------------------
def road(mask):
    t = blank(1)
    # subtle asphalt grain
    dots(t, [(2, 3), (6, 6)], 3)
    if mask & 1:   # north curb
        for x in range(8):
            t[0][x] = 2 if (x // 2) % 2 == 0 else 3
    if mask & 4:   # south curb
        for x in range(8):
            t[7][x] = 2 if (x // 2) % 2 == 0 else 3
    if mask & 8:   # west curb
        for y in range(8):
            t[y][0] = 2 if (y // 2) % 2 == 0 else 3
    if mask & 2:   # east curb
        for y in range(8):
            t[y][7] = 2 if (y // 2) % 2 == 0 else 3
    # rounded outer corners
    if mask & 1 and mask & 8:
        t[0][0] = 0
    if mask & 1 and mask & 2:
        t[0][7] = 0
    if mask & 4 and mask & 8:
        t[7][0] = 0
    if mask & 4 and mask & 2:
        t[7][7] = 0
    return t


for m in range(16):
    put(road(m), S["ROAD"] + m, "ROAD")


# Raised road (level 1). Lighter deck with rims; the south side is drawn by FACE tiles -------------
def high(mask):
    t = blank(1)
    for y in range(8):
        for x in range(8):
            if (x + 2 * y) % 7 == 0:
                t[y][x] = 2      # light deck texture (concrete slabs)
    if mask & 1:
        for x in range(8):
            t[0][x] = 2
            t[1][x] = 1
    if mask & 4:   # west rim
        for y in range(8):
            t[y][0] = 2
    if mask & 2:   # east rim
        for y in range(8):
            t[y][7] = 2
    return t


for m in range(8):
    put(high(m), S["HIGH"] + m, "HIGH")


# Wall faces: 6 lines of wall, 2 lines of cast shadow on the ground below --------------------------
def face(left, right, ground=0):
    t = blank(3)
    for x in range(8):
        t[0][x] = 2                      # top lip of the raised section
        t[3][x] = 1                      # mortar line
    for y in (1, 2):
        t[y][3] = 1
    for y in (4, 5):
        t[y][6] = 1
        t[y][1] = 1
    for y in (6, 7):
        for x in range(8):
            t[y][x] = 3 if (x + y) % 2 == 0 else ground
    if left:
        for y in range(1, 6):
            t[y][0] = 2
    if right:
        for y in range(1, 6):
            t[y][7] = 1
    return t


put(face(True, False), S["FACE_L"], "FACE")
put(face(False, False), S["FACE_M"], "FACE")
put(face(False, True), S["FACE_R"], "FACE")
put(face(True, True), S["FACE_LR"], "FACE")
put(face(False, False, ground=1), S["FACE_ROAD_M"], "FACE")


# Ramps (slope climbing north) ---------------------------------------------------------------------
def ramp(left, right):
    t = blank(1)
    for y in range(8):
        if y % 3 == 0:
            for x in range(8):
                t[y][x] = 2
        if y % 3 == 2:
            for x in range(8):
                t[y][x] = 3 if x % 2 == 0 else 1
    if left:
        for y in range(8):
            t[y][0] = 3
    if right:
        for y in range(8):
            t[y][7] = 3
    return t


put(ramp(False, False), S["RAMP_M"], "RAMP")
put(ramp(True, False), S["RAMP_L"], "RAMP")
put(ramp(False, True), S["RAMP_R"], "RAMP")

# Jump kicker: yellow-ish chevrons on asphalt (light color) ------------------------------------------
k = blank(1)
for y in range(8):
    for x in range(8):
        if (x + y) % 4 == 0 or (x - y) % 4 == 0:
            k[y][x] = 2
for x in range(8):
    k[7][x] = 3
put(k, S["KICKER"], "KICKER")

# Finish line (checker) -----------------------------------------------------------------------------
f = blank()
for y in range(8):
    for x in range(8):
        f[y][x] = 2 if ((x // 2) + (y // 2)) % 2 == 0 else 3
put(f, S["FINISH"], "FINISH")
hf = [row[:] for row in f]
put(hf, S["HIGH_FINISH"], "FINISH")

# Water ----------------------------------------------------------------------------------------------
w1 = blank(3)
dots(w1, [(1, 1), (2, 1), (5, 4), (6, 4), (2, 6), (3, 6)], 1)
dots(w1, [(6, 1), (1, 4)], 2)
put(w1, S["WATER1"], "WATER")
w2 = blank(3)
dots(w2, [(4, 2), (5, 2), (0, 5), (1, 5), (6, 7), (7, 7)], 1)
dots(w2, [(2, 3), (5, 6)], 2)
put(w2, S["WATER2"], "WATER")

# Pit (dark chasm) ------------------------------------------------------------------------------------
p = blank(3)
for x in range(8):
    p[0][x] = 1
    if x % 2 == 0:
        p[1][x] = 1
put(p, S["PIT"], "PIT")

# Tree (round crown seen from above, with light side up-left) -------------------------------------
tr = blank()
crown = [(x, y) for y in range(8) for x in range(8) if (x - 3.5) ** 2 + ((y - 3.3) * 1.0) ** 2 <= 11.5]
for (x, y) in crown:
    tr[y][x] = 3
for (x, y) in [(2, 1), (3, 1), (1, 2), (2, 2), (3, 3)]:
    tr[y][x] = 1
for (x, y) in [(2, 1), (1, 2)]:
    tr[y][x] = 2
put(tr, S["TREE"], "SOLID")

# Concrete block (barrier), top and face --------------------------------------------------------------
bt = blank(2)
for x in range(8):
    bt[7][x] = 1
for y in range(8):
    bt[y][7] = 1
bt[0][0] = 0
bt[0][7] = 0
put(bt, S["BLOCK_TOP"], "SOLID")
bf = blank(3)
for x in range(8):
    bf[0][x] = 1
for y in (6, 7):
    for x in range(8):
        bf[y][x] = 3 if (x + y) % 2 == 0 else 0
put(bf, S["BLOCK_FACE"], "SOLID")

# Dirt ------------------------------------------------------------------------------------------------
d = blank()
for y in range(8):
    for x in range(8):
        if (x * 3 + y * 5) % 4 == 0:
            d[y][x] = 1
        if (x * 7 + y * 3) % 11 == 0:
            d[y][x] = 3
put(d, S["DIRT"], "DIRT")

# Boost pad -------------------------------------------------------------------------------------------
b = blank(1)
for y in range(8):
    for x in range(8):
        if abs(x - 3.5) <= 3.5 - abs((y % 4) - 1.5) * 2 and y % 4 != 3:
            b[y][x] = 2
put(b, S["BOOST"], "BOOST")


# Diagonal road pieces --------------------------------------------------------------------------------
def diag(kind):
    t = blank()
    for y in range(8):
        for x in range(8):
            if kind == "SE":
                inside = x + y >= 7
                edge = x + y == 7
            elif kind == "SW":
                inside = x <= y
                edge = x == y
            elif kind == "NE":
                inside = x >= y
                edge = x == y
            else:  # NW
                inside = x + y <= 7
                edge = x + y == 7
            if inside:
                t[y][x] = 2 if edge else 1
    return t


put(diag("SE"), S["DIAG_SE"], "ROAD")
put(diag("SW"), S["DIAG_SW"], "ROAD")
put(diag("NE"), S["DIAG_NE"], "ROAD")
put(diag("NW"), S["DIAG_NW"], "ROAD")

# Tire wall -------------------------------------------------------------------------------------------
tw = blank()
for (cx, cy) in [(2, 2), (6, 2), (2, 6), (6, 6)]:
    for y in range(8):
        for x in range(8):
            dd = (x - cx + 0.5) ** 2 + (y - cy + 0.5) ** 2
            if dd <= 4.2:
                tw[y][x] = 3
            if dd <= 1.0:
                tw[y][x] = 1
put(tw, S["TIRES"], "SOLID")

# Grandstand (crowd) ----------------------------------------------------------------------------------
st = blank(3)
for y in range(8):
    for x in range(8):
        if y % 2 == 0 and (x + y // 2) % 2 == 0:
            st[y][x] = 2
        elif y % 2 == 1:
            st[y][x] = 1
put(st, S["STAND"], "SOLID")

# Bridge deck (raised, planks) ------------------------------------------------------------------------
br = blank(1)
for y in range(8):
    if y % 2 == 1:
        for x in range(8):
            br[y][x] = 3 if x % 4 == 0 else 1
    else:
        for x in range(8):
            br[y][x] = 2 if x == 0 or x == 7 else 1
put(br, S["BRIDGE"], "BRIDGE")
uf = blank(3)
for x in range(8):
    uf[0][x] = 2
for y in range(1, 8):
    uf[y][0] = 1
    uf[y][7] = 1
for y in (6, 7):
    for x in range(1, 7):
        uf[y][x] = 3 if (x + y) % 2 == 0 else 1
put(uf, S["UNDERFACE"], "UNDER")

# ---------------------------------------------------------------------------------------------
# Font: 5x7 glyphs in an 8x8 opaque cell (color 1 = panel, 2 = ink, 3 = accent)
# ---------------------------------------------------------------------------------------------
FONT = {
    ' ': ["     "] * 7,
    '0': [" ### ", "#   #", "#  ##", "# # #", "##  #", "#   #", " ### "],
    '1': ["  #  ", " ##  ", "  #  ", "  #  ", "  #  ", "  #  ", " ### "],
    '2': [" ### ", "#   #", "    #", "  ## ", " #   ", "#    ", "#####"],
    '3': ["#### ", "    #", "    #", " ### ", "    #", "    #", "#### "],
    '4': ["   # ", "  ## ", " # # ", "#  # ", "#####", "   # ", "   # "],
    '5': ["#####", "#    ", "#### ", "    #", "    #", "#   #", " ### "],
    '6': [" ### ", "#    ", "#    ", "#### ", "#   #", "#   #", " ### "],
    '7': ["#####", "    #", "   # ", "  #  ", "  #  ", "  #  ", "  #  "],
    '8': [" ### ", "#   #", "#   #", " ### ", "#   #", "#   #", " ### "],
    '9': [" ### ", "#   #", "#   #", " ####", "    #", "    #", " ### "],
    'A': [" ### ", "#   #", "#   #", "#####", "#   #", "#   #", "#   #"],
    'B': ["#### ", "#   #", "#   #", "#### ", "#   #", "#   #", "#### "],
    'C': [" ### ", "#   #", "#    ", "#    ", "#    ", "#   #", " ### "],
    'D': ["#### ", "#   #", "#   #", "#   #", "#   #", "#   #", "#### "],
    'E': ["#####", "#    ", "#    ", "#### ", "#    ", "#    ", "#####"],
    'F': ["#####", "#    ", "#    ", "#### ", "#    ", "#    ", "#    "],
    'G': [" ### ", "#   #", "#    ", "# ###", "#   #", "#   #", " ####"],
    'H': ["#   #", "#   #", "#   #", "#####", "#   #", "#   #", "#   #"],
    'I': [" ### ", "  #  ", "  #  ", "  #  ", "  #  ", "  #  ", " ### "],
    'J': ["  ###", "   # ", "   # ", "   # ", "   # ", "#  # ", " ##  "],
    'K': ["#   #", "#  # ", "# #  ", "##   ", "# #  ", "#  # ", "#   #"],
    'L': ["#    ", "#    ", "#    ", "#    ", "#    ", "#    ", "#####"],
    'M': ["#   #", "## ##", "# # #", "# # #", "#   #", "#   #", "#   #"],
    'N': ["#   #", "##  #", "# # #", "#  ##", "#   #", "#   #", "#   #"],
    'O': [" ### ", "#   #", "#   #", "#   #", "#   #", "#   #", " ### "],
    'P': ["#### ", "#   #", "#   #", "#### ", "#    ", "#    ", "#    "],
    'Q': [" ### ", "#   #", "#   #", "#   #", "# # #", "#  # ", " ## #"],
    'R': ["#### ", "#   #", "#   #", "#### ", "# #  ", "#  # ", "#   #"],
    'S': [" ####", "#    ", "#    ", " ### ", "    #", "    #", "#### "],
    'T': ["#####", "  #  ", "  #  ", "  #  ", "  #  ", "  #  ", "  #  "],
    'U': ["#   #", "#   #", "#   #", "#   #", "#   #", "#   #", " ### "],
    'V': ["#   #", "#   #", "#   #", "#   #", "#   #", " # # ", "  #  "],
    'W': ["#   #", "#   #", "#   #", "# # #", "# # #", "## ##", "#   #"],
    'X': ["#   #", "#   #", " # # ", "  #  ", " # # ", "#   #", "#   #"],
    'Y': ["#   #", "#   #", " # # ", "  #  ", "  #  ", "  #  ", "  #  "],
    'Z': ["#####", "    #", "   # ", "  #  ", " #   ", "#    ", "#####"],
    ':': ["     ", "  #  ", "  #  ", "     ", "  #  ", "  #  ", "     "],
    '/': ["    #", "    #", "   # ", "  #  ", " #   ", "#    ", "#    "],
    '.': ["     ", "     ", "     ", "     ", "     ", " ##  ", " ##  "],
    '-': ["     ", "     ", "     ", " ### ", "     ", "     ", "     "],
    '!': ["  #  ", "  #  ", "  #  ", "  #  ", "  #  ", "     ", "  #  "],
}


def glyph(ch):
    t = blank(1)
    rows = FONT[ch]
    for y in range(7):
        for x in range(5):
            if rows[y][x] == '#':
                t[y][x + 1] = 2
    return t


slot = S["GLYPH"]
GLYPH_SLOT = {}
for ch in GLYPHS:
    put(glyph(ch), slot, "SOLID")
    GLYPH_SLOT[ch] = slot
    slot += 1


def icon(pattern):
    t = blank(1)
    for y, row in enumerate(pattern):
        for x, c in enumerate(row):
            if c != ' ':
                t[y][x] = {'#': 2, '+': 3, '.': 1}[c]
    return t


ICONS = {
    "BAR_FULL": ["        ", "++++++++", "++++++++", "++++++++", "++++++++", "++++++++", "        ", "        "],
    "BAR_HALF": ["        ", "++++    ", "++++    ", "++++    ", "++++    ", "++++    ", "        ", "        "],
    "BAR_EMPTY": ["        ", "        ", "        ", "        ", "        ", "        ", "        ", "        "],
    "ICON_OIL": ["        ", "  +++   ", " +++++  ", "++#++++ ", "+++++++ ", " +++++  ", "  ++    ", "        "],
    "ICON_MINE": ["   #    ", " # # #  ", "  +++   ", "##+#+## ", "  +++   ", " # # #  ", "   #    ", "        "],
    "ICON_MISSILE": ["        ", "        ", " #      ", "+######+", " #      ", "        ", "        ", "        "],
    "ICON_TURBO": ["  #     ", "  ##    ", "+++###  ", "++++### ", "+++###  ", "  ##    ", "  #     ", "        "],
    "ICON_REPAIR": ["        ", "  ###   ", "  #+#   ", "###+### ", "#+++++# ", "###+### ", "  #+#   ", "  ###   "],
    "ICON_NONE": ["        "] * 8,
    "FLAG": ["#+#+#+  ", "+#+#+#  ", "#+#+#+  ", "+#+#+#  ", "#       ", "#       ", "#       ", "#       "],
}
for name in EXTRA_GLYPHS:
    put(icon(ICONS[name]), slot, "SOLID")
    GLYPH_SLOT[name] = slot
    slot += 1
assert slot <= 128, slot

for i in range(128):
    if tiles[i] is None:
        tiles[i] = blank()


# ---------------------------------------------------------------------------------------------
# Write tileset PNG + YAML (one 8-line sprite per 16 tiles = 32 bytes, declared consecutively)
# ---------------------------------------------------------------------------------------------
def save_tiles():
    img = Image.new("RGB", (128 * 16, 8), (0, 0, 0))
    px = img.load()
    for i, t in enumerate(tiles):
        for y in range(8):
            for x in range(8):
                c = RGB[t[y][x]]
                px[i * 16 + 2 * x, y] = c
                px[i * 16 + 2 * x + 1, y] = c
    img.save(os.path.join(RES, "tiles.png"))
    # Magnified preview for humans
    prev = Image.new("RGB", (16 * 8 * 2 * 3, 8 * 8 * 3), (0, 0, 0))
    pal = {0: (40, 140, 40), 1: (110, 110, 110), 2: (220, 220, 200), 3: (40, 40, 60)}
    pp = prev.load()
    for i, t in enumerate(tiles):
        ox = (i % 16) * 16 * 3
        oy = (i // 16) * 8 * 3
        for y in range(8):
            for x in range(8):
                for yy in range(3):
                    for xx in range(6):
                        pp[ox + x * 6 + xx, oy + y * 3 + yy] = pal[t[y][x]]
    prev.save(os.path.join(RES, "tiles_preview.png"))
    with open(os.path.join(RES, "tiles.yaml"), "w") as f:
        f.write("# Generated by tools/gen_assets.py - background tileset (128 tiles, 2 bytes each)\n")
        f.write("palettes:\n  - name: idx\n    colors:\n    - [255, 0, 0]\n    - [0, 255, 0]\n    - [0, 0, 255]\n")
        f.write("sprite_sheets:\n  - image: tiles.png\n    default_height: 8\n    sprites:\n")
        for i in range(8):
            f.write(f"      - name: tiles{i}\n        top: 0\n        left: {i * 256}\n        width: 256\n"
                    f"        height: 8\n        holeydma: false\n        palette: idx\n        bank: 7\n")


# ---------------------------------------------------------------------------------------------
# Sprites (16-line holey DMA blocks)
# ---------------------------------------------------------------------------------------------
def new_canvas(wfat):
    return [[0] * wfat for _ in range(16)]


def car_frame(theta):
    """12 fat px x 16 lines, car centered at fat (6, 8). Returns 2D color array."""
    c = new_canvas(12)
    L, W = 12.5, 7.4          # square units (1 line = 1 unit, 1 fat px = 2 units wide)
    fx, fy = math.cos(theta), math.sin(theta)
    rx, ry = -fy, fx

    def local(px, py):
        # sample point in units relative to center
        u = px * fx + py * fy       # along car
        v = px * rx + py * ry       # across car
        return u, v

    for row in range(16):
        for col in range(12):
            for (ox, oy) in [(0.0, 0.0)]:
                X = (col - 6 + 0.5) * 2.0
                Y = row - 8 + 0.5
                # body side (2.5D: visible lower side, shifted down by 2 lines)
                u, v = local(X, Y - 1.6)
                side = abs(u) <= L / 2 and abs(v) <= W / 2
                u2, v2 = local(X, Y + 0.6)
                top = abs(u2) <= L / 2 - 0.3 and abs(v2) <= W / 2 - 0.3
                col_v = 0
                if side:
                    col_v = 3
                    # wheels slightly visible as dark; body side keeps color 1 between wheels
                    if abs(u) < L / 2 - 3.4:
                        col_v = 1
                if top:
                    col_v = 1
                    if 0.8 <= u2 <= 2.8 and abs(v2) <= W / 2 - 1.1:
                        col_v = 3                       # windshield
                    elif -4.6 <= u2 <= -3.4 and abs(v2) <= W / 2 - 1.1:
                        col_v = 3                       # rear window
                    elif -3.4 < u2 < 0.8 and abs(v2) <= W / 2 - 1.5:
                        col_v = 2                       # roof highlight
                    elif u2 > L / 2 - 1.4 and abs(v2) <= 1.1:
                        col_v = 2                       # hood stripe / lights
                c[row][col] = col_v
    return c


def shadow_frame():
    c = new_canvas(12)
    for row in range(16):
        for col in range(12):
            X = (col - 6 + 0.5) * 2.0
            Y = row - 8 + 0.5
            if (X / 8.0) ** 2 + (Y / 4.0) ** 2 <= 1.0:
                c[row][col] = 3 if (row + col) % 2 == 0 else 0
    return c


def item(kind):
    c = new_canvas(8)
    for row in range(16):
        for col in range(8):
            X = (col - 4 + 0.5) * 2.0
            Y = row - 8 + 0.5
            r2 = (X / 7.0) ** 2 + (Y / 3.6) ** 2
            if kind == "oil":
                if r2 <= 1.0 or ((X - 4) / 3.0) ** 2 + ((Y + 2) / 2.0) ** 2 <= 1.0:
                    c[row][col] = 3
                if (col, row) in [(3, 7), (4, 7), (5, 9)]:
                    c[row][col] = 2
            elif kind == "mine":
                if (X / 5.0) ** 2 + (Y / 3.0) ** 2 <= 1.0:
                    c[row][col] = 3
                if (X / 2.2) ** 2 + (Y / 1.4) ** 2 <= 1.0:
                    c[row][col] = 1
                if (col, row) in [(1, 8), (6, 8), (3, 4), (4, 4), (3, 11), (4, 11)]:
                    c[row][col] = 2
            elif kind == "crate":
                if 4 <= row <= 12 and 1 <= col <= 6:
                    c[row][col] = 1
                    if row in (4, 12) or col in (1, 6):
                        c[row][col] = 3
                q = ["  ##  ", "    # ", "   #  ", "  #   ", "      ", "  #   "]
                if 5 <= row <= 10 and 1 <= col <= 6:
                    if q[row - 5][col - 1] == '#':
                        c[row][col] = 2
                if row == 13 and 2 <= col <= 6:
                    c[row][col] = 3
    return c


def missile_frame(theta):
    c = new_canvas(8)
    fx, fy = math.cos(theta), math.sin(theta)
    for row in range(16):
        for col in range(8):
            X = (col - 4 + 0.5) * 2.0
            Y = row - 8 + 0.5
            u = X * fx + Y * fy
            v = -X * fy + Y * fx
            if -3.5 <= u <= 4.0 and abs(v) <= 1.3:
                c[row][col] = 2 if u > 2.0 else 3
            if -6.5 <= u < -3.5 and abs(v) <= 1.6:
                c[row][col] = 1
    return c


def explosion_frame(i):
    c = new_canvas(12)
    radius = [3.0, 5.0, 6.5, 7.0][i]
    for row in range(16):
        for col in range(12):
            X = (col - 6 + 0.5) * 2.0
            Y = row - 8 + 0.5
            r = math.sqrt((X / 1.6) ** 2 + Y ** 2)
            n = math.sin(col * 2.1 + row * 1.7 + i) * 0.9
            if r <= radius + n:
                if i == 3:
                    c[row][col] = 1 if (row + col) % 2 == 0 else 0
                elif r <= radius * 0.45:
                    c[row][col] = 3
                elif r <= radius * 0.75:
                    c[row][col] = 2
                else:
                    c[row][col] = 1
    return c


def save_sprites():
    groups = []   # (name, list of frames, wfat)
    groups.append(("car_gfx", [car_frame(2 * math.pi * i / 16) for i in range(16)], 12))
    groups.append(("explosion_gfx", [explosion_frame(i) for i in range(4)], 12))
    groups.append(("shadow_gfx", [shadow_frame()], 12))
    groups.append(("item_gfx", [item("oil"), item("mine"), item("crate")], 8))
    groups.append(("missile_gfx", [missile_frame(2 * math.pi * i / 8) for i in range(8)], 8))
    width = max(sum(w for _ in frames) for (_, frames, w) in groups) * 2
    img = Image.new("RGB", (width, 16 * len(groups)), (0, 0, 0))
    px = img.load()
    for gi, (name, frames, w) in enumerate(groups):
        for fi, fr in enumerate(frames):
            for y in range(16):
                for x in range(w):
                    col = RGB[fr[y][x]]
                    px[(fi * w + x) * 2, gi * 16 + y] = col
                    px[(fi * w + x) * 2 + 1, gi * 16 + y] = col
    img.save(os.path.join(RES, "sprites.png"))
    big = img.resize((img.width * 3, img.height * 6), Image.NEAREST)
    big.save(os.path.join(RES, "sprites_preview.png"))
    with open(os.path.join(RES, "sprites.yaml"), "w") as f:
        f.write("# Generated by tools/gen_assets.py - sprites (160A, 16-line holey DMA)\n")
        f.write("palettes:\n  - name: idx\n    colors:\n    - [255, 0, 0]\n    - [0, 255, 0]\n    - [0, 0, 255]\n")
        f.write("sprite_sheets:\n  - image: sprites.png\n    holeydma: 16\n    sprites:\n")
        for gi, (name, frames, w) in enumerate(groups):
            f.write(f"      - name: {name}\n        top: {gi * 16}\n        left: 0\n"
                    f"        width: {len(frames) * w * 2}\n        height: 16\n        palette: idx\n")


def save_types():
    with open(os.path.join(GEN, "tile_types.c"), "w") as f:
        f.write("// Generated by tools/gen_assets.py - gameplay type of each tile (indexed by map byte / 2)\n")
        f.write("const char tile_type[128] = {\n")
        f.write(",\n".join("    " + ", ".join(str(types[j]) for j in range(i, i + 16)) for i in range(0, 128, 16)))
        f.write("\n};\n")
    with open(os.path.join(GEN, "tile_slots.h"), "w") as f:
        f.write("// Generated by tools/gen_assets.py - tile slots (map bytes are slot * 2)\n")
        for k, v in S.items():
            f.write(f"#define TILE_{k} {v}\n")
        for k, v in T.items():
            f.write(f"#define T_{k} {v}\n")
        for ch, v in GLYPH_SLOT.items():
            if len(ch) == 1:
                name = {' ': 'SPACE', ':': 'COLON', '/': 'SLASH', '.': 'DOT', '-': 'DASH', '!': 'BANG'}.get(ch, ch)
                f.write(f"#define G_{name} {v * 2}\n")
            else:
                f.write(f"#define G_{ch} {v * 2}\n")
    # glyph table for the track builder / text tools
    with open(os.path.join(GEN, "glyphs.txt"), "w") as f:
        for ch, v in GLYPH_SLOT.items():
            f.write(f"{ch}\t{v}\n")


if __name__ == "__main__":
    os.makedirs(RES, exist_ok=True)
    os.makedirs(GEN, exist_ok=True)
    save_tiles()
    save_sprites()
    save_types()
    print("assets generated")
