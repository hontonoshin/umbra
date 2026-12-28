"""Everything Umbra does without a window: find the main file, compile, read the log, save safely."""
import hashlib
import html
import itertools
import os
import re
import shutil
import signal
import stat
import subprocess
import tempfile
import threading
import time
from collections import namedtuple
from pathlib import Path

MEMORY = "2G"   # hard limit for one LaTeX or bibliography run, no swap
RUNS = 4        # most LaTeX runs in one compile
ENGINES = {"pdflatex", "xelatex", "lualatex"}

# level: "error" or "warning"; path and line may be None
Note = namedtuple("Note", "level text path line")
Result = namedtuple("Result", "ok pdf notes seconds stopped")

JUNK = (".aux", ".log", ".out", ".toc", ".lof", ".lot", ".bbl", ".blg", ".bcf", ".run.xml", ".synctex.gz",
        ".synctex(busy)", ".fls", ".fdb_latexmk", ".nav", ".snm", ".vrb", ".idx", ".ilg", ".ind")
STYLES = (".sty", ".cls", ".bst", ".clo", ".def", ".cfg", ".bbx", ".cbx")


# ---- files ----------------------------------------------------------------------------------------------------------

class Changed(OSError):
    """The file on the disk is not the one that was read."""


def stamp_of(real, s):
    return real, s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns


def signature(path):
    """Changes when another program changes the file or points a link elsewhere; None if there is no normal file."""
    real = os.path.realpath(path)
    try:
        s = os.stat(real)
    except OSError:
        return None
    return stamp_of(real, s) if stat.S_ISREG(s.st_mode) else None


def load(path, limit=5_000_000):
    """(text exactly as in the file, its signature), both of the same version of the file.
    Raises ValueError if it is not a UTF-8 text."""
    real = os.path.realpath(path)
    # O_NONBLOCK: a pipe with this name must not stop the program
    with os.fdopen(os.open(real, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC), "rb") as f:
        s = os.fstat(f.fileno())
        if not stat.S_ISREG(s.st_mode):
            raise ValueError("this is not a normal file")
        if s.st_size > limit:
            raise ValueError("the file is larger than 5 MB")
        raw = f.read(limit + 1)
        if stamp_of(real, os.fstat(f.fileno())) != stamp_of(real, s) or len(raw) != s.st_size:
            raise ValueError("another program is writing this file just now; try again")
    if b"\0" in raw:
        raise ValueError("this is not a text file")
    try:
        return raw.decode("utf-8"), stamp_of(real, s)
    except UnicodeDecodeError:
        raise ValueError("the text is not UTF-8; it was not opened, so that nothing in it gets damaged") from None


def read_text(path):
    return load(path)[0]


def sync_folder(folder):
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


ANY = object()


def write_text(path, text, expected=ANY):
    """Replace the file atomically and return its new signature.
    Raises Changed if the file no longer matches the expected signature."""
    real = os.path.realpath(path)
    try:
        mode = os.stat(real).st_mode & 0o777
    except FileNotFoundError:
        mode = 0o644
    fd, tmp = tempfile.mkstemp(prefix=".texdesk-", dir=os.path.dirname(real))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(text.encode("utf-8"))
            f.flush()
            os.fchmod(f.fileno(), mode)
            os.fsync(f.fileno())
            stamp = stamp_of(real, os.fstat(f.fileno()))
        if expected is not ANY and signature(path) != expected:
            raise Changed("the file was changed by another program at this moment; save again")
        os.replace(tmp, real)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    try:
        sync_folder(os.path.dirname(real))
    except OSError:
        pass        # the new text is in place already; this only makes it safe against a power cut sooner
    return stamp


def back_up(path, folder):
    """Keep a copy of the file as it was before this session changed it."""
    if not os.path.isfile(path):
        return None
    day = Path(folder) / time.strftime("%Y-%m-%d")
    day.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, copy = tempfile.mkstemp(prefix=time.strftime("%H%M%S-"), suffix="-" + os.path.basename(path)[-60:], dir=day)
    try:
        with os.fdopen(fd, "wb") as f, open(path, "rb") as source:
            shutil.copyfileobj(source, f)
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        os.unlink(copy)
        raise
    sync_folder(day)
    return copy


# ---- which file to compile ------------------------------------------------------------------------------------------

