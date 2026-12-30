# TranscriptForge

TranscriptForge is a local-first Windows desktop application for turning an audio or video file into a timestamped Markdown transcript. Audio is decoded locally with the FFmpeg executable supplied by `imageio-ffmpeg`, then passed to local Whisper by default. Optional GPT-Transcribe uploads audio to OpenAI. Summary settings are independent.

Current version is `0.42.1`.

### Desktop transcription engine

Open **Setup > Transcription...** and choose **Local Whisper** (default, also used by the CLI) or **OpenAI GPT-Transcribe**. The latter requires a project API key, not your ChatGPT summary login. Use a key from the API organization linked to your subscription benefit. **Test access** checks model visibility without uploading audio; it cannot verify remaining funds or permission to upload. Save stores the key separately using Windows DPAPI for the current user. **Forget key** removes that copy, not the environment fallback OPENAI_API_KEY. Neither keys nor engine selection are exported.

Each cloud job asks before sending audio and can consume credits or incur API charges. Only use it for recordings you are allowed to share. Local voice analysis and speaker review are retained. GPT-Transcribe returns text, so the app splits audio at detected speaker changes and near pauses in long turns. Transcript times are approximate chunk ranges; use Whisper for finer timing. Screenshots and voice profiles are not uploaded. Cancel stops subsequent chunks, not uploads already in flight. Check the activity log before retrying a failed job; already processed chunks may have been billed. The AI summary switch controls summaries only.

Once Whisper loads, the status shows elapsed transcription time. The progress bar advances after each audio window, while **Cancel** is checked between decoding steps. Local Whisper uses up to four CPU threads per operation to reduce contention on high-core-count PCs.

If the current version has already been built and verified, run `Build_Install_TranscriptForge.bat -InstallOnly` to install and open that build without rebuilding it.

In speaker review, double-click a blue **suggested** name to fill that row’s editable drop-down. This leaves **Learn** unchanged and does not submit the review. Closest-profile hints still require manual selection.

On Windows the build script creates a local Python environment if needed, installs the app dependencies and PyInstaller, then checks package compatibility and runtime features before packaging. Guided Setup also verifies the actual speaker encoder, FFmpeg, PNG encoding and Windows COM components. Both installers use prebuilt WebRTC voice detection on Windows with Resemblyzer 0.1.4 and Python's built-in typing module.

For newer PyTorch versions, TranscriptForge converts the recognized legacy Resemblyzer model to a temporary local weights file. This does not change saved voice profiles or require retraining.

**Input file > Browse** opens the folder saved under **Setup > Live system audio recording**. If unavailable, it tries the scheduled recording folder, then your home folder.

The desktop window and taskbar use the TranscriptForge application icon, including in the packaged Windows executable.

To update the Windows app from this checkout, close TranscriptForge and double-click [Build_Install_TranscriptForge.bat](Build_Install_TranscriptForge.bat). It uses the local build environment (`.build-venv`, or Python 3 via `py` with the app dependencies and PyInstaller installed). It builds the current version, installs it under `%LOCALAPPDATA%\Programs\TranscriptForge`, and opens it. Only after the new window responds does it refresh the Start Menu shortcut and recycle older installed EXEs and their shortcuts. It leaves recordings, settings and speaker training alone.

For a new Windows PC, run [Setup_TranscriptForge.bat](Setup_TranscriptForge.bat) once before launching the application. It opens a guided setup wizard that lists required and optional dependencies, installs packages in the background, continues after individual failures, and provides a copyable or saveable IT report with the Python executable and download hosts involved. See the [installation guide](DOC/INSTALLATION.md) for the complete dependency list, model setup, and restricted-PC troubleshooting. The [documentation index](DOC/README.md) links the project proposal, current speaker-recognition behavior, and feasibility plan. The optional local Outlook calendar selector requires Outlook Classic on that PC.

Generated transcripts contain transcript metadata and content, plus an optional short GitHub Copilot or ChatGPT summary when enabled; internal processing notes are kept out of the Markdown output.

### Meeting context by output folder

With AI summaries enabled, choose an output folder or click **Summary...** beside it. For typed or automatic destinations, the app asks before processing. A changed destination after speaker review gets its own choice. The app first checks the saved folder selection, then nearby context YAML files and sibling Code projects. **Ask AI** optionally sends the meeting or output name, final folder name and candidate labels to your selected summary model for a recommendation. Local discovery sends nothing.

