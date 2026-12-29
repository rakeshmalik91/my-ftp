"""The pages the handler renders: listings, the file viewer, the player, info.

These are mixed into the Handler class (see handler.py), so every method is
an ordinary request handler method: `self` is the request, and the routing
plumbing it needs - send_file, send_json, split_url, lan_base - lives there.
Keeping them here is what leaves handler.py about HTTP: mapping a URL to a
file, streaming bytes and answering the JSON routes.
"""
import concurrent.futures
import html
import json
import os
import shutil
import sys
import urllib.parse
from datetime import datetime

from myftp import state
from myftp.icons import svg_icon
from myftp.images import IMAGE_SCALE_VIEW, image_taken
from myftp.kinds import (NATIVE_IMAGE_EXTS, file_kind, human_size,
                         is_hidden_name, mime_of)
from myftp.listing import (DATE_GROUPS, INFER_VERSION, MUSIC_DURATION_WORKERS,
                           album_art, date_group, folder_is_image,
                           music_tracks)
from myftp.media import (INFO_CACHE, cached_duration, ffprobe_info,
                         needs_transcode)
from myftp.pages import (ABOUT_TEMPLATE, IMAGE_TEMPLATE, LOGS_TEMPLATE,
                         MUSIC_TEMPLATE, PAGE_TEMPLATE, PDF_TEMPLATE,
                         TEXT_TEMPLATE, VIDEO_TEMPLATE, VIEWER_TEMPLATE,
                         breadcrumbs, crumb_query, link_for, render_template,
                         section_buttons, sibling_pdfs, sibling_videos)
from myftp.state import (APP_VERSION, GROUP_MODES, LOG_DIR, SERVED_LABEL,
                         SORT_COLUMNS, SORT_ORDERS, UPLOAD_SHARE_NAME,
                         UPLOADS_LABEL, UPLOAD_ICON, SHARE_ICON, _stat_key,
                         load_view_config, save_view_config)
from myftp.subtitles import find_subtitle


def _actions_for(handler, active=""):
    """The header buttons for one request: Share copies the public tunnel
    URL while a tunnel is on, and Logs is left out on a public-URL request
    when log-hiding is on (the handler refuses ?logs there as well)."""
    base, is_public = handler.share_base()
    return section_buttons(active, lan_base=base, public_base=is_public,
                           show_logs=handler.logs_visible(),
                           show_upload=handler.uploads_allowed())


