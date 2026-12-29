"""The HTML and URL surface every page is built from.

The templates live in templates/ so the HTML and CSS can be edited on their
own; this module reads them and provides the pieces that are shared between
pages: the breadcrumbs, the header menu buttons, the URL helpers and the
"next/previous file in this folder" lists the viewers walk.
"""
import html
import os
import re
import urllib.parse

from myftp import state
from myftp.icons import svg_icon
from myftp.kinds import file_kind, is_hidden_name
from myftp.state import (DATA_ROOT, SHARES, SHARE_ICON, UPLOADS_LABEL,
                         UPLOAD_ICON, UPLOAD_SHARE_NAME)

TAG_PATTERN = re.compile(r"%%([A-Za-z0-9_]+)%%")


def render_template(template, context=None, **kwargs):
    """Render a template by replacing %%TAG%% placeholders in a single compiled pass.

    Placeholders can be provided as a dictionary (e.g. {'TAG': 'value'} or
    {'%%TAG%%': 'value'}) or as keyword arguments (e.g. TAG='value').
    Tags not provided in context/kwargs are left intact.
    """
    mapping = {}
    if context:
        for k, v in context.items():
            key = k.strip("%")
            mapping[key] = "" if v is None else str(v)
    for k, v in kwargs.items():
        key = k.strip("%")
        mapping[key] = "" if v is None else str(v)

    def _replace(match):
        key = match.group(1)
        return mapping.get(key, match.group(0))

    return TAG_PATTERN.sub(_replace, template)


# --------------------------------------------------------------------------
# templates: the HTML/CSS lives in templates/ so it can be edited on its own
# --------------------------------------------------------------------------

TEMPLATES_DIR = os.path.join(DATA_ROOT, "templates")


def _read_template(name):
    with open(os.path.join(TEMPLATES_DIR, name), "r", encoding="utf-8") as f:
        return f.read()


def load_template(name, full_page=True):
    """Read a template, injecting the shared CSS and modal fragments."""
    html = _read_template(name)
    if full_page:
        shared = (_read_template("_theme.css") + _read_template("_share.css")
                  + _read_template("_dialog.css")
                  + _read_template("_music.css") + _read_template("_thumbs.css"))
        if "</style>" in html:
            html = html.replace("</style>", shared + "</style>", 1)
        if "</body>" in html:
            modals = (_read_template("share-modal.html")
                      + _read_template("dialogs-modal.html"))
            html = html.replace("</body>", modals + "</body>", 1)
    return html


PAGE_TEMPLATE = load_template("folder.html")
VIEWER_TEMPLATE = load_template("file.html")
ABOUT_TEMPLATE = load_template("about.html")
LOGS_TEMPLATE = load_template("logs.html")
IMAGE_TEMPLATE = _read_template("image.html")
MUSIC_TEMPLATE = _read_template("music.html")
VIDEO_TEMPLATE = _read_template("video.html")
PDF_TEMPLATE = _read_template("pdf.html")
TEXT_TEMPLATE = _read_template("text.html")


def link_for(rel_path, trailing_slash=False):
    """Build a URL path from a decoded relative path, escaping each segment once."""
    if rel_path in (".", ""):
        return "/"
    parts = [urllib.parse.quote(p)
             for p in rel_path.replace("\\", "/").replace(os.sep, "/")
             .split("/") if p]
    url = "/" + "/".join(parts)
    return url + "/" if trailing_slash else url


def crumb_query(path):
    """The part of a page's query its breadcrumbs carry on.

    The back button and the crumb links all lead back into a listing, and a
    listing remembers how you left it: the sort, its order and the live search.
    Carrying them means the back button lands you where you were, filtered the
    same way, instead of on the folder with the search thrown away. Anything
    else in the URL (a slideshow, a zip, a viewer flag) belongs to the page you
    are leaving, not to the one you are going back to.
    """
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(path).query,
                                  keep_blank_values=True)
    keep = {}
    for key in ("sort", "order", "group", "q"):
        value = (query.get(key) or [""])[0]
        if value:
            keep[key] = value
    return urllib.parse.urlencode(keep)


def breadcrumbs(rel, qs=""):
    """Back button + Home / folder / folder path buttons for the header.

    qs is what crumb_query() kept of the page's own query: it rides along on
    every crumb, so each of them opens that listing as you left it.
    """
    parts = []
    suffix = ("?" + qs) if qs else ""
    # virtual paths always use "/" and folders may have been built with os.sep
    pieces = [p for p in rel.replace(os.sep, "/").split("/") if p] \
        if rel not in (".", "") else []
    if pieces:
        parent = "/".join(pieces[:-1]) if len(pieces) > 1 else "."
        back_href = link_for(parent, trailing_slash=True) + suffix
        parts.append(
            '<a class="crumb back" id="back-btn" href="%s" title="Back">'
            '<span class="bicon">%s</span></a>' % (back_href, svg_icon("arrow-left")))
    parts.append('<a class="crumb brand" href="/" title="Home">'
                 '<img class="logo" src="/my-ftp.ico" alt="myFTP">'
                 '<span>Home</span></a>')
    if pieces:
        sep = '<span class="csep">/</span>'
        for i, piece in enumerate(pieces):
            href = (link_for("/".join(pieces[:i + 1]), trailing_slash=True)
                    + suffix)
            # the hidden uploads folder reads as "Uploads", not its route name
            shown = UPLOADS_LABEL if piece == UPLOAD_SHARE_NAME else piece
            # the first level is a served folder, not an ordinary subfolder
            mark = (f'<span class="cicon">{UPLOAD_ICON}</span>'
                    if i == 0 and piece == UPLOAD_SHARE_NAME else
                    f'<span class="cicon">{SHARE_ICON}</span>'
                    if i == 0 and piece in SHARES else "")
            parts.append(sep)
            if i == len(pieces) - 1:
                parts.append('<span class="crumb current" '
                             f'aria-current="page">{mark}'
                             f'{html.escape(shown)}</span>')
            else:
                parts.append(f'<a class="crumb" href="{href}">{mark}'
                             f'{html.escape(shown)}</a>')
    return "".join(parts)


