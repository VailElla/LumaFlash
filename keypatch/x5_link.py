"""Settings common to the iT32 D0 request, X5 readback and Studio replay."""

from dataclasses import dataclass

if __package__:
    from . import target_identity
else:
    import target_identity

CENTER, DIGITAL, INHIBIT = 0xA5, 0x60, 0xC3


def groups(did, mount):
    if did not in ("it32", "it32r", "it32_wz") or mount not in (
        "N",
        "F",
        "O",
        "C",
        "S",
        "L",
    ):
        raise ValueError("Unknown X5 host or mount")
    return "ABC" if did == "it32_wz" and mount != "C" else "ABCD"


def component(identity, digest):
    part = target_identity.resolve_component(identity, digest)
    if not part:
        raise ValueError("X5 子镜像与灯体版本不匹配")
    return part


@dataclass(frozen=True)
class Request:
    """The four transmitted power slots include explicit OFF sentinels.
    Host-only state is compared separately before accepting a reply.
    """

    digest: str
    tag: int
    channel: int
    radio_id: int
    levels: tuple[int, ...]
    page: int = 0

    def __post_init__(self):
        fields = (self.channel, self.radio_id, *self.levels)
        if (
            self.tag not in (CENTER, DIGITAL, INHIBIT)
            or len(self.levels) != 4
            or not 0 <= self.page < 4095
            or any(type(x) is not int or not 0 <= x <= 255 for x in fields)
        ):
            raise ValueError("Invalid X5 settings record")

    def receipt(self):
        value = self.tag + self.channel + self.radio_id
        for power in self.levels:
            value = (value * 5 + power) & 255
        def exchange(op, b):
            return bytes((op, b, (op + b + 1) & 255))

        if not self.page:
            return exchange(0xD2, value)
        hi, lo = divmod(self.page, 256)
        return exchange(0xD3, hi) + exchange(0xD4, lo) + exchange(0xD2, value ^ hi ^ lo)

    def accepts(self, reply):
        return isinstance(reply, (bytes, bytearray)) and reply == self.receipt()
