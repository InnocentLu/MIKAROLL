import json
import os
import plistlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from enum import Enum
import math
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import customtkinter as ctk

from engines.converter import convert_file, convert_pdf_pages
from engines.detection import detect_format
from engines.formats import (
    IMAGE_INPUTS, MARKDOWN, PRESENTATIONS, VIDEO_INPUTS, VIDEO_TARGETS,
    format_label, is_package, recommended_format, target_formats,
)
from engines.markdown_engine import MarkdownStructure, inspect_markdown, source_stamp
from engines.pdf_options import PdfCapabilities, PdfOptions, pdf_capabilities
from engines.settings import ImageSettings, VideoSettings
from ui.dialogs import AdjustmentDialog, OutputOptions
from ui.messages import failure_message
from ui.row_actions import RowActionsPopover
from ui.theme import (
    DEFAULT_THEME, INK, SECTION_GAP, SURFACE, THEMES, TITLE_SIZE, WINDOW_PADDING,
    WorkbenchStyle, button, label, palette_preview,
)
from ui.workbench import ActivityPanel, ImportPanel, OutputChooser, QueuePanel
from utils.helpers import ConversionCancelled


if getattr(sys, "frozen", False):
    packed_browsers = Path(sys._MEIPASS) / "ms-playwright"
    if packed_browsers.is_dir():
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(packed_browsers))


def get_resource_path(relative_path):
    return str(Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / relative_path)


def test_version():
    if not getattr(sys, "frozen", False) or sys.platform != "darwin":
        return None
    info_path = Path(sys.executable).parent.parent / "Info.plist"
    try:
        with info_path.open("rb") as stream:
            info = plistlib.load(stream)
        if info.get("CFBundleIdentifier", "").startswith("com.innocentlu.mikaroll.test"):
            return info.get("CFBundleShortVersionString")
    except (OSError, ValueError, plistlib.InvalidFileException):
        pass
    return None


def get_config_path():
    if not getattr(sys, "frozen", False):
        override = os.environ.get("MIKAROLL_CONFIG_PATH")
        return Path(override).expanduser().absolute() if override else Path(__file__).resolve().with_name("config.json")
    if sys.platform == "darwin":
        version = test_version()
        name = f"MikaRoll {version} Test" if version else "MikaRoll"
        return Path.home() / "Library" / "Application Support" / name / "config.json"
    return Path(os.environ.get("APPDATA", Path.home())) / "MikaRoll" / "config.json"


