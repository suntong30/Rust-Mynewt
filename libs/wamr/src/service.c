/* SPDX-License-Identifier: Apache-2.0 */
#include "os/mynewt.h"
#include "wamr_mynewt.h"
#include <limits.h>
#include <stdio.h>
#include <string.h>

#define WORKERS MYNEWT_VAL(WAMR_WORKERS)
#define SLOTS MYNEWT_VAL(WAMR_MAX_INSTANCES)
#define STACK_BYTES MYNEWT_VAL(WAMR_WORKER_STACK_BYTES)
#define FIRST_PRIO MYNEWT_VAL(WAMR_FIRST_PRIO)
_Static_assert(WORKERS > 0 && FIRST_PRIO >= 0 && FIRST_PRIO + WORKERS <= OS_TASK_PRI_LOWEST, "worker priorities");
_Static_assert(SLOTS > 0 && STACK_BYTES > 0 && STACK_BYTES % OS_STACK_ALIGNMENT == 0 &&
               STACK_BYTES / sizeof(os_stack_t) <= UINT16_MAX, "worker storage");
_Static_assert(MYNEWT_VAL(WAMR_CALL_BUDGET) > 0 && MYNEWT_VAL(WAMR_CALL_BUDGET) <= INT_MAX &&
               MYNEWT_VAL(WAMR_MAX_PAGES) > 0 && MYNEWT_VAL(WAMR_STACK_BYTES) > 0 &&
               MYNEWT_VAL(WAMR_POOL_BYTES) > 0, "interpreter limits");

static struct worker {
    struct os_task task;
    struct os_eventq queue;
} workers[WORKERS];
static os_stack_t stacks[WORKERS][STACK_BYTES / sizeof(os_stack_t)] __attribute__((aligned(OS_STACK_ALIGNMENT)));
static uint8_t pool[MYNEWT_VAL(WAMR_POOL_BYTES)] __attribute__((aligned(8)));
static struct slot {
    unsigned owner;
    uint32_t generation;
    struct wamr_policy policy;
    wasm_module_inst_t instance;
    wasm_exec_env_t env;
} slots[SLOTS];
static struct os_mutex lifecycle;
enum service_state { COLD, STARTING, READY, FAILED };
static enum service_state state;

static void publish_state(enum service_state next)
{
    os_sr_t sr;
    OS_ENTER_CRITICAL(sr);
    state = next;
    OS_EXIT_CRITICAL(sr);
}

/* Pure inspection of a WAMR-validated module, implemented with the pinned PAL. */
extern bool wamr_mynewt_admit(wasm_module_t module, uint32_t max_pages, bool allow_uptime);
static char uptime_grant;

static int64_t uptime_us(wasm_exec_env_t env)
{
    wasm_module_inst_t instance = wasm_runtime_get_module_inst(env);
    if (wasm_runtime_get_custom_data(instance) != &uptime_grant) {
        wasm_runtime_set_exception(instance, "uptime capability required");
        return 0;
    }
    return os_get_uptime_usec();
}

static NativeSymbol imports[] = {{"uptime_us", (void *)uptime_us, "()I", NULL}};

enum operation { OPEN, CALL, CLOSE };
struct request {
    enum operation operation;
    struct wamr_handle handle;
    struct os_event event;
    struct os_sem done;
    wasm_module_t module;
    struct wamr_policy policy;
    const char *name;
    wasm_val_t *args, *results;
    uint32_t nargs, nresults;
    char *error;
    uint32_t error_size;
    int status;
};

static void checked(os_error_t status)
{
    if (status != OS_OK)
        OS_CRASH();
}

/* Only the owner worker can invoke or free a live slot. The lifecycle mutex
 * serializes VM instantiation/destruction and slot assignment, never calls
 * to guest exports. Different workers can be preempted inside the interpreter. */
