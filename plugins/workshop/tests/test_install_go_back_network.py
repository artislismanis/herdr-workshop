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
from workshop.sources import jira_open  # noqa: E402

OK = b"HTTP/1.1 200 OK\r\n"
BROKEN = {
    "BadStatusLine": b"nonsense\r\n\r\n",
    "IncompleteRead": OK + b"Content-Length: 5000\r\n\r\n{",
    "LineTooLong": OK + b"X: " + b"a" * 70000 + b"\r\n\r\n",
    "UnicodeDecodeError": OK + b'\r\n{"key": "\xc3',
}


def error_of(reply):
    """What reading `reply` from a server on this machine raises."""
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
            json.loads(jira_open(urllib.request.Request(f"http://127.0.0.1:{server.getsockname()[1]}/"), 10))
        except Exception as broke:
            return broke
        finally:
            sending.join(10)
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


if __name__ == "__main__":
    unittest.main()
