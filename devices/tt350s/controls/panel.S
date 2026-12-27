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

/* The first two native status segments are already set. Keep every
 * existing display path and blink the same pair of value digits. */
entry render
    push {r3,lr}
    ldr r3,cfg_segment
    blx r3
    ldr r3,cfg_index
    ldrb r0,[r3]
    halfslot first0
    subs r0,r1
    bhs 1f
    pop {r3,pc}
1:  halfslot count0
    cmp r0,r1
    bhs done
    lsls r0,#3
    ldr r4,cfg_row_ptr
    adds r4,r0
    ldr r5,cfg_digit
    ldrb r0,[r4,#1]
    movs r1,#17
    blx r5
    ldrb r0,[r4,#2]
    movs r1,#15
    blx r5
    ldr r0,cfg_index
    subs r0,#1
    ldrb r0,[r0]
    cmp r0,#1
    bne 2f
    ldr r0,cfg_blink
    ldrb r0,[r0,#1]
    cmp r0,#0
    beq done
2:  ldr r0,cfg_policy
    ldrb r1,[r4]
    ldrb r0,[r0]
    tst r0,r1
    beq 4f
    adds r4,#2
4:  ldrb r0,[r4,#3]
    ldrb r6,[r4,#4]
5:  movs r1,#13
    blx r5
    mov r0,r6
    movs r1,#11
    blx r5
done:
    add sp,#8
    pop {r4-r6,pc}

entry dec
    push {r0-r3,lr}
    bl toggle
    pop {r0-r3}
    halfslot dec1
    halfslot dec2
    pop {pc}
entry inc
    push {r0-r3,lr}
    bl toggle
    pop {r0-r3}
    halfslot inc1
    halfslot inc2
    pop {pc}
toggle:
    ldr r0,cfg_index
    ldrb r0,[r0]
    halfslot first1
    subs r0,r2
    bhs 1f
    bx lr
1:  halfslot count1
    cmp r0,r1
    bhs 2f
    ldr r1,cfg_row_ptr
    lsls r0,#3
    ldrb r0,[r1,r0]
    ldr r1,cfg_policy
    ldrb r2,[r1]
    eors r2,r0
    strb r2,[r1]
    cmp r0,#2
    blo 2f
    beq 3f
    cmp r0,#8
    bhi 2f
    tst r0,r2
    bne 6f
    /* The TX manual rows use eight ticks per EV on C, six elsewhere.
     * Reuse the detent guard for the power, base and per-row OD bits.
     * The native role byte is immediately after the menu index. */
    ldr r0,cfg_index
    ldrb r0,[r0,#1]
    cmp r0,#3
    bne 6f
    ldr r4,cfg_power
    halfslot modes_offset
    halfslot last_remote
    movs r5,#0
4:  ldrb r0,[r4,r1]
    cmp r0,#1
    bne 5f
    bl bound_row
5:  subs r1,#1
    bpl 4b
6:  /* Invalidate only the three manual A-C sent values. */
    ldr r3,cfg_buffer
    subs r3,#6
    movs r2,#253
    strb r2,[r3]
    strb r2,[r3,#1]
    strb r2,[r3,#2]
    b 2f
3:  ldr r0,cfg_telemetry
    movs r1,#0
    str r1,[r0]
    str r1,[r0,#4]
2:  add sp,#20
    pop {r3-r7,pc}
wordslot segment
wordslot digit
wordslot index
wordslot blink
wordslot row_ptr

/* Bit 0 belongs to St. Keep its old representation unless a preference
 * is enabled. The tag and even parity reject single-bit damage. */
encode:
    ldr r3,cfg_policy
    ldrb r3,[r3]
    lsls r3,#27
    lsrs r3,#26
    beq 1f
    movs r2,#1
    ands r1,r2
    orrs r1,r3
    adds r1,#128
    mov r2,r1
    lsrs r3,r2,#4
    eors r2,r3
    lsrs r3,r2,#2
    eors r2,r3
    lsrs r3,r2,#1
    eors r2,r3
    lsls r2,#31
    beq 1f
    adds r1,#64
    /* All five enabled plus St would encode as an erased record.
       Map that single combination to the unused parity tag for zero. */
    cmp r1,#255
    bne 1f
    movs r1,#192
1:  bx lr
decode:
    movs r1,#0
    ldr r3,cfg_telemetry
    strb r1,[r3,#7]
    ldr r3,cfg_policy
    str r1,[r3]
    cmp r0,#128
    blo 1f
    cmp r0,#255
    beq 1f
    cmp r0,#192
    bne 2f
    movs r0,#255
2:
    lsrs r1,r0,#4
    eors r1,r0
    lsrs r2,r1,#2
    eors r1,r2
    lsrs r2,r1,#1
    eors r1,r2
    lsls r1,#31
    bne 1f
    lsls r1,r0,#26
    lsrs r1,#27
    strb r1,[r3]
    movs r1,#1
    ands r0,r1
1:  bx lr
#ifndef P_FLASH
entry ee_load
    push {r2,r3,lr}
    halfslot load_index
    bne 1f
    bl decode
1:  pop {r2,r3}
    halfslot load1
    halfslot load2
    pop {pc}
entry ee_store
    ldrb r1,[r6]
    push {r2,r3,lr}
    cmp r4,#19
    bne 1f
    bl encode
1:  cmp r0,r1
    pop {r2,r3,pc}
    .space 4
#else
entry save_p
    push {r0,r4,lr}
    ldr r1,cfg_save
    blx r1
    ldr r4,[sp]
    adds r4,#46
    ldrb r1,[r4]
    bl encode
    strb r1,[r4]
    pop {r0,r4,pc}
entry load_p
    push {r1,r3,lr}
    ldr r2,cfg_settings
    ldrb r0,[r2]
    bl decode
    ldr r2,cfg_settings
    strb r0,[r2]
    movs r0,#0
    pop {r1,r3,pc}
#endif
entry reset
    push {r0,r1}
    ldr r0,cfg_policy
    movs r1,#0
    str r1,[r0]
    ldr r0,cfg_telemetry
    strb r1,[r0,#7]
    pop {r0,r1}
    ldr r3,cfg_reset
    bx r3
wordslot save
wordslot settings
wordslot reset

/* Final A9 buffer. The original converter has already applied the
 * model-specific group index and any per-group OD request. */
entry wire
    push {r0-r4,lr}
    ldr r4,cfg_buffer
    ldrb r1,[r4,#2]
    ldr r0,cfg_policy
    ldrb r3,[r0]
    halfslot available0
    ands r3,r2
    mov r2,r1
    subs r2,#0xe0
    cmp r2,#6
    bhi 1f
    lsls r3,#31
    bmi submit
    pop {r0-r4,pc}
1:  cmp r1,#0xbc
    beq 2f
    cmp r1,#0xbd
    bne submit
2:  ldrb r2,[r4,#3]
    cmp r2,#70
    bls submit
    cmp r2,#255
    beq submit
    cmp r2,#254
    bne 3f
    cmp r1,#0xbc
    bne reject
    lsls r3,#28
    bmi submit
    movs r2,#0
    b write
3:  cmp r2,#130
    bhi reject
    movs r0,#70
    lsls r3,#29
    bpl 4f
    movs r0,#100
4:  cmp r2,r0
    bls submit
    cmp r1,#0xbd
    beq reject
    mov r2,r0
    b write
reject:
    movs r2,#255
write:
    strb r2,[r4,#3]
submit:
    ldr r0,cfg_radio
    mov r12,r0
    ldr r0,[sp,#20]
    mov lr,r0
    pop {r0-r4}
    add sp,#4
    bx r12

entry receive
    /* The last telemetry byte is a volatile B3/B4 window. The group
       dispatcher turns B3 into 1 only after an accepted directed E5. */
    ldr r3,cfg_telemetry
    cmp r1,#0xb9
    bne 7f
    ldrb r3,[r3,#7]
    cmp r3,#1
    beq drop
    b forward
7:  cmp r0,#80
    bne 9f
    cmp r1,#0xb3
    beq 8f
    cmp r1,#0xb4
    beq 8f
    cmp r1,#0xc0
    bne 9f
    cmp r2,#1
    beq forward
8:  strb r1,[r3,#7]
9:  mov r3,r1
    subs r3,#0xe0
    cmp r3,#6
    bhi 1f
    ldr r3,cfg_policy
    ldrb r3,[r3]
    lsls r3,#30
    bpl forward
drop:
    pop {r3-r7,pc}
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
    halfslot available1
    lsls r3,#28
    bmi forward
    movs r2,#0
    b forward
invalid:
    movs r2,#255
forward:
    halfslot n
    cmp r3,#0
    bne 2f
    ldr r3,cfg_slave
    cmp r0,#80
    bx lr
2:  mov r3,r0
    ldr r0,cfg_slave
    bx lr

/* Master detents only. The factory local and receiver entries bypass
 * both guards, including the local M row on non-C transmitters. */
bound_row:
    push {r0,r1,r4-r6,lr}
    b bounds
entry down
    push {r0,r1,r4-r6,lr}
    ldr r3,cfg_down
    blx r3
    halfslot down_slot
    halfslot down_limit
    b bounds
entry up
    push {r0,r1,r4-r6,lr}
    ldr r3,cfg_up
    blx r3
    halfslot up_slot
    movs r5,#0
bounds:
    halfslot first_group
    cmp r1,r0
    blo finish
    cmp r1,#3
    bhi finish
    ldr r0,cfg_policy
    ldrb r2,[r0]
    halfslot available2
    ands r2,r3
    lsls r0,r2,#29
    bmi 1f
    ldr r0,cfg_power
    ldrb r3,[r0,r1]
    cmp r3,#255
    beq finish
    halfslot limit
    cmp r3,r4
    bls 1f
    /* C master goes from its minimum directly to --. Up from --
     * returns to the active minimum. Other variants stop at it. */
    cmp r5,#0
    beq 3f
    strb r5,[r0,r1]
    b 1f
3:  strb r4,[r0,r1]
    halfslot stride
    strb r4,[r0,r1]
1:  lsls r2,#28
    bmi finish
    ldr r0,cfg_od
    halfslot p
    cmp r2,#0
    beq 2f
    movs r2,#0
    strb r2,[r0,r1]
    b finish
2:  movs r2,#1
    lsls r2,r1
    ldrb r3,[r0]
    bics r3,r2
    strb r3,[r0]
finish:
    pop {r0,r1,r4-r6,pc}
wordslot buffer
wordslot radio
wordslot policy
wordslot slave
wordslot telemetry
wordslot down
wordslot up
wordslot power
wordslot od

/* Independently relocatable. The port already qualified EXTI0.
 * Keep the native low-level recheck and IRQ acknowledgement on every board.
 * RAM+2 is the manual exposure mask (1 local, 2 radio). */
entry pin_check
    ldr r3,cfg_block
    ldrb r0,[r3]
    ldr r1,cfg_pin_state
    ldrb r2,[r1]
    lsls r2,#27
    bpl return_native
    ldrb r2,[r3,#2]
    orrs r0,r2
    ldr r2,cfg_shoot
    ldrb r2,[r2]
    orrs r0,r2
    bne inhibit
    ldr r0,cfg_meter
    ldrb r0,[r0]
    subs r0,#8
    lsls r0,#28
    beq inhibit
    ldr r0,cfg_mode
    ldrb r2,[r0]
    movs r3,#19
    ands r2,r3
    cmp r2,#1
    bne inhibit
    ldrb r0,[r0,#15]
    cmp r0,#0
    beq selected
    cmp r0,#3
    bne inhibit
    movs r2,#0
    ldr r0,cfg_groups
    halfslot variant  /* MOVS sets Z for the C layout */
    beq canon
    /* Separate enable bits and M/TTL bytes for the head and A-C. */
    ldrb r3,[r0,#20]
    cmp r3,#1
    bne 1f
    ldrb r3,[r0]
    cmp r3,#1
    bne inhibit
    movs r2,#1
1:  adds r0,#1
    movs r3,#3
2:  ldrb r1,[r0,#20]
    cmp r1,#1
    bne 3f
    ldrb r1,[r0]
    cmp r1,#1
    bne inhibit
    movs r1,#2
    orrs r2,r1
3:  adds r0,#1
    subs r3,#1
    bne 2b
    b checked
canon:
    /* A supplies the local power, with a separate head enable. */
    ldrb r3,[r0]
    cmp r3,#1
    bne 1f
    ldr r2,cfg_head_enable
    ldrb r2,[r2]
    ands r2,r3
1:  movs r3,#3
2:  ldrb r1,[r0]
    cmp r1,#2
    beq 3f
    cmp r1,#1
    bne inhibit
    movs r1,#2
    orrs r2,r1
3:  adds r0,#1
    subs r3,#1
    bne 2b
checked:
    ldr r1,cfg_pin_state
selected:
    ldr r3,cfg_head_power
    ldrb r3,[r3]
    cmp r3,#255
    bne 1f
    movs r3,#1
    bics r2,r3
1:  cmp r2,#0
    beq inhibit
    strb r2,[r1,#2]
    halfslot rejoin_reg
    ldr r0,cfg_resume
    bx r0
inhibit:
    movs r0,#1
return_native:
    bx lr
wordslot block
wordslot pin_state
wordslot head_power
wordslot head_enable
wordslot shoot
wordslot meter
wordslot mode
wordslot groups
wordslot resume
wordslot rejoin_ptr

.balign 4
entry dispatch
    ldr r0,cfg_dispatch_state
    ldrb r1,[r0]
    lsls r1,#27
    bmi manual
    ldr r0,cfg_original
    bx r0
manual:
    push {r4,lr}
    ldr r1,cfg_ready
    ldrb r2,[r1]
    cmp r2,#1
    bne finish_pin
    ldr r2,cfg_inhibit
    ldrb r2,[r2]
    cmp r2,#0
    bne finish_pin
    ldr r1,cfg_tick
    ldr r1,[r1]
    ldrb r2,[r0,#3]
    cmp r2,#1
    bne first_pin
    ldr r2,[r0,#4]
    subs r2,r1,r2
    cmp r2,#4
    blo finish_pin
first_pin:
    str r1,[r0,#4]
    movs r2,#1
    strb r2,[r0,#3]
    ldrb r4,[r0,#2]
    lsls r1,r4,#30
    bpl 1f
    movs r0,#9
    halfslot send_call
    nop
1:  lsls r4,#31
    bpl finish_pin
    halfslot head_call
    nop
finish_pin:
    pop {r4,pc}
wordslot original
wordslot ready
wordslot inhibit
wordslot tick
.global cfg_rows
cfg_rows: .space 40

/* The high-speed path, and C's ordinary path, leave the shoe interrupt
 * live during group preparation. Save just its NVIC enable bit. A rising
 * pending bit survives the radio driver's own PRIMASK transitions. */
.balign 4
entry prep0
    ldr r3,cfg_entry0
    b prepare
entry prep1
    ldr r3,cfg_entry1
    b prepare
/* Both C revisions place the Multi routine 220 bytes after M. */
entry prep3
    ldr r3,cfg_entry2
    adds r3,#220
    b prepare
entry prep2
    ldr r3,cfg_entry2
prepare:
    ldr r2,cfg_dispatch_state
    ldrb r1,[r2]
    lsls r1,#27
    bpl 1f
    bx lr
1:  push {r4-r6,lr}
    ldr r4,cfg_icer
    ldr r5,[r4]
    movs r6,#32
    ands r5,r6
    str r6,[r4]
    dsb
    isb
    strb r1,[r2,#3]  /* low byte cleared by LSLS, rearm this round */
    blx r3
    subs r4,#128
    str r5,[r4]
    pop {r4-r6,pc}
wordslot entry0
wordslot entry1
wordslot entry2
wordslot dispatch_state
wordslot icer

/* Only F/O/P re-create a manual digital shot from an empty command byte.
 * PRE (08) has already branched away. Never coalesce these with PRE. */
entry pair
    movs r3,#0
    b elapsed
/* F/O synthesize a Multi exposure from a bare edge. An echo must
 * not reach the mode and power senders, which would clear the stamp
 * on the way back to pair. The displaced branch also skips both BLs
 * unless this unit is a wireless master. */
entry multi_edge
    cmp r0,#3
    bne skip_setup
    movs r3,#1
elapsed:
    ldr r0,cfg_pair_state
    ldr r1,cfg_pair_tick
    ldr r1,[r1]
    ldrb r2,[r0,#3]
    cmp r2,#1
    bne 1f
    ldr r2,[r0,#4]
    subs r2,r1,r2
    cmp r2,#4
    bhs 1f
    cmp r3,#0
    bne skip_setup
    ldr r2,cfg_pair_shot
    movs r3,#0
    strb r3,[r2]
    bx lr
1:  cmp r3,#0
    bne allow_setup
    str r1,[r0,#4]
    movs r1,#1
    strb r1,[r0,#3]
    ldr r3,cfg_release
    bx r3
allow_setup:
    bx lr
skip_setup:
    mov r0,lr
    adds r0,#8
    bx r0
wordslot pair_state
wordslot pair_tick
wordslot pair_shot
wordslot release
