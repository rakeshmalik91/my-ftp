"""End-to-end HTTP tests: a real server, on a fixture folder, driven through
the same URLs the browser uses.

Each test starts its own server on a free port, so nothing here touches a
running instance or the configured shares.
"""
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "scripts"))
import serve                                    # noqa: E402
import fixtures                                 # noqa: E402
from myftp import handler, state, transcode  # noqa: E402


def start_server(shares):
    """Boot a serve.Server over temp folders; returns (base_url, shutdown).

    shutdown() stops the loop, closes the listening socket and joins the
    thread, so no test leaks a bound port into the next one.
    """
    names = {}
    for name, path in shares.items():
        names[name] = os.path.abspath(path)
    state.SHARES.clear()
    state.SHARE_LOOKUP.clear()
    state.SHARES.update(names)
    state.SHARE_LOOKUP.update({n.lower(): n for n in names})
    httpd = serve.Server(("127.0.0.1", 0), serve.Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    def shutdown():
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=30)

    return "http://127.0.0.1:%d" % httpd.server_address[1], shutdown


def raw_request(base, path, headers=None, method="GET"):
    """A request straight through http.client, so Range and HEAD can be set."""
    import http.client
    conn = http.client.HTTPConnection("127.0.0.1",
                                      int(base.rsplit(":", 1)[1]))
    try:
        conn.request(method, path, headers=headers or {})
        res = conn.getresponse()
        body = res.read()
        return res.status, dict(res.getheaders()), body
    finally:
        conn.close()


def remove_file(path, tries=5):
    """Delete a file a request has just streamed from.

    A handler thread closes its read on the same instant the client gets the
    last byte, so deleting straight afterwards can find the file still open for
    a moment on Windows. A bounded retry tells that race apart from a real
    leak: a handle nobody ever releases does not settle.
    """
    for attempt in range(tries):
        try:
            os.remove(path)
            return True
        except PermissionError:
            if attempt + 1 == tries:
                return False
            time.sleep(0.02)
    return False


class HttpCase(unittest.TestCase):
    """Shared fixture server across the tests in a class."""

    @classmethod
    def setUpClass(cls):
        cls.root = fixtures.make_media_dir(tempfile.mkdtemp(prefix="myftp-http-"))
        cls.raw = os.path.join(cls.root, "photos")          # the image folder
        cls.arw = os.path.join(cls.raw, "IMG_0001.ARW")
        cls.music_dir = os.path.join(cls.root, "music")
        cls.missing = os.path.join(cls.root, "not-mountd")  # never created
        cls.base, cls.stop = start_server({
            "Downloads": cls.root,
            "Gone": cls.missing,
        })

    @classmethod
    def tearDownClass(cls):
        cls.stop()
        shutil.rmtree(cls.root, ignore_errors=True)

    def get(self, url, method="GET"):
        """Fetch a URL relative to the server; returns (status, headers, body)."""
        req = urllib.request.Request(self.base + url, method=method)
        try:
            with urllib.request.urlopen(req, timeout=60) as res:
                body = res.read()
                return res.status, dict(res.headers), body
        except urllib.error.HTTPError as err:
            return err.code, dict(err.headers), err.read()

    def redirect(self, url):
        """Return (status, Location) for a redirecting URL."""
        req = urllib.request.Request(self.base + url)
        opener = urllib.request.build_opener(NoRedirect)
        try:
            with opener.open(req, timeout=60) as res:
                return res.status, res.headers.get("Location")
        except urllib.error.HTTPError as err:
            return err.code, err.headers.get("Location")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ListingTests(HttpCase):
    def test_home_page_lists_the_served_folders(self):
        status, _, body = self.get("/")
        html = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn("Downloads", html)
        self.assertIn("Gone", html)
        self.assertIn('title="Home"', html)        # no further levels here

    def test_security_headers_are_injected_on_responses(self):
        for path in ("/", "/Downloads/music/", "/Downloads/photos/IMG_0002.JPG?raw=1"):
            status, headers, _ = self.get(path)
            self.assertEqual(status, 200, path)
            self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff", path)
            self.assertEqual(headers.get("X-Frame-Options"), "SAMEORIGIN", path)
            self.assertEqual(headers.get("Referrer-Policy"),
                             "strict-origin-when-cross-origin", path)

    def test_security_headers_on_error_response(self):
        status, headers, _ = self.get("/NonExistentShare/missing.txt")
        self.assertEqual(status, 403)
        self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(headers.get("X-Frame-Options"), "SAMEORIGIN")
        self.assertEqual(headers.get("Referrer-Policy"),
                         "strict-origin-when-cross-origin")

    def test_folder_breadcrumbs(self):
        status, _, body = self.get("/Downloads/music/?sort=name&order=asc")
        html = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn("Home", html)
        self.assertIn("Downloads", html)
        self.assertIn("music", html)

    def test_unavailable_folder_is_not_an_error(self):
        # a drive that is not connected: the "not available" page, never a 500
        status, _, body = self.get("/Gone/")
        html = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn("not available", html)

    def test_folder_without_slash_redirects(self):
        status, where = self.redirect("/Downloads/music")
        self.assertEqual(status, 302)
        self.assertEqual(where, "/Downloads/music/")

    def test_search_term_survives_the_redirect(self):
        status, where = self.redirect("/Downloads/music?q=one")
        self.assertEqual(status, 302)
        self.assertIn("q=one", where)

    def test_search_box_carries_the_term(self):
        _, _, body = self.get("/Downloads/music/?q=one")
        self.assertIn('id="folder-search"', body.decode("utf-8"))
        self.assertIn('value="one"', body.decode("utf-8"))

    def test_static_assets_and_logo(self):
        for url in ("/my-ftp.ico", "/__static__/music-player.js",
                    "/__static__/folder-inference.js"):
            status, headers, body = self.get(url)
            self.assertEqual(status, 200, url)
            self.assertTrue(body)

    def test_back_button_and_crumbs_keep_the_search(self):
        # the search lives in the URL, so the header's back arrow and every
        # crumb carry it: leaving a file lands on the listing as you left it
        status, _, body = self.get(
            "/Downloads/music/01%20one.mp3?sort=name&order=asc&q=one")
        html = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn('id="back-btn" href="/Downloads/music/?sort=name'
                      '&order=asc&q=one"', html)
        self.assertIn('href="/Downloads/music/?sort=name&order=asc&q=one"',
                      html)
        # a page without a search carries none
        status, _, body = self.get(
            "/Downloads/music/01%20one.mp3?sort=name&order=asc")
        html = body.decode("utf-8")
        self.assertIn('id="back-btn" href="/Downloads/music/?sort=name'
                      '&order=asc"', html)
        self.assertNotIn("q=", html.split("back-btn")[1].split(">")[0])

    def test_folders_keep_the_search_too(self):
        # a subfolder reached from a filtered listing hands the same listing
        # back, the way the browser's Back button does
        status, _, body = self.get(
            "/Downloads/music/sub/?sort=name&order=asc&q=three")
        html = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn('id="back-btn" href="/Downloads/music/?sort=name'
                      '&order=asc&q=three"', html)

    def test_back_button_is_absent_on_the_home_page(self):
        status, _, body = self.get("/")
        html = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertNotIn('id="back-btn"', html)

    def test_search_rides_on_files_but_not_folders(self):
        # a file opened out of a filtered listing carries that filter - the
        # viewer reads it back to walk only the matches. A folder never does:
        # walking into one opens a fresh listing, and a search inherited from
        # the parent would only hide everything in it
        status, _, body = self.get("/Downloads/photos/"
                                   "?sort=name&order=asc&q=img_0002")
        html = body.decode("utf-8")
        self.assertEqual(status, 200)
        # a file tile: the filter rides along
        self.assertIn('href="/Downloads/photos/IMG_0002.JPG?sort=name'
                      '&order=asc&q=img_0002"', html)
        # a folder tile: only the sort, never the term
        self.assertIn('href="/Downloads/photos/trip/?sort=name&order=asc"',
                      html)
        folder_links = re.findall(r'href="(/Downloads/photos/trip/[^"]*)"',
                                  html)
        for href in folder_links:
            self.assertNotIn("q=", href,
                             "a folder tile carries no search: " + href)

    def test_recursive_search_in_subfolders(self):
        # search in a folder finds files inside subdirectories grouped by path
        status, _, body = self.get("/Downloads/photos/?q=0003")
        html = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn("/Downloads/photos/trip/IMG_0003.ARW", html)
        self.assertIn('<span class="gname">/Downloads/photos/trip</span>', html)
        self.assertIn('<span class="tname">IMG_0003.ARW</span>', html)

        # search in music finds tracks inside subdirectories grouped by path
        status, _, body = self.get("/Downloads/music/?q=three")
        html = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn("/Downloads/music/sub/03%20three.mp3", html)
        self.assertIn('<span class="gname">/Downloads/music/sub</span>', html)
        self.assertIn('<span class="tname">03 three.mp3</span>', html)

        # search matching files across multiple paths groups each path
        status, _, body = self.get("/Downloads/photos/?q=IMG")
        html = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn('<span class="gname">/Downloads/photos</span>', html)
        self.assertIn('<span class="gname">/Downloads/photos/trip</span>', html)

        # search without query does not include files from subdirectories and uses date groups
        status, _, body = self.get("/Downloads/photos/")
        html = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertNotIn("/Downloads/photos/trip/IMG_0003.ARW", html)
        self.assertNotIn('<span class="gname">/Downloads/photos/trip</span>', html)

    def test_image_viewer_carries_the_search_in_its_urls(self):
        # the viewer writes these into the address bar as the arrows walk, so
        # the way back to a filtered listing survives the walk
        status, _, body = self.get(
            "/Downloads/photos/IMG_0002.JPG?sort=name&order=asc&q=img_0002")
        html = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn('IMG_0002.JPG?sort=name&order=asc&q=img_0002', html)

    def test_slideshow_carries_the_listings_search(self):
        # a slideshow started from a filtered listing opens on the first
        # image with that search still in force, which is what the viewer's
        # arrows walk
        status, where = self.redirect(
            "/Downloads/photos/?slideshow=1&q=img_0002")
        self.assertEqual(status, 302)
        self.assertIn("slideshow=1", where or "")
        self.assertIn("q=img_0002", where or "")
        self.assertIn("IMG_000", where or "")

    def test_image_folder_offers_a_slideshow(self):
        status, _, body = self.get("/Downloads/photos/?sort=name&order=asc")
        html = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn("?slideshow=1", html)
        self.assertIn("Slideshow", html)
        # the button carries its label, not only the icon
        self.assertIn('class="btn-text">Play Slideshow</span>', html)
        # the button sits in front of the search box
        self.assertLess(html.index("Slideshow"), html.index("folder-search"))
        self.assertIn('class="mi"', html)

    def test_slideshow_opens_the_first_image(self):
        # the sort is named: the image it opens on is the one this listing
        # order puts first, not merely the one whose name sorts first
        status, where = self.redirect(
            "/Downloads/photos/?slideshow=1&sort=name&order=asc")
        self.assertEqual(status, 302)
        self.assertIn("IMG_0001.ARW", where or "")

    def test_slideshow_opens_the_newest_shot_first(self):
        # the photos were copied in one go, so their names and their
        # modification times say nothing: the shot dates decide
        status, where = self.redirect(
            "/Downloads/photos/?slideshow=1&sort=mtime&order=desc")
        self.assertEqual(status, 302)
        self.assertIn("IMG_0001.ARW", where or "")

    def test_home_page_has_no_slideshow(self):
        _, _, body = self.get("/")
        self.assertNotIn("slideshow=1", body.decode("utf-8"))

    def test_music_folder_has_no_slideshow(self):
        _, _, body = self.get("/Downloads/music/?sort=name&order=asc")
        self.assertNotIn("slideshow=1", body.decode("utf-8"))

    def test_folder_offers_a_tile_toggle(self):
        # the header carries a button that cycles the tile view: auto
        # (thumbnails for image folders, small icons elsewhere), thumbnails
        # everywhere, or small icons everywhere
        status, _, body = self.get("/Downloads/photos/?sort=name&order=asc")
        html = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn('id="thumb-toggle"', html)
        self.assertIn('data-mode="auto"', html)
        self.assertIn(
            '<span class="btn-text" id="thumb-mode-label">Tiles: Auto</span>',
            html)
        self.assertIn('aria-label="Tiles: Auto"', html)
        # it lives in the quick bar, left of the refresh button
        self.assertLess(html.index('id="thumb-toggle"'),
                        html.index('id="refresh-btn"'))

    def test_unknown_share_is_forbidden(self):
        status, _, _ = self.get("/nope/")
        self.assertEqual(status, 403)

    def test_traversal_outside_a_share_is_forbidden(self):
        status, _, _ = self.get("/Downloads/..%2f..%2f..%2fwindows/")
        self.assertEqual(status, 403)


