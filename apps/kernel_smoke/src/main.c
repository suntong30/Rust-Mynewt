/* SPDX-License-Identifier: Apache-2.0 */
#include <stdint.h>
#include <stdlib.h>
#include "sysinit/sysinit.h"
#include "os/os.h"
#include "marker_mode.h"
#if MYNEWT_VAL(BSP_SIMULATED)
#include <stdio.h>
#endif

/* Inspect these after sysinit on a board with a debugger. */
volatile uint32_t kernel_smoke_marker;
volatile uint32_t kernel_smoke_passed;

static unsigned callbacks;

static void
on_event(struct os_event *event)
{
    ++callbacks;
}

int
mynewt_main(int argc, char **argv)
{
    static struct os_eventq queue;
    static struct os_event event = { .ev_cb = on_event };
    static struct os_sem sem;
    sysinit();
    os_eventq_init(&queue);
    os_eventq_put(&queue, &event);
    os_eventq_put(&queue, &event);
    if (os_eventq_get_no_wait(&queue) != &event ||
        os_eventq_get_no_wait(&queue) != NULL) {
        __builtin_trap();
    }
    event.ev_cb(&event);
    if (callbacks != 1 || os_sem_init(&sem, 1) != OS_OK ||
        os_sem_pend(&sem, 0) != OS_OK || os_sem_get_count(&sem) != 0 ||
        os_sem_release(&sem) != OS_OK || os_sem_get_count(&sem) != 1) {
        __builtin_trap();
    }
#if RUST_MYNEWT_MARKER_ENABLED
    kernel_smoke_marker = rust_mynewt_marker(UINT32_C(0x01020304));
    if (kernel_smoke_marker != (UINT32_C(0x81018200) ^ OS_TICKS_PER_SEC)) {
        __builtin_trap();
    }
#endif
    kernel_smoke_passed = 1;
#if MYNEWT_VAL(BSP_SIMULATED)
    printf("kernel_smoke PASS rust=%d marker=0x%08x ticks=%u\n",
           RUST_MYNEWT_MARKER_ENABLED, (unsigned)kernel_smoke_marker,
           (unsigned)OS_TICKS_PER_SEC);
    exit(0);
#else
    os_eventq_loop(os_eventq_dflt_get());
#endif
}
