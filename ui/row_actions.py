from time import monotonic
import tkinter as tk
from tkinter import ttk

import customtkinter as ctk

from ui.theme import LINE, MUTED, POPOVER_RADIUS, SURFACE, button, visible


OPTION_TITLES = {
    "contents": "添加可点击目录",
    "page_numbers": "显示底部页码",
}
ACTION_TITLES = (
    "重试此文件", "复制错误", "查看详情…", "在文件夹中显示", "移除此文件",
)


def _bounds(widget):
    x, y = widget.winfo_rootx(), widget.winfo_rooty()
    return x, y, x + widget.winfo_width(), y + widget.winfo_height()


def _contains(bounds, point):
    left, top, right, bottom = bounds
    x, y = point
    return left <= x <= right and top <= y <= bottom


def _hover_contains(anchor, panel, point):
    if _contains(anchor, point) or _contains(panel, point):
        return True
    left, right = max(anchor[0], panel[0]), min(anchor[2], panel[2])
    upper, lower = sorted((anchor, panel), key=lambda bounds: bounds[1])
    return _contains((left, upper[3], right, lower[1]), point)


def _popup_position(anchor, root, width, height, gap=5, margin=8):
    left, top, right, bottom = root
    x = max(left + margin, min(anchor[2] - width, right - width - margin))
    below = anchor[3] + gap
    above = anchor[1] - height - gap
    if below + height <= bottom - margin:
        return x, below
    if above >= top + margin:
        return x, above
    if anchor[2] + gap + width <= right - margin:
        x = anchor[2] + gap
    return x, max(top + margin, min(anchor[1], bottom - height - margin))