- **Use context & remember** includes the editable preview with the summary request and saves only the file path per destination in local summary-contexts.json. A project index can include excerpts from up to three direct YAML references under agent/references. Review the preview (up to 8,600 characters) before approving. Edits do not change the original. Browse to replace a remembered file.
- **Transcript only** skips the YAML for this meeting. **No summary** skips the summary request entirely. Neither forgets the stored file. Disable AI summaries in Setup to bypass the dialog.

The summary uses the selected Copilot or ChatGPT model. YAML is background, not evidence of a decision. The summary provider does not control transcription.

In **Setup > Configure AI summary**, enable **Add a short AI summary** to place two to six short bullets covering topics, decisions and next steps supported by the meeting above the transcript metadata. Choose **GitHub Copilot** or **OpenAI ChatGPT subscription** as the provider. For GitHub Copilot, use **Refresh accounts** to load authenticated GitHub CLI accounts, choose the account, then scan its models. The account list comes from `gh auth status`; VS Code sign-ins are not directly exposed to the SDK, so sign in each account with `gh auth login` first if needed. For OpenAI, choose **Sign in with ChatGPT subscription** for one-time browser authorization; this uses eligible ChatGPT plan access and does not require an OpenAI API key. Choose **Refresh available models** to load the current account-specific model list without sending transcript text, select a model, and use **Test selected model** to verify access. The provider, account login, and model selection are saved, but GitHub and ChatGPT tokens are never saved in preferences or portable configuration. **Copilot Auto** lets GitHub route each request dynamically. After a summary, the activity log records the provider and model reported by the service. The editable project list starts with BESS, CASES, DIU, Li610/Thunderbird/Charger/OPUS, NexusGateway/Digi, and Forge Nano. The selected provider is instructed to use **Unassigned** when the project is not supported by the meeting title or transcript. These options send the meeting title, speaker names, and a bounded transcript excerpt to the selected provider; they do not upload audio or voice profiles. Review optional project excerpts for sensitive details before sending. Long transcripts use bounded excerpts from the start, middle, and end, and the application records that limitation in its activity log. Summary, authentication, network, timeout, or model failures are logged without blocking the ordinary transcript. If the model check reports a company-policy “Page Blocked” response, the network/security filter is blocking GitHub Copilot's model service; ask IT to allow `api.individual.githubcopilot.com` or use an approved network.

## Run

Install the dependencies in a CPU or GPU environment as appropriate:

```powershell
py -3 -m pip install -r requirements.txt
py -3 -m transcriptforge
```

If TranscriptForge is already running, opening [Run_TranscriptForge.bat](Run_TranscriptForge.bat) or running `py -3 -m transcriptforge` again restores the existing window instead of silently exiting. This does not restart an active recording or transcription. Windows recovery keeps an active dialog in front, preserves maximized windows, and moves misplaced windows into the nearest monitor's usable area. Startup, restore, and focus events also check Tk window placement. Deliberately minimizing the app remains supported; routine scheduled scans do not bring an existing window forward.

The first use of a local Whisper model requires a download. Models are cached under `%LOCALAPPDATA%\LocalAudioTranscriber\whisper-models`. The GUI's **Download model** action is explicit; transcription only uses an already cached model.

The application remembers the scheduled-recording folder for the current PC in `%LOCALAPPDATA%\LocalAudioTranscriber\recording-folder.json`. No user-specific drive or folder is hardcoded. If no valid folder has been saved, TranscriptForge asks the user to choose one at startup. Scheduled scans read this setting each time, so changing the saved folder takes effect on the next scan.

