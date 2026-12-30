/* X1T-F / X1T-O. Generated profile fields are aligned flash literals.
 * All entry points below run in the application's existing Thumb context. */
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
.macro field name
.balign 4
.global cfg_\name
cfg_\name: .word 0
.endm

/* Native Fn prefix and original page numbers for all existing settings.
 * Use the four remaining digit positions for two-letter names and values. */
entry render
    push {r3,lr}
    ldr r3,cfg_draw
    blx r3
    /* The native Fn path skips the battery segment in the main view. */
    ldr r0,cfg_low
    ldrb r0,[r0]
    ldr r1,cfg_blink
    ldrb r1,[r1]
    ands r0,r1
    beq 1f
    movs r1,#26
    ldr r3,cfg_set
    blx r3
1:
    bl selection
    bhs page
    pop {r3,pc}
page:
    cmp r0,#0
    bne 2f
    movs r1,#3
    bl pages
    b done
2:
    mov r4,r0
    ldrb r0,[r4,#1]
    movs r1,#14
    bl glyph
    ldrb r0,[r4,#2]
    movs r1,#16
    bl glyph
    ldr r0,cfg_index
    subs r0,#1
    ldrb r0,[r0]
    cmp r0,#1
    bne 1f
    ldr r0,cfg_blink
    ldrb r0,[r0]
    cmp r0,#0
    beq done
1:  ldr r0,cfg_early_state
    ldrb r1,[r4]
    ldrb r0,[r0]
    tst r0,r1
    beq 3f
    adds r4,#2
3:  ldrb r0,[r4,#3]
    ldrb r5,[r4,#4]
4:  movs r1,#8
    bl glyph
    mov r0,r5
    movs r1,#10
    bl glyph
done:
    add sp,#8
    pop {r3-r7,pc}

/* Same bit order and LCD addresses as the local 7-segment character ROM. */
entry glyph
    push {r3-r7,lr}
    mov r4,r0
    mov r5,r1
    adr r6,segments
    ldr r7,cfg_set
1:  lsrs r4,#1
    bcc 2f
    ldrb r0,[r6]
    movs r1,#1
    ands r1,r0
    adds r1,r5
    lsrs r0,#1
    blx r7
2:  adds r6,#1
    cmp r4,#0
    bne 1b
    pop {r3-r7,pc}
.balign 4
segments:
    .byte 6,7,3,0,0,4,5,2

/* Return C clear for an existing row, C set for an extension. */
selection:
    ldr r0,cfg_index
    ldrb r0,[r0]
    ldr r1,cfg_first
    subs r0,r1
    bhs 1f
    bx lr
1:  ldr r1,cfg_count
    cmp r0,r1
    blo 2f
    movs r0,#0
    bx lr
2:  adr r1,cfg_rows
    lsls r0,#3
    adds r0,r1
    cmp r0,#0
    bx lr

entry dec
    push {r0-r3,lr}
    movs r0,#1
    bl check_page
    bl toggle
    pop {r0-r3}
    ldrb r3,[r5,#22]
    ldrb r4,[r0,r3]
    pop {pc}
entry inc
    push {r0-r3,lr}
    movs r0,#0
    bl check_page
    bl toggle
    pop {r0-r3}
    ldrb r4,[r1,r3]
    adds r7,#94
    pop {pc}
check_page:
    ldr r2,cfg_index
    ldrb r2,[r2]
    ldr r3,cfg_group_idx
    cmp r2,r3
    bne 1f
    b page_edit
1:  bx lr
toggle:
    push {r0,lr}
    bl selection
    bhs 1f
    ldr r0,cfg_index
    ldrb r0,[r0]
    ldr r1,cfg_first
    subs r1,#1
    cmp r0,r1
    bne 5f
    ldr r0,[sp]
    adds r0,#1
    bl mode_event
    b 3f
5:  cmp r0,#5
    bne 3f
    bl invalidate
3:  pop {r3,pc}
1:  cmp r0,#0
    bne 4f
    ldr r1,[sp]
    adds r1,#1
    sub sp,#4
    bl pages
    add sp,#4
    b 2f
4:
    ldrb r0,[r0]
    ldr r1,cfg_early_state
    ldrb r2,[r1]
    eors r2,r0
    strb r2,[r1]
    cmp r0,#1
    beq 2f
    bl clamp_rows
2:  add sp,#28
    pop {r3-r7,pc}
clamp_rows:
    push {r4-r7,lr}
    /* Index zero below is the displaced A/F record, never native Multi.
     * The three-row page stores D/E modes separately from their powers. */
    bl limits
    ldr r6,cfg_spare
    ldr r7,cfg_early_width
    ldrb r7,[r7]
    movs r2,#5
4:  ldr r0,cfg_early_modes
    cmp r2,#0
    beq displaced
    ldrb r1,[r0,r2]
    adds r0,#12
    cmp r7,#3
    bne check_mode
    cmp r2,#4
    blo check_mode
    ldrb r1,[r6,r2]
    b check_mode
displaced:
    ldrb r1,[r6]
    adds r0,r6,#2
check_mode:
    cmp r1,#1
    bne 5f
    ldrb r1,[r0,r2]
    cmp r1,#254
    bne 6f
    lsls r5,r4,#29
    bmi 5f
    movs r1,#0
    b 8f
6:  cmp r1,#60
    bhi 5f
    cmp r1,r3
    bls 5f
    mov r1,r3
8:  strb r1,[r0,r2]
    adds r0,#1
    cmp r2,#0
    beq 9f
    adds r0,#5
9:  strb r1,[r0,r2]
5:  subs r2,#1
    bhs 4b
    bl invalidate
    pop {r4-r7,pc}
/* The change-only sender keeps five external group bytes immediately
 * below its radio buffer. Invalidate only these entries. */
invalidate:
    ldr r0,cfg_pages+40  /* Board.cache */
    movs r1,#253
    strb r1,[r0]
    strb r1,[r0,#1]
    strb r1,[r0,#2]
    strb r1,[r0,#3]
    strb r1,[r0,#4]
    bx lr
field early_state
field early_modes
field early_width
field draw
field set
field index
field blink
field low
field first
field count
.global cfg_rows
cfg_rows: .space 24

entry poll
    push {r4,lr}
    ldr r4,cfg_tick
    blx r4
    mov r4,r0
    movs r1,#4
    bl pages
    mov r0,r4
    pop {r4,pc}
pages:
    push {r3,lr}
    adr r0,cfg_pages
    bl trigger_event
    pop {r3,pc}
entry meter_commit
    movs r1,#9
    b pages
entry mode_event
    ldr r2,cfg_link
    bx r2
field link
field tick
.global cfg_pages
cfg_pages: .space 128
field scale

/* Only the high bits in the on-disk copy of C.Fn-01 carry settings.
 * The live single-contact byte is still exactly 0/1. */
entry save
    push {r3,lr}
    ldr r3,cfg_group_idx
    cmp r4,r3
    bne 3f
    bl bank_save
3:  pop {r3}
    ldrb r1,[r5,r4]
    cmp r4,#1
    bne 2f
    push {r2,r3}
    ldr r3,cfg_state
    ldrb r3,[r3]
    cmp r3,#0
    beq 1f
    lsls r3,#1
    orrs r1,r3
    adds r1,#128
    lsrs r2,r1,#4
    eors r2,r1
    lsrs r3,r2,#2
    eors r2,r3
    lsrs r3,r2,#1
    eors r2,r3
    lsls r2,#31
    beq 1f
    adds r1,#64
1:  pop {r2,r3}
2:  cmp r0,r1
    pop {pc}

entry load
    push {r1-r4,lr}
    ldr r2,cfg_group_idx
    cmp r3,r2
    bne 3f
    bl bank_load
3:  cmp r3,#1
    bne 1f
    push {r0}
    movs r1,#6
    bl pages
    pop {r0}
    ldr r2,cfg_state
    movs r1,#0
    str r1,[r2]
    movs r1,#0x90
    ands r1,r0
    cmp r1,#128
    bne 1f
    lsrs r1,r0,#4
    eors r1,r0
    lsrs r3,r1,#2
    eors r1,r3
    lsrs r3,r1,#1
    eors r1,r3
    lsls r1,#31
    bne 1f
    lsls r1,r0,#26
    lsrs r1,#27
    strb r1,[r2]
    movs r1,#1
    ands r0,r1
    strb r0,[r6,#1]
1:  pop {r1-r3}
    ldr r4,cfg_max
    blx r4
    pop {r4,pc}
entry reset
    push {r0-r3,lr}
    ldr r1,cfg_group_idx
    adds r1,#42
    cmp r0,r1
    bne 1f
    bl bank_blank
    bl bank_save
    sub sp,#4
    movs r1,#7
    bl pages
    add sp,#4
1:  ldr r0,cfg_state
    movs r1,#0
    str r1,[r0]
    pop {r0-r3}
    pop {r3}
    mov lr,r3
    ldr r3,cfg_reset
    bx r3

/* The native three-row page mutes D/E. Preserve their modes separately.
 * RAM+8..11 stores the row outside the current five (F or A). */
page_edit:
    push {r4-r7,lr}
    ldr r4,cfg_group
    ldrb r4,[r4]
    ldr r5,cfg_external
    ldr r6,cfg_spare
    cmp r0,#0
    bne decrease
    cmp r4,#0
    bne to_f
    ldrb r1,[r6,#4]
    strb r1,[r5,#3]
    ldrb r1,[r6,#5]
    strb r1,[r5,#4]
    b refreshed
decrease:
    cmp r4,#0
    beq edited
    cmp r4,#2
    beq to_a
    ldrb r1,[r5,#3]
    strb r1,[r6,#4]
    ldrb r1,[r5,#4]
    strb r1,[r6,#5]
    b refreshed
to_f:
    cmp r4,#1
    bne edited
    movs r7,#4
1:  ldrb r0,[r5]
    movs r2,#0
2:  adds r3,r2,#1
    ldrb r1,[r5,r3]
    strb r1,[r5,r2]
    adds r2,#1
    cmp r2,#4
    blo 2b
    ldrb r1,[r6]
    strb r1,[r5,#4]
    strb r0,[r6]
    adds r5,#6
    adds r6,#1
    subs r7,#1
    bne 1b
    b refreshed
to_a:
    movs r7,#4
1:  ldrb r0,[r5,#4]
    movs r2,#4
2:  subs r2,#1
    ldrb r1,[r5,r2]
    adds r3,r2,#1
    strb r1,[r5,r3]
    cmp r2,#0
    bne 2b
    ldrb r1,[r6]
    strb r1,[r5]
    strb r0,[r6]
    adds r5,#6
    adds r6,#1
    subs r7,#1
    bne 1b
refreshed:
    /* Address window changed. A previously disabled group at a new
     * address also needs a fresh B1/BC pair even if its mode matches. */
    ldr r0,cfg_cache
    movs r1,#253
    strb r1,[r0]
    strb r1,[r0,#1]
    strb r1,[r0,#2]
    strb r1,[r0,#3]
    strb r1,[r0,#4]
    bl clamp_rows
edited:
    pop {r4-r7,pc}

/* The native settings end at 55 (F) or 53 (O). Store a page tag and
 * checksum alongside the displaced row and the two hidden modes. */
bank_save:
    push {r0-r7,lr}
    ldr r4,cfg_group
    ldrb r4,[r4]
    adds r4,#0xa0
    ldr r5,cfg_spare
    strb r4,[r5,#6]
    movs r4,#0
    movs r6,#0x5a
1:  ldrb r1,[r5,r4]
    eors r6,r1
    adds r4,#1
    cmp r4,#7
    blo 1b
    strb r6,[r5,#7]
    movs r4,#0
2:  mov r0,r4
    adds r0,#56
    ldr r7,cfg_read
    blx r7
    ldrb r1,[r5,r4]
    cmp r0,r1
    beq 3f
    mov r0,r4
    adds r0,#56
    ldr r7,cfg_reset
    blx r7
3:  adds r4,#1
    cmp r4,#8
    blo 2b
    pop {r0-r7,pc}
bank_load:
    push {r0-r7,lr}
    ldr r5,cfg_spare
    movs r4,#0
    movs r6,#0x5a
1:  mov r0,r4
    adds r0,#56
    ldr r7,cfg_read
    blx r7
    strb r0,[r5,r4]
    eors r6,r0
    adds r4,#1
    cmp r4,#8
    blo 1b
    cmp r6,#0
    bne 2f
    ldr r0,cfg_group
    ldrb r0,[r0]
    adds r0,#0xa0
    ldrb r1,[r5,#6]
    cmp r0,r1
    beq 3f
2:  bl bank_blank
3:  pop {r0-r7,pc}
bank_blank:
    ldr r0,cfg_spare
    movs r1,#6
    str r1,[r0]
    strb r1,[r0,#4]
    strb r1,[r0,#5]
    bx lr
field external
field spare
field cache
field group
field read
field group_idx

field max
field reset

/* Query the live settings again for each operation. r3 = UI limit
 * (six ticks per stop), r4 = enabled features after build masking. */
limits:
    ldr r4,cfg_state
    ldrb r4,[r4]
    ldr r3,cfg_features
    ands r4,r3
    lsls r3,r4,#30
    bmi 2f
    ldr r3,cfg_settings
    ldrb r3,[r3,#5]
    cmp r3,#1
    beq 1f
    movs r3,#42
    bx lr
1:  movs r3,#48
    bx lr
2:  movs r3,#60
    bx lr

/* R0 = request, R1 = direction, R2 = Multi mode. Preserve normal 1/1. */
entry step
    push {r3-r5,lr}
    bl limits
    cmp r0,#254
    beq 3f
    cmp r0,#60
    bhi invalid
    cmp r0,r3
    bhi clamp
    bne 1f
    cmp r1,#0
    beq clamp
1:  cmp r0,#0
    bne delegated
    cmp r1,#0
    beq delegated
    lsls r4,#29
    bmi delegated
    b full
3:  lsls r4,#29
    bmi delegated
full:
    movs r0,#0
    b same
invalid:
    movs r0,#255
    b same
clamp:
    mov r0,r3
same:
    mov r1,r0
    pop {r3-r5,pc}
delegated:
    ldr r3,cfg_step
    blx r3
    pop {r3-r5,pc}

/* Retain native ALL preflight. An edge on any enabled manual group
 * stops the edit before the first group is written. */
entry all_down
    push {r3,r4,lr}
    ldrb r2,[r2,r1]
    bl limits
    cmp r2,r3
    blo 1f
    cmp r2,#254
    beq 1f
    cmp r2,r2
    pop {r3,r4,pc}
1:  cmp r2,#255
    pop {r3,r4,pc}
entry all_limit
    push {r3,r4,lr}
    bl limits
    mov r1,r3
    pop {r3,r4,pc}
entry all_up_first
    push {r2-r4,lr}
    ldrb r1,[r1,r0]
    mov r2,r1
    b ceiling
entry all_up_other
    push {r2-r4,lr}
    ldrb r2,[r3,r0]
    str r2,[sp]
ceiling:
    bl limits
    cmp r2,#254
    beq 1f
    lsls r4,#29
    bmi 1f
    cmp r2,#0
1:  pop {r2-r4,pc}

/* A9 group translation has already run. B9 remains the fallback.
 * In single-contact mode never reuse an earlier digital measurement. */
entry wire
    push {r0-r5,lr}
    bl limits
    ldr r5,cfg_buffer
    ldrb r1,[r5,#2]
    ldrb r2,[r5,#3]
    cmp r1,#0xb4
    bne check_manual
    ldr r0,cfg_state
    movs r1,#0
    cmp r2,#2
    beq 1f
    movs r1,#1
1:  strb r1,[r0,#3]
    b emit
check_manual:
    cmp r1,#0xbc
    beq manual
    cmp r1,#0xbd
    beq manual
    ldr r0,cfg_settings
    ldrb r0,[r0,#1]
    cmp r1,#0xb9
    bne 1f
    cmp r0,#1
    beq off
    b emit
1:  subs r1,#0xe0
    cmp r1,#6
    bhi emit
    cmp r0,#1
    beq skip
    lsls r4,#31
    bmi emit
skip:
    pop {r0-r5,pc}
manual:
    cmp r2,#254
    bne 1f
    cmp r1,#0xbc
    bne off
    lsls r4,#29
    bmi emit
    movs r2,#0
    b store
1:  cmp r2,#130
    bhi off
    /* floor(ticks*107/64) is exactly 70/80/100 for limits 42/48/60. */
    movs r0,#107
    muls r0,r3
    lsrs r0,#6
    cmp r2,r0
    bls emit
    cmp r1,#0xbc
    bne off
    mov r2,r0
    b store
off:
    movs r2,#255
store:
    strb r2,[r5,#3]
emit:
    sub sp,#4
    movs r1,#8
    bl pages
    add sp,#4
    ldr r0,cfg_radio
    mov r12,r0
    ldr r0,[sp,#24]
    mov lr,r0
    pop {r0-r5}
    add sp,#4
    bx r12
/* EXTI6 only. PC7 belongs to the sync jack. The native input sampler,
 * OEM timing parameter and final radio wrapper remain in the caller. */
entry shoe
    push {r4-r7,lr}
    mov r7,r0
    ldr r0,cfg_shot
    ldrb r0,[r0]
    ldr r5,cfg_settings
    ldrb r1,[r5,#1]
    cmp r1,#1
    beq contact
    cmp r7,#1
    beq digital
    movs r7,#0
    b selected
digital:
    lsls r0,#28
    lsrs r0,#28
    cmp r0,#8
    beq selected
    cmp r0,#10
    bne reject
    ldr r0,cfg_state
    ldrb r1,[r0,#3]
    cmp r1,#1
    beq reject
    ldr r1,cfg_pc
    ldr r1,[r1]
    lsls r1,#25
    bmi selected
    strb r7,[r0,#3]
    b selected
contact:
    ldr r1,cfg_pc
    ldr r1,[r1]
    lsls r1,#25
    bmi reject
    lsls r1,r0,#27
    bmi reject
    subs r0,#8  /* low nibble 8 is metering, 10 is main */
    lsls r0,#28
    beq reject
    ldr r1,cfg_shoot
    ldrb r0,[r1,#1]
    ldrb r1,[r1]
    orrs r1,r0
    ldrb r0,[r5,#4]
    orrs r1,r0
    bne reject
    bl limits
    ldr r5,cfg_width
    ldrb r5,[r5]
    cmp r5,#3
    beq 1f
    cmp r5,#5
    bne reject
1:  ldr r6,cfg_modes
    movs r7,#2
2:  ldrb r0,[r6,r5]
    cmp r0,#6
    beq 3f
    cmp r0,#1
    bne reject
    adds r6,#12
    ldrb r0,[r6,r5]
    subs r6,#12
    cmp r0,r3
    bls 4f
    cmp r0,#254
    bne reject
    lsls r0,r4,#29
    bpl reject
4:  movs r7,#0
3:  subs r5,#1
    bne 2b
    cmp r7,#0
    bne reject
    ldr r0,cfg_state
    ldr r1,cfg_clock
    ldr r1,[r1]
    ldrb r2,[r0,#2]
    cmp r2,#1
    bne 5f
    ldr r2,[r0,#4]
    subs r2,r1,r2
    cmp r2,#4
    blo reject
5:  str r1,[r0,#4]
    movs r1,#1
    strb r1,[r0,#2]
selected:
    mov r0,r7
    pop {r4-r7,pc}
reject:
    movs r0,#2
    pop {r4-r7,pc}
field shot
field modes
field shoot
field width
cfg_pc: .word 0x50000810
cfg_clock: .word 0x20000000
field state
field features
field settings
field step
field buffer
field radio
