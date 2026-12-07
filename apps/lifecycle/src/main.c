/* SPDX-License-Identifier: Apache-2.0 */
#include <stdint.h>
#include <string.h>
#include "os/mynewt.h"
#include "sysinit/sysinit.h"
#if MYNEWT_VAL(BSP_SIMULATED)
#include <stdio.h>
#include <stdlib.h>
#else
#include "nrf.h"
#endif

extern uint8_t g_task_id;
extern os_time_t g_os_time;
extern struct os_callout_list g_callout_list;
volatile uint32_t lifecycle_trace[32], lifecycle_count, lifecycle_pass, lifecycle_failed;
volatile uint32_t timer_context, idle_requested;
static volatile int measure_idle;
enum step { BOOT = 1, TASK, LISTENER_A, LISTENER_B, WALL_CLOCK, CLOCK_WRAP,
            DIRECT, CALLBACK_A, CALLBACK_B, CALLOUTS, HIGH_WAIT, LOW_ARM,
            TIMER_ENTER, TIMER_POSTED, HIGH_EVENT, LOW_RESUMED, IDLE_WAKE };

static void check(int ok, unsigned line) {
    if (!ok) {
        lifecycle_failed = line;
#if MYNEWT_VAL(BSP_SIMULATED)
        fprintf(stderr, "lifecycle failure at %u, events=%u\n", line, (unsigned)lifecycle_count);
#endif
        __builtin_trap();
    }
}
#define CHECK(x) check(!!(x), __LINE__)
static void record(enum step s) {
    os_sr_t sr;
    OS_ENTER_CRITICAL(sr);
    CHECK(lifecycle_count < sizeof(lifecycle_trace)/sizeof(lifecycle_trace[0]));
    lifecycle_trace[lifecycle_count++] = s;
    OS_EXIT_CRITICAL(sr);
}

/* os_init has initialized both heads, before constructing the main task. */
os_error_t __real_os_arch_os_init(void);
os_error_t __wrap_os_arch_os_init(void) {
    CHECK(!os_started() && g_task_id == 0 && !g_os_task_list.stqh_first);
    CHECK(g_os_task_list.stqh_last == &g_os_task_list.stqh_first);
    CHECK(!g_callout_list.tqh_first && g_callout_list.tqh_last == &g_callout_list.tqh_first);
    os_time_t initial = os_time_get();
    os_time_advance(3);
    CHECK(os_time_get() == initial + 3);
    lifecycle_trace[lifecycle_count++] = BOOT;
    return __real_os_arch_os_init();
}
void __real_os_tick_idle(os_time_t ticks);
void __wrap_os_tick_idle(os_time_t ticks) {
    if (measure_idle && ticks > idle_requested) { idle_requested = ticks; }
    __real_os_tick_idle(ticks);
}

static struct os_task spare, high;
enum { WORDS = OS_STACK_ALIGN(512) };
static os_stack_t spare_stack[WORDS] __attribute__((aligned(OS_STACK_ALIGNMENT)));
static os_stack_t high_stack[WORDS] __attribute__((aligned(OS_STACK_ALIGNMENT)));
static int argument;
#if MYNEWT_VAL(OS_SYSVIEW)
void lifecycle_watch_task(struct os_task *);
int lifecycle_task_trace_ok(void);
void lifecycle_watch_reset(struct os_callout *);
int lifecycle_reset_trace_ok(void);
#endif
static void never_run(void *arg) { CHECK(0); }

