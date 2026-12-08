#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Regenerate the writable input fixtures from WAT using WABT's wat2wasm."""
from pathlib import Path
import subprocess
import tempfile

here = Path(__file__).resolve().parent
lines = ["/* Generated from the guest WAT sources with wat2wasm. SPDX-License-Identifier: Apache-2.0 */"]
with tempfile.TemporaryDirectory() as tmp:
    for wat in sorted(here.glob("*.wat")):
        wasm = Path(tmp) / wat.with_suffix(".wasm").name
        subprocess.run(["wat2wasm", wat, "-o", wasm], check=True)
        data = wasm.read_bytes()
        lines.append(f"static uint8_t {wat.stem}_wasm[] = {{")
        for i in range(0, len(data), 12):
            lines.append("    " + ", ".join(f"0x{x:02x}" for x in data[i:i+12]) + ",")
        lines.append("};")
(here.parent / "src/guests.h").write_text("\n".join(lines) + "\n")
