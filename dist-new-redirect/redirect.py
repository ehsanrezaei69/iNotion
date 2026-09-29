"""Redirect leftover /new traffic; still serve fonts that nginx sends here."""
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

FONT_DIR = Path("/fonts")
FONT_PREFIXES = ("/static/fonts/", "/fonts/")


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        path = unquote(urlparse(self.path).path)
        if any(path.startswith(p) for p in FONT_PREFIXES):
            name = Path(path).name
            if not name or name != Path(name).name or ".." in name:
                self.send_error(400)
                return
            fp = FONT_DIR / name
            if not fp.is_file():
                self.send_error(404)
                return
            data = fp.read_bytes()
            ctype = "font/woff2" if name.endswith(".woff2") else "application/octet-stream"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(data)
            return
        self.send_response(301)
        self.send_header("Location", "/")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    do_HEAD = do_GET

    def log_message(self, format: str, *args: object) -> None:  # noqa: A003
        return


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", 8765), Handler).serve_forever()
