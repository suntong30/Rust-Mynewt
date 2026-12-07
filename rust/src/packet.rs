// SPDX-License-Identifier: Apache-2.0 AND BSD-3-Clause
//! Append control flow for Mynewt packet chains. Storage stays with the caller.
#![forbid(unsafe_code)]
use core::ops::Range;

/// Finish writing a newly allocated block before publishing its link. An
/// allocation failure commits exactly the prefix already copied, as in C.
pub(crate) fn append_chunks<N: Copy>(
    mut tail: N,
    len: u16,
    tail_room: u16,
    mut allocate: impl FnMut() -> Option<(N, u16)>,
    mut write: impl FnMut(N, Range<u16>),
    mut link: impl FnMut(N, N),
) -> u16 {
    let mut copied = tail_room.min(len);
    if copied != 0 {
        write(tail, 0..copied);
    }
    while copied < len {
        let Some((new, capacity)) = allocate() else {
            break;
        };
        let end = copied + capacity.min(len - copied);
        write(new, copied..end);
        link(tail, new);
        tail = new;
        copied = end;
    }
    copied
}
