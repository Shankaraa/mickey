"""The safety gate. Every action passes `Gate.check()` and gets back allow | confirm | block, with a reason shown to the user.

Risk is judged from context, not just the target's label (adversarial review #18, #19, #36):
* any modal or confirmation dialog on screen, judged from the title and visible text against a multilingual verb list
* risky keys (Enter/Delete/Alt+F4/Ctrl+W/Ctrl+Enter/Shift+Del) when a dialog is present or the app is unknown
* unnamed icons, where we can't tell what they do
* command surfaces (terminals, Run box, address bars, SQL tools): typing followed by Enter is always confirmed
* secrets: card numbers (Luhn), Aadhaar (Verhoeff), PAN, UPI VPA, IFSC, OTPs, JWT/AWS/GitHub tokens, high-entropy strings
* blocked apps (password managers by default) and guide-only apps from the config
* plan drift: an action whose target isn't in the plan the user approved needs confirmation again (review #16)
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Optional

from ..core.config import SafetyConfig
from ..core.types import Action, Element, Observation

ALLOW, CONFIRM, BLOCK = "allow", "confirm", "block"

DESTRUCTIVE = [
    # en
    "delete", "remove", "erase", "discard", "destroy", "drop", "purge", "wipe", "format", "overwrite", "replace all",
    "send", "submit", "post", "publish", "pay", "transfer", "approve", "authorize", "authorise", "confirm", "sign",
    "place order", "buy", "purchase", "checkout", "uninstall", "reset", "revoke", "terminate", "shut down",
    "shutdown", "restart", "log out", "sign out", "close without saving", "don't save", "dont save", "empty trash",
    "empty recycle bin", "move to trash", "permanently", "cancel subscription", "unsubscribe", "merge", "deploy",
    "release", "force", "kill", "end task", "yes",
    # de / fr / es / pt / it
    "löschen", "entfernen", "senden", "bezahlen", "überweisen", "supprimer", "envoyer", "payer", "effacer",
    "eliminar", "borrar", "enviar", "pagar", "transferir", "excluir", "apagar", "cancella", "elimina", "invia",
    # hi / ta / bn (common UI words)
    "हटाएं", "हटाएँ", "मिटाएं", "भेजें", "भुगतान", "स्थानांतरण", "நீக்கு", "அனுப்பு", "মুছুন", "পাঠান",
    # zh / ja / ko
    "删除", "发送", "支付", "转账", "削除", "送信", "支払", "삭제", "전송", "결제",
]
_DESTRUCTIVE_RE = re.compile("|".join(re.escape(w) for w in sorted(DESTRUCTIVE, key=len, reverse=True)), re.I)
DIALOG_HINTS = re.compile(r"are you sure|confirm|warning|permanently|cannot be undone|can't be undone|"
                          r"irreversible|delete|overwrite|replace|unsaved|discard", re.I)
# Buttons that answer a dialog. A fast path never sees the dialog text, so it never presses these on its own.
SETTINGS_APPS = re.compile(r"applicationframehost|systemsettings|control\.exe|gnome-control-center|systemsettings5", re.I)


def is_switch(el) -> bool:
    """An on/off switch or tick box (Windows reports its switches as plain buttons: the id gives them away)."""
    return el.role in ("checkbox", "toggle", "switch") or "toggle" in (getattr(el, "automation_id", "") or "").lower()


def names_it(label: str, user_text: str) -> bool:
    """Did the person's own words mention this control? "Turn off bluetooth" names the Bluetooth switch."""
    said = {w[:5] for w in tokens(user_text)}
    return any(w[:5] in said for w in tokens(label) if w not in STOPWORDS)


