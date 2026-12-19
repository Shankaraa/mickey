# Talk to Mickey in your own language

Mickey turns your voice into text on your own computer, so the language has to be one the speech model knows. Pick yours:

```bash
pip install -e ".[voice]"            # once
mickey languages                     # the list and what each needs
mickey config ui.language=hi         # Hindi; also ta, te, bn, mr, gu, kn, ml, es, fr, de, pt, zh, ja, or auto
```

Then hold the talk key (`Ctrl+Shift+M`), say your request, and let go. The words appear in the bar; press Enter to run them.

## What it does for each language

- Uses a speech model that knows the language. English keeps the small English model; the others use a multilingual
  one (`small`, about 460 MB, downloaded once, for the Indian languages, Chinese and Japanese; `base` for the European
  ones). Set `MICKEY_STT_MODEL` to choose another. An English-only model (`tiny.en`, `base.en`) is refused for any other
  language, with a message saying why.
- Drops the wake word in the language's own script ("मिकी", "மிக்கி", "ミッキー") as well as "Mickey", and the polite opener
  ("कृपया", "தயவுசெய்து", "por favor"…). The wake word counts only as a whole word.
- For Hindi and Tamil, tells the speech model the words Mickey hears most ("फ़ाइल मेनू खोलो", "சேமி பொத்தானை அழுத்து"),
  which helps spelling. The other languages have no hint yet: **a good first contribution** (see below).
- `auto` lets the speech model detect the language of each request. It is less accurate than naming your language.

## What it does not do yet

- **Accuracy has not been measured with real speakers.** Everything here is tested with a fake speech model. We don't
  know how well Whisper's `small` hears your accent, and we don't claim to. Please tell us (below).
- Your request goes to the model you chose with `mickey use`. Most hosted and local models read these languages, but not
  all equally well. A request in Tamil to a small local model may do worse than the same one in English.
- **Questions are not detected outside English** (the check is `GUIDE_RE` in `mickey/runtime.py`, an English pattern). "Where is Save?" is recognised as a question to *point* at. In Hindi it is
  treated as a request and shows its plan first, instead of just pointing. Nothing acts without the safety gate in any
  language.
- Numbers and names in mixed-language speech ("invoice 1003 निकालो") depend on the speech model.

## Help us make it good

- **Test with your voice.** Run `mickey config ui.language=<code>`, use hold-to-talk for ten requests you would really
  make, and open an issue with the language, your accent or region, the model size, and what was heard against what you
  said. A failure is as useful as a success.
- **Add a vocabulary hint** for your language: one short sentence in `mickey/languages.py` (`hint=`) using the words
  Mickey hears most ("click Save", "open the File menu", "type your name"). Tested by the unit tests; check by ear first.
- **Add question words** so "where is…" is pointed at, not acted on. This needs a small change in the part of
  `mickey/runtime.py` that decides the mode, owned by the brain side: open an issue first.
