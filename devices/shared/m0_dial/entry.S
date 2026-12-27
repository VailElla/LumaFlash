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
