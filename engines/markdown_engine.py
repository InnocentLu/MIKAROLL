import base64
from dataclasses import dataclass
from functools import lru_cache
from html import escape, unescape
from html.parser import HTMLParser
import mimetypes
from pathlib import Path
from urllib.parse import unquote, urlsplit
from urllib.request import url2pathname
from uuid import uuid4
from xml.etree import ElementTree as ET

from utils.helpers import check_cancelled


def embed_local_images(contents, folder):
    class LocalImageParser(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=False)
            self.replacements = []
            self.offsets = [0]
            # HTMLParser positions count only LF as a line break, even
            # when input contains CR or Unicode paragraph separators.
            for line in contents.split("\n")[:-1]:
                self.offsets.append(self.offsets[-1] + len(line) + 1)

        def handle_starttag(self, tag, attributes):
            if tag != "img":
                return
            source = next((value for name, value in attributes if name == "src"), None)
            if not source or source.startswith("data:"):
                return
            url = urlsplit(source)
            if Path(source).is_absolute() and not source.startswith("//"):
                path = Path(unquote(source))
            elif not url.scheme and not url.netloc and url.path:
                path = folder / unquote(url.path)
            elif url.scheme == "file" and url.netloc in {"", "localhost"}:
                path = Path(url2pathname(url.path))
            else:
                return
            if not path.is_file():
                return
            media_type = mimetypes.guess_type(path.name)[0]
            if not media_type or not media_type.startswith("image/"):
                return
            data = base64.b64encode(path.read_bytes()).decode("ascii")
            attributes = [(key, value) for key, value in attributes if key not in {"src", "srcset", "sizes"}]
            attributes.append(("src", f"data:{media_type};base64,{data}"))
            html = "<img " + " ".join(
                f'{name}="{escape(value, quote=True)}"' if value is not None else name
                for name, value in attributes
            ) + ">"
            line, column = self.getpos()
            start = self.offsets[line - 1] + column
            self.replacements.append((start, start + len(self.get_starttag_text()), html))

    parser = LocalImageParser()
    parser.feed(contents)
    parser.close()
    for start, end, image in reversed(parser.replacements):
        contents = contents[:start] + image + contents[end:]
    return contents


@dataclass(frozen=True)
class MarkdownStructure:
    has_headings: bool
    has_toc_marker: bool


def source_stamp(path):
    stat = Path(path).stat()
    return stat.st_mtime_ns, stat.st_size, stat.st_ino


def inspect_markdown(path):
    path = Path(path)
    return _inspect_markdown(path, source_stamp(path))


@lru_cache(maxsize=64)
def _inspect_markdown(path, _stamp):
    renderer = _markdown_renderer(inspect=True)
    renderer.convert(path.read_text(encoding="utf-8-sig"))
    return renderer.document_structure


def _markdown_renderer(add_contents=False, *, inspect=False, print_contents_id=None):
    from markdown import Markdown
    from markdown.extensions import Extension
    from markdown.extensions.codehilite import CodeHiliteExtension
    from markdown.extensions.fenced_code import FencedCodeExtension
    from markdown.extensions.md_in_html import MarkdownInHtmlExtension
    from markdown.extensions.tables import TableExtension
    from markdown.extensions.toc import TocExtension, TocTreeprocessor, slugify_unicode
    from markdown.inlinepatterns import InlineProcessor

    class ContentsProcessor(TocTreeprocessor):
        def build_toc_div(self, tokens):
            def with_titles(entries):
                for entry in entries:
                    children = list(with_titles(entry["children"]))
                    if unescape(entry["name"]).strip():
                        yield {**entry, "children": children}
                    else:
                        yield from children

            entries = list(with_titles(tokens))
            if print_contents_id and entries:
                from engines.markdown_pdf_contents import build_contents

                return build_contents(entries, print_contents_id)
            contents = super().build_toc_div(entries)
            contents.tag = "nav"
            contents.set("aria-label", "目录")
            if len(contents[0]):
                title = ET.Element("p", {"class": "toc-title"})
                title.text = "目录"
                contents.insert(0, title)
            return contents

        def replace_marker(self, root, contents):
            markers = [
                (parent, child) for parent, child in self.iterparent(root)
                if child.tag == "p" and not len(child) and (child.text or "").strip() == self.marker
            ]
            populated = len(contents) > 1
            self.md.document_structure = MarkdownStructure(populated, bool(markers))
            if populated and print_contents_id and (markers or add_contents):
                from engines.markdown_pdf_contents import connect_contents_anchors

                connect_contents_anchors(root, contents)
            if populated and markers:
                parent, marker = markers[0]
                parent[list(parent).index(marker)] = contents
                markers = markers[1:]
            elif populated and add_contents:
                contents.set("class", contents.get("class", "toc") + " toc-front")
                root.insert(0, contents)
            for parent, marker in markers:
                parent.remove(marker)

    class DocumentContents(TocExtension):
        TreeProcessorClass = ContentsProcessor

    class MathProcessor(InlineProcessor):
        def handleMatch(self, match, data):
            formula = next(group for group in match.groups() if group is not None)
            if inspect:
                # Retain heading text during the structural scan without loading
                # the formula renderer or resolving any local images.
                preview = self.md.htmlStash.store(f"<span>{escape(formula.strip())}</span>")
                return preview, match.start(), match.end()
            try:
                from latex2mathml.converter import convert
            except ImportError as error:
                raise RuntimeError(
                    "无法加载公式渲染依赖 latex2mathml。源码试用请双击「启动 MikaRoll 源码验收.command」后重试。"
                    "手动运行源码时，请在启动 MikaRoll 的 Python 环境安装 requirements.txt 中的依赖。"
                ) from error

            display = match.group(1) is not None or match.group(2) is not None
            try:
                result = convert(formula.strip(), display="block" if display else "inline")
            except Exception as error:
                raise ValueError(f"无法渲染 Markdown 公式：{formula[:80]}") from error
            return self.md.htmlStash.store(result), match.start(), match.end()

    class LocalRendering(Extension):
        def extendMarkdown(self, md):
            formula = r'(?<!\\)(?:\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]|\\\((.+?)\\\)|\$(?!\s)([^\n$]+?)(?<!\s)(?<!\\)\$(?![\d$]))'
            md.inlinePatterns.register(MathProcessor(formula, md), "mathml", 185)

    renderer = Markdown(extensions=[
        DocumentContents(slugify=slugify_unicode), FencedCodeExtension(), TableExtension(),
        CodeHiliteExtension(use_pygments=True, guess_lang=False),
        MarkdownInHtmlExtension(), LocalRendering(),
    ])
    renderer.document_structure = MarkdownStructure(False, False)
    return renderer