def section_buttons(active="", lan_base="", public_base=False, show_logs=True,
                    show_upload=None):
    """About / Logs / Upload / Share buttons shown in the header menu.

    About and Logs open in an in-page dialog; the full pages are still
    reachable at ?about and ?logs. Upload opens the upload dialog and Share
    copies a link other devices can open: the LAN address normally, or the
    public tunnel URL while a tunnel is on (public_base marks the button so
    the copy handler trusts that base wherever it is clicked). Logs is
    omitted entirely while show_logs is false (a public-URL request with
    log-hiding on) - the handler refuses ?logs there too. Upload is omitted
    when show_upload is false (e.g. uploads disabled on the public URL).

    The order matches the folder template's menu: Download, Upload, Share,
    Details, Logs, About.
    """
    parts = []
    if show_upload is None:
        show_upload = bool(state.UPLOAD_ROOT)
    if show_upload:
        parts.append('<button class="btn" id="upload-btn" type="button" '
                     'title="Upload files or a folder into the SHARED '
                     'directory"><span class="mi">%s</span>'
                     '<span class="btn-text">Upload</span></button>'
                     % svg_icon("upload"))
    share_title = ("Copy the public tunnel link" if public_base
                   else "Copy a link other devices can open")
    public_attr = ' data-public="1"' if public_base else ""
    parts.append(f'<button class="btn" id="share-url-btn" type="button" '
                 f'title="{share_title}"'
                 f'{public_attr} '
                 f'data-base="{html.escape(lan_base)}">'
                 f'<span class="mi">{svg_icon("link")}</span>'
                 f'<span class="btn-text">Share</span></button>')
    for key, icon_name, text in (("logs", "scroll-text", "Logs"),
                                 ("about", "info", "About")):
        if key == "logs" and not show_logs:
            continue
        cls = "btn active" if key == active else "btn"
        parts.append(f'<button class="{cls}" id="{key}-btn" type="button" '
                     f'aria-current="{"page" if key == active else "false"}">'
                     f'<span class="mi">{svg_icon(icon_name)}</span>'
                     f'<span class="btn-text">{text}</span></button>')
    return "\n  ".join(parts)


def sibling_videos(full_path, rel_path, qs=""):
    """Every video next to this one, in name order, for the player arrows.

    qs carries the listing the file was opened from (sort, order, search) the
    way the image arrows' URLs do, so stepping to another video keeps the way
    back to that listing - filtered as you left it - intact.
    """
    dir_path = os.path.dirname(full_path)
    folder = ("%s/" % os.path.dirname(rel_path)).replace("\\", "/")
    name = os.path.basename(full_path)
    try:
        names = sorted((f for f in os.listdir(dir_path)
                        if not is_hidden_name(f)
                        and os.path.isfile(os.path.join(dir_path, f))),
                       key=lambda n: n.lower())
    except OSError:
        names = [name]
    videos = [n for n in names if file_kind(n) == "video"]
    if name not in videos:
        videos.insert(0, name)       # keep the playing file reachable
    suffix = ("?" + qs) if qs else ""
    return {"index": videos.index(name),
            "videos": [{"name": n, "href": link_for(folder + n) + suffix}
                       for n in videos]}


def sibling_pdfs(full_path, rel_path, qs=""):
    """Every PDF next to this one, in name order, for the prev/next buttons.

    The same listing-query plumbing as sibling_videos: stepping to another
    PDF carries the sort and search so the way back stays intact.
    """
    dir_path = os.path.dirname(full_path)
    folder = ("%s/" % os.path.dirname(rel_path)).replace("\\", "/")
    name = os.path.basename(full_path)
    try:
        names = sorted((f for f in os.listdir(dir_path)
                        if not is_hidden_name(f)
                        and os.path.isfile(os.path.join(dir_path, f))),
                       key=lambda n: n.lower())
    except OSError:
        names = [name]
    pdfs = [n for n in names if file_kind(n) == "pdf"]
    if name not in pdfs:
        pdfs.insert(0, name)
    suffix = ("?" + qs) if qs else ""
    return {"index": pdfs.index(name),
            "pdfs": [{"name": n, "href": link_for(folder + n) + suffix}
                     for n in pdfs]}
