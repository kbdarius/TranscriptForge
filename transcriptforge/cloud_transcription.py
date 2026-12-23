"""Opt-in OpenAI file transcription. Never use summary OAuth credentials."""

import io
import json
import os
import uuid
import wave
from urllib import error, request

import numpy as np

from .chatgpt_auth import ChatGPTAuthStore
from .models import ProcessingStats, Segment
from .settings import settings_dir

MODEL = "gpt-transcribe"
LOCAL = "Local Whisper"
CLOUD = "OpenAI GPT-Transcribe"


def store():
    return ChatGPTAuthStore(settings_dir() / "transcription")


def api_key():
    saved = store().load() or {}
    return (saved.get("key") or os.environ.get("OPENAI_API_KEY", "")).strip()


def _call(key, data=None, content_type=None):
    if not key or not key.isascii() or any(c.isspace() for c in key):
        raise RuntimeError("Enter a valid OpenAI API key in Setup > Transcription.")
    path = "audio/transcriptions" if data is not None else "models/" + MODEL
    req = request.Request("https://api.openai.com/v1/" + path, data=data)
    req.add_unredirected_header("Authorization", "Bearer " + key)
    if content_type:
        req.add_header("Content-Type", content_type)
    try:
        with request.urlopen(req, timeout=120 if data else 15) as response:
            result = json.load(response)
    except error.HTTPError as exc:
        detail = {
            401: "API key rejected. Replace it in Setup > Transcription.",
            403: "Check this project's model and audio permissions.",
            404: "GPT-Transcribe is unavailable for this project.",
            429: "Check API credits and rate limits before retrying.",
        }.get(exc.code, "Check model access and try again later.")
        raise RuntimeError(f"OpenAI HTTP {exc.code}: {detail}") from None
    except (OSError, ValueError):
        raise RuntimeError("Could not reach OpenAI or read its response.") from None
    if not isinstance(result, dict):
        raise RuntimeError("Unexpected OpenAI response.")
    return result


def check_access(key):
    if _call(key).get("id") != MODEL:
        raise RuntimeError("The project did not confirm GPT-Transcribe access.")


def show_settings(parent, current, on_save):
    import threading
    import tkinter as tk
    from tkinter import ttk

    dialog = tk.Toplevel(parent)
    dialog.title("Transcription engine")
    dialog.transient(parent)
    dialog.grab_set()
    frame = ttk.Frame(dialog, padding=16)
    frame.pack(fill="both", expand=True)
    choice = tk.StringVar(value=current)
    for engine in (LOCAL, CLOUD):
        ttk.Radiobutton(frame, text=engine, variable=choice, value=engine).pack(anchor="w", pady=3)
    ttk.Label(frame, wraplength=430, text=(
        "GPT-Transcribe sends audio to OpenAI and uses your API project’s credits or billing. "
        "Use a key from the project linked to your Pro benefit. ChatGPT summary sign-in is separate. "
        "Speaker matching stays local. Times are approximate audio ranges."
    )).pack(anchor="w", pady=8)
    ttk.Label(frame, text="OpenAI API key (leave blank to keep the current key)").pack(anchor="w")
    entry = ttk.Entry(frame, width=54, show="*")
    entry.pack(fill="x", pady=5)
    status = tk.StringVar(value="A saved key takes priority over OPENAI_API_KEY.")
    ttk.Label(frame, textvariable=status, wraplength=430).pack(anchor="w", pady=5)
    actions = ttk.Frame(frame)
    actions.pack(fill="x")

    def close():
        entry.delete(0, "end")
        dialog.destroy()
        parent.grab_set()

    def test():
        value = entry.get().strip()
        result = []
        def worker():
            try:
                check_access(value or api_key())
                result.append("Model available. No audio sent. Click Save to apply.")
            except RuntimeError as exc:
                result.append(str(exc))
            except Exception:
                result.append("Cannot read key. Enter a new one.")

        def poll():
            if not result:
                dialog.after(150, poll)
                return
            status.set(result[0])
            check.configure(state="normal")
            entry.configure(state="normal")

        status.set("Checking model access without audio...")
        entry.configure(state="disabled")
        check.configure(state="disabled")
        threading.Thread(target=worker, daemon=True).start()
        poll()

    def save():
        value = entry.get().strip()
        try:
            if value:
                store().save({"key": value})
            if choice.get() == CLOUD and not api_key():
                status.set("Enter an OpenAI API key before selecting GPT-Transcribe.")
                return
            on_save(choice.get())
        except Exception:
            status.set("Could not save settings. Check Windows credential storage.")
            return
        close()

    def forget():
        try:
            store().clear()
        except OSError:
            status.set("Could not remove the stored key.")
            return
        entry.delete(0, "end")
        status.set("Stored transcription key removed. Environment settings are unchanged.")

    check = ttk.Button(actions, text="Test access", command=test)
    check.pack(side="left")
    ttk.Button(actions, text="Forget key", command=forget).pack(side="left", padx=4)
    ttk.Button(actions, text="Save", command=save).pack(side="right")
    ttk.Button(actions, text="Cancel", command=close).pack(side="right", padx=4)
    dialog.protocol("WM_DELETE_WINDOW", close)
    dialog.bind("<Escape>", lambda _: close())


