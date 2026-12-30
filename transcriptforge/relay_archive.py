"""Optional handoff to the signed-in OneDriveRelay desktop app."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

from .settings import LiveRecordingFolderSettings, PreferencesSettings, RecordingFolderSettings


def capture_recording(source: Path) -> str | None:
    """Bind the handoff to the actual bytes about to be decoded."""
    if PreferencesSettings().values.get("archive_through_relay") is not True:
        return None
    roots = [LiveRecordingFolderSettings().folder, RecordingFolderSettings().folder]
    if not any(p and source.resolve().parent == Path(p).expanduser().resolve() for p in roots):
        return None
    if source.is_symlink():
        raise ValueError("Archive requires a regular recording.")
    with source.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _cli() -> Path:
    root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "Programs" / "OneDriveRelay"
    builds = {tuple(map(int, d.name.split("."))): d / "OneDriveRelay.Cli.exe"
              for d in root.iterdir() if re.fullmatch(r"\d+\.\d+\.\d+", d.name) and d.is_dir()}
    if not builds or max(builds) < (0, 8, 25) or not builds[max(builds)].is_file():
        raise OSError("Install OneDriveRelay 0.8.25 or later and open it.")
    return builds[max(builds)]


def _run(exe: Path, *args: str) -> dict:
    result = subprocess.run([str(exe), *args], capture_output=True, text=True, encoding="utf-8",
                            timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    reply = json.loads(result.stdout)
    if not isinstance(reply, dict):
        raise ValueError("Unexpected Relay response.")
    if result.returncode or reply.get("ok") is not True:
        raise OSError(f"{reply.get('code', 'failed')}: {reply.get('message', 'Open Relay and retry.')}")
    return reply


def archive(source: Path, expected_sha: str, log) -> Path:
    """Only Relay may move an opted-in recording, including on retries."""
    target = source.parent / "Processed" / source.name
    try:
        exe = _cli()
        pairs = _run(exe, "pairs").get("data")
        if not isinstance(pairs, list):
            raise ValueError("Could not read Relay folder pairs.")
        matches = [p for p in pairs if isinstance(p, dict) and p.get("enabled") is True
                   and p.get("localFolder") and Path(p["localFolder"]).resolve() == source.parent.resolve()]
        if len(matches) != 1 or not matches[0].get("id"):
            raise ValueError("Enable exactly one Relay pair for this recording folder.")
        reply = _run(exe, "archive", "--pair", matches[0]["id"], "--file", source.name,
                     "--sha256", expected_sha, "--apply")
        if reply.get("code") not in ("complete", "already_complete") or source.exists() or not target.is_file():
            raise OSError("The local archive could not be verified.")
    except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        log(f"Warning: Markdown saved. OneDrive archive needs attention. {exc} "
            f"Retry Relay archive with the original name {source.name!r}. No local fallback was used.")
        return source
    log(f"OneDriveRelay verified the cloud and PC archive at {target}")
    return target
