import threading
import time
from contextlib import ExitStack
from pathlib import Path

from . import cloud_transcription as cloud
from .audio import read_wav
from .chatgpt_provider import ChatGPTSummaryClient, DEFAULT_MODEL_ID
from .copilot_summary import CopilotSummaryClient, DEFAULT_PROJECT_CONTEXT, MODEL_ID
from .media import decode_to_wav, source_requires_download, temporary_work_dir, wait_for_local_media
from .meeting_log import meeting_log_status, protect_meeting_log
from .models_cache import cache_dir, load_model
from .output import render_markdown, save_screenshots, save_transcript
from .speakers import SpeakerProfileStore, analyze_speakers, apply_speaker_names, fill_unknown_speakers_from_neighbors, refine_unresolved_clusters, save_confirmed_profiles
from .transcription import transcribe_samples


def _review_speaker_names(profile_store, expected_speakers, additional_names=()):
    names = list(profile_store.profiles) if expected_speakers is None else list(expected_speakers)
    names.extend(additional_names)
    return sorted(
        {profile_store.canonical_name(name) for name in names if str(name).strip()},
        key=str.casefold,
    )


GITHUB_COPILOT_PROVIDER = "github_copilot"
CHATGPT_PROVIDER = "chatgpt"


def default_summary_client_factory(*, model_id, provider=GITHUB_COPILOT_PROVIDER):
    if provider == CHATGPT_PROVIDER:
        return ChatGPTSummaryClient(model_id=model_id)
    return CopilotSummaryClient(model_id=model_id)


