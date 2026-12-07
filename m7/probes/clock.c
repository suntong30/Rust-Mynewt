/* SPDX-License-Identifier: Apache-2.0 */
/* Loaded into unused model flash beside the production image. No HAL stubs. */
#include "os/os_cputime.h"

void m7_clock_probe(volatile uint32_t *out)
{
    static const uint32_t edges[] = {
        0, 1, 30, 31, 511, 512, 513, 15624, 15625, 32767, 32768,
        999999, 1000000, 140737488, 140737489, 0x7fffffff, 0xfffffffe, 0xffffffff,
    };
    uint32_t hash = 2166136261U, state = 0x52840;
    for (unsigned i = 0; i < 4096 + sizeof(edges)/sizeof(edges[0]); i++) {
        state = 1664525U * state + 1013904223U;
        uint32_t input = i < sizeof(edges)/sizeof(edges[0]) ? edges[i] : state;
        hash = (hash ^ os_cputime_usecs_to_ticks(input)) * 16777619U;
        hash = (hash ^ os_cputime_ticks_to_usecs(input)) * 16777619U;
    }
    out[0] = hash;
    out[1] = 4096 + sizeof(edges)/sizeof(edges[0]);
    for (;;) {}
}
