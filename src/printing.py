"""Print pages of an open PDF on a Windows printer."""

from collections import namedtuple
import ctypes

import fitz
from PIL import Image, ImageWin


MAX_DPI = 300  # Finer pictures only make the print job larger.
MAX_PIXELS = 40_000_000
CANCELLED = 1223  # Windows error for a "Save as" window of the printer that was closed.

# Sizes in printer dots. The offset is the margin where the printer cannot print.
Sheet = namedtuple("Sheet", "width height left top print_width print_height dpi_x dpi_y")


class PrintCancelled(Exception):
    """Raised when the user closes a window that the printer itself shows."""


class DocInfo(ctypes.Structure):
    _fields_ = [
        ("size", ctypes.c_int), ("title", ctypes.c_wchar_p), ("output", ctypes.c_wchar_p),
        ("datatype", ctypes.c_wchar_p), ("type", ctypes.c_uint32),
    ]


def start_document(dc, title, output):
    """Start a print job without stopping the other threads.

    ``win32print.StartDoc`` would freeze the window for as long as the printer shows
    one of its own.
    """
    start = ctypes.WinDLL("gdi32", use_last_error=True).StartDocW
    start.argtypes = [ctypes.c_void_p, ctypes.POINTER(DocInfo)]
    info = DocInfo(ctypes.sizeof(DocInfo), title, output, None, 0)
    if start(int(dc), ctypes.byref(info)) <= 0:
        error = ctypes.get_last_error()
        if error == CANCELLED:
            raise PrintCancelled
        raise ctypes.WinError(error)


def list_printers():
    """Return (names, default name); the default is None without printers."""
    import pywintypes
    import win32print

    kinds = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
    names = sorted(
        (printer["pPrinterName"] for printer in win32print.EnumPrinters(kinds, None, 4)),
        key=str.casefold,
    )
    try:
        default = win32print.GetDefaultPrinter()
    except (pywintypes.error, RuntimeError):
        default = None
    return names, default if default in names else (names[0] if names else None)


def place_page(page_width, page_height, sheet, fit):
    """Return (quarter turn needed, box in dots from the printable corner)."""
    turned = (page_width - page_height) * (sheet.width - sheet.height) < 0
    if turned:
        page_width, page_height = page_height, page_width
    width, height = page_width / 72 * sheet.dpi_x, page_height / 72 * sheet.dpi_y
    if fit:
        scale = min(sheet.print_width / width, sheet.print_height / height)
        width, height = width * scale, height * scale
        left, top = (sheet.print_width - width) / 2, (sheet.print_height - height) / 2
    else:
        left = (sheet.width - width) / 2 - sheet.left
        top = (sheet.height - height) / 2 - sheet.top
    return turned, tuple(round(value) for value in (left, top, left + width, top + height))


def page_picture(page, box, turned, sheet, gray):
    """Render a page for a box on paper."""
    width = box[3] - box[1] if turned else box[2] - box[0]
    zoom = width / page.rect.width * min(1, MAX_DPI / max(sheet.dpi_x, sheet.dpi_y))
    zoom = min(zoom, (MAX_PIXELS / (page.rect.width * page.rect.height)) ** 0.5)
    pixmap = page.get_pixmap(
        matrix=fitz.Matrix(zoom, zoom), alpha=False,
        colorspace=fitz.csGRAY if gray else fitz.csRGB,
    )
    picture = Image.frombytes(
        "L" if gray else "RGB", (pixmap.width, pixmap.height), pixmap.samples
    ).convert("RGB")
    return picture.transpose(Image.Transpose.ROTATE_90) if turned else picture


