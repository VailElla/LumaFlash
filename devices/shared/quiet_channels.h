/* Short, foreground-only RSSI survey for manual-channel transmitters.
 * The caller must restore the tuning after each round, even on failure.
 * No packet decode, automatic channel change, or transmit request. */
#ifndef LF_QUIET_CHANNELS_H
#define LF_QUIET_CHANNELS_H

enum { QS_SAMPLE = 6, QS_ROUNDS = 4, QS_TOTAL = 32 * QS_ROUNDS, QS_ERROR = 255 };
struct Survey {
    u8 scores[32], order[32], picks[8], completed, selected;
    u16 sum;
};
static void survey_sort(volatile struct Survey *q) {
    /* Exchange order and quotas match the other panel families, including
     * tied scores spanning channels 16 and 17. */
    for (u8 i = 0; i < 32; ++i) q->order[i] = i+1;
    for (u8 i = 0; i < 31; ++i) {
        for (u8 j = i+1; j < 32; ++j) {
            if (q->scores[i] <= q->scores[j]) continue;
            u8 t = q->scores[i];
            q->scores[i] = q->scores[j];
            q->scores[j] = t;
            t = q->order[i];
            q->order[i] = q->order[j];
            q->order[j] = t;
        }
    }
    u8 budget[2] = {3,5}, n = 0;
    for (u8 i = 32; i && n < 8;) {
        u8 ch = q->order[--i], band = ch > 16;
        if (!budget[band]) continue;
        --budget[band];
        q->picks[n++] = ch;
    }
    q->selected = 0;
}
static void survey_add(volatile struct Survey *q, const u8 samples[QS_SAMPLE]) {
    u8 n = q->completed;
    if (n >= QS_TOTAL) return;
    u16 total = 0;
    u8 min = 255, max = 0;
    for (u8 i = 0; i < QS_SAMPLE; ++i) {
        u8 score = 75 - (signed char)samples[i] / 2;
        if (score < min) min = score;
        if (score > max) max = score;
        total += score;
    }
    q->sum = (n % QS_ROUNDS ? q->sum : 0) + ((total - min - max) >> 2);
    if ((n+1) % QS_ROUNDS == 0) q->scores[n / QS_ROUNDS] = q->sum / QS_ROUNDS;
    if (n+1 == QS_TOTAL) survey_sort(q);
    q->completed = n+1;
}
#endif
