"""Read-only candidate discovery and explicit marked review promotion.

The review GUI never automatically labels a candidate "verified".
Promotion delegates to the existing conservative production implementation.
"""
from __future__ import annotations
import re
from pathlib import Path
from sidecar_ownership import SidecarSpace, protected
from v260_studio import decode_lyric_bytes, read_lyric_bytes

_CANDIDATE_PATTERN=re.compile(r"^(?P<stem>.+)\.candidate(?:\.(?P<index>(?:[2-9]|[1-9]\d+)))?\.lrc$",re.IGNORECASE)


def candidate_index(path):
    matched=_CANDIDATE_PATTERN.match(Path(path).name)
    return int(matched.group("index") or 1) if matched else None


def list_review_candidates(folder,recursive=True):
    directory=Path(folder)
    if not directory.is_dir():
        raise ValueError("Choose an existing folder")
    iterator=directory.rglob("*") if recursive else directory.iterdir()
    found=[]
    space=None
    for file in iterator:
        if not file.is_file():
            continue
        match=_CANDIDATE_PATTERN.match(file.name)
        if not match:
            continue
        stem=match.group("stem")
        if space is None or space.folder!=file.parent:
            space=SidecarSpace(file.parent)
        conflict=space.reserved(file) or file.is_symlink()
        matches=space.audio_for(stem)
        mp3=matches[0] if len(matches)==1 else file.with_name(stem+".mp3")
        if conflict:
            owners=space.audio_for(file.stem)
            if len(owners)==1:mp3=owners[0]
        installed=file.with_name(stem+".lrc")
        found.append({
            "path":file,
            "mp3":mp3,
            "installed":installed,
            "index":int(match.group("index") or 1),
            # Keep conflicts visible for diagnosis. Do not offer playback,
            # candidate preview, promotion or recycling for another song's LRC.
            "protected":conflict,
            "has_mp3":len(matches)==1 and not conflict,
            "ambiguous":len(matches)>1 or conflict,
            "has_lrc":installed.name.casefold() in space.lyrics
        })
    return sorted(found,key=lambda d:(str(d["mp3"]).casefold(),d["index"]))


def preview_candidate(path,max_bytes=160_000):
    candidate=Path(path)
    if protected(candidate):
        raise ValueError("Protected primary LRC or symbolic link")
    if candidate_index(candidate) is None:
        raise ValueError("Not a review-candidate .lrc file")
    text = decode_lyric_bytes(read_lyric_bytes(candidate, max_bytes))
    return text.replace("\r\n", "\n").replace("\r", "\n")


def explicitly_promote(candidate,approved=False):
    """Conservative Option 2 behavior: LRC is MARKED [00:00.00] candidate."""
    if not approved:
        raise PermissionError("Explicit confirmation is required for every promotion")
    candidate=Path(candidate)
    if candidate_index(candidate)!=1:
        raise ValueError("Only primary .candidate.lrc can be promoted (not numbered alternatives)")
    from LRC_Bulk_Finder import promote_candidate_file
    return promote_candidate_file(candidate)
