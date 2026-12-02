import threading
from pathlib import Path

from .audio import read_wav
from .chatgpt_provider import ChatGPTSummaryClient, DEFAULT_MODEL_ID
from .copilot_summary import CopilotSummaryClient, DEFAULT_PROJECT_CONTEXT, MODEL_ID
from .media import decode_to_wav, source_requires_download, temporary_work_dir, wait_for_local_media
from .models_cache import cache_dir, load_model
from .output import atomic_write, rename_media_to_match_output, render_markdown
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
    def set_speaker_names(self, names: dict[str, str], learning: dict[str, bool] | None = None): self.speaker_names = dict(names); self.speaker_learning = dict(learning or {}); self.review_event.set()
    def set_output(self, output: Path, rename_source=True, overwrite_media=False): self.pending_output = output; self.pending_rename_source = rename_source; self.pending_overwrite_media = overwrite_media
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
    def start(self, source: Path, output: Path, model_name: str, language="en", retain_wav=False, include_timestamps=True, identify_speakers=False, rename_source=True, overwrite_media=False, expected_speakers=None, max_speakers=None, meeting_selected=False, generate_summary=False, summary_project_context=DEFAULT_PROJECT_CONTEXT, meeting_title="", summary_model_id=MODEL_ID, summary_provider=GITHUB_COPILOT_PROVIDER):
        self.cancel_event.clear(); self.review_event.clear(); self.transcription_ready_event.clear(); self.pending_output = output; self.pending_rename_source = rename_source; self.pending_overwrite_media = overwrite_media; self.speaker_names = {}; self.speaker_learning = {}; self.thread = threading.Thread(target=self._run, args=(source, output, model_name, language, retain_wav, include_timestamps, identify_speakers, rename_source, overwrite_media, expected_speakers, max_speakers, meeting_selected, generate_summary, summary_project_context, meeting_title, summary_model_id, summary_provider), daemon=True); self.thread.start()
    def _emit(self, kind, value=None): self.callback(kind, value)
    def _run(self, source, output, model_name, language, retain_wav, include_timestamps, identify_speakers, rename_source, overwrite_media, expected_speakers, max_speakers, meeting_selected, generate_summary, summary_project_context, meeting_title, summary_model_id, summary_provider):
        try:
            if source_requires_download(source):
                self._emit("log", "The recording is online-only. Waiting for OneDrive to download it; use Cancel to stop and try again later.")
                wait_for_local_media(source, self.cancel_event, lambda value: self._emit("status", value))
                self._emit("source_ready", source)
                self._emit("status", "OneDrive download complete. Starting local transcription...")
                self._emit("log", "OneDrive download complete. Continuing automatically.")
            with temporary_work_dir() as temp:
                wav = decode_to_wav(source, Path(temp)); self._emit("status", "Decoded audio")
                samples, rate = read_wav(wav)
                analysis = None
                if identify_speakers:
                    self._emit("status", "Analyzing local speaker voices")
                    analysis = analyze_speakers(samples, rate, self.cancel_event, lambda x: self._emit("log", x), lambda x: self._emit("progress", x * .2), expected_speakers, source, max_speakers)
                    if analysis.clusters:
                        profile_store = SpeakerProfileStore()
                        review_names = expected_speakers if meeting_selected else None
                        self.review_event.clear()
                        self._emit("speaker_review", {"wav_path": str(wav), "analysis": analysis, "clusters": analysis.clusters, "existing_names": _review_speaker_names(profile_store, review_names), "title": "Identify speakers - first pass", "instructions": "Confirm the obvious voices. Blank entries will be rechecked against the confirmed profiles before transcription starts."})
                        while not self.review_event.wait(.2):
                            if self.cancel_event.is_set():
                                raise InterruptedError("Speaker review cancelled")
                        if self.cancel_event.is_set():
                            raise InterruptedError("Speaker review cancelled")
                        first_pass_names = {
                            identifier: profile_store.canonical_name(name) if name.strip() else ""
                            for identifier, name in self.speaker_names.items()
                        }
                        first_pass_learning = dict(self.speaker_learning)
                        profile_store = save_confirmed_profiles(analysis, first_pass_names, profile_store, {"source": str(source.resolve())}, first_pass_learning)
                        refinement_names = None if expected_speakers is None else list(expected_speakers)
                        if refinement_names is not None:
                            refinement_names.extend(
                                name for name in first_pass_names.values()
                                if name.strip() and name.casefold() not in {"unknown", "none", "speaker"}
                            )
                        final_names, unresolved, profile_store = refine_unresolved_clusters(analysis, first_pass_names, profile_store, refinement_names)
                        confirmed_ids = {identifier for identifier, value in first_pass_names.items() if value.strip()}
                        auto_count = sum(1 for identifier, value in final_names.items() if identifier not in confirmed_ids and value.strip())
                        if auto_count:
                            self._emit("log", f"Automatically matched {auto_count} additional speaker cluster(s) from confirmed profiles.")
                        if unresolved:
                            self.review_event.clear()
                            self._emit("speaker_review", {"wav_path": str(wav), "analysis": analysis, "clusters": unresolved, "existing_names": _review_speaker_names(profile_store, review_names, first_pass_names.values()), "title": "Identify remaining speakers", "instructions": "These are the remaining uncertain voices. Select an invitee, type a guest name, or choose Unknown."})
                            while not self.review_event.wait(.2):
                                if self.cancel_event.is_set():
                                    raise InterruptedError("Speaker review cancelled")
                            if self.cancel_event.is_set():
                                raise InterruptedError("Speaker review cancelled")
                            second_pass_names = {
                                identifier: profile_store.canonical_name(name) if name.strip() else ""
                                for identifier, name in self.speaker_names.items()
                            }
                            second_pass_learning = dict(self.speaker_learning)
                            final_names.update(second_pass_names)
                            save_confirmed_profiles(analysis, second_pass_names, profile_store, {"source": str(source.resolve())}, second_pass_learning)
                        self.speaker_names = final_names
                        self._emit("ready", "Speaker review complete. Confirm the output filename and folder, then start transcription.")
                        while not self.transcription_ready_event.wait(.2):
                            if self.cancel_event.is_set():
                                raise InterruptedError("Transcription cancelled")
                        if self.cancel_event.is_set():
                            raise InterruptedError("Transcription cancelled")
                        output = self.pending_output or output
                        rename_source = self.pending_rename_source
                        overwrite_media = self.pending_overwrite_media
                    else:
                        self._emit("log", "No distinct voice samples were found; continuing without speaker labels.")
                self._emit("status", "Loading local Whisper model")
                model = load_model(model_name, cache_dir())
                segments, stats = transcribe_samples(samples, rate, model, language, self.cancel_event, lambda x: self._emit("log", x), lambda x: self._emit("progress", .2 + x * .8 if identify_speakers else x))
                if self.cancel_event.is_set(): raise InterruptedError("Transcription cancelled")
                if analysis and analysis.clusters:
                    apply_speaker_names(segments, analysis, self.speaker_names, save_profiles=False)
                    inferred = fill_unknown_speakers_from_neighbors(segments)
                    if inferred:
                        self._emit("log", f"Filled {inferred} short Unknown segment(s) from matching neighboring speakers.")
                summary = ""
                if generate_summary:
                    if self.cancel_event.is_set():
                        raise InterruptedError("Transcription cancelled")
                    summary = self._generate_summary(segments, summary_project_context, meeting_title, summary_model_id, summary_provider)
                    if self.cancel_event.is_set():
                        raise InterruptedError("Transcription cancelled")
                markdown_source = source
                if rename_source:
                    try:
                        markdown_source = rename_media_to_match_output(source, output, overwrite_media)
                        if markdown_source != source.resolve(): self._emit("log", f"Renamed source media before writing transcript: {markdown_source}")
                    except Exception as exc:
                        self._emit("log", f"Warning: source media could not be renamed before writing transcript: {exc}")
                atomic_write(output, render_markdown(markdown_source, model_name, language, len(samples) / rate, segments, stats, cache_dir(), include_timestamps, summary))
                if retain_wav: retained = output.with_suffix(".decoded.wav"); retained.write_bytes(wav.read_bytes()); self._emit("log", f"Retained intermediate WAV: {retained}")
            self._emit("done", output)
        except InterruptedError as exc: self._emit("cancelled", str(exc))
        except Exception as exc: self._emit("error", str(exc))
