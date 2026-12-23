<div align="center">

# CASPER

**Intelligence has a face.**

A personal AI assistant for Windows that I'm building in public, phase by phase: an agent that plans, acts and checks its own work, remembers what we talked about, sees through the camera and the screen when I ask it to, and shows all of it through a face.

[![tests](https://github.com/DAlvarezRod/Casper/actions/workflows/tests.yml/badge.svg)](https://github.com/DAlvarezRod/Casper/actions/workflows/tests.yml)
![platform](https://img.shields.io/badge/platform-Windows-0C0C0C)
![python](https://img.shields.io/badge/python-3.14-0C0C0C)
![license](https://img.shields.io/badge/license-MIT-0C0C0C)

| CORE | INDUSTRIAL | ENCUBIERTO | SINTÉTICO |
|:---:|:---:|:---:|:---:|
| <img src="assets/casper-core.png" width="180" alt="Casper, CORE form"> | <img src="assets/casper-industrial.png" width="180" alt="Casper, INDUSTRIAL form"> | <img src="assets/casper-encubierto.png" width="180" alt="Casper, ENCUBIERTO form"> | <img src="assets/casper-sintetico.png" width="180" alt="Casper, SINTÉTICO form"> |
| Everyday conversation and help | Programming and multi-tool processes | Research, reading, watching | Hard reasoning |

</div>

Casper is the same character in four forms, not four skins: the face changes on its own depending on what it is doing (or when I ask: «entra en modo industrial»). It speaks Spanish — its creator does too — so the commands below are in Spanish; the code comments are in Spanish as well.

## What it does today

Everything listed here exists in the code and is covered by tests. Where something is unfinished, it says so.

- **Agent loop.** Every message goes to a plan → act → observe loop (up to 5 steps) over 75 tools. A tool that fails comes back to the model as an error to report, never as an invented result. If no model is reachable, a deterministic command dispatcher answers instead, offline.
- **Plans for bigger errands (Cognitive Engine).** A request with several actions («investiga X, resúmelo y anótalo») is split into up to 8 tasks with dependencies; independent tasks run two at a time, each one a normal agent turn with its own budget of 5 tools. The plan is saved in `casper.db`, shown when it starts, checked task by task, replanned once if a task fails, and resumed with «continúa». Simple chat never goes through it.
- **Judgment before every tool (Judgment Engine).** Each tool call, whoever asks for it, goes through a permission gate in code, not in the prompt, and every decision is written to an audit log. «¿Qué has hecho hoy?» reads that log, grouped by plan task — even inside another request («ver notas y qué has hecho hoy»). «Detente» stops everything mid-turn. Details in *Design rules*.
- **Hands on the computer (Execution Engine).** Casper runs Python in an isolated `sandbox/` folder (30 s limit, output captured, network allowed; «detente» kills the process), reads any file, and works in the folders I register («registra proyecto C:\Proyectos\x»): there it creates and edits files and documents (Markdown, txt, PDF, csv, xlsx, docx) without asking. In a git repo it works on a new `casper/...` branch — never on main/master — runs the tests and shows me the diff; committing, merging and pushing stay mine. Deleting always asks with the exact path and keeps a backup. `C:\Windows`, `Program Files`, other users' profiles, `.env`/credentials and Casper's own code and audit log are blocked in code.
- **Control of the computer, cheapest layer first.** Three layers, all behind the same judgment gate:
  - *System* (official, deterministic APIs): brightness, night light, Do Not Disturb, Wi-Fi/Bluetooth state, opening installed apps, bringing a window to the front, minimizing, maximizing, snapping left/right, the clipboard, and processes sorted by RAM or CPU. After every change Casper reads the state back; when Windows gives no way to check, it says so. Turning a radio off, closing a window (unsaved work) and killing a process (shown with its name and PID) ask first.
  - *UI Automation* (structured, no screenshots): it reads the named controls of the active window and clicks or types into them by name, or clicks coordinates and presses key combos. Typing, clicking and key presses run on their own only when *my message in that turn* asks for them; text that came from a page or a document (prompt injection) still waits for a «sí». A button that sends, deletes, buys or installs always asks, even if I named it.
  - *Terra* (GPT-6.1 Terra by OpenAI, paid, $1 / $5 per million tokens): a visual control session — screenshot → Terra proposes **one** action → judgment classifies it → it runs → new screenshot. Only when I ask («usa Terra», «controla la pantalla») or when the first two layers can't and I accept the estimated cost. Max 25 steps and $0.25 per session by default («configura terra pasos 30», «configura terra presupuesto 0.5»), the PANT indicator stays on, «detente» ends it, and the estimated cost of every session goes to the audit log. If Terra proposes deleting, sending, buying, installing or pressing Delete — judged from the real control under the click (UI Automation) and from Terra's own words, which can only add a confirmation, never remove one — it needs «si» + the approval code. Terra proposes; judgment decides. Without `OPENAI_API_KEY` Terra sleeps and says so; layers 1–2 keep working.
- **A secret approval code.** Sensitive actions — a script that leaves the sandbox or would send file contents to the network, editing outside `C:\Proyectos`, deleting outside a known project — need «si» *plus* the code I set in `.env` (`CASPER_CODIGO`). It is compared by hash in code, never reaches a model or the chat history, and a wrong code cancels the action and is logged. Without the code configured, those actions are blocked.
- **Autonomous brain.** There is no model picker: Casper chooses per message.

  | The task | Model |
  |---|---|
  | Anything personal: vision, email, calendar, Drive, memory | Gemini (Flash-Lite by default) |
  | Hard reasoning, code, long analysis | Nemotron 3 Ultra (NVIDIA), or Gemini Pro if configured |
  | Everyday chat and quick facts | Gemini Flash-Lite, escalating if a turn grows into a plan |
  | Visual computer control I explicitly ask for («usa Terra») | GPT-6.1 Terra (OpenAI, paid) — never for conversation |
  | No Gemini key, or no internet | Ollama, locally |

  Nemotron never receives screenshots, file paths, window titles or the clipboard: every control tool counts as personal, so the rest of the turn stays on Gemini.

- **Memory that learns, visibly.** Facts I ask it to keep («recuerda que…»), preferences it learned (including tone: «créete un poco sabelotodo»), and one *episode* per day — a summary the model writes on the first start of the next day, so «¿qué hablamos ayer?» is answered from a real record, with its date. «¿Qué has aprendido de mí?» lists all of it, numbered; «olvida 3» deletes any item. If there is no episode for a day, Casper says so instead of inventing one.
- **Live eyes.** «Mírame en vivo» / «mira mi pantalla en vivo» start a session that lasts until «deja de mirar» or a click on the indicator.
  - *Local perception*, on the CPU: MediaPipe pose, hands and face at ~10 fps, plus frame differencing for motion.
  - *Understanding* with Gemini, only when I ask a question or an alert I set fires («avísame si…»). No video is uploaded.
  - *In the chat*: a HUD view with the landmarks drawn on top of the camera, measured at ~28 fps on my webcam.
  - *A floating avatar* while it watches the screen from behind another app.
  - One-shot «¿qué hay en mi pantalla?» works too.
- **Accounts.** Gmail, Google Calendar, Google Drive, Spotify and GitHub. Reading is free; anything that sends, creates or changes something outside the laptop is only *proposed* and waits for a «sí».
- **Research.** «Investiga…» searches the web (Tavily), reads the pages itself and answers citing URLs and each source's publication date. Without a key it falls back to Wikipedia and says so.
- **Voice.** It speaks with a neural voice (Microsoft's `es-ES-AlvaroNeural` via `edge-tts`, or the Windows voice offline) and listens until you stop talking (transcription by Google's free speech service).
- **Personality.** Elegant, precise, a dry sense of humour that never lands on me when things go badly — and an occasional long stare (the face tilts its head) when I do something absurd.
- **Privacy you can see.** MIC, CAM, PANT and NUBE light up in red only while in use; a click stops or blocks them. One click on NUBE switches to local-only (Ollama + Windows voice).
- **Reacting to events, not just messages (Phase 28).** Rules I write in plain Spanish — «cuando <condición>, <acción>» — are watched by deterministic code every 15 s; a model only wakes up when a rule fires *and* its action is a task. Sources: time (every day at 6 am, in 2 hours, every 30 minutes), Gmail and Calendar (new mail from someone / about something / marked important, an event starting in N minutes, an event changed or cancelled — checked every 5 min by default, «configura revision N»), the system (battery below a threshold, an app that freezes or closes, a new file in a watched folder, a USB drive plugged in or out) and Casper itself (a plan or Terra session finished, quota near the limit, the Google permission about to expire). «mis reglas» lists them numbered; «pausa / activa / borra la regla N» (deleting shows the rule and waits for «sí»), «edita la regla N <new condition, action or both>», and «pausa los eventos» / «activa los eventos» as a master switch. Five factory rules (Google token, battery under 20%, important mail, event in 15 min, plan/Terra finished) are ordinary rules: editable and deletable, and they don't come back. Every alert shows on the face; a Windows toast is added when Casper isn't the foreground window, except during quiet hours (23:00–07:00 by default, «configura silencio 22:00-07:00») unless the rule says «urgente». Each rule fires at most once every 5 minutes unless it says otherwise («como mucho cada N minutos», «máximo N veces»), and every firing is in the audit log. Phase 8 reminders still work as before and now also raise a toast.
- **Everyday tools.** Notes, tasks, reminders, timers, weather, exchange rates, calculator, volume, opening apps and sites, and a morning briefing that Windows Task Scheduler can prepare before I wake up.

## Architecture

```mermaid
flowchart LR
    U["Message<br/>(text or voice)"] --> P[process_message]
    P -->|«modo X»| F[Face form]
    P -->|«mírame en vivo»| V[Live-eyes session]
    P -->|«detente»| K[Kill switch]
    P -->|human-only command| D[Deterministic dispatcher]
    P -->|complex errand / «continúa»| C["Cognitive engine<br/>plan → tasks → verify"]
    C -->|each task| A
    P --> A["Agent loop<br/>plan → act → observe"]
    A --> B{Choose brain}
    B --> G[Gemini]
    B --> N[Nemotron]
    B --> O[Ollama]
    B -->|«usa Terra»| TE["Terra session<br/>screenshot → 1 action"]
    TE --> J
    A --> J["Judgment gate<br/>classes + audit log"]
    J --> T["Tools<br/>(commands, accounts, eyes, research, computer control)"]
    A -.->|no model reachable| D
```

| Module (`src/`) | Responsibility |
|---|---|
| `main.py` | Entry point (CLI), message routing, the deterministic dispatcher and its commands |
| `agente.py` | Agent loop, brain choice per message, privacy routing between models |
| `cognitivo.py` | Cognitive engine: complexity detection, planner, tasks with dependencies, verifier, replanning, resume |
| `juicio.py` | Judgment engine: permission classes, audit log, kill switch, duplicate protection, «¿qué has hecho hoy?» |
| `cerebro.py` | System prompt, tool definitions, calls to Gemini / Nemotron / Ollama |
| `memoria.py` | SQLite memory: facts, history, daily episodes, preferences, live-session log |
| `control.py` | Computer control: system APIs, UI Automation, Terra sessions (steps, budget, cost) |
| `eventos.py` | Event rules: parser, watcher, sources (time, mail, calendar, system, Casper), anti-spam, quiet hours, toasts |
| `ejecucion.py` | Execution engine: Python sandbox, files, repos, documents |
| `ojos.py` / `vivo.py` | One-shot vision / live sessions: capture, MediaPipe perception, sampling, HUD |
| `investigacion.py` | Web research with dated sources |
| `conectores/` | Gmail, Calendar, Drive, Spotify, GitHub (and a template for new apps) |
| `voz.py` | Speaking and listening |
| `prueba_micro.py` | Microphone test: live level meter and guided whistle capture (numbers only) |
| `siempre.py` | Always on: global hotkey and start-with-Windows |
| `silbido.py` | Wake-up whistle: streaming detector, adaptive noise floor, pause rules |
| `cara.py`, `avatar.py`, `diseno.py` | The desktop face (tkinter + tray), the four forms, the OBSIDIAN design system |

**Design rules** — the parts I care most about:

- **Verifiable honesty.** After changing the volume, Casper reads it back and reports the real value. If a reply says «I looked at your camera» but no capture happened in that turn, the sentence is removed. If the free quota runs out mid-session, it says it can't see right now instead of guessing.
- **Personal data never goes to NVIDIA.** Nemotron only ever receives the current message: no history, facts, episodes or preferences. Once a turn touches email, calendar, Drive, the camera, the screen or a live session, the rest of that turn stays on Gemini. Images only ever go to Gemini.
- **Permissions live in code, in four classes.** Every tool has exactly one, and it depends only on the tool's name and arguments — never on the model's text or on a web page that says «send the email».
  - *Automatic*: reading, calculating, researching, and local reversible actions (notes, tasks, reminders, volume). They run without asking.
  - *Confirm*: sending an email, creating an event, deleting a note, changing a playlist. Proposed first, run only after «sí».
  - *Policy*: a per-project rule I set once. The mechanism exists; no tool uses it yet.
  - *Blocked*: touching its own permissions, credentials or `.env`, the audit log or the kill switch — including any tool whose arguments point at those files. Rejected outright, with no yes/no offered.

  One narrow exception to *Confirm*: mouse clicks, typing, key combos and entering a Terra session run without asking when my own message in that turn asks for exactly that (the text to type must appear in what I wrote). It never skips an approval-code action, and buttons that send, delete, buy or install always ask.

  A tool with no class is treated as *Confirm*: new things are born protected. The class table is read-only at runtime. Shutting down, restarting and locking are never available to the model at all.
- **Everything is audited.** Each decision (ran, confirmed, refused, blocked, stopped, duplicate) goes to an `auditoria` table in `casper.db`. There is no command, tool or variable that turns it off.
- **A kill switch.** «Detente» / «para todo» stops the running turn before its next step, cancels whatever was waiting for a «sí», and reports what it had already done. A rule that fires after it logs the firing but doesn't run its task until my next message.
- **Rules are mine; what triggers them is data.** Only my own message can create, edit, pause or delete a rule — the model has no tool for it. When a rule's action is a task, the action is the one I wrote; the email or file that triggered it is passed separately, marked as data, so a mail saying «borra todo» is not an order. Any confirm-class action proposed during a rule's task needs «sí» *plus* the approval code, because I wasn't there when it was proposed. Tasks triggered by mail, calendar, files or apps never go to Nemotron.
- **No duplicate actions.** The same confirm-class action (same tool, same arguments) proposed twice in one turn is not repeated; the repeat is logged as a duplicate.
- **Nothing is marked done without checking.** A plan task that claims a write must show it in the audit log, and notes and tasks are read back from disk; a task that says «guardé…» with no write behind it fails as a *phantom write*. A failed task gets one replan.
- **Resuming never repeats a write.** Inside a plan, each executed write is fingerprinted (plan + task + tool + arguments). After «detente» or a shutdown, «continúa» re-runs the cut task, but a write that already happened returns its stored result instead of running again; a confirm-class action waits for the «sí» recorded in the audit log.
- **Local by default.** Memory, notes, tokens and captures live on the laptop (and out of git). What leaves the machine are the calls to the models and APIs you configure, the text Casper speaks if you use the neural voice (synthesized by Microsoft), and what you say into the microphone (transcribed by Google's speech service).

## Phases

| Phase | | Status |
|---|---|:---:|
| 0 | Foundations: text normalization, command registry, test suite | ✅ |
| 1 | Fuzzy understanding: typos, Spanish weekdays | ✅ |
| 2 | System control: status, screenshots, apps, volume, lock/shutdown with confirmation | ✅ |
| 3 | Reminders that survive a restart | ✅ |
| 4 | Web powers: weather, exchange rates, currency conversion, news | ✅ |
| 5 | Voice: speaking and listening | ✅ |
| 6 | LLM brain with tool calling over the command registry | ✅ |
| 7 | Memory: durable facts and conversation history (SQLite) | ✅ |
| 8 | Proactivity: morning briefing | ✅ |
| 9 | The face: desktop tray app | ✅ |
| 10 | The repo as a product: README, CI, license | ✅ |
| 11 | Always on: mic test, hotkey, tray, stuck-LISTENING fix, wake-up whistle calibrated on my real whistle | ✅ |
| 12 | Agent loop: reasoning before acting | ✅ |
| 13 | Accounts: Gmail, Calendar, Drive, Spotify, GitHub | ✅ |
| 14 | Research with cited, dated sources | ✅ |
| 15 | Eyes: screen and camera through Gemini | ✅ |
| 16 | Memory that learns: daily episodes and visible preferences | ✅ |
| 17 | Cloud + multi-device: Casper lives on a server, alive with the laptop off; phone app; synced memory | ⏳ |
| 18 | VoiceStudio: voice work beyond today's free neural voice | ⏳ |
| 19 | Smart home & hardware: Home Assistant, lights, plugs, sensors — Casper acts in the physical world | ⏳ |
| 20 | Judgment Engine: four permission classes, audit log, kill switch «detente», duplicate protection | ✅ |
| 21 | Self-improvement: learns from its failures against an evaluation suite that must keep passing; improves its behaviour, never its goals | ⏳ |
| 22 | Embodiment: Casper as the brain inside the Salvino glasses | ⏳ |
| 23 | Live eyes: local perception, HUD view, floating avatar | ✅ |
| 24 | Computer control in three layers: system APIs, UI Automation, and paid visual control with Terra — nothing is deleted, sent or bought without my OK | ✅ |
| 25 | Memory: PERFIL.md, contradictions and dedup in code, FTS5 recall with a context budget, skills, Obsidian vault | ✅ |
| 26 | Execution Engine: Python sandbox, work in registered folders and repos (branch + tests + diff), documents, approval code for sensitive actions | ✅ |
| 27 | Cognitive Engine: plans with dependencies, a tool budget per task, verifier, resume without repeating writes | ✅ |
| 28 | Events: deterministic rules over time, mail/calendar, system and Casper events; toasts, quiet hours, anti-spam | ✅ |
| OBSIDIAN | Redesign: the four forms, autonomous brain, new voice, design system | ✅ |

### Phase 11 — always on

**Stage 1 — measure first.** The laptop microphone is weak, so before building the whistle detector Casper measures. My whistle, recorded and analysed: a rising sweep ~1000→1640 Hz in ~0.4 s, a short pause, then a held note ~1320 Hz for ~0.45 s.

- **Microphone test** (Settings › MICRÓFONO). *MEDIDOR* shows live RMS and the dominant peak in Hz (it switches itself off after 2 minutes). *CAPTURA GUIADA* measures 3 s of background noise, then three 4-second attempts: whistle at desk distance, whistle from across the room (10 s to walk there), normal voice at desk distance. Each attempt reports mean/peak RMS, dominant band, tonality, SNR, and whether the pattern (rise + held note, 900–1800 Hz) stands out from the noise measured before. The result is stored in `casper.db` (table `prueba_micro`) and shown as text; *COPIAR* puts it on the clipboard. Audio stays in memory while it is analysed — only numbers are saved, nothing is uploaded. Clicking MIC stops the test.
- **Easy summoning.** A global hotkey (Ctrl+Alt+C by default, changeable in Settings) and a left click on the tray icon bring the face to the front with the input focused. Start-with-Windows is **off** by default; a switch in Settings turns it on (it starts minimised to the tray).
- **Stuck LISTENING fixed.** The MIC indicator now follows the microphone itself (also during the test, or when «escuchar» is typed), LISTENING switches to THINKING as soon as the mic closes, Google transcription has a 10 s cap, «detente» said by voice ends the voice session, a watchdog ends a listen whose microphone never opened (5 s), and a failing queued callback can no longer freeze the face in its last state.

**Stage 2 — the wake-up whistle.** Calibrated on the real capture of 23 Dec 2026 (Microphone Array): background RMS 17; whistle at the desk RMS 431, band 1166–1547 Hz, tonality 0.84, SNR 36 dB, held note 0.67 s; from across the room RMS 224, band 1202–1502 Hz, tonality 0.90, SNR 32 dB, note 0.9 s; normal voice tonality 0.36. The real rise did **not** meet stage 1's synthetic criterion, so the detector works with ranges and margins, never an exact pitch — I don't whistle the same way twice.

- **What fires it.** A rise of ~200–500 Hz (150–650 accepted) ending at 1100–1700 Hz, then a held note of 0.4–1.2 s in that band (±75 Hz of drift and vibrato), the whole pattern 0.7–2.5 s, mean tonality ≥ 0.7, and energy clearly above the background. The background isn't measured once: it is the 20th percentile of the last 10 s, so a fan that starts later raises the bar.
- **Sensitivity** (Settings › INVOCACIÓN, 1–10). 5 is the calibrated default: the whistle must beat the background by 16 dB (the far whistle sits ~22 dB above it). 10 asks for 6 dB, 1 for 24 dB. There is also an absolute floor (RMS 50).
- **Switch and commands.** «Escuchar silbido» in Settings, **off** by default. «escucha el silbido» / «deja de escuchar el silbido» do the same; they are dispatcher-only commands, so only I can use them — the model and event rules can't reach them. Clicking MIC while only the whistle is listening switches it off.
- **Privacy.** 100% local: a few seconds of audio live in memory while analysed; nothing is recorded or uploaded. MIC is lit the whole time it listens. It pauses on its own during a voice session or a turn, while Casper is speaking (so it never wakes itself up), during the mic test, and while another app holds the microphone (a Teams/Zoom/Discord call).
- **When it fires.** The face comes to the front with the input focused and a voice session starts listening for the command (same honest 8 s wait as any voice session). If no command follows, Casper goes back to sleep without saying anything. After a trigger the detector stays deaf for 3 s.
- **Evidence for recalibrating.** Every trigger goes to the audit log (`auditoria` table, tool `silbido`) with its numbers — band, rise, note, tonality, SNR, background — and a second row «sin orden» if no command followed, so false positives can be recalibrated with data.

> ⚠️ **Turn off Windows' audio enhancements for the microphone** (Settings › System › Sound › your microphone › Audio enhancements: Off). With them on, the whistle is erased as noise (it measured RMS 1) and the detector never fires. Settings repeats this warning.

## Running it

Personal project — not intended for others to run (yet). It is built around my own accounts, keys and machine, so there are no setup instructions here.

## Tests

728 tests, all simulated (whistles, background noise and voice for the mic test and the whistle detector are synthetic, varied within the real ranges): no camera, microphone, network, real API or system setting (brightness, windows, processes, mouse, keyboard, battery, USB, toasts) is touched, event rules run on a fake clock, and the real memory database is never opened. They run on every push and pull request in GitHub Actions, on a Windows runner — Casper is a Windows app, and the runner exercises the same dependencies it uses (Core Audio, SAPI, DirectShow).

```powershell
.venv\Scripts\python -m pytest
```

## Known limits

- Windows only, and Spanish only.
- Live eyes are verified by tests and by local measurements; the full flow (questions during a session, alerts, stopping by voice) still needs a hands-on session.
- While the Google app stays in "testing" mode, Google expires its permission every 7 days; reconnecting is one command.
- Ollama cannot see: without Gemini, vision answers honestly that it isn't available.
- No WhatsApp: there is no official API for personal accounts.
- Computer control (Phase 24) is covered by simulated tests; on the real machine I only checked the read side (brightness, radios, UI Automation tree, App Paths). Setting things and full Terra sessions still need a hands-on session, and Terra's request format follows OpenAI's documented computer-use API, not a live call.
- Brightness only works on laptop panels (external monitors don't expose it to Windows). Night light has no official API: it is read from an undocumented registry value and changed by clicking its button in Settings, so a Windows update can break it. Do Not Disturb is the "notifications off" setting; the shell may take a moment to reflect it. «Abrir app» only launches apps registered in Windows' App Paths (Chrome, Edge, Office…), never a bare system executable; Store apps like Spotify may not be found.
- Destructive-action detection in Terra relies on the control's name under the click and on Terra's words; a button with no name, or an Enter that submits a form, can slip past it. «Detente» takes effect between steps: if Terra is mid-request, nothing else runs after it answers.
- Events (Phase 28) are covered by simulated tests; on the real machine I checked one toast and the read side of battery, USB, processes and frozen windows. Rules are parsed by patterns, not by a model: a condition it doesn't recognise isn't saved (it says so if the action starts with «avísame»), and «cuando …, …» phrases that do match are taken as rules. The Google-expiry warning needs the connection date, which is only stored for accounts connected from Phase 28 on — reconnect once. «Quota near the limit» means a Terra session that used 80% of its cap or Gemini cutting a live session for quota; there is no general quota meter. Which mails, events and files were already seen lives in memory, so after a restart the first check only takes a snapshot (nothing that arrived while Casper was off fires). Rule tasks share the single pending «sí» with my own turn: if both propose something at once, the later one replaces the earlier.
- Phase 11, stage 1: the mic test's own pattern check keeps stage 1's fixed synthetic thresholds (the wake-up detector has its own, calibrated ranges). "Distinguishable" uses fixed thresholds (tonality ≥ 0.5, 3× the noise RMS, rise ≥ 300 Hz, held note ≥ 0.25 s), so a soft whistle across the room may honestly come out "not distinguishable". Background noise is measured once per test; a noise that starts later (a fan kicking in) isn't accounted for. The hotkey uses Windows' `RegisterHotKey`: if another app already owns the combination, Settings says so in red and another one has to be chosen (on my laptop Ctrl+Alt+C was already taken). Bringing the window to the front relies on Windows allowing it; the hotkey and tray click normally qualify. The real cause of the 18 Dec stuck LISTENING wasn't reproduced: every path I found that could leave it on (untimed transcription, a crashed queued callback, a microphone that never opens, «escuchar» typed in the chat without the indicator) is now closed and covered by tests, but it still needs a hands-on check.
- Phase 11, whistle: calibrated on one real session (23 Dec 2026) and tested on synthetic audio; the false-positive rate in daily life is unknown until the audit log fills up. The detector needs Windows' audio enhancements **off**. A call is detected through Windows' microphone-privacy registry (an app holding the mic right now); any `python*.exe` is ignored there so Casper doesn't pause itself, which also means another Python script recording won't pause it. A video or music playing a matching whistle can still wake Casper (it only pauses for its own voice) — at worst it opens a listen that goes back to sleep and leaves an audit row. When the whistle stream and a voice session briefly overlap, both have the mic open for up to 0.1 s (shared mode allows it).
- The sandbox is two layers (static analysis plus a Python audit hook), not an OS-level jail: it stops accidents and prompt-injected scripts, not a determined attacker using `ctypes`. Real isolation would need Windows Sandbox or a container.

## License

[MIT](LICENSE) © David Esteban Álvarez Rodriguez
