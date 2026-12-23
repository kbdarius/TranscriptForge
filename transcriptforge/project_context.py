"""Local discovery and per-destination preferences for meeting summaries."""

import json
import os
import re
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .output import atomic_write
from .settings import settings_dir


def folder_key(folder):
    return os.path.normcase(str(Path(folder).expanduser().resolve()))


def _choices():
    path = settings_dir() / "summary-contexts.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        data = {}
    if not isinstance(data, dict):
        raise ValueError("Invalid saved context choices")
    return path, data


def remember(folder, selected):
    path, data = _choices()
    data[folder_key(folder)] = str(selected.resolve())
    atomic_write(path, json.dumps(data, indent=2))


def _files(directory):
    try:
        return sorted((p for p in directory.iterdir() if p.suffix.lower() in {".yaml", ".yml"}
                       and "context" in p.stem.lower() and p.is_file()),
                      key=lambda p: (p.stem.lower() == "project_context",
                                     tuple(map(int, re.findall(r"\d+", p.stem)))), reverse=True)
    except OSError:
        return []


def candidates(folder, title):
    """Prefer the exact saved path, then the nearest project, then sibling Code projects."""
    folder = Path(folder).resolve()
    saved = _choices()[1].get(folder_key(folder))
    if isinstance(saved, str) and Path(saved).is_file():
        return "Remembered for this folder", [Path(saved)]
    local = []
    for parent in (folder, *folder.parents):
        if parent == Path.home() or parent == parent.parent:
            break
        if not local:
            local = _files(parent) or _files(parent / "Context")
            if local and local[0].name.lower() == "project_context.yaml":
                return "Recommended from this project", local
        code = parent if parent.name.lower() == "code" else parent / "Code"
        if code.is_dir():
            options = list(local)
            for project in sorted(code.iterdir()):
                if project.name.lower() not in {"archive", "other"} and project.is_dir():
                    options.extend(_files(project)[:1])
            options = list(dict.fromkeys(options))
            if options:
                hint = f"{folder.name} {title}".casefold()
                matches = [p for p in options if re.search(r"\b" + re.escape(p.parent.name.casefold()) + r"\b", hint)]
                if len(matches) == 1:
                    return "Recommended by meeting or folder name", matches + [p for p in options if p not in matches]
                if local:
                    return "Recommended from this project", options
                return "Choose a project or ask AI", options
    if local:
        return "Recommended from this project", local
    return "Browse for project YAML", []


def excerpt(path):
    """Read text only, never execute YAML tags or follow arbitrary index links."""
    if path.suffix.lower() not in {".yaml", ".yml"}:
        raise ValueError("Select a YAML file.")
    def read(file):
        with file.open(encoding="utf-8-sig", errors="replace") as stream:
            return stream.read(24000)

    raw = read(path)
    parts = [raw[:3200]]
    if path.name.lower() == "project_context.yaml":
        root = path.resolve().parent
        links = re.findall(r"""(?m)^\s*path:\s*['"]?(agent/references/[\w.-]+\.ya?ml)['"]?\s*$""", raw)
        for link in dict.fromkeys(links):
            if len(parts) == 4:
                break
            file = (root / link).resolve()
            if file.is_relative_to(root) and file.is_file():
                parts.append(read(file)[:1800])
    else:
        parts = [raw[:8600]]
    lines = (line for part in parts for line in part.splitlines())
    return "\n".join(line for line in lines if line.strip() and not re.search(
        r"(?i)^\s*(?:#|(?:-\s*)?(?:path|entrypoint|source_path):)|password|secret|token|api[_ -]?key|https?://|[A-Z]:[\\/]", line
    )).strip()[:8600]


