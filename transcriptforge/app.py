import calendar
import os
import queue
import re
import subprocess
import sys
import threading
import wave
import zipfile
import tkinter as tk
from datetime import date, datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

# pyw.exe intentionally starts without console streams. Whisper and its
# progress helpers expect writable streams even when the GUI has no console.
if sys.stdout is None: sys.stdout = open(os.devnull, "w")
if sys.stderr is None: sys.stderr = open(os.devnull, "w")

from . import cloud_transcription as cloud
from .project_context import choose_context, folder_key
from .chatgpt_auth import ChatGPTAuthenticator
from .chatgpt_provider import ChatGPTSummaryClient, DEFAULT_MODEL_ID
from .controller import CHATGPT_PROVIDER, GITHUB_COPILOT_PROVIDER, TranscriptionController
from .copilot_summary import CopilotSummaryClient, DEFAULT_PROJECT_CONTEXT, MODEL_ID, MODEL_NAME
from .github_auth import GitHubAccountOption, github_token_for_account, list_github_accounts
from .configuration import export_configuration, import_configuration
from .media import SUPPORTED_EXTENSIONS, source_requires_download
from .meeting_log import configure_meeting_log, is_managed_meeting_log, meeting_log_location
from .models_cache import MODEL_NAMES, cache_dir, download_model, model_available
from .output import append_markdown_content, in_recording_inbox, sanitize_output_filename
from .output import timestamp as format_timestamp
from .recording import PlaybackAudioRecorder
from .screenshots import capture_display, select_area
from .settings import ContentProviderHistory, FilenameTemplateSettings, LiveRecordingFolderSettings, MeetingOutputSettings, OutputLocationHistory, PreferencesSettings, RecordingFolderSettings, RecordingHistory, SampleRejectionStore
from .speakers import SpeakerProfileStore, remove_review_sample
from .speaker_names import commit_speaker_name_value, similar_speaker_names, speaker_name_choices, speaker_name_suggestions
from .outlook_calendar import OutlookMeeting, meetings_on
from .app_resources import application_icon_path
from .instance_guard import AppInstanceGuard
from .version import __version__
from .window_recovery import install_window_recovery, restore_existing_window

NO_MEETING_SELECTION = "No meeting selected - use current workflow"

