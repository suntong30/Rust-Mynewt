// SPDX-License-Identifier: Apache-2.0
//! Ordering decisions shared by the scheduler and its host tests.
#![forbid(unsafe_code)]

/// C compares ticks by interpreting the wrapping 32-bit difference as signed.
pub(crate) fn tick_delta(a: u32, b: u32) -> i32 {
    a.wrapping_sub(b) as i32
}

/// The first strictly lower-priority task is the insertion point. Passing
/// equal priorities preserves FIFO order. The caller supplies its own storage.
pub(crate) fn ready_insert_before<N: Copy>(
    mut current: Option<N>,
    priority: u8,
    mut inspect: impl FnMut(N) -> (u8, Option<N>),
) -> Option<N> {
    while let Some(node) = current {
        let (queued_priority, next) = inspect(node);
        if queued_priority > priority {
            break;
        }
        current = next;
    }
    current
}
