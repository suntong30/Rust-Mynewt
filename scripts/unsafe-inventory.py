#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Index the locations and inputs accompanying the manual unsafe review."""
import hashlib
import json
import re
from common import REPORTS, ROOT

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

sources = {}
for path in sorted((ROOT/"rust/src").glob("*.rs")):
    blocks, declarations, attributes = [], [], []
    for line_no, line in enumerate(path.read_text().splitlines(), 1):
        code = line.partition("//")[0]
        if re.search(r"\bunsafe\s*\{", code):
            blocks.append(line_no)
        if re.search(r'\bunsafe (?:extern "C" )?fn\b', code):
            declarations.append(line_no)
        if "#[unsafe(no_mangle)]" in code:
            attributes.append(line_no)
    sources[str(path.relative_to(ROOT))] = dict(sha256=sha(path), explicit_blocks=blocks,
        assembly=[i for i,line in enumerate(path.read_text().splitlines(),1) if re.search(r"\b(?:global_asm|asm)!\(",line)], unsafe_fn_declarations=declarations, no_mangle_attributes=attributes)
generated = {}
layouts = REPORTS/"abi.json"
if not layouts.is_file():
    raise SystemExit("Run the target ABI and symbol audit before indexing generated bindings")
for target in json.loads(layouts.read_text()):
    path = REPORTS/"builds/rust"/target/"bindings.rs"
    if not path.is_file():
        raise SystemExit(f"Missing bindings for {target}; build and audit the target first")
    generated[target] = dict(sha256=sha(path), path=str(path.relative_to(ROOT)),
        helper_bodies={i: line.strip() for i,line in enumerate(path.read_text().splitlines(),1) if re.search(r"\bunsafe\s*\{",line)})
report = dict(review="docs/M6-AUDIT.md", scope="handwritten Rust sources and all audited target-generated bindings",
              sources=sources, generated=generated)
(REPORTS/"unsafe-inventory.json").write_text(json.dumps(report,indent=2)+"\n")
print(f"Indexed {len(sources)} source files, {sum(len(x['explicit_blocks']) for x in sources.values())} explicit unsafe blocks and {len(generated)} generated bindings")
