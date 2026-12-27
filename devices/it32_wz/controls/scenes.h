/* Keep the 25 x 80-byte settings journal. Scene records have a different
 * leading byte, so the native boot scan skips them. A new bank is committed
 * only after a complete normal settings record, under the same flash lock. */
typedef struct {
    u8 width,mode[4],value[4];
} Scene;
typedef struct {
    u32 marker;
    Scene slot[4];
    u32 check;
} Bank;
typedef struct {
    u8 page,pending,confirm,status;
    Bank data;
} Page;
#define PRESETS ((volatile Page *)0x2001fc20u)
#define MARKER 0x31505753u
_Static_assert(sizeof(Bank)==44 && sizeof(Page)<=160, "WZ preset area");
enum { BANK_READY, BANK_REPEAT, BANK_BUSY, BANK_SAVED, BANK_READ,
       BANK_EMPTY, BANK_CHECK, BANK_FAILED };
enum { PRESET=32, CLOSE, SAVE, LOAD, PICK };

static u32 checksum(const volatile Bank *bank) {
    const volatile u8 *p=(const volatile u8 *)bank->slot;
    u32 n=0xffffffffu;
    for (unsigned i=0;i<sizeof(bank->slot);i++) {
        n^=p[i];
        for (unsigned bit=0;bit<8;bit++) n=(n>>1)^((n&1)?0xedb88320u:0);
    }
    return ~n;
}
static int read_bank(void) {
    for (unsigned i=25;i>0;i--) {
        const volatile Bank *p=(const volatile Bank *)(RECORDS+80u*(i-1));
        if (p->marker!=MARKER || p->check!=checksum(p)) continue;
        for (unsigned j=0;j<sizeof(Bank);j++)
            ((volatile u8 *)&PRESETS->data)[j]=((const volatile u8 *)p)[j];
        return 1;
    }
    clear((void *)&PRESETS->data,sizeof(Bank));
    return 0;
}
static unsigned reserve(unsigned slot) {
    /* Leave room for the normal settings first and the new bank second.
     * Ordinary saves require no extra slot until the native sector rolls. */
    while (slot<25 && (!erased_record(RECORDS+80u*slot) ||
           (PRESETS->pending && (slot==24 || !erased_record(RECORDS+80u*(slot+1)))))) slot++;
    if (slot==25 && !PRESETS->pending && read_bank()) PRESETS->pending=2;
    return slot;
}
static int write_word(u32 addr,u32 word) {
    W(0x40023c0cu)=0xf3;
    return !FN(0x08019da8u,u32,u32,u32,uint64_t)(2,addr,word) && W(addr)==word;
}
static void finish_bank(int complete) {
    if (!PRESETS->pending) return;
    u32 dest=WRITE_PTR;
    volatile Bank *b=&PRESETS->data;
    if (complete && INDEX<24 && dest==RECORDS+80u*(INDEX+1) && erased_record(dest) &&
        b->marker==MARKER && b->check==checksum(b)) {
        for (unsigned i=4;i<sizeof(Bank);i+=4)
            if (!write_word(dest+i,W((u32)b+i))) goto failed;
        if (write_word(dest,MARKER)) {
            PRESETS->pending=0;
            PRESETS->status=BANK_SAVED;
            return;
        }
    }
failed:
    PRESETS->pending=0;
    PRESETS->status=BANK_FAILED;
    read_bank();
}
