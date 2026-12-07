# SPDX-License-Identifier: Apache-2.0
import gzip
import hashlib
import re
from common import TOOLS


def board_model(run_dir):
    model = TOOLS / "renode"
    svd = TOOLS / "cache/NRF52840.svd.gz"
    if hashlib.sha256(svd.read_bytes()).hexdigest() != "e5249c6a4a4bc66adbf644b97cff3b497cfdb9727eac0b3f77be576d2edd7db4":
        raise SystemExit("Unexpected nRF52840 SVD")
    (run_dir / "nrf52840.svd").write_bytes(gzip.decompress(svd.read_bytes()))
    cpu = (model / "platforms/cpus/nrf52840.repl").read_text()
    cpu = cpu.replace("https://dl.antmicro.com/projects/renode/svd/NRF52840.svd.gz", str(run_dir/"nrf52840.svd"))
    # Nordic's nrf52840_peripherals.h defines RTC1_CC_NUM=4. The pinned BSP uses CC[3].
    cpu, count = re.subn(r"(rtc1: Timers.NRF52840_RTC[^\n]*\n    numberOfEvents: )3", r"\g<1>4", cpu)
    if count != 1:
        raise SystemExit("Unexpected RTC1 model")
    (run_dir / "cpu.repl").write_text(cpu)
    board = (model/"platforms/boards/nrf52840dk_nrf52840.repl").read_text()
    board = board.replace("platforms/cpus/nrf52840.repl", str(run_dir/"cpu.repl"))
    (run_dir/"board.repl").write_text(board + "\nuicr: Memory.MappedMemory @ sysbus 0x10001000\n    size: 0x1000\n")
    return run_dir/"board.repl"