def magic(text, key):
    """Value of a comment such as '% !TEX root = ../main.tex' in the first lines."""
    for line in text.splitlines()[:20]:
        m = re.match(r"\s*%\s*!\s*TEX\s+(?:TS-)?" + key + r"\s*=\s*(.+?)\s*$", line, re.I)
        if m:
            return m[1]
    return None


def is_main(path):
    try:
        text = read_text(path)
    except (OSError, ValueError):
        return False
    return re.search(r"^[^%\n]*\\documentclass\b", text, re.M) is not None


def lost_root(current):
    """The main file named in the open file, if there is no such file."""
    try:
        named = magic(read_text(current), "root")
    except (OSError, ValueError):
        return None
    path = os.path.join(os.path.dirname(current), named) if named else None
    return named if path and not any(p.endswith(".tex") and os.path.isfile(p) for p in (path, path + ".tex")) else None


def find_root(current, folder, last=None):
    """Find the main .tex file of the open file."""
    if current and str(current).endswith(".tex"):
        try:
            named = magic(read_text(current), "root")
        except (OSError, ValueError):
            named = None
        if named:
            path = os.path.normpath(os.path.join(os.path.dirname(current), named))
            for p in (path, path + ".tex"):
                if p.endswith(".tex") and os.path.isfile(p):
                    return p
        if is_main(current):
            return str(current)
    if last and is_main(last):
        return str(last)
    if not folder:
        return None
    main = os.path.join(folder, "main.tex")
    if is_main(main):
        return main
    found = [str(p) for p in sorted(Path(folder).glob("*.tex"))[:200] if is_main(p)]
    return found[0] if len(found) == 1 else None


# ---- reading the log ------------------------------------------------------------------------------------------------

PLAIN = [
    (r"Undefined control sequence", "Unknown command {cmd}: a typing mistake, or its package is not loaded"),
    (r"Missing \$ inserted", "Math outside of math mode: a $ is missing, or a _ or ^ stands in normal text (write \\_ there)"),
    (r"Display math should end with \$\$", "A formula that starts with $$ is closed with a single $"),
    (r"LaTeX Error: File `(.+?)' not found", "File “{0}” was not found: check its name, or install the package"),
    (r"LaTeX Error: Environment (\S+) undefined", "Unknown environment “{0}”: a typing mistake, or its package is not loaded"),
    (r"LaTeX Error: \\begin\{(.+?)\} on input line (\d+) ended by \\end\{(.+?)\}",
     "\\begin{{{0}}} of line {1} is closed by \\end{{{2}}}"),
    (r"LaTeX Error: Missing \\begin\{document\}", "Text before \\begin{{document}}"),
    (r"LaTeX Error: Can be used only in preamble", "This command must stand before \\begin{{document}}"),
    (r"LaTeX Error: Unicode character (.+?) ", "pdflatex does not know the character {0}: replace it, or use xelatex"),
    (r"Runaway argument|File ended while scanning use of (\S+)", "A closing brace }} is missing somewhere above"),
    (r"Paragraph ended before (\S+) was complete", "A closing brace }} is missing in {0}, or there is an empty line in it"),
    (r"Extra \}, or forgotten", "There is one }} too many, or a $ is missing"),
    (r"Too many \}'s", "There is one }} too many"),
    (r"Misplaced alignment tab character &", "An & outside of a table; in normal text write \\&"),
    (r"Extra alignment tab", "This table row has more columns than the table"),
    (r"Double superscript", "Two ^ after each other: use braces, as in a^{{b^c}}"),
    (r"Double subscript", "Two _ after each other: use braces, as in a_{{b_c}}"),
    (r"Missing number, treated as zero", "A number or a length is missing here"),
    (r"Illegal unit of measure", "A length has no unit; write for example 2cm or 10pt"),
    (r"Emergency stop|Fatal error occurred|==> Fatal", "LaTeX gave up here; the errors above this one are the reason"),
]


def plain(message, detail=""):
    """The error in plain words, or LaTeX's own words if it is not a known one."""
    for pattern, words in PLAIN:
        m = re.search(pattern, message)
        if m:
            commands = re.findall(r"\\(?:[A-Za-z@]+|.)", detail)
            return words.format(*[g or "" for g in m.groups()], cmd=commands[-1] if commands else "")\
                .replace("  ", " ").replace(" :", ":")
    return message.strip()


