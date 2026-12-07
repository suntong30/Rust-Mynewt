#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Newt pre-link hook for the separate Cargo static library."""
import os
import json
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / "scripts"))
from abi import generate
from common import env

os.environ.update(env())
target = Path(os.environ["MYNEWT_BIN_DIR"])
work = Path(os.environ["MYNEWT_PROJECT_ROOT"])
abi = target / "rust-abi"
overlay = (work / "targets/unittest/local.overlay.yml").resolve().name
stage = overlay.split(".")[0]
triple = generate(work, target, abi, core=stage == "core")
profile = {"debug": "debug", "optimized": "release"}[os.environ["MYNEWT_BUILD_PROFILE"]]
cargo_dir = target / "cargo"
args = ["cargo", "build", "--locked", "--offline", "--manifest-path", str(root / "rust/Cargo.toml"),
        "--target", triple, "--target-dir", str(cargo_dir)]
# This view fixes both Newt source exclusion and the matching Cargo feature,
# including when Newt is invoked directly inside a partial-stage project.
args.extend(["--no-default-features", "--features", stage])
if profile == "release":
    args.append("--release")
flags = [f"--remap-path-prefix={root}=."]
values = json.loads((abi/"abi.json").read_text())["values"]
for option in ("queue_trace", "callout_trace", "sem_trace", "mutex_trace", "eventq_trace",
               "eventq_debug", "eventq_monitor", "mempool_trace", "mbuf_trace", "test_pool_list",
               "msys_1_enabled", "msys_2_enabled", "msys_sanity", "stacktrace", "cputime_rtc"):
    flags.append(f"--check-cfg=cfg(mynewt_{option})")
    if values.get(option):
        flags.append(f"--cfg=mynewt_{option}")
subprocess.run(args, env=dict(os.environ, CARGO_ENCODED_RUSTFLAGS="\x1f".join(flags),
                              MYNEWT_RUST_BINDINGS=str(abi/"bindings.rs"),
                              MYNEWT_RUST_LAYOUT=str(abi/"layout.rs")), check=True, cwd=root)
archive = cargo_dir / triple / profile / "librust_mynewt_kernel.a"
# Keep the crate object separate from Rust core's panic/bounds checks.
# compiler_builtins stays out of both archives so libgcc retains its ABI.
ar = "arm-none-eabi-ar" if triple.startswith("thumb") else "ar"
members = subprocess.check_output([ar, "t", archive], text=True).splitlines()
member, = (m for m in members if m.startswith("rust_mynewt_kernel-") and m.endswith(".rcgu.o"))
obj = abi / member
obj.write_bytes(subprocess.check_output([ar, "p", archive, member]))
destination = Path(os.environ["MYNEWT_USER_SRC_DIR"]) / archive.name
with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
    new_archive = Path(scratch) / archive.name
    subprocess.run([ar, "rcsD", new_archive, obj], check=True)
    new_archive.replace(destination)
    core_members = [m for m in members if m.startswith("core-") and m.endswith(".rcgu.o")]
    if not core_members:
        raise RuntimeError("Cargo staticlib is missing its Rust core object")
    core_objects = []
    for name in core_members:
        part = Path(scratch) / name
        part.write_bytes(subprocess.check_output([ar, "p", archive, name]))
        core_objects.append(part)
    support = Path(scratch) / "librust_mynewt_core.a"
    subprocess.run([ar, "rcsD", support, *core_objects], check=True)
    support.replace(destination.with_name(support.name))
print(f"Cargo {triple} {profile}, verified GCC layouts in {abi}", flush=True)
