/* SPDX-License-Identifier: Apache-2.0 */
#include <limits.h>
#include <stdint.h>
#include <string.h>
#include "os/mynewt.h"
#include "sysinit/sysinit.h"
#if MYNEWT_VAL(BSP_SIMULATED)
#include <stdio.h>
#include <stdlib.h>
#endif

volatile uint32_t memory_failed, memory_pass, memory_pool_ops, memory_chain_ops, memory_digest[4];
static const uint32_t seeds[] = {1, 0x5eed1234, 0x80000001, 0xffffffff};
static uint32_t state, digest;
static void check(int valid, unsigned line)
{
    if (!valid) {
        memory_failed = line;
#if MYNEWT_VAL(BSP_SIMULATED)
        fprintf(stderr, "memory assertion at %u pool=%u chains=%u\n", line,
                (unsigned)memory_pool_ops, (unsigned)memory_chain_ops);
#endif
        __builtin_trap();
    }
}
#define CHECK(x) check(!!(x), __LINE__)
static uint32_t random_word(void)
{
    state ^= state << 13;
    state ^= state >> 17;
    state ^= state << 5;
    return state;
}
static void observe(uint32_t value) { digest = (digest ^ value) * UINT32_C(16777619); }

enum {
    NB = 13,
    RAW_SIZE = 37,
    CAP = 64 + (MYNEWT_VAL(OS_MEMPOOL_GUARD) && sizeof(void *) == 8 ? 4 : 0),
    BUF_SIZE = sizeof(struct os_mbuf) + CAP,
    BUFS = 12
};
static struct os_mempool raw, blocks;
static struct os_mempool_ext ext;
static struct os_mbuf_pool pool, epool;
static os_membuf_t raw_data[OS_MEMPOOL_SIZE(NB, RAW_SIZE)] __attribute__((aligned(8)));
static os_membuf_t backing[OS_MEMPOOL_SIZE(BUFS, BUF_SIZE)] __attribute__((aligned(8)));
static os_membuf_t ext_data[OS_MEMPOOL_SIZE(4, 68)] __attribute__((aligned(8)));
static unsigned char input[1024], output[1024], model[512];
static struct os_mempool_info info;

