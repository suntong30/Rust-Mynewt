/* SPDX-License-Identifier: Apache-2.0 */
#include <stdint.h>
#include "os/mynewt.h"
#include "sysinit/sysinit.h"
#if MYNEWT_VAL(BSP_SIMULATED)
#include <stdio.h>
#include <stdlib.h>
#else
#include "nrf.h"
#endif

volatile os_time_t ipc_wait_ticks[3];
volatile uint32_t ipc_failed, ipc_pass, ipc_irq, ipc_count, ipc_trace[40];
enum step {
    BOOT = 1, SEM_TIMEOUT, SEM_WAIT_LOW, SEM_WAIT_HIGH, SEM_HIGH, SEM_LOW,
    LOCK_NESTED, HIGH_BLOCKS, OWNER_BOOSTED, HIGH_TIMEOUT, MEDIUM_READY,
    PARTIAL_RELEASE, HIGH_OWNS, MEDIUM_RUNS, OWNER_RESTORED, QUEUE_OPS,
    POLL_TIMEOUT, POLL_BLOCKS, IRQ_POST, IRQ_DONE, POLL_A, POLL_B,
    CANCEL_BEFORE_RUN, REBLOCKED, CALLBACK, FINISH, TIE_LOW, TIE_HIGH
};
static void check(int ok, unsigned line)
{
    if (!ok) {
        ipc_failed = line;
#if MYNEWT_VAL(BSP_SIMULATED)
        fprintf(stderr, "IPC assertion at %u after %u events\n", line, (unsigned)ipc_count);
#endif
        __builtin_trap();
    }
}
#define CHECK(x) check(!!(x), __LINE__)
static void record(enum step id)
{
    os_sr_t sr;
    OS_ENTER_CRITICAL(sr);
    CHECK(ipc_count < sizeof(ipc_trace) / sizeof(ipc_trace[0]));
    ipc_trace[ipc_count++] = id;
    OS_EXIT_CRITICAL(sr);
}

static struct os_sem resource, medium_gate, tie_gate;
static struct os_mutex lock, tie_lock;
static struct os_task sem_hi, sem_lo, high, medium, poller, consumer;
static struct os_task *owner;
enum { WORDS = OS_STACK_ALIGN(512) };
static os_stack_t stacks[6][WORDS] __attribute__((aligned(OS_STACK_ALIGNMENT)));
static unsigned stack_index;
static void start(struct os_task *t, const char *name, os_task_func_t fn, void *arg, uint8_t prio)
{
    CHECK(stack_index < 6);
    CHECK(os_task_init(t, name, fn, arg, prio, OS_WAIT_FOREVER, stacks[stack_index++], WORDS) == OS_OK);
}
static void park(void) { os_time_delay(OS_TIMEOUT_NEVER); CHECK(0); }

os_error_t __real_os_arch_os_init(void);
os_error_t __wrap_os_arch_os_init(void)
{
    CHECK(!os_started());
    CHECK(os_sem_init(&resource, 0) == OS_OK && os_mutex_init(&lock) == OS_OK);
    CHECK(os_sem_pend(NULL, 0) == OS_NOT_STARTED && os_sem_release(NULL) == OS_NOT_STARTED);
    CHECK(os_mutex_pend(NULL, 0) == OS_NOT_STARTED && os_mutex_release(NULL) == OS_NOT_STARTED);
    /* The native signal mask is initialized by the following architecture call. */
    ipc_trace[ipc_count++] = BOOT;
    return __real_os_arch_os_init();
}

