#!/usr/bin/env python3
"""Gera HTML2R36S-mobile.html: template.html + runtime quixjs em base64."""
import base64
import pathlib

here = pathlib.Path(__file__).resolve().parent
template = (here / "template.html").read_text(encoding="utf-8")
tarball = here.parent / "research" / "quixjs-aarch64.tar.gz"
b64 = base64.b64encode(tarball.read_bytes()).decode("ascii")
wrapped = "\n".join(b64[i:i + 100] for i in range(0, len(b64), 100))
assert "__RUNTIME_B64__" in template
out = here / "HTML2R36S-mobile.html"
out.write_text(template.replace("__RUNTIME_B64__", wrapped), encoding="utf-8")
print(out, f"{out.stat().st_size / 1e6:.1f} MB")
