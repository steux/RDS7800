/*
    cars.c : car physics, terrain rules, weapons and CPU drivers for Highline Havoc

    World coordinates: x in fat 160A pixels (0..511), y in scanlines (0..511).
    Directions: 64 steps, 0 = east, 16 = south, 32 = west, 48 = north.
    Heights: the collision map gives the height of every tile (0..16 pixels: ground, middle and
    high level, ramps in between). Cars climb ramps, fall off edges and are stopped by walls.
*/

#define NCARS 4

#define ST_RUN   0
#define ST_SPIN  1
#define ST_SINK  2
#define ST_DEAD  3

#define W_NONE    0
#define W_OIL     1
#define W_MINE    2
#define W_MISSILE 3
#define W_TURBO   4

#define IN_UP    1
#define IN_DOWN  2
#define IN_LEFT  4
#define IN_RIGHT 8
#define IN_FIRE  64
#define IN_GAS2  128

ramchip short car_x[NCARS], car_y[NCARS];
ramchip char car_xf[NCARS], car_yf[NCARS];
ramchip char car_dir[NCARS];
ramchip signed char car_speed[NCARS];
ramchip char car_alt[NCARS];            // altitude in 1/4 pixels
ramchip char car_air[NCARS];            // jumping or falling
ramchip char car_gnd[NCARS];
ramchip char car_t[NCARS];              // terrain type under the car            // height of the ground under the car (pixels)
ramchip signed char car_vz[NCARS];
ramchip char car_state[NCARS];
ramchip char car_timer[NCARS];
ramchip char car_damage[NCARS];
ramchip char car_wp[NCARS];
ramchip char car_lap[NCARS];
ramchip char car_done[NCARS];
ramchip char car_weapon[NCARS];
ramchip char car_ammo[NCARS];
ramchip char car_boost[NCARS];
ramchip char car_ai[NCARS];
ramchip char car_input[NCARS];
ramchip char car_prev_input[NCARS];
ramchip char car_stuck[NCARS];
ramchip char car_reverse[NCARS];
ramchip char car_tries[NCARS];
ramchip char car_rank[NCARS];
ramchip char car_hidden[NCARS];
ramchip char car_finish_time[NCARS];             // seconds when finished
ramchip char car_finish_min[NCARS];

char cid;                       // car being processed
short nx, ny;                   // new position
char nxf, nyf;

// Track data for the current race
ramchip char nb_wp;
char *wpx_ptr, *wpy_ptr, *wph_ptr;
ramchip char race_laps;
ramchip char finish_count;

// ------------------------------------------------------------------ items (ground objects)
#define NITEMS 10
#define I_NONE  0
#define I_OIL   1
#define I_MINE  2
#define I_CRATE 3
ramchip char item_type[NITEMS];
ramchip short item_x[NITEMS], item_y[NITEMS];
ramchip char item_h[NITEMS];        // height of the ground under the item (pixels)
ramchip char item_timer[NITEMS];     // lifetime (oil, mines) or respawn delay (crates)
ramchip char item_hide[NITEMS];      // crates: hidden while > 0
ramchip char item_owner[NITEMS];

// ------------------------------------------------------------------ missiles
#define NMISSILES 4
ramchip char mis_life[NMISSILES];
ramchip short mis_x[NMISSILES], mis_y[NMISSILES];
ramchip char mis_xf[NMISSILES], mis_yf[NMISSILES];
ramchip char mis_dir[NMISSILES];
ramchip char mis_owner[NMISSILES];
ramchip char mis_alt[NMISSILES];

// ------------------------------------------------------------------ explosions / splashes
#define NFX 4
ramchip char fx_timer[NFX];
ramchip short fx_x[NFX], fx_y[NFX];

// Collision map at (qx, qy) -> ttype, theight. Outside the map counts as solid.
#define terrain_at() asm("JSR terrain_asm", 3)

