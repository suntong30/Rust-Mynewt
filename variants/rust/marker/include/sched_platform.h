/* SPDX-License-Identifier: Apache-2.0 */
#ifndef RUST_MYNEWT_SCHED_PLATFORM_H
#define RUST_MYNEWT_SCHED_PLATFORM_H
#include "os/os.h"
void rust_mynewt_sched_assert_failed(void);
void rust_mynewt_sched_assert_critical(void);
void rust_mynewt_sched_trace_sleep(struct os_task *t);
void rust_mynewt_sched_trace_wakeup(struct os_task *t);
void rust_mynewt_sched_trace_remove(void);
void rust_mynewt_task_trace_created(const struct os_task *task);
void rust_mynewt_kernel_assert_failed(void);
void rust_mynewt_sysinit_check(int rc);
#endif
