// SPDX-License-Identifier: Apache-2.0
//! Apache Mynewt counting semaphores, including direct handoff to a waiting task.
use crate::{ffi as c, wait};
use c::{os_error_t, os_sem, os_time_t};
use core::ptr::{null_mut, read_volatile};

signature!(os_sem_init, (*mut os_sem, u16) -> os_error_t);
signature!(os_sem_pend, (*mut os_sem, os_time_t) -> os_error_t);
signature!(os_sem_release, (*mut os_sem) -> os_error_t);

const WAIT: u8 = c::RUST_MYNEWT_SEM_WAIT as u8;

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_sem_init(sem: *mut os_sem, tokens: u16) -> os_error_t {
    if c::RUST_MYNEWT_SCHEDULING == 0 {
        return c::os_error_OS_OK;
    }
    // SAFETY: A non-null argument denotes fresh writable C storage. Preserve its padding.
    unsafe {
        #[cfg(mynewt_sem_trace)]
        c::SEGGER_SYSVIEW_RecordU32x2(
            c::RUST_MYNEWT_TRACE_SEM_INIT as _,
            sem as u32,
            tokens.into(),
        );
        let ret = if sem.is_null() {
            c::os_error_OS_INVALID_PARM
        } else {
            (*sem).sem_tokens = tokens;
            (*sem).sem_head.slh_first = null_mut();
            c::os_error_OS_OK
        };
        #[cfg(mynewt_sem_trace)]
        c::SEGGER_SYSVIEW_RecordEndCallU32(c::RUST_MYNEWT_TRACE_SEM_INIT as _, ret as u32);
        ret
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_sem_release(sem: *mut os_sem) -> os_error_t {
    if c::RUST_MYNEWT_SCHEDULING == 0 {
        return c::os_error_OS_NOT_STARTED;
    }
    // SAFETY: The started kernel supplies a current TCB even for IRQ callers. Its saved
    // mask serializes the wait list, token transfer and ready transition. No borrow spans os_sched.
    unsafe {
        #[cfg(mynewt_sem_trace)]
        c::SEGGER_SYSVIEW_RecordU32(c::RUST_MYNEWT_TRACE_SEM_RELEASE as _, sem as u32);
        let ret = if read_volatile(&raw const c::g_os_started) == 0 {
            c::os_error_OS_NOT_STARTED
        } else if sem.is_null() {
            c::os_error_OS_INVALID_PARM
        } else {
            let current = c::os_sched_get_current_task();
            let sr = c::os_arch_save_sr();
            let ready = (*sem).sem_head.slh_first;
            let mut resched = false;
            if ready.is_null() {
                (*sem).sem_tokens = (*sem).sem_tokens.wrapping_add(1);
            } else {
                (*ready).t_flags &= !WAIT;
                c::os_sched_wakeup(ready);
                resched = (*current).t_prio >= (*ready).t_prio;
            }
            c::os_arch_restore_sr(sr);
            if resched {
                c::os_sched(ready);
            }
            c::os_error_OS_OK
        };
        #[cfg(mynewt_sem_trace)]
        c::SEGGER_SYSVIEW_RecordEndCallU32(c::RUST_MYNEWT_TRACE_SEM_RELEASE as _, ret as u32);
        ret
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_sem_pend(sem: *mut os_sem, timeout: os_time_t) -> os_error_t {
    if c::RUST_MYNEWT_SCHEDULING == 0 {
        return c::os_error_OS_NOT_STARTED;
    }
    // SAFETY: Blocking requires task context and a semaphore alive until this wait finishes.
    // Under the mask publish the wait object, flag, queue link and sleeping state together.
    unsafe {
        #[cfg(mynewt_sem_trace)]
        c::SEGGER_SYSVIEW_RecordU32x2(c::RUST_MYNEWT_TRACE_SEM_PEND as _, sem as u32, timeout);
        let ret = if read_volatile(&raw const c::g_os_started) == 0 {
            c::os_error_OS_NOT_STARTED
        } else if sem.is_null() {
            c::os_error_OS_INVALID_PARM
        } else {
            let current = c::os_sched_get_current_task();
            let sr = c::os_arch_save_sr();
            if (*sem).sem_tokens != 0 {
                (*sem).sem_tokens -= 1;
                c::os_arch_restore_sr(sr);
                c::os_error_OS_OK
            } else if timeout == 0 {
                c::os_arch_restore_sr(sr);
                c::os_error_OS_TIMEOUT
            } else {
                (&raw mut (*current).__bindgen_anon_1)
                    .cast::<*mut os_sem>()
                    .write(sem);
                (*current).t_flags |= WAIT;
                wait::insert(&raw mut (*sem).sem_head.slh_first, current);
                c::os_sched_sleep(current, timeout);
                c::os_arch_restore_sr(sr);
                c::os_sched(null_mut());
                if (*current).t_flags & WAIT != 0 {
                    let sr = c::os_arch_save_sr();
                    (*current).t_flags &= !WAIT;
                    c::os_arch_restore_sr(sr);
                    c::os_error_OS_TIMEOUT
                } else {
                    c::os_error_OS_OK
                }
            }
        };
        #[cfg(mynewt_sem_trace)]
        c::SEGGER_SYSVIEW_RecordEndCallU32(c::RUST_MYNEWT_TRACE_SEM_PEND as _, ret as u32);
        ret
    }
}
