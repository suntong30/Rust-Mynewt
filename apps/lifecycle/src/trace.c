/* SPDX-License-Identifier: Apache-2.0 */
#include "os/mynewt.h"

#if MYNEWT_VAL(OS_SYSVIEW)
#include "sysview/vendor/SEGGER_SYSVIEW.h"

/* Capture only the operation selected by the test. Forward every trace. */
static struct os_task *watched_task;
static struct os_callout *watched_reset;
static unsigned phase;
void lifecycle_watch_task(struct os_task *t) { watched_task = t; phase = 0; }
int lifecycle_task_trace_ok(void) { watched_task = NULL; return phase == 2; }
void lifecycle_watch_reset(struct os_callout *c) { watched_reset = c; phase = 0; }
int lifecycle_reset_trace_ok(void) { watched_reset = NULL; return phase == 4; }

void __real_SEGGER_SYSVIEW_OnTaskCreate(U32);
void __real_SEGGER_SYSVIEW_SendTaskInfo(const SEGGER_SYSVIEW_TASKINFO *);
void __real_SEGGER_SYSVIEW_RecordU32x2(unsigned, U32, U32);
void __real_SEGGER_SYSVIEW_RecordU32(unsigned, U32);
void __real_SEGGER_SYSVIEW_RecordEndCall(unsigned);
void __real_SEGGER_SYSVIEW_RecordEndCallU32(unsigned, U32);

void __wrap_SEGGER_SYSVIEW_OnTaskCreate(U32 id) {
    if (watched_task && id == (U32)watched_task) { phase = phase == 0 ? 1 : 99; }
    __real_SEGGER_SYSVIEW_OnTaskCreate(id);
}
void __wrap_SEGGER_SYSVIEW_SendTaskInfo(const SEGGER_SYSVIEW_TASKINFO *info) {
    if (watched_task && info->TaskID == (U32)watched_task) {
        phase = phase == 1 && info->Prio == watched_task->t_prio &&
                info->sName == watched_task->t_name &&
                info->StackSize == watched_task->t_stacksize*sizeof(os_stack_t) ? 2 : 99;
    }
    __real_SEGGER_SYSVIEW_SendTaskInfo(info);
}
void __wrap_SEGGER_SYSVIEW_RecordU32x2(unsigned id, U32 a, U32 b) {
    if (watched_reset && id == OS_TRACE_ID_CALLOUT_RESET) {
        phase = phase == 0 && a == (U32)watched_reset && b == 99 ? 1 : 99;
    }
    __real_SEGGER_SYSVIEW_RecordU32x2(id, a, b);
}
void __wrap_SEGGER_SYSVIEW_RecordU32(unsigned id, U32 a) {
    if (watched_reset && id == OS_TRACE_ID_CALLOUT_STOP) {
        phase = phase == 1 && a == (U32)watched_reset ? 2 : 99;
    }
    __real_SEGGER_SYSVIEW_RecordU32(id, a);
}
void __wrap_SEGGER_SYSVIEW_RecordEndCall(unsigned id) {
    if (watched_reset && id == OS_TRACE_ID_CALLOUT_STOP) { phase = phase == 2 ? 3 : 99; }
    __real_SEGGER_SYSVIEW_RecordEndCall(id);
}
void __wrap_SEGGER_SYSVIEW_RecordEndCallU32(unsigned id, U32 result) {
    if (watched_reset && id == OS_TRACE_ID_CALLOUT_RESET) { phase = phase == 3 && result == OS_OK ? 4 : 99; }
    __real_SEGGER_SYSVIEW_RecordEndCallU32(id, result);
}
#endif