class TranscriptionController:
    def __init__(self, callback=None, summary_client_factory=default_summary_client_factory):
        self.callback = callback or (lambda kind, value: None); self.cancel_event = threading.Event(); self.review_event = threading.Event(); self.transcription_ready_event = threading.Event(); self.speaker_names = {}; self.speaker_learning = {}; self.thread = None; self.pending_output = None; self.pending_rename_source = True; self.pending_overwrite_media = False; self.summary_client_factory = summary_client_factory; self.summary_client = None
    def cancel(self):
        self.cancel_event.set(); self.review_event.set(); self.transcription_ready_event.set()
        if self.summary_client is not None: self.summary_client.cancel()
    def set_speaker_names(self, names: dict[str, str], learning: dict[str, bool] | None = None, *, recheck: bool = False):
        self.speaker_names = dict(names)
        self.speaker_learning = dict(learning or {})
        self.recheck_speakers = recheck
        self.review_event.set()
    def set_output(self, output: Path, rename_source=True, overwrite_media=False): self.pending_output = output; self.pending_rename_source = rename_source; self.pending_overwrite_media = overwrite_media
    pending_summary = None

    def continue_transcription(self): self.transcription_ready_event.set()
    def _generate_summary(self, segments, project_context, meeting_title, model_id=MODEL_ID, provider=GITHUB_COPILOT_PROVIDER):
        provider_name = "ChatGPT" if provider == CHATGPT_PROVIDER else "GitHub Copilot"
        self._emit("status", f"Creating optional {provider_name} summary")
        self._emit("log", f"Sending transcript text to {provider_name} for a short summary with model '{model_id}'...")
        try:
            if provider == GITHUB_COPILOT_PROVIDER:
                self.summary_client = self.summary_client_factory(model_id=model_id)
            else:
                self.summary_client = self.summary_client_factory(model_id=model_id, provider=provider)
            if self.cancel_event.is_set():
                self.summary_client.cancel()
                raise InterruptedError("Transcription cancelled")
            summary = self.summary_client.summarize(
                segments,
                meeting_title=meeting_title,
                project_context=project_context,
            )
            if self.summary_client.last_summary_used_excerpt:
                self._emit("log", f"The transcript was long; {provider_name} summarized bounded excerpts from its start, middle, and end.")
            actual_model = self.summary_client.last_model_used or model_id
            self._emit("log", f"Added {provider_name} summary to the transcript using model '{actual_model}'.")
            return summary
        except InterruptedError:
            raise
        except Exception as exc:
            self._emit("log", f"Warning: {provider_name} summary was skipped: {exc}")
            return ""
        finally:
            self.summary_client = None
    def start(self, source: Path, output: Path, model_name: str, language="en", retain_wav=False, include_timestamps=True, identify_speakers=False, rename_source=True, overwrite_media=False, expected_speakers=None, max_speakers=None, meeting_selected=False, generate_summary=False, summary_project_context=DEFAULT_PROJECT_CONTEXT, meeting_title="", summary_model_id=MODEL_ID, summary_provider=GITHUB_COPILOT_PROVIDER, screenshots=(), summary_features_enabled=True):
        self.pending_summary = None
        self.cancel_event.clear(); self.review_event.clear(); self.transcription_ready_event.clear(); self.pending_output = output; self.pending_rename_source = rename_source; self.pending_overwrite_media = overwrite_media; self.speaker_names = {}; self.speaker_learning = {}; self.thread = threading.Thread(target=self._run, args=(source, output, model_name, language, retain_wav, include_timestamps, identify_speakers, rename_source, overwrite_media, expected_speakers, max_speakers, meeting_selected, generate_summary, summary_project_context, meeting_title, summary_model_id, summary_provider, tuple(screenshots), summary_features_enabled), daemon=True); self.thread.start()
    def _emit(self, kind, value=None): self.callback(kind, value)

    def _review_speakers(self, analysis, wav, source, expected_speakers, meeting_selected):
        profile_store = SpeakerProfileStore()
        review_names = expected_speakers if meeting_selected else None
        confirmed = {}
        learning = {}
        clusters = analysis.clusters
        matches = {}
        instructions = (
            "Name a few voices you recognize and leave the other rows blank. "
            "Choose Recheck unnamed speakers to match them using your examples. "
            "Finish speaker review leaves blanks as Unknown. Uncheck Learn to use a name only for this meeting."
        )
        while clusters:
            self.review_event.clear()
            if self.cancel_event.is_set():
                raise InterruptedError("Speaker review cancelled")
            additional_names = list(confirmed.values())
            additional_names.extend(
                cluster.closest_profile_name
                for cluster in clusters
                if cluster.closest_profile_name
            )
            self._emit("speaker_review", {
                "wav_path": str(wav),
                "analysis": analysis,
                "clusters": clusters,
                "existing_names": _review_speaker_names(profile_store, review_names, additional_names),
                "title": "Identify remaining speakers" if confirmed else "Identify speakers",
                "instructions": instructions,
            })
            self.review_event.wait()
            if self.cancel_event.is_set():
                raise InterruptedError("Speaker review cancelled")
            for cluster in clusters:
                identifier = cluster.identifier
                name = self.speaker_names.get(identifier, "")
                if name.strip():
                    confirmed[identifier] = profile_store.canonical_name(name)
                    learning[identifier] = self.speaker_learning.get(identifier, True)
            if not self.recheck_speakers:
                break

            self._emit("status", "Rechecking unnamed speakers")
            # Use only confirmed clips from this meeting. Learn controls future
            # recognition, not whether a clip can help with this recording.
            meeting_profiles = SpeakerProfileStore(wav.parent / "meeting-speaker-profiles.json")
            save_confirmed_profiles(analysis, confirmed, meeting_profiles, persist=False)
            resolved, clusters, _ = refine_unresolved_clusters(
                analysis, confirmed, meeting_profiles, preserve_hints=True
            )
            matches = {identifier: name for identifier, name in resolved.items() if identifier not in confirmed}
            result = f"Matched {len(matches)} additional voice groups. {len(clusters)} still need review."
            self._emit("log", result)
            instructions = result + " Name more voices to recheck again, or finish and leave blanks as Unknown."

        if self.cancel_event.is_set():
            raise InterruptedError("Speaker review cancelled")
        save_confirmed_profiles(analysis, confirmed, profile_store, {"source": str(source.resolve())}, learning)
        return {**matches, **confirmed}

    def _run(self, source, output, model_name, language, retain_wav, include_timestamps, identify_speakers, rename_source, overwrite_media, expected_speakers, max_speakers, meeting_selected, generate_summary, summary_project_context, meeting_title, summary_model_id, summary_provider, screenshots=(), summary_features_enabled=True):
        try:
            if model_name == cloud.MODEL:
                self._emit("status", "Checking GPT-Transcribe access")
                cloud.check_access(cloud.api_key())
            if source_requires_download(source):
                self._emit("log", "The recording is online-only. Waiting for OneDrive to download it; use Cancel to stop and try again later.")
                wait_for_local_media(source, self.cancel_event, lambda value: self._emit("status", value))
                self._emit("source_ready", source)
                self._emit("status", "OneDrive download complete. Starting transcription...")
                self._emit("log", "OneDrive download complete. Continuing automatically.")
            from .relay_archive import capture_recording
            archive_sha = capture_recording(source)
            with temporary_work_dir() as temp:
                wav = decode_to_wav(source, Path(temp)); self._emit("status", "Decoded audio")
                samples, rate = read_wav(wav)
                analysis = None
                if identify_speakers:
                    self._emit("status", "Analyzing local speaker voices")
                    analysis = analyze_speakers(samples, rate, self.cancel_event, lambda x: self._emit("log", x), lambda x: self._emit("progress", x * .2), expected_speakers, source, max_speakers)
                    if analysis.clusters:
                        self.speaker_names = self._review_speakers(analysis, wav, source, expected_speakers, meeting_selected)
                        self._emit("ready", "Speaker review complete. Confirm the output filename and folder, then start transcription.")
                        while not self.transcription_ready_event.wait(.2):
                            if self.cancel_event.is_set():
                                raise InterruptedError("Transcription cancelled")
                        if self.cancel_event.is_set():
                            raise InterruptedError("Transcription cancelled")
                        output = self.pending_output or output
                        rename_source = self.pending_rename_source
                        overwrite_media = self.pending_overwrite_media
                        if self.pending_summary is not None:
                            generate_summary, summary_project_context = self.pending_summary
                    else:
                        self._emit("log", "No distinct voice samples were found; continuing without speaker labels.")
                if model_name == cloud.MODEL:
                    self._emit("log", "Sending audio to GPT-Transcribe. Times are approximate chunk boundaries.")
                    segments, stats = cloud.transcribe_cloud(
                        samples, rate, analysis, self.speaker_names, language, self.cancel_event,
                        lambda x: self._emit("status", x),
                        lambda x: self._emit("progress", .2 + x * .8 if identify_speakers else x),
                    )
                else:
                    self._emit("status", "Loading local Whisper model")
                    model = load_model(model_name, cache_dir())
                    if self.cancel_event.is_set():
                        raise InterruptedError("Transcription cancelled")
                    self._emit("log", f"Whisper {model_name} loaded. Transcribing {len(samples) / rate:.0f} seconds of audio.")
                    self._emit("status", "Transcribing audio locally...")
                    started = time.monotonic()
                    last_update = -1

                    def check_decode(_module, _inputs):
                        nonlocal last_update
                        if self.cancel_event.is_set():
                            raise InterruptedError("Transcription cancelled")
                        elapsed = int(time.monotonic() - started)
                        if elapsed != last_update:
                            last_update = elapsed
                            self._emit("status", f"Transcribing audio locally — {elapsed // 60}:{elapsed % 60:02d} elapsed")

                    # Whisper can spend minutes inside a single window. Check between
                    # tokens without changing its audio boundaries or timestamps.
                    with ExitStack() as hooks:
                        for part in (getattr(model, "encoder", None), getattr(model, "decoder", None)):
                            if part is not None:
                                hooks.callback(part.register_forward_pre_hook(check_decode).remove)
                        segments, stats = transcribe_samples(
                            samples, rate, model, language, self.cancel_event,
                            lambda x: self._emit("log", x),
                            lambda x: self._emit("progress", .2 + x * .8 if identify_speakers else x),
                        )
                if self.cancel_event.is_set(): raise InterruptedError("Transcription cancelled")
                if analysis and analysis.clusters:
                    apply_speaker_names(segments, analysis, self.speaker_names, save_profiles=False)
                    inferred = fill_unknown_speakers_from_neighbors(segments)
                    if inferred:
                        self._emit("log", f"Filled {inferred} short Unknown segment(s) from matching neighboring speakers.")
                summary = ""
                if generate_summary and summary_features_enabled:
                    if self.cancel_event.is_set():
                        raise InterruptedError("Transcription cancelled")
                    summary = self._generate_summary(segments, summary_project_context, meeting_title, summary_model_id, summary_provider)
                    if self.cancel_event.is_set():
                        raise InterruptedError("Transcription cancelled")
                protect_meeting_log(output)
                saved_screenshots = []
                try:
                    saved_screenshots = save_screenshots(screenshots, output)
                except OSError as exc:
                    self._emit("log", f"Warning: screenshot images could not be copied beside the transcript: {exc}")
                if self.cancel_event.is_set():
                    raise InterruptedError("Transcription cancelled")
                self.final_media = save_transcript(
                    source, output,
                    lambda media: render_markdown(media, model_name, language, len(samples) / rate, segments, stats, cache_dir(), include_timestamps, summary, saved_screenshots),
                    lambda message: self._emit("log", message),
                    rename=rename_source, overwrite=overwrite_media, archive_sha=archive_sha,
                )
                log_status = meeting_log_status(output)
                if log_status:
                    self._emit("log", log_status)
                if retain_wav:
                    retained = output.with_suffix(".decoded.wav")
                    try:
                        retained.write_bytes(wav.read_bytes())
                        self._emit("log", f"Retained intermediate WAV: {retained}")
                    except OSError as exc:
                        self._emit("log", f"Warning: transcript saved but decoded WAV could not be retained: {exc}")
            self._emit("done", output)
        except InterruptedError as exc: self._emit("cancelled", str(exc))
        except Exception as exc: self._emit("error", str(exc))
