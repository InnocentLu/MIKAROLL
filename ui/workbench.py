from math import cos, pi
from pathlib import Path
import sys
from time import monotonic
import tkinter as tk
from tkinter import font, ttk

import customtkinter as ctk

from ui.mascot import MascotManager
from ui.theme import (
    BODY_SIZE, CAPTION_SIZE, DROP_BORDER, DROP_RADIUS, DROP_SURFACE, INK, LINE,
    STATUS_COLOR, SURFACE, button, label, visible,
)


class ImportPanel(ctk.CTkFrame):
    def __init__(self, parent, *, drop_available, choose):
        super().__init__(parent, fg_color=DROP_SURFACE, corner_radius=DROP_RADIUS, border_width=1, border_color=DROP_BORDER)
        self.drop_available = drop_available
        self.control = button(self, "", choose, variant="Drop")
        self.control.pack(fill="both", expand=True, padx=8, pady=8)
        self.pack_propagate(False)
        self.theme = None
        self.empty = True
        self.dragging = False
        self.reduced = False
        self.animation = None
        self.started = 0.0
        self.bind("<Button-1>", lambda event: self.control.invoke())
        tk.Misc.bind(self, "<Destroy>", self._destroy, add="+")
        self.set_state(empty=True, running=False, reduced=False)

    def set_theme(self, theme):
        self.theme = theme
        self._update_border()

    def set_state(self, *, empty, running, reduced):
        if self.empty != empty or not self.control.cget("text"):
            self.configure(height=184 if empty else 64)
            if self.drop_available:
                caption = "＋  导入文件或文件夹\n拖到这里也可以" if empty else "＋  导入更多文件"
            else:
                caption = "点击导入文件或文件夹" if empty else "导入更多文件"
            self.control.configure(text=caption)
        self.empty = empty
        self.reduced = reduced
        self.control.configure(state="disabled" if running else "normal")
        self._sync_animation()

    def set_dragging(self, active):
        self.dragging = bool(active)
        self._sync_animation()

    def _sync_animation(self):
        should_animate = (
            self.theme is not None and self.empty and self.drop_available and not self.reduced
            and not self.dragging and not self.control.instate(("disabled",))
        )
        if should_animate:
            if self.animation is None:
                self.started = monotonic()
                self._tick()
        else:
            if self.animation is not None:
                self.after_cancel(self.animation)
                self.animation = None
            self._update_border()

    def _update_border(self):
        self.configure(
            border_color=self.theme.accent if self.dragging and self.theme else DROP_BORDER,
            border_width=2 if self.dragging else 1,
        )

    def _tick(self):
        fraction = .18 * (1 - cos((monotonic() - self.started) * 2 * pi / 3.2)) / 2
        base, accent = (tuple(bytes.fromhex(visible(color)[1:])) for color in (DROP_BORDER, self.theme.accent))
        border = "#" + "".join(f"{round(a + (b-a) * fraction):02x}" for a, b in zip(base, accent))
        self.configure(border_color=border)
        self.animation = self.after(75, self._tick)

    def _destroy(self, event):
        if event.widget is self and self.animation is not None:
            self.after_cancel(self.animation)
            self.animation = None


class OutputChooser(ctk.CTkFrame):
    def __init__(self, parent, *, choose):
        super().__init__(parent, fg_color="transparent")
        self.grid_columnconfigure(1, weight=1)
        self.caption = label(self, "输出位置", size=BODY_SIZE, muted=True)
        self.caption.grid(row=0, column=0, padx=(0, 16))
        self.control = button(self, "源文件同目录", choose, variant="Output")
        self.control.grid(row=0, column=1, sticky="ew")

    def set_location(self, directory):
        if directory:
            value = Path(directory).name or directory
            if len(value) > 25:
                value = value[:23] + "…"
        else:
            value = "源文件同目录"
        self.control.configure(text=f"{value}  ▾")


