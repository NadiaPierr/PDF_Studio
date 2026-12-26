"""Repair words in which the Greek OCR model mixed Greek and Latin lookalike letters."""

import re


LATIN_TO_GREEK = dict(zip("ABEZHIKMNOPTYXaikopuvx\u00b5", "ΑΒΕΖΗΙΚΜΝΟΡΤΥΧαικορυνχμ"))
GREEK_TO_LATIN = dict(zip("ΑΒΕΖΗΙΚΜΝΟΡΤΥΧαδεηιίκνορυχ", "ABEZHIKMNOPTYXadeniikvopux"))
FOLD_TO_LATIN = str.maketrans(GREEK_TO_LATIN)

WORD = re.compile(r"[^\W\d_]+")
GREEK = re.compile(r"[\u0370-\u03ff\u1f00-\u1fff]")
LATIN = re.compile(r"[A-Za-z]")
# Codes, e-mail addresses, URLs, paths and file names must stay exactly as read.
PROTECTED_TOKEN = re.compile(r"[\d@\\_]|://|www\.|[^\W\d_]{2,}\.[^\W\d_]{2,}", re.IGNORECASE)
# Greek articles read as a lone Latin letter, recognizable only from the next word.
LONE_ARTICLE = re.compile(r"(?<!\S)[HOo](?=\s+[\u0370-\u03ff\u1f00-\u1fff]{2})")


def convert_word(word, mapping, target):
    """Return the word entirely in the target script, or None if a letter has no lookalike."""
    converted = "".join(char if target.match(char) else mapping.get(char, "\0") for char in word)
    return None if "\0" in converted else converted


def unify_word(match):
    word = match.group()
    if not GREEK.search(word) or not (LATIN.search(word) or "\u00b5" in word):
        return word
    # Greek is tried first because it is the document language. A word containing
    # letters exclusive to both scripts is left alone rather than half-converted.
    return (convert_word(word, LATIN_TO_GREEK, GREEK)
            or convert_word(word, GREEK_TO_LATIN, LATIN)
            or word)


def fix_mixed_scripts(text):
    """Give each mixed Greek/Latin word a single script, preserving all whitespace."""
    parts = re.split(r"(\s+)", text)
    for index, part in enumerate(parts):
        if part and not PROTECTED_TOKEN.search(part):
            parts[index] = WORD.sub(unify_word, part)
    return LONE_ARTICLE.sub(lambda match: LATIN_TO_GREEK[match.group()], "".join(parts))


def fix_mixed_scripts_html(html):
    """Correct table text without touching tags or attributes."""
    return "".join(part if part.startswith("<") else fix_mixed_scripts(part)
                   for part in re.split(r"(<[^>]+>)", html))


def script_insensitive_key(text):
    """Compare texts regardless of whitespace and of which lookalike letter was used."""
    return "".join(text.split()).translate(FOLD_TO_LATIN)
