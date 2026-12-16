from tkinter import filedialog, ttk

import customtkinter as ctk

from ui.theme import button, label


class OutputOptions(ctk.CTkToplevel):
    def __init__(self, root, *, theme, name, show_name, close, tools=()):
        super().__init__(root, fg_color=theme.background)
        self.title("转换选项")
        self.transient(root)
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", close)
        self.bind("<Escape>", lambda event: close())
        panel = ctk.CTkFrame(self, fg_color="transparent")
        panel.pack(fill="both", padx=18, pady=15)
        panel.grid_columnconfigure(0, weight=1)

        row = 0
        if show_name:
            label(panel, "输出文件名（可选）").grid(row=row, column=0, sticky="w", pady=(8, 0))
            ttk.Entry(panel, textvariable=name).grid(row=row + 1, column=0, columnspan=2, sticky="ew")
            row += 2
        for caption, invoke in tools:
            button(panel, caption, invoke).grid(row=row, column=0, columnspan=2, sticky="w", pady=(7, 0))
            row += 1
        done = button(panel, "完成", close, primary=True)
        done.grid(row=row, column=1, sticky="e", pady=(12, 0))
        self.initial_focus = panel.tk_focusNext()


class AdjustmentDialog(ctk.CTkToplevel):
    def __init__(self, parent, *, theme, title, rows, done, help_text="", confirm="完成"):
        super().__init__(parent, fg_color=theme.background)
        self.title(title)
        self.transient(parent)
        self.resizable(False, False)
        panel = ctk.CTkFrame(self, fg_color="transparent")
        panel.pack(padx=18, pady=14, fill="both")
        panel.grid_columnconfigure(1, weight=1)
        index = 0
        if help_text:
            label(panel, help_text, muted=True).grid(row=index, column=0, columnspan=2, sticky="w", pady=(0, 8))
            index += 1
        for title, variable, kind in rows:
            if kind == "check":
                field = ttk.Checkbutton(panel, text=title, variable=variable, style="Mika.TCheckbutton")
                field.grid(row=index, column=0, columnspan=2, sticky="w", pady=4)
            else:
                label(panel, title).grid(row=index, column=0, sticky="w", padx=(0, 12), pady=4)
                field = ttk.Entry(panel, textvariable=variable, width=27)
                field.grid(row=index, column=1, sticky="ew", pady=4)
                if kind == "file":
                    button(panel, "选择…", lambda value=variable: self._browse_subtitles(value)).grid(
                        row=index, column=2, padx=(6, 0),
                    )
            index += 1
        button(panel, confirm, lambda: done(self), primary=True).grid(
            row=index, column=0, columnspan=3, sticky="e", pady=(10, 0),
        )

    def _browse_subtitles(self, value):
        path = filedialog.askopenfilename(parent=self, title="选择字幕", filetypes=[("字幕", "*.srt *.ass *.ssa")])
        if path:
            value.set(path)
