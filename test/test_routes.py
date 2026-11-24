"""End-to-end tests over a real socket for the routes a browser makes that the
bigger end-to-end tests in test_http.py do not cover.

Every page here is served by a real server on a real port: the app's own icon,
the About and Debug logs pages, the metadata answers, the zip progress poll and
the upload refusals - all the edges that are one URL away from the happy path.
"""
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
sys.path.insert(0, HERE)
import fixtures                                 # noqa: E402
import serve                                    # noqa: E402
from myftp import state, views                  # noqa: E402


class ServerCase(unittest.TestCase):
    """A small media tree served on a port, as the tray or CLI would."""

    def setUp(self):
        self.root = fixtures.make_media_dir(tempfile.mkdtemp(
            prefix="myftp-routes-"))
        self.uploads = os.path.join(self.root, "UPLOADS")
        os.makedirs(self.uploads, exist_ok=True)
        self.saved = (dict(state.SHARES), dict(state.SHARE_LOOKUP),
                      set(state.HIDDEN_SHARES), state.UPLOAD_ROOT,
                      state.LOG_DIR, views.LOG_DIR, state.VIEW_CONFIG)
        state.SHARES.clear()
        state.SHARE_LOOKUP.clear()
        state.HIDDEN_SHARES.clear()
        state.SHARES[serve.UPLOAD_SHARE_NAME] = self.uploads
        state.SHARE_LOOKUP[serve.UPLOAD_SHARE_NAME.lower()] = \
            serve.UPLOAD_SHARE_NAME
        state.HIDDEN_SHARES.add(serve.UPLOAD_SHARE_NAME)
        state.UPLOAD_ROOT = self.uploads
        # the pages that read the log folder and the stored listing sort are
        # pointed at the test's own files
        self.logs = os.path.join(self.root, "logs")
        os.makedirs(self.logs, exist_ok=True)
        state.LOG_DIR = self.logs
        views.LOG_DIR = self.logs
        state.VIEW_CONFIG = os.path.join(self.root, "view-config.json")
        self.server = serve.Server(("127.0.0.1", 0), serve.Handler)
        self.port = self.server.server_address[1]
        self.url = "http://127.0.0.1:%d" % self.port
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(10)
        (shares, lookup, hidden, upload_root, log_dir,
         view_log_dir, view_config) = self.saved
        state.SHARES.clear(); state.SHARES.update(shares)
        state.SHARE_LOOKUP.clear(); state.SHARE_LOOKUP.update(lookup)
        state.HIDDEN_SHARES.clear(); state.HIDDEN_SHARES.update(hidden)
        state.UPLOAD_ROOT = upload_root
        state.LOG_DIR = log_dir
        views.LOG_DIR = view_log_dir
        state.VIEW_CONFIG = view_config
        shutil.rmtree(self.root, ignore_errors=True)

    def share(self, name):
        """Mount the fixture's <name> folder and return its path."""
        path = os.path.join(self.root, name)
        state.SHARES[name] = path
        state.SHARE_LOOKUP[name.lower()] = name
        return path

    def get(self, path, headers=None):
        return self.request("GET", path, headers=headers)

    def head(self, path):
        return self.request("HEAD", path)

    def put(self, path, body=b""):
        return self.request("PUT", path, data=body)

    def post(self, path, body=b"", headers=None):
        return self.request("POST", path, data=body, headers=headers)

    def request(self, method, path, data=None, headers=None):
        request = urllib.request.Request(self.url + path, data=data,
                                         method=method)
        for key, value in (headers or {}).items():
            request.add_header(key, value)
        try:
            with urllib.request.urlopen(request, timeout=60) as res:
                return res.status, res.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()

    def as_json(self, body):
        return json.loads(body)


