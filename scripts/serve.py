#!/usr/bin/env python3
"""Serve any local folder over HTTP with in-browser previews.

Usage:
    python serve.py [FOLDER] [--port 8999]

Features:
    - Binds to 0.0.0.0 so phones/tablets/PCs on the same network can connect.
    - Directory listing with file sizes and media-type icons.
    - Images, videos, audio, PDFs and text files open directly in the browser.
    - Every request, warning and traceback is written to a daily rolling log
      (default logs/serve-debug.log next to this script; --log none disables it).

The implementation lives in the myftp package next to this file, one module
per concern; this module is the entry point: it re-exports their public names
so the whole app still has a single import surface, and runs main() from the
command line.

This program is free software: you can redistribute it and/or modify it under
the terms of the GNU General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later
version.  See LICENSE for details.

Copyright (C) 2026 rakeshmalik91
"""

# shared state: paths, the logger, the served folders, listing preferences
from myftp.state import (APP_ICON, APP_VERSION, ASSETS_DIR, DATA_ROOT,
                         DEFAULT_LOG, DISABLE_UPLOAD_ON_PUBLIC,
                         HIDDEN_SHARES, HIDE_LOGS_ON_PUBLIC, LOG,
                         LOG_BACKUPS, LOG_DIR, MAX_UPLOAD_SIZE,
                         MIN_DISK_HEADROOM, PUBLIC_BASE, ROOT_DIR, SHARES,
                         SHARE_DIR_NAME,
                         SHARE_ICON, SHARE_LOOKUP, SORT_COLUMNS, SORT_ORDERS,
                         STATIC_DIR, STATIC_URL, TUNNEL_STATE_FILE,
                         UPLOAD_ROOT, UPLOAD_SHARE_NAME, UPLOADS_LABEL,
                         UPLOAD_ICON, VIEW_CONFIG, SERVED_LABEL, _stat_key,
                         is_public_tunnel_host, load_view_config,
                         normalize_public_base, public_tunnel_base,
                         resolve_log_path, save_view_config, setup_logging)

# what a file is: kind, name, size, text or binary
from myftp.kinds import (AUDIO_EXTS, BINARY_EXT, CONVERT_IMAGE_EXTS,
                         EXTRA_MIME, HEIF_EXTS, HIDDEN_NAMES, IMAGE_EXTS,
                         NATIVE_IMAGE_EXTS, PREVIEWABLE, RAW_IMAGE_EXTS,
                         TEXT_CACHE, TEXT_EXT, VIDEO_EXTS, _is_text_bytes,
                         file_kind, human_size, is_hidden_name,
                         looks_like_text, mime_of, safe_upload_path)

# what kind of folder it is: music, contact sheet, cover art
from myftp.listing import (ART_CACHE, ART_NAMES, DATE_GROUPS,
                           IMAGE_COUNT_RATIO, IMAGE_DIR_RATIO, IMAGE_INFER_CACHE,
                           IMAGE_SIZE_RATIO, INFER_VERSION, MUSIC_CACHE,
                           MUSIC_COUNT_RATIO, MUSIC_DURATION_WORKERS,
                           MUSIC_SCAN_LIMIT, MUSIC_SIZE_RATIO,
                           MUSIC_TRACK_LIMIT, album_art, date_group,
                           folder_is_image, folder_is_music, folder_share,
                           mostly_subfolders, music_tracks)

# what ffprobe knows: runtimes, codecs, playability
from myftp.media import (CODEC_NAMES, CONTAINER_NAMES, INFO_CACHE,
                         WEB_SAFE_AUDIO_CODECS, WEB_SAFE_CONTAINERS,
                         WEB_SAFE_VIDEO_CODECS, _int, _number,
                         _stream_rotation, cached_duration, codec_name,
                         container_name, ffprobe_info, ffprobe_summary,
                         fmt_bitrate, fmt_frame_rate, fmt_runtime,
                         fmt_sample_rate, media_meta, mp4_moov_at_front,
                         needs_transcode, probe_codecs)