// Ground under something at altitude calt (pixels), from ttype / theight -> gnd, hid.
// Bridges have a road under them: what is below the deck drives under it, hidden.
char calt, gnd, hid;
void eff_ground()
{
    gnd = theight;
    hid = 0;
    if (ttype == T_BRIDGE) {
        if (calt + 6 < gnd) {
            gnd = 0;            // on the road under the deck
            hid = 1;
        }
    } else if (ttype == T_UNDER) hid = 1;
}

void add_fx()
{
    for (X = 0; X != NFX; X++) {
        if (!fx_timer[X]) {
            fx_timer[X] = 8;
            fx_x[X] = qx;
            fx_y[X] = qy;
            return;
        }
    }
}

// Respawn the car on the waypoint it last reached, heading for the next one
void respawn()
{
    char wp, nwp, a, tries;
    short s;
    signed char dx, dy;
    X = cid;
    wp = car_wp[X];
    for (tries = 0; tries < 8; tries++) {
        nwp = wp;
        if (wp) wp--; else wp = nb_wp - 1;
        Y = wp;
        s = wpx_ptr[Y];
        s <<= 1;
        car_x[X] = s;
        s = wpy_ptr[Y];
        s <<= 1;
        car_y[X] = s;
        // never respawn in water, in a pit or on a kicker run-up
        qx = car_x[X];
        qy = car_y[X];
        terrain_at();
        X = cid;
        if (ttype != T_WATER && ttype != T_PIT && ttype != T_KICKER && ttype != T_SOLID) break;
    }
    car_wp[X] = nwp;
    Y = wp;
    a = wph_ptr[Y];
    calt = a;
    eff_ground();
    X = cid;
    car_alt[X] = gnd << 2;
    car_gnd[X] = gnd;
    car_hidden[X] = hid;
    Y = wp;
    dx = wpx_ptr[Y];
    dy = wpy_ptr[Y];
    Y = nwp;
    a = wpx_ptr[Y];
    dx = a - dx;
    a = wpy_ptr[Y];
    dy = a - dy;
    a = atan2(dy, dx);
    X = cid;
    car_dir[X] = a >> 2;
    car_speed[X] = 0;
    car_air[X] = 0;
    car_vz[X] = 0;
    car_state[X] = ST_RUN;
    car_damage[X] = 0;
    car_boost[X] = 0;
    car_stuck[X] = 0;
    car_reverse[X] = 0;
}

void kill_car()
{
    X = cid;
    car_state[X] = ST_DEAD;
    car_timer[X] = 45;
    car_speed[X] = 0;
    qx = car_x[X] - 6;
    qy = car_y[X] - 8;
    calt = car_alt[X] >> 2;
    qy -= calt;
    add_fx();
    sfx_schedule(sfx_boom);
}

void hurt_car(char amount)
{
    X = cid;
    car_damage[X] += amount;
    if (car_damage[X] >= 8) {
        car_damage[X] = 8;
        kill_car();
    }
}

// Is terrain type ttype blocking for the current car?
// (ttype / theight at the probed point, calt = altitude of the car in pixels)
char blocking()
{
    eff_ground();
    if (ttype == T_SOLID) {
        if (calt >= gnd + 4) return 0;  // flying over it
        return 1;
    }
    X = cid;
    if (car_air[X]) {
        if (gnd > calt) return 1;       // hit a wall in the air
        return 0;
    }
    if (gnd > calt + 5) return 1;       // wall: more than one ramp step up
    return 0;
}

// Weapons -----------------------------------------------------------------------------------
void drop_item(char type)
{
    char i;
    for (i = 0; i != NITEMS; i++) {
        X = i;
        if (item_type[X] == I_NONE) {
            Y = cid;
            item_type[X] = type;
            Y = car_dir[Y];
            item_x[X] = car_x[Y = cid] - 4;
            item_y[X] = car_y[Y] - 8;
            item_x[X] -= probe_dx[Y = car_dir[Y = cid]];
            item_y[X] -= probe_dy[Y];
            item_x[X] -= probe_dx[Y];
            item_y[X] -= probe_dy[Y];
            item_h[X] = car_gnd[Y = cid];
            item_timer[X] = 255;
            item_hide[X] = 10;         // short arming delay
            item_owner[X] = cid;
            sfx_schedule(sfx_drop);
            return;
        }
    }
}

