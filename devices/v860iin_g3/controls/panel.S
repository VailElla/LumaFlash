/* V860II-N V2.0 (G3 only). The packer pins every displaced call.
 * The first new instruction follows the fixed 80,736-byte application.
 * Keep the shared dial module immediately after these routines. */
.equ panel_start, 0x08016b60
.syntax unified
.cpu cortex-m0
.thumb
.equ state,    0x200000f0   /* prefs, original slot, saved energy, saved profile */
.equ idx,      0x20000430
.equ record,   0x20000f9c
.equ profile,  0x200004a0
.equ backup,   0x200010bf
.equ energy,   0x20000456
.equ role,     0x20000431
.equ power,    0x2000040d
.equ group,    0x20000434
.equ frame,    0x20000501
.equ pin_busy, 0x2000047a
.equ shot,     0x20000455
.equ modes,    0x20000402
.equ enabled,  0x20000445

.macro func name
.global \name
.thumb_func
\name:
.endm

/* Original pages and focus rectangle draw as usual. Page four has no
 * stock items. Only fill the unused row on page three and the new page. */
func render
    push {r3-r7,lr}
    ldr r0, =idx
    ldrb r0, [r0]
    cmp r0, #8
    blo painted
    ldr r4, =state
    ldrb r4, [r4]
    cmp r0, #12
    bhs receiver
    movs r6, #3
    adr r5, txt_tx
    bl pair
    b painted
receiver:
    movs r6, #9
    adr r5, txt_rx
    lsrs r4, #1
    bl pair
    adr r0, compiled
    ldrb r0, [r0]
    cmp r0, #15
    bne short_menu
    movs r6, #7
    adr r5, txt_low
    lsrs r4, #1
    bl pair
    movs r6, #5
    b pin_row
short_menu:
    movs r6, #7
pin_row:
    ldr r4, =state
    ldrb r4, [r4]
    lsrs r4, #3
    adr r5, txt_pin
    bl pair
    subs r6, #2
    lsrs r4, #1
    adr r5, txt_opt
    bl pair
