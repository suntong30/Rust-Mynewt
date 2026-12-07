# SPDX-License-Identifier: Apache-2.0
"""Run calls into each production ELF, at the addresses resolved by the ARM linker."""
from pathlib import Path
import shlex
import subprocess

from audit import output, require
from common import ROOT, TOOLS, env, renode_words
from m7_compare import elf_for, save
from nrf_model import board_model


def clock_test(works, report):
    edges = [0,1,30,31,511,512,513,15624,15625,32767,32768,999999,1000000,
             140737488,140737489,0x7fffffff,0xfffffffe,0xffffffff]
    state, checksum, mask = 0x52840, 2166136261, 0xffffffff
    for i in range(4096+len(edges)):
        state = (1664525*state+1013904223) & mask
        n = edges[i] if i < len(edges) else state
        for val in (n*((32768 << 32)//1000000) >> 32, (n*1000000//32768) & mask):
            checksum = ((checksum ^ val)*16777619) & mask
    evidence = {}
    for v,work in works.items():
        elf = elf_for(work)
        run = work/"clock-probe"
        run.mkdir(exist_ok=True)
        flags = next(elf.parent.rglob("main.o.cmd")).read_text().splitlines()
        test = run/"clock.elf"
        cmd = flags[:flags.index("-MMD")] + [str(ROOT/"m7/probes/clock.c"), "-nostdlib",
            "-Wl,--gc-sections,-e,m7_clock_probe,-Ttext=0x60000", "-Wl,--just-symbols="+str(elf), "-o", str(test)]
        script = run/"clock.resc"
        board = board_model(run)
        binary = run/"clock.bin"
        script.write_text(f'''mach create
machine LoadPlatformDescription @{board}
sysbus LoadBinary @{elf.with_suffix(".img")} 0xc000
sysbus LoadBinary @{binary} 0x60000
sysbus.cpu SP 0x20040000
sysbus.cpu SetRegisterUlong 0 0x20030000
sysbus.cpu PC 0x60000
emulation RunFor "0.04"
sysbus ReadDoubleWord 0x20030000
sysbus ReadDoubleWord 0x20030004
quit
''')
        renode = [str(TOOLS/"renode/renode"),"--disable-xwt","--console","--plain","--config",str(run/"config"),str(script)]
        with (report/"logs"/(v+"-clock.log")).open("w") as f:
            cmds = [cmd, ["arm-none-eabi-objcopy","-j",".text","-j",".rodata","-O","binary",str(test),str(binary)]]
            for entry in cmds:
                print("$ "+shlex.join(entry), file=f, flush=True)
                subprocess.run(entry,cwd=work,env=env(),check=True,stdout=f,stderr=subprocess.STDOUT)
            dis = output("arm-none-eabi-objdump","-d","--disassemble=m7_clock_probe",test)
            require("00060000 <m7_clock_probe>" in dis and "<os_cputime_usecs_to_ticks>" in dis
                    and "<os_cputime_ticks_to_usecs>" in dis, "Expected production ARM calls")
            print(dis, "$ "+shlex.join(renode), file=f, flush=True)
            run_result = subprocess.run(renode,stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                                        timeout=35,text=True,check=True)
            f.write(run_result.stdout)
        words = renode_words(run_result.stdout)
        require(words==[checksum,4096+len(edges)],v+" RTC conversion mismatch: "+str(words))
        evidence[v] = dict(inputs=words[1], checksum=hex(words[0]), seed="0x52840")
    save(report/"clock.json",evidence)
