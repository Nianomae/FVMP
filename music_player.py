"""FVMP 1.0 — локальный проигрыватель для Windows."""

import ctypes as ct
import io
import json
import math
import os
import queue
import random
import re
import sys
import threading
import tkinter as tk
from functools import lru_cache
from pathlib import Path
from tkinter import colorchooser, filedialog, font, messagebox, simpledialog

import mutagen
import sounddevice as sd
import soundfile as sf
from PIL import Image, ImageDraw, ImageFilter, ImageOps, ImageTk

APP_NAME = "FVMP"
APP_VERSION = "1.0"
ASSETS = Path(__file__).resolve().parent
TYPES = {".mp3", ".wav", ".ogg", ".flac", ".opus", ".aif", ".aiff"}
# page, sidebar, footer, text, secondary, accent, selection, hover, stroke, on-accent
THEMES = {
    "Светлая": (
        "#ebeef3",
        "#dfe4ea",
        "#ebeff2",
        "#474f62",
        "#697589",
        "#cf202b",
        "#c3c9d5",
        "#f9fafc",
        "#cfd5de",
        "#ffffff",
    ),
    "Тёмная": (
        "#14202c",
        "#101923",
        "#15212d",
        "#e7edf6",
        "#aebed1",
        "#ff8187",
        "#354458",
        "#233141",
        "#394757",
        "#131d28",
    ),
    "Сумерки": (
        "#14141e",
        "#1b1b27",
        "#20202e",
        "#f5f3ff",
        "#aaa8c0",
        "#c3a6ff",
        "#39304e",
        "#262535",
        "#333342",
        "#22162e",
    ),
    "Снег": (
        "#f3f5fa",
        "#e6ebf4",
        "#ffffff",
        "#282e44",
        "#646c83",
        "#6949bc",
        "#ddd7f8",
        "#e7e8f3",
        "#d3d8e5",
        "#ffffff",
    ),
    "Сакура": (
        "#211820",
        "#2b1d2b",
        "#332535",
        "#fff1f7",
        "#c7aabc",
        "#ffaccb",
        "#503045",
        "#3c2938",
        "#473043",
        "#391e27",
    ),
    "Лагуна": (
        "#0d1c21",
        "#13272e",
        "#162e36",
        "#edffff",
        "#9cb6bf",
        "#78dfce",
        "#214949",
        "#1b333b",
        "#29454b",
        "#082b26",
    ),
    "Персик": (
        "#fcf6ef",
        "#f4e9dc",
        "#fffdfa",
        "#412e2c",
        "#806963",
        "#aa4126",
        "#f8d8c7",
        "#f6e7dc",
        "#e8d3c7",
        "#ffffff",
    ),
    "Графит": (
        "#101010",
        "#191919",
        "#202020",
        "#fafafa",
        "#aaaaaa",
        "#eeeeee",
        "#373737",
        "#252525",
        "#353535",
        "#161616",
    ),
}


def discover_audio_files(folder):
    return sorted(
        (
            Path(base) / name
            for base, dirs, files in os.walk(folder)
            for name in files
            if Path(name).suffix.lower() in TYPES
        ),
        key=lambda p: str(p).casefold(),
    )


def format_seconds(seconds):
    return "%02d:%02d" % divmod(max(0, int(seconds or 0)), 60)


def safe_metadata(path):
    path = Path(path)
    t, sep, s = path.stem.partition(" - ")
    data = dict(
        title=s if sep else t,
        artist=t if sep else "Неизвестный исполнитель",
        album="Без альбома",
        duration=0,
    )
    try:
        obj = mutagen.File(path, easy=True)
        if obj:
            for field in ("title", "artist", "album"):
                val = obj.get(field)
                if val:
                    data[field] = str(val[0]).strip() or data[field]
        if obj is not None:
            data["duration"] = float(obj.info.length)
    except Exception:
        pass
    if not data["duration"]:
        try:
            data["duration"] = sf.info(str(path)).duration
        except Exception:
            pass
    return data


class Engine:
    def __init__(self):
        self.lock = threading.Lock()
        self.volume = 0.6
        self.stream = self.file = None
        self.paused = self.ended = False
        self.position = self.duration = 0
        self.error = None

    def start(self, path):
        self.close()
        try:
            f = self.file = sf.SoundFile(str(path))
            self.duration = f.frames / f.samplerate
            self.position = 0
            self.ended = self.paused = False
            self.error = None
            self.stream = sd.OutputStream(
                samplerate=f.samplerate,
                channels=2,
                dtype="float32",
                callback=self._render,
                blocksize=1024,
                latency="low",
                finished_callback=self._finished,
            )
            self.stream.start()
        except Exception:
            self.close()
            raise

    def _finished(self):
        self.ended = True

    def _render(self, out, frames, clock, status):
        out.fill(0)
        with self.lock:
            if self.paused:
                return
            try:
                data = self.file.read(frames, dtype="float32", always_2d=True)
                out[: len(data)] = data[:, :2] * self.volume
                self.position = self.file.tell() / self.file.samplerate
            except Exception as exc:
                self.error = str(exc)
                raise sd.CallbackAbort
            if len(data) < frames:
                raise sd.CallbackStop

    def pause(self):
        with self.lock:
            self.paused = not self.paused

    def seek(self, pos):
        with self.lock:
            f = self.file
            if f:
                self.position = (
                    f.seek(max(0, min(f.frames - 1, int(pos * f.samplerate))))
                    / f.samplerate
                )

    def close(self):
        if self.stream:
            self.stream.abort()
            self.stream.close()
            self.stream = None
        if self.file:
            self.file.close()
            self.file = None
        self.ended = False
        self.position = self.duration = 0
        self.paused = False


@lru_cache(300)
def art(key):
    try:
        o = mutagen.File(key)
        pics = getattr(o, "pictures", []) or (
            o.tags.getall("APIC") if hasattr(o.tags, "getall") else []
        )
        if pics:
            im = Image.open(io.BytesIO(pics[0].data))
            im.thumbnail((500, 500))
            return im.convert("RGB")
    except Exception:
        pass
    for name in ("cover.jpg", "folder.jpg", "cover.png"):
        try:
            with Image.open(Path(key).parent / name) as im:
                im.thumbnail((500, 500))
                return im.convert("RGB")
        except Exception:
            pass
    return None


def rounded(im, w, h, r):
    im = ImageOps.fit(im, (w, h), method=Image.Resampling.LANCZOS).convert("RGBA")
    mask = Image.new("L", (w * 3, h * 3))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w * 3 - 1, h * 3 - 1), r * 3, 255)
    im.putalpha(mask.resize((w, h), Image.Resampling.LANCZOS))
    return ImageTk.PhotoImage(im)


