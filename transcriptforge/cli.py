"""Command-line interface for automation and human review handoffs."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from .audio import read_wav
from .chatgpt_provider import ChatGPTSummaryClient, DEFAULT_MODEL_ID
from .configuration import export_configuration, import_configuration
from .copilot_summary import CopilotSummaryClient, DEFAULT_PROJECT_CONTEXT, MODEL_ID
from .media import SUPPORTED_EXTENSIONS, decode_to_wav, temporary_work_dir
from .meeting_log import configure_meeting_log, index_saved_meeting, meeting_log_status, protect_meeting_log
from .models_cache import MODEL_NAMES, cache_dir, download_model, load_model, model_available
from .output import atomic_write, render_markdown, save_transcript
from .settings import FilenameTemplateSettings, OutputLocationHistory, PreferencesSettings, settings_dir
from .speakers import SpeakerProfileStore, analyze_speakers, apply_speaker_names, fill_unknown_speakers_from_neighbors, refine_unresolved_clusters, save_confirmed_profiles, write_review_samples
from .transcription import transcribe_samples
from .version import __version__

REVIEW_REQUIRED = 2


def _emit(json_events: bool, event: str, **values) -> None:
    payload = {"event": event, **values}
    if json_events:
        print(json.dumps(payload, ensure_ascii=False, default=str), flush=True)
    else:
        message = values.get("message") or values.get("path") or values.get("name") or ""
        print(f"[{event}] {message}", flush=True)


def _review_names(path: Path) -> dict[str, str]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, dict) and isinstance(payload.get("names"), dict):
        names = {str(key): str(value) for key, value in payload["names"].items()}
        for item in payload.get("clusters", []):
            if item.get("id") and item.get("name") is not None:
                names[str(item["id"])] = str(item["name"])
        return names
    if isinstance(payload, dict) and isinstance(payload.get("clusters"), list):
        return {str(item["id"]): str(item.get("name", "")) for item in payload["clusters"] if item.get("id")}
    if isinstance(payload, dict):
        return {str(key): str(value) for key, value in payload.items()}
    raise ValueError("Speaker review must contain a names object or cluster name fields")


def _review_path(args, output: Path) -> Path:
    return Path(args.review_out or args.speaker_review) if args.review_out or args.speaker_review else output.with_suffix(".speaker-review.json")


def _ai_summary_features_enabled() -> bool:
    """Honor the desktop app's persistent summary master switch in the CLI."""
    value = PreferencesSettings().values.get("ai_summary_features_enabled", True)
    return value if isinstance(value, bool) else True


def _pending_dir(source: Path) -> Path:
    digest = hashlib.sha1(str(source.resolve()).encode("utf-8")).hexdigest()[:16]
    return settings_dir() / "pending-speaker-review" / digest


