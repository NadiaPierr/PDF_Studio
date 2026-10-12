# PDF Studio

Desktop εφαρμογή διαχείρισης και μετατροπής εγγράφων PDF, με σύγχρονο γραφικό περιβάλλον και υποστήριξη OCR για σαρωμένα έγγραφα.

## Δυνατότητες

- Προεπισκόπηση PDF με κύλιση, πλοήγηση και zoom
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

Ανοίξτε ένα PDF ή σύρετέ το στο παράθυρο της εφαρμογής και επιλέξτε την επιθυμητή ενέργεια από την πλαϊνή εργαλειοθήκη. Το OCR υποστηρίζει ελληνικά, αγγλικά και κινεζικά.

## Έλεγχοι

```powershell
pytest
```

## Δομή έργου

```text
src/
  main.py                # Γραφικό περιβάλλον και βασικές λειτουργίες
  ocr_to_word_worker.py  # OCR και δημιουργία εγγράφων Word
  word_to_pdf.py         # Μετατροπή Word σε PDF
tests/                    # Αυτοματοποιημένοι έλεγχοι
requirements.txt         # Εξαρτήσεις Python
```
