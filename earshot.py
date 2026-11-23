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
from tkinter import ttk, filedialog, messagebox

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


# ---------------------------------------------------------------- app
class EarshotApp:
    def __init__(self, root, dnd_ok):
        self.root = root
        self.q = queue.Queue()
        self.items = []          # dicts: path, status, out
        self.worker = None
        self.cancel = threading.Event()
        self.model = None
        self.model_key = None
        self.device = None

        root.title(f"{APP} - private AI transcription")
        try:
            root.iconbitmap(default=str(ICON))
        except tk.TclError:
            pass
        root.geometry("1040x700")
        root.minsize(820, 560)
        self.build(dnd_ok)
        root.after(100, self.poll)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        if FW_ERROR:
            messagebox.showerror(APP, "The transcription engine could not be loaded.\n\n"
                                      f"{FW_ERROR}\n\nRun Install.bat again, then reopen Earshot.")

    # ---------- layout
    def build(self, dnd_ok):
        style = ttk.Style()
        try:
            style.theme_use("vista")
        except tk.TclError:
            pass
        style.configure("Title.TLabel", font=("Segoe UI Semibold", 16))
        style.configure("Muted.TLabel", foreground="#667085")
        style.configure("Big.TButton", font=("Segoe UI Semibold", 11), padding=(14, 8))

        outer = ttk.Frame(self.root, padding=14)
        outer.pack(fill="both", expand=True)

        head = ttk.Frame(outer)
        head.pack(fill="x")
        try:
            self.logo = tk.PhotoImage(file=str(HERE / "assets" / "icon-256.png")).subsample(8, 8)
            ttk.Label(head, image=self.logo).pack(side="left", padx=(0, 8))
        except tk.TclError:
            pass
        ttk.Label(head, text=APP, style="Title.TLabel").pack(side="left")
        ttk.Label(head, text=f"  v{local_version()}", style="Muted.TLabel").pack(side="left", pady=(6, 0))
        self.device_lbl = ttk.Label(head, text="Engine not loaded yet", style="Muted.TLabel")
        self.device_lbl.pack(side="right")
        self.update_btn = ttk.Button(head, text="Update available - install", command=self.do_update)
        threading.Thread(target=self.check_update, daemon=True).start()

        body = ttk.PanedWindow(outer, orient="horizontal")
        body.pack(fill="both", expand=True, pady=(10, 0))

        # ---- left column
        left = ttk.Frame(body, padding=(0, 0, 10, 0))
        body.add(left, weight=1)

        drop_text = ("Drag audio or video files here" if dnd_ok else "Add audio or video files")
        self.drop = tk.Label(left, text=f"⬇  {drop_text}\nMP3, WAV, M4A, MP4, MOV, FLAC...",
                             bg="#eef2ff", fg="#2f3fbf", font=("Segoe UI", 11), height=4,
                             relief="groove", bd=2, cursor="hand2")
        self.drop.pack(fill="x")
        self.drop.bind("<Button-1>", lambda e: self.add_files())
        if dnd_ok:
            from tkinterdnd2 import DND_FILES
            for w in (self.drop,):
                w.drop_target_register(DND_FILES)
                w.dnd_bind("<<Drop>>", self.on_drop)

        btns = ttk.Frame(left)
        btns.pack(fill="x", pady=8)
        ttk.Button(btns, text="Add files…", command=self.add_files).pack(side="left")
        ttk.Button(btns, text="Add folder…", command=self.add_folder).pack(side="left", padx=6)
        ttk.Button(btns, text="Remove", command=self.remove_selected).pack(side="left")
        ttk.Button(btns, text="Clear", command=self.clear).pack(side="left", padx=6)

        cols = ("name", "status")
        self.tree = ttk.Treeview(left, columns=cols, show="headings", height=8, selectmode="extended")
        self.tree.heading("name", text="File")
        self.tree.heading("status", text="Status")
        self.tree.column("name", width=260)
        self.tree.column("status", width=110, anchor="center")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", self.open_selected)
        if dnd_ok:
            from tkinterdnd2 import DND_FILES
            self.tree.drop_target_register(DND_FILES)
            self.tree.dnd_bind("<<Drop>>", self.on_drop)
        ttk.Label(left, text="Double-click a finished file to open its transcript.",
                  style="Muted.TLabel").pack(anchor="w", pady=(4, 0))

        # settings
        st = ttk.LabelFrame(left, text="Settings", padding=10)
        st.pack(fill="x", pady=(10, 0))
        st.columnconfigure(1, weight=1)

        ttk.Label(st, text="Model").grid(row=0, column=0, sticky="w", pady=3)
        self.model_var = tk.StringVar(value=MODELS[0][0])
        ttk.Combobox(st, textvariable=self.model_var, values=[m[0] for m in MODELS],
                     state="readonly").grid(row=0, column=1, sticky="ew", pady=3)

        ttk.Label(st, text="Language").grid(row=1, column=0, sticky="w", pady=3)
        self.lang_var = tk.StringVar(value=LANGS[0][0])
        ttk.Combobox(st, textvariable=self.lang_var, values=[l[0] for l in LANGS],
                     state="readonly").grid(row=1, column=1, sticky="ew", pady=3)

        ttk.Label(st, text="Task").grid(row=2, column=0, sticky="w", pady=3)
        self.task_var = tk.StringVar(value="Transcribe")
        ttk.Combobox(st, textvariable=self.task_var, values=["Transcribe", "Translate to English"],
                     state="readonly").grid(row=2, column=1, sticky="ew", pady=3)

        ttk.Label(st, text="Save to").grid(row=3, column=0, sticky="w", pady=3)
        of = ttk.Frame(st)
        of.grid(row=3, column=1, sticky="ew", pady=3)
        self.out_var = tk.StringVar(value="")
        self.out_lbl = ttk.Label(of, text="Same folder as each file", style="Muted.TLabel")
        self.out_lbl.pack(side="left")
        ttk.Button(of, text="Change…", command=self.pick_out).pack(side="right")

        self.ts_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(st, text="Timestamps in .txt", variable=self.ts_var).grid(
            row=4, column=0, columnspan=2, sticky="w", pady=(4, 0))
        self.cpu_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(st, text="Use CPU instead of GPU", variable=self.cpu_var).grid(
            row=5, column=0, columnspan=2, sticky="w")

        act = ttk.Frame(left)
        act.pack(fill="x", pady=(10, 0))
        self.start_btn = ttk.Button(act, text="▶  Transcribe", style="Big.TButton", command=self.start)
        self.start_btn.pack(side="left", fill="x", expand=True)
        self.cancel_btn = ttk.Button(act, text="Stop", command=self.stop, state="disabled")
        self.cancel_btn.pack(side="left", padx=(6, 0))

        # ---- right column
        right = ttk.Frame(body)
        body.add(right, weight=2)

        self.now_lbl = ttk.Label(right, text="Ready", font=("Segoe UI Semibold", 11))
        self.now_lbl.pack(anchor="w")
        self.file_pb = ttk.Progressbar(right, maximum=100)
        self.file_pb.pack(fill="x", pady=(6, 2))
        self.eta_lbl = ttk.Label(right, text="", style="Muted.TLabel")
        self.eta_lbl.pack(anchor="w")
        ttk.Label(right, text="Overall", style="Muted.TLabel").pack(anchor="w", pady=(6, 0))
        self.all_pb = ttk.Progressbar(right, maximum=100)
        self.all_pb.pack(fill="x", pady=(2, 8))

        tf = ttk.Frame(right)
        tf.pack(fill="both", expand=True)
        self.text = tk.Text(tf, wrap="word", font=("Segoe UI", 11), padx=12, pady=10,
                            relief="flat", bg="#fbfbfd", spacing1=2, spacing3=4)
        sb = ttk.Scrollbar(tf, command=self.text.yview)
        self.text.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        self.text.tag_configure("time", foreground="#2f5bff", font=("Consolas", 10))
        self.text.tag_configure("note", foreground="#667085", font=("Segoe UI", 10, "italic"))
        self.text.tag_configure("err", foreground="#d92d20")
        self.note("Add files, choose a model, and press Transcribe. The transcript appears here as it is written.")

        bottom = ttk.Frame(right)
        bottom.pack(fill="x", pady=(8, 0))
        ttk.Button(bottom, text="Copy transcript", command=self.copy_text).pack(side="left")
        ttk.Button(bottom, text="Open output folder", command=self.open_folder).pack(side="left", padx=6)

    # ---------- updates
    def check_update(self):
        try:
            url = f"https://raw.githubusercontent.com/{REPO}/main/VERSION"
            with urllib.request.urlopen(url, timeout=8) as r:
                latest = r.read().decode().strip()
            if vtuple(latest) > vtuple(local_version()):
                self.q.put(("update", latest))
        except Exception:
            pass  # offline or GitHub unreachable: just skip

    def do_update(self):
        if self.worker and self.worker.is_alive():
            messagebox.showinfo(APP, "Wait for the current transcription to finish, then update.")
            return
        if not messagebox.askyesno(APP, "Download the latest Earshot from GitHub and restart?"):
            return
        subprocess.Popen(["cmd", "/c", "start", "", str(HERE / "Update.bat")], cwd=str(HERE))
        self.root.destroy()
        os._exit(0)

    # ---------- helpers
    def note(self, msg, tag="note"):
        self.text.insert("end", msg + "\n", tag)
        self.text.see("end")

    def add_paths(self, paths):
        known = {str(i["path"]).lower() for i in self.items}
        added = 0
        for p in paths:
            p = Path(p)
            cands = sorted(f for f in p.rglob("*") if f.suffix.lower() in MEDIA_EXT) if p.is_dir() else [p]
            for f in cands:
                if f.is_file() and str(f).lower() not in known:
                    known.add(str(f).lower())
                    iid = self.tree.insert("", "end", values=(f.name, "Queued"))
                    self.items.append({"path": f, "status": "Queued", "iid": iid, "out": None})
                    added += 1
        if not added and paths:
            self.note("No new audio/video files found in what you added.")

    def on_drop(self, e):
        self.add_paths(self.root.tk.splitlist(e.data))

    def add_files(self):
        fs = filedialog.askopenfilenames(title="Choose audio or video files", filetypes=[
            ("Audio/Video", " ".join("*" + x for x in sorted(MEDIA_EXT))), ("All files", "*.*")])
        self.add_paths(fs)

    def add_folder(self):
        d = filedialog.askdirectory(title="Choose a folder")
        if d:
            self.add_paths([d])

    def remove_selected(self):
        if self.busy():
            return
        for iid in self.tree.selection():
            self.tree.delete(iid)
            self.items = [i for i in self.items if i["iid"] != iid]

    def clear(self):
        if self.busy():
            return
        self.tree.delete(*self.tree.get_children())
        self.items = []

    def pick_out(self):
        d = filedialog.askdirectory(title="Save transcripts to…")
        if d:
            self.out_var.set(d)
            self.out_lbl.config(text=d if len(d) < 34 else "…" + d[-33:])

    def set_status(self, item, status):
        item["status"] = status
        self.tree.set(item["iid"], "status", status)

    def busy(self):
        if self.worker and self.worker.is_alive():
            messagebox.showinfo(APP, "Please wait until transcription finishes (or press Stop).")
            return True
        return False

    def open_selected(self, _e=None):
        sel = self.tree.selection()
        for i in self.items:
            if sel and i["iid"] == sel[0] and i["out"]:
                os.startfile(str(i["out"]))

    def open_folder(self):
        d = self.out_var.get()
        if not d:
            done = [i for i in self.items if i["out"]]
            d = str(done[-1]["out"].parent) if done else (str(self.items[0]["path"].parent) if self.items else "")
        if d:
            os.startfile(d)

    def copy_text(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.text.get("1.0", "end").strip())
        self.now_lbl.config(text="Transcript copied to clipboard")

    # ---------- run
    def start(self):
        if FW_ERROR:
            messagebox.showerror(APP, f"Transcription engine not installed:\n{FW_ERROR}\n\nRun Install.bat.")
            return
        todo = [i for i in self.items if i["status"] in ("Queued", "Failed", "Stopped")]
        if not todo:
            messagebox.showinfo(APP, "Add some audio or video files first.")
            return
        cfg = {
            "model": dict(MODELS)[self.model_var.get()],
            "lang": dict(LANGS)[self.lang_var.get()],
            "task": "translate" if self.task_var.get().startswith("Translate") else "transcribe",
            "out": self.out_var.get() or None,
            "ts": self.ts_var.get(),
            "cpu": self.cpu_var.get(),
        }
        self.cancel.clear()
        self.start_btn.config(state="disabled")
        self.cancel_btn.config(state="normal")
        self.text.delete("1.0", "end")
        self.worker = threading.Thread(target=self.run, args=(todo, cfg), daemon=True)
        self.worker.start()

    def stop(self):
        self.cancel.set()
        self.now_lbl.config(text="Stopping after the current segment…")

    def load_model(self, name, force_cpu):
        key = (name, force_cpu)
        if self.model is not None and self.model_key == key:
            return
        self.model = None
        self.q.put(("now", f"Loading {name} (first time downloads it, ~1.5 GB - this can take a few minutes)…"))
        if not force_cpu:
            try:
                m = WhisperModel(name, device="cuda", compute_type="float16")
                self.model, self.device = BatchedInferencePipeline(model=m), "cuda"
                self.model_key = key
                return
            except Exception as e:
                self.q.put(("note", f"GPU not available ({e}). Using CPU - this will be slower."))
        m = WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=os.cpu_count() or 4)
        self.model, self.device, self.model_key = m, "cpu", key

    def run(self, todo, cfg):
        n = len(todo)
        try:
            self.load_model(cfg["model"], cfg["cpu"])
            self.q.put(("device", "⚡ NVIDIA GPU" if self.device == "cuda" else "CPU mode"))
        except Exception as e:
            self.q.put(("fatal", f"Could not load the model:\n{e}"))
            return

        for idx, item in enumerate(todo):
            if self.cancel.is_set():
                break
            self.q.put(("status", item, "Working…"))
            self.q.put(("header", item["path"].name))
            try:
                self.transcribe_one(item, cfg, idx, n)
            except Exception as e:
                msg = str(e)
                if self.device == "cuda" and any(k in msg.lower() for k in ("out of memory", "cublas", "cudnn", "cuda")):
                    self.q.put(("note", f"GPU error: {msg}\nRetrying this file on CPU…"))
                    try:
                        self.model_key = None
                        self.load_model(cfg["model"], True)
                        self.q.put(("device", "CPU mode"))
                        self.transcribe_one(item, cfg, idx, n)
                        continue
                    except Exception as e2:
                        msg = str(e2)
                self.q.put(("status", item, "Failed"))
                self.q.put(("err", f"Failed: {msg}"))
                traceback.print_exc()
        self.q.put(("finished", None))

    def transcribe_one(self, item, cfg, idx, n):
        t0 = time.time()
        kw = dict(language=cfg["lang"], task=cfg["task"], beam_size=5, vad_filter=True)
        if self.device == "cuda":
            kw["batch_size"] = 8
        else:
            kw["condition_on_previous_text"] = False
        segments, info = self.model.transcribe(str(item["path"]), **kw)
        total = info.duration or 1
        if info.language:
            self.q.put(("note", f"Length {short(total)} · language: {info.language} ({info.language_probability:.0%})"))
        segs = []
        stopped = False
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
            self.q.put(("seg", short(s.start), text))
            self.q.put(("progress", pct, (idx + pct / 100) / n * 100,
                        f"{pct:.0f}%  ·  elapsed {short(el)}  ·  about {short(eta)} left"))

        if segs:
            out_dir = Path(cfg["out"]) if cfg["out"] else item["path"].parent
            out_dir.mkdir(parents=True, exist_ok=True)
            base = out_dir / item["path"].stem
            write_outputs(base, segs, cfg["ts"])
            item["out"] = base.with_suffix(".txt")
        took = time.time() - t0
        if stopped:
            self.q.put(("status", item, "Stopped"))
            self.q.put(("note", "Stopped. Partial transcript saved." if segs else "Stopped."))
        else:
            self.q.put(("status", item, "Done ✓"))
            self.q.put(("progress", 100, (idx + 1) / n * 100,
                        f"Finished in {short(took)}  ({total / max(took, 1e-6):.0f}x real time)"))
            if item["out"]:
                self.q.put(("note", f"Saved {item['out'].name} / .srt / .vtt"))

    # ---------- UI thread: process messages from worker
    def poll(self):
        try:
            while True:
                m = self.q.get_nowait()
                kind = m[0]
                if kind == "update":
                    self.update_btn.config(text=f"Update to v{m[1]}")
                    self.update_btn.pack(side="right", padx=8)
                elif kind == "now":
                    self.now_lbl.config(text=m[1])
                elif kind == "device":
                    self.device_lbl.config(text=f"Running on: {m[1]}")
                elif kind == "status":
                    self.set_status(m[1], m[2])
                elif kind == "header":
                    self.now_lbl.config(text=f"Transcribing {m[1]}")
                    self.file_pb["value"] = 0
                    self.eta_lbl.config(text="Starting…")
                    if self.text.get("1.0", "end").strip():
                        self.text.insert("end", "\n")
                    self.text.insert("end", f"━━ {m[1]} ━━\n", "note")
                elif kind == "seg":
                    self.text.insert("end", f"[{m[1]}]  ", "time")
                    self.text.insert("end", m[2] + "\n")
                    self.text.see("end")
                elif kind == "progress":
                    self.file_pb["value"] = m[1]
                    self.all_pb["value"] = m[2]
                    self.eta_lbl.config(text=m[3])
                elif kind == "note":
                    self.note(m[1])
                elif kind == "err":
                    self.note(m[1], "err")
                elif kind == "fatal":
                    self.note(m[1], "err")
                    messagebox.showerror(APP, m[1])
                    self.reset_buttons()
                elif kind == "finished":
                    self.reset_buttons()
                    done = sum(1 for i in self.items if i["status"].startswith("Done"))
                    self.now_lbl.config(text=f"All done - {done} file(s) transcribed" if not self.cancel.is_set()
                                        else "Stopped")
        except queue.Empty:
            pass
        self.root.after(80, self.poll)

    def reset_buttons(self):
        self.start_btn.config(state="normal")
        self.cancel_btn.config(state="disabled")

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
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("unknownleaves.Earshot")
        except Exception:
            pass
    dnd_ok = False
    try:
        from tkinterdnd2 import TkinterDnD
        root = TkinterDnD.Tk()
        dnd_ok = True
    except Exception:
        root = tk.Tk()
    EarshotApp(root, dnd_ok)
    root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        err = traceback.format_exc()
        try:
            (Path(__file__).with_name("earshot_error.log")).write_text(err, encoding="utf-8")
            r = tk.Tk(); r.withdraw()
            messagebox.showerror(APP, "Earshot hit an error:\n\n" + err[-1500:])
        except Exception:
            print(err)
