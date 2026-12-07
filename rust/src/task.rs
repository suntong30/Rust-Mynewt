// SPDX-License-Identifier: Apache-2.0
//! Apache Mynewt task lifecycle. The caller owns each TCB, name and fixed stack.
use crate::ffi as c;
use c::{os_stack_t, os_task, os_task_func_t, os_task_info, os_time_t};
use core::ffi::{c_char, c_int, c_void};
use core::ptr::{null_mut, read_volatile, write_bytes};

signature!(os_task_count, () -> u8);
signature!(os_task_init, (*mut os_task, *const c_char, os_task_func_t, *mut c_void, u8, os_time_t, *mut os_stack_t, u16) -> c_int);
signature!(os_task_remove, (*mut os_task) -> c_int);
signature!(os_task_stacktop_get, (*mut os_task) -> *mut os_stack_t);
signature!(os_task_info_get, (*const os_task, *mut os_task_info) -> ());
signature!(os_task_info_get_next, (*const os_task, *mut os_task_info) -> *mut os_task);

#[unsafe(no_mangle)]
pub static mut g_task_id: u8 = 0;
// Both words start in BSS. Upstream os_init installs the self-relative tail.
#[unsafe(no_mangle)]
pub static mut g_os_task_list: c::os_task_stailq = c::os_task_stailq {
    stqh_first: null_mut(),
    stqh_last: null_mut(),
};

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_task_count() -> u8 {
    // SAFETY: Single-byte snapshot; creation increments under the architectural IRQ mask.
    unsafe { read_volatile(&raw const g_task_id) }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_task_stacktop_get(task: *mut os_task) -> *mut os_stack_t {
    // SAFETY: The caller supplies a live stack of t_stacksize elements; one-past is valid.
    unsafe { (*task).t_stackbottom.add((*task).t_stacksize.into()) }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_task_init(
    task: *mut os_task,
    name: *const c_char,
    entry: os_task_func_t,
    arg: *mut c_void,
    priority: u8,
    interval: os_time_t,
    stack: *mut os_stack_t,
    words: u16,
) -> c_int {
    // SAFETY: C supplies fresh, aligned, writable TCB/stack storage and a long-lived name.
    // Publish links after the arch constructs its initial frame. No borrow crosses sanity
    // callbacks, tracing or possible immediate preemption, including errors after ID allocation.
    unsafe {
        write_bytes(task, 0, 1);
        (*task).t_func = entry;
        (*task).t_arg = arg;
        let sr = c::os_arch_save_sr();
        let id = g_task_id;
        g_task_id = id.wrapping_add(1);
        c::os_arch_restore_sr(sr);
        (*task).t_taskid = id;
        (*task).t_prio = priority;
        (*task).t_state = c::os_task_state_OS_TASK_READY as u8;
        (*task).t_name = name;
        let sanity = &raw mut (*task).t_sanity_check;
        let rc = c::os_sanity_check_init(sanity);
        if rc != 0 {
            return rc;
        }
        if interval != c::RUST_MYNEWT_TIMEOUT_NEVER {
            (*sanity).sc_checkin_itvl = interval;
            let rc = c::os_sanity_check_register(sanity);
            if rc != 0 {
                return rc;
            }
        }
        for i in 0..usize::from(words) {
            stack
                .add(i)
                .write(c::RUST_MYNEWT_STACK_PATTERN as os_stack_t);
        }
        (*task).t_stackbottom = stack;
        (*task).t_stacksize = words;
        (*task).t_stackptr =
            c::os_arch_task_stack_init(task, os_task_stacktop_get(task), words.into());
        if c::RUST_MYNEWT_ASSERTIONS != 0 {
            let mut other = g_os_task_list.stqh_first;
            while !other.is_null() {
                if (*other).t_prio == priority {
                    c::rust_mynewt_kernel_assert_failed();
                }
                other = (*other).t_os_task_list.stqe_next;
            }
        }
        // Match STAILQ_INSERT_TAIL with the upstream task-creation serialization.
        (*task).t_os_task_list.stqe_next = null_mut();
        *g_os_task_list.stqh_last = task;
        g_os_task_list.stqh_last = &raw mut (*task).t_os_task_list.stqe_next;
        let rc = c::os_sched_insert(task);
        if rc != c::os_error_OS_OK {
            return rc as c_int;
        }
        if c::RUST_MYNEWT_SYSVIEW != 0 {
            c::rust_mynewt_task_trace_created(task);
        }
        if c::os_started() != 0 {
            c::os_sched(null_mut());
        }
    }
    0
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_task_remove(task: *mut os_task) -> c_int {
    // SAFETY: The pointer denotes stable caller-owned storage. Test eligibility before
    // entering the critical section just as the public C contract does.
    unsafe {
        if task == c::os_sched_get_current_task() {
            return c::os_error_OS_INVALID_PARM as c_int;
        }
        let state = (*task).t_state;
        if state != c::os_task_state_OS_TASK_READY as u8
            && state != c::os_task_state_OS_TASK_SLEEP as u8
        {
            return c::os_error_OS_NOT_STARTED as c_int;
        }
        if (*task).t_flags & c::RUST_MYNEWT_WAIT_FLAGS as u8 != 0 || (*task).t_lockcnt != 0 {
            return c::os_error_OS_EBUSY as c_int;
        }
        let sr = c::os_arch_save_sr();
        let rc = c::os_sched_remove(task);
        c::os_arch_restore_sr(sr);
        rc
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_task_info_get(task: *const os_task, info: *mut os_task_info) {
    // SAFETY: Valid TCB, fixed stack and NUL-terminated C name, distinct writable output.
    // Read only individual stack words and leave trailing bytes of the output name untouched.
    unsafe {
        (*info).oti_prio = (*task).t_prio;
        (*info).oti_taskid = (*task).t_taskid;
        (*info).oti_state = (*task).t_state;
        let words = (*task).t_stacksize;
        let mut free = 0;
        while free < words
            && (*task).t_stackbottom.add(usize::from(free)).read()
                == c::RUST_MYNEWT_STACK_PATTERN as os_stack_t
        {
            free += 1;
        }
        (*info).oti_stkusage = words - free;
        (*info).oti_stksize = words;
        (*info).oti_cswcnt = (*task).t_ctx_sw_cnt;
        (*info).oti_runtime = (*task).t_run_time;
        let last = (*task).t_sanity_check.sc_checkin_last;
        (*info).oti_last_checkin = last;
        (*info).oti_next_checkin = last.wrapping_add((*task).t_sanity_check.sc_checkin_itvl);
        let dst = (&raw mut (*info).oti_name).cast::<c_char>();
        for i in 0..c::RUST_MYNEWT_TASK_NAME_LEN as usize - 1 {
            let byte = (*task).t_name.add(i).read();
            dst.add(i).write(byte);
            if byte == 0 {
                return;
            }
        }
        dst.add(c::RUST_MYNEWT_TASK_NAME_LEN as usize - 1).write(0);
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_task_info_get_next(
    prev: *const os_task,
    info: *mut os_task_info,
) -> *mut os_task {
    // SAFETY: Caller keeps the iteration cursor valid; only fill output for a live entry.
    unsafe {
        let next = if prev.is_null() {
            g_os_task_list.stqh_first
        } else {
            (*prev).t_os_task_list.stqe_next
        };
        if !next.is_null() {
            os_task_info_get(next, info);
        }
        next
    }
}
