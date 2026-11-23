"""
Earshot (command line) - fast, accurate, private transcription with Whisper.
Uses your NVIDIA GPU via faster-whisper; falls back to CPU automatically.

Usage:
    python earshot_cli.py "C:\\path\\to\\audio.mp3" [more files or folders...]
    python earshot_cli.py my_folder --model large-v3-turbo --language en
    (or drag files/folders onto Transcribe.bat (command-line mode))

Writes .txt, .srt and .vtt next to each input file (or into --out).
"""
import argparse
import glob
import os
import sys
import time
from pathlib import Path

MEDIA_EXT = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".opus", ".flac", ".wma", ".webm",
             ".mp4", ".mov", ".mkv", ".avi", ".m4v", ".3gp", ".amr"}


def add_nvidia_dlls():
    """On Windows, make the pip-installed CUDA/cuDNN DLLs findable."""
    if os.name != "nt":
        return
    for sp in sys.path:
        for bin_dir in glob.glob(os.path.join(sp, "nvidia", "*", "bin")):
            try:
                os.add_dll_directory(bin_dir)
            except (OSError, AttributeError):
                pass
            os.environ["PATH"] = bin_dir + os.pathsep + os.environ.get("PATH", "")


add_nvidia_dlls()

# Compatibility: newer PyAV (15+) removed the 'metadata_errors' option that
# faster-whisper still passes when opening audio. Drop it so any PyAV works.
try:
    import av as _av
    _av_open = _av.open

    def _open_compat(*a, **k):
        k.pop("metadata_errors", None)
        return _av_open(*a, **k)

    _av.open = _open_compat
except ImportError:
    pass

try:
    from faster_whisper import WhisperModel, BatchedInferencePipeline
except ImportError:
    print("faster-whisper is not installed. Run:\n"
          "  pip install -U faster-whisper nvidia-cublas-cu12 \"nvidia-cudnn-cu12==9.*\"")
    input("\nPress Enter to close...")
    sys.exit(1)


def ts(sec, sep=","):
    ms = int(round(max(0.0, sec) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def short(sec):
    sec = int(sec)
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


def collect(paths):
    files = []
    for p in paths:
        p = Path(p.strip('"'))
        if p.is_dir():
            files += sorted(f for f in p.rglob("*") if f.suffix.lower() in MEDIA_EXT)
        elif p.is_file():
            files.append(p)
        else:
            print(f"! Not found: {p}")
    return files


def load_model(name, force_cpu):
    if not force_cpu:
        try:
            m = WhisperModel(name, device="cuda", compute_type="float16")
            return m, "cuda"
        except Exception as e:
            print(f"! GPU not available ({e.__class__.__name__}: {e}).\n  Falling back to CPU (slower).")
    threads = max(1, (os.cpu_count() or 4))
    return WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=threads), "cpu"


def transcribe_file(pipe, device, path, args):
    t0 = time.time()
    kw = dict(language=args.language, task=args.task, beam_size=5,
              vad_filter=True)
    if device == "cuda":
        kw["batch_size"] = args.batch_size
    else:
        kw["condition_on_previous_text"] = False  # avoids repetition loops on long audio
    segments, info = pipe.transcribe(str(path), **kw)
    total = info.duration or 1
    lang = f"{info.language} ({info.language_probability:.0%})" if info.language else "?"
    print(f"  Length {short(total)} · language {lang}")

    segs = []
    for s in segments:
        text = s.text.strip()
        if not text:
            continue
        segs.append({"start": s.start, "end": s.end, "text": text})
        pct = min(100, s.end / total * 100)
        el = time.time() - t0
        eta = el / max(pct, 0.1) * (100 - pct)
        bar = "#" * int(pct // 4)
        sys.stdout.write(f"\r  [{bar:<25}] {pct:5.1f}%  elapsed {short(el)}  left ~{short(eta)}   ")
        sys.stdout.flush()
        if args.show:
            sys.stdout.write(f"\n  [{short(s.start)}] {text}\n")

    out_dir = Path(args.out) if args.out else path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    base = out_dir / path.stem
    base.with_suffix(".txt").write_text("\n\n".join(paragraphs(segs)) + "\n", encoding="utf-8")
    base.with_suffix(".srt").write_text(
        "\n".join(f"{i}\n{ts(s['start'])} --> {ts(s['end'])}\n{s['text']}\n" for i, s in enumerate(segs, 1)),
        encoding="utf-8")
    base.with_suffix(".vtt").write_text(
        "WEBVTT\n\n" + "\n".join(f"{ts(s['start'], '.')} --> {ts(s['end'], '.')}\n{s['text']}\n" for s in segs),
        encoding="utf-8")
    took = time.time() - t0
    print(f"\r  Done in {short(took)} ({total / max(took, 1e-6):.1f}x real time) -> {base}.txt / .srt / .vtt" + " " * 20)


def main():
    ap = argparse.ArgumentParser(description="Transcribe audio/video with Whisper (GPU accelerated).")
    ap.add_argument("inputs", nargs="+", help="Files or folders")
    ap.add_argument("--model", default="large-v3-turbo",
                    help="large-v3-turbo (default, accurate+fast), large-v3 (most accurate, slower), medium, small, base")
    ap.add_argument("--language", default=None, help="e.g. en, es, fr. Default: auto-detect")
    ap.add_argument("--task", default="transcribe", choices=["transcribe", "translate"])
    ap.add_argument("--out", default=None, help="Output folder (default: next to each file)")
    ap.add_argument("--batch-size", type=int, default=8, help="GPU batch size; lower to 4 if you get out-of-memory")
    ap.add_argument("--cpu", action="store_true", help="Force CPU")
    ap.add_argument("--show", action="store_true", help="Print text as it is transcribed")
    args = ap.parse_args()

    files = collect(args.inputs)
    if not files:
        print("No audio/video files found.")
        return

    print(f"Loading {args.model} (first run downloads it, ~1.5 GB)...")
    model, device = load_model(args.model, args.cpu)
    pipe = BatchedInferencePipeline(model=model) if device == "cuda" else model
    print(f"Running on {'NVIDIA GPU' if device == 'cuda' else 'CPU'}.\n")

    for i, f in enumerate(files, 1):
        print(f"[{i}/{len(files)}] {f.name}")
        try:
            transcribe_file(pipe, device, f, args)
        except RuntimeError as e:
            if device == "cuda" and ("out of memory" in str(e).lower() or "cublas" in str(e).lower()
                                     or "cudnn" in str(e).lower()):
                print(f"\n! GPU error: {e}\n  Retrying this file on CPU...")
                model, device = load_model(args.model, True)
                pipe = model
                transcribe_file(pipe, device, f, args)
            else:
                print(f"\n! Failed: {e}")
        except Exception as e:
            print(f"\n! Failed: {e}")
        print()
    print("All done.")


if __name__ == "__main__":
    main()