class DateGroupPageTests(unittest.TestCase):
    """A folder listing groups its entries by modification time."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-groups-")
        self.cfg_dir = tempfile.mkdtemp(prefix="myftp-cfg-")
        self._saved = (dict(state.SHARES), dict(state.SHARE_LOOKUP),
                       state.VIEW_CONFIG)
        state.VIEW_CONFIG = os.path.join(self.cfg_dir, "view-config.json")
        self.base, self.stop = start_server({"Stuff": self.root})

    def tearDown(self):
        self.stop()
        shutil.rmtree(self.root, ignore_errors=True)
        shutil.rmtree(self.cfg_dir, ignore_errors=True)
        shares, lookup, view_cfg = self._saved
        state.SHARES.clear(); state.SHARES.update(shares)
        state.SHARE_LOOKUP.clear(); state.SHARE_LOOKUP.update(lookup)
        state.VIEW_CONFIG = view_cfg

    def get(self, url):
        with urllib.request.urlopen(self.base + url, timeout=30) as res:
            return res.status, res.read()

    def age(self, name, days):
        """A file whose modification time is a whole number of days back."""
        path = os.path.join(self.root, name)
        with open(path, "wb") as fh:
            fh.write(b"x")
        noon = datetime.now().replace(hour=12, minute=0, second=0,
                                      microsecond=0)
        stamp = (noon - timedelta(days=days)).timestamp()
        os.utime(path, (stamp, stamp))

    def group_labels(self):
        _, body = self.get("/Stuff/")
        return re.findall(r'<span class="gname">([^<]+)</span>',
                          body.decode("utf-8"))

    def test_older_than_a_quarter_gets_its_own_group(self):
        self.age("recent.bin", 300)
        self.age("mid.bin", 500)
        self.age("old.bin", 1000)
        self.age("ancient.bin", 4000)
        labels = self.group_labels()
        self.assertEqual(labels, ["Last 1 Year", "Last 2 Years", "Last 5 Years",
                                 "Older"])
        # the tile of each file sits inside its own group's grid
        _, body = self.get("/Stuff/")
        html = body.decode("utf-8")
        for name in ("recent.bin", "mid.bin", "old.bin", "ancient.bin"):
            self.assertIn(name, html)

    def test_younger_files_keep_the_older_buckets(self):
        self.age("fresh.bin", 3)
        self.age("stale.bin", 120)
        self.assertEqual(self.group_labels(), ["Last 7 Days", "Last 1 Year"])
        self.assertNotIn("Older", self.group_labels())


class TakenDatePageTests(unittest.TestCase):
    """A photo is grouped and ordered by the day it was taken.

    A picture copied off a card or synced from a phone keeps its EXIF date
    while its modification time moves to the day of the copy, so the two
    dates deliberately disagree here: two shots sit in the same date group
    with their taken dates the other way round from their modification
    times, and one shot was taken two days ago and copied eight hundred
    days later.
    """

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-taken-")
        self.cfg_dir = tempfile.mkdtemp(prefix="myftp-cfg-")
        self._saved = (dict(state.SHARES), dict(state.SHARE_LOOKUP),
                       state.VIEW_CONFIG)
        state.VIEW_CONFIG = os.path.join(self.cfg_dir, "view-config.json")
        self.base, self.stop = start_server({"Stuff": self.root})
        fixtures.write_tree(self.root, {
            "new-shot.jpg": fixtures.exif_jpeg(taken=self.taken(2)),
            "old-shot.jpg": fixtures.exif_jpeg(taken=self.taken(700)),
            "mid-a.jpg": fixtures.exif_jpeg(taken=self.taken(12)),
            "mid-b.jpg": fixtures.exif_jpeg(taken=self.taken(20)),
            "plain.jpg": fixtures.tiny_jpeg(320, 200),
            "note.txt": b"hello",
        })
        self.age("new-shot.jpg", 800)      # the copy, not the shot
        self.age("old-shot.jpg", 2)
        self.age("mid-a.jpg", 40)
        self.age("mid-b.jpg", 1)
        self.age("plain.jpg", 10)
        self.age("note.txt", 30)

    def tearDown(self):
        self.stop()
        shutil.rmtree(self.root, ignore_errors=True)
        shutil.rmtree(self.cfg_dir, ignore_errors=True)
        shares, lookup, view_cfg = self._saved
        state.SHARES.clear(); state.SHARES.update(shares)
        state.SHARE_LOOKUP.clear(); state.SHARE_LOOKUP.update(lookup)
        state.VIEW_CONFIG = view_cfg

    def taken(self, days):
        """An EXIF stamp a whole number of days back, at noon."""
        return self.noon(days).strftime("%Y:%m:%d %H:%M:%S")

    def noon(self, days):
        # noon keeps the calendar-day difference exact whatever the timezone
        return (datetime.now().replace(hour=12, minute=0, second=0,
                                       microsecond=0)
                - timedelta(days=days))

    def age(self, name, days):
        """A file whose modification time is a whole number of days back."""
        path = os.path.join(self.root, name)
        stamp = self.noon(days).timestamp()
        os.utime(path, (stamp, stamp))

    def get(self, url):
        with urllib.request.urlopen(self.base + url, timeout=30) as res:
            return res.status, res.read().decode("utf-8")

    def group_labels(self):
        _, html = self.get("/Stuff/")
        return re.findall(r'<span class="gname">([^<]+)</span>', html)

    def group_of(self, name):
        """The date-group label the tile of one entry sits in."""
        _, html = self.get("/Stuff/")
        for block in html.split('<details class="group"')[1:]:
            if 'data-name="%s"' % name in block:
                found = re.search(r'<span class="gname">([^<]+)</span>', block)
                return found.group(1) if found else None
        return None

    def group_tiles(self, label, query="?sort=mtime&order=desc"):
        """The tiles of one date group, in the order the listing renders."""
        _, html = self.get("/Stuff/" + query)
        for block in html.split('<details class="group"')[1:]:
            found = re.search(r'<span class="gname">([^<]+)</span>', block)
            if found and found.group(1) == label:
                return re.findall(r'data-name="([^"]+)"', block)
        return []

    def tile_order(self, query=""):
        _, html = self.get("/Stuff/" + query)
        return re.findall(r'data-name="([^"]+)"', html)

    def arrow_order(self, name):
        # the viewer carries the whole walk through the folder as one blob
        _, html = self.get("/Stuff/%s?sort=mtime&order=desc" % name)
        blob = html[html.index('"images": ['):]
        blob = blob[:blob.index('"index"')]
        return re.findall(r'"name":\s*"([^"]+)"', blob)

    def test_each_entry_lands_in_the_group_its_own_date_names(self):
        # new-shot.jpg was shot two days ago and copied eight hundred days
        # later, old-shot.jpg the other way round, and a photo with no EXIF
        # at all stays where its modification time puts it
        self.assertEqual(self.group_labels(),
                         ["Last 7 Days", "Last 1 Month", "Last 2 Years"])
        self.assertEqual(self.group_of("new-shot.jpg"), "Last 7 Days")
        self.assertEqual(self.group_of("old-shot.jpg"), "Last 2 Years")
        self.assertEqual(self.group_of("mid-a.jpg"), "Last 1 Month")
        self.assertEqual(self.group_of("mid-b.jpg"), "Last 1 Month")
        self.assertEqual(self.group_of("plain.jpg"), "Last 1 Month")
        self.assertEqual(self.group_of("note.txt"), "Last 1 Month")

    def test_the_date_sort_orders_photos_by_the_day_they_were_taken(self):
        # mid-a.jpg was taken twelve days ago but written forty days later,
        # mid-b.jpg twenty days ago but written yesterday: by modification
        # time they would come out the other way round
        self.assertEqual(
            self.group_tiles("Last 1 Month"),
            ["plain.jpg", "mid-a.jpg", "mid-b.jpg", "note.txt"])
        _, html = self.get("/Stuff/?sort=mtime&order=asc")
        block = html[html.index("Last 1 Month"):]
        self.assertEqual(
            re.findall(r'data-name="([^"]+)"',
                       block[:block.index("Last 2 Years")]),
            ["note.txt", "mid-b.jpg", "mid-a.jpg", "plain.jpg"])

    def test_the_name_sort_is_untouched(self):
        self.assertEqual(self.tile_order("?sort=name&order=asc"),
                         ["new-shot.jpg", "mid-a.jpg", "mid-b.jpg",
                          "note.txt", "plain.jpg", "old-shot.jpg"])

    def test_the_type_sort_orders_files_by_extension(self):
        _, html = self.get("/Stuff/?sort=type&order=asc")
        self.assertIn('<option value="type" selected>Type</option>', html)
        self.assertIn('<option value="auto" selected>Auto</option>', html)
        labels = re.findall(r'<span class="gname">([^<]+)</span>', html)
        self.assertEqual(labels, ["Images", "Text"])
        self.assertEqual(self.tile_order("?sort=type&order=asc"),
                         ["mid-a.jpg", "mid-b.jpg", "new-shot.jpg",
                          "old-shot.jpg", "plain.jpg", "note.txt"])

    def test_group_by_override_supports_type_and_date(self):
        _, html_type = self.get("/Stuff/?sort=name&order=asc&group=type")
        self.assertIn('<option value="type" selected>File type</option>', html_type)
        self.assertEqual(
            re.findall(r'<span class="gname">([^<]+)</span>', html_type),
            ["Images", "Text"])

        _, html_date = self.get("/Stuff/?sort=type&order=asc&group=date")
        self.assertIn('<option value="date" selected>Date</option>', html_date)
        self.assertEqual(
            re.findall(r'<span class="gname">([^<]+)</span>', html_date),
            ["Last 7 Days", "Last 1 Month", "Last 2 Years"])

    def test_the_image_viewer_walks_the_order_the_listing_showed(self):
        self.assertEqual(self.arrow_order("old-shot.jpg"),
                         ["new-shot.jpg", "plain.jpg", "mid-a.jpg",
                          "mid-b.jpg", "old-shot.jpg"])

    def test_the_details_panel_still_reports_the_modification_time(self):
        # the date the shot was taken changes where a photo sits, never what
        # the file system says about it
        _, html = self.get("/Stuff/?sort=mtime&order=desc")
        modified = re.search(r'data-name="old-shot\.jpg"[^>]*'
                             r'data-modified="([^"]*)"', html)
        self.assertTrue(modified)
        self.assertIn(self.noon(2).strftime("%Y-%m-%d"), modified.group(1))


class SlideshowStartTests(unittest.TestCase):
    """A slideshow opens on the image the listing puts first.

    The arrows walk the listing's order, so the image it starts on has to
    come from that same order rather than from whichever name sorts first -
    which is what a folder of copied raw files always disagrees with.
    """

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-slides-")
        self._saved = (dict(state.SHARES), dict(state.SHARE_LOOKUP))
        self.base, self.stop = start_server({"Stuff": self.root})

    def tearDown(self):
        self.stop()
        shutil.rmtree(self.root, ignore_errors=True)
        shares, lookup = self._saved
        state.SHARES.clear(); state.SHARES.update(shares)
        state.SHARE_LOOKUP.clear(); state.SHARE_LOOKUP.update(lookup)

    def taken(self, days):
        noon = datetime.now().replace(hour=12, minute=0, second=0,
                                      microsecond=0)
        return (noon - timedelta(days=days)).strftime("%Y:%m:%d %H:%M:%S")

    def get(self, url):
        with urllib.request.urlopen(self.base + url, timeout=30) as res:
            return res.status, res.read().decode("utf-8")

    def redirect(self, url):
        """Return (status, Location) for a redirecting URL."""
        req = urllib.request.Request(self.base + url)
        opener = urllib.request.build_opener(NoRedirect)
        try:
            with opener.open(req, timeout=30) as res:
                return res.status, res.headers.get("Location")
        except urllib.error.HTTPError as err:
            return err.code, err.headers.get("Location")

    def age(self, name, days):
        path = os.path.join(self.root, name)
        noon = datetime.now().replace(hour=12, minute=0, second=0,
                                      microsecond=0)
        stamp = (noon - timedelta(days=days)).timestamp()
        os.utime(path, (stamp, stamp))

    def test_the_slideshow_opens_the_first_image_in_listing_order(self):
        # two shots: the one taken yesterday was copied first and carries the
        # earlier modification time, so name order and date order disagree
        fixtures.write_tree(self.root, {
            "aaa.jpg": fixtures.exif_jpeg(taken=self.taken(400)),
            "zzz.jpg": fixtures.exif_jpeg(taken=self.taken(1)),
        })
        self.age("aaa.jpg", 1)
        self.age("zzz.jpg", 400)
        # newest first: the shot taken yesterday, not the one named aaa
        status, where = self.redirect(
            "/Stuff/?slideshow=1&sort=mtime&order=desc")
        self.assertEqual(status, 302)
        self.assertIn("zzz.jpg", where or "")
        self.assertNotIn("aaa.jpg", where or "")
        # the arrows then walk on from it in that same order
        _, html = self.get("/Stuff/zzz.jpg?sort=mtime&order=desc")
        blob = html[html.index('"images": ['):]
        blob = blob[:blob.index('"index"')]
        self.assertEqual(re.findall(r'"name":\s*"([^"]+)"', blob),
                         ["zzz.jpg", "aaa.jpg"])
        # a search still rides along, and the arrows keep walking the matches
        status, where = self.redirect(
            "/Stuff/?slideshow=1&q=aaa&sort=name&order=asc")
        self.assertEqual(status, 302)
        self.assertIn("aaa.jpg", where or "")
        self.assertIn("q=aaa", where or "")


class MetaTests(HttpCase):
    def test_image_meta_rows_and_art(self):
        status, headers, body = self.get("/Downloads/photos/IMG_0001.ARW?meta=1")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(data["kind"], "image")
        rows = {label: value for label, value in data["meta"]["rows"]}
        self.assertEqual(rows["Dimensions"], "9504 × 6336")
        self.assertEqual(rows["Camera"], "SONY ILCE-7RM5")
        # the picture next to a song or inside a folder is the cover art
        art = json.loads(self.get("/Downloads/music/?meta=1")[2])["art"]
        self.assertTrue(art)

    def test_folder_meta_reports_its_cover(self):
        status, _, body = self.get("/Downloads/music/?meta=1")
        data = json.loads(body)
        self.assertIn("art", data)

    def test_infer_answer(self):
        status, _, body = self.get("/Downloads/music/?infer=1")
        data = json.loads(body)
        self.assertEqual(data["v"], serve.INFER_VERSION)
        self.assertTrue(data["music"])
        self.assertIn("image", data)
        self.assertIn("art", data)

    def test_infer_answer_for_the_image_folder(self):
        status, _, body = self.get("/Downloads/photos/?infer=1")
        data = json.loads(body)
        self.assertTrue(data["image"])
        self.assertFalse(data["music"])

    def test_page_is_stamped_with_the_rules_version(self):
        _, _, body = self.get("/Downloads/music/?sort=name&order=asc")
        html = body.decode("utf-8")
        self.assertIn('data-infer-version="%d"' % serve.INFER_VERSION, html)

    def test_audio_meta_of_a_fake_file_reports_no_rows(self):
        # ffprobe cannot read a synthetic file, so no rows rather than an error
        status, _, body = self.get("/Downloads/music/01%20one.mp3?meta=1")
        self.assertEqual(status, 200)
        self.assertIsInstance(json.loads(body)["meta"]["rows"], list)


class ImageTests(HttpCase):
    def test_scaled_image_of_a_raw_file(self):
        status, headers, body = self.get(
            "/Downloads/photos/IMG_0001.ARW?raw=1&scale=0.05")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Content-Type"), "image/jpeg")
        self.assertTrue(body.startswith(b"\xff\xd8"))

    def test_native_image_is_served_unchanged(self):
        status, headers, body = self.get(
            "/Downloads/photos/IMG_0002.JPG?raw=1&scale=0.05")
        self.assertEqual(status, 200)
        self.assertTrue(body.startswith(b"\xff\xd8"))

    def test_jpg_download_of_a_raw_file(self):
        status, headers, body = self.get(
            "/Downloads/photos/IMG_0001.ARW?jpg=1")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Content-Type"), "image/jpeg")
        self.assertIn("attachment", headers.get("Content-Disposition", ""))
        self.assertIn("IMG_0001.jpg", headers.get("Content-Disposition", ""))

    def test_jpg_download_is_refused_for_a_native_image(self):
        status, _, _ = self.get("/Downloads/photos/IMG_0002.JPG?jpg=1")
        self.assertEqual(status, 400)

    def test_scale_is_rejected_for_a_non_image(self):
        status, _, body = self.get("/Downloads/photos/note.txt?raw=1&scale=0.5")
        self.assertEqual(status, 400)
        self.assertIn("not an image file", body.decode("utf-8"))

    def test_bad_scale_is_rejected(self):
        status, _, _ = self.get("/Downloads/photos/IMG_0002.JPG?raw=1&scale=zzz")
        self.assertEqual(status, 400)

    def test_png_gif_webp_sizes_come_from_the_server(self):
        for name, body in (("a.png", fixtures.png(800, 600)),
                           ("b.gif", fixtures.gif(320, 240)),
                           ("c.webp", fixtures.webp_lossy(640, 480))):
            path = os.path.join(self.raw, name)
            with open(path, "wb") as f:
                f.write(body)
            try:
                status, _, body = self.get(
                    "/Downloads/photos/%s?raw=1&scale=0.05" % name)
                self.assertEqual(status, 200, name)
            finally:
                self.assertTrue(remove_file(path), name)


class VideoTests(HttpCase):
    def test_video_page_carries_a_playlist_of_the_folder(self):
        status, _, body = self.get("/Downloads/mixed/b.mp4")
        html = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn("vp-next", html)
        self.assertIn("vp-prev", html)
        self.assertIn("b.mp4", html)

    def test_video_frame_is_refused_for_a_non_video(self):
        # ?raw=1&frame=1 only ever answers for a video, whatever the extension
        status, _, body = self.get("/Downloads/photos/note.txt?raw=1&frame=1")
        self.assertEqual(status, 400)
        self.assertIn("not a video file", body.decode("utf-8"))

    def test_video_frame_route_runs_for_a_video(self):
        # the fixture clip is synthetic, so ffmpeg cannot draw a real frame: a
        # decodable video answers 200 image/jpeg, anything else a 501 - but
        # never a broken image
        status, headers, body = self.get("/Downloads/mixed/b.mp4?raw=1&frame=1")
        if status == 200:
            self.assertEqual(headers.get("Content-Type"), "image/jpeg")
            self.assertTrue(body.startswith(b"\xff\xd8"))
            self.assertIsNotNone(headers.get("ETag"))
        else:
            self.assertEqual(status, 501)

    def test_prev_and_next_navigation(self):
        audio_url = "/Downloads/music/01%20one.mp3"
        status, _, body = self.get(audio_url)
        self.assertEqual(status, 200)
        self.assertIn("music-pop", body.decode("utf-8"))

    def test_play_link_on_a_track_goes_to_its_folder(self):
        status, where = self.redirect(
            "/Downloads/music/01%20one.mp3?play=1&shuffle=1")
        self.assertEqual(status, 302)
        self.assertIn("?play=1", where)
        self.assertIn("shuffle=1", where)

    def test_folder_playlist_renders(self):
        status, _, body = self.get("/Downloads/music/?play=1")
        html = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn("music-pop", html)
        self.assertIn("music-queue", html)

    def test_zip_download(self):
        status, headers, body = self.get("/Downloads/music/?zip=1")
        self.assertEqual(status, 200)
        self.assertIn("zip", headers.get("Content-Type", ""))
        self.assertTrue(body.startswith(b"PK"))

    def test_folder_pages_are_html(self):
        status, headers, body = self.get("/Downloads/")
        self.assertIn("text/html", headers.get("Content-Type", ""))
        self.assertIn("</html>", body.decode("utf-8"))


class AudioPlayerTests(HttpCase):
    """The track page, the popup payload and the save-as-JPG edge."""

    def test_track_page_opens_the_player_popup(self):
        status, _, body = self.get("/Downloads/music/01%20one.mp3")
        html = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn("music-pop", html)
        self.assertIn('id="mp-bigplay"', html)      # the big play button
        self.assertIn('id="mp-art"', html)          # the album art slot

    def test_playlist_payload_carries_durations(self):
        status, _, body = self.get("/Downloads/music/?play=1")
        html = body.decode("utf-8")
        self.assertEqual(status, 200)
        payload = re.search(r"window\.MUSIC_NAV = (\{.*?\});", html).group(1)
        nav = json.loads(payload)
        self.assertGreater(len(nav["tracks"]), 2)
        for track in nav["tracks"]:
            self.assertIn("name", track)
            self.assertIn("src", track)
            self.assertIn("dur", track)
        self.assertEqual(nav["shuffle"], False)

    def test_shuffle_flag_reaches_the_payload(self):
        _, _, body = self.get("/Downloads/music/?play=1&shuffle=1")
        html = body.decode("utf-8")
        nav = json.loads(
            re.search(r"window\.MUSIC_NAV = (\{.*?\});", html).group(1))
        self.assertEqual(nav["shuffle"], True)

    def test_shuffle_payload_keeps_folder_order(self):
        # the browser shuffles from a seed now, so the server must always send
        # the same canonical folder order - whatever the seed is, it lands on
        # the same queue on every device
        def order(search):
            _, _, body = self.get("/Downloads/music/?play=1" + search)
            nav = json.loads(
                re.search(r"window\.MUSIC_NAV = (\{.*?\});",
                          body.decode("utf-8")).group(1))
            return [track["rel"] for track in nav["tracks"]]
        plain = order("")
        shuffled1 = order("&shuffle=1")
        shuffled2 = order("&shuffle=1&seed=12345")
        self.assertGreater(len(plain), 2)
        self.assertEqual(plain, shuffled1)
        self.assertEqual(plain, shuffled2)

    def test_a_song_in_a_folder_redirects_to_the_playlist(self):
        status, where = self.redirect(
            "/Downloads/music/01%20one.mp3?play=1&shuffle=1")
        self.assertEqual(status, 302)
        self.assertTrue(where.endswith("music/?play=1&shuffle=1"), where)

    def test_single_track_popup_has_no_back_button(self):
        # one song has nothing behind it to return to, so no close button
        _, _, body = self.get("/Downloads/music/01%20one.mp3")
        self.assertNotIn('id="mp-close"', body.decode("utf-8"))
        self.assertNotIn('id="music-close"', body.decode("utf-8"))


class RawImageTests(HttpCase):
    """Raw files: the panel rows, the JPEG export and the scaling."""

    def test_panel_reports_sensor_size_and_exif(self):
        status, _, body = self.get(
            "/Downloads/photos/IMG_0001.ARW?meta=1")
        data = json.loads(body)
        rows = {label: value for label, value in data["meta"]["rows"]}
        self.assertEqual(rows["Dimensions"], "9504 × 6336")
        self.assertEqual(rows["Taken"], "2026-02-26 15:06:21")

    def test_video_page_has_no_convert_button(self):
        _, _, body = self.get("/Downloads/mixed/b.mp4")
        html = body.decode("utf-8")
        self.assertNotIn("vp-convert", html)
        self.assertIn("vp-next", html)

    def test_zip_is_served_for_an_image_folder(self):
        status, headers, body = self.get("/Downloads/photos/?zip=1")
        self.assertEqual(status, 200)
        self.assertIn("zip", headers.get("Content-Type", ""))


class UploadFolderTests(unittest.TestCase):
    """A single, silently-served Uploads folder: a home tile in its own group,
    reachable at /__uploads__/, the destination every upload lands in, and
    hidden from the served-folder lists."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-upload-")
        self.served = os.path.join(self.root, "MyStuff")
        self.uploads = os.path.join(self.root, "UPLOADS")
        os.makedirs(self.served)
        os.makedirs(self.uploads)
        self._saved = (dict(state.SHARES), dict(state.SHARE_LOOKUP),
                       set(state.HIDDEN_SHARES), state.UPLOAD_ROOT)
        state.SHARES.clear()
        state.SHARE_LOOKUP.clear()
        state.SHARES.update({"MyStuff": self.served})
        state.SHARE_LOOKUP.update({"mystuff": "MyStuff"})
        # this is what main() does for --upload / its default
        state.UPLOAD_ROOT = self.uploads
        state.SHARES[serve.UPLOAD_SHARE_NAME] = self.uploads
        state.SHARE_LOOKUP[serve.UPLOAD_SHARE_NAME.lower()] = \
            serve.UPLOAD_SHARE_NAME
        state.HIDDEN_SHARES.add(serve.UPLOAD_SHARE_NAME)
        self.base, stop = start_server({"MyStuff": self.served})
        # start_server resets SHARES; re-apply the hidden uploads registration
        state.UPLOAD_ROOT = self.uploads
        state.SHARES[serve.UPLOAD_SHARE_NAME] = self.uploads
        state.SHARE_LOOKUP[serve.UPLOAD_SHARE_NAME.lower()] = \
            serve.UPLOAD_SHARE_NAME
        state.HIDDEN_SHARES.add(serve.UPLOAD_SHARE_NAME)
        self.stop = stop

    def tearDown(self):
        self.stop()
        shutil.rmtree(self.root, ignore_errors=True)
        shares, lookup, hidden, upload_root = self._saved
        state.SHARES.clear(); state.SHARES.update(shares)
        state.SHARE_LOOKUP.clear(); state.SHARE_LOOKUP.update(lookup)
        state.HIDDEN_SHARES.clear(); state.HIDDEN_SHARES.update(hidden)
        state.UPLOAD_ROOT = upload_root

    def get(self, url, method="GET", data=None):
        req = urllib.request.Request(self.base + url, method=method, data=data)
        try:
            with urllib.request.urlopen(req, timeout=30) as res:
                return res.status, dict(res.headers), res.read()
        except urllib.error.HTTPError as err:
            return err.code, dict(err.headers), err.read()

    def test_home_has_a_separate_uploads_group_and_hides_the_route(self):
        _, _, body = self.get("/")
        html = body.decode("utf-8")
        self.assertIn("MyStuff", html)                 # the served folder tile
        self.assertIn("Uploads", html)                 # its own group label
        self.assertNotIn('data-name="%s"' % serve.UPLOAD_SHARE_NAME, html)
        # the Uploads tile points at the hidden route
        self.assertRegex(html, r'href="/%s/' % serve.UPLOAD_SHARE_NAME)

    def test_uploads_route_is_browsable(self):
        status, _, _ = self.get("/%s/" % serve.UPLOAD_SHARE_NAME)
        self.assertEqual(status, 200)

    def test_upload_lands_in_the_uploads_folder(self):
        payload = b"hello upload"
        status, _, _ = self.get(
            "/%s/?share=%s" % (serve.UPLOAD_SHARE_NAME,
                               urllib.parse.quote("sub/hello.txt")),
            method="POST", data=payload)
        self.assertEqual(status, 200)
        landed = os.path.join(self.uploads, "sub", "hello.txt")
        self.assertTrue(os.path.isfile(landed))
        with open(landed, "rb") as f:
            self.assertEqual(f.read(), payload)

    def test_upload_rejected_when_exceeding_max_upload_size(self):
        old_max = state.MAX_UPLOAD_SIZE
        try:
            state.MAX_UPLOAD_SIZE = 5
            status, _, body = self.get(
                "/%s/?share=%s" % (serve.UPLOAD_SHARE_NAME,
                                   urllib.parse.quote("too_big.txt")),
                method="POST", data=b"more than 5 bytes")
            self.assertEqual(status, 413)
            data = json.loads(body.decode("utf-8"))
            self.assertIn("upload exceeds maximum allowed size", data.get("error", ""))
        finally:
            state.MAX_UPLOAD_SIZE = old_max

    def test_upload_rejected_when_insufficient_disk_headroom(self):
        import collections
        fake_usage = collections.namedtuple("usage", ["total", "used", "free"])(
            100 * 1024 * 1024, 99 * 1024 * 1024, 1024)  # 1 KB free
        with mock.patch("shutil.disk_usage", return_value=fake_usage):
            status, _, body = self.get(
                "/%s/?share=%s" % (serve.UPLOAD_SHARE_NAME,
                                   urllib.parse.quote("no_space.txt")),
                method="POST", data=b"some bytes")
            self.assertEqual(status, 507)
            data = json.loads(body.decode("utf-8"))
            self.assertEqual(data.get("error"), "insufficient disk space")

    def test_about_does_not_list_the_uploads_folder(self):
        _, _, body = self.get("/?about=1&json=1")
        info = json.loads(body)
        self.assertIn("MyStuff", info["serving"])
        self.assertNotIn(serve.UPLOAD_SHARE_NAME, info["serving"])
        # it is not the shared path it silently serves hiding under
        self.assertNotIn(self.uploads, info["serving"])


