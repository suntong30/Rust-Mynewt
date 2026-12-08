/* SPDX-License-Identifier: Apache-2.0 */
#ifndef WAMR_MYNEWT_PLATFORM_INTERNAL_H
#define WAMR_MYNEWT_PLATFORM_INTERNAL_H
#include <assert.h>
#include <ctype.h>
#include <errno.h>
#include <inttypes.h>
#include <limits.h>
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "os/os.h"

/* Include Mynewt declarations before naming the private VM platform ABI. */
#define os_mutex_init wamr_mynewt_mutex_init
#define os_malloc wamr_mynewt_malloc
#define os_realloc wamr_mynewt_realloc
#define os_free wamr_mynewt_free
#define abort() OS_CRASH()
#define BH_HAS_DLFCN 0
#define os_printf printf
#define os_vprintf vprintf
typedef struct os_task *korp_tid;
typedef struct os_task korp_thread;
typedef struct os_mutex korp_mutex;
typedef struct os_sem korp_sem;
/* Opaque types for upstream declarations outside this interpreter profile. */
typedef struct wamr_cond korp_cond;
typedef struct wamr_rwlock korp_rwlock;
typedef int os_file_handle;
typedef int os_raw_file_handle;
typedef void *os_dir_stream;
static inline os_file_handle os_get_invalid_handle(void) { return -1; }
/* Allocation granularity of the native pool. Wasm pages are still 64 KiB. */
static inline size_t os_getpagesize(void) { return 8; }
#endif
