/* SPDX-License-Identifier: Apache-2.0 */
#include "platform_api_vmcore.h"
#include "wasm.h"
#include "wasm_export.h"
#undef os_mutex_init
#undef os_malloc
#undef os_realloc
#undef os_free
#if WASM_ENABLE_SHARED_MEMORY || WASM_ENABLE_THREAD_MGR || defined(OS_ENABLE_HW_BOUND_CHECK)
#error This port uses host-managed workers, private memory and software bounds checks
#endif

int bh_platform_init(void) { return os_started() ? BHT_OK : BHT_ERROR; }
void bh_platform_destroy(void) { /* The PAL owns no global resources. */ }
void *wamr_mynewt_malloc(unsigned size) { return os_malloc(size); }
void *wamr_mynewt_realloc(void *ptr, unsigned size) { return os_realloc(ptr, size); }
void wamr_mynewt_free(void *ptr) { os_free(ptr); }
uint64 os_time_get_boot_us(void) { return os_get_uptime_usec(); }
korp_tid os_self_thread(void) { return os_sched_get_current_task(); }
uint8 *os_thread_get_stack_boundary(void) { return (uint8 *)os_self_thread()->t_stackbottom; }
int wamr_mynewt_mutex_init(korp_mutex *mu) { return os_mutex_init(mu) == OS_OK ? BHT_OK : BHT_ERROR; }
int os_mutex_lock(korp_mutex *mu) { return os_mutex_pend(mu, OS_TIMEOUT_NEVER) == OS_OK ? BHT_OK : BHT_ERROR; }
int os_mutex_unlock(korp_mutex *mu) { return os_mutex_release(mu) == OS_OK ? BHT_OK : BHT_ERROR; }
int os_mutex_destroy(korp_mutex *mu) { return !mu->mu_level && !mu->mu_head.slh_first ? BHT_OK : BHT_ERROR; }

/* This MMU-less profile reserves ordinary writable memory. WAMR uses its
 * software bounds checks, and never requests executable pages. Anonymous
 * allocations and newly grown bytes have Wasm's required zero contents. */
void *os_mmap(void *hint, size_t size, int prot, int flags, os_file_handle file)
{
    if (hint || !size || size > UINT32_MAX || (prot & ~(MMAP_PROT_READ | MMAP_PROT_WRITE)) ||
        flags != MMAP_MAP_NONE || file != os_get_invalid_handle())
        return NULL;
    void *p = wasm_runtime_malloc(size);
    return p ? memset(p, 0, size) : NULL;
}
void *os_mremap(void *old, size_t old_size, size_t new_size)
{
    if (!old || new_size <= old_size || new_size > UINT32_MAX)
        return NULL;
    uint8_t *p = wasm_runtime_realloc(old, new_size);
    if (p)
        memset(p + old_size, 0, new_size - old_size);
    return p;
}
void os_munmap(void *p, size_t size) { (void)size; wasm_runtime_free(p); }
int os_mprotect(void *p, size_t size, int prot)
{
    (void)size;
    return p && prot == (MMAP_PROT_READ | MMAP_PROT_WRITE) ? 0 : -1;
}

/* Inspect the validated interpreter module before instantiation, which can
 * otherwise run guest startup code before an exec_env receives its budget. */
bool wamr_mynewt_admit(wasm_module_t opaque, uint32_t max_pages, bool allow_uptime)
{
    WASMModule *m = (WASMModule *)opaque;
    if (wasm_runtime_get_module_package_type(opaque) != Wasm_Module_Bytecode ||
        m->start_function != UINT32_MAX)
        return false;
    int32_t imports = wasm_runtime_get_import_count(opaque);
    if (imports < 0 || (imports && !allow_uptime))
        return false;
    for (int32_t i = 0; i < imports; ++i) {
        wasm_import_t item;
        wasm_runtime_get_import_type(opaque, i, &item);
        if (item.kind != WASM_IMPORT_EXPORT_KIND_FUNC || !item.linked ||
            strcmp(item.module_name, "mynewt") || strcmp(item.name, "uptime_us") ||
            wasm_func_type_get_param_count(item.u.func_type) != 0 ||
            wasm_func_type_get_result_count(item.u.func_type) != 1 ||
            wasm_func_type_get_result_valkind(item.u.func_type, 0) != WASM_I64)
            return false;
    }
    for (uint32_t i = 0; i < m->memory_count; ++i)
        /* The loader can coalesce multiple fixed pages into one larger page. */
        if ((uint64_t)m->memories[i].init_page_count * m->memories[i].num_bytes_per_page >
            (uint64_t)max_pages * 65536)
            return false;
    for (uint32_t i = 0; i < m->export_count; ++i) {
        const char *name = m->exports[i].name;
        if (!strcmp(name, "__post_instantiate") || !strcmp(name, "__wasm_call_ctors") ||
            !strcmp(name, "_initialize"))
            return false;
    }
    return true;
}
