import threading, unittest, urllib.request, urllib.error
from http.server import ThreadingHTTPServer
from app import Handler


class AppTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def test_health(self):
        self.assertEqual(urllib.request.urlopen(self.base + "/healthz").read(), b"ok\n")

    def test_home(self):
        self.assertIn(b"It is live.", urllib.request.urlopen(self.base + "/").read())

    def test_unknown_is_404(self):
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(self.base + "/nope")
        self.assertEqual(e.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
