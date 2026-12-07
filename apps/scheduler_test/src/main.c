/* SPDX-License-Identifier: Apache-2.0 */
#include <stdint.h>
#include "os/os.h"
#include "sysinit/sysinit.h"
#if MYNEWT_VAL(BSP_SIMULATED)
#include <stdio.h>
#include <stdlib.h>
#endif

extern os_time_t g_os_time, g_os_last_ctx_sw_time;
extern struct os_task_stailq g_os_task_list;

/* Read from the running ARM ELF by the emulator, or from a board debugger. */
volatile uint32_t sched_trace[24];
volatile uint32_t sched_trace_len, sched_test_pass, sched_failed_line;

static void
check(int ok, unsigned line)
{
    if (!ok) {
        sched_failed_line = line;
#if MYNEWT_VAL(BSP_SIMULATED)
        fprintf(stderr, "scheduler check failed at line %u, events=%u\n", line,
                (unsigned)sched_trace_len);
#endif
        __builtin_trap();
    }
}
#define CHECK(cond) check(!!(cond), __LINE__)

enum sched_event {
    READY_TIE_REORDERED = 1,
    SUSPEND_NESTED,
    COUNTERS_WRAPPED,
    DEADLINES_ORDERED,
    WAITERS_EXPIRED,
    ZERO_AND_NEVER,
    TASKS_REMOVED,
    MAIN_BEFORE_CREATE,
    HIGH_PREEMPTED,
    MAIN_AFTER_BLOCK,
    IPC_RELEASED_LOCKED,
    INNER_RESUME,
    HIGH_WOKEN,
    MAIN_AFTER_RESUME,
    TIMER_WOKE_HIGH,
    SEM_TIMED_OUT,
    MAIN_FINISHED
};

static void
event(enum sched_event id)
{
    os_sr_t sr;
    OS_ENTER_CRITICAL(sr);
    CHECK(sched_trace_len < sizeof(sched_trace) / sizeof(sched_trace[0]));
    sched_trace[sched_trace_len++] = id;
    OS_EXIT_CRITICAL(sr);
}

enum { STACK_WORDS = OS_STACK_ALIGN(384) };
static struct os_task a, b, c, high;
static os_stack_t stacks[4][STACK_WORDS] __attribute__((aligned(OS_STACK_ALIGNMENT)));
static struct os_sem gate;
static volatile unsigned finished;

#if MYNEWT_VAL(OS_SYSVIEW)
#include "sysview/vendor/SEGGER_SYSVIEW.h"
void __real_SEGGER_SYSVIEW_OnTaskStopReady(U32, unsigned);
void __real_SEGGER_SYSVIEW_OnTaskStartReady(U32);
void __real_SEGGER_SYSVIEW_OnTaskStopExec(void);
static uint8_t recorder[16];
static unsigned recorded, recording;
static void record(unsigned code)
{
    CHECK(recorded < sizeof(recorder));
    recorder[recorded++] = code;
}
void __wrap_SEGGER_SYSVIEW_OnTaskStopReady(U32 id, unsigned why)
{
    if (recording) {
        CHECK(why == OS_TASK_SLEEP && (id == (U32)&a || id == (U32)&b || id == (U32)&c));
        record(id == (U32)&a ? 1 : id == (U32)&b ? 2 : 3);
    }
    __real_SEGGER_SYSVIEW_OnTaskStopReady(id, why);
}
void __wrap_SEGGER_SYSVIEW_OnTaskStartReady(U32 id)
{
    if (recording) {
        CHECK(id == (U32)&a || id == (U32)&b || id == (U32)&c);
        record(id == (U32)&a ? 4 : id == (U32)&b ? 5 : 6);
    }
    __real_SEGGER_SYSVIEW_OnTaskStartReady(id);
}
void __wrap_SEGGER_SYSVIEW_OnTaskStopExec(void)
{
    if (recording) { record(7); }
    __real_SEGGER_SYSVIEW_OnTaskStopExec();
}
#endif

static void
unused_task(void *arg)
{
    CHECK(0); /* Test tasks with priorities below main must never preempt it. */
}

static void
validate_list(struct os_task_list *head)
{
    struct os_task **slot = &head->tqh_first;
    struct os_task *task;
    unsigned count = 0;
    TAILQ_FOREACH(task, head, t_os_list) {
        CHECK(task->t_os_list.tqe_prev == slot && *slot == task);
        slot = &task->t_os_list.tqe_next;
        CHECK(++count <= os_task_count());
    }
    CHECK(head->tqh_last == slot && *slot == NULL);
}

