"""Detect local HTML, extract plain text, or print a static snapshot."""

import codecs
from html.parser import HTMLParser
from pathlib import Path
import re

from utils.helpers import check_cancelled


_BLOCKS = frozenset("""
    article aside blockquote caption dd details div dl dt figcaption figure footer
    h1 h2 h3 h4 h5 h6 header main nav ol p pre section summary table tbody thead tfoot tr ul
""".split())
_INLINE = frozenset("abbr b code del em i kbd mark s small span strong sub sup u var".split())
_ELEMENTS = _BLOCKS | _INLINE | {"li", "td", "th"}
_VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
_OMIT = frozenset("""
    audio button canvas datalist dialog form frame frameset head iframe math noembed noframes
    noscript object option plaintext script select style svg template textarea title video xmp
""".split())
_HTML_TAGS = _ELEMENTS | _VOID | _OMIT | {"html", "body", "a"}
_HIDDEN_STYLE = re.compile(r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\s*(?:!important\s*)?(?:;|$)", re.I)
_SPACE = re.compile(r"[ \t\r\n\f]+")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0e-\x1f]")


class _HTMLProbe(HTMLParser):
    """Require actual markup before handing a local file to the HTML5 parser."""

    recognized = False

    def handle_decl(self, decl):
        self.recognized |= bool(re.match(r"doctype\s+html(?:\s|$)", decl, re.I))

    def handle_starttag(self, tag, attrs):
        self.recognized |= tag in _HTML_TAGS


def _static_body(source):
    # Use HTML5's implied end tags. A simple tag stack can swallow all text
    # following e.g. <head><title>…</title><p>… or a select with unclosed options.
    import html5lib

    tree = html5lib.parse(source, namespaceHTMLElements=False)
    text = []
    omitted_depth = 0
    preformatted = False
    for token in html5lib.getTreeWalker("etree")(tree):
        kind = token["type"]
        if omitted_depth:
            if kind == "StartTag":
                omitted_depth += 1
            elif kind == "EndTag":
                omitted_depth -= 1
            continue
        if kind in ("Characters", "SpaceCharacters"):
            data = token["data"]
            text.append(data if preformatted else _SPACE.sub(" ", data))
            continue
        if kind not in ("StartTag", "EmptyTag", "EndTag"):
            continue
        tag = token["name"]
        closing = kind == "EndTag"
        if not closing:
            attrs = token["data"]
            if (tag in _OMIT or token["namespace"] or (None, "hidden") in attrs
                    or _HIDDEN_STYLE.search(attrs.get((None, "style"), ""))):
                omitted_depth = int(kind == "StartTag")
                continue
        if tag in {"br", "hr"}:
            text.append("\n" if tag == "br" else "\n\n")
        elif tag in _ELEMENTS:
            if tag == "pre":
                preformatted = not closing
            if tag in {"li", "tr"}:
                text.append("\n")
            elif tag in _BLOCKS:
                text.append("\n\n")
            elif tag in {"td", "th"}:
                text.append(" ")

    lines = [line.strip() for line in "".join(text).splitlines()]
    plain = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return plain


def looks_like_html(header):
    try:
        # The final UTF-8 character may straddle the format probe boundary.
        decoder = codecs.getincrementaldecoder("utf-8-sig")()
        text = decoder.decode(header, final=len(header) < 8192)
        if _CONTROL.search(text):
            return False
        parser = _HTMLProbe()
        parser.feed(text)
        return parser.recognized
    except (UnicodeError, ValueError, AssertionError):
        return False


def convert_html(source, output, target, *, page_numbers, stop_event):
    check_cancelled(stop_event)
    try:
        text = Path(source).read_text(encoding="utf-8-sig")
    except UnicodeError as error:
        raise ValueError("HTML 需要使用 UTF-8 编码，请重新保存后导入。") from error
    if _CONTROL.search(text):
        raise ValueError("HTML 文件含有无效字符。")

    if target == ".pdf":
        from engines.html_pdf import print_html

        return print_html(Path(source), text, output, page_numbers, stop_event)

    plain = _static_body(text)
    if not plain:
        raise ValueError("HTML 中没有可转换的静态正文。")
    check_cancelled(stop_event)
    Path(output).write_text(plain + "\n", encoding="utf-8")
