# PDF Studio

Version 0.3.0 (2026-12-28)

## Changelog

- 0.3.0: PDF forms can be filled in directly on the page. Added a signature tool: draw or import a signature once and place it on any page. Added printing. Scanned pages can be made searchable with OCR. Several pages can be selected in the thumbnails and moved, rotated, extracted or deleted together. Every button, the thumbnails and the items on a page can be used from the keyboard. Pages wider than the window can be scrolled sideways. Typing works right after clicking the page with the text tool.
- 0.2.0: Added a toolbar for editing PDFs: text, pictures, highlighting, underlining, strikeout, drawing and shapes, with undo and redo. Added page thumbnails for moving, rotating and deleting pages, text search that ignores accents and letter case, and text selection directly on the page. Password-protected PDFs can be opened and keep their protection when saved; a warning appears before creating an unprotected file from them. The theme, panels, window size and recent files are remembered. Only pages near the view are drawn, so long documents open and zoom faster. Added a Windows application and installer, with OCR as an optional extra.
- 0.1.12: Improved OCR accuracy on noisy scans by tuning text detection and disabling unreliable line-rotation detection. Page dewarping is now an option for photographed or curved pages. Greek OCR corrects words that mix Greek and Latin lookalike letters.
- 0.1.11: Improved dense prose reconstruction using justified flowing paragraphs, measured line pitch, narrow scan margins and a width-based serif font fallback.
- 0.1.10: Improved page positioning, paragraph gaps, physical image sizes and table widths to approximate source PDF layout in editable Word documents.
- 0.1.9: Restored OCR line breaks, fragment formatting, paragraph indents and line spacing from detected positions. Reduced extra spacing inside Word tables.
- 0.1.8: Reduced oversized OCR text by measuring individual letters when font matching fails and limiting body text to 11 pt when only layout geometry is available.
- 0.1.7: OCR combines text width and glyph height to estimate Word font sizes, including short numbers. Large discrepancies trigger a height-only fallback.
- 0.1.6: OCR estimates source font family, size, bold/italic styling, and text color using recognized text-line images and installed fonts. Uses the original scan for font measurement when document unwarping changes line geometry. Improved font sizing for hybrid-page regions and editable table cells, and inferred visual typography for searchable scans with invisible text layers.
- 0.1.5: Modernized workspace styling, added theme-aware line icons to tools, expandable sections, zoom and dialog actions, and enhanced the empty document preview.
- 0.1.4: Simplified sidebar, expandable PDF creation and organization tools, collapsible appearance settings, and streamlined document preview information.
- 0.1.3: Improved OCR color handling, faint-text detection, scan preprocessing, and recovery of recognized text when layout detection returns no blocks. Empty OCR pages retain the source image.
- 0.1.2: Previous release with scanned and hybrid PDF conversion.

Desktop εφαρμογή διαχείρισης και μετατροπής εγγράφων PDF, με σύγχρονο γραφικό περιβάλλον και υποστήριξη OCR για σαρωμένα έγγραφα.

## Δυνατότητες

