/* Cortex-M0. The builder fills only the named profile words, instructions
 * and row records. Everything else uses PC-relative addressing. */
.syntax unified
.cpu cortex-m0
.thumb
.text
.balign 4
.macro entry name
.global \name
.thumb_func
\name:
.endm
.macro wordslot name
.balign 4
.global cfg_\name
cfg_\name: .word 0
.endm
.macro halfslot name
.global op_\name
op_\name: .short 0
.endm

/* Decode the original two-byte columns as they are drawn. Header high
 * nibble is width. Dictionary escape FF is followed by a literal pair. */
entry render
    push {r4-r7,lr}
    movs r4,#144
    muls r0,r4
    adds r0,r1
    ldr r4,cfg_screen
    adds r4,r0
    movs r0,#144
    subs r5,r4,r0
    ldr r7,cfg_font
    lsls r2,#1
    ldrh r2,[r7,r2]
    lsrs r6,r2,#12
    lsls r2,#20
    lsrs r2,#20
    adds r2,r7
    ldr r7,cfg_dict
    cmp r6,#0
    beq 4f
1:  ldrb r0,[r2]
    adds r2,#1
    cmp r0,#255
    beq 2f
    lsls r0,#1
    adds r0,r7
    b 3f
2:  mov r0,r2
    adds r2,#2
