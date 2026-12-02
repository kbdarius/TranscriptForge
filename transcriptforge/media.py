import subprocess
import tempfile
import threading
import time
import wave
from pathlib import Path
from queue import SimpleQueue
from typing import Callable

SUPPORTED_EXTENSIONS = {".wav", ".mp3", ".m4a", ".aac", ".mp4", ".mov", ".mkv"}

# Windows cloud-storage placeholder flags. OneDrive commonly reports OFFLINE
# together with RECALL_ON_DATA_ACCESS until the file has been hydrated.
FILE_ATTRIBUTE_OFFLINE = 0x00001000
FILE_ATTRIBUTE_RECALL_ON_OPEN = 0x00040000
FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = 0x00400000
CLOUD_PLACEHOLDER_ATTRIBUTES = (
    FILE_ATTRIBUTE_OFFLINE
    | FILE_ATTRIBUTE_RECALL_ON_OPEN
    | FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS
)

def ffmpeg_executable() -> str:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError as exc:
        raise RuntimeError("imageio-ffmpeg is required to decode media") from exc


def source_requires_download(source: Path) -> bool:
    """Return whether Windows reports *source* as a cloud-only placeholder."""
    attributes = getattr(source.stat(), "st_file_attributes", 0)
    return bool(attributes & CLOUD_PLACEHOLDER_ATTRIBUTES)


def _hydrate_source(source: Path, cancel_event: threading.Event) -> None:
    """Read a placeholder sequentially so its cloud provider downloads it."""
    with source.open("rb") as stream:
        while stream.read(1024 * 1024):
            if cancel_event.is_set():
                return


def wait_for_local_media(
    source: Path,
    cancel_event: threading.Event,
    status_callback: Callable[[str], None] | None = None,
    poll_interval: float = 0.5,
    hydration_reader: Callable[[Path, threading.Event], None] = _hydrate_source,
) -> None:
    """Hydrate a cloud placeholder while allowing the caller to cancel."""
    if not source_requires_download(source):
        return
    if cancel_event.is_set():
        raise InterruptedError("Waiting for the cloud download was cancelled. Select Transcribe to try again later.")

    completed = threading.Event()
    failure: SimpleQueue[Exception] = SimpleQueue()

    def hydrate() -> None:
        try:
            hydration_reader(source, cancel_event)
        except Exception as exc:
            failure.put(exc)
        finally:
            completed.set()

    if status_callback is not None:
        status_callback(f"Waiting for OneDrive to download {source.name}. Select Cancel to stop and try again later.")
    threading.Thread(target=hydrate, name="TranscriptForge media download", daemon=True).start()
    started = time.monotonic()
    next_update = started
    while not completed.wait(poll_interval):
        if cancel_event.is_set():
            raise InterruptedError("Waiting for the cloud download was cancelled. Select Transcribe to try again later.")
        now = time.monotonic()
        if status_callback is not None and now >= next_update:
            elapsed = max(1, round(now - started))
            status_callback(f"Waiting for OneDrive to download the recording... {elapsed} seconds")
            next_update = now + 10

    if cancel_event.is_set():
        raise InterruptedError("Waiting for the cloud download was cancelled. Select Transcribe to try again later.")
    if not failure.empty():
        detail = failure.get()
        raise RuntimeError(
            "OneDrive could not download the recording. Make the file available offline, then select Transcribe again. "
            f"Details: {detail}"
        )


def decode_to_wav(source: Path, work_dir: Path) -> Path:
    target = work_dir / "decoded.wav"
    command = [ffmpeg_executable(), "-y", "-i", str(source), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(target)]
    completed = subprocess.run(command, capture_output=True, text=True)
    if completed.returncode:
        detail = completed.stderr.strip().splitlines()[-1] if completed.stderr.strip() else "unknown FFmpeg error"
        raise RuntimeError(f"Could not decode source media: {detail}")
    if not target.exists() or target.stat().st_size < 44:
        raise RuntimeError("The source contains no usable audio stream")
    with wave.open(str(target), "rb") as wav:
        if wav.getnframes() == 0:
            raise RuntimeError("The source contains no audio frames")
    return target

def temporary_work_dir() -> tempfile.TemporaryDirectory[str]:
    return tempfile.TemporaryDirectory(prefix="transcriptforge-")