- Προεπισκόπηση PDF με κύλιση, πλοήγηση και zoom
- Επεξεργασία PDF από γραμμή εργαλείων: κείμενο, εικόνες, επισήμανση, υπογράμμιση, διαγραφή κειμένου, ελεύθερη σχεδίαση και σχήματα, με αναίρεση/επανάληψη
- Υπογραφή: σχεδίαση ή εισαγωγή από φωτογραφία μία φορά και τοποθέτηση σε οποιαδήποτε σελίδα
- Εκτύπωση (Ctrl+P) με επιλογή σελίδων, αντιτύπων και διπλής όψης, μαζί με τις αλλαγές που δεν έχουν αποθηκευτεί
- Αναζήτηση κειμένου (Ctrl+F) χωρίς διάκριση τόνων και πεζών/κεφαλαίων
- Άνοιγμα και επεξεργασία PDF με κωδικό πρόσβασης, με διατήρηση της προστασίας και προειδοποίηση όταν ένα νέο αρχείο δεν θα την έχει
- Μικρογραφίες σελίδων για γρήγορη πλοήγηση, αναδιάταξη με σύρσιμο, περιστροφή, εξαγωγή και διαγραφή, μίας ή πολλών σελίδων μαζί (Ctrl+κλικ, Shift+κλικ)
- Συμπλήρωση φορμών PDF απευθείας στη σελίδα: κείμενο, πλαίσια ελέγχου, επιλογές και λίστες, με Tab από πεδίο σε πεδίο
- Πλήρης χρήση από το πληκτρολόγιο: Tab και βέλη για μετακίνηση, F6 για την επόμενη περιοχή, Space ή Enter για πάτημα
- Μετατροπή PDF σε επεξεργάσιμο Word (`.docx`)
- Αναζητήσιμα σαρωμένα PDF: το OCR προσθέτει αόρατο κείμενο πάνω στις σελίδες, για αναζήτηση, επιλογή και αντιγραφή
- Μετατροπή σαρωμένων ή υβριδικών PDF σε Word μέσω OCR
- Μετατροπή Word (`.doc`, `.docx`) σε PDF
- Δημιουργία PDF από εικόνες
- Συγχώνευση πολλών PDF και εξαγωγή επιλεγμένων σελίδων
- Επιλογή κειμένου απευθείας στη σελίδα, αντιγραφή με Ctrl+C και αποθήκευση σε αρχείο
- Πρόσφατα αρχεία και απομνημόνευση θέματος, πλαισίων και μεγέθους παραθύρου
- Drag & drop αρχείων και φωτεινό/σκοτεινό θέμα

## Απαιτήσεις

- Windows 10/11
- Python 3.10 ή νεότερη έκδοση, μόνο για εκτέλεση από τον κώδικα, για δημιουργία της εφαρμογής ή για OCR· η εγκατεστημένη εφαρμογή δεν τη χρειάζεται
- Για Word → PDF: Microsoft Word ή LibreOffice
- Για OCR: συμβατή NVIDIA GPU και οι απαιτούμενοι CUDA drivers
- Σύνδεση στο διαδίκτυο κατά την πρώτη χρήση OCR, για τη λήψη των μοντέλων

## Εγκατάσταση για ανάπτυξη

