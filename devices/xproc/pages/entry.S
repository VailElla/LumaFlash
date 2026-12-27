/* All callers except the foreground service still enter their original
 * handlers with the same live registers and link address. */
.syntax unified
.cpu cortex-m0
.thumb
.section .text.panel,"ax",%progbits
.balign 4
.macro entry name
.global \name
.thumb_func
\name:
.endm
.macro wordslot name
.global \name
\name: .word 0
.endm
entry highlight
    push {r1-r7,lr}
    adr r1,columns
    bl highlight_rows
    pop {r1-r7,pc}

.macro hook name, action, slot
entry \name
    push {r0-r4,lr}
    movs r1,#\action
    ldr r4,\slot
    b dispatch
.endm
hook edit_up,1,old_up
hook edit_down,2,old_down
hook render,3,old_menu
hook reset,7,old_reset
hook factory,6,old_factory
hook session,6,old_session
entry poll
    push {r4,lr}
    ldr r3,old_tick
    blx r3
    adr r0,profile
    movs r1,#4
    ldr r3,service
    blx r3
    pop {r4,pc}
dispatch:
    adr r0,profile
    cmp r1,#6
    bhs invoke
    ldr r2,[r0,#4]
    ldrb r2,[r2]
    movs r3,#72
    ldrb r3,[r0,r3]
    cmp r2,r3
    blo previous
    cmp r1,#3
    bne invoke
    movs r4,#0
invoke:
    ldr r3,service
    blx r3
    cmp r4,#0
    bne previous
    pop {r0-r4,pc}
previous:
    mov ip,r4
    ldr r4,[sp,#20]
    mov lr,r4
    pop {r0-r4}
    add sp,#4
    bx ip
.balign 4
wordslot old_up
wordslot old_down
wordslot old_menu
wordslot old_reset
wordslot old_factory
wordslot old_session
wordslot old_tick
wordslot service
.global columns
columns: .space 24
.global profile
profile: .space 188