class ListingMixin:
    """The folder listing and the home page."""

    def sort_state(self):
        """Sort state: an explicit ?sort=/?order= in the URL wins and is
        remembered, otherwise the last stored choice is used."""
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        requested_sort = (query.get("sort") or [None])[0]
        requested_order = (query.get("order") or [None])[0]
        stored = load_view_config()
        sort_key = requested_sort if requested_sort in SORT_COLUMNS else stored["sort"]
        order = (requested_order if requested_order in SORT_ORDERS
                 else stored["order"])
        # only persist an explicit choice, so a fresh install stays untouched
        if requested_sort and (sort_key != stored["sort"] or order != stored["order"]):
            stored["sort"] = sort_key
            stored["order"] = order
            save_view_config(stored)
        return sort_key, order

    def group_mode(self):
        """Group-by state: auto (type when sorted by type, else date), type,
        or date. Explicit ?group= in the URL wins and is remembered."""
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        requested = (query.get("group") or [None])[0]
        stored = load_view_config()
        mode = requested if requested in GROUP_MODES else stored["group"]
        if requested in GROUP_MODES and mode != stored["group"]:
            stored["group"] = mode
            save_view_config(stored)
        return mode

    def send_listing(self, dir_path, rel, unavailable=False, music_popup=False,
                     shuffle=False, query=""):
        """Render a folder listing.

        dir_path is None for the home page, which lists the served folders
        themselves (the folder names are the entries, shown as folders). A
        folder that is not mounted right now (an unplugged drive) gets a
        short page saying so instead of an error. music_popup opens the
        playlist of a music folder as a popup on top of this same listing,
        and query is the live search term.
        """
        home = dir_path is None
        sort_key, order = self.sort_state()
        if unavailable or (not home and not os.path.isdir(dir_path)):
            # nothing to zip or upload into while the folder is gone
            return self._send_folder_page(
                rel, sort_key, order,
                '<p class="empty">This folder is not available right now - the '
                'drive it lives on is probably not connected. It shows up again '
                'as soon as the drive is back.</p>',
                plain=True)

        try:
            items = ([n for n in state.SHARES if n not in state.HIDDEN_SHARES]
                     if home else os.listdir(dir_path))
        except OSError:
            return self.send_error(403, "Permission denied")

        if home:
            # the home page lists the served folders themselves
            dirs, files = list(items), []
        else:
            dirs = [i for i in items
                    if os.path.isdir(os.path.join(dir_path, i))]
            files = [i for i in items
                     if not os.path.isdir(os.path.join(dir_path, i))]

        # Windows folder metadata and dot files are never interesting here.
        dirs = [i for i in dirs if not is_hidden_name(i)]
        files = [i for i in files if not is_hidden_name(i)]

        # When searching in a folder, search recursively through subdirectories
        if not home and query and query.strip():
            term = query.strip().lower()
            has_slash = ("/" in term) or ("\\" in term)
            max_results = 2000
            found_dirs = set(dirs)
            found_files = set(files)
            try:
                for root, dirnames, filenames in os.walk(dir_path):
                    dirnames[:] = sorted(d for d in dirnames if not is_hidden_name(d))
                    if root == dir_path:
                        continue
                    for d in dirnames:
                        full_d = os.path.join(root, d)
                        rel_d = os.path.relpath(full_d, dir_path).replace(os.sep, "/")
                        target = rel_d.lower() if has_slash else d.lower()
                        if (term in target or term in rel_d.lower()) and rel_d not in found_dirs:
                            dirs.append(rel_d)
                            found_dirs.add(rel_d)
                    for f in filenames:
                        if is_hidden_name(f):
                            continue
                        full_f = os.path.join(root, f)
                        rel_f = os.path.relpath(full_f, dir_path).replace(os.sep, "/")
                        target = rel_f.lower() if has_slash else f.lower()
                        if (term in target or term in rel_f.lower()) and rel_f not in found_files:
                            files.append(rel_f)
                            found_files.add(rel_f)
                            if len(files) >= max_results:
                                break
                    if len(files) >= max_results:
                        break
            except OSError:
                pass

        sort_key, order = self.sort_state()
        group_by = self.group_mode()
        effective_group = (("type" if sort_key == "type" else "date")
                           if group_by == "auto" else group_by)
        stats = {}
        for name in dirs + files:
            if home:
                try:
                    stats[name] = (0, os.path.getmtime(state.SHARES[name]))
                except OSError:
                    stats[name] = (0, 0)
                continue
            try:
                target_path = os.path.join(dir_path, os.path.normpath(name))
                stats[name] = (os.path.getsize(target_path),
                               os.path.getmtime(target_path))
            except OSError:
                stats[name] = (0, 0)

        # An image is grouped and ordered by the date it was taken rather
        # than the date the file system last touched it: a photo copied off
        # a card or synced from a phone keeps its EXIF date while its
        # modification time moves to the day of the copy, and the day the
        # shot was taken is the one that reads right. A file with no date
        # taken - and everything that is not an image - keeps its
        # modification time.
        dates = {}
        if not home:
            for name in files:
                target_path = os.path.join(dir_path, os.path.normpath(name))
                taken = image_taken(target_path)
                dates[name] = taken if taken is not None else stats[name][1]

        def sort_key_fn(name):
            if sort_key == "size":
                return (stats[name][0], name.lower())
            if sort_key == "mtime":
                return (dates.get(name, stats[name][1]), name.lower())
            if sort_key == "type":
                return (os.path.splitext(name)[1].lower().lstrip("."), name.lower())
            return (name.lower(),)

        # directories stay above files either way
        dirs.sort(key=sort_key_fn, reverse=(order == "desc"))
        files.sort(key=sort_key_fn, reverse=(order == "desc"))
        ordered = dirs + files
        qs = "?sort=%s&order=%s" % (sort_key, order)
        if group_by != "auto":
            qs += "&group=%s" % group_by
        # A file opened out of a filtered listing carries that filter in its own
        # URL: the viewer reads it back to know which files the listing showed,
        # which is what its arrows walk, and every way back to the listing lands
        # on it still filtered. A folder does not - walking into one opens a
        # fresh listing, and a search inherited from the parent would only hide
        # everything in it (the parent matched on folder names the child's files
        # do not carry).
        qs_file = qs
        if query:
            qs_file += "&q=" + urllib.parse.quote(query, safe="")

        if home:
            # the root page groups its two kinds of card: the served folders,
            # and apart from them the uploads folder
            tiles = [self._home_tile(name, link_for(name, trailing_slash=True)
                                     + qs, state.SHARES[name],
                                     not os.path.isdir(state.SHARES[name]),
                                     stats[name]) for name in ordered]
            blocks = [self._home_group(SERVED_LABEL, tiles)
                      if tiles else
                      '<p class="empty">No folders are being served.</p>']
            uploads = self._uploads_block(qs)
            if uploads:
                blocks.append(uploads)
            groups_html = "\n".join(blocks)
            return self._send_folder_page(rel, sort_key, order, groups_html,
                                          plain=True)

        # On search results, group items by directory path;
        # otherwise group by date taken for images, by modification date otherwise
        is_search = bool(query and query.strip())
        display = "/" if not rel else "/" + rel
        groups = {}
        if is_search:
            for name in ordered:
                norm_name = os.path.normpath(name).replace("\\", "/")
                parent = os.path.dirname(norm_name)
                if parent:
                    path_key = f"{display.rstrip('/')}/{parent}"
                else:
                    path_key = display
                groups.setdefault(path_key, []).append(name)
            # The current folder comes first, followed by subdirectories in alphabetical order
            group_keys = sorted(groups.keys(),
                                key=lambda p: (0 if p == display else 1, p.lower()))
            group_labels = {k: k for k in group_keys}
        elif effective_group == "type":
            type_labels = {
                "folder": "Folders",
                "image": "Images",
                "video": "Videos",
                "audio": "Audio",
                "pdf": "PDF",
                "text": "Text",
                "download": "Downloads",
                "file": "Other Files",
            }
            for name in ordered:
                full = os.path.join(dir_path, os.path.normpath(name)) if not home else None
                is_dir = True if home else os.path.isdir(full)
                key = "folder" if is_dir else file_kind(name, full)
                groups.setdefault(key, []).append(name)
            other_keys = sorted(
                (k for k in groups if k != "folder"),
                key=lambda k: type_labels.get(k, k).lower(),
                reverse=(order == "desc"))
            group_keys = (["folder"] if "folder" in groups else []) + other_keys
            group_labels = type_labels
        else:
            for name in ordered:
                try:
                    key = date_group(dates.get(name, stats[name][1]))
                except (OverflowError, OSError, ValueError):
                    key = "older"
                groups.setdefault(key, []).append(name)
            group_keys = [k for k, _ in DATE_GROUPS if k in groups]
            group_labels = dict(DATE_GROUPS)

        blocks = []
        for key in group_keys:
            names = groups.get(key)
            if not names:
                continue
            label = group_labels[key]
            tiles = []
            for name in names:
                full = os.path.join(dir_path, os.path.normpath(name)) if not home else None
                is_dir = True if home else os.path.isdir(full)
                q = link_for("%s/%s" % (rel, name) if rel else name,
                             trailing_slash=is_dir)
                size = "" if is_dir else human_size(stats[name][0])
                icon = (SHARE_ICON if home else
                        (svg_icon("folder") if is_dir else
                         svg_icon({"image": "image", "video": "video",
                                   "audio": "music", "pdf": "pdf",
                                   "text": "file", "file": "file",
                                   "download": "package"}[file_kind(name, full)])))
                try:
                    when = datetime.fromtimestamp(stats[name][1]).strftime(
                        "%Y-%m-%d %H:%M")
                except (OverflowError, OSError, ValueError):
                    when = "?"
                display_name = os.path.basename(os.path.normpath(name)) if is_search else name
                tiles.append(self._tile(
                    name=name, href=f"{q}{qs_file if not is_dir else qs}",
                    icon=icon, size=size, when=when,
                    kind="folder" if is_dir else file_kind(name, full),
                    full=full, is_dir=is_dir, stats=stats[name],
                    unavailable=(home and not os.path.isdir(state.SHARES[name])),
                    display_name=display_name,
                    path=key if is_search else ""))
            blocks.append(
                '<details class="group" open>\n'
                f' <summary><span class="chev"></span>'
                f'<span class="gname">{html.escape(label)}</span>'
                f'<span class="gcount">{len(names)}</span></summary>\n'
                ' <div class="grid">\n' + "\n".join(tiles) + '\n </div>\n'
                '</details>')

        groups_html = "\n".join(blocks) if blocks else \
            '<p class="empty">This folder is empty.</p>'
        # an image folder gets a slideshow button in front of the search box;
        # it plays the folder's images, one every few seconds
        slideshow = ("" if home or not os.path.isdir(dir_path)
                     or not folder_is_image(dir_path) else
                     '<a class="btn slideshow-btn" href="?slideshow=1" '
                     'title="Play every image in this folder as a slideshow">'
                     f'<span class="mi">{svg_icon("play")}</span>'
                     '<span class="btn-text">Play Slideshow</span></a>')
        # the tile view: thumbnails for image folders by default; the header
        # button cycles auto -> thumbnail -> small icon and is remembered
        thumb_toggle = ('<button class="btn" id="thumb-toggle" type="button" '
                        'title="Tiles as thumbnails, small icons, or auto '
                        '(image folders as thumbnails)" aria-label="Tiles: Auto" '
                        'data-mode="auto">'
                        f'<span class="mi">{svg_icon("view-auto")}</span>'
                        '<span class="btn-text" id="thumb-mode-label">'
                        'Tiles: Auto</span></button>')
        return self._send_folder_page(rel, sort_key, order, groups_html,
                                      plain=home,
                                      music_popup=self.music_popup_html(
                                          dir_path, shuffle) if music_popup
                                          else "", query=query,
                                      slideshow=slideshow,
                                      thumb_toggle=thumb_toggle,
                                      group_by=group_by)

    def _send_folder_page(self, rel, sort_key, order, groups_html,
                          plain=False, music_popup="", query="", slideshow="",
                          thumb_toggle="", group_by="auto"):
        """Fill the folder template around an already built grid.

        plain=True drops the folder-only actions (zip download, upload): the
         home page and a folder that is not available have neither, and
         music_popup carries the playlist popup over the listing. query is the
         live search term, which only lives in the URL - the listing itself is
         always complete, so a browser reload keeps the filter. slideshow is
         the image folder's slideshow button.
        """
        display = "/" if not rel else "/" + rel
        crumbs = breadcrumbs(rel, crumb_query(self.path))
        zip_btn = ("" if plain else
                   '<a class="btn" href="?zip=1" data-mp-dl data-mp-name="%s" '
                   'title="Download this whole folder as a zip archive">'
                   '<span class="mi">%s</span>'
                   '<span class="btn-text">Download whole folder as Zip</span></a>'
                   % (html.escape(os.path.basename(rel.rstrip("/")) or "Home",
                                  quote=True), svg_icon("download")))
        search_box = ("" if plain else
                      '<span class="fsearch-wrap">'
                      f'{svg_icon("search", cls="ico fsearch-ico")}'
                      '<input class="fsearch" id="folder-search" type="search" '
                      f'value="{html.escape(query, quote=True)}" '
                      'placeholder="Search" '
                      'title="Filter this folder (Esc clears)" '
                      'autocomplete="off" spellcheck="false">'
                      '</span>')
        opts = "".join(
            f'<option value="{k}"{" selected" if k == sort_key else ""}>{lab}</option>'
            for k, lab in (("name", "Name"), ("size", "Size"), ("mtime", "Date"), ("type", "Type")))
        # (hoisted out of the f-string: a backslash in an f-string
        # expression is a syntax error before Python 3.12)
        sort_arrow = svg_icon("chevron-up" if order == "asc" else "chevron-down")
        group_opts = "".join(
            f'<option value="{k}"{" selected" if k == group_by else ""}>{lab}</option>'
            for k, lab in (("auto", "Auto"), ("type", "File type"), ("date", "Date")))
        sort_box = (
            '<span class="sortbox" title="Sort">'
            # arrow first so it lines up with the other menu icons
            f'<a class="sortdir" id="sort-dir" '
            f'href="?sort={sort_key}&order={"desc" if order == "asc" else "asc"}" '
            f'title="Reverse order">'
            f'{sort_arrow}</a>'
            f'<span class="sortlabel">Order by</span>'
            f'<select class="sortsel" id="sort-key" aria-label="Sort by">{opts}</select>'
            '</span>'
            '<span class="sortbox" title="Group by">'
            '<span class="sortlabel">Group by</span>'
            f'<select class="sortsel" id="group-key" aria-label="Group by">{group_opts}</select>'
            '</span>')
        page = render_template(
            PAGE_TEMPLATE,
            PATH=html.escape(display),
            CRUMBS=crumbs,
            GROUPS=groups_html,
            TITLE="myFTP - " + html.escape(display),
            ACTIONS=_actions_for(self),
            FOLDERDL=zip_btn,
            MUSICPOP=music_popup,
            SORTBOX=sort_box,
            SEARCH=search_box,
            SLIDESHOW=slideshow,
            THUMBTOGGLE=thumb_toggle,
            UPLOAD=("/" + UPLOAD_SHARE_NAME) if self.uploads_allowed() else "",
        )
        page = page.replace("<body>",
                            '<body data-infer-version="%d">' % INFER_VERSION)
        body = page.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    @staticmethod
    def _home_tile(name, href, path, unavailable, stats, icon=None):
        """The home page card for one served folder: icon, name, its path.

        It keeps the `tile` class and the same data-* attributes as a listing
        row, so the details pane works the same way here.
        """
        size_bytes, mtime = stats
        try:
            when = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
        except (OverflowError, OSError, ValueError):
            when = "?"
        state = "not available" if unavailable else path
        cls = "tile hometile unavailable" if unavailable else "tile hometile"
        attrs = " ".join([
            f'class="{cls}" href="{href}" data-name="{html.escape(name)}"',
            f'data-kind="folder" data-type="folder"',
            f'data-size="{size_bytes}" data-created="?"',
            f'data-modified="{html.escape(when)}" data-dir="1"',
            f'data-href="{href}"'])
        return (f'<a {attrs} title="{html.escape(name)} - '
                f'{html.escape(state)}">'
                f'<span class="ticon">{icon or SHARE_ICON}</span>'
                f'<span class="tname">{html.escape(name)}</span>'
                f'<span class="tsize">{html.escape(state)}</span></a>')

    @staticmethod
    def _home_group(label, tiles_html):
        """A collapsed-open titled group of home-page cards, the same shape as
        the dated groups a folder listing uses."""
        parts = [p for p in tiles_html if p]
        return ('<details class="group" open>\n'
                '<summary><span class="chev"></span>'
                f'<span class="gname">{html.escape(label)}</span>'
                f'<span class="gcount">{len(parts)}</span></summary>\n'
                '<div class="grid homegrid">\n' + "\n".join(parts) + '\n</div>\n'
                '</details>')

    def _uploads_block(self, qs):
        """The home page's separate 'Uploads' group: one tile that opens the
        upload folder. Uploads land here (see _do_post), so it is a destination
        rather than a mounted folder - hence its own group and a send icon
        instead of the drive mark."""
        if state.UPLOAD_ROOT is None or not self.uploads_allowed():
            return ""
        name = UPLOADS_LABEL
        href = "/" + UPLOAD_SHARE_NAME + "/" + qs
        available = state.UPLOAD_ROOT is not None and os.path.isdir(state.UPLOAD_ROOT)
        try:
            entries = ([n for n in os.listdir(state.UPLOAD_ROOT)
                        if not is_hidden_name(n)]
                       if available else [])
        except OSError:
            entries = []
        stats = (0, os.path.getmtime(state.UPLOAD_ROOT)) if available else (0, 0)
        tile = self._home_tile(name, href, state.UPLOAD_ROOT or "", not available,
                               stats, icon=UPLOAD_ICON)
        return self._home_group(UPLOADS_LABEL, [tile])

    @staticmethod
    def _tile(name, href, icon, size, when, kind, full, is_dir, stats,
              unavailable=False, display_name=None, path=None):
        """One entry in the grouped icon grid, carrying its details as data-*."""
        size_bytes, mtime = stats
        if display_name is None:
            display_name = name
        try:
            created = datetime.fromtimestamp(os.path.getctime(full)).strftime(
                "%Y-%m-%d %H:%M") if full else "?"
        except (OSError, OverflowError, ValueError, TypeError):
            created = "?"
        try:
            modified = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
        except (OverflowError, OSError, ValueError):
            modified = "?"
        if unavailable:
            modified = "not available"
        try:
            ctype = (mime_of(full) if full else
                     ("folder" if is_dir else "unknown"))
        except OSError:
            ctype = "unknown"
        cls = "tile unavailable" if unavailable else "tile"
        note = " - not available" if unavailable else ""
        attrs = [
            f'class="{cls}" href="{href}" data-name="{html.escape(display_name)}"',
            f'data-kind="{kind}" data-type="{html.escape(ctype)}"',
            f'data-size="{size_bytes}" data-created="{created}"',
            f'data-modified="{modified}" data-dir="{1 if is_dir else 0}"',
            f'data-href="{href}"']
        if path:
            attrs.append(f'data-path="{html.escape(path)}"')
        attr_str = " ".join(attrs)
        return (f'<a {attr_str} title="{html.escape(name)}{note} - {size} - '
                f'{modified}">'
                f'<span class="ticon">{icon}</span>'
                f'<span class="tname">{html.escape(display_name)}{note}</span>'
                f'<span class="tsize">{size}</span></a>')

    # ---- image viewer navigation ----------------------------------------
    def sibling_images(self, full_path, rel_path):
        """Every image next to this one, in listing order, for the arrows.
        Each entry carries the page URL and the viewer URL (already scaled),
        so moving to the next image is a src swap, not a page load. Folders
        and hidden files never appear.
        """
        name = os.path.basename(full_path)
        dir_path = os.path.dirname(full_path)
        rel_dir = (os.path.dirname(rel_path) + "/").replace("//", "")
        images = self.ordered_images(dir_path)
        if name not in images:
            images.insert(0, name)       # keep the current file reachable
        at = images.index(name)
        nav = []
        # the listing this file was opened from rides along: the viewer writes
        # these URLs into the address bar as you walk the images, and the back
        # button, Escape and Backspace all land back on that listing - with its
        # sort and its search - rather than on the folder stripped of them
        qs = crumb_query(self.path)
        suffix = ("?" + qs) if qs else ""
        # the viewer URL joins with & once the entry carries the listing query,
        # or the second ? would swallow the scale into one meaningless value
        raw_q = ("&" if suffix else "?") + f"raw=1&scale={IMAGE_SCALE_VIEW}"
        for f in images:
            href = link_for(rel_dir + f) + suffix
            nav.append({
                "name": f,
                "href": href,
                "src": f"{href}{raw_q}",
            })
        return {"images": nav, "index": at}

    def ordered_images(self, dir_path):
        """Every image in a folder, in the order the listing shows them.

        One order for the whole app: the grid renders it, the viewer's
        arrows walk it and a slideshow opens on its first image, so a
        photo's place in it never depends on which of those asks. An image
        is ordered by the day it was taken rather than the day it landed
        on disk, the same way the listing groups it.
        """
        try:
            files = [f for f in os.listdir(dir_path)
                     if not is_hidden_name(f)
                     and os.path.isfile(os.path.join(dir_path, f))]
        except OSError:
            return []
        sort_key, order = self.sort_state()
        stats = {}
        dates = {}
        for f in files:
            try:
                stats[f] = (os.path.getsize(os.path.join(dir_path, f)),
                            os.path.getmtime(os.path.join(dir_path, f)))
            except OSError:
                stats[f] = (0, 0)
            taken = image_taken(os.path.join(dir_path, f))
            dates[f] = taken if taken is not None else stats[f][1]

        def sort_key_fn(f):
            if sort_key == "size":
                return (stats[f][0], f.lower())
            if sort_key == "mtime":
                return (dates[f], f.lower())
            if sort_key == "type":
                return (os.path.splitext(f)[1].lower().lstrip("."), f.lower())
            return (f.lower(),)

        files.sort(key=sort_key_fn, reverse=(order == "desc"))
        return [f for f in files if file_kind(f) == "image"]


