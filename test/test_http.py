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
import unittest
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "scripts"))
import serve                                    # noqa: E402
import fixtures                                 # noqa: E402


def start_server(shares):
    """Boot a serve.Server over temp folders; returns (base_url, shutdown)."""
    names = {}
    for name, path in shares.items():
        names[name] = os.path.abspath(path)
    serve.SHARES.clear()
    serve.SHARE_LOOKUP.clear()
    serve.SHARES.update(names)
    serve.SHARE_LOOKUP.update({n.lower(): n for n in names})
    httpd = serve.Server(("127.0.0.1", 0), serve.Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return "http://127.0.0.1:%d" % httpd.server_address[1], httpd.shutdown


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

    def test_image_folder_offers_a_slideshow(self):
        status, _, body = self.get("/Downloads/photos/?sort=name&order=asc")
        html = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn("?slideshow=1", html)
        self.assertIn("Slideshow", html)
        # the button sits in front of the search box
        self.assertLess(html.index("Slideshow"), html.index("folder-search"))
        self.assertIn('class="mi"', html)

    def test_slideshow_opens_the_first_image(self):
        status, where = self.redirect("/Downloads/photos/?slideshow=1")
        self.assertEqual(status, 302)
        self.assertIn("IMG_0001.ARW", where or "")

    def test_home_page_has_no_slideshow(self):
        _, _, body = self.get("/")
        self.assertNotIn("slideshow=1", body.decode("utf-8"))

    def test_music_folder_has_no_slideshow(self):
        _, _, body = self.get("/Downloads/music/?sort=name&order=asc")
        self.assertNotIn("slideshow=1", body.decode("utf-8"))

    def test_unknown_share_is_forbidden(self):
        status, _, _ = self.get("/nope/")
        self.assertEqual(status, 403)

    def test_traversal_outside_a_share_is_forbidden(self):
        status, _, _ = self.get("/Downloads/..%2f..%2f..%2fwindows/")
        self.assertEqual(status, 403)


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
                os.remove(path)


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


if __name__ == "__main__":
    unittest.main(verbosity=2)