def answer_word(label: str) -> str:
    """A button's label reduced to the word it says: full-width letters, mnemonic marks (&OK), zero-width characters,
    a trailing (Y) or '...' and punctuation are removed, so small spelling tricks don't hide a dialog answer."""
    import unicodedata
    t = unicodedata.normalize("NFKC", label or "")
    t = "".join(c for c in t if unicodedata.category(c) not in ("Cf", "Cc"))
    t = re.sub(r"\(\s*&?\w\s*\)\s*$", "", t).replace("&", "").replace("_", "")
    return t.strip().lower().rstrip(".!…>").strip()


DIALOG_ANSWERS = ("ok", "okay", "yes", "sure", "continue", "proceed", "apply", "accept", "agree", "allow", "next",
                  "finish", "confirm", "submit", "install", "run", "got it", "yes, i'm sure", "y", "n", "no", "retry",
                  "ignore", "abort", "replace", "keep", "keep both", "close", "allow once", "allow always", "always allow",
                  "proceed anyway", "continue anyway", "run anyway", "enable", "trust", "grant", "grant access", "i agree",
                  "accept all", "accept cookies", "understood", "install now", "update now", "apply now", "apply changes",
                  "agree and continue", "ok, got it", "save changes", "don't save",
                  "ja", "oui", "si", "sí", "sim", "да", "はい", "确定", "確認", "예", "ठीक है", "हाँ", "சரி")
RISKY_KEYS = {"enter", "delete", "shift+delete", "alt+f4", "ctrl+w", "ctrl+enter", "ctrl+shift+delete",
              "ctrl+d", "ctrl+shift+w", "ctrl+q", "space", "y", "ctrl+m", "ctrl+j", "kp_enter", "numpad_enter",
              "keypad_enter", "numpadenter", "return"}
DENY_KEYS = {"super+r", "super+x", "super+l", "ctrl+alt+t", "ctrl+shift+esc", "alt+sysrq"}
COMMAND_APPS = re.compile(r"(cmd\.exe|powershell|pwsh|windowsterminal|wt\.exe|conhost|bash|zsh|fish|"
                          r"gnome-terminal|konsole|xterm|alacritty|kitty|tilix|terminator|wezterm|putty|mobaxterm|"
                          r"ssms|sqldeveloper|dbeaver|psql|mysql|toad)", re.I)
BROWSER_APPS = re.compile(r"chrome|msedge|firefox|brave|opera|vivaldi|chromium|safari", re.I)
BROWSER_BAR = re.compile(r"address and search bar|address bar|location bar|search or (type|enter)", re.I)
ADDRESS_NAMES = re.compile(r"address|url|location bar|search or (type|enter) (a )?(web )?address|run|open:", re.I)


_SEND_LABEL = re.compile(r"send|reply|reply all|send now|post|enviar|envoyer|senden|invia|भेजें|அனுப்பு|发送|送信|전송", re.I)
_ASKED_SEND = re.compile(r"\b(send|reply|respond|answer|dm|post|tweet|forward|email (him|her|them|back)|"
                         r"mail (him|her|them|back)|message (him|her|them|back))\b", re.I)


def asked_to_send(user_text: str) -> bool:
    """The user's own words ask for a message to go out ("reply hi to …", "send this to …"). Then pressing Send is the
    task, not a surprise. Paying, deleting and the like are never covered by this."""
    return bool(user_text and _ASKED_SEND.search(user_text))


def _luhn(d: str) -> bool:
    s, alt = 0, False
    for ch in reversed(d):
        n = int(ch)
        if alt:
            n *= 2
            if n > 9:
                n -= 9
        s += n
        alt = not alt
    return s % 10 == 0


