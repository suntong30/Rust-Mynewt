// SPDX-License-Identifier: Apache-2.0
//! The first member of both C IPC objects is an SLIST of waiting TCBs.
use crate::ffi::os_task;

/// The caller masks interrupts and owns the insertion of this live, unlinked TCB.
/// os_sched_wakeup detaches it from this same head on grant or timer expiry.
pub(crate) unsafe fn insert(mut slot: *mut *mut os_task, task: *mut os_task) {
    // SAFETY: Each slot is the head or a next pointer within stable C-owned storage.
    // Step past equal priorities so that the oldest equal-priority waiter wins.
    unsafe {
        while !(*slot).is_null() && (**slot).t_prio <= (*task).t_prio {
            slot = &raw mut (**slot).t_obj_list.sle_next;
        }
        (*task).t_obj_list.sle_next = *slot;
        *slot = task;
    }
}
