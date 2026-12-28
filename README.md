<img src="umbra.svg" width="96" alt="">

# Umbra

Umbra is a small LaTeX editor for Linux. It shows the source and the PDF side by side and works without an internet
connection. The name refers to the full shadow in an eclipse.

![Umbra with an article](screenshot.png)

## Installation

Umbra needs Python 3, GTK 3, GtkSourceView 4, the Evince viewer library and TeX Live. It also relies on systemd, which limits
the memory of each LaTeX run. It has been tested on Fedora 42.

```sh
./install.sh            # add Umbra to the application menu
./texdesk.py paper.tex  # or start it directly
```

`./install.sh --remove` takes it out of the menu again. The program file keeps the earlier name of the project, TeX Desk.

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
`~/.local/share/tex-desk/backups`. Umbra does not delete these copies.

LaTeX runs with the permissions of the user, so papers from unknown sources should be treated with the usual care. Only UTF-8
files can be opened. Indexes and glossaries are not supported yet.

## Development

`engine.py` compiles papers and reads the logs, `texdesk.py` contains the window, and `templates.py` lists the templates. Run
`python3 test_engine.py` after a change to the engine and `./make_previews.py` after a change to a template.

MIT licence.
