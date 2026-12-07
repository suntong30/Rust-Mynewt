// SPDX-License-Identifier: Apache-2.0
//! Short, nonblocking task/ISR list edits on the single-core port.
use crate::ffi as c;

struct SavedMask(c::os_sr_t);
impl Drop for SavedMask {
    fn drop(&mut self) {
        // SAFETY: The private guard stays on the acquiring stack. Restore the
        // exact prior mask, including a critical section held by our caller.
        unsafe { c::os_arch_restore_sr(self.0) }
    }
}

/// Only use around local bookkeeping. Neither consumer invokes a callback or
/// switches tasks in this scope. No guard is exposed to the caller.
pub(crate) fn with_masked<R>(edit: impl FnOnce() -> R) -> R {
    // SAFETY: Both supported ports implement the matched save/restore pair.
    let _mask = SavedMask(unsafe { c::os_arch_save_sr() });
    edit()
}