class Printer:
    """A printer with the settings that the next job will use."""

    def __init__(self, name):
        import win32con
        import win32print

        self.name = name
        handle = win32print.OpenPrinter(name)
        try:
            port = win32print.GetPrinter(handle, 2)["pPortName"]
            # The user's own defaults for this printer, such as the paper size.
            self.settings = win32print.GetPrinter(handle, 2)["pDevMode"]
            personal = win32print.GetPrinter(handle, 9)["pDevMode"]
            self.settings = personal or self.settings
        finally:
            win32print.ClosePrinter(handle)
        if self.settings is None:
            raise OSError("The printer driver did not answer.")

        def ability(kind):
            return win32print.DeviceCapabilities(name, port, kind)

        self.two_sided = ability(win32con.DC_DUPLEX) == 1
        self.color = ability(win32con.DC_COLORDEVICE) == 1
        self.max_copies = max(ability(win32con.DC_COPIES), 1)

    def choose_settings(self, window):
        """Show the printer's own window. Return False when it was cancelled."""
        import win32con
        import win32print

        handle = win32print.OpenPrinter(self.name)
        try:
            answer = win32print.DocumentProperties(
                window, handle, self.name, self.settings, self.settings,
                win32con.DM_IN_BUFFER | win32con.DM_OUT_BUFFER | win32con.DM_IN_PROMPT,
            )
        finally:
            win32print.ClosePrinter(handle)
        return answer == win32con.IDOK


class PrintJob:
    """Prints one page per call, so that a window can show progress in between."""

    def __init__(self, document, pages, printer, copies=1, two_sided=False, gray=False, fit=True):
        self.document, self.printer = document, printer
        self.gray, self.fit = gray, fit
        # Printers that cannot repeat a job get the pages several times.
        self.repeated = copies > printer.max_copies
        self.copies = 1 if self.repeated else copies
        self.pages = list(pages) * (copies if self.repeated else 1)
        self.two_sided = two_sided and printer.two_sided
        wide = sum(document[page].rect.width > document[page].rect.height for page in pages)
        self.landscape = wide * 2 > len(pages)
        self.printed = 0
        self.dc = None

    def start(self, title, output=None):
        """Open the job. *output* is a file for printers that write one."""
        import win32con
        import win32gui
        import win32print

        settings = self.printer.settings
        settings.Orientation = (
            win32con.DMORIENT_LANDSCAPE if self.landscape else win32con.DMORIENT_PORTRAIT
        )
        settings.Copies = self.copies
        settings.Collate = 1
        settings.Fields |= win32con.DM_ORIENTATION | win32con.DM_COPIES | win32con.DM_COLLATE
        if self.printer.two_sided:
            if not self.two_sided:
                settings.Duplex = win32con.DMDUP_SIMPLEX
            elif settings.Duplex not in (win32con.DMDUP_VERTICAL, win32con.DMDUP_HORIZONTAL):
                settings.Duplex = win32con.DMDUP_VERTICAL
            settings.Fields |= win32con.DM_DUPLEX
        if self.printer.color:
            settings.Color = (
                win32con.DMCOLOR_MONOCHROME if self.gray else win32con.DMCOLOR_COLOR
            )
            settings.Fields |= win32con.DM_COLOR

        self.dc = win32gui.CreateDC("WINSPOOL", self.printer.name, settings)
        self.sheet = Sheet(*(
            win32print.GetDeviceCaps(self.dc, number) for number in (
                win32con.PHYSICALWIDTH, win32con.PHYSICALHEIGHT,
                win32con.PHYSICALOFFSETX, win32con.PHYSICALOFFSETY,
                win32con.HORZRES, win32con.VERTRES, win32con.LOGPIXELSX, win32con.LOGPIXELSY,
            )
        ))
        try:
            start_document(self.dc, title, output)
        except Exception:
            self.close()
            raise

    def print_next(self):
        """Print a page. Return False when it was the last one."""
        import win32print

        page = self.document[self.pages[self.printed]]
        turned, box = place_page(page.rect.width, page.rect.height, self.sheet, self.fit)
        picture = page_picture(page, box, turned, self.sheet, self.gray)
        win32print.StartPage(self.dc)
        ImageWin.Dib(picture).draw(int(self.dc), box)
        win32print.EndPage(self.dc)
        self.printed += 1
        return self.printed < len(self.pages)

    def finish(self):
        import win32print

        win32print.EndDoc(self.dc)
        self.close()

    def cancel(self):
        import win32print

        if self.dc is not None:
            win32print.AbortDoc(self.dc)
            self.close()

    def close(self):
        import win32gui

        dc, self.dc = self.dc, None
        win32gui.DeleteDC(dc)
