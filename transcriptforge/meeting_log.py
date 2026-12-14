"""Index saved meeting transcripts without claiming a Management review ran."""

import json
import os
import re
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit
from uuid import uuid4

from .output import atomic_write
from .settings import settings_dir


INTAKE = "## TranscriptForge intake"
ANCHOR = "## Scope and maintenance"
INTAKE_NOTE = "Automatically linked transcripts awaiting review. These entries do not establish meeting dates, decisions, or review coverage."
LINK = re.compile(r"(?<=\]\()(?P<target><[^>\r\n]+>|[^\s)]+)(?=(?:[ \t]+[\"'][^\r\n]*?[\"'])?\))")


def _config_path() -> Path:
    return settings_dir() / "meeting-log.json"


def _load_settings() -> dict:
    try:
        settings = json.loads(_config_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(settings, dict):
        raise ValueError("The saved meeting log settings are invalid.")
    return settings


def meeting_log_location() -> Path | None:
    value = _load_settings().get("log")
    return Path(value) if value else None


def _managed_lock(log: Path) -> Path | None:
    checkpoint = log.parent.parent / ".automation-state" / "weekly-meeting-log.json"
    if log.name.casefold() == "meeting_log.md" and log.parent.name.casefold() == "logs" and checkpoint.is_file():
        return checkpoint.with_suffix(".json.lock")
    return None


def is_managed_meeting_log(log: Path) -> bool:
    return _managed_lock(log) is not None


def protect_meeting_log(output: Path) -> None:
    try:
        log = meeting_log_location()
    except (OSError, ValueError, TypeError):
        return  # A configuration error is reported after the transcript is saved.
    if log and output.resolve() == log:
        raise ValueError("Choose a different transcript filename. This path is the meeting log.")


def _write_new(path: Path, data: bytes) -> None:
    with path.open("xb") as handle:
        try:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        except OSError:
            handle.close()
            path.unlink()
            raise


def _save_settings(log: Path, folders: list[str]) -> None:
    atomic_write(_config_path(), json.dumps({"log": str(log), "folders": folders}, indent=2) + "\n")


def configure_meeting_log(log: Path, folders: list[Path] | None = None) -> str:
    """Select or create a log; when configured, move it without overwriting."""
    log = log.expanduser().resolve()
    if log.suffix.lower() != ".md":
        raise ValueError("Choose a Markdown (.md) meeting log.")
    settings = _load_settings()
    previous = Path(settings["log"]) if settings.get("log") else None
    if folders is not None:
        paths = [folder.expanduser().resolve(strict=True) for folder in folders]
        if not all(folder.is_dir() for folder in paths):
            raise ValueError("Every included path must be a meeting folder.")
        scope = list(map(str, paths))
    else:
        scope = settings.get("folders", [])
    if previous is None or previous == log:
        if not log.exists() and previous is None:
            _write_new(log, f"# Meeting Log\n\n{ANCHOR}\n\n".encode("utf-8"))
        if not log.is_file():
            raise ValueError("The selected meeting log is not a file.")
        _save_settings(log, scope)
        return "Meeting log location saved."

    with _log_lock(previous), _log_lock(log):
        before = previous.read_bytes()
        moved = _rebase_links(before.decode("utf-8"), previous.parent, log.parent).encode("utf-8")
        _write_new(log, moved)
        try:
            if previous.read_bytes() != before:
                raise OSError("The original log changed while moving it. Try again.")
            _save_settings(log, scope)
        except Exception:
            if log.read_bytes() == moved:
                log.unlink()
            raise
        try:
            previous.unlink()
        except OSError as exc:
            return f"Logging will use the new location, but the original copy could not be removed: {exc}"
    return "Meeting log moved. New transcripts will use this location."


def _link_to(path: Path, directory: Path) -> str:
    try:
        return quote(Path(os.path.relpath(path, directory)).as_posix(), safe="/")
    except ValueError:
        return path.as_uri()


def _rebase_links(content: str, old: Path, new: Path) -> str:
    if old == new:
        return content

    def rebase(match: re.Match) -> str:
        target = match["target"]
        parts = urlsplit(target.strip("<>"))
        if parts.scheme or parts.netloc or not parts.path or parts.path.startswith("/"):
            return target
        link = _link_to((old / unquote(parts.path)).resolve(), new)
        return link + (f"?{parts.query}" if parts.query else "") + (f"#{parts.fragment}" if parts.fragment else "")

    return LINK.sub(rebase, content)


def index_saved_meeting(transcript: Path) -> str | None:
    """Return a status for an eligible saved transcript, or None when out of scope."""
    settings = _load_settings()
    if not settings:
        return None
    log = Path(settings["log"])
    transcript = transcript.resolve()
    folders = settings.get("folders", [])
    if transcript == log or (folders and not any(transcript.is_relative_to(Path(folder)) for folder in folders)):
        return None
    return _index(log, transcript)


def meeting_log_status(transcript: Path) -> str | None:
    try:
        return index_saved_meeting(transcript)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return f"Warning: transcript saved, but the meeting log was not updated: {exc}"


@contextmanager
def _log_lock(log: Path):
    lock = _managed_lock(log) or log.with_name(f".{log.name}.transcriptforge.lock")
    started = datetime.now(timezone.utc)
    owner = json.dumps({"run_id": f"transcriptforge-intake-{uuid4()}", "started_at_utc": started.isoformat()})
    try:
        handle = lock.open("x", encoding="utf-8")
    except FileExistsError as exc:
        raise OSError("A meeting review or log write is in progress. Retry later.") from exc
    try:
        with handle:
            handle.write(owner)
        yield
    finally:
        if lock.read_text(encoding="utf-8") == owner:
            lock.unlink()


def _index(log: Path, transcript: Path) -> str:
    if not transcript.is_file() or transcript.suffix.lower() != ".md":
        raise ValueError("The meeting transcript must already exist as a Markdown file.")
    target = _link_to(transcript, log.parent)
    started = datetime.now(timezone.utc)
    with _log_lock(log):
        before = log.read_bytes()
        content = before.decode("utf-8")
        for link in LINK.finditer(content):
            path = unquote(link["target"].strip("<>").split("#", 1)[0].split("?", 1)[0])
            if os.path.normcase(os.path.normpath(path)) == os.path.normcase(os.path.normpath(unquote(target))):
                return "Meeting transcript already linked in the meeting log."

        newline = "\r\n" if "\r\n" in content else "\n"
        entry = f"- Saved {started:%Y-%m-%d %H:%M UTC} (not meeting time): [Transcript]({target})"
        title = re.sub(r"([\\`*_\[\]<>])", r"\\\1", transcript.stem)
        entry = entry.replace("[Transcript]", f"[{title}]")
        heading = re.search(rf"(?m)^{re.escape(INTAKE)}\r?$", content)
        if heading:
            note = re.search(rf"(?m)^{re.escape(INTAKE_NOTE)}\r?\n\r?\n", content[heading.end():])
            if not note:
                raise ValueError("The TranscriptForge intake header is incomplete.")
            insertion = heading.end() + note.end()
            updated = content[:insertion] + entry + newline + content[insertion:]
        else:
            anchor = re.search(rf"(?m)^{re.escape(ANCHOR)}\r?$", content)
            if not anchor and is_managed_meeting_log(log):
                raise ValueError("The meeting log is missing its Scope and maintenance heading.")
            start = anchor.end() if anchor else 0
            next_heading = re.search(r"(?m)^## ", content[start:])
            insertion = start + next_heading.start() if next_heading else len(content)
            block = newline.join((
                INTAKE, "",
                INTAKE_NOTE,
                "", entry, "", "",
            ))
            prefix = content[:insertion]
            if not prefix.endswith(newline * 2):
                prefix = prefix.rstrip("\r\n") + newline * 2
            updated = prefix + block + content[insertion:]
        if log.read_bytes() != before:
            raise OSError("The meeting log changed during intake. Retry the meeting-log add command.")
        atomic_write(log, updated)
        return "Meeting transcript linked in the meeting log."
