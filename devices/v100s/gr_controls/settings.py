"""End-to-end settings regressions for the V100 RC9 images, with and without Gr."""

from families import compact_preferences, ttl_labels
from lvgl import Board, S
from targets import hw
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R2, UC_ARM_REG_R6

KEY = 0x10
AR = 0xC0
ALARM = 0xC1
APPLIED = 0xC2
BADGES = (4, 8, 12)
MENU_REFS = (0x14, 0x18, 0x1C, 0x20, 0x24, 0x28, 0x2C, 0x30, 0xC4, 0xC8, *compact_preferences.CENTER_POINTERS)
GR_REFS = BADGES + (0x34, 0x38, 0x3C)


class SettingsBoard(Board):
    """Keep the actual packet encoder and stop at SPI. Never open a device."""

    def __init__(self, image, *, role, mode, language=0):
        self.lengths = []
        super().__init__(image, role=role, mode=mode, language=language)
        self.wr(hw.id, 5)
        for pc in (hw.tx_start, hw.transfer):
            self.u.hook_add(UC_HOOK_CODE, self.stub, begin=pc, end=pc)
        self.settle(3, 33)
        self.sync(12)

    def stub(self, u, addr, size, data):
        if addr == hw.fifo:
            self.rf.append(bytes(u.mem_read(hw.buffer, 4)).hex())
        elif addr == hw.tx_start:
            self.lengths.append(u.reg_read(UC_ARM_REG_R6))
        else:
            super().stub(u, addr, size, data)

    def enter(self, gr):
        if self.rd(hw.scene, 1) != 5:
            self.call(hw.scene_select, 5, 1)
            self.settle()
        assert self.rd(hw.scene, 1) == 5
        self.tap(75, 62)
        self.settle()
        self.check_menu(gr)

    def check_menu(self, gr):
        assert self.rd(hw.scene, 1) == 3
        rows = self.children(self.rd(hw.menu))
        # N and O omit a native setting. Relative order of the two
        # protocol rows, the three key rows and the Gr rows is unchanged.
        first = self.key_row
        master = self.rd(hw.role, 1) == 3
        assert len(rows) == first + (6 if gr else 4) + int(master), len(rows)
        link = self.rd(hw.status + compact_preferences.LINK.slot)
        assert (rows[first+4] == link if master else link == 0)
        assert rows[first:first+3] == [self.rd(hw.status + k) for k in (0x14, 0xC4, 0x20)]
        assert rows[first+3] == self.rd(hw.status + compact_preferences.CENTER_ROW)
        if gr:
            assert rows[-2:] == [self.rd(hw.status + k) for k in (4, 0x34)]
        else:
            # A previous status label can now have the address of a row,
            # slider or unrelated text. lv_obj_is_valid alone misses this.
            assert not any(self.rd(hw.status + slot) for slot in BADGES)

    def check_unloaded(self, gr):
        assert not any(self.rd(hw.status + slot) for slot in MENU_REFS + (GR_REFS if gr else ()))

    def show_row(self, index):
        cont = self.rd(hw.menu)
        self.call(hw.scroll, cont, 0, 0)
        self.layout()
        row = self.child(cont, index)
        self.call(hw.scroll, cont, self.rect(row)[1] - 8, 0)
        self.layout()
        return self.rect(row)[1] + 39

    def label(self, obj):
        assert self.rd(obj) == hw.label
        p = self.rd(obj + 36)
        return bytes(self.u.mem_read(p, 80)).split(b"\0", 1)[0].decode()

    def captions(self):
        return [self.label(self.rd(hw.status + slot)) for slot in (0x1C, 0x18, 0x30, 0xC8)]

    @property
    def key_row(self):
        return 14 if hw.device in ("v100n", "v100o") else 15

    def protocols(self):
        return [
            self.label(self.child(btn, 0))
            for row in self.children(self.rd(hw.menu))[self.key_row - 2:self.key_row]
            for btn in self.children(row)
        ]


def verify_reentry(image, *, gr):
    # Reproduce the field failure with protection left ON across HOME.
    # On the second tap, the old badge address belongs to a generic object.
    q = SettingsBoard(image, role=3, mode=2)
    q.settle(4)
    q.sync(15)
    for x, dy, ar in ((417, 27, 1), (132, 37, 0)):
        q.enter(gr)
        q.show_row(q.key_row + 1)
        assert q.rd(hw.status + AR, 1) != ar
        q.tap(x, q.rect(q.rd(hw.status + 0xC4))[1] + dy)
        q.settle(3)
        q.sync(12)
        assert [q.rd(hw.status + k, 1) for k in (KEY, AR, APPLIED)] == [1, ar, ar]
        assert q.captions()[1::2] == (["已保护", "开"] if ar else ["开", "关"])
        q.render()
        q.wr(0x1000FE82, 1)
        q.poll()
        q.settle()
        q.check_unloaded(gr)
        assert q.rd(hw.scene, 1) == 1
    print(f"Gr={gr}: TX RPT, enable protection, HOME, re-enter, disable and HOME passed")


