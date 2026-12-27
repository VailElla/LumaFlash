.syntax unified
.cpu cortex-m0
.thumb

/* Preserve the original register and stack argument order for each of the
 * eight footer characters, including unused slots marked with 255. */
.section .text.footer,"ax",%progbits
.thumb_func
footer:
    push {r1-r3}
    push {lr}
    add r1,sp,#4
    bl footer_fields
    pop {r3}
    add sp,#12
    bx r3

/* Only the C variant uses this packed 21-pixel font. Each word contains
 * count minus one and the three row indices (2/4/5/5 bits). */
.section .text.large,"ax",%progbits
.thumb_func
large:
    push {r4-r7,lr}
    ldr r6,=0x0800f908
    ldrb r4,[r6,r2]
    adds r2,#1
    ldrb r5,[r6,r2]
    adds r6,#16
    adds r4,r6
    adds r5,r6
    subs r6,#80
    movs r3,#144
    muls r0,r3
    ldr r7,=0x20000298
    adds r7,r0
    adds r7,r1
1:  ldrh r0,[r4]
    adds r4,#2
    lsrs r3,r0,#14
2:  lsls r1,r0,#18
    lsrs r1,#28
    ldrb r1,[r6,r1]
    ldrb r2,[r7]
    orrs r1,r2
    strb r1,[r7]
    subs r7,#144
    lsls r1,r0,#22
    lsrs r1,#27
    adds r1,#10
    ldrb r1,[r6,r1]
    ldrb r2,[r7]
    orrs r1,r2
    strb r1,[r7]
    subs r7,#144
    lsls r1,r0,#27
    lsrs r1,#27
    adds r1,#42
    ldrb r1,[r6,r1]
    ldrb r2,[r7]
    orrs r1,r2
    strb r1,[r7]
    adds r7,#145
    adds r7,#144
    subs r3,#1
    bpl 2b
    b 3f
    .org 0x5fd4-0x5f78
.thumb_func
unit:
    movs r3,#0
    b small
3:  cmp r4,r5
    blo 1b
    pop {r4-r7,pc}
.ltorg

.section .text.digit_unit,"ax",%progbits
.thumb_func
digit_unit:
    adds r2,#68
    b unit

.section .text.small,"ax",%progbits
.thumb_func
digit_half:
    adds r2,#68
    movs r3,#4
.thumb_func
small:
    push {r4-r7,lr}
    movs r7,#144
    muls r0,r7
    adds r0,r1
    ldr r1,=0x20000298
    adds r0,r1
    ldr r1,=0x0800eb29
    adds r1,r2
    ldrb r4,[r1]
    ldrb r5,[r1,#1]
    adds r5,#2
    adds r1,r2
    adds r1,#79
1:  ldrb r2,[r1,r4]
    ldrb r6,[r0]
    mov r7,r2
    lsrs r7,r3
    orrs r6,r7
    strb r6,[r0]
    cmp r3,#0
    beq 2f
    subs r0,#144
    ldrb r6,[r0]
    lsls r2,#4
    orrs r6,r2
    strb r6,[r0]
    adds r0,#144
2:  adds r0,#1
    adds r4,#1
    cmp r4,r5
    blo 1b
    pop {r4-r7,pc}
.ltorg

.section .text.unit_half,"ax",%progbits
.thumb_func
unit_half:
    movs r3,#4
    b small

.section .text.lock_entry,"ax",%progbits
.thumb_func
lock_entry:
    movs r1,#51
.thumb_func
visible:
    cmp r0,#0
    beq 1f
    b to_banner
1:  bx lr
.section .text.reset_entry,"ax",%progbits
.thumb_func
reset_entry:
    movs r1,#54
    b visible
.thumb_func
to_banner:
    b banner
.section .rodata.banners,"a",%progbits
.global locked,reset
locked: .byte 21,24,12,20,14,13,255
reset:  .byte 27,14,28,14,29,255

.section .text.error_entry,"ax",%progbits
.thumb_func
error_entry:
    bl error_label
    pop {r4,r5,pc}

/* Keep the reset pins, delays, RAM clear and final two LCD writes in the
 * existing caller. Emit the same 27 command/data transfers in order. */
.section .text.lcd_prefix,"ax",%progbits
.thumb_func
lcd_entry:
    nop
.section .text.lcd_entry,"ax",%progbits
    adr r4,sequence
    movs r5,#27
    ldr r6,=0x05283502
1:  ldrb r0,[r4]
    adds r4,#1
    lsrs r6,#1
    bcs 2f
    bl command
    b 3f
2:  bl data
3:  subs r5,#1
    bne 1b
    b resume
.balign 4
sequence:
    .byte 4,0,16,19,21,32,45,64,0,96,0,129,0,150,134,137
    .byte 198,234,241,143,200,0,133,242,0,243,143
.ltorg
