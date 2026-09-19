/* Test hook for the Phase 3 x87 experiment.

   x87 rounding precision lives in the FPU control word, which belongs to the
   PROCESS, not to the compiled artifact. CPython sets it to 53-bit, which
   silently suppresses the very excess precision under test -- the first
   measurement returned a clean 0/40,000 and would have been reported as "x87 is
   inert". These let the oracle set it explicitly instead of inheriting it. */
unsigned x87_get_pc(void){
    unsigned short cw; __asm__ __volatile__("fnstcw %0" : "=m"(cw));
    return (cw >> 8) & 3u;                      /* 2 = 53-bit, 3 = 64-bit */
}
void x87_set_pc(unsigned p){
    unsigned short cw; __asm__ __volatile__("fnstcw %0" : "=m"(cw));
    cw = (unsigned short)((cw & ~0x0300u) | (p << 8));
    __asm__ __volatile__("fldcw %0" :: "m"(cw));
}
