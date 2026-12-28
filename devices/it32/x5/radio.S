/* X5 M0 radio extension. Statically linked into each of the seven local
 * images. Radio register rows and session material are supplied by the
 * local image builder. No input image, keys or compiler needed for rebuild. */
.syntax unified
.cpu cortex-m0
.thumb
.macro proc symbol
    .global x5_\symbol
    .thumb_func
x5_\symbol:
.endm
.macro object symbol,n
    .global x5_\symbol
x5_\symbol:
    .space \n
.endm
/* Byte 6 in a checked record. Only the extended marker uses bit 4. */
.macro ar_bit dst
    ldr \dst,=WORK
    ldrb \dst,[\dst,#6]
    lsls \dst,\dst,#27
.endm

/* The 47 register/value assignments in the CC2500 boot script are
 * ordered, including the 31-before-30 pair. Keep the R4 postcondition,
 * the original PA table and the delay/calibration tail. */
.section .radio,"ax"
.balign 4
proc registers
    movs r4,#0
    adr r5,x5_table
1:  ldrb r1,[r5,r4]
    mov r0,r4
    lsrs r2,r4,#1
    cmp r2,#15
    bne 2f
    movs r2,#1
    eors r0,r2
2:  bl wr
    adds r4,#1
    cmp r4,#47
    blo 1b
    movs r4,#1
    b resume
    .balign 4
object table,48
object params,16
proc block
    .space 88

/* The logical packet is unaligned and may have only two bytes. Preserve
 * the native fixture buffer and keep all working words on the stack. */
proc fifo
    push {r4-r7,lr}
    ar_bit r3
    bmi 1f
    bl send_fifo
    pop {r4-r7,pc}
1:  sub sp,#20
    mov r4,sp
    movs r2,#0
    str r2,[r4]
2:  subs r1,#1
    ldrb r2,[r0,r1]
    strb r2,[r4,r1]
    bne 2b
    ldr r7,=COUNTER
    ldr r5,[r7]
    adds r5,#1
    str r5,[r7]
    ldr r6,=x5_params
    ldr r1,=WORK
    ldrb r0,[r1,#2]
    ldrb r1,[r1,#3]
    adds r0,#1
    lsls r1,r1,#25
    lsrs r1,r1,#9
    lsls r0,r0,#24
    orrs r1,r0
    ldr r2,=0xa55a
    orrs r1,r2
    str r1,[r4,#16]
    lsls r5,r5,#8
    .global x5_station
x5_station:
    adds r5,#0
    mov r0,r5
    movs r1,#8
    rors r0,r1
    str r0,[r4,#4]
    str r5,[r4,#12]
    mov r1,r6
    add r0,sp,#12
    bl x5_block
    ldr r2,[r4,#16]
    ldr r0,[r4]
    eors r0,r2
    str r0,[r4]
    ldr r1,[r4,#12]
    eors r1,r0
    eors r2,r5
    str r1,[r4,#12]
    str r2,[r4,#16]
    mov r1,r6
    add r0,sp,#12
    bl x5_block
    ldr r1,[r4,#12]
    ldr r2,[r4,#16]
    eors r1,r2
    str r1,[r4,#8]
    mov r0,sp
    movs r1,#12
    bl send_fifo
    add sp,#20
    pop {r4-r7,pc}
    .ltorg

/* Preserve the original post-strobe timing of normal traffic. */
proc wait
    push {r3,lr}
    ar_bit r3
    bpl 1f
    cmp r0,#128
    blo 1f
    movs r0,#75
    lsls r0,#4
1:  bl wait_us
    pop {r3,pc}
    .ltorg

/* Reuse the original calibrated channel table and the original settling
 * and SCAL sequence, applying the same signed shift as the body. */
.section .channel,"ax"
proc channel
    push {r4,lr}
    bl x5_tune
    b calibrate

proc reopen
    ldrh r0,[r4,#22]
    lsls r1,r0,#27
    bpl 1f
    rev16 r0,r0
    adds r0,#1
    rev16 r2,r0
    lsls r0,#20
    lsrs r0,#8
    ldr r1,=COUNTER
    str r0,[r1]
1:  bx lr
    .ltorg

.section .tune,"ax"
proc tune
    push {r4-r7,lr}
    ldr r7,=frequencies
    adds r7,r0
    movs r5,#0
    movs r6,#3
1:  ldrb r0,[r7]
    lsls r5,#8
    adds r5,r0
    adds r7,#32
    subs r6,#1
    bne 1b
    ar_bit r0
    bpl 2f
    ldr r0,x5_delta
    adds r5,r0
    movs r1,#12
    movs r4,#64
    movs r7,#66
    b 3f
2:  movs r1,#4
    movs r4,#0
    movs r7,#34
3:  movs r0,#6
    bl wr
    movs r0,#8
    mov r1,r4
    bl wr
    movs r0,#19
    mov r1,r7
    bl wr
    movs r6,#13
4:  lsrs r1,r5,#16
    uxtb r1,r1
    mov r0,r6
    bl wr
    lsls r5,#8
    adds r6,#1
    cmp r6,#16
    blo 4b
    pop {r4-r7,pc}
    .balign 4
object delta,4
    .ltorg

#if SHOE == 4
/* Four identical later group decodes. Keep the first group's special
 * treatment and the original mode/TTL/manual destinations. */
.section .groups,"ax"
proc groups
    ldr r7,=ACCEPTED-24+16
    movs r6,#1
1:  ldrb r5,[r7]
    cmp r5,#2
    bhi 3f
    strb r5,[r2,r6]
    beq 3f
    cmp r5,#1
    ldrb r5,[r7,#1]
    beq 2f
    strb r5,[r4,r6]
    b 3f
2:  strb r5,[r3,r6]
3:  adds r7,#2
    adds r6,#1
    cmp r6,#5
    bne 1b
    pop {r4-r7,pc}
    .ltorg
#endif

#if SHOE == 3 || SHOE == 4
/* Same GPIO pin writes, modes (including edge), pull, speed and ordered
 * interrupt priorities. The R and WZ carriers use the identical pins. */
.section .pins,"ax"
proc pins
    push {r4-r7,lr}
    sub sp,#20
    ldr r0,=0x40021014
    ldr r1,[r0]
    movs r2,#78
    lsls r2,#16
    orrs r1,r2
    str r1,[r0]
    ldr r1,[r0]
    ldr r6,=0x48000000
    adr r4,values
    movs r5,#(finish-values)/4
    movs r0,#0
    str r0,[sp,#16]
1:  ldrb r0,[r4,#2]
    lsls r0,#10
    adds r0,r6
    ldrh r1,[r4]
    ldrb r2,[r4,#3]
    cmp r2,#2
    bhs 2f
    bl pin_write
    b 3f
2:  str r1,[sp]
    subs r2,#2
    lsls r1,r2,#29
    lsrs r1,#27
    adr r3,modes
    ldr r1,[r3,r1]
    str r1,[sp,#4]
    lsls r1,r2,#27
    lsrs r1,#30
    str r1,[sp,#8]
    lsrs r2,#5
    str r2,[sp,#12]
    mov r1,sp
    bl pin_init
3:  adds r4,#4
    subs r5,#1
    bne 1b
    movs r5,#(9-SHOE)
4:  mov r0,r5
    ldrb r1,[r4]
    movs r2,#0
    bl priority
    mov r0,r5
    bl enable
    adds r4,#1
    adds r5,#1
    cmp r5,#8
    bne 4b
    add sp,#20
    pop {r4-r7,pc}
    .ltorg
    .balign 4
modes:
    .word 0,1,3,0x210000,0x110000
.macro pin port,mask,mode,pull=0,speed=0
    .short \mask
    .byte \port,2+\mode+8*\pull+32*\speed
.endm
values:
#if SHOE==4
    .short 0x6000,2,0x9e60,1,0x200,256,0x2000,0,0x88,257
    pin 2,0x6000,1
    pin 2,0x8000,0,1
    pin 0,0x1405,2
    pin 0,2,4,2
    pin 1,0x2001,0
    pin 1,2,2
    pin 1,4,4,1
    pin 1,0x9e68,1
    pin 1,0x4110,0,1
    pin 0,0x4200,1,0,1
    pin 0,0x8800,3,1,1
    pin 0,0x2000,1
#else
    .short 0x6000,258,0x102,0,0xe23,1,0x90c8,257
    pin 2,0x6000,1
    pin 2,0x8000,0,1
    pin 0,0x205,0,1
    pin 0,0x102,1
    pin 1,0x9e6b,1
    pin 1,4,3,1
    pin 1,0x2000,0
    pin 1,0x4110,0,1
    pin 0,0x400,2
    pin 0,0x9800,3,1
#endif
    pin 5,0x40,0
    pin 5,0x80,2
    pin 1,0x80,1,1
finish:
#if SHOE==4
    .byte 2,0,1
#else
    .byte 0,0
#endif
#endif

/* A module leases a page of authenticated counters above the body's
 * current one. The accepted D0 can be polled repeatedly. Renew only
 * once the module has emitted traffic, or the host moves past its page.
 * The boot path reserves the next unused page before journal compaction.
 * A reply carries the actual page so the body can resume above a module
 * that operated while separated. */
.section .lease,"ax"
proc request
    ldrb r5,[r6,#10]
    cmp r5,#0xb5
    beq 2f
    cmp r5,#0xd3
    beq 2f
    mov r1,r5
    lsrs r1,#5
    cmp r1,#4
    bne 1f
    movs r5,#0x70
    b 2f
1:  cmp r1,#3
    beq 3f
    cmp r5,#0xa5
    beq 4f
    cmp r5,#0xc3
    beq 4f
    movs r5,#0
    b 4f
3:  movs r5,#0x60
4:  strh r5,[r7,#6]
    bx lr
2:  ldrb r1,[r6,#7]
    cmp r1,#128
    blo 6f
    ldrb r1,[r6,#3]
    lsrs r2,r1,#5
    lsls r1,#29
    lsrs r1,#28
    movs r3,#8
    ands r1,r3
    orrs r2,r1
    ldrb r1,[r6,#6]
    lsrs r1,#7
    lsls r1,#4
    orrs r2,r1
    ldrb r1,[r6,#4]
    lsrs r1,#1
    lsls r1,#5
    orrs r2,r1
    adds r2,#1
    ldr r3,=COUNTER
    ldrb r1,[r7,#6]
    lsls r1,#27
    bpl 5f
    ldr r1,[r3]
    lsls r0,r1,#20
    lsrs r1,#12
    cmp r0,#0
    beq 7f
    adds r1,#2
7:  cmp r1,r2
    bls 5f
    mov r2,r1
5:  lsrs r0,r2,#12
    bne 6f
    lsls r0,r2,#12
    str r0,[r3]
    lsrs r1,r5,#4
    lsls r1,#4
    rev16 r2,r2
    orrs r1,r2
    strh r1,[r7,#6]
    subs r5,#16
    movs r0,#0
    bx lr
6:  movs r1,#0xc3
    strh r1,[r7,#6]
    movs r5,#0
    bx lr
    .ltorg

 .section .reply,"ax"
proc reply
    push {r4-r6,lr}
    ldrh r4,[r7,#6]
    lsls r0,r4,#27
    bpl 1f
    movs r5,#15
    ands r5,r4
    mov r1,r5
    movs r0,#0xd3
    bl command
    lsrs r1,r4,#8
    eors r6,r1
    eors r6,r5
    movs r0,#0xd4
    bl command
1:  uxtb r1,r6
    movs r0,#0xd2
    bl command
    pop {r4-r6,pc}

 .section .lease,"ax"
proc reload
    push {r5,lr}
    bl x5_reopen
    ldrh r0,[r4,#22]
    lsls r1,r0,#27
    bpl 1f
    adds r4,#16
    bl x5_record
    subs r4,#16
1:  bl load_settings
    pop {r5,pc}

.section .warm,"ax"
proc scan
    push {r4,lr}
    bl sense
    ldr r0,=DOCKED
    ldrb r0,[r0]
    cmp r0,#0
    bne 1f
    ldr r4,=WORK
    ldrb r1,[r4,#6]
    lsls r1,#27
    bpl 1f
    ldr r1,=COUNTER
    ldr r1,[r1]
    lsls r0,r1,#20
    beq 2f
    bpl 1f
    ldrh r2,[r4,#6]
    rev16 r2,r2
    lsrs r1,#12
    eors r1,r2
    lsls r1,#20
    bne 1f
    adds r2,#1
    rev16 r2,r2
    bl x5_record
    b 1f
2:  ldrb r0,[r4,#2]
    bl x5_channel
    ldrb r0,[r4,#3]
    bl sync
    /* A new page can land outside a receiver's ordinary window. Start
     * its existing two-frame re-acquisition with an isolated fragment.
     * In particular, never send a second release or a dummy test flash. */
    movs r0,#0x50
    movs r1,#0x7b
    movs r2,#0
    bl send
1:  pop {r4,pc}
    .ltorg

#if SHOE == 0 || SHOE == 1 || SHOE == 5
proc short
    push {r4,lr}
    ar_bit r0
    bmi 1f
    bl preload
1:  pop {r4,pc}
    .ltorg
#endif

#if SHOE == 4
/* The two original routines have the same GPIO and SPI sequence. */
.section .pair,"ax"
proc full
    movs r1,#4
    b 1f
proc fire
    movs r1,#2
1:  push {r4-r6,lr}
    movs r4,#1
    ldr r5,=0x48000800
    lsls r4,#13
    str r4,[r5,#40]
    movs r6,#50
    muls r6,r1
    adds r6,#200
    adds r6,#200
    ldr r0,=0x200002d7
    bl x5_fifo
    movs r0,#0x35
    bl strobe
    /* 500 or 600 us as on the original two profiles. */
    mov r0,r6
    bl x5_wait
    movs r0,#0x3b
    bl strobe
    str r4,[r5,#24]
    pop {r4-r6,pc}
    .ltorg
#endif