class FileViewMixin:
    """The viewer page a file opens in."""

    def send_viewer(self, rel_path, full):
        q = link_for(rel_path)
        raw = q + "?raw=1"
        kind = file_kind(rel_path, full)
        media = ""
        popup = ""
        if kind == "image":
            # raw formats hand out their own preview JPEG scaled down;
            # the arrows walk through every image in this folder
            nav = self.sibling_images(full, rel_path)
            # arriving from the folder's Slideshow button: play each image for
            # a few seconds (the viewer auto-advances)
            if urllib.parse.parse_qs(
                    urllib.parse.urlsplit(self.path).query).get("slideshow"):
                nav["slideshow"] = True
            media = render_template(
                IMAGE_TEMPLATE,
                SRC=html.escape(f"{q}?raw=1&scale={IMAGE_SCALE_VIEW}"),
                ALT=html.escape(rel_path),
                NAV=json.dumps(nav).replace("<", "\\u003c"),
            )
        elif kind == "video":
            subtitle = find_subtitle(full)
            sub_url = (link_for(os.path.join(
                os.path.dirname(rel_path), subtitle).replace(os.sep, "/"))
                + "?raw=1") if subtitle else ""
            # HEVC, mkv, avi, wmv... are played through ffmpeg instead of
            # relying on the browser (which usually cannot decode them).
            convert = needs_transcode(full) and shutil.which("ffmpeg") is not None
            src = f"{q}?raw=1&transcode=1" if convert else f"{q}?raw=1"
            media = render_template(
                VIDEO_TEMPLATE,
                SRC=json.dumps(src),
                SUBS=json.dumps(sub_url),
                TRANSCODE=json.dumps(f"{q}?raw=1&transcode=1"),
                NATIVE=json.dumps(f"{q}?raw=1"),
                CONVERTED="true" if convert else "false",
                NAV=json.dumps(
                    sibling_videos(full, rel_path,
                                   crumb_query(self.path))).replace("<", "\\u003c"),
            )
        elif kind == "audio":
            # one song plays in the same popup player as a whole folder
            media = ""
            popup = self.music_popup_html(os.path.dirname(full), only=full)
        elif kind == "pdf":
            # Rendered in-page with PDF.js (static/pdf-viewer.js). Phones and
            # tablets only paint page 1 of an <iframe>, and the native viewer
            # has no controls we can style, so we draw it ourselves.
            nav = sibling_pdfs(full, rel_path, crumb_query(self.path))
            media = render_template(
                PDF_TEMPLATE,
                PDFURL=json.dumps(f"{q}?raw=1"),
                NAV=json.dumps(nav).replace("<", "\\u003c"),
            )
        elif kind == "text":
            media = render_template(
                TEXT_TEMPLATE,
                EDSRC=json.dumps(f"{q}?raw=1"),
                EDNAME=json.dumps(rel_path),
            )
        else:
            media = (f'<p>No preview for this file type.</p>'
                     f'<a class="btn" href="{raw}" download '
                     f'data-mp-dl data-mp-name="{html.escape(os.path.basename(rel_path), quote=True)}"'
                     f'>Download</a>')

        open_btn = (f'<a class="btn" href="{raw}" target="_blank" rel="noopener">'
                    f'Open</a>' if kind == "pdf" else "")
        # raw, HEIC and TIFF images get a JPEG save next to the plain
        # download, since they are the formats no computer shows by default
        ext = os.path.splitext(rel_path)[1].lower()
        jpg_btn = (f'<a class="btn" href="{q}?jpg=1" download data-mp-dl '
                   f'data-mp-name="{html.escape(os.path.basename(rel_path), quote=True)}" '
                   f'title="Save {html.escape(os.path.basename(rel_path))} '
                   f'as a JPEG"><span class="mi">{svg_icon("image")}</span>'
                   f'<span class="btn-text">Save as JPG</span></a>'
                   if kind == "image" and ext not in NATIVE_IMAGE_EXTS else "")
        # same breadcrumbs as the folder view: Home / ... / this file
        crumbs = breadcrumbs(rel_path, crumb_query(self.path))
        icon = svg_icon({"image": "image", "video": "video",
                         "audio": "music", "pdf": "pdf", "text": "file",
                         "file": "file", "download": "package"}[kind])
        crumbs = crumbs.replace(
            '<span class="crumb current" aria-current="page">',
            '<span class="crumb current" aria-current="page">'
            f'<span class="cicon">{icon}</span>')
        page = render_template(
            VIEWER_TEMPLATE,
            MEDIA=media,
            NAME=html.escape(rel_path),
            HREF=q,
            OPEN=open_btn + jpg_btn,
            CRUMBS=crumbs,
            ACTIONS=_actions_for(self),
            UPLOAD=("/" + UPLOAD_SHARE_NAME) if self.uploads_allowed() else "",
            MUSICPOP=popup,
            VCLASS=(" pdfview" if kind == "pdf"
                    else (" videoview" if kind == "video"
                          else (" imgview" if kind == "image"
                                else (" editview" if kind == "text" else "")))),
            BODYCLASS=("pdf" if kind == "pdf"
                       else ("video" if kind == "video"
                             else ("image" if kind == "image"
                                   else ("text" if kind == "text" else "")))),
        )
        body = page.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class MusicMixin:
    """The playlist popup: the folder's tracks, and their runtimes."""

    def music_popup_html(self, dir_path, shuffle=False, only=None):
        """The playlist popup markup, shown on top of the current page.

        A whole folder is the queue; `only` plays a single audio file instead
        (the file page uses it, so opening a song uses the same player).

        Tracks are always sent in folder order: the browser shuffles them from
        a seed it keeps in the URL, so the same ?shuffle=1&seed=... link
        always produces the same queue on any device.

        Durations are only carried when a track has been probed before - one
        ffprobe per track would hold a big folder's page for minutes. The
        missing ones are fetched right after, from ?durations=1, which runs
        them off the page path.
        """
        tracks = [only] if only else music_tracks(dir_path)
        nav = []
        for path in tracks:
            href = link_for(self.rel_of(path))
            art_name = album_art(os.path.dirname(path))
            probed = INFO_CACHE.get(path)
            dur = None
            if probed and probed[0] == _stat_key(path):
                dur = (probed[1] or {}).get("duration")
            nav.append({
                "name": os.path.basename(path),
                "rel": self.rel_of(path),
                "href": href,
                "src": href + "?raw=1",
                "art": (link_for(self.rel_of(
                    os.path.join(os.path.dirname(path), art_name)))
                    + "?raw=1&thumb=1") if art_name else None,
                "dur": dur,
            })
        folder_art = album_art(dir_path)
        name = (os.path.basename((only or dir_path).rstrip("\\/")) or "music")
        # a single song has nothing else on the page to go back to, so it gets
        # no close button
        close = ("" if only else
                 '<button class="mp-close" id="music-close" type="button" '
                 f'title="Close the player">{svg_icon("x")}</button>')
        return render_template(
            MUSIC_TEMPLATE,
            NAME=html.escape(name),
            CLOSE=close,
            NAV=json.dumps(
                {"tracks": nav, "solo": bool(only),
                 "shuffle": bool(shuffle),
                 "folderArt": (link_for(self.rel_of(
                     os.path.join(dir_path, folder_art)))
                     + "?raw=1&thumb=1") if folder_art else None,
                 "durations": None if only else
                 link_for(self.rel_of(dir_path),
                          trailing_slash=True) + "?durations=1"})
                .replace("<", "\\u003c"),
        )

    def send_durations(self, full):
        """?durations=1 - {relative path: seconds} for a folder's tracks.

        This is what the playlist uses to show its total runtime, and it runs
        off the page path: the popup opens at once with the tracks it has and
        the missing lengths arrive here, one ffprobe per track but a handful at
        a time so a large folder does not block anything.
        """
        tracks = music_tracks(full)
        missing = [p for p in tracks if not cached_duration(p)]
        if missing:
            with concurrent.futures.ThreadPoolExecutor(
                    max_workers=MUSIC_DURATION_WORKERS) as pool:
                list(pool.map(ffprobe_info, missing))
        out = {}
        for path in tracks:
            info = ffprobe_info(path)
            if info and info.get("duration"):
                out[self.rel_of(path)] = info["duration"]
        return self.send_json(200, {"durations": out})