def _upload(samples, rate, language, key):
    audio = io.BytesIO()
    with wave.open(audio, "wb") as wav:
        wav.setparams((1, 2, rate, 0, "NONE", "NONE"))
        wav.writeframes(np.clip(samples * 32768, -32768, 32767).astype("<i2").tobytes())
    boundary = uuid.uuid4().hex
    body = bytearray()
    fields = {"model": MODEL, "response_format": "json"}
    if language and language.lower() != "auto":
        fields["languages[]"] = language.strip().split("-")[0].lower()
    for name, value in fields.items():
        body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="audio.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode())
    body.extend(audio.getvalue())
    body.extend(f"\r\n--{boundary}--\r\n".encode())
    result = _call(key, bytes(body), f"multipart/form-data; boundary={boundary}")
    if not isinstance(result.get("text"), str):
        raise RuntimeError("OpenAI returned no transcription field.")
    return result["text"].strip()


def chunks(samples, rate, analysis, names):
    """Cover every sample once. Prefer local speaker turns and quiet boundaries."""
    cuts = []
    previous = None
    for start, end, label in getattr(analysis, "interval_labels", ()):
        speaker = names.get(label) or label
        if previous and previous[1] != speaker:
            cut = round((previous[0] + start) * rate / 2)
            if 0 < cut < len(samples) and (not cuts or cut > cuts[-1]):
                cuts.append(cut)
        previous = end, speaker
    left = 0
    for right in cuts + [len(samples)]:
        while right - left > 45 * rate:
            # Split longer turns near a pause rather than at an arbitrary word.
            split = min(range(left + 38 * rate, left + 45 * rate, rate // 10),
                        key=lambda i: np.mean(np.abs(samples[i:i + rate // 10])))
            yield left, split
            left = split
        yield left, right
        left = right


def transcribe_cloud(samples, rate, analysis, names, language, cancel, status, progress):
    key = api_key()
    segments = []
    for left, right in chunks(samples, rate, analysis, names):
        if cancel.is_set():
            raise InterruptedError("Transcription cancelled")
        status(f"GPT-Transcribe: {left / rate:.0f}–{right / rate:.0f}s of {len(samples) / rate:.0f}s")
        clip = samples[left:right]
        if np.any(clip):
            text = _upload(clip, rate, language, key)
            if cancel.is_set():
                raise InterruptedError("Transcription cancelled")
            if text:
                segments.append(Segment(left / rate, right / rate, text))
        progress(right / len(samples))
    if not segments:
        raise RuntimeError("GPT-Transcribe returned no speech. Recording not archived.")
    return segments, ProcessingStats()
