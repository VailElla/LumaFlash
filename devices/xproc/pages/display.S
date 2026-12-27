.syntax unified
.cpu cortex-m0
.thumb
.section .text.menu_entry,"ax",%progbits
.global menu_entry
.thumb_func
menu_entry:
    bl menu_fields
    str r0,[sp,#16]
    bl finish_menu

.section .text.multi_entry,"ax",%progbits
.global multi_entry
.thumb_func
multi_entry:
    movs r0,#1
    b draw_groups
.section .text.groups_entry,"ax",%progbits
.global groups_entry
.thumb_func
groups_entry:
    movs r0,#0
    b draw_groups

.section .text.info_tail,"ax",%progbits
.global info_tail
.thumb_func
info_tail:
    bl times_hz
    pop {r1-r7,pc}