3:  ldrb r1,[r0,#1]
    ldrb r0,[r0]
    lsls r0,#8
    orrs r0,r1
    /* Left shift, fixed right shift or three pages. Existing pixels are
       ORed in place only after the column has been aligned. */
    cmp r3,#16
    blo 5f
    subs r3,#16
    lsls r0,r3
    adds r3,#16
    subs r5,#144
    ldrb r1,[r5]
    orrs r1,r0
    strb r1,[r5]
    adds r5,#144
    lsrs r0,#8
    b 7f
5:  cmp r3,#8
    blo 6f
    lsrs r0,#1
    b 7f
6:  lsls r0,r3
7:  ldrb r1,[r5]
    orrs r1,r0
    strb r1,[r5]
    lsrs r0,#8
    ldrb r1,[r4]
    orrs r1,r0
    strb r1,[r4]
    adds r4,#1
    adds r5,#1
    subs r6,#1
    bne 1b
4:  pop {r4-r7,pc}
wordslot screen
wordslot font
wordslot dict

/* Additional page. The stock timer still owns the active scene and the
 * original routine handles all items before the first new selector. */
entry menu
    ldr r0,cfg_index
    ldrb r1,[r0]
    ldr r2,cfg_first
    cmp r1,r2
    bhs 1f
    ldr r0,cfg_menu
    bx r0
1:  push {r3-r7,lr}
    subs r6,r1,r2
    ldr r5,cfg_count
    cmp r6,r5
    blo 2f
    movs r6,#0
    strb r2,[r0]
2:  movs r5,#17
    movs r1,#8
    adr r2,title
    bl text
    movs r1,#88
    adr r2,version
    bl text
    adr r4,cfg_rows
    movs r5,#13
    ldr r7,cfg_flags
    ldrb r7,[r7]
    ldr r0,cfg_mask
    ands r7,r0
3:  movs r1,#8
    adds r2,r4,#1
    bl text
    ldrb r1,[r4]
    tst r7,r1
    beq 4f
    cmp r1,#2
    bne 6f
    adr r2,extended
    b 5f
6:  mov r2,r4
    adds r2,#12
    b 5f
4:  mov r2,r4
    adds r2,#8
5:  movs r1,#89
    bl text
    adds r4,#16
    subs r5,#3
    ldr r0,cfg_count
    movs r1,#3
    muls r0,r1
    adds r0,r5
    cmp r0,#13
    bhi 3b

    /* A-D, E, F and numbered addresses keep their stored request. */
    bl maximum
    mov r12,r3
    ldr r1,cfg_modes
    movs r3,#15
1:  ldrb r0,[r1,r3]
    cmp r0,#1
    bne 2f
    adds r1,#16
    ldrb r0,[r1,r3]
    subs r1,#16
    cmp r0,r12
    bls 2f
    cmp r0,#254
    beq 3f
    cmp r0,#100
    bhi 2f
    b 4f
3:  lsls r0,r7,#29
    bpl 4f
2:  subs r3,#1
    bpl 1b
    b 5f
4:  movs r5,#1
    movs r1,#8
    adr r2,paused
    bl text
5:  movs r0,#3
    muls r6,r0
    movs r0,#12
    subs r0,r6
    movs r1,#144
    muls r0,r1
    ldr r6,cfg_fb
    adds r6,r0
    adds r6,#2
    ldr r0,cfg_index
    subs r0,#1
    ldrb r0,[r0]
    cmp r0,#0
    beq 6f
    adds r6,#74
6:  movs r4,#2
7:  movs r1,#63
8:  ldrb r2,[r6,r1]
    mvns r2,r2
    strb r2,[r6,r1]
    subs r1,#1
    bpl 8b
    adds r6,#144
    subs r4,#1
    bne 7b
    pop {r3-r7,pc}

text:
    push {r4-r7,lr}
    mov r6,r1
    mov r4,r2
    ldr r7,cfg_draw
1:  ldrb r2,[r4]
    cmp r2,#255
    beq 2f
    cmp r2,#254
    beq 3f
    mov r0,r5
    mov r1,r6
    movs r3,#0
    blx r7
3:  adds r4,#1
    adds r6,#7
    b 1b
2:  pop {r4-r7,pc}

entry toggle_down
    halfslot down1
    halfslot down2
    b toggle
entry toggle_up
    halfslot up1
    halfslot up2
toggle:
    push {r0-r3}
    ldr r0,cfg_index
    ldrb r1,[r0]
    ldr r2,cfg_first
    cmp r1,r2
    bhs 1f
    pop {r0-r3}
    bx lr
1:  subs r1,r2
    ldr r2,cfg_count
    cmp r1,r2
    bhs 2f
    adr r0,cfg_rows
    lsls r1,#4
    ldrb r1,[r0,r1]
    ldr r0,cfg_flags
    ldrb r2,[r0]
    eors r2,r1
    str r2,[r0]  /* retire drafts and history when changing protocol */
    cmp r1,#1
    beq 2f
    /* The single-shot path depends on the change poller. Retire only
       manual cache entries whose allowed range can have changed. */
    ldr r2,cfg_cache
    ldr r3,cfg_modes
    movs r0,#15
3:  ldrb r1,[r3,r0]
    cmp r1,#1
    bne 4f
    adds r3,#16
    ldrb r1,[r3,r0]
    subs r3,#16
    cmp r1,#70
    bls 4f
    cmp r1,#255
    beq 4f
    movs r1,#253
    strb r1,[r2,r0]
4:  subs r0,#1
    bpl 3b
2:  add sp,#16
    pop {r3-r7,pc}
wordslot fb
wordslot draw
wordslot menu
wordslot index
wordslot first
wordslot count
wordslot flags
wordslot mask
wordslot modes
wordslot cache
.balign 4
title: .byte 12,64,15,49,255
.balign 4
version: .byte 9,64,1,64,2,255
.balign 4
paused: .byte 17,24,21,13,255
.balign 4
extended: .byte 1,68,1,0,2,4,255
.balign 4
.global cfg_rows
cfg_rows: .space 64

/* Native 0/1 and all previously issued words stay unchanged. For PIN
 * replace the tagged complement (high nibble XOR flags = 15) with code
 * 5. The two code families and an empty record differ in >= 2 bits. */
encode:
    ldr r3,cfg_user
    ldrb r3,[r3]
    cmp r3,#0
    beq 2f
    movs r2,#15
    cmp r3,#8
    blo 1f
    subs r3,#8
    movs r2,#5
1:  eors r2,r3
    lsls r2,#4
    lsls r3,#1
    orrs r3,r2
    orrs r1,r3
2:  bx lr
decode:
    ldr r3,cfg_user
    movs r1,#0
    str r1,[r3] /* also clear volatile meter masks */
    lsls r1,r0,#28
    lsrs r1,#29
    lsrs r2,r0,#4
    eors r2,r1
    cmp r2,#15
    beq 1f
    cmp r2,#5
    bne 2f
    adds r1,#8
1:  strb r1,[r3]
    movs r2,#1
    ands r0,r2
2:  bx lr

entry ee_read
    push {r2,r3,lr}
    cmp r2,#0
    bne 1f
    bl decode
1:  pop {r2,r3}
    halfslot read_store
    ldrb r1,[r5,r2]
    pop {pc}
entry ee_compare
    ldrb r1,[r1,r4]
    push {r2,r3,lr}
    cmp r4,#0
    bne 1f
    bl encode
1:  cmp r0,r1
    pop {r2,r3,pc}
entry flash_read
    push {r0-r2,lr}
    ldrb r0,[r0,#2]
    bl decode
    mov r3,r0
    pop {r0-r2}
    strb r3,[r1]
    pop {pc}
entry flash_store
    push {r0-r2,lr}
    ldrb r1,[r2]
    bl encode
    mov r3,r1
    pop {r0-r2}
    strb r3,[r1,#2]
    pop {pc}
entry factory
    halfslot factory1
    halfslot factory2
    b clear
entry reset
    halfslot clear1
    halfslot clear2
clear:
    push {r0,r1}
    ldr r0,cfg_user
    movs r1,#0
    str r1,[r0]
    pop {r0,r1}
    bx lr

/* Filter only outgoing exposure extensions and out-of-range manual
 * requests. Ordinary B9 and the original camera conversion are untouched. */
entry send
    ldr r3,cfg_user
    ldrb r4,[r3]
    ldr r3,cfg_available
    ands r4,r3
    mov r3,r1
    subs r3,#224
    cmp r3,#6
    bhi 1f
    lsls r3,r4,#31
    bmi submit
    pop {r4,pc}
1:  cmp r1,#188
    beq 2f
    cmp r1,#189
    bne submit
    b range
2:  cmp r2,#254
    bne range
    lsls r3,r4,#29
    bmi submit
    b pause
range:
    mov r12,lr
    bl maximum
    mov lr,r12
    cmp r2,r3
    bls submit
pause:
    movs r2,#255
submit:
    ldr r3,cfg_fifo
    movs r4,#169
    bx lr

/* The original stepper uses r3 for the caller's power-array pointer. */
entry step
    push {r3-r5,lr}
    bl maximum
    mov r5,r3
    cmp r1,#255
    beq 5f
    ldr r3,cfg_user
    ldrb r4,[r3]
    ldr r3,cfg_available
    ands r4,r3
    cmp r1,#254
    bne 1f
    lsls r3,r4,#29
    bmi 2f
    movs r0,#0
    b 4f
1:  cmp r1,r5
    bls 2f
    mov r0,r5
    b 4f
2:  ldr r3,cfg_adjust
    blx r3
    cmp r0,#254
    bne 3f
    lsls r3,r4,#29
    bmi 4f
    movs r0,#0
    b 4f
3:  cmp r0,r5
    bls 4f
    mov r0,r5
4:  pop {r3-r5,pc}
5:  movs r0,#255
    b 4b
/* Preserve the ratio when a group would hit either endpoint. The next
 * native BEQ consumes the flags we return, including on the C variant. */
entry lower
    halfslot lower_read
    push {r0-r3,lr}
    halfslot lower_arg
    cmp r1,#254
    beq can_move
    bl maximum
    cmp r1,r3
    bhs stop
    b can_move
entry raise
    halfslot raise_read
    push {r0-r3,lr}
    halfslot raise_arg
    bl maximum
    cmp r1,r3
    bhi stop
    cmp r1,#0
    bne can_move
    ldr r0,cfg_user
    ldrb r0,[r0]
    ldr r3,cfg_available
    ands r0,r3
    lsls r0,#29
    bpl stop
can_move:
    movs r0,#1
    pop {r0-r3,pc}
stop:
    movs r0,#0
    pop {r0-r3,pc}
entry maximum
    push {r0,r1,lr}
    ldr r0,cfg_user
    ldrb r1,[r0]
    ldr r0,cfg_available
    ands r1,r0
    movs r3,#100
    lsls r1,#30
    bmi 1f
    ldr r0,cfg_settings
    ldrb r0,[r0,#2]
    movs r3,#70
    cmp r0,#5
    bhi 1f
    lsls r0,#31
    bpl 1f
    movs r3,#80
1:  pop {r0,r1,pc}
/* PB14 feeds the hot shoe. Preserve the native fork on exit, and
 * leave cable, test and auxiliary inputs on their own handlers. */
entry shoe
    ldr r1,cfg_user
    ldrb r1,[r1]
    cmp r1,#8
    bhs 1f
    cmp r0,#1
    beq 9f
    movs r0,#0
9:  bx lr
1:  push {r4-r6,lr}
    ldr r2,cfg_gpio
    ldr r2,[r2]
    lsls r2,#17
    bmi 8f
    ldr r2,cfg_countdown
    ldrb r2,[r2]
    cmp r2,#0
    bne 8f
    ldr r2,cfg_sync
    ldrb r2,[r2]
    lsls r2,#27
    bmi 8f
    ldr r2,cfg_multi
    ldrb r2,[r2]
    lsls r2,#30
    lsrs r2,#30
    cmp r2,#2
    beq 8f
    ldr r5,cfg_settings
    ldrb r2,[r5,#7]
    cmp r2,#0
    bne 8f
    movs r6,#0
    movs r4,#15
    ldrb r2,[r5,#5]
    cmp r2,#1
    beq 2f
    movs r6,#10
    movs r4,#14
2:  bl maximum
    movs r0,#2
    subs r5,#64
3:  ldrb r2,[r5,r4]
    cmp r2,#2
    beq 6f
    cmp r2,#1
    bne 8f
    adds r5,#16
    ldrb r2,[r5,r4]
    subs r5,#16
    cmp r2,r3
    bls 5f
    cmp r2,#254
    bne 8f
    ldr r2,cfg_available
    ands r2,r1
    lsls r2,#29
    bpl 8f
5:  movs r0,#0
6:  subs r4,#1
    cmp r4,r6
    bge 3b
    pop {r4-r6,pc}
8:  movs r0,#2
    pop {r4-r6,pc}
wordslot gpio
wordslot countdown
wordslot sync
wordslot multi
wordslot settings
wordslot user
wordslot available
wordslot fifo
wordslot adjust

/* The seven retired renderer interiors are separate code sections in the
 * image. Only the named calls are relocated. Keep r0-r2 and the original
 * A9 caller intact so the existing protocol and range filter runs last.
 * State at USER: flags/phase/draft-mask/valid-mask, tick, two contexts,
 * draft E5[5], draft FEC[5], sync. Completed level/FEC pairs at +32. */
.macro link label
.global op_\label
op_\label: .word 0
.endm
entry seal
    cmp r1,#0xb4
    bne 2f
    movs r0,#0
    cmp r2,#2
    bne 1f
    ldrb r1,[r4,#1]
    cmp r1,#1
    bne 1f
    ldr r1,cfg_armed_tick
    ldr r1,[r1]
    str r1,[r4,#4]
    movs r0,#2
1:  strb r0,[r4,#1]
2:  bx lr
wordslot armed_tick
entry observe
    push {r0-r6,lr}
    ldr r4,cfg_meter
    cmp r0,#80
    bne 4f
    cmp r1,#0xb3
    bne 2f
    movs r0,#0
    strb r0,[r4,#1]
    strb r0,[r4,#2]
    cmp r2,#1
    bhi 5f
    halfslot origin  /* saved LR, with one extra radio wrapper on C */
    ldr r3,cfg_prep
    subs r1,r3
    lsrs r1,#10
    bne 5f
    strb r2,[r4,#26]
    link begin_context
    str r0,[r4,#8]
    movs r0,#1
    strb r0,[r4,#1]
    b 5f
2:  link arm_end
    b 5f
4:  link capture
5:  pop {r0-r6}
    pop {r3}
    mov lr,r3
    ldr r3,cfg_wire
    bx r3
wordslot meter
wordslot prep
wordslot wire

entry context
    ldr r1,cfg_channel
    ldrb r0,[r1]
    ldr r1,cfg_preferences
    ldrb r2,[r1,#9]
    lsls r2,#8
    orrs r0,r2
    ldrb r2,[r1,#10]
    lsls r2,#16
    orrs r0,r2
    ldrb r2,[r4]
    lsls r2,#24
    orrs r0,r2
    ldrb r2,[r1,#5]
    lsls r2,#30
    orrs r0,r2
    ldr r1,cfg_meter_key
    ldrb r2,[r1]
    lsls r2,#28
    orrs r0,r2
    ldr r1,cfg_meter_sync
    ldrb r2,[r1]
    lsls r2,#31
    orrs r0,r2
    bx lr
wordslot channel
wordslot preferences
wordslot meter_key
wordslot meter_sync

entry sample
    ldrb r3,[r4,#1]
    cmp r3,#1
    bne 2f
    subs r0,#10
    halfslot count_ttl
    bhs 2f
    ldrb r3,[r4]
    halfslot sample_linear
    bmi 1f
    cmp r1,#0xb9
    bne 2f
    b 3f
1:  cmp r1,#0xe5
    bne 2f
    adds r1,r4,r0
    strb r2,[r1,#16]
3:  ldr r1,cfg_group_fec
    ldrb r1,[r1,r0]
    adds r2,r4,r0
    strb r1,[r2,#21]
    ldrb r1,[r4,#2]
    movs r2,#1
    lsls r2,r0
    orrs r1,r2
    strb r1,[r4,#2]
2:  bx lr
wordslot group_fec

entry fired
    push {r3-r7,lr}
    link trigger
entry commit_entry
    ldr r4,cfg_ready
    ldrb r1,[r4,#1]
    movs r0,#0
    strb r0,[r4,#1]
    cmp r1,#2
    bne 2f
    ldr r1,cfg_now
    ldr r1,[r1]
    ldr r2,[r4,#4]
    subs r1,r2
    cmp r1,#250
    bhi 2f
    link main_context
    ldr r1,[r4,#8]
    cmp r0,r1
    bne 2f
    link commit
2:  pop {r3-r7,pc}
wordslot ready
wordslot now

entry publish
    ldr r1,[r4,#12]
    cmp r0,r1
    beq 1f
    movs r1,#0
    strb r1,[r4,#3]
1:  str r0,[r4,#12]
    ldrb r6,[r4,#2]
    ldrb r0,[r4,#3]
    orrs r0,r6
    strb r0,[r4,#3]
    ldr r5,cfg_native
    ldrb r0,[r4]
    halfslot publish_linear
    bpl 2f
    mov r5,r4
    adds r5,#16
2:  mov r7,r4
    adds r7,#32
    movs r3,#0
3:  lsrs r6,#1
    bcc 4f
    ldrb r1,[r5,r3]
    strb r1,[r7,r3]
    adds r0,r4,r3
    ldrb r1,[r0,#21]
    adds r0,r7,r3
    strb r1,[r0,#5]
4:  adds r3,#1
    cmp r6,#0
    bne 3b
    bx lr
wordslot native
entry fast
    push {r3-r7,lr}
    link strobe
    halfslot fast_tail

entry take
    push {r3-r7,lr}
    ldr r4,cfg_current
    ldrb r7,[r4,#3]
    movs r0,#0
    strb r0,[r4,#3]
    link take_context
    ldr r1,[r4,#12]
    cmp r0,r1
    bne 2f
    lsls r1,r0,#1
    bmi 2f
    link level_max
    movs r6,#0
    ldr r5,cfg_active
1:  lsrs r7,#1
    bcc 3f
    link accept
3:  adds r6,#1
    cmp r7,#0
    bne 1b
2:  pop {r3-r7,pc}
wordslot current
wordslot active

entry item
    push {r3,lr}
    cmp r6,#5
    bhs 3f
    ldrb r0,[r5,r6]
    cmp r0,#0
    bne 3f
    adds r1,r4,r6
    adds r1,#32
    adds r2,r5,r6
    adds r2,#48
    ldrb r0,[r1,#5]
    ldrb r2,[r2]
    cmp r0,r2
    bne 3f
    ldrb r0,[r1]
    ldrb r1,[r4]
    halfslot item_linear
    bpl 1f
    movs r1,#192
    subs r0,r1,r0
    bpl 4f
    movs r0,#0
4:  movs r1,#10
    muls r0,r1
    adds r0,#4
    lsrs r0,#3
    b 2f
1:  link native_level
2:  ldr r3,[sp]
    cmp r0,r3
    bhi 3f
    adds r1,r5,r6
    strb r0,[r1,#16]
    movs r0,#1
    strb r0,[r1]
3:  pop {r3,pc}
entry meter_end
    .word 0

/* Preserve the mount-specific standard scale and the original camera's
 * rounding table. The linear path instead consumes the emitted E5. */
.balign 4
entry calibrated
    halfslot offset
    bpl 1f
    movs r0,#0
1:  movs r1,#10
    muls r1,r0
    movs r0,#0
    halfslot divisor
2:  cmp r1,r2
    blo 3f
    subs r1,r2
    adds r0,#1
    cmp r0,#80
    blo 2b
3:  ldr r1,cfg_native_lut
    ldrb r0,[r1,r0]
    bx lr
wordslot native_lut
entry calibrated_end
    .word 0