void fire_missile()
{
    char i;
    for (i = 0; i != NMISSILES; i++) {
        X = i;
        if (!mis_life[X]) {
            Y = cid;
            mis_life[X] = 25;
            mis_x[X] = car_x[Y];
            mis_y[X] = car_y[Y];
            mis_xf[X] = 0;
            mis_yf[X] = 0;
            mis_dir[X] = car_dir[Y];
            mis_owner[X] = cid;
            mis_alt[X] = car_alt[Y] >> 2;
            sfx_schedule(sfx_missile);
            return;
        }
    }
}

void use_weapon()
{
    char w;
    X = cid;
    w = car_weapon[X];
    if (w == W_NONE) return;
    if (w == W_OIL) drop_item(I_OIL);
    else if (w == W_MINE) drop_item(I_MINE);
    else if (w == W_MISSILE) fire_missile();
    else if (w == W_TURBO) {
        X = cid;
        car_boost[X] = 45;
        sfx_schedule(sfx_jump);
    }
    X = cid;
    car_ammo[X]--;
    if (!car_ammo[X]) car_weapon[X] = W_NONE;
}

// CPU driver ----------------------------------------------------------------------------------
void ai_drive()
{
    char wp, a, target, diff, in, i;
    short dxs, dys;
    signed char dx, dy;
    X = cid;
    wp = car_wp[X];
    // fell off a raised section (or gave up after several tries): the marshals put it back
    if (!car_air[X] && car_state[X] == ST_RUN) {
        i = (car_alt[X] >> 2) + 6;
        Y = wp;
        a = wph_ptr[Y];
        if (Y) Y--; else Y = nb_wp - 1;
        if (a > i && wph_ptr[Y] > i) car_tries[X] = 4;
    }
    if (car_tries[X] >= 4) {
        car_tries[X] = 0;
        car_state[X] = ST_SINK;
        car_timer[X] = 20;
        car_speed[X] = 0;
        car_input[X] = 0;
        return;
    }
    Y = wp;
    dxs = wpx_ptr[Y];
    dxs <<= 1;
    dxs -= car_x[X];
    dys = wpy_ptr[Y];
    dys <<= 1;
    dys -= car_y[X];
    // close to the waypoint: aim at the next one to cut corners smoothly
    a = dxs >> 8;
    i = dys >> 8;
    if ((a == 0 || a == 0xff) && (i == 0 || i == 0xff)) {
        dx = dxs;
        dy = dys;
        if (dx > -20 && dx < 20 && dy > -36 && dy < 36) {
            wp++;
            if (wp == nb_wp) wp = 0;
            Y = wp;
            dxs = wpx_ptr[Y];
            dxs <<= 1;
            dxs -= car_x[X];
            dys = wpy_ptr[Y];
            dys <<= 1;
            dys -= car_y[X];
        }
    }
    // scale to signed chars (x counts double: fat pixels are wide)
    dx = dxs >> 8;
    if (dx < -1 || dx > 0) {
        if (dx < 0) dx = -120; else dx = 120;
    } else {
        a = dxs;
        dx = a >> 2;
        if (dxs >> 8) dx |= 0xc0;
    }
    dy = dys >> 8;
    if (dy < -1 || dy > 0) {
        if (dy < 0) dy = -120; else dy = 120;
    } else {
        a = dys;
        dy = a >> 3;
        if (dys >> 8) dy |= 0xe0;
    }
    a = atan2(dy, dx);
    target = a >> 2;
    X = cid;
    diff = (target - car_dir[X]) & 63;
    in = IN_UP;
    if (diff >= 2 && diff < 32) in |= IN_RIGHT;
    else if (diff >= 32 && diff <= 62) in |= IN_LEFT;
    if (diff >= 10 && diff <= 54 && car_speed[X] > 60) in = in & ~IN_UP;
    // stuck against something: back up for a while
    if (car_reverse[X]) {
        car_reverse[X]--;
        in = IN_DOWN;
        if (diff < 32) in |= IN_LEFT; else in |= IN_RIGHT;
    } else {
        a = car_speed[X];
        if (a < 6 || a >= 250) {
            car_stuck[X]++;
            if (car_stuck[X] >= 25) {
                car_stuck[X] = 0;
                car_reverse[X] = 15;
                car_tries[X]++;
            }
        } else car_stuck[X] = 0;
    }
    // weapons: use them now and then
    if (car_weapon[X]) {
        a = rand();
        if (a < 6) in |= IN_FIRE;
        if (car_weapon[X] == W_TURBO && diff < 3) in |= IN_FIRE;
    }
    car_input[X] = in;
}