class RowActionsPopover(ctk.CTkFrame):
    """One non-modal popover anchored to the active row's More button."""

    def __init__(self, root, viewport, toggle):
        super().__init__(root, fg_color=SURFACE, corner_radius=POPOVER_RADIUS, border_color=LINE, border_width=1)
        self.root = root
        self.viewport = viewport
        self.toggle = toggle
        self.key = self.anchor = None
        self.timer = self.outside_since = None
        self.last_pointer = None
        self.tracking_pointer = False
        self.position = None
        self.keep_origin = False
        self.commands = {}

        content = ctk.CTkFrame(self, fg_color=SURFACE, corner_radius=0)
        content.pack(fill="both", expand=True, padx=9, pady=8)
        content.grid_columnconfigure(0, weight=1)
        self.checks, self.reasons, self.values = {}, {}, {}
        for row, (name, title) in enumerate(OPTION_TITLES.items()):
            value = self.values[name] = tk.BooleanVar(self)
            check = self.checks[name] = ttk.Checkbutton(
                content, text=title, variable=value, style="Mika.TCheckbutton",
                command=lambda option=name: self._toggle(option),
            )
            check.grid(row=2 * row, column=0, sticky="ew", padx=4, pady=3)
            reason = self.reasons[name] = tk.Label(
                content, bg=visible(SURFACE), fg=visible(MUTED), font=("TkDefaultFont", 11),
                anchor="w", justify="left", wraplength=238,
            )
            reason.grid(row=2 * row + 1, column=0, sticky="ew", padx=(22, 6), pady=(0, 3))
            reason.grid_remove()

        divider = ctk.CTkFrame(content, fg_color=LINE, height=1, corner_radius=0)
        divider.grid(row=4, column=0, sticky="ew", pady=(5, 4))
        self.actions = {}
        for row, title in enumerate(ACTION_TITLES, 5):
            control = self.actions[title] = button(
                content, title, lambda name=title: self._run_action(name), variant="File",
            )
            control.grid(row=row, column=0, sticky="ew", padx=1, pady=1)
            control.grid_remove()

        root.bind("<ButtonPress>", self._outside_click, add="+")
        root.bind("<Escape>", self._escape, add="+")
        root.bind("<FocusOut>", self._focus_out, add="+")
        root.bind("<Deactivate>", self._deactivate, add="+")

    def sync_theme(self):
        for reason in self.reasons.values():
            reason.configure(bg=visible(SURFACE), fg=visible(MUTED))

    def show(self, key, anchor):
        if self.key == key and self.anchor is anchor:
            return
        self.close()
        self.key, self.anchor = key, anchor
        self.last_pointer = self.root.winfo_pointerxy()
        self.tracking_pointer = _contains(_bounds(anchor), self.last_pointer)
        self.timer = self.after_idle(self._open)

    def sync(self, values, reasons, commands):
        if self.key is None:
            return
        for name, check in self.checks.items():
            reason = reasons[name]
            self.values[name].set(values[name] and not reason)
            check.state(["disabled" if reason else "!disabled"])
            label = self.reasons[name]
            label.configure(text=reason)
            if reason:
                label.grid()
            else:
                label.grid_remove()
        self.commands = commands
        for title, control in self.actions.items():
            if title in commands:
                control.grid()
            else:
                control.grid_remove()

    def close(self, *, restore_focus=False):
        anchor = self.anchor
        self.key = self.anchor = None
        if self.timer is not None:
            self.after_cancel(self.timer)
        self.timer = self.outside_since = self.position = None
        self.keep_origin = False
        self.commands = {}
        self.place_forget()
        if restore_focus and anchor is not None and anchor.winfo_exists() and anchor.winfo_viewable():
            anchor.focus_set()

    def _open(self):
        self._monitor()
        if self.key is None:
            return
        available = [check for check in self.checks.values() if not check.instate(["disabled"])]
        if not available:
            available = [self.actions[title] for title in self.commands]
        if available:
            available[0].focus_set()

    def _monitor(self):
        self.timer = None
        anchor = self.anchor
        if anchor is None:
            return
        if not anchor.winfo_exists() or not anchor.winfo_viewable():
            self.close()
            return
        anchor_box = _bounds(anchor)
        view = _bounds(self.viewport)
        if not (anchor_box[0] < view[2] and anchor_box[2] > view[0]
                and anchor_box[1] < view[3] and anchor_box[3] > view[1]):
            self.close()
            return
        root_box = _bounds(self.root)
        width = min(286, self.root.winfo_width() - 16)
        # Hiding a result action during a toggle must not move an upward popup
        # away from the stationary pointer.
        previous_height = self.position[3] if self.position else 0
        height = min(max(self.winfo_reqheight(), previous_height), self.root.winfo_height() - 16)
        x, y = _popup_position(anchor_box, root_box, width, height)
        position = x - root_box[0], y - root_box[1], width, height
        if self.keep_origin and self.position is not None:
            old_x, old_y, old_width, old_height = self.position
            if (width, height) == (old_width, old_height) and position[0] == old_x and abs(position[1] - old_y) <= 28:
                position = self.position
                x, y = root_box[0] + old_x, root_box[1] + old_y
            else:
                self.keep_origin = False
        if position != self.position:
            # Tk reports all the measured positions in physical screen pixels.
            tk.Place.place_configure(self, x=position[0], y=position[1], width=width, height=height)
            self.lift()
            self.position = position
        pointer = self.root.winfo_pointerxy()
        if _hover_contains(anchor_box, (x, y, x + width, y + height), pointer):
            self.tracking_pointer = True
            self.outside_since = None
        elif self.tracking_pointer or pointer != self.last_pointer:
            self.tracking_pointer = True
            if self.outside_since is None:
                self.outside_since = monotonic()
            elif monotonic() - self.outside_since >= .16:
                self.close()
                return
        self.last_pointer = pointer
        self.timer = self.after(32, self._monitor)

    def _toggle(self, option):
        if self.key is not None:
            # Changing settings on a finished row can shrink its summary and
            # shift the clipped canvas, even while the pointer is stationary.
            self.keep_origin = True
            self.toggle(self.key, option, self.values[option].get())

    def _run_action(self, title):
        command = self.commands.get(title)
        self.close(restore_focus=True)
        if command:
            command()

    def _outside_click(self, event):
        if self.key is not None and event.widget is not self.anchor:
            if not str(event.widget).startswith(str(self) + ".") and event.widget is not self:
                self.close()

    def _escape(self, _event):
        if self.key is not None:
            self.close(restore_focus=True)
            return "break"

    def _focus_out(self, _event):
        if self.key is not None:
            self.after_idle(self._check_focus)

    def _check_focus(self):
        if self.key is not None:
            focused = self.root.focus_get()
            if focused is None or focused.winfo_toplevel() is not self.root:
                self.close()

    def _deactivate(self, event):
        if self.key is not None and event.widget is self.root:
            self.close()
