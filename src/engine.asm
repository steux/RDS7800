; codesize: 600
; engine.asm : time critical routines of the Highline Havoc display engine (6502, DASM syntax)
; Called from C with asm("JSR ..."). All parameters are C globals (see display.c / cars.c).

; ---------------------------------------------------------------------------------------------
; draw_sprite_asm : adds one sprite to the display lists of the current view
; in : sp_x, sp_y (world coords, 16 bits), sp_lo, sp_hi (16-line holey gfx), sp_hdr, sp_h
;      view, vbase
draw_sprite_asm SUBROUTINE
    ldx view
    sec
    lda sp_x
    sbc cam_x,x
    sta sp_xl
    lda sp_x+1
    sbc cam_x+2,x
    beq .xpos
    cmp #$ff
    bne .reject
    lda sp_xl
    cmp #244
    bcc .reject
    bcs .xok
.xpos
    lda sp_xl
    cmp #160
    bcs .reject
.xok
    sec
    lda sp_y
    sbc cam_y,x
    sta sp_yl
    lda sp_y+1
    sbc cam_y+2,x
    beq .ypos
    cmp #$ff
    bne .reject
    lda sp_yl
    cmp #241
    bcc .reject
    bcs .yok
.ypos
    lda sp_yl
    cmp #104
    bcs .reject
.yok
    lda vfine,x
    sta sp_fine
    lda vnz,x
    sta sp_nz
    clc
    lda sp_yl
    adc sp_fine
    bmi .neg
    tay
    and #7
    sta sp_d
    tya
    lsr
    lsr
    lsr
    sta sp_z
    jmp .loop
.reject
    rts
.neg
    sta sp_d
    lda #0
    sta sp_z
.loop
    lda sp_z
    cmp sp_nz
    bcs .done
    tay
    lda sp_d
    cpy #13
    bne .noadj
    clc
    adc #8
    sec
    sbc sp_fine
.noadj
    clc
    adc sp_hi
    clc
    adc #8
    sta sp_page
    tya
    clc
    adc vbase
    tax
    ldy dlend,x
    cpy #26                 ; DL_LIMIT
    bcs .skip
    lda dl_ptr,x
    sta dlp
    lda dl_ptr+56,x
    sta dlp+1
    lda sp_lo
    sta (dlp),y
    iny
    lda sp_hdr
    sta (dlp),y
    iny
    lda sp_page
    sta (dlp),y
    iny
    lda sp_xl
    sta (dlp),y
    iny
    tya
    sta dlend,x
    iny
    lda #0
    sta (dlp),y
.skip
    inc sp_z
    lda sp_d
    sec
    sbc #8
    sta sp_d
    clc
    adc sp_h
    beq .done
    bpl .loop
.done
    rts

; ---------------------------------------------------------------------------------------------
; bg_loop_asm : writes the background object of each zone of the current view
; in : bg_lo, bg_hi (map address of the first row), bg_hpos, sp_nz (number of zones), vbase
bg_loop_asm SUBROUTINE
    ldx vbase
.loop
    lda dl_ptr,x
    sta dlp
    lda dl_ptr+56,x
    sta dlp+1
    ldy #0
    lda bg_lo
    sta (dlp),y
    ldy #2
    lda bg_hi
    sta (dlp),y
    ldy #4
    lda bg_hpos
    sta (dlp),y
    ldy #6
    lda #0
    sta (dlp),y             ; end of list after the background object
    lda #5
    sta dlend,x
    clc
    lda bg_lo
    adc #64
    sta bg_lo
    bcc .nc
    inc bg_hi
.nc
    inx
    dec sp_nz
    bne .loop
    rts

; ---------------------------------------------------------------------------------------------
; terrain_asm : collision map at (qx, qy) -> ttype, theight (pixels). Outside the map = solid.
terrain_asm SUBROUTINE
    lda qx+1
    cmp #2
    bcs .solid
    lda qy+1
    cmp #2
    bcs .solid
    lda qx+1                ; col = qx >> 3 (6 bits)
    lsr
    lda qx
    ror
    lsr
    lsr
    sta mtmp
    lda qy
    and #$18
    asl
    asl
    asl
    ora mtmp
    sta mptr
    lda qy+1
    lsr
    lda qy
    ror
    lsr
    lsr
    lsr
    lsr
    clc
    adc coll_hi
    sta mptr+1
    ldy #0
    lda (mptr),y
    tax
    and #15
    sta ttype
    txa
    lsr
    lsr
    and #$3c
    sta theight
    rts
.solid
    lda #4                  ; T_SOLID
    sta ttype
    lda #30
    sta theight
    rts

; ---------------------------------------------------------------------------------------------
; dll_view_asm : writes the DLL entries of one view
; in : dllp, Y = current DLL offset (passed in dll_y), vbase, sp_fine, sp_nz, dll_k
; out: dll_y updated, next_cb[] filled for the bottom partial zone
dll_view_asm SUBROUTINE
    ldy dll_y
    ldx vbase
    lda #0
    sta sp_z
.loop
    lda sp_z
    bne .notfirst
    lda #$47
    sec
    sbc sp_fine
    ora first_dli
    jmp .write
.notfirst
    cmp #13
    bne .full
    ; bottom partial zone (only exists when fine != 0): DLI + shorter height
    stx mtmp
    ldx dll_k
    lda cb_base
    clc
    adc #8
    sec
    sbc sp_fine
    sta next_cb,x
    inc dll_k
    ldx mtmp
    lda sp_fine
    clc
    adc #$bf                ; $c0 | (fine - 1)
    jmp .write
.full
    lda #$47
.write
    sta (dllp),y
    iny
    lda dl_ptr+56,x
    sta (dllp),y
    iny
    lda dl_ptr,x
    sta (dllp),y
    iny
    inx
    inc sp_z
    lda sp_z
    cmp sp_nz
    bne .loop
    sty dll_y
    rts

; ---------------------------------------------------------------------------------------------
; draw_objs_asm : draws the whole object list (obj_*) in the current view
draw_objs_asm SUBROUTINE
    lda #0
    sta obj_i
.loop
    ldx obj_i
    cpx obj_n
    bcs .done
    lda obj_xl,x
    sta sp_x
    lda obj_xh,x
    sta sp_x+1
    lda obj_yl,x
    sta sp_y
    lda obj_yh,x
    sta sp_y+1
    lda obj_lo,x
    sta sp_lo
    lda obj_hi,x
    sta sp_hi
    lda obj_hdr,x
    sta sp_hdr
    lda obj_h,x
    sta sp_h
    jsr draw_sprite_asm
    inc obj_i
    jmp .loop
.done
    rts
