"""Invisible text over the picture of a scanned page, so it can be searched and copied."""

from functools import lru_cache
from io import BytesIO

import fitz


FONT = "GlyphLessFont"  # The name other programs use too; it marks a page as read.
ADVANCE, ASCENT, DESCENT = 500, 800, -200


def has_text_layer(page):
    return any("glyphless" in str(font[3]).lower() for font in page.get_fonts())


@lru_cache(maxsize=1)
def empty_font():
    """Return a tiny font whose only glyph is blank."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.ttLib.tables._g_l_y_f import Glyph

    builder = FontBuilder(1000, isTTF=True)
    builder.setupGlyphOrder([".notdef", "blank"])
    builder.setupCharacterMap({0x20: "blank"})
    builder.setupGlyf({".notdef": Glyph(), "blank": Glyph()})
    builder.setupHorizontalMetrics({".notdef": (ADVANCE, 0), "blank": (ADVANCE, 0)})
    builder.setupHorizontalHeader(ascent=ASCENT, descent=DESCENT)
    builder.setupNameTable({"familyName": FONT, "styleName": "Regular", "psName": FONT})
    builder.setupOS2(sTypoAscender=ASCENT, sTypoDescender=DESCENT)
    builder.setupPost()
    buffer = BytesIO()
    builder.save(buffer)
    return buffer.getvalue()


def add_font(document):
    """Add a font in which every UTF-16 code is a blank glyph that still copies as text."""
    def add(source, stream=None):
        xref = document.get_new_xref()
        document.update_object(xref, source)
        if stream is not None:
            document.update_stream(xref, stream, new=True)
        return xref

    file = add(f"<</Length1 {len(empty_font())}>>", empty_font())
    glyphs = add("<<>>", b"\x00\x01" * 65536)
    unicode_map = add("<<>>", (
        b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
        b"/CIDSystemInfo <</Registry (Adobe) /Ordering (UCS) /Supplement 0>> def\n"
        b"/CMapName /Adobe-Identity-UCS def /CMapType 2 def\n"
        b"1 begincodespacerange <0000> <FFFF> endcodespacerange\n"
        b"1 beginbfrange <0000> <FFFF> <0000> endbfrange\n"
        b"endcmap CMapName currentdict /CMap defineresource pop end end"
    ))
    descriptor = add(
        f"<</Type/FontDescriptor/FontName/{FONT}/Flags 5/FontBBox[0 {DESCENT} {ADVANCE} {ASCENT}]"
        f"/ItalicAngle 0/Ascent {ASCENT}/Descent {DESCENT}/CapHeight {ASCENT}/StemV 80"
        f"/FontFile2 {file} 0 R>>"
    )
    descendant = add(
        f"<</Type/Font/Subtype/CIDFontType2/BaseFont/{FONT}/DW {ADVANCE}"
        "/CIDSystemInfo<</Registry(Adobe)/Ordering(Identity)/Supplement 0>>"
        f"/FontDescriptor {descriptor} 0 R/CIDToGIDMap {glyphs} 0 R>>"
    )
    return (
        f"<</Type/Font/Subtype/Type0/BaseFont/{FONT}/Encoding/Identity-H"
        f"/DescendantFonts[{descendant} 0 R]/ToUnicode {unicode_map} 0 R>>"
    )


def write_lines(page, lines, to_page, font):
    """Write lines on an unrotated page; *to_page* maps shown points to page points."""
    # Registering any font file is the reliable way into the page's resources.
    xref = page.insert_font(fontname="OcrText", fontbuffer=empty_font())
    page.parent.update_object(xref, font)
    to_pdf = to_page * page.transformation_matrix
    commands = ["q BT 3 Tr"]
    for line in lines:
        pieces = []
        for number, (word, corners) in enumerate(line):
            corners = [fitz.Point(corner) * to_pdf for corner in corners]
            if number:
                # The gap becomes a space, so programs do not join the words.
                before = pieces[-1][1]
                pieces.append((" ", [before[1], corners[0], corners[3], before[2]]))
            pieces.append((word, corners))
        for text, corners in pieces:
            commands.append(show_text(text, corners))
    commands.append("ET Q")
    page.wrap_contents()
    fitz.TOOLS._insert_contents(page, "\n".join(filter(None, commands)).encode("ascii"), 1)


def show_text(text, corners):
    """Return the command that stretches a text over four corners, or an empty string."""
    top_left, _top_right, bottom_right, bottom_left = corners
    along, up = bottom_right - bottom_left, top_left - bottom_left
    codes = text.encode("utf-16-be")
    length = len(codes) / 2 * ADVANCE / 1000
    if abs(along) < 0.01 or abs(up) < 0.01:
        return ""
    base = bottom_left + up * (-DESCENT / 1000)
    values = (along.x / length, along.y / length, up.x, up.y, base.x, base.y)
    return "/OcrText 1 Tf {} Tm <{}> Tj".format(
        " ".join(f"{value:.4f}" for value in values), codes.hex()
    )