static int open_instance(struct request *r)
{
    if (!wamr_mynewt_admit(r->module, r->policy.max_pages, r->policy.capabilities & WAMR_CAP_UPTIME))
        return WAMR_POLICY;
    for (unsigned i = 0; i < SLOTS; ++i) {
        struct slot *s = &slots[i];
        if (s->instance || s->generation == UINT32_MAX)
            continue;
        InstantiationArgs limits = {
            .default_stack_size = MYNEWT_VAL(WAMR_STACK_BYTES),
            .max_memory_pages = r->policy.max_pages
        };
        s->instance = wasm_runtime_instantiate_ex(r->module, &limits, r->error, r->error_size);
        if (!s->instance)
            return WAMR_INSTANTIATION;
        s->env = wasm_runtime_create_exec_env(s->instance, MYNEWT_VAL(WAMR_STACK_BYTES));
        if (!s->env) {
            wasm_runtime_deinstantiate(s->instance);
            s->instance = NULL;
            return WAMR_INSTANTIATION;
        }
        s->owner = r->handle.worker;
        s->policy = r->policy;
        if (s->policy.capabilities & WAMR_CAP_UPTIME)
            wasm_runtime_set_custom_data(s->instance, &uptime_grant);
        r->handle.slot = i;
        r->handle.generation = ++s->generation;
        return WAMR_OK;
    }
    return WAMR_CAPACITY;
}

static void dispose(struct slot *s)
{
    wasm_runtime_destroy_exec_env(s->env);
    wasm_runtime_deinstantiate(s->instance);
    s->env = NULL;
    s->instance = NULL;
}

static int execute(struct request *r)
{
    checked(os_mutex_pend(&lifecycle, OS_TIMEOUT_NEVER));
    if (r->operation == OPEN) {
        int rc = open_instance(r);
        checked(os_mutex_release(&lifecycle));
        return rc;
    }
    struct slot *s = &slots[r->handle.slot];
    if (!s->instance || s->owner != r->handle.worker || s->generation != r->handle.generation) {
        checked(os_mutex_release(&lifecycle));
        return WAMR_STALE;
    }
    if (r->operation == CLOSE) {
        dispose(s);
        checked(os_mutex_release(&lifecycle));
        return WAMR_OK;
    }
    checked(os_mutex_release(&lifecycle));
    wasm_function_inst_t fn = wasm_runtime_lookup_function(s->instance, r->name);
    if (!fn)
        return WAMR_NO_EXPORT;
    wasm_valkind_t types[WAMR_MYNEWT_MAX_CALL_VALUES];
    if (r->nargs > WAMR_MYNEWT_MAX_CALL_VALUES || r->nresults > WAMR_MYNEWT_MAX_CALL_VALUES ||
        r->nargs != wasm_func_get_param_count(fn, s->instance) ||
        r->nresults != wasm_func_get_result_count(fn, s->instance))
        return WAMR_ARGUMENT;
    wasm_func_get_param_types(fn, s->instance, types);
    for (unsigned i = 0; i < r->nargs; ++i)
        if (types[i] > WASM_F64 || r->args[i].kind != types[i])
            return WAMR_ARGUMENT;
    wasm_func_get_result_types(fn, s->instance, types);
    for (unsigned i = 0; i < r->nresults; ++i)
        if (types[i] > WASM_F64)
            return WAMR_ARGUMENT;
    wasm_runtime_set_instruction_count_limit(s->env, (int)s->policy.instruction_budget);
    if (wasm_runtime_call_wasm_a(s->env, fn, r->nresults, r->results, r->nargs, r->args))
        return WAMR_OK;
    const char *msg = wasm_runtime_get_exception(s->instance);
    if (r->error_size && msg)
        snprintf(r->error, r->error_size, "%s", msg);
    checked(os_mutex_pend(&lifecycle, OS_TIMEOUT_NEVER));
    dispose(s);
    checked(os_mutex_release(&lifecycle));
    return WAMR_TRAP;
}

static void run_worker(void *arg)
{
    struct worker *w = arg;
    if (!wasm_runtime_init_thread_env())
        OS_CRASH();
    for (;;) {
        struct os_event *ev = os_eventq_get(&w->queue);
        struct request *r = ev->ev_arg;
        r->status = execute(r);
        /* Release is the last use of caller-owned request storage. */
        checked(os_sem_release(&r->done));
    }
}