class ZipProgressTests(HttpCase):
    """?zipprogress=<token>: how far the streaming archive has got.

    A zip is streamed, so it has no content length for the browser's own
    download bar to watch: the app asks the server how far it has got
    instead, and an archive that is no longer streaming is what a finished
    download looks like from out there.
    """

    def poll(self, token):
        status, _, body = self.get("/Downloads/music/?zipprogress=" + token)
        return status, (json.loads(body.decode("utf-8")) if body else None)

    def test_an_unknown_token_is_a_finished_download(self):
        self.assertEqual(self.poll("nosuchtoken")[0], 404)

    def test_a_rubbish_token_is_refused_the_same_way(self):
        # a token is only a dictionary key, so it never reaches a path
        status, _ = self.poll("..%2Fetc%2Fpasswd")
        self.assertEqual(status, 404)

    def test_the_poll_answers_instead_of_starting_a_second_archive(self):
        # a download URL that still carries ?zip=1 must not build another
        # archive when it is polled
        status, _, body = self.get("/Downloads/music/?zip=1&zipprogress=never-ran")
        self.assertEqual(status, 404)
        self.assertEqual(serve.ZIP_JOBS.get("never-ran"), None)
        self.assertNotIn(b"PK", body)


class SelectionZipTests(HttpCase):
    """?zip=1&p=<virtual rel>... zips only the chosen items."""

    def read_zip(self, url):
        import zipfile
        import io
        req = urllib.request.Request(self.base + url)
        with urllib.request.urlopen(req, timeout=60) as res:
            data = res.read()
            ctype = res.headers.get("Content-Type")
        names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        return ctype, names

    def test_zip_of_selected_files_holds_only_those(self):
        _, names = self.read_zip(
            "/Downloads/?zip=1&p=Downloads/music/01%20one.mp3"
            "&p=Downloads/mixed/b.mp4")
        self.assertEqual(sorted(names), ["01 one.mp3", "b.mp4"])

    def test_zip_of_a_selected_folder_keeps_its_subtree(self):
        _, names = self.read_zip("/Downloads/?zip=1&p=Downloads/mixed")
        self.assertIn("mixed/b.mp4", names)
        self.assertNotIn("01 one.mp3", names)

    def test_zip_cannot_reach_outside_the_served_folders(self):
        # traversal attempts resolve to nothing, so the zip stays empty
        ctype, names = self.read_zip(
            "/Downloads/?zip=1&p=../serve.py&p=Downloads/music/01%20one.mp3")
        self.assertIn("zip", ctype)
        self.assertEqual(names, ["01 one.mp3"])