// Main per-car update -------------------------------------------------------------------------
void move_car()
{
    char in, st, maxs, lvl, d, fire, dxl, dyl, i, t2;
    signed char s, dxh, dyh;
    char *p;
    X = cid;
    st = car_state[X];
    if (st == ST_DEAD || st == ST_SINK) {
        car_timer[X]--;
        if (!car_timer[X]) respawn();
        return;
    }
    in = car_input[X];
    fire = in & ~car_prev_input[X];
    car_prev_input[X] = in;
    s = car_speed[X];
    // ---- steering
    if (st == ST_SPIN) {
        car_dir[X] = (car_dir[X] + 9) & 63;
        car_timer[X]--;
        if (!car_timer[X]) car_state[X] = ST_RUN;
        in = 0;
    } else if (!car_air[X]) {
        if (s > 4 || s < -4) {
            if (in & IN_LEFT) car_dir[X] = (car_dir[X] - 2) & 63;
            if (in & IN_RIGHT) car_dir[X] = (car_dir[X] + 2) & 63;
        }
    }
    if (fire & IN_FIRE) {
        use_weapon();
        X = cid;
    }
    // ---- terrain under the car (found at the end of the last move) decides the top speed
    t2 = car_t[X];
    maxs = 100;
    if (t2 == T_GRASS) maxs = 50;
    else if (t2 == T_DIRT) maxs = 66;
    if (car_boost[X]) {
        car_boost[X]--;
        maxs = 126;
        if (!car_air[X]) s = 126;
    }
    if (!car_air[X]) {
        if (t2 == T_BOOST) {
            car_boost[X] = 20;
        }
        if (in & (IN_UP | IN_GAS2)) {
            if (s < maxs) {
                s += 2;
                if (s < 50) s += 2;
            }
        } else if (in & IN_DOWN) {
            if (s > -32) s -= 6;
        } else {
            if (s > 0) s--;
            else if (s < 0) s++;
        }
        if (s > maxs) s -= 6;
    }
    car_speed[X] = s;
    // ---- displacement
    d = car_dir[X];
    if (s < 0) {
        s = -s;
        d ^= 32;
    }
    lvl = s >> 2;
    p = vxl_row[Y = d];
    dxl = p[Y = lvl];
    p = vxh_row[Y = d];
    dxh = p[Y = lvl];
    p = vyl_row[Y = d];
    dyl = p[Y = lvl];
    p = vyh_row[Y = d];
    dyh = p[Y = lvl];
    nx = car_x[X];
    i = car_xf[X];
    nxf = i + dxl;
    if (nxf < i) nx++;
    nx += dxh;
    ny = car_y[X];
    i = car_yf[X];
    nyf = i + dyl;
    if (nyf < i) ny++;
    ny += dyh;
    // ---- collisions with the scenery: probe the new centre and a point ahead
    qx = nx;
    qy = ny;
    calt = car_gnd[X];                  // on the ground: compare with the true ground height
    if (car_air[X]) calt = car_alt[X] >> 2;
    terrain_at();
    i = blocking();
    if (!i) {
        qx = nx + probe_dx[Y = d];
        qy = ny + probe_dy[Y];
        terrain_at();
        i = blocking();
    }
    X = cid;
    if (i) {
        s = car_speed[X];
        if (s >= 64 || s <= -64) {
            sfx_schedule(sfx_crash);
            hurt_car(1);
            X = cid;
        }
        car_speed[X] = -(car_speed[X] >> 1);
        if (car_speed[X] == 0) car_speed[X] = -2;
        return;
    }
    car_x[X] = nx;
    car_xf[X] = nxf;
    car_y[X] = ny;
    car_yf[X] = nyf;
    // ---- terrain rules at the new position
    qx = nx;
    qy = ny;
    terrain_at();
    eff_ground();
    X = cid;
    t2 = ttype;
    car_t[X] = t2;
    car_hidden[X] = hid;
    lvl = car_gnd[X];
    car_gnd[X] = gnd;
    i = gnd << 2;
    if (car_air[X]) {
        // flying (jump or falling off an edge)
        car_vz[X] -= 2;
        d = car_alt[X] + car_vz[X];
        if (car_vz[X] < 0 && d > car_alt[X]) d = 0;   // below zero
        if (d > i) {
            car_alt[X] = d;
            return;
        }
        // landing
        car_alt[X] = i;
        car_air[X] = 0;
        car_vz[X] = 0;
        sfx_schedule(sfx_land);
        X = cid;
        if (t2 == T_WATER || t2 == T_PIT) {
            car_state[X] = ST_SINK;
            car_timer[X] = 30;
            qx = car_x[X] - 6;
            qy = car_y[X] - 8;
            calt = car_alt[X] >> 2;
            qy -= calt;
            add_fx();
            sfx_schedule(sfx_splash);
        }
        return;
    }
    if (gnd + 4 < lvl) {
        // drove off an edge: fall down
        car_air[X] = 1;
        car_vz[X] = 0;
        return;
    }
    // follow the ramps (smoothly: the collision map has 4 pixel steps)
    d = car_alt[X];
    if (d < i) {
        d += 8;
        if (d > i) d = i;
    } else if (d > i) {
        d -= 8;
        if (d < i) d = i;
    }
    car_alt[X] = d;
    if (t2 == T_WATER || t2 == T_PIT) {
        car_state[X] = ST_SINK;
        car_timer[X] = 30;
        car_speed[X] = 0;
        qx = car_x[X] - 6;
        qy = car_y[X] - 8;
        calt = car_alt[X] >> 2;
        qy -= calt;
        add_fx();
        sfx_schedule(sfx_splash);
        return;
    }
    if (t2 == T_KICKER) {
        s = car_speed[X];
        if (s >= 8) {
            // the kicker always clears its hazard gap
            if (s < 90) {
                s = 90;
                car_speed[X] = 90;
            }
            car_vz[X] = s >> 3;
            car_air[X] = 1;
            sfx_schedule(sfx_jump);
        }
    }
}

