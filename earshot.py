"""
Earshot - fast, accurate, private transcription for Windows.
Runs Whisper (faster-whisper) on your NVIDIA GPU, falls back to CPU.
Start it from the Earshot desktop shortcut (or Earshot.bat).
https://github.com/unknownleaves/earshot
"""
import glob
import os
import queue
import sys
import threading
import time
import traceback
import subprocess
import urllib.request
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox

APP = "Earshot"
REPO = "unknownleaves/earshot"
HERE = Path(__file__).resolve().parent
ICON = HERE / "earshot.ico"


def local_version():
    try:
        return (HERE / "VERSION").read_text().strip()
    except OSError:
        return "0"


def vtuple(v):
    return tuple(int(x) for x in v.split(".") if x.isdigit())
MEDIA_EXT = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".opus", ".flac", ".wma", ".webm",
             ".mp4", ".mov", ".mkv", ".avi", ".m4v", ".3gp", ".amr"}

MODELS = [
    ("Large v3 Turbo - accurate & fast (recommended)", "large-v3-turbo"),
    ("Large v3 - most accurate, slower", "large-v3"),
    ("Medium", "medium"),
    ("Small - fast", "small"),
    ("Base - fastest", "base"),
]
LANGS = [("Auto-detect", None), ("English", "en"), ("Spanish", "es"), ("French", "fr"), ("German", "de"),
         ("Portuguese", "pt"), ("Italian", "it"), ("Dutch", "nl"), ("Haitian Creole", "ht"), ("Russian", "ru"),
         ("Ukrainian", "uk"), ("Polish", "pl"), ("Turkish", "tr"), ("Arabic", "ar"), ("Hebrew", "he"),
         ("Greek", "el"), ("Hindi", "hi"), ("Urdu", "ur"), ("Bengali", "bn"), ("Chinese", "zh"),
         ("Japanese", "ja"), ("Korean", "ko"), ("Vietnamese", "vi"), ("Thai", "th"), ("Indonesian", "id"),
         ("Tagalog", "tl"), ("Swahili", "sw"), ("Yoruba", "yo"), ("Swedish", "sv"), ("Norwegian", "no"),
         ("Danish", "da"), ("Finnish", "fi"), ("Czech", "cs"), ("Romanian", "ro"), ("Hungarian", "hu"),
         ("Persian", "fa"), ("Tamil", "ta")]


# ---------------------------------------------------------------- engine setup
def add_nvidia_dlls():
    if os.name != "nt":
        return
    for sp in sys.path:
        for bin_dir in glob.glob(os.path.join(sp, "nvidia", "*", "bin")):
            try:
                os.add_dll_directory(bin_dir)
            except (OSError, AttributeError):
                pass
            os.environ["PATH"] = bin_dir + os.pathsep + os.environ.get("PATH", "")


def patch_av():
    # Newer PyAV removed 'metadata_errors', which faster-whisper still passes.
    try:
        import av
        orig = av.open

        def compat(*a, **k):
            k.pop("metadata_errors", None)
            return orig(*a, **k)
        av.open = compat
    except ImportError:
        pass


add_nvidia_dlls()
patch_av()
FW_ERROR = None
try:
    from faster_whisper import WhisperModel, BatchedInferencePipeline
except Exception as e:  # shown in the GUI instead of crashing invisibly
    FW_ERROR = e


