// SPDX-License-Identifier: Apache-2.0
//! libc retains allocation ownership; Mynewt supplies the task-level recursive lock.
use crate::{ffi as c, init::check};
use core::ffi::{c_int, c_void};
signature!(os_malloc, (usize) -> *mut c_void);
signature!(os_realloc, (*mut c_void, usize) -> *mut c_void);
signature!(os_free, (*mut c_void) -> ());
signature!(os_error_to_sys, (c::os_error_t) -> c_int);

// SAFETY: Matches the upstream file-static BSS mutex including its initial owner.
static mut LOCK: c::os_mutex = unsafe { core::mem::zeroed() };
unsafe fn locked<T>(operation: impl FnOnce() -> T) -> T {
    // SAFETY: The OS mutex serializes libc after boot and is recursive. No Rust
    // borrow/guard crosses the pend or the allocator and no Rust allocator is used.
    unsafe {
        if c::RUST_MYNEWT_SCHEDULING != 0 && c::g_os_started != 0 {
            check(c::os_mutex_pend(&raw mut LOCK, u32::MAX) == c::os_error_OS_OK);
        }
        let result = operation();
        if c::RUST_MYNEWT_SCHEDULING != 0 && c::g_os_started != 0 {
            check(c::os_mutex_release(&raw mut LOCK) == c::os_error_OS_OK);
        }
        result
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_malloc(size: usize) -> *mut c_void {
    // SAFETY: Forwards the exact size; allocation failure remains NULL.
    unsafe { locked(|| c::malloc(size as _)) }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_free(ptr: *mut c_void) {
    // SAFETY: Caller transfers a live libc allocation or NULL exactly once.
    unsafe { locked(|| c::free(ptr)) }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_realloc(ptr: *mut c_void, size: usize) -> *mut c_void {
    // SAFETY: Preserve libc's ownership on failure and its zero-size convention.
    unsafe { locked(|| c::realloc(ptr, size as _)) }
}
#[unsafe(no_mangle)]
#[allow(non_upper_case_globals)]
pub extern "C" fn os_error_to_sys(error: c::os_error_t) -> c_int {
    match error {
        c::os_error_OS_OK => c::RUST_MYNEWT_SYS_OK as c_int,
        c::os_error_OS_ENOMEM => c::RUST_MYNEWT_SYS_ENOMEM as c_int,
        c::os_error_OS_EINVAL | c::os_error_OS_INVALID_PARM => c::RUST_MYNEWT_SYS_EINVAL as c_int,
        c::os_error_OS_TIMEOUT => c::RUST_MYNEWT_SYS_TIMEOUT as c_int,
        c::os_error_OS_ENOENT => c::RUST_MYNEWT_ENOENT as c_int,
        c::os_error_OS_EBUSY => c::RUST_MYNEWT_SYS_BUSY as c_int,
        _ => c::RUST_MYNEWT_SYS_UNKNOWN as c_int,
    }
}