static void
queues(void)
{
    struct os_task *main = os_sched_get_current_task();
    struct os_task_obj waiters;
    struct os_task_list parked = TAILQ_HEAD_INITIALIZER(parked);
    os_sr_t sr;
    OS_ENTER_CRITICAL(sr);
    CHECK(os_task_init(&a, "a", unused_task, NULL, 170, OS_WAIT_FOREVER, stacks[0], STACK_WORDS) == 0);
    CHECK(os_task_init(&b, "b", unused_task, NULL, 171, OS_WAIT_FOREVER, stacks[1], STACK_WORDS) == 0);
    CHECK(os_task_init(&c, "c", unused_task, NULL, 172, OS_WAIT_FOREVER, stacks[2], STACK_WORDS) == 0);
    CHECK(g_current_task == main && os_sched_next_task() == main);
    b.t_prio = a.t_prio; /* Init enforces unique priorities. Resort can create a tie. */
    os_sched_resort(&b);
    CHECK(a.t_os_list.tqe_next == &b);
    os_sched_resort(&a);
    CHECK(b.t_os_list.tqe_next == &a);
    validate_list(&g_os_run_list);
#ifdef QUEUE_MACRO_DEBUG_TRACE
    CHECK(a.t_os_list.trace.lastfile && a.t_os_list.trace.prevfile && a.t_os_list.trace.prevline);
    CHECK(g_os_run_list.trace.lastfile && g_os_sleep_list.trace.lastfile);
#endif
    event(READY_TIE_REORDERED);

    os_sched_suspend();
    os_sched_suspend();
    CHECK(os_sched_sleep(&a, 1) == 0 && a.t_state == OS_TASK_READY);
    CHECK(os_sched_resume() == 1);
    CHECK(os_sched_resume() == 0 && os_arch_in_critical());
    event(SUSPEND_NESTED);

    os_time_t saved = g_os_time;
    os_time_t last = g_os_last_ctx_sw_time;
    /* Other packages can already have real deadlines. Park their queue while
     * the IRQ mask is held and restore it before allowing a clock interrupt. */
    TAILQ_SWAP(&parked, &g_os_sleep_list, os_task, t_os_list);
    CHECK(os_sched_wakeup_ticks(saved) == OS_TIMEOUT_NEVER);
    os_sched_set_current_task(&a);
    CHECK(g_current_task == &a);
    g_os_time = 1;
#if MYNEWT_VAL(OS_TASK_RUN_TIME_CPUTIME)
    uint32_t before = os_cputime_get32();
    g_os_time = before + UINT32_C(0x40000000);
#endif
    g_os_last_ctx_sw_time = UINT32_MAX;
    a.t_run_time = UINT32_MAX;
    b.t_ctx_sw_cnt = UINT32_MAX;
#if MYNEWT_VAL(BSP_SIMULATED) && MYNEWT_VAL(OS_CTX_SW_STACK_CHECK)
    if (getenv("RUST_MYNEWT_TEST_BAD_GUARD")) {
        a.t_stackbottom[MYNEWT_VAL(OS_CTX_SW_STACK_GUARD) - 1] ^= 1;
    }
#endif
    os_sched_ctx_sw_hook(&b);
    CHECK(b.t_ctx_sw_cnt == 0);
#if MYNEWT_VAL(OS_TASK_RUN_TIME_CPUTIME)
    CHECK(g_os_last_ctx_sw_time - before <= os_cputime_get32() - before);
    CHECK(a.t_run_time == UINT32_MAX + (g_os_last_ctx_sw_time - UINT32_MAX));
#else
    CHECK(a.t_run_time == 1 && g_os_last_ctx_sw_time == 1);
#endif
    os_sched_set_current_task(main);
    g_os_last_ctx_sw_time = last;
    event(COUNTERS_WRAPPED);

    g_os_time = UINT32_MAX - 1;
#if MYNEWT_VAL(OS_SYSVIEW)
    recording = 1;
#endif
    CHECK(os_sched_sleep(&c, OS_TIMEOUT_NEVER) == 0);
    CHECK(os_sched_sleep(&a, 2) == 0 && os_sched_sleep(&b, 2) == 0);
    CHECK(a.t_next_wakeup == 0 && a.t_os_list.tqe_next == &b && !c.t_os_list.tqe_next);
    CHECK(os_sched_insert(&a) == OS_EINVAL);
    os_sched_resort(&b);
    CHECK(os_sched_wakeup_ticks(g_os_time) == 2 && os_sched_wakeup_ticks(1) == 0);
    validate_list(&g_os_sleep_list);
    event(DEADLINES_ORDERED);

    /* A is the non-head waiter, B the head. Expiry must unlink both. */
    SLIST_INIT(&waiters.obj_head);
    SLIST_INSERT_HEAD(&waiters.obj_head, &a, t_obj_list);
    SLIST_INSERT_HEAD(&waiters.obj_head, &b, t_obj_list);
    a.t_obj = b.t_obj = &waiters;
    g_os_time = UINT32_MAX;
    os_sched_os_timer_exp();
    CHECK(a.t_state == OS_TASK_SLEEP && b.t_state == OS_TASK_SLEEP);
    g_os_time = 0;
    os_sched_os_timer_exp();
    CHECK(a.t_state == OS_TASK_READY && b.t_state == OS_TASK_READY && a.t_os_list.tqe_next == &b);
    CHECK(SLIST_EMPTY(&waiters.obj_head) && !a.t_obj && !b.t_obj &&
          !a.t_obj_list.sle_next && !b.t_obj_list.sle_next);
    CHECK(c.t_state == OS_TASK_SLEEP && os_sched_wakeup_ticks(0) == OS_TIMEOUT_NEVER);
    event(WAITERS_EXPIRED);
    CHECK(os_sched_sleep(&a, 0) == 0 && os_sched_wakeup_ticks(0) == 0);
    os_sched_os_timer_exp();
    CHECK(a.t_state == OS_TASK_READY && b.t_os_list.tqe_next == &a);
    CHECK(os_sched_wakeup(&c) == 0 && !(c.t_flags & OS_TASK_FLAG_NO_TIMEOUT));
    CHECK(os_sched_sleep(&c, OS_TIMEOUT_NEVER) == 0);
    event(ZERO_AND_NEVER);
    CHECK(os_task_remove(&b) == 0 && os_task_remove(&c) == 0 && os_task_remove(&a) == 0);
#if MYNEWT_VAL(OS_SYSVIEW)
    recording = 0;
    static const uint8_t expected[] = {3, 1, 2, 4, 5, 1, 4, 6, 3, 7, 7, 7};
    CHECK(recorded == sizeof(expected));
    for (unsigned i = 0; i < recorded; ++i) { CHECK(recorder[i] == expected[i]); }
#endif
    CHECK((b.t_flags & OS_TASK_FLAG_NO_TIMEOUT) && c.t_next_wakeup == 0);
#ifdef QUEUE_MACRO_DEBUG_TRASH
    CHECK((uintptr_t)a.t_os_task_list.stqe_next == UINTPTR_MAX);
    CHECK((uintptr_t)a.t_os_list.tqe_next == UINTPTR_MAX && (uintptr_t)a.t_os_list.tqe_prev == UINTPTR_MAX);
#endif
    struct os_task **slot = &g_os_task_list.stqh_first;
    while (*slot) {
        CHECK(*slot != &a && *slot != &b && *slot != &c);
        slot = &(*slot)->t_os_task_list.stqe_next;
    }
    CHECK(slot == g_os_task_list.stqh_last);
    validate_list(&g_os_sleep_list);
    validate_list(&g_os_run_list);
    g_os_time = saved;
    TAILQ_SWAP(&parked, &g_os_sleep_list, os_task, t_os_list);
    event(TASKS_REMOVED);
    OS_EXIT_CRITICAL(sr);
}

