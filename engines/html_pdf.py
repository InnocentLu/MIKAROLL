"""Print local HTML with Chromium. The browser sees only inert markup and memory-backed assets."""
import base64
from html import escape
from io import BytesIO
import os
from pathlib import Path
import re
import stat
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import html5lib
from PIL import Image
import tinycss2

from engines.browser_engine import document_print_options
from engines.html_engine import _HIDDEN_STYLE
from utils.helpers import check_cancelled


_ORIGIN = "https://mikaroll.invalid"
_IMAGE_TYPES = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".gif": "gif", ".webp": "webp"}
_EMBEDDED = {f"data:image/{fmt};base64": fmt for fmt in _IMAGE_TYPES.values()}
_MAX_FILE = 12 * 1024 * 1024
_MAX_TOTAL = 48 * 1024 * 1024


def _read_relative(root, relative, limit):
    """Open each path component relative to the last directory, never following links."""
    if not hasattr(os, "O_NOFOLLOW") or os.open not in os.supports_dir_fd:
        raise ValueError("No safe relative open")
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(root, directory_flags)
    try:
        for part in relative.parts[:-1]:
            child = os.open(part, directory_flags, dir_fd=directory)
            os.close(directory)
            directory = child
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(relative.name, flags, dir_fd=directory), "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
                raise ValueError("Invalid resource")
            data = stream.read(limit + 1)
            if len(data) > limit:
                raise ValueError("Resource too large")
            return data
    finally:
        os.close(directory)


def _local_path(url, base):
    parsed = urlsplit(url)
    value = unquote(parsed.path, errors="strict")
    if (parsed.scheme or parsed.netloc or not value or value.startswith("/") or
            any(c in value for c in ("\\", ":", "\x00"))):
        raise ValueError("Non-relative URL")
    path = Path(os.path.normpath(base / value))
    if ".." in path.parts or any(p.startswith(".") for p in path.parts):
        raise ValueError("Out of bounds")
    return path


class PrintAssets:
    def __init__(self, root):
        self.root = root.resolve()
        self.entries = {}
        self.cache = {}
        self.remaining = _MAX_TOTAL
        self.warnings = set()

    def serve(self, route):
        request = route.request
        entry = self.entries.get(request.url)
        if not entry or request.method != "GET" or request.resource_type != entry[0]:
            self.warnings.add("已阻止未授权请求")
            route.abort()
            return
        route.fulfill(status=200, content_type=entry[1], body=entry[2],
                      headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})

    def register(self, url, base, *, css=False, depth=0):
        url = url.strip()
        if not url:
            return ""
        try:
            if depth > 8 or len(self.cache) >= 512:
                raise ValueError("Resource limit")
            inline = not css and url.lower().startswith("data:")
            if inline:
                prefix, _, encoded = url.partition(",")
                fmt = _EMBEDDED.get(prefix.lower())
                if not fmt:
                    raise ValueError("Unsupported image type")
                key = url
            else:
                key = _local_path(url, base)
                ext = key.suffix.lower()
                if (css and ext != ".css") or (not css and ext not in _IMAGE_TYPES):
                    raise ValueError("Unsupported resource type")
                fmt = _IMAGE_TYPES.get(ext)
            if key in self.cache:
                return self.cache[key]
            limit = min(self.remaining, _MAX_FILE)
            if inline:
                if len(encoded) > limit * 2:
                    raise ValueError("Resource too large")
                data = base64.b64decode("".join(encoded.split()), validate=True)
                if len(data) > limit:
                    raise ValueError("Resource too large")
            else:
                data = _read_relative(self.root, key, limit)
            self.remaining -= len(data)
            self.cache[key] = ""  # Break circular imports.
            if css:
                content = self.styles(data.decode("utf-8-sig"), key.parent, depth + 1)
                entry = ("stylesheet", "text/css; charset=utf-8", content.encode("utf-8"))
            else:
                with Image.open(BytesIO(data), formats=[fmt.upper()]) as image:
                    if image.width * image.height > 24_000_000:
                        raise ValueError("Image too large")
                    image.verify()
                entry = ("image", f"image/{fmt}", data)
            address = f"{_ORIGIN}/{uuid4().hex}"
            self.entries[address] = entry
            self.cache[key] = address
            return address
        except (ValueError, OSError, SyntaxError, Image.DecompressionBombError):
            self.warnings.add("部分样式未加载" if css else "部分图片或字体未加载")
            return ""

    def styles(self, css, base=Path(), depth=0):
        # Rewrite URLs before Chromium resolves them. Browser requests never
        # become paths, even with escaped CSS, redirects or absolute URLs.
        def rewrite(tokens):
            importing = False
            for index, token in enumerate(tokens):
                if token.type in ("whitespace", "comment"):
                    continue
                if token.type == "at-keyword" and token.lower_value == "import":
                    importing = True
                    continue
                url = None
                if token.type == "url" or (importing and token.type == "string"):
                    url = token.value
                elif token.type == "function" and token.lower_name == "url":
                    args = [a for a in token.arguments if a.type not in ("whitespace", "comment")]
                    url = args[0].value if len(args) == 1 and args[0].type == "string" else ""
                elif token.type == "function":
                    rewrite(token.arguments)
                elif hasattr(token, "content"):
                    rewrite(token.content)
                if url is not None:
                    safe = self.register(url, base, css=importing, depth=depth)
                    tokens[index] = tinycss2.parse_component_value_list(f'url("{safe}")')[0]
                importing = False
        tokens = tinycss2.parse_component_value_list(css)
        rewrite(tokens)
        return tinycss2.serialize(tokens)


