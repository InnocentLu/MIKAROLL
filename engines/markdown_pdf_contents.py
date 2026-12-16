from inspect import signature
from urllib.parse import quote, unquote
from xml.etree import ElementTree as ET

from utils.helpers import check_cancelled


PAGE_COLUMN = 36  # CSS px. Chromium prints at 72 PDF points per 96 CSS px.

CONTENTS_CSS = f"""
.toc-print {{ color: #23262b; margin: 1.25em 0; }}
.toc-print .toc-title {{ color: #23262b; font-size: 1.55em; font-weight: 650; margin: 0 0 .45em; }}
.toc-print ul {{ margin: 0; padding: 0; list-style: none; }}
.toc-print li {{ margin: 0; padding: 0; break-inside: avoid; }}
.toc-print li.toc-depth-0 {{ margin-top: .25em; break-after: avoid; }}
.toc-print li.toc-depth-1 {{ margin-inline-start: .85em; }}
.toc-print li.toc-depth-2 {{ margin-inline-start: 1.7em; }}
.toc-print li.toc-depth-3 {{ margin-inline-start: 2.55em; }}
.toc-print a {{
    display: flex; align-items: flex-end; gap: .45em; padding: .12em 0;
    color: inherit; text-decoration: none; font-size: .93em; line-height: 1.44;
}}
.toc-print .toc-depth-0 .toc-heading {{ font-weight: 620; }}
.toc-print .toc-heading {{ min-width: 0; overflow-wrap: anywhere; }}
.toc-print .toc-leader {{ flex: 1 0 .6em; margin-bottom: .36em; border-bottom: 1px dotted #b8bdc4; }}
.toc-print .toc-page {{
    flex: 0 0 {PAGE_COLUMN}px; text-align: right; color: #464c55;
    font-variant-numeric: tabular-nums; white-space: nowrap;
}}
"""


def build_contents(entries, element_id):
    contents = ET.Element("nav", {"class": "toc toc-print", "id": element_id, "aria-label": "目录"})
    ET.SubElement(contents, "p", {"class": "toc-title"}).text = "目录"
    rows = ET.SubElement(contents, "ul")

    def add_rows(items, depth):
        for item in items:
            row = ET.SubElement(rows, "li", {"class": f"toc-depth-{min(depth, 3)}"})
            link = ET.SubElement(row, "a", {"href": "#" + quote(item["id"], safe="")})
            ET.SubElement(link, "span", {"class": "toc-heading"}).text = item["name"]
            ET.SubElement(link, "span", {"class": "toc-leader", "aria-hidden": "true"})
            ET.SubElement(link, "span", {"class": "toc-page"}).text = "0"
            add_rows(item["children"], depth + 1)

    add_rows(entries, 0)
    return contents


def connect_contents_anchors(root, contents):
    headings = {
        element.get("id"): element for element in root.iter()
        if element.tag in {"h1", "h2", "h3", "h4", "h5", "h6"} and element.get("id")
    }
    for index, link in enumerate(contents.iter("a"), 1):
        heading_id = unquote(link.get("href")[1:])
        heading = headings.get(heading_id)
        if heading is None:
            raise ValueError(f"找不到目录标题「{heading_id}」的锚点，未生成 PDF。")
        # The original heading ID remains available to body links. The added
        # start-of-heading anchor identifies only the generated contents row.
        target = f"{contents.get('id')}-{index}"
        anchor = ET.Element("span", {"id": target})
        anchor.tail, heading.text = heading.text, None
        heading.insert(0, anchor)
        link.set("href", "#" + quote(target, safe=""))


def _link_anchor(pdf, link):
    name = link.get("nameddest")
    if not name and link.get("xref", 0):
        xref = link["xref"]
        kind, value = pdf.xref_get_key(xref, "Dest")
        if kind == "null" and pdf.xref_get_key(xref, "A/S") == ("name", "/GoTo"):
            kind, value = pdf.xref_get_key(xref, "A/D")
        if kind == "name":
            name = value.removeprefix("/")
        elif kind == "string":
            name = value
    return unquote(name) if name else ""


def read_contents_pages(data, anchors, *, displayed=False):
    """Read the destination and optional printed number of each PDF contents row."""
    import pymupdf

    found = {anchor: set() for anchor in anchors}
    with pymupdf.open(stream=data, filetype="pdf") as pdf:
        names = {unquote(name): dest["page"] for name, dest in pdf.resolve_names().items()}
        for page in pdf:
            for link in page.get_links():
                anchor = _link_anchor(pdf, link)
                rect = link["from"]
                if anchor not in found:
                    continue
                linked_page = link.get("page", -1)
                destination = names.get(anchor, linked_page)
                if not 0 <= destination < len(pdf) or (linked_page >= 0 and linked_page != destination):
                    continue
                number = None
                if displayed:
                    column = pymupdf.Rect(rect.x1 - PAGE_COLUMN * .75, rect.y0 - 1, rect.x1 + 1, rect.y1 + 1)
                    text = page.get_text(clip=column).strip()
                    if text.isascii() and text.isdecimal():
                        number = int(text)
                found[anchor].add((destination + 1, number))
    for index, results in enumerate(found.values(), 1):
        if len(results) != 1:
            raise ValueError(f"无法确认目录第 {index} 项的跳转页，未生成 PDF。")
    return {anchor: next(iter(results)) for anchor, results in found.items()}


def print_numbered_contents(page, output, stop_event, toc_id, print_options):
    rows = page.locator(f"#{toc_id} > ul > li > a")
    anchors = rows.evaluate_all("(links) => links.map(link => decodeURIComponent(link.getAttribute('href').slice(1)))")
    if not anchors:
        page.pdf(path=output, **print_options)
        return

    if {"outline", "tagged"} <= signature(page.pdf).parameters.keys():
        print_options = {**print_options, "outline": True, "tagged": True}
    check_cancelled(stop_event)
    first = read_contents_pages(page.pdf(**print_options), anchors)
    pages = {anchor: destination for anchor, (destination, _) in first.items()}
    for _ in range(3):
        check_cancelled(stop_event)
        rows.evaluate_all(
            """(links, numbers) => links.forEach((link, index) => {
                link.querySelector('.toc-page').textContent = numbers[index];
            })""",
            [pages[anchor] for anchor in anchors],
        )
        data = page.pdf(**print_options)
        check_cancelled(stop_event)
        final = read_contents_pages(data, anchors, displayed=True)
        if all(destination == printed == pages[anchor] for anchor, (destination, printed) in final.items()):
            output.write_bytes(data)
            return
        new_pages = {anchor: destination for anchor, (destination, _) in final.items()}
        if new_pages == pages:
            break
        pages = new_pages
    raise ValueError("目录页码未能与 PDF 跳转目标一致，未生成 PDF。")
