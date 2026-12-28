"""Memory map shared by X3 Pro LCD and radio execution."""
import struct

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS

import x3pro_led_prog as lp

UC_FLASH_BASE  = 0x08020000
UC_FLASH_SIZE  = 0x001E0000     # 覆盖 0x08020000..0x081FFFFF (含注入区 0x081D0000)
UC_SRAM0_BASE  = 0x20000000
UC_SRAM0_SIZE  = 0x00020000     # 128 KB (原版 .data/.bss)
UC_SRAM1_BASE  = 0x20180000
UC_SRAM1_SIZE  = 0x00010000     # 64 KB (EXT_RAM 引擎状态区)
UC_GPIO_BASE   = 0x42020000
UC_GPIO_SIZE   = 0x00001000     # STM32U5 GPIOA/B/C 外设区
UC_STUB_BASE   = 0x09000000
UC_STUB_SIZE   = 0x00004000     # 哨兵与桩代码区
UC_SENTINEL    = 0x09000000
UC_STACK_TOP   = 0x2001F000


def make_uc(patched: bytes) -> Uc:
    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    mu.mem_map(UC_FLASH_BASE, UC_FLASH_SIZE)
    mu.mem_map(UC_SRAM0_BASE, UC_SRAM0_SIZE)
    mu.mem_map(UC_SRAM1_BASE, UC_SRAM1_SIZE)
    mu.mem_map(UC_GPIO_BASE, UC_GPIO_SIZE)
    mu.mem_map(UC_STUB_BASE, UC_STUB_SIZE)
    mu.mem_write(UC_FLASH_BASE, patched)
    mu.mem_write(UC_SENTINEL, b"\xfe\xe7")  # b .
    # 默认 GPIO 全部高电平（未按下）
    mu.mem_write(lp.GPIOB_IDR, struct.pack("<I", 0xFFFF))
    mu.mem_write(lp.GPIOC_IDR, struct.pack("<I", 0xFFFF))
    return mu
