"""Reading and filling in the fields of PDF forms.

Only the value of a field is changed. ``Widget.update`` of PyMuPDF would also replace the
design that the author of the form gave it.
"""

import re

import fitz


mupdf = fitz.mupdf
READ_ONLY = 1
MULTILINE = 1 << 12
PASSWORD = 1 << 13
EDITABLE = 1 << 18  # A drop-down list that also accepts typed text.
HIDDEN = 2 | 32  # Hidden, or not shown on screens.
KINDS = {
    fitz.PDF_WIDGET_TYPE_TEXT: "text",
    fitz.PDF_WIDGET_TYPE_CHECKBOX: "check",
    fitz.PDF_WIDGET_TYPE_RADIOBUTTON: "radio",
    fitz.PDF_WIDGET_TYPE_COMBOBOX: "choice",
    fitz.PDF_WIDGET_TYPE_LISTBOX: "list",
}
CHOSEN_LINE = b"0.65 0.8 0.92 rg"


def describe(document, page, widget):
    """Return what the window needs to know about a field, or None if it cannot be filled in."""
    kind = KINDS.get(widget.field_type)
    flags = widget.field_flags or 0
    if kind is None or flags & READ_ONLY or (
        mupdf.pdf_annot_flags(widget._annot) & HIDDEN
    ):
        return None
    state = document.xref_get_key(widget.xref, "AS")[1]
    choices = [
        tuple(choice) if isinstance(choice, (tuple, list)) else (choice, choice)
        for choice in (widget.choice_values or ())
    ] if kind in ("choice", "list") else []
    align = document.xref_get_key(widget.xref, "Q")[1]
    value = widget.field_value
    return {
        "xref": widget.xref,
        "name": widget.field_name,
        "kind": kind,
        "rect": (widget.rect * page.rotation_matrix).normalize(),
        "value": (
            state not in ("/Off", "null") if kind in ("check", "radio")
            else value if isinstance(value, str) else ""
        ),
        "choices": choices,  # (stored value, shown text)
        "multiline": bool(flags & MULTILINE),
        "password": bool(flags & PASSWORD) and kind == "text",
        "editable": bool(flags & EDITABLE) and kind == "choice",
        "limit": widget.text_maxlen or 0 if kind == "text" else 0,
        "size": widget.text_fontsize or 0,
        "align": {"1": "center", "2": "right"}.get(align, "left"),
        # The same field can appear in several places, which all show its value.
        "shared": kind != "radio" and document.xref_get_key(widget.xref, "Parent")[0] == "xref"
        and document.xref_get_key(widget.xref, "T")[0] == "null",
    }


def page_fields(document, page_index):
    """Describe the fields of a page that can be filled in, in the order of the form."""
    if not document.is_form_pdf:
        return []
    page = document[page_index]
    fields = (describe(document, page, widget) for widget in page.widgets())
    return [field for field in fields if field is not None]


def fill(document, page_index, xref, value):
    """Give a text or choice field a value, or switch a box on or off."""
    page = document[page_index]
    widget = next(widget for widget in page.widgets() if widget.xref == xref)
    field = describe(document, page, widget)
    if field is None:
        raise ValueError("This field cannot be changed.")
    if field["kind"] in ("check", "radio"):
        if field["value"] != bool(value):
            mupdf.pdf_toggle_widget(widget._annot)
    elif field["kind"] == "text":
        text = value[:field["limit"]] if field["limit"] else value
        if not mupdf.pdf_set_text_field_value(widget._annot, text):
            raise ValueError("The form does not accept this text.")
    else:
        choose(document, page, widget, field, value)
    mupdf.pdf_update_page(fitz._as_pdf_page(page))
    forget_xfa(document)


def choose(document, page, widget, field, value):
    shown = dict(field["choices"]).get(value, value)
    # The field is drawn with the text it is given, so it is drawn before the value is stored.
    mupdf.pdf_set_choice_field_value(widget._annot, shown)
    mupdf.pdf_update_page(fitz._as_pdf_page(page))
    if shown != value:
        holder = widget.xref
        if document.xref_get_key(holder, "V")[0] == "null" and field["shared"]:
            holder = int(document.xref_get_key(holder, "Parent")[1].split()[0])
        document.xref_set_key(holder, "V", fitz.get_pdf_str(value))
    if field["kind"] == "list":
        stored = [choice[0] for choice in field["choices"]]
        document.xref_set_key(
            widget.xref, "I", f"[{stored.index(value)}]" if value in stored else "null"
        )
        if value in stored:
            mark_line(document, widget.xref, stored.index(value), field["rect"])


def mark_line(document, xref, index, rect):
    """Colour the chosen line of a list, which MuPDF draws like the others."""
    kind, target = document.xref_get_key(xref, "AP/N")
    if kind != "xref":
        return
    target = int(target.split()[0])
    drawing = document.xref_stream(target)
    lines = re.search(rb"BT\n[^\n]*\n[\d.]+ ([\d.]+) Td\n0 -([\d.]+) Td", drawing)
    if lines is None:
        return
    top, height = float(lines[1]), float(lines[2])
    bottom = top - height * (index + 1) - height * 0.25
    bar = b"q %s 1 %.2f %.2f %.2f re f Q\n" % (
        CHOSEN_LINE, bottom, max(rect.width, rect.height) - 2, height
    )
    at = lines.start()
    document.update_stream(target, drawing[:at] + bar + drawing[at:])


def forget_xfa(document):
    """Remove the second, XML copy of a form: Adobe Reader would show its old values."""
    catalog = document.pdf_catalog()
    kind, value = document.xref_get_key(catalog, "AcroForm")
    holder, key = (int(value.split()[0]), "XFA") if kind == "xref" else (catalog, "AcroForm/XFA")
    if document.xref_get_key(holder, key)[0] != "null":
        document.xref_set_key(holder, key, "null")
