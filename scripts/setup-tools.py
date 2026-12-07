#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Install the locked Linux x86-64 tools under .tools; no system package writes."""
import hashlib
import platform
import subprocess
from common import LOCK, ROOT, TOOLS, env


def fetch(name, url, digest):
    dest = TOOLS/"cache"/name
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists() or hashlib.sha256(dest.read_bytes()).hexdigest() != digest:
        temp = dest.with_suffix(dest.suffix+".part")
        subprocess.run(["curl", "-fLsS", "--retry", "3", "-o", temp, url], check=True)
        if hashlib.sha256(temp.read_bytes()).hexdigest() != digest:
            raise SystemExit(f"Checksum mismatch: {name}")
        temp.replace(dest)
    print("SHA256", digest, name, flush=True)
    return dest


def unpack(archive, dest):
    dest.mkdir(parents=True, exist_ok=True)
    subprocess.run(["tar", "-xzf", archive, "-C", dest, "--strip-components=1"], check=True)


def run(*args, **kwargs):
    subprocess.run(args, check=True, env=dict(env(), **kwargs.pop("extra", {})), **kwargs)


def main():
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        raise SystemExit("The locked binary distributions are for x86_64 Linux")
    subprocess.run([ROOT/"scripts/bootstrap.py"], check=True)
    (TOOLS/"bin").mkdir(exist_ok=True)
    go = LOCK["go"]["version"]
    archive = fetch(f"go{go}.tar.gz", f"https://dl.google.com/go/go{go}.linux-amd64.tar.gz",
                    LOCK["go"]["linux_amd64_sha256"])
    go_dir = TOOLS/"go-pinned"
    unpack(archive, go_dir)
    revision = LOCK["tools"]["newt"][1]
    run(go_dir/"bin/go", "build", "-mod=readonly", "-trimpath",
        "-ldflags", f"-X mynewt.apache.org/newt/newt/newtutil.NewtGitHash={revision}",
        "-o", TOOLS/"bin/newt", "./newt", cwd=TOOLS/"src/newt",
        extra={"GOTOOLCHAIN": "local", "GOCACHE": str(TOOLS/"gocache"), "GOMODCACHE": str(TOOLS/"gomod")})
    installer = fetch("rustup-init", f'https://static.rust-lang.org/rustup/archive/{LOCK["rustup"]["version"]}/x86_64-unknown-linux-gnu/rustup-init',
                      LOCK["rustup"]["linux_amd64_sha256"])
    installer.chmod(0o755)
    channel = next(line.split('"')[1] for line in (ROOT/"rust-toolchain.toml").read_text().splitlines()
                   if line.startswith("channel ="))
    if not (TOOLS/"cargo/bin/rustup").is_file():
        run(installer, "-y", "--no-modify-path", "--profile", "minimal", "--default-toolchain", channel)
    run("rustup", "toolchain", "install", channel, "--profile", "minimal", "--no-self-update")
    run("rustup", "target", "add", "--toolchain", channel, "thumbv7em-none-eabi")
    run("cargo", "+"+channel, "install", "--locked", "--version", LOCK["bindgen_cli"], "bindgen-cli")
    for name, meta in LOCK["inventory_packages"].items():
        package = fetch(name+".deb", "https://archive.ubuntu.com/ubuntu/"+meta["path"], meta["sha256"])
        run("dpkg-deb", "-x", package, TOOLS/"ctags")
    renode = LOCK["renode"]
    package = fetch("renode.tar.gz", renode["url"], renode["sha256"])
    unpack(package, TOOLS/"renode")
    fetch("NRF52840.svd.gz", renode["svd_url"], renode["svd_sha256"])


if __name__ == "__main__":
    main()
