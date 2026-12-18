"""Local web server: the page of the application and its JSON interface.

Listens only on 127.0.0.1. Every request to /api/ must carry the token written into the page, and
the Host header must be the local address – a page from the internet cannot read or change files.
"""
from __future__ import annotations

import json
import mimetypes
import os
import posixpath
import secrets
import string
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import __released__, __version__, changes, checks, gittools, history, settings
from .project import Project, ProjectError

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
EXAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "examples", "obchod")
MAX_BODY = 8_000_000


class App:
    def __init__(self):
        self.project = None
        self.token = secrets.token_urlsafe(18)
        self.lock = threading.RLock()
        self.server = None

    def open(self, path: str) -> Project:
        project = Project(path)
        with self.lock:
            previous, self.project = self.project, project
        if previous is not None:
            previous.assist.tests_cancel()
        settings.remember(project.root)
        project.assist.warm()
        return project

    def close(self) -> None:
        """Stops what the application started for the project (a run of tests)."""
        project = self.project
        if project is not None:
            try:
                project.assist.tests_cancel()
            except Exception:      # noqa: BLE001 - the application is ending
                pass

    def need_project(self) -> Project:
        if self.project is None:
            raise ProjectError("Není otevřený žádný projekt.")
        return self.project

    # --- answers of the interface (each returns data for JSON)

    def state(self) -> dict:
        project = self.project
        return {"version": __version__, "released": __released__,
                "project": {"root": project.root, "name": project.name} if project else None,
                "recent": [{"path": path, "name": os.path.basename(path.rstrip("/\\")) or path}
                           for path in settings.recent()],
                "example": EXAMPLE if os.path.isdir(EXAMPLE) else "", "git": gittools.available()}

    def dirs(self, path: str) -> dict:
        path = os.path.abspath(os.path.expanduser(path or "~"))
        if not os.path.isdir(path):
            path = os.path.expanduser("~")
        folders = []
        try:
            for name in sorted(os.listdir(path), key=str.lower):
                full = os.path.join(path, name)
                if name.startswith((".", "$")) or not os.path.isdir(full):
                    continue
                folders.append({"name": name, "path": full, "repo": os.path.exists(os.path.join(full, ".git"))})
        except OSError:
            pass
        parent = os.path.dirname(path)
        roots = []
        if os.name == "nt":
            roots = [f"{letter}:\\" for letter in string.ascii_uppercase if os.path.exists(f"{letter}:\\")]
        return {"path": path, "parent": parent if parent != path else "", "dirs": folders, "roots": roots,
                "repo": os.path.exists(os.path.join(path, ".git")), "home": os.path.expanduser("~")}

    def get(self, route: str, query: dict):
        if route == "state":
            return self.state()
        if route == "dirs":
            return self.dirs(query.get("path", ""))
        project = self.need_project()
        if route == "graph":
            return project.graph()
        if route == "source":
            return project.source(query.get("path", ""))
        if route == "search":
            return project.assist.search(query.get("q", "")[:200])
        if route == "tests/state":
            return project.assist.tests_state()
        if route == "tests/related":
            return project.assist.tests_related(query.get("id", ""))
        if route == "git/incoming":
            return gittools.incoming(project.root)
        if route == "history":
            return {"entries": history.listing(project.root, query.get("path", ""))[:100]}
        if route == "history/diff":
            identifier = query.get("id", "")
            return {"entry": history.find(project.root, identifier),
                    "rows": changes.pair_rows(history.diff_lines(history.content(project.root, identifier, "before"),
                                                                 history.content(project.root, identifier, "after")))}
        if route == "git/status":
            return gittools.status(project.root)
        if route == "git/diff":
            project.absolute(query.get("path", ""))
            return {"rows": changes.pair_rows(gittools.diff(project.root, query.get("path", "")))}
        raise LookupError(route)

    def post(self, route: str, body: dict):
        if route == "open":
            return {"graph": self.open(str(body.get("path", ""))).graph(), "state": self.state()}
        if route == "quit":
            self.close()
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return {"ok": True}
        project = self.need_project()
        if route == "check":
            path = str(body.get("path", ""))
            project.absolute(path)
            return {"problems": checks.check(path, str(body.get("text", "")))}
        part = (str(body.get("path", "")), int(body.get("start") or 1), int(body.get("end") or 0))
        assist = project.assist
        if route == "save":
            also = body.get("also") if isinstance(body.get("also"), list) else []
            result = project.save(*part, str(body.get("text", "")), str(body.get("digest", "")),
                                  bool(body.get("force")), str(body.get("label", ""))[:200], also[:500])
            if result.get("ok"):
                result["graph"] = project.graph()
                assist.adopt_baseline()
            return result
        if route == "assess":
            return assist.assess(*part, str(body.get("text", "")))
        if route == "values":
            return assist.values(*part, str(body["text"]) if "text" in body else None)
        if route == "explain":
            if "text" in body:
                return assist.explain(part[0], int(body.get("line") or 1), part[1], part[2], str(body["text"]))
            return assist.explain(part[0], int(body.get("line") or 1))
        if route == "item/add":
            key = body.get("key")
            return assist.add_item(*part, str(body.get("text", "")), int(body.get("line") or 0),
                                   str(body.get("value", ""))[:2000], None if key is None else str(key)[:500])
        if route == "brief":
            edit = body if "text" in body and "start" in body else None
            return assist.brief(str(body.get("id", "")), int(body.get("line") or 0), str(body.get("wish", ""))[:4000],
                                str(body.get("sentence", ""))[:600], edit)
        if route == "tests/start":
            return assist.tests_start(str(body.get("scope", "all")), str(body.get("id", "")))
        if route == "tests/cancel":
            return assist.tests_cancel()
        if route == "create/file":
            path = project.create_file(str(body.get("folder", "")), str(body.get("name", ""))[:120],
                                       str(body.get("description", ""))[:300])
            return {"ok": True, "id": path, "graph": project.graph()}
        if route == "create/part":
            result = project.add_part(str(body.get("path", "")), str(body.get("kind", "")), str(body.get("name", ""))[:80],
                                      str(body.get("description", ""))[:300])
            if result.get("ok"):
                result["graph"] = project.graph()
                assist.adopt_baseline()
            return result
        if route == "note":
            project.set_note(str(body.get("id", "")), str(body.get("text", ""))[:2000])
            return {"graph": project.graph()}
        if route == "history/restore":
            path = project.restore(str(body.get("id", "")))
            return {"path": path, "graph": project.graph()}
        if route == "git/revert":
            path = str(body.get("path", ""))
            project.absolute(path)
            gittools.revert(project.root, path)
            return {"graph": project.graph(), "status": gittools.status(project.root)}
        if route == "git/send":
            message = gittools.send(project.root, str(body.get("message", "")))
            # a send joins what colleagues sent meanwhile, so files on disk may have changed
            return {"message": message, "graph": project.graph(), "status": gittools.status(project.root)}
        if route == "git/pull":
            message = gittools.pull(project.root)
            return {"message": message, "graph": project.graph(), "status": gittools.status(project.root)}
        raise LookupError(route)


