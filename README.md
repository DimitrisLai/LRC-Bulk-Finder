<p align="center">
  <img src="assets/lrc.svg" width="88" height="88" alt="LRC Bulk Finder">
</p>

<h1 align="center">LRC Bulk Finder</h1>
<p align="center">Find synchronized lyrics for your music library and review uncertain matches before saving.</p>
<p align="center">
  <a href="https://github.com/DimitrisLai/LRC-Bulk-Finder/releases/download/v3.0.0/LRC_Bulk_Finder_v3_0_0_Windows_x64.zip"><img src="https://img.shields.io/badge/Download_for_Windows_x64-3.0.0_Final-08775C?style=for-the-badge&amp;logo=github&amp;logoColor=white" alt="Download LRC Bulk Finder 3.0.0 Final for Windows x64"></a>
</p>
<p align="center">
  <a href="https://github.com/DimitrisLai/LRC-Bulk-Finder/releases/tag/v3.0.0">Release notes</a> ·
  <a href="https://github.com/DimitrisLai/LRC-Bulk-Finder/releases/download/v3.0.0/LRC_Bulk_Finder_v3_0_0_Windows_x64.zip.sha256">SHA-256</a> ·
  <a href="#ελληνικά">Ελληνικά</a> ·
  <a href="#support">Support</a>
</p>

[![Python tests](https://github.com/DimitrisLai/LRC-Bulk-Finder/actions/workflows/tests.yml/badge.svg)](https://github.com/DimitrisLai/LRC-Bulk-Finder/actions/workflows/tests.yml)
[![Windows downloads](https://img.shields.io/github/downloads/DimitrisLai/LRC-Bulk-Finder/v3.0.0/total?label=release%20downloads&color=176A85)](https://github.com/DimitrisLai/LRC-Bulk-Finder/releases/tag/v3.0.0)
![Languages](https://img.shields.io/badge/Interface-English%20%2F%20Ελληνικά-40597D)
[![Project source MIT](https://img.shields.io/badge/Project_source-MIT-396546)](LICENSE)

## 🚀 Start on Windows

1. **[Download the Windows x64 ZIP](https://github.com/DimitrisLai/LRC-Bulk-Finder/releases/download/v3.0.0/LRC_Bulk_Finder_v3_0_0_Windows_x64.zip)** and extract **all** files into a new folder. Normal searches need no separate Python installation.
2. Open **`LRC_Control_Center.exe`**. Leave `LRC_Bulk_Finder_Worker.exe` in the same folder. The Control Center starts it automatically.
3. In **Saved searches**, select a small copy of your music folder. Choose a search mode and start with 20 tracks. Click **Save profile and START SEARCH**.
4. Check the coverage report and open **Candidate review** to compare possible matches. Use **STOP SEARCH** before closing an active scan. Restart the same profile to continue.

| Search mode | When to use it |
| --- | --- |
| **1 · Normal online** | Query your chosen providers. Track metadata may be sent to these services. |
| **4 · Offline only** | Search your own local LRCLIB SQLite snapshot without provider requests. |
| **5 · Offline first** | Try the snapshot first and use online sources for the rest. |

`Greek_Lexicon.sqlite3` contains Greek vocabulary. Offline lyrics search needs a separate LRCLIB snapshot. Provider access, availability and coverage vary.

## 🎧 What happens to your files

| Files beside a track | Normal search behavior |
| --- | --- |
| `Song.mp3` and `Song.lrc` | Skips the track and keeps the existing LRC, regardless of its timing quality. |
| `Song.mp3` and `Song.candidate.lrc` | Can still search for a verified match. Keeps uncertain alternatives for review. |
| `Song.mp3` and an unrelated LRC | Searches the track. A different filename does not cover it. |

Normal searches leave audio and tags unchanged. A verified result is saved next to its audio file. Keep backups before making manual changes. Version 3.0 protects primary LRC files whose names resemble candidates, distinguishes named remixes, counts bracketed titles correctly and retries incomplete lookups. [Full changes](RELEASE_NOTES_V3_0_0.md).

## Ελληνικά

[**Λήψη για Windows x64 · 3.0.0 Final**](https://github.com/DimitrisLai/LRC-Bulk-Finder/releases/download/v3.0.0/LRC_Bulk_Finder_v3_0_0_Windows_x64.zip)

Κάνε εξαγωγή ολόκληρου του ZIP σε νέο φάκελο και άνοιξε το **`LRC_Control_Center.exe`**. Η εφαρμογή ανοίγει μόνη της το δεύτερο εκτελέσιμο. Στις αποθηκευμένες αναζητήσεις διάλεξε φάκελο, τρόπο αναζήτησης και αρχικά 20 τραγούδια. Για τις επιλογές 4 και 5 χρειάζεσαι τοπική βάση LRCLIB.

Η κανονική σάρωση προσπερνά όσα τραγούδια έχουν ήδη ομώνυμο LRC. Αν υπάρχει μόνο υποψήφιο αρχείο, η αναζήτηση συνεχίζεται. Πριν εγκρίνεις εναλλακτικούς στίχους, έλεγξε ότι ταιριάζουν στη συγκεκριμένη εκτέλεση ή μίξη. [Σύντομος οδηγός](START_HERE.txt).

## Support

[Report a problem / Αναφορά προβλήματος](https://github.com/DimitrisLai/LRC-Bulk-Finder/issues/new?template=problem.yml)

Include your app and Windows versions, the search mode, steps to reproduce the issue and a short error message. Remove personal paths and details. Please leave out audio files, lyrics, credentials and full logs. For sensitive issues, read [Security](SECURITY.md).

Αν κάτι δεν λειτουργεί, γράψε μας την έκδοση της εφαρμογής και των Windows, τα βήματα που ακολούθησες και το μήνυμα σφάλματος. Αφαίρεσε προσωπικά στοιχεία και διαδρομές αρχείων. Μην επισυνάψεις στίχους ή τραγούδια.

## 🛠️ Build and documentation

For development use Python 3.10+ and install `mutagen Unidecode requests syncedlyrics` for the basic offline tests. Run `python -m unittest discover -p "TEST_*.py" -v`. To build the Windows ZIP from a checkout, use 64-bit Python 3.12 in a clean environment.

```powershell
python -m pip install -r requirements-windows-300.txt
python BUILD_V300_RELEASE.py
```

[Windows build and checks](.github/workflows/release-v3.0.0.yml) · [Changelog](CHANGELOG.md) · [Earlier guides and releases](HISTORY_BEFORE_3.md) · [Contributing](CONTRIBUTING.md) · [Credits](SOURCES_AND_CREDITS.txt)

Created by **Dimitris L.** The original project source is under the [MIT License](LICENSE). Third-party software, services, databases and lyrics retain their own terms. See [publication notes](PUBLICATION_AND_LICENSE_NOTES.txt) and the bundled `THIRD_PARTY.txt`.
