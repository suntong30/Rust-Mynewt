# SPDX-License-Identifier: Apache-2.0
"""Measure linked application images, verify inputs and attribute live symbols."""
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile

from audit import audit, output, require, sha, shared_arguments
from common import LOCK, ROOT


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False)+"\n")


def elf_for(work, target="bleprph"):
    elf, = (work/"bin/targets"/target).glob("app/**/*.elf")
    return elf


def measure(elf, dest):
    raw = Path(str(elf)+".bin").read_bytes()
    image = elf.with_suffix(".img").read_bytes()
    sections = {}
    table = output("arm-none-eabi-objdump", "-h", elf)
    for name, size, vma, lma, flags in re.findall(
            r"^\s*\d+\s+(\S+)\s+(\w+)\s+(\w+)\s+(\w+)\s+\w+\s+2\*\*\d+\n +([^\n]+)", table, re.M):
        if "ALLOC" in flags:
            sections[name] = dict(bytes=int(size,16), vma=int(vma,16), lma=int(lma,16), flags=flags)
    flash = [s for s in sections.values() if "LOAD" in s["flags"] and s["bytes"]]
    low = min(s["lma"] for s in flash)
    high = max(s["lma"]+s["bytes"] for s in flash)
    # The first ELF segment also contains ELF file metadata before the image slot.
    magic, _, header, _, payload = struct.unpack_from("<IIHHI", image)
    require(low == 0xc000 and high-low == header+len(raw), "Flash span differs from Newt binary")
    require(magic == 0x96f3b83d and header == sections[".image_header"]["bytes"] and
            payload == len(raw) and image[header:header+payload] == raw, "MCUboot payload mismatch")
    require(low+len(image) <= 0x82000, "Packaged image exceeds slot 0")
    size_data = sections[".data"]["bytes"]
    size_bss = sections[".bss"]["bytes"]
    ram = [s for s in sections.values() if 0x20000000 <= s["vma"] < 0x20040000]
    symbols = {}
    for line in output("arm-none-eabi-nm", "-P", "-S", "-C", elf).splitlines():
        words = line.split()
        if len(words) in (3,4) and words[1] in ("B","b","D","d"):
            symbols[words[0]] = [int(x,16) for x in words[2:]]
    static_pools = ["ble_att_svr_prep_entry_mem", "ble_gap_update_entry_mem", "ble_gattc_proc_mem",
                    "ble_hs_conn_elem_mem", "ble_hs_hci_frag_data", "ble_hs_hci_os_event_buf",
                    "ble_l2cap_chan_mem", "ble_l2cap_sig_proc_mem", "ble_sm_proc_mem",
                    "pool_cmd_buf", "pool_evt_buf", "pool_evt_lo_buf", "modlog_mapping_buf"]
    (dest/"sections.txt").write_text(table+"\n"+output("arm-none-eabi-readelf", "-lW", elf))
    shutil.copyfile(elf.with_suffix(".img"), dest/"bleprph.img")
    return dict(sections=sections, raw_flash_bytes=len(raw), slot_before_tlv=high-low, flash_section_bytes=sum(s["bytes"] for s in flash),
                packaged_flash_bytes=len(image), data_bytes=size_data, bss_bytes=size_bss,
                static_data_bss_bytes=size_data+size_bss,
                low_sram_span=max(s["vma"]+s["bytes"] for s in ram)-min(s["vma"] for s in ram),
                interrupt_stack_bytes=symbols["__StackTop"][0]-symbols["__StackLimit"][0],
                ll_stack_bytes=symbols["g_ble_ll_stack"][1],
                other_static_pool_backing={n:symbols[n][1] for n in static_pools},
                raw_sha256=sha(raw), img_sha256=sha(image))