class FileRow(ctk.CTkFrame):
    def __init__(self, parent, path, *, select, change_format, actions, open_result, focus, choices):
        super().__init__(parent, fg_color=SURFACE, corner_radius=0)
        self.path = path
        self.choices = choices
        self.grid_columnconfigure(0, weight=1)
        self.name = button(self, path.name, select, variant="File")
        self.name.grid(row=0, column=0, sticky="ew", pady=(8, 0))
        self.format = ttk.Combobox(
            self, values=tuple(choices), width=10, state="readonly", style="Mika.TCombobox",
        )
        self.format.bind("<<ComboboxSelected>>", lambda event: change_format(self.choices[self.format.get()]))
        self.format.grid(row=0, column=1, sticky="e", padx=(8, 8), pady=(8, 0))
        self.result = button(self, "打开", open_result, variant="Link")
        self.result.grid(row=0, column=2, sticky="e", pady=(8, 0))
        self.result.grid_remove()
        self.has_result = False
        self.more = button(self, "⋯", lambda: actions(self.more), variant="More", width=2)
        self.more.grid(row=0, column=3, sticky="e", pady=(8, 0))
        self.summary = label(self, "", size=CAPTION_SIZE, muted=True, anchor="w", height=17)
        self.summary.grid(row=1, column=0, columnspan=4, sticky="ew", padx=5, pady=(0, 3))
        self.separator = ctk.CTkFrame(self, fg_color=LINE, height=1, corner_radius=0)
        self.separator.grid(row=2, column=0, columnspan=4, sticky="ew", pady=(4, 0))
        self.summary_text = ""
        self.default_font = font.nametofont("TkDefaultFont", root=self)
        self.small_font = font.Font(root=self, family=self.default_font.actual("family"), size=CAPTION_SIZE)
        self.bind("<Configure>", self._fit_text)
        for control in (self.name, self.format, self.result, self.more):
            control.bind("<FocusIn>", lambda event: focus(), add="+")

    @staticmethod
    def _shorten(text, width, style):
        if style.measure(text) <= width:
            return text
        low, high = 0, len(text)
        while low < high:
            mid = (low + high + 1) // 2
            if style.measure(text[:mid] + "…") <= width:
                low = mid
            else:
                high = mid - 1
        return text[:low] + "…"

    @classmethod
    def _shorten_filename(cls, path, width, style):
        name, suffix = path.name, path.suffix
        if style.measure(name) <= width:
            return name
        if width < style.measure("…"):
            return ""
        if not suffix or style.measure("…" + suffix) > width:
            return cls._shorten(name, width, style)
        stem = name[:-len(suffix)]

        def shorten(keep):
            tail = keep // 2
            return stem[:keep - tail] + "…" + (stem[-tail:] if tail else "") + suffix

        low, high = 0, len(stem)
        while low < high:
            mid = (low + high + 1) // 2
            if style.measure(shorten(mid)) <= width:
                low = mid
            else:
                high = mid - 1
        return shorten(low)

    def _fit_text(self, event=None):
        reserved = self.format.winfo_reqwidth() + self.more.winfo_reqwidth() + 24
        if self.has_result:
            reserved += self.result.winfo_reqwidth()
        width = self.winfo_width()
        if width > 1:
            self.name.configure(text=self._shorten_filename(self.path, width - reserved, self.default_font))
        self.summary.configure(text=self._shorten(self.summary_text, max(0, width - 16), self.small_font))

    def set_state(self, *, target, detail, kind, has_result):
        self.format.set(target)
        self.summary_text = detail
        self.summary.configure(text_color=STATUS_COLOR[kind])
        self.has_result = has_result
        if has_result:
            self.result.grid()
        else:
            self.result.grid_remove()
        if detail:
            self.summary.grid()
        else:
            self.summary.grid_remove()
        self._fit_text()

    def sync_popup_colors(self, theme):
        listbox = f"{self.format}.popdown.f.l"
        if self.format.tk.call("winfo", "exists", listbox):
            self.format.tk.call(listbox, "configure",
                                "-background", visible(SURFACE), "-foreground", visible(INK),
                                "-selectbackground", visible(theme.highlight), "-selectforeground", visible(INK))

    def set_running(self, running):
        self.format.configure(state="disabled" if running or not self.choices else "readonly")

    def set_formats(self, choices):
        self.choices = choices
        self.format.configure(values=tuple(choices))