static void pools(void)
{
    static struct os_mempool zero, tail, middle;
    static char name[] = "1234567890123456789012345678901234567";
    CHECK(os_mempool_init(NULL, NB, RAW_SIZE, raw_data, name) == OS_INVALID_PARM);
    CHECK(os_mempool_init(&raw, NB, 0, raw_data, name) == OS_INVALID_PARM);
    CHECK(os_mempool_init(&raw, NB, RAW_SIZE, NULL, name) == OS_INVALID_PARM);
    CHECK(os_mempool_init(&raw, NB, RAW_SIZE, (uint8_t *)raw_data + 1, name) == OS_MEM_NOT_ALIGNED);
    CHECK(os_memblock_get(NULL) == NULL && os_memblock_put(NULL, raw_data) == OS_INVALID_PARM);
    CHECK(os_mempool_init(&zero, 0, RAW_SIZE, NULL, "zero") == OS_OK);
    CHECK(os_memblock_get(&zero) == NULL && os_mempool_is_sane(&zero));
    CHECK(os_mempool_init(&raw, NB, RAW_SIZE, raw_data, name) == OS_OK);
    CHECK(os_mempool_init(&middle, 0, RAW_SIZE, NULL, "middle") == OS_OK);
    CHECK(os_mempool_init(&tail, 0, RAW_SIZE, NULL, "tail") == OS_OK);
    CHECK(os_mempool_unregister(&middle) == OS_OK &&
          os_mempool_unregister(&middle) == OS_INVALID_PARM);
    CHECK(os_mempool_info_get_next(&raw, &info) == &tail);
    CHECK(os_mempool_unregister(&tail) == OS_OK);
    /* Even a zero-count pool with supplied backing has a writable first slot on clear. */
    static os_membuf_t one[OS_MEMPOOL_SIZE(1, RAW_SIZE)];
    CHECK(os_mempool_init(&tail, 0, RAW_SIZE, one, "clear-zero") == OS_OK);
    CHECK(os_mempool_clear(&tail) == OS_OK && tail.mp_num_free == 0 &&
          SLIST_FIRST(&tail) == (void *)one);
    void *link;
    memcpy(&link, one, sizeof link);
    CHECK(link == NULL && os_mempool_unregister(&tail) == OS_OK);
    CHECK(os_mempool_get(name, &info) == &raw && info.omi_block_size == RAW_SIZE &&
          info.omi_num_free == NB);
    CHECK(strlen(info.omi_name) == sizeof(info.omi_name) - 1 &&
          !strncmp(name, info.omi_name, sizeof(info.omi_name) - 1));
    CHECK(os_mempool_info_get_next(&zero, &info) == &raw && os_mempool_get("absent", NULL) == NULL);
    CHECK(os_mempool_unregister(&zero) == OS_OK && os_mempool_info_get_next(&raw, &info) == NULL);
    CHECK(os_mempool_init(&blocks, BUFS, BUF_SIZE, backing, "packets") == OS_OK);
    CHECK(os_mbuf_pool_init(&pool, &blocks, BUF_SIZE, BUFS) == 0);
    CHECK(pool.omp_databuf_len == CAP &&
          os_mempool_ext_init(&ext, 4, 68, ext_data, "ext") == OS_OK);
    CHECK(ext.mpe_put_cb == NULL && ext.mpe_put_arg == NULL);
    CHECK(os_mbuf_pool_init(&epool, &ext.mpe_mp, 68, 4) == 0);
}
static void pool_stress(void)
{
    void *held[NB] = {0};
    unsigned free_stack[NB], free_count = NB, low = NB;
    unsigned stride = OS_MEMPOOL_BYTES(1, RAW_SIZE);
    CHECK(os_mempool_clear(&raw) == OS_OK);
    for (unsigned i = 0; i < NB; i++) {
        free_stack[NB - 1 - i] = i;
    }
    for (unsigned i = 0; i < 2048; i++) {
        unsigned choice = random_word(), idx;
        if (i < NB || ((choice & 1) && free_count)) {
            idx = free_stack[--free_count];
            held[idx] = os_memblock_get(&raw);
            CHECK(held[idx] == (uint8_t *)raw_data + idx * stride &&
                  (uintptr_t)held[idx] % OS_ALIGNMENT == 0);
            CHECK(os_memblock_from(&raw, held[idx]) &&
                  !os_memblock_from(&raw, (char *)held[idx] + 1));
            memset(held[idx], (int)idx + 1, RAW_SIZE);
            if (free_count < low) {
                low = free_count;
            }
        } else if (free_count < NB) {
            idx = (choice >> 1) % NB;
            while (!held[idx]) {
                idx = (idx + 1) % NB;
            }
            CHECK(((uint8_t *)held[idx])[RAW_SIZE - 1] == idx + 1);
            CHECK(os_memblock_put(&raw, held[idx]) == OS_OK);
            free_stack[free_count++] = idx;
            held[idx] = NULL;
        }
        if (!free_count) {
            CHECK(os_memblock_get(&raw) == NULL);
        }
        CHECK(raw.mp_num_free == free_count && raw.mp_min_free == low);
        if ((i & 31) == 0) {
            CHECK(os_mempool_is_sane(&raw));
        }
        observe(free_count);
        memory_pool_ops++;
    }
    for (unsigned i = 0; i < NB; i++) {
        if (held[i]) {
            CHECK(os_memblock_put(&raw, held[i]) == OS_OK);
        }
    }
    CHECK(os_mempool_is_sane(&raw) && raw.mp_num_free == NB);
}
static void bytes(const struct os_mbuf *m, const void *expected, unsigned len)
{
    CHECK(os_mbuf_len(m) == len && len <= sizeof(output));
    CHECK(os_mbuf_copydata(m, 0, len, output) == 0 && !memcmp(output, expected, len));
    if (OS_MBUF_IS_PKTHDR(m)) {
        CHECK(OS_MBUF_PKTLEN(m) == len);
    }
}
static void chain_stress(void)
{
    for (unsigned i = 0; i < 128; i++) {
        unsigned len = random_word() % 182, user = random_word() % 9,
                 split = random_word() % (len + 1);
        struct os_mbuf *m = os_mbuf_get_pkthdr(&pool, user);
        CHECK(m && OS_MBUF_USRHDR_LEN(m) == user && OS_MBUF_PKTHDR_TO_MBUF(OS_MBUF_PKTHDR(m)) == m);
        CHECK(OS_MBUF_USRHDR_TO_MBUF(OS_MBUF_USRHDR(m)) == m);
        memset(OS_MBUF_USRHDR(m), 0xa7, user);
        for (unsigned j = 0; j < len; j++) {
            model[j] = (uint8_t)random_word();
        }
        CHECK(os_mbuf_append(m, model, split) == 0 &&
              os_mbuf_append(m, model + split, len - split) == 0);
        bytes(m, model, len);
        struct os_mbuf *d = os_mbuf_dup(m);
        CHECK(d && os_mbuf_cmpm(m, 0, d, 0, len) == 0 &&
              !memcmp(OS_MBUF_USRHDR(d), OS_MBUF_USRHDR(m), user));
        if (len) {
            unsigned at = random_word() % len;
            uint8_t ch = model[at] ^ 0x80;
            CHECK(os_mbuf_copyinto(d, at, &ch, 1) == 0 && os_mbuf_cmpm(m, at, d, at, 1) != 0);
            CHECK(os_mbuf_cmpf(m, 0, model, len) == 0 && os_mbuf_cmpf(d, at, &ch, 1) == 0);
        }
        CHECK(os_mbuf_free_chain(d) == 0);
        unsigned trim = random_word() % (len + 1);
        os_mbuf_adj(m, trim);
        memmove(model, model + trim, len - trim);
        len -= trim;
        trim = random_word() % (len + 1);
        os_mbuf_adj(m, -(int)trim);
        len -= trim;
        bytes(m, model, len);
        m = os_mbuf_trim_front(m);
        unsigned pre = random_word() % 9;
        m = os_mbuf_prepend_pullup(m, pre);
        CHECK(m && m->om_len >= pre);
        memmove(model + pre, model, len);
        memset(model, 0x56, pre);
        memset(m->om_data, 0x56, pre);
        len += pre;
        unsigned extra = random_word() % 18;
        void *end = os_mbuf_extend(m, extra);
        CHECK(end);
        memset(end, 0x89, extra);
        memset(model + len, 0x89, extra);
        len += extra;
        m = os_mbuf_pack_chains(m, NULL);
        bytes(m, model, len);
        for (unsigned j = 0; j < len; j++) {
            observe(output[j]);
        }
        CHECK(os_mbuf_free_chain(m) == 0 && blocks.mp_num_free == BUFS &&
              os_mempool_is_sane(&blocks));
        memory_chain_ops++;
    }
}
static unsigned puts_seen;
static void *refused;
static os_error_t put_cb(struct os_mempool_ext *e, void *block, void *arg)
{
    CHECK(e == &ext && arg == &puts_seen);
    puts_seen++;
    if (block == refused) {
        return OS_EBUSY;
    }
    return os_memblock_put_from_cb(&e->mpe_mp, block);
}
static void callbacks(void)
{
    /* Extended blocks use stride 68 even when guards are enabled. The
     * second header can have four-byte alignment on a 64-bit simulator. */
    struct os_mbuf *a = os_mbuf_get(&epool, 0), *b = os_mbuf_get_pkthdr(&epool, 0),
                   *c = os_mbuf_get(&epool, 0);
    CHECK(a && b && c && (uintptr_t)b - (uintptr_t)a == 68);
    CHECK(os_mbuf_append(b, input, 3) == 0 && os_mbuf_copydata(b, 0, 3, output) == 0 &&
          !memcmp(input, output, 3));
    os_mbuf_concat(a, b);
    os_mbuf_concat(a, c);
    ext.mpe_put_cb = put_cb;
    ext.mpe_put_arg = &puts_seen;
    refused = b;
    CHECK(os_mbuf_free_chain(a) == OS_EBUSY && puts_seen == 2 && ext.mpe_mp.mp_num_free == 2);
    refused = NULL;
    CHECK(os_mbuf_free_chain(b) == 0 && puts_seen == 4 && ext.mpe_mp.mp_num_free == 4);
    struct os_mbuf external = {0};
    CHECK(os_mbuf_free(&external) == 0);
}
static unsigned events;
static void mq_event(struct os_event *e)
{
    CHECK(e->ev_arg == &events);
    events++;
}
static void packet_queue(void)
{
    static struct os_mqueue mq;
    static struct os_eventq eq;
    os_eventq_init(&eq);
    CHECK(os_mqueue_init(&mq, mq_event, &events) == 0);
    struct os_mbuf *a = os_mbuf_get_pkthdr(&pool, 3), *b = os_mbuf_get_pkthdr(&pool, 0),
                   *plain = os_mbuf_get(&pool, 5);
    CHECK(plain && OS_MBUF_LEADINGSPACE(plain) == 5 && OS_MBUF_TRAILINGSPACE(plain) == CAP - 5);
    CHECK(os_mqueue_put(&mq, &eq, plain) == OS_EINVAL && os_mqueue_get(&mq) == NULL);
    CHECK(os_mqueue_put(&mq, &eq, a) == 0 && os_mqueue_put(&mq, &eq, b) == 0);
    CHECK(mq.mq_head.stqh_first == OS_MBUF_PKTHDR(a) &&
          mq.mq_head.stqh_last == &OS_MBUF_PKTHDR(b)->omp_next.stqe_next);
    os_eventq_run(&eq);
    CHECK(events == 1 && os_eventq_get_no_wait(&eq) == NULL);
    CHECK(os_mqueue_get(&mq) == a && os_mqueue_get(&mq) == b && os_mqueue_get(&mq) == NULL);
    CHECK(mq.mq_head.stqh_last == &mq.mq_head.stqh_first);
    CHECK(os_mbuf_free(a) == 0 && os_mbuf_free(b) == 0 && os_mbuf_free(plain) == 0);
}
static void nested_mask(void)
{
    struct os_mqueue q;
    os_sr_t sr;
    CHECK(os_mqueue_init(&q, NULL, NULL) == 0);
    OS_ENTER_CRITICAL(sr);
    struct os_mbuf *m = os_mbuf_get_pkthdr(&pool, 0);
    CHECK(m && os_arch_in_critical());
    CHECK(os_mqueue_put(&q, NULL, m) == 0 && os_arch_in_critical());
    CHECK(os_mqueue_get(&q) == m && os_arch_in_critical());
    CHECK(os_mbuf_free(m) == 0 && os_arch_in_critical());
    OS_EXIT_CRITICAL(sr);
}
static void failures(void)
{
    struct os_mbuf *m, *p, *held[BUFS];
    unsigned h, k, n;
    CHECK(os_mbuf_len(NULL) == 0 && os_mbuf_free_chain(NULL) == 0);
    CHECK(os_mbuf_get(&pool, CAP + 1) == NULL && os_mbuf_get_pkthdr(&pool, UINT8_MAX) == NULL);
    CHECK(os_mbuf_append(NULL, NULL, 0) == OS_EINVAL && os_mbuf_copydata(NULL, 0, 0, NULL) == 0);
    CHECK(!os_mbuf_pack_chains(NULL, NULL) && os_mbuf_cmpf(NULL, 0, NULL, 0) == 0);
    CHECK(os_mbuf_copydata(NULL, -1, 1, output) == -1 &&
          os_mbuf_copydata(NULL, 0, -1, output) == -1);
    m = os_mbuf_get_pkthdr(&pool, 2);
    CHECK(m);
    h = m->om_pkthdr_len;
    CHECK(os_mbuf_append(m, input, CAP) == 0);
    uint16_t sub = 999;
    CHECK(os_mbuf_off(m, -1, &sub) == NULL && sub == 999);
    CHECK(os_mbuf_off(m, CAP, &sub) == SLIST_NEXT(m, om_next) && sub == h);
    CHECK(os_mbuf_cmpf(m, CAP, input, 1) == INT_MAX && os_mbuf_cmpm(m, 0, m, CAP, 1) == INT_MAX);
    CHECK(os_mbuf_extend(m, UINT16_MAX) == NULL && os_mbuf_widen(m, 0, UINT16_MAX) == SYS_ENOMEM);
    bytes(m, input, CAP);
    CHECK(blocks.mp_num_free == BUFS - 2);
    k = 0;
    while (blocks.mp_num_free > 1) {
        held[k++] = os_mbuf_get(&pool, 0);
    }
    CHECK(os_mbuf_dup(m) == NULL && blocks.mp_num_free == 1);
    CHECK(os_mbuf_append(m, input, 3 * CAP) == OS_ENOMEM);
    n = 3 * CAP - h;
    CHECK(os_mbuf_len(m) == n && OS_MBUF_PKTLEN(m) == n && blocks.mp_num_free == 0);
    CHECK(os_mbuf_copydata(m, 0, CAP, output) == 0 && !memcmp(output, input, CAP));
    CHECK(os_mbuf_extend(m, 1) == NULL && os_mbuf_prepend(m, 1) == NULL && blocks.mp_num_free == 3);
    while (k) {
        CHECK(os_mbuf_free(held[--k]) == 0);
    }
    CHECK(blocks.mp_num_free == BUFS);
    m = os_mbuf_get_pkthdr(&pool, 3);
    CHECK(m && os_mbuf_append(m, input, 8) == 0);
    CHECK(os_mbuf_pullup(m, 9) == NULL && blocks.mp_num_free == BUFS);
    m = os_mbuf_get(&pool, 0);
    p = os_mbuf_get(&pool, 0);
    CHECK(m && p);
    CHECK(os_mbuf_append(p, input, 7) == 0 && os_mbuf_appendfrom(m, p, 3, 8) == OS_EINVAL);
    CHECK(os_mbuf_len(m) == 4 && os_mbuf_cmpf(m, 0, input + 3, 4) == 0);
    CHECK(os_mbuf_widen(m, 5, 1) == SYS_EINVAL && os_mbuf_widen(m, 2, 3) == 0);
    CHECK(os_mbuf_copyinto(m, 2, "ABC", 3) == 0 && os_mbuf_cmpf(m, 2, "ABC", 3) == 0);
    CHECK(os_mbuf_copydata(m, 7, 1, output) == -1 && os_mbuf_copyinto(m, 8, input, 1) == -1);
    CHECK(os_mbuf_append(m, input, CAP - 7) == 0 && os_mbuf_widen(m, CAP, 11) == 0 &&
          os_mbuf_len(m) == CAP + 11);
    CHECK(os_mbuf_free_chain(m) == 0 && os_mbuf_free(p) == 0);
    m = os_mbuf_get_pkthdr(&pool, 0);
    p = os_mbuf_get_pkthdr(&pool, 3);
    CHECK(os_mbuf_append(m, input, 6) == 0 && os_mbuf_append(p, input + 6, 9) == 0);
    m = os_mbuf_pack_chains(m, p);
    bytes(m, input, 15);
    CHECK(blocks.mp_num_free == BUFS - 1 && os_mbuf_free(m) == 0);
}
static void large_chain(void)
{
    enum { PAYLOAD = 32768 + (MYNEWT_VAL(OS_MEMPOOL_GUARD) && sizeof(void *) == 8 ? 4 : 0),
           BLOCK = sizeof(struct os_mbuf) + PAYLOAD };
    static struct os_mempool mp;
    static struct os_mbuf_pool large;
    static os_membuf_t data[OS_MEMPOOL_SIZE(3, BLOCK)] __attribute__((aligned(8)));
    CHECK(os_mempool_init(&mp, 3, BLOCK, data, "large-chain") == OS_OK);
    CHECK(os_mbuf_pool_init(&large, &mp, BLOCK, 3) == 0);
    struct os_mbuf *m = os_mbuf_get_pkthdr(&large, 0);
    CHECK(m);
    unsigned first = OS_MBUF_TRAILINGSPACE(m);
    uint8_t *a = os_mbuf_extend(m, first);
    uint8_t *b = os_mbuf_extend(m, PAYLOAD);
    CHECK(a && b);
    memset(a, 0x51, first);
    memset(b, 0x72, PAYLOAD);
    unsigned final = 65537 - first - PAYLOAD;
    uint8_t *c = os_mbuf_extend(m, final);
    CHECK(c && !os_mbuf_get(&large, 0));
    memset(c, 0x93, final);
    CHECK(os_mbuf_len(m) == 1 && OS_MBUF_PKTLEN(m) == 1);
    CHECK(os_mbuf_cmpm(m, 0, m, 0, UINT16_MAX) == 0);
    CHECK(os_mbuf_copydata(m, first - 1, 2, output) == 0 && output[0] == 0x51 && output[1] == 0x72);
    CHECK(os_mbuf_copydata(m, 65535, 2, output) == 0 && output[0] == 0x93 && output[1] == 0x93);
    uint16_t sub;
    CHECK(os_mbuf_off(m, 65537, &sub) == SLIST_NEXT(SLIST_NEXT(m, om_next), om_next) &&
          sub == final);
    CHECK(os_mbuf_free_chain(m) == 0 && mp.mp_num_free == 3 && os_mempool_unregister(&mp) == 0);
}

