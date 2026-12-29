/* Both boards provide cap(), boost(), THIRD, RANGE and the display ABI. */
static unsigned position(unsigned v) {
    unsigned z=cap();
    if (v==BOOST) return (THIRD?3*(z/10):z)+boost();
    if (v>z) return 0;
    return THIRD?(z-v)*3/10+(((z-v)*3%10>=5)?1:0):z-v;
}
static unsigned amount(unsigned pos) {
    unsigned n=cap(),last=THIRD?n/10*3:n;
    if (pos>last) return boost() && pos==last+1?BOOST:0;
    return THIRD?n-(pos*10+1)/3:n-pos;
}
static unsigned gauge(unsigned v) {
    return v==BOOST?cap()+1+boost():v>=cap()?1:cap()+1-v;
}
static void range(u32 obj,unsigned end) {
    if (obj) FN(RANGE,void,u32,int,int)(obj,0,end);
}