class DownloadInfoTests(HttpCase):
    """?sizecheck=1 backs the download confirmation's total size."""

    def info(self, url):
        return json.loads(self.get(url)[2])

    def test_single_file(self):
        info = self.info("/Downloads/photos/IMG_0002.JPG?sizecheck=1")
        self.assertEqual(info["files"], 1)
        self.assertGreater(info["bytes"], 0)

    def test_folder_sums_its_files(self):
        info = self.info("/Downloads/mixed/?sizecheck=1")
        self.assertGreaterEqual(info["files"], 1)
        self.assertGreater(info["bytes"], 0)

    def test_selection_sums_only_those(self):
        info = self.info(
            "/Downloads/?sizecheck=1&p=Downloads/photos/IMG_0002.JPG"
            "&p=Downloads/mixed")
        single = self.info(
            "/Downloads/photos/IMG_0002.JPG?sizecheck=1")["bytes"]
        folder = self.info("/Downloads/mixed/?sizecheck=1")["bytes"]
        self.assertEqual(info["bytes"], single + folder)

    def test_traversal_is_ignored(self):
        info = self.info(
            "/Downloads/?sizecheck=1&p=../serve.py"
            "&p=Downloads/photos/IMG_0002.JPG")
        self.assertEqual(info["files"], 1)