static void tasks(void) {
    static const char name[] = "test task with a name larger than the public buffer";
    struct os_task_info info;
    struct os_task *cur = os_sched_get_current_task(), *t = NULL;
    CHECK(cur && !strcmp(cur->t_name, "main"));
    CHECK(os_task_remove(cur) == OS_INVALID_PARM);
    spare.t_state = 0xff;
    CHECK(os_task_remove(&spare) == OS_NOT_STARTED);
    uint8_t id = os_task_count();
#if MYNEWT_VAL(OS_SYSVIEW)
    lifecycle_watch_task(&spare);
#endif
    CHECK(os_task_init(&spare, name, never_run, &argument, 175, 100000, spare_stack, WORDS) == OS_OK);
#if MYNEWT_VAL(OS_SYSVIEW)
    CHECK(lifecycle_task_trace_ok());
#endif
    CHECK(spare.t_taskid == id && spare.t_func == never_run && spare.t_arg == &argument);
    CHECK(spare.t_stackbottom == spare_stack && os_task_stacktop_get(&spare) == spare_stack + WORDS);
    CHECK((uintptr_t)spare.t_stackbottom % OS_STACK_ALIGNMENT == 0 && spare_stack[0] == OS_STACK_PATTERN);
    /* Native saves its stack frame in the caller's range too. */
    CHECK(spare.t_stackptr >= spare_stack && spare.t_stackptr <= spare_stack + WORDS);
    memset(&info, 0xa5, sizeof(info));
    os_task_info_get(&spare, &info);
    unsigned untouched = 0;
    while (untouched < WORDS && spare_stack[untouched] == OS_STACK_PATTERN) { ++untouched; }
    CHECK(info.oti_stkusage == WORDS - untouched && info.oti_stksize == WORDS);
    CHECK(info.oti_prio == 175 && info.oti_taskid == id && info.oti_state == OS_TASK_READY);
    CHECK(info.oti_cswcnt == spare.t_ctx_sw_cnt && info.oti_runtime == spare.t_run_time);
    CHECK(info.oti_next_checkin - info.oti_last_checkin == 100000);
    CHECK(!strncmp(info.oti_name, name, sizeof(info.oti_name)-1) && !info.oti_name[sizeof(info.oti_name)-1]);
    int seen = 0;
    while ((t = os_task_info_get_next(t, &info)) != NULL) { seen += t == &spare; }
    CHECK(seen == 1);
    const unsigned flags[] = { OS_TASK_FLAG_SEM_WAIT, OS_TASK_FLAG_MUTEX_WAIT, OS_TASK_FLAG_EVQ_WAIT };
    for (unsigned i = 0; i < 3; ++i) {
        spare.t_flags = flags[i];
        CHECK(os_task_remove(&spare) == OS_EBUSY);
    }
    spare.t_flags = 0;
    spare.t_lockcnt = 1;
    CHECK(os_task_remove(&spare) == OS_EBUSY);
    spare.t_lockcnt = 0;
    CHECK(os_task_remove(&spare) == OS_OK && os_task_count() == (uint8_t)(id+1));
    /* Exercise the exported 8-bit ID boundary without consuming other tasks'
     * IDs. Interrupts stay masked and the temporary task never runs. */
    os_sr_t sr;
    OS_ENTER_CRITICAL(sr);
    os_sched_suspend();
    uint8_t saved_id = g_task_id;
    g_task_id = UINT8_MAX;
    for (unsigned i = 0; i < 2; ++i) {
        CHECK(os_task_init(&high, "id-wrap", never_run, NULL, 176, OS_WAIT_FOREVER,
                           high_stack, WORDS) == 0);
        CHECK(high.t_taskid == (uint8_t)(UINT8_MAX + i) && os_task_count() == i);
        CHECK(os_task_remove(&high) == 0);
    }
    g_task_id = saved_id;
    CHECK(os_sched_resume() == 0 && os_arch_in_critical());
    OS_EXIT_CRITICAL(sr);
    record(TASK);
}

