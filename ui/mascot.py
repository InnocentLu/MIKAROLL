from math import cos, pi, sin, tau
import sys
import threading
from time import monotonic
import tkinter as tk

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageFilter, ImageSequence, ImageTk

BREATH_PERIOD = .9
BREATH_STEPS = 16
RECEIVE_DURATION = .9
FRAME_INTERVAL = 30


def _breath_step(elapsed):
    return round(BREATH_STEPS * (1 - cos(tau * elapsed / BREATH_PERIOD)) / 2)


def _reaction_pulse(elapsed, start, end):
    if not start < elapsed < end:
        return 0
    return sin(pi * (elapsed - start) / (end - start)) ** 2


class _IdleView:
    def __init__(self, stage, resource_path):
        self.stage = stage
        self.canvas = tk.Canvas(stage, highlightthickness=0, borderwidth=0, takefocus=False)
        layers = {}
        for layer in ("character", "halo", "stars", "words"):
            with Image.open(resource_path(f"image/mascot-v3/{layer}.png")) as source:
                layers[layer] = source.convert("RGBA")
        self.character = Image.alpha_composite(layers["halo"], layers["character"])
        self.stars = layers["stars"]
        bounds = layers["words"].getchannel("A").getbbox()
        self.words = layers["words"].crop(bounds)
        self.words_center = ((bounds[0] + bounds[2]) / 2 + 32 * 1029 / 510, (bounds[1] + bounds[3]) / 2)
        self.character_item = self.canvas.create_image(0, 0, anchor="s")
        self.stars_item = self.canvas.create_image(0, 0, anchor="nw")
        self.words_item = self.canvas.create_image(0, 0)
        self.words_photos = {}
        self.character_photos = {}
        self.stars_photo = None
        self.size = None
        self.step = 0
        self.reaction = 0
        self.landing = 0
        self.sync_background()

    def sync_background(self):
        host = self.stage
        while host.cget("fg_color") == "transparent":
            host = host.master
        color = host.cget("fg_color")
        if isinstance(color, (tuple, list)):
            color = color[ctk.get_appearance_mode() == "Dark"]
        self.canvas.configure(background=color)

    def _photo(self, source, size):
        scaled = source.resize(tuple(max(1, round(value)) for value in size), Image.Resampling.LANCZOS)
        return ImageTk.PhotoImage(scaled, master=self.canvas)

    def resize(self, size):
        if size == self.size:
            return
        self.size = size
        self.canvas.configure(width=size[0], height=size[1])
        self.words_photos.clear()
        self.character_photos.clear()
        self.stars_photo = self._photo(self.stars, size)
        self.canvas.itemconfigure(self.stars_item, image=self.stars_photo)
        self.draw(self.step, self.reaction, self.landing)

    def draw(self, step=0, reaction=0, landing=0):
        self.step, self.reaction, self.landing = step, reaction, landing
        if not self.size:
            return
        width, height = self.size
        unit = width / self.character.width
        if step not in self.words_photos:
            scale = unit * (1 + .13 * step / BREATH_STEPS)
            self.words_photos[step] = self._photo(self.words, tuple(length * scale for length in self.words.size))
        self.canvas.itemconfigure(self.words_item, image=self.words_photos[step])
        self.canvas.coords(self.words_item, *(round(value * unit) for value in self.words_center))

        dimensions = (round(width * (1 + .011 * reaction + .013 * landing)),
                      round(height * (1 + .021 * reaction - .013 * landing)))
        if dimensions not in self.character_photos:
            self.character_photos[dimensions] = self._photo(self.character, dimensions)
        self.canvas.itemconfigure(self.character_item, image=self.character_photos[dimensions])
        self.canvas.coords(self.character_item, width / 2, height - round(reaction * 38 * unit))
        self.canvas.coords(self.stars_item, 0, -round(reaction * 16 * unit))


