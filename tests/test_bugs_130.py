"""Regressões da 1.3.0 (primeira varredura): zip-bomb, backslash, saída ==
entrada, vazamento de extração, cache de runtime parcial, método de
compressão desconhecido. Cada teste falha no código da 1.2.2."""
import io
import os
import struct
import sys
import tarfile
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
os.environ.setdefault(
    "XDG_CACHE_HOME",
    str(Path(__file__).resolve().parent.parent / "build" / "test-cache"))
import html2r36s as h  # noqa: E402


def raw_zip(path, entries, method=0):
    out = b""
    central = []
    for name, data in entries:
        crc = zlib.crc32(data)
        off = len(out)
        out += struct.pack("<IHHHHHIIIHH", 0x04034b50, 20, 0, method, 0, 0,
                           crc, len(data), len(data), len(name), 0)
        out += name + data
        central.append(struct.pack(
            "<IHHHHHHIIIHHHHHII", 0x02014b50, 20, 20, 0, method, 0, 0, crc,
            len(data), len(data), len(name), 0, 0, 0, 0, 0, off) + name)
    cd = b"".join(central)
    out += cd + struct.pack("<IHHHHIIH", 0x06054b50, 0, 0, len(entries),
                            len(entries), len(cd), len(out), 0)
    Path(path).write_bytes(out)


