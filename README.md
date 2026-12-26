# PDF Studio

Version 0.1.12 (2026-12-26)

## Changelog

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
- Περιστροφή και διαγραφή σελίδων
- Μετατροπή PDF σε επεξεργάσιμο Word (`.docx`)
- Μετατροπή σαρωμένων ή υβριδικών PDF σε Word μέσω OCR
- Μετατροπή Word (`.doc`, `.docx`) σε PDF
- Δημιουργία PDF από εικόνες
- Συγχώνευση πολλών PDF και εξαγωγή επιλεγμένων σελίδων
- Επιλογή, αντιγραφή και αποθήκευση κειμένου από PDF
- Drag & drop αρχείων και φωτεινό/σκοτεινό θέμα

## Απαιτήσεις

- Windows 10/11
- Python 3.10 ή νεότερη έκδοση
- Για Word → PDF: Microsoft Word ή LibreOffice
- Για OCR: συμβατή NVIDIA GPU και οι απαιτούμενοι CUDA drivers
- Σύνδεση στο διαδίκτυο κατά την πρώτη χρήση OCR, για τη λήψη των μοντέλων

## Εγκατάσταση

```powershell
git clone <repository-url>
cd "PDF Editor"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

> Το `requirements.txt` εγκαθιστά την GPU έκδοση του PaddlePaddle για CUDA 13.0. Βεβαιωθείτε ότι το σύστημά σας διαθέτει συμβατό NVIDIA driver.

## Εκτέλεση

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
4. Μετά το commit, δημιουργήστε tag, π.χ. `git tag -a v0.1.12 -m "Version 0.1.12"`.

## Δομή έργου

```text
src/
  main.py                # Βασικές λειτουργίες και προεπισκόπηση
  ui_shell.py            # Γραφικό περιβάλλον: οθόνες, κεφαλίδα και στήλη εργαλείων
  ui_toolbar.py          # Γραμμή εργαλείων επεξεργασίας
  pdf_edits.py           # Αλλαγές στο PDF, αναίρεση και αποθήκευση
  ui_icons.py            # Εικονίδια
  ocr_to_word_worker.py  # OCR και δημιουργία εγγράφων Word
  ocr_typography.py      # OCR font estimation
  ocr_homoglyphs.py      # Διόρθωση λέξεων με ανάμεικτα ελληνικά/λατινικά γράμματα
  version.py             # Αριθμός έκδοσης της εφαρμογής
  word_to_pdf.py         # Μετατροπή Word σε PDF
tests/                    # Αυτοματοποιημένοι έλεγχοι
requirements.txt         # Εξαρτήσεις Python
```
