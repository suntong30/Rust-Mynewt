// SPDX-License-Identifier: Apache-2.0
//! Exercise the same ordering, allocation and append decisions used in firmware.
#![forbid(unsafe_code)]
extern crate std;
use self::std::vec::Vec;
use crate::{ordering::ready_insert_before, tick_delta};

fn next_word(seed: &mut u32) -> u32 {
    *seed = seed.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
    *seed
}

#[test]
fn ready_queue_matches_stable_order_across_remove_and_reinsert() {
    for mut seed in [1, 0x52840, 0x8000_0001, u32::MAX] {
        let mut links = [None; 32];
        let mut priorities = [0; 32];
        let mut head = None;
        let mut expected: Vec<usize> = Vec::new();
        for _ in 0..4096 {
            let word = next_word(&mut seed);
            let id = (word >> 16) as usize % links.len();
            if let Some(i) = expected.iter().position(|&task| task == id) {
                if i == 0 {
                    head = links[id];
                } else {
                    links[expected[i - 1]] = links[id];
                }
                links[id] = None;
                expected.remove(i);
            }
            priorities[id] = (word >> 8) as u8 % 5;
            let before = ready_insert_before(head, priorities[id], |t| (priorities[t], links[t]));
            let mut slot = &mut head;
            while *slot != before {
                slot = &mut links[slot.unwrap()];
            }
            *slot = Some(id);
            links[id] = before;
            expected.push(id);
            expected.sort_by_key(|&t| priorities[t]); // independent stable-order oracle
            let mut cursor = head;
            for &t in &expected {
                assert_eq!(cursor, Some(t));
                cursor = links[t];
            }
            assert_eq!(cursor, None);
        }
    }
}

#[test]
fn signed_ticks_match_offsets_across_wrap_and_half_range() {
    let mut seed = 0x52840;
    for now in [0, 1, 0x7fff_ffff, 0xffff_fffe, u32::MAX] {
        for delta in [i32::MIN, -2, -1, 0, 1, 2, i32::MAX] {
            assert_eq!(tick_delta(now.wrapping_add_signed(delta), now), delta);
        }
    }
    for _ in 0..8192 {
        let now = next_word(&mut seed);
        let delta = next_word(&mut seed) as i32;
        let end = (i64::from(now) + i64::from(delta)) as u32;
        assert_eq!(tick_delta(end, now), delta);
    }
}

#[cfg(feature = "mempool")]
#[test]
fn pool_exhaustion_reuse_and_low_water_match_live_blocks() {
    for mut seed in [1, 0x52840, u32::MAX] {
        let mut free = 17u16;
        let mut low = free;
        let mut live = [false; 17];
        let mut peak = 0;
        for i in 0..4096 {
            let word = next_word(&mut seed);
            if i < 20 || word >> 31 != 0 {
                let vacant = live.iter().position(|used| !used);
                let result = crate::pool::after_get(free, low);
                assert_eq!(result.is_some(), vacant.is_some());
                if let Some(index) = vacant {
                    live[index] = true;
                    (free, low) = result.unwrap();
                }
            } else {
                let index = (word >> 8) as usize % live.len();
                if live[index] {
                    live[index] = false;
                    free += 1;
                }
            }
            let used = live.iter().filter(|&&v| v).count();
            peak = peak.max(used);
            assert_eq!(usize::from(free), live.len() - used);
            assert_eq!(usize::from(low), live.len() - peak);
        }
    }
}

#[cfg(feature = "mempool")]
#[test]
fn pool_membership_matches_only_exact_block_starts() {
    use crate::pool::contains_block;
    for step in [4, 12, 16, 68, 112] {
        for count in [0, 1, 3, 31] {
            let base = 0x1000;
            for address in base - 1..=base + step as usize * count as usize + 1 {
                assert_eq!(
                    contains_block(base, address, step, count),
                    (0..count).any(|i| address == base + i as usize * step as usize)
                );
            }
        }
    }
    assert!(!contains_block(0, 0, 0, 8));
    assert!(!contains_block(usize::MAX - 7, usize::MAX - 7, 16, 2));
}

#[cfg(feature = "mbuf")]
fn check_append(len: u16, room: u16, capacities: &[u16]) {
    use self::std::cell::RefCell;
    use crate::packet::append_chunks;
    let source: Vec<_> = (0..len).map(|i| (i % 251) as u8).collect();
    let storage = RefCell::new(self::std::vec![Vec::new(); capacities.len()+1]);
    let mut links = Vec::new();
    let mut available = capacities.iter().copied().enumerate();
    let written = append_chunks(
        0usize,
        len,
        room,
        || available.next().map(|(i, n)| (i + 1, n)),
        |node, bytes| {
            let chunk = &source[usize::from(bytes.start)..usize::from(bytes.end)];
            let capacity = if node == 0 {
                room
            } else {
                capacities[node - 1]
            };
            assert!(chunk.len() <= usize::from(capacity));
            storage.borrow_mut()[node].extend_from_slice(chunk);
        },
        |previous, node| {
            assert_eq!(previous, links.len());
            assert_eq!(node, previous + 1);
            // A nonempty node is initialized before its link becomes visible.
            assert!(!storage.borrow()[node].is_empty() || capacities[node - 1] == 0);
            links.push(node);
        },
    );
    let capacity = usize::from(room) + capacities.iter().map(|&n| usize::from(n)).sum::<usize>();
    let expected = capacity.min(source.len());
    assert_eq!(usize::from(written), expected);
    let actual: Vec<u8> = storage.into_inner().into_iter().flatten().collect();
    assert_eq!(actual, source[..expected]);
    let mut required = usize::from(len).saturating_sub(usize::from(room));
    let allocated = capacities
        .iter()
        .take_while(|&&space| {
            let needed = required != 0;
            required = required.saturating_sub(usize::from(space));
            needed
        })
        .count();
    assert_eq!(links.len(), allocated);
}

#[cfg(feature = "mbuf")]
#[test]
fn mbuf_append_commits_exact_prefix_at_every_allocation_failure() {
    let capacities = [7, 0, 13, 1, 32, 16];
    for room in [0, 3, 16] {
        for len in 0..=96 {
            for fail_at in 0..=capacities.len() {
                check_append(len, room, &capacities[..fail_at]);
            }
        }
    }
}

#[cfg(feature = "mbuf")]
#[test]
fn mbuf_append_handles_full_u16_length_and_zero_space() {
    check_append(u16::MAX, 1, &[0, 32_767, 32_767]);
    check_append(u16::MAX, 0, &[0, 32_767, 32_767]);
    check_append(0, 0, &[]);
}
