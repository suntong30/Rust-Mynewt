#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Prepare exact source trees; never switch an existing checkout."""
import subprocess
import tempfile
from pathlib import Path
from common import repositories, verify

def prepare(name, path, url, sha):
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent, prefix=".fetch-") as temp:
            checkout = Path(temp)/name
            subprocess.run(["git", "init", "-q", checkout], check=True)
            for args in (["remote", "add", "origin", url],
                         ["fetch", "--no-tags", "--depth=1", "origin", sha],
                         ["checkout", "--detach", sha]):
                subprocess.run(["git", "-C", checkout, *args], check=True)
            verify(checkout, url, sha)
            if not path.exists():
                checkout.rename(path)
    verify(path, url, sha)
    print(name, sha)


if __name__ == "__main__":
    for repo in repositories():
        prepare(*repo)