static void sem_waiter(void *arg)
{
    struct os_task *self = os_sched_get_current_task();
    record(self == &sem_hi ? SEM_WAIT_HIGH : SEM_WAIT_LOW);
    CHECK(os_sem_pend(&resource, OS_TIMEOUT_NEVER) == OS_OK);
    CHECK(!self->t_obj && !(self->t_flags & OS_TASK_FLAG_SEM_WAIT));
    record(self == &sem_hi ? SEM_HIGH : SEM_LOW);
    if (self == &sem_lo) {
        CHECK(os_mutex_pend(&tie_lock, 0) == OS_OK);
        CHECK(os_sem_pend(&resource, OS_TIMEOUT_NEVER) == OS_OK);
        record(TIE_LOW);
        CHECK(os_mutex_release(&tie_lock) == OS_OK && self->t_prio == 47);
    } else {
        CHECK(os_sem_pend(&tie_gate, OS_TIMEOUT_NEVER) == OS_OK);
        CHECK(os_mutex_pend(&tie_lock, 3) == OS_TIMEOUT && sem_lo.t_prio == self->t_prio);
        CHECK(os_sem_pend(&resource, OS_TIMEOUT_NEVER) == OS_OK);
        record(TIE_HIGH);
    }
    park();
}
static void semaphores(void)
{
    CHECK(os_sem_init(NULL, 0) == OS_INVALID_PARM && os_sem_pend(NULL, 1) == OS_INVALID_PARM);
    resource._pad = 0xabad;
    CHECK(os_sem_init(&resource, UINT16_MAX) == OS_OK && resource._pad == 0xabad);
    CHECK(os_sem_release(&resource) == OS_OK && os_sem_get_count(&resource) == 0);
    CHECK(os_sem_pend(&resource, 0) == OS_TIMEOUT);
    os_time_t before = os_time_get();
    CHECK(os_sem_pend(&resource, 3) == OS_TIMEOUT && SLIST_EMPTY(&resource.sem_head));
    ipc_wait_ticks[0] = os_time_get() - before;
    CHECK(ipc_wait_ticks[0] >= 3);
    record(SEM_TIMEOUT);
    CHECK(os_sem_init(&tie_gate, 0) == OS_OK && os_mutex_init(&tie_lock) == OS_OK);
    start(&sem_lo, "sem-low", sem_waiter, NULL, 47);
    start(&sem_hi, "sem-high", sem_waiter, NULL, 31);
    CHECK(SLIST_FIRST(&resource.sem_head) == &sem_hi && SLIST_NEXT(&sem_hi, t_obj_list) == &sem_lo);
    CHECK(sem_hi.t_sem == &resource && sem_lo.t_sem == &resource);
    CHECK(os_sem_release(&resource) == OS_OK && SLIST_FIRST(&resource.sem_head) == &sem_lo);
    CHECK(os_sem_release(&resource) == OS_OK && tie_lock.mu_owner == &sem_lo);
    /* The donor times out on the sleeping owner's mutex. Both now wait on the
     * semaphore at the same effective priority, using only public IPC APIs. */
    CHECK(os_sem_release(&tie_gate) == OS_OK);
    os_time_delay(8);
    CHECK(sem_lo.t_prio == sem_hi.t_prio && sem_lo.t_sem == &resource && sem_hi.t_sem == &resource);
    CHECK(SLIST_FIRST(&resource.sem_head) == &sem_lo && SLIST_NEXT(&sem_lo, t_obj_list) == &sem_hi);
    CHECK(os_sem_release(&resource) == OS_OK && SLIST_FIRST(&resource.sem_head) == &sem_hi);
    CHECK(os_sem_release(&resource) == OS_OK && SLIST_EMPTY(&resource.sem_head));
    CHECK(os_sem_get_count(&resource) == 0 && os_sem_release(NULL) == OS_INVALID_PARM);
}
static volatile unsigned medium_ran;
static void medium_waiter(void *arg)
{
    CHECK(os_sem_pend(&medium_gate, OS_TIMEOUT_NEVER) == OS_OK);
    medium_ran++;
    record(MEDIUM_RUNS);
    park();
}
static void lock_waiter(void *arg)
{
    CHECK(os_mutex_release(&lock) == OS_BAD_MUTEX);
    CHECK(os_mutex_pend(&lock, 0) == OS_TIMEOUT && owner->t_prio == OS_MAIN_TASK_PRIO);
    record(HIGH_BLOCKS);
    os_time_t before = os_time_get();
    CHECK(os_mutex_pend(&lock, 5) == OS_TIMEOUT);
    ipc_wait_ticks[1] = os_time_get() - before;
    CHECK(ipc_wait_ticks[1] >= 5);
    CHECK(!high.t_obj && !(high.t_flags & OS_TASK_FLAG_MUTEX_WAIT));
    CHECK(owner->t_prio == high.t_prio && SLIST_EMPTY(&lock.mu_head));
    record(HIGH_TIMEOUT);
    CHECK(os_mutex_pend(&lock, OS_TIMEOUT_NEVER) == OS_OK);
    CHECK(lock.mu_owner == &high && high.t_lockcnt == 1 && !high.t_obj);
    CHECK(!(high.t_flags & OS_TASK_FLAG_MUTEX_WAIT) && lock.mu_level == 1 && !medium_ran);
    record(HIGH_OWNS);
    CHECK(os_mutex_release(&lock) == OS_OK && high.t_lockcnt == 0);
    park();
}
static void mutexes(void)
{
    owner = os_sched_get_current_task();
    CHECK(owner->t_prio == OS_MAIN_TASK_PRIO && owner->t_lockcnt == 0);
    CHECK(os_mutex_init(NULL) == OS_INVALID_PARM && os_mutex_pend(NULL, 2) == OS_INVALID_PARM);
    lock._pad = 0xa5;
    CHECK(os_mutex_init(&lock) == OS_OK && lock._pad == 0xa5);
    CHECK(os_mutex_release(&lock) == OS_BAD_MUTEX && os_mutex_release(NULL) == OS_INVALID_PARM);
    CHECK(os_sem_init(&medium_gate, 0) == OS_OK);
    start(&medium, "medium", medium_waiter, NULL, 67);
    CHECK(os_mutex_pend(&lock, 0) == OS_OK && os_mutex_pend(&lock, 0) == OS_OK);
    CHECK(os_mutex_get_level(&lock) == 2 && owner->t_lockcnt == 1);
    record(LOCK_NESTED);
    start(&high, "lock-high", lock_waiter, NULL, 26);
    CHECK(owner->t_prio == high.t_prio && lock.mu_prio == OS_MAIN_TASK_PRIO && high.t_mutex == &lock);
    record(OWNER_BOOSTED);
    os_time_delay(12);
    CHECK(high.t_flags & OS_TASK_FLAG_MUTEX_WAIT);
    CHECK(os_sem_release(&medium_gate) == OS_OK && medium.t_state == OS_TASK_READY && !medium_ran);
    record(MEDIUM_READY);
    CHECK(os_mutex_release(&lock) == OS_OK && owner->t_prio == high.t_prio && owner->t_lockcnt == 1);
    record(PARTIAL_RELEASE);
    CHECK(os_mutex_release(&lock) == OS_OK && owner->t_prio == OS_MAIN_TASK_PRIO);
    CHECK(!lock.mu_owner && !owner->t_lockcnt && medium_ran == 1);
    record(OWNER_RESTORED);
}

