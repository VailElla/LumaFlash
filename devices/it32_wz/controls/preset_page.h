/* A complete external bank. C uses four remote rows, the remaining
 * layouts reserve index zero for the local head and save only A-C. */
static int compatible(const volatile Scene *p) {
    if (p->width!=4u-MOUNT) return 0;
    for (unsigned i=0;i<p->width;i++) {
        unsigned m=p->mode[i],v=p->value[i];
        if (m==0) {
            int ev=(int8_t)v;
            if (ev< -18 || ev>18 || ev%2) return 0;
        } else if (m==1) {
            if (!lf_in_range(v,low()?130:70,boost())) return 0;
        } else if (m!=2 || v) return 0;
    }
    return 1;
}
static int scene_hit(int x,int y) {
    if (!PRESETS->page) return x>=77 && x<128 && y>=36 && y<64?PRESET:-1;
    if (x<0 || x>=320 || y<0 || y>=172) return -1;
    if (x<77 && y<35) return CLOSE;
    if (y>=40 && y<82) return PICK+x/80;
    if (y<124) return -1;
    return x<150?SAVE:x>=170?LOAD:-1;
}
static void choose_scene(unsigned item) {
    if (PRESETS->pending) return;
    if (item==PRESET && !PRESETS->page) {
        read_bank();
        PRESETS->page=1;
        PRESETS->status=BANK_READY;
    } else if (item<=CLOSE) {
        PRESETS->page=0;
    } else if (item>=PICK && item<PICK+4) {
        PRESETS->page=item-PICK+1;
        PRESETS->status=BANK_READY;
    } else if (item==SAVE || item==LOAD) {
        unsigned slot=PRESETS->page-1;
        if (slot>=4) return;
        volatile Scene *dst=&PRESETS->data.slot[slot];
        if (!ready() || B(0x20000b4au) || (B(MODES-1)&3)==2) PRESETS->status=BANK_CHECK;
        else if (!PRESETS->confirm && item==SAVE) {
            PRESETS->confirm=1;
            PRESETS->status=BANK_REPEAT;
            refresh();
            return;
        } else if (item==SAVE) {
            Scene row;
            clear(&row,sizeof(row));
            unsigned first=MOUNT;
            if (first>1) return;
            row.width=4-first;
            for (unsigned i=0;i<row.width;i++) {
                unsigned j=i+first,m=B(MODES+j);
                row.mode[i]=m;
                row.value[i]=m==0?B(0x20000b26u+j):m==1?B(MANUALS+j):0;
            }
            if (compatible(&row)) {
                for (unsigned i=0;i<sizeof(row);i++) ((volatile u8 *)dst)[i]=((u8 *)&row)[i];
                PRESETS->data.marker=MARKER;
                PRESETS->data.check=checksum(&PRESETS->data);
                PRESETS->pending=1;
                PRESETS->status=BANK_BUSY;
                B(SAVED)=0;  /* Force the native comparison to schedule a save. */
                DIRTY=1;
            } else PRESETS->status=BANK_CHECK;
        } else if (!dst->width) PRESETS->status=BANK_EMPTY;
        else if (!compatible(dst)) PRESETS->status=BANK_CHECK;
        else {
            unsigned first=MOUNT;
            for (unsigned i=0;i<dst->width;i++) {
                unsigned j=first+i,m=dst->mode[i];
                if (m==0) B(0x20000b26u+j)=dst->value[i];
                if (m==1) B(MANUALS+j)=dst->value[i];
                B(MODES+j)=m;
                B(0x20000b3cu+j)=m!=2;
            }
            PRESETS->status=BANK_READ;
            DIRTY=1;
        }
    }
    PRESETS->confirm=0;
    refresh();
}
static void draw_scene(u32 ctx) {
    const char *status[]={"Groups","Save again","Writing","Saved","Loaded",
                          "Empty","Check setup","Save failed"};
    unsigned page=PRESETS->page;
    const volatile Scene *p=&PRESETS->data.slot[page-1];
    box(ctx,(Area){0,0,319,171},0x0841,0);
    tile(ctx,(Area){1,0,76,34},"Back",0);
    caption(ctx,(Area){80,0,318,34},status[PRESETS->status],WHITE);
    for (unsigned i=0;i<4;i++) {
        unsigned x=80*i;
        char label[]="P1 -";
        label[1]+=i;
        if (PRESETS->data.slot[i].width) label[3]='+';
        tile(ctx,(Area){x+2,40,x+77,81},label,page==i+1);
        if (i<p->width) {
            unsigned m=p->mode[i];
            char desc[]="A TTL";
            desc[0]+=i;
            if (m==1) {desc[2]='M';desc[3]=0;}
            if (m==2) {desc[2]='O';desc[3]=desc[4]='F';}
            caption(ctx,(Area){x,85,x+79,121},desc,m==2?GREY:WHITE);
        }
    }
    tile(ctx,(Area){2,124,149,169},PRESETS->confirm?"Confirm":"Save",PRESETS->confirm);
    tile(ctx,(Area){170,124,317,169},"Load",p->width!=0);
}
