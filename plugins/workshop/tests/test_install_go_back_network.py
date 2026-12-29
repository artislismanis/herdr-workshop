import isolation  # noqa: F401
import json
import socket
import sys
import threading
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_install_go_back import GoingBack  # noqa: E402
from workshop.sources import JiraSource, jira_open  # noqa: E402

OK = b"HTTP/1.1 200 OK\r\n"
BROKEN = {
    "BadStatusLine": b"nonsense\r\n\r\n",
    "IncompleteRead": OK + b"Content-Length: 5000\r\n\r\n{",
    "LineTooLong": OK + b"X: " + b"a" * 70000 + b"\r\n\r\n",
    "UnicodeDecodeError": OK + b'\r\n{"key": "\xc3',
}


def loaded(url):
    return json.loads(jira_open(urllib.request.Request(url), 10))


def jira(url):
    return JiraSource("repo", "ai", [], {"base_url": url, "email": "a@b", "token": "t", "project": "DE"})


def answered(reply, read):
    """What `read` makes of `reply` from a server on this machine."""
    with socket.create_server(("127.0.0.1", 0)) as server:

        def answer():
            conn, _ = server.accept()
            with conn:
                conn.recv(65536)
                conn.sendall(reply)
                conn.shutdown(socket.SHUT_WR)
                conn.recv(65536)  # until the reader hangs up, as closing sooner can drop the reply

        sending = threading.Thread(target=answer, daemon=True)
        sending.start()
        try:
            return read(f"http://127.0.0.1:{server.getsockname()[1]}/")
        finally:
            sending.join(10)


def error_of(reply, read=loaded):
    try:
        answered(reply, read)
    except Exception as broke:
        return broke
    raise AssertionError("the reply was read as good")


class Network(GoingBack):
    def test_a_reply_the_network_broke_never_counts(self):
        bad = self.by_tick()
        for name, reply in BROKEN.items():
            with self.subTest(name):
                error = error_of(reply)
                self.assertEqual(type(error).__name__, name)
                self.crashed_twice(error=error)
                self.assertEqual((self.head(self.clone), self.told()), (bad, []))

    def test_a_jira_reply_cut_in_its_headers_never_counts(self):
        bad = self.by_tick()
        for name, read in {"read": lambda url: jira(url).ready(), "create": lambda url: jira(url).create("Title", "Body")}.items():
            with self.subTest(name):
                error = error_of(OK + b"Content-Le", read)
                self.crashed_twice(error=error)
                self.assertEqual((self.head(self.clone), self.told()), (bad, []))
                self.assertIn("Jira sent an empty reply", str(error))

    def test_a_write_that_jira_answers_with_no_body_is_good(self):
        self.assertIsNone(answered(b"HTTP/1.1 204 No Content\r\n\r\n", lambda url: jira(url).tag("DE-1", "ai")))
        self.assertIsNone(answered(b"HTTP/1.1 201 Created\r\nContent-Length: 0\r\n\r\n", lambda url: jira(url).link_part("DE-1", "DE-2", "DE-3", [])))


if __name__ == "__main__":
    unittest.main()
