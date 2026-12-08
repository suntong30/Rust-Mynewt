/* SPDX-License-Identifier: Apache-2.0 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "os/mynewt.h"
#include "wamr_mynewt.h"
#include "guests.h"

/* Renode reads these after running the real ELF. Native prints the same words. */
volatile uint32_t wamr_evidence[9];
static char error[128];
static void fail(unsigned line)
{
    wamr_evidence[0] = line;
#if MYNEWT_VAL(BSP_SIMULATED)
    fprintf(stderr, "wamr failure at %u: %s\n", line, error);
    abort();
#else
    for (;;) os_time_delay(100);
#endif
}
#define CHECK(expr) do { if (!(expr)) fail(__LINE__); } while (0)

extern uint8_t *__real_os_thread_get_stack_boundary(void);
uint8_t *__wrap_os_thread_get_stack_boundary(void)
{
    uint8_t *bottom = __real_os_thread_get_stack_boundary();
    struct os_task *self = os_sched_get_current_task();
    CHECK(bottom == (uint8_t *)self->t_stackbottom);
    unsigned id = (unsigned)self->t_prio - MYNEWT_VAL(WAMR_FIRST_PRIO);
    if (id < MYNEWT_VAL(WAMR_WORKERS) && id < 32) {
        os_sr_t sr;
        OS_ENTER_CRITICAL(sr);
        wamr_evidence[2] |= UINT32_C(1) << id;
        OS_EXIT_CRITICAL(sr);
    }
    return bottom;
}

static wasm_module_t load(uint8_t *code, unsigned size)
{
    wasm_module_t m = wasm_runtime_load(code, size, error, sizeof(error));
    CHECK(m != NULL);
    return m;
}

static void rejected(uint8_t *code, unsigned size)
{
    struct wamr_handle handle;
    wasm_module_t m = load(code, size);
    CHECK(wamr_mynewt_open(0, m, NULL, &handle, error, sizeof(error)) == WAMR_POLICY);
    ++wamr_evidence[6];
    wasm_runtime_unload(m);
}

static void clock_capability(wasm_module_t m)
{
    struct wamr_handle h;
    CHECK(wamr_mynewt_open(0, m, NULL, &h, error, sizeof(error)) == WAMR_POLICY);
    ++wamr_evidence[6];
    struct wamr_policy policy = {1, 100, WAMR_CAP_UPTIME};
    CHECK(wamr_mynewt_open(0, m, &policy, &h, error, sizeof(error)) == WAMR_OK);
    int64_t before = os_get_uptime_usec();
    wasm_val_t out;
    CHECK(wamr_mynewt_call(h, "now", 0, NULL, 1, &out, error, sizeof(error)) == WAMR_OK);
    CHECK(out.kind == WASM_I64 && out.of.i64 >= before && out.of.i64 <= os_get_uptime_usec());
    CHECK(wamr_mynewt_close(h) == WAMR_OK);
}

static int32_t step(struct wamr_handle h, int32_t amount)
{
    wasm_val_t in = {.kind = WASM_I32, .of.i32 = amount}, out = {0};
    CHECK(wamr_mynewt_call(h, "step", 1, &in, 1, &out, NULL, 0) == WAMR_OK);
    CHECK(out.kind == WASM_I32);
    return out.of.i32;
}

static struct os_task client;
static os_stack_t client_stack[2048] __attribute__((aligned(OS_STACK_ALIGNMENT)));
static struct os_sem finished;
static struct wamr_handle second;
#if MYNEWT_VAL(WAMR_WORKERS) > 1
static struct os_sem clock_go, clock_entered, clock_resume;
static struct wamr_handle clock_a;
static bool gate_armed;
#endif

/* Test-only rendezvous inside the real uptime import's permission check.
 * Leave A's interpreter call active while B enters a different exec_env. */
extern void *__real_wasm_runtime_get_custom_data(wasm_module_inst_t instance);
void *__wrap_wasm_runtime_get_custom_data(wasm_module_inst_t instance)
{
    void *grant = __real_wasm_runtime_get_custom_data(instance);
#if MYNEWT_VAL(WAMR_WORKERS) > 1
    if (gate_armed && os_sched_get_current_task()->t_prio == MYNEWT_VAL(WAMR_FIRST_PRIO)) {
        gate_armed = false;
        CHECK(wamr_mynewt_close(clock_a) == WAMR_CONTEXT);
        CHECK(os_sem_release(&clock_entered) == OS_OK);
        CHECK(os_sem_pend(&clock_resume, OS_TIMEOUT_NEVER) == OS_OK);
    }
#endif
    return grant;
}

