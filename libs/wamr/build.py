#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Newt hooks. CMake supplies the upstream source selection, Newt the actual C ABI."""
import fcntl
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

PACKAGE = Path(__file__).resolve().parent
ROOT = PACKAGE.parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from common import LOCK, verify
from bootstrap import prepare

source = ROOT / "repos/wasm-micro-runtime"
url, sha = LOCK["wamr"]
if sys.argv[1] == "headers":
    source.parent.mkdir(parents=True, exist_ok=True)
    with (source.parent / ".wamr-fetch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        prepare("WAMR", source, url, sha)
    dest = Path(os.environ["MYNEWT_USER_INCLUDE_DIR"]) / "wamr"
    dest.mkdir()
    for name in ("wasm_export.h", "lib_export.h"):
        shutil.copyfile(source / "core/iwasm/include" / name, dest / name)
elif sys.argv[1] == "archive":
    verify(source, url, sha)
    work = Path(os.environ["MYNEWT_PROJECT_ROOT"])
    target = Path(os.environ["MYNEWT_BIN_DIR"])
    recipe, = (target / "app/libs/wamr").rglob("service.o.cmd")
    argv = recipe.read_text().splitlines()
    flags = []
    for arg in argv[1:argv.index("-MMD")]:
        if arg.startswith("-I"):
            flags.append("-I" + str((work / arg[2:]).resolve()))
        elif not arg.startswith("-std="):
            flags.append(arg)
    flags.append(f"-ffile-prefix-map={ROOT}=.")
    cc = shutil.which(argv[0])
    machine_flags = [arg for arg in flags if arg.startswith("-m")]
    macros = subprocess.check_output([cc, *machine_flags, "-dM", "-E", "-x", "c", "-"], input="", text=True)
    if all(macro in macros.splitlines() for macro in ("#define __ARM_ARCH_7EM__ 1", "#define __thumb2__ 1",
                                                      "#define __SOFTFP__ 1")):
        arch = "THUMBV7"
    elif "-DARCH_sim" in flags and "#define __x86_64__ 1" in macros and "#define __SIZEOF_POINTER__ 8" in macros:
        arch = "X86_64"
    else:
        sys.exit(f"Unsupported Mynewt WAMR ABI in {recipe}")
    build = target / "wamr-build"
    subprocess.run(["cmake", "-S", PACKAGE, "-B", build, "-G", "Ninja",
                    "-DCMAKE_SYSTEM_NAME=Generic", "-DCMAKE_TRY_COMPILE_TARGET_TYPE=STATIC_LIBRARY",
                    f"-DCMAKE_C_COMPILER={cc}", f"-DCMAKE_ASM_COMPILER={cc}",
                    f"-DWAMR_BUILD_TARGET={arch}", f"-DWAMR_ROOT_DIR={source}",
                    "-DMYNEWT_PROFILE=" + os.environ["MYNEWT_BUILD_PROFILE"],
                    "-DCMAKE_C_FLAGS=" + shlex.join(flags), "-DCMAKE_ASM_FLAGS=" + shlex.join(machine_flags)], check=True)
    subprocess.run(["cmake", "--build", build, "--parallel", "4"], check=True)
    shutil.copyfile(build / "libwamr_mynewt.a", Path(os.environ["MYNEWT_USER_SRC_DIR"]) / "libwamr_mynewt.a")
else:
    sys.exit("expected headers or archive")