class QueuePanel(ctk.CTkFrame):
    def __init__(self, parent, *, selection_changed):
        super().__init__(parent, fg_color=SURFACE, corner_radius=0)
        self.selection_changed = selection_changed
        self.rows = {}
        self.selected = set()
        self.anchor = None
        self.theme = None
        self.canvas = tk.Canvas(self, bg=visible(SURFACE), borderwidth=0, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.content = ctk.CTkFrame(self.canvas, fg_color=SURFACE, corner_radius=0)
        self.region = self.canvas.create_window((0, 0), window=self.content, anchor="nw")
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview, takefocus=False)
        self.canvas.configure(yscrollcommand=self._scroll_position)
        self.content.bind("<Configure>", self._content_resized)
        self.canvas.bind("<Configure>", lambda event: self.canvas.itemconfigure(self.region, width=event.width - 8))
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.winfo_toplevel().bind(sequence, self._wheel, add="+")

    def set_theme(self, theme):
        self.theme = theme
        self.canvas.configure(background=visible(SURFACE))
        for row in self.rows.values():
            row.sync_popup_colors(theme)
        self._paint_selection()

    def _paint_selection(self):
        accent = self.theme.highlight if self.theme else LINE
        for key, row in self.rows.items():
            row.separator.configure(fg_color=accent if key in self.selected else LINE)

    def _scroll_position(self, first, last):
        self.scrollbar.set(first, last)
        if float(first) <= 0 and float(last) >= 1:
            self.scrollbar.place_forget()
        else:
            self.scrollbar.place(relx=1, rely=0, relheight=1, width=8, anchor="ne")

    def _content_resized(self, event=None):
        bounds = self.canvas.bbox(self.region)
        if bounds:
            self.canvas.configure(scrollregion=bounds)

    def _wheel(self, event):
        if not str(event.widget).startswith(str(self) + ".") or not self.scrollbar.winfo_ismapped():
            return
        if event.num in (4, 5):
            units = -1 if event.num == 4 else 1
        elif not event.delta:
            return
        elif sys.platform == "darwin":
            units = -max(-3, min(3, event.delta))
        else:
            units = -event.delta // 120
        self.canvas.yview_scroll(units, "units")
        return "break"

    def _see(self, key):
        row = self.rows[key]
        height = self.content.winfo_height()
        if height <= self.canvas.winfo_height():
            return
        first, last = self.canvas.yview()
        top, bottom = row.winfo_y(), row.winfo_y() + row.winfo_height()
        if top < first * height:
            self.canvas.yview_moveto(top / height)
        elif bottom > last * height:
            self.canvas.yview_moveto((bottom - self.canvas.winfo_height()) / height)

    def add_row(self, key, path, *, formats, change_format, actions, open_result):
        row = FileRow(
            self.content, path, select=lambda: self.select(key), change_format=change_format,
            actions=actions, open_result=open_result, focus=lambda: self._see(key), choices=formats,
        )
        row.pack(fill="x", expand=True)
        self.rows[key] = row
        modifier = "Command" if sys.platform == "darwin" else "Control"
        row.name.bind(f"<{modifier}-Button-1>", lambda event: self._click_modified(key, "toggle"))
        row.name.bind("<Shift-Button-1>", lambda event: self._click_modified(key, "range"))
        return row

    def _click_modified(self, key, mode):
        self.select(key, mode=mode)
        self.rows[key].name.focus_set()
        return "break"

    def select(self, key, *, mode="single", notify=True):
        if mode == "range" and self.anchor in self.rows:
            ids = tuple(self.rows)
            start, end = sorted((ids.index(self.anchor), ids.index(key)))
            self.selected = set(ids[start:end + 1])
        elif mode == "toggle":
            self.selected.symmetric_difference_update((key,))
            self.anchor = key
        else:
            self.selected = {key}
            self.anchor = key
        self._paint_selection()
        if notify:
            self.selection_changed()

    def select_all(self):
        self.selected = set(self.rows)
        self._paint_selection()
        self.selection_changed()

    def selection(self):
        return tuple(key for key in self.rows if key in self.selected)

    def remove(self, key):
        self.selected.discard(key)
        self.rows.pop(key).destroy()


class ActivityPanel(ctk.CTkFrame):
    def __init__(self, parent, *, resource_path, start, stop, open_result):
        super().__init__(parent, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.stage = ctk.CTkFrame(self, fg_color="transparent")
        self.stage.grid(row=0, column=0, sticky="nsew", pady=(0, 8))
        self.mascot = MascotManager(self.stage, resource_path)

        feedback = ctk.CTkFrame(self, fg_color="transparent")
        feedback.grid(row=1, column=0, sticky="ew", pady=(0, 1))
        feedback.grid_columnconfigure(0, weight=1)
        self.notice = label(feedback, "", size=CAPTION_SIZE, muted=True, anchor="center", justify="center", height=24)
        self.notice.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        feedback.bind("<Configure>", lambda event: self.notice.configure(wraplength=max(150, event.width)))
        self.progress = ctk.CTkProgressBar(feedback, height=4, corner_radius=2)
        self.progress.set(0)
        self.progress.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        self.progress.grid_remove()
        self.open_result = button(feedback, "打开输出位置", open_result)
        self.open_result.grid(row=2, column=0, sticky="e", padx=(0, 6))
        self.open_result.grid_remove()
        self.stop = button(feedback, "停止", stop)
        self.stop.grid(row=2, column=0, sticky="e", padx=(0, 6))
        self.stop.grid_remove()
        self.start = button(feedback, "开始转换", start, primary=True, width=12)
        self.start.grid(row=2, column=1)

    def set_theme(self, theme):
        self.progress.configure(fg_color=LINE, progress_color=theme.accent)
        self.mascot.sync_background()

    def set_notice(self, message, kind):
        self.notice.configure(text=message, text_color=STATUS_COLOR[kind])

    def set_running(self, *, running, stopping, has_result):
        if running:
            self.stop.grid()
            self.stop.configure(state="disabled" if stopping else "normal")
            self.progress.grid()
        else:
            self.stop.grid_remove()
            self.progress.grid_remove()
        if not running and has_result:
            self.open_result.grid()
        else:
            self.open_result.grid_remove()
