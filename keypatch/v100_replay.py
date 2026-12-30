"""Electrical inputs to the V100 CPU emulator. No output or latch is set."""
from families import shutter, v100_contact
from shutter_replay import interrupt


def identify(board, layout, source):
    """Run the image's boot call with only the out-of-application word supplied."""
    call = v100_contact.STARTUP[layout].call
    board.wr(v100_contact.IDENTITY, v100_contact.STARTUP[source].word, 4)
    board.call(call, end=call + 4)
    assert board.rd(v100_contact.BOARDS[layout].busy - 4, 1) == 0x7B


def tick(board, did, ms=1):
    """TIM5 update interrupt with the update source and its IRQ enabled."""
    import lvgl

    timer = board.rd(lvgl.BASE + 4 * (16 + 50)) & ~1
    assert timer + 18 == v100_contact.BOARDS[did].tick_call
    clock = shutter.SITES[did].clock
    start = board.rd(clock)
    board.wr(0x40000C0C, 1, 4)
    for _ in range(ms):
        board.wr(0x40000C10, 1, 4)
        interrupt(board.u, timer, lvgl.STOP)
    assert board.rd(clock) == (start + ms) & 0xFFFFFFFF


def release(board, did, *, samples=4, aux=False):
    """Open the selected wire, drive the hardware timer, then pull it low."""
    pins = v100_contact.BOARDS[did]
    gpio, mask = (pins.aux_gpio, pins.aux_mask) if aux else (pins.gpio, pins.mask)
    board.wr(pins.pending, 0, 4)  # EXTI pending register is write-one-to-clear
    board.wr(gpio, board.rd(gpio) | mask, 4)
    tick(board, did, samples)
    board.wr(gpio, board.rd(gpio) & ~mask, 4)
