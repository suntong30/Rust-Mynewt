#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare two complete UART captures from the measurement-only images."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import statistics


def load(path):
    # Mynewt's full console prefixes each line with its decimal OS timestamp.
    text = re.sub(r"(?m)^\d+ (?=M7 )","",path.read_text())
    blocks = re.findall(r"(?m)^M7 BEGIN (\d+)\r?$([\s\S]*?)^M7 END\r?$",text)
    if len(blocks)!=1:
        raise ValueError(f"{path}: expected one complete capture")
    n, body = blocks[0]
    rows = [list(map(int,row)) for row in re.findall(r"(?m)^M7 S (\d+) (\d+) (\d+) (\d+) (\d+)\r?$",body)]
    if int(n)!=1024 or [r[0] for r in rows] != list(range(int(n))):
        raise ValueError(f"{path}: incomplete or out-of-order samples")
    stacks = re.findall(r"(?m)^M7 STACK (.+) (\d+) (\d+)\r?$",body)
    pools = re.findall(r"(?m)^M7 POOL (.+) (\d+) (\d+) (\d+) (\d+)\r?$",body)
    if not stacks or not pools or any(not all(r[1:3]) for r in rows):
        raise ValueError(f"{path}: missing resource snapshots or inactive counter")
    def stats(items):
        data = sorted(items)
        return dict(n=len(data),min=data[0],median=statistics.median(data),
                    p95=data[math.ceil(len(data)*0.95)-1],p99=data[math.ceil(len(data)*0.99)-1],max=data[-1])
    return dict(uart_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                cycles={k:stats(row[i] for row in rows) for i,k in enumerate(
                    ("handoff","irq_wake","empty_critical_pair","back_to_back_read"),1)},
                stacks_bytes={k:dict(used=int(u),capacity=int(c)) for k,u,c in stacks},
                pools={k:dict(block_bytes=int(s),capacity=int(c),free=int(f),min_free=int(m)) for k,s,c,f,m in pools})


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--board-id",required=True,help="same physical DK probe serial for both captures")
    p.add_argument("--workload",required=True,help="advertising/peer setup used in both captures")
    p.add_argument("c_uart",type=Path)
    p.add_argument("rust_uart",type=Path)
    o=p.parse_args()
    c,r=load(o.c_uart),load(o.rust_uart)
    print(json.dumps(dict(board_id=o.board_id,workload=o.workload,c=c,rust=r,
        delta_cycles={k:{s:r["cycles"][k][s]-v for s,v in d.items() if s!="n"} for k,d in c["cycles"].items()}),indent=2))
