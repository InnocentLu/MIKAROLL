from dataclasses import dataclass
from tkinter import ttk

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageTk


WINDOW_PADDING = 32
SECTION_GAP = 24
TITLE_SIZE = 29
BODY_SIZE = 14
CAPTION_SIZE = 12
DROP_RADIUS = 24
POPOVER_RADIUS = 16
CONTROL_RADIUS = 12

SURFACE = ("#FCFCFF", "#181A20")
INK = ("#1A1C25", "#E5E6F0")
MUTED = ("#545B69", "#B4BBCB")
LINE = ("#E0E4EE", "#3B4250")
DROP_SURFACE = ("#F0F3FA", "#222630")
DROP_BORDER = ("#BFC9DA", "#4B556A")

STATUS_COLOR = {
    "normal": MUTED, "error": ("#9A2B31", "#FFB3B7"),
    "success": ("#196443", "#8FD7B0"), "warning": ("#805223", "#F5C68C"),
}


def visible(color):
    return color[ctk.get_appearance_mode() == "Dark"] if isinstance(color, tuple) else color


@dataclass(frozen=True)
class WorkspaceTheme:
    accent: tuple[str, str]
    hover: tuple[str, str]
    tint: tuple[str, str]
    highlight: tuple[str, str]
    background: tuple[str, str] = SURFACE
    sidebar: tuple[str, str] = LINE
    on_accent: tuple[str, str] = ("#FFFFFF", "#182234")


THEMES = {
    "淡蓝": WorkspaceTheme(("#304FA3", "#B7C6FF"), ("#253E86", "#CFD9FF"),
                           ("#EAF0FD", "#272F47"), ("#D6E1FA", "#37466B")),
    "浅绿": WorkspaceTheme(("#315C40", "#A7D5AA"), ("#234831", "#BFE6C1"),
                           ("#EEF5EF", "#273B2D"), ("#DCEBD7", "#385541")),
    "青瓷": WorkspaceTheme(("#2E615D", "#9DD5CE"), ("#1F4B49", "#B5E6E0"),
                           ("#EDF6F4", "#243A39"), ("#D7EBE5", "#315654")),
    "浅紫": WorkspaceTheme(("#5B4881", "#D2BFFD"), ("#493667", "#E6D8FF"),
                           ("#F5F1FC", "#352D47"), ("#E9E0F5", "#4C4064")),
    "少女粉": WorkspaceTheme(("#854A63", "#F4B6CE"), ("#6C3850", "#FFD0E1"),
                              ("#FCF1F5", "#422E3A"), ("#F3E2EA", "#5D3F51")),
    "暖橙": WorkspaceTheme(("#815238", "#F5BF9D"), ("#653B26", "#FFD1B4"),
                           ("#FBF3ED", "#423127"), ("#F5E4D8", "#5D4536")),
}
DEFAULT_THEME = "淡蓝"


def palette_preview(theme):
    images = []
    for mode in (0, 1):
        image = Image.new("RGBA", (192, 60))
        draw = ImageDraw.Draw(image)
        for left, color in ((0, theme.tint), (66, theme.highlight), (132, theme.accent)):
            draw.rounded_rectangle((left, 0, left + 59, 59), radius=15, fill=color[mode])
        images.append(image)
    return ctk.CTkImage(light_image=images[0], dark_image=images[1], size=(64, 20))


def label(parent, text=None, *, variable=None, size=BODY_SIZE, bold=False, muted=False, bg="transparent", **kwargs):
    return ctk.CTkLabel(
        parent, text=text, textvariable=variable, bg_color=bg, text_color=MUTED if muted else INK,
        font=ctk.CTkFont(size=size, weight="bold" if bold else "normal"), **kwargs,
    )


def button(parent, text, command, *, primary=False, variant=None, **kwargs):
    style = "Mika.Primary.TButton" if primary else f"Mika.{variant}.TButton" if variant else "Mika.TButton"
    return ttk.Button(parent, text=text, command=command, style=style, **kwargs)