def verify_switches(image, *, gr, screens=None):
    verify_reentry(image, gr=gr)
    q = SettingsBoard(image, role=3, mode=2)
    for visit in range(3):
        q.enter(gr)
        y = q.show_row(q.key_row)
        assert q.captions()[0::2] == ["无线密钥", "抗重放"]
        for row, key, ar, message in (
            (1, 1, 1, "已保护"),
            (0, 0, 1, "关"),
            (0, 1, 1, "已保护"),
            (1, 1, 0, "开"),
            (0, 0, 0, "关"),
        ):
            q.tap(229, y + 88 * row)
            q.settle(2)
            q.sync(24)
            active = key and ar
            assert [q.rd(hw.status + k, 1) for k in (KEY, AR, APPLIED)] == [key, ar, active]
            status = "开" if active else "已暂停" if ar else "关"
            assert q.captions()[1::2] == [message, status], q.captions()
            q.lengths.clear()
            q.call(hw.send, 1, 0xBC, 33)
            assert q.lengths == [12 if active else 4], q.lengths
            if gr and screens and visit == 0 and ar:
                q.render(screens / ("settings-protected.png" if active else "settings-paused.png"))
        q.tap(240, y + 176)
        assert q.rd(hw.status + 0x11, 1) == 1
        q.tap(240, q.show_row(q.key_row + 2))
        assert not q.rd(hw.status + 0x11, 1)
        cy = q.show_row(q.key_row + 3)
        row, title, value = [q.rd(hw.status + k) for k in compact_preferences.CENTER_POINTERS]
        assert q.label(title) == "单触点" and q.rect(title)[2] < q.rect(value)[0]
        for enabled, text in ((1, "手动"), (0, "关")):
            q.tap(210, cy)
            q.settle(2)
            assert q.rd(hw.status + compact_preferences.CENTER, 1) == enabled
            assert q.label(value) == text and q.rect(title)[2] < q.rect(value)[0]
        if visit == 2:
            q.tap(18, 20)
        elif visit == 1:
            q.call(hw.scene_select, 1, 1)  # Direct return also has to fit both layouts
        else:
            q.wr(0x1000FE82, 1)
            q.poll()
        q.settle()
        assert q.rd(hw.scene, 1) == (5 if visit == 2 else 1)
        q.check_unloaded(gr)
    print(
        f"TX RPT, Gr={gr}: 3 menu visits, key/AR, 4/12-byte frames, optical, HOME, direct and back passed"
    )


def verify_chinese_title_ink(board, screens):
    board.show_row(board.key_row)
    target = board.rd(hw.status + 0x30)
    nearby = board.rd(hw.status + compact_preferences.CENTER_POINTERS[1])
    assert board.label(target) == "抗重放" and board.label(nearby) == "单触点"
    frame = board.render(screens / "settings-protection-font.png" if screens else None)

    def ink(label):
        x, y, _, bottom = board.rect(label)
        # The second glyph in each label is drawn on the same 28px em.
        # Compare actual bright pixels at the LCD, not UTF-8 or fallback metrics.
        return sum(value > 128 for value in frame.crop((x + 28, y, x + 56, bottom + 1)).convert("L").tobytes())

    heavy, reference = ink(target), ink(nearby)
    assert 0.95 * reference <= heavy <= 1.05 * reference, (heavy, reference)


def verify_gr_footer_label(image, screens=None):
    for language in (0, 1):
        q = Board(image, language=language)
        q.bottom()
        chars, font = ("TX", hw.large) if language else ("发射", hw.small)
        points = set()

        def glyph(u, *_):
            if u.reg_read(UC_ARM_REG_R0) == font:
                points.add(u.reg_read(UC_ARM_REG_R2))

        hook = q.u.hook_add(UC_HOOK_CODE, glyph, begin=hw.glyph & ~1, end=hw.glyph & ~1)
        frame = q.render(screens / f"tx-footer-{'en' if language else 'zh'}.png" if screens else None)
        q.u.hook_del(hook)
        assert set(map(ord, chars)) <= points, (language, chars, sorted(points))
        # Both halves draw visible ink, with space left before the dividers.
        for x1, x2 in ((370, 403), (403, 437)):
            cell = frame.crop((x1, q.y - 18, x2, q.y + 18)).convert("L")
            assert sum(v > 128 for v in cell.tobytes()) > 16, (language, x1, x2)
        q.options()


