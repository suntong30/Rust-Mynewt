#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Capture the compilers actually used and confirm both independent build roots."""
import hashlib
import json
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from common import LOCK, ROOT, REPORTS, TOOLS, env, project, repositories


def read(*args):
    return subprocess.check_output(args, text=True, env=env(), stderr=subprocess.DEVNULL).strip()


def first(*args):
    return read(*args).splitlines()[0].strip()


def linker(cc):
    # GCC may use a different ld than the first ld on PATH.
    return first(cc, "-Wl,--version", "-x", "c", "/dev/null", "-o", "/dev/null")


def main():
    work = {variant: str(project(variant)) for variant in ("c", "rust")}
    versions = {
        "arm_gcc": first("arm-none-eabi-gcc", "--version"),
        "arm_linker": linker("arm-none-eabi-gcc"),
        "native_gcc": first("gcc", "--version"), "native_linker": linker("gcc"),
        "clang": first("clang", "--version"),
        "libclang_package": read("dpkg-query", "-W", "-f=${Version}", "libclang1-10"),
        "rustc": first("rustc", "-V"), "cargo": first("cargo", "-V"),
        "bindgen": first("bindgen", "--version"),
        "go": read(TOOLS/"go-pinned/bin/go", "version"),
    }
    expected = json.loads((ROOT/"toolchain.lock.json").read_text())
    expected_packages = expected.pop("debian_packages")
    packages = read("dpkg-query", "-W", "-f=${Package} ${Version}\\n", *expected_packages).splitlines()
    newt = read("newt", "version")
    go_build = read(TOOLS/"go-pinned/bin/go", "version", "-m", TOOLS/"bin/newt")
    revision = LOCK["tools"]["newt"][1]
    if f"vcs.revision={revision}" not in go_build or revision not in newt:
        raise SystemExit(f"Wrong Newt executable: {newt}")
    mismatches = {k: (v, versions.get(k)) for k, v in expected.items() if v != versions.get(k)}
    installed = dict(line.split(maxsplit=1) for line in packages)
    mismatches.update({k: (v, installed.get(k)) for k, v in expected_packages.items() if v != installed.get(k)})
    build_inputs = {}
    for directory in ("apps", "targets", "variants", "rust", "abi", "scripts"):
        for p in sorted((ROOT/directory).rglob("*")):
            if p.is_file() and "target" not in p.parts and "__pycache__" not in p.parts:
                build_inputs[str(p.relative_to(ROOT))] = hashlib.sha256(p.read_bytes()).hexdigest()
    for f in ("project.yml", "dependencies.json", "rust-toolchain.toml", "toolchain.lock.json"):
        build_inputs[f] = hashlib.sha256((ROOT/f).read_bytes()).hexdigest()
    binutils = {name: [shutil.which(name, path=env()["PATH"]), first(name, "--version")]
                for name in ("git", "gcc", "as", "ld", "ar", "nm", "objdump", "objcopy", "readelf",
                             "arm-none-eabi-gcc", "arm-none-eabi-as", "arm-none-eabi-ld", "arm-none-eabi-ar",
                             "arm-none-eabi-nm", "arm-none-eabi-objdump", "arm-none-eabi-objcopy", "arm-none-eabi-readelf")}
    record = dict(system=platform.platform(), python=sys.version, versions=versions, newt=newt,
                  go_module_build_info=go_build.splitlines()[1:], rust_release=read("rustc", "-vV").splitlines(),
                  rust_targets=read("rustup", "target", "list", "--installed").splitlines(),
                  rust_host=read("rustc", "-vV").split("host: ")[1].splitlines()[0],
                  renode=read(TOOLS/"renode/renode", "--version").splitlines(),
                  libclang=str((Path(env()["LIBCLANG_PATH"])/"libclang.so.1").resolve()),
                  binutils=binutils, worktrees=work, local_input_sha256=build_inputs,
                  debian_packages=packages,
                  repositories={n: dict(url=url, commit=sha, tree=read("git", "-C", p, "rev-parse", "HEAD^{tree}"),
                                        clean=True) for n,p,url,sha in repositories()},
                  usb_products=[p.read_text().strip() for p in sorted(Path("/sys/bus/usb/devices").glob("*/product"))],
                  mismatches=mismatches)
    REPORTS.mkdir(parents=True, exist_ok=True)
    (REPORTS/"toolchain.json").write_text(json.dumps(record, indent=2, ensure_ascii=False)+"\n")
    if mismatches:
        raise SystemExit(f"Toolchain differs from toolchain.lock.json: {mismatches}")
    print(newt)
    print("PASS pinned source trees, tools, and compiler-selected linkers")


if __name__ == "__main__":
    main()