static void
worker(void *arg)
{
    CHECK(os_sched_get_current_task() == &high);
    event(HIGH_PREEMPTED);
    CHECK(os_sem_pend(&gate, OS_TIMEOUT_NEVER) == OS_OK);
    event(HIGH_WOKEN);
    os_time_t start = os_time_get();
    os_time_delay(3);
    CHECK(os_time_get() - start >= 3);
    event(TIMER_WOKE_HIGH);
    CHECK(os_sem_pend(&gate, 2) == OS_TIMEOUT);
    CHECK(!high.t_obj && !high.t_obj_list.sle_next);
    event(SEM_TIMED_OUT);
    finished = 1;
    (void)os_sem_pend(&gate, OS_TIMEOUT_NEVER);
    CHECK(0);
}

int
mynewt_main(int argc, char **argv)
{
    sysinit();
    queues();
    CHECK(os_sem_init(&gate, 0) == OS_OK);
    event(MAIN_BEFORE_CREATE);
    CHECK(os_task_init(&high, "high", worker, NULL, 31, OS_WAIT_FOREVER, stacks[3], STACK_WORDS) == 0);
    CHECK(high.t_state == OS_TASK_SLEEP && high.t_obj == &gate);
    event(MAIN_AFTER_BLOCK);
    os_sched_suspend();
    os_sched_suspend();
    CHECK(os_sem_release(&gate) == OS_OK && high.t_state == OS_TASK_READY);
    event(IPC_RELEASED_LOCKED);
    CHECK(os_sched_resume() == 1);
    event(INNER_RESUME);
    CHECK(os_sched_resume() == 0);
    event(MAIN_AFTER_RESUME);
    while (!finished) { /* Remain runnable. The platform timer must preempt main. */ }
    event(MAIN_FINISHED);
    sched_test_pass = 1;
#if MYNEWT_VAL(BSP_SIMULATED)
    printf("sched-trace");
    for (unsigned i = 0; i < sched_trace_len; ++i) {
        printf(" %u", (unsigned)sched_trace[i]);
    }
    puts("");
    exit(0);
#else
    os_eventq_loop(os_eventq_dflt_get());
#endif
}
