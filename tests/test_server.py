"""Starting the web app again right after it stopped, as `docker restart` does."""
import socket
import threading
from http.server import BaseHTTPRequestHandler

import pytest

from coach_mike.web import Server


class Hello(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"hello")

    def log_message(self, *args):
        pass


def visit(port):
    with socket.create_connection(("127.0.0.1", port), timeout=5) as c:
        c.sendall(b"GET / HTTP/1.0\r\n\r\n")
        got = b""
        while part := c.recv(1000):  # until the server hangs up: its side of the connection then lingers
            got += part
    assert got.endswith(b"hello")


def test_starts_again_right_after_a_restart_but_never_twice():
    port = 0
    for _ in range(3):
        httpd = Server(("127.0.0.1", port), Hello)
        port = httpd.server_address[1]
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            visit(port)
            with pytest.raises(OSError):
                Server(("127.0.0.1", port), Hello)
        finally:
            httpd.shutdown()
            httpd.server_close()