# EXIF and raw metadata: the built-in TIFF reader and ExifTool
from myftp.exif import (EXIFTOOL, EXIF_APERTURE, EXIF_EXPOSURE, EXIF_FOCAL,
                        EXIF_ISO, EXIF_LENS, EXIF_MAKE, EXIF_MODEL,
                        EXIF_SOFTWARE, EXIF_TAKEN, EXIFTAG_CACHE,
                        PREVIEW_CACHE, TIFF_COMPRESSION, TIFF_EXIF_WIDTH,
                        TIFF_EXIF_HEIGHT, TIFF_HEIGHT, TIFF_JPEG_LENGTH,
                        TIFF_JPEG_OFFSET, TIFF_LINKS, TIFF_ORIENTATION,
                        TIFF_STRIP_COUNTS, TIFF_STRIP_OFFSETS, TIFF_TYPES,
                        TIFF_WIDTH, bmp_size, exif_rows, exif_size_oriented,
                        exiftool_meta, exiftool_preview, exiftool_tags,
                        fmt_exposure, fmt_number, gif_size,
                        jpeg_size_and_exif, png_size, preview_jpeg, tiff_ifds,
                        tiff_number, tiff_scalar, tiff_size, tiff_tag,
                        tiff_text, tiff_value, webp_size)

# images the browser cannot paint: previews, thumbnails, sizes
from myftp.images import (IMAGE_CACHE, IMAGE_CACHE_DIR, IMAGE_CACHE_LIMIT,
                          IMAGE_LOCKS, IMAGE_LOCKS_GUARD, IMAGE_SCALE_VIEW,
                          IMAGE_SEMAPHORE, IMAGE_SIZE_CACHE, TAKEN_CACHE,
                          THUMB_WIDTH, VIDEO_THUMB_WIDTH, _copy_file,
                          _ffmpeg_reduce, _image_cache_key, _image_lock,
                          _pil_reduce, _thumb_jpeg, _thumb_source,
                          _write_atomic, image_meta, image_size, image_taken,
                          pil_image, pil_open, prune_image_cache,
                          scaled_image, taken_epoch, video_thumb)

# the subtitle file that belongs to a video
from myftp.subtitles import (SUBTITLE_EXTS, SUBTITLE_FOLDER_NAMES,
                             _match_in_folder, _only_subtitle, find_subtitle)

# ffmpeg copies for containers the browser cannot decode
from myftp.transcode import (CONVERT_CACHE_LIMIT, CONVERT_DIR, CONVERT_JOBS,
                             CONVERT_LOCK, GPU_ENCODERS, H264_ENCODER,
                             conversion_progress, conversion_ready,
                             conversion_target, convert_command,
                             detect_h264_encoder, h264_encoder_args,
                             prune_convert_cache, start_conversion)

# the HTML and URL surface every page is built from
from myftp.pages import (ABOUT_TEMPLATE, IMAGE_TEMPLATE, LOGS_TEMPLATE,
                         MUSIC_TEMPLATE, PAGE_TEMPLATE, PDF_TEMPLATE,
                         TAG_PATTERN, TEMPLATES_DIR, TEXT_TEMPLATE,
                         VIDEO_TEMPLATE, VIEWER_TEMPLATE, _read_template,
                         breadcrumbs, crumb_query, link_for, load_template,
                         render_template, section_buttons, sibling_pdfs,
                         sibling_videos)

# the HTTP handler: routing, byte ranges, uploads, zip
from myftp.handler import (Handler, ZIP_JOBS, ZIP_TOKEN_MAX, _ZipJob,
                           _ZipWriter, parse_range, zip_job_token)

# this machine's addresses, and whether a port is taken
from myftp.net import lan_addresses, port_in_use

# the process: command line, binding and the serving loop
from myftp.server import Server, main

if __name__ == "__main__":
    main()
