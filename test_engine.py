#!/usr/bin/python3
"""Tests of engine.py and the templates. Some of them run LaTeX in a temporary folder."""
import hashlib
import io
import os
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import engine
import runner
import templates
import update

NOT_WINDOWS = unittest.skipIf(runner.WINDOWS, "not on Windows")

PAPER = r"""\documentclass{article}
\begin{document}
\section{One}\label{one}
It costs \$5, and $E=mc^2$; see section \ref{one} and \cite{key}.
\bibliographystyle{plain}
\bibliography{refs}
\end{document}
"""


class Engine(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def put(self, name, text):
        (self.dir / name).write_bytes(text.encode())
        return str(self.dir / name)

    def test_text_is_never_changed(self):
        text = "price $5 and \\$5, $$x$$\r\nЎзбек o‘zbek\n\n"
        path = self.put("a.tex", "old")
        os.chmod(path, 0o600)
        engine.write_text(path, text)
        self.assertEqual(engine.read_text(path), text)
        if not runner.WINDOWS:
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertEqual(os.listdir(self.dir), ["a.tex"])

    def test_text_of_another_program_is_not_overwritten(self):
        path = self.put("a.tex", "one")
        text, stamp = engine.load(path)
        self.put("new", "two, by another program")
        os.replace(self.dir / "new", path)
        with self.assertRaises(engine.Changed):
            engine.write_text(path, text + "!", stamp)
        self.assertEqual(engine.read_text(path), "two, by another program")
        stamp = engine.write_text(path, "three", engine.signature(path))
        self.assertEqual(stamp, engine.signature(path))
        self.assertEqual(os.listdir(self.dir), ["a.tex"])

    def test_link_to_another_file_is_noticed(self):
        os.symlink(self.put("a.tex", "same"), self.dir / "link.tex")
        stamp = engine.signature(self.dir / "link.tex")
        (self.dir / "link.tex").unlink()
        os.symlink(self.put("b.tex", "same"), self.dir / "link.tex")
        with self.assertRaises(engine.Changed):
            engine.write_text(self.dir / "link.tex", "x", stamp)

    @NOT_WINDOWS
    def test_pipes_and_linked_results(self):
        os.mkfifo(self.dir / "main.aux")
        self.assertEqual(engine.slurp(self.dir / "main.aux"), "")
        with self.assertRaises((ValueError, OSError)):
            engine.load(self.dir / "main.aux")
        self.assertTrue(engine.bad_output(str(self.dir / "main")))

    def test_link_stays_a_link(self):
        path = self.put("a.tex", "old")
        os.symlink(path, self.dir / "b.tex")
        engine.write_text(self.dir / "b.tex", "new")
        self.assertTrue((self.dir / "b.tex").is_symlink())
        self.assertEqual(engine.read_text(path), "new")

    def test_other_encodings_are_refused(self):
        (self.dir / "a.tex").write_bytes(b"caf\xe9")
        with self.assertRaises(ValueError):
            engine.read_text(self.dir / "a.tex")

    def test_backup(self):
        copy = engine.back_up(self.put("a.tex", "old"), self.dir / "backups")
        self.assertEqual(Path(copy).read_text(), "old")

    def test_stop(self):
        self.put("main.tex", "\\documentclass{article}\\begin{document}\\def\\x{\\x}\\x\\end{document}")
        compiler = engine.Compiler()
        timer = threading.Timer(2, compiler.stop)
        timer.start()
        begin = time.time()
        self.assertTrue(compiler.compile(str(self.dir / "main.tex")).stopped)
        self.assertLess(time.time() - begin, 10)

    def test_main_file(self):
        main = self.put("thesis.tex", "% \\documentclass{x}\n\\documentclass{book}")
        part = self.put("part.tex", "text")
        named = self.put("named.tex", "% !TEX root = thesis\n")
        self.assertEqual(engine.find_root(part, str(self.dir)), main)
        self.assertEqual(engine.find_root(named, str(self.dir)), main)
        other = self.put("other.tex", "\\documentclass{book}")
        self.assertIsNone(engine.find_root(part, str(self.dir)))
        self.assertEqual(engine.find_root(part, str(self.dir), other), other)

    def test_lost_main_file(self):
        self.put("thesis.tex", "\\documentclass{book}")
        self.assertEqual(engine.lost_root(self.put("a.tex", "% !TEX root = tesis.tex\n")), "tesis.tex")
        self.assertIsNone(engine.lost_root(self.put("b.tex", "% !TEX root = thesis\n")))
        self.assertIsNone(engine.lost_root(self.put("c.tex", "text")))

    def test_style_folders(self):
        for name in ("old/texlib", "texlib", "a{b", "figures", ".git", "x/y/z"):
            (self.dir / name).mkdir(parents=True)
            self.put(name + "/s.sty" if name != "figures" else "figures/f.pdf", "")
        self.assertEqual(engine.style_folders(str(self.dir)), ["./texlib", "./old/texlib"])

    def test_hard_linked_result_is_refused(self):
        os.link(self.put("other.txt", "keep"), self.dir / "main.log")
        self.assertTrue(engine.bad_output(str(self.dir / "main")))

    def test_styles_in_a_subfolder(self):
        (self.dir / "texlib").mkdir()
        self.put("texlib/own.sty", "\\newcommand{\\own}{Own}")
        style = subprocess.run(["kpsewhich", "plain.bst"], capture_output=True, text=True).stdout.strip()
        self.put("texlib/mine.bst", Path(style).read_text(encoding="utf-8"))
        self.put("refs.bib", "@book{key, author={A. Author}, title={A Title}, publisher={P}, year={2000}}")
        main = self.put("main.tex", PAPER.replace("\\begin{document}", "\\usepackage{own}\\begin{document}\\own")
                        .replace("{plain}", "{mine}"))
        compiler = engine.Compiler()
        self.assertEqual(compiler.compile(main).notes, [])
        before = engine.signature(self.dir / "main.blg")
        compiler.compile(main)
        self.assertEqual(engine.signature(self.dir / "main.blg"), before)       # nothing changed: no bibtex
        self.put("texlib/mine.bst", Path(style).read_text(encoding="utf-8") + "\n% changed\n")
        compiler.compile(main)
        self.assertNotEqual(engine.signature(self.dir / "main.blg"), before)

    def test_xelatex(self):
        main = self.put("main.tex", "% !TEX program = xelatex\n\\documentclass{article}\\usepackage{fontspec}"
                                    "\\begin{document}Ozbek Ўзбек\\end{document}")
        result = engine.Compiler().compile(main)
        self.assertTrue(result.ok, result)
        self.assertIn("Ў з б е к", result.notes[0].text)      # the default font has no Cyrillic
        self.assertIn("XeTeX", engine.slurp(self.dir / "main.log")[:200])

    def test_new_paper(self):
        for i, t in enumerate(templates.ALL):
            main = templates.create(t, self.dir / str(i))
            self.assertTrue(engine.is_main(main), t.name)
            self.assertTrue(os.path.isfile(templates.picture(t)), t.name)
            if t.design:
                self.assertIn("\\usetheme{" + t.design + "}", Path(main).read_text(encoding="utf-8"))
                self.assertTrue((self.dir / str(i) / f"beamertheme{t.design}.sty").is_file())
        with self.assertRaises(FileExistsError):        # nothing that exists is replaced
            templates.create(templates.ALL[0], self.dir / "0")

    def test_update(self):
        name = "Umbra-99.0-setup.exe"
        asset = {"name": name, "size": 3, "digest": "sha256:" + hashlib.sha256(b"new").hexdigest(),
                 "browser_download_url": f"{update.PROJECT}/releases/download/v99.0/{name}"}
        release = update.newer({"tag_name": "v99.0", "assets": [asset]})
        self.assertEqual(release.version, "99.0")
        self.assertIsNone(update.newer({"tag_name": "v" + update.VERSION, "assets": []}))
        self.assertIsNone(update.newer({"tag_name": "v0.0.9", "assets": []}))
        self.assertIsNone(update.newer({"tag_name": "v99.0", "assets": [{**asset, "browser_download_url": "https://x.org/a"}]}).setup)
        with mock.patch.object(update, "fetch", lambda _address: io.BytesIO(b"new")):
            self.assertEqual(update.download(release, self.dir).read_bytes(), b"new")
        with mock.patch.object(update, "fetch", lambda _address: io.BytesIO(b"bad")), self.assertRaises(OSError):
            update.download(release, self.dir)
        self.assertEqual(os.listdir(self.dir), [])

    @NOT_WINDOWS
    def test_update_with_git(self):
        def git(*command, at="origin"):
            subprocess.run(["git", "-C", str(self.dir / at), "-c", "user.name=a", "-c", "user.email=a@example.org", *command],
                           check=True, capture_output=True)
        (self.dir / "origin").mkdir()
        git("init", "-q", "-b", "main")
        self.put("origin/a.py", "old")
        git("add", ".")
        git("commit", "-qm", "1")
        subprocess.run(["git", "clone", "-q", self.dir / "origin", self.dir / "copy"], check=True)
        self.put("origin/a.py", "new")
        git("commit", "-qam", "2")
        git("tag", "v99.0")
        release = update.Release("99.0", "", None, 0, "")
        with mock.patch.multiple(update, HERE=self.dir / "copy", PROJECT=str(self.dir / "origin")):
            self.put("copy/a.py", "my own change")
            with self.assertRaises(OSError):
                update.pull(release)
            self.assertEqual((self.dir / "copy/a.py").read_text(), "my own change")
            self.put("copy/a.py", "old")
            update.pull(release)
        self.assertEqual((self.dir / "copy/a.py").read_text(), "new")

    def test_log(self):
        self.put("main.tex", "\n\nsee \\ref{lost}\n")
        notes = engine.read_log("./main.tex:7: Undefined control sequence.\nl.7 some \\alhpa\n          x\n"
                                "LaTeX Warning: Reference `lost' on page 1 undefined on input line 3.\n"
                                "Overfull \\hbox (31.2pt too wide) in paragraph at lines 4--5\n", str(self.dir))
        self.assertEqual([n.level for n in notes], ["error", "warning", "warning"])
        self.assertIn("\\alhpa", notes[0].text)
        self.assertEqual(notes[0][2:], (str(self.dir / "main.tex"), 7))
        self.assertEqual(notes[1][2:], (str(self.dir / "main.tex"), 3))

    def test_all_plain_words_can_be_formed(self):
        for message in ("Missing $ inserted.", "LaTeX Error: File `x.sty' not found.", "Too many }'s.", "Emergency stop.",
                        "LaTeX Error: \\begin{a} on input line 3 ended by \\end{b}.", "Double superscript.",
                        "File ended while scanning use of \\foo.", "Paragraph ended before \\foo was complete.", "new {error}"):
            self.assertTrue(engine.plain(message))

    def test_compile(self):
        main = self.put("main.tex", PAPER)
        self.put("refs.bib", "@book{key, author={A. Author}, title={A Title}, publisher={P}, year={2000}}")
        result = engine.Compiler().compile(main)
        self.assertTrue(result.ok, result)
        self.assertEqual(result.notes, [])
        self.assertTrue(os.path.isfile(self.dir / "main.synctex.gz"))

    def test_compile_with_error(self):
        main = self.put("main.tex", "\\documentclass{article}\\begin{document}\nHi \\nosuch\n\\end{document}")
        result = engine.Compiler().compile(main)
        self.assertFalse(result.ok)
        self.assertEqual(result.notes[0].line, 2)
        self.assertIsNotNone(result.pdf)


if __name__ == "__main__":
    unittest.main()