class IconTests(ServerCase):
    def setUp(self):
        super().setUp()
        self.share("photos")

    def test_the_favicon_this_machine_asks_for(self):
        status, body = self.get("/favicon.ico")
        self.assertEqual(status, 200)
        self.assertTrue(body.startswith(b"\x00\x00\x01\x00"), body[:4])

    def test_the_icon_the_pages_link_to(self):
        status, body = self.get("/my-ftp.ico")
        self.assertEqual(status, 200)
        self.assertEqual(body, self.get("/favicon.ico")[1])

    def test_the_same_icon_from_any_folder_path(self):
        for path in ("/photos/favicon.ico", "/music/favicon.ico"):
            status, _ = self.get(path)
            self.assertEqual(status, 200, path)

    def test_the_icon_carries_no_query(self):
        status, _ = self.get("/favicon.ico?x=1")
        self.assertEqual(status, 200)

    def test_the_apple_touch_icon(self):
        status, body = self.get("/apple-touch-icon.png")
        self.assertEqual(status, 200)
        self.assertTrue(body.startswith(b"\x89PNG\r\n\x1a\n"), body[:8])

    def test_the_apple_touch_icon_from_any_folder_path(self):
        for path in ("/photos/apple-touch-icon.png",
                     "/photos/apple-touch-icon-180x180.png",
                     "/photos/apple-touch-icon-precomposed.png"):
            status, body = self.get(path)
            self.assertEqual(status, 200, path)
            self.assertTrue(body.startswith(b"\x89PNG\r\n\x1a\n"), body[:8])

    def test_the_png_icon(self):
        status, body = self.get("/icon.png")
        self.assertEqual(status, 200)
        self.assertTrue(body.startswith(b"\x89PNG\r\n\x1a\n"), body[:8])

    def test_the_manifest(self):
        status, body = self.get("/manifest.json")
        self.assertEqual(status, 200)
        manifest = json.loads(body.decode("utf-8"))
        self.assertEqual(manifest.get("short_name"), "myFTP")
        self.assertTrue(any("apple-touch-icon" in icon["src"]
                            for icon in manifest.get("icons", [])))

    def test_an_asset_this_machine_has_not_got(self):
        status, _ = self.get("/__static__/nonsense.css")
        self.assertEqual(status, 404)

    def test_nothing_reads_an_asset_from_outside(self):
        for path in ("/__static__/../serve.py",
                     "/__static__/%2e%2e%2fserve.py",
                     "/__static__//serve.py"):
            status, _ = self.get(path)
            self.assertIn(status, (403, 404), path)


class AboutTests(ServerCase):
    def setUp(self):
        super().setUp()
        self.share("photos")

    def test_the_json_dialog(self):
        status, body = self.get("/?about=1&json=1")
        self.assertEqual(status, 200)
        info = self.as_json(body)
        self.assertEqual(info["app"], "myFTP")
        self.assertIn("http://127.0.0.1:%d/" % self.port, info["address"])
        self.assertIn("python", info)
        self.assertIn("photos=", info["serving"])
        # the uploads folder is a destination, not a mounted folder, so it is
        # not listed as one that is being served
        self.assertNotIn("__uploads__", info["serving"])

    def test_the_full_page(self):
        status, body = self.get("/?about")
        self.assertEqual(status, 200)
        text = body.decode("utf-8")
        self.assertIn("myFTP - About", text)
        self.assertIn(state.APP_VERSION, text)

    def test_nothing_served(self):
        state.SHARES.pop("photos", None)
        state.SHARE_LOOKUP.pop("photos", None)
        info = self.as_json(self.get("/?about=1&json=1")[1])
        self.assertEqual(info["serving"], "(none)")

    def test_a_folder_that_is_not_mounted_is_listed_and_says_so(self):
        gone = os.path.join(self.root, "not-mounted")
        state.SHARES["Gone"] = gone
        state.SHARE_LOOKUP["gone"] = "Gone"
        info = self.as_json(self.get("/?about=1&json=1")[1])
        self.assertIn("Gone=", info["serving"])
        status, body = self.get("/Gone/")
        self.assertEqual(status, 200)
        self.assertIn("not available", body.decode("utf-8"))
        del state.SHARES["Gone"]
        del state.SHARE_LOOKUP["gone"]