def verify_languages(image, screens=None):
    verify_gr_footer_label(image, screens)
    q = SettingsBoard(image, role=3, mode=1)
    q.enter(True)
    for lang in (1, 0):
        q.tap(237, q.show_row(q.key_row - 5))  # Native Language submenu
        q.settle()
        assert q.rd(hw.scene, 1) == 6
        q.check_unloaded(True)
        q.tap(133, 149 if lang else 54)
        q.settle()
        q.drag(12, 284, 423, 282)
        q.settle()
        q.check_menu(True)
        assert q.rd(hw.language, 1) == lang
        assert q.captions() == (
            ["KEY", "OFF", "Anti-Replay", "OFF"] if lang else ["无线密钥", "关", "抗重放", "关"]
        )
        labels = [q.label(q.rd(hw.status + off)) for off in (8, 12, 56, 60)]
        assert labels == (
            ["Flash mode", "M", "LED flash", "OFF"] if lang else ["本机闪光", "手动", "造型灯闪光", "关"]
        )
        if not lang:
            verify_chinese_title_ink(q, screens)
        q.show_row(q.key_row - 3)
        captions = q.protocols()
        assert tuple(c.lstrip("+") for c in captions) == ttl_labels.buttons(bool(lang))
        for row in q.children(q.rd(hw.menu))[q.key_row - 2:q.key_row]:
            for button in q.children(row):
                x, y, right, bottom = q.rect(button)
                x1, y1, x2, y2 = q.rect(q.child(button, 0))
                assert x <= x1 <= x2 <= right and y <= y1 <= y2 <= bottom, captions
        if screens and not lang:
            q.render(screens / "settings-protocols.png")
    # Cover the failed-save path as well as a successful storage operation.
    # Only the physical flash writer is stubbed for the latter.
    q.wr(0x1000FE95, 0)
    q.tap(124, 139)
    assert q.protocols()[0] == "保存失败"

    def saved(u, _addr, _sz, _data):
        u.reg_write(UC_ARM_REG_R0, 0)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    q.wr(0x1000FE95, b"\1\0")
    q.u.hook_add(UC_HOOK_CODE, saved, begin=hw.write_flags, end=hw.write_flags)
    for index in (0, 3, 1, 2):
        q.tap(132 if index % 2 == 0 else 345, 138 if index < 2 else 224)
        bits = q.rd(0x1000FE88, 1)
        assert (bits >> (index // 2)) & 1 == index % 2
        assert [i for i, text in enumerate(q.protocols()) if text.startswith("+")] == [
            bits & 1,
            2 + (bits >> 1),
        ]
    q.wr(0x1000FE82, 1)
    q.poll()
    q.settle()
    q.check_unloaded(True)
    assert q.rd(hw.scene, 1) == 1 and not q.rd(hw.language, 1)
    q.open(1)
    q.tap(238, 227, 710)
    q.tap(442, 312)
    assert list(q.u.mem_read(S + 44 + 6, 3))[::2] == [3, 42]
    if screens:
        q.render(screens / "tx-detail-zh.png")
    q.tap(25, 42)
    q.pick()
    if screens:
        q.render(screens / "tx-select-zh.png")
    q.tap(420, 300)
    assert not q.rd(S + 7, 1)
    print("ZH/EN/ZH, four TTL protocol buttons, failed save and localized Gr controls passed")


def verify_mode_link(image, key, *, gr):
    """Tap real rows and replay each packet through a second board's FIFO."""
    from mode_touch_replay import Radio
    from families import mode_radio

    q = SettingsBoard(image, role=3, mode=1)
    q.enter(gr)
    tx = Radio(hw.device, image, key, u=q.u)
    assert not tx.byte(tx.state)
    for goal, index in enumerate((4, 0, 1)):
        q.tap(210, q.show_row(q.key_row + index), poll=False)
        assert q.label(q.rd(hw.status + mode_radio.ROW + 4)) == "Mode Link"
        assert q.label(q.rd(hw.status + mode_radio.ROW + 8)) == "开"
        tx.verify_receivers(image, goal)
    q.tap(210, q.show_row(q.key_row + 4), poll=False)
    assert not tx.byte(tx.state) and not tx.byte(tx.state + 1)