static struct os_time_change_listener listener_a, listener_b, listener_c;
static struct os_timeval new_time = {41, 999999};
static struct os_timezone new_zone = {15, 1};
static int was_set;
static void changed(const struct os_time_change_info *info, void *arg) {
    CHECK(!os_arch_in_critical() && info->tci_newly_synced == !was_set);
    CHECK(info->tci_cur_tv == &new_time && info->tci_cur_tz == &new_zone);
    /* The previous-value pointers refer to the live bases, already updated. */
    CHECK(info->tci_prev_tv->tv_sec == 41 && info->tci_prev_tz->tz_minuteswest == 15);
    record(arg == &listener_a ? LISTENER_A : LISTENER_B);
}
static void clocks(void) {
    struct os_timeval tv, up;
    struct os_timezone tz;
    was_set = os_time_is_set();
    listener_a.tcl_fn = listener_b.tcl_fn = listener_c.tcl_fn = changed;
    listener_a.tcl_arg = &listener_a;
    listener_b.tcl_arg = &listener_b;
    CHECK(os_time_change_remove(&listener_a) == SYS_ENOENT);
    os_time_change_listen(&listener_a);
    os_time_change_listen(&listener_b);
    CHECK(os_settimeofday(NULL, NULL) == 0);
    CHECK(os_settimeofday(&new_time, &new_zone) == 0 && os_time_is_set());
    /* At this SHA removing a non-head tail leaves the append slot on it. */
    CHECK(os_time_change_remove(&listener_b) == 0);
    os_time_change_listen(&listener_c);
    CHECK(os_time_change_remove(&listener_c) == SYS_ENOENT && os_time_change_remove(&listener_a) == 0);
    CHECK(os_gettimeofday(&tv, &tz) == 0 && tz.tz_minuteswest == 15 && tz.tz_dsttime == 1);
    CHECK(tv.tv_sec >= 41);
    CHECK(os_settimeofday(NULL, &new_zone) == 0 && os_gettimeofday(NULL, NULL) == 0);
    const uint32_t inputs[] = {0, 1, 999, 1000, 1001, UINT32_MAX};
    for (unsigned i = 0; i < sizeof(inputs)/sizeof(inputs[0]); ++i) {
        uint32_t x = inputs[i], out = 0xabcdef01;
        uint64_t want = (uint64_t)x * OS_TICKS_PER_SEC / 1000;
        CHECK(os_time_ms_to_ticks(x, &out) == (want > UINT32_MAX ? OS_EINVAL : 0));
        CHECK(out == (want > UINT32_MAX ? 0xabcdef01 : (uint32_t)want));
        want = (uint64_t)x * 1000 / OS_TICKS_PER_SEC;
        out = 0xabcdef01;
        CHECK(os_time_ticks_to_ms(x, &out) == (want > UINT32_MAX ? OS_EINVAL : 0));
        CHECK(out == (want > UINT32_MAX ? 0xabcdef01 : (uint32_t)want));
    }
    record(WALL_CLOCK);

    struct os_task_list parked = TAILQ_HEAD_INITIALIZER(parked);
    struct os_callout_list timers = TAILQ_HEAD_INITIALIZER(timers);
    os_sr_t sr;
    OS_ENTER_CRITICAL(sr);
    os_sched_suspend();
    TAILQ_SWAP(&parked, &g_os_sleep_list, os_task, t_os_list);
    TAILQ_SWAP(&timers, &g_callout_list, os_callout, c_next);
    os_settimeofday(&new_time, NULL);
    os_time_advance(1);
    os_gettimeofday(&tv, NULL);
    CHECK(tv.tv_sec == 42 && tv.tv_usec == 1000000/OS_TICKS_PER_SEC - 1);
    os_time_t start = os_time_get(), base = start;
    os_settimeofday(&new_time, NULL);
    os_get_uptime(&up);
    int64_t expected = 0;
    const int steps[] = { INT32_MAX, 2, INT32_MAX };
    for (unsigned i = 0; i < 3; ++i) {
        os_time_t prev = os_time_get();
        os_time_advance(steps[i]);
        os_time_t now = os_time_get();
        CHECK(now == prev + (uint32_t)steps[i]);
        if ((now ^ prev) >> 31) {
            os_time_t d = now - base;
            expected += (int64_t)(d / OS_TICKS_PER_SEC)*1000000 +
                        (int64_t)(d % OS_TICKS_PER_SEC)*(1000000/OS_TICKS_PER_SEC);
            base = now;
        }
    }
    os_time_t d = os_time_get()-base;
    expected += (int64_t)(d / OS_TICKS_PER_SEC)*1000000 + (int64_t)(d % OS_TICKS_PER_SEC)*(1000000/OS_TICKS_PER_SEC);
    CHECK(os_time_get() == start && os_get_uptime_usec() == up.tv_sec*1000000+up.tv_usec+expected);
    os_gettimeofday(&tv, NULL);
    CHECK(tv.tv_sec*1000000+tv.tv_usec == new_time.tv_sec*1000000+new_time.tv_usec+expected);
    TAILQ_SWAP(&timers, &g_callout_list, os_callout, c_next);
    TAILQ_SWAP(&parked, &g_os_sleep_list, os_task, t_os_list);
    os_time_advance(0);
    os_time_delay(0);
    CHECK(os_sched_resume() == 0 && os_arch_in_critical());
    OS_EXIT_CRITICAL(sr);
    record(CLOCK_WRAP);
}