def compare(works, dest):
    results, common, objects, resources, packages = {}, {}, {}, {}, {}
    nimble = ROOT/"repos/apache-mynewt-nimble"
    app_tree = output("git", "-C", nimble, "rev-parse", "HEAD:apps/bleprph").strip()
    for variant, work in works.items():
        out = dest/"builds"/variant/"bleprph"
        result, units, args, abi = audit(variant, "bleprph", work, dest/"builds")
        elf = elf_for(work)
        base = work/"bin/targets/bleprph"
        common[variant] = shared_arguments(variant, units, args, work)
        results[variant] = result
        cfg = (out/"syscfg.h").read_text()
        require(f'#define MYNEWT_VAL_REPO_HASH_APACHE_MYNEWT_NIMBLE "{LOCK["m7_repositories"]["apache-mynewt-nimble"][1]}"' in cfg, "Wrong NimBLE checkout")
        for key, value in {"BSP_NRF52840":1,"BLE_CONTROLLER":1,"BLE_TRANSPORT_LL__native":1,
                           "BLE_TRANSPORT_HS__native":1,"OS_CPUTIME_FREQ":32768, "OS_CPUTIME_TIMER_NUM":5}.items():
            require(f"#define MYNEWT_VAL_{key} {value}\n" in cfg, "Unexpected configuration "+key)
        packages[variant] = sorted(p["name"] for p in json.loads((out/"manifest.json").read_text())["pkgs"])
        nimble_units = {}
        with tempfile.TemporaryDirectory() as scratch:
            stripped = Path(scratch)/"unit.o"
            for path, entry in units.items():
                src = entry["source"]
                if src.startswith("repos/apache-mynewt-nimble/"):
                    require((work/src).resolve() == (ROOT/src).resolve(), "NimBLE source mismatch")
                    subprocess.run(["arm-none-eabi-objcopy","--strip-debug",base/path,stripped],check=True)
                    nimble_units[src] = sha(stripped.read_bytes())
        expected = {str(p.relative_to(ROOT)) for p in (nimble/"apps/bleprph/src").glob("*.c")}
        require(expected and expected <= nimble_units.keys(), "Missing upstream bleprph objects")
        objects[variant] = nimble_units
        resources[variant] = measure(elf, out)
        if variant == "rust":
            values = abi["values"]
            require(values["cputime_rtc"] == 1 and values["cputime_hz"] == 32768, "Wrong Rust clock")
            save(dest/"abi.json", abi)
    require(common["c"] == common["rust"], "Shared C build arguments or linker inputs differ")
    require(objects["c"] == objects["rust"] and packages["c"] == packages["rust"], "BLE objects or packages differ")
    for key in ("syscfg_sha256","archive_data","global_bytes"):
        require(results["c"][key] == results["rust"][key], key+" differs")
    for name in ("os_cputime_usecs_to_ticks","os_cputime_ticks_to_usecs"):
        require(all(name in r["migrated"] for r in results.values()), "Missing RTC export "+name)
    for v, r in resources.items():
        r["task_stacks"] = {k:s["bytes"] for k,s in results[v]["fixed_stacks"].items()}
        r["task_stacks"]["ble_ll"] = r["ll_stack_bytes"]
        r["msys_1_backing_bytes"] = values["msys_1_words"]*values["os_membuf_t.size"]
    require(resources["c"]["task_stacks"] == resources["rust"]["task_stacks"] and
            resources["c"]["other_static_pool_backing"] == resources["rust"]["other_static_pool_backing"],
            "Fixed stacks or buffer sizes differ")
    save(dest/"ownership.json", results)
    save(dest/"inputs.json", dict(app_tree=app_tree, app_sources=sorted(expected),
         nimble_stripped_objects=objects["c"], shared_compile_units=len(common["c"][0]),
         packages=packages["c"], syscfg_sha256=results["c"]["syscfg_sha256"],
         repositories=dict(LOCK["repositories"], **LOCK["m7_repositories"]), tools=LOCK["tools"]))
    save(dest/"footprint.json", resources)
    return resources