class App(tk.Tk):
    def __init__(self, initial_input=None, auto_start=False, prompt_recording_folder=False, recording_folder=None, identify_speakers=False):
        if sys.platform == "win32":
            # Match mss physical pixel coordinates before Tk creates a window.
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        super().__init__(); self.title(f"TranscriptForge v{__version__}"); self._set_application_icon(); self.geometry("950x680"); self.events = queue.Queue(); self.controller = None; self.speaker_review = None; self.speaker_review_analysis = None; self._recent_speaker_names = []; self.output_history = OutputLocationHistory(); self.recording_settings = RecordingFolderSettings(); self.meeting_output_settings = MeetingOutputSettings(); self.outlook_meetings = []; self.outlook_meeting_date = datetime.now().date(); self.selected_outlook_meeting = None; self.outlook_loading = True; self.outlook_ready = False; self._outlook_fetch_started = False
        self._scheduled_meeting_dialog = None; self._scheduled_meeting_combo = None; self._scheduled_meeting_var = None; self._scheduled_meeting_status = None; self._scheduled_speaker_limit_var = None; self._scheduled_meeting_user_selected = False; self._scheduled_meetings = []
        self.live_recording_settings = LiveRecordingFolderSettings()
        self.transcription_engine = tk.StringVar(value=cloud.LOCAL)
        self.capture_area = None
        self._screenshots_for_recording = []; self._screenshot_counter = 0; self._screenshot_source_path = None; self._screenshot_announcement_token = 0
        self.content_provider_history = ContentProviderHistory()
        default_live_folder = self.live_recording_settings.folder or self.recording_settings.folder or str(Path.home() / "Recordings")
        self.live_recording_folder_var = tk.StringVar(value=default_live_folder)
        self.live_recorder = None; self._live_recording_state = "idle"; self._capture_should_transcribe = False; self._capture_discard = False; self._close_after_capture = False; self._pending_live_transcription = False
        self.input_var = tk.StringVar(); self.folder_var = tk.StringVar(); self.filename_var = tk.StringVar(); self.meeting_var = tk.StringVar(); self.model_var = tk.StringVar(value="small.en"); self.language_var = tk.StringVar(value="en"); self.expected_speakers_var = tk.StringVar(); self.status_var = tk.StringVar(value="Select an audio or video file.")
        self.recording_state_var = tk.StringVar(value="NOT RECORDING")
        self.ai_summary_features_enabled = tk.BooleanVar(value=True); self.generate_copilot_summary = tk.BooleanVar(value=False); self.summary_project_context_var = tk.StringVar(value=DEFAULT_PROJECT_CONTEXT); self.summary_provider_var = tk.StringVar(value=GITHUB_COPILOT_PROVIDER); self.summary_github_account_var = tk.StringVar(value=""); self.copilot_model_var = tk.StringVar(value=MODEL_ID); self.copilot_model_display_var = tk.StringVar(value=MODEL_NAME); self.copilot_model_ids_by_label = {MODEL_NAME: MODEL_ID}; self.summary_model_ids = {GITHUB_COPILOT_PROVIDER: MODEL_ID, CHATGPT_PROVIDER: DEFAULT_MODEL_ID}; self.copilot_status_var = tk.StringVar(value="Connection not checked"); self.copilot_status_label = None; self.copilot_test_button = None; self.copilot_scan_button = None; self.copilot_model_combo = None; self.copilot_provider_combo = None; self.copilot_connect_button = None; self.copilot_account_combo = None; self.copilot_account_scan_button = None; self.copilot_account_display_var = tk.StringVar(value="Refresh accounts to choose a GitHub account"); self.copilot_account_ids_by_label = {}; self.github_accounts: list[GitHubAccountOption] = []; self.github_account_scan_token = 0; self.copilot_request_client = None; self.copilot_dialog = None; self.copilot_validation_token = 0; self._ai_summary_dependent_controls = []; self.chatgpt_authenticator = ChatGPTAuthenticator()
        self.filename_templates = FilenameTemplateSettings(); self._job_controls = []; self._build(); self._load_preferences(); self.identify_speakers.set(self.identify_speakers.get() or identify_speakers); self.model_var.trace_add("write", lambda *_: self._update_model_button()); self._update_model_button(); self.after(100, self._poll); self.after(150, lambda: self._startup(initial_input, auto_start, prompt_recording_folder, recording_folder)); self.after(250, self._load_outlook_meetings)
        self.protocol("WM_DELETE_WINDOW", self._close_application)
        install_window_recovery(self)
    def _window_title(self, label):
        return f"TranscriptForge v{__version__} - {label}"
    def _set_application_icon(self):
        icon_path = application_icon_path()
        if icon_path is None:
            return
        try:
            self.iconbitmap(default=str(icon_path))
            self.iconbitmap(str(icon_path))
        except tk.TclError:
            pass
    def _build(self):
        root = ttk.Frame(self, padding=12); root.pack(fill="both", expand=True); root.columnconfigure(1, weight=1)
        self._meeting_row(root, 0); self.input_entry = self._row(root, 1, "Input file", self.input_var, self._browse_input); self._folder_row(root, 2); self.filename_entry = self._row(root, 3, "Output filename", self.filename_var, None)
        ttk.Label(root, textvariable=self.transcription_engine).grid(row=4, column=0, sticky="w", pady=5); self.model_combo = ttk.Combobox(root, textvariable=self.model_var, values=MODEL_NAMES, state="readonly"); self.model_combo.grid(row=4, column=1, sticky="ew", pady=5); self.download_button = ttk.Button(root, text="Download model", command=self._download); self.download_button.grid(row=4, column=2, padx=5); self.setup_button = ttk.Button(root, text="⚙", width=3, command=self._open_setup); self.setup_button.grid(row=1, column=3, padx=(8, 0)); self._job_controls.extend([self.model_combo, self.download_button, self.setup_button])
        self.archive_through_relay = tk.BooleanVar(value=False)
        self.retain = tk.BooleanVar(); self.include_timestamps = tk.BooleanVar(value=True); self.open_after = tk.BooleanVar(value=True); self.identify_speakers = tk.BooleanVar(value=False); self.rename_source = tk.BooleanVar(value=True)
        self.progress = ttk.Progressbar(root, mode="determinate"); self.progress.grid(row=5, column=0, columnspan=4, sticky="ew", pady=8)
        status_row = ttk.Frame(root); status_row.grid(row=6, column=0, columnspan=4, sticky="ew"); status_row.columnconfigure(0, weight=1)
        ttk.Label(status_row, textvariable=self.status_var).grid(row=0, column=0, sticky="w")
        self.recording_state_label = tk.Label(status_row, textvariable=self.recording_state_var, padx=8, pady=3, bg="#5f6368", fg="white")
        self.recording_state_label.grid(row=0, column=1, sticky="e")
        self.log = tk.Text(root, height=15, state="disabled", wrap="word"); self.log.grid(row=7, column=0, columnspan=4, sticky="nsew", pady=8); root.rowconfigure(7, weight=1)
        ttk.Label(root, text="Screenshots").grid(row=8, column=0, sticky="w", pady=4)
        self.area_label = ttk.Label(root, text="Select an area on any screen, then take pictures while recording.")
        self.area_label.grid(row=8, column=1, sticky="w", pady=4)
        self.area_button = ttk.Button(root, text="Select area", command=self._select_capture_area)
        self.area_button.grid(row=8, column=2, padx=5)
        self.take_screenshot_button = ttk.Button(root, text="Take picture", command=self._take_meeting_screenshot, state="disabled")
        self.take_screenshot_button.grid(row=8, column=3, padx=5)
        self._update_screenshot_controls()
        self.new_button = ttk.Button(root, text="New transcription", command=self._new_transcription); self.new_button.grid(row=9, column=0, sticky="w")
        actions = ttk.Frame(root); actions.grid(row=9, column=1, columnspan=3, sticky="e")
        self.record_button = ttk.Button(actions, text="Record system audio", command=self._toggle_live_recording); self.record_button.pack(side="left", padx=4); self._job_controls.append(self.record_button)
        self.pause_button = ttk.Button(actions, text="Pause recording", command=self._toggle_live_recording_pause, state="disabled"); self.pause_button.pack(side="left", padx=4)
        self.transcribe_button = ttk.Button(actions, text="Transcribe", command=self._start, state="disabled"); self.transcribe_button.pack(side="left", padx=4)
        self.cancel_button = ttk.Button(actions, text="Cancel", command=self._cancel, state="disabled"); self.cancel_button.pack(side="left", padx=4)
        self.append_button = ttk.Button(actions, text="Add content", command=self._append_content, state="disabled"); self.append_button.pack(side="left", padx=4)

    def _meeting_row(self, parent, row):
        ttk.Label(parent, text="Outlook meeting").grid(row=row, column=0, sticky="w", pady=5)
        self.meeting_combo = ttk.Combobox(parent, textvariable=self.meeting_var, state="disabled")
        self.meeting_combo.grid(row=row, column=1, sticky="ew", pady=5)
        self.meeting_combo.bind("<<ComboboxSelected>>", self._select_outlook_meeting)
        self.outlook_date_button = ttk.Button(
            parent,
            text=self._outlook_date_button_text(),
            command=self._choose_outlook_date,
        )
        self.outlook_date_button.grid(row=row, column=2, padx=5)
        self.refresh_meetings_button = ttk.Button(parent, text="Refresh", command=self._refresh_outlook_meetings)
        self.refresh_meetings_button.grid(row=row, column=3, padx=5)
        self._job_controls.extend([self.meeting_combo, self.outlook_date_button, self.refresh_meetings_button])
    def _row(self, parent, row, label, variable, command):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=5); entry = ttk.Entry(parent, textvariable=variable); entry.grid(row=row, column=1, sticky="ew", pady=5)
        if command:
            button = ttk.Button(parent, text="Browse", command=command); button.grid(row=row, column=2, padx=5); self._job_controls.append(button)
            if label == "Input file":
                self.input_browse_button = button
        return entry
    def _folder_row(self, parent, row):
        ttk.Label(parent, text="Output folder").grid(row=row, column=0, sticky="w", pady=5); self.folder_combo = ttk.Combobox(parent, textvariable=self.folder_var, values=self.output_history.locations, state="normal"); self.folder_combo.grid(row=row, column=1, sticky="ew", pady=5); button = ttk.Button(parent, text="Browse", command=self._browse_folder); button.grid(row=row, column=2, padx=5); self._job_controls.append(button)

        self.folder_combo.bind("<<ComboboxSelected>>", lambda _: self._choose_summary(force=True))
        self.summary_button = ttk.Button(parent, text="Summary...", command=lambda: self._choose_summary(force=True))
        self.summary_button.grid(row=row, column=3, padx=4)
        self._job_controls.append(self.summary_button)
        def update_summary_button(*_):
            available = self._ai_summary_features_are_enabled() and self.generate_copilot_summary.get()
            if not available:
                self._job_summary = None
            self.summary_button.configure(state="normal" if available and not self.folder_combo.instate(["disabled"]) else "disabled")
        self.generate_copilot_summary.trace_add("write", update_summary_button)
        self.ai_summary_features_enabled.trace_add("write", update_summary_button)
        update_summary_button()

    def _choose_summary(self, force=False):
        if not self._ai_summary_features_are_enabled() or not self.generate_copilot_summary.get():
            self._job_summary = None
            return False, ""
        folder = Path(self.folder_var.get()).expanduser()
        key = (folder_key(folder), self.summary_provider_var.get(), self.copilot_model_var.get(),
               self.input_var.get())
        if force or not self._job_summary or self._job_summary[0] != key:
            title = getattr(self.selected_outlook_meeting, "subject", "") or Path(self.filename_var.get()).stem
            choice = choose_context(self, folder, title)
            if choice is None:
                return None
            self._job_summary = key, choice
        include, text = self._job_summary[1]
        context = self.summary_project_context_var.get()
        if text:
            context += "\n\nProject YAML excerpt (background only, not meeting evidence):\n" + text
        return include, context

    _job_summary = None

    def _outlook_date_button_text(self):
        return f"📅 {self.outlook_meeting_date:%Y-%m-%d}"

    def _choose_outlook_date(self):
        dialog = tk.Toplevel(self)
        dialog.title(self._window_title("Choose Outlook meeting date"))
        dialog.transient(self)
        dialog.resizable(False, False)
        dialog.grab_set()
        shown_month = [self.outlook_meeting_date.replace(day=1)]

        header = ttk.Frame(dialog, padding=(10, 10, 10, 4))
        header.pack(fill="x")
        previous_button = ttk.Button(header, text="Previous", width=8)
        previous_button.pack(side="left")
        month_label = ttk.Label(header, anchor="center")
        month_label.pack(side="left", fill="x", expand=True, padx=8)
        next_button = ttk.Button(header, text="Next", width=8)
        next_button.pack(side="right")

        days_frame = ttk.Frame(dialog, padding=(10, 0, 10, 4))
        days_frame.pack()
        footer = ttk.Frame(dialog, padding=(10, 4, 10, 10))
        footer.pack(fill="x")

        def close_dialog():
            try:
                dialog.grab_release()
            except tk.TclError:
                pass
            dialog.destroy()

        def select_date(selected_date):
            self._set_outlook_meeting_date(selected_date)
            close_dialog()

        def change_month(offset):
            current = shown_month[0]
            month_index = current.year * 12 + current.month - 1 + offset
            year, month_index = divmod(month_index, 12)
            if 1 <= year <= 9999:
                shown_month[0] = date(year, month_index + 1, 1)
                render_month()

        def render_month():
            for child in days_frame.winfo_children():
                child.destroy()
            current = shown_month[0]
            month_label.configure(text=current.strftime("%B %Y"))
            for column, weekday in enumerate(("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")):
                ttk.Label(days_frame, text=weekday, anchor="center", width=4).grid(
                    row=0, column=column, padx=1, pady=2
                )
            weeks = calendar.Calendar(firstweekday=calendar.MONDAY).monthdayscalendar(
                current.year,
                current.month,
            )
            for row, week in enumerate(weeks, start=1):
                for column, day_number in enumerate(week):
                    if day_number:
                        ttk.Button(
                            days_frame,
                            text=str(day_number),
                            width=4,
                            command=lambda day_number=day_number: select_date(
                                date(current.year, current.month, day_number)
                            ),
                        ).grid(row=row, column=column, padx=1, pady=1)
                    else:
                        ttk.Label(days_frame, text="", width=4).grid(
                            row=row, column=column, padx=1, pady=1
                        )

        previous_button.configure(command=lambda: change_month(-1))
        next_button.configure(command=lambda: change_month(1))
        ttk.Button(
            footer,
            text="Today",
            command=lambda: select_date(datetime.now().date()),
        ).pack(side="left")
        ttk.Button(footer, text="Cancel", command=close_dialog).pack(side="right")
        dialog.protocol("WM_DELETE_WINDOW", close_dialog)
        render_month()

    def _set_outlook_meeting_date(self, selected_date: date):
        if selected_date == self.outlook_meeting_date:
            return
        self.outlook_meeting_date = selected_date
        self.outlook_date_button.configure(text=self._outlook_date_button_text())
        self.outlook_meetings = []
        self.selected_outlook_meeting = None
        self.outlook_ready = False
        self._outlook_fetch_started = False
        self.meeting_combo.configure(values=(), state="disabled")
        self.meeting_var.set(
            f"Click Refresh to load meetings for {selected_date:%Y-%m-%d}"
        )

    def _no_outlook_meetings_text(self):
        if self.outlook_meeting_date == datetime.now().date():
            return "No Outlook meetings today"
        return f"No Outlook meetings on {self.outlook_meeting_date:%Y-%m-%d}"

    def _load_outlook_meetings(self):
        if self._outlook_fetch_started:
            return
        self._outlook_fetch_started = True
        self.outlook_loading = True
        selected_date = self.outlook_meeting_date
        query_datetime = datetime.combine(selected_date, datetime.min.time())
        if getattr(self, "refresh_meetings_button", None):
            self.refresh_meetings_button.configure(state="disabled")
        if getattr(self, "outlook_date_button", None):
            self.outlook_date_button.configure(state="disabled")
        if self.selected_outlook_meeting is None:
            self.meeting_var.set(
                f"Loading Outlook meetings for {selected_date:%Y-%m-%d}..."
            )

        def work():
            try:
                self.events.put(("outlook_meetings", meetings_on(query_datetime)))
            except Exception as exc:
                self.events.put(("outlook_error", str(exc)))

        threading.Thread(target=work, daemon=True).start()

    def _refresh_outlook_meetings(self):
        if self.outlook_loading:
            return
        self._outlook_fetch_started = False
        self._load_outlook_meetings()

    def _set_outlook_meetings(self, meetings):
        self.outlook_loading = False
        self.outlook_ready = True
        self.outlook_meetings = meetings
        values = [meeting.display for meeting in meetings]
        controls_enabled = not App._job_is_active(self)
        self.meeting_combo.configure(values=values, state="readonly" if controls_enabled else "disabled")
        self.refresh_meetings_button.configure(state="normal" if controls_enabled else "disabled")
        self.outlook_date_button.configure(state="normal" if controls_enabled else "disabled")
        selected = self._matching_scheduled_meeting(meetings, self.selected_outlook_meeting)
        if selected is None:
            self.selected_outlook_meeting = None
            self.meeting_var.set(
                "Select a meeting (optional)" if values else self._no_outlook_meetings_text()
            )
        else:
            self.selected_outlook_meeting = selected
            self.meeting_var.set(selected.display)

    def _set_selected_meeting(self, meeting):
        self.selected_outlook_meeting = meeting
        if meeting is not None:
            self.meeting_var.set(meeting.display)
        else:
            self.meeting_var.set(
                "Select a meeting (optional)"
                if self.outlook_meetings
                else self._no_outlook_meetings_text()
            )

    def _select_outlook_meeting(self, _event=None):
        selected = next((meeting for meeting in self.outlook_meetings if meeting.display == self.meeting_var.get()), None)
        if selected is None:
            self.selected_outlook_meeting = None
            return
        try:
            self._reconcile_outlook_names(selected, self)
        except (OSError, ValueError, TypeError) as exc:
            messagebox.showerror(self._window_title("Could not save speaker-name decision"), str(exc), parent=self)
            return
        self.selected_outlook_meeting = selected
        self._apply_meeting_output(selected)
        self._write_log(f"Selected Outlook meeting: {selected.subject}. Its invitees will be used for speaker matching.")

    def _reconcile_outlook_names(self, meeting, parent):
        store = SpeakerProfileStore()
        preference_names = self._speaker_shortlist()
        for outlook_name in meeting.possible_speakers:
            candidates_by_key = {
                name.casefold(): name
                for name in (*store.profiles, *preference_names)
            }
            candidates = sorted(candidates_by_key.values(), key=str.casefold)
            for profile_name, _score in similar_speaker_names(outlook_name, candidates):
                if store.name_match_was_rejected(outlook_name, profile_name):
                    continue
                canonical_name = store.canonical_name(profile_name)
                if canonical_name.casefold() == outlook_name.casefold():
                    if canonical_name != outlook_name:
                        store.confirm_name_alias(profile_name, outlook_name)
                    break
                same_person = messagebox.askyesno(
                    self._window_title("Confirm speaker name"),
                    f"Outlook lists '{outlook_name}', which is similar to the existing name '{profile_name}'. "
                    f"Are these the same person?\n\n"
                    f"Yes will merge any saved profile under '{outlook_name}' and use Outlook's spelling in future speaker lists. "
                    "No will keep the names separate.",
                    parent=parent,
                )
                if same_person:
                    store.confirm_name_alias(profile_name, outlook_name)
                    break
                store.reject_name_match(outlook_name, profile_name)

    def _apply_meeting_output(self, meeting):
        saved = self.meeting_output_settings.get(meeting.subject)
        filename_base = saved["filename_base"] if saved else meeting.subject
        if saved:
            self.folder_var.set(saved["output_folder"])
        self.filename_var.set(
            sanitize_output_filename(
                f"{filename_base}-{self._meeting_date(meeting):%Y%m%d}.md"
            )
        )
        self.filename_templates.remember(filename_base)

    def _accept_speaker_name_selection(self, event, combo, combos, names, recent_names):
        values = list(combo.cget("values"))
        index = combo.current()
        if 0 <= index < len(values):
            combo.set(values[index])
        elif values and combo.get().casefold() not in {value.casefold() for value in values}:
            # Some Tk versions report current() as -1 for a mouse selection
            # made from a just-refreshed type-ahead list. Commit the visible
            # first suggestion instead of leaving the search text (for
            # example, "JO") in the field.
            combo.set(values[0])
        combo._tf_suggestion_index = -1
        self._hide_speaker_name_suggestions(combo)
        self._remember_speaker_name(combo, combos, names, recent_names)
        return "break"

    def _meeting_date(self, meeting):
        source = Path(self.input_var.get())
        if source.is_file():
            match = re.search(r"(?<!\d)(\d{8})[_-](\d{6})(?!\d)", source.stem)
            if match:
                try:
                    return datetime.strptime("".join(match.groups()), "%Y%m%d%H%M%S")
                except ValueError:
                    pass
            try:
                return datetime.fromtimestamp(source.stat().st_mtime)
            except OSError:
                return meeting.start
        return meeting.start

    def _remember_selected_meeting_output(self, meeting=None):
        meeting = meeting or self.selected_outlook_meeting
        folder = self.folder_var.get().strip()
        if meeting is None or not folder:
            return
        stem = Path(self.filename_var.get()).stem
        base = re.sub(r"[-_]\d{8}$", "", stem).strip(" -_") or meeting.subject
        self.meeting_output_settings.remember(meeting.subject, folder, base)
    def _configuration_preferences(self):
        provider_variable = getattr(self, "summary_provider_var", None)
        provider = provider_variable.get() if provider_variable is not None else GITHUB_COPILOT_PROVIDER
        model_ids = getattr(self, "summary_model_ids", {GITHUB_COPILOT_PROVIDER: self.copilot_model_var.get().strip()})
        model_ids[provider] = self.copilot_model_var.get().strip()
        account_variable = getattr(self, "summary_github_account_var", None)
        account = account_variable.get().strip() if account_variable is not None else ""
        summary_features_enabled = self._ai_summary_features_are_enabled()
        return {"language": self.language_var.get(), "whisper_model": self.model_var.get(), "expected_speakers": self.expected_speakers_var.get(), "retain_wav": self.retain.get(), "include_timestamps": self.include_timestamps.get(), "open_after": self.open_after.get(), "identify_speakers": self.identify_speakers.get(), "rename_source": self.rename_source.get(), "ai_summary_features_enabled": summary_features_enabled, "generate_copilot_summary": summary_features_enabled and self.generate_copilot_summary.get(), "summary_project_context": self.summary_project_context_var.get(), "summary_provider": provider, "summary_github_account": account, "summary_model_id": self.copilot_model_var.get(), "summary_model_ids": dict(model_ids)}

    def _load_preferences(self):
        preferences = PreferencesSettings().values
        self.archive_through_relay.set(preferences.get("archive_through_relay") is True)
        if preferences.get("transcription_engine") == cloud.CLOUD:
            self.transcription_engine.set(cloud.CLOUD)
        if isinstance(preferences.get("language"), str): self.language_var.set(preferences["language"])
        if preferences.get("whisper_model") in MODEL_NAMES: self.model_var.set(preferences["whisper_model"])
        if isinstance(preferences.get("expected_speakers"), str): self.expected_speakers_var.set(preferences["expected_speakers"])
        if isinstance(preferences.get("summary_project_context"), str): self.summary_project_context_var.set(preferences["summary_project_context"])
        if isinstance(preferences.get("summary_github_account"), str): self.summary_github_account_var.set(preferences["summary_github_account"].strip())
        saved_models = preferences.get("summary_model_ids")
        if isinstance(saved_models, dict):
            for provider in (GITHUB_COPILOT_PROVIDER, CHATGPT_PROVIDER):
                if isinstance(saved_models.get(provider), str) and saved_models[provider].strip(): self.summary_model_ids[provider] = saved_models[provider].strip()
        if isinstance(preferences.get("summary_model_id"), str) and preferences["summary_model_id"].strip() and not isinstance(saved_models, dict):
            self.summary_model_ids[str(preferences.get("summary_provider") or GITHUB_COPILOT_PROVIDER)] = preferences["summary_model_id"].strip()
        provider = preferences.get("summary_provider") if preferences.get("summary_provider") in (GITHUB_COPILOT_PROVIDER, CHATGPT_PROVIDER) else GITHUB_COPILOT_PROVIDER
        self.summary_provider_var.set(provider); saved_model = self.summary_model_ids.get(provider, MODEL_ID if provider == GITHUB_COPILOT_PROVIDER else DEFAULT_MODEL_ID); self.copilot_model_var.set(saved_model); self.copilot_model_display_var.set(MODEL_NAME if provider == GITHUB_COPILOT_PROVIDER and saved_model == MODEL_ID else saved_model); self.copilot_model_ids_by_label = {self.copilot_model_display_var.get(): saved_model}
        for key, variable in (("retain_wav", self.retain), ("include_timestamps", self.include_timestamps), ("open_after", self.open_after), ("identify_speakers", self.identify_speakers), ("rename_source", self.rename_source), ("generate_copilot_summary", self.generate_copilot_summary), ("ai_summary_features_enabled", self.ai_summary_features_enabled)):
            if isinstance(preferences.get(key), bool): variable.set(preferences[key])
        if not self.ai_summary_features_enabled.get(): self.generate_copilot_summary.set(False)

    def _save_preferences(self):
        values = self._configuration_preferences()
        values["transcription_engine"] = self.transcription_engine.get()
        values["archive_through_relay"] = self.archive_through_relay.get()
        PreferencesSettings().save(values)
    def _export_configuration(self):
        path = filedialog.asksaveasfilename(title=self._window_title("Export configuration"), defaultextension=".tfconfig", filetypes=[("TranscriptForge configuration", "*.tfconfig"), ("All files", "*.*")])
        if not path:
            return
        try:
            portable_preferences = self._configuration_preferences()
            portable_preferences["generate_copilot_summary"] = False
            export_configuration(Path(path), portable_preferences, self.filename_templates.names)
            self._write_log(f"Exported portable configuration: {path}")
            messagebox.showinfo(self._window_title("Configuration exported"), "Transfer this .tfconfig file to the other PC, then use Import configuration there.", parent=self)
        except (OSError, ValueError) as exc:
            messagebox.showerror(self._window_title("Could not export configuration"), str(exc), parent=self)
    def _import_configuration(self):
        path = filedialog.askopenfilename(title=self._window_title("Import configuration"), filetypes=[("TranscriptForge configuration", "*.tfconfig"), ("All files", "*.*")])
        if not path:
            return
        if not messagebox.askyesno(self._window_title("Import configuration"), "Import portable preferences and merge speaker training data?\n\nThis will not import recording folders, output-location history, transcription history, models, audio, or transcripts.", parent=self):
            return
        try:
            result = import_configuration(Path(path))
            preferences = result.get("preferences", {})
            if isinstance(preferences, dict):
                if isinstance(preferences.get("language"), str): self.language_var.set(preferences["language"])
                if preferences.get("whisper_model") in MODEL_NAMES: self.model_var.set(preferences["whisper_model"])
                if isinstance(preferences.get("expected_speakers"), str): self.expected_speakers_var.set(preferences["expected_speakers"])
                if isinstance(preferences.get("summary_project_context"), str): self.summary_project_context_var.set(preferences["summary_project_context"])
                if isinstance(preferences.get("summary_github_account"), str): self.summary_github_account_var.set(preferences["summary_github_account"].strip())
                imported_provider = preferences.get("summary_provider") if preferences.get("summary_provider") in (GITHUB_COPILOT_PROVIDER, CHATGPT_PROVIDER) else self.summary_provider_var.get()
                imported_models = preferences.get("summary_model_ids")
                if isinstance(imported_models, dict):
                    for key, value in imported_models.items():
                        if key in (GITHUB_COPILOT_PROVIDER, CHATGPT_PROVIDER) and isinstance(value, str) and value.strip(): self.summary_model_ids[key] = value.strip()
                if isinstance(preferences.get("summary_model_id"), str) and preferences["summary_model_id"].strip(): self.summary_model_ids[imported_provider] = preferences["summary_model_id"].strip()
                self.summary_provider_var.set(imported_provider); saved_model = self.summary_model_ids.get(imported_provider, MODEL_ID if imported_provider == GITHUB_COPILOT_PROVIDER else DEFAULT_MODEL_ID); self.copilot_model_var.set(saved_model); self.copilot_model_display_var.set(MODEL_NAME if imported_provider == GITHUB_COPILOT_PROVIDER and saved_model == MODEL_ID else saved_model); self.copilot_model_ids_by_label = {self.copilot_model_display_var.get(): saved_model}
                for key, variable in (("retain_wav", self.retain), ("include_timestamps", self.include_timestamps), ("open_after", self.open_after), ("identify_speakers", self.identify_speakers), ("rename_source", self.rename_source)):
                    if isinstance(preferences.get(key), bool): variable.set(preferences[key])
                if isinstance(preferences.get("ai_summary_features_enabled"), bool):
                    self.ai_summary_features_enabled.set(preferences["ai_summary_features_enabled"])
                if not self.ai_summary_features_enabled.get():
                    self.generate_copilot_summary.set(False)
            self.filename_templates.load(); self._save_preferences()
            self._write_log(f"Imported configuration: {result.get('profiles', 0)} new voice samples and {result.get('rejections', 0)} sample decisions.")
            messagebox.showinfo(self._window_title("Configuration imported"), f"Imported {result.get('profiles', 0)} new voice samples and {result.get('rejections', 0)} sample decisions.\n\nThis PC's folder settings and histories were left unchanged.", parent=self)
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            messagebox.showerror(self._window_title("Could not import configuration"), str(exc), parent=self)
    def _open_setup(self):
        dialog = tk.Toplevel(self); dialog.title(self._window_title("Setup")); dialog.transient(self); dialog.grab_set(); dialog.resizable(False, False)
        frame = ttk.Frame(dialog, padding=14); frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Optional features", font=("TkDefaultFont", 10, "bold")).pack(anchor="w", pady=(0, 8))
        ttk.Label(frame, text="These settings apply to the next transcription.", wraplength=420).pack(anchor="w", pady=(0, 8))
        ttk.Label(frame, text="Language").pack(anchor="w"); language_entry = ttk.Entry(frame, textvariable=self.language_var, width=12); language_entry.pack(anchor="w", pady=(2, 8))
        ttk.Label(frame, text="Expected speakers (optional, comma-separated)").pack(anchor="w"); ttk.Entry(frame, textvariable=self.expected_speakers_var, width=42).pack(anchor="w", pady=(2, 8))
        feature_buttons = ttk.Frame(frame)
        feature_buttons.pack(fill="x", pady=(2, 8))
        copilot_settings_button = ttk.Button(
            feature_buttons,
            text="Configure AI summary...",
            command=lambda: self._open_copilot_summary_settings(dialog, copilot_settings_button),
        )
        copilot_settings_button.pack(side="left")
        meeting_log_button = ttk.Button(
            feature_buttons, text="Configure meeting log...",
            command=lambda: self._open_meeting_log_settings(dialog, meeting_log_button),
        )
        meeting_log_button.pack(side="left", padx=(6, 0))

        def select_engine(engine):
            self.transcription_engine.set(engine)
            self._save_preferences()
            self._update_model_button()

        ttk.Button(feature_buttons, text="Transcription...", command=lambda: cloud.show_settings(
            dialog, self.transcription_engine.get(), select_engine
        )).pack(side="left", padx=6)
        live_recording = ttk.LabelFrame(frame, text="Live system audio recording", padding=8)
        live_recording.pack(fill="x", pady=(4, 8))
        ttk.Label(
            live_recording,
            text="Captures playback from the default Windows output device. Microphone audio is not included.",
            wraplength=400,
        ).pack(anchor="w")
        live_folder_row = ttk.Frame(live_recording)
        live_folder_row.pack(fill="x", pady=(6, 0))
        ttk.Entry(
            live_folder_row,
            textvariable=self.live_recording_folder_var,
            width=34,
        ).pack(side="left", fill="x", expand=True)

        def browse_live_recording_folder():
            current = Path(self.live_recording_folder_var.get()).expanduser()
            selected = filedialog.askdirectory(
                title=self._window_title("Choose live recording folder"),
                initialdir=str(current if current.is_dir() else Path.home()),
                mustexist=True,
                parent=dialog,
            )
            if selected:
                self.live_recording_folder_var.set(selected)

        ttk.Button(
            live_folder_row,
            text="Browse",
            command=browse_live_recording_folder,
        ).pack(side="left", padx=(6, 0))
        ttk.Checkbutton(frame, text="Retain intermediate WAV", variable=self.retain).pack(anchor="w", pady=2)
        ttk.Checkbutton(frame, text="Include timestamped segments", variable=self.include_timestamps).pack(anchor="w", pady=2)
        ttk.Checkbutton(frame, text="Open transcript after completion", variable=self.open_after).pack(anchor="w", pady=2)
        ttk.Checkbutton(frame, text="Identify speakers locally", variable=self.identify_speakers).pack(anchor="w", pady=2)
        ttk.Checkbutton(frame, text="Rename media to match output", variable=self.rename_source).pack(anchor="w", pady=2)
        ttk.Checkbutton(frame, text="Archive through OneDriveRelay", variable=self.archive_through_relay).pack(anchor="w", pady=2)
        ttk.Label(frame, text="Inbox recordings keep their original name. Move to Processed on OneDrive first, then on this PC.", wraplength=420).pack(anchor="w")
        ttk.Label(frame, text="Common filename", font=("TkDefaultFont", 9, "bold")).pack(anchor="w", pady=(12, 2))
        ttk.Label(frame, text="Select or add a recurring meeting name. Use adds YYYYMMDD-Name.md to the output filename.", wraplength=420).pack(anchor="w")
        template_var = tk.StringVar(); template_combo = ttk.Combobox(frame, textvariable=template_var, values=self.filename_templates.names, width=42); template_combo.pack(fill="x", pady=(4, 4))
        template_controls = ttk.Frame(frame); template_controls.pack(fill="x")
        def add_template():
            self.filename_templates.remember(template_var.get()); template_combo.configure(values=self.filename_templates.names); template_var.set(template_var.get().strip())
        def use_template():
            name = " ".join(template_var.get().strip().split())
            if not name:
                return messagebox.showinfo(self._window_title("Common filename"), "Type or select a recurring meeting name first.")
            if not self._save_live_recording_settings(dialog):
                return
            self._save_preferences()
            self.filename_templates.remember(name); template_combo.configure(values=self.filename_templates.names)
            source = Path(self.input_var.get())
            date = datetime.fromtimestamp(source.stat().st_mtime).strftime("%Y%m%d") if source.is_file() else datetime.now().strftime("%Y%m%d")
            self.filename_var.set(sanitize_output_filename(f"{name}-{date}.md"))
            dialog.grab_release(); dialog.destroy()
        ttk.Button(template_controls, text="Add to list", command=add_template).pack(side="left"); ttk.Button(template_controls, text="Use for output filename", command=use_template).pack(side="left", padx=6)
        transfer = ttk.LabelFrame(frame, text="Transfer to another PC", padding=8); transfer.pack(fill="x", pady=(14, 0)); ttk.Label(transfer, text="Transfers preferences, filename templates, and speaker training data. Computer-specific paths and histories stay local.", wraplength=420).pack(anchor="w"); transfer_buttons = ttk.Frame(transfer); transfer_buttons.pack(fill="x", pady=(8, 0)); ttk.Button(transfer_buttons, text="Export configuration", command=self._export_configuration).pack(side="left"); ttk.Button(transfer_buttons, text="Import configuration", command=self._import_configuration).pack(side="left", padx=6)
        controls = ttk.Frame(frame); controls.pack(fill="x", pady=(14, 0)); ttk.Button(controls, text="Manage profiles", command=self._manage_profiles).pack(side="left"); ttk.Button(controls, text="View history", command=self._show_history).pack(side="left", padx=6)
        def close_setup():
            if self._save_live_recording_settings(dialog):
                self._save_preferences(); self.copilot_validation_token += 1; dialog.grab_release(); dialog.destroy(); self.setup_button.focus_set()
        close_button = ttk.Button(controls, text="Close", command=close_setup); close_button.pack(side="right")
        dialog.protocol("WM_DELETE_WINDOW", close_setup)
        dialog.bind("<Escape>", lambda _event: close_setup())
        dialog.after_idle(language_entry.focus_set)

    def _open_meeting_log_settings(self, parent, return_focus):
        dialog = tk.Toplevel(parent)
        dialog.title(self._window_title("Meeting log"))
        dialog.transient(parent)
        dialog.grab_set()

        def close():
            dialog.destroy()
            parent.grab_set()
            return_focus.focus_set()

        meeting_log = ttk.Frame(dialog, padding=12)
        meeting_log.pack(fill="both", expand=True)
        ttk.Label(meeting_log, text="Adds transcript links after saving. The Management review still verifies the meeting details.", wraplength=400).pack(anchor="w", pady=(0, 6))
        log_path = tk.StringVar(master=dialog)

        def refresh_log_location():
            try:
                current = meeting_log_location()
                log_path.set(f"Meeting log location: {current}" if current else "Meeting log location: Not configured")
            except (OSError, ValueError, TypeError) as exc:
                log_path.set(f"Could not read location: {exc}")

        def choose_meeting_log():
            try:
                current = meeting_log_location()
                selected = filedialog.asksaveasfilename(
                    parent=dialog,
                    title=self._window_title("Move meeting log" if current else "Select or create meeting log"),
                    initialdir=str(current.parent) if current else None,
                    initialfile=current.name if current else "MEETING_LOG.md",
                    defaultextension=".md",
                    filetypes=[("Markdown", "*.md")],
                    confirmoverwrite=False,
                )
                if not selected:
                    return
                destination = Path(selected).resolve()
                if current and destination != current:
                    warning = (
                        "\n\nThe Management review and Morning Summary still expect the old path. "
                        "Their paths are not changed by TranscriptForge."
                        if is_managed_meeting_log(current) else ""
                    )
                    if not messagebox.askyesno(
                        self._window_title("Move meeting log?"),
                        f"Move the existing log and update its links?\n\nFrom: {current}\nTo: {destination}{warning}",
                        parent=dialog,
                        default="no",
                    ):
                        return
                result = configure_meeting_log(destination)
                refresh_log_location()
                messagebox.showinfo(self._window_title("Meeting log"), result, parent=dialog)
            except (OSError, ValueError, TypeError) as exc:
                messagebox.showerror(self._window_title("Could not change meeting log"), str(exc), parent=dialog)
            finally:
                choose_log_button.focus_set()

        refresh_log_location()
        ttk.Label(meeting_log, textvariable=log_path, wraplength=400, takefocus=True).pack(anchor="w")
        choose_log_button = ttk.Button(meeting_log, text="Choose meeting log location...", command=choose_meeting_log)
        choose_log_button.pack(anchor="w", pady=(5, 0))
        ttk.Button(meeting_log, text="Close", command=close).pack(anchor="e", pady=(8, 0))
        dialog.protocol("WM_DELETE_WINDOW", close)
        dialog.bind("<Escape>", lambda _event: close())
        dialog.after_idle(choose_log_button.focus_set)

    def _open_copilot_summary_settings(self, parent, return_focus):
        existing = self.copilot_dialog
        if existing is not None:
            try:
                if existing.winfo_exists():
                    existing.lift(); existing.focus_force(); return
            except tk.TclError:
                self.copilot_dialog = None
        dialog = tk.Toplevel(parent); self.copilot_dialog = dialog
        dialog.title(self._window_title("AI summary provider")); dialog.transient(parent); dialog.resizable(True, False)
        frame = ttk.Frame(dialog, padding=14); frame.pack(fill="both", expand=True)
        master_checkbox = ttk.Checkbutton(
            frame,
            text="Allow AI summary features",
            variable=self.ai_summary_features_enabled,
            command=self._set_ai_summary_features_enabled,
        )
        master_checkbox.pack(anchor="w")
        master_info_label = ttk.Label(
            frame,
            text="When off, provider connections, account and model scans, model tests, and AI summary requests are disabled. Existing sign-in credentials are kept and are not revoked.",
            wraplength=560,
        )
        master_info_label.pack(anchor="w", pady=(4, 10))
        summary_checkbox = ttk.Checkbutton(
            frame,
            text="Add a short AI summary to the top of each transcript",
            variable=self.generate_copilot_summary,
        )
        summary_checkbox.pack(anchor="w")
        summary_info_label = ttk.Label(
            frame,
            text="When enabled, the meeting title, speaker names, and bounded transcript text are sent to the selected provider. Review optional YAML excerpts before sending. Audio and voice profiles stay local.",
            wraplength=560,
        )
        summary_info_label.pack(anchor="w", pady=(6, 10))
        provider_label = ttk.Label(frame, text="AI provider")
        provider_label.pack(anchor="w")
        provider_labels = {GITHUB_COPILOT_PROVIDER: "GitHub Copilot", CHATGPT_PROVIDER: "OpenAI ChatGPT subscription"}
        provider_display_var = tk.StringVar(value=provider_labels.get(self.summary_provider_var.get(), "GitHub Copilot"))
        self.copilot_provider_combo = ttk.Combobox(frame, textvariable=provider_display_var, values=tuple(provider_labels.values()), state="readonly", width=42)
        self.copilot_provider_combo.pack(fill="x", pady=(2, 8))
        self.copilot_provider_combo.bind("<<ComboboxSelected>>", lambda _event: self._select_summary_provider(provider_display_var.get()))
        github_account_label = ttk.Label(frame, text="GitHub account")
        github_account_label.pack(anchor="w")
        github_account_row = ttk.Frame(frame)
        github_account_row.pack(fill="x", pady=(2, 8))
        self.copilot_account_combo = ttk.Combobox(
            github_account_row,
            textvariable=self.copilot_account_display_var,
            values=tuple(self.copilot_account_ids_by_label) or ("Refresh accounts to choose a GitHub account",),
            state="readonly",
            width=42,
        )
        self.copilot_account_combo.pack(side="left", fill="x", expand=True)
        self.copilot_account_combo.bind("<<ComboboxSelected>>", self._select_github_account)
        self.copilot_account_scan_button = ttk.Button(
            github_account_row,
            text="Refresh accounts",
            command=lambda: self._scan_github_accounts(dialog),
        )
        self.copilot_account_scan_button.pack(side="left", padx=(8, 0))
        model_label = ttk.Label(frame, text="Model (Alt+M)")
        model_label.pack(anchor="w")
        model_row = ttk.Frame(frame); model_row.pack(fill="x", pady=(2, 4))
        self.copilot_model_combo = ttk.Combobox(
            model_row,
            textvariable=self.copilot_model_display_var,
            values=(self.copilot_model_display_var.get(),),
            state="readonly",
            width=42,
        )
        self.copilot_model_combo.pack(side="left", fill="x", expand=True)
        self.copilot_model_combo.bind("<<ComboboxSelected>>", self._select_copilot_model)
        self.copilot_scan_button = ttk.Button(
            model_row,
            text="Refresh available models",
            command=lambda: self._scan_copilot_models(dialog),
        )
        self.copilot_scan_button.pack(side="left", padx=(8, 0))
        self.copilot_connect_button = ttk.Button(
            frame,
            text="Sign in with ChatGPT subscription",
            command=lambda: self._connect_chatgpt(dialog),
        )
        self.copilot_connect_button.pack(anchor="w", pady=(2, 6))
        provider_info_label = ttk.Label(
            frame,
            text="GitHub accounts come from the GitHub CLI (`gh auth status`), not directly from VS Code sign-ins. Sign in each account with `gh auth login` before refreshing. Refresh sends no transcript. ChatGPT uses eligible ChatGPT subscription access after browser sign-in; no OpenAI API key is needed.",
            wraplength=560,
        )
        provider_info_label.pack(anchor="w", pady=(0, 10))
        project_label = ttk.Label(frame, text="Weekly-report projects and aliases")
        project_label.pack(anchor="w")
        project_entry = ttk.Entry(frame, textvariable=self.summary_project_context_var, width=72, takefocus=True)
        project_entry.pack(fill="x", pady=(2, 8))
        copilot_controls = ttk.Frame(frame); copilot_controls.pack(fill="x")
        self.copilot_test_button = ttk.Button(
            copilot_controls,
            text="Test selected model",
            command=lambda: self._test_copilot_connection(dialog),
        )
        self.copilot_test_button.pack(side="left")
        self.copilot_status_label = ttk.Label(copilot_controls, textvariable=self.copilot_status_var, wraplength=390, takefocus=True)
        self.copilot_status_label.pack(side="left", padx=(8, 0))

        def close_dialog():
            self.copilot_validation_token += 1
            if self.copilot_request_client is not None:
                self.copilot_request_client.cancel()
                self.copilot_request_client = None
            self.copilot_test_button = None
            self.copilot_scan_button = None
            self.copilot_model_combo = None
            self.copilot_provider_combo = None
            self.copilot_connect_button = None
            self.copilot_account_combo = None
            self.copilot_account_scan_button = None
            self.github_account_scan_token += 1
            self.copilot_status_label = None
            self.copilot_dialog = None
            self._ai_summary_dependent_controls = []
            try: dialog.grab_release()
            except tk.TclError: pass
            dialog.destroy()
            try: parent.grab_set(); return_focus.focus_set()
            except tk.TclError: pass

        close_button = ttk.Button(frame, text="Close", command=close_dialog)
        close_button.pack(anchor="e", pady=(14, 0))
        self._ai_summary_dependent_controls = [
            summary_checkbox,
            summary_info_label,
            provider_label,
            github_account_label,
            self.copilot_provider_combo,
            self.copilot_account_combo,
            self.copilot_account_scan_button,
            self.copilot_model_combo,
            self.copilot_scan_button,
            model_label,
            self.copilot_connect_button,
            provider_info_label,
            project_label,
            project_entry,
            self.copilot_test_button,
            self.copilot_status_label,
        ]
        dialog.protocol("WM_DELETE_WINDOW", close_dialog)
        dialog.bind("<Escape>", lambda _event: close_dialog())
        dialog.bind("<Alt-m>", lambda _event: self.copilot_model_combo.focus_set())
        dialog.bind("<Alt-w>", lambda _event: project_entry.focus_set())
        dialog.grab_set()
        dialog.after_idle(master_checkbox.focus_set)
        self._update_summary_provider_controls()
        if self._ai_summary_features_are_enabled():
            dialog.after_idle(lambda: self._scan_github_accounts(dialog, silent=True))

    def _ai_summary_features_are_enabled(self):
        variable = getattr(self, "ai_summary_features_enabled", None)
        return bool(variable.get()) if variable is not None else True

    def _set_ai_summary_features_enabled(self):
        if not self._ai_summary_features_are_enabled():
            self.generate_copilot_summary.set(False)
            self.copilot_validation_token += 1
            self.github_account_scan_token += 1
            if self.copilot_request_client is not None:
                self.copilot_request_client.cancel()
                self.copilot_request_client = None
        self._update_summary_provider_controls()
        self._save_preferences()

    def _set_copilot_status(self, message, *, focus=False):
        self.copilot_status_var.set(message)
        label = getattr(self, "copilot_status_label", None)
        if focus and label is not None:
            try:
                if label.winfo_exists():
                    label.focus_set()
            except tk.TclError:
                pass

    def _announce_copilot_status(self, message):
        setter = getattr(self, "_set_copilot_status", None)
        setter(message) if setter is not None else self.copilot_status_var.set(message)

    def _select_summary_provider(self, label):
        if not self._ai_summary_features_are_enabled():
            return
        provider = CHATGPT_PROVIDER if label == "OpenAI ChatGPT subscription" else GITHUB_COPILOT_PROVIDER
        self.summary_model_ids[self.summary_provider_var.get()] = self.copilot_model_var.get().strip()
        self.summary_provider_var.set(provider)
        model_id = self.summary_model_ids.get(provider, MODEL_ID if provider == GITHUB_COPILOT_PROVIDER else DEFAULT_MODEL_ID)
        self.copilot_model_var.set(model_id)
        self.copilot_model_display_var.set(MODEL_NAME if provider == GITHUB_COPILOT_PROVIDER and model_id == MODEL_ID else model_id)
        self.copilot_model_ids_by_label = {self.copilot_model_display_var.get(): model_id}
        self._set_copilot_status(f"Selected {('OpenAI ChatGPT subscription' if provider == CHATGPT_PROVIDER else 'GitHub Copilot')}. Use Refresh available models to load models available to this account.")
        self._update_summary_provider_controls()

    def _update_summary_provider_controls(self):
        if not self._ai_summary_features_are_enabled():
            for control in getattr(self, "_ai_summary_dependent_controls", ()):
                try:
                    control.configure(state="disabled")
                except tk.TclError:
                    pass
            return
        for control in getattr(self, "_ai_summary_dependent_controls", ()):
            try:
                state = "readonly" if control in (self.copilot_provider_combo, self.copilot_model_combo) else "normal"
                control.configure(state=state)
            except tk.TclError:
                pass
        github_selected = self.summary_provider_var.get() == GITHUB_COPILOT_PROVIDER
        if self.copilot_connect_button is not None:
            self.copilot_connect_button.configure(state="normal" if not github_selected else "disabled")
        if self.copilot_account_combo is not None:
            self.copilot_account_combo.configure(state="readonly" if github_selected else "disabled")
        if self.copilot_account_scan_button is not None:
            self.copilot_account_scan_button.configure(state="normal" if github_selected else "disabled")

    def _select_github_account(self, _event=None):
        label = self.copilot_account_display_var.get()
        login = self.copilot_account_ids_by_label.get(label)
        if not login:
            return
        self.summary_github_account_var.set(login)
        self._set_copilot_status(
            f"Selected GitHub account: {label}. Use Scan available models to verify its Copilot access."
        )

    def _scan_github_accounts(self, owner, *, silent=False):
        if not self._ai_summary_features_are_enabled() or self.copilot_account_scan_button is None or self.summary_provider_var.get() != GITHUB_COPILOT_PROVIDER:
            return
        self.github_account_scan_token += 1
        token = self.github_account_scan_token
        self.copilot_account_scan_button.configure(state="disabled")
        if not silent:
            self._set_copilot_status("Checking GitHub CLI accounts available for Copilot...", focus=True)

        def worker():
            try:
                accounts = list_github_accounts()
                result = (True, accounts, f"Found {len(accounts)} signed-in GitHub CLI account(s).")
            except Exception as exc:
                result = (False, [], str(exc))
            self.events.put(("github_accounts", (token, owner, result, silent)))

        threading.Thread(target=worker, daemon=True).start()

    def _finish_github_account_scan(self, payload):
        token, owner, result, silent = payload
        if token != self.github_account_scan_token:
            return
        try:
            if not owner.winfo_exists() or owner is not self.copilot_dialog:
                return
        except tk.TclError:
            return
        success, accounts, message = result
        if self.copilot_account_scan_button is not None:
            try:
                if self.copilot_account_scan_button.winfo_exists():
                    self.copilot_account_scan_button.configure(state="normal")
            except tk.TclError:
                self.copilot_account_scan_button = None
        if success and self.copilot_account_combo is not None:
            self.github_accounts = accounts
            self.copilot_account_ids_by_label = {account.display_name: account.login for account in accounts}
            labels = tuple(self.copilot_account_ids_by_label)
            self.copilot_account_combo.configure(values=labels)
            selected_login = self.summary_github_account_var.get().strip()
            selected = next((account for account in accounts if account.login == selected_login), None)
            selected = selected or next((account for account in accounts if account.active), None) or accounts[0]
            self.summary_github_account_var.set(selected.login)
            self.copilot_account_display_var.set(selected.display_name)
            message = f"{message} Selected: {selected.display_name}."
        self._set_copilot_status(message)
        if not success and not silent:
            messagebox.showwarning(self._window_title("Could not scan GitHub accounts"), message, parent=owner)

    def _select_copilot_model(self, _event=None):
        label = self.copilot_model_display_var.get()
        model_id = self.copilot_model_ids_by_label.get(label, label)
        self.copilot_model_var.set(model_id)
        model_ids = getattr(self, "summary_model_ids", None)
        if model_ids is not None:
            provider_variable = getattr(self, "summary_provider_var", None)
            model_ids[provider_variable.get() if provider_variable is not None else GITHUB_COPILOT_PROVIDER] = model_id
        provider_variable = getattr(self, "summary_provider_var", None)
        provider_name = "ChatGPT" if provider_variable is not None and provider_variable.get() == CHATGPT_PROVIDER else "GitHub Copilot"
        message = f"Selected {provider_name} model: {label}. Use Test selected model to verify access."
        setter = getattr(self, "_set_copilot_status", None)
        setter(message) if setter is not None else self.copilot_status_var.set(message)

    def _summary_client(self, model_id, provider=GITHUB_COPILOT_PROVIDER):
        if not self._ai_summary_features_are_enabled():
            raise RuntimeError("AI summary features are disabled in Setup.")
        if provider == CHATGPT_PROVIDER:
            return ChatGPTSummaryClient(access_token=self.chatgpt_authenticator.access_token(), model_id=model_id)
        account_variable = getattr(self, "summary_github_account_var", None)
        account = account_variable.get().strip() if account_variable is not None else ""
        token = github_token_for_account(account) if account else None
        return CopilotSummaryClient(model_id=model_id, github_token=token, github_account=account)

    def _connect_chatgpt(self, owner):
        if not self._ai_summary_features_are_enabled():
            return
        if self.copilot_request_client is not None:
            self.copilot_request_client.cancel()
        self.copilot_validation_token += 1
        token = self.copilot_validation_token
        self._set_copilot_status("Opening the browser to connect your ChatGPT account...", focus=True)
        if self.copilot_connect_button is not None:
            self.copilot_connect_button.configure(state="disabled")

        def worker():
            try:
                account = self.chatgpt_authenticator.sign_in()
                result = (True, f"ChatGPT connected as {account.email}. Scan available models to continue.")
            except Exception as exc:
                result = (False, str(exc))
            self.events.put(("chatgpt_connection", (token, owner, result)))

        threading.Thread(target=worker, daemon=True).start()

    def _finish_chatgpt_connection(self, payload):
        token, owner, result = payload
        if token != self.copilot_validation_token:
            return
        try:
            if not owner.winfo_exists() or owner is not self.copilot_dialog:
                return
        except tk.TclError:
            return
        success, message = result
        announcer = getattr(self, "_announce_copilot_status", None)
        announcer(message) if announcer is not None else self.copilot_status_var.set(message)
        self._update_summary_provider_controls()
        if self.copilot_connect_button is not None:
            self.copilot_connect_button.configure(state="normal")
            self.copilot_connect_button.focus_set()
        show = messagebox.showinfo if success else messagebox.showwarning
        show(self._window_title("ChatGPT connected" if success else "ChatGPT connection failed"), message, parent=owner)

    def _scan_copilot_models(self, owner):
        if not self._ai_summary_features_are_enabled() or self.copilot_scan_button is None:
            return
        if self.copilot_request_client is not None:
            self.copilot_request_client.cancel()
        self.copilot_validation_token += 1
        token = self.copilot_validation_token
        provider = self.summary_provider_var.get()
        model_id = self.copilot_model_var.get().strip() or (MODEL_ID if provider == GITHUB_COPILOT_PROVIDER else DEFAULT_MODEL_ID)
        try:
            client = self._summary_client(model_id=model_id, provider=provider)
        except Exception as exc:
            self._set_copilot_status(str(exc))
            return
        self.copilot_request_client = client
        self.copilot_scan_button.configure(state="disabled")
        if self.copilot_test_button is not None:
            self.copilot_test_button.configure(state="disabled")
        provider_name = "ChatGPT" if provider == CHATGPT_PROVIDER else "GitHub Copilot"
        self._set_copilot_status(f"Scanning models available to the signed-in {provider_name} account...", focus=True)

        def worker():
            try:
                models = client.list_available_models()
                result = (True, models, f"Found {len(models)} available {provider_name} model(s).")
            except Exception as exc:
                result = (False, [], str(exc))
            self.events.put(("copilot_models", (token, owner, result)))

        threading.Thread(target=worker, daemon=True).start()

    def _finish_copilot_model_scan(self, payload):
        token, owner, result = payload
        if token != self.copilot_validation_token:
            return
        try:
            if not owner.winfo_exists() or owner is not self.copilot_dialog:
                return
        except tk.TclError:
            return
        success, models, message = result
        self.copilot_request_client = None
        for button in (self.copilot_scan_button, self.copilot_test_button):
            if button is not None:
                try:
                    if button.winfo_exists():
                        button.configure(state="normal")
                except tk.TclError:
                    pass
        combo = self.copilot_model_combo
        if success and combo is not None:
            model_ids = tuple(model.id for model in models)
            selected = self.copilot_model_var.get()
            if selected not in model_ids:
                selected = MODEL_ID if MODEL_ID in model_ids else model_ids[0]
            labels = tuple(model.display_name for model in models)
            self.copilot_model_ids_by_label = {model.display_name: model.id for model in models}
            combo.configure(values=labels)
            self.copilot_model_var.set(selected)
            model_ids = getattr(self, "summary_model_ids", None)
            if model_ids is not None:
                provider_variable = getattr(self, "summary_provider_var", None)
                model_ids[provider_variable.get() if provider_variable is not None else GITHUB_COPILOT_PROVIDER] = selected
            selected_model = next(model for model in models if model.id == selected)
            self.copilot_model_display_var.set(selected_model.display_name)
            message = f"{message} Selected: {selected_model.display_name}."
        announcer = getattr(self, "_announce_copilot_status", None)
        announcer(message) if announcer is not None else self.copilot_status_var.set(message)
        provider_variable = getattr(self, "summary_provider_var", None)
        provider_name = "ChatGPT" if provider_variable is not None and provider_variable.get() == CHATGPT_PROVIDER else "GitHub Copilot"
        title = f"{provider_name} models found" if success else f"Could not scan {provider_name} models"
        show = messagebox.showinfo if success else messagebox.showwarning
        show(self._window_title(title), message, parent=owner)

    def _test_copilot_connection(self, owner):
        if not self._ai_summary_features_are_enabled():
            return
        button = self.copilot_test_button
        if button is None:
            return
        if self.copilot_request_client is not None:
            self.copilot_request_client.cancel()
        self.copilot_validation_token += 1
        token = self.copilot_validation_token
        button.configure(state="disabled")
        if self.copilot_scan_button is not None:
            self.copilot_scan_button.configure(state="disabled")
        provider = self.summary_provider_var.get()
        selected_model = self.copilot_model_var.get().strip() or (MODEL_ID if provider == GITHUB_COPILOT_PROVIDER else DEFAULT_MODEL_ID)
        try:
            client = self._summary_client(model_id=selected_model, provider=provider)
        except Exception as exc:
            button.configure(state="normal")
            if self.copilot_scan_button is not None:
                self.copilot_scan_button.configure(state="normal")
            self._set_copilot_status(str(exc))
            return
        self.copilot_request_client = client
        provider_name = "ChatGPT" if provider == CHATGPT_PROVIDER else "GitHub Copilot"
        self._set_copilot_status(f"Checking {provider_name} sign-in and availability for '{selected_model}'...", focus=True)

        def worker():
            result = client.validate_connection()
            self.events.put(("copilot_validation", (token, owner, result)))

        threading.Thread(target=worker, daemon=True).start()

    def _finish_copilot_validation(self, payload):
        token, owner, result = payload
        if token != self.copilot_validation_token:
            return
        try:
            if not owner.winfo_exists() or owner is not self.copilot_dialog:
                return
        except tk.TclError:
            return
        success, message = result
        self.copilot_request_client = None
        announcer = getattr(self, "_announce_copilot_status", None)
        announcer(message) if announcer is not None else self.copilot_status_var.set(message)
        button = self.copilot_test_button
        if button is not None:
            try:
                if button.winfo_exists():
                    button.configure(state="normal")
            except tk.TclError:
                self.copilot_test_button = None
        scan_button = self.copilot_scan_button
        if scan_button is not None:
            try:
                if scan_button.winfo_exists():
                    scan_button.configure(state="normal")
            except tk.TclError:
                self.copilot_scan_button = None
        provider_variable = getattr(self, "summary_provider_var", None)
        provider_name = "ChatGPT" if provider_variable is not None and provider_variable.get() == CHATGPT_PROVIDER else "GitHub Copilot"
        title = f"{provider_name} ready" if success else f"{provider_name} unavailable"
        show = messagebox.showinfo if success else messagebox.showwarning
        show(self._window_title(title), message, parent=owner)

    def _save_live_recording_settings(self, parent=None):
        folder = self.live_recording_folder_var.get().strip()
        if not folder:
            messagebox.showerror(
                self._window_title("Live recording folder required"),
                "Choose a folder for live recordings in Setup.",
                parent=parent or self,
            )
            return False
        try:
            self.live_recording_settings.set(folder)
        except (OSError, RuntimeError, ValueError) as exc:
            messagebox.showerror(
                self._window_title("Could not save live recording folder"),
                str(exc),
                parent=parent or self,
            )
            return False
        return True
    def _show_history(self):
        dialog = tk.Toplevel(self); dialog.title(self._window_title("Transcription history")); dialog.transient(self); dialog.geometry("1200x560"); dialog.minsize(800, 360)
        frame = ttk.Frame(dialog, padding=12); frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Completed and previous transcription attempts are stored locally on this PC.", wraplength=1100).pack(anchor="w", pady=(0, 8))
        columns = ("name", "status", "updated", "original", "media", "transcript")
        table = ttk.Treeview(frame, columns=columns, show="headings")
        headings = {"name": "File name", "status": "Status", "updated": "Updated", "original": "Original path", "media": "Final media path", "transcript": "Transcript path"}
        widths = {"name": 280, "status": 100, "updated": 185, "original": 360, "media": 360, "transcript": 360}
        for column in columns:
            table.heading(column, text=headings[column]); table.column(column, width=widths[column], anchor="w")
        y_scrollbar = ttk.Scrollbar(frame, orient="vertical", command=table.yview); x_scrollbar = ttk.Scrollbar(frame, orient="horizontal", command=table.xview); table.configure(yscrollcommand=y_scrollbar.set, xscrollcommand=x_scrollbar.set); table.pack(side="top", fill="both", expand=True); y_scrollbar.pack(side="right", fill="y"); x_scrollbar.pack(side="bottom", fill="x")
        records = sorted(RecordingHistory().records, key=lambda item: item.get("updated_at", ""), reverse=True)
        for record in records:
            original = record.get("original_path", "")
            table.insert("", "end", values=(Path(original).name if original else "(unknown)", record.get("status", ""), record.get("updated_at", ""), original, record.get("final_path", ""), record.get("output_path", "")))
        if not records:
            ttk.Label(frame, text="No transcription history yet.").pack(anchor="w", pady=8)
        selected_path = tk.StringVar(value="Select a row to see its full paths.")
        ttk.Label(dialog, textvariable=selected_path, anchor="w").pack(fill="x", padx=12, pady=(8, 4))
        def selected_record():
            selection = table.selection()
            if not selection:
                return None
            return records[table.index(selection[0])]
        def show_selection(_event=None):
            record = selected_record()
            if record:
                selected_path.set(f"Original: {record.get('original_path', '')}   |   Transcript: {record.get('output_path', '')}")
        def open_selected_transcript():
            record = selected_record(); path = Path(record.get("output_path", "")) if record else None
            if path and path.is_file():
                self._open_output(path)
            elif record:
                messagebox.showinfo(self._window_title("Transcript unavailable"), "The transcript file is no longer at the recorded location.")
        def open_selected_folder():
            record = selected_record(); path = Path(record.get("output_path", "")) if record else None
            if path and path.parent.is_dir():
                os.startfile(str(path.parent))
        def unignore_selected():
            record = selected_record()
            if not record or record.get("status") not in {"ignored", "pending"}:
                return messagebox.showinfo(self._window_title("Restore recording"), "Select an ignored or pending recording first.", parent=dialog)
            source = Path(record.get("original_path", ""))
            if not source.is_file():
                return messagebox.showinfo(self._window_title("Recording unavailable"), f"The original recording is not available:\n\n{source}", parent=dialog)
            RecordingHistory().update(source, "retry")
            self._write_log(f"Restored recording to scan queue: {source.name}")
            dialog.destroy()
            messagebox.showinfo(self._window_title("Recording restored"), f"{source.name} will be considered on the next scheduled scan.", parent=self)
        table.bind("<<TreeviewSelect>>", show_selection)
        buttons = ttk.Frame(dialog); buttons.pack(fill="x", padx=12, pady=(0, 10)); ttk.Button(buttons, text="Open transcript", command=open_selected_transcript).pack(side="left"); ttk.Button(buttons, text="Open folder", command=open_selected_folder).pack(side="left", padx=6); ttk.Button(buttons, text="Unignore / requeue", command=unignore_selected).pack(side="left", padx=6); ttk.Button(buttons, text="Close", command=dialog.destroy).pack(side="right")
    def _browse_input(self):
        initialdir = Path.home()
        for folder in (self.live_recording_settings.folder, self.recording_settings.folder):
            if folder:
                candidate = Path(folder).expanduser()
                if candidate.is_dir():
                    initialdir = candidate
                    break
        path = filedialog.askopenfilename(title=self._window_title("Choose input file"), initialdir=str(initialdir), filetypes=[("Media", " ".join(f"*{x}" for x in SUPPORTED_EXTENSIONS)), ("All files", "*.*")])
        if path: self.input_var.set(path); p = Path(path); self.folder_var.set(str(p.parent)); self.filename_var.set(sanitize_output_filename(p.stem + ".md")); self.transcribe_button.configure(state="normal")
    def _validate_saved_recording_folder(self):
        configured = Path(self.recording_settings.folder).expanduser() if self.recording_settings.folder else None
        if configured and configured.is_dir():
            return
        self._ask_for_recording_folder(configured)
    def _startup(self, initial_input, auto_start, prompt_recording_folder, recording_folder):
        if recording_folder:
            self.recording_settings.set(recording_folder)
        configured = Path(self.recording_settings.folder).expanduser() if self.recording_settings.folder else None
        if prompt_recording_folder or configured is None or not configured.is_dir():
            self._ask_for_recording_folder(configured)
        if initial_input:
            source = Path(initial_input)
            if source.is_file():
                self.input_var.set(str(source)); self.folder_var.set(str(source.parent)); self.filename_var.set(sanitize_output_filename(source.stem + ".md")); self.transcribe_button.configure(state="normal")
                if auto_start:
                    self.after(250, lambda: self._show_scheduled_choice(source))
    def _show_scheduled_choice(self, source: Path):
        dialog = tk.Toplevel(self); dialog.title(self._window_title("New recording found")); dialog.transient(self); dialog.grab_set(); dialog.resizable(False, False)
        frame = ttk.Frame(dialog, padding=14); frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="A new recording was found by the scheduled scan.", font=("TkDefaultFont", 10, "bold")).pack(anchor="w")
        ttk.Label(frame, text=str(source), wraplength=620).pack(anchor="w", pady=(8, 12))
        ttk.Label(frame, text="Choose what to do with this recording. Ignore keeps the audio and removes it from the scan queue. You can restore it later from Setup > View history.", wraplength=620).pack(anchor="w")
        ttk.Label(frame, text="Meeting (optional)").pack(anchor="w", pady=(12, 2))
        meeting_var = tk.StringVar(value=NO_MEETING_SELECTION)
        meeting_combo = ttk.Combobox(frame, textvariable=meeting_var, values=[NO_MEETING_SELECTION], state="readonly", width=72)
        meeting_combo.pack(fill="x")
        meeting_status = tk.StringVar(value="Loading Outlook meetings for this recording date...")
        ttk.Label(frame, textvariable=meeting_status, wraplength=620).pack(anchor="w", pady=(2, 8))
        ttk.Label(frame, text="Maximum expected speakers (soft limit, optional)").pack(anchor="w")
        speaker_limit_var = tk.StringVar()
        ttk.Entry(frame, textvariable=speaker_limit_var, width=8).pack(anchor="w", pady=(2, 0))
        ttk.Label(
            frame,
            text="Extra distinct voices stay available for review; the limit never merges or deletes them.",
            wraplength=620,
        ).pack(anchor="w", pady=(2, 0))
        self._scheduled_meeting_dialog = dialog
        self._scheduled_meeting_combo = meeting_combo
        self._scheduled_meeting_var = meeting_var
        self._scheduled_meeting_status = meeting_status
        self._scheduled_speaker_limit_var = speaker_limit_var
        self._scheduled_meeting_user_selected = False
        self._scheduled_meetings = []

        def selected_meeting():
            return next((meeting for meeting in self._scheduled_meetings if meeting.display == meeting_var.get()), None)

        def update_limit(_event=None):
            self._scheduled_meeting_user_selected = True
            meeting = selected_meeting()
            speaker_limit_var.set(str(len(meeting.possible_speakers)) if meeting and meeting.possible_speakers else "")

        meeting_combo.bind("<<ComboboxSelected>>", update_limit)

        def close():
            dialog.grab_release(); dialog.destroy()
            if self._scheduled_meeting_dialog is dialog:
                self._scheduled_meeting_dialog = None
                self._scheduled_meeting_combo = None
                self._scheduled_meeting_var = None
                self._scheduled_meeting_status = None
                self._scheduled_speaker_limit_var = None
                self._scheduled_meeting_user_selected = False
                self._scheduled_meetings = []

        def transcribe():
            meeting = selected_meeting()
            try:
                max_speakers = self._parse_speaker_limit(speaker_limit_var.get())
            except ValueError as exc:
                return messagebox.showerror(self._window_title("Invalid speaker limit"), str(exc), parent=dialog)
            if meeting is not None:
                try:
                    self._reconcile_outlook_names(meeting, dialog)
                except (OSError, ValueError, TypeError) as exc:
                    return messagebox.showerror(self._window_title("Could not save speaker-name decision"), str(exc), parent=dialog)
                self._apply_meeting_output(meeting)
            close()
            self._start(
                meeting_override=meeting,
                use_meeting_override=True,
                max_speakers=max_speakers,
            )

        def ignore():
            RecordingHistory().update(source, "ignored")
            self._write_log(f"Ignored recording: {source.name}")
            close(); self._new_transcription()
        def delete():
            if not messagebox.askyesno(self._window_title("Delete recording?"), f"Delete this recording permanently from the recording folder?\n\n{source}", parent=dialog):
                return
            try:
                source.unlink()
                RecordingHistory().update(source, "deleted")
                self._write_log(f"Deleted recording: {source.name}")
                close(); self._new_transcription()
            except OSError as exc:
                messagebox.showerror(self._window_title("Could not delete recording"), str(exc), parent=dialog)
        buttons = ttk.Frame(frame); buttons.pack(fill="x", pady=(16, 0))
        ttk.Button(buttons, text="Transcribe", command=transcribe).pack(side="left")
        ttk.Button(buttons, text="Ignore", command=ignore).pack(side="left", padx=8)
        ttk.Button(buttons, text="Delete", command=delete).pack(side="left")
        ttk.Button(buttons, text="Cancel", command=close).pack(side="right")
        dialog.protocol("WM_DELETE_WINDOW", close)
        recording_time = self._recording_datetime(source)
        self._load_scheduled_meetings(dialog, recording_time)

    @staticmethod
    def _recording_datetime(source: Path):
        match = re.search(r"(?<!\d)(\d{8})[_-](\d{6})(?!\d)", source.stem)
        if match:
            try:
                return datetime.strptime("".join(match.groups()), "%Y%m%d%H%M%S")
            except ValueError:
                pass
        try:
            return datetime.fromtimestamp(source.stat().st_mtime)
        except OSError:
            return datetime.now()

    @staticmethod
    def _parse_speaker_limit(value):
        clean = str(value).strip()
        if not clean:
            return None
        if not clean.isdecimal() or int(clean) < 1:
            raise ValueError("Enter a positive whole number, or leave the field empty for no limit.")
        return int(clean)

    def _load_scheduled_meetings(self, dialog, recording_time):
        def work():
            try:
                meetings = meetings_on(recording_time)
            except Exception as exc:
                self.events.put(("scheduled_meeting_error", (dialog, str(exc))))
            else:
                self.events.put(("scheduled_meetings", (dialog, meetings)))

        threading.Thread(target=work, daemon=True).start()

    def _set_scheduled_meetings(self, dialog, meetings):
        if dialog is not self._scheduled_meeting_dialog or self._scheduled_meeting_combo is None:
            return
        try:
            if not dialog.winfo_exists():
                return
        except tk.TclError:
            return
        self._scheduled_meetings = meetings
        values = [NO_MEETING_SELECTION, *(meeting.display for meeting in meetings)]
        self._scheduled_meeting_combo.configure(values=values)
        preferred = self._matching_scheduled_meeting(
            meetings, self.selected_outlook_meeting
        )
        selected = None
        if self._scheduled_meeting_user_selected:
            selected = next(
                (
                    meeting
                    for meeting in meetings
                    if meeting.display == self._scheduled_meeting_var.get()
                ),
                None,
            )
        else:
            selected = preferred
            self._scheduled_meeting_var.set(
                selected.display if selected else NO_MEETING_SELECTION
            )
        if self._scheduled_speaker_limit_var is not None:
            self._scheduled_speaker_limit_var.set(
                str(len(selected.possible_speakers))
                if selected and selected.possible_speakers
                else ""
            )
        if self._scheduled_meeting_status is not None:
            status = (
                f"{len(meetings)} Outlook meeting(s) found for the recording date."
                if meetings
                else "No Outlook meetings found for the recording date. You can still transcribe without one."
            )
            if self.selected_outlook_meeting and not self._scheduled_meeting_user_selected:
                if preferred:
                    status += " The meeting selected in the main window was carried over."
                else:
                    status += " The main-window selection is not on this recording date; choose a meeting here if needed."
            self._scheduled_meeting_status.set(status)

    @staticmethod
    def _matching_scheduled_meeting(
        meetings: list[OutlookMeeting], preferred: OutlookMeeting | None
    ) -> OutlookMeeting | None:
        if preferred is None:
            return None
        exact = next((meeting for meeting in meetings if meeting == preferred), None)
        if exact is not None:
            return exact
        preferred_subject = " ".join(preferred.subject.split()).casefold()
        return next(
            (
                meeting
                for meeting in meetings
                if meeting.start == preferred.start
                and " ".join(meeting.subject.split()).casefold() == preferred_subject
            ),
            None,
        )

    def _set_scheduled_meeting_error(self, dialog, error):
        if dialog is not self._scheduled_meeting_dialog or self._scheduled_meeting_combo is None:
            return
        try:
            if not dialog.winfo_exists():
                return
        except tk.TclError:
            return
        self._scheduled_meetings = []
        self._scheduled_meeting_combo.configure(values=[NO_MEETING_SELECTION])
        if self._scheduled_meeting_var is not None:
            self._scheduled_meeting_var.set(NO_MEETING_SELECTION)
        if self._scheduled_speaker_limit_var is not None:
            self._scheduled_speaker_limit_var.set("")
        if self._scheduled_meeting_status is not None:
            self._scheduled_meeting_status.set(
                f"Could not load Outlook meetings: {error}. You can still transcribe without one."
            )
        self._write_log(f"Could not read Outlook meetings for the recording date: {error}")
    def _ask_for_recording_folder(self, missing: Path | None):
        message = "TranscriptForge could not find the saved recording folder.\n\n"
        if missing:
            message += f"Saved location:\n{missing}\n\n"
        message += "Choose the recording folder for this computer."
        messagebox.showinfo(self._window_title("Recording folder required"), message)
        selected = filedialog.askdirectory(title=self._window_title("Choose recording folder"), mustexist=True)
        if selected:
            self.recording_settings.set(selected)
            self._write_log(f"Recording folder set to: {selected}")
        else:
            self._write_log("No recording folder selected. Use Browse when choosing an input file.")
    def _browse_folder(self):
        path = filedialog.askdirectory(title=self._window_title("Choose output folder"))
        if path:
            self.folder_var.set(path)
            self._choose_summary(force=True)

    def _toggle_live_recording(self):
        if self.live_recorder is not None:
            self._stop_live_recording()
        else:
            self._start_live_recording()

    def _select_capture_area(self):
        self.withdraw()
        try:
            area = select_area(self)
        except (OSError, RuntimeError, tk.TclError) as exc:
            self._write_log(f"Could not select screenshot area: {exc}")
            return
        finally:
            self.deiconify()
        if area is not None:
            self.capture_area = area
            self.area_label.configure(text=f"{area.width} × {area.height} pixels • Fixed area • Select again to redraw")
            self._update_screenshot_controls()

    def _update_screenshot_controls(self):
        if not hasattr(self, "take_screenshot_button"):
            return
        state = getattr(self, "_live_recording_state", "idle")
        busy = getattr(self, "awaiting_transcription", False) or getattr(self, "_pending_live_transcription", False)
        controller_thread = getattr(getattr(self, "controller", None), "thread", None)
        busy = busy or (controller_thread is not None and controller_thread.is_alive())
        capture_active = state in {"recording", "paused"}
        self.area_button.configure(state="normal" if not busy and (capture_active or state == "idle") else "disabled")
        selected = self.capture_area is not None
        self.take_screenshot_button.configure(state="normal" if capture_active and selected and not busy else "disabled")

    def _take_meeting_screenshot(self):
        recorder = self.live_recorder
        if recorder is None or self._live_recording_state not in {"recording", "paused"}:
            return
        if self.capture_area is None:
            return
        self._screenshot_counter += 1
        path = recorder.output_path
        if path is None:
            return
        folder = path.with_name(f"{path.stem}_screenshots")
        image_path = folder / f"screenshot-{self._screenshot_counter:03d}.png"
        self._pending_screenshot = (self.capture_area, image_path, recorder)
        self.take_screenshot_button.configure(state="disabled")
        self.withdraw()
        self.after(350, self._capture_pending_screenshot)

    def _capture_pending_screenshot(self):
        area, image_path, recorder = self._pending_screenshot
        seconds = recorder.recorded_seconds
        image_path = image_path.with_name(
            f"{image_path.stem}-{format_timestamp(seconds).replace(':', '-')}.png"
        )
        error = None
        try:
            width, height = capture_display(area, image_path)
        except (OSError, RuntimeError, ValueError) as exc:
            error = exc
            self._screenshot_counter -= 1
        finally:
            self.deiconify()
            self._pending_screenshot = None
            self._update_screenshot_controls()
        if error is not None:
            messagebox.showerror(self._window_title("Screenshot failed"), str(error), parent=self)
            self.after_idle(self.take_screenshot_button.focus_set)
            return
        self._screenshots_for_recording.append((image_path, seconds))
        message = f"Captured selected area at {format_timestamp(seconds)} ({width} x {height})."
        self.status_var.set(message)
        self._write_log(message)
        self._screenshot_announcement_token += 1
        token = self._screenshot_announcement_token
        self.take_screenshot_button.configure(text=f"Take picture (captured {format_timestamp(seconds)})")
        self.after_idle(self.take_screenshot_button.focus_set)
        self.after(5000, lambda: self._restore_screenshot_button_label(token))

    def _restore_screenshot_button_label(self, token):
        if token == self._screenshot_announcement_token:
            self.take_screenshot_button.configure(text="Take picture")

    def _set_live_recording_state(self, state):
        self._live_recording_state = state
        presentations = {
            "idle": ("NOT RECORDING", "#5f6368", "white"),
            "starting": ("STARTING RECORDING", "#1565c0", "white"),
            "recording": ("RECORDING", "#b00020", "white"),
            "paused": ("PAUSED - AUDIO NOT SAVED", "#f9a825", "black"),
            "finalizing": ("FINALIZING RECORDING", "#1565c0", "white"),
            "discarding": ("DISCARDING RECORDING", "#5f6368", "white"),
            "saving": ("SAVING RECORDING", "#1565c0", "white"),
        }
        text, background, foreground = presentations[state]
        self.recording_state_var.set(text)
        self.recording_state_label.configure(bg=background, fg=foreground)
        self.pause_button.configure(
            text="Resume recording" if state == "paused" else "Pause recording",
            state="normal" if state in {"recording", "paused"} else "disabled",
        )
        self._update_screenshot_controls()

    def _toggle_live_recording_pause(self):
        recorder = self.live_recorder
        state = self._live_recording_state
        if recorder is None or state not in {"recording", "paused"}:
            return
        if state == "recording":
            if not recorder.pause():
                return
            self._set_live_recording_state("paused")
            self.status_var.set("Recording paused. Playback audio is not being saved.")
            self._write_log("Paused live system-audio recording.")
        else:
            if not recorder.resume():
                return
            self._set_live_recording_state("recording")
            self.status_var.set("Recording system playback. Stop when the meeting ends.")
            self._write_log("Resumed live system-audio recording.")
        self.pause_button.focus_set()

    def _start_live_recording(self):
        controller_thread = getattr(self.controller, "thread", None)
        if self._pending_live_transcription or getattr(self, "awaiting_transcription", False) or (
            controller_thread is not None and controller_thread.is_alive()
        ):
            return messagebox.showinfo(
                self._window_title("Transcription in progress"),
                "Wait for the current recording to enter transcription, or finish or cancel the current transcription before starting another live recording.",
                parent=self,
            )
        if not self._save_live_recording_settings():
            return
        folder = Path(self.live_recording_settings.folder)
        recorder = PlaybackAudioRecorder(
            folder,
            lambda kind, value: self.events.put((f"live_recording_{kind}", value)),
        )
        try:
            recorder.start()
        except (OSError, RuntimeError, ValueError) as exc:
            return messagebox.showerror(
                self._window_title("Could not start live recording"),
                str(exc),
                parent=self,
            )
        self.live_recorder = recorder
        self._screenshots_for_recording = []
        self._screenshot_counter = 0
        self._screenshot_source_path = None
        self._capture_should_transcribe = False
        self._capture_discard = False
        self._close_after_capture = False
        self._set_job_fields_enabled(False)
        self._set_live_recording_state("starting")
        self.record_button.configure(text="Starting recording...", state="disabled")
        self.transcribe_button.configure(state="disabled")
        self.new_button.configure(state="disabled")
        self.append_button.configure(state="disabled")
        self.cancel_button.configure(text="Discard recording", state="normal")
        self.status_var.set("Opening the default Windows playback device...")
        self._write_log(f"Starting live system-audio recording in {folder}")

    def _stop_live_recording(self):
        if self.live_recorder is None:
            return
        self._capture_should_transcribe = True
        self._capture_discard = False
        self._set_live_recording_state("finalizing")
        self.record_button.configure(text="Finalizing recording...", state="disabled")
        self.cancel_button.configure(state="disabled")
        self.status_var.set("Stopping and saving the live recording...")
        self.live_recorder.stop()

    def _cancel(self):
        if self.live_recorder is not None:
            if not messagebox.askyesno(
                self._window_title("Discard live recording?"),
                "Stop and discard the current live recording?",
                parent=self,
            ):
                return
            self._capture_should_transcribe = False
            self._capture_discard = True
            self._set_live_recording_state("discarding")
            self.record_button.configure(text="Discarding recording...", state="disabled")
            self.cancel_button.configure(state="disabled")
            self.status_var.set("Stopping and discarding the live recording...")
            self.live_recorder.stop()
            return
        if self.controller:
            self.controller.cancel()
            self.status_var.set("Cancellation requested...")
            self.cancel_button.configure(state="disabled")

    def _close_application(self):
        if self.live_recorder is None:
            if self.copilot_request_client is not None:
                self.copilot_request_client.cancel()
                self.copilot_request_client = None
            self.destroy()
            return
        if not messagebox.askyesno(
            self._window_title("Recording in progress"),
            "Stop and save the live recording before closing TranscriptForge?",
            parent=self,
        ):
            return
        if self.copilot_request_client is not None:
            self.copilot_request_client.cancel()
            self.copilot_request_client = None
        self._capture_should_transcribe = False
        self._capture_discard = False
        self._close_after_capture = True
        self._set_live_recording_state("saving")
        self.record_button.configure(text="Saving recording...", state="disabled")
        self.cancel_button.configure(state="disabled")
        self.status_var.set("Finalizing the recording before closing...")
        self.live_recorder.stop()

    def _prepare_recorded_input(self, path: Path):
        self.input_var.set(str(path))
        self.folder_var.set(str(path.parent))
        self.filename_var.set(sanitize_output_filename(f"{path.stem}.md"))
        if self.selected_outlook_meeting is not None:
            self._apply_meeting_output(self.selected_outlook_meeting)
        self.transcribe_button.configure(state="normal")

    def _remember_live_recording(self, path: Path):
        try:
            RecordingHistory().update(path, "pending")
        except OSError as exc:
            self._write_log(f"Could not add the live recording to local history: {exc}")

    def _finish_live_recording(self, path: Path):
        if self.live_recorder is not None:
            self.live_recorder.join()
        should_transcribe = self._capture_should_transcribe
        discard = self._capture_discard
        close_when_done = self._close_after_capture
        self.live_recorder = None
        self._capture_should_transcribe = False
        self._capture_discard = False
        self._close_after_capture = False
        self._set_live_recording_state("idle")
        self._reset()
        if discard:
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                self._write_log(f"Could not discard the live recording: {exc}")
                messagebox.showerror(
                    self._window_title("Could not discard recording"),
                    str(exc),
                    parent=self,
                )
            self.status_var.set("Live recording discarded.")
            return
        if not path.is_file():
            if close_when_done:
                self.destroy()
                return
            messagebox.showerror(
                self._window_title("Recording file unavailable"),
                f"The live recording was not saved at:\n\n{path}",
                parent=self,
            )
            self.status_var.set("Live recording file unavailable.")
            return
        self._prepare_recorded_input(path)
        self._screenshot_source_path = path.resolve()
        self._remember_live_recording(path)
        self._write_log(f"Saved live system-audio recording: {path}")
        if close_when_done:
            self.destroy()
            return
        if should_transcribe:
            self._pending_live_transcription = True
            if self.outlook_loading:
                self.record_button.configure(state="disabled")
                self.transcribe_button.configure(state="disabled")
                self.new_button.configure(state="disabled")
            self._maybe_start_pending_live_transcription()
        else:
            self.status_var.set("Live recording saved. Choose Transcribe when ready.")
        self._update_screenshot_controls()

    def _fail_live_recording(self, error):
        path, detail, has_audio = error
        if self.live_recorder is not None:
            self.live_recorder.join()
        discard = self._capture_discard
        close_when_done = self._close_after_capture
        self.live_recorder = None
        self._capture_should_transcribe = False
        self._capture_discard = False
        self._close_after_capture = False
        self._set_live_recording_state("idle")
        self._reset()
        saved_path = Path(path) if path is not None else None
        if discard and saved_path is not None:
            try:
                saved_path.unlink(missing_ok=True)
            except OSError as exc:
                self._write_log(f"Could not discard the partial live recording: {exc}")
                messagebox.showerror(
                    self._window_title("Could not discard recording"),
                    str(exc),
                    parent=self,
                )
            self.status_var.set("Live recording discarded.")
            return
        if has_audio and saved_path is not None and saved_path.is_file():
            self._remember_live_recording(saved_path)
            if not close_when_done:
                self._prepare_recorded_input(saved_path)
                self._screenshot_source_path = saved_path.resolve()
            detail = f"{detail}\n\nPartial audio was saved and can be transcribed:\n{saved_path}"
        if close_when_done:
            self.destroy()
            return
        self.status_var.set("Live recording failed.")
        self._write_log(f"Live system-audio recording failed: {detail}")
        messagebox.showerror(
            self._window_title("Live recording failed"),
            detail,
            parent=self,
        )

    def _maybe_start_pending_live_transcription(self):
        if not self._pending_live_transcription or self.outlook_loading:
            return
        self._pending_live_transcription = False
        self.record_button.configure(state="disabled")
        self.transcribe_button.configure(state="disabled")
        self.new_button.configure(state="disabled")
        self.append_button.configure(state="disabled")
        self.status_var.set("Recording saved. Starting transcription...")
        self.after_idle(self._start)

    def _remember_output_location(self, location: Path):
        self.output_history.remember(location); self.folder_combo.configure(values=self.output_history.locations); self.folder_var.set(str(location))
    def _write_log(self, text): self.log.configure(state="normal"); self.log.insert("end", text + "\n"); self.log.see("end"); self.log.configure(state="disabled")
    def _job_is_active(self):
        controller_thread = getattr(getattr(self, "controller", None), "thread", None)
        return (
            getattr(self, "_live_recording_state", "idle") != "idle"
            or getattr(self, "_pending_live_transcription", False)
            or getattr(self, "awaiting_transcription", False)
            or (controller_thread is not None and controller_thread.is_alive())
        )
    def _update_model_button(self):
        if not hasattr(self, "download_button"):
            return
        if self.transcription_engine.get() == cloud.CLOUD:
            self.model_combo.configure(state="disabled")
            self.model_combo.grid_remove()
            self.download_button.configure(state="disabled", text="Cloud API")
            return
        self.model_combo.grid()
        if not self._job_is_active():
            self.model_combo.configure(state="readonly")
        installed = model_available(self.model_var.get())
        self.download_button.configure(text="Model installed" if installed else "Download model", state="disabled" if installed or self._job_is_active() else "normal")
    def _start(self, *, meeting_override=None, use_meeting_override=False, max_speakers=None):
        if self.outlook_loading and not use_meeting_override:
            return messagebox.showinfo(
                self._window_title("Outlook meetings still loading"),
                f"Outlook meetings for {self.outlook_meeting_date:%Y-%m-%d} are still loading. Please wait a moment, or use Refresh before starting transcription.",
                parent=self,
            )
        if getattr(self, "awaiting_transcription", False):
            return self._confirm_transcription()
        meeting = meeting_override if use_meeting_override else self.selected_outlook_meeting
        if use_meeting_override:
            self._set_selected_meeting(meeting)
        expected_speakers = self._outlook_speaker_names(meeting) if meeting else self._speaker_shortlist() or None
        if meeting and expected_speakers and max_speakers is None and not use_meeting_override:
            max_speakers = len(expected_speakers)
        self._save_preferences()
        filename = sanitize_output_filename(self.filename_var.get())
        if not filename: return messagebox.showerror(self._window_title("Invalid output"), "Enter an output filename.")
        self.filename_var.set(filename)
        source = Path(self.input_var.get()); output = Path(self.folder_var.get()) / filename
        if not source.is_file() or source.suffix.lower() not in SUPPORTED_EXTENSIONS: return messagebox.showerror(self._window_title("Invalid input"), "Choose an existing supported audio or video file.")
        if not self._confirm_cloud_source(source): return
        if output.resolve() == source.resolve(): return messagebox.showerror(self._window_title("Invalid output"), "The output must not overwrite the input.")
        if output.exists() and not messagebox.askyesno(self._window_title("Overwrite?"), f"Replace {output.name}?"): return
        use_cloud = self.transcription_engine.get() == cloud.CLOUD
        if use_cloud:
            if not messagebox.askyesno(self._window_title("Send audio to OpenAI?"),
                f"Transcribe {source.name} using GPT-Transcribe?\n\nAudio will be sent to OpenAI. API credits or charges apply. "
                "Speaker analysis remains local. Timestamps are approximate.\n\nChoose No to stop and select Local Whisper in Setup.",
                parent=self, default="no"):
                return
        elif not model_available(self.model_var.get()): return messagebox.showerror(self._window_title("Model unavailable"), "Download the selected model before transcribing.")
        if meeting is not None:
            self._remember_selected_meeting_output(meeting)
        rename_target = source.with_name(output.stem + source.suffix)
        self.rename_overwrite = False
        if self.rename_source.get() and not in_recording_inbox(source) and rename_target.resolve() != source.resolve() and rename_target.exists():
            if not messagebox.askyesno(self._window_title("Replace existing media?"), f"Replace the existing media file?\n\n{rename_target}"): return
            self.rename_overwrite = True
        identify_speakers = self.identify_speakers.get() or meeting is not None or max_speakers is not None
        if identify_speakers and not self.identify_speakers.get():
            self._write_log("Speaker identification is enabled for this recording because a meeting or speaker limit was selected.")
        summary = self._choose_summary()
        if summary is None:
            return
        self.active_source = source; self.active_output = output; self.active_meeting = meeting; self._recent_speaker_names = []; self.controller = TranscriptionController(lambda k, v: self.events.put((k, v)), self._summary_client); self._set_job_fields_enabled(False); self.transcribe_button.configure(state="disabled"); self.new_button.configure(state="disabled"); self.append_button.configure(state="disabled"); self.cancel_button.configure(state="normal", text="Cancel waiting" if self._cloud_wait_requested else "Cancel"); self.progress["value"] = 0; self._write_log("Preparing GPT-Transcribe..." if use_cloud else "Starting local transcription...")
        if self._cloud_wait_requested:
            self.cancel_button.focus_set()
        screenshots = self._screenshots_for_recording if self._screenshot_source_path == source.resolve() else ()
        if self._screenshots_for_recording and not screenshots:
            self._write_log("Saved screenshots were not attached because the selected input is not the recording they were captured with.")
        self.controller.start(source, output, cloud.MODEL if use_cloud else self.model_var.get(), self.language_var.get(), self.retain.get(), self.include_timestamps.get(), identify_speakers, self.rename_source.get(), self.rename_overwrite, expected_speakers, max_speakers, meeting is not None, summary[0], summary[1], meeting.subject if meeting is not None else "", self.copilot_model_var.get(), self.summary_provider_var.get(), screenshots=screenshots, summary_features_enabled=self._ai_summary_features_are_enabled())

    def _confirm_cloud_source(self, source: Path) -> bool:
        self._cloud_wait_requested = False
        if not source_requires_download(source):
            return True
        keep_trying = messagebox.askretrycancel(
            self._window_title("Recording is stored online"),
            "This recording is stored online in OneDrive and must be downloaded before transcription.\n\n"
            "Choose Retry to let TranscriptForge keep waiting and continue automatically when the download finishes.\n\n"
            "Choose Cancel to stop now and run the transcription again in a few minutes.",
            parent=self,
        )
        if keep_trying:
            self._cloud_wait_requested = True
            return True
        message = "OneDrive download deferred. Select Transcribe when you are ready to try again."
        self.status_var.set(message)
        self._write_log(message)
        return False

    @staticmethod
    def _outlook_speaker_names(meeting):
        store = SpeakerProfileStore()
        names = {}
        for name in meeting.possible_speakers:
            if name.strip():
                canonical = store.canonical_name(name)
                names.setdefault(canonical.casefold(), canonical)
        return sorted(names.values(), key=str.casefold)
    def _confirm_transcription(self):
        filename = sanitize_output_filename(self.filename_var.get())
        if not filename: return messagebox.showerror(self._window_title("Invalid output"), "Enter an output filename.")
        self.filename_var.set(filename)
        source = Path(self.input_var.get()); output = Path(self.folder_var.get()) / filename
        if not source.is_file() or source.suffix.lower() not in SUPPORTED_EXTENSIONS:
            return messagebox.showerror(self._window_title("Invalid input"), "Choose an existing supported audio or video file.")
        if output.resolve() == source.resolve():
            return messagebox.showerror(self._window_title("Invalid output"), "The output must not overwrite the input.")
        if output.exists() and not messagebox.askyesno(self._window_title("Overwrite?"), f"Replace {output.name}?"):
            return
        meeting = getattr(self, "active_meeting", None)
        if meeting is not None:
            self._remember_selected_meeting_output(meeting)
        rename_overwrite = False; rename_target = source.with_name(output.stem + source.suffix)
        if self.rename_source.get() and not in_recording_inbox(source) and rename_target.resolve() != source.resolve() and rename_target.exists():
            if not messagebox.askyesno(self._window_title("Replace existing media?"), f"Replace the existing media file?\n\n{rename_target}"):
                return
            rename_overwrite = True
        summary = self._choose_summary()
        if summary is None:
            return
        self.controller.pending_summary = summary
        self.active_source = source; self.active_output = output; self.awaiting_transcription = False; self._set_job_fields_enabled(False); self.transcribe_button.configure(state="disabled", text="Transcribe"); self.status_var.set("Starting transcription..."); self.controller.set_output(output, self.rename_source.get(), rename_overwrite); self.controller.continue_transcription()
    def _speaker_shortlist(self):
        return [" ".join(value.strip().split()) for value in self.expected_speakers_var.get().replace(";", ",").split(",") if value.strip()]
    def _download(self):
        name = self.model_var.get(); self._write_log(f"Downloading {name} to {cache_dir()}...")
        self.download_button.configure(state="disabled", text="Downloading...")
        def work():
            try: download_model(name); self.events.put(("model_ready", name)); self.events.put(("log", f"Model {name} is ready."))
            except Exception as exc: self.events.put(("model_error", str(exc)))
        threading.Thread(target=work, daemon=True).start()
    def _write_sample(self, source: Path, start: float, end: float, target: Path) -> None:
        with wave.open(str(source), "rb") as reader:
            rate, channels, width = reader.getframerate(), reader.getnchannels(), reader.getsampwidth()
            reader.setpos(max(0, int(start * rate)))
            frames = reader.readframes(max(1, int((end - start) * rate)))
        with wave.open(str(target), "wb") as writer:
            writer.setnchannels(channels); writer.setsampwidth(width); writer.setframerate(rate); writer.writeframes(frames)
    def _play_sample(self, source: Path, cluster_id: str, sample: tuple[float, float]):
        try:
            import winsound
            target = source.parent / f"{cluster_id}-{int(sample[0] * 1000)}.wav"
            if not target.exists(): self._write_sample(source, sample[0], sample[1], target)
            winsound.PlaySound(str(target), winsound.SND_FILENAME | winsound.SND_ASYNC)
        except Exception as exc:
            self._write_log(f"Could not play speaker sample: {exc}")
    def _render_sample_controls(self, parent, source: Path, cluster):
        for child in parent.winfo_children(): child.destroy()
        if not cluster.samples:
            ttk.Label(parent, text="No samples kept").pack(side="left", padx=4)
            return
        for index, sample in enumerate(list(cluster.samples)):
            sample_frame = ttk.Frame(parent); sample_frame.pack(side="left", padx=2)
            ttk.Button(sample_frame, text=f"Play {index + 1}", command=lambda c=cluster.identifier, s=sample: self._play_sample(source, c, s)).pack(side="left")
            ttk.Button(sample_frame, text="X", width=2, command=lambda i=index, c=cluster, p=parent: self._remove_speaker_sample(c, p, i)).pack(side="left", padx=(1, 0))
    def _remove_speaker_sample(self, cluster, parent, index: int):
        if index < len(cluster.samples):
            dialog = tk.Toplevel(self); dialog.title(self._window_title("Remove speaker sample")); dialog.transient(self); dialog.grab_set(); frame = ttk.Frame(dialog, padding=12); frame.pack(fill="both", expand=True)
            ttk.Label(frame, text="Why should this sample be removed?").pack(anchor="w")
            reason_var = tk.StringVar(value="Too noisy or unclear")
            reasons = ["Possible overlapping speakers", "Speakers changed too quickly", "Too noisy or unclear", "Wrong speaker cluster", "Mostly silence or audio artifact", "Duplicate sample", "Other"]
            ttk.Combobox(frame, textvariable=reason_var, values=reasons, state="readonly", width=34).pack(fill="x", pady=(4, 8))
            ttk.Label(frame, text="Optional note").pack(anchor="w"); note = tk.Text(frame, height=3, width=42); note.pack(fill="x", pady=(2, 8))
            def confirm():
                embedding = list(cluster.sample_embeddings[index]) if index < len(cluster.sample_embeddings) else []
                reason = reason_var.get(); removed = remove_review_sample(self.speaker_review_analysis, cluster, index)
                if embedding:
                    SampleRejectionStore().add(embedding, reason, note.get("1.0", "end"), str(getattr(self, "active_source", "")))
                dialog.grab_release(); dialog.destroy(); self._write_log(f"Removed sample from {cluster.identifier}: {removed[0]:.2f}s-{removed[1]:.2f}s ({reason})"); self._render_sample_controls(parent, self.speaker_review_source, cluster)
            buttons = ttk.Frame(frame); buttons.pack(fill="x"); ttk.Button(buttons, text="Cancel", command=lambda: (dialog.grab_release(), dialog.destroy())).pack(side="right", padx=4); ttk.Button(buttons, text="Remove sample", command=confirm).pack(side="right")
    def _update_speaker_name_suggestions(self, event, combo, names, recent_names, combos):
        if event.keysym in {"Up", "Down", "Return", "Escape", "Tab"}:
            return
        suggestions = speaker_name_suggestions(names, combo.get(), recent_names)
        combo._tf_suggestions = suggestions
        combo._tf_suggestion_index = -1
        self._show_speaker_name_suggestions(
            combo, suggestions, combos, names, recent_names
        )

    def _show_speaker_name_suggestions(
        self, combo, suggestions, combos, names, recent_names
    ):
        if not suggestions:
            self._hide_speaker_name_suggestions(combo)
            return

        popup = getattr(combo, "_tf_suggestion_popup", None)
        listbox = getattr(combo, "_tf_suggestion_listbox", None)
        try:
            popup_exists = popup is not None and bool(popup.winfo_exists())
        except tk.TclError:
            popup_exists = False
        if not popup_exists:
            owner = combo.winfo_toplevel()
            popup = tk.Toplevel(owner)
            popup.wm_overrideredirect(True)
            popup.transient(owner)
            listbox = tk.Listbox(
                popup,
                exportselection=False,
                height=min(3, len(suggestions)),
                takefocus=False,
            )
            listbox.pack(fill="both", expand=True)
            listbox.bind(
                "<ButtonPress-1>",
                lambda _event, widget=combo: setattr(
                    widget, "_tf_suggestion_click", True
                ),
            )

            def choose_speaker_name_suggestion(event, widget=combo):
                return self._select_speaker_name_suggestion_from_mouse(
                    event, widget, combos, names, recent_names
                )

            listbox.bind("<ButtonRelease-1>", choose_speaker_name_suggestion)
            listbox.bind(
                "<Motion>",
                lambda event, widget=combo: self._highlight_speaker_name_suggestion(
                    event, widget
                ),
            )
            combo._tf_suggestion_popup = popup
            combo._tf_suggestion_listbox = listbox

        listbox.delete(0, tk.END)
        for suggestion in suggestions:
            listbox.insert(tk.END, suggestion)
        listbox.configure(height=min(3, len(suggestions)))
        index = getattr(combo, "_tf_suggestion_index", -1)
        listbox.selection_clear(0, tk.END)
        if 0 <= index < len(suggestions):
            listbox.selection_set(index)
            listbox.activate(index)

        combo.update_idletasks()
        popup.update_idletasks()
        width = max(combo.winfo_width(), listbox.winfo_reqwidth())
        height = listbox.winfo_reqheight()
        x = combo.winfo_rootx()
        y = combo.winfo_rooty() + combo.winfo_height()
        if y + height > combo.winfo_screenheight():
            y = max(0, combo.winfo_rooty() - height)
        popup.geometry(f"{width}x{height}+{x}+{y}")
        popup.deiconify()
        combo.focus_set()
        popup.lift()

    @staticmethod
    def _hide_speaker_name_suggestions(combo):
        popup = getattr(combo, "_tf_suggestion_popup", None)
        if popup is None:
            return
        try:
            if popup.winfo_exists():
                popup.withdraw()
        except tk.TclError:
            return

    def _highlight_speaker_name_suggestion(self, event, combo):
        suggestions = getattr(combo, "_tf_suggestions", [])
        listbox = getattr(combo, "_tf_suggestion_listbox", None)
        if listbox is None:
            return
        index = listbox.nearest(event.y)
        if 0 <= index < len(suggestions):
            listbox.selection_clear(0, tk.END)
            listbox.selection_set(index)
            listbox.activate(index)
            combo._tf_suggestion_index = index

    def _select_speaker_name_suggestion_from_mouse(
        self, event, combo, combos, names, recent_names
    ):
        listbox = getattr(combo, "_tf_suggestion_listbox", None)
        if listbox is not None:
            index = listbox.nearest(event.y)
            self._select_speaker_name_suggestion(
                combo, index, combos, names, recent_names
            )
        combo._tf_suggestion_click = False
        return "break"

    def _select_speaker_name_suggestion(
        self, combo, index, combos, names, recent_names
    ):
        suggestions = getattr(combo, "_tf_suggestions", [])
        if not 0 <= index < len(suggestions):
            return
        self._apply_speaker_name(combo, suggestions[index], combos, names, recent_names)

    def _apply_speaker_name(self, combo, name, combos, names, recent_names):
        combo.set(name)
        combo.icursor(tk.END)
        combo._tf_suggestion_index = -1
        self._hide_speaker_name_suggestions(combo)
        combo.focus_set()
        self._remember_speaker_name(combo, combos, names, recent_names)

    def _refresh_speaker_name_suggestions(self, combo, names, recent_names, combos):
        suggestions = speaker_name_suggestions(names, combo.get(), recent_names)
        combo._tf_suggestions = suggestions
        combo._tf_suggestion_index = -1
        self._show_speaker_name_suggestions(
            combo, suggestions, combos, names, recent_names
        )
        combo.focus_set()

    def _navigate_speaker_name_suggestions(self, event, combo, names, recent_names, combos):
        suggestions = getattr(combo, "_tf_suggestions", None)
        if event.keysym in {"Up", "Down"} or not suggestions:
            suggestions = speaker_name_suggestions(names, combo.get(), recent_names)
            combo._tf_suggestions = suggestions
        if event.keysym in {"Up", "Down"}:
            if not suggestions:
                self._hide_speaker_name_suggestions(combo)
                return "break"
            index = getattr(combo, "_tf_suggestion_index", -1)
            if event.keysym == "Down":
                index = min(index + 1, len(suggestions) - 1)
            else:
                index = max(index - 1, 0)
            combo._tf_suggestion_index = index
            self._show_speaker_name_suggestions(
                combo, suggestions, combos, names, recent_names
            )
            return "break"
        if event.keysym == "Return":
            index = getattr(combo, "_tf_suggestion_index", -1)
            combo.set(commit_speaker_name_value(combo.get(), suggestions, index))
            combo._tf_suggestion_index = -1
            self._hide_speaker_name_suggestions(combo)
            self._remember_speaker_name(combo, combos, names, recent_names)
            return "break"
        if event.keysym == "Escape":
            self._hide_speaker_name_suggestions(combo)
            return "break"

    @staticmethod
    def _remember_speaker_name(combo, combos, names, recent_names):
        selected = " ".join(combo.get().split())
        if not selected:
            return
        combo.set(selected)
        recent_names[:] = [name for name in recent_names if name.casefold() != selected.casefold()]
        recent_names.insert(0, selected)
        choices = speaker_name_choices(names, recent_names)
        for name_combo in combos:
            if (
                name_combo is not combo
                and not App._speaker_name_combo_has_focus(name_combo)
            ):
                name_combo.configure(values=choices)

    @staticmethod
    def _speaker_name_combo_has_focus(combo):
        try:
            focused = combo.focus_get()
        except (AttributeError, tk.TclError):
            return False
        return focused is combo or (focused is not None and str(focused) == str(combo))

    @staticmethod
    def _speaker_name_suggestion_popup_has_focus(combo):
        popup = getattr(combo, "_tf_suggestion_popup", None)
        if popup is None:
            return False
        try:
            focused = combo.focus_get()
            return focused is not None and focused.winfo_toplevel() is popup
        except (AttributeError, tk.TclError):
            return False

    def _prepare_speaker_name_combo(self, combo, names, recent_names):
        def prepare_if_alive():
            try:
                if not combo.winfo_exists():
                    return
            except tk.TclError:
                return
            value = combo.get()
            combo.configure(values=speaker_name_choices(names, recent_names))
            combo.set(value)
            combo.selection_range(0, tk.END)

        self.after_idle(prepare_if_alive)

    def _remember_speaker_name_after_focus_out(self, combo, combos, names, recent_names):
        def remember_if_alive():
            try:
                if not combo.winfo_exists():
                    return
            except tk.TclError:
                return
            if (
                getattr(combo, "_tf_suggestion_click", False)
                or self._speaker_name_combo_has_focus(combo)
                or self._speaker_name_suggestion_popup_has_focus(combo)
            ):
                return
            self._hide_speaker_name_suggestions(combo)
            self._remember_speaker_name(combo, combos, names, recent_names)

        self.after_idle(remember_if_alive)

    def _show_speaker_review(self, payload):
        analysis = payload["analysis"]
        clusters = payload.get("clusters", analysis.clusters)
        source = Path(payload["wav_path"])
        self.speaker_review_source = source
        self.speaker_review_analysis = analysis
        dialog = tk.Toplevel(self)
        self.speaker_review = dialog
        dialog.title(self._window_title(payload.get("title", "Identify speakers")))
        dialog.transient(self)
        dialog.grab_set()
        dialog.protocol("WM_DELETE_WINDOW", self._cancel_speaker_review)
        dialog.bind("<Escape>", lambda _event: self._cancel_speaker_review())

        frame = ttk.Frame(dialog, padding=12)
        frame.pack(fill="both", expand=True)
        instructions = payload.get(
            "instructions",
            "Listen to each voice sample and confirm or edit the suggested name. "
            "Uncheck Learn when a labeled cluster should not train future recognition.",
        )
        overflow_count = sum(cluster.over_limit for cluster in clusters)
        if overflow_count and analysis.speaker_limit is not None:
            instructions += (
                f" {overflow_count} additional distinct voice group(s) exceed the soft limit of "
                f"{analysis.speaker_limit}; they are kept below for review, not merged or discarded."
            )
        ttk.Label(frame, text=instructions, wraplength=720).pack(anchor="w", pady=(0, 4))
        ttk.Label(
            frame,
            text="Double-click a suggested name to fill its row. Or type to filter, then click or use Up/Down and Enter. "
            "A typed guest name stays when you click away or continue. Invitees are suggested first; "
            "names selected in this review move to the top.",
        ).pack(anchor="w", pady=(0, 10))

        name_vars = {}
        learn_vars = {}
        name_combos = []
        recent_names = self._recent_speaker_names
        existing_names = sorted(set(payload.get("existing_names", [])), key=str.casefold)
        active_name_combo = [None]

        def refresh_active_name_matches():
            combo = active_name_combo[0]
            if combo is not None:
                self._refresh_speaker_name_suggestions(
                    combo, existing_names, recent_names, name_combos
                )

        review_controls = ttk.Frame(frame)
        review_controls.pack(fill="x", pady=(0, 8))
        refresh_matches_button = ttk.Button(
            review_controls,
            text="Refresh name suggestions",
            state="disabled",
            command=refresh_active_name_matches,
        )
        refresh_matches_button.pack(side="right")

        choices = speaker_name_choices(existing_names)
        ordered_clusters = (
            [cluster for cluster in clusters if not cluster.over_limit]
            + [cluster for cluster in clusters if cluster.over_limit]
        )
        overflow_heading_shown = False
        for cluster in ordered_clusters:
            if cluster.over_limit and not overflow_heading_shown:
                ttk.Separator(frame).pack(fill="x", pady=(8, 3))
                ttk.Label(
                    frame,
                    text="Additional distinct voices beyond the soft limit",
                ).pack(anchor="w", pady=(0, 3))
                overflow_heading_shown = True
            row = ttk.Frame(frame)
            row.pack(fill="x", pady=5)
            ttk.Label(row, text=cluster.identifier, width=14).pack(side="left")
            sample_controls = ttk.Frame(row)
            sample_controls.pack(side="left")
            self._render_sample_controls(sample_controls, source, cluster)

            suggestion = cluster.suggested_name or ""
            if suggestion and cluster.suggestion_score is not None:
                hint = f"  (suggested {suggestion}, {cluster.suggestion_score:.0%})"
            elif cluster.closest_profile_name and cluster.closest_profile_score is not None:
                hint = (
                    f"  (closest saved profile: {cluster.closest_profile_name}, "
                    f"{cluster.closest_profile_score:.0%}; review manually)"
                )
            else:
                hint = ""
            hint_label = ttk.Label(row, text=hint)
            hint_label.pack(side="left", padx=4)
            variable = tk.StringVar()
            name_vars[cluster.identifier] = variable
            combo = ttk.Combobox(row, textvariable=variable, values=choices, width=24, state="normal")
            combo.pack(side="right", fill="x", expand=True)
            if suggestion and cluster.suggestion_score is not None:
                hint_label.configure(cursor="hand2", foreground="#005a9e")
                hint_label.bind(
                    "<Double-Button-1>",
                    lambda _event, widget=combo, name=suggestion: self._apply_speaker_name(
                        widget, name, name_combos, existing_names, recent_names
                    ),
                )
            def prepare_name_combo(_event, widget=combo):
                active_name_combo[0] = widget
                refresh_matches_button.configure(state="normal")
                self._prepare_speaker_name_combo(
                    widget, existing_names, recent_names
                )

            combo.bind("<FocusIn>", prepare_name_combo)
            combo.bind(
                "<KeyRelease>",
                lambda event, widget=combo: self._update_speaker_name_suggestions(
                    event, widget, existing_names, recent_names, name_combos
                ),
            )
            remember = lambda _event, widget=combo: self._remember_speaker_name(
                widget, name_combos, existing_names, recent_names
            )
            combo.bind(
                "<<ComboboxSelected>>",
                lambda event, widget=combo: self._accept_speaker_name_selection(
                    event, widget, name_combos, existing_names, recent_names
                ),
            )
            combo.bind(
                "<KeyPress>",
                lambda event, widget=combo: self._navigate_speaker_name_suggestions(
                    event, widget, existing_names, recent_names, name_combos
                ),
            )
            combo.bind(
                "<FocusOut>",
                lambda event, widget=combo: self._remember_speaker_name_after_focus_out(
                    widget, name_combos, existing_names, recent_names
                ),
            )
            name_combos.append(combo)

            learn = tk.BooleanVar(value=True)
            learn_vars[cluster.identifier] = learn
            ttk.Checkbutton(row, text="Learn", variable=learn).pack(side="right", padx=6)

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(12, 0))
        buttons.columnconfigure(0, weight=1)
        recheck_button = ttk.Button(
            buttons,
            text="Recheck unnamed speakers",
            command=lambda: self._finish_speaker_review(name_vars, learn_vars, recheck=True),
        )
        recheck_button.grid(row=0, column=1, padx=5)
        finish_button = ttk.Button(
            buttons,
            text="Finish speaker review",
            command=lambda: self._finish_speaker_review(name_vars, learn_vars),
        )
        finish_button.grid(row=0, column=2, padx=5)
        ttk.Button(buttons, text="Cancel", command=self._cancel_speaker_review).grid(row=0, column=3)

        def update_recheck(*_args):
            names = [variable.get().strip().casefold() for variable in name_vars.values()]
            has_example = any(name not in {"", "unknown", "none", "speaker"} for name in names)
            recheck_button.configure(state="normal" if has_example and "" in names else "disabled")

        for variable in name_vars.values():
            variable.trace_add("write", update_recheck)
        update_recheck()
        (name_combos[0] if name_combos else finish_button).focus_set()

    def _finish_speaker_review(self, name_vars, learn_vars, *, recheck=False):
        names = {identifier: variable.get() for identifier, variable in name_vars.items()}; learning = {identifier: variable.get() for identifier, variable in learn_vars.items()}; dialog = self.speaker_review; self.speaker_review = None
        if dialog: dialog.grab_release(); dialog.destroy()
        if self.cancel_button.instate(["!disabled"]):
            self.cancel_button.focus_set()
        if self.controller: self.controller.set_speaker_names(names, learning, recheck=recheck)
    def _cancel_speaker_review(self):
        dialog = self.speaker_review; self.speaker_review = None
        if dialog: dialog.grab_release(); dialog.destroy()
        if self.controller: self.controller.cancel()
    def _manage_profiles(self):
        store = SpeakerProfileStore(); dialog = tk.Toplevel(self); dialog.title(self._window_title("Speaker profiles")); dialog.transient(self); dialog.grab_set(); frame = ttk.Frame(dialog, padding=12); frame.pack(fill="both", expand=True); ttk.Label(frame, text=f"Profiles are stored locally as voice embeddings in:\n{store.path}", wraplength=650).pack(anchor="w"); listing = tk.Listbox(frame, height=10, width=50); listing.pack(fill="both", expand=True, pady=8)
        for name in sorted(store.profiles): listing.insert("end", f"{name} ({len(store.profiles[name])} archived, {len(store.active_vectors(name))} active)")
        def remove_selected():
            selection = listing.curselection()
            if not selection: return
            name = sorted(store.profiles)[selection[0]]
            store.delete_profile(name)
            listing.delete(selection[0])
        controls = ttk.Frame(frame); controls.pack(fill="x"); ttk.Button(controls, text="Delete selected", command=remove_selected).pack(side="left"); ttk.Button(controls, text="Close", command=lambda: (dialog.grab_release(), dialog.destroy())).pack(side="right")
    def _poll(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "progress": self.progress["value"] = value * 100
                elif kind == "status": self.status_var.set(value)
                elif kind == "log": self._write_log(str(value))
                elif kind == "source_ready": self.cancel_button.configure(text="Cancel")
                elif kind == "model_ready": self._update_model_button()
                elif kind == "model_error":
                    self._write_log(f"Model download failed: {value}")
                    messagebox.showerror(self._window_title("Model download failed"), str(value), parent=self)
                    self._update_model_button()
                elif kind == "copilot_models": self._finish_copilot_model_scan(value)
                elif kind == "github_accounts": self._finish_github_account_scan(value)
                elif kind == "chatgpt_connection": self._finish_chatgpt_connection(value)
                elif kind == "copilot_validation": self._finish_copilot_validation(value)
                elif kind == "outlook_meetings": self._set_outlook_meetings(value); self._maybe_start_pending_live_transcription()
                elif kind == "outlook_error":
                    self.outlook_loading = False; self.outlook_ready = True; controls_enabled = not self._job_is_active(); self.refresh_meetings_button.configure(state="normal" if controls_enabled else "disabled"); self.outlook_date_button.configure(state="normal" if controls_enabled else "disabled")
                    if self.selected_outlook_meeting is None:
                        self.meeting_combo.configure(values=(), state="disabled"); self.meeting_var.set(f"Outlook calendar unavailable for {self.outlook_meeting_date:%Y-%m-%d}")
                    else:
                        self.meeting_combo.configure(values=[self.selected_outlook_meeting.display], state="readonly" if controls_enabled else "disabled"); self.meeting_var.set(self.selected_outlook_meeting.display)
                    self._write_log(f"Could not read Outlook meetings for {self.outlook_meeting_date:%Y-%m-%d}: {value}"); self._maybe_start_pending_live_transcription()
                elif kind == "scheduled_meetings": self._set_scheduled_meetings(*value)
                elif kind == "scheduled_meeting_error": self._set_scheduled_meeting_error(*value)
                elif kind == "live_recording_started":
                    if self.live_recorder is not None and self._live_recording_state == "starting":
                        self._set_live_recording_state("recording")
                        self.record_button.configure(text="Stop & transcribe", state="normal")
                        self.status_var.set("Recording system playback. Stop when the meeting ends.")
                        self._write_log(f"Recording system playback to {value}")
                elif kind == "live_recording_completed": self._finish_live_recording(Path(value))
                elif kind == "live_recording_error": self._fail_live_recording(value)
                elif kind == "speaker_review": self._show_speaker_review(value)
                elif kind == "ready":
                    self.awaiting_transcription = True; self._set_job_fields_enabled(True, include_input=False); self.meeting_combo.configure(state="disabled"); self.outlook_date_button.configure(state="disabled"); self.refresh_meetings_button.configure(state="disabled"); self.model_combo.configure(state="disabled"); self.download_button.configure(state="disabled"); self.setup_button.configure(state="disabled"); self.append_button.configure(state="disabled"); self.transcribe_button.configure(state="normal", text="Start transcription"); self.status_var.set(str(value)); self._write_log(str(value))
                elif kind == "done": self.status_var.set("Completed"); self._write_log(f"Wrote {value}"); self._remember_output_location(Path(value).parent); self._record_history("completed", Path(value)); self._complete(); self.append_button.configure(state="normal"); self._open_output(value) if self.open_after.get() else None
                elif kind == "cancelled": self.status_var.set("Cancelled"); self._write_log(str(value)); self._record_history("cancelled"); self._reset(); self._update_model_button()
                elif kind == "error": self.status_var.set("Error"); self._write_log(str(value)); self._record_history("failed"); messagebox.showerror(self._window_title("Transcription failed"), str(value)); self._reset(); self._update_model_button()
        except queue.Empty: pass
        self.after(100, self._poll)
    def _set_job_fields_enabled(self, enabled, include_setup=True, include_input=True):
        state = "normal" if enabled else "disabled"
        if include_input:
            self.input_entry.configure(state=state)
        self.filename_entry.configure(state=state); self.folder_combo.configure(state=state)
        for control in self._job_controls:
            if (include_setup or control is not self.setup_button) and (include_input or control is not self.input_browse_button):
                control.configure(state=("readonly" if enabled and control in {self.meeting_combo, self.model_combo} else state))
        if enabled and hasattr(self, "summary_button") and not (self._ai_summary_features_are_enabled() and self.generate_copilot_summary.get()):
            self.summary_button.configure(state="disabled")
        if enabled and (
            getattr(self, "awaiting_transcription", False)
            or self._pending_live_transcription
        ):
            self.record_button.configure(state="disabled")
        self._update_screenshot_controls()
    def _reset(self):
        self._job_summary = None
        self.awaiting_transcription = False
        self._set_job_fields_enabled(True)
        self._set_live_recording_state("idle")
        self.record_button.configure(text="Record system audio", state="normal")
        self.transcribe_button.configure(state="normal" if self.input_var.get() else "disabled", text="Transcribe")
        self.new_button.configure(state="normal")
        self.append_button.configure(state="disabled")
        self.cancel_button.configure(text="Cancel", command=self._cancel, state="disabled")
        if self.input_var.get():
            self.transcribe_button.focus_set()
        self._update_model_button()
    def _complete(self):
        self.awaiting_transcription = False
        self._set_job_fields_enabled(True)
        self._set_live_recording_state("idle")
        self.record_button.configure(text="Record system audio", state="normal")
        self.transcribe_button.configure(state="disabled", text="Transcribe")
        self.new_button.configure(state="normal")
        self.cancel_button.configure(text="Cancel", command=self._cancel, state="disabled")
        self._update_model_button()
    def _record_history(self, status, output=None):
        source = getattr(self, "active_source", None)
        if source:
            try:
                final_media = getattr(self.controller, "final_media", None) if output else None
                RecordingHistory().update(source, status, output, final_media)
            except OSError as exc:
                self._write_log(f"Could not update recording history: {exc}")
    def _new_transcription(self):
        self._job_summary = None
        self.input_var.set(""); self.folder_var.set(""); self.filename_var.set(""); self._screenshots_for_recording = []; self._screenshot_source_path = None; self.meeting_var.set("Select a meeting (optional)" if self.outlook_meetings else self._no_outlook_meetings_text()); self.selected_outlook_meeting = None; self.active_meeting = None; self.model_var.set("small.en"); self.language_var.set("en"); self.expected_speakers_var.set(""); self.retain.set(False); self.include_timestamps.set(True); self.open_after.set(True); self.identify_speakers.set(False); self.rename_source.set(True); self.awaiting_transcription = False; self.progress["value"] = 0; self.status_var.set("Select an audio or video file."); self.log.configure(state="normal"); self.log.delete("1.0", "end"); self.log.configure(state="disabled"); self.transcribe_button.configure(state="disabled", text="Transcribe"); self.append_button.configure(state="disabled")
    def _append_content(self):
        path = getattr(self, "active_output", None)
        if not path or not Path(path).is_file():
            return messagebox.showerror(self._window_title("Transcript unavailable"), "Complete a transcription before adding content.")
        dialog = tk.Toplevel(self); dialog.title(self._window_title("Add content to transcript")); dialog.transient(self); dialog.grab_set(); frame = ttk.Frame(dialog, padding=12); frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Paste the message or other content to append to the transcript.").pack(anchor="w")
        ttk.Label(frame, text="Provided by").pack(anchor="w", pady=(10, 2))
        speaker_names = sorted(SpeakerProfileStore().profiles, key=str.casefold)
        provider_choices = self.content_provider_history.choices(speaker_names)
        provider_name = next(
            (
                name for name in provider_choices
                if name.casefold() == self.content_provider_history.last_selected.casefold()
            ),
            "Unknown",
        )
        provider = tk.StringVar(value=provider_name)
        provider_combo = ttk.Combobox(
            frame,
            textvariable=provider,
            values=provider_choices,
            width=36,
        )
        provider_combo.pack(fill="x")
        ttk.Label(
            frame,
            text="Recently selected names appear first; the last used name is selected by default.",
        ).pack(anchor="w", pady=(2, 0))
        def remember_provider(_event=None):
            selected = " ".join(provider.get().split()) or "Unknown"
            try:
                self.content_provider_history.remember(selected)
            except (OSError, TypeError, ValueError) as exc:
                messagebox.showerror(
                    self._window_title("Could not remember provider"),
                    str(exc),
                    parent=dialog,
                )
                return False
            choices = self.content_provider_history.choices(speaker_names)
            provider_combo.configure(values=choices)
            provider.set(
                next(
                    (
                        name for name in choices
                        if name.casefold() == self.content_provider_history.last_selected.casefold()
                    ),
                    self.content_provider_history.last_selected,
                )
            )
            return True

        provider_combo.bind("<<ComboboxSelected>>", remember_provider)
        ttk.Label(frame, text="Content").pack(anchor="w", pady=(10, 2)); content = tk.Text(frame, width=80, height=10, wrap="word"); content.pack(fill="both", expand=True)
        def save_content():
            try:
                if not remember_provider():
                    return
                append_markdown_content(Path(path), provider.get(), content.get("1.0", "end")); self._write_log(f"Appended content provided by {provider.get().strip() or 'Unknown'} to {Path(path).name}"); dialog.grab_release(); dialog.destroy()
            except (OSError, ValueError) as exc:
                messagebox.showerror(self._window_title("Could not add content"), str(exc), parent=dialog)
        buttons = ttk.Frame(frame); buttons.pack(fill="x", pady=(10, 0)); ttk.Button(buttons, text="Cancel", command=lambda: (dialog.grab_release(), dialog.destroy())).pack(side="right", padx=4); ttk.Button(buttons, text="Append content", command=save_content).pack(side="right")
    def _open_output(self, path):
        try: os.startfile(str(path))
        except OSError as exc: self._write_log(f"Could not open transcript automatically: {exc}")

def main():
    arguments = sys.argv[1:]
    instance_guard = AppInstanceGuard.try_acquire()
    if instance_guard is None:
        if "--auto-start" in arguments and "--input" in arguments:
            input_index = arguments.index("--input") + 1
            if input_index < len(arguments):
                source = Path(arguments[input_index])
                if source.is_file():
                    history = RecordingHistory()
                    resolved_source = str(source.resolve())
                    pending = any(
                        record.get("original_path") == resolved_source
                        and record.get("status") == "pending"
                        for record in history.records
                    )
                    if pending:
                        history.update(source, "retry")
        if "--auto-start" not in arguments and "--prompt-recording-folder" not in arguments:
            if not restore_existing_window() and os.name == "nt":
                messagebox.showwarning(
                    "TranscriptForge - Window unavailable",
                    "TranscriptForge is already running, but Windows could not restore its window. "
                    "It may be busy. Try opening it again shortly; the current job has not been restarted.",
                )
        return

    def value_after(name):
        return arguments[arguments.index(name) + 1] if name in arguments and arguments.index(name) + 1 < len(arguments) else None
    try:
        app = App(value_after("--input"), "--auto-start" in arguments, "--prompt-recording-folder" in arguments, value_after("--recording-folder"), "--identify-speakers" in arguments)
        app.mainloop()
    finally:
        instance_guard.close()
