/* SPDX-License-Identifier: Apache-2.0 */
/* Host-only test entry linked with each real Newt native kernel. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include "os/mynewt.h"
#include "sysinit/sysinit.h"

extern uint32_t rust_kernel_contracts(void);
static struct os_task test_task;
static OS_TASK_STACK_DEFINE_NOSTATIC(test_stack, 8192);

static void
run_contracts(void *arg)
{
    uint32_t digest = rust_kernel_contracts();
    printf("rust-kernel-contracts %08lx\n", (unsigned long)digest);
    exit(0);
}

int
__wrap_mynewt_main(int argc, char **argv)
{
    sysinit();
    if (os_task_init(&test_task, "rust-contracts", run_contracts, NULL, 20,
                     OS_WAIT_FOREVER, test_stack, 8192) != 0) {
        exit(1);
    }
    for (;;) {
        os_time_delay(OS_TICKS_PER_SEC);
    }
}
