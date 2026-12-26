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
    movs r4,#168
    muls r0,r4
    adds r0,r1
    ldr r4,cfg_fb
    adds r4,r0
    movs r0,#168
    adds r5,r4,r0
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
    ldrb r1,[r5]
    orrs r0,r1
    ldrb r1,[r4]
    lsls r1,#8
    orrs r0,r1
    lsls r0,r3
    strb r0,[r5]
    lsrs r0,#8
    strb r0,[r4]
    adds r4,#1
    adds r5,#1
    subs r6,#1
    bne 1b
4:  pop {r4-r7,pc}
wordslot font
wordslot dict

/* The stock drawing prologue and title have already run. */
entry menu
    ldr r0,cfg_index
    ldrb r1,[r0]
    halfslot first0
    cmp r1,r2
    bhs 1f
    movs r4,#97
    bx lr
1:  subs r6,r1,r2
    halfslot count0
    cmp r6,r5
    blo 2f
    movs r6,#0
    strb r2,[r0]
2:  adr r4,cfg_rows
    cmp r6,#4
    blo 15f
    adds r4,#16
    subs r6,#1
15: movs r5,#2
    ldr r7,cfg_user
    ldrb r7,[r7]
    halfslot visible0
    ands r7,r0
3:  movs r1,#7
    adds r2,r4,#1
    bl text
    ldrb r1,[r4]
    tst r7,r1
    beq 4f
    adds r2,r4,#7
    adds r2,#5
    b 5f
4:  mov r2,r4
    adds r2,#8
5:  movs r1,#93
    bl text
    adds r4,#16
    adds r5,#2
    cmp r5,#8
    bhi 16f
    halfslot count1
    lsls r0,#1
    cmp r5,r0
    bls 3b
16:
9:  /* Invert focus on the row or its current value, matching edit mode. */
    lsls r6,#1
    adds r6,#2
    movs r0,#168
    muls r6,r0
    ldr r0,cfg_fb
    adds r6,r0
    adds r6,#2
    ldr r0,cfg_edit
    ldrb r0,[r0]
    cmp r0,#0
    beq 6f
    adds r6,#84
6:  movs r4,#2
7:  movs r1,#77
8:  ldrb r2,[r6,r1]
    mvns r2,r2
    strb r2,[r6,r1]
    subs r1,#1
    bpl 8b
    adds r6,#168
    subs r4,#1
    bne 7b
    add sp,#44
    pop {r4-r7,pc}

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
    movs r3,#1
    blx r7
3:  adds r4,#1
    adds r6,#8
    cmp r6,#125
    bne 1b
2:  pop {r4-r7,pc}

entry inc
    push {r0-r3,lr}
    bl toggle
    pop {r0-r3}
    halfslot inc_idx
    ldr r5,cfg_maxima
    pop {pc}
entry dec
    push {r0-r3,lr}
    bl toggle
    pop {r0-r3}
    halfslot dec_idx
    halfslot dec_value
    pop {pc}

/* Called after native menu, edit, role and busy checks. A new item never
 * reaches the original array lookup. Original items take the same path. */
toggle:
    ldr r0,cfg_index
    ldrb r1,[r0]
    halfslot first1
    cmp r1,r2
    bhs 5f
    adds r1,#1
    cmp r1,r2
    bne 1f
    ldr r0,cfg_user
    ldrb r0,[r0]
    lsls r0,#27
    bmi 2f  /* SHOOT remains ONE until CENTER is explicitly turned off */
    bx lr
5:
    subs r1,r2
    halfslot count2
    cmp r1,r2
    bhs 2f
    adr r0,cfg_rows
    lsls r1,#4
    ldrb r1,[r0,r1]
    ldr r0,cfg_user
    ldrb r2,[r0]
    eors r2,r1
.global op_accept
op_accept: .word 0
    cmp r1,#2
    blo 2f
    beq 3f
    cmp r1,#8
    bhi 2f
    ldr r0,cfg_role
    ldrb r0,[r0]
    cmp r0,#3
    bne 2f
    tst r1,r2
    bne 2f
    cmp r1,#4
    beq 5f
    /* The dot panel uses a latch next to the full-power byte. */
    ldr r0,cfg_latch
    movs r1,#0
    strb r1,[r0]
    b 8f