def choose_context(app, folder, title):
    """Return (include summary, approved excerpt); closing leaves the job unstarted."""
    try:
        reason, paths = candidates(folder, title)
    except (ValueError, OSError, RuntimeError) as exc:
        reason, paths = f"Discovery unavailable: {exc}", []
    dialog = tk.Toplevel(app)
    dialog.title("Meeting summary")
    dialog.transient(app)
    frame = ttk.Frame(dialog, padding=14)
    frame.pack(fill="both", expand=True)
    message = tk.StringVar(value=reason)
    ttk.Label(frame, text=f"Output: {folder}", wraplength=620).pack(anchor="w")
    ttk.Label(frame, textvariable=message, wraplength=620).pack(anchor="w", pady=6)
    row = ttk.Frame(frame)
    row.pack(fill="x")
    picker = ttk.Combobox(row, state="readonly", width=56)
    picker.pack(side="left", expand=True, fill="x")
    location = tk.StringVar()
    ttk.Label(frame, textvariable=location, wraplength=620).pack(anchor="w", pady=5)
    ttk.Label(frame, text="Review or edit what will be sent with the transcript. Only the file choice is remembered.").pack(anchor="w")
    preview = tk.Text(frame, width=76, height=12, wrap="word")
    preview.pack(fill="both", expand=True, pady=6)
    result = None
    provider = app.summary_provider_var.get()
    model = app.copilot_model_var.get()

    def show(index):
        picker.configure(values=[f"{p.parent.name} / {p.name}" for p in paths])
        preview.delete("1.0", "end")
        use.configure(state="disabled")
        if index < 0:
            return
        picker.current(index)
        path = paths[index]
        location.set(str(path))
        try:
            text = excerpt(path)
            if not text:
                raise ValueError("No usable context in this file.")
            preview.insert("1.0", text)
            use.configure(state="normal")
        except (ValueError, OSError, RuntimeError) as exc:
            message.set(f"Cannot read context: {exc}")

    def browse():
        selected = filedialog.askopenfilename(parent=dialog, title="Choose project context",
                                              filetypes=[("YAML", "*.yaml *.yml")])
        if selected:
            paths.append(Path(selected))
            message.set("Selected manually")
            show(len(paths) - 1)

    def finish(include, context=False):
        nonlocal result
        text = ""
        if context:
            text = preview.get("1.0", "end-1c").strip()
            if not text or len(text) > 8600:
                message.set("Enter between 1 and 8,600 characters or choose transcript only.")
                return
            try:
                remember(folder, paths[picker.current()])
            except (OSError, ValueError) as exc:
                messagebox.showwarning("Could not remember file", str(exc), parent=dialog)
        result = include, text
        dialog.destroy()

    def suggest():
        labels = [p.parent.name + " / " + p.stem for p in paths]
        prompt = json.dumps({"meeting": title[:200], "folder": folder.name,
                             "projects": dict(enumerate(labels, 1))})
        answer = []
        message.set("Checking project names with the selected AI…")
        ai.configure(state="disabled")
        picker.configure(state="disabled")
        browse_button.configure(state="disabled")
        use.configure(state="disabled")

        def work():
            try:
                client = app._summary_client(model, provider)
                answer.append(int(client.choose_project(prompt).strip()))
            except Exception:
                answer.append(-1)

        def poll():
            if not answer:
                dialog.after(150, poll)
                return
            picker.configure(state="readonly")
            browse_button.configure(state="normal")
            ai.configure(state="normal")
            if 1 <= answer[0] <= len(labels):
                message.set("AI recommendation — review before using")
                show(answer[0] - 1)
            else:
                message.set("No clear AI match. Choose a file or continue without context.")
                if picker.current() >= 0:
                    show(picker.current())

        threading.Thread(target=work, daemon=True).start()
        poll()

    picker.bind("<<ComboboxSelected>>", lambda _: (message.set("Selected manually"), show(picker.current())))
    browse_button = ttk.Button(row, text="Browse…", command=browse)
    browse_button.pack(side="left", padx=5)
    ai = ttk.Button(row, text="Ask AI", command=suggest)
    if paths and not reason.startswith("Remembered"):
        ai.pack(side="left")
        ttk.Label(frame, text="Ask AI sends the meeting name, folder name and candidate labels only.").pack(anchor="w")
    actions = ttk.Frame(frame)
    actions.pack(fill="x", pady=8)
    use = ttk.Button(actions, text="Use context & remember", command=lambda: finish(True, True))
    use.pack(side="left")
    ttk.Button(actions, text="Transcript only", command=lambda: finish(True)).pack(side="left", padx=6)
    ttk.Button(actions, text="No summary", command=lambda: finish(False)).pack(side="left")
    ttk.Button(actions, text="Cancel", command=dialog.destroy).pack(side="right")
    show(0 if paths and reason.startswith(("Remembered", "Recommended")) else -1)
    dialog.bind("<Escape>", lambda _: dialog.destroy())
    dialog.grab_set()
    app.wait_window(dialog)
    return result
