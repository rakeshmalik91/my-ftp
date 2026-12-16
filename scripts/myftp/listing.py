"""What kind of folder this is: music, a contact sheet, and its cover art.

The answers are what give a folder its Play All / Shuffle buttons and its
grid instead of rows. Only names and sizes are read, so a library-sized tree
still takes milliseconds; the answer is cached per folder version, and the
browser keeps it too (see static/folder-inference.js), so the listing itself
never waits on it.
"""
import os
from datetime import datetime

from myftp.kinds import AUDIO_EXTS, IMAGE_EXTS, NATIVE_IMAGE_EXTS, \
    is_hidden_name
from myftp.state import _stat_key

# Bumped whenever the folder classification rules change: the browser keeps
# each folder's verdict for an hour, and this number is what tells it that the
# answer it has cached was produced by different rules and must be refetched.
INFER_VERSION = 2
# A folder whose files are almost all audio is a music folder: it gets Play
# All and Shuffle and Play in the header. It qualifies on either measure - a
# folder of many short tracks is music just as much as one with a few long
# lossless files next to its scans - so the two bars are separate knobs.
MUSIC_SIZE_RATIO = 0.95    # audio bytes below the folder
MUSIC_COUNT_RATIO = 0.95   # audio files below the folder
MUSIC_SCAN_LIMIT = 5000    # files walked before judging is given up
MUSIC_TRACK_LIMIT = 1000   # tracks built into a playlist at most
MUSIC_DURATION_WORKERS = 8  # ffprobe calls run in parallel off the page path
# An image folder shows a contact sheet instead of rows, on the same terms.
# The count bar sits lower than the size bar: a phone backup holds pictures
# next to a third as many videos, and those pictures are still mostly images.
IMAGE_SIZE_RATIO = 0.70    # image bytes below the folder
IMAGE_COUNT_RATIO = 0.60   # image files below the folder
IMAGE_DIR_RATIO = 0.90     # a folder this full of subfolders is not a contact
                           # sheet, however many pictures are deeper inside
MUSIC_CACHE = {}
# one verdict cache per classification: a folder's answer, not the image
# metadata rows images.py keeps under its own IMAGE_CACHE
IMAGE_INFER_CACHE = {}
# Cover art names people actually use, looked for in this order.
ART_NAMES = ("cover", "folder", "front", "album", "artwork", "coverart")
ART_CACHE = {}

# Folder view groups by modification date, newest first.
DATE_GROUPS = (
    ("today", "Today"),
    ("yesterday", "Yesterday"),
    ("week", "Last 7 Days"),
    ("month", "Last 1 Month"),
    ("quarter", "Last 3 Months"),
    ("days365", "Last 1 Year"),
    ("days730", "Last 2 Years"),
    ("years5", "Last 5 Years"),
    ("older", "Older"),
)


def date_group(mtime):
    """Bucket a file's modification time into one of the DATE_GROUPS keys."""
    try:
        age = (datetime.now().date() - datetime.fromtimestamp(mtime).date()).days
    except (OverflowError, OSError, ValueError):
        return "older"
    if age <= 0:
        return "today"
    if age == 1:
        return "yesterday"
    if age <= 7:
        return "week"
    if age <= 30:
        return "month"
    if age <= 90:
        return "quarter"
    if age <= 365:
        return "days365"
    if age <= 730:
        return "days730"
    if age <= 1825:                      # five years of days, as above
        return "years5"
    return "older"


def album_art(folder):
    """The cover art of a folder: cover.jpg, folder.png, front.webp...

    Anything the browser paints is fair game; formats that need decoding are
    skipped so the art never waits on a resize.
    """
    if not folder or not os.path.isdir(folder):
        return None
    key = _stat_key(folder)
    if key is None:
        return None
    cached = ART_CACHE.get(folder)
    if cached and cached[0] == key:
        return cached[1]
    found = None
    try:
        names = sorted(os.listdir(folder))
        picks = [n for n in names
                 if os.path.isfile(os.path.join(folder, n))
                 and os.path.splitext(n)[1].lower() in NATIVE_IMAGE_EXTS
                 and not is_hidden_name(n)]
        stemmed = {os.path.splitext(n)[0].lower(): n for n in picks}
        for want in ART_NAMES:
            for ext in ("", ".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"):
                name = stemmed.get(want + ext)
                if name:
                    found = name
                    break
            if found:
                break
        if not found:
            # no named cover: fall back to the first picture in the folder
            for name in sorted(picks):
                if os.path.splitext(name)[0].lower().startswith(ART_NAMES):
                    found = name
                    break
            found = found or (picks[0] if picks else None)
    except OSError:
        found = None
    if len(ART_CACHE) > 512:
        ART_CACHE.clear()
    ART_CACHE[folder] = (key, found)
    return found


