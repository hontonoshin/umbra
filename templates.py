"""The new papers Umbra offers: folders in templates/, copied as they are."""
from collections import namedtuple
from pathlib import Path

HERE = Path(__file__).resolve().parent / "templates"

# key: picture in templates/previews; design: the Beamer theme that main.tex gets; pages: shown in the picture
Template = namedtuple("Template", "kind name key folder design pages")
ALL = [
    Template("Presentation", "Eclipse", "eclipse", "talk", "Eclipse", (1, 3, 5, 7)),
    Template("Presentation", "Daylight", "daylight", "talk", "Daylight", (1, 3, 5, 7)),
    Template("Presentation", "Campus", "campus", "talk", "Campus", (1, 3, 5, 7)),
    Template("Blank", "Only text", "blank", "blank", None, (1,)),
    Template("Blank", "O‘zbekcha", "uzbek", "uzbek", None, (1,)),
    Template("Article", "Plain", "article", "article", None, (1,)),
    Template("Article", "Physical Review", "aps", "aps", None, (1,)),
    Template("Course work", "Kurs ishi", "coursework", "coursework", None, (1, 4)),
]


def picture(template):
    return str(HERE / "previews" / (template.key + ".png"))


def create(template, target):
    """Copy the template into a new folder (or an empty one). Nothing that exists is ever replaced."""
    target = Path(target)
    try:
        target.mkdir()
    except FileExistsError:
        if not target.is_dir() or any(target.iterdir()):
            raise FileExistsError(f"“{target.name}” exists already and is not empty; take another name") from None
    for source in sorted((HERE / template.folder).iterdir()):
        text = source.read_text(encoding="utf-8")
        if template.design and source.name == "main.tex":
            text = text.replace("\\usetheme{Eclipse}", "\\usetheme{" + template.design + "}")
        with open(target / source.name, "x", encoding="utf-8") as f:
            f.write(text)
    return str(target / "main.tex")
