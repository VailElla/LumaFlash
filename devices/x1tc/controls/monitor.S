/* Final X1T Fn row. The native renderer suppresses this call on a blank
 * blink phase. Show bA while browsing, and replace both number fields
 * with the four digits of the actual low-battery comparator input on SET.
 * The C layout has two separate LCD slots, 92 and 126 bytes available. */
#include "board.h"
#if defined(X1C)
#define MONITOR 0x2398
#define FB 0x240c
#elif defined(X1N)
#define MONITOR 0x2694
#define FB 0x271f
#else
#define MONITOR 0x21e3
#define FB 0x2252
#endif

.section .text.battery,"ax",@progbits
.global battery
battery:
    ldi r24, 11
    ldi r25, 10
    lds r18, EDIT
    cpi r18, 1
    breq 1f
    ret
1:
    /* Sum the middle two sorted, offset-corrected ADC samples. */
    in r18, 63
    cli
    ldi r30, lo8(MONITOR)
    ldi r31, hi8(MONITOR)
    ld r20, Z+
    ld r21, Z+
    ld r22, Z+
    ld r23, Z
    out 63, r18
    add r20, r22
    adc r21, r23
    brcs 6f
    ldi r18, hi8(7861)
    cpi r20, lo8(7861)
    cpc r21, r18
    brlo 2f
6:
    ret
2:
    /* Subtract thousands until negative, then add hundreds until
     * nonnegative. The last remainder is already in the range 0..99. */
    ldi r24, 255
3:
    inc r24
    subi r20, lo8(1000)
    sbci r21, hi8(1000)
    brsh 3b
    ldi r22, 10
4:
    dec r22
    subi r20, 156
    sbci r21, 255
    brlo 4b
    ldi r18, 255
5:
    inc r18
    subi r20, 10
    brsh 5b
    subi r20, 246
    push r20
    push r18
    call monitor_digits
    pop r24
    pop r25
    ret

/* Keep the Fn symbol and warning segment intact. Both glass versions
 * have their own segment routing and retain the previous label pixels. */
.macro clear_digit offset, mask
    ldd r25, Z+\offset
    andi r25, \mask
    std Z+\offset, r25
.endm

.section .text.monitor_digits,"ax",@progbits
monitor_digits:
    push r22
    ldi r30, lo8(FB)
    ldi r31, hi8(FB)
#ifndef X1S
    lds r25, V2
    tst r25
    brne 1f
    clear_digit 0, 127
    clear_digit 1, 192
    clear_digit 5, 127
    clear_digit 6, 192
    ldi r22, 1
    call LEFT
    pop r24
    ldi r22, 1
    jmp RIGHT
1:
#endif
    clear_digit 1, 191
    clear_digit 2, 254
    clear_digit 6, 63
    clear_digit 7, 252
    clear_digit 11, 63
    clear_digit 12, 252
    clear_digit 16, 63
    clear_digit 17, 252
    ldi r22, 14
    call GLASS2
    pop r24
    ldi r22, 16
    jmp GLASS2