def sources(folder):
    """{path: text} of the .tex files in the folder, at most 300."""
    found = {}
    for path in itertools.islice(Path(folder).rglob("*.tex"), 300):
        try:
            found[path] = read_text(path)
        except (OSError, ValueError):
            pass
    return found


def locate(key, line, texts):
    """Find the nearest place where a missing reference is used."""
    best = None
    for path, text in texts.items():
        if key not in text:
            continue
        for i, content in enumerate(text.splitlines(), 1):
            if "\\label" not in content and re.search(r"[{,]\s*" + re.escape(key) + r"\s*[},]", content):
                if best is None or abs(i - line) < best[0]:
                    best = abs(i - line), str(path), i
    return best[1:] if best else (None, None)


def read_log(text, folder):
    notes, seen, wide, texts, lost = [], set(), 0, None, {}

    def add(level, words, path=None, line=None):
        if (words, path, line) not in seen and len(notes) < 200:
            seen.add((words, path, line))
            notes.append(Note(level, words, path, line))

    lines = text.splitlines()
    for i, content in enumerate(lines):
        m = re.match(r"(?!\s)(.+?\.\w+):(\d+): (.+)", content)
        bang = None if m else re.match(r"! (.+)", content)
        if m or bang:
            detail = ""
            for later in lines[i + 1:i + 15]:
                d = re.match(r"l\.\d+ (.*)", later)
                if d:
                    detail = d[1]
                    break
            if m:
                add("error", plain(m[3], detail), os.path.normpath(os.path.join(folder, m[1])), int(m[2]))
            else:
                add("error", plain(bang[1], detail))
            continue
        m = re.search(r"Warning: (Reference|Citation) [`'](.+?)'.* undefined(?:.* input line (\d+))?", content)
        if m:
            texts = sources(folder) if texts is None else texts
            path, line = locate(m[2], int(m[3] or 0), texts)
            what = "no \\label" if m[1] == "Reference" else "no bibliography entry"
            add("warning", f"{m[1]} “{m[2]}”: {what} with this name", path, line)
            continue
        m = re.search(r"Warning: Label `(.+?)' multiply defined", content)
        if m:
            add("warning", f"Two \\label with the same name “{m[1]}”")
            continue
        m = re.match(r"Missing character: There is no (\S+).* in font", content)
        if m:
            lost[m[1]] = True
            continue
        m = re.match(r"Overfull \\hbox \((\d+(?:\.\d+)?)pt too wide\)", content)
        if m and float(m[1]) > 5:
            wide += 1
    if lost:
        add("warning", "Missing in the PDF, because the font does not have them: " + " ".join([*lost][:20])
            + (" …" if len(lost) > 20 else ""))
    if wide:
        add("warning", f"{wide} place(s) where text or a formula runs into the margin")
    return sorted(notes, key=lambda n: n.level != "error")


def read_bib_log(text):
    notes = []
    for m in re.finditer(r"^(?:.*?ERROR - (.+)|(I couldn't open .+|.*---line \d+ of file .+))$", text, re.M):
        notes.append(Note("error", "Bibliography: " + (m[1] or m[2]).strip(), None, None))
    return notes[:20]


# ---- compiling ------------------------------------------------------------------------------------------------------

def slurp(path, limit=20_000_000):
    """Text of a helper file, "" if there is no such normal file."""
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC), "rb") as f:
            return f.read(limit).decode("utf-8", "replace") if stat.S_ISREG(os.fstat(f.fileno()).st_mode) else ""
    except OSError:
        return ""


def style_folders(folder):
    """Subfolders, two levels deep, that hold LaTeX styles (texlib/ and the like), as paths relative to the folder."""
    found, level = [], ["."]
    for _depth in range(2):
        below = []
        for here in level[:200]:
            try:
                with os.scandir(os.path.join(folder, here)) as entries:
                    below += [os.path.join(here, e.name) for e in itertools.islice(entries, 5000)
                              if not e.name.startswith(".") and e.is_dir(follow_symlinks=False)]
            except OSError:
                pass
        level = sorted(below)
        for here in level[:200]:
            try:
                with os.scandir(os.path.join(folder, here)) as entries:
                    if any(e.name.endswith(STYLES) for e in itertools.islice(entries, 5000)):
                        found.append(here)
            except OSError:
                pass
    # these characters have a meaning of their own in TeX's search paths
    return [f for f in found if not re.search(r"[:;,{}$~!%\\\n]|//", f)][:50]


