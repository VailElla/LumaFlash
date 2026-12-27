/* Seven-segment controls for the two 350-C layouts. Keep the original LCD
 * routines, EEPROM byte access, and foreground timing outside these rows.
 * The positive FEC steps (3,5,8) are distinct from manual power (2,5,8). */
.syntax unified
.cpu cortex-m0
.thumb
#ifdef V350
.equ K,0x2000004a
.equ G,0x2000007a
#else
.equ K,0x2000002c
.equ G,0x2000005e
#endif
.macro fn name
.section .text.\name,"ax"
.balign 4
.global \name
.thumb_func
\name:
.endm

/* Zoom, including the pull-out diffuser, auto detection and leading 1. */
fn zoom
    push {r4-r6,lr}
    ldr r4,=K
    ldrb r5,[r4,#12]
    ldrb r6,[r4,#14]
    ldrb r0,[r4,#17]
    cmp r0,#1
    bne 1f
    subs r4,#27
    ldrb r0,[r4]
    cmp r0,#1
    bne 5f
1:  lsrs r0,r5,#4
    orrs r0,r6
    bne 2f
    movs r0,#24
    movs r4,#19
    b 4f
2:  movs r0,#1
    movs r4,#4
    cmp r6,#1
    beq 4f
    movs r2,#15
    ands r2,r5
    adr r1,zoom_mm
    ldrb r4,[r1,r2]
    cmp r2,#7
    bne 3f
    movs r0,#0
    movs r1,#25
    bl dot
3:  lsrs r0,r4,#4
    movs r1,#15
    ands r4,r1
4:  movs r1,#25
    bl digit
    movs r0,r4
    movs r1,#23
    bl digit
5:  lsrs r0,r5,#4
    cmp r0,#1
    beq 6f
    cmp r6,#1
    bne 7f
6:  movs r0,#0
    movs r1,#4
    bl dot
7:  movs r0,#0
    movs r1,#23
    bl dot
    movs r0,#0
    movs r1,#8
    bl dot
    pop {r4-r6,pc}
.balign 4
zoom_mm:
    .byte 0,0x24,0x28,0x35,0x50,0x70,0x80,0x05
    .space 8
.ltorg

fn find
    adr r1,ev
    movs r2,#0
1:  ldrb r3,[r1,r2]
    cmp r3,r0
    beq 2f
    adds r2,#1
    cmp r2,#19
    blo 1b
    movs r2,#255
2:  mov r0,r2
    bx lr
.balign 4
.global ev
ev:
    .byte 232,235,237,240,243,245,248,251,253,0,3,5,8,11,13,16,19,21,24
.balign 2

fn fec
    push {r4-r6,lr}
    ldr r5,=K
    movs r0,#0
    strb r0,[r5,#21]
    strb r0,[r5,#22]
    ldrb r6,[r5,#26]
    ldrb r4,[r5,#20]
    cmp r6,#0
    beq 1f
    ldrb r0,[r5,#27]
    ldr r1,=G+20
    ldrb r4,[r1,r0]
1:  mov r0,r4
    bl find
    cmp r0,#255
    bne 2f
    movs r4,#0
2:  ldr r1,=G+39
    movs r0,#0
    cmp r6,#3
    beq 3f
    mov r0,r4
3:  strb r0,[r1]
    movs r0,#0
    strb r0,[r1,#1]
    ldrb r0,[r5,#17]
    cmp r0,#6
    bne 4f
    subs r5,#27
    ldrb r0,[r5]
    cmp r0,#0
    beq 7f
    cmp r4,#0
    beq 5f
4:  cmp r4,#0
    beq 7f
    movs r0,#0
    movs r1,#21
    bl dot
    sxtb r4,r4
    cmp r4,#0
    bgt 5f
    rsbs r4,r4,#0
    movs r0,#0
    movs r1,#19
    bl dot
5:  lsrs r0,r4,#3
    movs r1,#17
    bl digit
    movs r5,#7
    ands r4,r5
    beq 7f
    movs r0,#0
    movs r1,#17
    bl dot
    cmp r4,#3
    bne 6f
    movs r5,#3
6:  movs r0,r5
    movs r1,#15
    bl digit
7:  pop {r4-r6,pc}
.ltorg

/* All repeated power fractions are shown at positions 21 and 19.
 * Preserve the caller's leading-digit flag on a blinking or blank row. */
fn multi
    push {r4-r6,lr}
    mov r6,r4
    ldr r5,=K
    ldrb r4,[r5,#17]
    subs r5,#27
    cmp r4,#5
    bne 1f
    ldrb r0,[r5]
    cmp r0,#1
    bne 5f
1:  ldr r0,=K
    ldrb r1,[r0,#27]
    ldr r0,=G+15
    adds r0,r1
    ldrb r1,[r0]
    cmp r1,#255
    bne 2f
    movs r0,#18
    movs r1,#21
    bl digit
    movs r0,#18
    movs r1,#19
    bl digit
    movs r0,#3
    movs r1,#3
    bl dot
    b 5f
2:  subs r2,r1,#0
    subs r2,#16
    cmp r2,#40
    bhi 3f
    lsls r2,r1,#29
    beq 4f
3:  movs r1,#56
    strb r1,[r0]
4:  lsrs r6,r1,#3
    movs r0,#1
    movs r1,#3
    bl dot
    cmp r6,#7
    bne 6f
    movs r0,#0
    movs r1,#3
    bl dot
6:  adr r1,fractions
    lsls r6,r6,#1
    subs r6,#4
    adds r6,r1
    ldrb r0,[r6]
    movs r1,#21
    bl digit
    ldrb r0,[r6,#1]
    movs r1,#19
    bl digit
5:  movs r5,#11
7:  movs r0,#0
    movs r1,r5
    bl dot
    ldr r0,=K
    cmp r5,#11
    bne 8f
    ldrb r2,[r0,#1]
    cmp r4,#3
    b 9f
8:  ldrb r2,[r0]
    cmp r4,#4
9:  bne 10f
    subs r0,#27
    ldrb r0,[r0]
    cmp r0,#1
    bne 17f
10: movs r0,#0
    cmp r5,#15
    bne 11f
    cmp r2,#0
    bne 11f
    movs r0,#18
    movs r2,#18
    b 14f
11: cmp r2,#10
    blo 12f
    adds r0,#1
    subs r2,#10
    b 11b
12: cmp r0,#0
    bne 14f
    cmp r6,#0
    bne 16f
    movs r0,#16
14: push {r2,r3}
    adds r1,r5,#2
    bl digit
    pop {r2,r3}
16: movs r0,r2
    movs r1,r5
    bl digit
17: adds r5,#4
    cmp r5,#15
    bls 7b
    pop {r4-r6,pc}
.balign 4
fractions:
    .byte 4,16,8,16,1,6,3,2,6,4,2,8
.ltorg


/* r4 already points to K, r2 is the native editing position. Both exits
 * return to the corresponding repeat-delay update in the physical ISR. */
.macro turn section,clock,remote,local,done
fn \section
    movs r5,#\clock
    bl wheel
    cmp r0,#255
    bne 1f
    b \done
1:  ldr r7,=G+5
    movs r1,#\clock
    cmp r0,#8
    bhs 2f
    b \remote
2:  subs r0,#8
    b \local
.ltorg
.endm
turn clockwise,1,ku_m,ku_l,ku_done
turn reverse,0,kd_m,kd_l,kd_done

fn wheel
    cmp r2,#0
    bne 1f
    b group_dial
1:  cmp r2,#1
    bne 2f
    ldrb r0,[r4,#29]
    cmp r0,#1
    beq finish
    ldrb r0,[r4,#12]
    cmp r5,#0
    beq z_down
    adds r0,#1
    uxtb r0,r0
    cmp r0,#16
    bhi z_limit
    beq z_min
    cmp r0,#0
    beq z_store
z_min:
    movs r0,#17
z_limit:
    cmp r0,#23
    bls z_store
    movs r0,#23
    b z_store
z_down:
    cmp r0,#16
    blo finish
    cmp r0,#17
    bne z_step
    ldrb r0,[r4,#13]
    b z_store
z_step:
    subs r0,#1
    cmp r0,#17
    blo z_min
z_store:
    strb r0,[r4,#12]
    b finish
2:  cmp r2,#3
    beq train
    cmp r2,#4
    bne 3f
train:
    movs r3,#4
    subs r3,r2
    ldrb r0,[r4,r3]
    cmp r5,#0
    beq train_down
    adds r0,#1
    cmp r0,#20
    bls train_store
    adds r0,#4
    cmp r0,#54
    bls train_store
    adds r0,#5
    uxtb r0,r0
    cmp r0,#90
    bls train_store
    movs r0,#90
    b train_store
train_down:
    cmp r0,#1
    bhi 4f
    movs r0,#1
    b train_store
4:  cmp r3,#0
    bne 5f
    cmp r0,#99
    bne 5f
    adds r0,#1
5:  subs r0,#1
    cmp r0,#19
    bls train_store
    subs r0,#4
    cmp r0,#45
    bls train_store
    subs r0,#5
train_store:
    strb r0,[r4,r3]
finish:
    movs r0,#255
    bx lr
3:  cmp r2,#6
    beq adjust_ev
    cmp r2,#7
    beq adjust_ev
    cmp r2,#8
    beq change_role
    cmp r2,#10
    bne 6f
    ldrb r0,[r6,#3]
    cmp r5,#0
    beq 7f
    adds r0,#1
    b 8f
7:  cmp r0,#15
    bhi 8f
    subs r0,#1
    bhs 9f
    movs r0,#15
8:  cmp r0,#15
    bls 9f
    movs r0,#0
9:  strb r0,[r6,#3]
    b finish
6:  cmp r2,#11
    bne finish
    strb r5,[r4,#2]
    b finish
change_role:
    ldrb r1,[r4,#26]
    movs r0,#0
    cmp r5,#0
    beq 1f
    cmp r1,#0
    beq 2f
    cmp r1,#3
    beq 3f
    b 4f
1:  cmp r1,#0
    beq 3f
    cmp r1,#4
    bne 4f
2:  movs r0,#3
    b 4f
3:  movs r0,#4
4:  strb r0,[r4,#26]
    movs r0,#0
    strb r0,[r4,#27]
    ldrb r0,[r4,#11]
    movs r1,#3
    bics r0,r1
    strb r0,[r4,#11]
    push {r4,lr}
    bl role_changed
    movs r0,#255
    pop {r4,pc}

adjust_ev:
    push {r4,r6,r7,lr}
    subs r6,r2,#6
    mov r7,r4
    adds r7,#20
    cmp r6,#0
    beq 1f
    adds r7,#1
    movs r0,#1
    eors r5,r0
    b 2f
1:  ldrb r0,[r4,#26]
    cmp r0,#1
    beq 3f
    cmp r0,#3
    bne 2f
3:  ldrb r0,[r4,#27]
    cmp r0,#3
    bhs 2f
    ldr r7,=G+20
    adds r7,r0
2:  ldrb r0,[r7]
    bl find
    cmp r0,#19
    bhs 6f
    cmp r6,#0
    beq 4f
    cmp r0,#9
    blo 6f
4:  cmp r5,#0
    beq 5f
    cmp r0,#0
    beq 7f
    subs r0,#1
    b 7f
5:  cmp r0,#18
    bhs 7f
    adds r0,#1
    b 7f
6:  movs r0,#9
7:  cmp r6,#0
    beq 9f
    cmp r0,#9
    bhi 8f
    movs r0,#9
    movs r6,#0
8:  strb r6,[r4,#22]
9:  ldr r1,=ev
    ldrb r0,[r1,r0]
    strb r0,[r7]
    movs r0,#255
    pop {r4,r6,r7,pc}
.ltorg


/* Select the local or remote M entry. The caller uses the firmware's
 * existing LOW/OD helpers when those options are present. */
fn group_dial
    ldrb r1,[r4,#26]
    ldrb r3,[r4,#27]
    ldrb r2,[r4,#11]
    movs r0,#3
    ands r2,r0
    cmp r1,#1
    beq master
    cmp r1,#3
    beq master
    cmp r1,#2
    beq 1f
    cmp r1,#4
    beq 1f
    movs r3,#0
1:  cmp r2,#2
    beq 2f
    cmp r2,#1
    bne no_power
    movs r0,#8
    adds r0,r3
    bx lr
2:  cmp r5,#0
    beq 3f
    strb r3,[r4,#15]
    ldrb r3,[r4,#16]
    b multi_dial
3:  cmp r1,#2
    bne 7f
    movs r3,#0
7:  strb r3,[r4,#16]
    b multi_dial
master:
    cmp r2,#2
    beq 4f
    ldr r2,=G
    ldrb r0,[r2,r3]
    cmp r0,#1
    bne no_power
    mov r0,r3
    bx lr
4:  cmp r3,#0
    bne no_power
    strb r3,[r4,#16]
multi_dial:
    ldr r2,=G+15
    ldrb r0,[r2,r3]
    cmp r5,#0
    bne 5f
    cmp r0,#255
    beq no_power
    cmp r0,#56
    bne 5f
    cmp r1,#3
    bne no_power
    movs r0,#255
    b 8f
5:  cmp r0,#16
    blo 7f
    cmp r0,#56
    bhi 7f
    lsls r1,r0,#29
    bne 7f
    cmp r5,#0
    beq 6f
    cmp r0,#16
    beq no_power
    subs r0,#8
    b 8f
6:  adds r0,#8
    b 8f
7:  movs r0,#56
8:  strb r0,[r2,r3]
no_power:
    movs r0,#255
    bx lr
.ltorg

/* The normal range uses the same integer detents as the LCD, including
 * the separate OFF code at the bottom of a master group. */
fn basic
    strb r0,[r4,#15]
    ldrb r2,[r7,r0]
    movs r3,#0
    push {r5,r6}
    adr r6,levels
1:  ldrb r5,[r6,r3]
    cmp r2,r5
    beq 2f
    adds r3,#1
    cmp r3,#22
    blo 1b
    cmp r1,#0
    bne 5f
    cmp r2,#255
    beq 6f
    b 5f
2:  cmp r1,#0
    beq 3f
    cmp r3,#0
    beq 6f
    subs r3,#1
    b 4f
3:  adds r3,#1
    cmp r3,#22
    blo 4f
    ldrb r2,[r4,#26]
    cmp r2,#3
    bne 8f
    movs r2,#255
    b 6f
4:  ldrb r2,[r6,r3]
    b 6f
5:  movs r2,#56
6:  strb r2,[r7,r0]
    cmp r2,#255
    beq 7f
    lsls r3,r2,#29
    bne 8f
7:  adds r0,#5
    strb r2,[r7,r0]
8:  pop {r5,r6}
    bx lr
.balign 4
levels:
    .byte 0,2,5,8,10,13,16,18,21,24,26,29,32,34,37,40,42,45,48,50,53,56


/* The factory loop overlaps the last byte of several groups. Write the
 * original sequence, including duplicate EEPROM indices, and leave the
 * separate C.Fn clear loop in its original location. */
fn factory
    push {r3-r7,lr}
    movs r5,#0
    adr r6,initial
    bl sequence
1:  adr r6,groups
    bl sequence
    adds r5,#1
    cmp r5,#5
    blo 1b
    movs r5,#0
    adr r6,train_values
    bl sequence
    movs r4,#0
    ldr r7,=preferences
    b clear_settings
.balign 4
initial:
    .byte 0,0,60,1,0,90,2,K+11-0x20000000,0,3,K+12-0x20000000,4,34,K+13-0x20000000,4,255
groups:
    .byte 4,G+5-0x20000000,56,8,G+10-0x20000000,56,12,G+15-0x20000000,56
    .byte 37,G-0x20000000,1,41,G+20-0x20000000,0,45,G+25-0x20000000,255,255
.balign 4
train_values:
    .byte 16,K-0x20000000,1,17,K+1-0x20000000,1,18,K+20-0x20000000,0,255
.ltorg
fn sequence
    push {r4,lr}
    movs r4,#1
    lsls r4,r4,#29
    adds r4,r5
1:  ldrb r0,[r6]
    cmp r0,#255
    beq 5f
    adds r0,r5
    ldrb r1,[r6,#2]
    ldrb r2,[r6,#1]
    cmp r1,#255
    bne 3f
    movs r1,#0
    cmp r5,#0
    bne 3f
    adds r1,#1
3:  cmp r2,#0
    beq 4f
    strb r1,[r4,r2]
4:  bl put_byte
    adds r6,#3
    b 1b
5:  pop {r4,pc}

fn factory_tail
    adr r6,last_values
    bl sequence
    pop {r3-r7,pc}
.balign 4
last_values:
    .byte 28,K+26-0x20000000,0,36,K+35-0x20000000,0,30,K+2-0x20000000,1
    .byte 31,K+27-0x20000000,0,32,G+47-0x20000000,0,33,G+42-0x20000000,0,49,K+36-0x20000000,0,255

/* Enter after the existing power validation for row r2. Rejoin the
 * native settings reader; its extended C.Fn decoding stays in place. */
fn from_eeprom
    ldr r1,=0x08080000
    adds r1,r2
    ldr r3,=G
    adds r3,r2
    ldrb r0,[r1,#12]
    cmp r0,#16
    blo 1f
    cmp r0,#56
    bhi 1f
    lsls r4,r0,#29
    beq 2f
1:  movs r0,#56
2:  strb r0,[r3,#15]
    adds r1,#32
    ldrb r0,[r1,#13]
    movs r4,#1
    ands r0,r4
    strb r0,[r3,#25]
    ldrb r0,[r1,#5]
    cmp r0,#2
    bls 3f
    movs r0,#0
3:  strb r0,[r3]
    ldrb r0,[r1,#9]
    push {r2-r3}
    bl read_ev
    pop {r2-r3}
    strb r0,[r3,#20]
    movs r3,#0
    movs r4,#56
    adds r2,#1
    cmp r2,#5
    bhs 4f
    b read_level
4:  ldr r6,=K
    ldr r7,=0x08080000
    ldrb r0,[r7,#17]
    bl speed
    strb r0,[r6,#1]
    ldrb r0,[r7,#16]
    bl speed
    strb r0,[r6]
    ldrb r0,[r7,#18]
    bl read_ev
    strb r0,[r6,#20]
    movs r3,#0
    movs r4,#1
    b read_settings
speed:
    cmp r0,#20
    bls 4f
    movs r1,#25
1:  cmp r0,r1
    beq 4f
    cmp r1,#50
    blo 2f
    adds r1,#5
2:  adds r1,#5
    cmp r1,#90
    bls 1b
    movs r0,#1
4:  bx lr
read_ev:
    push {r0,lr}
    bl find
    cmp r0,#255
    bne 1f
    movs r1,#0
    str r1,[sp]
1:  pop {r0,pc}
.ltorg


/* Four entry frames share the same restore path. r4 keeps the action
 * across dial_entry; only the renderer has a three-register caller. */
fn inc
    push {r0-r4,lr}
    movs r4,#1
    b route
.global dec,menu,clear
.thumb_func
dec:
    push {r0-r4,lr}
    movs r4,#2
    b route
.thumb_func
menu:
    push {r0-r4,lr}
    movs r4,#3
route:
    movs r0,r4
    bl dial_entry
    cmp r0,#0
    beq forward
    add sp,#24
    cmp r4,#3
    beq 1f
    pop {r3-r7,pc}
1:  pop {r4-r6,pc}
.thumb_func
clear:
    push {r0-r4,lr}
    bl wipe
    movs r4,#0
forward:
    adr r0,old_clear
    lsls r4,r4,#2
    ldr r4,[r0,r4]
    mov r12,r4
    ldr r4,[sp,#20]
    mov lr,r4
    pop {r0-r4}
    add sp,#4
    bx r12
.global binding,profile,old_clear,old_inc,old_dec,old_menu
.thumb_func
binding:
    adr r0,profile
    bx lr
.balign 4
old_clear: .word 0
old_inc: .word 0
old_dec: .word 0
old_menu: .word 0
profile: .space 82


/* Two glyphs for the name at 17/15 and two for its editable value at
 * 13/11. Reuse the native digit table for both text and numeric glyphs. */
fn render
    push {r3-r7,lr}
    ldr r4,[r0]
    movs r5,r1
    adds r0,#79
    ldrb r0,[r0]
    cmp r0,#128
    bhs 1f
    cmp r5,#4
    blo 1f
    adds r5,#8
1:  movs r0,#0
    movs r1,#15
    bl dot
    adr r7,labels
    lsls r6,r5,#1
    ldrb r0,[r7,r6]
    movs r1,#17
    bl digit
    adds r6,#1
    ldrb r0,[r7,r6]
    movs r1,#15
    bl digit
    ldr r0,=K
    ldrb r1,[r0,#24]
    cmp r1,#1
    bne 2f
    subs r0,#27
    ldrb r0,[r0]
    cmp r0,#0
    beq drawn
2:  cmp r5,#12
    bhs display_bank
    ldrb r6,[r4,#5]
    cmp r5,#8
    bhs display_led
    cmp r5,#4
    blo head
    subs r5,#4
    adds r4,#4
head:
    ldrb r1,[r4,#17]
    cmp r5,#3
    beq display_status
    cmp r5,#2
    beq display_value
    cmp r5,#1
    beq display_kind
    ldrb r2,[r4,#16]
    b blank
display_kind:
    movs r0,#0
    cmp r1,#0xd1
    beq word
    movs r0,#1
    cmp r1,#0xd8
    beq word
    movs r0,#2
    cmp r1,#0xb2
    beq word
    movs r0,#3
    b word
display_value:
    ldrb r2,[r4,#18]
    cmp r1,#0xd3
    bne 3f
    movs r0,#4
    adds r0,r2
    b word
3:  movs r0,#6
    cmp r2,#0
    beq word
    movs r0,#7
    cmp r2,#100
    beq word
    b number
display_led:
    cmp r5,#11
    beq display_status
    cmp r5,#9
    bne 4f
    ldrb r2,[r4,#23]
    b number
4:  cmp r5,#10
    bne 5f
    movs r0,#14
    cmp r6,#1
    beq word
    movs r0,#8
    cmp r6,#2
    beq word
5:  ldrb r2,[r4,#6]
    b slot
display_bank:
    adds r4,#60
    subs r5,#12
    beq 6f
    ldrb r0,[r4,#1]
    cmp r0,r5
    beq success
    adds r5,#4
    cmp r0,r5
    bne 6f
    movs r0,#15
    b word
success:
    movs r0,#14
    b word
6:  ldrb r2,[r4]
slot:
    adds r2,#1
blank:
    movs r0,#16
    b show
number:
    movs r0,#0
7:  cmp r2,#10
    blo 8f
    subs r2,#10
    adds r0,#1
    b 7b
8:  cmp r0,#0
    beq blank
    b show
display_status:
    cmp r6,#6
    bls 9f
    movs r6,#0
9:  adds r0,r6,#0
    adds r0,#9
word:
    adds r7,#30
    lsls r0,r0,#1
    adds r7,r0
    ldrb r0,[r7]
    ldrb r2,[r7,#1]
show:
    movs r4,r2
    movs r1,#13
    bl digit
    movs r0,r4
    movs r1,#11
    bl digit
drawn:
    pop {r3-r7,pc}
.balign 4
labels: /* Hd tY Ad Sd LE tY Ad Sd St dt SA rn bA bS bL */
    .byte 28,13,21,23,10,13,20,13,27,14,21,23,10,13,20,13
    .byte 20,21,13,21,20,10,30,17,11,10,11,20,11,27
    /* dL Ct 2o LP oF on AU FL CL -- -- -- PL St on Er */
    .byte 13,27,12,21,2,25,27,29,25,15,25,26,10,19,15,27
    .byte 12,27,18,18,18,18,18,18,29,27,20,21,25,17,14,30
.ltorg


/* Common wireless M/TTL/Multi view. In master mode the local head shares
 * the A row; in receiver mode clamp a stale selector before rendering.
 * Preserve the two different mode flags, blink rule and refresh calls. */
fn wireless
    push {r3-r7,lr}
    ldr r4,=K
#ifndef V350
    movs r1,#38
    ldrb r0,[r4,r1]
    cmp r0,#0
    bne 1f
    strb r0,[r4,#26]
#endif
1:  ldrb r0,[r4,#11]
    movs r1,#8
    bics r0,r1
    strb r0,[r4,#11]
    movs r6,#3
    ands r6,r0
    ldrb r7,[r4,#26]
    subs r1,r7,#1
    cmp r1,#3
    bhi finish_lcd
    movs r0,#1
    ands r7,r0
    ldrb r5,[r4,#27]
    cmp r7,#0
    bne 2f
    cmp r5,#2
    bls 2f
    movs r5,#0
    strb r5,[r4,#27]
2:  cmp r6,#2
    beq multi_view
    bl zoom
    cmp r7,#0
    beq 3f
    ldrb r0,[r4,#11]
    bl icon
    ldr r0,=G
    ldrb r6,[r0,r5]
    cmp r6,#2
    beq dash
3:  movs r0,#2
    cmp r6,#0
    bne 4f
    adds r0,#1
4:  movs r1,#4
    bl dot
    bl disabled
    cmp r6,#0
    beq ttl_view
    bl zoom
    bl power
    cmp r7,#0
    bne finish_lcd
    ldrb r0,[r4,#11]
    bl icon
finish_lcd:
    pop {r3-r7,pc}
ttl_view:
    cmp r7,#0
    beq 5f
    bl fec
    b 6f
5:  ldrb r0,[r4,#11]
    bl icon
6:  bl refresh
    b finish_lcd
multi_view:
    movs r0,#2
    movs r1,#4
    bl dot
    movs r0,#1
    movs r1,#4
    bl dot
    bl disabled
    bl zoom
    cmp r7,#0
    beq 9f
    ldr r0,=G+25
    ldrb r0,[r0,r5]
    cmp r5,#0
    beq 7f
    cmp r0,#0
    beq 8f
    movs r0,#25
    movs r1,#21
    bl digit
    movs r0,#17
    movs r1,#19
    bl digit
    b finish_lcd
8:  movs r0,#18
    movs r1,#21
    bl digit
    movs r0,#18
    movs r1,#19
    bl digit
dash:
    bl slash
    b finish_lcd
7:  cmp r0,#0
    bne 9f
    bl slash
9:  bl multi
    b finish_lcd
disabled:
    cmp r7,#0
    beq 1f
    ldrb r0,[r4,#2]
    orrs r0,r5
    bne 1f
    movs r1,r4
    subs r1,#27
    ldrb r0,[r1]
    cmp r0,#1
    beq slash
1:  bx lr
slash:
    push {r3,lr}
    movs r0,#3
    movs r1,#3
    bl dot
    pop {r3,pc}
.ltorg


fn icon
    lsls r0,r0,#27
    lsrs r0,r0,#30
    cmp r0,#2
    bhi 1f
    cmp r0,#0
    beq 1f
    push {r3,lr}
    adds r0,#1
    movs r1,#8
    bl dot
    pop {r3,pc}
1:  bx lr
