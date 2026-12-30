/* The iT32 body is the host while docked. Normal X5 camera commands
 * and EXTI share the same round gate as fixed-shoe touch controllers.
 * The manual-only X5 profile has its own independent confirmation. */
#define K_DOCK 1
#ifndef WZ
#define WZ 0
#endif
#define K_IT30 0
#define K_GR 0
#define K_COMPACT 0
#define K_MOUNT_C 1
/* LVGL millisecond ticks advanced by TIM4 while the UI is awake. */
#define K_CLOCK (WZ ? 0x20001110u : R_MODEL ? 0x20001100u : 0x20001104u)
#define K_SAMPLE (0x20000b90u+2*R_MODEL)
#define K_FEC (0x20000b22u+2*R_MODEL)
#define K_SWITCH ((WZ ? 0x20001538u : R_MODEL ? 0x20001570u : 0x2000152cu)+B(0x200000d3u))
#define K_CALCULATE (WZ ? 0x08018a0cu : R_MODEL ? 0x080189c0u : 0x08018a20u)
#define K_TCM 0
#define K_ROLE 0x20000828u
#define K_CHANNEL (K_ROLE+1)
#define K_ID (K_ROLE+3)
#define K_STATE 0x2001fdb0u
#define K_SHOE 0x200009ecu
#define K_SIGNAL (K_SHOE+6)
#define K_SHOE_MODE (0x20000af9u+2*R_MODEL)
#define K_SHOT (0x20000b4au+2*R_MODEL)
#define K_READY (K_SHOT-6)
#define K_BUSY (0x20000b70u+2*R_MODEL)
#define K_PRELOAD 0x18
#define K_MOUNT B(0x200000bcu)
#define K_HEAD_ENABLE ((K_MOUNT == 1 ? 0x20000b30u : 0x20000b3cu)+2*R_MODEL)
#define K_HEAD_CODE (WZ ? 0x080a6300u : 0x080b3400u)
#define K_HEAD_LINEAR (WZ ? 6 : R_MODEL ? 2 : 1)
#define INDEX 25
#define RADIO_BLOCKED (B(0x200000a5u)&128)
#define PIN_HIGH (W(0x40020410u)&(1u<<(R_MODEL?5:15)))
#define LEGACY (B(0x2001fda0u)==0xa5)
#if WZ
#define K_PACKET 0x2000142cu
#define K_CONTACT 0x08017f10u
#define K_DIGITAL 0x080139dcu
#define K_EXPIRE 0x08027028u
#define PROTOCOL (B(0x2001fd00u)&14)
#define shot_contact wz_shot_contact
#define shot_done wz_shot_done
#define shot_pin wz_shot_pin
#define shot_tcm wz_shot_tcm
#define K_RESUME 0x0802fc60
#else
#define shot_contact it_shot_contact
#define shot_done it_shot_done
#define shot_pin it_shot_pin
#define shot_tcm it_shot_tcm
#if R_MODEL
#define K_RESUME 0x0802fa0c
#define K_PACKET 0x20001464u
#define K_CONTACT 0x08017d88u
#define K_DIGITAL 0x080a9dacu
#define K_EXPIRE 0x08026f98u
#define PROTOCOL (B(0x1000fc00u)&2)
#else
#define K_RESUME 0x0802fa9c
#define K_PACKET 0x20001420u
#define K_CONTACT 0x08095e3cu
#define K_DIGITAL 0x08093696u
#define K_EXPIRE 0x08026f94u
#define PROTOCOL B(0x1000fa56u)
#endif
#endif
#include "../../shared/shutter/shutter.c"

/* A menu switch invalidates the attached camera release even when there
 * is no contact before the operator switches back to the digital shoe. */
__attribute__((section(".text.dock")))
void x5_switch_input(volatile uint8_t *choice, volatile uint8_t *receipt, unsigned value) {
    unsigned previous = lock();
    R->phase = CANCELLED;
    LOCAL_TAG = 0;
    *receipt = 0;
    *choice = value;
    unlock(previous);
    retire_preload();
}