def music_tracks(path):
    """Every audio file below path, in path order, capped at MUSIC_TRACK_LIMIT.

    The cap keeps a playlist bounded: opening one must not turn into probing
    a whole library, and a thousand tracks is already many hours of music.
    """
    tracks = []
    try:
        for base, dirs, files in os.walk(path):
            dirs[:] = sorted(d for d in dirs if not is_hidden_name(d))
            for name in sorted(files):
                if is_hidden_name(name):
                    continue
                if os.path.splitext(name)[1].lower() not in AUDIO_EXTS:
                    continue
                tracks.append(os.path.join(base, name))
                if len(tracks) >= MUSIC_TRACK_LIMIT:
                    return tracks
    except OSError:
        return tracks
    return tracks


def folder_share(path, exts, ratios, cache, limit=MUSIC_SCAN_LIMIT):
    """True when the bytes or the count of matching files below path pass.

    `ratios` is a (size_ratio, count_ratio) pair. A ratio of None turns that
    measure off, so a caller can qualify a folder by size alone (a music
    library keeps its few big scans) or by either measure (an image folder can
    be many small files or a few huge raw ones).

    Only names and sizes are read, so a library-sized tree still takes
    milliseconds; the walk stops at `limit` files. The answer is cached per
    folder version, and the browser keeps it too (see static/
    folder-inference.js), so the listing itself never waits on it.
    """
    size_ratio, count_ratio = ratios
    key = _stat_key(path)
    if key is None:
        return False
    cached = cache.get(path)
    if cached and cached[0] == key:
        return cached[1]
    wanted_bytes = total_bytes = 0
    wanted_count = total_count = 0
    walked = 0
    try:
        for base, dirs, files in os.walk(path):
            dirs[:] = sorted(d for d in dirs if not is_hidden_name(d))
            # sorted files too: the limit must stop at the same files on
            # every platform (os.walk order is filesystem-dependent)
            for name in sorted(files):
                if is_hidden_name(name):
                    continue
                try:
                    size = os.path.getsize(os.path.join(base, name))
                except OSError:
                    continue
                total_bytes += size
                total_count += 1
                if os.path.splitext(name)[1].lower() in exts:
                    wanted_bytes += size
                    wanted_count += 1
                walked += 1
                if walked >= limit:
                    break
            if walked >= limit:
                break
    except OSError:
        total_bytes = 0
        total_count = 0
    verdict = False
    if total_bytes and size_ratio is not None:
        verdict = wanted_bytes / total_bytes > size_ratio
    if not verdict and total_count and count_ratio is not None:
        verdict = wanted_count / total_count > count_ratio
    if len(cache) > 256:
        cache.clear()
    cache[path] = (key, verdict)
    return verdict


def folder_is_music(path):
    """True when the bytes or the count of the files below path are audio."""
    return folder_share(path, AUDIO_EXTS,
                        (MUSIC_SIZE_RATIO, MUSIC_COUNT_RATIO), MUSIC_CACHE)


def mostly_subfolders(path, ratio):
    """True when a folder's own entries are overwhelmingly folders.

    Such a folder is a container - a year of albums, an event of days - and
    listing it as a contact sheet would show nothing but folder rows, so it
    keeps the ordinary listing even when deep inside it is all pictures.
    """
    try:
        names = [n for n in os.listdir(path) if not is_hidden_name(n)]
    except OSError:
        return False
    if not names:
        return False
    folders = sum(1 for n in names
                  if os.path.isdir(os.path.join(path, n)))
    return folders / len(names) > ratio


def folder_is_image(path):
    """True when the bytes or the count of the files below path are images.

    Such a folder is shown as a grid of thumbnails instead of rows, so a card
    of raw files reads like a contact sheet. A folder that is itself mostly
    subfolders never is one.
    """
    if mostly_subfolders(path, IMAGE_DIR_RATIO):
        return False
    return folder_share(path, IMAGE_EXTS,
                        (IMAGE_SIZE_RATIO, IMAGE_COUNT_RATIO),
                        IMAGE_INFER_CACHE)
