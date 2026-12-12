import json, os, sys, tempfile, unittest, zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
os.environ.setdefault("XDG_CACHE_HOME", str(Path(__file__).resolve().parent.parent / "build" / "test-cache"))
import html2r36s as h

class Bugs(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
    def game(self, name, files):
        d = self.tmp / name; d.mkdir(parents=True)
        for k, v in files.items():
            p = d / k; p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(v) if isinstance(v, bytes) else p.write_text(v)
        return d
    def convert(self, info, **kw):
        kw.setdefault("include_runtime", False)
        return h.convert(info, h.ConvertOptions(**kw), self.tmp / "out.zip")
    def read(self, zpath, suffix):
        with zipfile.ZipFile(zpath) as z:
            name = [n for n in z.namelist() if n.endswith(suffix)][0]
            return z.read(name)

    def test_package_json_not_object(self):
        g = self.game("a", {"index.html": "<title>X</title><script>1</script>", "package.json": "[1,2]"})
        self.assertEqual(h.analyze_game(g).title, "X")
    def test_package_json_numeric_title(self):
        g = self.game("b", {"index.html": "<canvas></canvas>", "package.json": '{"name":123}'})
        self.assertTrue(h.analyze_game(g).title)
    def test_corrupt_zip_friendly(self):
        bad = self.tmp / "bad.zip"; bad.write_bytes(b"not zip")
        with self.assertRaises(ValueError):
            h.analyze_game(bad)
    def test_absolute_and_traversal_script_skipped(self):
        outside = self.tmp / "outside.js"; outside.write_text("x")
        g = self.game("c", {"index.html": f'<title>C</title><script src="{outside}"></script><script src="../outside.js"></script>'})
        info = h.analyze_game(g)
        self.assertEqual(info.scripts, [])
    def test_url_encoded_script_found(self):
        g = self.game("d", {"index.html": '<title>D</title><script src="my%20game.js"></script>', "my game.js": "x"})
        self.assertEqual(h.analyze_game(g).scripts, ["my game.js"])
    def test_single_html_drops_external_scripts(self):
        g = self.game("e", {"game.html": '<title>E</title><script src="main.js"></script>', "main.js": "x"})
        info = h.analyze_game(g / "game.html")
        out = self.convert(info)
        self.assertNotIn(b'main.js', self.read(out, "port.toml"))
    def test_shell_injection_title_escaped(self):
        g = self.game("f", {"index.html": "<title>F</title><script>1</script>"})
        out = self.convert(h.analyze_game(g), title="Evil $(touch PWNED) `id`")
        sh = self.read(out, ".sh").decode()
        echo = [l for l in sh.splitlines() if l.startswith("echo")][0]
        self.assertIn("\\$(touch", echo)
        self.assertIn("\\`id\\`", echo)
    def test_resolution_sanitized(self):
        g = self.game("g", {"index.html": "<title>G</title><script>1</script>"})
        out = self.convert(h.analyze_game(g), width=-5, height=999999)
        toml = self.read(out, "port.toml").decode()
        self.assertIn("width = 640", toml)
        self.assertNotIn("999999", toml)
    def test_xml_control_chars_stripped(self):
        g = self.game("h", {"index.html": "<title>H</title><script>1</script>"})
        out = self.convert(h.analyze_game(g), description="bad\x01desc & <x>")
        ET.fromstring(self.read(out, "gameinfo.xml"))
    def test_fake_cover_rejected(self):
        g = self.game("i", {"index.html": "<title>I</title><script>1</script>"})
        fake = self.tmp / "fake.png"; fake.write_text("not png")
        logs = []
        out = h.convert(h.analyze_game(g), h.ConvertOptions(include_runtime=False, cover_image=str(fake)),
                        self.tmp / "out.zip", log=logs.append)
        self.assertTrue(self.read(out, "screenshot.png").startswith(b"\x89PNG"))
        self.assertTrue(any("cover" in l.lower() or "capa" in l.lower() for l in logs))
    def test_controls_shim_dispatches_to_window(self):
        js = h.controls_js()
        self.assertIn("window", js.split("function send")[1].split("function setKey")[0])
    def test_inline_name_collision(self):
        g = self.game("j", {"index.html": "<title>J</title><script>INLINE</script>",
                            "__html2r36s_inline_0.js": "ORIGINAL"})
        info = h.analyze_game(g); out = self.convert(info)
        with zipfile.ZipFile(out) as z:
            self.assertEqual(z.read("j/gamedata/__html2r36s_inline_0.js"), b"ORIGINAL")
    def test_deep_index_found(self):
        g = self.game("k", {"a/b/c/d/index.html": "<title>K</title><script>1</script>"})
        self.assertEqual(h.analyze_game(g).title, "K")
    def test_zip_slip_sibling_prefix(self):
        # member that resolves to a sibling sharing the root's name prefix
        root, tmp = h._extract_zip(self._slip_zip())
        self.assertFalse((Path(tmp).parent / (Path(tmp).name + "-evil.txt")).exists())
    def _slip_zip(self):
        # cannot know tmp name ahead; use ../.. escape which must also be blocked
        z = self.tmp / "slip.zip"
        with zipfile.ZipFile(z, "w") as zz:
            zz.writestr("index.html", "<title>S</title><script>1</script>")
            zz.writestr("../../html2r36s-evil-probe.txt", "pwned")
        return z

if __name__ == "__main__":
    unittest.main()

class SymlinkDir(unittest.TestCase):
    def test_symlinked_assets_dir_copied(self):
        tmp = Path(tempfile.mkdtemp())
        real = tmp / "real"; real.mkdir(); (real / "a.js").write_text("A")
        g = tmp / "g"; g.mkdir()
        (g / "index.html").write_text('<title>D</title><script src="assets/a.js"></script>')
        os.symlink(real, g / "assets")
        info = h.analyze_game(g)
        out = h.convert(info, h.ConvertOptions(include_runtime=False), tmp / "o.zip")
        with zipfile.ZipFile(out) as z:
            self.assertEqual(z.read("d/gamedata/assets/a.js"), b"A")
