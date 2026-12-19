# Live mode: design note

Status: **design only. Nothing in this note is built.** It exists so the brain side (Workstream 1) and the product side
(Workstream 2) agree on the contract before either writes code. Everything marked *exists today* is in the tree; everything
marked *proposed* is what we want to build and is open to change in review.

## What live mode is

Today you hold a key, say a request, let go, check the words in the bar, and press Enter (`mickey/talk.py`). Live mode
removes the gaps: one voice session stays open, Mickey follows what you are saying while you say it, and starts on the
parts of the request that are already clear, so a four-part request is underway before you finish the fourth part.

It is not "always listening to everything". It has an explicit start, a visible state, and a stop that is always one
keypress away. Everything that makes the current flow safe (the safety gate, the plan preview for risky work, the kill
switch, the mouse lock) stays exactly as it is. Live mode only changes **when** a request reaches the agent, never **what
the agent is allowed to do**.

## The three rules

1. **Nothing acts on a guess.** Speech-to-text revises its own words as you keep talking. Only text that is *stable*
   (unchanged for a set time and followed by a pause, or ended by the words "then" / "and then" / a full stop) can start
   a step. Words still being revised never do.
2. **Stop is always one keypress, and it always works.** The talk hotkey, Esc, moving the mouse and `mickey stop` all stop
   it, exactly like today. Starting live mode arms the same kill switch. If the kill switch cannot run (no input monitor
   and no readable cursor), live mode refuses to start. This is the existing `KillSwitch.can_stop_raw_input` check.
3. **You can always see it is on.** While a session is open there is a visible indicator (Mickey with the microphone in
   hand, the same `listening` icon, plus the level meter), and a short sound on start and on stop where the platform
   allows. No indicator, no session.

## What is streamed, and where it goes

| Data | Where it goes | Leaves the machine? |
|---|---|---|
| Microphone audio | Into the local speech model (`faster-whisper`), in memory, in 30 ms blocks | **Never.** Not written to disk either. |
| Partial and final transcript text | The live-mode controller, in memory | Only as part of a request, below |
| The request text for a ready step | The agent, as it is today (`Task.text`) | Yes if you use a hosted model (it is the request you would have typed); no with a local model |
| The screen | Read by the agent per step, as today | Only what `safety.send_screenshots_to_cloud` allows. It is off by default. |
| Audio or transcripts to any Mickey server | There is none | No |

So live mode adds **no new data flow**: the audio stays local, and the only text that leaves is what you would have typed,
and only to the model you chose. This is stated again in `mickey setup`.

## How a session works (proposed)

```
 key down ──▶ OPEN ──▶ LISTENING ──(stable clause)──▶ DISPATCH ──▶ WORKING ──┐
                          ▲                                                    │
                          └──────────── next clause, or finished ◀─────────────┘
 any stop signal at any point ──▶ STOPPED   (agent stopped, audio closed, indicator off)
```

- **Open.** Hold-to-talk becomes press-to-start in live mode (`ui.live = true`, or `mickey live`). The indicator shows,
  the microphone opens, the kill switch is armed.
- **Clauses.** A small controller (`mickey/live.py`, *proposed*) reads the stream and cuts it into clauses at pauses and at
  "then". Each clause is cleaned with `languages.clean_for`, so it works in every supported language.
- **Dispatch.** A clause goes to the agent as a request when it is stable. The first clause starts a task; later clauses
  are queued behind it and sent when the agent reports it is ready (`done`, or the hook below).
- **Risky clauses wait for you.** If a clause's plan is `risky` (the `plan` event's `risky` flag), or a step needs
  confirmation (`confirm`), live mode does not continue past it. It speaks or shows the question and waits for your
  answer, like today. Silence is never consent: a confirmation that times out is a "no".
- **Finished.** You say "that's all" / "stop listening", press the key again, or stay silent for `live_idle_s` seconds
  (default 20). Then the microphone closes and the indicator goes away.
- **Always bounded.** A session ends by itself after `live_max_min` minutes (default 10) and asks you to start it again.

## What it needs from the brain side (the one place the two workstreams meet)

*Proposed.* Today `Agent.run(Task)` takes a finished request. Live mode needs two small additions, both in
`mickey/agent/loop.py`, both owned by Workstream 1:

1. **A request that can be extended while it runs.** Either `Agent.extend(text)`, which appends a clause to the running
   task's plan (re-planning the remaining steps, never re-doing finished ones), or `Task.parts: Iterator[str]` that the
   agent pulls from when it needs the next clause. The agent decides which is cleaner; the controller only needs "here is
   the next clause" and a way to learn whether it was accepted.
2. **A readiness signal.** An event, `EV_READY` (`{index}`), emitted when a step finished and the agent can take another
   clause. The existing `step`, `result` and `done` events say what happened; they don't say "send me more". With it, the
   controller never has to guess.

Everything else needed already exists: `Task`, the event kinds, `respond()` for answers, `KillSwitch`, `Gate`.

## What stays out of live mode

- No wake word that runs without a session. You start it; it never starts itself.
- No "continue after I walk away": an idle session closes.
- No acting on a clause that mentions anything the gate would block, ever. A blocked step ends the clause, tells you why, and
  goes back to listening.
- No new permissions on the machine beyond the microphone Mickey already uses for hold-to-talk.

## How we will know it works (the tests we will write before shipping)

- Controller unit tests with a fake stream and fake transcriber: clauses cut where they should; revised words never
  dispatch; a risky plan pauses the session; stop at every state ends everything; idle and max-duration close it.
- A scripted run on the simulated desktop with 4 clauses, measuring time to first action against the hold-to-talk path
  with the same words. Reported with what was simulated and what was real.
- A real-hardware pass on each platform before it is described as anything more than experimental.

## Open questions (for review)

1. Is "then" as a clause boundary enough in other languages, or does each language need its own list?
2. Should the first clause start the task immediately, or wait for the first full pause? (Faster vs. fewer false starts.)
3. Should live mode be allowed at all when the only available kill-switch signal is cursor drift?