def _write_review(path: Path, source: Path, clusters, names: dict[str, str], existing_names: list[str], sample_files: dict[str, list[str]]) -> None:
    payload = {
        "version": 1,
        "source": str(source.resolve()),
        "created": datetime.now(timezone.utc).isoformat(),
        "instructions": "Edit the names values, then rerun the same CLI command. Leave a value blank or use Unknown when unresolved.",
        "existing_names": existing_names,
        "names": names,
        "clusters": [
            {
                "id": cluster.identifier,
                "name": names.get(cluster.identifier, cluster.suggested_name or ""),
                "suggestion": cluster.suggested_name,
                "confidence": cluster.suggestion_score,
                "samples": [{"start": start, "end": end} for start, end in cluster.samples],
                "sample_files": sample_files.get(cluster.identifier, []),
            }
            for cluster in clusters
        ],
    }
    atomic_write(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _transcribe(args) -> int:
    source = Path(args.input).expanduser().resolve()
    if not source.is_file() or source.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise ValueError("Input must be an existing supported audio or video file")
    output = Path(args.output).expanduser().resolve() if args.output else source.with_suffix(".md")
    if output.resolve() == source.resolve():
        raise ValueError("Output must not be the same path as the input")
    if output.exists() and not args.force:
        raise ValueError(f"Output exists; pass --force to overwrite: {output}")
    if not model_available(args.model):
        raise ValueError(f"Model {args.model} is not cached; download it in the GUI or run: python -m transcriptforge.cli models download {args.model}")
    _emit(args.json_events, "started", version=__version__, path=str(source))
    from .relay_archive import capture_recording
    archive_sha = capture_recording(source)
    review_dir = _pending_dir(source)
    try:
        with temporary_work_dir() as temporary:
            wav = decode_to_wav(source, Path(temporary)); samples, rate = read_wav(wav)
            analysis = None; names = {}
            if args.speakers:
                _emit(args.json_events, "stage", message="Analyzing speaker voices")
                analysis = analyze_speakers(samples, rate, log=lambda message: _emit(args.json_events, "log", message=message), progress=lambda value: _emit(args.json_events, "speaker_progress", value=value), expected_speakers=args.expected_speakers or None, source=source)
                if analysis.clusters:
                    profile_store = SpeakerProfileStore()
                    review_file = Path(args.speaker_review) if args.speaker_review else None
                    if review_file:
                        names = _review_names(review_file)
                    elif not args.accept_suggestions:
                        sample_files = write_review_samples(wav, analysis.clusters, review_dir)
                        review_path = _review_path(args, output); _write_review(review_path, source, analysis.clusters, {}, sorted(profile_store.profiles), sample_files)
                        _emit(args.json_events, "review_required", path=str(review_path), message="Edit the review JSON names and rerun")
                        return REVIEW_REQUIRED
                    if not names and args.accept_suggestions:
                        names = {cluster.identifier: cluster.suggested_name or "" for cluster in analysis.clusters}
                    profile_store = save_confirmed_profiles(analysis, names, profile_store, {"source": str(source)})
                    final_names, unresolved, profile_store = refine_unresolved_clusters(analysis, names, profile_store, args.expected_speakers or None)
                    if unresolved and not args.accept_suggestions:
                        sample_files = write_review_samples(wav, unresolved, review_dir)
                        review_path = _review_path(args, output); _write_review(review_path, source, unresolved, final_names, sorted(profile_store.profiles), sample_files)
                        _emit(args.json_events, "review_required", path=str(review_path), unresolved=len(unresolved), message="Edit the remaining names and rerun")
                        return REVIEW_REQUIRED
                    names = final_names
                else:
                    _emit(args.json_events, "log", message="No distinct voice samples found")
            _emit(args.json_events, "stage", message="Loading local Whisper model")
            model = load_model(args.model, cache_dir())
            segments, stats = transcribe_samples(samples, rate, model, args.language, log=lambda message: _emit(args.json_events, "log", message=message), progress=lambda value: _emit(args.json_events, "progress", value=value))
            if analysis and analysis.clusters:
                apply_speaker_names(segments, analysis, names, save_profiles=False)
                inferred = fill_unknown_speakers_from_neighbors(segments)
                if inferred:
                    _emit(args.json_events, "log", message=f"Filled {inferred} short Unknown segment(s) from matching neighboring speakers.")
            summary = ""
            if args.copilot_summary and _ai_summary_features_enabled():
                provider_name = "ChatGPT" if args.summary_provider == "chatgpt" else "GitHub Copilot"
                _emit(args.json_events, "stage", message=f"Creating optional {provider_name} summary")
                try:
                    summary_client = ChatGPTSummaryClient(model_id=args.summary_model) if args.summary_provider == "chatgpt" else CopilotSummaryClient(model_id=args.summary_model)
                    summary = summary_client.summarize(
                        segments,
                        meeting_title=args.meeting_title,
                        project_context=args.summary_projects,
                    )
                    if summary_client.last_summary_used_excerpt:
                        _emit(args.json_events, "log", message=f"The transcript was long; {provider_name} summarized bounded excerpts from its start, middle, and end.")
                    actual_model = summary_client.last_model_used or args.summary_model
                    _emit(args.json_events, "log", message=f"{provider_name} summary used model '{actual_model}'.")
                except Exception as exc:
                    _emit(args.json_events, "log", message=f"Warning: GitHub Copilot summary was skipped: {exc}")
            elif args.copilot_summary:
                _emit(args.json_events, "log", message="AI summary features are disabled in local preferences. No transcript text was sent.")
            protect_meeting_log(output)
            save_transcript(
                source, output,
                lambda media: render_markdown(media, args.model, args.language, len(samples) / rate, segments, stats, cache_dir(), not args.no_timestamps, summary),
                lambda message: _emit(args.json_events, "log", message=message), archive_sha=archive_sha,
            )
            log_status = meeting_log_status(output)
            if log_status:
                _emit(args.json_events, "log", message=log_status)
        OutputLocationHistory().remember(output.parent)
        if review_dir.exists():
            shutil.rmtree(review_dir)
        _emit(args.json_events, "completed", path=str(output))
        return 0
    except KeyboardInterrupt:
        _emit(args.json_events, "cancelled", message="Cancelled")
        return 130


def _models(args) -> int:
    if args.models_action == "list":
        for model in MODEL_NAMES:
            _emit(args.json_events, "model", name=model, available=model_available(model))
        return 0
    download_model(args.name)
    _emit(args.json_events, "completed", message=f"Model {args.name} is ready")
    return 0


def _profiles(args) -> int:
    from .speakers import SpeakerProfileStore
    store = SpeakerProfileStore()
    if args.profiles_action == "path":
        _emit(args.json_events, "profile_path", path=str(store.path)); return 0
    if args.profiles_action == "list":
        for name, vectors in sorted(store.profiles.items()): _emit(args.json_events, "profile", name=name, samples=len(vectors), archive=len(vectors), active=len(store.active_vectors(name)))
        return 0
    if args.profiles_action == "quarantine-source":
        backup = None
        if store.path.is_file():
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            backup = store.path.with_name(f"{store.path.stem}.backup-{stamp}{store.path.suffix}")
            shutil.copy2(store.path, backup)
        count = store.quarantine_source(args.source, args.names, args.reason)
        message = f"Quarantined {count} archived embedding(s) from active matching."
        if backup:
            message += f" Backup: {backup}"
        _emit(args.json_events, "completed", message=message, count=count, backup=str(backup) if backup else None)
        return 0
    if args.name not in store.profiles:
        raise ValueError(f"Profile not found: {args.name}")
    del store.profiles[args.name]; store.save(); _emit(args.json_events, "completed", message=f"Deleted profile {args.name}"); return 0


def _diagnose(args) -> int:
    source = Path(args.input).expanduser().resolve()
    if not source.is_file() or source.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise ValueError("Input must be an existing supported audio or video file")
    with temporary_work_dir() as temporary:
        wav = decode_to_wav(source, Path(temporary)); samples, rate = read_wav(wav)
        analysis = analyze_speakers(samples, rate, log=lambda message: _emit(args.json_events, "log", message=message), progress=lambda value: _emit(args.json_events, "speaker_progress", value=value), expected_speakers=args.expected_speakers or None, source=source)
    store = SpeakerProfileStore()
    clusters = []
    for cluster in analysis.clusters:
        candidates = store.match_candidates(cluster.embedding, args.expected_speakers, [source])
        clusters.append({"id": cluster.identifier, "intervals": len(cluster.intervals), "duration": sum(end - start for start, end in cluster.intervals), "suggestion": cluster.suggested_name, "score": cluster.suggestion_score, "candidates": [{"name": name, "score": score} for name, score in candidates[:5]]})
    report = {"input": str(source), "duration": len(samples) / rate, "voiced_intervals": len(analysis.interval_labels), "clusters": clusters, "profiles": {name: {"archive": len(store.profiles[name]), "active": len(store.active_vectors(name))} for name in store.profiles}}
    _emit(args.json_events, "diagnostic", message=f"{len(clusters)} clusters, {len(analysis.interval_labels)} voiced intervals", report=report)
    if not args.json_events:
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    return 0


def _configuration(args) -> int:
    if args.configuration_action == "export":
        path = Path(args.path).expanduser().resolve()
        export_configuration(path, PreferencesSettings().values, FilenameTemplateSettings().names)
        _emit(args.json_events, "completed", path=str(path), message=f"Exported configuration to {path}")
        return 0
    result = import_configuration(Path(args.path).expanduser().resolve())
    _emit(args.json_events, "completed", message="Imported configuration", **result)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m transcriptforge.cli", description="Local TranscriptForge command-line automation")
    parser.add_argument("--json-events", action="store_true", help="Emit newline-delimited JSON events for automation")
    subparsers = parser.add_subparsers(dest="command", required=True)
    transcribe = subparsers.add_parser("transcribe", help="Transcribe a local media file")
    transcribe.add_argument("input"); transcribe.add_argument("--output"); transcribe.add_argument("--model", choices=MODEL_NAMES, default="small.en"); transcribe.add_argument("--language", default="en"); transcribe.add_argument("--force", action="store_true"); transcribe.add_argument("--speakers", action="store_true"); transcribe.add_argument("--expected-speaker", dest="expected_speakers", action="append", default=[], help="Limit speaker suggestions to this known name; repeat for multiple speakers"); transcribe.add_argument("--speaker-review", help="JSON review/map file from a previous run"); transcribe.add_argument("--review-out", help="Path for a generated speaker review JSON"); transcribe.add_argument("--accept-suggestions", action="store_true", help="Accept confident profile suggestions without a review checkpoint"); transcribe.add_argument("--no-timestamps", action="store_true"); transcribe.add_argument("--copilot-summary", action="store_true", help="Send transcript text to the selected AI provider and add a short project summary"); transcribe.add_argument("--meeting-title", default="", help="Meeting title supplied to the AI provider as summary context"); transcribe.add_argument("--summary-projects", default=DEFAULT_PROJECT_CONTEXT, help="Known project names and aliases supplied to the AI provider"); transcribe.add_argument("--summary-provider", choices=("github_copilot", "chatgpt"), default="github_copilot", help="AI provider for the optional summary"); transcribe.add_argument("--summary-model", default=MODEL_ID, help="Selected provider model ID (default: auto for GitHub Copilot)")
    diagnose = subparsers.add_parser("diagnose", help="Analyze speaker clusters and profile matches without transcribing or changing profiles"); diagnose.add_argument("input"); diagnose.add_argument("--expected-speaker", dest="expected_speakers", action="append", default=[], help="Limit analysis to this known name; repeat for multiple speakers")
    configuration = subparsers.add_parser("config", help="Export or import portable local configuration")
    configuration_sub = configuration.add_subparsers(dest="configuration_action", required=True)
    config_export = configuration_sub.add_parser("export", help="Export preferences, templates, speaker profiles, and sample decisions")
    config_export.add_argument("path")
    config_import = configuration_sub.add_parser("import", help="Import a portable configuration and merge its learning data")
    config_import.add_argument("path")
    meeting_log = subparsers.add_parser("meeting-log", help="Configure or retry the local meeting log")
    log_actions = meeting_log.add_subparsers(dest="log_action", required=True)
    log_configure = log_actions.add_parser("configure", help="Select/create a log or move the current log")
    log_configure.add_argument("path", type=Path)
    log_configure.add_argument("--include", type=Path, action="append", help="Limit auto-logging to this output folder; repeat as needed")
    log_add = log_actions.add_parser("add", help="Retry indexing a saved transcript")
    log_add.add_argument("path", type=Path)
    models = subparsers.add_parser("models", help="Inspect or download Whisper models"); models_sub = models.add_subparsers(dest="models_action", required=True); models_sub.add_parser("list"); download = models_sub.add_parser("download"); download.add_argument("name", choices=MODEL_NAMES)
    profiles = subparsers.add_parser("profiles", help="Inspect or manage local speaker profiles"); profiles_sub = profiles.add_subparsers(dest="profiles_action", required=True); profiles_sub.add_parser("list"); profiles_sub.add_parser("path"); remove = profiles_sub.add_parser("remove"); remove.add_argument("name"); quarantine = profiles_sub.add_parser("quarantine-source", help="Keep embeddings archived but exclude one recording from active matching"); quarantine.add_argument("source"); quarantine.add_argument("--name", dest="names", action="append", default=[], help="Limit quarantine to this speaker; repeat as needed"); quarantine.add_argument("--reason", default="source quarantined after review")
    return parser


def main(argv=None) -> int:
    parser = build_parser(); args = parser.parse_args(argv)
    try:
        if args.command == "transcribe": return _transcribe(args)
        if args.command == "diagnose": return _diagnose(args)
        if args.command == "config": return _configuration(args)
        if args.command == "models": return _models(args)
        if args.command == "meeting-log":
            if args.log_action == "configure":
                message = configure_meeting_log(args.path, args.include)
            else:
                message = index_saved_meeting(args.path) or "No configured meeting log applies to this transcript."
            _emit(args.json_events, "completed", message=message)
            return 0
        return _profiles(args)
    except Exception as exc:
        _emit(args.json_events, "error", message=str(exc)); return 1


if __name__ == "__main__":
    raise SystemExit(main())
