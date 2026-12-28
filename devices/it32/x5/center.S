/* X5 Cortex-M0. The dock decoder runs first. Its accepted D0 mirror
 * includes the opcode, so the Multi bitmap is byte 10 here. A5 is
 * manual, C3 inhibits the contact and 60..7f clears it. Legacy bitmaps
 * (0..31) never activate it. Bytes 6..15 in the native 16-byte settings
 * journal were erased padding. Do not enlarge the journal or its sector.
 *
 * JR[3] is the unused byte before its aligned address field. 0/1 =
 * detached wait/armed, 0x80/0x81 = dock accepted/armed. Nothing is
 * armed by a successful write, attach, restore, or a held input.
 */
.syntax unified
.cpu cortex-m0
.thumb
.macro entry name
    .section .\name,"ax"
    .thumb_func
    .global x5_\name
x5_\name:
.endm
.macro sample reg
    ldr \reg, =INPUT
    ldr \reg, [\reg]
    lsls \reg, \reg, #SHIFT
.endm

entry restore
    /* Native boot loads the last journal entry, validates the base
     * fields, then compacts. Restore the extension before compaction. */
    push {r4,lr}
    ldr r4, =WORK-16
    ldrh r0, [r4,#6]
    ldr r1, [r4,#8]
    ldr r2, [r4,#12]
    ldrh r3, [r4,#2]
    eors r3, r1
    lsls r0, r0, #16
    eors r3, r0
    lsrs r0, r0, #16
    mvns r3, r3
    cmp r3, r2
    bne 1f
    strh r0, [r4,#22]
    str r1, [r4,#24]
    str r2, [r4,#28]
    b 2f
1:  adds r0, #1
    lsls r0, #16
    beq 3f                     /* erased legacy bytes */
    movs r0, #0xc3
3:  strh r0, [r4,#22]
2:
#if WITH_AR
    bl x5_reload
#else
    bl load_settings
#endif
    pop {r4,pc}
    .ltorg

/* Consume EXTI11 even if the radio reports success (zero). */
.thumb_func
x5_fire:
    push {r4,lr}
    movs r0, #9
    bl fire
    movs r0, #1
    pop {r4,pc}

entry accept
    /* This call replaces only the shared final bus release. In
     * particular, the S decoder's early abort never gets here. */
    push {r4-r7,lr}
    bl release
    ldr r4, =JR
    movs r0, #0
    strb r0, [r4,#3]
    cmp r5, #0
    bne 8f
    ldr r6, =ACCEPTED
    ldr r7, =WORK
#if WITH_AR
    bl x5_request
    cmp r5,#0
    beq 8f
#else
    ldrb r5, [r6,#10]
    cmp r5, #0xa5
    beq 1f
    cmp r5, #0xc3
    beq 1f
    lsrs r5, r5, #5
    cmp r5, #3
    beq 0f
    strh r0, [r7,#6]
    b 8f
0:  movs r5, #0x60
1:  strb r5, [r7,#6]
#endif
    movs r2, #0xff
    /* Offset to the first power byte. Always store all four cells.
     * The host fills unaddressed and disabled cells with ff. */
    adds r6, #FIRST
    adds r7, #8
2:  cmp r5, #0xa5
    bne 3f
    ldrb r2, [r6]
3:  strb r2, [r7,r0]
    adds r6, #2
    adds r0, #1
    cmp r0, #4
    blo 2b
    subs r7, #8
    mov r0, r7
    bl pack
    /* Fold ordered powers, channel, ID and tag into the dock reply. */
    ldrb r1, [r7,#2]
    ldrb r0, [r7,#3]
    adds r6, r0, r1
    adds r6, r5
    movs r1, #8
4:  ldrb r0, [r7,r1]
    lsls r2, r6, #2
    adds r6, r2
    adds r6, r0
    adds r1, #1
    cmp r1, #12
    blo 4b
#if WITH_AR
    ldrb r0,[r7,#6]
    lsls r0,#27
    bmi 7f
#endif
    strb r6, [r7,#7]
7:
    ldr r2, [r7,#8]
    ldrh r1, [r7,#2]
    eors r2, r1
    ldrh r1, [r7,#6]
    lsls r1, r1, #16
    eors r2, r1
    mvns r2, r2
    str r2, [r7,#12]
    /* Use the existing compare-before-write, rotation and erase.
     * Never issue a positive reply until the flash readback matches. */
    movs r0, #100
    strb r0, [r4]
    bl persist
    ldrb r0, [r4,#1]
    lsls r0, r0, #4
    ldr r1, =0x0800fc00
    adds r0, r1
    movs r1, #12
5:  ldr r2, [r0,r1]
    ldr r3, [r7,r1]
    cmp r2, r3
    bne 6f
    subs r1, #4
    bpl 5b
    movs r0, #0x80
    strb r0, [r4,#3]
#if WITH_AR
    bl x5_reply
#else
    uxtb r1, r6
    movs r0, #0xd2
    bl command
#endif
    b 8f
6:  movs r0, #0xc3
    strb r0, [r7,#6]
    subs r7, #16
    strb r0, [r7]               /* force retry after a rejected write */
8:  pop {r4-r7,pc}
    .ltorg

entry irq
    /* Busy remains an unconditional veto. Disabled returns the native
     * Z flag so the digital and legacy fallback paths remain intact. */
    ldrb r0, [BUSY_REG]
    cmp r0, #0
    bne 9f
    ldr r1, =WORK
    ldrb r0, [r1,#6]
#if WITH_AR
    lsrs r0,#5
    beq 9f
    cmp r0,#5
    beq 1f
    cmp r0,#3
    bne 8f
    ldr r1, =CAMERA
    ldrb r0, [r1]
    subs r0,#1
#else
    cmp r0, #0xa5
    beq 1f
    cmp r0, #0xc3
    beq 8f
    cmp r0, #0x60
    bne 6f
    ldr r1, =CAMERA
    ldrb r0, [r1]
    cmp r0, #1
    bne 8f
6:  movs r0, #0
#endif
9:  bx lr
1:  sample r0
    bmi 8f
    ldr r1, =JR
    ldrb r0, [r1,#3]
    lsrs r2, r0, #1
    bcc 8f
    subs r0, #1
    strb r0, [r1,#3]
    ldr r1, =0x48000410
    ldr r1, [r1]
    lsls r1, r1, #23
    bmi 2f
    cmp r0, #0x80
    bne 8f
#if SHOE == 1
    ldr r6, =0x20000137
    movs r7, #0
#elif SHOE == 2
    ldr r7, =0x200001d4
    movs r5, #0
#elif SHOE == 4
    ldr r7, =0x20000186
#elif SHOE == 5
    ldr r5, =0x20000139
    movs r4, #0
#endif
    ldr r0, =PULSE+1
    bx r0
2:  cmp r0, #0
    bne 8f
    b x5_fire
8:  movs r0, #1
    bx lr
    .ltorg

entry tick
    push {r4-r7,lr}
#if WITH_AR
    bl x5_scan
#else
    bl sense
#endif
    ldr r4, =WORK
    ldrb r0, [r4,#6]
#if WITH_AR
    lsrs r0,#5
    cmp r0,#5
#else
    cmp r0, #0xa5
#endif
    bne 8f
    sample r0
    bpl 8f
    ldr r5, =JR
    ldrb r0, [r5,#3]
    ldr r1, =DOCKED
    ldrb r1, [r1]
    cmp r1, #0
    beq 1f
    cmp r0, #0x80
    blo 8f
    movs r0, #0x81
    b 7f
1:  cmp r0, #1
    bne 2f
    ldrb r0, [r5]
    cmp r0, #0
    bne 8f
2:  movs r6, #0
    strb r6, [r5,#3]
    movs r7, #255
3:  movs r2, #1
    movs r1, #0xb1
    bl x5_prop
    adds r0, r4, r6
    ldrb r2, [r0,#8]
    ands r7, r2
    movs r1, #0xbc
    bl x5_prop
    adds r6, #1
    cmp r6, #4
    blo 3b
    cmp r7, #255
    beq 8f
    movs r0, #1
7:  strb r0, [r5,#3]
8:  pop {r4-r7,pc}
#if WITH_AR
    .ltorg
    .section .radio,"ax"
#endif
.thumb_func
x5_prop:
    push {r4,lr}
    adds r0, r6, #OFFSET
    bl send
    movs r0, #200
    bl wait_us
    pop {r4,pc}
    .ltorg

#if WITH_AR
.section .accept,"ax"
/* Fold the new page into the original full-width complement. The
 * normal journal writer commits the next page in the foreground well
 * before reaching it, never from a shutter interrupt. */
.global x5_record
.thumb_func
x5_record:
    ldrh r0,[r4,#6]
    strh r2,[r4,#6]
    eors r0,r2
    lsls r0,#16
    ldr r1,[r4,#12]
    eors r1,r0
    str r1,[r4,#12]
    bx lr
#endif