painted:
    ldr r1, [sp,#24]
    movs r2, #8
    pop {r3-r7,pc}

pair:
    push {r3,lr}
    movs r7, #138
    bl word
    lsls r0, r4, #31
    beq 1f
    adds r5, #3
1:  movs r7, #61
    bl word
    pop {r3,pc}

word:
    push {r4,lr}
    movs r4, #3
1:  ldrb r2, [r5]
    cmp r2, #32
    beq 2f
    cmp r2, #87
    beq custom
    cmp r2, #88
    beq custom
    subs r2, #55
    mov r0, r6
    mov r1, r7
    bl render + (0x080064c4 - panel_start)
    b 2f
custom:
    /* W carries stray pixels in this ROM. Use two clean glyphs for
       the new labels only, before the native focus inversion. */
    adr r3, glyphs
    cmp r2, #87
    beq 3f
    adds r3, #14
3:  movs r0, #160
    muls r0, r6
    ldr r1, =0x200007e4
    adds r0, r1
    adds r0, r7
    mov r1, r0
    subs r1, #160
    movs r2, #7
    push {r4, r5}
4:  ldrh r4, [r3]
    lsrs r5, r4, #8
    strb r5, [r0]
    strb r4, [r1]
    subs r0, #1
    subs r1, #1
    adds r3, #2
    subs r2, #1
    bne 4b
    pop {r4,r5}
2:  adds r5, #1
    subs r7, #7
    subs r4, #1
    bne 1b
    pop {r4,pc}

.balign 4
glyphs: .hword 0xfc0, 0xf8, 0x30, 0x3e0, 0x30, 0xf8, 0xfc0, 0xc18, 0xe38, 0x3e0, 0x3e0, 0xe38, 0xc18, 0x0
txt_tx: .ascii "TX STDLIN"
.balign 4
txt_rx: .ascii "RX AUTSTD"
.balign 4
txt_low: .ascii "LOWOFFON "
.balign 4
txt_pin: .ascii "PINOFFON "
.balign 4
txt_opt: .ascii "OPTOFFON "
.balign 4
.ltorg

func dec
    ldrb r1, [r0]
    cmp r1, #11
    bhs toggle
    ldr r3, =0x0800f2c9
    bx r3
func inc
    cmp r1, #11
    bhs toggle
    ldr r3, =0x0800f2d3
    bx r3
toggle:
    subs r1, #11
    movs r3, #1
    lsls r3, r1
    adr r0, compiled
    ldrb r0, [r0]
    /* A build without LOW puts PIN directly after RX. */
    cmp r0, #11
    bne 1f
    cmp r3, #4
    blo 1f
    lsls r3, #1
1:  cmp r3, #16
    beq 2f
    tst r3, r0
    beq edited
2:  ldr r4, =state
    ldrb r2, [r4]
    eors r2, r3
    strb r2, [r4]
    cmp r3, #4
    bne 3f
    tst r2, r3
    bne edited
    /* Keep the local head and the TTL rows unchanged. Both the
       displayed level and its whole-stop base use six ticks per EV. */
    ldr r0, =role
    ldrb r1, [r0]
    cmp r1, #3
    bne edited
    subs r0, #47  /* role - 47 = mode array at 0x20000402 */
    movs r1, #3
1:  ldrb r2, [r0,r1]
    cmp r2, #1
    bne 2f
    adds r3, r0, r1
    ldrb r2, [r3,#11]
    subs r2, #43
    cmp r2, #17
    bhi 2f
    movs r2, #42
    strb r2, [r3,#11]
    strb r2, [r3,#15]
2:  subs r1, #1
    bne 1b
    b edited
3:  cmp r3, #2
    bne edited
    movs r2, #0
    strb r2, [r4,#4]
    bl restore
edited:
    pop {r3-r7,pc}

/* The native packer consumes r0 and r1 again after returning. Leave
 * record byte 59 to SHT and byte 55 to the existing KEY menu. */
func save
    push {r4,lr}
    bl render + (0x0800f2e8 - panel_start)
    ldr r3, =state
    ldrb r3, [r3]
    /* A distinct tag prevents an old record from enabling OPT. */
    movs r2, #0x39
    cmp r3, #16
    bhs 1f
    movs r2, #0xa7
    cmp r3, #8
    blo 1f
    movs r2, #0x58
1:  strb r2, [r1]
    strb r3, [r1,#1]
    mvns r3, r3
    strb r3, [r1,#2]
    pop {r4,pc}

func load
    push {r4,lr}
    ldr r4, =state
    movs r2, #0
    str r2, [r4]
    str r2, [r4,#4]
    ldr r1, =backup
    strb r2, [r1]
    bl render + (0x0800f2f2 - panel_start)
    ldr r1, =record
    ldrb r3, [r1]
    ldrb r2, [r1,#1]
    cmp r2, #31
    bhi 1f
    cmp r2, #16
    blo 4f
    cmp r3, #0x39
    bne 1f
    b 3f
4:  cmp r2, #8
    bhs 2f
    cmp r3, #0xa7
    bne 1f
    b 3f
2:  cmp r3, #0x58
    bne 1f
3:
    ldrb r3, [r1,#2]
    eors r3, r2
    cmp r3, #255
    bne 1f
    adr r3, compiled
    ldrb r3, [r3]
    adds r3, #16
    ands r2, r3
    strb r2, [r4]
1:  pop {r4,pc}

func reset
    ldr r0, =0x0800f309
    b clear_common
func clear
    ldr r0, =0x0800f317
clear_common:
    push {r0,lr}
    bl restore
    ldr r2, =state
    movs r1, #0
    str r1, [r2]
    str r1, [r2,#4]
    pop {r0,r1}
    mov lr, r1
    bx r0


/* Restore a temporary E5 assignment at its original slot, even if the
 * receive address has moved. Profile 1 is a valid saved profile. */
restore:
    ldr r0, =state
    ldrb r1, [r0,#1]
    cmp r1, #1
    blo 1f
    cmp r1, #5
    bhi 1f
    ldr r2, =energy
    ldrb r3, [r0,#2]
    strb r3, [r2,r1]
    ldr r2, =profile
    ldrb r3, [r0,#3]
    strb r3, [r2]
1:  movs r1, #0
    strb r1, [r0,#1]
    ldr r2, =backup
    strb r1, [r2]
    bx lr

func receive
    /* +4 is reset with the option state and excluded from the record.
       Record only a directed E5 that passed the local slot check. */
    ldr r3, =state
    cmp r1, #0xb3
    beq boundary
    cmp r1, #0xb4
    beq boundary
    cmp r1, #0xe5
    beq direct
    cmp r1, #0xb9
    beq fallback
    cmp r1, #0xc0
    bne check_manual
    /* The S HSS trailer updates the profile, not the just-read E5. */
    strb r2, [r3,#3]
    cmp r2, #1
    beq dispatch
boundary:
    strb r1, [r3,#4]
    b dispatch
fallback:
    ldrb r3, [r3,#4]
    subs r3, #1
    cmp r3, r0
    beq ignore
    b ordinary
check_manual:
    cmp r1, #0xbc
    beq manual
    cmp r1, #0xbd
    bne dispatch
manual:
    /* 101..130 are valid low requests, saturated by the existing
       bounded decoder. BC FE falls back to full without overdrive. */
    cmp r2, #130
    bls dispatch
    cmp r2, #254
    bne invalid
    cmp r1, #0xbc
    bne invalid
    movs r2, #0
    b dispatch
invalid:
    movs r2, #255
    b dispatch
ordinary:
    push {r0-r2,lr}
    bl restore
    pop {r0-r3}
    mov lr, r3
    b dispatch
direct:
    cmp r0, #80
    beq ignore
    ldr r4, =state
    ldrb r3, [r4]
    lsls r3, #30
    bmi ignore
    ldr r5, =group
    ldrb r5, [r5]
    cmp r5, #1
    blo ignore
    cmp r5, #5
    bhi ignore
    ldrb r3, [r4,#4]
    cmp r3, #0xb3
    bne 1f
    adds r3, r0, #1
    strb r3, [r4,#4]
1:  ldrb r3, [r4,#1]
    cmp r3, r5
    beq dispatch
    push {r0-r2,lr}
    bl restore
    pop {r0-r3}
    mov lr, r3
    strb r5, [r4,#1]
    ldr r3, =energy
    ldrb r3, [r3,r5]
    strb r3, [r4,#2]
    ldr r3, =profile
    ldrb r3, [r3]
    strb r3, [r4,#3]
dispatch:
    ldr r3, =0x08006921
    bx r3
ignore:
    pop {r3-r7,pc}

func wire
    ldr r3, =state
    ldrb r3, [r3]
    cmp r1, #0xe0
    blo check_m
    cmp r1, #0xe6
    bhi send
    lsls r3, #31
    bne send
    bx lr
check_m:
    cmp r1, #0xbc
    beq single
    cmp r1, #0xbd
    bne send
    cmp r2, #100
    bhi off
    b 1f
single:
    cmp r2, #130
    bhi off
    lsls r3, #29
    bpl 1f
    movs r3, #100
    b 2f
1:  movs r3, #70
2:  cmp r2, r3
    bls send
    mov r2, r3
    b modify
off:
    movs r2, #255
modify:
    ldr r3, =frame
    strb r2, [r3,#3]
send:
    ldr r3, =0x080121a5
    bx r3

func dim
    cmp r3, #3
    bne dim_old
    cmp r4, #0
    beq dim_old
    ldr r0, =state
    ldrb r0, [r0]
    lsls r0, #29
    bmi dim_old
    movs r0, #255
    strb r0, [r5,r4]
    strb r0, [r2,r4]
    bx lr
dim_old:
    ldr r0, =0x0800f227
    bx r0

func bright
    cmp r6, #0
    beq bright_old
    ldr r0, =role
    ldrb r0, [r0]
    cmp r0, #3
    bne bright_old
    ldr r0, =state
    ldrb r0, [r0]
    lsls r0, #29
    bmi bright_old
    cmp r7, #42
    bls bright_old
    movs r0, #42
    strb r0, [r5,r6]
    strb r0, [r2,r6]
    bx lr
bright_old:
    ldr r0, =0x0800f243
    bx r0
.balign 4

.global compiled
compiled: .word 15

/* PORTC0. Keep the factory PC0 level check. In manual mode do not
 * enter the stale digital fork or the multi-strobe preparation. */
func pin
    ldr r0, =pin_busy
    ldrb r0, [r0]
    cmp r0, #0
    bne native
    ldr r1, =state
    ldrb r2, [r1]
    lsls r2, #28
    bpl native
    ldrb r2, [r1,#12] /* SHT */
    cmp r2, #0
    bne block
    /* Walk between the nearby fields without three more pool words. */
    ldr r2, =pin_busy
    ldrb r0, [r2,#10]
    cmp r0, #0
    bne block
    subs r2, #(pin_busy - shot)
    ldrb r0, [r2]
    subs r0, #8
    lsls r0, #28
    beq block
    subs r2, #(shot - modes)
    ldrb r0, [r2]
    movs r3, #19
    ands r0, r3
    cmp r0, #1
    bne block
    ldr r3, =role
    ldrb r3, [r3]
    cmp r3, #0
    beq check_head
    cmp r3, #3
    bne block
    /* TX role 3 in r3 also counts down the three remote rows. */
    movs r0, #0
    push {r4,r5}
    mov r4, r2
    adds r4, #(enabled - modes)
1:  ldrb r5, [r4,r3]
    cmp r5, #0
    beq 2f
    ldrb r5, [r2,r3]
    cmp r5, #1
    bne bad_mode
    movs r5, #2
    orrs r0, r5
2:  subs r3, #1
    bne 1b
    ldrb r3, [r4]
    pop {r4,r5}
    cmp r3, #1
    bne selected
    adds r0, #1
check_head:
    ldrb r2, [r2,#11]
    cmp r2, #255
    bne selected
    subs r0, #1
selected:
    cmp r0, #0
    beq block
    strb r0, [r1,#5]
    ldr r4, =0x48000800
    ldr r0, =0x08008325
    bx r0
bad_mode:
    pop {r4,r5}
block:
    movs r0, #1
native:
    bx lr

func fire
    ldr r0, =state
    ldrb r1, [r0]
    lsls r1, #28
    bmi single_input
    ldr r0, =0x08008a29
    bx r0
single_input:
    push {r4-r6,lr}
    ldr r1, =role
    ldrb r2, [r1,#27]
    cmp r2, #1
    bne finished
    ldr r1, =pin_busy
    ldrb r1, [r1,#13]
    cmp r1, #0
    bne finished
    ldr r1, =0x2000060c
    ldr r1, [r1]
    ldrb r3, [r0,#6]
    cmp r3, #1
    bne fresh
    ldr r3, [r0,#8]
    subs r3, r1, r3
    cmp r3, #4
    blo finished
fresh:
    strb r2, [r0,#6]
    str r1, [r0,#8]
    ldrb r4, [r0,#5]
    lsls r1, r4, #30
    bpl 1f
    movs r0, #9
    bl render + (0x0800e6dc - panel_start)
1:  lsls r4, #31
    bpl finished
    /* Calculate from the local power, never the highlighted remote row. */
    ldr r4, =role
    ldrb r5, [r4,#14]
    movs r0, #0
    strb r0, [r4,#14]
    bl render + (0x08008798 - panel_start)
    strb r5, [r4,#14]
    bl render + (0x0800ccb4 - panel_start)
finished:
    pop {r4-r6,pc}

func front
    ldr r3, =0x080108a9
    b prepare
func high
    ldr r3, =0x08010be5
prepare:
    ldr r1, =state
    ldrb r1, [r1]
    lsls r1, #28
    bpl 1f
    bx lr
1:  push {r4-r6,lr}
    ldr r4, =0xe000e180
    ldr r5, [r4]
    movs r6, #32
    ands r5, r6
    str r6, [r4]
    dsb
    isb
    blx r3
    subs r4, #128
    str r5, [r4]
    pop {r4-r6,pc}
.balign 4
.ltorg

/* Replaces ADDS and UXTB at 0x0801242e. The stock handler stores r2,
 * wraps RX to local and runs its normal role-change side effects. */
func optical_cycle
    push {r3}
    ldr r3, =state
    strb r0, [r3,#7]
    pop {r3}
    adds r2, #1
    uxtb r2, r2
    cmp r2, #2
    bhi 1f
    push {r3}
    ldr r3, =state
    ldrb r3, [r3]
    lsls r3, #27
    pop {r3}
    bpl 1f
    movs r2, #3
1:  bx lr
.balign 4
.ltorg

#include "groups.S"
