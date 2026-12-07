/* SPDX-License-Identifier: Apache-2.0 */
#include "os/mynewt.h"
#if MYNEWT_VAL(OS_SYSVIEW_TRACE_MEMPOOL) && MYNEWT_VAL(OS_SYSVIEW_TRACE_MBUF)
#include <string.h>
#include "sysview/vendor/SEGGER_SYSVIEW.h"
struct sample {
    unsigned id, args;
    U32 a, b;
};
static struct sample samples[14];
static unsigned enabled, count;
static void record(unsigned id, unsigned args, U32 a, U32 b)
{
    if (enabled && (id == OS_TRACE_ID_MEMBLOCK_GET || id == OS_TRACE_ID_MEMBLOCK_PUT ||
                    id == OS_TRACE_ID_MEMBLOCK_PUT_FROM_CB || id == OS_TRACE_ID_MBUF_GET ||
                    id == OS_TRACE_ID_MBUF_GET_PKTHDR || id == OS_TRACE_ID_MBUF_FREE ||
                    id == OS_TRACE_ID_MBUF_FREE_CHAIN)) {
        if (count < 14) {
            samples[count] = (struct sample){id, args, a, b};
        }
        ++count;
    }
}
void __real_SEGGER_SYSVIEW_RecordU32(unsigned, U32);
void __real_SEGGER_SYSVIEW_RecordU32x2(unsigned, U32, U32);
void __real_SEGGER_SYSVIEW_RecordEndCallU32(unsigned, U32);
void __wrap_SEGGER_SYSVIEW_RecordU32(unsigned id, U32 a)
{
    record(id, 1, a, 0);
    __real_SEGGER_SYSVIEW_RecordU32(id, a);
}
void __wrap_SEGGER_SYSVIEW_RecordU32x2(unsigned id, U32 a, U32 b)
{
    record(id, 2, a, b);
    __real_SEGGER_SYSVIEW_RecordU32x2(id, a, b);
}
void __wrap_SEGGER_SYSVIEW_RecordEndCallU32(unsigned id, U32 a)
{
    record(id, 0, a, 0);
    __real_SEGGER_SYSVIEW_RecordEndCallU32(id, a);
}
int memory_trace_contract(struct os_mbuf_pool *p)
{
    U32 pool = (U32)p, mp = (U32)p->omp_pool, block = (U32)SLIST_FIRST(p->omp_pool);
    const struct sample expected[] = {
        {OS_TRACE_ID_MBUF_GET_PKTHDR, 2, pool, 3},
        {OS_TRACE_ID_MBUF_GET, 2, pool, 0},
        {OS_TRACE_ID_MEMBLOCK_GET, 1, mp, 0},
        {OS_TRACE_ID_MEMBLOCK_GET, 0, block, 0},
        {OS_TRACE_ID_MBUF_GET, 0, block, 0},
        {OS_TRACE_ID_MBUF_GET_PKTHDR, 0, block, 0},
        {OS_TRACE_ID_MBUF_FREE_CHAIN, 1, block, 0},
        {OS_TRACE_ID_MBUF_FREE, 1, block, 0},
        {OS_TRACE_ID_MEMBLOCK_PUT, 2, mp, block},
        {OS_TRACE_ID_MEMBLOCK_PUT_FROM_CB, 2, mp, block},
        {OS_TRACE_ID_MEMBLOCK_PUT_FROM_CB, 0, 0, 0},
        {OS_TRACE_ID_MEMBLOCK_PUT, 0, 0, 0},
        {OS_TRACE_ID_MBUF_FREE, 0, 0, 0},
        {OS_TRACE_ID_MBUF_FREE_CHAIN, 0, 0, 0},
    };
    enabled = 1;
    struct os_mbuf *m = os_mbuf_get_pkthdr(p, 3);
    int rc = m ? os_mbuf_free_chain(m) : -1;
    enabled = 0;
    return rc == 0 && count == 14 && !memcmp(samples, expected, sizeof expected);
}
#endif
