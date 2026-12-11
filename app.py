"""Local review UI and JSON API for the SOP Impact Analyzer."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit

import relate

from graph import BASE, ID_FORMAT, SEED, Graph, InputError, seed_store

ASSETS = {
    "/": ("index.html", "text/html"),
    "/styles.css": ("styles.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
}
DEFAULT_STORE = BASE / "runtime" / "northbank.rl"


class Handler(BaseHTTPRequestHandler):
    def respond(self, status, data, mime):
        self.send_response(status)
        self.send_header("Content-Type", f"{mime}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(data)

    def json(self, status, payload):
        self.respond(status, json.dumps(payload, ensure_ascii=False).encode(), "application/json")

    def missing(self):
        self.json(404, {"error": "Page or endpoint not found."})

    def do_GET(self):
        path = urlsplit(self.path).path
        target = ASSETS.get(path)
        if target:
            name, mime = target
            self.respond(200, (BASE / "web" / name).read_bytes(), mime)
            return
        segments = path.strip("/").split("/")
        try:
            if path == "/api/catalog":
                self.json(200, self.server.graph.catalog())
            elif len(segments) == 3 and segments[:2] == ["api", "revisions"] and ID_FORMAT.fullmatch(segments[2]):
                self.json(200, self.server.graph.analyze(segments[2]))
            else:
                self.missing()
        except InputError as error:
            self.json(404, {"error": str(error)})
        except relate.Error as error:
            self.log_error("Relate query failed: %s", error)
            self.json(500, {"error": "The graph store could not complete the query."})

    def do_POST(self):
        path = urlsplit(self.path).path
        segments = path.strip("/").split("/")
        origin = self.headers.get("Origin")
        expected = f"http://{self.headers.get('Host')}"
        if (origin and origin != expected) or self.headers.get("Sec-Fetch-Site") == "cross-site":
            self.json(403, {"error": "Open the app directly to modify its local store."})
            return
        if self.headers.get_content_type() != "application/json":
            self.json(415, {"error": "Send JSON."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= 8192:
                self.json(413, {"error": "Request body must be between 1 and 8192 bytes."})
                return
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise InputError("Send a JSON object.")
            if path == "/api/drafts":
                self.json(200, self.server.graph.draft(payload))
            elif (len(segments) == 4 and segments[:2] == ["api", "revisions"]
                  and ID_FORMAT.fullmatch(segments[2]) and segments[3] == "reviews"):
                self.json(200, self.server.graph.review(segments[2], payload))
            else:
                self.missing()
        except (ValueError, UnicodeError) as error:
            message = str(error) if isinstance(error, InputError) else "Invalid JSON request."
            self.json(400, {"error": message})
        except relate.Error as error:
            self.log_error("Relate write failed: %s", error)
            self.json(500, {"error": "The graph store could not save the change."})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, default=DEFAULT_STORE,
                        help="path to a writable .rl file for this instance")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--inspect", metavar="REVISION", help="print the revision report and exit")
    parser.add_argument("--seed-only", action="store_true", help="build a new store and exit")
    parser.add_argument("--manifest", type=Path, default=SEED, help="seed manifest for --seed-only")
    args = parser.parse_args()
    if args.store.suffix != ".rl":
        parser.error("--store requires a .rl file path")
    try:
        if args.seed_only:
            seed_store(args.store, args.manifest)
            print(f"Wrote {args.store}")
            return
        graph = Graph(args.store)
        graph.prepare()
        if args.inspect:
            print(json.dumps(graph.analyze(args.inspect), indent=2, ensure_ascii=False))
            return
        with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
            server.graph = graph
            print(f"SOP Impact Analyzer · http://127.0.0.1:{server.server_port}", flush=True)
            print(f"Embedded Relate store · {args.store}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return
    except (InputError, relate.Error, OSError) as error:
        print(error, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
