#!/usr/bin/env python3
"""Gera HTML2R36S-mobile.html: template.html + runtime quixjs em base64."""
import base64
import os
import pathlib
import re
import sys

here = pathlib.Path(__file__).resolve().parent
template = (here / "template.html").read_text(encoding="utf-8")
tarball = here.parent / "research" / "quixjs-aarch64.tar.gz"
if "__RUNTIME_B64__" not in template:
    sys.exit("template.html sem o placeholder __RUNTIME_B64__")
if not tarball.is_file() or tarball.stat().st_size < 1_000_000:
    sys.exit(f"tarball do runtime ausente ou pequeno demais: {tarball}")
core_version = re.search(r'APP_VERSION = "([^"]+)"',
                         (here.parent / "src" / "html2r36s.py")
                         .read_text(encoding="utf-8")).group(1)
if f'const APP_VERSION = "{core_version}"' not in template:
    sys.exit(f"versão do template != núcleo ({core_version})")
b64 = base64.b64encode(tarball.read_bytes()).decode("ascii")
wrapped = "\n".join(b64[i:i + 100] for i in range(0, len(b64), 100))
out = here / "HTML2R36S-mobile.html"
tmp = out.with_suffix(".html.tmp")
tmp.write_text(template.replace("__RUNTIME_B64__", wrapped),
               encoding="utf-8", newline="\n")
os.replace(tmp, out)  # escrita atômica
print(out, f"{out.stat().st_size / 1e6:.1f} MB")
