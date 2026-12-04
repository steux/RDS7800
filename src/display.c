/*
    display.c : split screen display engine for Highline Havoc

    Screen layout (224 lines, NTSC):
      - view 0 (player 1) : 104 lines, 8-line tile zones scrolled in both directions
      - HUD               : 2 zones of 8 lines (time, laps, damage, weapons)
      - view 1 (player 2) : 104 lines
    Each view is drawn with one indirect (character map) object per zone that points straight
    into the track map in ROM, so the background costs no RAM. Fine vertical scrolling is done
    by changing the height of the first and last zones of a view. The last (partial) zone needs
    another CHARBASE, which a display list interrupt (DLI) switches on the fly.
    Sprites use 16-line holey DMA graphics, cut across 8-line zones.
*/

#define DL_SIZE 32
#define DL_LIMIT (DL_SIZE - 6)
#include "gen/dlbuf.h"

char buffer;            // back buffer being built (0 or 1)
char *dlp;              // current display list pointer
char *dllp;             // current DLL pointer
char view;              // view being built
char vbase;             // display list index base: buffer * 28 + view * 14
char dli_idx;           // DLI counter (reset at VBLANK)
char cb_base;           // CHARBASE of the current track's character set
char first_dli;         // $80: the first zone of the view being listed needs a DLI

ramchip char dlend[56];
ramchip char dll0[132], dll1[132];
ramchip char hud0[20], hud1[20];
ramchip char dli_cb[6];
ramchip char next_cb[6];
ramchip char obj_xl[24], obj_xh[24], obj_yl[24], obj_yh[24], obj_lo[24], obj_hi[24], obj_hdr[24], obj_h[24];
char obj_n, obj_i;
ramchip short cam_x[2], cam_y[2];
ramchip char vfine[2], vnz[2];
ramchip char map_hi;    // high byte of the current track map
ramchip char coll_hi;   // high byte of the current collision map
ramchip char tv_pal;    // 0 = NTSC, 1 = PAL

// Sprite parameters (zero page, read by engine.asm)
short sp_x, sp_y;
char sp_lo, sp_hi, sp_hdr, sp_h;

const char blank_dl[2] = {0, 0};
const char hud_dl0[7] = {hud0, 0x60, hud0 >> 8, (7 << 5) | 12, 0, 0, 0};
const char hud_dl1[7] = {hud1, 0x60, hud1 >> 8, (7 << 5) | 12, 0, 0, 0};

char vbl_counter;       // incremented by the last DLI of every frame (bottom of the screen)

// Display list interrupt: switch CHARBASE for the next zone, or (value 0, bottom of the screen)
// count frames and get ready for the next frame.
// Kept as short as possible since it must complete before the next line's DMA.
const char SHORT_INTERRUPT = 1;
void interrupt dli()
{
    asm("PHA", 1);
    asm("TXA", 1);
    asm("PHA", 1);
    asm("LDX dli_idx", 2);
    asm("LDA dli_cb,X", 3);
    asm("BEQ *+10", 2);       // value 0: jump to the frame counter below
    asm("STA CHARBASE", 2);
    asm("INC dli_idx", 2);
    asm("PLA", 1);
    asm("TAX", 1);
    asm("PLA", 1);
    asm("RTI", 1);
    asm("INC vbl_counter", 2);
    asm("STA dli_idx", 2);    // A = 0: restart the sequence for the next frame
    asm("LDA cb_base", 2);
    asm("STA CHARBASE", 2);
    asm("PLA", 1);
    asm("TAX", 1);
    asm("PLA", 1);
}

void detect_tv()
{
    while (!(*MSTAT & 0x80)); // Wait for VBLANK
    while (*MSTAT & 0x80);    // Wait for end of VBLANK
    X = 0;
    do {
        strobe(WSYNC);
        strobe(WSYNC);
        X++;
    } while (!(*MSTAT & 0x80));
    tv_pal = 0;
    if (X >= 135) tv_pal = 1;
}

// Zero page work variables shared with engine.asm
char sp_xl, sp_yl, sp_fine, sp_nz, sp_d, sp_z, sp_page;
char bg_lo, bg_hi, bg_hpos;
char mtmp, dll_y, dll_k, ttype, theight;
short qx, qy;           // query position for terrain_asm
char *mptr;

#include "engine.asm"

