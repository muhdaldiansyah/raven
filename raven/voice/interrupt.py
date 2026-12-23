"""What to do when somebody talks while Raven is answering. Exact words decide, without the model.

Ported from VoiceLab's interruption policy for Indonesian, Malay and English. Anything that is not clearly
an acknowledgement or a command counts as a new message, so a correction always gets through.
"""
from difflib import SequenceMatcher
import re

FILLERS = {"eh", "ah", "oh", "uh", "um", "er", "hm", "hmm", "mm", "mmm", "mhm", "aha", "he", "heeh"}
AGREEMENT = {"iya", "ya", "yah", "oke", "ok", "okay", "baik", "baiklah", "sip", "siap", "paham", "faham", "mengerti",
             "ngerti", "betul", "benar", "setuju", "gitu", "yes", "yeah", "yep", "yup", "sure", "right", "alright",
             "cool", "nice"}
AGREEMENTS = {"got it", "i see", "uh huh", "all right", "i understand", "makes sense", "sounds good"}
POLITE = {"tolong", "raven", "ya", "dong", "deh", "dulu", "saja", "aja", "please"}
STOP = {"stop", "berhenti", "henti", "hentikan", "cukup", "sudah cukup", "udah cukup", "diam", "sudah", "udah", "batal",
        "batalkan", "ga jadi", "gak jadi", "nggak jadi", "tidak jadi", "tak jadi", "lupakan", "cancel", "enough",
        "quiet", "be quiet", "shut up", "never mind", "nevermind", "stop it", "stop talking", "forget it"}
HOLD = {"tunggu", "sebentar", "bentar", "tunggu sebentar", "tunggu bentar", "kejap", "sekejap", "nanti", "jeda", "tahan",
        "wait", "wait a second", "wait a minute", "wait a moment", "hold", "hold on", "hang on", "one second",
        "one moment", "just a second", "just a moment", "pause"}
RESUME = {"lanjut", "lanjutkan", "lanjut lagi", "teruskan", "teruskan lagi", "sambung", "sambung lagi", "silakan lanjut",
          "silakan lanjutkan", "silakan teruskan", "boleh lanjut", "resume", "continue", "go on", "go ahead",
          "keep going", "carry on"}


def words_of(text: str) -> list[str]:
    words = re.sub(r"[^\w\s']", " ", text.casefold()).split()
    return [re.sub(r"(\w)\1{2,}", r"\1", word) for word in words]  # "iyaaa" is "iya"


def _strip(words: list[str], extra: set[str]) -> str:
    start, end = 0, len(words)
    while start < end and words[start] in extra:
        start += 1
    while end > start and words[end - 1] in extra:
        end -= 1
    return " ".join(words[start:end])


def is_echo(words: list[str], said: list[str]) -> bool:
    """The canceller missed something: these are Raven's own words, in Raven's order."""
    if len(words) < 3:
        return False
    blocks = SequenceMatcher(None, words, said, autojunk=False).get_matching_blocks()
    return sum(block.size for block in blocks) >= 0.8 * len(words)


def nothing_said(text: str, seconds: float) -> bool:
    """Only a filler, or a short sound that the recognizer turned into another script."""
    return all(word in FILLERS for word in words_of(text)) or (
        seconds < 2 and not re.search(r"[a-z]", text.casefold()))


def interruption(text: str, seconds: float, said: str = "") -> str:
    """"ignore", "resume", "hold", "stop" or "ask" (a new message that replaces the answer)."""
    words = words_of(text)
    if nothing_said(text, seconds) or is_echo(words, words_of(said)):
        return "ignore"
    if "?" not in text:
        for phrase in (" ".join(words), _strip(words, POLITE), _strip(words, POLITE | AGREEMENT | FILLERS)):
            for action, phrases in (("stop", STOP), ("hold", HOLD), ("resume", RESUME)):
                if phrase in phrases or (phrase and all(word in phrases for word in phrase.split())):  # "stop, stop"
                    return action
        agreeing = AGREEMENT | FILLERS
        if seconds <= 2.5 and len(words) <= 3 and (
                all(word in agreeing for word in words) or _strip(words, agreeing) in AGREEMENTS):
            return "ignore"
    if len(words) == 1 and len(words[0]) <= 2:
        return "ignore"
    return "ask"