Select **Record system audio** to capture playback from the default Windows output device while a Teams, Zoom, or other meeting is in progress. Use **Pause recording** when audio should be excluded, then **Resume recording** to continue. While paused, the main window displays an amber **PAUSED - AUDIO NOT SAVED** indicator as well as explanatory status text, so the state is not communicated by color alone. Click **Select area** before or during recording and drag a box on any one screen. Press Esc to cancel without changing the previous selection. Click **Take picture** during recording or while paused to save whatever is visible in that box. Repeat as needed. The area stays fixed, so redraw it if the window moves. TranscriptForge briefly hides its window while capturing the selected area so its own controls are not in the picture. Each capture is timestamped against the saved audio timeline, which excludes paused intervals. After transcription, the final Markdown includes a **Screenshots** section with the capture times and embedded images saved beside it in a `<transcript name>_images` folder. Screenshots stay local. **Stop & transcribe** remains available while paused and finalizes the WAV before starting the normal transcription and speaker-review workflow automatically. TranscriptForge disables actions that conflict with recording, finalizing, speaker review, transcription, cancellation, or model download work. Choose the destination in **Setup > Live system audio recording**; the folder is stored locally in `live-recording-folder.json`. This captures system playback only, not the local microphone, so include a separate microphone recording if your own voice must be transcribed. Recording itself is local; cloud transcription sends audio only after confirmation.

Speaker identification is optional and local. Enable **Identify speakers locally** to analyze voice clusters, play representative samples, confirm names, and reuse confirmed speaker profiles in future recordings. Name a few voices, leave the other rows blank, and choose **Recheck unnamed speakers**. Confident matches are filled in and only uncertain rows return. Name more voices and recheck again, or choose **Finish speaker review** to leave remaining blanks as **Unknown**. Confident suggested names are hints until you enter or select them. For an unresolved cluster, review also shows the closest active saved profile and score as a manual hint; it never assigns that fallback automatically, so listen before choosing. Very quiet or low-quality voice intervals are filtered before they become review samples, reducing empty and background-noise rows. Each remaining sample has its own **X** button so mixed or poor clips can be removed before profile learning. Existing names use a type-ahead picker: typing shows up to three matching names in a list below the field without taking focus, so you can keep typing or click a match to replace the partial text. Use Up/Down then Enter to choose a suggestion, or type a new guest name. **Refresh name suggestions** reruns the filter for the active field. Pressing Enter without highlighting a suggestion keeps the text you typed. Typed names are committed when you click away, tab to another field, or continue, and become options on other review rows. Names selected earlier in the same review are moved to the top of the later suggestions. Each review row also has a **Learn** checkbox; clear it when the label is useful for this transcript but the cluster should not contribute to future recognition. Manual labels still help recheck this meeting; automatic matches are never saved as training examples.

When a meeting is selected, speaker identification runs for that recording even if the general speaker-identification preference is off. Outlook invitees limit confident automatic matching to that meeting roster. If no roster match clears the confidence threshold and margin, review shows the closest active saved profile, even if it is outside the roster, as an unconfirmed manual hint. You can still type a guest name or choose **Unknown** for anyone not listed or not confidently matched. A selected meeting stays selected when Outlook finishes refreshing, and the same meeting is carried into the scheduled-recording prompt when it matches that recording's date. If the meeting is left unselected, the saved speaker-identification and Expected speakers settings continue to control the job as before.

For the scheduled-recording prompt, TranscriptForge reads Outlook appointments for the recording date. It uses a `YYYYMMDD_HHMMSS` or `YYYYMMDD-HHMMSS` timestamp in the recording filename when available, otherwise the file's modified time. If the meeting already selected in the main window matches an appointment on the recording date, that selection is carried into the scheduled-recording prompt automatically. If it does not match the recording date, choose the correct appointment from that prompt or use the no-meeting option. Choosing a meeting also proposes its invitee count as an editable soft speaker limit. This is only a review priority: recognized profile matches and stronger/larger voice groups appear first, while extra distinct groups remain in an **Additional distinct voices** section. They are never merged or discarded just to satisfy the limit.

If an Outlook invitee name resembles a saved profile or a name in **Expected speakers**, TranscriptForge asks whether they refer to the same person. Confirming merges the saved embeddings and changes future speaker suggestions to Outlook's spelling. Declining keeps the names separate and remembers that decision. These local name decisions travel with speaker profiles in a portable configuration package.

The Setup dialog includes optional **Expected speakers**. Enter known profile names separated by commas, such as `Keivan Darius, Prabhu Sannachi, Garrett Moore`, to limit confident automatic matching to the expected participants while still allowing `Unknown` or a new speaker during review. The closest saved profile may still appear as an unconfirmed hint when the shortlist has no confident match. The same restriction is available in the CLI with repeated `--expected-speaker` options.

