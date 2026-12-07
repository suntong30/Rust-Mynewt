// SPDX-License-Identifier: Apache-2.0
//! Stage/priority ordered registry of driver-owned C devices.
use crate::ffi as c;
use c::os_dev;
use core::{
    ffi::{c_char, c_int, c_void},
    ptr::null_mut,
};
type Walk = Option<unsafe extern "C" fn(*mut os_dev, *mut c_void) -> c_int>;
signature!(os_dev_reset, () -> ());
signature!(os_dev_create, (*mut os_dev,*const c_char,u8,u8,c::os_dev_init_func_t,*mut c_void) -> c_int);
signature!(os_dev_initialize_all,(u8) -> c_int);
signature!(os_dev_suspend_all,(u32,u8) -> c_int);
signature!(os_dev_resume_all,() -> c_int);
signature!(os_dev_lookup,(*const c_char) -> *mut os_dev);
signature!(os_dev_open,(*const c_char,u32,*mut c_void) -> *mut os_dev);
signature!(os_dev_close,(*mut os_dev) -> c_int);
signature!(os_dev_suspend,(*mut os_dev,u32,u8) -> c_int);
signature!(os_dev_resume,(*mut os_dev) -> c_int);
signature!(os_dev_walk,(Walk,*mut c_void) -> ());
const OPEN: u8 = c::RUST_MYNEWT_OS_DEV_F_STATUS_OPEN as u8;
const SUSPENDED: u8 = c::RUST_MYNEWT_OS_DEV_F_STATUS_SUSPENDED as u8;
const READY: u8 = c::RUST_MYNEWT_OS_DEV_F_STATUS_READY as u8;
static mut LIST: c::rm_device_head = c::rm_device_head {
    stqh_first: null_mut(),
    stqh_last: null_mut(),
};
static mut STAGE: u8 = 0;

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_dev_reset() {
    // SAFETY: Exclusive boot/reset boundary. As upstream, the stage survives a reset.
    unsafe {
        LIST.stqh_first = null_mut();
        LIST.stqh_last = &raw mut LIST.stqh_first;
    }
}
unsafe fn initialize(dev: *mut os_dev) -> c_int {
    // SAFETY: Creation requires a live init function; the driver owns its argument.
    // Read flags again after the callback, which may mark a failure critical.
    unsafe {
        let rc = (*dev).od_init.unwrap_unchecked()(dev, (*dev).od_init_arg);
        if rc == 0 {
            (*dev).od_flags |= READY;
        } else if (*dev).od_flags & c::RUST_MYNEWT_OS_DEV_F_INIT_CRITICAL as u8 != 0 {
            return rc;
        }
        0
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_dev_create(
    dev: *mut os_dev,
    name: *const c_char,
    stage: u8,
    priority: u8,
    init: c::os_dev_init_func_t,
    arg: *mut c_void,
) -> c_int {
    // SAFETY: Caller serializes registry mutation and retains the device, name and
    // driver storage. Each slot is the head pointer or a predecessor's embedded link.
    unsafe {
        (*dev).od_name = name;
        (*dev).od_stage = stage;
        (*dev).od_priority = priority;
        (*dev).od_flags = 0;
        (*dev).od_open_ref = 0;
        (*dev).od_init = init;
        (*dev).od_init_arg = arg;
        (&raw mut (*dev).od_handlers).write_bytes(0, 1);
        let mut slot = &raw mut LIST.stqh_first;
        while !(*slot).is_null() && *slot != dev {
            let cur = *slot;
            if (stage, priority) < ((*cur).od_stage, (*cur).od_priority) {
                break;
            }
            slot = &raw mut (*cur).od_next.stqe_next;
        }
        if *slot != dev {
            (*dev).od_next.stqe_next = *slot;
            if (*slot).is_null() {
                LIST.stqh_last = &raw mut (*dev).od_next.stqe_next;
            }
            *slot = dev;
        }
        if STAGE >= stage && (*dev).od_flags & READY == 0 {
            initialize(dev)
        } else {
            0
        }
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_dev_initialize_all(stage: u8) -> c_int {
    // SAFETY: Startup iterates registered devices; fetch next after each reentrant callback.
    unsafe {
        STAGE = stage;
        let mut dev = LIST.stqh_first;
        while !dev.is_null() {
            if (*dev).od_flags & READY == 0 && (*dev).od_stage <= stage {
                let rc = initialize(dev);
                if rc != 0 {
                    return rc;
                }
            }
            dev = (*dev).od_next.stqe_next;
        }
        0
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_dev_lookup(name: *const c_char) -> *mut os_dev {
    // SAFETY: CString names remain live and terminated throughout traversal.
    unsafe {
        let mut dev = LIST.stqh_first;
        while !dev.is_null() && c::strcmp((*dev).od_name, name) != 0 {
            dev = (*dev).od_next.stqe_next;
        }
        dev
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_dev_open(
    name: *const c_char,
    timeout: u32,
    arg: *mut c_void,
) -> *mut os_dev {
    // SAFETY: Driver callbacks run outside the critical section. The device is never moved.
    unsafe {
        let dev = os_dev_lookup(name);
        if dev.is_null() || (*dev).od_flags & READY == 0 {
            return null_mut();
        }
        if (*dev)
            .od_handlers
            .od_open
            .is_some_and(|f| f(dev, timeout, arg) != 0)
        {
            return null_mut();
        }
        let sr = c::os_arch_save_sr();
        (*dev).od_open_ref = (*dev).od_open_ref.wrapping_add(1);
        (*dev).od_flags |= OPEN;
        c::os_arch_restore_sr(sr);
        dev
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_dev_close(dev: *mut os_dev) -> c_int {
    // SAFETY: A nonnull pointer names a registered device; refcount wraps as a C uint8_t.
    unsafe {
        if dev.is_null() {
            return c::os_error_OS_EINVAL as c_int;
        }
        if let Some(f) = (*dev).od_handlers.od_close {
            let rc = f(dev);
            if rc != 0 {
                return rc;
            }
        }
        let sr = c::os_arch_save_sr();
        (*dev).od_open_ref = (*dev).od_open_ref.wrapping_sub(1);
        if (*dev).od_open_ref == 0 {
            (*dev).od_flags &= !(OPEN | SUSPENDED);
        }
        c::os_arch_restore_sr(sr);
        0
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_dev_suspend(dev: *mut os_dev, ticks: u32, force: u8) -> c_int {
    // SAFETY: Read state under mask, release before driver callback and reacquire
    // for the final state change, preserving upstream's two critical sections.
    unsafe {
        let sr = c::os_arch_save_sr();
        let flags = (*dev).od_flags;
        c::os_arch_restore_sr(sr);
        if flags & OPEN == 0 {
            return c::os_error_OS_EINVAL as c_int;
        }
        if flags & SUSPENDED != 0 {
            return 0;
        }
        if let Some(f) = (*dev).od_handlers.od_suspend {
            let rc = f(dev, ticks, force.into());
            if rc != 0 {
                return rc;
            }
        }
        let sr = c::os_arch_save_sr();
        (*dev).od_flags |= SUSPENDED;
        c::os_arch_restore_sr(sr);
        0
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_dev_resume(dev: *mut os_dev) -> c_int {
    // SAFETY: Callback runs with original IRQ mask, state written only after success.
    unsafe {
        let sr = c::os_arch_save_sr();
        let suspended = (*dev).od_flags & SUSPENDED != 0;
        c::os_arch_restore_sr(sr);
        if !suspended {
            return c::os_error_OS_EINVAL as c_int;
        }
        if let Some(f) = (*dev).od_handlers.od_resume {
            let rc = f(dev);
            if rc != 0 {
                return rc;
            }
        }
        let sr = c::os_arch_save_sr();
        (*dev).od_flags &= !SUSPENDED;
        c::os_arch_restore_sr(sr);
        0
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_dev_suspend_all(ticks: u32, force: u8) -> c_int {
    // SAFETY: The registry persists across driver callbacks. Visit every device even on failure.
    unsafe {
        let mut dev = LIST.stqh_first;
        let mut rc = 0;
        while !dev.is_null() {
            if os_dev_suspend(dev, ticks, force) != 0 {
                rc = c::os_error_OS_ERROR as c_int;
            }
            dev = (*dev).od_next.stqe_next;
        }
        rc
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_dev_resume_all() -> c_int {
    // SAFETY: Resume stops on the first driver's failure, with no rollback.
    unsafe {
        let mut dev = LIST.stqh_first;
        while !dev.is_null() {
            let rc = os_dev_resume(dev);
            if rc != 0 {
                return rc;
            }
            dev = (*dev).od_next.stqe_next;
        }
        0
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_dev_walk(callback: Walk, arg: *mut c_void) {
    // SAFETY: Caller provides a live callback and persistent registered device storage.
    unsafe {
        let mut dev = LIST.stqh_first;
        while !dev.is_null() {
            if callback.unwrap_unchecked()(dev, arg) != 0 {
                break;
            }
            dev = (*dev).od_next.stqe_next;
        }
    }
}
