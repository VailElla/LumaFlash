/* Shared G3 radio group selector. Never use a wire address as an array
 * index. The old bank keeps its native rows. Additional addresses reuse
 * the last working row. A tagged ordinal lives in the old group byte on
 * flash only, and is decoded before the first indexed load on boot. */
.syntax unified
.cpu cortex-m0
.thumb
#ifdef AD600
.macro func name
.global \name
.thumb_func
\name:
.endm
.equ group, 0x2000011f
.equ role, 0x2000011e
.equ extension, 0x20000cfc  /* between lamp scratch and mode state at d00 */
.equ last, 5
.equ wireless, 1
.equ draw_group, 0x08005121
.equ digits, 0x0800e517
.equ screen, 0x20000378
.equ stride, 128
.equ border, 0x08005145
#else
.equ extension, state+7
.equ last, 3
.equ wireless, 4
.equ draw_group, 0x08005ee1
.equ digits, 0x08014f1d
.equ screen, 0x200007e4
.equ stride, 160
.equ border, 0x08005f05
#endif

/* r3 = native slot -> ordinal 1..16. Only r1 is clobbered. */
ordinal:
    cmp r3, #last
    bne 1f
    ldr r1, =extension
    ldrb r1, [r1]
    subs r1, #0x80+last+1
    cmp r1, #15-last
    bhi 1f
    adds r1, #last+1
    mov r3, r1
1:  bx lr

/* The caller has already accepted ALL and (on the V860) saved the
 * physical index on its stack. Return NZCV for the native BNE. */
func address
    push {r1,lr}
    bl ordinal
    adds r3, #9
    lsls r3, #28
    lsrs r3, #28
    cmp r0, r3
    pop {r1,pc}

func group_next
    movs r2, #1
    b turn_group
#ifndef AD600
func group_prev
    movs r2, #0
#endif
turn_group:
    push {r0-r4,lr}
    ldr r4, =group
    ldrb r3, [r4]
    ldr r1, =role
    ldrb r1, [r1]
    cmp r1, #wireless
    bne optical
    bl ordinal
    movs r1, #16
    b adjust
optical:
    movs r1, #3
adjust:
    cmp r2, #0
    beq reverse
    adds r3, #1
    cmp r3, r1
    bls select
    movs r3, #1
    b select
reverse:
    subs r3, #1
    bne select
    mov r3, r1
select:
    movs r2, #0
    cmp r3, #last
    bls store
    mov r2, r3
    adds r2, #128
    movs r3, #last
store:
    ldr r1, =extension
    strb r2, [r1]
    strb r3, [r4]
    pop {r0-r4,pc}

func group_draw
    push {r1,lr}
    mov r3, r2
    bl ordinal
    mov r2, r3
    pop {r1,r3}
    mov lr, r3
    cmp r2, #6
    bhi numeric
    ldr r3, =draw_group
    bx r3
numeric:
    /* Both original frame tails use r4/r5 in opposite order. */
    push {r4-r6,lr}
#ifdef AD600
    mov r4, r0
    mov r5, r1
#else
    mov r5, r0
    mov r4, r1
#endif
    subs r2, #7
    /* Align the native digit to the group frame, not the taller
     * exposure baseline. Both images have the same 5x7 glyphs. */
    movs r3, #stride
    muls r0, r3
    adds r0, r1
    ldr r3, =screen-1
    adds r0, r3
    movs r3, #9
    muls r2, r3
    ldr r1, =digits
    adds r1, r2
    ldrb r6, [r1]
    push {r4}
column:
    ldrb r2, [r1,#1]
    lsls r2, #2
    adds r1, #1
    lsrs r3, r2, #8
    ldrb r4, [r0]
    orrs r3, r4
    strb r3, [r0]
    subs r0, #stride
    ldrb r3, [r0]
    orrs r3, r2
    strb r3, [r0]
    adds r0, #stride-1
    subs r6, #1
    bne column
    pop {r4}
    ldr r3, =border
    bx r3

func group_pack
#ifdef AD600
    movs r2, #0
    strh r2, [r1,#2]
    ldr r1, [r1]
    str r1, [r0,#40]
#endif
    push {r1,lr}
    ldr r3, =group
    ldrb r3, [r3]
    bl ordinal
    mov r2, r3
    cmp r2, #last
    bls 1f
    adds r2, #128
1:
#ifdef AD600
    strb r2, [r0,#9]
#endif
    pop {r1,pc}

func group_unpack
#ifdef AD600
    ldrb r2, [r0,#1]
#else
    ldrb r2, [r0,#3]
#endif
    ldr r3, =extension
    cmp r2, #0x80+last
    bls legacy
    cmp r2, #0x90
    bhi legacy
    strb r2, [r3]
    movs r2, #last
    b decoded
legacy:
    push {r1}
    movs r1, #0
    strb r1, [r3]
    pop {r1}
    cmp r2, #last
    bls decoded
    movs r2, #1
decoded:
    ldr r3, =group
#ifndef AD600
    strb r2, [r3]
    ldr r2, [r1,#12]
    str r2, [r0]
#endif
    bx lr
#ifdef AD600
func group_reset
    ldr r1, =extension
    strb r0, [r1]
    ldr r1, =group
    strb r2, [r1]
    bx lr
#else
func group_inc
    bl group_next
    ldr r0, =0x0800c2c9
    bx r0
#endif
.balign 4
.ltorg