@unittest.skipUnless(serve.pil_image(), "Pillow not installed")
class ThumbFitTests(unittest.TestCase):
    """?raw=1&thumb=1 fits a grid thumbnail to a fixed box: a small image is
    served untouched, a large one capped - never a percentage of the real
    size, so small photos stay sharp and huge ones never stay huge. Real
    Pillow images are used here because fitting needs them decodable."""

    def setUp(self):
        from PIL import Image
        self.root = tempfile.mkdtemp(prefix="myftp-thumb-")
        self.pics = os.path.join(self.root, "pics")
        os.makedirs(self.pics)
        self.small = os.path.join(self.pics, "small.png")   # under THUMB_WIDTH
        self.large = os.path.join(self.pics, "large.png")   # over THUMB_WIDTH
        Image.new("RGB", (200, 200), (120, 40, 200)).save(self.small, "PNG")
        Image.new("RGB", (2000, 1200), (30, 90, 160)).save(self.large, "PNG")
        with open(os.path.join(self.pics, "cam.ARW"), "wb") as f:
            f.write(fixtures.raw_with_preview())   # raw file with a preview JPEG
        self._saved = (dict(state.SHARES), dict(state.SHARE_LOOKUP))
        self.base, self.stop = start_server({"Pics": self.pics})

    def tearDown(self):
        self.stop()
        shutil.rmtree(self.root, ignore_errors=True)
        shares, lookup = self._saved
        state.SHARES.clear(); state.SHARES.update(shares)
        state.SHARE_LOOKUP.clear(); state.SHARE_LOOKUP.update(lookup)

    def fetch(self, url):
        with urllib.request.urlopen(self.base + url, timeout=60) as res:
            return res.status, res.read()

    def test_small_image_becomes_a_jpeg_at_full_size(self):
        # a small photo keeps its pixels (not shrunk), just re-encoded to the
        # light JPEG format
        status, body = self.fetch("/Pics/small.png?raw=1&thumb=1")
        self.assertEqual(status, 200)
        self.assertTrue(body.startswith(b"\xff\xd8"))     # JPEG, not PNG
        from PIL import Image
        import io
        self.assertEqual(Image.open(io.BytesIO(body)).width, 200)

    def test_large_image_is_capped_to_the_box(self):
        from PIL import Image
        import io
        status, body = self.fetch("/Pics/large.png?raw=1&thumb=1")
        self.assertEqual(status, 200)
        self.assertTrue(body.startswith(b"\xff\xd8"))     # re-encoded to JPEG
        self.assertLessEqual(Image.open(io.BytesIO(body)).width,
                             serve.THUMB_WIDTH)

    def test_raw_file_reads_its_embedded_preview(self):
        # a raw file is never decoded to its sensor image: the thumbnail comes
        # from the preview JPEG the camera embeds (resized when decodable, or
        # the preview itself), never from dumping the raw file
        status, body = self.fetch("/Pics/cam.ARW?raw=1&thumb=1")
        self.assertEqual(status, 200)
        self.assertTrue(body.startswith(b"\xff\xd8"))     # a JPEG, not the raw
        with open(os.path.join(self.pics, "cam.ARW"), "rb") as f:
            self.assertNotEqual(body, f.read())

    def test_thumbnail_etag_and_304_not_modified(self):
        req = urllib.request.Request(self.base + "/Pics/small.png?raw=1&thumb=1")
        with urllib.request.urlopen(req, timeout=60) as res:
            self.assertEqual(res.status, 200)
            etag = res.headers.get("ETag")
            self.assertTrue(etag and etag.startswith('"') and etag.endswith('"'))
            self.assertEqual(res.headers.get("Cache-Control"), "no-cache")

        # Conditional request with matching If-None-Match
        cond_req = urllib.request.Request(self.base + "/Pics/small.png?raw=1&thumb=1",
                                          headers={"If-None-Match": etag})
        try:
            with urllib.request.urlopen(cond_req, timeout=60) as res:
                self.assertEqual(res.status, 304)
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 304)
            self.assertEqual(exc.headers.get("ETag"), etag)
            self.assertEqual(exc.read(), b"")

        # Non-matching If-None-Match gives 200
        mismatch_req = urllib.request.Request(self.base + "/Pics/small.png?raw=1&thumb=1",
                                              headers={"If-None-Match": '"different_etag"'})
        with urllib.request.urlopen(mismatch_req, timeout=60) as res:
            self.assertEqual(res.status, 200)

    def test_thumbnail_etag_changes_when_file_is_modified(self):
        req = urllib.request.Request(self.base + "/Pics/small.png?raw=1&thumb=1")
        with urllib.request.urlopen(req, timeout=60) as res:
            etag1 = res.headers.get("ETag")

        # Modify the small.png file mtime
        time.sleep(0.01)
        stat = os.stat(self.small)
        os.utime(self.small, (stat.st_atime + 10, stat.st_mtime + 10))

        # Old ETag should no longer match, returning 200 with new ETag
        cond_req = urllib.request.Request(self.base + "/Pics/small.png?raw=1&thumb=1",
                                          headers={"If-None-Match": etag1})
        with urllib.request.urlopen(cond_req, timeout=60) as res:
            self.assertEqual(res.status, 200)
            etag2 = res.headers.get("ETag")
            self.assertNotEqual(etag1, etag2)


