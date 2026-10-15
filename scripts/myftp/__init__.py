"""The my-ftp server library.

serve.py, the entry point, is a thin facade over these modules: it re-exports
their public names, so the whole app still has a single import surface, and
runs main(). Each module owns one concern:

    state      shared paths, the logger and the served folders
    kinds      what a file is: kind, name, size, text or binary
    listing    what kind of folder it is: music, contact sheet, cover art
    media      what ffprobe knows: runtimes, codecs, playability
    exif       EXIF and raw metadata, via the built-in TIFF reader and
               ExifTool
    images     images the browser cannot paint: previews, thumbs, sizes
    subtitles  the subtitle file that belongs to a video
    transcode  ffmpeg copies for containers the browser cannot decode
    pages      the HTML and URL surface every page is built from
    views      the pages themselves, rendered onto a request handler
    handler    the HTTP handler: routing, byte ranges, uploads, zip
    net        this machine's addresses, and whether a port is taken
    server     the process: command line, binding and the serving loop

Copyright (C) 2026 rakeshmalik91 - see LICENSE (GNU GPL v3 or later).
"""