def load_config():
    path = get_config_path()
    if not path.exists() and getattr(sys, "frozen", False):
        path = Path(sys.executable).with_name("config.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(key, value):
    path = get_config_path()
    config = load_config()
    config[key] = value
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
except ImportError:
    class CTk_DnD(ctk.CTk):
        drop_available = False
else:
    class CTk_DnD(ctk.CTk, TkinterDnD.DnDWrapper):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            try:
                TkinterDnD._require(self)
            except (RuntimeError, tk.TclError):
                self.drop_available = False
            else:
                self.drop_available = True


def system_reduced_motion():
    if sys.platform != "darwin":
        return False
    try:
        preference = subprocess.run(
            ["/usr/bin/defaults", "read", "com.apple.universalaccess", "reduceMotion"],
            capture_output=True, text=True, timeout=.4,
        )
        return preference.stdout.strip().casefold() in {"1", "true", "yes"}
    except (OSError, subprocess.TimeoutExpired):
        return False


class TaskState(Enum):
    READY = "待转换"
    RUNNING = "转换中"
    DONE = "已完成"
    FAILED = "失败"
    CANCELLED = "已取消"


@dataclass
class ConversionTask:
    path: Path
    target: str
    source_type: str
    detection_note: str = ""
    state: TaskState = TaskState.READY
    result: Path | None = None
    detail: str = ""
    pdf_options: PdfOptions = PdfOptions()
    source_version: tuple | None = None
    structure: MarkdownStructure | None = None
    scan_error: str = ""


@dataclass(frozen=True)
class ConversionJob:
    key: str
    source: Path
    target: str
    folder: Path
    pdf_options: PdfOptions | None


def inspect_source(path, source_type, changed):
    detected = detect_format(path) if changed else None
    actual = detected.extension if detected is not None else source_type
    structure = None
    problem = ""
    if actual in MARKDOWN:
        try:
            structure = inspect_markdown(path)
        except UnicodeError:
            problem = "无法读取 UTF-8 文档标题"
        except (OSError, ValueError, RuntimeError):
            problem = "无法检查文档标题"
    return detected, structure, problem


class UniversalConverterApp:
    def __init__(self, root):
        self.root = root
        version = test_version()
        root.title(f"MikaRoll {version} 测试版" if version else "MikaRoll")
        root.geometry("1040x650")
        root.minsize(720, 510)

        self.tasks = {}
        self.source_reader = ThreadPoolExecutor(max_workers=2, thread_name_prefix="source-check")
        self.source_checks = {}
        self.source_timer = None
        self.events = Queue()
        self.stop_requested = threading.Event()
        self.is_running = False
        self.run_ids = ()
        self.appearance_dialog = None
        self.options_dialog = None
        self.tool_output = None

        saved = load_config()
        self.theme = saved.get("theme", DEFAULT_THEME)
        if self.theme not in THEMES:
            self.theme = DEFAULT_THEME
        modes = ("源文件同目录", "指定文件夹")
        mode = saved.get("output_mode", modes[0])
        self.output_mode = tk.StringVar(value=mode if mode in modes else modes[0])
        self.output_path_var = tk.StringVar(value=saved.get("output_directory", ""))
        self.name_var = tk.StringVar()
        self.image_width = tk.StringVar()
        self.image_quality = tk.StringVar(value="90")
        self.strip_exif = tk.BooleanVar()
        self.video_width = tk.StringVar()
        self.video_crf = tk.StringVar()
        self.gif_start = tk.StringVar()
        self.gif_duration = tk.StringVar()
        self.subtitles = tk.StringVar()
        default_motion = saved.get("reduce_motion")
        self.reduced_motion = tk.BooleanVar(value=system_reduced_motion() if default_motion is None else default_motion)

        self.appearance_mode = tk.StringVar(value=saved.get("appearance_mode", "light"))
        if self.appearance_mode.get() not in ("light", "dark", "system"):
            self.appearance_mode.set("light")
        ctk.set_appearance_mode(self.appearance_mode.get())
        self.styles = WorkbenchStyle(root)
        root.grid_columnconfigure(0, weight=1)
        root.grid_rowconfigure(1, weight=1)

        header = ctk.CTkFrame(root, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=WINDOW_PADDING, pady=(24, 24))
        label(header, "MikaRoll", size=TITLE_SIZE, bold=True).pack(side="left")
        self.advanced_button = button(header, "高级选项  ▾", self.show_advanced)
        self.advanced_button.pack(side="right")

        body = ctk.CTkFrame(root, fg_color="transparent")
        body.grid(row=1, column=0, sticky="nsew", padx=WINDOW_PADDING, pady=(0, 32))
        body.grid_columnconfigure(0, weight=3, minsize=365, uniform="workbench")
        body.grid_columnconfigure(1, weight=2, minsize=230, uniform="workbench")
        body.grid_rowconfigure(0, weight=1)

        files = ctk.CTkFrame(body, fg_color="transparent")
        files.grid(row=0, column=0, sticky="nsew", padx=(0, SECTION_GAP))
        files.grid_columnconfigure(0, weight=1)
        files.grid_rowconfigure(1, weight=1)
        self.import_panel = ImportPanel(files, drop_available=root.drop_available, choose=self.show_import)
        self.import_panel.grid(row=0, column=0, sticky="ew")
        self.queue_panel = QueuePanel(files, selection_changed=self.update_selection)
        self.queue_panel.grid(row=1, column=0, sticky="nsew", pady=(8, 16))
        self.output = OutputChooser(files, choose=self.show_output_locations)
        self.output.grid(row=2, column=0, sticky="ew")

        self.activity = ActivityPanel(
            body, resource_path=get_resource_path, start=self.start_conversion, stop=self.request_stop,
            open_result=self.open_output,
        )
        self.activity.grid(row=0, column=1, sticky="nsew")

        self.menu = tk.Menu(root, tearoff=False)
        self.format_menu = tk.Menu(self.menu, tearoff=False)
        self.row_actions = RowActionsPopover(root, self.queue_panel.canvas, self.set_row_pdf_option)
        if root.drop_available:
            for widget in (root, self.import_panel, self.import_panel.control, self.queue_panel.canvas):
                widget.drop_target_register(DND_FILES)
                widget.dnd_bind("<<DropEnter>>", self.on_drop_enter)
                widget.dnd_bind("<<DropLeave>>", lambda event: self.import_panel.set_dragging(False))
                widget.dnd_bind("<<Drop>>", self.on_drop)

        modifier = "Command" if sys.platform == "darwin" else "Control"
        root.bind(f"<{modifier}-a>", self.select_all_from_keyboard)
        root.bind(f"<{modifier}-o>", lambda event: self.show_import())
        root.bind(f"<{modifier}-Return>", lambda event: self.start_conversion())
        root.bind(f"<{modifier}-comma>", lambda event: self.show_advanced())
        root.bind("<Delete>", self.remove_from_keyboard)
        root.bind("<BackSpace>", self.remove_from_keyboard)
        root.bind("<<Paste>>", self.paste_paths)

        self.on_theme_change(self.theme, persist=False)
        ctk.AppearanceModeTracker.add(self._sync_appearance, root)
        root.bind("<Destroy>", self._destroy_appearance, add="+")
        self.update_selection()

    def show_options(self):
        if self.is_running:
            return
        if self.options_dialog is not None:
            self.options_dialog.lift()
            return
        image, video = self._adjustable_targets(self.tasks.values())
        pdfs = [self.tasks[key].path for key in self.queue_panel.selection() if self.tasks[key].source_type == ".pdf"]
        tools = []
        if image:
            tools.append(("图像选项…", self.show_image_settings))
        if video:
            tools.append(("视频与 GIF 选项…", self.show_video_settings))
        if pdfs:
            tools.append(("PDF 工具…", lambda: self.show_pdf_tools(pdfs)))
        if len(self.tasks) != 1 and not tools:
            return
        dialog = OutputOptions(
            self.root, theme=THEMES[self.theme], name=self.name_var, show_name=len(self.tasks) == 1,
            close=self.close_options, tools=tools,
        )
        self.options_dialog = dialog
        self.refresh_controls()
        dialog.wait_visibility()
        dialog.grab_set()
        dialog.initial_focus.focus_set()

    def close_options(self):
        if self.options_dialog is not None:
            self.options_dialog.destroy()
            self.options_dialog = None
            self.root.after_idle(self.advanced_button.focus_force)

    @staticmethod
    def _adjustable_targets(tasks):
        image = video = False
        for task in tasks:
            video |= task.target in VIDEO_TARGETS or (task.source_type in VIDEO_INPUTS and task.target == ".gif")
            image |= task.source_type in IMAGE_INPUTS and task.target not in VIDEO_TARGETS
        return image, video

    def _show_adjustment(self, title, rows, help_text="", start=None):
        parent = self.options_dialog

        def close(dialog):
            dialog.destroy()
            if self.options_dialog is parent and parent.winfo_exists():
                parent.grab_set()
                parent.focus_set()

        def done(dialog):
            if start is None or start(dialog):
                close(dialog)
                if start is not None:
                    self.close_options()

        dialog = AdjustmentDialog(
            parent, theme=THEMES[self.theme], title=title, rows=rows,
            help_text=help_text, confirm="执行" if start else "完成", done=done,
        )
        dialog.protocol("WM_DELETE_WINDOW", lambda: close(dialog))
        dialog.bind("<Escape>", lambda event: close(dialog))
        dialog.wait_visibility()
        dialog.grab_set()
        dialog.focus_set()

    def show_image_settings(self):
        self._show_adjustment("图像选项", (
            ("最大宽度（像素）", self.image_width, "entry"),
            ("画质（1–100）", self.image_quality, "entry"),
            ("移除 EXIF", self.strip_exif, "check"),
        ), "最大宽度留空时保留原尺寸。")

    def show_video_settings(self):
        self._show_adjustment("视频与 GIF", (
            ("最大宽度（像素）", self.video_width, "entry"),
            ("CRF（0–51）", self.video_crf, "entry"),
            ("GIF 起点（秒）", self.gif_start, "entry"),
            ("GIF 时长（秒）", self.gif_duration, "entry"),
            ("字幕文件", self.subtitles, "file"),
        ), "可留空。CRF 适用于 H.264 和 WebM，字幕支持 SRT、ASS、SSA。")

    def show_pdf_tools(self, sources):
        pages = tk.StringVar()
        extract = len(sources) == 1
        self._show_adjustment(
            "提取 PDF 页面" if extract else "合并 PDF",
            (("页码范围", pages, "entry"),) if extract else (),
            "例如 1,3-5" if extract else f"按队列顺序合并选中的 {len(sources)} 个 PDF。",
            start=lambda dialog: self.start_pdf_tool(sources, pages.get().strip(), dialog),
        )

    def _output_folder(self):
        if self.output_mode.get() == "指定文件夹":
            value = self.output_path_var.get().strip()
            if not value or not Path(value).expanduser().is_dir():
                raise ValueError("请选择有效的输出文件夹。")
            folder = Path(value).expanduser()
            save_config("output_directory", str(folder))
            return folder
        return None

    def start_pdf_tool(self, sources, pages, dialog):
        try:
            if len(sources) == 1 and not pages:
                raise ValueError("请输入要提取的页码。")
            folder = self._output_folder() or sources[0].parent
        except ValueError as error:
            messagebox.showerror("PDF 工具", str(error), parent=dialog)
            return False
        self.row_actions.close()
        self.tool_output = None
        self.stop_requested.clear()
        self.is_running = True
        pulse = not self.reduced_motion.get()
        self.activity.progress.configure(mode="indeterminate" if pulse else "determinate")
        if pulse:
            self.activity.progress.start()
        self.activity.mascot.start_doing()
        self.set_notice("正在处理 PDF…")
        self.refresh_controls()
        threading.Thread(target=self.process_pdf_tool, args=(tuple(sources), folder, pages), daemon=True).start()
        self.root.after(60, self.poll_events)
        return True

    def process_pdf_tool(self, sources, folder, pages):
        try:
            result = convert_pdf_pages(sources, folder, selection=pages, stop_event=self.stop_requested)
        except ConversionCancelled:
            self.events.put(("tool_cancelled", "", None))
        except Exception as error:
            self.events.put(("tool_error", "", str(error)))
        else:
            self.events.put(("tool_done", "", result))

    def finish_pdf_tool(self, event, data):
        self.is_running = False
        self.activity.progress.stop()
        self.activity.progress.configure(mode="determinate")
        self.activity.progress.set(1 if event == "tool_done" else 0)
        if event == "tool_done":
            self.tool_output = data
            self.activity.mascot.show_down()
            self.set_notice(f"已生成 {data.name}", "success")
        else:
            self.activity.mascot.show_start()
            self.set_notice("PDF 操作已停止" if event == "tool_cancelled" else data, "warning")
        self.refresh_controls()

    def set_appearance(self, mode, persist=True):
        self.appearance_mode.set(mode)
        ctk.set_appearance_mode(mode)
        if persist:
            save_config("appearance_mode", mode)

    def _sync_appearance(self, _mode):
        self.on_theme_change(self.theme, persist=False)

    def _destroy_appearance(self, event):
        if event.widget is self.root:
            ctk.AppearanceModeTracker.remove(self._sync_appearance)

    def on_theme_change(self, name, persist=True):
        self.theme = name
        if persist:
            save_config("theme", name)
        theme = THEMES[name]
        self.root.configure(fg_color=theme.background)
        self.styles.apply(theme)
        self.import_panel.set_theme(theme)
        self.queue_panel.set_theme(theme)
        self.activity.set_theme(theme)
        self.row_actions.sync_theme()
        if self.appearance_dialog is not None:
            self.style_appearance()

    def show_appearance(self):
        if self.appearance_dialog is not None:
            self.appearance_dialog.lift()
            return

        dialog = ctk.CTkToplevel(self.root)
        self.appearance_dialog = dialog
        dialog.withdraw()
        dialog.title("外观")
        dialog.resizable(False, False)
        dialog.transient(self.root)
        dialog.protocol("WM_DELETE_WINDOW", self.close_appearance)
        dialog.bind("<Escape>", lambda event: self.close_appearance())
        dialog.bind("<Return>", lambda event: self.close_appearance())
        for key, offset in (("Left", -1), ("Right", 1), ("Up", -3), ("Down", 3)):
            dialog.bind(f"<{key}>", lambda event, step=offset: self.step_theme(step))
        self.appearance_title = ctk.CTkLabel(
            dialog, text="工作台配色", anchor="w", font=ctk.CTkFont(size=23, weight="bold"),
        )
        self.appearance_title.pack(fill="x", padx=18, pady=(15, 8))
        modes = ctk.CTkFrame(dialog, fg_color="transparent")
        modes.pack(fill="x", padx=18, pady=(0, 12))
        for text, mode in (("浅色", "light"), ("深色", "dark"), ("跟随系统", "system")):
            ttk.Radiobutton(
                modes, text=text, variable=self.appearance_mode, value=mode,
                style="Mika.TRadiobutton", command=lambda selected=mode: self.set_appearance(selected),
            ).pack(side="left", padx=(0, 12))
        choices = ctk.CTkFrame(dialog, fg_color="transparent")
        choices.pack(fill="both", padx=18)
        self.appearance_choices = {}
        for index, (name, theme) in enumerate(THEMES.items()):
            row, column = divmod(index, 3)
            button = ctk.CTkButton(
                choices, text=name, image=palette_preview(theme), compound="top",
                width=102, height=58, corner_radius=13, border_width=2,
                command=lambda selected=name: self.on_theme_change(selected),
            )
            button.grid(row=row, column=column, padx=(0, 7) if column < 2 else 0, pady=(0, 7))
            self.appearance_choices[name] = button
        self.appearance_done = ctk.CTkButton(
            dialog, text="完成", command=self.close_appearance, width=74, height=32, corner_radius=16,
        )
        self.appearance_done.pack(anchor="e", padx=18, pady=(3, 13))

        self.style_appearance()
        self.root.update_idletasks()
        dialog.update_idletasks()
        width, height = dialog.winfo_reqwidth(), dialog.winfo_reqheight()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - width) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - height) // 2
        dialog.geometry(f"{width}x{height}+{max(x, 0)}+{max(y, 0)}")
        dialog.deiconify()
        dialog.wait_visibility()
        dialog.grab_set()
        dialog.focus_set()

    def style_appearance(self):
        theme = THEMES[self.theme]
        self.appearance_dialog.configure(fg_color=theme.background)
        self.appearance_title.configure(text_color=INK)
        self.appearance_done.configure(fg_color=theme.accent, hover_color=theme.hover, text_color=theme.on_accent)
        for name, button in self.appearance_choices.items():
            active = name == self.theme
            button.configure(
                text=f"{name}  ✓" if active else name, fg_color=theme.tint if active else SURFACE,
                border_color=theme.accent if active else SURFACE, hover_color=theme.sidebar, text_color=INK,
            )

    def step_theme(self, offset):
        choices = tuple(THEMES)
        self.on_theme_change(choices[(choices.index(self.theme) + offset) % len(choices)])

    def close_appearance(self):
        if self.appearance_dialog is not None:
            self.appearance_dialog.destroy()
            self.appearance_dialog = None
            self.root.after_idle(self.advanced_button.focus_force)

    def set_notice(self, message, kind="normal"):
        self.activity.set_notice(message, kind)

    def _post_menu(self, control):
        self.row_actions.close()
        self.menu.tk_popup(control.winfo_rootx(), control.winfo_rooty() + control.winfo_height())

    def show_import(self):
        if self.is_running:
            return
        self.menu.delete(0, "end")
        self.menu.add_command(label="导入文件…", command=self.browse_input)
        self.menu.add_command(label="导入文件夹…", command=self.browse_input_folder)
        self._post_menu(self.import_panel.control)

    def show_output_locations(self):
        if self.is_running:
            return
        self.menu.delete(0, "end")
        self.menu.add_radiobutton(
            label="源文件同目录", variable=self.output_mode, value="源文件同目录",
            command=self.update_output_preference,
        )
        self.menu.add_command(label="选择文件夹…", command=self.browse_output)
        self._post_menu(self.output.control)

    def show_advanced(self):
        if self.is_running:
            return
        self.menu.delete(0, "end")
        adjustable = any(self._adjustable_targets(self.tasks.values()))
        selected_pdf = any(self.tasks[key].source_type == ".pdf" for key in self.queue_panel.selection())
        if len(self.tasks) == 1 or adjustable or selected_pdf:
            self.menu.add_command(label="转换设置…", command=self.show_options)
        self.menu.add_command(label="主题…", command=self.show_appearance)
        self.menu.add_checkbutton(
            label="减少动态效果", variable=self.reduced_motion, command=self.update_motion_preference,
        )
        if len(self.tasks) > 1:
            self.menu.add_separator()
            self.menu.add_command(label="全选文件", command=self.select_all)
            selected = self.queue_panel.selection()
            if len(selected) > 1:
                if self.selection_formats:
                    self.format_menu.delete(0, "end")
                    for name, target in self.selection_formats.items():
                        self.format_menu.add_command(
                            label=name, command=lambda value=target: self.apply_format(selected, value),
                        )
                    self.menu.add_cascade(label="统一所选格式", menu=self.format_menu)
                self.menu.add_command(label="移除所选文件", command=self.remove_selected)
        self._post_menu(self.advanced_button)

    def update_motion_preference(self):
        save_config("reduce_motion", self.reduced_motion.get())
        self.refresh_controls()

    def browse_input(self):
        if not self.is_running:
            self.handle_input_files(filedialog.askopenfilenames(parent=self.root, title="导入文件"))

    def browse_input_folder(self):
        if not self.is_running:
            folder = filedialog.askdirectory(parent=self.root, title="导入文件夹")
            if folder:
                self.handle_input_files((folder,))

    def on_drop_enter(self, event):
        self.import_panel.set_dragging(not self.is_running)
        return "refuse_drop" if self.is_running else "copy"

    def on_drop(self, event):
        self.import_panel.set_dragging(False)
        if self.is_running:
            return "refuse_drop"
        paths = self.root.tk.splitlist(event.data)
        added = self.handle_input_files(paths)
        if not added:
            return "refuse_drop"
        point = (getattr(event, "x_root", None), getattr(event, "y_root", None))
        if not all(isinstance(value, int) for value in point):
            point = None
        self.activity.mascot.show_file_drop(point)
        return "copy"

    def _queue_has_focus(self, event):
        widget = str(event.widget)
        return widget == str(self.queue_panel) or widget.startswith(str(self.queue_panel) + ".")

    def paste_paths(self, event=None):
        if event is not None and not self._queue_has_focus(event) and event.widget is not self.import_panel.control:
            return
        try:
            paths = self.root.clipboard_get().splitlines()
        except tk.TclError:
            return
        self.handle_input_files(paths)
        return "break"

    def handle_input_files(self, inputs):
        if self.is_running or not inputs:
            return ()
        added = []
        skipped = duplicates = empty_folders = unreadable_folders = 0

        def note_unreadable_folder(_error):
            nonlocal unreadable_folders
            unreadable_folders += 1

        for item in inputs:
            initial = Path(item).expanduser().absolute()
            if initial.is_dir() and not is_package(initial):
                candidates = []
                previous_errors = unreadable_folders
                for folder, directories, files in os.walk(initial, onerror=note_unreadable_folder):
                    directories[:] = sorted(name for name in directories if not name.startswith("."))
                    packages = [name for name in directories if is_package(Path(folder) / name)]
                    directories[:] = [name for name in directories if name not in packages]
                    candidates.extend(Path(folder) / name for name in sorted(files + packages) if not name.startswith("."))
                if not candidates and unreadable_folders == previous_errors:
                    empty_folders += 1
            else:
                candidates = [initial]

            for path in candidates:
                if not (path.is_file() or is_package(path)):
                    skipped += 1
                    continue
                try:
                    task_id = str(path.resolve())
                    if task_id in self.tasks:
                        duplicates += 1
                        continue
                    version = source_stamp(path)
                    detected = detect_format(path)
                except (OSError, RuntimeError):
                    skipped += 1
                    continue
                formats = target_formats(detected.extension)
                if not formats:
                    skipped += 1
                    continue
                task = ConversionTask(
                    path, recommended_format(detected.extension, formats), detected.extension, detected.note,
                    source_version=version,
                )
                self.queue_panel.add_row(
                    task_id, path, formats={format_label(fmt, task.source_type): fmt for fmt in formats},
                    change_format=lambda target, key=task_id: self.apply_format((key,), target),
                    actions=lambda control, key=task_id: self.show_row_actions(key, control),
                    open_result=lambda key=task_id: self._open_path(self.tasks[key].result, reveal=False),
                )
                self.tasks[task_id] = task
                self.render_task(task_id)
                self.request_source_check(task_id, version=version)
                added.append(task_id)
        if added:
            if len(self.tasks) == 1:
                self.name_var.set(self.tasks[added[0]].path.stem)
            self.queue_panel.select(added[0], notify=False)
            self.activity.mascot.show_start()
            self.activity.progress.set(0)
            self.tool_output = None
        notes = [f"已导入 {len(added)} 项"] if added else []
        if skipped:
            notes.append(f"跳过 {skipped} 个不支持或无法读取的文件")
        if duplicates:
            notes.append(f"跳过 {duplicates} 个重复项")
        if empty_folders:
            notes.append("所选文件夹中没有可导入的文件" if not added and not skipped and not duplicates
                         else f"{empty_folders} 个文件夹没有可导入的文件")
        if unreadable_folders:
            notes.append(f"{unreadable_folders} 个文件夹无法读取")
        kind = "warning" if skipped or empty_folders or unreadable_folders else "normal"
        self.set_notice(" · ".join(notes), kind)
        self.update_selection()
        return tuple(added)

    def select_all_from_keyboard(self, event):
        if self._queue_has_focus(event):
            self.select_all()
            return "break"

    def select_all(self):
        if not self.is_running:
            self.queue_panel.select_all()

    def remove_from_keyboard(self, event):
        if self._queue_has_focus(event):
            self.remove_selected()
            return "break"

    def remove_selected(self):
        self.remove_tasks(self.queue_panel.selection())

    def remove_tasks(self, keys):
        if self.is_running:
            return
        for key in keys:
            if key in self.tasks:
                if self.row_actions.key == key:
                    self.row_actions.close()
                pending = self.source_checks.pop(key, None)
                if pending:
                    pending[0].cancel()
                self.queue_panel.remove(key)
                del self.tasks[key]
        if self.tasks:
            if not self.queue_panel.selection():
                self.queue_panel.select(next(iter(self.tasks)), notify=False)
            if len(self.tasks) == 1:
                self.name_var.set(next(iter(self.tasks.values())).path.stem)
        else:
            self.name_var.set("")
            self.activity.mascot.show_start()
            self.set_notice("")
        self.update_selection()

    def render_task(self, task_id):
        task = self.tasks[task_id]
        kind = "normal"
        if task.state == TaskState.FAILED:
            detail = failure_message(task.detail)
            kind = "error"
        elif task.state == TaskState.DONE:
            detail = "已完成"
            kind = "success"
        elif task.state in {TaskState.RUNNING, TaskState.CANCELLED}:
            detail = task.state.value
        else:
            detail = task.detection_note
        self.queue_panel.rows[task_id].set_state(
            target=format_label(task.target, task.source_type), detail=detail, kind=kind,
            has_result=task.result is not None,
        )

    def update_selection(self):
        sources = [self.tasks[key].source_type for key in self.queue_panel.selection()]
        common = ()
        if sources:
            options = set.intersection(*(set(target_formats(source)) for source in sources))
            common = tuple(fmt for fmt in target_formats(sources[0]) if fmt in options)
        label_source = ".pdf" if sources and all(source in PRESENTATIONS | {".pdf"} for source in sources) else None
        self.selection_formats = {format_label(fmt, label_source): fmt for fmt in common}
        self.refresh_controls()

    def show_row_actions(self, key, control):
        if not self.is_running:
            self.request_source_check(key)
        self.row_actions.show(key, control)
        self.sync_row_actions()

    def sync_row_actions(self):
        key = self.row_actions.key
        if key is None:
            return
        task = self.tasks[key]
        caps = self.row_pdf_capabilities(key)
        actions = {}
        if task.state == TaskState.FAILED and not self.is_running:
            actions["重试此文件"] = lambda: self.start_conversion((key,))
        if task.detail:
            actions["复制错误"] = lambda: self.copy_error(task)
        actions["查看详情…"] = lambda: self.show_details(key)
        if task.result:
            actions["在文件夹中显示"] = lambda: self._open_path(task.result, reveal=True)
        if not self.is_running:
            actions["移除此文件"] = lambda: self.remove_tasks((key,))
        self.row_actions.sync(
            {"contents": task.pdf_options.contents, "page_numbers": task.pdf_options.page_numbers},
            {"contents": caps.contents_reason, "page_numbers": caps.page_numbers_reason},
            actions,
        )

    def row_pdf_capabilities(self, key):
        task = self.tasks[key]
        if self.is_running:
            return PdfCapabilities("转换中", "转换中")
        pending = self.source_checks.get(key)
        if pending and pending[1] != task.source_version:
            return PdfCapabilities("正在重新识别源文件", "正在重新识别源文件")
        if task.scan_error == "无法读取源文件":
            return PdfCapabilities(task.scan_error, task.scan_error)
        return pdf_capabilities(task.source_type, task.target, task.structure, scan_error=task.scan_error)

    def set_row_pdf_option(self, key, option, enabled):
        if self.is_running or key not in self.tasks:
            return
        task = self.tasks[key]
        self.request_source_check(key)
        caps = self.row_pdf_capabilities(key)
        reason = caps.contents_reason if option == "contents" else caps.page_numbers_reason
        if reason or getattr(task.pdf_options, option) == enabled:
            self.sync_row_actions()
            return
        task.pdf_options = replace(task.pdf_options, **{option: enabled})
        self.reset_task(key)
        self.activity.mascot.show_start()
        self.set_notice("")
        self.refresh_controls()

    def request_source_check(self, key, *, version=None):
        task = self.tasks[key]
        if version is None:
            try:
                version = source_stamp(task.path)
            except OSError:
                pass
        changed = version != task.source_version
        needs_headings = task.source_type in MARKDOWN and task.target == ".pdf" and task.structure is None
        if not changed and (not needs_headings or task.scan_error):
            return
        pending = self.source_checks.get(key)
        if pending:
            if pending[1] == version:
                return
            pending[0].cancel()
        future = self.source_reader.submit(inspect_source, task.path, task.source_type, changed)
        self.source_checks[key] = future, version
        if self.source_timer is None:
            self.source_timer = self.root.after(60, self.poll_source_checks)

    def poll_source_checks(self):
        self.source_timer = None
        if not self.is_running:
            for key, (future, version) in tuple(self.source_checks.items()):
                if not future.done():
                    continue
                del self.source_checks[key]
                self.update_source_check(key, version, future)
        if self.source_checks:
            self.source_timer = self.root.after(60, self.poll_source_checks)

    def update_source_check(self, key, version, future):
        task = self.tasks[key]
        changed = version != task.source_version
        task.source_version = version
        try:
            detected, task.structure, task.scan_error = future.result()
        except (OSError, RuntimeError, ValueError):
            detected = task.structure = None
            task.scan_error = "无法读取源文件"
        if detected is not None:
            task.detection_note = detected.note
            if task.source_type != detected.extension:
                task.source_type = detected.extension
                formats = target_formats(task.source_type)
                if task.target not in formats:
                    task.target = recommended_format(task.source_type, formats) if formats else ""
                task.pdf_options = PdfOptions()
                self.queue_panel.rows[key].set_formats(
                    {format_label(fmt, task.source_type): fmt for fmt in formats}
                )
        if changed:
            if task.target == ".pdf" and self.row_pdf_capabilities(key).contents_reason:
                task.pdf_options = replace(task.pdf_options, contents=False)
            task.detection_note = task.scan_error or task.detection_note or "源文件已更新"
            self.reset_task(key)
            self.activity.mascot.show_start()
            self.update_selection()
        elif self.row_actions.key == key:
            self.sync_row_actions()

    def reset_task(self, key):
        task = self.tasks[key]
        task.state = TaskState.READY
        task.result = None
        task.detail = ""
        self.render_task(key)

    def apply_format(self, task_ids, target):
        if self.is_running:
            return
        changed = False
        for task_id in task_ids:
            task = self.tasks[task_id]
            if target != task.target and target in target_formats(task.source_type):
                task.target = target
                self.reset_task(task_id)
                self.request_source_check(task_id)
                changed = True
        if changed:
            self.activity.mascot.show_start()
            self.set_notice("")
        self.update_selection()

    def update_output_preference(self):
        save_config("output_mode", self.output_mode.get())
        self.refresh_controls()

    def browse_output(self):
        previous = self.output_path_var.get().strip()
        options = {"initialdir": previous} if previous and Path(previous).is_dir() else {}
        folder = filedialog.askdirectory(parent=self.root, title="选择输出文件夹", **options)
        if folder:
            self.output_path_var.set(folder)
            self.output_mode.set("指定文件夹")
            save_config("output_directory", folder)
            self.update_output_preference()

    def refresh_controls(self):
        idle = not self.is_running
        reduced = self.reduced_motion.get()
        self.import_panel.set_state(empty=not self.tasks, running=self.is_running, reduced=reduced)
        self.activity.mascot.set_reduced_motion(reduced)
        self.activity.set_running(
            running=self.is_running, stopping=self.stop_requested.is_set(),
            has_result=not self.is_running and self._output_location() is not None,
        )
        self.output.set_location(self.output_path_var.get() if self.output_mode.get() == "指定文件夹" else "")
        self.output.control.configure(state="normal" if idle else "disabled")
        self.advanced_button.configure(state="normal" if idle else "disabled")
        for row in self.queue_panel.rows.values():
            row.set_running(self.is_running)

        pending = [task.state for task in self.tasks.values() if task.state != TaskState.DONE]
        title = "开始转换"
        if self.is_running:
            title = "转换中…"
        elif self.tasks and not pending:
            title = "再次转换"
        elif pending and TaskState.READY not in pending:
            title = "重试失败项" if TaskState.FAILED in pending else "继续转换"
        self.activity.start.configure(text=title, state="normal" if idle and self.tasks else "disabled")
        self.sync_row_actions()

    def start_conversion(self, requested=None):
        if self.is_running or not self.tasks:
            return
        custom = ""
        if len(self.tasks) == 1:
            task = next(iter(self.tasks.values()))
            custom = self.name_var.get().strip()
            if custom in {".", ".."} or "/" in custom or "\\" in custom:
                self.set_notice("请填写有效的文件名，或留空使用原名。", "error")
                return
            if custom == task.path.stem:
                custom = ""
        pending = tuple(key for key, task in self.tasks.items() if task.state != TaskState.DONE)
        ids = tuple(key for key in requested if key in self.tasks) if requested is not None else (
            pending or tuple(self.tasks)
        )
        if not ids:
            return
        try:
            folder = self._output_folder()
            image_settings, video_settings = self._read_adjustments(self.tasks[key] for key in ids)
        except ValueError as error:
            self.set_notice(str(error), "error")
            return
        self.row_actions.close()
        self.run_ids = ids
        self.tool_output = None
        self.jobs_started = 0
        self.jobs_finished = 0
        jobs = tuple(
            ConversionJob(
                key, task.path, task.target, folder or task.path.parent,
                task.pdf_options if task.target == ".pdf" else None,
            )
            for key, task in ((key, self.tasks[key]) for key in self.run_ids)
        )
        for key in self.run_ids:
            self.reset_task(key)
        self.stop_requested.clear()
        self.is_running = True
        self.activity.progress.set(0)
        pulse = len(jobs) == 1 and not self.reduced_motion.get()
        self.activity.progress.configure(mode="indeterminate" if pulse else "determinate")
        if pulse:
            self.activity.progress.start()
        self.set_notice("正在启动转换…")
        self.activity.mascot.start_doing()
        self.refresh_controls()
        threading.Thread(
            target=self.process_jobs,
            args=(jobs, custom, image_settings, video_settings),
            daemon=True,
        ).start()
        self.root.after(60, self.poll_events)

    def _read_adjustments(self, tasks):
        def read(variable, title, kind, minimum, maximum):
            text = variable.get().strip()
            if not text:
                return None
            try:
                value = kind(text)
                if math.isfinite(value) and minimum <= value <= maximum:
                    return value
            except (ValueError, OverflowError):
                pass
            raise ValueError(f"请在高级选项中将{title}设为 {minimum}–{maximum}。")

        image = video = None
        adjust_image, adjust_video = self._adjustable_targets(tasks)
        if adjust_image:
            image = ImageSettings(
                max_width=read(self.image_width, "图像宽度", int, 1, 16000),
                quality=read(self.image_quality, "画质", int, 1, 100) or 90,
                strip_exif=self.strip_exif.get(),
            )
        if adjust_video:
            subtitle = self.subtitles.get().strip()
            subtitles = Path(subtitle).expanduser().absolute() if subtitle else None
            if subtitles is not None and not subtitles.is_file():
                raise ValueError("请在视频选项中选择可读取的字幕文件。")
            video = VideoSettings(
                max_width=read(self.video_width, "视频宽度", int, 2, 8192),
                crf=read(self.video_crf, "CRF", int, 0, 51),
                gif_start=read(self.gif_start, "GIF 起点", float, 0, 86400),
                gif_duration=read(self.gif_duration, "GIF 时长", float, .01, 86400),
                subtitles=subtitles,
            )
        return image, video

    def process_jobs(self, jobs, custom_name, image_settings, video_settings):
        try:
            for job in jobs:
                if self.stop_requested.is_set():
                    break
                self.events.put(("start", job.key, None))
                try:
                    options = {"pdf_options": job.pdf_options} if job.pdf_options is not None else {}
                    result = convert_file(
                        job.source, job.target, job.folder, custom_name=custom_name,
                        stop_event=self.stop_requested, image_settings=image_settings,
                        video_settings=video_settings, **options,
                    )
                except ConversionCancelled:
                    break
                except Exception as error:
                    self.events.put(("failure", job.key, str(error)))
                else:
                    self.events.put(("success", job.key, result))
        finally:
            self.events.put(("done", "", None))

    def poll_events(self):
        for _ in range(100):
            try:
                event, key, data = self.events.get_nowait()
            except Empty:
                break
            if event == "done":
                self.finish_jobs()
                return
            if event.startswith("tool_"):
                self.finish_pdf_tool(event, data)
                return
            task = self.tasks[key]
            if event == "start":
                self.jobs_started += 1
                task.state = TaskState.RUNNING
                if not self.stop_requested.is_set():
                    self.set_notice(f"正在转换 {self.jobs_started} / {len(self.run_ids)}")
            elif event == "success":
                task.state = TaskState.DONE
                task.result = data
            else:
                task.state = TaskState.FAILED
                task.detail = data
            self.render_task(key)
            if event != "start" and len(self.run_ids) > 1:
                self.jobs_finished += 1
                self.activity.progress.set(self.jobs_finished / len(self.run_ids))
        self.root.after(60, self.poll_events)

    def request_stop(self):
        if self.is_running:
            self.stop_requested.set()
            self.set_notice("正在取消转换…", "warning")
            self.refresh_controls()

    def finish_jobs(self):
        self.is_running = False
        cancelled = failed = 0
        results = []
        for key in self.run_ids:
            task = self.tasks[key]
            if task.state in {TaskState.RUNNING, TaskState.READY}:
                task.state = TaskState.CANCELLED
                self.render_task(key)
            cancelled += task.state == TaskState.CANCELLED
            failed += task.state == TaskState.FAILED
            if task.result:
                results.append(task.result)

        self.activity.progress.stop()
        self.activity.progress.configure(mode="determinate")
        self.activity.progress.set((len(results) + failed) / len(self.run_ids))
        if results and not failed and not cancelled and all(task.state != TaskState.FAILED for task in self.tasks.values()):
            self.activity.mascot.show_down()
        else:
            self.activity.mascot.show_start()
        parts = []
        if results:
            parts.append(f"{len(results)} 项已完成")
        if failed:
            parts.append(f"{failed} 项失败")
        if cancelled:
            parts.append(f"{cancelled} 项已取消")
        kind = "warning" if cancelled or (results and failed) else "error" if failed else "success"
        self.set_notice(" · ".join(parts), kind)
        self.refresh_controls()

    def copy_error(self, task):
        self.root.clipboard_clear()
        self.root.clipboard_append(task.detail)

    def show_details(self, key):
        task = self.tasks[key]
        source = task.source_type
        lines = [f"{source[1:].upper()} → {format_label(task.target, source)} · {task.state.value}", str(task.path)]
        if task.detection_note:
            lines.append(task.detection_note)
        if task.result:
            lines.extend(["输出位置", str(task.result)])
        if task.detail:
            lines.append(task.detail)
        dialog = ctk.CTkToplevel(self.root)
        dialog.title(task.path.name)
        theme = THEMES[self.theme]
        dialog.configure(fg_color=theme.background)
        dialog.geometry("550x320")
        dialog.minsize(390, 240)
        dialog.transient(self.root)
        content = ctk.CTkTextbox(dialog, wrap="word", fg_color=SURFACE, text_color=INK, corner_radius=13)
        content.pack(fill="both", expand=True, padx=16, pady=(16, 8))
        content.insert("1.0", "\n\n".join(lines))
        content.configure(state="disabled")
        dialog.bind("<Escape>", lambda event: dialog.destroy())
        actions = ctk.CTkFrame(dialog, fg_color="transparent")
        actions.pack(pady=(0, 12))
        if task.detail:
            def copy_error():
                self.copy_error(task)
                copy_button.configure(text="已复制")

            copy_button = button(actions, "复制错误", copy_error)
            copy_button.pack(side="left", padx=(0, 8))
        button(actions, "关闭", dialog.destroy, primary=True).pack(side="left")

    def _output_location(self):
        if self.tool_output is not None:
            return self.tool_output
        results = [task.result for task in self.tasks.values() if task.result is not None]
        if not results:
            return None
        if len(results) == 1:
            return results[0]
        locations = {path.parent for path in results}
        return next(iter(locations)) if len(locations) == 1 else None

    def open_output(self):
        location = self._output_location()
        if not self.is_running and location is not None:
            self._open_path(location, reveal=True)

    def _open_path(self, result, *, reveal):
        if not result.exists():
            self.set_notice("输出文件已被移动或删除。", "warning")
            return
        try:
            if sys.platform == "darwin":
                select = reveal and (not result.is_dir() or is_package(result))
                command = ["open", "-R", str(result)] if select else ["open", str(result)]
                subprocess.Popen(command)
            elif sys.platform == "win32":
                os.startfile(str(result.parent if reveal and not result.is_dir() else result))
            else:
                subprocess.Popen(["xdg-open", str(result.parent if reveal and not result.is_dir() else result)])
        except OSError as error:
            self.set_notice(f"无法打开输出位置：{error}", "error")



