// SPDX-License-Identifier: Apache-2.0
//! BSD TAILQ operations over the actual bindgen head and embedded link types.
#[cfg(mynewt_queue_trace)]
pub(crate) unsafe fn record_trace(
    trace: *mut crate::ffi::qm_trace,
    file: *const core::ffi::c_char,
    line: u32,
) {
    // SAFETY: This trace belongs to a live queue head or entry under the
    // caller's interrupt mask, just like QMD_TRACE_HEAD and QMD_TRACE_ELEM.
    unsafe {
        (*trace).prevline = (*trace).lastline;
        (*trace).prevfile = (*trace).lastfile;
        (*trace).lastline = line as _;
        (*trace).lastfile = file;
    }
}

macro_rules! tailq {
    ($entry_ty:ty, $head_ty:ty, $link:ident) => {
        #[cfg_attr(mynewt_queue_trace, track_caller)]
        unsafe fn insert_before(
            head: *mut $head_ty,
            before: *mut $entry_ty,
            entry: *mut $entry_ty,
        ) {
            // SAFETY: Caller excludes IRQs. Entry is unlinked. The existing back link
            // or the head's tail slot is an initialized pointer in a live C object.
            #[cfg(mynewt_queue_trace)]
            let (file, line) = (
                concat!(file!(), "\0").as_ptr().cast(),
                core::panic::Location::caller().line(),
            );
            unsafe {
                let slot = if before.is_null() {
                    (*head).tqh_last
                } else {
                    (*before).$link.tqe_prev
                };
                (*entry).$link.tqe_prev = slot;
                (*entry).$link.tqe_next = before;
                *slot = entry;
                let next_slot = &raw mut (*entry).$link.tqe_next;
                if before.is_null() {
                    (*head).tqh_last = next_slot;
                    #[cfg(mynewt_queue_trace)]
                    $crate::tailq::record_trace(&raw mut (*head).trace, file, line);
                } else {
                    (*before).$link.tqe_prev = next_slot;
                    #[cfg(mynewt_queue_trace)]
                    $crate::tailq::record_trace(&raw mut (*before).$link.trace, file, line);
                }
                #[cfg(mynewt_queue_trace)]
                $crate::tailq::record_trace(&raw mut (*entry).$link.trace, file, line);
            }
        }

        #[cfg_attr(mynewt_queue_trace, track_caller)]
        unsafe fn unlink(head: *mut $head_ty, entry: *mut $entry_ty) {
            // SAFETY: Entry is on this queue. IRQs are masked and its back link
            // designates the predecessor's next slot or the head's first slot.
            #[cfg(mynewt_queue_trace)]
            let (file, line) = (
                concat!(file!(), "\0").as_ptr().cast(),
                core::panic::Location::caller().line(),
            );
            unsafe {
                let next = (*entry).$link.tqe_next;
                let slot = (*entry).$link.tqe_prev;
                if next.is_null() {
                    (*head).tqh_last = slot;
                    #[cfg(mynewt_queue_trace)]
                    $crate::tailq::record_trace(&raw mut (*head).trace, file, line);
                } else {
                    (*next).$link.tqe_prev = slot;
                }
                *slot = next;
                if $crate::ffi::RUST_MYNEWT_TRASH != 0 {
                    (*entry).$link.tqe_next = usize::MAX as *mut $entry_ty;
                    (*entry).$link.tqe_prev = usize::MAX as *mut *mut $entry_ty;
                }
                #[cfg(mynewt_queue_trace)]
                $crate::tailq::record_trace(&raw mut (*entry).$link.trace, file, line);
            }
        }
    };
}
pub(crate) use tailq;