class WorkbenchStyle:
    """Themed ttk controls retain native focus and keyboard bindings."""
    def __init__(self, root):
        self.root = root
        self.style = ttk.Style(root)
        self.style.theme_use("clam")
        self.images = {}

    def _surface(self, style_name, states, *, radius=10, padding=(12, 6), anchor="center", foreground=INK, dropdown=False):
        element = style_name.rsplit(".", 1)[0] + (".choice" if dropdown else ".surface")
        size = 2 * radius + 4
        keys = tuple(states)
        backdrop = DROP_SURFACE if style_name == "Mika.Drop.TButton" else SURFACE
        for key, (fill, outline) in states.items():
            image = Image.new("RGB", (size * 3, size * 3), visible(backdrop))
            draw = ImageDraw.Draw(image)
            draw.rounded_rectangle(
                (0, 0, size * 3 - 1, size * 3 - 1), radius=radius * 3,
                fill=visible(fill), outline=visible(outline), width=3,
            )
            image = image.resize((size, size), Image.Resampling.LANCZOS)
            handle = (element, key)
            if handle in self.images:
                self.images[handle].paste(image)
            else:
                self.images[handle] = ImageTk.PhotoImage(image, master=self.root)
        if element not in self.style.element_names():
            alternatives = [(*state.split(), self.images[(element, state)]) for state in keys if state]
            self.style.element_create(
                element, "image", self.images[(element, "")], *alternatives,
                border=radius + 1, padding=0, sticky="nsew",
            )
            if dropdown:
                self.style.layout(style_name, [(element, {"sticky": "nsew", "children": [
                    ("Combobox.downarrow", {"side": "right", "sticky": "e"}),
                    ("Combobox.padding", {"sticky": "nsew", "children": [
                        ("Combobox.textarea", {"sticky": "nsew"}),
                    ]}),
                ]})])
            else:
                self.style.layout(style_name, [(element, {"sticky": "nsew", "children": [
                    ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]})
                ]})])
        self.style.configure(style_name, foreground=visible(foreground), anchor=anchor, padding=padding)
        self.style.map(style_name, foreground=[("disabled", visible(MUTED))])

    def apply(self, theme):
        for style, fill, over, border, radius, padding, anchor, color in (
            ("Mika.TButton", SURFACE, theme.tint, SURFACE, 10, (11, 6), "center", INK),
            ("Mika.Primary.TButton", theme.accent, theme.hover, theme.accent, 22, (24, 12), "center", theme.on_accent),
            ("Mika.Drop.TButton", DROP_SURFACE, DROP_SURFACE, DROP_SURFACE, CONTROL_RADIUS, (16, 8), "center", INK),
            ("Mika.Output.TButton", SURFACE, theme.tint, LINE, CONTROL_RADIUS, (16, 9), "w", INK),
            ("Mika.File.TButton", SURFACE, theme.tint, SURFACE, 6, (5, 4), "w", INK),
            ("Mika.More.TButton", SURFACE, theme.tint, SURFACE, 10, (8, 5), "center", MUTED),
            ("Mika.Link.TButton", SURFACE, theme.tint, SURFACE, 8, (6, 4), "center", theme.accent),
        ):
            focus = theme.highlight if style == "Mika.Primary.TButton" else theme.accent
            self._surface(style, {
                "": (fill, border), "disabled": (DROP_SURFACE if style == "Mika.Primary.TButton" else fill, LINE if style == "Mika.Primary.TButton" else border),
                "focus": (fill, focus), "active": (over, border),
            }, radius=radius, padding=padding, anchor=anchor, foreground=color)
        self.style.configure("Mika.Drop.TButton", justify="center", font=("TkDefaultFont", BODY_SIZE))
        self.style.configure("Mika.Primary.TButton", font=("TkDefaultFont", BODY_SIZE, "bold"))

        self._surface("Mika.TCombobox", {"": (SURFACE, LINE), "focus": (SURFACE, theme.accent),
                                        "disabled": (DROP_SURFACE, LINE)}, dropdown=True)
        self.style.configure(
            "Mika.TCombobox", padding=(6, 4), arrowsize=11,
            background=visible(SURFACE), foreground=visible(INK), fieldbackground=visible(SURFACE),
            bordercolor=visible(LINE), arrowcolor=visible(MUTED), relief="flat",
        )
        self.style.map(
            "Mika.TCombobox",
            fieldbackground=[("readonly", visible(SURFACE)), ("disabled", visible(DROP_SURFACE))],
            bordercolor=[("focus", visible(theme.accent))],
            foreground=[("disabled", visible(MUTED)), ("readonly", visible(INK))],
            selectbackground=[("readonly", visible(theme.highlight))], selectforeground=[("readonly", visible(INK))],
        )
        for style in ("Mika.TCheckbutton", "Mika.TRadiobutton"):
            self.style.configure(style, background=visible(SURFACE),
                                 foreground=visible(INK), focuscolor=visible(theme.accent))
            self.style.map(style, background=[("active", visible(theme.tint))],
                           foreground=[("disabled", visible(MUTED))])
        self.style.configure("TEntry", fieldbackground=visible(DROP_SURFACE),
                             foreground=visible(INK), insertcolor=visible(INK), bordercolor=visible(LINE))
        self.style.configure("Vertical.TScrollbar", background=visible(LINE), troughcolor=visible(SURFACE),
                             bordercolor=visible(SURFACE), arrowcolor=visible(MUTED))
        self.root.option_add("*TCombobox*Listbox.background", visible(SURFACE))
        self.root.option_add("*TCombobox*Listbox.foreground", visible(INK))
        self.root.option_add("*TCombobox*Listbox.selectBackground", visible(theme.highlight))
        self.root.option_add("*TCombobox*Listbox.selectForeground", visible(INK))