static struct os_eventq queue;
static struct os_callout ca, cb, direct, sibling;
static void dispatched(struct os_event *ev) {
    struct os_callout *co = ev->ev_arg;
    CHECK(ev == &co->c_ev && !os_callout_queued(co));
    if (co == &direct) {
        /* Move an equally-due sibling from inside the direct callback. */
        CHECK(os_callout_queued(&sibling));
        os_callout_stop(&sibling);
        CHECK(os_callout_reset(&sibling, 3) == 0);
    }
    record(co == &ca ? CALLBACK_A : co == &cb ? CALLBACK_B : DIRECT);
}
static void callouts(void) {
    struct os_callout_list parked = TAILQ_HEAD_INITIALIZER(parked);
    os_sr_t sr;
    OS_ENTER_CRITICAL(sr);
    TAILQ_SWAP(&parked, &g_callout_list, os_callout, c_next);
    os_time_t saved = g_os_time;
    g_os_time = UINT32_MAX-1;
    os_eventq_init(&queue);
    os_callout_init(&ca, &queue, dispatched, &ca);
    os_callout_init(&cb, &queue, dispatched, &cb);
    os_callout_init(&direct, &queue, dispatched, &direct);
    os_callout_init(&sibling, &queue, dispatched, &sibling);
    CHECK(os_callout_wakeup_ticks(g_os_time) == OS_TIMEOUT_NEVER);
#if MYNEWT_VAL(OS_SYSVIEW) && MYNEWT_VAL(OS_SYSVIEW_TRACE_CALLOUT)
    lifecycle_watch_reset(&cb);
#endif
    CHECK(os_callout_reset(&cb, 99) == 0);
#if MYNEWT_VAL(OS_SYSVIEW) && MYNEWT_VAL(OS_SYSVIEW_TRACE_CALLOUT)
    CHECK(lifecycle_reset_trace_ok());
#endif
    CHECK(os_callout_reset(&ca, 2) == 0);
    CHECK(os_callout_reset(&cb, 2) == 0 && ca.c_next.tqe_next == &cb);
#ifdef QUEUE_MACRO_DEBUG_TRACE
    CHECK(ca.c_next.trace.lastfile && cb.c_next.trace.prevfile && cb.c_next.trace.lastline);
    CHECK(g_callout_list.trace.lastfile);
#endif
    CHECK(cb.c_next.tqe_prev == &ca.c_next.tqe_next && g_callout_list.tqh_last == &cb.c_next.tqe_next);
    CHECK(os_callout_reset(&ca, UINT32_MAX) == OS_EINVAL && ca.c_ticks == 0);
    CHECK(os_callout_wakeup_ticks(g_os_time) == 2 && os_callout_remaining_ticks(&ca, 1) == 0);
    CHECK(os_callout_reset(&direct, 0) == 0 && direct.c_ticks == UINT32_MAX);
    /* reset requires a queue; tick also supports a direct callback on an armed entry. */
    CHECK(os_callout_reset(&sibling, 0) == 0);
    direct.c_evq = NULL;
    g_os_time++;
    os_callout_tick();
    CHECK(!os_eventq_get_no_wait(&queue) && os_callout_queued(&sibling) && sibling.c_ticks == 2);
    os_callout_stop(&sibling);
    g_os_time++;
    os_callout_tick();
    CHECK(ca.c_ev.ev_queued && cb.c_ev.ev_queued);
    os_eventq_run(&queue);
    os_eventq_run(&queue);
    CHECK(os_callout_reset(&cb, 1) == 0);
    os_callout_stop(&cb);
    CHECK(!os_callout_queued(&cb) && OS_TIMEOUT_NEVER == os_callout_wakeup_ticks(g_os_time));
    CHECK(os_callout_reset(&ca, 1) == 0);
    ++g_os_time;
    os_callout_tick();
    CHECK(ca.c_ev.ev_queued);
    CHECK(os_callout_reset(&ca, 3) == 0 && !ca.c_ev.ev_queued && os_callout_queued(&ca));
    os_callout_stop(&ca);
    CHECK(os_callout_reset(&ca, 1) == 0);
    ++g_os_time;
    os_callout_tick();
    CHECK(ca.c_ev.ev_queued);
    os_callout_stop(&ca);
    CHECK(!ca.c_ev.ev_queued && !os_eventq_get_no_wait(&queue));
#ifdef QUEUE_MACRO_DEBUG_TRASH
    CHECK((uintptr_t)ca.c_next.tqe_next == UINTPTR_MAX && !ca.c_next.tqe_prev);
#endif
    CHECK(g_callout_list.tqh_last == &g_callout_list.tqh_first);
    g_os_time = saved;
    TAILQ_SWAP(&parked, &g_callout_list, os_callout, c_next);
    OS_EXIT_CRITICAL(sr);
    record(CALLOUTS);
}