class App(tk.Tk):
    def __init__(self, home=None):
        super().__init__()
        self.title(f"{APP_NAME} {APP_VERSION}")
        self.iconbitmap(str(ASSETS / "sora.ico"))
        self.geometry(
            "%dx%d"
            % (
                min(1270, self.winfo_screenwidth() - 60),
                min(832, self.winfo_screenheight() - 100),
            )
        )
        self.minsize(890, 590)
        self.home = home or Path(os.getenv("LOCALAPPDATA", Path.home())) / "SoraMusic"
        self.home.mkdir(exist_ok=True, parents=True)
        self.cfg = dict(
            theme="Светлая",
            fit="crop",
            scope="window",
            blur=0,
            custom=None,
            likes=[],
            lists={},
            tracks={},
            volume=0.58,
            opacity=0.32,
            repeat=0,
            shuffle=False,
            page="all",
        )
        self.file = self.home / "library.json"
        self.photo = None
        self.wall = self.home / "wall.jpg"
        try:
            old = json.loads(self.file.read_text("utf8"))
            self.cfg.update(old)
            if "fit" not in old and old.get("theme") == "Сумерки":
                self.cfg["theme"] = "Светлая"
        except (OSError, ValueError):
            pass
        try:
            self.photo = Image.open(self.wall).convert("RGB")
        except OSError:
            pass
        # Старые версии содержали демо-ключи с префиксом @. Не переносим их.
        self.cfg["tracks"] = {
            key: value
            for key, value in self.cfg.get("tracks", {}).items()
            if not str(key).startswith("@")
        }
        self.cfg["likes"] = [
            key for key in self.cfg.get("likes", []) if not str(key).startswith("@")
        ]
        self.cfg["lists"] = {
            name: [key for key in keys if not str(key).startswith("@")]
            for name, keys in self.cfg.get("lists", {}).items()
        }
        if "lyrics" in self.cfg:
            self.cfg["lyrics"] = {
                k: v for k, v in self.cfg["lyrics"].items() if not k.startswith("@")
            }
        if self.cfg.get("page") == "demo":
            self.cfg["page"] = "all"
        self.tracks = self.cfg["tracks"]
        self.data = self.tracks
        self.engine = Engine()
        self.engine.volume = self.cfg["volume"]
        self.lastvol = 0.6
        self.page = self.cfg["page"]
        self.current = None
        self.playlist = []
        self.history = []
        self.lefttop = 0
        self.top = 0
        self.visible = []
        self.panel = False
        self.detail = False
        self.picker = False
        self.picktop = 0
        self.tab = "Оформление"
        self.sub = "Темы"
        self.collapsed = False
        self.finding = False
        self.lyric_top = 0
        self.timerefs = []
        self.rows = 1
        self.sizing = False
        self.scanning = False
        self.inbox = queue.Queue()
        self.msg = ""
        self.msgid = None
        self.drag = None
        self.hover = None
        self.pending = None
        self.cv = tk.Canvas(self, highlightthickness=0)
        self.cv.pack(fill="both", expand=True)
        self.areas = []
        self.fonts = {}
        self.refs = []
        self.random_var = tk.BooleanVar(self)
        self.term = tk.StringVar()
        self.search = tk.Entry(
            self,
            borderwidth=0,
            highlightthickness=0,
            font=("Segoe UI", -14),
            textvariable=self.term,
        )
        self.term.trace_add("write", lambda *_: self.filter())
        self.search.bind("<FocusOut>", lambda e: self.redraw())
        self.search.bind("<FocusIn>", lambda e: self.redraw())
        self.search.bind("<Escape>", lambda e: self.find())
        self.search.bind("<Return>", lambda e: self.play_first())
        self.cv.bind("<Configure>", self.resize)
        self.cv.bind("<Button-1>", self.press)
        self.cv.bind("<Button-3>", self.context)
        self.cv.bind("<Motion>", self.motion)
        self.cv.bind("<B1-Motion>", self.motion)
        self.cv.bind("<ButtonRelease-1>", self.release)
        self.bind("<MouseWheel>", self.wheel)
        self.bind("<KeyPress>", self.keys)
        self.protocol("WM_DELETE_WINDOW", self.quit_app)
        self.palette()
        self.filter()
        self.after(100, self.tick)
        self.cv.bind("<Double-Button-1>", self.double)
        self.cv.bind("<Leave>", self.leave)
        self.lastpress = 0

    def save(self):
        try:
            tmp = self.file.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.cfg, ensure_ascii=False), "utf8")
            tmp.replace(self.file)
        except OSError:
            self.notify("Не удалось сохранить настройки")

    def quit_app(self):
        self.save()
        self.engine.close()
        for cache in (
            self.cover,
            self.glyph,
            self.wallpaper,
            self.composite,
            self.shadow,
            self.lyrics,
        ):
            cache.cache_clear()
        for job in self.tk.splitlist(self.tk.call("after", "info")):
            self.after_cancel(job)
        self.destroy()

    def metadata(self, k):
        return self.data[k]

    def choose(self, folder=False):
        if folder:
            d = filedialog.askdirectory(parent=self, title="Папка с музыкой")
            paths = [d] if d else []
        else:
            paths = filedialog.askopenfilenames(
                parent=self,
                title="Добавить треки",
                filetypes=[("Аудио", " ".join("*" + x for x in TYPES))],
            )
        if paths:
            self.add(paths)

    def add(self, paths):
        if self.scanning:
            return self.notify("Дождитесь окончания импорта")
        self.scanning = True
        self.redraw()

        def worker():
            found = {}
            bad = 0
            try:
                for path in map(Path, paths):
                    for p in discover_audio_files(path) if path.is_dir() else [path]:
                        if p.suffix.lower() not in TYPES:
                            continue
                        info = safe_metadata(p)
                        if info["duration"] > 0:
                            found[str(p.resolve())] = info
                        else:
                            bad += 1
            finally:
                self.inbox.put((found, bad))

        threading.Thread(target=worker, daemon=True).start()

    def filter(self):
        keys = {"all": self.tracks, "likes": self.cfg["likes"]}.get(
            self.page, self.cfg["lists"].get(self.page, [])
        )
        q = self.term.get().casefold().strip()
        self.visible = [
            k
            for k in keys
            if k in self.data
            and (
                not q or q in " ".join(str(v) for v in self.data[k].values()).casefold()
            )
        ]
        self.top = 0
        self.redraw()

    def show(self, p):
        if p == "demo":
            p = "all"
        self.page = self.cfg["page"] = p
        self.close_view()
        self.clear()
        self.save()

    def clear(self):
        self.term.set("")
        self.cv.focus_set()

    def like(self, k):
        arr = self.cfg["likes"]
        arr.remove(k) if k in arr else arr.insert(0, k)
        self.save()
        if self.page == "likes":
            self.visible = (
                [i for i in self.visible if i != k]
                if k not in arr
                else [k] + self.visible
            )
        self.redraw()

    def create_list(self, name=None):
        if name is None:
            name = simpledialog.askstring(
                "Плейлист", "Название плейлиста:", parent=self
            )
        name = (name or "").strip()
        if not name:
            return
        if name in ("demo", "likes", "all") or name in self.cfg["lists"]:
            return self.notify("Выберите другое название")
        self.collapsed = False
        self.cfg["lists"][name] = []
        self.lefttop = max(0, len(self.cfg["lists"]) + 1 - getattr(self, "maxleft", 4))
        self.show(name)
        return name

    def to_list(self, k, p):
        a = self.cfg["lists"][p]
        if k not in a:
            a.append(k)
            self.save()
            self.notify("Добавлено в «" + p[:26] + "»")
        else:
            self.notify("Уже есть в плейлисте")
        if self.page == p:
            self.filter()

    def new_with(self, k):
        p = self.create_list()
        if p:
            self.to_list(k, p)

    def remove_from_playlist(self, k):
        if self.page not in self.cfg["lists"]:
            return
        if k in self.cfg["lists"][self.page]:
            self.cfg["lists"][self.page].remove(k)
            self.filter()
            self.save()
            self.notify("Трек убран из плейлиста")

    def remove_from_library(self, k, confirm=True):
        if k not in self.tracks:
            return
        if confirm and not messagebox.askyesno(
            "Удалить трек",
            f"Удалить «{self.tracks[k]['title']}» из медиатеки и всех плейлистов?\nФайл на диске останется.",
            parent=self,
        ):
            return
        for playlist in [
            self.cfg["likes"],
            self.playlist,
            self.history,
            *self.cfg["lists"].values(),
        ]:
            playlist[:] = [value for value in playlist if value != k]
        if self.current == k:
            self.engine.close()
            self.current = None
        self.tracks.pop(k, None)
        self.cfg.get("lyrics", {}).pop(k, None)
        self.lyrics.cache_clear()
        self.hover = None
        self.filter()
        self.save()
        self.notify("Трек удалён из медиатеки")

    def remove(self, k):
        if self.page in self.cfg["lists"]:
            self.remove_from_playlist(k)
        else:
            self.remove_from_library(k)

    def delete_list(self):
        if messagebox.askyesno(
            "Удаление", "Удалить этот плейлист? Аудиофайлы останутся.", parent=self
        ):
            self.cfg["lists"].pop(self.page)
            self.show("all")

    def menu(self, k):
        menu = tk.Menu(
            self,
            tearoff=0,
            font=("Segoe UI", 10),
            bg=self.bar,
            fg=self.fg,
            activebackground=self.sel,
            activeforeground=self.ac,
        )
        menu.add_command(label="Слушать", command=lambda: self.play(k))
        menu.add_command(
            label="Из избранного" if k in self.cfg["likes"] else "В избранное",
            command=lambda: self.like(k),
        )
        menu.add_separator()
        menu.add_command(label="+  Новый плейлист", command=lambda: self.new_with(k))
        for name in self.cfg["lists"]:
            if k not in self.cfg["lists"][name]:
                menu.add_command(
                    label="В плейлист: " + name[:32],
                    command=lambda n=name: self.to_list(k, n),
                )
        if self.page in self.cfg["lists"]:
            menu.add_separator()
            menu.add_command(
                label="Убрать из плейлиста",
                command=lambda: self.remove_from_playlist(k),
            )
        if k in self.tracks:
            menu.add_separator()
            menu.add_command(
                label="Удалить из медиатеки",
                command=lambda: self.remove_from_library(k),
            )
        menu.tk_popup(self.winfo_pointerx(), self.winfo_pointery())

    def play_first(self):
        if self.visible:
            self.play(self.visible[0])
        elif self.page == "all":
            self.choose(True)

    def play(self, k, new=True):
        if new:
            self.playlist = self.visible[:]
            self.history = []
        if self.current and self.current != k and not new:
            self.history.append(self.current)
        try:
            self.engine.start(k)
        except Exception as e:
            self.current = None
            self.redraw()
            messagebox.showerror(
                "Не удалось воспроизвести",
                "Проверьте файл и устройство вывода.\n\n" + str(e),
                parent=self,
            )
            return
        self.current = k
        self.lyric_top = 0
        if k in self.visible:
            idx = self.visible.index(k)
            if not self.top <= idx < self.top + self.rows:
                self.top = idx
        self.redraw()

    def toggle(self):
        if not self.current:
            self.play_first()
        elif not self.engine.stream:
            self.play(self.current, False)
        else:
            self.engine.pause()
            self.redraw()

    def next(self, d=1, auto=False):
        if not self.current or not self.playlist:
            return self.play_first()
        q = self.playlist
        i = q.index(self.current) + d
        if auto and self.cfg["repeat"] == 2:
            k = self.current
        elif self.cfg["shuffle"] and len(q) > 1:
            if d < 0 and self.history:
                k = self.history.pop()
                self.current = None
            else:
                k = random.choice([v for v in q if v != self.current])
        elif i >= len(q) and auto and not self.cfg["repeat"]:
            self.engine.close()
            self.current = None
            self.redraw()
            return
        else:
            k = q[i % len(q)]
        self.play(k, False)

    def mode(self, name):
        self.cfg[name] = (self.cfg[name] + 1) % (3 if name == "repeat" else 2)
        self.save()
        self.redraw()

    def shuffle(self):
        if not self.visible:
            return
        self.cfg["shuffle"] = True
        self.play(random.choice(self.visible))

    def volume(self, v):
        self.engine.volume = self.cfg["volume"] = min(1, max(0, v))
        self.timeline()

    def mute(self):
        if self.engine.volume:
            self.lastvol = self.engine.volume
            self.volume(0)
        else:
            self.volume(self.lastvol)

    def palette(self):
        self.colors = (
            self.cfg["custom"]
            if self.cfg["theme"] == "Своя"
            else THEMES[self.cfg["theme"]]
        )
        (
            self.bg,
            self.side,
            self.bar,
            self.fg,
            self.muted,
            self.ac,
            self.sel,
            self.over,
            self.line,
            self.ink,
        ) = self.colors
        self.cv.configure(bg=self.bg)
        self.search.configure(
            bg=self.over,
            fg=self.fg,
            insertbackground=self.fg,
            selectbackground=self.sel,
            selectforeground=self.fg,
        )

    def set_theme(self, name):
        self.cfg["theme"] = name
        self.palette()
        self.save()
        self.redraw()

    def pick_background(self):
        p = filedialog.askopenfilename(
            parent=self,
            title="Фоновая картинка",
            filetypes=[("Изображения", "*.png *.jpg *.jpeg *.webp *.bmp")],
        )
        if p:
            self.background(p)

    def background(self, path):
        try:
            if path:
                with Image.open(path) as f:
                    f.thumbnail((3840, 2400))
                    im = ImageOps.exif_transpose(f).convert("RGB")
                    im.save(self.wall, quality=95)
                    self.photo = im
            else:
                self.wall.unlink(missing_ok=True)
                self.photo = None
            self.composite.cache_clear()
            self.wallpaper.cache_clear()
            self.redraw()
        except Exception as e:
            messagebox.showerror(
                "Фон", "Не удалось открыть изображение.\n" + str(e), parent=self
            )

    def notify(self, s):
        if self.msgid:
            self.after_cancel(self.msgid)
        self.msg = s
        self.redraw()
        self.msgid = self.after(2800, self.dismiss)

    def dismiss(self):
        self.msg = ""
        self.msgid = None
        self.redraw()

    def tick(self):
        if self.scanning and not self.inbox.empty():
            found, bad = self.inbox.get()
            self.scanning = False
            added = len(found.keys() - self.tracks.keys())
            self.tracks.update(found)
            self.show("all")
            self.notify(
                ("Новых треков: " + str(added) if found else "Аудиофайлы не найдены")
                + (" • Пропущено: " + str(bad) if bad else "")
            )
        if self.engine.ended:
            if self.engine.error:
                self.notify("Ошибка чтения трека")
                self.engine.close()
                self.current = None
                self.redraw()
            else:
                self.next(auto=True)
        if not self.drag:
            self.timeline()
        self.after(150, self.tick)

    def resize(self, event):
        self.redraw()

    def redraw(self):
        if not self.pending:
            self.pending = self.after_idle(self.draw)

    def face(self, size, weight=""):
        key = (size, weight)
        if key not in self.fonts:
            self.fonts[key] = font.Font(
                self,
                family={
                    "b": "Segoe UI Semibold",
                    "i": "Segoe MDL2 Assets",
                    "h": "Segoe UI",
                    "": "Segoe UI",
                }[weight],
                size=-size,
                weight="bold" if weight == "h" else "normal",
            )
        return self.fonts[key]

    def text(
        self, x, y, t, size=14, color=None, weight="", anchor="w", limit=0, tag="base"
    ):
        f = self.face(size, weight)
        t = str(t).replace("\n", " ").replace("\r", " ")
        if limit and f.measure(t) > limit:
            lo = 0
            hi = len(t)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if f.measure(t[:mid] + "…") > limit:
                    hi = mid - 1
                else:
                    lo = mid
            t = t[:lo] + "…"
        return self.cv.create_text(
            x, y, text=t, anchor=anchor, font=f, fill=color or self.fg, tags=tag
        )

    def icon(self, x, y, n, s=17, c=None, tag="base"):
        return self.text(x, y, chr(n), s, c, "i", "center", tag=tag)

    @lru_cache(240)
    def glyph(self, shape, w, h, c, r):
        scale = 6 if max(w, h) < 90 else 3
        W = w * scale
        H = h * scale
        mask = Image.new("L", (W, H))
        d = ImageDraw.Draw(mask)
        if shape == "rect":
            d.rounded_rectangle((0, 0, W - 1, H - 1), radius=r * scale, fill=255)
        elif shape == "disc":
            d.ellipse((0, 0, W - 1, H - 1), fill=255)
        elif shape in ("next", "prev", "play"):
            if shape != "play":
                d.rounded_rectangle(
                    (0, scale, scale * 3 - 1, H - scale - 1), scale, 255
                )
            d.polygon(
                [
                    (0 if shape == "play" else 3 * scale, H // 2),
                    (W - 1, 0),
                    (W - 1, H - 1),
                ],
                fill=255,
            )
            if shape in ("next", "play"):
                mask = ImageOps.mirror(mask)
        im = Image.new("RGBA", (w, h), c)
        im.putalpha(mask.resize((w, h), Image.Resampling.LANCZOS))
        return ImageTk.PhotoImage(im, master=self)

    def shape(self, x, y, w, h, c, r=0, shape="rect", tag="base"):
        w, h = round(w), round(h)
        if w <= 0 or h <= 0:
            return
        im = self.glyph(shape, w, h, c, r)
        (self.timerefs if tag == "time" else self.refs).append(im)
        return self.cv.create_image(round(x), round(y), anchor="nw", image=im, tags=tag)

    def box(self, x, y, w, h, c, r=0, tag="base"):
        if not r:
            return self.cv.create_rectangle(
                x, y, x + w, y + h, fill=c, outline="", tags=tag
            )
        return self.shape(x, y, w, h, c, r, "rect", tag)

    def circle(self, x, y, r, c, tag="base"):
        self.shape(x - r, y - r, r * 2, r * 2, c, 0, "disc", tag)

    def hit(self, x, y, w, h, fn, key=None):
        self.areas.append((x, y, x + w, y + h, fn, key))

    def area(self, e):
        return next(
            (
                a
                for a in reversed(self.areas)
                if a[0] <= e.x < a[2] and a[1] <= e.y < a[3]
            ),
            None,
        )

    def double(self, e):
        if e.y < 37 and e.x < self.W - 210:
            self.maximize()
        else:
            self.press(e)

    def leave(self, e):
        self.hover = None
        self.redraw()

    def press(self, e):
        self.cv.focus_set()
        if e.y < 37 and e.x < self.W - 210:
            self.move_window(e)
            return
        a = self.area(e)
        if a:
            if isinstance(a[4], str):
                self.drag = a
                self.motion(e)
            else:
                a[4]()

    def release(self, e):
        if self.drag:
            if self.drag[4] == "seek" and self.current:
                self.engine.seek(self.target)
            self.drag = None
            self.save()
            self.timeline()

    def context(self, e):
        a = self.area(e)
        if a and a[5]:
            self.menu(a[5])

    def motion(self, e):
        if self.drag:
            a = self.drag
            v = max(0, min(1, (e.x - a[0]) / (a[2] - a[0])))
            if a[4] == "volume":
                self.volume(v)
            elif a[4] == "seek":
                self.target = v * self.engine.duration
                self.timeline()
            elif a[4] == "opacity":
                self.cfg["opacity"] = round(v, 2)
                self.redraw()
            elif a[4] == "blur":
                self.cfg["blur"] = round(v * 24)
                self.redraw()
            elif a[4] == "scroll":
                self.top = round(
                    max(0, min(1, (e.y - a[1]) / (a[3] - a[1])))
                    * (len(self.visible) - self.rows)
                )
                self.redraw()
            return
        a = self.area(e)
        self.cv.config(cursor="hand2" if a else "")
        k = a[5] if a else None
        if self.hover != k:
            self.hover = k
            self.redraw()

    def wheel(self, e):
        step = -1 if e.delta > 0 else 1
        if self.picker:
            self.picktop += step * 3
            self.redraw()
            return
        if self.detail:
            self.lyric_top += step * 3
            self.redraw()
            return
        if self.panel:
            return
        if e.x_root - self.winfo_rootx() < self.L:
            self.lefttop += step
        else:
            self.top += step * 3
        self.redraw()

    def keys(self, e):
        if e.widget == self.search or e.widget.winfo_toplevel() != self:
            return
        if e.keysym == "Escape":
            self.close_view()
            self.clear()
            self.redraw()
        elif self.picker:
            return
        elif e.keysym == "space":
            self.toggle()
        elif e.keysym in ("Left", "Right"):
            d = 1 if e.keysym == "Right" else -1
            if e.state & 4:
                self.next(d)
            else:
                self.engine.seek(self.engine.position + d * 5)
        elif e.keysym in ("Up", "Down"):
            self.volume(self.engine.volume + (0.05 if e.keysym == "Up" else -0.05))
        elif e.state & 4 and e.keycode == 70:
            self.find()
        elif e.state & 4 and e.keycode == 79:
            self.choose()

    def frame(self):
        # Keep the native sizing border, snap, system menu and taskbar entry.
        self.update_idletasks()
        u = ct.windll.user32
        h = self.hwnd = u.GetParent(self.winfo_id())
        u.SetWindowLongW(h, -16, u.GetWindowLongW(h, -16) & ~0x00C00000)
        u.SetWindowPos(h, 0, 0, 0, 0, 0, 0x27)
        ct.windll.dwmapi.DwmSetWindowAttribute(h, 20, ct.byref(ct.c_int(1)), 4)

    def move_window(self, e):
        if not hasattr(self, "hwnd"):
            return
        u = ct.windll.user32
        u.ReleaseCapture()
        u.PostMessageW(self.hwnd, 0xA1, 2, (e.y_root << 16) | (e.x_root & 65535))

    def maximize(self):
        if hasattr(self, "hwnd"):
            u = ct.windll.user32
            u.ShowWindow(self.hwnd, 9 if u.IsZoomed(self.hwnd) else 3)

    def minimize(self):
        if hasattr(self, "hwnd"):
            ct.windll.user32.ShowWindow(self.hwnd, 6)

    def close_view(self):
        self.picker = self.finding = self.detail = self.panel = False
        self.cv.focus_set()
        self.redraw()

    def find(self):
        active = self.finding
        self.close_view()
        self.finding = not active
        self.clear()
        if self.finding:
            self.after_idle(self.search.focus_set)

    def settings(self):
        was = self.panel
        self.close_view()
        self.panel = not was
        self.clear()

    def details(self):
        was = self.detail
        self.close_view()
        self.detail = not was
        self.lyric_top = 0
        self.redraw()

    def set_option(self, name, value):
        self.cfg[name] = value
        self.save()
        self.redraw()

    def more(self):
        menu = tk.Menu(
            self,
            tearoff=False,
            font=("Segoe UI", 11),
            bg=self.bar,
            fg=self.fg,
            activebackground=self.sel,
            activeforeground=self.fg,
        )
        for label, fn in [
            ("Добавить файлы…     Ctrl+O", self.choose),
            ("Добавить папку…", lambda: self.choose(True)),
            ("Найти в списке…       Ctrl+F", self.find),
            ("Создать плейлист…", self.create_list),
        ]:
            menu.add_command(label=label, command=fn)
        if self.page in self.cfg["lists"]:
            menu.add_command(label="Выбрать треки…", command=self.open_picker)
            menu.add_command(label="Удалить плейлист…", command=self.delete_list)
        menu.add_separator()
        menu.add_checkbutton(
            label="В случайном порядке",
            variable=self.random_var,
            command=lambda: self.mode("shuffle"),
        )
        menu.add_command(
            label="Повтор: " + ["выкл.", "все", "один"][self.cfg["repeat"]],
            command=lambda: self.mode("repeat"),
        )
        menu.add_command(label="Настройки", command=self.settings)
        menu.tk_popup(self.winfo_rootx() + self.W - 295, self.winfo_rooty() + 34)

    def title_buttons(self):
        return [
            (179, 0xE721, self.find),
            (150, 0xE712, self.more),
            (121, 0xE713, self.settings),
            (75, 0xE921, self.minimize),
            (46, 0xE922, self.maximize),
            (18, 0xE8BB, self.quit_app),
        ]

    def titlebar(self):
        w = self.W
        c = "#c2c9d6"
        self.box(0, 0, w, 37, "#1b2026")
        self.text(14, 17, APP_NAME, 16, c, "h")
        self.box(w - 99, 8, 1, 18, "#545b67")
        self.random_var.set(self.cfg["shuffle"])
        for dx, ic, func in self.title_buttons():
            self.icon(w - dx, 17, ic, 14 if dx > 100 else 11, c)
            self.hit(w - dx - 14, 0, 29, 37, func)
        if self.finding:
            self.search.place(x=w - 493, y=5, width=290, height=27)
            self.search.lift()
        else:
            self.search.place_forget()

    @lru_cache(150)
    def cover(self, key, s, r):
        return rounded(art(key), s, s, r)

    def cover_at(self, x, y, k, s, r=8):
        if k and art(k) is not None:
            image = self.cover(k, s, r)
            self.refs.append(image)
            self.cv.create_image(x, y, image=image, anchor="nw")
        else:
            self.box(x, y, s, s, self.line, r)
            self.icon(x + s / 2, y + s / 2, 0xE8D6, int(s * 0.45), self.muted)

    @lru_cache(2)
    def composite(self, w, h, fit, blur):
        if fit == "fit":
            im = ImageOps.fit(self.photo, (w, h)).filter(ImageFilter.GaussianBlur(28))
            v = ImageOps.contain(self.photo, (w, h))
            im.paste(v, ((w - v.width) // 2, (h - v.height) // 2))
        elif fit == "stretch":
            im = self.photo.resize((w, h), Image.Resampling.LANCZOS)
        else:
            im = ImageOps.fit(self.photo, (w, h))
        return im.filter(ImageFilter.GaussianBlur(blur)) if blur else im

    @lru_cache(2)
    def wallpaper(self, w, h, fit, blur, op, bg, side, bar, l, b):
        im = self.composite(w, h, fit, blur)
        base = Image.new("RGB", (w, h), bg)
        d = ImageDraw.Draw(base)
        if l:
            d.rectangle((0, 0, l - 1, h), side)
        if b < h:
            d.rectangle((0, b, w, h), bar)
        return ImageTk.PhotoImage(Image.blend(base, im, op), master=self)

    def draw(self):
        self.pending = None
        w = self.W = self.cv.winfo_width()
        h = self.H = self.cv.winfo_height()
        if w < 700 or h < 460:
            return
        self.L = l = 200 if w >= 1050 else 180
        self.B = b = h - 78
        self.cv.delete("all")
        self.areas = []
        self.refs = []
        self.box(0, 37, l, b - 37, self.side)
        self.box(0, b, w, 78, self.bar)
        if self.photo:
            full = self.cfg["scope"] == "window"
            x = 0 if full else l
            imm = self.wallpaper(
                w - x,
                (h if full else b) - 37,
                self.cfg["fit"],
                self.cfg["blur"],
                self.cfg["opacity"],
                self.bg,
                self.side,
                self.bar,
                l if full else 0,
                b - 37,
            )
            self.cv.create_image(x, 37, image=imm, anchor="nw")
        self.titlebar()
        if self.detail:
            self.song_ui()
        else:
            self.sidebar()
            if self.panel:
                self.settings_ui()
            else:
                self.library()
        if self.detail:
            self.box(0, b, w, 78, "#13202c")
            fg, bar, muted, line = self.fg, self.bar, self.muted, self.line
            self.fg, self.bar, self.muted, self.line = (
                "#d9e3ef",
                "#13202c",
                "#b3c4d8",
                "#48596d",
            )
            self.bottom()
            self.fg, self.bar, self.muted, self.line = fg, bar, muted, line
        else:
            self.bottom()
        if self.msg or self.scanning:
            msg = "Добавление музыки…" if self.scanning else self.msg
            mw = self.face(14).measure(msg) + 45
            self.box((w - mw) // 2, b - 56, mw, 40, self.fg, 10)
            self.text(w / 2, b - 37, msg, 14, self.bg, anchor="center")
        if self.picker:
            self.picker_ui()

    def sidebar(self):
        l = self.L
        for i, (name, p, ic) in enumerate(
            [("Все треки", "all", 0xE8D6), ("Избранное", "likes", 0xEB52)]
        ):
            y = 69 + 41 * i
            if self.page == p and not self.panel:
                self.box(4, y - 19, l - 14, 38, self.sel, 9)
            self.icon(23, y, ic, 17 if not i else 15, self.fg)
            self.text(43, y - 1, name, 16)
            self.hit(4, y - 20, l - 10, 40, lambda p=p: self.show(p))
        self.text(12, 147, "Плейлисты", 15, self.fg, "b")
        self.icon(107, 148, 0xE70D if self.collapsed else 0xE70E, 13)
        self.hit(6, 129, 124, 34, self.collapse)
        self.circle(l - 22, 147, 9, self.line)
        self.icon(l - 22, 147, 0xE710, 10, self.fg)
        self.hit(l - 41, 130, 37, 33, self.create_list)
        if self.collapsed:
            return
        lists = [
            (name, name, keys[0] if keys else None)
            for name, keys in self.cfg["lists"].items()
        ]
        self.maxleft = max(1, (self.B - 162) // 57)
        self.lefttop = max(0, min(self.lefttop, len(lists) - self.maxleft))
        for i, (p, title, k) in enumerate(
            lists[self.lefttop : self.lefttop + self.maxleft]
        ):
            y = 190 + i * 57
            if self.page == p:
                self.box(4, y - 27, l - 14, 54, self.sel, 9)
            self.cover_at(12, y - 20, k, 40, 8)
            self.text(63, y - 1, title, 16, limit=l - 81)
            self.hit(4, y - 27, l - 14, 54, lambda p=p: self.show(p))

    def collapse(self):
        self.collapsed = not self.collapsed
        self.redraw()

    def library(self):
        w = self.W
        l = self.L
        b = self.B
        size = 169 if self.H >= 734 else 126
        tx = l + 64 + size
        p = self.page
        title = {"all": "Все треки", "likes": "Избранное"}.get(p, p)
        key = self.visible[0] if self.visible else None
        self.cover_at(l + 28, 51, key, size, 16)
        self.text(tx, 78, title, 23, self.fg, "b", limit=w - tx - 35)
        sub = self.count(len(self.visible))
        self.text(tx, 111, sub, 15, self.muted, limit=w - tx - 35)
        if self.visible:
            self.hit(l + 28, 51, size, size, self.play_first)
        if p == "all":
            self.button(tx, 137, 151, "Добавить файлы", self.choose)
            self.button(tx + 161, 137, 155, "Добавить папку", lambda: self.choose(True))
        elif p in self.cfg["lists"]:
            self.button(tx, 137, 165, "Выбрать треки", self.open_picker)
            self.icon(tx + 195, 155, 0xE74D, 17, self.muted)
            self.hit(tx + 175, 136, 40, 39, self.delete_list)
        y = 51 + size + 45
        al = w - 241
        like = w - 129
        clock = w - 70
        mn = w - 270
        self.text(l + 39, y - 19, "#", 13, self.muted)
        self.text(l + 86, y - 19, "Название", 14, self.muted)
        self.text(al, y - 19, "Альбом", 14, self.muted)
        self.text(like, y - 19, "Любимые", 12, self.muted, anchor="center")
        self.icon(clock, y - 19, 0xE823, 15, self.muted)
        self.box(l + 10, y - 1, w - l - 10, 1, self.line)
        rh = 61 if self.H >= 780 else 54
        self.rows = max(1, (b - y) // rh)
        self.top = max(0, min(self.top, len(self.visible) - self.rows))
        if not self.visible:
            msg = (
                "Ничего не найдено"
                if self.term.get()
                else "Здесь появятся треки, отмеченные сердцем"
                if p == "likes"
                else "Добавьте файлы или папку с музыкой"
                if p == "all"
                else "Выберите треки для плейлиста"
            )
            self.text((w + l) / 2, (y + b) / 2, msg, 16, self.muted, anchor="center")
            return
        for j, k in enumerate(self.visible[self.top : self.top + self.rows]):
            m = self.data[k]
            cy = y + rh * j + rh // 2 + 2
            active = k == self.current
            over = k == self.hover
            if active or over:
                self.box(l + 20, cy - rh // 2, w - l - 32, rh - 1, self.over, 10)
            if active or over:
                if active and not self.engine.paused:
                    self.pause_bars(l + 48, cy, self.fg)
                else:
                    self.shape(l + 41, cy - 8, 15, 16, self.fg, shape="play")
            else:
                self.text(l + 39, cy, self.number(self.top + j + 1), 14, self.muted)
            self.icon(mn, cy, 0xE712, 17, self.fg if active or over else self.muted)
            self.cover_at(l + 87, cy - 22, k, 43)
            self.text(
                l + 144,
                cy - 10,
                m["title"],
                15,
                self.ac if active else self.fg,
                limit=mn - l - 170,
            )
            self.text(
                l + 144,
                cy + 10,
                m["artist"],
                13,
                self.ac if active else self.muted,
                limit=mn - l - 170,
            )
            self.text(
                al,
                cy,
                m["album"] if m["album"] != "Без альбома" else "Нет",
                14,
                self.muted,
                limit=82,
            )
            self.heart(like, cy, k)
            self.text(
                clock,
                cy,
                self.clock(m["duration"]),
                14,
                self.muted,
                anchor="center",
            )
            self.hit(
                l + 20,
                cy - rh // 2,
                w - l - 32,
                rh,
                lambda k=k: self.row_click(k),
                k,
            )
            self.hit(like - 20, cy - 20, 40, 40, lambda k=k: self.like(k), k)
            self.hit(mn - 20, cy - 20, 40, 40, lambda k=k: self.menu(k), k)
        if len(self.visible) > self.rows:
            length = b - y - 15
            thumb = max(30, length * self.rows / len(self.visible))
            self.box(
                w - 8,
                y + (length - thumb) * self.top / (len(self.visible) - self.rows),
                7,
                thumb,
                self.line,
                3,
            )
            self.hit(w - 14, y, 14, length, "scroll")

    def number(self, n):
        return "%02d" % n

    def clock(self, seconds):
        return format_seconds(seconds)

    def shown_volume(self):
        return self.engine.volume

    def row_click(self, k):
        if self.current == k:
            self.toggle()
        else:
            self.play(k)

    @staticmethod
    def count(n):
        return (
            str(n)
            + " "
            + (
                "треков"
                if 11 <= n % 100 <= 14
                else "трек"
                if n % 10 == 1
                else "трека"
                if 2 <= n % 10 <= 4
                else "треков"
            )
        )

    def heart(self, x, y, k):
        self.icon(x, y, 0xEB52 if k in self.cfg["likes"] else 0xEB51, 18, self.fg)

    def pause_bars(self, x, y, c):
        for dx in (-5, 1):
            self.box(x + dx, y - 7, 4, 14, c, 1.7)

    def now(self):
        return self.current or (self.visible[0] if self.visible else None)

    def bottom(self):
        w = self.W
        b = self.B
        c = w // 2
        y = b + 43
        hx = 240 if w > 1050 else 205
        k = self.now()
        color = self.fg
        if k:
            self.cover_at(19, y - 27, k, 54, 27)
            self.text(87, y - 9, self.data[k]["title"], 14, color, "b", limit=hx - 110)
            self.text(
                87, y + 10, self.data[k]["artist"], 12, self.muted, limit=hx - 110
            )
            self.heart(hx, y, k)
            self.hit(12, b + 9, hx - 35, 68, self.details)
            self.hit(hx - 19, y - 20, 39, 40, lambda: self.like(k))
        else:
            self.cover_at(19, y - 27, None, 54, 27)
            self.text(87, y, "Выберите трек", 14, self.muted)
        cy = b + 29
        self.transport(c, cy, color)
        self.half = min(round(w * 0.212), c - hx - 73)
        if self.current:
            self.hit(c - self.half, b + 50, self.half * 2, 27, "seek")
        self.hit(w - 122, y - 16, 92, 31, "volume")
        self.hit(w - 167, y - 21, 41, 42, self.mute)
        self.timeline()

    def transport(self, c, cy, color):
        self.skip_button(c - 45, cy, color, -1)
        self.skip_button(c + 45, cy, color, 1)
        self.play_button(c, cy, color, self.toggle)

    def skip_button(self, x, cy, color, d):
        self.shape(x - 8, cy - 9, 16, 18, color, shape="next" if d > 0 else "prev")
        self.hit(x - 20, cy - 21, 40, 42, lambda: self.next(d))

    def play_button(self, x, cy, color, fn):
        self.circle(x, cy, 17.5, color)
        self.hit(x - 21, cy - 21, 42, 42, fn)
        if self.current and not self.engine.paused:
            self.pause_bars(x, cy, self.bar)
        else:
            self.shape(x - 4, cy - 7, 11, 14, self.bar, shape="play")

    def slider(self, x, y, w, v, tag="base"):
        v = min(1, max(0, v))
        self.box(x, y - 2, w, 4, self.line, 2, tag)
        self.box(x, y - 2, w * v, 4, self.fg, 2, tag)
        self.circle(x + w * v, y, 6.5, self.fg, tag)

    def timeline(self):
        if not hasattr(self, "half"):
            return
        if self.detail:
            colors = self.fg, self.bar, self.muted, self.line
            self.fg, self.bar, self.muted, self.line = (
                "#d9e3ef",
                "#13202c",
                "#b3c4d8",
                "#48596d",
            )
        self.cv.delete("time")
        self.timerefs = []
        v = self.shown_volume()
        k = self.now()
        duration = (
            self.engine.duration
            if self.current
            else self.data[k]["duration"]
            if k
            else 0
        )
        pos = (
            self.target
            if self.drag and self.drag[4] == "seek"
            else self.engine.position
        )
        self.draw_sliders(pos, duration, v)

        if self.detail:
            self.fg, self.bar, self.muted, self.line = colors

    def draw_sliders(self, pos, duration, v):
        c = self.W // 2
        y = self.B + 61
        h = self.half
        self.slider(c - h, y, 2 * h, pos / duration if duration else 0, "time")
        self.text(
            c - h - 12, y, self.clock(pos), 13, self.muted, anchor="e", tag="time"
        )
        self.text(c + h + 12, y, self.clock(duration), 13, self.muted, tag="time")
        self.icon(
            self.W - 145, self.B + 43, 0xE767 if v else 0xE74F, 16, self.fg, "time"
        )
        self.slider(self.W - 122, self.B + 43, 92, v, "time")

    def button(self, x, y, w, label, fn, active=False, h=36):
        self.box(x, y, w, h, self.line, 8)
        self.box(x + 1, y + 1, w - 2, h - 2, self.fg if active else self.over, 7)
        self.text(
            x + w / 2,
            y + h / 2 - 1,
            label,
            14,
            self.bg if active else self.fg,
            "b" if active else "",
            "center",
            limit=w - 9,
        )
        self.hit(x, y, w, h, fn)

    def change_color(self, index, value=None):
        if not value:
            value = colorchooser.askcolor(
                self.colors[index], parent=self, title="Цвет элемента"
            )[1]
        if value:
            p = self.cfg["custom"] = list(self.colors)
            p[index] = value
            self.set_theme("Своя")

    def settings_ui(self):
        x = self.L + 34
        w = self.W - x - 34
        compact = self.B < 665
        self.icon(x + 12, 80, 0xE72B, 20)
        self.hit(x - 12, 54, 53, 54, self.settings)
        self.text(x + 53, 79, "Настройки", 30, self.fg, "h")
        sy = 126 if compact else 147
        for xx, name in [(x, "Основные"), (x + 120, "Оформление")]:
            self.text(xx, sy, name, 18, self.fg, "h")
            self.hit(xx, sy - 22, 113, 45, lambda n=name: self.change_tab(n))
            if self.tab == name:
                self.box(xx, sy + 24, self.face(18, "h").measure(name), 3, self.fg)
        self.box(x, sy + 32, w, 1, self.line)
        if self.tab == "Основные":
            self.text(x, sy + 78, "Медиатека", 21, self.fg, "h")
            self.button(x, sy + 112, 175, "Добавить файлы", self.choose)
            self.button(
                x + 186, sy + 112, 175, "Добавить папку", lambda: self.choose(True)
            )
            self.text(x, sy + 196, "Воспроизведение", 21, self.fg, "h")
            self.button(
                x,
                sy + 228,
                183,
                "Случайный порядок",
                lambda: self.mode("shuffle"),
                self.cfg["shuffle"],
            )
            self.button(
                x + 195,
                sy + 228,
                185,
                "Повтор: " + ["выкл.", "все", "один"][self.cfg["repeat"]],
                lambda: self.mode("repeat"),
                self.cfg["repeat"],
            )
            self.text(
                x,
                sy + 309,
                "Пробел — пауза     ← / → — перемотка     ↑ / ↓ — громкость     Ctrl+F — поиск",
                15,
                limit=w,
            )
            return
        if not compact:
            self.text(x, 222, "Оформление", 22, self.fg, "h")
        top = 180 if compact else 255
        self.box(x, top, 404, 46, self.line, 9)
        self.box(x + 1, top + 1, 402, 44, self.bg, 8)
        for i, tab in enumerate(["Темы", "Обои"]):
            xx = x + 4 + 198 * i
            sel = self.sub == tab
            if sel:
                self.box(xx, top + 4, 198, 38, self.fg, 6)
            self.text(
                xx + 99, top + 22, tab, 17, self.bg if sel else self.fg, "h", "center"
            )
            self.hit(xx, top + 4, 198, 38, lambda v=tab: self.subtab(v))
        y = top + 60
        cardh = self.B - y - 18
        if self.sub == "Темы":
            width = min(166, (w - 64) // 4)
            row = 48 if compact else 57
            self.box(x, y, w, 2 * row + 56, self.over, 12)
            self.text(x + 18, y + 19, "Выберите тему", 14, self.muted, "b")
            for j, (name, p) in enumerate(THEMES.items()):
                xx = x + 18 + (j % 4) * (width + 8)
                yy = y + 38 + (j // 4) * row
                active = self.cfg["theme"] == name
                self.box(xx, yy, width, row - 8, self.fg if active else self.line, 9)
                self.box(xx + 2, yy + 2, width - 4, row - 12, self.bg, 7)
                self.box(xx + 11, yy + 10, 34, row - 28, p[1], 4)
                self.box(xx + 24, yy + 10, 21, row - 28, p[7], 3)
                self.box(xx + 24, yy + row - 23, 21, 5, p[5], 2)
                self.text(
                    xx + 55, yy + row / 2 - 5, name, 14, self.fg, "b", limit=width - 60
                )
                self.hit(xx, yy, width, row - 8, lambda n=name: self.set_theme(n))
            ty = y + 2 * row + (71 if compact else 80)
            self.text(x, ty, "Своя тема", 19, self.fg, "h")
            if self.cfg["custom"]:
                self.button(
                    x + 135,
                    ty - 16,
                    118,
                    "Применить",
                    lambda: self.set_theme("Своя"),
                    self.cfg["theme"] == "Своя",
                    32,
                )
            names = [
                "Фон",
                "Меню",
                "Плеер",
                "Текст",
                "Подписи",
                "Акцент",
                "Выделение",
                "Строка",
            ]
            cols = 4
            hh = 29 if compact else 44
            for i, name in enumerate(names):
                xx = x + (i % cols) * (width + 8)
                yy = ty + 23 + (i // cols) * (hh + 6)
                self.box(xx, yy, width, hh, self.over, 7)
                self.box(xx + 10, yy + hh / 2 - 10, 21, 21, self.line, 5)
                self.box(xx + 11, yy + hh / 2 - 9, 19, 19, self.colors[i], 4)
                self.text(xx + 40, yy + hh / 2 - 1, name, 14, limit=width - 43)
                self.hit(xx, yy, width, hh, lambda i=i: self.change_color(i))
        else:
            self.button(x, y, 173, "Выбрать картинку", self.pick_background)
            self.button(x + 183, y, 108, "Убрать", lambda: self.background(None))
            self.button(
                x + 314,
                y,
                123,
                "Всё окно",
                lambda: self.set_option("scope", "window"),
                self.cfg["scope"] == "window",
            )
            self.button(
                x + 445,
                y,
                140,
                "Только список",
                lambda: self.set_option("scope", "list"),
                self.cfg["scope"] == "list",
            )
            for j, (key, label) in enumerate(
                [
                    ("crop", "Заполнить"),
                    ("fit", "Вписать с размытием"),
                    ("stretch", "Растянуть"),
                ]
            ):
                self.button(
                    x + 198 * j,
                    y + 50,
                    190,
                    label,
                    lambda k=key: self.set_option("fit", k),
                    self.cfg["fit"] == key,
                )
            for j, (key, label, scale) in enumerate(
                [("opacity", "Видимость", 1), ("blur", "Размытие", 24)]
            ):
                yy = y + 125 + j * 70
                val = self.cfg[key] / scale
                self.text(x, yy, label, 15, self.fg, "b")
                self.text(
                    x + 268, yy, str(round(val * 100)) + " %", 14, self.fg, anchor="e"
                )
                self.slider(x + 8, yy + 29, 252, val)
                self.hit(x + 8, yy + 12, 252, 35, key)
            if self.photo:
                pw = min(w - 315, 572, int((cardh - 119) * 1.6))
                ph = round(pw / 1.6)
                xx = x + 315
                yy = y + 110
                self.box(xx - 2, yy - 2, pw + 4, ph + 4, self.line, 10)
                im = self.composite(
                    pw, ph, self.cfg["fit"], round(self.cfg["blur"] * 0.45)
                )
                prev = rounded(im, pw, ph, 9)
                self.refs.append(prev)
                self.cv.create_image(xx, yy, image=prev, anchor="nw")

    def change_tab(self, tab):
        self.tab = tab
        self.redraw()

    def subtab(self, tab):
        self.sub = tab
        self.redraw()

    def open_picker(self):
        if self.page not in self.cfg["lists"]:
            return
        self.picker = True
        self.picktop = 0
        self.finding = False
        self.clear()
        self.redraw()

    def pick_song(self, k):
        lst = self.cfg["lists"][self.page]
        if k in lst:
            lst.remove(k)
        else:
            lst.append(k)
        self.filter()
        self.save()

    @lru_cache(4)
    def shadow(self, w, h):
        im = Image.new("RGBA", (w + 60, h + 60))
        ImageDraw.Draw(im).rounded_rectangle(
            (30, 34, w + 30, h + 34), 16, (0, 0, 0, 92)
        )
        return ImageTk.PhotoImage(im.filter(ImageFilter.GaussianBlur(12)), master=self)

    def picker_ui(self):
        w = 354
        h = 456
        x = (self.W - w) // 2
        y = (self.H - h) // 2
        self.hit(0, 37, self.W, self.H - 37, self.close_view)
        self.hit(x, y, w, h, lambda: None)
        self.cv.create_image(x - 30, y - 30, image=self.shadow(w, h), anchor="nw")
        self.box(
            x, y, w, h, self.ink if self.cfg["theme"] == "Светлая" else self.bar, 16
        )
        self.icon(x + w - 28, y + 29, 0xE711, 18, self.muted)
        self.hit(x + w - 50, y + 8, 45, 45, self.close_view)
        self.text(x + 24, y + 57, "Треки плейлиста", 22, self.fg, "h")
        self.text(x + 24, y + 95, self.page, 16, self.muted, limit=300)
        songs = list(self.data)
        if not songs:
            self.text(x + 24, y + 152, "В медиатеке пока нет треков", 15, self.muted)
            self.button(x + 24, y + 188, 180, "Добавить файлы", self.choose)
        self.picktop = max(0, min(self.picktop, len(songs) - 6))
        for i, k in enumerate(songs[self.picktop : self.picktop + 6]):
            cy = y + 136 + i * 54
            self.cover_at(x + 24, cy - 20, k, 40)
            self.text(
                x + 76, cy - 9, self.data[k]["title"], 15, self.fg, "b", limit=210
            )
            self.text(
                x + 76, cy + 10, self.data[k]["artist"], 12, self.muted, limit=210
            )
            self.circle(
                x + w - 39,
                cy,
                7,
                self.fg if k in self.cfg["lists"][self.page] else self.muted,
            )
            if k not in self.cfg["lists"][self.page]:
                self.circle(x + w - 39, cy, 5.5, self.over)
            self.hit(x + 12, cy - 25, w - 24, 50, lambda k=k: self.pick_song(k))

    @lru_cache(40)
    def lyrics(self, k):
        if not k:
            return ""
        if k in self.cfg.get("lyrics", {}):
            return self.cfg["lyrics"][k]
        for ending in (".lrc", ".txt"):
            f = Path(k).with_suffix(ending)
            try:
                if f.stat().st_size < 1000000:
                    return re.sub(
                        r"\[\d+:\d+(?:\.\d+)?\]", "", f.read_text("utf-8-sig")
                    )
            except (OSError, UnicodeError):
                pass
        try:
            tags = mutagen.File(k).tags
            if hasattr(tags, "getall") and tags.getall("USLT"):
                return tags.getall("USLT")[0].text
            for name in ("lyrics", "unsyncedlyrics"):
                if name in tags:
                    return str(tags[name][0])
        except Exception:
            pass
        return "Текст песни не найден. Положите рядом с треком файл .lrc или .txt с таким же именем."

    def song_ui(self):
        w = self.W
        h = self.B - 37
        k = self.now()
        bg = "#13202c"
        fg = "#f4f6fc"
        muted = "#bdcbd9"
        edge = "#394654"
        self.box(0, 37, w, h, bg)
        self.icon(32, 67, 0xE72B, 20, muted)
        self.hit(6, 39, 58, 56, self.details)
        if not k:
            return
        s = min(338, int(w * 0.30), int(h * 0.58))
        x = int(w * 0.517)
        cw = w - x - 38
        y = 37 + h // 2
        ty = y - min(220, int(h * 0.43))
        xx = int(w * 0.26) - s // 2
        self.cv.create_image(
            xx - 30, y - s // 2 - 30, image=self.shadow(s, s), anchor="nw"
        )
        self.cover_at(xx, y - s // 2, k, s, 5)
        self.text(x, ty, self.data[k]["title"], min(32, w // 44), fg, "h", limit=cw)
        self.text(x, ty + 44, self.data[k]["artist"], 17, muted, limit=cw)
        self.box(x, ty + 78, cw, 1, edge)
        self.text(x, ty + 113, "Текст песни", 17, fg, "b")
        self.hit(x + cw - 159, ty + 95, 158, 42, self.load_lyrics)
        self.text(x + cw - 5, ty + 113, "Открыть файл…", 14, muted, anchor="e")
        ly = ty + 139
        lh = min(self.B - ly - 28, 315)
        self.box(x, ly, cw, lh, edge, 20)
        self.box(x + 1, ly + 1, cw - 2, lh - 2, bg, 19)
        lines = []
        f = self.face(18)
        count = max(1, (lh - 32) // 30)
        for part in self.lyrics(k).splitlines():
            while len(part) > 1 and f.measure(part[:160]) > cw - 50:
                n = min(160, len(part))
                while n > 1 and f.measure(part[:n]) > cw - 50:
                    n -= 1
                at = part.rfind(" ", 0, n)
                n = at if at > 0 else n
                lines.append(part[:n])
                part = part[n:].lstrip()
            lines.append(part)
        self.lyric_top = max(0, min(self.lyric_top, len(lines) - count))
        for i, line in enumerate(lines[self.lyric_top : self.lyric_top + count]):
            self.text(x + 24, ly + 33 + i * 30, line, 18, fg, limit=cw - 43)

    def load_lyrics(self):
        p = filedialog.askopenfilename(
            parent=self, title="Текст песни", filetypes=[("Текст", "*.txt *.lrc")]
        )
        k = self.now()
        if p and k:
            try:
                text = Path(p).read_text("utf-8-sig")[:80000]
                self.cfg.setdefault("lyrics", {})[k] = re.sub(
                    r"\[\d+:\d+(?:\.\d+)?\]", "", text
                )
                self.lyrics.cache_clear()
                self.lyric_top = 0
                self.save()
                self.redraw()
            except (OSError, UnicodeError):
                messagebox.showerror(
                    "Текст песни",
                    "Не удалось прочитать файл в кодировке UTF-8.",
                    parent=self,
                )


def roman(n):
    """Римская запись числа. Ноль — «N» (nulla)."""
    out = ""
    for value, sign in zip(
        (1000, 900, 500, 400, 100, 90, 50, 40, 10, 9, 5, 4, 1),
        ("M", "CM", "D", "CD", "C", "XC", "L", "XL", "X", "IX", "V", "IV", "I"),
    ):
        out += sign * (n // value)
        n %= value
    return out or "N"


class WorseApp(App):
    """Намеренно неудобный интерфейс. Обычный: --normal."""

    TIPS = (
        "Совет: музыку лучше слушать ушами",
        "Совет: если трек закончился, он закончился",
        "Совет: тишина тоже поддерживается",
        "Совет: этот совет можно не читать",
        "Нотное давление в норме. Продолжайте",
    )
    TIP_TICKS = 300  # tick() срабатывает каждые 150 мс
    GAUGE_TICKS = 20
    RING = 12  # треков на одном обороте

    def __init__(self, home=None):
        super().__init__(home)
        # Углы окна: слева сверху, слева снизу, справа сверху.
        self.order = ["next", "prev", "play"]
        self.armed = None
        self.wish = None
        self.sync = None
        self.spin = 0
        self.ticks = 0
        self.gauges = {"Нотное давление": 0.7, "Влажность баса": 0.4, "Запас «ля»": 0.9}

    def face(self, size, weight=""):
        if weight == "i":
            return super().face(size, weight)
        key = (size, weight)
        if key not in self.fonts:
            self.fonts[key] = font.Font(
                self,
                family="Times New Roman" if size % 2 else "Comic Sans MS",
                size=-size,
                weight="bold" if weight else "normal",
            )
        return self.fonts[key]

    def number(self, n):
        return roman(n)

    def clock(self, seconds):
        return ":".join(roman(v) for v in divmod(max(0, int(seconds or 0)), 60))

    def title_buttons(self):
        # Первое число — координата x от левого края.
        return [
            (179, 0xE8BB, self.ask_quit),
            (150, 0xE713, self.settings),
            (121, 0xE921, self.minimize),
            (75, 0xE721, self.find),
            (46, 0xE712, self.more),
            (18, 0xE922, self.maximize),
        ]

    def ask_quit(self):
        if messagebox.askyesno("Выход", "Отменить отмену выхода?", parent=self):
            self.quit_app()

    def settings(self):
        if not self.panel:
            a, b = random.randint(3, 9), random.randint(3, 9)
            answer = simpledialog.askinteger(
                "Допуск к настройкам", f"Сколько будет {a} × {b}?", parent=self
            )
            if answer is None:
                return
            if answer != a * b:
                return self.notify("Неверно. Настройки вам пока рано")
        super().settings()

    def row_click(self, k):
        if k == self.current or k == self.armed:
            self.armed = None
            super().row_click(k)
        else:
            self.armed = k
            self.notify("Намерение принято. Нажмите ещё раз для подтверждения")

    # Раскладка: треки по кругу, перемотка — кольцо, заголовок окна внизу.
    def draw(self):
        self.pending = None
        w = self.W = self.cv.winfo_width()
        h = self.H = self.cv.winfo_height()
        if w < 700 or h < 460:
            return
        self.L = 200
        self.B = h - 78
        self.half = 0
        self.cx = w // 2
        self.cy = (h - 37) // 2 + 14
        self.radius = min(self.cy - 75, h - 97 - self.cy, self.cx - 265)
        self.tile = 46 if self.radius < 250 else 64
        self.seek_radius = self.radius - self.tile // 2 - 34
        self.rows = self.RING
        self.cv.delete("all")
        self.areas = []
        self.refs = []
        self.backdrop()
        if self.detail:
            self.box(0, 0, w, h, "#13202c")
            self.swapped_song_ui()
        elif self.panel:
            self.L = 60
            self.settings_ui()
        else:
            self.upside_down_title()
            self.staircase()
            self.gadgets()
            self.ring()
            self.core()
        self.corners()
        self.basement()
        self.timeline()
        if self.msg or self.scanning:
            msg = "Добавление музыки…" if self.scanning else self.msg
            mw = self.face(14).measure(msg) + 45
            self.box(self.cx - mw // 2, self.cy - 20, mw, 40, self.fg, 10, "over")
            self.text(
                self.cx, self.cy, msg, 14, self.bg, anchor="center", tag="over"
            )
        if self.picker:
            self.picker_ui()

    def backdrop(self):
        if not self.photo:
            return
        x = 0 if self.cfg["scope"] == "window" else 200
        w = self.W - 2 * x
        image = self.wallpaper(
            w,
            self.H,
            self.cfg["fit"],
            self.cfg["blur"],
            self.cfg["opacity"],
            self.bg,
            self.side,
            self.bar,
            0,
            self.H,
        )
        self.cv.create_image(x, 0, image=image, anchor="nw")

    def swapped_song_ui(self):
        """Обычный экран песни, у которого половины поменялись местами."""
        old = set(self.cv.find_all())
        first = len(self.areas)
        self.song_ui()
        shift = round(self.W * 0.48)
        for item in set(self.cv.find_all()) - old:
            x1, _, x2, _ = self.cv.bbox(item) or (0, 0, self.W, 0)
            if x2 - x1 < self.W * 0.9:
                self.cv.move(item, shift if x1 < self.W * 0.48 else -shift, 0)
        self.areas[first:] = [
            (x1 + d, y1, x2 + d, y2, fn, key)
            for x1, y1, x2, y2, fn, key in self.areas[first:]
            for d in [shift if x1 < self.W * 0.48 else -shift]
        ]

    def tilted(self, angle, *args, **kwargs):
        self.cv.itemconfigure(self.text(*args, **kwargs), angle=angle)

    def upside_down_title(self):
        n = len(self.visible)
        self.top = max(0, min(self.top, n - self.RING))
        title = {"all": "Все треки", "likes": "Избранное"}.get(self.page, self.page)
        title += " — " + self.count(n)
        if n > self.RING:
            title += f" ({roman(self.top + 1)}–{roman(self.top + self.RING)})"
        self.tilted(
            180, self.cx, 18, title, 18, weight="b", anchor="center", limit=self.W - 160
        )

    def staircase(self):
        steps = [
            ("Все треки", "all", lambda: self.show("all")),
            ("Избранное", "likes", lambda: self.show("likes")),
            ("+ Плейлист", None, self.create_list),
        ]
        names = list(self.cfg["lists"])
        self.maxleft = max(1, (self.H - 95 - 212) // 44)
        self.lefttop = max(0, min(self.lefttop, len(names) - self.maxleft))
        for name in names[self.lefttop : self.lefttop + self.maxleft]:
            steps.append((name, name, lambda n=name: self.show(n)))
        for i, (label, page, fn) in enumerate(steps):
            x = 10 + i % 5 * 10
            y = 80 + 44 * i
            angle = (-4, 3, -2, 5)[i % 4]
            lean = 70 * math.tan(math.radians(angle))
            active = page == self.page
            self.cv.create_polygon(
                (x, y - 16 + lean, x + 140, y - 16 - lean)
                + (x + 140, y + 16 - lean, x, y + 16 + lean),
                fill=self.sel if active else self.side,
                outline=self.line,
            )
            self.tilted(angle, x + 70, y, label, 15, anchor="center", limit=122)
            self.hit(x, y - 20, 140, 40, fn)

    def gadgets(self):
        x = self.W - 186
        w = 170
        buttons = [
            ("Добавить папку", lambda: self.choose(True)),
            ("Добавить файлы", self.choose),
        ]
        if self.page in self.cfg["lists"]:
            buttons += [
                ("Удалить плейлист", self.delete_list),
                ("Выбрать треки", self.open_picker),
            ]
        for i, (label, fn) in enumerate(buttons):
            self.button(x, 64 + 38 * i, w, label, fn, h=32)
        for i, (name, value) in enumerate(self.gauges.items()):
            y = 226 + 34 * i
            self.text(x, y, name, 12, self.muted, limit=w)
            self.slider(x + 7, y + 16, w - 14, value)
        label = "Синхронизировать ноты"
        if self.sync is not None:
            label = f"Синхронизация: {self.sync} %"
        self.button(x, 332, w, label, self.start_sync, h=28)

    def spot(self, j, n):
        """Место трека на кольце: снизу и против часовой стрелки."""
        angle = math.radians(270 + self.spin + 360 * j / n)
        return (
            round(self.cx + self.radius * math.cos(angle)),
            round(self.cy - self.radius * math.sin(angle)),
        )

    def ring(self):
        keys = self.visible[self.top : self.top + self.RING]
        s = self.tile
        for j, k in enumerate(keys):
            x, y = self.spot(j, len(keys))
            r = s // 2
            limit = min(130, int(math.tau * self.radius / len(keys)) - 8)
            active = k == self.current
            if active or k in (self.hover, self.armed):
                self.circle(x, y, r + 4, self.ac if active else self.fg)
            self.cover_at(x - r, y - r, k, s, r)
            self.text(x - r - 4, y - r, self.number(self.top + j + 1), 12, self.muted)
            self.tilted(
                (-8, 6, -4, 9)[j % 4],
                x,
                y + r + 13,
                self.data[k]["title"],
                13,
                self.ac if active else self.fg,
                anchor="center",
                limit=limit,
            )
            self.heart(x + r + 4, y - r + 4, k)
            self.hit(x - r, y - r, s, s + 20, lambda k=k: self.row_click(k), k)
            self.hit(x + r - 7, y - r - 8, 23, 23, lambda k=k: self.like(k), k)

    def core(self):
        k = self.now()
        r = self.seek_radius
        s = int(r * 0.85)
        y = self.cy - int(r * 0.25)
        self.cover_at(self.cx - s // 2, y - s // 2, k, s, s // 2)
        y += s // 2 + 18
        if not k:
            self.text(self.cx, y, "Здесь пусто", 15, self.muted, anchor="center")
            return
        self.hit(self.cx - s // 2, y - 18 - s, s, s, self.details)
        limit = int(r * 1.4)
        data = self.data[k]
        self.text(self.cx, y, data["title"], 15, anchor="center", limit=limit)
        self.text(
            self.cx, y + 18, data["artist"], 12, self.muted, anchor="center", limit=limit
        )

    def corners(self):
        colors = self.fg, self.bar
        if self.detail:
            self.fg, self.bar = "#d9e3ef", "#13202c"
        spots = (30, 30), (30, self.H - 67), (self.W - 30, 30)
        for name, (x, y) in zip(self.order, spots):
            if name == "play":
                self.play_button(x, y, self.fg, self.play_and_hide)
            else:
                self.skip_button(x, y, self.fg, 1 if name == "next" else -1)
        self.fg, self.bar = colors

    def basement(self):
        """Заголовок окна. Внизу и задом наперёд."""
        y = self.H - 37
        c = "#c2c9d6"
        self.box(0, y, self.W, 37, "#1b2026")
        self.tilted(180, self.W - 14, y + 18, APP_NAME, 16, c, "h")
        self.random_var.set(self.cfg["shuffle"])
        for x, ic, fn in self.title_buttons():
            self.icon(x, y + 18, ic, 14, c)
            self.hit(x - 14, y, 29, 37, fn)
        if self.finding:
            self.search.place(x=215, y=y + 5, width=290, height=27)
            self.search.lift()
        else:
            self.search.place_forget()

    def volume_line(self):
        # Тихо — справа сверху, громко — слева снизу.
        return self.W - 40, self.H - 190, self.W - 176, self.H - 64

    def ring_view(self):
        return not (self.detail or self.panel or self.picker)

    def draw_sliders(self, pos, duration, v):
        if not self.ring_view():
            return
        x1, y1, x2, y2 = self.volume_line()
        self.cv.create_line(x1, y1, x2, y2, width=4, fill=self.line, tags="time")
        x, y = x1 + (x2 - x1) * v, y1 + (y2 - y1) * v
        self.cv.create_line(x1, y1, x, y, width=4, fill=self.fg, tags="time")
        self.circle(x, y, 8, self.fg, "time")
        self.icon(
            self.W - 30, self.H - 67, 0xE767 if v else 0xE74F, 18, self.fg, "time"
        )
        cx, cy, r = self.cx, self.cy, self.seek_radius
        part = min(1, pos / duration) if duration else 0
        area = cx - r, cy - r, cx + r, cy + r
        self.cv.create_oval(*area, width=4, outline=self.line, tags="time")
        self.cv.create_arc(
            *area,
            start=270,
            extent=min(359.9, part * 360),
            style="arc",
            width=4,
            outline=self.ac,
            tags="time",
        )
        angle = math.radians(270 + part * 360)
        self.circle(
            cx + r * math.cos(angle), cy - r * math.sin(angle), 8, self.ac, "time"
        )
        self.text(
            cx,
            cy - int(r * 0.25) + int(r * 0.85) // 2 + 56,
            f"{self.clock(duration)} / {self.clock(pos)}",
            13,
            self.muted,
            anchor="center",
            tag="time",
        )
        if self.cv.find_withtag("over"):
            self.cv.tag_lower("time", "over")

    def area(self, e):
        found = super().area(e)
        if found or not self.ring_view() or not hasattr(self, "cx"):
            return found
        x1, y1, x2, y2 = self.volume_line()
        if abs(e.x - self.W + 30) < 21 and abs(e.y - self.H + 67) < 21:
            return (0, 0, 1, 1, self.mute, None)
        if x2 - 12 < e.x < x1 + 12 and y1 - 12 < e.y < y2 + 12:
            return (0, 0, 1, 1, "volume", None)
        distance = math.hypot(e.x - self.cx, e.y - self.cy)
        if self.current and abs(distance - self.seek_radius) < 12:
            return (0, 0, 1, 1, "seek", None)
        return None

    def motion(self, e):
        kind = self.drag[4] if self.drag else None
        if kind == "volume":
            x1, y1, x2, y2 = self.volume_line()
            dx, dy = x2 - x1, y2 - y1
            self.volume(((e.x - x1) * dx + (e.y - y1) * dy) / (dx * dx + dy * dy))
        elif kind == "seek":
            angle = math.degrees(math.atan2(self.cy - e.y, e.x - self.cx))
            self.target = (angle - 270) % 360 / 360 * self.engine.duration
            self.timeline()
        else:
            super().motion(e)

    def press(self, e):
        self.cv.focus_set()
        a = self.area(e)
        if a and isinstance(a[4], str):
            self.drag = a
            self.motion(e)
        elif a:
            a[4]()
        elif e.y >= self.H - 37:
            self.move_window(e)

    def double(self, e):
        if e.y >= self.H - 37 and not self.area(e):
            self.maximize()
        else:
            self.press(e)

    def play_and_hide(self):
        # После каждого нажатия кнопки переезжают в другие углы.
        self.order.append(self.order.pop(0))
        self.redraw()
        self.toggle()

    def volume(self, v):
        if self.drag and self.drag[4] == "volume":
            self.wish = min(1, max(0, v))
            self.timeline()
        else:
            super().volume(v)

    def shown_volume(self):
        return super().shown_volume() if self.wish is None else self.wish

    def release(self, e):
        super().release(e)
        if self.wish is None:
            return
        wish = self.wish
        approved = messagebox.askyesno(
            "Заявка на громкость",
            f"Прошу установить громкость {round(wish * 100)} %.\n\nУтвердить заявку?",
            parent=self,
        )
        self.wish = None
        if approved:
            self.volume(wish)
            self.save()
        self.timeline()

    def keys(self, e):
        flip = {"Up": "Down", "Down": "Up", "Left": "Right", "Right": "Left"}
        e.keysym = flip.get(e.keysym, e.keysym)
        super().keys(e)

    def start_sync(self):
        if self.sync is None:
            self.sync = 0
            self.redraw()

    def tick(self):
        super().tick()
        self.ticks += 1
        if self.sync is not None:
            self.sync += 3
            if self.sync > 99:
                self.sync = None
                self.notify("Синхронизировано нот: 0")
            self.redraw()
        if self.ticks % self.GAUGE_TICKS == 0:
            self.gauges = {name: random.random() for name in self.gauges}
            if self.current and not self.engine.paused:
                self.spin = (self.spin + 10) % 360
            self.redraw()
        if self.ticks % self.TIP_TICKS == 0 and not self.msg:
            self.notify(random.choice(self.TIPS))


if __name__ == "__main__":
    ct.windll.user32.SetProcessDPIAware()
    args = sys.argv[1:]
    normal = "--normal" in args
    paths = [arg for arg in args if arg != "--normal"]
    app = App() if normal else WorseApp()
    app.frame()
    if paths:
        app.add(paths)
    app.mainloop()
