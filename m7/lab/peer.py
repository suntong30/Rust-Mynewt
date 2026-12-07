#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise a specific physical bleprph peripheral from Linux/BlueZ; retain raw JSONL."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import socket
import struct
import time
from datetime import datetime, timezone


def args():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--board-id",required=True,help="DK serial read from its debug probe")
    p.add_argument("--adapter",required=True,help="BlueZ controller, e.g. hci0")
    p.add_argument("--peer-id", help="physical BLE controller ID; defaults to Linux host/adapter")
    p.add_argument("--address",required=True,help="peripheral address for this image")
    p.add_argument("--variant",choices=["c","rust"],required=True)
    p.add_argument("--image",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True,help="new JSONL path")
    p.add_argument("--seconds",type=int,default=1800,help="minimum connected soak time")
    opts = p.parse_args()
    if opts.seconds <= 0:
        p.error("soak duration must be positive")
    return opts


def uuid16(value):
    return "0000"+value+"-0000-1000-8000-00805f9b34fb"


async def exercise(options, record):
    from bleak import BleakClient, BleakScanner
    import cbor2

    static = "5c3a659e-897e-45e1-b016-007107c96df7"
    random = "5c3a659e-897e-45e1-b016-007107c96df6"
    smp = "da2e7828-fbce-4e01-ae9e-261174997c48"
    def is_dut(device, adv):
        if device.address.lower() != options.address.lower() or adv.local_name != "nimble-bleprph":
            return False
        if uuid16("1811") not in adv.service_uuids:
            return False
        record("advertisement", address=device.address, services=adv.service_uuids, rssi=adv.rssi)
        return True

    last = None
    for cycle in range(2):
        device = await BleakScanner.find_device_by_filter(is_dut, timeout=30, adapter=options.adapter)
        if device is None:
            raise RuntimeError("Target advertisement not received")
        disconnected = asyncio.Event()
        async with BleakClient(device, adapter=options.adapter, timeout=30,
                               disconnected_callback=lambda _: disconnected.set()) as client:
            record("connected",cycle=cycle)
            version = await client.read_gatt_char(uuid16("2a26"))
            before = bytes(await client.read_gatt_char(static))
            if len(before)!=1 or (last is not None and before!=last) or version.rstrip(b"\0") != b"1.0.0":
                raise ValueError(f"Unexpected DIS version or static read: {version!r}, {before!r}")
            await client.pair()
            number = await client.read_gatt_char(random)
            if len(number)!=4:
                raise ValueError("Expected four encrypted random-value bytes")
            last = bytes([before[0]^0x5a])
            await client.write_gatt_char(static,last,response=True)
            if bytes(await client.read_gatt_char(static))!=last:
                raise ValueError("Encrypted write/readback mismatch")
            record("gatt_read_write",cycle=cycle,version=version.hex(),encrypted_read=number.hex(),written=last.hex())
            # The OS-management echo uses the same characteristic for Write
            # Without Response and notifications. Each response must echo our seq and payload.
            messages = asyncio.Queue()
            await client.start_notify(smp,lambda _,data: messages.put_nowait(bytes(data)))
            start = time.monotonic()
            seq = 0
            while True:
                token = "m7%02x" % seq
                payload = cbor2.dumps({"d":token})
                header = struct.pack(">BBHHBB",2,0,len(payload),0,seq,0)
                await client.write_gatt_char(smp,header+payload,response=False)
                response = await asyncio.wait_for(messages.get(),10)
                fields = struct.unpack(">BBHHBB",response[:8])
                if fields != (3,0,len(response)-8,0,seq,0) or cbor2.loads(response[8:]).get("r")!=token:
                    raise ValueError("SMP echo notification mismatch: "+response.hex())
                elapsed = time.monotonic() - start
                record("notification", cycle=cycle, seq=seq, data=response.hex(), elapsed=elapsed)
                if cycle==0 or elapsed>=options.seconds:
                    break
                seq = (seq+1)%256
                await asyncio.sleep(1)
            record("soak", cycle=cycle, elapsed=time.monotonic()-start)
            await client.stop_notify(smp)
        await asyncio.wait_for(disconnected.wait(),10)
        record("disconnected",cycle=cycle)
    # Rediscovery after the second disconnect is a separate observable result.
    if not await BleakScanner.find_device_by_filter(is_dut,timeout=30,adapter=options.adapter):
        raise RuntimeError("Peripheral did not resume advertising after soak")


if __name__=="__main__":
    opt = args()
    with opt.out.open("x") as f:
        def record(event, **fields):
            print(json.dumps(dict(utc=datetime.now(timezone.utc).isoformat(),event=event,**fields)),file=f,flush=True)
        record("start",board=opt.board_id,adapter=opt.adapter,address=opt.address,variant=opt.variant,
               peer=opt.peer_id or (socket.gethostname()+"/"+opt.adapter),
               image_sha256=hashlib.sha256(opt.image.read_bytes()).hexdigest(),seconds=opt.seconds)
        try:
            asyncio.run(exercise(opt,record))
            record("PASS")
        except Exception as exc:
            record("FAIL",error=repr(exc))
            raise