if __name__ == "__main__":
    import ctypes
    try:
        myappid = 'mikaroll.converter.desktop.v1'
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(myappid)
    except Exception:
        pass

    def check_auto_install(root_win):
        import sys
        import os
        import subprocess
        import tkinter.messagebox as messagebox
    
        if sys.platform != "darwin":
            return
    
        exe_path = sys.executable
        if not exe_path.startswith("/Volumes/"):
            return
    
        parts = exe_path.split("/")
        if len(parts) >= 3:
            volume_path = "/" + "/".join(parts[1:3])
        else:
            return
    
        if not messagebox.askyesno("MikaRoll 安装助手", "检测到您正在临时挂载卷中运行。\n\n是否一键安装至「应用程序」文件夹，并自动清理安装包？", parent=root_win):
            return
    
        source_dmg = None
        try:
            import plistlib
            out = subprocess.check_output(['hdiutil', 'info', '-plist'])
            data = plistlib.loads(out)
            for item in data.get('images', []):
                image_path = item.get('image-path', '')
                for entity in item.get('system-entities', []):
                    if entity.get('mount-point') == volume_path:
                        source_dmg = image_path
                        break
                if source_dmg:
                    break
        except Exception as e:
            print(f"Failed to find source DMG: {e}")
    
        app_name = "MikaRoll.app"
        source_app = os.path.join(volume_path, app_name)
        target_app = os.path.join("/Applications", app_name)
    
        try:
            subprocess.run(["ditto", source_app, target_app], check=True)
        except Exception as e:
            messagebox.showerror("安装失败", f"复制文件至应用程序文件夹失败:\n{e}", parent=root_win)
            return
    
        subprocess.Popen(["open", target_app])
    
        script = f"""
sleep 1.5
hdiutil detach "{volume_path}" -force
"""
        if source_dmg and os.path.exists(source_dmg):
            script += f"""osascript -e 'tell application "Finder" to delete POSIX file "{source_dmg}"'
"""
        subprocess.Popen(["sh", "-c", script], start_new_session=True)
        sys.exit(0)
    
    
    root = CTk_DnD()
    root.withdraw()
    
    check_auto_install(root)
    
    root.deiconify()

    icon_path = get_resource_path("image/icon.ico")
    import sys
    if sys.platform == "win32":
        try:
            root.iconbitmap(icon_path)
        except Exception as e:
            print(f"Icon load error: {e}")

    app = UniversalConverterApp(root)
    
    if sys.platform == "darwin":
        def on_reopen(*args):
            root.deiconify()
            root.lift()
            root.focus_force()
            
        def on_close():
            root.withdraw()
            
        root.createcommand("::tk::mac::ReopenApplication", on_reopen)
        root.protocol("WM_DELETE_WINDOW", on_close)
    else:
        def on_close():
            root.destroy()
            sys.exit(0)
        root.protocol("WM_DELETE_WINDOW", on_close)

    try:
        root.mainloop()
    finally:
        app.source_reader.shutdown(wait=False, cancel_futures=True)
