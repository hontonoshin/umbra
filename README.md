<img src="umbra.svg" width="96" alt="">

# Umbra

Umbra is a small LaTeX editor for Linux and Windows. It shows the source and the PDF side by side and works without an
internet connection. The name refers to the full shadow in an eclipse.

![Umbra with an article](screenshot.png)

## Installation

Umbra does not contain LaTeX. Install [TeX Live](https://tug.org/texlive/) or, on Windows, [MiKTeX](https://miktex.org) first.

### Windows

Download the installer from [Releases](https://github.com/hontonoshin/umbra/releases) and run it. It does not need
administrator rights. Windows may warn about an unknown publisher, because the installer is not signed.

### Linux

Umbra needs Python 3, GTK 3, GtkSourceView 4 and the Evince viewer library. With systemd, the memory of each LaTeX run is
limited to 2 GB. It has been tested on Fedora 42.

```sh
git clone https://github.com/hontonoshin/umbra
cd umbra
./install.sh            # add Umbra to the application menu
./umbra.py paper.tex    # or start it directly
```

`./install.sh --remove` takes it out of the menu again.

### Updates

The Update button in the top bar looks for a newer release on GitHub and offers to install it. Umbra connects to the
internet only when this button is used.

## Writing

A new paper starts from a template: an empty page, an article, a Physical Review manuscript, a talk in three designs, or a
course work in Uzbek. The template is copied into a new folder, and existing files are never replaced.

`pdflatex` is the default. Another engine is chosen in the first line of the main file:

```latex
% !TEX program = lualatex
```

A chapter in a separate file can name its main file with `% !TEX root = ../main.tex`. BibTeX and Biber run when they are
needed. Style files are also found in subfolders, up to two levels deep.

| Shortcut | Action |
|---|---|
| Ctrl+S | save and compile |
| Ctrl+Shift+S | save only |
| Ctrl+. | stop compiling |
| Ctrl+J | show the current line in the PDF |
| Ctrl+click in the PDF | go to the source line |
| Ctrl+F | find |
| Ctrl+/ | comment or uncomment lines |
| Ctrl+Shift+N | new paper |
| Ctrl+O, Ctrl+N | open a folder, create a file |
| F9 | show or hide the file list |
| Ctrl+D | dark pages |
| F8 | Uzbek letters |

## Uzbek letters

F8 opens a bar with the special letters of the Uzbek alphabet. In the 1995 spelling it types ``o` ``, ``g` `` and `'`, which
LaTeX prints as o‘, g‘ and ’. In the new spelling it types ö, ğ, ş and ç. Alt+O, Alt+G, Alt+S and Alt+C do the same from the
keyboard, with Shift for capitals. Hyphenation comes from [uzbek-latex](https://github.com/hontonoshin/uzbek-latex).

## Files and safety

The PDF is written next to the main file. Before a file is changed for the first time in a session, a copy is stored in
`~/.local/share/umbra/backups`, or in `%LOCALAPPDATA%\umbra\backups` on Windows. Umbra does not delete these copies.

LaTeX runs with the permissions of the user, so papers from unknown sources should be treated with the usual care. Only UTF-8
files can be opened. Indexes and glossaries are not supported yet.

## Development

`engine.py` compiles papers and reads the logs, `umbra.py` contains the window, `runner.py` starts LaTeX, and
`templates.py` lists the templates. The Windows installer is built by GitHub Actions from the files in `windows/`. Run
`python3 test_engine.py` after a change to the engine and `./make_previews.py` after a change to a template.

MIT licence.
