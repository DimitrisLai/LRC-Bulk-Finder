# LRC Bulk Finder 3.0.0 RC1 for Windows

Extract the entire Windows ZIP into a new folder, then open **LRC_Control_Center.exe**. The title shows **v3.0.0 RC1**. Original audio files, existing profiles and the local LRCLIB database can be used with the release candidate. For acceptance testing choose a copy of a small music folder.

## Changes since Alpha 6

- Offline search records an error for an unreadable track and continues processing the next song. Each track has its own candidate count.
- Search and export expand a repeated chorus to each of its timestamps. A UTF-8 byte-order mark before an LRC offset is supported.
- Candidate Review can approve Windows-1253 Greek lyrics. The candidate marker is added while preserving the original body, encoding and line endings.
- On Windows, the search worker writes and flushes each new lyric file in the destination folder before making the final or candidate name visible. An existing destination takes precedence. A write failure leaves the song eligible for another attempt.
- A subsequent search can retry a song for which all requests were deferred. The existing provider cooldown still applies. Completed misses keep their checkpoint.

## Acceptance on Windows

Open a saved profile. Run International FAST on up to 20 tracks. Check the time to STARTUP COMPLETE, stop once during preflight and once during an active provider request, then start a fresh run. Compare the final report with the displayed totals. If an offline database is configured, include one unreadable audio file before a known match. In Candidate Review, preview a Greek candidate and approve it on a copy of the track. Check the marker, the Greek text and an existing final LRC.