def markdown_html(text, folder, add_contents=False, *, require_contents=False, print_contents_id=None):
    from pygments.formatters import HtmlFormatter

    contents_css = ""
    if print_contents_id:
        from engines.markdown_pdf_contents import CONTENTS_CSS

        contents_css = CONTENTS_CSS
    renderer = _markdown_renderer(add_contents, print_contents_id=print_contents_id)
    html = renderer.convert(text)
    if require_contents and not renderer.document_structure.has_headings:
        raise ValueError("文档中没有可生成目录的标题。")
    contents = embed_local_images(html, folder)
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
* {{ box-sizing: border-box; }}
body {{ margin: 0 auto; padding: 24px; max-width: 960px; color: #1f2328;
        font: 15px/1.65 -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif; }}
h1, h2 {{ border-bottom: 1px solid #d8dee4; padding-bottom: .3em; }}
h1, h2, h3 {{ break-after: avoid; }}
p, li, td {{ overflow-wrap: anywhere; }}
table {{ width: 100%; border-collapse: collapse; }}
th, td {{ padding: .45em .75em; border: 1px solid #d8dee4; }}
th, pre {{ background: #f6f8fa; }}
pre {{ padding: 12px 16px; border-radius: 6px; white-space: pre-wrap; overflow-wrap: anywhere; }}
code {{ font-family: Menlo, Consolas, monospace; }}
img {{ max-width: 100%; height: auto; }}
blockquote {{ color: #57606a; margin-left: 0; padding-left: 1em; border-left: 3px solid #d8dee4; }}
a {{ color: #1257a8; }}
.toc ul {{ padding-left: 1.4em; }}
.toc-title {{ font-size: 1.4em; font-weight: 700; margin-bottom: .5em; break-after: avoid; }}
{contents_css}
@media print {{ body {{ padding: 0; }} .toc-front {{ break-after: page; }} }}
{HtmlFormatter(style="default", cssclass="codehilite").get_style_defs()}
</style>
</head>
<body>
{contents}
</body>
</html>
"""


def render_markdown_pdf(text, folder, html_path, output, *, add_contents, require_contents, page_numbers, stop_event):
    toc_id = f"mikaroll-toc-{uuid4().hex}"
    html = markdown_html(
        text, folder, add_contents, require_contents=require_contents, print_contents_id=toc_id,
    )
    html_path.write_text(html, encoding="utf-8")
    render_document_pdf(html_path, output, page_numbers, stop_event, toc_id=toc_id)


def render_document_pdf(html_path, output, page_numbers, stop_event, *, toc_id=None):
    from engines.browser_engine import offline_page

    with offline_page() as page:
        page.goto(html_path.as_uri(), wait_until="load", timeout=15000)
        check_cancelled(stop_event)
        missing_images = page.evaluate(
            """async () => {
                const images = [...document.images];
                for (const image of images) image.loading = 'eager';
                await Promise.allSettled(images.map(image => image.decode()));
                return images.filter(image => !image.naturalWidth).map(image => image.getAttribute('src'));
            }"""
        )
        if missing_images:
            raise ValueError(f"无法加载文档图片：{', '.join(str(item)[:80] for item in missing_images[:3])}。"
                             "请检查相对路径，并将远程图片保存到本地。")
        margin = {"top": "2cm", "bottom": "2.5cm", "left": "1.5cm", "right": "1.5cm"}
        options = dict(format="A4", print_background=True, margin=margin)
        if page_numbers:
            options.update(
                display_header_footer=True,
                header_template="<span></span>",
                footer_template='<div style="width:100%;text-align:center;font-size:11px">'
                                '<span class="pageNumber"></span></div>',
            )
        if toc_id:
            from engines.markdown_pdf_contents import print_numbered_contents

            print_numbered_contents(page, output, stop_event, toc_id, options)
        else:
            page.pdf(path=output, **options)