```powershell
git clone <repository-url>
cd "PDF Editor"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

> Το `requirements.txt` εγκαθιστά την GPU έκδοση του PaddlePaddle για CUDA 13.0. Βεβαιωθείτε ότι το σύστημά σας διαθέτει συμβατό NVIDIA driver.

## Εφαρμογή Windows

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

Δημιουργεί στον φάκελο `dist` την εφαρμογή (`PDF Studio\PDF Studio.exe`) και το πρόγραμμα εγκατάστασης (`PDF Studio Setup <έκδοση>.exe`). Για το πρόγραμμα εγκατάστασης χρειάζεται το [Inno Setup 6](https://jrsoftware.org/isinfo.php)· χωρίς αυτό, προσθέστε `-SkipInstaller`.

Η εγκατάσταση γίνεται μόνο για τον τρέχοντα χρήστη, χωρίς δικαιώματα διαχειριστή, και προσθέτει το PDF Studio στο «Άνοιγμα με» των αρχείων PDF. Επειδή το πρόγραμμα εγκατάστασης δεν έχει ψηφιακή υπογραφή, τα Windows μπορεί να εμφανίσουν προειδοποίηση.

Οι ρυθμίσεις, τα πρόσφατα αρχεία, η υπογραφή και το αρχείο σφαλμάτων (`errors.log`) βρίσκονται στον φάκελο `%APPDATA%\PDF Studio` και παραμένουν μετά την απεγκατάσταση.

Το OCR δεν περιλαμβάνεται, γιατί οι βιβλιοθήκες του είναι πολύ μεγάλες. Εγκαθίσταται ξεχωριστά από το κουμπί **Set up OCR** στην οθόνη μετατροπής σε Word. Αν υπάρχει ήδη περιβάλλον Python με τις βιβλιοθήκες, η εφαρμογή μπορεί να το χρησιμοποιήσει:

```powershell
powershell -ExecutionPolicy Bypass -File packaging\setup_ocr.ps1 -UsePython .venv\Scripts\python.exe
```

## Εκτέλεση από τον κώδικα

```powershell
python src/main.py
```

Ανοίξτε ένα PDF ή σύρετέ το στο παράθυρο της εφαρμογής και επιλέξτε την επιθυμητή ενέργεια από τη δεξιά στήλη. Από την αρχική οθόνη μπορείτε επίσης να δημιουργήσετε PDF από Word, εικόνες ή πολλά PDF. Το OCR υποστηρίζει ελληνικά, αγγλικά και κινεζικά.

## Έλεγχοι

```powershell
pytest
```

## Εκδόσεις

Ο αριθμός έκδοσης ορίζεται στο `src/version.py` και εμφανίζεται στον τίτλο του παραθύρου. Σε κάθε νέα έκδοση:

1. Αλλάξτε το `__version__` στο `src/version.py`.
2. Ενημερώστε τη γραμμή `Version` και προσθέστε εγγραφή στην αρχή του Changelog σε αυτό το αρχείο.
3. Εκτελέστε `pytest`: ο έλεγχος αποτυγχάνει αν οι αριθμοί διαφέρουν.
4. Εκτελέστε `packaging\build.ps1` για το νέο πρόγραμμα εγκατάστασης.
5. Μετά το commit, δημιουργήστε tag, π.χ. `git tag -a v0.3.0 -m "Version 0.3.0"`.

## Δομή έργου

```text
src/
  main.py                # Βασικές λειτουργίες και προεπισκόπηση
  ui_shell.py            # Γραφικό περιβάλλον: οθόνες, κεφαλίδα και στήλη εργαλείων
  ui_toolbar.py          # Γραμμή εργαλείων επεξεργασίας
  ui_forms.py            # Συμπλήρωση φορμών στη σελίδα
  ui_keyboard.py         # Χρήση από το πληκτρολόγιο
  ui_thumbnails.py       # Μικρογραφίες σελίδων
  ui_search.py           # Γραμμή αναζήτησης
  ui_signature.py        # Δημιουργία και τοποθέτηση υπογραφής
  ui_print.py            # Παράθυρο εκτύπωσης
  printing.py            # Αποστολή σελίδων στον εκτυπωτή
  ui_password.py         # Παράθυρο κωδικού πρόσβασης
  ui_dialog.py           # Κοινή βάση των παραθύρων διαλόγου
  signature.py           # Εικόνα υπογραφής: από σχέδιο ή φωτογραφία, αποθήκευση
  text_search.py         # Εύρεση κειμένου στις σελίδες
  settings.py            # Ρυθμίσεις και πρόσφατα αρχεία
  pdf_edits.py           # Αλλαγές στο PDF, αναίρεση και αποθήκευση
  form_fields.py         # Πεδία φορμών PDF
  ui_icons.py            # Εικονίδια
  ocr_runtime.py         # Εύρεση της Python που εκτελεί το OCR
  self_test.py           # Έλεγχος της έτοιμης εφαρμογής Windows
  ocr_to_word_worker.py  # OCR και δημιουργία εγγράφων Word
  ocr_lines_worker.py    # Ανάγνωση λέξεων από σαρωμένες σελίδες
  ocr_lines.py           # Θέσεις των λέξεων πάνω στη σελίδα
  text_layer.py          # Αόρατο κείμενο πάνω στις σαρωμένες σελίδες
  ui_searchable.py       # Οθόνη για αναζητήσιμα σαρωμένα PDF
  ocr_typography.py      # Εκτίμηση γραμματοσειράς για το OCR
  ocr_homoglyphs.py      # Διόρθωση λέξεων με ανάμεικτα ελληνικά/λατινικά γράμματα
  version.py             # Αριθμός έκδοσης της εφαρμογής
  word_to_pdf.py         # Μετατροπή Word σε PDF
  app_icon.ico           # Εικονίδιο της εφαρμογής
packaging/               # Δημιουργία εφαρμογής Windows και εγκατάσταση OCR
tests/                   # Αυτοματοποιημένοι έλεγχοι
requirements.txt         # Όλες οι εξαρτήσεις Python
requirements-app.txt     # Εξαρτήσεις της εφαρμογής
requirements-ocr.txt     # Εξαρτήσεις του OCR
```
