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

- **Agent loop.** Every message goes to a plan → act → observe loop (up to 5 steps) over 46 tools. A tool that fails comes back to the model as an error to report, never as an invented result. If no model is reachable, a deterministic command dispatcher answers instead, offline.
- **Plans for bigger errands (Cognitive Engine).** A request with several actions («investiga X, resúmelo y anótalo») is split into up to 8 tasks with dependencies; independent tasks run two at a time, each one a normal agent turn with its own budget of 5 tools. The plan is saved in `casper.db`, shown when it starts, checked task by task, replanned once if a task fails, and resumed with «continúa». Simple chat never goes through it.
- **Judgment before every tool (Judgment Engine).** Each tool call, whoever asks for it, goes through a permission gate in code, not in the prompt, and every decision is written to an audit log. «¿Qué has hecho hoy?» reads that log, grouped by plan task — even inside another request («ver notas y qué has hecho hoy»). «Detente» stops everything mid-turn. Details in *Design rules*.
- **Autonomous brain.** There is no model picker: Casper chooses per message.

  | The task | Model |
  |---|---|
  | Anything personal: vision, email, calendar, Drive, memory | Gemini (Flash-Lite by default) |
  | Hard reasoning, code, long analysis | Nemotron 3 Ultra (NVIDIA), or Gemini Pro if configured |
  | Everyday chat and quick facts | Gemini Flash-Lite, escalating if a turn grows into a plan |
  | No Gemini key, or no internet | Ollama, locally |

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
    A --> J["Judgment gate<br/>classes + audit log"]
    J --> T["Tools<br/>(commands, accounts, eyes, research)"]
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
| `ojos.py` / `vivo.py` | One-shot vision / live sessions: capture, MediaPipe perception, sampling, HUD |
| `investigacion.py` | Web research with dated sources |
| `conectores/` | Gmail, Calendar, Drive, Spotify, GitHub (and a template for new apps) |
| `voz.py` | Speaking and listening |
| `cara.py`, `avatar.py`, `diseno.py` | The desktop face (tkinter + tray), the four forms, the OBSIDIAN design system |

**Design rules** — the parts I care most about:

- **Verifiable honesty.** After changing the volume, Casper reads it back and reports the real value. If a reply says «I looked at your camera» but no capture happened in that turn, the sentence is removed. If the free quota runs out mid-session, it says it can't see right now instead of guessing.
- **Personal data never goes to NVIDIA.** Nemotron only ever receives the current message: no history, facts, episodes or preferences. Once a turn touches email, calendar, Drive, the camera, the screen or a live session, the rest of that turn stays on Gemini. Images only ever go to Gemini.
- **Permissions live in code, in four classes.** Every tool has exactly one, and it depends only on the tool's name and arguments — never on the model's text or on a web page that says «send the email».
  - *Automatic*: reading, calculating, researching, and local reversible actions (notes, tasks, reminders, volume). They run without asking.
  - *Confirm*: sending an email, creating an event, deleting a note, changing a playlist. Proposed first, run only after «sí».
  - *Policy*: a per-project rule I set once. The mechanism exists; no tool uses it yet.
  - *Blocked*: touching its own permissions, credentials or `.env`, the audit log or the kill switch — including any tool whose arguments point at those files. Rejected outright, with no yes/no offered.

  A tool with no class is treated as *Confirm*: new things are born protected. The class table is read-only at runtime. Shutting down, restarting and locking are never available to the model at all.
- **Everything is audited.** Each decision (ran, confirmed, refused, blocked, stopped, duplicate) goes to an `auditoria` table in `casper.db`. There is no command, tool or variable that turns it off.
- **A kill switch.** «Detente» / «para todo» stops the running turn before its next step, cancels whatever was waiting for a «sí», and reports what it had already done.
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
| 11 | Always on | ⏳ |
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
| 24 | Full computer control: brightness, display, power, files, apps, devices — nothing is deleted without my OK | ⏳ |
| 25 | Memory: PERFIL.md, contradictions and dedup in code, FTS5 recall with a context budget, skills, Obsidian vault | ✅ |
| 27 | Cognitive Engine: plans with dependencies, a tool budget per task, verifier, resume without repeating writes | ✅ |
| OBSIDIAN | Redesign: the four forms, autonomous brain, new voice, design system | ✅ |

## Run it

**Requirements:** Windows 10/11 and Python 3.14 (what CI uses). A webcam and a microphone are optional.

```powershell
git clone https://github.com/DAlvarezRod/Casper.git
cd Casper
py -3.14 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env
```

Then put your keys in `.env`. All of them have a free tier, and Casper runs with any subset:

| Key | What it unlocks | Where to get it |
|---|---|---|
| `GEMINI_API_KEY` | The main brain and all vision | [Google AI Studio](https://aistudio.google.com/app/apikey) |
| `NVIDIA_API_KEY` | Nemotron for hard reasoning and as a fallback | [build.nvidia.com](https://build.nvidia.com/) |
| `TAVILY_API_KEY` | Web research | [app.tavily.com](https://app.tavily.com/) |
| — | Fully local brain, no key | [Ollama](https://ollama.com) + `ollama pull qwen2.5:3b` |

Read the free-tier terms before you rely on them: on Gemini's free tier Google may use what you send to improve its products, and NVIDIA's trial logs inputs and outputs. That is why personal data is routed the way it is (see *Design rules*). Connecting Gmail, Calendar, Drive, Spotify and GitHub takes one command per service: [docs/conectar-cuentas.md](docs/conectar-cuentas.md).

```powershell
.venv\Scripts\python src\cara.py            # the face (tray app)
.venv\Scripts\python src\main.py            # the CLI
.venv\Scripts\python src\main.py --briefing # write today's briefing and exit
```

The MediaPipe models (~17 MB) download themselves the first time you start a live camera session.

## Tests

527 tests, all simulated: no camera, microphone, network or real API is touched, and the real memory database is never opened. They run on every push and pull request in GitHub Actions, on a Windows runner — Casper is a Windows app, and the runner exercises the same dependencies it uses (Core Audio, SAPI, DirectShow).

```powershell
.venv\Scripts\python -m pytest
```

## Known limits

- Windows only, and Spanish only.
- Live eyes are verified by tests and by local measurements; the full flow (questions during a session, alerts, stopping by voice) still needs a hands-on session.
- While the Google app stays in "testing" mode, Google expires its permission every 7 days; reconnecting is one command.
- Ollama cannot see: without Gemini, vision answers honestly that it isn't available.
- No WhatsApp: there is no official API for personal accounts.

## License

[MIT](LICENSE) © David Esteban Álvarez Rodriguez