5:  ldr r4,cfg_modes
    ldr r5,cfg_values
    halfslot slots0
    movs r1,#4
    subs r1,r0
6:  ldrb r0,[r4,r1]
    cmp r0,#1
    bne 7f
    ldrb r0,[r5,r1]
    cmp r0,#80
    bls 7f
    cmp r0,#100
    bhi 7f
    movs r0,#80
    strb r0,[r5,r1]
7:  adds r1,#1
    cmp r1,#4
    blo 6b
8:  ldr r0,cfg_cache
    halfslot slots1
    movs r2,#253
4:  subs r1,#1
    strb r2,[r0,r1]
    bne 4b
    b 2f
3:
    /* No stale conversion in either direction after a receiver change. */
    ldr r0,cfg_telemetry
    movs r1,#0
    strh r1,[r0]
    strh r1,[r0,#4]
2:  add sp,#20
    pop {r3-r7,pc}
1:  bx lr
wordslot cache
wordslot fb
wordslot draw
wordslot index
wordslot edit
wordslot maxima
wordslot telemetry
.global cfg_rows
cfg_rows: .space 80

/* The native copy loop leaves the settings pointer in r2 and record+60
 * in r4. Keep every unextended record byte-for-byte, including C's A4/A5.
 * Tagged values: [odd parity | OD LOW RX TX | C shoot | tag | NO-OPT]. */
entry save
    halfslot delta0
    subs r4,r5
    ldrb r0,[r4]
    movs r3,#1
    ands r0,r3
    ldrb r1,[r2,#15]
    lsls r3,r1,#27
    bpl 8f
    lsls r1,#28
    lsrs r1,#27
    adds r0,r1
    ldr r7,cfg_records
    ldrb r0,[r7,r0]
    b write
8:  lsls r1,#28
    lsrs r1,#25
    cmp r1,#0
    beq old
    orrs r0,r1
    adds r0,#2
    cmp r5,#1
    bne 1f
    ldrb r1,[r2,#14]
    cmp r1,#1
    bne 1f
    adds r0,#4
1:  mov r7,lr
    bl parity
    mov lr,r7
    bne write
    adds r0,#128
    b write
old:
    cmp r5,#1
    bne write
    ldrb r1,[r2,#14]
    cmp r1,#1
    bne write
    adds r0,#0xa4
write:
    /* Reserve A7: changing one bit of legacy A5 must not opt into LOW. */
    cmp r0,#0xa7
    bne 1f
    movs r0,#0x86
1:  strb r0,[r4]
    bx lr

entry load
    halfslot delta1
    subs r4,r5
    ldrb r0,[r4]
    movs r1,#0
    strb r1,[r2,#15]
    cmp r5,#1
    bne 1f
    strb r1,[r2,#14]
1:  cmp r0,#0xa7
    beq bad
    cmp r0,#0x86
    bne 3f
    movs r0,#0xa7
3:  movs r3,#2
    tst r0,r3
    beq legacy
    mov r7,lr
    bl parity
    mov lr,r7
    beq bad
    lsls r1,r0,#25
    lsrs r1,#28
    beq bad
    strb r1,[r2,#15]
    b unpack
legacy:
    mov r7,lr
.global op_lookup
op_lookup: .word 0
    mov lr,r7
    cmp r1,#0
    bne unpack
    cmp r0,#1
    bls unpack
    cmp r5,#1
    bne bad
    mov r1,r0
    subs r1,#0xa4
    cmp r1,#1
    bls unpack
bad:
    movs r0,#0
unpack:
    movs r1,#14
    subs r1,r5
    movs r3,#1
    ands r3,r0
    strb r3,[r2,r1]
    cmp r5,#1
    bne 2f
    lsls r0,#29
    lsrs r0,#31
    strb r0,[r2,#14]
2:  bx lr
parity:
    lsrs r1,r0,#4
    eors r1,r0
    lsrs r3,r1,#2
    eors r1,r3
    lsrs r3,r1,#1
    eors r1,r3
    lsls r1,#31
    bx lr

/* The original group filter and local metering corrections are shared. */
wordslot records
entry receive
    mov r3,r1
    subs r3,#0xe0
    cmp r3,#6
    bhi 1f
    ldr r3,cfg_user
    ldrb r3,[r3]
    lsls r3,#30
    bpl forward
    movs r3,#1
    bx lr
1:  cmp r1,#0xbc
    bne forward
    cmp r2,#100
    bls forward
    cmp r2,#130
    bhi 5f
    movs r2,#100
    b forward
5:  cmp r2,#254
    bne invalid
    halfslot features0
    lsls r3,#28
    bmi forward
    movs r2,#0
    b forward
invalid:
    movs r2,#255
forward:
    ldr r3,cfg_rx
    bx r3

entry send
    /* A new profile or B3 supersedes an unused fast preload. */
    mov r4,lr
.global op_supersede
op_supersede: .word 0
    mov lr,r4
    ldr r3,cfg_user
    ldrb r4,[r3]
    halfslot features1
    ands r4,r3
    mov r3,r1
    subs r3,#0xe0
    cmp r3,#6
    bhi 1f
    lsls r3,r4,#31
    bmi submit
    pop {r4,pc}
1:  cmp r1,#0xbc
    beq 2f
    cmp r1,#0xbd
    bne submit
    b range
2:  cmp r2,#254
    beq request_od  /* The native change poller has already encoded FE. */
    cmp r2,#0
    bne range
    ldr r3,cfg_latch
    ldrb r3,[r3]
    cmp r3,#1
    bne submit
request_od:
    movs r2,#0
    lsls r3,r4,#28
    bpl submit
    movs r2,#254
    b submit
range:
    movs r3,#80
    lsls r4,#29
    bpl 3f
    adds r3,#20
3:  cmp r2,r3
    bls submit
    cmp r2,#130
    bhi reject
    cmp r1,#0xbd
    beq reject
    mov r2,r3
    b submit
reject:
    movs r2,#255
submit:
    movs r4,#0xa9
    ldr r3,cfg_fifo
    bx lr
wordslot fifo
wordslot rx
wordslot latch

/* Native single-row and ALL stepping still own local and RX controls. */
entry step
    ldr r3,cfg_role
    ldrb r3,[r3]
    cmp r3,#3
    bne plain
    ldr r3,cfg_user
    ldrb r3,[r3]
    cmp r0,#0
    bne low
    cmp r1,#0
    bne plain
    lsls r3,#28
    bpl frozen
plain:
    ldr r3,cfg_adjust
    bx r3
low:
    lsls r3,#29
    bmi plain
    cmp r1,#80
    blo clamp
frozen:
    mov r0,r1
    bx lr
clamp:
    push {r4,lr}
    ldr r3,cfg_adjust
    blx r3
    cmp r0,#80
    bls 1f
    movs r0,#80
1:  pop {r4,pc}

entry together
    push {r0-r7,lr}
    ldr r3,cfg_role
    ldrb r3,[r3]
    cmp r3,#3
    bne 6f
    ldr r3,cfg_user
    ldrb r3,[r3]
    movs r4,#3
    ldr r5,cfg_modes
    ldr r6,cfg_values
1:  ldrb r7,[r5,r4]
    cmp r7,#1
    bne 4f
    ldrb r7,[r6,r4]
    cmp r0,#0
    bne 3f
    cmp r7,#0
    bne 4f
    lsls r2,r3,#28
    bpl 5f
    b 4f
3:  lsls r2,r3,#29
    bmi 6f
    adds r7,r1
    cmp r7,#80
    bhi 5f
4:  subs r4,#1
    bpl 1b
    b 6f
5:  pop {r0-r7,pc}
6:  pop {r0-r7}
    pop {r3}
    mov lr,r3
    ldr r3,cfg_all
    bx r3
wordslot role
wordslot user
wordslot adjust
wordslot modes
wordslot values
wordslot all

/* The two native selectors save LR and reload r1 before lookup. Share
 * the boot-cleared profile flag with the post-address receive handler. */
entry hss
    ldr r1,profile_flag
    ldrb r1,[r1]
    cmp r1,#0
    bne selected
    adds r0,#27
    bx lr
entry normal
    ldr r1,profile_flag
    ldrb r1,[r1]
    cmp r1,#0
    bne selected
    subs r0,#2
    bx lr
entry round
    ldr r1,profile_flag
    ldrb r1,[r1]
    lsls r1,#1
    adds r0,r1
selected:
    bx lr
.balign 4
profile_flag: .word 0x20000034

/* Separate, word-aligned pieces. The old column renderers have become
 * entry veneers. The installer verifies their unused interiors and binds
 * all calls between pieces. */
entry pin_irq
    ldr r1,cfg_cooldown
    ldrb r0,[r1,#14]
    cmp r0,#0
    bne 1f
    ldr r2,cfg_choice
    ldrb r2,[r2]
    lsls r2,#27
    bpl 1f
    ldrb r2,[r1]
    cmp r2,#0
    bne 2f
    ldr r1,cfg_meter
    ldrb r1,[r1]
    subs r1,#8
    lsls r1,#28
    beq 2f
    push {r3,lr}
.global op_edge_check
op_edge_check: .word 0
    pop {r2,r3}
    cmp r0,#1
    bne 3f
    /* Re-enter the original input checks, not the test key or cable.
     * The C mount also checks PB8 before sampling PC0. */
    ldr r0,cfg_port
    halfslot setup
    movs r1,#1
    lsls r1,#8
    ldr r2,cfg_continue
    bx r2
3:  mov lr,r3
2:  movs r0,#1
1:  bx lr
wordslot meter
wordslot choice
wordslot cooldown
wordslot port
wordslot continue

entry pin_manual
    push {r4,lr}
    ldr r0,cfg_camera
    ldrb r0,[r0]
    ldr r2,cfg_group
    ldrb r1,[r2]
    movs r3,#19  /* HSS and the two native mode bits */
    ands r1,r3
    cmp r0,#0
    bne 1f
    mov r0,r1
    pop {r4,pc}
1:  cmp r0,#3
    bne 3f
    cmp r1,#2
    bhs 3f
    movs r3,#4
2:
.global op_slot
op_slot: .word 0
    bhi 3f
    subs r3,#1
    bne 2b
    movs r0,#1
    pop {r4,pc}
3:  movs r0,#0
    pop {r4,pc}
wordslot camera
wordslot group

entry pin_toggle
    cmp r1,#16
    bne 2f
    cmp r2,#16
    blo 2f
    push {r0-r2,lr}
.global op_menu_check
op_menu_check: .word 0
    cmp r0,#1
    pop {r0-r2}
    bne 1f
    ldr r3,cfg_shoot
    movs r1,#0
    strb r1,[r3]
    strb r2,[r0]
1:  movs r1,#0
    pop {pc}
2:  strb r2,[r0]
    bx lr
wordslot shoot

entry pin_codes
    .space 32
/* C stores OFF in the mode itself. Other mounts retain the disabled
 * row's old mode and have a separate active mask in the same record. */
entry pin_slot
    ldrb r0,[r2,r3]
    cmp r0,#0
    bne 1f
    halfslot active
    cmp r1,#0
    beq 1f
    adds r1,r2
    ldrb r0,[r1,r3]
    cmp r0,#0
    bx lr
1:  subs r0,#1
    cmp r0,#1
    bx lr
.balign 4
entry pin_lookup
    movs r1,#32
    ldr r4,cfg_map
6:  subs r1,#1
    ldrb r3,[r4,r1]
    cmp r3,r0
    beq 7f
    cmp r1,#0
    bne 6b
    bx lr
7:  movs r0,#1
    ands r0,r1
    lsrs r1,#1
    adds r1,#16
    strb r1,[r2,#15]
    bx lr
wordslot map

entry pin_end
/* The external PC0/PC1 line may preempt the camera parser while it
 * prepares the group train, including the one-byte high-speed FIFO.
 * Keep just the previous enable for IRQ 5 on this call's stack. */
entry shoe_guard
    ldrb r2,[r2]
    lsls r2,#27
    bmi 1f
    push {r0,lr}
    ldr r1,cfg_shoe_icer
    ldr r0,[r1]
    movs r2,#32
    ands r0,r2
    str r0,[sp]
    str r2,[r1]
    dsb
    isb
    blx r3
    ldr r1,cfg_shoe_icer
    subs r1,#128
    pop {r2,r3}
    str r2,[r1]
    bx r3
1:  bx lr
wordslot shoe_icer

entry shoe_parser
    ldr r3,cfg_parser0
    b 1f
entry shoe_alternate
    ldr r3,cfg_parser1
1:  ldr r2,cfg_shoe_choice
    halfslot guard

/* On F/O/P PC0 can synthesize a new M exposure even when there is
 * no new camera command. Qualify the pin level before filtering. */
entry shoe_level
    push {r4,lr}
.global op_read_pc0
op_read_pc0: .word 0
    ldr r3,cfg_shoe_shot
    ldrb r3,[r3]
    cmp r0,#0
    bne 2f
    cmp r3,#8
    beq 2f
    halfslot pair
2:  pop {r4,pc}
wordslot parser0
wordslot parser1
wordslot shoe_choice
wordslot shoe_shot

entry shoe_pair
    ldr r1,cfg_shoe_tick
    ldr r2,[r1]
    ldr r1,cfg_shoe_state    /* two reserved exception words, +0x20 / +0x24 */
    cmp r3,#0
    bne 1f          /* a fresh decoded command wins, even on tick wrap */
    ldr r4,[r1,#4]
    cmp r4,#1
    bne 1f
    ldr r3,[r1]
    subs r3,r2,r3
    cmp r3,#4
    bhs 1f
    movs r0,#1
    pop {r4,pc}
1:  str r2,[r1]
    movs r2,#1
    str r2,[r1,#4]
    pop {r4,pc}
wordslot shoe_tick
wordslot shoe_state

/* C/N still have camera housekeeping waits after B4. Hand off the
 * pending edge before those waits. Disarm the outer restore as well. */
entry shoe_tail
    halfslot saved
    movs r2,#0
    halfslot consumed
    ldr r2,cfg_shoe_iser
    str r1,[r2]
    ldr r3,cfg_shoe_delay
    bx r3
wordslot shoe_iser
wordslot shoe_delay
entry shoe_end
/* The PC1 optical input shares EXTI. Retire a decoded main only when
 * PC0 is actually being acknowledged, including busy and low charge. */
entry shoe_close
    ldr r1,cfg_shoe_exti
    ldr r1,[r1,#20]
    tst r0,r1
    beq 2f
    push {r0,lr}
.global op_retire
op_retire: .word 0
    pop {r0,r1}
    mov lr,r1
2:  ldr r1,cfg_shoe_ack
    bx r1
wordslot shoe_exti
wordslot shoe_ack

entry shoe_retire
    ldr r1,cfg_guard_tick
    cmp r1,#0
    beq 1f
    ldr r1,[r1]
    ldr r2,cfg_guard_state
    str r1,[r2]
    movs r1,#1
    str r1,[r2,#4]
1:  ldr r1,cfg_guard_cleanup
    bx r1
wordslot guard_tick
wordslot guard_state
wordslot guard_cleanup

entry shoe_cleanup
    push {r0-r4,lr}
    ldr r4,cfg_fast_timer
    cmp r4,#0
    beq 1f
    ldrb r0,[r4]
    cmp r0,#0
    beq 1f
    movs r0,#0
    strb r0,[r4]
    movs r0,#0x36    /* SIDLE */
.global op_shoe_idle
op_shoe_idle: .word 0
    movs r0,#0x3b    /* flush TX FIFO */
.global op_shoe_flush
op_shoe_flush: .word 0
    movs r0,#6
    movs r1,#4
.global op_shoe_length
op_shoe_length: .word 0
1:  pop {r0-r4,pc}
wordslot fast_timer
entry shoe_supersede
    cmp r1,#0xb3
    beq 1f
    cmp r1,#0xc0
    bne 2f
1:  ldr r3,cfg_flush
    bx r3
2:  bx lr
entry shoe_consumed
    ldr r1,cfg_shoe_command
    ldrb r2,[r1]
    movs r3,#0xef
    ands r2,r3
    cmp r2,#10
    bne 3f
    movs r2,#0
    strb r2,[r1]
3:  halfslot finish
wordslot flush
wordslot shoe_command
entry shoe_limit
    .word 0