def search_paths(folder):
    """The paper's own folder first, then its style folders, then what was set before, then TeX Live (the empty end)."""
    ours = style_folders(folder)
    return {name: ":".join([".", *ours, os.environ.get(name, "")]) for name in ("TEXINPUTS", "BSTINPUTS")} if ours else {}


def bad_output(base):
    """Find a result file that is a link or not a regular file, since LaTeX would write through it."""
    for end in (".pdf", *JUNK):
        try:
            s = os.lstat(base + end)
        except OSError:
            continue
        if not stat.S_ISREG(s.st_mode) or s.st_nlink > 1:
            return base + end
    return None


class Compiler:
    """One compile at a time. compile() blocks and belongs in a thread; stop() may be called from any thread."""

    def __init__(self):
        self.lock = threading.Lock()
        self.process = self.scope = None
        self.stopped = False
        self.paths = {}         # where LaTeX looks for style files
        self.words = ""         # last line a program wrote to stderr
        self.bibliography = {}   # main file -> state of citations and .bib files at the last bibliography run

    def reset(self):
        with self.lock:
            self.stopped = False

    def stop(self):
        with self.lock:
            self.stopped = True
            if self.process and self.process.poll() is None:
                try:
                    os.killpg(self.process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                # also helpers that left the process group
                subprocess.Popen(["systemctl", "--user", "kill", "--signal=KILL", self.scope], start_new_session=True,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def run(self, command, folder):
        scope = f"texdesk-{os.getpid()}-{time.monotonic_ns()}.scope"
        command = ["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--unit={scope}", "-p", f"MemoryMax={MEMORY}",
                   "-p", "MemorySwapMax=0", "nice", "-n", "10", "ionice", "-c", "3", *command]
        with tempfile.TemporaryFile() as errors:
            with self.lock:
                if self.stopped:
                    return None
                self.scope = scope
                self.process = subprocess.Popen(
                    command, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors,
                    env={**os.environ, **self.paths, "max_print_line": "2000"}, start_new_session=True)
            code = self.process.wait()
            errors.seek(max(0, errors.seek(0, os.SEEK_END) - 2000))
            self.words = (errors.read().decode("utf-8", "replace").strip().splitlines() or [""])[-1][:300]
        return code

    @staticmethod
    def helpers(folder, stem):
        """Fingerprint of the files LaTeX reads back in the next run."""
        h = hashlib.sha256()
        for end in (".aux", ".toc", ".lof", ".lot", ".out"):
            h.update(slurp(os.path.join(folder, stem + end)).encode())
        for name in re.findall(r"\\@input\{(.+?)\}", slurp(os.path.join(folder, stem + ".aux"))):
            h.update(slurp(os.path.join(folder, name)).encode())
        return h.hexdigest()

    @staticmethod
    def bib_state(folder, stem, bcf_before):
        """(program, state) if the paper has a bibliography made by biber or bibtex, else (None, None)."""
        bcf = os.path.join(folder, stem + ".bcf")
        if signature(bcf) not in (None, bcf_before):    # written by this very run
            text = slurp(bcf)
            program, wanted = "biber", text
            files = [html.unescape(f) for f in re.findall(r"<bcf:datasource[^>]*>(.+?)</bcf:datasource>", text)]
            if any(re.match(r"\s*(https?|ftp):", f, re.I) for f in files):
                return "remote", None
        else:
            aux = slurp(os.path.join(folder, stem + ".aux"))
            for name in re.findall(r"\\@input\{(.+?)\}", aux):
                aux += slurp(os.path.join(folder, name))
            wanted = "\n".join(re.findall(r"^\\(?:citation|bibdata|bibstyle)\{.*$", aux, re.M))
            data = re.findall(r"\\bibdata\{(.+?)\}", wanted)
            if not data:
                return None, None
            program, files = "bibtex", [f for d in data for f in d.split(",")]
            files += [os.path.join(here, style + ".bst") for style in re.findall(r"\\bibstyle\{(.+?)\}", wanted)
                      for here in (".", *style_folders(folder))]
        stamps = []
        for f in files:
            path = os.path.join(folder, f.strip())
            stamps.append(signature(path) or signature(path + ".bib"))
        return program, (hashlib.sha256(wanted.encode()).hexdigest(), tuple(stamps))

    def compile(self, root, progress=lambda words: None):
        """Run LaTeX and the bibliography as often as needed. Returns a Result; call reset() before."""
        begin = time.time()
        folder, name = os.path.split(os.path.abspath(root))
        stem = name[:-4] if name.endswith(".tex") else name
        base = os.path.join(folder, stem)
        engine = (magic(slurp(root), "program") or "pdflatex").lower()

        def done(ok, notes, pdf=None):
            return Result(ok, pdf, notes, time.time() - begin, self.stopped)

        if engine not in ENGINES:
            return done(False, [Note("error", f"“{engine}” in the !TEX program line is not supported; "
                                     "use pdflatex, xelatex or lualatex", str(root), 1)])
        if name.startswith("-") or not name.endswith(".tex"):
            return done(False, [Note("error", "The main file must end in .tex and must not begin with “-”", None, None)])
        bad = bad_output(base)
        if bad:
            return done(False, [Note("error", f"{os.path.basename(bad)} is a link or not a normal file; LaTeX would write "
                                     "into it. Remove it first", None, None)])
        self.paths = search_paths(folder)
        pdf_before, bib_notes, tried, pdf = signature(base + ".pdf"), [], None, None
        for n in range(1, RUNS + 1):
            progress(f"{engine}, run {n}")
            log_before, before = signature(base + ".log"), self.helpers(folder, stem)
            bcf_before = signature(base + ".bcf")
            try:
                code = self.run([engine, "-interaction=nonstopmode", "-file-line-error", "-synctex=1",
                                 "-shell-restricted", name], folder)
            except OSError as e:
                return done(False, [Note("error", f"Could not start {engine}: {e}", None, None)])
            if self.stopped:
                return done(False, [])
            if code in (-9, 137):
                return done(False, [Note("error", f"{engine} was killed, most likely because it needed more than "
                                         f"{MEMORY} of memory", None, None)])
            if signature(base + ".log") == log_before:
                return done(False, [Note("error", f"{engine} did not run (exit code {code}): "
                                         + (self.words or "is the folder writable?"), None, None)])
            if signature(base + ".pdf") not in (None, pdf_before):
                pdf_before, pdf = signature(base + ".pdf"), base + ".pdf"
            elif code:
                break           # it failed without any page: more runs would not help
            program, state = self.bib_state(folder, stem, bcf_before)
            if program == "remote":
                program, bib_notes = None, [Note("error", "Bibliography: a source on the internet is not used; "
                                                 "save it as a .bib file here", None, None)]
            ran_bib = False
            if program and state != tried and n < RUNS and \
                    (self.bibliography.get(str(root)) != state or not os.path.exists(base + ".bbl")):
                tried, blg_before = state, signature(base + ".blg")
                progress(program)
                try:
                    bib_code = self.run([program, stem], folder)
                except OSError as e:
                    bib_code, bib_notes = 1, [Note("error", f"Could not start {program}: {e}", None, None)]
                else:
                    fresh = signature(base + ".blg") != blg_before
                    bib_notes = read_bib_log(slurp(base + ".blg")) if fresh else []
                    if bib_code and not bib_notes:
                        bib_notes = [Note("error", f"{program} failed (code {bib_code}): "
                                          + (self.words or f"see {stem}.blg"), None, None)]
                if self.stopped:
                    return done(False, [], pdf)
                if bib_code:
                    self.bibliography.pop(str(root), None)      # try again at the next compile
                else:
                    self.bibliography[str(root)] = state
                ran_bib = True
            if not ran_bib and self.helpers(folder, stem) == before \
                    and not re.search(r"Rerun to get|Please \(?re\)?run LaTeX", slurp(base + ".log")):
                break
        else:
            bib_notes = bib_notes + [Note("warning", f"Stopped after {RUNS} runs; page numbers or references may still "
                                          "change, compile once more", None, None)]
        notes = bib_notes + read_log(slurp(base + ".log"), folder)
        if code and not any(x.level == "error" for x in notes):
            notes.insert(0, Note("error", f"{engine} ended with code {code}; its log says more", base + ".log", 1))
        return done(pdf is not None and not any(x.level == "error" for x in notes), notes, pdf)