# ---------------------------------------------------------------- formatting
def ts(sec, sep=","):
    ms = int(round(max(0.0, sec) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def short(sec):
    sec = int(max(0, sec))
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def paragraphs(segs):
    out, cur = [], ""
    for i, s in enumerate(segs):
        cur = (cur + " " + s["text"]).strip()
        nxt = segs[i + 1] if i + 1 < len(segs) else None
        if nxt is None or (len(cur) > 450 and cur[-1:] in ".?!") or nxt["start"] - s["end"] > 2.5:
            out.append(cur)
            cur = ""
    return out


def write_outputs(base: Path, segs, timestamps_in_txt):
    if timestamps_in_txt:
        txt = "\n".join(f"[{short(s['start'])}] {s['text']}" for s in segs) + "\n"
    else:
        txt = "\n\n".join(paragraphs(segs)) + "\n"
    base.with_suffix(".txt").write_text(txt, encoding="utf-8")
    base.with_suffix(".srt").write_text(
        "\n".join(f"{i}\n{ts(s['start'])} --> {ts(s['end'])}\n{s['text']}\n" for i, s in enumerate(segs, 1)),
        encoding="utf-8")
    base.with_suffix(".vtt").write_text(
        "WEBVTT\n\n" + "\n".join(f"{ts(s['start'], '.')} --> {ts(s['end'], '.')}\n{s['text']}\n" for s in segs),
        encoding="utf-8")


# ---------------------------------------------------------------- look (Focus design)
BG = "#F3F1FB"        # page
CARD = "#FFFFFF"      # card
SOFT = "#F8F7FF"      # inner panels
INK = "#17162B"       # main text
MUTED = "#5F5D78"     # secondary text
LINE = "#D5D1EA"      # borders
TRACK = "#ECEAF6"     # empty ring / bars
ACCENT = "#4A36D9"    # Earshot purple
ACCENT_HOVER = "#3B2BB8"
GOOD = "#0F6B3E"
BAD = "#B42318"
FONT = "Segoe UI"
MONO = "Consolas"

try:
    import customtkinter as ctk
    CTK_ERROR = None
except Exception as e:
    ctk = None
    CTK_ERROR = e


def make_root():
    """A CustomTkinter window that also accepts dropped files when tkinterdnd2 is installed."""
    try:
        from tkinterdnd2 import TkinterDnD

        class Root(ctk.CTk, TkinterDnD.DnDWrapper):
            def __init__(self):
                super().__init__()
                self.TkdndVersion = TkinterDnD._require(self)
        return Root(), True
    except Exception:
        return ctk.CTk(), False


class EarshotApp:
    def __init__(self, root, dnd_ok):
        self.root = root
        self.dnd_ok = dnd_ok
        self.q = queue.Queue()
        self.items = []            # {path, status, out}
        self.lines = []            # (timestamp, text) of the current file, for the transcript window
        self.worker = None
        self.cancel = threading.Event()
        self.model = None
        self.model_key = None
        self.device = None
        self.out_dir = ""
        self.tx_win = None
        self.tx_box = None
        self.cur_name = ""

        ctk.set_appearance_mode("light")
        root.title(f"{APP} - private AI transcription")
        root.geometry("760x860")
        root.minsize(640, 720)
        root.configure(fg_color=BG)
        try:
            root.iconbitmap(default=str(ICON))
        except Exception:
            pass

        self.build_header()
        self.body = ctk.CTkFrame(root, fg_color=BG, corner_radius=0)
        self.body.pack(fill="both", expand=True)
        self.build_setup()
        self.build_focus()
        self.show("setup")

        if dnd_ok:
            self.enable_drop(root)
        root.after(100, self.poll)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        threading.Thread(target=self.check_update, daemon=True).start()
        if FW_ERROR:
            messagebox.showerror(APP, "The transcription engine could not be loaded.\n\n"
                                      f"{FW_ERROR}\n\nRun Update.bat or Install.bat, then reopen Earshot.")

    # ------------------------------------------------------------ small builders
    def font(self, size, bold=False, family=FONT):
        return ctk.CTkFont(family=family, size=size, weight="bold" if bold else "normal")

    def label(self, parent, text, size=13, color=INK, bold=False, **kw):
        return ctk.CTkLabel(parent, text=text, font=self.font(size, bold), text_color=color, **kw)

    def primary(self, parent, text, cmd, **kw):
        return ctk.CTkButton(parent, text=text, command=cmd, height=46, corner_radius=10,
                             fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#FFFFFF",
                             font=self.font(14, True), **kw)

    def secondary(self, parent, text, cmd, height=46, **kw):
        return ctk.CTkButton(parent, text=text, command=cmd, height=height, corner_radius=10,
                             fg_color=CARD, hover_color=SOFT, text_color=INK, border_width=1,
                             border_color=LINE, font=self.font(14 if height > 40 else 13, True), **kw)

    def card(self):
        return ctk.CTkFrame(self.body, fg_color=CARD, corner_radius=24, border_width=0)

    # ------------------------------------------------------------ header
    def build_header(self):
        bar = ctk.CTkFrame(self.root, fg_color=BG, corner_radius=0)
        bar.pack(fill="x", padx=24, pady=(14, 0))
        try:
            self.logo = tk.PhotoImage(file=str(HERE / "assets" / "icon-256.png")).subsample(9, 9)
            tk.Label(bar, image=self.logo, bg=BG, bd=0).pack(side="left", padx=(0, 8))
        except Exception:
            pass
        self.label(bar, APP, 18, bold=True).pack(side="left")
        self.label(bar, f"  v{local_version()}", 12, MUTED).pack(side="left", pady=(4, 0))
        self.tx_btn = self.secondary(bar, "Show transcript", self.open_transcript, height=34, width=130)
        self.tx_btn.pack(side="right")
        self.device_lbl = self.label(bar, "", 12, GOOD, bold=True)
        self.device_lbl.pack(side="right", padx=12)
        self.update_btn = ctk.CTkButton(bar, text="Update available", command=self.do_update, height=34,
                                        corner_radius=8, fg_color="#EEEBFF", hover_color="#E0DBFF",
                                        text_color=ACCENT, font=self.font(13, True), width=150)

    # ------------------------------------------------------------ setup view
    def build_setup(self):
        c = self.setup_card = self.card()
        pad = dict(padx=36)

        self.label(c, "What should we transcribe?", 22, bold=True).pack(pady=(30, 2), **pad)
        self.label(c, "Private and on your PC. Nothing is uploaded.", 13, MUTED).pack(pady=(0, 18), **pad)

        self.drop = ctk.CTkFrame(c, fg_color=SOFT, corner_radius=14, border_width=2, border_color="#C9C3F5",
                                 width=528, height=104)
        self.drop.pack(**pad)
        self.drop.pack_propagate(False)
        hint = "Drop audio or video files here" if self.dnd_ok else "Add audio or video files"
        self.drop_title = self.label(self.drop, hint, 15, bold=True)
        self.drop_title.pack(pady=(18, 0))
        row = ctk.CTkFrame(self.drop, fg_color=SOFT)
        row.pack(pady=(8, 0))
        self.secondary(row, "Add files…", self.add_files, height=32, width=110).pack(side="left", padx=4)
        self.secondary(row, "Add folder…", self.add_folder, height=32, width=110).pack(side="left", padx=4)
        for w in (self.drop, self.drop_title):
            w.bind("<Button-1>", lambda e: self.add_files())

        self.list_frame = ctk.CTkScrollableFrame(c, fg_color=CARD, height=130, width=510)
        self.list_frame.pack(pady=(12, 4), **pad)

        grid = ctk.CTkFrame(c, fg_color=CARD)
        grid.pack(fill="x", pady=(6, 0), **pad)
        grid.columnconfigure((0, 1), weight=1, uniform="col")

        def field(r, col, title, widget_fn, span=1):
            f = ctk.CTkFrame(grid, fg_color=CARD)
            f.grid(row=r, column=col, columnspan=span, sticky="ew", padx=4, pady=5)
            self.label(f, title, 12, MUTED, bold=True, anchor="w").pack(fill="x")
            w = widget_fn(f)
            w.pack(fill="x", pady=(2, 0))
            return w

        menu = dict(height=38, corner_radius=8, fg_color=SOFT, button_color="#E6E3F7",
                    button_hover_color="#D9D4F2", text_color=INK, font=self.font(13),
                    dropdown_font=self.font(13))
        self.model_var = tk.StringVar(value=MODELS[0][0])
        field(0, 0, "Model", lambda f: ctk.CTkOptionMenu(f, variable=self.model_var,
                                                         values=[m[0] for m in MODELS], **menu), span=2)
        self.lang_var = tk.StringVar(value=LANGS[0][0])
        field(1, 0, "Language", lambda f: ctk.CTkOptionMenu(f, variable=self.lang_var,
                                                            values=[l[0] for l in LANGS], **menu))
        self.task_var = tk.StringVar(value="Transcribe")
        field(1, 1, "Task", lambda f: ctk.CTkOptionMenu(f, variable=self.task_var,
                                                        values=["Transcribe", "Translate to English"], **menu))
        self.vocab = field(2, 0, "Vocabulary (names and terms to spell correctly)",
                           lambda f: ctk.CTkEntry(f, height=38, corner_radius=8, border_color=LINE,
                                                  fg_color=CARD, text_color=INK, font=self.font(13),
                                                  placeholder_text="e.g. Cushite, Zipporah, Nebuchadnezzar"),
                           span=2)

        opts = ctk.CTkFrame(c, fg_color=CARD)
        opts.pack(fill="x", pady=(6, 0), **pad)
        self.ts_var = tk.BooleanVar(value=False)
        self.cpu_var = tk.BooleanVar(value=False)
        cb = dict(font=self.font(12), text_color=MUTED, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                  border_color=LINE, checkbox_width=18, checkbox_height=18)
        ctk.CTkCheckBox(opts, text="Timestamps in .txt", variable=self.ts_var, **cb).pack(side="left", padx=4)
        ctk.CTkCheckBox(opts, text="Use CPU", variable=self.cpu_var, **cb).pack(side="left", padx=12)
        self.out_btn = ctk.CTkButton(opts, text="Save next to each file", command=self.pick_out, height=28,
                                     fg_color=CARD, hover_color=SOFT, text_color=ACCENT,
                                     font=self.font(12, True), width=200)
        self.out_btn.pack(side="right")

        self.start_btn = self.primary(c, "Transcribe", self.start)
        self.start_btn.pack(fill="x", pady=(16, 30), **pad)
        self.render_list()

    def render_list(self):
        for w in self.list_frame.winfo_children():
            w.destroy()
        if not self.items:
            self.label(self.list_frame, "No files yet.", 13, MUTED).pack(pady=40)
            self.start_btn.configure(state="disabled")
            return
        colours = {"Queued": "#CFCDE0", "Done": "#1F9D55", "Failed": BAD, "Stopped": "#B7791F"}
        for it in self.items:
            r = ctk.CTkFrame(self.list_frame, fg_color=CARD)
            r.pack(fill="x", pady=1)
            self.label(r, "●", 12, colours.get(it["status"], ACCENT)).pack(side="left", padx=(4, 8))
            self.label(r, it["path"].name, 13, anchor="w").pack(side="left", fill="x", expand=True)
            self.label(r, it["status"], 12, MUTED).pack(side="left", padx=8)
            ctk.CTkButton(r, text="×", width=28, height=28, fg_color=CARD, hover_color=SOFT, text_color=MUTED,
                          font=self.font(16), command=lambda i=it: self.remove(i)).pack(side="left")
        todo = any(i["status"] in ("Queued", "Failed", "Stopped") for i in self.items)
        self.start_btn.configure(state="normal" if todo else "disabled")
        if self.dnd_ok:
            self.enable_drop(self.list_frame)

    # ------------------------------------------------------------ focus view
    def build_focus(self):
        c = self.focus_card = self.card()
        pad = dict(padx=40)
        self.ring = tk.Canvas(c, width=200, height=200, bg=CARD, highlightthickness=0, bd=0)
        self.ring.pack(pady=(36, 18))
        self.ring.create_oval(14, 14, 186, 186, outline=TRACK, width=14)
        self.arc = self.ring.create_arc(14, 14, 186, 186, start=90, extent=0, style="arc",
                                        outline=ACCENT, width=14)
        self.pct_txt = self.ring.create_text(100, 92, text="0%", fill=INK, font=(FONT, 34, "bold"))
        self.eta_txt = self.ring.create_text(100, 130, text="", fill=MUTED, font=(FONT, 11))

        self.f_title = self.label(c, "", 18, bold=True, wraplength=500)
        self.f_title.pack(**pad)
        self.f_meta = self.label(c, "", 12, MUTED)
        self.f_meta.pack(pady=(4, 18), **pad)

        box = ctk.CTkFrame(c, fg_color=SOFT, corner_radius=12, width=520, height=128)
        box.pack(**pad)
        box.pack_propagate(False)
        self.label(box, "LATEST LINES", 11, MUTED, bold=True, anchor="w").pack(fill="x", padx=16, pady=(12, 4))
        self.line_rows = []
        for _ in range(3):
            r = ctk.CTkFrame(box, fg_color=SOFT)
            r.pack(fill="x", padx=16, pady=1)
            t = ctk.CTkLabel(r, text="", width=52, anchor="w", text_color=ACCENT, font=self.font(12, family=MONO))
            t.pack(side="left")
            x = ctk.CTkLabel(r, text="", anchor="w", text_color=INK, font=self.font(13))
            x.pack(side="left", fill="x", expand=True)
            self.line_rows.append((t, x))

        row = ctk.CTkFrame(c, fg_color=CARD)
        row.pack(fill="x", pady=(18, 0), **pad)
        row.columnconfigure((0, 1), weight=1, uniform="b")
        self.f_left = self.secondary(row, "Stop and save", self.focus_left)
        self.f_left.grid(row=0, column=0, sticky="ew", padx=(0, 5))
        self.f_right = self.primary(row, "Open live transcript", self.focus_right)
        self.f_right.grid(row=0, column=1, sticky="ew", padx=(5, 0))
        self.f_next = self.label(c, "", 12, MUTED)
        self.f_next.pack(pady=(14, 32), **pad)
        self.focus_mode = "running"

    def show(self, view):
        for card in (self.setup_card, self.focus_card):
            card.pack_forget()
        (self.setup_card if view == "setup" else self.focus_card).pack(expand=True, pady=16)

    def set_ring(self, pct, eta=""):
        self.ring.itemconfigure(self.arc, extent=-3.6 * max(0.0, min(pct, 99.99)))
        self.ring.itemconfigure(self.pct_txt, text=f"{pct:.0f}%" if pct is not None else "")
        self.ring.itemconfigure(self.eta_txt, text=eta)

    def set_lines(self):
        last = self.lines[-3:]
        for i, (t, x) in enumerate(self.line_rows):
            if i < len(last):
                stamp, text = last[i]
                t.configure(text=stamp)
                x.configure(text=text if len(text) <= 64 else text[:61] + "…")
            else:
                t.configure(text="")
                x.configure(text="Writing…" if i == len(last) and self.focus_mode == "running" else "",
                            text_color=MUTED)
        for t, x in self.line_rows[:len(last)]:
            x.configure(text_color=INK)

    def focus_left(self):
        if self.focus_mode == "running":
            self.stop()
        else:
            self.show("setup")
            self.render_list()

    def focus_right(self):
        if self.focus_mode == "running":
            self.open_transcript()
        else:
            done = [i for i in self.items if i.get("out")]
            if done:
                os.startfile(str(done[-1]["out"]))
            else:
                self.open_transcript()

    # ------------------------------------------------------------ transcript window
    def open_transcript(self):
        if self.tx_win is not None and self.tx_win.winfo_exists():
            self.tx_win.lift()
            return
        w = self.tx_win = ctk.CTkToplevel(self.root)
        w.title(f"{APP} - live transcript")
        w.geometry("720x640")
        w.configure(fg_color=BG)
        top = ctk.CTkFrame(w, fg_color=BG)
        top.pack(fill="x", padx=20, pady=(14, 6))
        self.tx_title = self.label(top, self.cur_name or "Transcript", 15, bold=True)
        self.tx_title.pack(side="left")
        self.secondary(top, "Copy", self.copy_text, height=32, width=70).pack(side="right")
        self.secondary(top, "Open folder", self.open_folder, height=32, width=110).pack(side="right", padx=6)
        self.tx_box = ctk.CTkTextbox(w, fg_color=CARD, text_color=INK, font=self.font(14), wrap="word",
                                     corner_radius=14, border_width=0)
        self.tx_box.pack(fill="both", expand=True, padx=20, pady=(0, 20))
        self.tx_box._textbox.tag_configure("time", foreground=ACCENT, font=(MONO, 11))
        for stamp, text in self.lines:
            self.append_tx(stamp, text)
        w.after(200, w.lift)

    def append_tx(self, stamp, text):
        if self.tx_box is None or not self.tx_win.winfo_exists():
            return
        self.tx_box._textbox.insert("end", f"[{stamp}]  ", "time")
        self.tx_box._textbox.insert("end", text + "\n")
        self.tx_box._textbox.see("end")

    def copy_text(self):
        self.root.clipboard_clear()
        self.root.clipboard_append("\n".join(f"[{s}] {t}" for s, t in self.lines))

    # ------------------------------------------------------------ files
    def enable_drop(self, widget):
        try:
            from tkinterdnd2 import DND_FILES
            widget.drop_target_register(DND_FILES)
            widget.dnd_bind("<<Drop>>", self.on_drop)
        except Exception:
            pass
        for child in widget.winfo_children():
            self.enable_drop(child)

    def on_drop(self, e):
        if self.busy(quiet=True):
            return
        self.add_paths(self.root.tk.splitlist(e.data))

    def add_paths(self, paths):
        known = {str(i["path"]).lower() for i in self.items}
        for p in paths:
            p = Path(p)
            cands = sorted(f for f in p.rglob("*") if f.suffix.lower() in MEDIA_EXT) if p.is_dir() else [p]
            for f in cands:
                if f.is_file() and str(f).lower() not in known:
                    known.add(str(f).lower())
                    self.items.append({"path": f, "status": "Queued", "out": None})
        self.show("setup")
        self.render_list()

    def add_files(self):
        if self.busy():
            return
        fs = filedialog.askopenfilenames(title="Choose audio or video files", filetypes=[
            ("Audio/Video", " ".join("*" + x for x in sorted(MEDIA_EXT))), ("All files", "*.*")])
        self.add_paths(fs)

    def add_folder(self):
        if self.busy():
            return
        d = filedialog.askdirectory(title="Choose a folder")
        if d:
            self.add_paths([d])

    def remove(self, item):
        if self.busy():
            return
        self.items.remove(item)
        self.render_list()

    def pick_out(self):
        d = filedialog.askdirectory(title="Save transcripts to…")
        self.out_dir = d or ""
        self.out_btn.configure(text=("Save to: …" + d[-28:]) if d else "Save next to each file")

    def busy(self, quiet=False):
        if self.worker and self.worker.is_alive():
            if not quiet:
                messagebox.showinfo(APP, "Please wait until transcription finishes (or press Stop).")
            return True
        return False

    def open_folder(self):
        d = self.out_dir
        if not d:
            done = [i for i in self.items if i.get("out")]
            d = str(done[-1]["out"].parent) if done else (str(self.items[0]["path"].parent) if self.items else "")
        if d:
            os.startfile(d)

    # ------------------------------------------------------------ updates
    def check_update(self):
        try:
            url = f"https://raw.githubusercontent.com/{REPO}/main/VERSION"
            with urllib.request.urlopen(url, timeout=8) as r:
                latest = r.read().decode().strip()
            if vtuple(latest) > vtuple(local_version()):
                self.q.put(("update", latest))
        except Exception:
            pass

    def do_update(self):
        if self.busy():
            return
        if not messagebox.askyesno(APP, "Download the latest Earshot from GitHub and restart?"):
            return
        subprocess.Popen(["cmd", "/c", "start", "", str(HERE / "Update.bat")], cwd=str(HERE))
        self.root.destroy()
        os._exit(0)

    # ------------------------------------------------------------ run
    def start(self):
        if FW_ERROR:
            messagebox.showerror(APP, f"Transcription engine not installed:\n{FW_ERROR}\n\nRun Install.bat.")
            return
        todo = [i for i in self.items if i["status"] in ("Queued", "Failed", "Stopped")]
        if not todo:
            return
        cfg = {
            "model": dict(MODELS)[self.model_var.get()],
            "lang": dict(LANGS)[self.lang_var.get()],
            "task": "translate" if self.task_var.get().startswith("Translate") else "transcribe",
            "out": self.out_dir or None,
            "ts": self.ts_var.get(),
            "cpu": self.cpu_var.get(),
            "vocab": self.vocab.get().strip(),
        }
        self.model_label = self.model_var.get().split(" - ")[0]
        self.cfg_label = f"{self.model_label}  ·  {self.lang_var.get()}"
        self.cancel.clear()
        self.focus_mode = "running"
        self.f_left.configure(text="Stop and save", state="normal")
        self.f_right.configure(text="Open live transcript")
        self.set_ring(0, "starting…")
        self.show("focus")
        self.worker = threading.Thread(target=self.run, args=(todo, cfg), daemon=True)
        self.worker.start()

    def stop(self):
        self.cancel.set()
        self.f_left.configure(text="Stopping…", state="disabled")

    def load_model(self, name, force_cpu):
        key = (name, force_cpu)
        if self.model is not None and self.model_key == key:
            return
        self.model = None
        self.q.put(("loading", name))
        if not force_cpu:
            try:
                m = WhisperModel(name, device="cuda", compute_type="float16")
                self.model, self.device, self.model_key = BatchedInferencePipeline(model=m), "cuda", key
                return
            except Exception as e:
                self.q.put(("note", f"GPU not available ({e}). Using CPU."))
        m = WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=os.cpu_count() or 4)
        self.model, self.device, self.model_key = m, "cpu", key

    def run(self, todo, cfg):
        n = len(todo)
        try:
            self.load_model(cfg["model"], cfg["cpu"])
            self.q.put(("device", "NVIDIA GPU" if self.device == "cuda" else "CPU"))
        except Exception as e:
            self.q.put(("fatal", f"Could not load the model:\n{e}"))
            return
        for idx, item in enumerate(todo):
            if self.cancel.is_set():
                break
            self.q.put(("file", item, idx, n))
            try:
                self.transcribe_one(item, cfg)
            except Exception as e:
                msg = str(e)
                if self.device == "cuda" and any(k in msg.lower() for k in ("out of memory", "cublas", "cudnn", "cuda")):
                    self.q.put(("note", "GPU error, retrying this file on CPU…"))
                    try:
                        self.model_key = None
                        self.load_model(cfg["model"], True)
                        self.q.put(("device", "CPU"))
                        self.transcribe_one(item, cfg)
                        continue
                    except Exception as e2:
                        msg = str(e2)
                item["status"] = "Failed"
                self.q.put(("note", f"Failed: {msg}"))
                traceback.print_exc()
        self.q.put(("finished", None))

    def transcribe_one(self, item, cfg):
        t0 = time.time()
        kw = dict(language=cfg["lang"], task=cfg["task"], beam_size=5, vad_filter=True)
        if cfg["vocab"]:
            kw["initial_prompt"] = f"Glossary: {cfg['vocab']}."
        if self.device == "cuda":
            kw["batch_size"] = 8
        else:
            kw["condition_on_previous_text"] = False
        try:
            segments, info = self.model.transcribe(str(item["path"]), **kw)
        except TypeError:
            kw.pop("initial_prompt", None)
            segments, info = self.model.transcribe(str(item["path"]), **kw)
        total = info.duration or 1
        self.q.put(("meta", (info.language or "").upper()))
        segs, stopped = [], False
        for s in segments:
            if self.cancel.is_set():
                stopped = True
                break
            text = s.text.strip()
            if not text:
                continue
            segs.append({"start": s.start, "end": s.end, "text": text})
            pct = min(100.0, s.end / total * 100)
            el = time.time() - t0
            eta = el / max(pct, 0.1) * (100 - pct)
            self.q.put(("seg", short(s.start), text, pct, f"about {short(eta)} left"))
        if segs:
            out_dir = Path(cfg["out"]) if cfg["out"] else item["path"].parent
            out_dir.mkdir(parents=True, exist_ok=True)
            base = out_dir / item["path"].stem
            write_outputs(base, segs, cfg["ts"])
            item["out"] = base.with_suffix(".txt")
        item["status"] = "Stopped" if stopped else "Done"
        item["took"] = time.time() - t0

    # ------------------------------------------------------------ UI thread
    def poll(self):
        try:
            while True:
                m = self.q.get_nowait()
                k = m[0]
                if k == "update":
                    self.update_btn.configure(text=f"Update to v{m[1]}")
                    self.update_btn.pack(side="right", padx=(0, 8))
                elif k == "loading":
                    self.f_title.configure(text="Getting ready…")
                    self.f_meta.configure(text=f"Loading {m[1]} (the first time downloads about 1.5 GB)")
                    self.set_ring(0, "loading model")
                elif k == "device":
                    self.device_lbl.configure(text=f"⚡ {m[1]}" if m[1] != "CPU" else "CPU mode",
                                              text_color=GOOD if m[1] != "CPU" else MUTED)
                elif k == "file":
                    item, idx, n = m[1], m[2], m[3]
                    self.cur_name = item["path"].name
                    self.lines = []
                    self.f_title.configure(text=self.cur_name)
                    self.f_meta.configure(text=self.cfg_label)
                    self.set_ring(0, "starting…")
                    self.set_lines()
                    left = n - idx - 1
                    nxt = next((i for i in self.items if i["status"] in ("Queued", "Failed", "Stopped")
                                and i is not item), None) if left else None
                    self.f_next.configure(text=f"Next: {nxt['path'].name}  ·  {left} more" if nxt else
                                          f"File {idx + 1} of {n}")
                    if self.tx_win is not None and self.tx_win.winfo_exists():
                        self.tx_title.configure(text=self.cur_name)
                        self.tx_box._textbox.insert("end", f"\n━━ {self.cur_name} ━━\n")
                elif k == "meta":
                    lang = m[1] or self.lang_var.get()
                    dev = "NVIDIA GPU" if self.device == "cuda" else "CPU"
                    self.f_meta.configure(text=f"{self.model_label}  ·  {lang}  ·  {dev}")
                elif k == "seg":
                    self.lines.append((m[1], m[2]))
                    self.set_ring(m[3], m[4])
                    self.set_lines()
                    self.append_tx(m[1], m[2])
                elif k == "note":
                    self.f_next.configure(text=m[1])
                elif k == "fatal":
                    messagebox.showerror(APP, m[1])
                    self.finish(failed=True)
                elif k == "finished":
                    self.finish()
        except queue.Empty:
            pass
        self.root.after(80, self.poll)

    def finish(self, failed=False):
        self.focus_mode = "done"
        done = [i for i in self.items if i["status"] == "Done"]
        stopped = self.cancel.is_set()
        if failed:
            title = "Could not start"
        elif stopped:
            title = "Stopped. Partial transcript saved."
        elif any(i["status"] == "Failed" for i in self.items):
            title = "Finished, with errors"
        else:
            title = "All done"
        self.ring.itemconfigure(self.arc, extent=-359.99 if not stopped and not failed else
                                self.ring.itemcget(self.arc, "extent"))
        self.ring.itemconfigure(self.pct_txt, text="✓" if title == "All done" else "■")
        took = sum(i.get("took", 0) for i in done)
        self.ring.itemconfigure(self.eta_txt, text=f"took {short(took)}" if done else "")
        self.f_title.configure(text=title)
        self.f_meta.configure(text=f"{len(done)} file(s) transcribed  ·  .txt, .srt and .vtt saved"
                              if done else "")
        self.f_next.configure(text="Saved next to each file" if not self.out_dir else f"Saved to {self.out_dir}")
        self.f_left.configure(text="Transcribe more", state="normal")
        self.f_right.configure(text="Open transcript" if done else "Show transcript")
        self.set_lines()
        self.render_list()

    def on_close(self):
        if self.worker and self.worker.is_alive():
            if not messagebox.askyesno(APP, "A transcription is running. Quit anyway?"):
                return
        self.root.destroy()
        os._exit(0)


def main():
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("unknownleaves.Earshot")
        except Exception:
            pass
    if ctk is None:
        r = tk.Tk()
        r.withdraw()
        messagebox.showerror(APP, "Earshot needs one more component (customtkinter).\n\n"
                                  "Run Update.bat in the Earshot folder, then reopen Earshot.\n\n"
                                  f"Details: {CTK_ERROR}")
        return
    root, dnd_ok = make_root()
    EarshotApp(root, dnd_ok)
    root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        err = traceback.format_exc()
        try:
            (Path(__file__).with_name("earshot_error.log")).write_text(err, encoding="utf-8")
            r = tk.Tk()
            r.withdraw()
            messagebox.showerror(APP, "Earshot hit an error:\n\n" + err[-1500:])
        except Exception:
            print(err)