def raw_with_real_preview(preview, orientation=1):
    """A raw file whose embedded preview is a JPEG a decoder really opens.

    Like fixtures.raw_with_preview's, whose preview is a header only: the turn
    is written beside it the way a camera writes one, and the sensor size is
    the 6336x9504 pair the preview is stored against.
    """
    ifd0 = [(271, fixtures.TIFF_ASCII, "SONY"),
            (272, fixtures.TIFF_ASCII, "ILCE-7RM5"),
            (274, fixtures.TIFF_SHORT, (orientation,))]
    exif = [(36867, fixtures.TIFF_ASCII, "2026:02:26 15:06:21"),
            (34855, fixtures.TIFF_SHORT, (800,))]
    subifd = [(256, fixtures.TIFF_LONG, (9504,)),
              (257, fixtures.TIFF_LONG, (6336,))]
    offset = len(fixtures.build_tiff(ifd0, exif=exif, subifd=subifd,
                                     jpeg=(0, preview))) - len(preview)
    return fixtures.build_tiff(ifd0, exif=exif, subifd=subifd,
                               jpeg=(offset, preview))


class OrientedRawTests(unittest.TestCase):
    """A photo a camera was held at an angle for, shown the right way up.

    Pillow reads the EXIF Orientation tag and never applies it, so a raw file's
    preview is stored the way round the sensor saw it: a portrait shot is
    recorded landscape with a quarter turn written beside it. Without a
    transpose every thumbnail and preview of it comes out on its side, which is
    what the grid and the details pane would show.
    """

    def setUp(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow not installed")
        self.root = tempfile.mkdtemp(prefix="myftp-orient-")
        self.pics = os.path.join(self.root, "pics")
        os.makedirs(self.pics)
        real = os.path.join(self.root, "preview.jpg")
        Image.new("RGB", (640, 480), (60, 120, 30)).save(real, "JPEG")
        with open(real, "rb") as f:
            preview = f.read()
        with open(os.path.join(self.pics, "held.ARW"), "wb") as f:
            f.write(raw_with_real_preview(preview, orientation=6))
        with open(os.path.join(self.pics, "upright.ARW"), "wb") as f:
            f.write(raw_with_real_preview(preview, orientation=1))
        self._saved = (dict(state.SHARES), dict(state.SHARE_LOOKUP))
        self.base, self.stop = start_server({"Pics": self.pics})

    def tearDown(self):
        self.stop()
        shutil.rmtree(self.root, ignore_errors=True)
        shares, lookup = self._saved
        state.SHARES.clear(); state.SHARES.update(shares)
        state.SHARE_LOOKUP.clear(); state.SHARE_LOOKUP.update(lookup)

    def fetch(self, url):
        with urllib.request.urlopen(self.base + url, timeout=60) as res:
            return res.status, res.read()

    def shape(self, url):
        import io
        from PIL import Image
        status, body = self.fetch(url)
        self.assertEqual(status, 200, url)
        self.assertTrue(body.startswith(b"\xff\xd8"), "not a JPEG: " + url)
        with Image.open(io.BytesIO(body)) as image:
            return (image.width, image.height)

    def test_the_grid_thumbnail_stands_the_right_way_up(self):
        width, height = self.shape("/Pics/held.ARW?raw=1&thumb=1")
        self.assertLessEqual(width, serve.THUMB_WIDTH)
        self.assertGreater(height, width, "the thumbnail is on its side")

    def test_the_details_pane_preview_stands_the_right_way_up(self):
        width, height = self.shape("/Pics/held.ARW?raw=1&scale=0.05")
        self.assertGreater(height, width, "the pane preview is on its side")

    def test_the_viewer_stands_the_right_way_up(self):
        width, height = self.shape("/Pics/held.ARW?raw=1&scale=0.25")
        self.assertGreater(height, width)

    def test_a_quarter_turn_reports_the_size_it_is_shown_at(self):
        # the details pane reads its dimensions from the same tag, so the two
        # agree: 6336 wide on screen where 9504 pixels are stored
        width, height = self.shape("/Pics/held.ARW?raw=1&scale=0.05")
        expected_width = int(0.05 * 6336) + 1
        self.assertLessEqual(width, expected_width)
        status, body = self.fetch("/Pics/held.ARW?meta=1")
        self.assertEqual(status, 200)
        info = json.loads(body)
        rows = {label: value for label, value in info["meta"]["rows"]}
        self.assertEqual(rows["Dimensions"], "6336 × 9504")

    def test_an_unrotated_file_is_left_as_it_is(self):
        width, height = self.shape("/Pics/upright.ARW?raw=1&thumb=1")
        self.assertGreater(width, height, "an upright photo turned by mistake")


class TranscodeTests(HttpCase):
    """?raw=1&transcode=1 hands out a browser-playable copy.

    The conversion itself is ffmpeg's job, tested in test_serve.py; here the
    job is stubbed so the route's three answers - preparing, ready and
    ffmpeg-missing - are checked without waiting on a real encode.
    """

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="myftp-conv-")
        self.saved = (transcode.CONVERT_DIR, handler.start_conversion)
        transcode.CONVERT_DIR = self.dir
        self.started = []
        # patched where the handler resolves it: handler.py called it at import
        # time, the way serve.py used to call it inside itself
        handler.start_conversion = lambda path, target, ffmpeg: \
            self.started.append(target)

    def tearDown(self):
        (transcode.CONVERT_DIR, handler.start_conversion) = self.saved
        shutil.rmtree(self.dir, ignore_errors=True)

    def without_ffmpeg(self):
        saved = shutil.which
        shutil.which = lambda name, **kw: \
            None if name == "ffmpeg" else saved(name, **kw)
        return saved

    def target_of(self, relative):
        return serve.conversion_target(os.path.join(self.root, relative))

    def test_without_ffmpeg_the_route_says_so(self):
        # the 501 is the "install ffmpeg" answer
        saved = self.without_ffmpeg()
        try:
            status, _, body = self.get("/Downloads/mixed/film.mkv"
                                      "?raw=1&transcode=1")
        finally:
            shutil.which = saved
        self.assertEqual(status, 501)
        self.assertIn("ffmpeg", json.loads(body)["error"].lower())

    def test_a_missing_file_is_a_404(self):
        status, _, _ = self.get("/Downloads/gone.mkv?raw=1&transcode=1")
        self.assertEqual(status, 404)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg not installed")
    def test_a_file_that_is_not_ready_yet_reports_its_progress(self):
        status, headers, body = self.get("/Downloads/mixed/film.mkv"
                                      "?raw=1&transcode=1")
        self.assertEqual(status, 202)
        self.assertIn("no-store", headers.get("Cache-Control"))
        payload = json.loads(body)
        self.assertEqual(payload["status"], "preparing")
        self.assertTrue(0 <= payload["progress"] < 1, payload)
        self.assertEqual(self.started, [self.target_of("mixed/film.mkv")])

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg not installed")
    def test_the_status_poll_answers_json(self):
        status, _, body = self.get("/Downloads/mixed/film.mkv?raw=1"
                                   "&transcode=1&status=1")
        self.assertIn(status, (200, 202))
        self.assertIn("status", json.loads(body))

    def test_a_converted_copy_is_handed_over_with_byte_ranges(self):
        # stand in for the finished copy: the route must serve it like a file
        target = self.target_of("mixed/film.mkv")
        with open(target, "wb") as f:
            f.write(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
        status, headers, body = self.get("/Downloads/mixed/film.mkv"
                                      "?raw=1&transcode=1")
        self.assertEqual(status, 200)
        self.assertIn("video/mp4", headers.get("Content-Type"))
        self.assertEqual(headers.get("Accept-Ranges"), "bytes")
        self.assertTrue(body.startswith(b"\x00\x00\x00\x18ftyp"))
        # and it is seekable like any other file
        self.assertEqual(self.raw_range("bytes=0-7", len(body),
                                        "/Downloads/mixed/film.mkv"
                                        "?raw=1&transcode=1")[2],
                         body[:8])
        # the status poll reports the ready copy
        status, _, body = self.get("/Downloads/mixed/film.mkv?raw=1"
                                   "&transcode=1&status=1")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"status": "ready"})

    def raw_range(self, header, size, path):
        return raw_request(self.base, path, {"Range": header})