Speaker data is kept under `%LOCALAPPDATA%\LocalAudioTranscriber\`:

```text
speaker-profiles.json       # names and confirmed voice embeddings
speaker-samples\            # reserved for optional future persistent samples
whisper-models\             # downloaded Whisper model files
```

The current release stores every distinct, user-reviewed voice embedding per person in `speaker-profiles.json`; it no longer drops older samples at a 20-sample limit. A confirmed cluster enrolls only the representative clips the user actually listened to and kept, rather than every unseen interval placed in that cluster. This prevents one incorrectly merged cluster from adding hundreds of mixed voices to a profile. The profile file is a schema-3 archive with a bounded active recognition set. Near-duplicate embeddings are ignored, all confirmed embeddings remain in the archive, and only quality-selected, diverse active embeddings are used for matching. Active selection limits the contribution from one recording so one long meeting cannot dominate a profile, while reserving part of the active set for recent user-confirmed samples so new labels can improve future recognition. Each new enrollment includes its quality, source, reviewed interval, cluster identifier, and date metadata.

Known profiles now seed the clustering of recurring meetings one interval at a time. A name must have multiple confident intervals before uncertain intervals can join its group; acoustic-only clustering uses stricter separation for speakers without a reliable profile match. When the same recording is diagnosed or reprocessed, embeddings previously learned from that source are excluded from its matching pass so a bad prior run cannot validate itself. Matching combines a robust centroid, medoid, and several top prototypes, and automatic reuse requires a confidence margin over the next-best speaker. The decoded WAV and playable review clips are temporary files under `%TEMP%\transcriptforge-*` and are deleted when processing ends. Raw voice samples are not uploaded or retained by default. Profile embeddings are sensitive biometric data; use **Manage profiles** to delete saved names and samples, or remove the local profile file when a complete reset is required. The first speaker-analysis run may download the Resemblyzer encoder weights.

The five most recently used output folders are stored locally in `%LOCALAPPDATA%\LocalAudioTranscriber\output-locations.json`. The **Output folder** field is an editable dropdown, so a prior location can be selected without browsing; **Browse** remains available for a new location. The GUI's **Output filename** field is made Windows-safe before a file is created; `/`, `\`, and other forbidden filename characters are replaced with `-`. For example, `CI/CD` becomes `CI-CD`.

When Outlook Classic is installed, the optional **Outlook meeting** dropdown reads appointments from the default local calendar. The main window defaults to today and has a calendar button for choosing a specific date, including previous days; click **Refresh** to load that date's meetings. The calendar can browse earlier dates beyond the previous five days. The scheduled-recording prompt continues to use the recording's date. No Microsoft Graph permission or cloud connection is needed. Outlook access uses only the local Classic Outlook COM interface; if Python cannot activate it, TranscriptForge tries a hidden Windows PowerShell COM fallback. The fallback retries several known temporary Outlook-busy responses before showing an error. It does not use New Outlook. Select a meeting to use its organizer and invitees for speaker matching before speaker analysis begins. In the main window, TranscriptForge also uses the meeting title to recall the last output folder and filename base used for that recurring meeting, then applies the recording date (for example, `SW Daily Standup-20260922.md`). The local mapping is `%LOCALAPPDATA%\LocalAudioTranscriber\meeting-output-settings.json`; it is intentionally not included in portable configuration packages because output paths differ by computer.

**Setup → Archive through OneDriveRelay** is off by default on each PC. With it enabled, keep OneDriveRelay 0.8.25 or later open and signed in. The desktop app and CLI recognize direct children of the live or scheduled recording folder. That folder must be the root of one enabled Relay pair. TranscriptForge fingerprints the input before decoding, saves the final Markdown, then calls Relay with the exact original name and checksum. Relay moves the existing cloud recording into **Processed** first and reconciles the PC move. The original filename takes precedence over **Rename media to match output**. A failed or pending handoff is logged and never falls back to a local move. To finish a pending move, close any app locking the recording and repeat `OneDriveRelay.Cli archive --pair "Recording" --file "original.wav" --apply` with your actual pair and original name. The command is safe to repeat for that original recording.

With this setting off, after the Markdown saves, the desktop app and CLI move recordings directly inside the configured **Live system audio recording** folder into its **Processed** subfolder. Existing files are never replaced there: duplicates get (2), (3), etc. The desktop **Rename media to match output** option uses the transcript name while preserving the extension. Turn it off to archive under the original name, as the CLI does. If the move fails, the original stays in place and the app logs a warning. Recordings elsewhere are not archived; the desktop rename option still renames them in place with confirmation before replacement. After completion, **Transcribe** is disabled to prevent accidental reruns; use **New transcription** to clear the form and begin another job.

Once transcription starts, the input file, output folder, and output filename fields are temporarily locked because the background job uses the paths captured at start time. They become editable again after completion, cancellation, or failure.

To automatically index saved meeting transcripts, open **Setup > Configure meeting log** and select an existing Markdown log or name a new one. Later location changes move the current log, update relative links, and refuse to overwrite another file. This setting stays on this PC. Both the desktop app and CLI add a link under **TranscriptForge intake** after saving a transcript. The entry records when the transcript was saved, not when the meeting occurred, and does not replace a reviewed summary. A log write failure does not undo the transcript; use `py -3 -m transcriptforge.cli meeting-log add "path\to\transcript.md"` to retry without retranscribing.

For the Management log, configure permitted output folders with `meeting-log configure "path\to\MEETING_LOG.md" --include "path\to\meeting folder"`, repeating `--include` as needed. Without a folder list, every saved transcript is eligible. TranscriptForge honors the Management review lock but does not change review checkpoints or automation paths. Morning Summary needs a fresh meeting review after intake changes the managed log. Moving the managed log also requires updating the external workflow paths separately.

If a selected recording is still an online-only OneDrive file, TranscriptForge detects it before decoding. Choose **Retry** to wait while OneDrive downloads the recording and continue transcription automatically, or **Cancel** to leave the recording selected and run it again later. While waiting, the status line and activity log explain what is happening, and the main **Cancel** button remains available.

When local speaker identification is enabled, speaker review is followed by a **Ready to transcribe** checkpoint. The output filename and output folder can be changed at that point, and the gear Setup dialog is available so a saved common filename can be selected. The analyzed input file remains locked so it cannot be changed after speaker analysis. Whisper starts only after the user clicks **Start transcription**. This ensures the final Markdown and renamed media use the user's final choices.

Clicking a sample's **X** now asks for a removal reason and optional note. The reason and embedding are stored locally in `%LOCALAPPDATA%\LocalAudioTranscriber\speaker-sample-rejections.json`; the audio itself is not retained. Removed samples are excluded from profile learning, and a cluster with all samples removed is not shown again in subsequent rechecks. After transcription, short `Unknown` segments (up to three seconds) are filled only when the nearest labeled speakers on both sides agree, so ambiguous sections remain `Unknown` rather than receiving an unsafe guess.

The main window keeps the core file, model, and transcription controls visible. Click the gear button (`⚙`) to open **TranscriptForge Setup** for optional settings such as speaker identification, AI summaries, timestamps, retaining the decoded WAV, opening the result automatically, language, and media renaming. In **Configure AI summary**, clear **Allow AI summary features** to disable provider connections, account and model scans, model tests, desktop summary generation, and CLI summary generation. The per transcript summary option is also cleared. Existing sign in credentials are kept and are not revoked. Turn the master option back on to restore the provider controls; summaries still require the separate per transcript opt in. When enabled, choose the provider. For GitHub Copilot, refresh the GitHub CLI accounts and choose one before scanning models; for ChatGPT, use **Continue with ChatGPT** when needed. Then use **Scan available models** and **Test selected model** to check the selected account without sending transcript text. If AI summaries are disabled, CLI runs that include `--copilot-summary` skip that request and report that no transcript text was sent.

Setup also includes **View history**, which displays the locally stored transcription ledger with the recording filename prominently shown, status, update time, full paths, and horizontal scrolling for long locations. Select a row to see its paths, open the transcript, or open its output folder.

Setup includes **Export configuration** and **Import configuration**. The portable `.tfconfig` package transfers the Setup preferences, master AI summary enable/disable setting, editable summary project list, selected AI provider, selected GitHub account login, and model IDs, selected Whisper model name, recurring filename templates, confirmed speaker embeddings, and removed-sample decisions. Remote per transcript AI summary opt in is reset to off in exported packages, so sending transcript text must be enabled deliberately on each PC. GitHub and ChatGPT tokens/OAuth credentials are never exported. Import merges speaker data with profiles already on the destination PC, so it does not discard newer training. It intentionally excludes recording-folder settings, output-location dropdown history, recent **Provided by** names, meeting-output settings, transcription history, Whisper model files, audio, transcripts, and other computer-specific paths; those remain local to each PC.

The [example configuration](example%20configuration/README.md) folder contains batch files for creating and importing a private configuration package. The package is ignored by Git because it contains sensitive voice-learning data. Copy that private `.tfconfig` file to the destination PC alongside the setup batch file; do not commit it or send it through an untrusted channel.

When a scheduled scan finds a recording, TranscriptForge first asks whether to **Transcribe**, **Ignore**, or **Delete** it. **Ignore** keeps the audio in the recording folder and suppresses prompts for that filename in that folder, even if syncing changes its timestamp or replaces the local copy. **Delete** asks for confirmation, removes the audio from that folder, and keeps a `deleted` history entry. History includes **Unignore / requeue**, which restores an ignored recording (or a pending recording left for later) to the next scan.

After a transcription finishes, use **Add content** to append messages or other manually supplied material. Choose an existing speaker from the editable **Provided by** dropdown or type a new name. The last selected provider is remembered and preselected next time; the ten most recently used names stay at the top of the dropdown, followed by **Unknown** and the remaining names alphabetically. This local history is stored in `%LOCALAPPDATA%\LocalAudioTranscriber\content-provider-history.json` and is not included in portable configuration packages. The content is added under an `Additional content` section and is not used for voice-profile learning.

Setup also provides a saved **Common filename** list for recurring meetings. Add a name such as `SW Daily Standup`, select it, and choose **Use for output filename**. TranscriptForge constructs a dated Markdown filename such as `SW Daily Standup-20260826.md` using the input recording's modified date. The list is stored locally in `%LOCALAPPDATA%\LocalAudioTranscriber\filename-templates.json`; the normal output filename field remains available for one-off names.

The read-only CLI diagnostic command reports cluster counts, durations, profile archive/active counts, candidate scores, and margins without saving profiles:

```powershell
py -3 -m transcriptforge.cli diagnose "C:\path\meeting.mp4" --expected-speaker "Keivan Darius" --expected-speaker "Prabhu Sannachi" --expected-speaker "Garrett Moore"
```

If a known failed run enrolled a mixed cluster, quarantine that recording's embeddings from future matching without deleting them from the archive. The command creates a timestamped profile backup first; repeat `--name` to limit the change to specific profiles:

```powershell
py -3 -m transcriptforge.cli profiles quarantine-source "C:\path\meeting.mp4" --name "Keivan Darius" --reason "mixed speaker cluster"
```

## Scheduled recording scan

`Install_TranscriptForgeTask.ps1` creates a Windows Task Scheduler task named **TranscriptForge - Check Recordings**. It checks the folder saved in the current PC's `recording-folder.json` setting every 15 minutes while the user is logged in, exits quickly when there is no new stable media, and opens the normal GUI only when a recording needs review/transcription. The scanner runs through windowless Python (`pyw.exe` or `pythonw.exe`), so an empty check does not flash a console window or take focus. Before scanning, it checks a per-session Windows marker held by the desktop app. If TranscriptForge is already open, the scan exits without changing recording history; the next scheduled check can pick up eligible recordings after the app closes. The GUI also refuses duplicate starts, and a scheduled recording is requeued if a launch races with another instance. The scanner uses the newest successful recording as a baseline, so older files are not unexpectedly picked up. It does not keep a watcher process or audio-processing process running between checks.

Run the installer from PowerShell in the project root:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\Install_TranscriptForgeTask.ps1
```