class LogPageTests(ServerCase):
    def setUp(self):
        super().setUp()
        with open(os.path.join(self.logs, "serve-debug.log"), "w",
                  encoding="utf-8", newline="") as f:
            f.write("a log line\n")
        self.share("photos")

    def test_the_file_list(self):
        status, body = self.get("/?logs&files=1")
        self.assertEqual(status, 200)
        listing = self.as_json(body)["files"]
        self.assertEqual(len(listing), 1)
        self.assertEqual(listing[0]["name"], "serve-debug.log")
        self.assertEqual(listing[0]["size"], len("a log line\n"))

    def test_the_page_says_which_file_it_is_showing(self):
        status, body = self.get("/?logs")
        self.assertEqual(status, 200)
        text = body.decode("utf-8")
        self.assertIn("myFTP - Debug logs", text)
        self.assertIn("serve-debug.log", text)
        self.assertIn("class='current'", text)

    def test_one_named_file_is_shown_raw(self):
        status, body = self.get("/?logs=serve-debug.log&raw=1")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"a log line\n")

    def test_an_unknown_file_falls_back_to_the_newest(self):
        status, body = self.get("/?logs=tray-debug.log")
        self.assertEqual(status, 200)
        self.assertIn("serve-debug.log", body.decode("utf-8"))

    def test_a_file_that_is_not_there(self):
        status, _ = self.get("/?logs=gone.log&raw=1")
        self.assertEqual(status, 404)

    def test_the_download_of_a_file(self):
        status, _ = self.get("/?logs=serve-debug.log&raw=1&download=1")
        self.assertEqual(status, 200)

    def test_a_name_that_reaches_out_of_the_logs_folder(self):
        for name in ("..%5Cserve.py", "sub%5Citself.log", "..%2Fserve.py"):
            status, _ = self.get("/?logs=%s&raw=1" % name)
            self.assertEqual(status, 404, name)

    def test_a_page_with_no_logs_at_all(self):
        shutil.rmtree(self.logs)
        self.assertEqual(self.as_json(self.get("/?logs&files=1")[1]),
                         {"files": []})
        status, body = self.get("/?logs")
        self.assertEqual(status, 200)
        self.assertIn("No log files yet", body.decode("utf-8"))


class MetaTests(ServerCase):
    def setUp(self):
        super().setUp()
        self.share("photos")
        self.share("music")

    def test_a_picture(self):
        status, body = self.get("/photos/IMG_0002.JPG?meta=1")
        self.assertEqual(status, 200)
        info = self.as_json(body)
        self.assertEqual(info["kind"], "image")
        rows = {label: value for label, value in info["meta"]["rows"]}
        self.assertIn("Dimensions", rows)

    def test_a_track_reports_its_folders_art(self):
        status, body = self.get("/music/01%20one.mp3?meta=1")
        self.assertEqual(status, 200)
        info = self.as_json(body)
        self.assertEqual(info["kind"], "audio")
        self.assertIn("cover.jpg", info["art"])

    def test_a_folder_reports_its_art(self):
        status, body = self.get("/music/?meta=1")
        self.assertEqual(status, 200)
        info = self.as_json(body)
        # a folder has no preview anywhere in the app, which is what "download"
        # has always meant for it; its cover art is what the pane shows
        self.assertEqual(info["kind"], "download")
        self.assertIn("cover.jpg", info["art"])
        self.assertEqual(info["meta"], {"rows": []})

    def test_a_file_that_is_not_there(self):
        status, _ = self.get("/photos/gone.jpg?meta=1")
        self.assertEqual(status, 404)

    def test_a_file_the_server_reads_as_text(self):
        status, body = self.get("/photos/note.txt?meta=1")
        self.assertEqual(status, 200)
        self.assertEqual(self.as_json(body)["kind"], "text")


