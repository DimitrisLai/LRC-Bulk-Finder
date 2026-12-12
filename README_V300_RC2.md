# LRC Bulk Finder 3.0.0 RC2 for Windows

Extract the entire ZIP into a new writable folder and open **LRC_Control_Center.exe**. Keep the worker, dictionaries and other files together. Use a copy of your music for testing. The application version is **3.0.0 RC2**. The compatible search engine and report filenames retain their previous version numbers.

## Changes since RC1

- Timing repair and Classic Sync Lab read Greek Windows-1253 text, UTF-8 and UTF-8 with a byte order mark. If the file cannot be decoded, the editor keeps the previous text.
- An explicit saved-profile LRCLIB snapshot takes precedence over the shared location for this run. An empty field uses the existing shared configuration. Missing or invalid explicit paths stop Offline Only and Offline First. Normal online search can continue online after a warning.
- Repeating a search reuses matching candidate files when providers return results in a different order or an alternative number is missing. Existing files are preserved.
- A track that disappears or changes during lookup is reported and skipped. A later scan can process the replacement. Previously completed tracks remain available for resume.
- Invalid saved checkpoint rows are skipped during resume. A missing audio file cannot abort a batch while the checkpoint is being written.

## Acceptance

Test a small copy first. Check one FAST search and one saved offline profile, a STOP followed by restart, a repeated candidate search, and a Greek Windows-1253 timing edit. Compare existing music and lyrics with the originals. Report errors with the test ID and log excerpt. Keep personal paths and lyrics out of public reports.