The task installer uses the current project directory as the task's working directory. Re-run it after moving TranscriptForge to another drive or folder. Changing the saved recording-folder setting does not require reinstalling the task.

`-RecordingFolder` is an optional fallback for older or manual setups that do not yet have a saved folder. A saved setting takes precedence over this argument:

```powershell
.\Install_TranscriptForgeTask.ps1 -RecordingFolder "D:\Recordings"
```

The scheduled task calls the same application entry point directly. When it finds a recording, the GUI decision dialog appears before speaker labeling or transcription. The scanner marks the item `pending` before launching the GUI, so repeated 15-minute checks do not open duplicate windows after the GUI starts. Choosing Ignore changes the entry to `ignored`; choosing Delete removes the source after confirmation. A pending, ignored, or deleted entry is skipped until it is restored from History.

To test one scan manually without installing a task, use the saved folder:

```powershell
py -3 -m transcriptforge --scheduled-scan
```

That command exits when there is no eligible recording. When it finds one, it launches the normal GUI with speaker review enabled; the user remains in control before transcription begins. The optional `--folder` argument is only used when no saved recording-folder setting exists.

If that folder later does not exist, the launched GUI asks the user to choose a replacement and saves it in that PC's local settings. The scan ledger is `%LOCALAPPDATA%\LocalAudioTranscriber\recording-history.json`; it records the original path, status, final media path, and transcript path so completed, ignored, and deleted recordings are not processed again. Deleted audio cannot be recovered by TranscriptForge. To remove the task, run `Remove_TranscriptForgeTask.ps1`, or open **Task Scheduler** (`taskschd.msc`), expand **Task Scheduler Library**, select **TranscriptForge - Check Recordings**, and choose **Disable** or **Delete**.

