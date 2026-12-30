"""Unit tests for the pages the app builds (scripts/myftp/views.py).

These render without a socket: a handler is built far enough to answer a page
- a path, a Host header, a memory stream - so what is checked is the HTML and
JSON each view produces, including the parts only reachable from a folder a
page was opened from.
"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "scripts"))
import serve                                    # noqa: E402
import fixtures                                 # noqa: E402
from myftp import media, state, views           # noqa: E402


class Recorder(serve.Handler):
    """A handler that answers into memory instead of a socket."""

    def __init__(self, path="/", host="192.168.1.5:8999"):
        self.path = path
        self.command = "GET"
        self.headers = {"Host": host}
        self.wfile = io.BytesIO()
        self.server = SimpleNamespace(server_address=("192.168.1.5", 8999))
        self.close_connection = True
        self.status = None
        self.sent = []

    def send_response(self, code, message=None):
        self.status = code

    def send_header(self, key, value):
        self.sent.append((key, value))

    def end_headers(self):
        pass

    def log_message(self, fmt, *args):            # keep the console quiet
        pass

    def header(self, key):
        for name, value in self.sent:
            if name.lower() == key.lower():
                return value
        return None

    def text(self):
        return self.wfile.getvalue().decode("utf-8", "replace")

    def json(self):
        return json.loads(self.wfile.getvalue().decode("utf-8"))


class ServeStateCase(unittest.TestCase):
    """A served folder tree, and the state that goes with it.

    The listing preferences a page falls back to live in the app's own
    assets folder, so they are pointed at a scratch file: a test that asks for
    a sort must not write to the repo, and one that asks for none must see the
    same default every time.
    """

    def setUp(self):
        self.root = fixtures.make_media_dir(tempfile.mkdtemp(
            prefix="myftp-views-"))
        self.saved = (dict(state.SHARES), dict(state.SHARE_LOOKUP),
                      set(state.HIDDEN_SHARES), state.UPLOAD_ROOT,
                      state.LOG_DIR, views.LOG_DIR, state.VIEW_CONFIG,
                      state.PUBLIC_BASE, state.HIDE_LOGS_ON_PUBLIC,
                      state.TUNNEL_STATE_FILE)
        # no tunnel is on for these tests, and the logs are governed by the
        # default hiding rule - each test moves them deliberately
        state.PUBLIC_BASE = ""
        state.HIDE_LOGS_ON_PUBLIC = True
        state.TUNNEL_STATE_FILE = os.path.join(self.root, "tunnel-url.json")
        state._TUNNEL_FILE_CACHE.update({"key": None, "url": ""})
        state.SHARES.clear()
        state.SHARE_LOOKUP.clear()
        state.HIDDEN_SHARES.clear()
        state.UPLOAD_ROOT = os.path.join(self.root, "UPLOADS")
        os.makedirs(state.UPLOAD_ROOT, exist_ok=True)
        # the log files a page reads come from the test's own folder
        self.logs = os.path.join(self.root, "logs")
        os.makedirs(self.logs, exist_ok=True)
        state.LOG_DIR = self.logs
        views.LOG_DIR = self.logs
        state.VIEW_CONFIG = os.path.join(self.root, "view-config.json")
        with open(os.path.join(self.logs, "serve-debug.log"), "w",
                  encoding="utf-8", newline="") as f:
            f.write("a log line\n")
        for name in ("Downloads", "music", "photos", "mixed"):
            path = os.path.join(self.root, name)
            state.SHARES[name] = path
            state.SHARE_LOOKUP[name.lower()] = name
        music = os.path.join(self.root, "music")
        state.INFO_CACHE.pop(music, None) if False else None
        media.INFO_CACHE.clear()

    def tearDown(self):
        (state.SHARES, state.SHARE_LOOKUP) = self.saved[0], self.saved[1]
        state.HIDDEN_SHARES.clear(); state.HIDDEN_SHARES.update(self.saved[2])
        state.UPLOAD_ROOT = self.saved[3]
        (state.LOG_DIR, views.LOG_DIR) = self.saved[4], self.saved[5]
        state.VIEW_CONFIG = self.saved[6]
        (state.PUBLIC_BASE, state.HIDE_LOGS_ON_PUBLIC,
         state.TUNNEL_STATE_FILE) = self.saved[7], self.saved[8], self.saved[9]
        state._TUNNEL_FILE_CACHE.update({"key": None, "url": ""})
        media.INFO_CACHE.clear()
        shutil.rmtree(self.root, ignore_errors=True)

    def listing(self, path="/", host="192.168.1.5:8999"):
        return Recorder(path, host)


class HomeTileTests(ServeStateCase):
    def test_a_folder_that_is_there(self):
        tile = views.ListingMixin._home_tile(
            "Downloads", "/Downloads/", self.root, False, (2048, 1700000000))
        self.assertIn('class="tile hometile"', tile)
        self.assertIn("Downloads", tile)
        self.assertIn(self.root, tile)
        self.assertNotIn("not available", tile)
        self.assertIn('data-name="Downloads"', tile)

    def test_a_folder_that_is_not_there(self):
        tile = views.ListingMixin._home_tile(
            "Downloads", "/Downloads/", self.root, True, (0, 0))
        self.assertIn("tile hometile unavailable", tile)
        self.assertIn("not available", tile)
        self.assertNotIn(self.root, tile)

    def test_a_date_nothing_can_read(self):
        tile = views.ListingMixin._home_tile(
            "Downloads", "/Downloads/", self.root, False, (0, 2 ** 62))
        self.assertIn('data-modified="?"', tile)

    def test_a_name_that_looks_like_markup(self):
        tile = views.ListingMixin._home_tile(
            "<b>", "/x/", self.root, False, (0, 0))
        self.assertNotIn("<b>", tile)
        self.assertIn("&lt;b&gt;", tile)


class HomeGroupTests(ServeStateCase):
    def test_group_counts_only_real_tiles(self):
        html = views.ListingMixin._home_group(
            "folders", ["<a>one</a>", "", "<a>two</a>"])
        self.assertIn("folders", html)
        self.assertIn(">2<", html)
        self.assertIn("one", html)

    def test_an_empty_group_says_zero(self):
        html = views.ListingMixin._home_group("folders", [])
        self.assertIn(">0<", html)

    def test_the_uploads_block_lists_its_folder(self):
        handler = self.listing()
        block = handler._uploads_block("?sort=name&order=asc")
        self.assertIn(state.UPLOADS_LABEL, block)
        self.assertIn('href="/__uploads__/?sort=name&order=asc"', block)
        self.assertIn('data-kind="folder"', block)
        self.assertIn('data-href="/__uploads__/?sort=name&order=asc"', block)

    def test_the_uploads_block_of_a_folder_that_is_gone(self):
        state.UPLOAD_ROOT = os.path.join(self.root, "gone")
        block = self.listing()._uploads_block("")
        self.assertIn("not available", block)

    def test_the_uploads_block_of_a_folder_that_fails_to_read(self):
        blocked = os.path.join(self.root, "a-file")
        with open(blocked, "wb") as f:
            f.write(b"x")
        state.UPLOAD_ROOT = blocked
        # a path that is there but is not a folder still renders
        block = self.listing()._uploads_block("")
        self.assertIn(state.UPLOADS_LABEL, block)

    def test_disabled_uploads_omits_block_and_upload_button(self):
        state.UPLOAD_ROOT = None
        self.assertEqual(self.listing()._uploads_block(""), "")
        self.assertNotIn("upload-btn", views.section_buttons())


class TileTests(ServeStateCase):
    def test_a_folders_tile(self):
        tile = views.ListingMixin._tile(
            "sub", "/Downloads/sub/", "folder icon", "1 item", "2024-05-17",
            "folder", os.path.join(self.root, "sub"), True, (0, 1700000000))
        self.assertIn('data-dir="1"', tile)
        self.assertIn('data-kind="folder"', tile)
        self.assertIn("sub", tile)

    def test_a_files_tile(self):
        tile = views.ListingMixin._tile(
            "note.txt", "/Downloads/note.txt", "file icon", "1 KB",
            "2024-05-17", "text",
            os.path.join(self.root, "mixed", "note.txt"), False,
            (100, 1700000000))
        self.assertIn('data-dir="0"', tile)
        self.assertIn('data-type="text/plain"', tile)

    def test_a_file_that_is_not_there_keeps_its_tile(self):
        tile = views.ListingMixin._tile(
            "gone.txt", "/Downloads/gone.txt", "file icon", "0 B", "?", "text",
            os.path.join(self.root, "gone.txt"), False, (0, 0))
        self.assertIn('data-created="?"', tile)
        self.assertIn("gone.txt", tile)
        self.assertIn('data-dir="0"', tile)

    def test_a_stamp_nothing_can_read(self):
        tile = views.ListingMixin._tile(
            "note.txt", "/x/", "icon", "0 B", "?", "text",
            os.path.join(self.root, "mixed", "note.txt"), False,
            (0, 2 ** 62))
        self.assertIn('data-modified="?"', tile)


class SiblingImageTests(ServeStateCase):
    """The viewer arrows: every image of the folder, in listing order."""

    def nav_for(self, name, path):
        photos = os.path.join(self.root, "photos")
        handler = self.listing(path)
        return handler.sibling_images(os.path.join(photos, name),
                                       "photos/" + name)

    def names(self, nav):
        return [n["name"] for n in nav["images"]]

    def test_every_image_of_the_folder_in_order(self):
        nav = self.nav_for("IMG_0002.JPG",
                           "/photos/IMG_0002.JPG?sort=name&order=asc")
        self.assertEqual(self.names(nav),
                         ["IMG_0001.ARW", "IMG_0002.JPG"])
        self.assertEqual(nav["index"], 1)
        # each entry carries the listing it was opened from, and the scaled
        # viewer src the walk swaps in
        self.assertTrue(nav["images"][0]["href"]
                        .endswith("/IMG_0001.ARW?sort=name&order=asc"))
        self.assertIn("raw=1&scale=", nav["images"][0]["src"])

    def test_a_file_the_folder_does_not_list(self):
        # it is put first so the viewer it was opened from stays usable
        nav = self.nav_for("gone.jpg", "/photos/gone.jpg")
        self.assertEqual(self.names(nav),
                         ["gone.jpg", "IMG_0001.ARW", "IMG_0002.JPG"])
        self.assertEqual(nav["index"], 0)

    def test_a_folder_that_is_not_there(self):
        handler = self.listing()
        nav = handler.sibling_images(os.path.join(self.root, "gone", "a.jpg"),
                                     "gone/a.jpg")
        self.assertEqual(self.names(nav), ["a.jpg"])

    def test_the_sort_of_the_listing_it_was_opened_from(self):
        # the raw file is the bigger of the two, so a size sort turns the order
        nav = self.nav_for("IMG_0002.JPG",
                           "/photos/IMG_0002.JPG?sort=size&order=desc")
        self.assertEqual(self.names(nav), ["IMG_0001.ARW", "IMG_0002.JPG"])
        nav = self.nav_for("IMG_0002.JPG",
                           "/photos/IMG_0002.JPG?sort=size&order=asc")
        self.assertEqual(self.names(nav), ["IMG_0002.JPG", "IMG_0001.ARW"])

    def test_a_search_term_survives(self):
        nav = self.nav_for("IMG_0001.ARW",
                           "/photos/IMG_0001.ARW?q=IMG&sort=name")
        self.assertIn("q=IMG", nav["images"][0]["href"])


class OrderedImageTests(ServeStateCase):
    def images(self, path):
        return self.listing(path).ordered_images(os.path.join(self.root,
                                                              "photos"))

    def test_by_name(self):
        self.assertEqual(self.images("/photos/?sort=name"),
                         ["IMG_0001.ARW", "IMG_0002.JPG"])
        self.assertEqual(self.images("/photos/?sort=name&order=desc"),
                         ["IMG_0002.JPG", "IMG_0001.ARW"])

    def test_by_size(self):
        # the raw file is the bigger of the two
        self.assertEqual(self.images("/photos/?sort=size&order=asc")[0],
                         "IMG_0002.JPG")
        self.assertEqual(self.images("/photos/?sort=size&order=desc")[0],
                         "IMG_0001.ARW")

    def test_by_when_it_was_taken(self):
        # the raw photo carries an older taken date
        self.assertEqual(self.images("/photos/?sort=mtime&order=asc")[0],
                         "IMG_0002.JPG")
        self.assertEqual(self.images("/photos/?sort=mtime&order=desc")[0],
                         "IMG_0001.ARW")

    def test_a_picture_with_no_date_taken_falls_back_to_its_file_time(self):
        photos = os.path.join(self.root, "photos")
        with open(os.path.join(photos, "plain.png"), "wb") as f:
            f.write(fixtures.png(100, 100))
        # no EXIF in it, so its date is the day it landed on disk: now
        self.assertEqual(self.images("/photos/?sort=mtime&order=desc")[0],
                         "plain.png")
        self.assertEqual(self.images("/photos/?sort=mtime&order=asc")[0],
                         "IMG_0002.JPG")

    def test_an_unknown_sort_value_falls_back_to_name(self):
        self.assertEqual(self.images("/photos/?sort=nonsense"),
                         ["IMG_0001.ARW", "IMG_0002.JPG"])

    def test_a_folder_that_is_not_there(self):
        self.assertEqual(self.listing("/").ordered_images(
            os.path.join(self.root, "gone")), [])

    def test_folders_and_clutter_are_not_images(self):
        photos = os.path.join(self.root, "photos")
        os.makedirs(os.path.join(photos, "a folder"))
        with open(os.path.join(photos, ".hidden.jpg"), "wb") as f:
            f.write(b"x")
        self.assertEqual(self.images("/photos/"),
                         ["IMG_0001.ARW", "IMG_0002.JPG"])


class MusicPopupTests(ServeStateCase):
    def test_a_folders_playlist(self):
        music = os.path.join(self.root, "music")
        handler = self.listing("/music/?sort=name")
        html = handler.music_popup_html(music)
        # the folder's tracks, its cover art and where its lengths come from
        self.assertIn('"src": "/music/01%20one.mp3?raw=1"', html)
        self.assertIn('"src": "/music/sub/03%20three.mp3?raw=1"', html)
        self.assertIn('"folderArt": "/music/cover.jpg?raw=1&thumb=1"', html)
        self.assertIn('"durations": "/music/?durations=1"', html)
        self.assertIn('"solo": false', html)
        self.assertIn("music-close", html)

    def test_one_song_has_no_close_button(self):
        music = os.path.join(self.root, "music")
        handler = self.listing()
        html = handler.music_popup_html(music, only=os.path.join(
            music, "01 one.mp3"))
        self.assertNotIn("music-close", html)
        self.assertIn("01 one.mp3", html)
        self.assertIn("/music/01%20one.mp3?raw=1", html)
        self.assertIn('"solo": true', html)
        self.assertIn('"durations": null', html)

    def test_the_shuffle_flag_is_carried(self):
        music = os.path.join(self.root, "music")
        html = self.listing().music_popup_html(music, shuffle=True)
        self.assertIn('"shuffle": true', html)

    def test_a_folder_with_no_tracks_still_opens_a_player(self):
        html = self.listing().music_popup_html(
            os.path.join(self.root, "photos"))
        self.assertIn('"tracks": []', html)
        self.assertIn("mp-overlay", html)

    def test_a_folder_that_is_not_there(self):
        html = self.listing().music_popup_html(
            os.path.join(self.root, "gone"))
        self.assertIn('"tracks": []', html)
        self.assertIn("gone", html)

    def test_a_name_that_looks_like_markup(self):
        music = os.path.join(self.root, "music")
        html = self.listing().music_popup_html(
            music, only=os.path.join(music, "<script>.mp3"))
        # the name is escaped in the JSON the page reads, not injected
        self.assertIn("\\u003cscript>.mp3", html)
        self.assertIn("&lt;script&gt;.mp3", html)


class DurationTests(ServeStateCase):
    def test_a_folder_with_no_probe_answers_no_lengths(self):
        music = os.path.join(self.root, "music")
        handler = self.listing("/Downloads/music/")
        handler.send_durations(music)
        self.assertEqual(handler.status, 200)
        # ffprobe is not installed (or cannot read these stubs), so nothing is
        # reported rather than a wrong length
        self.assertEqual(handler.json(), {"durations": {}})

    def test_a_length_that_was_probed_before_is_answered(self):
        music = os.path.join(self.root, "music")
        track = os.path.join(music, "01 one.mp3")
        media.INFO_CACHE[track] = (state._stat_key(track), {"duration": 125})
        handler = self.listing("/music/")
        handler.send_durations(music)
        self.assertEqual(handler.json(), {"durations": {
            "music/01 one.mp3": 125}})

    def test_a_stale_probe_is_not_answered(self):
        music = os.path.join(self.root, "music")
        track = os.path.join(music, "01 one.mp3")
        media.INFO_CACHE[track] = ((0, 0), {"duration": 125})
        handler = self.listing("/Downloads/music/")
        handler.send_durations(music)
        self.assertEqual(handler.json(), {"durations": {}})


class AboutTests(ServeStateCase):
    def test_the_json_a_dialog_reads(self):
        handler = self.listing()
        handler.send_about(as_json=True)
        self.assertEqual(handler.status, 200)
        self.assertEqual(handler.header("Content-Type"),
                         "application/json; charset=utf-8")
        info = handler.json()
        self.assertEqual(sorted(info),
                         ["address", "app", "python", "serving", "version"])
        self.assertEqual(info["app"], "myFTP")
        self.assertEqual(info["serving"],
                         "Downloads=%(downloads)s  "
                         "music=%(music)s  photos=%(photos)s  "
                         "mixed=%(mixed)s" % {
                             "downloads": os.path.join(self.root, "Downloads"),
                             "music": os.path.join(self.root, "music"),
                             "photos": os.path.join(self.root, "photos"),
                             "mixed": os.path.join(self.root, "mixed")})

    def test_the_full_page(self):
        handler = self.listing()
        handler.send_about()
        page = handler.text()
        self.assertIn("<title>myFTP - About</title>", page)
        self.assertIn("</html>", page)
        self.assertIn(state.APP_VERSION, page)

    def test_no_folder_served(self):
        state.SHARES.clear()
        handler = self.listing()
        handler.send_about(as_json=True)
        self.assertEqual(handler.json()["serving"], "(none)")


class LogPageTests(ServeStateCase):
    def test_the_list_of_files(self):
        handler = self.listing()
        handler.send_logs(files=True)
        listing = handler.json()["files"]
        self.assertEqual(len(listing), 1)
        self.assertEqual(listing[0]["name"], "serve-debug.log")
        self.assertEqual(listing[0]["size"], len("a log line\n"))
        # newest first, and each entry is stamped the way the page shows it
        self.assertRegex(listing[0]["modified"],
                         r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")

    def test_the_page_names_the_newest_file(self):
        with open(os.path.join(self.logs, "tray-debug.log"), "w",
                  encoding="utf-8") as f:
            f.write("an older line\n")
        stamp = (2000000000.0, 2000000000.0)
        os.utime(os.path.join(self.logs, "tray-debug.log"), stamp)
        page = self.listing().send_logs(name="").text() if False else None
        handler = self.listing()
        handler.send_logs()
        page = handler.text()
        self.assertIn("tray-debug.log", page)
        self.assertIn("class='current'", page)

    def test_a_name_that_is_not_there_falls_back(self):
        handler = self.listing()
        handler.send_logs(name="../serve.py")
        page = handler.text()
        self.assertIn("serve-debug.log", page)

    def test_the_raw_text_of_a_file(self):
        handler = self.listing()
        handler.send_logs(name="serve-debug.log", raw=True)
        self.assertEqual(handler.text(), "a log line\n")

    def test_the_download_of_a_file(self):
        handler = self.listing()
        handler.send_logs(name="serve-debug.log", raw=True, download=True)
        self.assertEqual(handler.status, 200)

    def test_a_file_that_is_not_there(self):
        handler = self.listing()
        handler.send_logs(name="gone.log", raw=True)
        self.assertEqual(handler.status, 404)

    def test_a_name_that_reaches_out_of_the_logs_folder(self):
        handler = self.listing()
        handler.send_logs(name="..\\serve.py", raw=True)
        self.assertEqual(handler.status, 404)
        self.assertIsNone(handler.resolve_log_file("..\\serve.py"))
        self.assertIsNone(handler.resolve_log_file("sub/itself.log"))
        self.assertIsNone(handler.resolve_log_file(""))

    def test_a_folder_with_no_logs(self):
        shutil.rmtree(self.logs)
        handler = self.listing()
        handler.send_logs(files=True)
        self.assertEqual(handler.json(), {"files": []})
        handler.send_logs()
        self.assertIn("No log files yet", handler.text())


class SortStateTests(ServeStateCase):
    def test_the_query_of_the_page(self):
        cases = {
            "/?sort=size&order=desc": ("size", "desc"),
            "/?sort=name&order=asc": ("name", "asc"),
            "/?sort=mtime&order=desc": ("mtime", "desc"),
            "/?q=a&sort=size&order=asc": ("size", "asc"),
        }
        for path, expected in cases.items():
            self.assertEqual(self.listing(path).sort_state(), expected, path)

    def test_the_order_carries_over_from_the_last_choice(self):
        # a page that changes the sort but not the order keeps the order
        self.assertEqual(self.listing("/?sort=mtime&order=desc").sort_state(),
                         ("mtime", "desc"))
        self.assertEqual(self.listing("/?sort=size").sort_state(),
                         ("size", "desc"))

    def test_nothing_in_the_url_falls_back_to_the_default(self):
        for path in ("/", "/?q=hello", "/music/", "/?sort=nonsense"):
            self.assertEqual(self.listing(path).sort_state(), ("name", "asc"),
                             path)

    def test_an_order_that_is_not_a_choice(self):
        self.assertEqual(self.listing("/?sort=size&order=sideways")
                         .sort_state(), ("size", "asc"))

    def test_what_was_chosen_is_remembered(self):
        self.assertEqual(self.listing("/?sort=size&order=desc").sort_state(),
                         ("size", "desc"))
        # the next page opens the same way, with nothing in its own URL
        self.assertEqual(self.listing("/music/").sort_state(),
                         ("size", "desc"))
        # and a fresh server reads the same choice back
        with open(state.VIEW_CONFIG, "r", encoding="utf-8") as f:
            self.assertEqual(json.load(f),
                             {"sort": "size", "order": "desc",
                              "group": "auto"})

    def test_an_unchanged_choice_does_not_write(self):
        self.listing("/?sort=name&order=asc")
        self.assertFalse(os.path.exists(state.VIEW_CONFIG))


class PublicTunnelShareTests(ServeStateCase):
    """Share copies the public tunnel URL while a tunnel is on, and the logs
    are hidden (button and route) on the public URL itself."""

    def publish_tunnel(self, url="https://abc-123.trycloudflare.com"):
        with open(state.TUNNEL_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump({"url": url, "provider": "cloudflare", "active": True},
                      f)

    def test_share_base_is_the_lan_without_a_tunnel(self):
        handler = self.listing("/", host="127.0.0.1:8999")
        base, is_public = handler.share_base()
        self.assertFalse(is_public)
        self.assertTrue(base.startswith("http://"))
        self.assertEqual(handler.lan_base(), base)

    def test_an_active_tunnel_wins_the_share_base(self):
        self.publish_tunnel()
        handler = self.listing("/", host="127.0.0.1:8999")
        self.assertEqual(handler.share_base(),
                         ("https://abc-123.trycloudflare.com/", True))
        self.assertEqual(handler.lan_base(),
                         "https://abc-123.trycloudflare.com/")

    def test_an_inactive_tunnel_file_is_ignored(self):
        with open(state.TUNNEL_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump({"url": "https://dead.trycloudflare.com",
                       "active": False}, f)
        handler = self.listing("/", host="127.0.0.1:8999")
        self.assertFalse(handler.share_base()[1])

    def test_an_explicit_public_base_wins_over_the_tunnel_file(self):
        self.publish_tunnel()
        state.PUBLIC_BASE = "https://files.example.com"
        handler = self.listing("/", host="127.0.0.1:8999")
        self.assertEqual(handler.share_base(),
                         ("https://files.example.com/", True))

    def test_a_tunnel_host_request_keeps_its_own_public_base(self):
        handler = self.listing("/", host="xyz.serveo.net")
        self.assertEqual(handler.share_base(), ("https://xyz.serveo.net/", True))

    def test_the_share_button_is_marked_public(self):
        self.publish_tunnel()
        buttons = views.section_buttons(
            lan_base="https://abc-123.trycloudflare.com/", public_base=True)
        self.assertIn('data-public="1"', buttons)
        self.assertIn('data-base="https://abc-123.trycloudflare.com/"', buttons)
        plain = views.section_buttons(lan_base="http://192.168.1.5:8999/")
        self.assertNotIn("data-public", plain)

    def test_logs_button_is_omitted_when_logs_are_hidden(self):
        buttons = views.section_buttons(show_logs=False)
        self.assertNotIn("logs-btn", buttons)
        self.assertIn("about-btn", buttons)

    def test_a_public_page_has_no_logs_button_and_a_public_share(self):
        handler = self.listing("/?logs", host="abc.trycloudflare.com:443")
        handler._do_get()
        self.assertEqual(handler.status, 403,
                         "the logs route itself is refused on the public URL")
        folder = self.listing("/", host="abc.trycloudflare.com:443")
        folder.send_listing(None, "")
        body = folder.text()
        self.assertNotIn("logs-btn", body)
        self.assertIn('data-public="1"', body)

    def test_the_logs_list_route_is_refused_on_the_public_url(self):
        handler = self.listing("/?logs&files=1",
                               host="abc.trycloudflare.com")
        handler._do_get()
        self.assertEqual(handler.status, 403)
        self.assertIn("hidden on the public URL", handler.text())

    def test_the_logs_still_show_on_the_lan(self):
        handler = self.listing("/?logs&files=1", host="192.168.1.5:8999")
        handler._do_get()
        self.assertEqual(handler.status, 200)
        self.assertIn("serve-debug.log", handler.text())

    def test_hiding_can_be_turned_off(self):
        state.HIDE_LOGS_ON_PUBLIC = False
        handler = self.listing("/?logs&files=1",
                               host="abc.trycloudflare.com")
        handler._do_get()
        self.assertEqual(handler.status, 200)
        self.assertTrue(handler.logs_visible())


if __name__ == "__main__":
    unittest.main(verbosity=2)