_TAGS = frozenset("""
    html head body address article aside blockquote caption dd details div dl dt figcaption figure
    footer h1 h2 h3 h4 h5 h6 header main nav ol p pre section summary table tbody thead tfoot tr ul
    li td th colgroup abbr a b bdi bdo button cite code del em i ins kbd label mark q ruby rt rp s
    samp small span strong sub sup time u var br hr wbr col picture img style
""".split())
_SKIP = frozenset("""
    script noscript template frame frameset iframe object embed applet canvas audio video noembed
    noframes title xmp plaintext textarea select option dialog datalist
""".split())
_ATTRS = frozenset("""
    class id style lang dir hidden width height colspan rowspan span align valign border bgcolor
    cellpadding cellspacing open start reversed role title alt
""".split())
_HEAD = f"""<meta charset="utf-8"><meta http-equiv="Content-Security-Policy"
content="default-src 'none'; style-src 'unsafe-inline' {_ORIGIN}; img-src {_ORIGIN};
base-uri 'none'; form-action 'none'; frame-src 'none'; script-src 'none'">
<style>* {{ -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important;
animation: none !important; transition: none !important; }}</style>"""


def _print_markup(source, assets):
    tree = html5lib.parse(source, namespaceHTMLElements=False)
    parts = ["<!doctype html>"]
    skipping = 0
    in_style = in_form = False
    has_layout = False
    for token in html5lib.getTreeWalker("etree")(tree):
        kind = token["type"]
        if skipping:
            if kind == "StartTag":
                skipping += 1
            elif kind == "EndTag":
                skipping -= 1
            continue
        if kind in ("Characters", "SpaceCharacters"):
            text = token["data"]
            if in_style:
                parts.append(re.sub(r"(?i)<(?=/style)", lambda _: r"\3c ", assets.styles(text)))
            else:
                parts.append(escape(text))
            continue
        if kind not in ("StartTag", "EmptyTag", "EndTag"):
            continue
        tag = token["name"]
        if tag in _SKIP or token["namespace"]:
            if tag == "script":
                assets.warnings.add("未执行网页脚本")
            elif tag in {"iframe", "object", "canvas", "video", "embed"} or token["namespace"]:
                assets.warnings.add("未渲染嵌入内容")
            skipping = int(kind == "StartTag")
            continue
        if kind == "EndTag":
            if tag == "form":
                in_form = False
                tag = "div"
            if tag in _TAGS:
                parts.append(f"</{tag}>")
            in_style = False
            continue
        attrs = {name: value for (ns, name), value in token["data"].items() if ns is None}
        hidden = "hidden" in attrs or _HIDDEN_STYLE.search(attrs.get("style", ""))
        submit = in_form and tag == "button" and attrs.get("type", "submit").lower() != "button"
        if submit or (hidden and tag not in {"html", "head", "body"}):
            skipping = int(kind == "StartTag")
            continue
        if tag == "form":
            in_form = True
            tag = "div"  # Retain layout and labels without a form or submission target.
        if tag == "link" and "stylesheet" in attrs.get("rel", "").lower().split():
            url = assets.register(attrs.get("href", ""), Path(), css=True)
            if url:
                media = escape(attrs.get("media", "all"), quote=True)
                parts.append(f'<link rel="stylesheet" href="{url}" media="{media}">')
                has_layout = True
            continue
        if tag not in _TAGS:
            continue
        allowed = {k: v for k, v in attrs.items() if k in _ATTRS or re.fullmatch(r"data-[a-z0-9_-]+", k)}
        if tag == "img":
            if "srcset" in attrs and not attrs.get("src"):
                assets.warnings.add("未加载响应式图片")
            url = assets.register(attrs.get("src", ""), Path())
            if not url:
                parts.append(escape(attrs.get("alt", "")))
                continue
            allowed["src"] = url
        if tag == "button":
            allowed["type"] = "button"
        if tag == "style":
            has_layout = in_style = True
            if "media" in attrs:
                allowed["media"] = attrs["media"]
        if "style" in allowed:
            allowed["style"] = assets.styles(allowed["style"])
            has_layout = True
        attributes = "".join(f' {k}="{escape(v, quote=True)}"' for k, v in allowed.items())
        parts.append(f"<{tag}{attributes}>")
        if tag == "head":
            parts.append(_HEAD)
    return "".join(parts), has_layout


def print_html(source, text, output, page_numbers, stop_event):
    from engines.browser_engine import offline_page

    assets = PrintAssets(source.parent)
    markup, has_layout = _print_markup(text, assets)
    check_cancelled(stop_event)
    with offline_page() as page:
        page.route("**/*", assets.serve)
        page.emulate_media(media="screen")
        page.set_content(markup, wait_until="load", timeout=15000)
        # Playwright evaluates this fixed inspection even with page scripts disabled.
        visible = page.evaluate("""() => ({
            text: Boolean(document.body.innerText.trim()),
            images: Array.from(document.images, i => i.naturalWidth)
        })""")
        if not visible["text"] and not any(visible["images"]):
            raise ValueError("没有可打印的静态内容。请在浏览器中打开完整页面后打印为 PDF。")
        if not all(visible["images"]):
            assets.warnings.add("部分图片未加载")
        check_cancelled(stop_event)
        options = document_print_options(page_numbers)
        if has_layout:
            # A4 minus the shared side margins leaves ~680 CSS px. Preserve a desktop layout.
            options["scale"] = 0.625
        page.pdf(path=output, **options)
    if assets.warnings:
        advice = ("如缺少动态内容，请从浏览器打印。"
                  if assets.warnings == {"未执行网页脚本"} else "请保留网页资源文件夹，动态页面请从浏览器打印。")
        return "已完成 · " + "，".join(sorted(assets.warnings)) + "。" + advice
    return None
