/* Intercept only added rows. Leave the original prologue, menu title,
 * cursor wrap and editor checks in place, including the two different
 * caller frames. Forward native rows with the original call registers. */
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
.macro handle name, action
entry \name
    push {r0-r4,lr}
    movs r0,#\action
    bl dial_entry
    cmp r0,#0
    bne 1f
    ldr r4,old_\name
    mov r12,r4
    ldr r4,[sp,#20]
    mov lr,r4
    pop {r0-r4}
    add sp,#4
    bx r12
1:
#ifdef V860_G3
.if \action == 3
    ldr r2,[sp,#20]
    mov lr,r2
.endif
#endif
    add sp,#24
.if \action == 3
#ifdef V860_G3
    /* The bottom-up display inverts and frames the row after the call. */
    subs r1,r0,#1
    movs r2,#8
    bx lr
#elif defined(SEGMENTS)
    pop {r4-r6,pc}
#else
    add sp,#44
    pop {r4-r7,pc}
#endif
.else
    pop {r3-r7,pc}
.endif
.endm

handle inc,1
handle dec,2
handle menu,3
#if defined(V860_G3) || defined(SEGMENTS)
entry clear
    push {r0-r4,lr}
    bl wipe
    ldr r4,old_clear
    mov r12,r4
    ldr r4,[sp,#20]
    mov lr,r4
    pop {r0-r4}
    add sp,#4
    bx r12
.balign 4
.global old_clear
old_clear: .word 0
#endif
entry binding
    adr r0,profile
    bx lr
.balign 4
.global old_inc,old_dec,old_menu
old_inc: .word 0
old_dec: .word 0
old_menu: .word 0
.global profile
profile: .space 128
#ifndef SEGMENTS
.global radio_profile
radio_profile: .space 40
.global meter_profile
meter_profile: .space 8
/* Pass the completed A9 buffer to the common meter. Restore arguments
 * before tail-calling the original transmitter. */
entry meter_wire
    push {r0-r4,lr}
    bl meter_sample
    ldr r4,old_wire
    mov r12,r4
    ldr r4,[sp,#20]
    mov lr,r4
    pop {r0-r4}
    add sp,#4
    bx r12
.macro finish name
entry meter_\name
    push {r4,lr}
    ldr r4,old_\name
    blx r4
    push {r0,r1}
    bl meter_commit
    pop {r0,r1}
    pop {r4,pc}
.endm
finish normal
finish fast
.balign 4
.global old_wire,old_normal,old_fast
old_wire: .word 0
old_normal: .word 0
old_fast: .word 0
#endif
#ifdef LOCAL_PULSE
/* The foreground task has already run its normal stop checks. Continue
 * with the two displaced instructions or return from its original frame. */
entry lamp_poll
    push {r3,lr}
    bl pulse_tick
    cmp r0,#0
    beq 1f
    add sp,#8
    pop {r3-r7,pc}
1:  ldr r0,lamp_profile
    movs r7,#1
    pop {r3,pc}

/* The selected calls precede the gate, once per accepted local exposure.
 * Preserve the original GPIO arguments, LR and interrupt state. */
entry lamp_release
    push {r0-r4,lr}
    bl pulse_fire
    ldr r4,lamp_gpio
    mov r12,r4
    ldr r4,[sp,#20]
    mov lr,r4
    pop {r0-r4}
    add sp,#4
    bx r12

entry lamp_binding
    adr r0,lamp_profile
    bx lr
.balign 4
.global lamp_gpio,lamp_profile
lamp_gpio: .word 0
lamp_profile: .space 48
#endif
