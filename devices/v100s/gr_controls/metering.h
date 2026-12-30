
/* The group command has already had its exposure compensation applied.
 * B9 follows the mount's legacy scale. E5 is the final linear level.
 * Never infer a physical output from either. */
#include "../../shared/tcm.h"
#define TX_LINEAR (B(0x1000fe88) & 2u)
#define SHOT B(K_SHOT)
/* Do not add volatile reads to the other camera paths. */
#define MAIN_SHOT (SHOT == 10 || SHOT == 26 || ((MOUNT_O || MOUNT_C) && SHOT == 42))
static unsigned context(void) {
    return (SHOT == 26 ? 1 : 0) | TX_LINEAR;
}
static void discard_pending(void) {
    S->armed = S->collect = 0;
    for (unsigned i = 0; i < 5; i++) S->stage[i] = 0;
}
static void forget_meter(void) {
    discard_pending();
    for (unsigned i = 0; i < 5; i++) S->sample[i] = 0;
}
static void measure_frame(unsigned wire, unsigned cmd, unsigned val) {
    if (!(S->policy & TCM))
        return;
    if (wire == 0x50) {
        if (cmd == 0xb3) {
            /* Only B6's accepted exposure path opens a new collection. */
            discard_pending();
            S->collect = 1;
            S->since = W(K_CLOCK);
        } else if (cmd == 0xb4) {
            S->armed = lf_tcm_sealed(val, S->collect) && MAIN_SHOT;
            S->collect = 0;
        }
        return;
    }
    if (!S->collect || wire < 10 || wire >= 10 + 5 || !MAIN_SHOT)
        return;
    unsigned i = wire - 10;
    if (metered(i) && cmd == lf_tcm_key(TX_LINEAR)) {
        S->stage[i] = lf_tcm_packed(LF_TCM_SPEEDLITE((int)val, TX_LINEAR, SHOT == 26));
        S->staged_fec[i] = *compensation(i);
        S->staged_source[i] = context();
    }
}
/* Entered after the RC9 09/19 selection, ready check and transmit gates.
 * Hand the real short frame to the unmodified driver first. */
__attribute__((used, noinline)) static void completed(unsigned trigger) {
    if (!S->armed) return;
    if (trigger != 0x19) {
        discard_pending();
        return;
    }
    S->armed = 0;
    if (!TX || MULTI || !MAIN_SHOT || !(S->policy & TCM) ||
        S->identity != identity() || W(K_CLOCK) - S->since > 250) {
        discard_pending();
        return;
    }
    for (unsigned i = 0; i < 5; i++) {
        if (S->stage[i] && metered(i) && S->staged_fec[i] == *compensation(i) &&
            S->staged_source[i] == context()) {
            lf_tcm_publish(&S->sample_fec[i], &S->source[i], &S->sample[i],
                           S->staged_fec[i], S->staged_source[i], S->stage[i]);
            if (S->warning == i + 1) S->warning = 0;
        } else if (S->source[i] != context()) {
            S->sample[i] = 0;
        }
        S->stage[i] = 0;
    }
}
__attribute__((naked)) void gr_main(void) {
    __asm__ volatile("push {r4,lr}\n mov r4,r0\n ldr r12,=" STR(K_SHORT_SEND) "+1\n blx r12\n"
                     "push {r0,r1}\n mov r0,r4\n bl completed\n pop {r0,r1}\n pop {r4,pc}\n .ltorg");
}
#if K_STROBE
/* These three mounts dispatch the already loaded D5 instead of passing
 * 19 to the short-command sender. Stay after the native readiness gate. */
__attribute__((naked)) void gr_strobe(void) {
    __asm__ volatile("push {r4,lr}\n ldr r12,=" STR(K_STROBE) "+1\n blx r12\n"
                     "push {r0,r1}\n movs r0,#25\n bl completed\n pop {r0,r1}\n pop {r4,pc}\n .ltorg");
}
#endif
static unsigned consume(unsigned i) {
    if (i >= 5)
        return 0;
    unsigned valid = (S->policy & TCM) && S->identity == identity() &&
                     (S->source[i] & 2) == TX_LINEAR && (!MAIN_SHOT || S->source[i] == context());
    S->stage[i] = 0;
    return lf_tcm_consume(&S->sample[i], valid, S->sample_fec[i], *compensation(i));
}
