/* SPDX-License-Identifier: Apache-2.0 */
#include "os/mynewt.h"
#if MYNEWT_VAL(OS_SYSVIEW)
#include "sysview/vendor/SEGGER_SYSVIEW.h"

/* Forward to the real recorder. Capture only the selected synchronous API pair. */
static struct {
    unsigned id, phase, nargs;
    U32 a, b, c, ret;
} watched;

static void watch(unsigned id, unsigned nargs, U32 a, U32 b, U32 c, U32 ret)
{
    watched.id = id;
    watched.nargs = nargs;
    watched.a = a;
    watched.b = b;
    watched.c = c;
    watched.ret = ret;
    watched.phase = 0;
}
static void entry(unsigned id, unsigned nargs, U32 a, U32 b, U32 c)
{
    if (id == watched.id) {
        watched.phase = watched.phase == 0 && watched.nargs == nargs &&
            watched.a == a && watched.b == b && watched.c == c ? 1 : 3;
    }
}
static void leave(unsigned id, U32 ret)
{
    if (id == watched.id) { watched.phase = watched.phase == 1 && watched.ret == ret ? 2 : 3; }
}
void __real_SEGGER_SYSVIEW_RecordU32(unsigned, U32);
void __real_SEGGER_SYSVIEW_RecordU32x2(unsigned, U32, U32);
void __real_SEGGER_SYSVIEW_RecordU32x3(unsigned, U32, U32, U32);
void __real_SEGGER_SYSVIEW_RecordEndCall(unsigned);
void __real_SEGGER_SYSVIEW_RecordEndCallU32(unsigned, U32);
void __wrap_SEGGER_SYSVIEW_RecordU32(unsigned id, U32 a)
{
    entry(id, 1, a, 0, 0);
    __real_SEGGER_SYSVIEW_RecordU32(id, a);
}
void __wrap_SEGGER_SYSVIEW_RecordU32x2(unsigned id, U32 a, U32 b)
{
    entry(id, 2, a, b, 0);
    __real_SEGGER_SYSVIEW_RecordU32x2(id, a, b);
}
void __wrap_SEGGER_SYSVIEW_RecordU32x3(unsigned id, U32 a, U32 b, U32 c)
{
    entry(id, 3, a, b, c);
    __real_SEGGER_SYSVIEW_RecordU32x3(id, a, b, c);
}
void __wrap_SEGGER_SYSVIEW_RecordEndCall(unsigned id)
{
    leave(id, 0);
    __real_SEGGER_SYSVIEW_RecordEndCall(id);
}
void __wrap_SEGGER_SYSVIEW_RecordEndCallU32(unsigned id, U32 ret)
{
    leave(id, ret);
    __real_SEGGER_SYSVIEW_RecordEndCallU32(id, ret);
}
int ipc_trace_contract(void)
{
    struct os_sem sem;
    struct os_mutex mu;
    struct os_event ev = {0};
    struct os_eventq q, *queues[] = { &q };
    os_eventq_init(&q);
    if (os_mutex_init(&mu) != OS_OK) { return 0; }
    watch(OS_TRACE_ID_SEM_INIT, 2, (U32)&sem, 3, 0, OS_OK);
    if (os_sem_init(&sem, 3) != OS_OK || watched.phase != 2) { return 0; }
    watch(OS_TRACE_ID_MUTEX_RELEASE, 1, (U32)&mu, 0, 0, OS_BAD_MUTEX);
    if (os_mutex_release(&mu) != OS_BAD_MUTEX || watched.phase != 2) { return 0; }
    watch(OS_TRACE_ID_EVENTQ_PUT, 2, (U32)&q, (U32)&ev, 0, 0);
    os_eventq_put(&q, &ev);
    if (watched.phase != 2) { return 0; }
    watch(OS_TRACE_ID_EVENTQ_POLL, 3, (U32)&q, 1, 4, (U32)&ev);
    if (os_eventq_poll(queues, 1, 4) != &ev || watched.phase != 2) { return 0; }
    watch(OS_TRACE_ID_EVENTQ_POLL_0TIMO, 2, (U32)&q, 1, 0, 0);
    if (os_eventq_poll(queues, 1, 0) || watched.phase != 2) { return 0; }
    watched.id = 0;
    return 1;
}
#endif