class Handler(BaseHTTPRequestHandler):
    app: App = None
    server_version = "MapaKodu"
    protocol_version = "HTTP/1.1"

    def log_message(self, *args) -> None:   # quiet console
        pass

    def local_host(self) -> bool:
        host = (self.headers.get("Host") or "").lower()
        port = self.server.server_address[1]
        return host in (f"127.0.0.1:{port}", f"localhost:{port}")

    def reply(self, status: int, data: bytes, kind: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def json(self, status: int, data) -> None:
        self.reply(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def api(self, method: str, route: str, query: dict) -> None:
        if self.headers.get("X-Mapa-Token") != self.app.token:
            self.json(403, {"error": "Stránku je potřeba načíst znovu (neplatný přístupový kód)."})
            return
        try:
            if method == "GET":
                self.json(200, self.app.get(route, query))
                return
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                self.json(413, {"error": "Požadavek je příliš velký."})
                return
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            self.json(200, self.app.post(route, body if isinstance(body, dict) else {}))
        except (ProjectError, gittools.GitError) as error:
            self.json(400, {"error": str(error)})
        except LookupError:
            self.json(404, {"error": "Neznámý požadavek."})
        except (ValueError, OSError) as error:
            self.json(400, {"error": f"Požadavek se nepodařilo provést: {error}"})
        except Exception as error:   # the server must survive any failure of one request
            traceback.print_exc()
            self.json(500, {"error": f"Neočekávaná chyba: {type(error).__name__}: {error}"})

    def static(self, path: str) -> None:
        name = posixpath.normpath(path).lstrip("/") or "index.html"
        full = os.path.realpath(os.path.join(WEB, *name.split("/")))
        if os.path.commonpath([full, WEB]) != WEB or not os.path.isfile(full):
            self.reply(404, b"Not found", "text/plain; charset=utf-8")
            return
        with open(full, "rb") as handle:
            data = handle.read()
        if name == "index.html":
            data = data.replace(b"__TOKEN__", self.app.token.encode("ascii"))
        kind = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if kind.startswith("text/") or kind in ("application/javascript", "image/svg+xml"):
            kind += "; charset=utf-8"
        self.reply(200, data, kind)

    def handle_request(self, method: str) -> None:
        try:
            self.answer(method)
        except (BrokenPipeError, ConnectionResetError):
            pass      # the page stopped waiting for the answer (closed, or a newer question replaced this one)

    def answer(self, method: str) -> None:
        if not self.local_host():
            self.reply(403, b"Forbidden", "text/plain; charset=utf-8")
            return
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/"):
            query = {key: values[0] for key, values in parse_qs(parsed.query, keep_blank_values=True).items()}
            self.api(method, parsed.path[5:].strip("/"), query)
        elif method == "GET":
            self.static(parsed.path)
        else:
            self.reply(405, b"Method not allowed", "text/plain; charset=utf-8")

    def do_GET(self) -> None:    # noqa: N802 (name given by http.server)
        self.handle_request("GET")

    def do_POST(self) -> None:   # noqa: N802
        self.handle_request("POST")


mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")


def make_server(app: App, port: int = 0) -> ThreadingHTTPServer:
    handler = type("BoundHandler", (Handler,), {"app": app})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    server.daemon_threads = True
    app.server = server
    return server
