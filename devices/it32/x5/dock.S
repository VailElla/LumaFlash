/* Cortex-M0, X5 S. Reuse the three-byte transaction for the C7 hello
 * and build the E0 status directly from six live bytes. */
.syntax unified
.cpu cortex-m0
.thumb
.section .hello, "ax"
.thumb_func
.global x5_hello
x5_hello:
    movs r0, #0xc7
    movs r1, #1
    b command

.section .status, "ax"
.thumb_func
.global x5_status
x5_status:
    push {r4-r7,lr}
    sub sp, #12
    bl select_slave
    mov r6, sp
    movs r5, #0xe0
    strb r5, [r6]
    ldr r2, =0x2000010e
    ldr r3, =0x20000135
.macro field reg, src, dest
    ldrb r0, [\reg, #\src]
    adds r5, r0
    strb r0, [r6, #\dest]
.endm
    field r2, 0, 1
    field r2, 5, 2
    field r2, 6, 3
    field r2, 1, 4
    field r3, 0, 5
    field r3, 1, 6
    adds r0, r5, #1
    strb r0, [r6, #7]
    /* Expected reply folds these bits from high to low. */
    movs r4, #0
.macro fold byte, bit
    ldrb r0, [r6, #\byte]
    lsrs r0, r0, #(1+\bit)
    adcs r4, r4
.endm
    fold 6, 3
    fold 5, 5
    fold 5, 2
    fold 4, 6
    fold 3, 1
    fold 2, 7
    fold 2, 3
    fold 1, 0
    mvns r4, r4
    eors r5, r4
    uxtb r5, r5
    movs r4, #0
1:  ldrb r0, [r6, r4]
    bl put_byte
    movs r0, #20
    bl gap
    adds r4, #1
    cmp r4, #8
    blo 1b
    movs r0, #30
    bl gap
    bl get_byte
    ldr r1, =0x20000128
    cmp r0, r5
    bne 2f
    movs r0, #0
    strh r0, [r1]
    b 3f
2:  ldrb r0, [r1]
    subs r0, #1
    uxtb r0, r0
    strb r0, [r1]
    bne 3f
    movs r0, #0xee
    strb r0, [r1, #1]
3:  bl release
    add sp, #12
    pop {r4-r7,pc}
    .ltorg
