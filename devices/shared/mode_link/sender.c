/* Foreground queue for dedicated radio controllers. All calls are to
 * the already-patched native transmitters. Do not touch the KEY or AR
 * choices when changing carrier, or copy an entire shooting profile. */
#include "codec.h"

typedef volatile u8 *Byte;
typedef volatile u32 *Word;
typedef void (*Call)(void);
typedef struct {
    u8 queued, channel, id, profile, index, active;
    u16 source;
    u32 edited, slice, sequence;
    Frame frame;
} Queue;
_Static_assert(sizeof(Queue)==32, "sender state");
typedef struct {
    Codec key;
    Queue *q;
    Byte link, paired, replay, channel, id, disabled, busy, exposure;
    Word clock, start;
    u8 *fifo;
    Call plain, private;
    void (*secure)(u32);
    void (*send)(u32,u32,u32);
    Call restore;
    u16 board;
    u8 station, first, mask, on, alternate, gate;
} Radio;

static unsigned enabled(const Radio *r) {
    unsigned n=*r->link & r->mask;
    return n==r->on || n==r->alternate;
}
static unsigned mode(const Radio *r) {
    if (*r->paired!=1) return 0;
    return 1+(r->secure && *r->replay==1);
}
static unsigned id(const Radio *r) {
    return r->disabled && *r->disabled ? 0 : (*r->id & 127);
}

void arm(const Radio *r) {
    Queue *q=r->q;
    q->queued=enabled(r) ? mode(r)+1 : 0;
    q->channel=*r->channel+r->first;
    q->id=id(r);
    q->edited=*r->clock;
    q->profile=0;
}

void service(const Radio *r) {
    Queue *q=r->q;
    if (!q->queued || q->active) return;
    u32 now=*r->clock, age=now-q->edited;
    if (age>LINK_EXPIRE || !enabled(r) || q->queued!=mode(r)+1 || q->channel!=*r->channel+r->first ||
        q->id!=id(r) || !q->channel || q->channel>32 || q->id>99 || q->sequence>=0xfffffe ||
        (q->profile && now-q->slice>LINK_ASSEMBLY)) {
        q->queued=q->profile=0;
        return;
    }
    if (age<100 || (r->busy && (*r->busy&r->gate)) ||
        (r->exposure && *r->exposure && now-*r->start<=250)) return;
    q->active=1;
    if (!q->profile) {
        if (!q->sequence) q->source=r->board^q->edited^(r->station<<14);
        q->frame.data=((u32)q->source<<16)|((0x3fu+q->queued)<<8)|0x4c;
        q->frame.serial=++q->sequence|((u32)r->station<<24);
        transform(&r->key,&q->frame,bind_address(q->channel,q->id),1);
        q->profile=r->secure ? 3 : 2;
        q->index=0;
        q->slice=now;
    }
    unsigned carrier=q->profile;
    u8 old[4];
    for (unsigned n=0;n<4;n++) old[n]=r->fifo[n];
    Call route=carrier==2 ? r->private : r->plain;
    for (unsigned n=0;n<3;n++) {
        unsigned i=q->index;
        if (carrier==3 && i) i--;
        unsigned value=((u8 *)&q->frame)[i];
        unsigned k=LINK_FIRST+i;
        unsigned data=0x50a9|(k<<16)|(value<<24);
        if (carrier==3) r->secure(data);
        else if (r->send) {
            route();
            r->send(0x50,k,value);
        } else {
            for (unsigned j=0;j<4;j++) r->fifo[j]=data>>(8*j);
            route();
        }
        if (++q->index==LINK_SIZE+(carrier==3)) {
            q->index=0;
            q->slice=now;
            if (!--q->profile) q->queued=0;
            break;
        }
        if (r->busy && (*r->busy&r->gate)) break;
    }
    for (unsigned n=0;n<4;n++) r->fifo[n]=old[n];
    if (r->restore) r->restore();
    q->active=0;
}