static struct os_eventq qa = OS_EVENTQ_INITIALIZER(qa), qb, cq;
static struct os_event ea, eb, ec, canceled, delivered, finished;
static struct os_eventq *queues[] = { &qa, &qb };
static struct hal_timer irq_timer;
static volatile unsigned handled, poll_done;
static void measured_cb(struct os_event *ev)
{
    CHECK(!os_arch_in_isr() && !ev->ev_queued && os_sched_get_current_task() == owner);
    if (++handled == 1) { os_eventq_put(&qa, ev); }
}
static void event_queues(void)
{
    struct os_eventq *assigned = NULL;
    CHECK(os_eventq_inited(&qa) && !os_eventq_inited(&qb));
    CHECK(os_eventq_inited(os_eventq_dflt_get()));
    os_eventq_init(&qb);
    os_eventq_init(&cq);
    os_eventq_designate(&assigned, &qa, &ea);
    os_eventq_put(&qb, &ea); /* duplicate even when a different queue was supplied */
    CHECK(STAILQ_EMPTY(&qb.evq_list));
    os_eventq_designate(&assigned, &qb, &ea);
    os_eventq_designate(&assigned, &qa, NULL);
    CHECK(STAILQ_EMPTY(&qa.evq_list) && os_eventq_get_no_wait(&qb) == &ea);
    os_eventq_put(&qa, &ea);
    os_eventq_put(&qa, &eb);
    os_eventq_put(&qa, &ec);
    os_eventq_remove(&qa, &eb);
    CHECK(ea.ev_next.stqe_next == &ec && !eb.ev_queued);
    os_eventq_remove(&qa, &ec);
    CHECK(qa.evq_list.stqh_last == &ea.ev_next.stqe_next);
    CHECK(os_eventq_poll(queues, 2, 0) == &ea && qa.evq_list.stqh_last == &qa.evq_list.stqh_first);
    CHECK(!os_eventq_poll(queues, 2, 0));
    os_eventq_put(&qb, &eb);
    CHECK(os_eventq_poll(queues, 2, 1) == &eb && !qa.evq_task && !qa.evq_owner);
#if defined(QUEUE_MACRO_DEBUG_TRASH)
    CHECK(eb.ev_next.stqe_next == (void *)(uintptr_t)-1);
#endif
#if MYNEWT_VAL(OS_EVENTQ_MONITOR)
    static struct os_eventq_mon mon[1];
    os_eventq_mon_start(&qa, 1, mon);
#endif
    ea.ev_cb = measured_cb;
    os_eventq_put(&qa, &ea);
    os_eventq_run(&qa);
    os_eventq_run(&qa);
    CHECK(handled == 2 && qa.evq_owner == owner);
#if MYNEWT_VAL(OS_EVENTQ_DEBUG)
    CHECK(qa.evq_prev == &ea);
#endif
#if MYNEWT_VAL(OS_EVENTQ_MONITOR)
    CHECK(mon[0].em_ev == &ea && mon[0].em_cb == (void *)measured_cb && mon[0].em_cnt == 2);
    CHECK(mon[0].em_cum >= mon[0].em_max && mon[0].em_min <= mon[0].em_max);
    eb.ev_cb = measured_cb;
    os_eventq_put(&qa, &eb);
    os_eventq_run(&qa);
    CHECK(mon[0].em_cnt == 2 && mon[0].em_ev == &ea);
    os_eventq_mon_stop(&qa);
#endif
    os_eventq_put(&qb, &ec);
    CHECK(os_eventq_get(&qb) == &ec && qb.evq_owner == owner);
#if MYNEWT_VAL(OS_SYSVIEW)
    extern int ipc_trace_contract(void);
    CHECK(ipc_trace_contract());
#endif
    record(QUEUE_OPS);
    os_time_t before = os_time_get();
    CHECK(!os_eventq_poll(queues, 2, 3) && !qa.evq_task && !qb.evq_task);
    ipc_wait_ticks[2] = os_time_get() - before;
    CHECK(ipc_wait_ticks[2] >= 3);
    CHECK(!(owner->t_flags & OS_TASK_FLAG_EVQ_WAIT));
    record(POLL_TIMEOUT);
}