static void run_client(void *unused)
{
    (void)unused;
    for (int i = 1; i <= 100; ++i)
        CHECK(step(second, 10) == i * 10);
    wamr_evidence[4] = 1000;
    CHECK(os_sem_release(&finished) == OS_OK);
#if MYNEWT_VAL(WAMR_WORKERS) > 1
    CHECK(os_sem_pend(&clock_go, OS_TIMEOUT_NEVER) == OS_OK);
    wasm_val_t out;
    CHECK(wamr_mynewt_call(clock_a, "now", 0, NULL, 1, &out, NULL, 0) == WAMR_OK);
    CHECK(os_sem_release(&finished) == OS_OK);
#endif
    for (;;) os_time_delay(OS_TIMEOUT_NEVER);
}

int mynewt_main(int argc, char **argv)
{
    (void)argc;
    (void)argv;
    sysinit();
    CHECK(wamr_mynewt_start() == WAMR_OK);
    os_sr_t sr;
    OS_ENTER_CRITICAL(sr);
    int masked = wamr_mynewt_start();
    OS_EXIT_CRITICAL(sr);
    CHECK(masked == WAMR_CONTEXT);
    mem_alloc_info_t initial, final;
    CHECK(wasm_runtime_get_mem_alloc_info(&initial));
    CHECK(!wasm_runtime_load(empty_wasm, 3, error, sizeof(error)));
    wasm_module_t grow = load(growth_wasm, sizeof(growth_wasm));
    struct wamr_handle growing;
    wasm_val_t out = {0};
    CHECK(wamr_mynewt_open(0, grow, NULL, &growing, error, sizeof(error)) == WAMR_OK);
    CHECK(wamr_mynewt_call(growing, "grow", 0, NULL, 1, &out, error, sizeof(error)) == WAMR_OK);
    CHECK(out.kind == WASM_I32 && out.of.i32 == 0);
    CHECK(wamr_mynewt_call(growing, "last_byte", 0, NULL, 1, &out, error, sizeof(error)) == WAMR_OK);
    CHECK(out.of.i32 == 0);
    CHECK(wamr_mynewt_close(growing) == WAMR_OK);
    wasm_runtime_unload(grow);
    rejected(start_wasm, sizeof(start_wasm));
    rejected(large_wasm, sizeof(large_wasm));
    rejected(constructor_wasm, sizeof(constructor_wasm));
    wasm_module_t clock = load(clock_wasm, sizeof(clock_wasm));
    clock_capability(clock);
    wasm_module_t m = load(counter_wasm, sizeof(counter_wasm));
    wasm_module_t empty = load(empty_wasm, sizeof(empty_wasm));
    struct wamr_handle slots[MYNEWT_VAL(WAMR_MAX_INSTANCES)], extra;
    CHECK(MYNEWT_VAL(WAMR_MAX_INSTANCES) >= 2);
    for (unsigned i = 0; i < MYNEWT_VAL(WAMR_MAX_INSTANCES); ++i) {
        if (i == 2 && MYNEWT_VAL(WAMR_POOL_BYTES) < 3 * 65536) {
            CHECK(wamr_mynewt_open(0, m, NULL, &extra, error, sizeof(error)) == WAMR_INSTANTIATION);
        }
        CHECK(wamr_mynewt_open(0, i < 2 ? m : empty, NULL, &slots[i], error, sizeof(error)) == WAMR_OK);
        if (i >= 2)
            CHECK(wamr_mynewt_call(slots[i], "noop", 0, NULL, 0, NULL, error, sizeof(error)) == WAMR_OK);
    }
    CHECK(wamr_mynewt_open(0, m, NULL, &extra, error, sizeof(error)) == WAMR_CAPACITY);
    CHECK(step(slots[0], 1) == 1 && step(slots[1], 10) == 10);
    wasm_val_t wrong = {.kind = WASM_I64, .of.i64 = 2};
    CHECK(wamr_mynewt_call(slots[0], "step", 1, &wrong, 1, &out, error, sizeof(error)) == WAMR_ARGUMENT);
    CHECK(wamr_mynewt_call(slots[0], "missing", 0, NULL, 0, NULL, error, sizeof(error)) == WAMR_NO_EXPORT);
    CHECK(wamr_mynewt_call(slots[0], "grow", 0, NULL, 1, &out, error, sizeof(error)) == WAMR_OK);
    CHECK(out.of.i32 == -1);
    CHECK(wamr_mynewt_call(slots[0], "stop", 0, NULL, 0, NULL, error, sizeof(error)) == WAMR_TRAP);
    CHECK(strstr(error, "unreachable"));
    ++wamr_evidence[5];
    CHECK(step(slots[1], 10) == 20);
    for (unsigned i = 1; i < MYNEWT_VAL(WAMR_MAX_INSTANCES); ++i)
        CHECK(wamr_mynewt_close(slots[i]) == WAMR_OK);
    CHECK(wamr_mynewt_open(0, m, NULL, &extra, error, sizeof(error)) == WAMR_OK);
    CHECK(wamr_mynewt_close(slots[0]) == WAMR_STALE);
    wasm_val_t end = {.kind = WASM_I32, .of.i32 = 65536};
    CHECK(wamr_mynewt_call(extra, "read", 1, &end, 1, &out, error, sizeof(error)) == WAMR_TRAP);
    CHECK(strstr(error, "out of bounds"));
    ++wamr_evidence[5];
    CHECK(wamr_mynewt_open(0, m, NULL, &extra, error, sizeof(error)) == WAMR_OK);
    CHECK(wamr_mynewt_call(extra, "loop", 0, NULL, 0, NULL, error, sizeof(error)) == WAMR_TRAP);
    CHECK(strstr(error, "instruction"));
    ++wamr_evidence[5];
    CHECK(wamr_mynewt_open(0, m, NULL, &slots[0], error, sizeof(error)) == WAMR_OK);
    CHECK(wamr_mynewt_open(MYNEWT_VAL(WAMR_WORKERS) - 1, m, NULL, &second, error, sizeof(error)) == WAMR_OK);
    CHECK(os_sem_init(&finished, 0) == OS_OK);
#if MYNEWT_VAL(WAMR_WORKERS) > 1
    CHECK(os_sem_init(&clock_go, 0) == OS_OK && os_sem_init(&clock_entered, 0) == OS_OK &&
          os_sem_init(&clock_resume, 0) == OS_OK);
#endif
    CHECK(os_task_init(&client, "wasm client", run_client, NULL, 126, OS_TIMEOUT_NEVER,
                       client_stack, sizeof(client_stack)/sizeof(client_stack[0])) == OS_OK);
    for (int i = 1; i <= 100; ++i)
        CHECK(step(slots[0], 1) == i);
    wamr_evidence[3] = 100;
    CHECK(os_sem_pend(&finished, OS_TIMEOUT_NEVER) == OS_OK);
    CHECK(wamr_mynewt_close(slots[0]) == WAMR_OK && wamr_mynewt_close(second) == WAMR_OK);
#if MYNEWT_VAL(WAMR_WORKERS) > 1
    struct wamr_policy policy = {1, 100, WAMR_CAP_UPTIME};
    struct wamr_handle clock_b;
    CHECK(wamr_mynewt_open(0, clock, &policy, &clock_a, error, sizeof(error)) == WAMR_OK);
    CHECK(wamr_mynewt_open(MYNEWT_VAL(WAMR_WORKERS)-1, clock, &policy, &clock_b, error, sizeof(error)) == WAMR_OK);
    gate_armed = true;
    CHECK(os_sem_release(&clock_go) == OS_OK && os_sem_pend(&clock_entered, OS_TIMEOUT_NEVER) == OS_OK);
    CHECK(wamr_mynewt_call(clock_b, "now", 0, NULL, 1, &out, error, sizeof(error)) == WAMR_OK);
    wamr_evidence[8] = 1;
    CHECK(os_sem_release(&clock_resume) == OS_OK && os_sem_pend(&finished, OS_TIMEOUT_NEVER) == OS_OK);
    CHECK(wamr_mynewt_close(clock_a) == WAMR_OK && wamr_mynewt_close(clock_b) == WAMR_OK);
#endif
    wasm_runtime_unload(m);
    wasm_runtime_unload(clock);
    wasm_runtime_unload(empty);
    CHECK(wasm_runtime_get_mem_alloc_info(&final));
    CHECK(final.total_free_size == initial.total_free_size);
    wamr_evidence[7] = final.highmark_size;
    wamr_evidence[1] = 1;
#if MYNEWT_VAL(BSP_SIMULATED)
    printf("wamr-result");
    for (unsigned i = 0; i < sizeof(wamr_evidence)/sizeof(wamr_evidence[0]); ++i)
        printf(" %u", (unsigned)wamr_evidence[i]);
    puts("");
    exit(0);
#else
    os_eventq_loop(os_eventq_dflt_get());
#endif
}