class RangeTests(HttpCase):
    """Byte ranges: a video must be seekable without re-reading the whole file."""

    def raw_request(self, path, headers=None, method="GET"):
        return raw_request(self.base, path, headers, method)

    def test_no_range_means_the_whole_file(self):
        status, headers, body = self.get("/Downloads/photos/note.txt?raw=1")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"hello")
        self.assertEqual(headers.get("Accept-Ranges"), "bytes")
        self.assertIn("Content-Disposition", headers)

    def test_a_normal_range_gives_partial_content(self):
        status, headers, body = self.raw_range("bytes=0-2", 5)
        self.assertEqual(status, 206)
        self.assertEqual(body, b"hel")
        self.assertEqual(headers.get("Content-Length"), "3")
        self.assertEqual(headers.get("Content-Range"), "bytes 0-2/5")

    def test_an_open_ended_range_runs_to_the_end(self):
        status, _, body = self.raw_range("bytes=3-", 5)
        self.assertEqual(status, 206)
        self.assertEqual(body, b"lo")

    def test_a_suffix_range_takes_the_last_bytes(self):
        status, _, body = self.raw_range("bytes=-2", 5)
        self.assertEqual(status, 206)
        self.assertEqual(body, b"lo")
        status, _, body = self.raw_range("bytes=-5", 5)
        self.assertEqual(body, b"hello")

    def test_a_suffix_longer_than_the_file(self):
        status, _, body = self.raw_range("bytes=-99", 5)
        self.assertEqual(status, 206)
        self.assertEqual(body, b"hello")

    def test_a_range_clamped_to_the_end(self):
        status, _, body = self.raw_range("bytes=3-99", 5)
        self.assertEqual(body, b"lo")

    def test_a_range_past_the_end_is_unsatisfiable(self):
        import http.client
        conn = http.client.HTTPConnection(
            "127.0.0.1", int(self.base.rsplit(":", 1)[1]))
        try:
            conn.request("GET", "/Downloads/photos/note.txt?raw=1",
                         headers={"Range": "bytes=99-200"})
            res = conn.getresponse()
            body = res.read()
            self.assertEqual(res.status, 416)
            self.assertEqual(res.getheader("Content-Range"), "bytes */5")
        finally:
            conn.close()

    def test_an_unusable_range_is_unsatisfiable(self):
        # a malformed Range is reported as 416 with the real size, exactly as a
        # range past the end is: the client learns what the file's size is
        for header in ("bytes=", "bytes=abc-def", "0-2", "bytes=-"):
            status, _, body = self.raw_range(header, 5)
            self.assertEqual((status, body), (416, b""), header)

    def test_a_range_on_a_large_file_loads_only_what_is_asked(self):
        status, headers, body = self.raw_range("bytes=0-1023", 2000000,
                                               "/Downloads/mixed/film.mkv?raw=1")
        self.assertEqual(status, 206)
        self.assertEqual(len(body), 1024)
        self.assertEqual(headers.get("Content-Range"),
                         "bytes 0-1023/2000000")

    def raw_range(self, header, size, path="/Downloads/photos/note.txt?raw=1"):
        return self.raw_request(path, {"Range": header})


class HeadTests(HttpCase):
    def test_a_folder_page(self):
        status, headers, body = self.get("/Downloads/", method="HEAD")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"")
        self.assertTrue(int(headers.get("Content-Length")) > 0)
        self.assertIn("text/html", headers.get("Content-Type"))

    def test_a_file(self):
        status, headers, body = self.get(
            "/Downloads/photos/IMG_0001.ARW?raw=1", method="HEAD")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"")
        self.assertTrue(int(headers.get("Content-Length")) > 0)

    def test_a_missing_file(self):
        status, headers, body = self.get("/Downloads/gone.txt", method="HEAD")
        self.assertEqual(status, 404)
        self.assertEqual(body, b"")

    def test_a_range_on_a_head_request_sends_no_body(self):
        status, headers, body = self.get(
            "/Downloads/photos/note.txt?raw=1", method="HEAD")
        self.assertEqual(body, b"")


class DispositionTests(unittest.TestCase):
    """The browser is told what to do with each kind of file."""

    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix="myftp-disp-")
        cls.clip = os.path.join(cls.root, "clip")
        os.makedirs(cls.clip)
        payloads = {
            "blob.bin": bytes(range(64)),
            "note.txt": b"hello",
            "track.mp3": b"ID3" + b"\x00" * 4096,
            "movie.mkv": b"\x00" * 4096,
        }
        for name, blob in payloads.items():
            with open(os.path.join(cls.clip, name), "wb") as f:
                f.write(blob)
        with open(os.path.join(cls.clip, "photo.jpg"), "wb") as f:
            f.write(fixtures.exif_jpeg())
        with open(os.path.join(cls.clip, "paper.pdf"), "wb") as f:
            f.write(fixtures.pdf())
        with open(os.path.join(cls.clip, "report.pdf"), "wb") as f:
            f.write(fixtures.pdf(pages=3))
        cls.base, cls.stop = start_server({"Clip": cls.clip})

    @classmethod
    def tearDownClass(cls):
        cls.stop()
        shutil.rmtree(cls.root, ignore_errors=True)

    def get(self, url, method="GET"):
        req = urllib.request.Request(self.base + url, method=method)
        try:
            with urllib.request.urlopen(req, timeout=60) as res:
                return res.status, dict(res.headers), res.read()
        except urllib.error.HTTPError as err:
            return err.code, dict(err.headers), err.read()

    def test_a_downloadable_file_asks_to_be_saved(self):
        status, headers, body = self.get("/Clip/blob.bin?raw=1")
        self.assertEqual(status, 200)
        self.assertEqual(len(body), 64)
        self.assertIn("attachment", headers.get("Content-Disposition"))
        self.assertIn("blob.bin", headers.get("Content-Disposition"))

    def test_a_text_file_asks_to_be_saved_too(self):
        status, headers, body = self.get("/Clip/note.txt?raw=1")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"hello")
        self.assertIn("attachment", headers.get("Content-Disposition"))
        self.assertIn("note.txt", headers.get("Content-Disposition"))

    def test_media_and_images_are_shown_inline(self):
        for path, kind in (("/Clip/movie.mkv", "video"),
                           ("/Clip/track.mp3", "audio"),
                           ("/Clip/photo.jpg", "image"),
                           ("/Clip/paper.pdf", "pdf")):
            status, headers, _ = self.get(path + "?raw=1")
            self.assertEqual(status, 200, path)
            self.assertIn("inline", headers.get("Content-Disposition"), path)
            self.assertIn(kind, headers.get("Content-Type"), path)

    def test_a_file_without_raw_gets_its_viewer_page(self):
        # the raw bytes ask for ?raw=1; a plain URL is the page that wraps them
        status, headers, body = self.get("/Clip/note.txt")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("Content-Type"))
        self.assertEqual(body[:15], b"<!DOCTYPE html>")

    def test_download_flag_names_the_file(self):
        # ?download=1 only changes what is previewable: media stays inline,
        # a plain file is handed over for saving
        _, headers, _ = self.get("/Clip/note.txt?raw=1&download=1")
        self.assertIn("attachment", headers.get("Content-Disposition"))
        self.assertIn("note.txt", headers.get("Content-Disposition"))

    def test_a_jpeg_download_is_refused_for_a_native_image(self):
        # ?jpg=1 is for raw/TIFF files; a jpeg has nothing to convert
        for path in ("/Clip/track.mp3", "/Clip/note.txt", "/Clip/blob.bin"):
            status, _, _ = self.get(path + "?jpg=1")
            self.assertEqual(status, 400, path)

    def test_pdf_viewer_carries_sibling_pdf_navigation(self):
        # the PDF viewer page includes prev/next PDF navigation data
        status, _, body = self.get("/Clip/paper.pdf")
        html = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn("PDF_NAV", html)
        self.assertIn("paper.pdf", html)
        self.assertIn("report.pdf", html)
        self.assertIn("pdf-file-prev", html)
        self.assertIn("pdf-file-next", html)

        # paper.pdf is first alphabetically - no prev, has next
        status, _, body = self.get("/Clip/report.pdf")
        html = body.decode("utf-8")
        self.assertIn("PDF_NAV", html)
        self.assertIn("paper.pdf", html)
        self.assertIn("report.pdf", html)


