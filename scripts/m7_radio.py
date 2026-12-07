# SPDX-License-Identifier: Apache-2.0
"""Pair the packaged peripheral with a separate, unmodified NimBLE central in Renode."""
import re
import shlex
import subprocess

from common import TOOLS
from m7_compare import elf_for, save
from nrf_model import board_model


def prepare_board(run):
    base = board_model(run)
    blank = run/"erased.bin"
    blank.write_bytes(bytes([255])*0x100000)

    board = run/"ble.repl"
    # The pinned model has memory-backed flash. Provision erased FCB areas,
    # ready status and factory geometry for the app's real flash driver.
    board.write_text(f'using "{base}"\nsysbus:\n    init:\n'
        '        Tag <0x4001e400, 0x4001e403> "NVMC.READY" 1\n'
        '        Tag <0x4001e408, 0x4001e40b> "NVMC.READYNEXT" 1\n'
        '        Tag <0x10000010, 0x10000013> "FICR.CODEPAGESIZE" 0x1000\n'
        '        Tag <0x10000014, 0x10000017> "FICR.CODESIZE" 0x100\n')
    return board


def load_image(run, elf, uart, bootbin):
    blank = run/"erased.bin"
    return [f'sysbus LoadSymbolsFrom @{elf}', f'sysbus LoadBinary @{blank} 0',
            f'sysbus LoadBinary @{bootbin} 0', f'sysbus LoadBinary @{elf.with_suffix(".img")} 0xc000',
            'sysbus WriteDoubleWord 0x10001200 18', 'sysbus WriteDoubleWord 0x10001204 18',
            'sysbus WriteDoubleWord 0x1000120c 0xfffffffe', f'sysbus.uart0 CreateFileBackend @{uart}',
            'sysbus.cpu SP `sysbus ReadDoubleWord 0`', 'sysbus.cpu PC `sysbus ReadDoubleWord 4`']


def advertisement(frame):
    """Decode the actual ADV_IND payload, excluding padding in Renode's RX buffer."""
    if len(frame) < 12 or frame[:4] != bytes.fromhex("d6be898e") or frame[4] & 15:
        return None
    end = 6 + (frame[5] & 63)
    if not 12 <= end <= len(frame):
        return None
    fields = {}
    pos = 12  # access address, LL header and AdvA
    while pos < end:
        size = frame[pos]
        if not size or pos+1+size > end:
            return None
        fields[frame[pos+1]] = frame[pos+2:pos+1+size]
        pos += size+1
    if fields.get(9) == b"nimble-bleprph" and fields.get(3) == bytes.fromhex("1118"):
        return frame[:end].hex()
    return None


def radio(variant, work, peer, bootbin, report):
    run = work/"model-radio"
    run.mkdir(exist_ok=True)
    base = prepare_board(run)
    lines = ['emulation CreateBLEMedium "wireless"', 'emulation SetSeed 10']
    logs = report/"logs"
    for role, elf in (("peripheral",elf_for(work)), ("central",elf_for(peer,"blecent"))):
        uart = logs/f"{variant}-{role}-uart.log"
        frames = logs/f"{variant}-{role}-frames.log"
        uart.write_bytes(b"")
        frames.write_bytes(b"")
        hook = run/(role+"-tap.py")
        hook.write_text("# coding: utf-8\nwith open(u"+repr(str(frames))+", 'a') as f:\n"
                        "    f.write(''.join('%02x' % x for x in packet)+'\\n')\n")
        lines += [f'mach create "{role}"', f'machine LoadPlatformDescription @{base}',
                  'connector Connect sysbus.radio wireless', f'wireless SetPacketHookFromFile sysbus.radio @{hook}']
        if role == "central":
            lines.append('sysbus Tag <0x100000a4, 0x100000a7> "DEVICEADDR[0]" 0x11223344')
        lines += load_image(run, elf, uart, bootbin)
    lines += ['emulation SetGlobalQuantum "0.00001"', 'emulation RunFor "6"', 'quit']
    script = run/"pair.resc"
    script.write_text("\n".join(lines)+"\n")
    args = list(map(str,[TOOLS/"renode/renode","--disable-xwt","--console","--plain","--config",run/"renode.config",script]))
    log = logs/(variant+"-renode.log")
    with log.open("w") as f:
        print("$ "+shlex.join(args),file=f,flush=True)
        subprocess.run(args, stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,timeout=140,check=True)
    dev = (logs/f"{variant}-peripheral-uart.log").read_text()
    central = (logs/f"{variant}-central-uart.log").read_text()
    air = (logs/f"{variant}-central-frames.log").read_text().splitlines()
    advertised = list(filter(None,(advertisement(bytes.fromhex(p)) for p in air)))
    reconnect = re.compile(r"connection established.*?disconnect; reason=\d+.*?connection established",re.S|re.I)
    result = dict(boot_and_service_registration="registered service 59462f12" in dev,
                  advertisements_with_name_and_ans=len(advertised), example_frame=next(iter(advertised),None),
                  peripheral_connections=dev.count("connection established; status=0"),
                  central_connections=central.count("Connection established"),
                  disconnect_reasons=re.findall(r"disconnect; reason=(\d+)",dev),
                  reconnect_both=bool(reconnect.search(dev) and reconnect.search(central)),
                  central_discovery_errors=re.findall(r"Service discovery failed; status=(\d+)",central),
                  central_read_callbacks=re.findall(r"Read complete; status=(\d+)",central,re.I),
                  central_write_callbacks=re.findall(r"Write complete; status=(\d+)",central,re.I),
                  central_subscribe_callbacks=re.findall(r"Subscribe complete; status=(\d+)",central,re.I))
    result["service_discovery"] = ("PASS" if "Service discovery complete; status=0" in central else
                                   "FAIL" if result["central_discovery_errors"] else "NOT OBSERVED")
    save(report/(variant+"-radio.json"), result)
    return result


def benchmark_workload(v, work, bootbin, report):
    """Only count genuine handoffs in the model. Cycle statistics are board-only."""
    run = work/"bench-model"
    run.mkdir(exist_ok=True)
    board = prepare_board(run)
    uart = report/"logs"/(v+"-bench-uart.log")
    uart.write_bytes(b"")
    script = run/"bench.resc"
    steps = ["mach create",f"machine LoadPlatformDescription @{board}"]
    steps += load_image(run,elf_for(work),uart,bootbin)
    # No connected peer. The real firmware still advertises while the fixture
    # drives RTC0 interrupts, receiver and sender, and sleeps between samples.
    steps += ['emulation RunFor "28"', 'quit']
    script.write_text("\n".join(steps)+"\n")
    cmd = list(map(str,[TOOLS/"renode/renode","--disable-xwt","--console","--plain","--config",run/"config",script]))
    log = report/"logs"/(v+"-bench-model.log")
    with log.open("w") as f:
        print("$ "+shlex.join(cmd),file=f,flush=True)
        subprocess.run(cmd,stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,timeout=100,check=True)
    content = uart.read_text()
    if "M7 HANDOFFS 1056" not in content:
        raise ValueError(f"{v}: RTC0 handoff workload did not finish; see {uart}")
    return dict(irq_wakeups=1056,task_handoffs=1056,hardware_samples=0,
                model_counter_active="M7 NO TIMINGS" not in content)