class Bugs130(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(
            dir=Path(__file__).resolve().parent.parent / "build"))
        h.set_lang("en")

    def game_zip(self, name="game.zip", extra=None):
        z = self.tmp / name
        with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zz:
            zz.writestr("index.html",
                        "<title>G</title><script>1</script>")
            for k, v in (extra or {}).items():
                zz.writestr(k, v)
        return z

    # --- zip-bomb -------------------------------------------------------
    def test_zip_bomb_total_limit(self):
        z = self.game_zip(extra={"big.bin": b"\0" * 200_000})
        cache = self.tmp / "bomb-cache"
        with mock.patch.object(h, "MAX_EXTRACT_BYTES", 100_000), \
                mock.patch.dict(os.environ,
                                {"XDG_CACHE_HOME": str(cache)}):
            with self.assertRaises(ValueError) as ctx:
                h.analyze_game(z)
        self.assertIn("zip-bomb", str(ctx.exception))
        # nada ficou extraído no cache
        extract = cache / "html2r36s" / "extract"
        leftovers = list(extract.glob("html2r36s-*")) if extract.exists() \
            else []
        self.assertEqual(leftovers, [])

    def test_zip_bomb_entries_limit_pt(self):
        h.set_lang("pt")
        z = self.game_zip(extra={f"f{i}.txt": "x" for i in range(20)})
        with mock.patch.object(h, "MAX_EXTRACT_ENTRIES", 5):
            with self.assertRaises(ValueError) as ctx:
                h.analyze_game(z)
        self.assertIn("zip-bomb", str(ctx.exception))

    def test_tar_bomb_limit_and_no_partial(self):
        tar_path = self.tmp / "runtime.tar.gz"
        with tarfile.open(tar_path, "w:gz") as tar:
            data = b"\0" * 200_000
            info = tarfile.TarInfo("quixjs-x/quixjs")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        dest = self.tmp / "runtime-out"
        with mock.patch.object(h, "MAX_EXTRACT_BYTES", 100_000):
            with self.assertRaises(ValueError):
                h._runtime_from_tarball(tar_path, dest)
        self.assertFalse(dest.exists())  # sem runtime parcial

    def test_convert_copy_limit(self):
        g = self.tmp / "folder-game"
        g.mkdir()
        (g / "index.html").write_text("<title>G</title><script>1</script>")
        (g / "big.bin").write_bytes(b"\0" * 200_000)
        info = h.analyze_game(g)
        with mock.patch.object(h, "MAX_EXTRACT_BYTES", 100_000):
            with self.assertRaises(ValueError):
                h.convert(info, h.ConvertOptions(include_runtime=False),
                          self.tmp / "out.zip")

    # --- nomes / métodos -------------------------------------------------
    def test_backslash_zip_entries(self):
        z = self.tmp / "bs.zip"
        with zipfile.ZipFile(z, "w") as zz:
            zz.writestr("index.html",
                        '<title>B</title><script src="js/main.js"></script>')
            zz.writestr("js\\main.js", "x")
        info = h.analyze_game(z)
        try:
            self.assertEqual(info.scripts, ["js/main.js"])
        finally:
            info.cleanup()

    def test_unknown_compression_friendly(self):
        z = self.tmp / "weird.zip"
        raw_zip(z, [(b"index.html", b"<title>W</title>")], method=99)
        with self.assertRaises(ValueError):  # não NotImplementedError
            h.analyze_game(z)

    # --- saída não destrói a entrada -------------------------------------
    def test_output_same_as_source_zip_refused(self):
        z = self.game_zip()
        before = z.read_bytes()
        info = h.analyze_game(z)
        try:
            with self.assertRaises(ValueError):
                h.convert(info, h.ConvertOptions(include_runtime=False), z)
            self.assertEqual(z.read_bytes(), before)
        finally:
            info.cleanup()

    def test_output_same_as_cover_refused(self):
        g = self.tmp / "g"
        g.mkdir()
        (g / "index.html").write_text("<title>G</title><script>1</script>")
        cover = self.tmp / "cover.zip"  # capa com nome .zip de propósito
        cover.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\0" * 32)
        info = h.analyze_game(g)
        with self.assertRaises(ValueError):
            h.convert(info, h.ConvertOptions(include_runtime=False,
                                             cover_image=str(cover)),
                      cover)
        self.assertTrue(cover.read_bytes().startswith(b"\x89PNG"))

    # --- extração: cache + limpeza ---------------------------------------
    def test_extraction_in_cache_and_cleanup(self):
        cache = self.tmp / "cache"
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": str(cache)}):
            info = h.analyze_game(self.game_zip())
            tmpdir = Path(info._tmpdir)
            self.assertTrue(str(tmpdir).startswith(str(cache)))
            self.assertTrue(tmpdir.exists())
            info.cleanup()
            self.assertFalse(tmpdir.exists())
            info.cleanup()  # idempotente

    def test_no_index_zip_does_not_leak_extraction(self):
        cache = self.tmp / "cache2"
        z = self.tmp / "noindex.zip"
        with zipfile.ZipFile(z, "w") as zz:
            zz.writestr("readme.txt", "x")
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": str(cache)}):
            with self.assertRaises(ValueError):
                h.analyze_game(z)
        extract = cache / "html2r36s" / "extract"
        self.assertEqual(list(extract.glob("*")) if extract.exists()
                         else [], [])

    # --- runtime parcial no cache é refeito -------------------------------
    def test_partial_runtime_cache_refilled(self):
        assets = self.tmp / "assets"
        runtime_src = assets / "runtime-aarch64"
        for sub in ("libs.aarch64", "fonts", "licenses"):
            (runtime_src / sub).mkdir(parents=True)
        (runtime_src / "quixjs.aarch64").write_bytes(b"bin")
        (runtime_src / "VERSION").write_text(h.QUIXJS_VERSION + "\n")
        cache = self.tmp / "cache3"
        partial = (cache / "html2r36s"
                   / f"runtime-aarch64-{h.QUIXJS_VERSION}")
        (partial / "libs.aarch64").mkdir(parents=True)
        (partial / "quixjs.aarch64").write_bytes(b"partial")
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": str(cache)}), \
                mock.patch.object(h, "assets_dir", return_value=assets):
            runtime = h.ensure_runtime()
        self.assertTrue((runtime / "fonts").is_dir())
        self.assertTrue((runtime / "licenses").is_dir())
        self.assertEqual((runtime / "quixjs.aarch64").read_bytes(), b"bin")

    # --- staging ao lado da saída, sem recursão ---------------------------
    def test_output_inside_game_folder_no_staging_recursion(self):
        g = self.tmp / "inside"
        g.mkdir()
        (g / "index.html").write_text("<title>I</title><script>1</script>")
        info = h.analyze_game(g)
        out = h.convert(info, h.ConvertOptions(include_runtime=False),
                        g / "port.zip")
        with zipfile.ZipFile(out) as zz:
            names = zz.namelist()
        self.assertFalse(any(".html2r36s-port-" in n for n in names), names)
        self.assertFalse(any(n.endswith("port.zip") for n in names), names)
        # staging não sobra na pasta do jogo
        self.assertEqual(list(g.glob(".html2r36s-port-*")), [])


if __name__ == "__main__":
    unittest.main()
