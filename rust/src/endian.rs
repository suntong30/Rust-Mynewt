// SPDX-License-Identifier: Apache-2.0
//! Read and write byte-aligned C buffers, including packed 24-bit values.
use crate::ffi as c;
use core::ffi::{c_int, c_void};

macro_rules! accessors {
    ($get:ident, $put:ident, $ty:ty, $n:literal, $start:literal, $from:ident, $to:ident) => {
        signature!($get, (*const c_void) -> $ty);
        signature!($put, (*mut c_void, $ty) -> ());
        #[unsafe(no_mangle)]
        pub unsafe extern "C" fn $get(buf: *const c_void) -> $ty {
            let mut bytes = [0u8; size_of::<$ty>()];
            // SAFETY: Caller supplies exactly N readable bytes, at any alignment.
            unsafe { core::ptr::copy_nonoverlapping(buf.cast::<u8>(), bytes.as_mut_ptr().add($start), $n); }
            <$ty>::$from(bytes)
        }
        #[unsafe(no_mangle)]
        pub unsafe extern "C" fn $put(buf: *mut c_void, x: $ty) {
            let bytes = x.$to();
            // SAFETY: The local byte array is disjoint from the C destination.
            unsafe { core::ptr::copy_nonoverlapping(bytes.as_ptr().add($start), buf.cast::<u8>(), $n); }
        }
    };
}
accessors!(get_le16, put_le16, u16, 2, 0, from_le_bytes, to_le_bytes);
accessors!(get_le24, put_le24, u32, 3, 0, from_le_bytes, to_le_bytes);
accessors!(get_le32, put_le32, u32, 4, 0, from_le_bytes, to_le_bytes);
accessors!(get_le64, put_le64, u64, 8, 0, from_le_bytes, to_le_bytes);
accessors!(get_be16, put_be16, u16, 2, 0, from_be_bytes, to_be_bytes);
accessors!(get_be24, put_be24, u32, 3, 1, from_be_bytes, to_be_bytes);
accessors!(get_be32, put_be32, u32, 4, 0, from_be_bytes, to_be_bytes);
accessors!(get_be64, put_be64, u64, 8, 0, from_be_bytes, to_be_bytes);
signature!(swap_in_place, (*mut c_void, c_int) -> ());
signature!(swap_buf, (*mut u8, *const u8, c_int) -> ());
#[unsafe(no_mangle)]
pub unsafe extern "C" fn swap_in_place(buf: *mut c_void, len: c_int) {
    let p = buf.cast::<u8>();
    // SAFETY: Each pair is inside the writable interval and disjoint.
    unsafe {
        for i in 0..len / 2 {
            core::ptr::swap(p.add(i as usize), p.add((len - 1 - i) as usize));
        }
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn swap_buf(dst: *mut u8, src: *const u8, len: c_int) {
    // SAFETY: C permits overlap: read each source byte immediately before
    // writing its destination in forward source order. No borrowed slices.
    unsafe {
        for i in 0..len {
            *dst.add((len - 1 - i) as usize) = *src.add(i as usize);
        }
    }
}