int wamr_mynewt_start(void)
{
    if (!os_started() || os_arch_in_isr() || os_arch_in_critical())
        return WAMR_CONTEXT;
    os_sr_t sr;
    OS_ENTER_CRITICAL(sr);
    if (state != COLD) {
        int rc = state == READY ? WAMR_OK : WAMR_CONTEXT;
        OS_EXIT_CRITICAL(sr);
        return rc;
    }
    state = STARTING;
    struct os_task *t;
    STAILQ_FOREACH(t, &g_os_task_list, t_os_task_list) {
        if (t->t_prio >= FIRST_PRIO && t->t_prio < FIRST_PRIO + WORKERS) {
            state = COLD;
            OS_EXIT_CRITICAL(sr);
            return WAMR_ARGUMENT;
        }
    }
    OS_EXIT_CRITICAL(sr);
    RuntimeInitArgs init = {0};
    init.mem_alloc_type = Alloc_With_Pool;
    init.mem_alloc_option.pool.heap_buf = pool;
    init.mem_alloc_option.pool.heap_size = sizeof(pool);
    init.native_module_name = "mynewt";
    init.native_symbols = imports;
    init.n_native_symbols = sizeof(imports) / sizeof(imports[0]);
    checked(os_mutex_init(&lifecycle));
    if (!wasm_runtime_full_init(&init)) {
        publish_state(COLD);
        return WAMR_INSTANTIATION;
    }
    for (unsigned i = 0; i < WORKERS; ++i) {
        struct worker *w = &workers[i];
        os_eventq_init(&w->queue);
        if (os_task_init(&w->task, "wamr", run_worker, w, FIRST_PRIO + i, OS_TIMEOUT_NEVER,
                         stacks[i], STACK_BYTES / sizeof(os_stack_t)) != OS_OK) {
            publish_state(FAILED);
            return WAMR_CONTEXT;
        }
    }
    publish_state(READY);
    return WAMR_OK;
}

static int dispatch(struct request *r)
{
    if (!os_started() || os_arch_in_isr() || os_arch_in_critical())
        return WAMR_CONTEXT;
    os_sr_t sr;
    OS_ENTER_CRITICAL(sr);
    bool ready = state == READY;
    OS_EXIT_CRITICAL(sr);
    if (!ready)
        return WAMR_CONTEXT;
    if (r->handle.worker >= WORKERS || r->handle.slot >= SLOTS || (!r->error && r->error_size))
        return WAMR_ARGUMENT;
    for (unsigned i = 0; i < WORKERS; ++i)
        if (os_sched_get_current_task() == &workers[i].task)
            return WAMR_CONTEXT;
    if (r->error_size)
        r->error[0] = 0;
    r->event.ev_arg = r;
    checked(os_sem_init(&r->done, 0));
    os_eventq_put(&workers[r->handle.worker].queue, &r->event);
    checked(os_sem_pend(&r->done, OS_TIMEOUT_NEVER));
    return r->status;
}

int wamr_mynewt_open(unsigned worker, wasm_module_t module, const struct wamr_policy *policy,
                     struct wamr_handle *handle,
                     char *error, uint32_t error_size)
{
    if (!module || !handle)
        return WAMR_ARGUMENT;
    struct request r = {.operation = OPEN, .handle.worker = worker, .module = module,
                        .error = error, .error_size = error_size};
    r.policy = policy ? *policy : (struct wamr_policy){MYNEWT_VAL(WAMR_MAX_PAGES),
                                                      MYNEWT_VAL(WAMR_CALL_BUDGET), 0};
    if (!r.policy.max_pages || r.policy.max_pages > MYNEWT_VAL(WAMR_MAX_PAGES) ||
        !r.policy.instruction_budget || r.policy.instruction_budget > MYNEWT_VAL(WAMR_CALL_BUDGET) ||
        (r.policy.capabilities & ~WAMR_CAP_UPTIME))
        return WAMR_ARGUMENT;
    int rc = dispatch(&r);
    if (rc == WAMR_OK)
        *handle = r.handle;
    return rc;
}

int wamr_mynewt_call(struct wamr_handle handle, const char *name, uint32_t nargs,
                     wasm_val_t *args, uint32_t nresults, wasm_val_t *results,
                     char *error, uint32_t error_size)
{
    if (!name || (nargs && !args) || (nresults && !results))
        return WAMR_ARGUMENT;
    struct request r = {.operation = CALL, .handle = handle, .name = name, .nargs = nargs,
                        .args = args, .nresults = nresults, .results = results,
                        .error = error, .error_size = error_size};
    return dispatch(&r);
}

int wamr_mynewt_close(struct wamr_handle handle)
{
    struct request r = {.operation = CLOSE, .handle = handle};
    return dispatch(&r);
}
