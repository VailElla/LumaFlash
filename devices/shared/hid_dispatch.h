/* Board adapters supply the volatile endpoint and RF operations. Keep their
 * order: PONG precedes the busy gate, and FIRE is never deferred. */
static void HID_HANDLER(void) {
    HID_INPUT
    u8 op=HID_RX[2], a=HID_RX[3], b=HID_RX[4], c=HID_RX[5];
    if (!HID_VALID(HID_COUNT, HID_RX, op, a, b, c)) return;
    if (op == HID_MIRROR) {
        HID_REPLY(a);
        return;
    }
    HID_ACQUIRE_TX
#ifdef HID_RECHECK_TX
    /* The OTG controller must recheck radio ownership after the first send. */
    if (op == HID_FIRE || op == HID_SHORT) {
        unsigned count = op == HID_FIRE && HID_REPEAT(a) ? 2 : 1;
        do {
            HID_SEND_SHORT(op == HID_FIRE ? HID_FIRE_CODE : a);
        } while (--count && HID_RECHECK_TX);
#else
    if (op == HID_FIRE) {
        HID_SEND_SHORT(HID_FIRE_CODE);
        if (HID_REPEAT(a)) HID_SEND_SHORT(HID_FIRE_CODE);
#endif
    } else if (op == HID_PROP) {
        if (HID_BAD_GROUP(a)) return;
        if (HID_BAD_POWER(b,c)) return;
        HID_SEND_PROP(a,b,c);
#ifndef HID_RECHECK_TX
    } else if (op == HID_SHORT) {
        HID_SEND_SHORT(a);
#endif
    } else if (op == HID_CHANNEL && HID_TUNER(a,b)) {
        HID_TUNE(a,b);
    }
}
