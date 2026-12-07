// SPDX-License-Identifier: Apache-2.0
//! Value-only operations on the counters and addresses of a Mynewt pool.
#![forbid(unsafe_code)]

pub(crate) fn after_get(free: u16, low: u16) -> Option<(u16, u16)> {
    let left = free.checked_sub(1)?;
    Some((left, low.min(left)))
}

pub(crate) fn contains_block(start: usize, addr: usize, stride: u32, blocks: u16) -> bool {
    // Mynewt multiplies at the width of its uint32_t block size.
    let end = start.wrapping_add(stride.wrapping_mul(u32::from(blocks)) as usize);
    addr >= start && addr < end && (addr - start) % stride as usize == 0
}