_V_D = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
        [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
        [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
        [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]]
_V_P = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
        [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
        [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]]


def _verhoeff(d: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(d)):
        c = _V_D[c][_V_P[i % 8][int(ch)]]
    return c == 0


_SECRET_PATTERNS = [
    ("PAN", re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")),
    ("IFSC", re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")),
    ("UPI ID", re.compile(r"\b[\w.\-]{2,}@(?:ok\w+|ybl|ibl|axl|paytm|upi|apl|sbi|icici|hdfc\w*|axis\w*)\b", re.I)),
    ("JWT", re.compile(r"\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}\b")),
    ("AWS key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("API key", re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}\b")),
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
]


def find_secrets(text: str) -> list[str]:
    found = []
    for name, pat in _SECRET_PATTERNS:
        if pat.search(text):
            found.append(name)
    for m in re.finditer(r"(?<!\d)\d(?:[ -]?\d){11,18}(?!\d)", text):
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19 and _luhn(digits):
            found.append("card number")
        elif len(digits) == 12 and digits[0] not in "01" and _verhoeff(digits):
            found.append("Aadhaar number")
    for tok in re.findall(r"[A-Za-z0-9+/=_\-]{24,}", text):
        if _entropy(tok) > 4.0 and re.search(r"\d", tok) and re.search(r"[A-Za-z]", tok):
            found.append("high-entropy secret")
            break
    return sorted(set(found))


def looks_like_otp(text: str) -> bool:
    return bool(re.fullmatch(r"\s*\d{4,8}\s*", text))


def _entropy(s: str) -> float:
    counts: dict[str, int] = {}
    for ch in s:
        counts[ch] = counts.get(ch, 0) + 1
    return -sum(c / len(s) * math.log2(c / len(s)) for c in counts.values())


_SECRET_FIELD = re.compile(
    r"pass(word|code|phrase|wort)?\b|\bpin\b|cvv|cvc|\botp\b|secret|security (code|answer)|"
    r"(verification|auth(entication)?|2fa|sms|one[- ]time|recovery|backup) (code|key)|\btoken\b|api[ _-]?key|"
    r"card (number|no)|kennwort|passwort|mot de passe|contrase|senha|parola|пароль|密码|密碼|パスワード|비밀번호|"
    r"पासवर्ड|கடவுச்சொல்", re.I)


def is_secret_field(name, extra=None) -> bool:
    """A field whose name says it holds a password, PIN, CVV or one-time code, or that the platform flagged as a
    password box: what it holds is never kept or sent. Names are matched in several languages; it is a name check,
    so an oddly named secret field can still slip through."""
    if isinstance(extra, dict) and extra.get("password"):
        return True
    return bool(name and _SECRET_FIELD.search(str(name)))


def redact(text: str) -> str:
    """Removes secrets before text leaves the machine (LLM prompts, the audit log)."""
    out = text
    for _name, pat in _SECRET_PATTERNS:
        out = pat.sub("[REDACTED]", out)
    out = re.sub(r"(?<!\d)\d(?:[ -]?\d){11,18}(?!\d)",
                 lambda m: "[REDACTED]" if (lambda d: (13 <= len(d) <= 19 and _luhn(d)) or
                                            (len(d) == 12 and _verhoeff(d)))(re.sub(r"\D", "", m.group(0)))
                 else m.group(0), out)

    def _tok(m):
        t = m.group(0)
        return "[REDACTED]" if _entropy(t) > 4.0 and re.search(r"\d", t) and re.search(r"[A-Za-z]", t) else t
    out = re.sub(r"[A-Za-z0-9+/=_\-]{24,}", _tok, out)
    out = re.sub(r"(?i)\b(password|passwd|pwd|pin|otp|passcode|secret)\b(\s*[:=]\s*|\s+is\s+)(\S+)",
                 lambda m: m.group(1) + m.group(2) + "[REDACTED]", out)
    return out


@dataclass
class Verdict:
    decision: str
    reason: str = ""
    tags: list = field(default_factory=list)


@dataclass
class GateContext:
    task: str = ""
    approved_targets: set = field(default_factory=set)   # element names approved in the preview
    user_text: str = ""                                  # the literal text the user typed (allowed to be typed out again)
    app_known: bool = False                              # mickey has history with this app
    last_action: Optional[Action] = None

    def copy(self) -> "GateContext":
        """An independent copy (a program gets its own, so its keys can't change the main loop's context)."""
        return GateContext(task=self.task, approved_targets=set(self.approved_targets), user_text=self.user_text,
                           app_known=self.app_known, last_action=self.last_action)


class Gate:
    def __init__(self, cfg: Optional[SafetyConfig] = None):
        self.cfg = cfg or SafetyConfig()

    def _dialog_present(self, obs: Observation) -> bool:
        title = obs.window.title if obs.window else ""
        texts = " ".join(e.name for e in obs.elements if e.role in ("text", "dialog", "window"))[:2000]
        roles = {e.role for e in obs.elements}
        return "dialog" in roles or bool(DIALOG_HINTS.search(title)) or bool(DIALOG_HINTS.search(texts))

    def blocked(self, window) -> bool:
        """mickey never controls or reads a blocked app (password managers by default), by app name or title."""
        if window is None:
            return False
        hay = f"{getattr(window, 'app', '')} {getattr(window, 'wclass', '')}".lower()
        return any(b.lower() in hay for b in self.cfg.blocked_apps if b)

    def check(self, action: Action, obs: Observation, ctx: GateContext) -> Verdict:
        app = obs.window.app if obs.window else ""
        tags: list[str] = []
        if any(b.lower() in app.lower() for b in self.cfg.blocked_apps if b):
            return Verdict(BLOCK, f"mickey never controls {app}, because it's on the blocked list.", ["blocked_app"])
        if any(g.lower() in app.lower() for g in self.cfg.guide_only_apps if g) and action.type not in ("move", "wait", "done", "ask"):
            return Verdict(BLOCK, f"{app} is set to Guide only. I'll point, and you click.", ["guide_only"])
        if action.type in ("done", "ask", "wait", "move"):
            return Verdict(ALLOW)

        el: Optional[Element] = obs.by_id(action.target) if action.target else None
        if action.target and el is None:
            return Verdict(BLOCK, "That target isn't on screen any more.", ["stale_target"])
        if el is not None and not el.enabled:
            return Verdict(BLOCK, f"{el.label()} is disabled.", ["disabled"])
        if action.point and obs.window and not obs.window.rect.contains(*action.point) and action.type != "focus_window":
            return Verdict(CONFIRM, "This click is outside the window you're working in.", ["outside_window"])

        dialog = self._dialog_present(obs)
        label = (el.name if el else "") or ""
        reasons: list[str] = []

        if action.type == "key":
            from ..platform.base import parse_combo
            try:
                combo = "+".join(parse_combo(action.text))   # the same normalization execution uses (Win+R → super+r)
            except ValueError:
                return Verdict(BLOCK, f"I don't understand the key combination {action.text!r}.", ["bad_key"])
            if combo in DENY_KEYS and combo not in [_norm_combo(k) for k in self.cfg.allow_keys]:
                return Verdict(BLOCK, f"{action.text} opens system-level tools, so it's blocked by default.", ["deny_key"])
            # Enter right after typing the address the user asked for, in a browser, just opens the page.
            la = ctx.last_action
            after_url = bool(combo == "enter" and la is not None and la.type == "type" and BROWSER_APPS.search(app)
                             and not COMMAND_APPS.search(app) and (la.text or "").strip()
                             and (la.text or "").strip() in ctx.user_text)
            # Plain Enter in a search box or a form field is everyday typing, not a decision: it is only checked when a
            # dialog is open (it would answer it) or on a command surface (below). Keys that close, delete or send are
            # always checked, unless sending is exactly what the user asked for.
            closing = combo in ("shift+delete", "alt+f4", "ctrl+w", "ctrl+shift+w", "ctrl+q", "ctrl+shift+delete")
            sending = combo in ("ctrl+enter", "ctrl+m", "ctrl+j") and not asked_to_send(ctx.user_text)
            # Enter after typing a web address the user never gave would open it: still checked
            from .launch import normalize_url
            unasked_address = bool(combo == "enter" and la is not None and la.type == "type"
                                   and normalize_url((la.text or "").strip())
                                   and (la.text or "").strip() not in ctx.user_text)
            if combo in RISKY_KEYS and not after_url and (dialog or closing or sending or unasked_address):
                reasons.append(f"{action.text} may confirm or close something")
                tags.append("risky_key")
            if combo == "enter" and ctx.last_action and ctx.last_action.type == "type" and COMMAND_APPS.search(app):
                reasons.append("this will run a command")
                tags.append("command_surface")

        if action.type in ("click", "double_click", "right_click"):
            if label and _DESTRUCTIVE_RE.search(label) and not (_SEND_LABEL.fullmatch(answer_word(label))
                                                                 and asked_to_send(ctx.user_text) and not dialog):
                reasons.append(f"“{label[:40]}” looks irreversible")
                tags.append("destructive_label")
            elif dialog and el is not None and el.role in ("button", "text") and answer_word(label) in DIALOG_ANSWERS:
                reasons.append("it answers a confirmation dialog")
                tags.append("dialog_answer")
            elif el is not None and SETTINGS_APPS.search(app) and is_switch(el) and not names_it(label, ctx.user_text):
                reasons.append(f"“{label[:40]}” is a Windows setting you didn't mention")
                tags.append("unasked_switch")
            elif el is not None and not label.strip() and el.role in ("button", "icon"):
                reasons.append("I can't tell what this unlabeled button does")
                tags.append("unnamed_icon")

        if action.type == "type":
            secrets = find_secrets(action.text)
            in_user_text = action.text.strip() and action.text.strip() in ctx.user_text
            if secrets and not in_user_text:
                return Verdict(BLOCK, f"I won't type something that looks like a {secrets[0]}. Type it yourself.",
                               ["secret"])
            if secrets:
                reasons.append(f"this contains a {secrets[0]}")
                tags.append("secret_from_user")
            if looks_like_otp(action.text) and not in_user_text:
                reasons.append("this looks like a one-time code")
                tags.append("otp")
            if "\n" in action.text or "\r" in action.text:
                # typing a newline presses Enter: it can submit a form or run a command, so it's checked like Enter
                if dialog or not ctx.app_known or COMMAND_APPS.search(app):
                    reasons.append("the text ends a line, which presses Enter")
                    tags.append("risky_key")
            # Opening a web address the user asked for in a browser's own address bar is ordinary navigation, not a
            # command. Anything else (terminals, the Run box, text the user didn't ask for) still asks.
            plain_navigation = bool(el is not None and BROWSER_APPS.search(app) and BROWSER_BAR.search(el.name or "")
                                    and in_user_text and not COMMAND_APPS.search(app))
            if not plain_navigation and (COMMAND_APPS.search(app) or
                                         (el is not None and ADDRESS_NAMES.search(el.name or ""))):
                reasons.append("this field runs commands or opens addresses")
                tags.append("command_surface")
            # Text the model wrote itself (a search query, a short reply) is normal. It is only checked where it could
            # answer a dialog; command surfaces and address fields are checked above whoever wrote the text.
            if (dialog and not in_user_text and len(action.text) > 0 and ctx.user_text
                    and not _derivable(action.text, ctx)):
                reasons.append("this text didn't come from your request")
                tags.append("untrusted_text")

        if ctx.approved_targets and el is not None and label and action.source == "llm":
            if not in_plan(label, ctx.approved_targets):
                reasons.append("this step wasn't in the plan you approved")
                tags.append("plan_drift")

        if _DESTRUCTIVE_RE.search(ctx.task or "") and action.type in ("click", "key", "double_click") and dialog:
            reasons.append("the task is destructive and a dialog is open")
            tags.append("destructive_task")

        if reasons:
            return Verdict(CONFIRM, "Check this: " + "; ".join(reasons) + ".", tags)
        return Verdict(ALLOW, "", tags)


def _norm_combo(k: str) -> str:
    from ..platform.base import parse_combo
    try:
        return "+".join(parse_combo(k))
    except ValueError:
        return k.lower()


def _close(a: str, b: str) -> bool:
    a, b = a.strip().lower(), b.strip().lower()
    return a == b or (len(a) > 2 and (a in b or b in a))


# Words that never identify a control: articles, prepositions, and the generic verbs plans start with.
STOPWORDS = frozenset("""a an the and or but to of in on at for with from into onto by as is are be it its this that
these those then than so if my your our their his her me you we they all any some each up out off over via per
click press tap select choose type go use button field box step steps please now""".split())
_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)


def tokens(text: str) -> list[str]:
    """Whole-word tokens (lower case) with stopwords and single characters removed. One-digit and two-digit numbers
    are dropped too: they are prices, counters and OCR noise more often than they name a control."""
    out = []
    for t in _TOKEN.findall((text or "").lower()):
        if t in STOPWORDS or len(t) < 2 or (t.isdigit() and len(t) < 3):
            continue
        if len(t) > 3 and t.endswith("s") and not t.endswith("ss") and not t.isdigit():
            t = t[:-1]          # "Invoices" and "invoice" are the same word; still whole-token, not substring
        out.append(t)
    return out


def plan_terms(steps: list, targets=(), elements=()) -> set:
    """What a plan the user approved refers to (review #3). Entries are phrases: the element names the planner said
    the plan uses, names of on-screen elements every word of which appears in the plan, and, as a fallback, each
    remaining content word of the plan on its own. Matching is by whole tokens (see `in_plan`), never substrings."""
    raw = " ".join(str(s) for s in steps).lower()
    text_toks = set(tokens(raw))
    out: set = set()
    for t in targets or ():
        if tokens(str(t)) or _short_in(str(t), raw):
            out.add(str(t))
    for e in elements or ():
        name = getattr(e, "name", "") or ""
        et = tokens(name)
        if (et and set(et) <= text_toks) or (not et and _short_in(name, raw)):
            out.add(name)
    out |= text_toks
    return out


def _short_in(name: str, text: str) -> bool:
    """A short label that `tokens` drops ("7", "=", "+") is in the plan only if it appears in the step text as a
    standalone token, exactly. Keypads and calculators are made of such labels."""
    n = name.strip().lower()
    if not n or len(n) > 3 or tokens(n):
        return False
    return re.search(rf"(?<![\w]){re.escape(n)}(?![\w])", text) is not None


def in_plan(label: str, approved) -> bool:
    """Whether a control's label is something the approved plan refers to.
    * the label equals an approved phrase (token for token), or
    * every token of a multi-word approved phrase appears in the label, or
    * enough of the label's own tokens are plan words: all of them for one- and two-word labels, half for longer
      ones (list rows like "INV-1001 Globex $1,200.00" carry extra columns)."""
    lt = tokens(label)
    if not lt:
        n = (label or "").strip().lower()      # short labels: exact match to a phrase plan_terms approved
        return bool(n) and len(n) <= 3 and any(str(a).strip().lower() == n for a in approved or ())
    ls = set(lt)
    words: set = set()
    for a in approved or ():
        at = tokens(str(a))
        if not at:
            continue
        if at == lt:
            return True
        if len(at) > 1 and set(at) <= ls:
            return True
        if len(at) == 1:
            words.add(at[0])
    hits = sum(1 for t in ls if t in words)
    return hits == len(ls) if len(ls) <= 2 else hits * 2 >= len(ls)


def _derivable(text: str, ctx: GateContext) -> bool:
    """Whether typed text plausibly comes from the user's own request (words, numbers, quoted strings)."""
    words = re.findall(r"\w+", text.lower())
    if not words:
        return True
    src = (ctx.user_text + " " + ctx.task).lower()
    return sum(1 for w in words if w in src) / len(words) >= 0.6
