/* SPDX-License-Identifier: Apache-2.0 */
#include <assert.h>
#include "sched_platform.h"
#include "os/os_trace_api.h"

void rust_mynewt_sched_assert_failed(void) { assert(0 && "scheduler invariant"); }
void rust_mynewt_sched_assert_critical(void) { OS_ASSERT_CRITICAL(); }
void rust_mynewt_sched_trace_sleep(struct os_task *t) { os_trace_task_stop_ready(t, OS_TASK_SLEEP); }
void rust_mynewt_sched_trace_wakeup(struct os_task *t) { os_trace_task_start_ready(t); }
void rust_mynewt_sched_trace_remove(void) { os_trace_task_stop_exec(); }

void rust_mynewt_task_trace_created(const struct os_task *task)
{
    os_trace_task_create(task);
    os_trace_task_info(task);
}
void rust_mynewt_kernel_assert_failed(void) { assert(0 && "Mynewt kernel invariant"); }

#include "sysinit/sysinit.h"
void rust_mynewt_sysinit_check(int rc) { SYSINIT_PANIC_ASSERT(rc == 0); }