// Waypoints, laps and ranking -------------------------------------------------------------------
void progress()
{
    char wp, a, b;
    short dxs, dys;
    signed char dx, dy;
    X = cid;
    if (car_state[X] == ST_DEAD || car_state[X] == ST_SINK) return;
    wp = car_wp[X];
    Y = wp;
    dxs = wpx_ptr[Y];
    dxs <<= 1;
    dxs -= car_x[X];
    dys = wpy_ptr[Y];
    dys <<= 1;
    dys -= car_y[X];
    a = dxs >> 8;
    b = dys >> 8;
    if ((a == 0 || a == 0xff) && (b == 0 || b == 0xff)) {
        dx = dxs;
        dy = dys;
        if (dx > -26 && dx < 26 && dy > -30 && dy < 30) {
            wp++;
            if (wp == nb_wp) wp = 0;
            car_wp[X] = wp;
            car_tries[X] = 0;
            if (wp == 1) {
                // crossed the finish line
                car_lap[X]++;
                if (car_lap[X] > race_laps && !car_done[X]) {
                    car_done[X] = ++finish_count;
                    car_rank[X] = finish_count;
                    car_finish_time[X] = race_sec;
                    car_finish_min[X] = race_min;
                } else if (!car_ai[X]) sfx_schedule(sfx_lap);
            }
        }
    }
}