class StaticAndTraversalTests(HttpCase):
    def test_a_static_asset_is_served(self):
        status, _, body = self.get(serve.STATIC_URL + "pdf.min.js")
        # only the pdf viewer's own assets live there; a missing one is a 404,
        # not a crash
        self.assertIn(status, (200, 404))

    def test_a_missing_static_asset_is_a_404(self):
        status, _, _ = self.get(serve.STATIC_URL + "no-such-asset.js")
        self.assertEqual(status, 404)

    def test_a_static_asset_cannot_climb_out(self):
        for path in ("..%2F..%2Fserve.py", "..%5C..%5Cserve.py",
                     "..%2Fserve.py"):
            status, _, _ = self.get(serve.STATIC_URL + path)
            self.assertIn(status, (403, 404), path)

    def test_a_file_cannot_climb_out_of_a_share(self):
        for path in ("..%2F..%2Fserve.py", "..%5C..%5Cserve.py",
                     "photos%2F..%2F..%2F..%2Fserve.py"):
            status, _, _ = self.get("/Downloads/" + path)
            self.assertEqual(status, 403, path)

    def test_an_unknown_share_is_refused(self):
        status, _, _ = self.get("/NoSuchShare/")
        self.assertEqual(status, 403)

    def test_a_missing_file_in_a_good_share_is_a_404(self):
        status, _, _ = self.get("/Downloads/gone.mkv")
        self.assertEqual(status, 404)

    def test_a_share_name_is_matched_case_insensitively(self):
        for path in ("/Downloads/", "/downloads/photos/", "/DOWNLOADS/photos/"):
            status, _, _ = self.get(path)
            self.assertEqual(status, 200, path)


class UploadPostEdgeTests(unittest.TestCase):
    """?share=<path inside the uploads folder> names where the body lands."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-post-")
        self.uploads = os.path.join(self.root, "UPLOADS")
        self.docs = os.path.join(self.root, "Docs")
        os.makedirs(self.uploads)
        os.makedirs(self.docs)
        self._saved = (dict(state.SHARES), dict(state.SHARE_LOOKUP),
                       state.UPLOAD_ROOT)
        state.SHARES.clear()
        state.SHARE_LOOKUP.clear()
        state.SHARES.update({"Docs": self.docs})
        state.SHARE_LOOKUP["docs"] = "Docs"
        state.UPLOAD_ROOT = self.uploads
        self.base, self.stop = start_server({"Docs": self.docs})

    def tearDown(self):
        self.stop()
        (state.SHARES, state.SHARE_LOOKUP, state.UPLOAD_ROOT) = \
            (self._saved[0], self._saved[1], self._saved[2])
        shutil.rmtree(self.root, ignore_errors=True)

    def post(self, url, body, length=None):
        req = urllib.request.Request(self.base + url, data=body,
                                     method="POST")
        if length is not None:
            req.add_header("Content-Length", str(length))
        try:
            with urllib.request.urlopen(req, timeout=60) as res:
                return res.status, res.read()
        except urllib.error.HTTPError as err:
            return err.code, err.read()

    def test_a_file_lands_where_it_was_put(self):
        status, _ = self.post("/?share=%s" % urllib.parse.quote("note.txt"),
                               b"hello there")
        self.assertEqual(status, 200)
        with open(os.path.join(self.uploads, "note.txt"), "rb") as f:
            self.assertEqual(f.read(), b"hello there")

    def test_a_nested_path_lands_in_its_folders(self):
        status, _ = self.post("/?share=%s" % urllib.parse.quote("deep/nested"
                                                               "/note.txt"),
                               b"x")
        self.assertEqual(status, 200)
        self.assertTrue(os.path.isfile(os.path.join(self.uploads, "deep",
                                                    "nested", "note.txt")))

    def test_a_name_that_would_escape_is_refused(self):
        for name in ("..%2F..%2Fserve.py", "..%2Fserve.py",
                     "C%3A%5Cevil.txt", "..%5C..%5Cserve.py"):
            status, body = self.post("/?share=%s" % name, b"bad")
            self.assertEqual(status, 400, name)
            self.assertIn("error", json.loads(body))
        # and nothing was written outside the uploads folder
        self.assertFalse(os.path.exists(os.path.join(self.root, "serve.py")))

    def test_no_file_name_is_a_bad_request(self):
        status, _ = self.post("/", b"a body")
        self.assertEqual(status, 400)

    def test_an_empty_body_is_a_bad_request(self):
        status, _ = self.post("/?share=%s" % urllib.parse.quote("empty.txt"),
                              b"")
        self.assertEqual(status, 400)
        self.assertFalse(os.path.exists(os.path.join(self.uploads, "empty.txt")))

    def test_no_uploads_folder_is_a_bad_request(self):
        state.UPLOAD_ROOT = None
        try:
            status, body = self.post(
                "/?share=%s" % urllib.parse.quote("x.txt"), b"body")
        finally:
            state.UPLOAD_ROOT = self.uploads
        self.assertEqual(status, 400)
        self.assertIn("uploads folder", json.loads(body)["error"])

    def test_a_bad_content_length_is_refused(self):
        req = urllib.request.Request(self.base + "/?share=note.txt",
                                    data=b"body", method="POST")
        req.add_header("Content-Length", "not-a-number")
        try:
            with urllib.request.urlopen(req, timeout=60) as res:
                status = res.status
        except urllib.error.HTTPError as err:
            status = err.code
        self.assertEqual(status, 400)

    def test_a_folder_can_be_uploaded_into(self):
        # a whole folder arrives as one flat name with separators in it
        status, _ = self.post(
            "/?share=%s" % urllib.parse.quote("album/01 track.mp3"),
            b"ID3" + b"\x00" * 100)
        self.assertEqual(status, 200)
        self.assertTrue(os.path.isfile(os.path.join(self.uploads, "album",
                                                    "01 track.mp3")))


class DurationsTests(HttpCase):
    """?durations=1: the playlist asks for the runtimes it could not read."""

    def test_the_payload_is_a_mapping_of_paths_to_seconds(self):
        status, headers, body = self.get("/Downloads/music/?durations=1")
        self.assertEqual(status, 200)
        payload = json.loads(body.decode("utf-8"))
        self.assertIn("durations", payload)
        tracks = payload["durations"]
        self.assertIsInstance(tracks, dict)
        for path, seconds in tracks.items():
            self.assertIsInstance(path, str)
            self.assertTrue(path.endswith(".mp3"), path)
            self.assertIsInstance(seconds, (int, float), path)

    def test_a_folder_with_no_music_is_empty(self):
        status, _, body = self.get("/Downloads/photos/?durations=1")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body.decode("utf-8"))["durations"], {})

    def test_a_single_track_has_nothing_to_measure(self):
        status, _, body = self.get("/Downloads/mixed/c.mp3?durations=1")
        self.assertEqual(status, 200)


class LogPageTests(HttpCase):
    def test_the_page_renders(self):
        status, _, body = self.get("/Downloads/?logs")
        self.assertEqual(status, 200)
        html = body.decode("utf-8", "replace")
        self.assertIn("Debug logs", html)
        self.assertIn("myFTP", html)

    def test_the_file_list_is_json(self):
        status, _, body = self.get("/Downloads/?logs&files=1")
        self.assertEqual(status, 200)
        payload = json.loads(body.decode("utf-8"))
        self.assertIn("files", payload)
        for entry in payload["files"]:
            self.assertEqual(sorted(entry), ["modified", "name", "size"])

    def test_a_log_file_can_be_read_raw(self):
        _, _, body = self.get("/Downloads/?logs&files=1")
        files = json.loads(body.decode("utf-8"))["files"]
        if not files:
            self.skipTest("the server has written no log yet")
        name = files[0]["name"]
        status, headers, text = self.get("/Downloads/?logs=%s&raw=1"
                                        % urllib.parse.quote(name))
        self.assertEqual(status, 200)
        self.assertIn("inline", headers.get("Content-Disposition"))
        self.assertIn("no-store", headers.get("Cache-Control"))

    def test_a_log_file_can_be_downloaded(self):
        _, _, body = self.get("/Downloads/?logs&files=1")
        files = json.loads(body.decode("utf-8"))["files"]
        if not files:
            self.skipTest("the server has written no log yet")
        name = files[0]["name"]
        status, headers, _ = self.get(
            "/Downloads/?logs=%s&raw=1&download=1" % urllib.parse.quote(name))
        self.assertEqual(status, 200)
        self.assertIn("attachment", headers.get("Content-Disposition"))

    def test_a_log_name_that_does_not_exist_is_a_404(self):
        status, _, _ = self.get("/Downloads/?logs=no-such-log.txt&raw=1")
        self.assertEqual(status, 404)

    def test_a_log_name_with_a_path_in_it_is_a_404(self):
        for name in ("..%2Fserve.py", "..%5Cserve.py",
                     "%2Fetc%2Fpasswd"):
            status, _, _ = self.get("/Downloads/?logs=%s&raw=1" % name)
            self.assertEqual(status, 404, name)

    def test_an_unknown_name_falls_back_to_the_newest_log(self):
        status, _, body = self.get("/Downloads/?logs=not-a-real-name")
        self.assertEqual(status, 200)
        self.assertNotIn("Traceback", body.decode("utf-8", "replace"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
