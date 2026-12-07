/* SPDX-License-Identifier: Apache-2.0 */
#include "testutil/testutil.h"
#include "ble_hs_test_util.h"
#include "bleprph.h"

static uint16_t random_handle, static_handle, smp_handle;
static void
dispatch_one(void)
{
    struct os_event *ev = os_eventq_get_no_wait(os_eventq_dflt_get());
    TEST_ASSERT_FATAL(ev != NULL && ev->ev_cb != NULL);
    ev->ev_cb(ev);
}

static void
registered(struct ble_gatt_register_ctxt *ctx, void *arg)
{
    if (ctx->op == BLE_GATT_REGISTER_OP_CHR) {
        char uuid[BLE_UUID_STR_LEN];
        ble_uuid_to_str(ctx->chr.chr_def->uuid, uuid);
        if (strcmp(uuid, "5c3a659e-897e-45e1-b016-007107c96df6") == 0) {
            random_handle = ctx->chr.val_handle;
        } else if (strcmp(uuid, "5c3a659e-897e-45e1-b016-007107c96df7") == 0) {
            static_handle = ctx->chr.val_handle;
        } else if (strcmp(uuid, "da2e7828-fbce-4e01-ae9e-261174997c48") == 0) {
            smp_handle = ctx->chr.val_handle;
        }
    }
}

TEST_CASE_SELF(bleprph_att_security)
{
    uint8_t value = 0, data[2] = {0xa5, 0x11};
    uint8_t address[6] = {1, 2, 3, 4, 5, 6};
    ble_hs_test_util_init_no_start();
    ble_hs_cfg.gatts_register_cb = registered;
    TEST_ASSERT_FATAL(gatt_svr_init() == 0);
    for (unsigned i = 0; i < 32 && !ble_hs_synced(); i++) {
        dispatch_one();
    }
    TEST_ASSERT_FATAL(ble_hs_synced() && random_handle && static_handle && smp_handle);
    ble_hs_test_util_create_conn(1, address, NULL, NULL);
    TEST_ASSERT_FATAL(ble_hs_test_util_rx_att_read_req(1, static_handle) == 0);
    ble_hs_test_util_verify_tx_read_rsp(&value, 1);
    TEST_ASSERT_FATAL(ble_hs_test_util_rx_att_write_req(1, static_handle, data, 1) ==
                      BLE_HS_ATT_ERR(BLE_ATT_ERR_INSUFFICIENT_AUTHEN));
    ble_hs_test_util_verify_tx_err_rsp(BLE_ATT_OP_WRITE_REQ, static_handle, BLE_ATT_ERR_INSUFFICIENT_AUTHEN);
    TEST_ASSERT_FATAL(ble_hs_test_util_rx_att_read_req(1, random_handle) ==
                      BLE_HS_ATT_ERR(BLE_ATT_ERR_INSUFFICIENT_AUTHEN));
    ble_hs_test_util_verify_tx_err_rsp(BLE_ATT_OP_READ_REQ, random_handle, BLE_ATT_ERR_INSUFFICIENT_AUTHEN);

    /* Same host-side security-state fixture as the pinned ATT server tests.
     * A physical peer is needed to establish pairing and link encryption. */
    ble_hs_lock();
    struct ble_hs_conn *conn = ble_hs_conn_find(1);
    TEST_ASSERT_FATAL(conn != NULL);
    conn->bhc_sec_state.encrypted = 1;
    ble_hs_unlock();

    TEST_ASSERT_FATAL(ble_hs_test_util_rx_att_write_req(1, static_handle, data, 2) == BLE_HS_EAPP);
    ble_hs_test_util_verify_tx_err_rsp(BLE_ATT_OP_WRITE_REQ, static_handle, BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN);
    TEST_ASSERT_FATAL(ble_hs_test_util_rx_att_write_req(1, static_handle, data, 1) == 0);
    ble_hs_test_util_verify_tx_write_rsp();
    TEST_ASSERT_FATAL(ble_hs_test_util_rx_att_read_req(1, static_handle) == 0);
    ble_hs_test_util_verify_tx_read_rsp(data, 1);
    TEST_ASSERT_FATAL(ble_hs_test_util_rx_att_read_req(1, random_handle) == 0);
    struct os_mbuf *response = ble_hs_test_util_prev_tx_dequeue_pullup();
    TEST_ASSERT_FATAL(response != NULL && OS_MBUF_PKTLEN(response) == 5);
    TEST_ASSERT(response->om_data[0] == BLE_ATT_OP_READ_RSP);
    /* The SMP characteristic has one automatically generated CCCD. Exercise
     * the real management handler and drain its work on the default queue. */
    uint8_t cccd[2] = {1, 0};
    TEST_ASSERT_FATAL(ble_hs_test_util_rx_att_write_req(1, smp_handle + 1, cccd, 2) == 0);
    ble_hs_test_util_verify_tx_write_rsp();
    static const uint8_t echo[] = {2, 0, 0, 6, 0, 0, 0x42, 0, 0xa1, 0x61, 'd', 0x62, 'm', '7'};
    TEST_ASSERT_FATAL(ble_hs_test_util_rx_att_write_cmd(1, smp_handle, echo, sizeof echo) == 0);
    for (unsigned i = 0; i < 32 && !ble_hs_test_util_prev_tx_queue_sz(); i++) {
        dispatch_one();
    }
    response = ble_hs_test_util_prev_tx_dequeue_pullup();
    TEST_ASSERT_FATAL(response != NULL);
    /* ATT notification + SMP write response + one CBOR map {"r":"m7"}. */
    const uint8_t expected[] = {0x1b, (uint8_t)smp_handle, (uint8_t)(smp_handle >> 8),
        3, 0, 0, 7, 0, 0, 0x42, 0, 0xbf, 0x61, 'r', 0x62, 'm', '7', 0xff};
    TEST_ASSERT_FATAL(OS_MBUF_PKTLEN(response) == sizeof expected);
    TEST_ASSERT_FATAL(memcmp(response->om_data, expected, sizeof expected) == 0);
    ble_hs_test_util_assert_mbufs_freed(NULL);
}

TEST_SUITE(bleprph_native)
{
    bleprph_att_security();
}

int main(void)
{
    bleprph_native();
    return tu_any_failed;
}