void compute_ranks()
{
    char i, j, r, li, wi;
    for (i = 0; i != NCARS; i++) {
        X = i;
        if (car_done[X]) continue;
        li = car_lap[X];
        wi = car_wp[X];
        if (wi == 0) wi = 200;      // heading to the finish line: last part of the lap
        r = finish_count + 1;
        for (j = 0; j != NCARS; j++) {
            if (j == i) continue;
            Y = j;
            if (car_done[Y]) continue;
            if (car_lap[Y] > li) r++;
            else if (car_lap[Y] == li) {
                X = car_wp[Y];
                if (X == 0) X = 200;
                if (X > wi) r++;
                else if (X == wi && j < i) r++;
            }
        }
        X = i;
        car_rank[X] = r;
    }
}

// Items and missiles ------------------------------------------------------------------------
void update_items()
{
    char i, c, t;
    signed char dx, dy;
    short s;
    for (i = frame & 1; i < NITEMS; i += 2) {
        X = i;
        t = item_type[X];
        if (t == I_NONE) continue;
        if (item_hide[X]) {
            item_hide[X]--;
            continue;
        }
        if (t != I_CRATE) {
            if (!(frame & 1)) {
                item_timer[X]--;
                if (!item_timer[X]) {
                    item_type[X] = I_NONE;
                    continue;
                }
            }
        }
        for (c = 0; c != NCARS; c++) {
            Y = c;
            if (car_air[Y] || car_state[Y] != ST_RUN) continue;
            dx = car_gnd[Y] - item_h[X];
            if (dx < -3 || dx > 3) continue;
            s = car_x[Y] - item_x[X];
            if (s >> 8) continue;
            dx = s;
            if (dx < 0 || dx >= 9) continue;
            s = car_y[Y] - item_y[X];
            if (s >> 8) continue;
            dy = s;
            if (dy < 3 || dy >= 14) continue;
            // hit!
            cid = c;
            if (t == I_OIL) {
                car_state[Y] = ST_SPIN;
                car_timer[Y] = 12;
                X = i;
                item_type[X] = I_NONE;     // the slick is smeared away
                sfx_schedule(sfx_crash);
            } else if (t == I_MINE) {
                X = i;
                item_type[X] = I_NONE;
                qx = item_x[X] - 2;
                qy = item_y[X];
                add_fx();
                sfx_schedule(sfx_boom);
                Y = c;
                car_vz[Y] = 6;
                car_air[Y] = 1;
                car_speed[Y] = car_speed[Y] >> 1;
                hurt_car(3);
            } else {
                // weapon crate
                X = i;
                item_hide[X] = 150;
                t = rand() & 7;
                Y = c;
                if (t < 2) {
                    car_weapon[Y] = W_OIL;
                    car_ammo[Y] = 3;
                } else if (t < 4) {
                    car_weapon[Y] = W_MINE;
                    car_ammo[Y] = 3;
                } else if (t < 6) {
                    car_weapon[Y] = W_MISSILE;
                    car_ammo[Y] = 2;
                } else if (t == 6) {
                    car_weapon[Y] = W_TURBO;
                    car_ammo[Y] = 2;
                } else {
                    car_damage[Y] = 0;      // repair kit
                }
                sfx_schedule(sfx_pickup);
            }
            break;
        }
    }
}

