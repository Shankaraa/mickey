# Voice: what works, what was measured, what was not

`mickey listen` takes one spoken request. `mickey listen --loop` stays on: say **"Mickey, open Notepad"** and it starts,
say **"stop"** at any time and it stops, say **"stop listening"** and it ends. Speech is turned into text on your computer
(faster-whisper); no audio leaves it.

## In the Mickey bar: tap, or pull the mic like a gear stick

| You do | What happens |
|---|---|
| **Tap the mic** | It turns blue at once and listens to one request. The words appear while you are still talking, and it stops by itself when you stop (a steady noisy room no longer keeps it listening). Silence says so instead of hanging. Tap again to cancel |
| **Drag the mic up** | It keeps listening without holding your mouse. For **five minutes** after you pull it up, say "Mickey" or give a command, you need no name: "scroll down", "open Chrome" just run, and a bigger job said without the name ("find cheap flights") waits for your "yes". After five quiet minutes the bar says *Say "Mickey"* and nothing runs until you do. "Go to sleep" ends it at once; `voice.awake_minutes` changes the time (0 = the name every time). The pointer answers the moment it hears the name, not when the sentence ends. One tap, or pulling the mic **down**, turns it off |
| **Lock the bar** | The same, and the mouse is held for Mickey until you press Esc on the real keyboard |
| **Drag the mic left** | Turns the [third eye](GUIDE.md#what-works-today) (webcam gaze hint) on. Pull it **right** (or left again, or tap) to turn it off |
| **Keep holding and change your mind** | Up, back to the middle, left, back, up again, all in one press. Nothing happens until you let go, and only the place where you let go counts. Letting go in the middle changes nothing |
| **Say a short command** | "down", "go back", "next tab", "copy", "bluetooth" and about 460 ways of saying everyday things run at once during those five minutes, with no wake word. Closing or deleting by voice asks for a four-digit number back, which works even while Mickey is busy. The full table: [mickey/agent/phrases.py](../mickey/agent/phrases.py) |

Holding `Ctrl+Shift+M` and talking still works as before.

## Say "Mickey": the trigger word
Like "Alexa" or "Hey Siri", **Mickey** summons it, and it works in the middle of a long task, not only at the start.

| You say (a task is running) | What happens |
|---|---|
| "Mickey, add this window in this wall itself" (any new request) | **goes in the queue** and runs when the current task is done. "This" and "here" mean what the pointer was on when you *said* it: the screen context is captured at that moment and travels with the task |
| "Mickey, actually make it bigger" / "use the blue one" / "no, not that one" / "skip the header" | **a correction**: the planner sees it on its next step, queued actions planned before it are dropped, the memory shortcuts step aside once |
| "pause" / "hold on" / "wait" | holds the task between steps (inside a long program: between two inputs). No wake word needed |
| "Mickey, continue" / "resume" | carries on |
| "Mickey, what are you doing?" | says the task, the step and how many are waiting |
| "Mickey, what's next?" / "clear the queue" | reads out / empties the queue |
| "Mickey, skip this" | stops only the current task, and carries on with the next one |
| "stop" / "cancel" / "never mind" | stops now **and drops the queue**, so a stopped job never carries on by itself. No wake word needed |
| "Mickey" on its own (idle) | "I'm listening", then your next sentence is the request |
| "Mickey, stop listening" | ends the voice session |

So with ten tasks lined up, "Mickey, add the window" is the eleventh: it waits behind the others. Up to 20 can wait.
If a task fails or is stopped, the rest of the queue is dropped and you are told (never carried on blindly). Every queued
task still shows its plan and goes through the same safety gate, and **voice cannot approve a risky step** (a plan that
needs a yes waits for your keyboard or mouse; with `safety.auto_run_safe_plans` safe plans just run).

**What counts as a correction and what as a new task** is decided by the first word, no model involved: "actually, instead, no,
not, don't, use, make it, change, replace, swap, fix, undo, skip the, too big, a bit more..." steer the current task. Anything
else is queued. If you mean the other one, say "next, ..." (queue) or "actually, ..." (correction).

### The microphone while it works
- `mickey listen --loop`: always listening (wake word needed to start, stop/pause always heard).
- **In the main app**, run `mickey voice on` (same as `voice.listen_while_working=true` in the config; `mickey voice off` / `status`; it applies at once to a running app). The microphone then opens when a task starts (a long drawing
  program with the mouse locked is the main case) and closes when the task and its queue are done. **It is off by default**: an open
  microphone is your decision. The speech model loads in the background at start-up. Nothing is recorded to disk; audio is
  transcribed and dropped. With `voice.stt = "local"` (the default) it never leaves your computer.
- **The microphone is never silent about being open:** the app posts a `mic` event (`open: true/false`) and a toast ("Microphone is open while I work" / "Microphone is closed") every time it opens or closes. The backend sends the signal; **drawing a permanent on-screen indicator is UI work still to do** (the overlay needs to show something for the `mic` event).
- `mickey autostart on|off|status` starts Mickey at login (Windows: your own Run key; Linux: `~/.config/autostart`; macOS: not supported). It starts the app only; the microphone still stays off until you run `mickey voice on`. Nothing here was switched on for real on this machine, only tested with temporary folders.
- The **mouse lock** itself does not listen; it only blocks the physical mouse. Voice is how you stop or steer while it is on.

### Teaching it how you say "Mickey"
`mickey wake train` asks for three short sentences that start with Mickey ("Mickey, open Notepad"; "Hey Mickey, scroll down"; "Mickey, what are you doing?").
It learns two things, saved in one small file in your data folder (`wake.json`, a few KB, never uploaded):
1. **How the speech model writes your "Mickey"** (Mickay, Mikee, Micky...) and accepts those spellings as the wake word from then on. It only accepts spellings that still sound like the name, so no random word can become the wake word. This is used by the voice session today.
2. **A voice template of the word**, clipped out of your recordings with the speech model's word timings and compared with dynamic time warping. **It now sits in front of the speech model while idle** (`TemplateGate`): a recording that clearly does not start with your "Mickey" is dropped in about 0.1 s *without being transcribed*, so room conversation never reaches the model and the CPU is not spent on it. A recording that does match is transcribed, and a strong acoustic match is accepted as the wake word even if the model wrote another name (that first word is replaced by "Mickey"). **While a task is running nothing is gated**, because "stop" and "pause" need no wake word.
`mickey wake show` / `mickey wake reset` show or forget it.

Measured on **synthetic** speech only (two Windows text-to-speech voices; trained on three sentences from one of them):

| template test | result |
|---|---|
| the trained voice says "Mickey ..." in 4 new sentences | accepted 4 of 4 |
| the same voice says 10 other names ("Monday", "Nikki", "Michigan", "Mitchell", "Mackey"...) or other phrases | accepted 0 of 10 (the closest, "Nikki", is close to the limit) |
| a **different** voice says "Mickey ..." | accepted 0 of 3: the template is personal to the voice it was trained on, so someone else's "Mickey" is not accepted by it |

With the gate in the loop (20 recordings: 7 saying "Mickey", 13 not; same two synthetic voices; real speech model):

| | speech-model runs | "Mickey" phrases accepted | wrongly accepted |
|---|---|---|---|
| no gate | 37 | 7 of 7 | 1 of 13 |
| template gate | 22 | 7 of 7 | 1 of 13 |

Runs are above 20 because the fast listener starts a guess during every short pause and throws it away if you keep talking. The gate removed 15 of 37 (about 40%) with no change in who woke it. The one wrong accept is the speech model itself writing "Mackey" as "Mickey", which no template stage can fix. Cost of the gate: about 110 ms per recording.

That is a tiny, clean test. Real microphones, rooms, tiredness, and real people are the actual test, and have not been done.

## How a spoken request is handled
1. **Hear:** the recording ends about 0.7 s after you stop talking (`Endpointer`), not after a fixed 5 s. While you are still
   in that pause the speech-to-text already runs on what you said (`hear_fast`), and is thrown away if you talk again.
   A complete instant command ("scroll down", "zoom in", "press ctrl+s") does not wait for the rest of the pause.
2. **Throw away noise:** Whisper writes "Thank you." or "[BLANK_AUDIO]" for silence. Those, lone filler words and
   repeated words never become a task (`is_noise`). Segments Whisper itself marks as probably-not-speech are dropped.
3. **Wake word:** in `--loop` nothing starts unless the sentence begins with "Mickey" (it forgives "Hey Mickey",
   "Mickie", "Mikey", "Name Mickey").
4. **Half a sentence:** if you pause on "open the", it keeps listening (up to twice) instead of acting on half a request.
5. **Spoken forms:** "press control S" becomes "press ctrl+s" (and "Ctrl-S"), "scroll down for" becomes "scroll down four", so the
   instant commands match. A normal request is never rewritten.
6. **Same safety as typing:** the request goes through the same gate, plan approval and kill switch. Stop is also Esc or moving the mouse.

## Ways to connect (what hears you, and where the audio goes)
| `--stt` | Where the audio goes | Status |
|---|---|---|
| `local` (default) | stays on this computer (faster-whisper) | measured, see below |
| `http://localhost:8000/v1` (any OpenAI-compatible server: whisper.cpp, speaches, LocalAI) | your own server | tested against a stand-in server, not the real ones |
| `openai`, `groq` (needs `MICKEY_STT_API_KEY`) | **that company**: your voice is sent there; the CLI says so before it starts | written from their documentation, **never run against the real service** |

- `--speak` says replies out loud with the computer's own voice (Windows speech, `say`, `spd-say`/`espeak-ng`); the microphone result is discarded while it speaks, so it never answers itself. Tried only in unit tests with a fake speaker.
- Other apps can already drive Mickey with the MCP server (`observe`, `find`, `act`, `do`), so any assistant that can listen can hand it a request.
- Not built yet: an always-on background service that starts at login; a wake detector that never loads the speech model at all (the gate still needs it for what comes after the name); a wake word that runs without any speech model (a small
  always-on detector would save battery and keep conversation away from the speech model entirely); streaming partial words on screen.

## Speed: how long after you stop talking is the text ready
Measured on the same synthetic phrases (9 phrases, real-time audio, `tiny.en`, CPU):

| | record, then transcribe | `hear_fast` (now) |
|---|---|---|
| median, all phrases | 1.18 s | 0.84 s |
| instant commands ("zoom in", "scroll down", "press control S", "next tab") | about 1.2 s | 0.54 to 0.74 s |

The rest is the model's own time plus the short pause that tells it you finished. It still has to be tried on a live microphone.

End-to-end on the fake desktop (recorded speech, real model, real agent): "Mickey, scroll down" and "Mickey, zoom in" ran, then "stop" was heard.

## Stop latency
Stop used to wait for a model call in flight (6.7 s measured on a 9 s call). The model call now runs on a helper thread and
Stop ends the task within about 50 ms of being heard (test: a 4 s call stopped in about 1.5 s of total run time, mostly setup).

## Measured (2026-12-17, this machine, CPU only)
Test audio is **synthetic**: Windows' built-in text-to-speech voice reading 11 phrases ("Mickey, open Notepad", "press control S",
"stop", ...), with 1 s of silence around each, once clean and once with white noise added at 10 dB signal-to-noise.
**It is not a person, an accent or a real room**, so it proves the pipeline, not how well it hears you.

