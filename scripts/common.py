# SPDX-License-Identifier: Apache-2.0
import json
import os
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / ".tools"
LOCK = json.loads((ROOT / "dependencies.json").read_text())
STAGE = os.environ.get("MYNEWT_KERNEL_STAGE", os.environ.get("MYNEWT_M3_STAGE", "core"))
STAGES = ("task", "time", "callout", "sem", "mutex", "eventq", "mempool", "mbuf", "msys", "core")
if STAGE not in STAGES:
    raise ValueError(f"Unknown kernel stage: {STAGE}")
M5 = ROOT / "artifacts/m5"
M6 = ROOT / "artifacts/m6"
REPORTS = M6 if STAGE == "core" else (M5 if STAGE == "msys" else M5 / "stages" / STAGE)
LOGS = REPORTS / "logs"

def renode_words(transcript):
    # The asynchronous logger can interrupt even the middle of a monitor
    # hex word. Keep raw evidence on disk, remove only complete logger records.
    monitor = re.sub(r"\d\d:\d\d:\d\d\.\d+ \[(?:INFO|WARNING|ERROR|DEBUG|NOISY)\][^\n]*\n", "", transcript)
    return [int(v, 16) for v in re.findall(r"^0x([0-9a-fA-F]+)\s*$", monitor, re.M)]


def env():
    # Prevent Newt from attributing an uncommitted local project to an
    # unrelated enclosing Git checkout. All pinned external repos have .git.
    return dict(os.environ, LC_ALL="C", GIT_CEILING_DIRECTORIES=os.pathsep.join(map(str, (ROOT, ROOT/".work"))),
                CARGO_HOME=str(TOOLS / "cargo"), LIBCLANG_PATH="/usr/lib/llvm-10/lib",
                RUSTUP_HOME=str(TOOLS / "rustup"),
                PATH=os.pathsep.join(map(str, (TOOLS / "bin", TOOLS / "cargo/bin",
                                               os.environ["PATH"]))))


def repositories():
    for section, directory in (("repositories", ROOT / "repos"), ("tools", TOOLS / "src")):
        for name, (url, sha) in LOCK[section].items():
            yield name, directory / name, url, sha


def verify(path, url, sha):
    def git(*args):
        return subprocess.check_output(["git", "-C", path, *args], text=True).strip()
    if (git("rev-parse", "--show-toplevel") != str(path.resolve())
            or git("rev-parse", "HEAD") != sha or git("remote", "get-url", "origin") != url
            or git("status", "--porcelain", "--untracked-files=all")):
        raise SystemExit(f"Expected a clean checkout of {url} at {sha}: {path}")


def link(path, source):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.symlink_to(os.path.relpath(source, path.parent))
    except FileExistsError:
        if not path.is_symlink() or path.resolve() != source.resolve():
            raise


def project(variant):
    if variant not in ("c", "rust"):
        raise ValueError(variant)
    base = ROOT / (".work/m6" if STAGE == "core" else ".work/m5")
    partial = variant == "rust" and STAGE not in ("core", "msys")
    work = (base / "stages" / STAGE if partial else base) / variant
    for name, path, url, sha in repositories():
        verify(path, url, sha)
        if name in LOCK["repositories"]:
            link(work / "repos" / name, path)
    link(work / "apps/blinky", TOOLS / "src/blinky/apps/blinky")
    link(work / "apps/kernel_smoke", ROOT / "apps/kernel_smoke")
    link(work / "apps/scheduler_test", ROOT / "apps/scheduler_test")
    link(work / "apps/lifecycle", ROOT / "apps/lifecycle")
    link(work / "apps/ipc", ROOT / "apps/ipc")
    link(work / "apps/core_test", ROOT / "apps/core_test")
    link(work / "apps/memory", ROOT / "apps/memory")
    link(work / "apps/wamr_test", ROOT / "apps/wamr_test")
    link(work / "libs/wamr", ROOT / "libs/wamr")
    overlay = STAGE+".overlay.yml" if variant == "rust" else "target.overlay.yml"
    for target in sorted((ROOT / "targets").iterdir()):
        for config in target.glob("*.yml"):
            link(work / "targets" / target.name / config.name, config)
        link(work / "targets" / target.name / "local.overlay.yml", ROOT / "variants" / variant / overlay)
    link(work / "integration/marker", ROOT / "variants" / variant / "marker")
    link(work / "project.yml", ROOT / "project.yml")
    return work

def built_objects(target):
    """Follow the current ELF link, including Newt whole-package response files."""
    link_command, = target.glob("app/**/*.elf.cmd")
    objects = set()
    for arg in link_command.read_text().splitlines():
        if arg.startswith("@") and arg.endswith(".list"):
            objects.update(Path(s) for s in Path(arg[1:]).read_text().splitlines())
        elif arg.endswith(".a"):
            archive_argv = Path(arg+".cmd")
            if archive_argv.is_file():
                objects.update(Path(s) for s in archive_argv.read_text().splitlines() if s.endswith(".o"))
        elif arg.endswith(".o"):
            objects.add(Path(arg))
    if not objects:
        raise ValueError(f"No Newt object recipe for {target}")
    return sorted(objects)
