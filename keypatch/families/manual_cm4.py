"""Emit the BC range check before an M4 receiver publishes its first power byte."""


def ordinary(a, limit, name):
    """r2 contains a byte. FE has already gone through the head's OD policy."""
    if not 0 <= limit <= 130:
        raise ValueError("invalid manual floor")
    a.cmp_i(2, 130)
    a.bcc16("ls", name + "_valid")
    a.movs(2, 255)
    if limit < 130:
        a.b16(name + "_ready")
    a.label(name + "_valid")
    if limit < 130:
        a.cmp_i(2, limit)
        a.bcc16("ls", name + "_ready")
        a.movs(2, limit)
    a.label(name + "_ready")


def full(a, name):
    """If OD is unavailable, FE designates ordinary full power."""
    a.cmp_i(2, 254)
    a.bcc16("ne", name + "_plain")
    a.movs(2, 0)
    a.label(name + "_plain")