class _DropSmoke:
    """Small transparent Aqua window, anchored to the release point."""

    def __init__(self, root, point):
        self.window = tk.Toplevel(root)
        self.window.withdraw()
        self.window.overrideredirect(True)
        try:
            self.window.attributes("-transparent", True)
            self.window.configure(background="systemTransparent")
        except tk.TclError:
            self.window.destroy()
            raise
        self.canvas = tk.Canvas(self.window, width=104, height=104, highlightthickness=0,
                                background="systemTransparent")
        self.canvas.pack()
        self.window.geometry(f"104x104{point[0] - 52:+d}{point[1] - 52:+d}")
        self.photo = None
        self.sprite = self.canvas.create_image(52, 52)
        self.window.deiconify()

    def draw(self, elapsed):
        if elapsed >= .43:
            return False
        progress = elapsed / .43
        image = Image.new("RGBA", (104, 104))
        draw = ImageDraw.Draw(image)
        opacity = (1 - progress) ** 1.4 * min(1, .34 + progress * 9)
        for index in range(7):
            angle = tau * index / 7
            travel = 7 + (18 + index % 3 * 4) * progress
            x = 52 + cos(angle) * travel
            y = 52 + sin(angle) * travel - 7 * progress
            radius = 4 + (6 + index % 3) * progress
            draw.ellipse((x - radius, y - radius, x + radius, y + radius),
                         fill=(239, 230, 255, round(224 * opacity)))
        image = image.filter(ImageFilter.GaussianBlur(2))
        self.photo = ImageTk.PhotoImage(image, master=self.canvas)
        self.canvas.itemconfigure(self.sprite, image=self.photo)
        return True

    def destroy(self):
        self.window.destroy()