Run the tests with:

```powershell
py -3 -m unittest discover -s tests -v
```

## Command line use

The GUI remains the default entry point. For automation, use the CLI module:

```powershell
# Simple transcription; output defaults to <input-stem>.md
py -3 -m transcriptforge.cli transcribe "C:\path\meeting.mp4" --model small.en

# Machine-readable newline-delimited JSON events for an agent
py -3 -m transcriptforge.cli --json-events transcribe "C:\path\meeting.mp4" --output "C:\path\meeting.md" --force
```

Add an optional GitHub Copilot summary and supply meeting/project context explicitly:

```powershell
py -3 -m transcriptforge.cli transcribe "C:\path\meeting.mp4" --copilot-summary --summary-provider github_copilot --summary-model "gpt-6-luna" --meeting-title "DIU Review" --summary-projects "BESS; CASES; DIU; Li610; NexusGateway (Digi)"
```

For CLI use with an already-authorized ChatGPT account, provide its short-lived access token through `TRANSCRIPTFORGE_CHATGPT_ACCESS_TOKEN` and choose the ChatGPT provider. The desktop **Continue with ChatGPT** flow is recommended because it refreshes the protected local credential automatically:

```powershell
$env:TRANSCRIPTFORGE_CHATGPT_ACCESS_TOKEN = "<access token>"
py -3 -m transcriptforge.cli transcribe "C:\path\meeting.mp4" --copilot-summary --summary-provider chatgpt --summary-model "gpt-4o-mini"
```

