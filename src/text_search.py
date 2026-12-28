"""Find text in PDF pages, ignoring case, accents and the Greek final sigma."""

import unicodedata

import fitz


def fold(text):
    """Simplify text for comparing. Return it with the source index of each character."""
    folded, sources = [], []
    for index, character in enumerate(text):
        if character.isspace():
            # Any run of spaces and line breaks counts as one space.
            if not folded or folded[-1] != " ":
                folded.append(" ")
                sources.append(index)
            continue
        if character.isascii():
            folded.append(character.lower())
            sources.append(index)
            continue
        for part in unicodedata.normalize("NFKD", character):
            if unicodedata.combining(part) or part == "\u00ad":
                continue
            # casefold() also turns the final sigma into a normal one.
            for simple in part.casefold():
                folded.append(simple)
                sources.append(index)
    return "".join(folded), sources


def page_characters(page):
    """Return (character, box, line number) for a page, added text boxes included.

    The boxes are plain tuples that ignore the page rotation.
    """
    characters = []
    line_number = 0
    for block in page.get_textpage().extractRAWDICT()["blocks"]:
        for line in block.get("lines", ()):
            for span in line["spans"]:
                characters += [
                    (character["c"], character["bbox"], line_number)
                    for character in span["chars"]
                ]
            characters.append(("\n", None, line_number))
            line_number += 1
    return characters


def fold_page(page):
    return fold("".join(character for character, _box, _line in page_characters(page)))[0]


def find_on_page(page, query):
    """Return the matches on a page, each as one view rectangle per line it covers."""
    query = fold(query)[0].strip()
    if not query:
        return []
    characters = page_characters(page)
    text, sources = fold("".join(character for character, _box, _line in characters))
    matches = []
    start = text.find(query)
    while start >= 0:
        end = start + len(query)
        lines = {}
        for index in range(sources[start], sources[end - 1] + 1):
            _character, box, line = characters[index]
            if box is not None:
                rect = fitz.Rect(box)
                lines[line] = lines[line] | rect if line in lines else rect
        matches.append([(rect * page.rotation_matrix).normalize() for rect in lines.values()])
        start = text.find(query, end)
    return matches
