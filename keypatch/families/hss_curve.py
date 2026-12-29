"""Low-end HSS extensions keep the timer period and calibrated upper anchor."""


def low_end(word, count, *, bits=8, floor=0, strategy="drop"):
    mask = (1 << bits) - 1
    drive = word & mask
    if count <= 0 or drive < floor:
        raise ValueError("invalid HSS anchor")

    def rounded(value):
        return (value + 25) // 50

    if strategy == "drop":
        values = [drive - rounded(drive * k) for k in range(count, 0, -1)]
    elif strategy == "absolute":
        values = [max(floor, rounded(drive * (50 - k))) for k in range(count, 0, -1)]
    elif strategy == "anchored":
        room = min(drive - floor, rounded(drive * min(count, 20)))
        values = [drive - (room * k + count // 2) // count for k in range(count, 0, -1)]
    else:
        raise ValueError(strategy)
    if values != sorted(values) or not floor <= values[0] <= values[-1] <= drive:
        raise ValueError("non-monotone HSS extension or period carry")
    return [word - drive + value for value in values]