class InfoMixin:
    """The About and Debug logs pages."""

    def log_files(self):
        try:
            names = [n for n in os.listdir(LOG_DIR)
                     if os.path.isfile(os.path.join(LOG_DIR, n))
                     and n != ".gitkeep"]
        except OSError:
            return []
        entries = []
        for name in names:
            path = os.path.join(LOG_DIR, name)
            try:
                entries.append((name, os.path.getsize(path),
                                os.path.getmtime(path)))
            except OSError:
                continue
        entries.sort(key=lambda item: item[2], reverse=True)
        return entries

    def send_about(self, as_json=False):
        serving = "  ".join("%s=%s" % (name, path)
                            for name, path in state.SHARES.items()
                            if name not in state.HIDDEN_SHARES) or "(none)"
        info = {
            "app": "myFTP",
            "version": APP_VERSION,
            "serving": serving,
            "address": "http://%s:%d/" % (self.request_host(),
                                          self.server_port()),
            "python": sys.version.split()[0],
        }
        if as_json:
            return self.send_json(200, info)
        rows = [
            ("Version", info["version"]),
            ("Serving", info["serving"]),
            ("Address", info["address"]),
            ("Python", info["python"]),
            ("Interface", "standard library; PDF.js under static/"),
        ]
        items = "\n".join(
            f'<tr><th>{html.escape(k)}</th><td>{html.escape(str(v))}</td></tr>'
            for k, v in rows)
        page = render_template(
            ABOUT_TEMPLATE,
            BODY=items,
            ACTIONS=_actions_for(self, "about"),
            UPLOAD="",
            MUSICPOP="",
            NAME="About",
        )
        return self.send_html(page, "myFTP - About")

    def send_logs(self, name=None, raw=False, download=False, files=False):
        if files:
            return self.send_json(200, {"files": [
                {"name": f, "size": s,
                 "modified": datetime.fromtimestamp(m).strftime("%Y-%m-%d %H:%M")}
                for f, s, m in self.log_files()]})
        if raw and name:
            path = self.resolve_log_file(name)
            if not path:
                return self.send_error(404, "No such log file")
            if download:
                return self.send_file(path, inline=False,
                                      cache="no-store")
            return self.send_file(path, inline=True, cache="no-store")

        entries = self.log_files()
        # An unknown or empty name just falls back to the newest log file.
        selected = (name if self.resolve_log_file(name)
                    else (entries[0][0] if entries else ""))
        links = []
        for fname, size, mtime in entries:
            stamp = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
            current = " class='current'" if fname == selected else ""
            links.append(f"<li{current}><a href=\"?logs={urllib.parse.quote(fname)}\">"
                         f"{html.escape(fname)}</a>"
                         f"<span class='meta'>{human_size(size)} &middot; {stamp}"
                         f"</span></li>")
        if not links:
            links.append("<li class='empty'>No log files yet - start the server "
                         "and reload.</li>")
        page = render_template(
            LOGS_TEMPLATE,
            FILES="\n".join(links),
            NAME=html.escape(urllib.parse.quote(selected)),
            SELECTED=html.escape(selected or "no log file"),
            ACTIONS=_actions_for(self, "logs"),
            MUSICPOP="",
            UPLOAD="",
        )
        return self.send_html(page, "myFTP - Debug logs")

    def resolve_log_file(self, name):
        if not name or name != os.path.basename(name):
            return None
        full = os.path.join(LOG_DIR, name)
        if os.path.isfile(full):
            return full
        return None