static struct os_eventq high_queue;
static struct os_event irq_event;
static struct hal_timer timer;
static volatile unsigned received;
static void timer_fired(void *arg) {
    CHECK(arg == &irq_event && high.t_state == OS_TASK_SLEEP);
#if MYNEWT_VAL(BSP_SIMULATED)
    CHECK(!os_arch_in_isr()); /* native HAL delivers on its timer task */
#else
    timer_context = __get_IPSR();
    CHECK(os_arch_in_isr() && timer_context == 16 + TIMER0_IRQn);
#endif
    record(TIMER_ENTER);
    os_eventq_put(&high_queue, &irq_event);
    record(TIMER_POSTED);
}
static void worker(void *arg) {
    for (unsigned i = 0; i < 3; ++i) {
        record(HIGH_WAIT);
        CHECK(os_eventq_get(&high_queue) == &irq_event && !os_arch_in_isr());
        record(HIGH_EVENT);
        ++received;
    }
    (void)os_eventq_get(&high_queue);
    CHECK(0);
}

int mynewt_main(int argc, char **argv) {
    sysinit();
    tasks();
    clocks();
    callouts();
    os_eventq_init(&high_queue);
    CHECK(os_task_init(&high, "high", worker, NULL, 31, OS_WAIT_FOREVER, high_stack, WORDS) == 0);
    os_cputime_timer_init(&timer, timer_fired, &irq_event);
    for (unsigned i = 0; i < 3; ++i) {
        CHECK(high.t_state == OS_TASK_SLEEP);
        record(LOW_ARM);
        CHECK(os_cputime_timer_relative(&timer, 3000) == 0);
        while (received == i) { /* Keep the lower-priority task runnable. */ }
        record(LOW_RESUMED);
    }
    CHECK(high.t_ctx_sw_cnt >= 4 && high_stack[0] == OS_STACK_PATTERN);
    os_time_t before = os_time_get();
    measure_idle = 1;
    os_time_delay(20);
    measure_idle = 0;
    CHECK(os_time_get() - before >= 20);
#if !MYNEWT_VAL(BSP_SIMULATED)
    CHECK(idle_requested > 0);
#endif
    record(IDLE_WAKE);
    lifecycle_pass = 1;
#if MYNEWT_VAL(BSP_SIMULATED)
    printf("lifecycle-trace");
    for (unsigned i = 0; i < lifecycle_count; ++i) { printf(" %u", (unsigned)lifecycle_trace[i]); }
    puts("");
    exit(0);
#else
    os_eventq_loop(os_eventq_dflt_get());
#endif
}