class MascotManager:
    def __init__(self, stage, resource_path):
        self.stage = stage
        self.resource_path = resource_path
        self.label = ctk.CTkLabel(stage, text="", width=0, height=0)
        self.label.place(relx=.5, rely=.5, anchor="center")
        self.stills = {}
        self.frames = None
        self.frame_index = 0
        self.timer_id = None
        self.idle_timer = None
        self.idle_started = 0
        self.idle_view = None
        self.drop_started = None
        self.smoke = None
        self.is_doing = False
        self.reduced = False
        self.current_image = None
        for state, asset in (("idle", "start.png"), ("done", "down.jpg")):
            try:
                with Image.open(self.resource_path(f"image/{asset}")) as image:
                    self.stills[state] = self._make_image(image.copy())
                    if state == "idle":
                        self.idle_view = _IdleView(stage, self.resource_path)
            except OSError:
                pass
        self.show_start()
        stage.bind("<Configure>", self._resize)
        tk.Misc.bind(stage, "<Unmap>", self._stage_hidden, add="+")
        tk.Misc.bind(stage, "<Destroy>", self._stage_destroyed, add="+")
        threading.Thread(target=self._read_gif, daemon=True).start()

    @staticmethod
    def _make_image(image):
        return ctk.CTkImage(light_image=image, size=(1, 1))

    def _read_gif(self):
        frames = []
        try:
            with Image.open(self.resource_path("image/doing.gif")) as gif:
                for frame in ImageSequence.Iterator(gif):
                    duration = frame.info.get("duration", 60) or 60
                    image = frame.convert("RGBA")
                    image.thumbnail((420, 420), Image.Resampling.LANCZOS)
                    frames.append((image, duration))
        except (OSError, ValueError):
            pass
        self.frames = frames

    def _resize(self, event=None):
        if self.current_image is None:
            return
        width, height = self.current_image.cget("light_image").size
        scale = min(
            min(340, self.stage.winfo_width() - 20) / width,
            min(420, self.stage.winfo_height() - 18) / height,
        )
        size = max(1, round(width * scale)), max(1, round(height * scale))
        if size != self.current_image.cget("size"):
            self.current_image.configure(size=size)
        if self.idle_view and self.current_image is self.stills.get("idle"):
            self.idle_view.resize(size)

    def _show(self, image):
        if image is not None:
            self.current_image = image
            self._resize()
            self.label.configure(image=image)

    def _show_still(self, state):
        self.is_doing = False
        if self.timer_id is not None:
            self.stage.after_cancel(self.timer_id)
            self.timer_id = None
        self._cancel_idle_timer()
        self._finish_drop()
        if self.idle_view:
            if state == "idle":
                self.current_image = self.stills["idle"]
                self.label.place_forget()
                self.idle_view.sync_background()
                self.idle_view.canvas.place(relx=.5, rely=.5, anchor="center")
                self._resize()
                self._start_idle_text()
                return
            self.idle_view.canvas.place_forget()
        self.label.place(relx=.5, rely=.5, anchor="center")
        self._show(self.stills.get(state))

    def show_start(self):
        if self.is_doing or self.current_image is not self.stills.get("idle") or self.current_image is None:
            self._show_still("idle")

    def show_down(self):
        self._show_still("done")

    def start_doing(self):
        self._cancel_idle_timer()
        self._finish_drop()
        self.is_doing = True
        self.frame_index = 0
        self._animate_loop()

    def set_reduced_motion(self, enabled):
        if self.reduced == enabled:
            return
        self.reduced = enabled
        if self.is_doing:
            if self.timer_id is not None:
                self.stage.after_cancel(self.timer_id)
                self.timer_id = None
            self.frame_index = 0
            self._animate_loop()
        elif self.idle_view and self.current_image is self.stills.get("idle"):
            self._cancel_idle_timer()
            self._finish_drop()
            self._start_idle_text()

    def sync_background(self):
        if self.idle_view:
            self.idle_view.sync_background()

    def show_file_drop(self, point):
        if not self.idle_view or self.reduced or self.is_doing:
            return
        if self.current_image is not self.stills.get("idle"):
            return
        self._cancel_idle_timer()
        self._finish_drop()
        self.drop_started = monotonic()
        if sys.platform == "darwin" and point is not None:
            try:
                self.smoke = _DropSmoke(self.stage.winfo_toplevel(), point)
            except tk.TclError:
                pass
        self._animate_idle_text()

    def _finish_drop(self):
        self.drop_started = None
        if self.smoke is not None:
            self.smoke.destroy()
            self.smoke = None

    def _cancel_idle_timer(self):
        if self.idle_timer is not None:
            self.stage.after_cancel(self.idle_timer)
            self.idle_timer = None

    def _stage_destroyed(self, event):
        if event.widget is self.stage:
            self._finish_drop()
            self._cancel_idle_timer()

    def _stage_hidden(self, event):
        if event.widget is self.stage:
            self._finish_drop()

    def _start_idle_text(self):
        self.idle_started = monotonic()
        self._animate_idle_text()

    def _animate_idle_text(self):
        self.idle_timer = None
        if not self.stage.winfo_viewable():
            self._finish_drop()
            if not self.reduced:
                self.idle_timer = self.stage.after(300, self._animate_idle_text)
            return
        if self.reduced:
            self.idle_view.draw()
            return
        now = monotonic()
        if self.drop_started is not None:
            elapsed = now - self.drop_started
            if elapsed < RECEIVE_DURATION:
                self.idle_view.draw(reaction=_reaction_pulse(elapsed, .09, .73),
                                    landing=_reaction_pulse(elapsed, .63, .89))
                if self.smoke is not None and not self.smoke.draw(elapsed):
                    self.smoke.destroy()
                    self.smoke = None
                self.idle_timer = self.stage.after(FRAME_INTERVAL, self._animate_idle_text)
                return
            self._finish_drop()
            self.idle_started = now
        self.idle_view.draw(step=_breath_step(now - self.idle_started))
        self.idle_timer = self.stage.after(FRAME_INTERVAL, self._animate_idle_text)

    def _animate_loop(self):
        self.timer_id = None
        if not self.is_doing:
            return
        if self.frames is None:
            self.timer_id = self.stage.after(25, self._animate_loop)
            return
        if not self.frames:
            return
        if self.idle_view and self.idle_view.canvas.winfo_manager():
            self.idle_view.canvas.place_forget()
            self.label.place(relx=.5, rely=.5, anchor="center")
        image, duration = self.frames[self.frame_index]
        self._show(self._make_image(image))
        self.frame_index = (self.frame_index + 1) % len(self.frames)
        if not self.reduced:
            self.timer_id = self.stage.after(duration, self._animate_loop)