// Builds the background objects of the current view (one indirect object per zone)
void build_view_bg()
{
    char row, col, fine, t1, t2;
    X = view;
    t1 = cam_y[X];
    t2 = cam_y[X] >> 8;
    fine = t1 & 7;
    row = (t1 >> 3) | (t2 << 5);
    t1 = cam_x[X];
    t2 = cam_x[X] >> 8;
    bg_hpos = -(t1 & 7);
    col = (t1 >> 3) | (t2 << 5);
    sp_nz = 13;
    if (fine) sp_nz = 14;
    vfine[X] = fine;
    vnz[X] = sp_nz;
    vbase = 0;
    if (view) vbase = 14;
    if (buffer) vbase += 28;
    bg_lo = ((row & 3) << 6) | col;
    bg_hi = map_hi + (row >> 2);
    asm("JSR bg_loop_asm", 3);
}

#define draw_sprite() asm("JSR draw_sprite_asm", 3)

// Writes one DLL entry
char dll_flags;
char *dll_dl;
void dll_entry()
{
    Y = dll_y;
    dllp[Y] = dll_flags;
    dllp[++Y] = dll_dl >> 8;
    dllp[++Y] = dll_dl;
    Y++;
    dll_y = Y;
}

void build_dll()
{
    char v;
    if (buffer) dllp = dll1; else dllp = dll0;
    dll_y = 0;
    dll_dl = blank_dl;
    if (tv_pal) {
        dll_flags = 0x0f;
        dll_entry();
        dll_entry();
        dll_flags = 0x07;
        dll_entry();
    }
    dll_flags = 0x07;
    dll_entry();
    dll_k = 0;
    for (v = 0; v != 2; v++) {
        X = v;
        sp_fine = vfine[X];
        sp_nz = vnz[X];
        vbase = 0;
        first_dli = 0;
        if (v) {
            // back to the track's character set after the status bar
            vbase = 14;
            first_dli = 0x80;
            X = dll_k++;
            next_cb[X] = cb_base;
        }
        if (buffer) vbase += 28;
        asm("JSR dll_view_asm", 3);
        if (v == 0) {
            dll_flags = 0x87;
            dll_dl = hud_dl0;
            dll_entry();
            X = dll_k++;
            next_cb[X] = tiles0 >> 8;   // status bar font
            dll_flags = 0x07;
            dll_dl = hud_dl1;
            dll_entry();
        }
    }
    dll_dl = blank_dl;
    dll_flags = 0x8f;           // DLI: end of the visible screen (frame counter)
    X = dll_k;
    next_cb[X] = 0;
    dll_entry();
    dll_flags = 0x0f;
    dll_entry();
    if (tv_pal) {
        dll_entry();
        dll_entry();
        dll_entry();
    }
}

// Waits until 2 frames have been displayed since the last flip (steady 30 Hz game) and shows
// the buffer that was just built. Called right after the bottom of the screen has been drawn.
void flip()
{
    char c;
    if (vbl_counter == 255) {
        // first frame, display not started yet: no wait
    } else if (vbl_counter < 2) {
        while (vbl_counter < 2);
    } else {
        // late: wait for the bottom of the current frame so the DLI sequence stays in sync
        c = vbl_counter;
        while (vbl_counter == c);
    }
    vbl_counter = 0;
    if (buffer) {
        *DPPH = dll1 >> 8;
        *DPPL = dll1;
    } else {
        *DPPH = dll0 >> 8;
        *DPPL = dll0;
    }
    dli_cb[0] = next_cb[0];
    dli_cb[1] = next_cb[1];
    dli_cb[2] = next_cb[2];
    dli_cb[3] = next_cb[3];
    dli_cb[4] = next_cb[4];
    dli_cb[5] = next_cb[5];
    dli_idx = 0;
    *CHARBASE = cb_base;
    buffer ^= 1;
}

void display_init()
{
    *CTRL = 0x7f;   // DMA off
    *BACKGRND = 0;
    for (X = 19; X >= 0; X--) {
        hud0[X] = G_SPACE;
        hud1[X] = G_SPACE;
    }
    cb_base = tiles0 >> 8;
    for (X = 0; X != 56; X++) {
        dlp = dl_ptr[X];
        dlp[Y = 1] = 0x60;      // indirect mode, 5-byte header
        dlp[Y = 3] = 11;        // palette 0, 21 characters
        dlp[Y = 6] = 0;
    }
    *CHARBASE = cb_base;
    cam_x[0] = 0; cam_y[0] = 0;
    cam_x[1] = 0; cam_y[1] = 0;
    buffer = 0;
    vbl_counter = 0;
    dli_idx = 0;
    dli_cb[0] = 0;
    dli_cb[1] = 0;
    dli_cb[2] = 0;
    dli_cb[3] = 0;
    dli_cb[4] = 0;
    dli_cb[5] = 0;
}

void display_on()
{
    // start the display at the top of a frame, so that the DLI sequence is in step
    while (*MSTAT & 0x80);
    while (!(*MSTAT & 0x80));
    dli_idx = 0;
    *CTRL = 0x50;   // DMA on, 2-byte characters, 160A, background color border
}