class SizecheckTests(ServerCase):
    def setUp(self):
        super().setUp()
        self.share("photos")

    def test_a_selection_of_files(self):
        status, body = self.get("/photos/?sizecheck=1&p=photos/IMG_0002.JPG"
                                "&p=photos/note.txt")
        self.assertEqual(status, 200)
        answer = self.as_json(body)
        self.assertEqual(answer["files"], 2)
        self.assertGreater(answer["bytes"], 0)

    def test_a_selection_of_folders_counts_their_whole_subtree(self):
        body = self.get("/photos/?sizecheck=1&p=photos/trip")[1]
        answer = self.as_json(body)
        self.assertEqual(answer["files"], 1)
        self.assertGreater(answer["bytes"], 0)

    def test_a_path_that_is_not_there(self):
        body = self.get("/photos/?sizecheck=1&p=photos/gone.jpg")[1]
        self.assertEqual(self.as_json(body)["files"], 0)

    def test_a_path_outside_the_folder(self):
        body = self.get("/photos/?sizecheck=1&p=../serve.py")[1]
        self.assertEqual(self.as_json(body)["files"], 0)

    def test_nothing_chosen_counts_the_whole_folder(self):
        answer = self.as_json(self.get("/photos/?sizecheck=1")[1])
        self.assertEqual(answer["files"], 4)

    def test_a_folder_that_is_not_there(self):
        status, _ = self.get("/gone/?sizecheck=1")
        self.assertEqual(status, 403)


class ZipProgressTests(ServerCase):
    def setUp(self):
        super().setUp()
        self.share("photos")

    def test_a_token_with_no_archive_behind_it(self):
        for path in ("/photos/?zipprogress=nope",
                     "/photos/?zipprogress=",
                     "/photos/?zipprogress=%20",
                     "/photos/?zipprogress=not%20a%20token",
                     "/photos/?zipprogress=%s" % ("a" * 200),
                     "/photos/?zipprogress=..%2Foops"):
            status, _ = self.get(path)
            self.assertEqual(status, 404, path)

    def test_an_archive_with_a_broken_token_is_still_sent(self):
        # the token is decoration on the progress bar; the archive is the zip
        status, body = self.get("/photos/?zip=1&zipjob=../oops")
        self.assertEqual(status, 200)
        self.assertTrue(body.startswith(b"PK\x03\x04"), body[:4])


class BadRequestTests(ServerCase):
    def setUp(self):
        super().setUp()
        self.share("photos")

    def test_a_scale_that_is_not_a_number(self):
        status, _ = self.get("/photos/IMG_0002.JPG?raw=1&scale=massive")
        self.assertEqual(status, 400)

    def test_a_frame_grab_of_something_that_is_not_a_video(self):
        status, _ = self.get("/photos/note.txt?raw=1&frame=1")
        self.assertEqual(status, 400)

    def test_a_thumbnail_of_something_that_is_not_an_image(self):
        status, _ = self.get("/photos/note.txt?raw=1&thumb=1")
        self.assertEqual(status, 400)

    def test_a_path_that_escapes_its_share(self):
        for path in ("/photos/../serve.py?raw=1", "/photos/..%2Fserve.py"):
            status, _ = self.get(path)
            self.assertEqual(status, 403, path)

    def test_a_query_of_a_missing_file(self):
        for query in ("", "?raw=1", "?jpg=1", "?meta=1", "?frame=1",
                      "?sizecheck=1"):
            status, _ = self.get("/photos/gone.txt" + query)
            self.assertIn(status, (400, 404, 501), query)

    def test_a_range_that_is_not_servable(self):
        status, _ = self.get("/photos/note.txt?raw=1", {"Range": "bytes=9999-"})
        self.assertEqual(status, 416)

    def test_a_method_nothing_does(self):
        status, _ = self.put("/photos/note.txt", b"x")
        self.assertEqual(status, 501)

    def test_a_share_path_it_cannot_see(self):
        status, _ = self.get("/Downloads/")
        self.assertEqual(status, 403)