| model | clean, phrases right | noisy 10 dB, phrases right | speech-to-text time per phrase |
|---|---|---|---|
| tiny.en (default, 75 MB) | 11 of 11 (one only differs in "4" vs "four", which still runs) | 7 of 11 | about 0.4 s |
| base.en (145 MB) | 11 of 11 (same) | 8 of 11 | about 0.75 s |

- The recording ended on its own for every phrase, clean and noisy (after the fixes below). Before them, 2 of 11 noisy phrases and the one-word "stop" never ended.
- The noisy misses are the model mishearing ("stop" as "Stunk", "zoom in" as "do me"). A spoken "stop" is therefore not guaranteed; Esc always is.
- Model load 2-4 s once, warm-up 0.2 s, then each phrase pays only the speech-to-text time above.

## Fixes this round (found by measuring)
- Speaking in the first 0.3 s used to be mistaken for background noise and never detected; the learned noise level is now capped.
- A single quiet moment in noise reset the speech timer; it now fades instead.
- One-word commands ("stop") are shorter than the old minimum speech length; it is 0.15 s now.
- The model writes "Ctrl-S"; the rewrite now understands it.
- "Name Mickey" (a mishearing of "Hey Mickey") no longer fails the wake word.

## Not measured, so not claimed
- A real microphone, real voices, accents, other languages, a noisy room, a laptop fan, music playing.
- How often the wake word fires by mistake in a normal conversation.
- Whether it works through Bluetooth headsets and speakers that echo (Mickey does not speak back yet, so no echo problem today).
- Voice confirmation of risky steps: deliberately not built.
- `mickey listen --loop` with a **live** microphone: not run. It was run with fake microphones and with recorded audio through the real speech model
  (`sounddevice` is not installed on this machine).
- Correcting a task by voice on a real long task with a real model: the plumbing is tested (the correction reaches the planner's prompt), but whether the model then changes course sensibly is not measured.

## Try it (needs a microphone)
    pip install -e ".[voice]"
    mickey listen --loop
