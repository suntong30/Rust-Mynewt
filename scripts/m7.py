#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build and compare the unchanged upstream BLE peripheral on PCA10056."""
import argparse
import shlex
import subprocess

from bootstrap import prepare
from common import ROOT, LOCK, env, link, repositories

REPORT = ROOT / "artifacts/m7"
WORK = ROOT / ".work/m7"
VARIANTS = ("c", "rust")


def view(variant, parent=WORK):
    work = parent / variant
    for name in (*LOCK["repositories"], *LOCK["m7_repositories"]):
        link(work/"repos"/name, ROOT/"repos"/name)
    link(work/"project.yml", ROOT/"m7/project.yml")
    link(work/"newlib.overlay.yml", ROOT/"m7/newlib.overlay.yml")
    overlay = ROOT/"variants"/variant/("core.overlay.yml" if variant == "rust" else "target.overlay.yml")
    link(work/"integration/marker", ROOT/"variants"/variant/"marker")
    for target in (ROOT/"m7/targets").iterdir():
        for f in target.glob("*.yml"):
            link(work/"targets"/target.name/f.name, f)
        link(work/"targets"/target.name/"local.overlay.yml", overlay)
    # The Cargo hook derives its kernel feature from the project's selection.
    for f in (ROOT/"targets/unittest").glob("*.yml"):
        link(work/"targets/unittest"/f.name, f)
    link(work/"targets/unittest/local.overlay.yml", overlay)
    return work


def newt(work, args, label, overlays=()):
    options = ["newt", "-j", "6", "--overlay", "newlib.overlay.yml"]
    for overlay in overlays:
        options += ["--overlay", overlay]
    command(work, options + args, label)


def command(work, args, label):
    log = REPORT/"logs"/(label+".log")
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("w") as f:
        print("$ cd "+shlex.quote(str(work))+" && "+shlex.join(args), file=f, flush=True)
        run = subprocess.run(args, cwd=work, env=env(), stdout=f, stderr=subprocess.STDOUT)
        print(f"\nexit={run.returncode}", file=f)
    if run.returncode:
        raise RuntimeError(log.read_text(errors="replace")[-2200:])
    print(label, log.relative_to(ROOT), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("variants", choices=VARIANTS, nargs="+")
    args = parser.parse_args()
    for repo in repositories():
        prepare(*repo)
    for name, (url, sha) in LOCK["m7_repositories"].items():
        prepare(name, ROOT/"repos"/name, url, sha)
    for variant in args.variants:
        work = view(variant)
        newt(work, ["build", "bleprph"], variant+"-build")
        newt(work, ["create-image", "bleprph", "1.0.0"], variant+"-image")


if __name__ == "__main__":
    main()