static void poll_task(void *arg)
{
    record(POLL_BLOCKS);
    CHECK(os_eventq_poll(queues, 2, OS_TIMEOUT_NEVER) == &ea);
    CHECK(!os_arch_in_isr() && !qa.evq_task && !qb.evq_task && !(poller.t_flags & OS_TASK_FLAG_EVQ_WAIT));
    record(POLL_A);
    CHECK(os_eventq_get_no_wait(&qb) == &eb && !os_eventq_get_no_wait(&qb));
    record(POLL_B);
    poll_done = 1;
    park();
}
static void timer_post(void *arg)
{
    CHECK(arg == &irq_timer && poller.t_state == OS_TASK_SLEEP);
#if MYNEWT_VAL(BSP_SIMULATED)
    CHECK(!os_arch_in_isr());
#else
    ipc_irq = __get_IPSR();
    CHECK(os_arch_in_isr() && ipc_irq == 16 + TIMER0_IRQn);
#endif
    record(IRQ_POST);
    os_sched_suspend();
    os_eventq_put(&qb, &eb);
    os_eventq_put(&qb, &eb);
    CHECK(poller.t_state == OS_TASK_READY && qa.evq_task == &poller && !qb.evq_task);
    os_eventq_put(&qa, &ea);
    CHECK(!qa.evq_task);
    record(IRQ_DONE);
    os_sched_resume();
}
static void delivered_cb(struct os_event *ev)
{
    CHECK(ev == &delivered && !ev->ev_queued && !os_arch_in_isr());
    CHECK(os_sched_get_current_task() == &consumer && cq.evq_owner == &consumer);
    record(CALLBACK);
}
static void finish_cb(struct os_event *ev)
{
    CHECK(ev == &finished && os_sched_get_current_task() == owner);
    record(FINISH);
    ipc_pass = 1;
#if MYNEWT_VAL(BSP_SIMULATED)
    printf("ipc-waits %u %u %u\n", (unsigned)ipc_wait_ticks[0], (unsigned)ipc_wait_ticks[1],
           (unsigned)ipc_wait_ticks[2]);
    printf("ipc-trace");
    for (unsigned i = 0; i < ipc_count; ++i) { printf(" %u", (unsigned)ipc_trace[i]); }
    puts("");
    exit(0);
#endif
}
int mynewt_main(int argc, char **argv)
{
    sysinit();
    semaphores();
    mutexes();
    event_queues();
    start(&poller, "poller", poll_task, NULL, 23);
    CHECK(qa.evq_task == &poller && qb.evq_task == &poller);
    os_cputime_timer_init(&irq_timer, timer_post, &irq_timer);
    CHECK(os_cputime_timer_relative(&irq_timer, 3000) == 0);
    while (!poll_done) { /* main stays runnable across the IRQ */ }
    start(&consumer, "consumer", os_eventq_task_handler, &cq, 21);
    CHECK(cq.evq_task == &consumer);
    delivered.ev_cb = delivered_cb;
    os_sched_suspend();
    os_eventq_put(&cq, &canceled);
    os_eventq_remove(&cq, &canceled);
    record(CANCEL_BEFORE_RUN);
    os_sched_resume();
    CHECK(consumer.t_state == OS_TASK_SLEEP && cq.evq_task == &consumer);
    record(REBLOCKED);
    os_eventq_put(&cq, &delivered);
    CHECK(consumer.t_state == OS_TASK_SLEEP && cq.evq_task == &consumer);
    finished.ev_cb = finish_cb;
    os_eventq_put(os_eventq_dflt_get(), &finished);
    os_eventq_loop(os_eventq_dflt_get());
}
