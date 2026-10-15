"""The subtitle file that belongs to a video: next to it, or in a subs folder."""
import os

from myftp.kinds import is_hidden_name

SUBTITLE_EXTS = (".srt", ".vtt", ".ass", ".ssa", ".sub")
SUBTITLE_FOLDER_NAMES = ("subs", "sub", "subtitles")


def _match_in_folder(folder, base):
    """A subtitle inside folder whose name matches the video's basename."""
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return None
    for ext in SUBTITLE_EXTS:            # Movie.mkv -> Movie.srt
        for name in names:
            if name.lower() == base + ext:
                return name
    for name in names:                   # Movie.mkv -> Movie.en.srt
        lowered = name.lower()
        if not lowered.startswith(base + "."):
            continue
        if not lowered.endswith(SUBTITLE_EXTS):
            continue
        if is_hidden_name(name):
            continue
        return name
    return None


def _only_subtitle(folder):
    """The single subtitle file in a subs/ folder, or None when ambiguous."""
    try:
        names = [n for n in sorted(os.listdir(folder))
                 if n.lower().endswith(SUBTITLE_EXTS) and not is_hidden_name(n)]
    except OSError:
        return None
    return names[0] if len(names) == 1 else None


def find_subtitle(video_path):
    """Find a subtitle next to the video, or in a sibling subs/ / sub/ folder.

    Returns a path relative to the video's folder, e.g. `subs/Movie.en.srt`.
    """
    folder = os.path.dirname(video_path)
    base = os.path.splitext(os.path.basename(video_path))[0].lower()

    found = _match_in_folder(folder, base)
    if found:
        return found
    for name in SUBTITLE_FOLDER_NAMES:
        sub_dir = os.path.join(folder, name)
        if not os.path.isdir(sub_dir):
            continue
        found = _match_in_folder(sub_dir, base) or _only_subtitle(sub_dir)
        if found:
            return "%s/%s" % (name, found)
    return None