Speaker identification has an explicit human-review handoff. The first command below analyzes voices and writes a review file without starting Whisper:

```powershell
py -3 -m transcriptforge.cli transcribe "C:\path\meeting.mp4" --speakers
```

The command exits with code `2` and creates `<input-stem>.speaker-review.json`. Edit the `name` values in that JSON (existing names can be reused, and new names can be typed), then rerun the command with `--speaker-review` pointing to that file:

```powershell
py -3 -m transcriptforge.cli transcribe "C:\path\meeting.mp4" --speakers --speaker-review "C:\path\meeting.speaker-review.json"
```

If uncertain voices remain, the command returns code `2` again with a shorter review list. Whisper starts only after the review is complete. Use `--accept-suggestions` to bypass the review checkpoint when an automated run is explicitly preferred. Review clips are kept temporarily under `%LOCALAPPDATA%\LocalAudioTranscriber\pending-speaker-review\` so a person can listen to them; they are removed after successful transcription.

Useful automation commands include `py -3 -m transcriptforge.cli --json-events models list`, `models download small.en`, `profiles list`, and `profiles path`. The CLI never opens the output file automatically.

Supported input extensions: `.wav`, `.mp3`, `.m4a`, `.aac`, `.mp4`, `.mov`, and `.mkv`.
