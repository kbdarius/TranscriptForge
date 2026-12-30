import os
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from .models import Segment, ProcessingStats
from .settings import LiveRecordingFolderSettings
from .relay_archive import archive

_INVALID_FILENAME_CHARACTERS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_FILENAME_STEMS = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}


def sanitize_output_filename(value: str) -> str:
    """Return a Windows-safe Markdown filename without path separators."""
    filename = _INVALID_FILENAME_CHARACTERS.sub("-", str(value)).strip().rstrip(" .")
    if not filename:
        return ""
    if filename.split(".", 1)[0].upper() in _RESERVED_FILENAME_STEMS:
        filename = f"-{filename}"
    return Path(filename).with_suffix(".md").name


def timestamp(seconds: float) -> str:
    seconds = max(0.0, seconds); whole = int(seconds); fraction = int(round((seconds - whole) * 100))
    if fraction == 100: whole += 1; fraction = 0
    h, whole = divmod(whole, 3600); m, s = divmod(whole, 60)
    return f"{h:02d}:{m:02d}:{s:02d}.{fraction:02d}"

def render_markdown(source: Path, model: str, language: str, duration: float, segments: list[Segment], stats: ProcessingStats, cache: Path, include_timestamps: bool = True, summary: str = "", screenshots=()) -> str:
    lines = [f"# Transcript: {source.name}", ""]
    if summary.strip():
        lines.extend(["## Summary", "", summary.strip(), ""])
    lines.extend([f"**Generated:** {datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S %Z')}  ", f"**Source:** `{source}`  ", f"**Model:** `{model}`  ", f"**Language:** `{language}`  ", f"**Duration:** `{timestamp(duration)}`", ""])
    if model == "gpt-transcribe" and include_timestamps:
        lines.extend(["*Times are approximate audio ranges, not exact speech boundaries.*", ""])
    if screenshots:
        lines.extend(["## Screenshots", ""])
        for image_path, seconds in screenshots:
            relative = Path(image_path).relative_to(Path(image_path).parents[1]).as_posix()
            image_url = quote(relative, safe="/")
            lines.extend([f"**Time in recording: {timestamp(seconds)}**", "", f"![Screen capture at {timestamp(seconds)}]({image_url})", ""])
    lines.extend(["## Transcript", ""])
    lines.extend((f"[{timestamp(s.start)} - {timestamp(s.end)}] " if include_timestamps else "") + (f"{s.speaker}: " if s.speaker else "") + s.text.strip() for s in segments if s.text.strip())
    return "\n".join(lines) + "\n"

def atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.stem}-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content); handle.flush(); os.fsync(handle.fileno())
        os.replace(temp_name, path)
    except Exception:
        try: os.unlink(temp_name)
        except OSError: pass
        raise


def save_screenshots(screenshots, output: Path):
    """Copy live capture images beside the transcript and return linked paths."""
    screenshots = list(screenshots or ())
    if not screenshots:
        return []
    folder = output.with_name(f"{output.stem}_images")
    folder.mkdir(parents=True, exist_ok=True)
    saved = []
    for source, seconds in screenshots:
        source = Path(source)
        target = folder / source.name
        suffix = 1
        while target.exists():
            target = folder / f"{source.stem}-{suffix}{source.suffix}"
            suffix += 1
        shutil.copy2(source, target)
        saved.append((target, float(seconds)))
    return saved


def append_markdown_content(path: Path, provider: str, content: str) -> None:
    """Append manually supplied, attributed content to an existing transcript."""
    clean_provider = " ".join(provider.strip().split()) or "Unknown"
    clean_content = content.strip()
    if not clean_content:
        raise ValueError("Additional content cannot be empty")
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    separator = "\n" if existing.endswith("\n") else "\n\n"
    addition = f"## Additional content\n\n**Provided by:** {clean_provider}\n\n{clean_content}\n"
    atomic_write(path, existing + separator + addition)


def in_recording_inbox(source: Path) -> bool:
    folder = LiveRecordingFolderSettings().folder
    return bool(folder and source.resolve().parent == Path(folder).expanduser().resolve())


def save_transcript(source, output, render, log, *, rename=False, overwrite=False, archive_sha=None):
    """Commit Markdown before moving inbox media; leave other folders alone."""
    if archive_sha is not None:
        target = source.parent / "Processed" / source.name
        atomic_write(output, render(target))
        actual = archive(source, archive_sha, log)
        if actual != target:
            atomic_write(output, render(actual))
        return actual

    if not in_recording_inbox(source):
        media = source
        if rename:
            try:
                media = rename_media_to_match_output(source, output, overwrite)
            except OSError as exc:
                log(f"Warning: source media could not be renamed: {exc}")
        atomic_write(output, render(media))
        return media

    folder = source.parent / "Processed"
    stem = output.stem if rename else source.stem
    target = folder / (stem + source.suffix)
    number = 2
    while target.exists():
        target = folder / f"{stem} ({number}){source.suffix}"
        number += 1
    atomic_write(output, render(target))
    try:
        folder.mkdir(exist_ok=True)
        if os.name == "nt":
            source.rename(target)  # Windows refuses to replace a concurrent arrival.
        else:
            os.link(source, target)
            source.unlink()
    except OSError as exc:
        log(f"Warning: transcript saved but recording could not move to Processed: {exc}")
        atomic_write(output, render(source))
        return source
    log(f"Moved processed recording to {target}")
    return target


def rename_media_to_match_output(source: Path, output: Path, overwrite: bool = False) -> Path:
    """Rename the source media in its original folder using the transcript stem."""
    source = source.resolve(); target = source.with_name(output.stem + source.suffix).resolve()
    if source == target:
        return source
    if target.exists():
        if not overwrite:
            raise FileExistsError(f"Media destination already exists: {target}")
        if target.is_dir():
            raise IsADirectoryError(f"Media destination is a directory: {target}")
        target.unlink()
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source), str(target))
    return target
