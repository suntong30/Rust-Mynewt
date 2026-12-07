/* SPDX-License-Identifier: Apache-2.0 */
/* Measurement-only package. The shipping bleprph target has no dependency on it. */
#include <assert.h>
#include "os/mynewt.h"
#include "mcu/cmsis_nvic.h"
#include "console/console.h"

enum { SAMPLE_COUNT = 1024, WARMUP = 32, STACK_WORDS = 256 };
struct sample {
    uint32_t handoff, irq_wake, mask_pair, read_pair;
};

static struct os_task receiver, sender;
static OS_TASK_STACK_DEFINE_NOSTATIC(receiver_stack, STACK_WORDS);
static OS_TASK_STACK_DEFINE_NOSTATIC(sender_stack, STACK_WORDS);
static struct os_sem ready;
static struct os_eventq queue;
static struct os_event event;
static struct hal_timer timer;
static volatile uint32_t handoff_start, interrupt_start, handoff_elapsed, irq_elapsed;
static volatile unsigned completed;
static struct sample samples[SAMPLE_COUNT];

static void
timer_irq(void *arg)
{
    interrupt_start = DWT->CYCCNT;
    assert(__get_IPSR() == (uint32_t)(16 + RTC0_IRQn));
    os_eventq_put(&queue, &event);
}

static void
receive(void *arg)
{
    for (;;) {
        int rc = os_sem_pend(&ready, OS_TIMEOUT_NEVER);
        uint32_t end = DWT->CYCCNT;
        assert(rc == OS_OK);
        handoff_elapsed = end - handoff_start;
        struct os_event *received = os_eventq_get(&queue);
        end = DWT->CYCCNT;
        assert(received == &event);
        irq_elapsed = end - interrupt_start;
        ++completed;
    }
}

static void
send(void *arg)
{
    os_time_delay(OS_TICKS_PER_SEC * 3);
    CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
    DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;
    uint32_t first = DWT->CYCCNT;
    os_time_delay(1);
    int counter_active = !(DWT->CTRL & DWT_CTRL_NOCYCCNT_Msk) && DWT->CYCCNT != first;
    for (unsigned i = 0; i < SAMPLE_COUNT + WARMUP; ++i) {
        os_sr_t sr;
        OS_ENTER_CRITICAL(sr);
        /* The higher priority task is ready, with PendSV pending on unmask. */
        int rc = os_sem_release(&ready);
        assert(rc == OS_OK);
        handoff_start = DWT->CYCCNT;
        OS_EXIT_CRITICAL(sr);
        /* receiver has preempted, sampled, then blocked on the event queue */
        assert(receiver.t_state == OS_TASK_SLEEP);
        rc = os_cputime_timer_relative(&timer, 2000);
        assert(rc == 0);
        while (completed == i) { /* lower-priority task stays runnable */ }
        uint32_t before = DWT->CYCCNT;
        OS_ENTER_CRITICAL(sr);
        OS_EXIT_CRITICAL(sr);
        uint32_t after = DWT->CYCCNT;
        uint32_t read1 = DWT->CYCCNT;
        uint32_t read2 = DWT->CYCCNT;
        if (i >= WARMUP) {
            samples[i-WARMUP] = (struct sample){handoff_elapsed, irq_elapsed, after-before, read2-read1};
        }
        /* Let the application process its BLE events between samples. */
        os_time_delay(1);
    }
    console_printf("M7 HANDOFFS %u\n", completed);
    if (!counter_active) {
        console_printf("M7 NO TIMINGS: inactive cycle counter\n");
        goto done;
    }
    console_printf("M7 BEGIN %u\n", (unsigned)SAMPLE_COUNT);
    for (unsigned i = 0; i < SAMPLE_COUNT; ++i) {
        const struct sample *s = &samples[i];
        console_printf("M7 S %u %lu %lu %lu %lu\n", i, (unsigned long)s->handoff,
                (unsigned long)s->irq_wake, (unsigned long)s->mask_pair, (unsigned long)s->read_pair);
    }
    struct os_task_info ti;
    struct os_task *t = NULL;
    while ((t = os_task_info_get_next(t, &ti)) != NULL) {
        console_printf("M7 STACK %s %u %u\n", ti.oti_name,
                (unsigned)(ti.oti_stkusage*sizeof(os_stack_t)), (unsigned)(ti.oti_stksize*sizeof(os_stack_t)));
    }
    struct os_mempool_info pi;
    struct os_mempool *pool = NULL;
    while ((pool = os_mempool_info_get_next(pool, &pi)) != NULL) {
        console_printf("M7 POOL %s %d %d %d %d\n", pi.omi_name, pi.omi_block_size,
                       pi.omi_num_blocks, pi.omi_num_free, pi.omi_min_free);
    }
    console_printf("M7 END\n");
done:
    for (;;) {
        os_time_delay(OS_TICKS_PER_SEC);
    }
}

void
m7_bench_init(void)
{
    os_sem_init(&ready, 0);
    os_eventq_init(&queue);
    os_cputime_timer_init(&timer, timer_irq, NULL);
    int rc = os_task_init(&receiver, "bench-rx", receive, NULL, 80, OS_WAIT_FOREVER,
                          receiver_stack, STACK_WORDS);
    assert(rc == OS_OK);
    rc = os_task_init(&sender, "bench-tx", send, NULL, 81, OS_WAIT_FOREVER, sender_stack, STACK_WORDS);
    assert(rc == OS_OK);
}