void update_missiles()
{
    char i, c, d, dxl, dyl, k, t;
    signed char dxh, dyh, dx, dy;
    char *p;
    short s;
    for (i = 0; i != NMISSILES; i++) {
        X = i;
        if (!mis_life[X]) continue;
        mis_life[X]--;
        d = mis_dir[X];
        p = vxl_row[Y = d];
        dxl = p[Y = 31];
        p = vxh_row[Y = d];
        dxh = p[Y = 31];
        p = vyl_row[Y = d];
        dyl = p[Y = 31];
        p = vyh_row[Y = d];
        dyh = p[Y = 31];
        for (k = 0; k != 2; k++) {
            X = i;
            t = mis_xf[X];
            mis_xf[X] = t + dxl;
            if (mis_xf[X] < t) mis_x[X]++;
            mis_x[X] += dxh;
            t = mis_yf[X];
            mis_yf[X] = t + dyl;
            if (mis_yf[X] < t) mis_y[X]++;
            mis_y[X] += dyh;
        }
        qx = mis_x[X];
        qy = mis_y[X];
        calt = mis_alt[X];
        terrain_at();
        eff_ground();
        X = i;
        if (gnd > calt + 5 || (ttype == T_SOLID && gnd + 4 > calt)) {
            mis_life[X] = 0;
            qx = mis_x[X] - 6;
            qy = mis_y[X] - 8;
            add_fx();
            sfx_schedule(sfx_crash);
            continue;
        }
        for (c = 0; c != NCARS; c++) {
            X = i;
            if (c == mis_owner[X]) continue;
            Y = c;
            if (car_state[Y] != ST_RUN) continue;
            dx = (car_alt[Y] >> 2) - mis_alt[X];
            if (dx < -7 || dx > 7) continue;
            s = car_x[Y] - mis_x[X];
            if (s >> 8 && s >> 8 != 0xff) continue;
            dx = s;
            if (dx < -5 || dx > 5) continue;
            s = car_y[Y] - mis_y[X];
            if (s >> 8 && s >> 8 != 0xff) continue;
            dy = s;
            if (dy < -7 || dy > 7) continue;
            mis_life[X] = 0;
            qx = mis_x[X] - 6;
            qy = mis_y[X] - 8;
            add_fx();
            sfx_schedule(sfx_boom);
            cid = c;
            Y = c;
            car_state[Y] = ST_SPIN;
            car_timer[Y] = 10;
            car_speed[Y] = car_speed[Y] >> 1;
            hurt_car(2);
            break;
        }
    }
}

// Car versus car bumps
void car_bumps()
{
    char i, j;
    signed char dx, dy, si, sj;
    short s;
    for (i = 0; i != NCARS - 1; i++) {
        X = i;
        if (car_state[X] == ST_DEAD || car_state[X] == ST_SINK || car_air[X]) continue;
        for (j = i + 1; j != NCARS; j++) {
            Y = j;
            if (car_state[Y] == ST_DEAD || car_state[Y] == ST_SINK || car_air[Y]) continue;
            dx = car_gnd[Y] - car_gnd[X];
            if (dx < -5 || dx > 5) continue;
            s = car_x[Y] - car_x[X];
            if (s >> 8 && s >> 8 != 0xff) continue;
            dx = s;
            if (dx <= -6 || dx >= 6) continue;
            s = car_y[Y] - car_y[X];
            if (s >> 8 && s >> 8 != 0xff) continue;
            dy = s;
            if (dy <= -8 || dy >= 8) continue;
            // push apart along the main axis
            if (dx < 0) {
                car_x[X]++;
                car_x[Y]--;
            } else {
                car_x[X]--;
                car_x[Y]++;
            }
            if (dy < 0) {
                car_y[X] += 2;
                car_y[Y] -= 2;
            } else {
                car_y[X] -= 2;
                car_y[Y] += 2;
            }
            si = car_speed[X];
            sj = car_speed[Y];
            car_speed[X] = (sj >> 1) + (si >> 2);
            car_speed[Y] = (si >> 1) + (sj >> 2);
            if (!(frame & 3)) sfx_schedule(sfx_crash);
        }
    }
}

void update_fx()
{
    for (X = 0; X != NFX; X++) {
        if (fx_timer[X]) fx_timer[X]--;
    }
}
