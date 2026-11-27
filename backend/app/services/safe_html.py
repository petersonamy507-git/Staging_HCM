"""Stored text never carries HTML that can run.

One screen keeps formatted text (the Job Description editor of Organization > Designation). The browser cleans what it shows, but a row can also be written by a direct
API call, an Excel import or a script, so the cleaning that counts happens here, on the way into ``list_records`` (the ``cells`` of ``ListRecord`` pass through
``clean_cells`` whenever they are set, whatever code sets them).

A text is left exactly as it is unless it holds real markup: an HTML element (``<p>``, ``<script>``, ``<img>`` ...) or any tag with an attribute (an unknown element with
``onclick`` still runs). So "a < b", "Name <a@b.com>" and ``{{placeholders}}`` are untouched. A text with markup is rebuilt from an allow-list: the formatting the editor
can make (paragraphs, headings, bold, italic, lists, quotes, links, tables) is written out again, with only ``href`` (http, https, mailto) on a link and
``colspan`` / ``rowspan`` on a table cell; every other tag and attribute is dropped, and so is everything inside ``script``, ``style``, ``svg`` and the like. Nothing
is passed through: the output only ever contains tags written by this module, so there is no malformed-markup trick to get one past it.
"""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from typing import Any

ALLOWED = {"p", "br", "b", "strong", "i", "em", "u", "s", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "blockquote", "a", "table", "thead", "tbody", "tfoot",
           "tr", "td", "th", "span", "div", "hr", "sub", "sup", "pre", "code"}
VOID = {"br", "hr"}
DROP_WITH_CONTENT = {"script", "style", "iframe", "object", "embed", "noscript", "template", "svg", "math", "textarea", "select", "title", "head", "frameset", "applet", "xmp", "noembed", "noframes", "plaintext"}
# Element names a browser knows (HTML, plus the SVG and MathML roots): a tag with one of these names is markup even without an attribute.
KNOWN = ALLOWED | DROP_WITH_CONTENT | set((
    "html body base link meta address article aside footer header hgroup main nav section search figcaption figure menu dl dt dd abbr bdi bdo cite data dfn kbd mark q rp rt "
    "ruby samp small time var wbr area audio img map track video picture source portal canvas del ins caption col colgroup button datalist fieldset form input label legend "
    "meter optgroup option output progress details dialog summary slot font center marquee frame image isindex listing big strike tt nobr basefont bgsound blink "
    "animate set use foreignobject").split())
CELL_SPAN = {"colspan", "rowspan"}
LINK = re.compile(r"^(https?:|mailto:|#|/(?!/))", re.I)
TAG = re.compile(r"<[a-zA-Z/!?]")
MAX_DEPTH = 6  # how deep a cell is searched for texts (a request is cells -> data -> values / payload -> profile -> rows)


class _Cleaner(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.out: list[str] = []
        self.markup = False  # real markup was seen: the text is rebuilt; otherwise it is returned untouched
        self.dropping = 0  # depth inside an element whose content is dropped

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in KNOWN or attrs or "<" in tag:  # "<scr<script>" is one odd tag to a browser, but nothing with a second "<" in its name is kept as written
            self.markup = True
        if tag in DROP_WITH_CONTENT:
            self.dropping += 1
            return
        if self.dropping or tag not in ALLOWED:
            return
        kept = ""
        for name, value in attrs:
            value = (value or "").strip()
            if tag == "a" and name == "href" and LINK.match("".join(char for char in value if ord(char) > 32)):
                kept += f' href="{html.escape(value, quote=True)}" target="_blank" rel="noopener noreferrer"'
            elif tag in ("td", "th") and name in CELL_SPAN and value.isdigit() and int(value) <= 100:
                kept += f' {name}="{value}"'
        self.out.append(f"<{tag}{kept}>")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag in DROP_WITH_CONTENT:
            self.dropping = max(0, self.dropping - 1)
        elif tag in ALLOWED and tag not in VOID and not self.dropping:
            self.out.append(f"</{tag}>")

    def handle_endtag(self, tag: str) -> None:
        if tag in KNOWN or "<" in tag:
            self.markup = True
        if tag in DROP_WITH_CONTENT:
            self.dropping = max(0, self.dropping - 1)
        elif not self.dropping and tag in ALLOWED and tag not in VOID:
            self.out.append(f"</{tag}>")

    def handle_data(self, data: str) -> None:
        if not self.dropping:
            self.out.append(data.replace("<", "&lt;"))

    def handle_entityref(self, name: str) -> None:
        if not self.dropping:
            self.out.append(f"&{name};")

    def handle_charref(self, name: str) -> None:
        if not self.dropping:
            self.out.append(f"&#{name};")

    def handle_comment(self, data: str) -> None:
        self.markup = True  # a comment is markup too: it is dropped

    def handle_decl(self, decl: str) -> None:
        self.markup = True

    def handle_pi(self, data: str) -> None:
        self.markup = True

    def unknown_decl(self, data: str) -> None:
        self.markup = True


def clean(text: str) -> str:
    """`text` without anything that can run. A text with no real markup comes back unchanged."""
    if not isinstance(text, str) or "<" not in text or not TAG.search(text):
        return text
    parser = _Cleaner()
    try:
        parser.feed(text)
        parser.close()
    except Exception:  # noqa: BLE001 - markup the parser cannot read is not kept as markup
        return html.escape(text, quote=False)
    return "".join(parser.out) if parser.markup else text


def clean_cells(value: Any, depth: int = 0) -> Any:
    """Every text inside a row's cells (lists and objects are searched), cleaned. Returns the same object when nothing had to change."""
    if isinstance(value, str):
        return clean(value)
    if depth >= MAX_DEPTH:
        return value
    if isinstance(value, list):
        cleaned = [clean_cells(item, depth + 1) for item in value]
        return cleaned if any(new is not old for new, old in zip(cleaned, value)) else value
    if isinstance(value, dict):
        cleaned = {key: clean_cells(item, depth + 1) for key, item in value.items()}
        return cleaned if any(cleaned[key] is not value[key] for key in value) else value
    return value