/* Preserve two observable boundary results of this exact upstream revision. */
static void baseline_edges(void)
{
    struct os_mbuf *m = os_mbuf_get_pkthdr(&pool, 0);
    CHECK(m && os_mbuf_append(m, input, CAP) == 0);
    CHECK(os_mbuf_copyinto(m, CAP - 4, input, 12) == 0);
    CHECK(os_mbuf_len(m) == CAP + 8 && OS_MBUF_PKTLEN(m) == CAP + 4);
    CHECK(os_mbuf_free_chain(m) == 0);
    m = os_mbuf_get(&pool, 0);
    CHECK(m && os_mbuf_append(m, input, CAP) == 0);
    CHECK(os_mbuf_widen(m, CAP - 10, CAP) == 0);
    CHECK(os_mbuf_len(m) == 2 * CAP - 10 && blocks.mp_num_free == BUFS - 3);
    CHECK(os_mbuf_free_chain(m) == 0 && blocks.mp_num_free == BUFS - 1);
    /* All external clients have relinquished this dedicated fixture. */
    CHECK(os_mempool_clear(&blocks) == 0 && blocks.mp_num_free == BUFS);
}
static void system_pools(void)
{
    unsigned total = MYNEWT_VAL(MSYS_1_BLOCK_COUNT) + MYNEWT_VAL(MSYS_2_BLOCK_COUNT);
    CHECK(os_msys_count() == (int)total && os_msys_num_free() == (int)total);
#if MYNEWT_VAL(MSYS_1_SANITY_MIN_COUNT) && MYNEWT_VAL(MSYS_2_SANITY_MIN_COUNT)
    extern struct memory_sanity_list {
        struct os_sanity_check *slh_first;
    } g_os_sanity_check_list;
    struct os_sanity_check *sc = g_os_sanity_check_list.slh_first;
    while (sc && (!sc->sc_func || sc->sc_checkin_itvl !=
                                      OS_TICKS_PER_SEC * MYNEWT_VAL(MSYS_SANITY_TIMEOUT) / 1000)) {
        sc = SLIST_NEXT(sc, sc_next);
    }
    CHECK(sc && sc->sc_func(sc, sc->sc_arg) == 0);
    struct os_mbuf *sys[MYNEWT_VAL(MSYS_1_BLOCK_COUNT)];
    for (unsigned i = 0; i < MYNEWT_VAL(MSYS_1_BLOCK_COUNT); i++) {
        sys[i] = os_msys_get(1, 0);
        CHECK(sys[i] && sys[i]->om_omp->omp_pool == os_mempool_get("msys_1", NULL));
    }
    CHECK(sc->sc_func(sc, sc->sc_arg) == OS_ENOMEM);
    struct os_mbuf *large = os_msys_get(1, 0);
    CHECK(large && large->om_omp->omp_pool == os_mempool_get("msys_2", NULL));
    CHECK(os_mbuf_free(large) == 0);
    for (unsigned i = 0; i < MYNEWT_VAL(MSYS_1_BLOCK_COUNT); i++) {
        CHECK(os_mbuf_free(sys[i]) == 0);
    }
    CHECK(sc->sc_func(sc, sc->sc_arg) == 0);
#endif
    static struct os_mempool sm[3];
    static struct os_mbuf_pool sp[3];
    static os_membuf_t mem[3][OS_MEMPOOL_SIZE(2, 128)] __attribute__((aligned(8)));
    os_msys_reset();
    CHECK(os_msys_count() == 0 && !os_msys_get(1, 0) && !os_msys_get_pkthdr(1, 0));
    const unsigned sz[3] = {128, 64, 64};
    for (unsigned i = 0; i < 3; i++) {
        CHECK(os_mempool_init(&sm[i], 2, sz[i], mem[i], "selection") == 0);
        CHECK(os_mbuf_pool_init(&sp[i], &sm[i], sz[i], 2) == 0 && os_msys_register(&sp[i]) == 0);
    }
    CHECK(os_msys_count() == 6 && os_msys_num_free() == 6);
    struct os_mbuf *held[6];
    unsigned index[6] = {1, 1, 2, 2, 0, 0};
    for (unsigned i = 0; i < 6; i++) {
        held[i] = os_msys_get(1, 0);
        CHECK(held[i] && held[i]->om_omp == &sp[index[i]]);
    }
    CHECK(os_msys_get(0, 0) == NULL && os_msys_num_free() == 0);
    for (unsigned i = 0; i < 6; i++) {
        CHECK(os_mbuf_free(held[i]) == 0);
    }
    held[0] = os_msys_get(0, 2);
    CHECK(held[0] && held[0]->om_omp == &sp[0]);
    held[1] = os_msys_get(UINT16_MAX, 0);
    CHECK(held[1] && held[1]->om_omp == &sp[0]);
    held[2] = os_msys_get(0, 0);
    CHECK(held[2] && held[2]->om_omp == &sp[2]);
    for (unsigned i = 0; i < 3; i++) {
        CHECK(os_mbuf_free(held[i]) == 0);
    }
    CHECK(os_msys_get(1, sp[1].omp_databuf_len + 1) == NULL && os_msys_num_free() == 6);
    held[0] = os_msys_get_pkthdr(2, 256);
    CHECK(held[0] && held[0]->om_omp == &sp[0] && OS_MBUF_USRHDR_LEN(held[0]) == 0);
    CHECK(os_mbuf_free(held[0]) == 0);
    os_msys_reset();
    for (unsigned i = 0; i < 3; i++) {
        CHECK(os_mempool_unregister(&sm[i]) == 0);
    }
}
static void diagnostics(void)
{
    unsigned stride = OS_MEMPOOL_BYTES(1, RAW_SIZE);
    CHECK(os_mempool_clear(&raw) == 0);
    for (unsigned i = 0; i < NB; i++) {
        uint8_t *block = (uint8_t *)raw_data + i * stride;
#if MYNEWT_VAL(OS_MEMPOOL_POISON)
        uint32_t word;
        memcpy(&word, block + sizeof(struct os_memblock), 4);
        CHECK(word == 0xde7ec7ed);
#endif
#if MYNEWT_VAL(OS_MEMPOOL_GUARD)
        uint32_t guard;
        memcpy(&guard, block + OS_ALIGN(RAW_SIZE, OS_ALIGNMENT), 4);
        CHECK(guard == 0xbaff1ed1u);
#endif
        (void)block;
    }
#if MYNEWT_VAL(BSP_SIMULATED)
    const char *fault = getenv("RUST_MYNEWT_MEMORY_FAULT");
    if (fault) {
        uint32_t zero = 0;
        if (!strcmp(fault, "guard")) {
            void *b = os_memblock_get(&raw);
            memcpy((char *)b + OS_ALIGN(RAW_SIZE, OS_ALIGNMENT), &zero, 4);
            os_memblock_put(&raw, b);
        }
        if (!strcmp(fault, "poison")) {
            memcpy((char *)raw_data + sizeof(struct os_memblock), &zero, 4);
            os_memblock_get(&raw);
        }
        if (!strcmp(fault, "duplicate")) {
            void *b = os_memblock_get(&raw);
            os_memblock_put(&raw, b);
            os_memblock_put(&raw, b);
        }
        exit(92); /* Negative controls must be caught by the kernel assertion. */
    }
#endif
}
int mynewt_main(int argc, char **argv)
{
    sysinit();
    for (unsigned i = 0; i < sizeof(input); i++) {
        input[i] = (uint8_t)(i * 17 + 3);
    }
    system_pools();
    pools();
#if MYNEWT_VAL(OS_SYSVIEW_TRACE_MEMPOOL) && MYNEWT_VAL(OS_SYSVIEW_TRACE_MBUF)
    extern int memory_trace_contract(struct os_mbuf_pool *);
    CHECK(memory_trace_contract(&pool));
#endif
    diagnostics();
    callbacks();
    packet_queue();
    nested_mask();
    failures();
    baseline_edges();
    large_chain();
    for (unsigned i = 0; i < 4; i++) {
        state = seeds[i];
        digest = 2166136261u;
        pool_stress();
        chain_stress();
        memory_digest[i] = digest;
    }
    CHECK(os_mempool_unregister(&ext.mpe_mp) == 0 && os_mempool_unregister(&blocks) == 0 &&
          os_mempool_unregister(&raw) == 0);
    memory_pass = 1;
#if MYNEWT_VAL(BSP_SIMULATED)
    printf("memory-stress %u %u", (unsigned)memory_pool_ops, (unsigned)memory_chain_ops);
    for (unsigned i = 0; i < 4; i++) {
        printf(" %u", (unsigned)memory_digest[i]);
    }
    puts("");
    exit(0);
#else
    os_eventq_loop(os_eventq_dflt_get());
#endif
}
