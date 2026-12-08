/* SPDX-License-Identifier: Apache-2.0 */
#ifndef WAMR_MYNEWT_H
#define WAMR_MYNEWT_H
#include "wamr/wasm_export.h"
#ifdef __cplusplus
extern "C" {
#endif
#define WAMR_MYNEWT_MAX_CALL_VALUES 32

struct wamr_handle {
    uint32_t worker, slot, generation;
};
#define WAMR_CAP_UPTIME 1u
struct wamr_policy {
    uint32_t max_pages, instruction_budget, capabilities;
};
enum wamr_status {
    WAMR_OK, WAMR_CONTEXT, WAMR_ARGUMENT, WAMR_CAPACITY, WAMR_POLICY,
    WAMR_STALE, WAMR_INSTANTIATION, WAMR_NO_EXPORT, WAMR_TRAP
};

/* Start once from a task after sysinit. Workers and their fixed stacks live
 * until reset. These blocking calls require a runnable scheduler, enabled
 * interrupts and a caller outside the worker pool. A trusted
 * embedder owns the loaded module and its writable bytecode buffer until
 * every associated handle is closed or retired by a trap. */
int wamr_mynewt_start(void);
/* NULL policy selects the configured ceilings and an empty capability set. */
int wamr_mynewt_open(unsigned worker, wasm_module_t module, const struct wamr_policy *policy,
                     struct wamr_handle *handle, char *error, uint32_t error_size);
int wamr_mynewt_call(struct wamr_handle handle, const char *name,
                     uint32_t nargs, wasm_val_t *args, uint32_t nresults,
                     wasm_val_t *results, char *error, uint32_t error_size);
int wamr_mynewt_close(struct wamr_handle handle);
#ifdef __cplusplus
}
#endif
#endif