class UploadRefusalTests(ServerCase):
    def setUp(self):
        super().setUp()
        self.share("photos")

    def test_a_post_with_no_share(self):
        status, body = self.post("/photos/", b"data")
        self.assertEqual(status, 400)
        self.assertIn("missing ?share=", body.decode("utf-8"))

    def test_a_post_that_is_empty(self):
        status, body = self.post("/?share=sub/empty.txt", b"")
        self.assertEqual(status, 400)
        self.assertIn("empty upload", body.decode("utf-8"))

    def test_a_bad_content_length(self):
        request = urllib.request.Request(
            self.url + "/?share=sub/bad.txt", data=b"data", method="POST")
        request.add_header("Content-Length", "wide")
        try:
            with urllib.request.urlopen(request, timeout=60) as res:
                status, body = res.status, res.read()
        except urllib.error.HTTPError as exc:
            status, body = exc.code, exc.read()
        self.assertEqual(status, 400)
        self.assertIn("bad Content-Length", body.decode("utf-8"))

    def test_a_name_without_a_folder_part(self):
        status, body = self.post("/?share=plain.txt", b"data")
        self.assertEqual(status, 200)
        with open(os.path.join(self.uploads, "plain.txt"), "rb") as f:
            self.assertEqual(f.read(), b"data")
        self.assertIn("__uploads__/plain.txt", body.decode("utf-8"))

    def test_a_body_that_stops_short(self):
        # a connection that closed early: the part file is removed and the
        # upload reads as a failed one rather than a short one
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        conn.putrequest("POST", "/?share=sub/short.txt")
        conn.putheader("Content-Length", "4")
        conn.endheaders()
        conn.send(b"dat")                 # three bytes where four were promised
        conn.sock.shutdown(socket.SHUT_WR)   # then the connection drops
        response = conn.getresponse()
        body = response.read()
        conn.close()
        self.assertEqual(response.status, 400)
        self.assertIn("incomplete upload", body.decode("utf-8"))
        self.assertFalse(os.path.isfile(os.path.join(self.uploads, "sub",
                                                     "short.txt")))

    def test_a_name_that_reaches_out_of_the_uploads_folder(self):
        for name in ("../photos/x.txt", "..%5Cphotos%5Cx.txt", "a/../b.txt"):
            status, body = self.post("/?share=" + urllib.parse.quote(name),
                                     b"data")
            self.assertEqual(status, 400, name)
            self.assertIn("invalid file name", body.decode("utf-8"))
        # and nothing landed anywhere else either
        self.assertFalse(os.path.isfile(os.path.join(self.root, "photos",
                                                     "x.txt")))
        self.assertFalse(os.path.isfile(os.path.join(self.uploads, "a")))


class MethodTests(ServerCase):
    def setUp(self):
        super().setUp()
        self.share("photos")

    def test_the_home_page_answers_a_head(self):
        status, body = self.head("/")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"")

    def test_a_file_answers_a_head(self):
        status, _ = self.head("/photos/note.txt?raw=1")
        self.assertEqual(status, 200)

    def test_a_folder_answers_a_head(self):
        status, _ = self.head("/photos/")
        self.assertEqual(status, 200)

    def test_a_missing_file_answers_a_head(self):
        status, _ = self.head("/photos/gone.txt?raw=1")
        self.assertEqual(status, 404)

    def test_a_head_of_something_forbidden(self):
        status, _ = self.head("/photos/../serve.py?raw=1")
        self.assertEqual(status, 403)


if __name__ == "__main__":
    unittest.main(verbosity=2)
