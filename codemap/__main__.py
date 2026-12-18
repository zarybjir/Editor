"""Start: `python -m codemap [project folder]` opens the application in a window of its own."""
from __future__ import annotations

import argparse
import sys
import threading
import time
import webbrowser

from . import __version__, settings, window
from .project import ProjectError
from .server import App, make_server

DEFAULT_PORT = 8765
# A window that ends sooner was only handed over to a browser that already runs: it is not "closed".
MIN_WINDOW_SECONDS = 4


def follow_window(process, server) -> None:
    """Ends the application when its window is closed."""
    started = time.monotonic()
    process.wait()
    if time.monotonic() - started >= MIN_WINDOW_SECONDS:
        server.shutdown()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="codemap", description="Mapa kódu – mapa projektu s editorem.")
    parser.add_argument("folder", nargs="?", help="složka projektu (bez ní se nabídne poslední projekt)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="port místního serveru")
    parser.add_argument("--browser", action="store_true", help="otevřít jako kartu ve výchozím prohlížeči")
    parser.add_argument("--no-browser", action="store_true", help="neotvírat okno ani prohlížeč")
    args = parser.parse_args(argv)

    app = App()
    folder = args.folder or next(iter(settings.recent()), "")
    if folder:
        try:
            app.open(folder)
        except ProjectError as error:
            print(error)
    try:
        server = make_server(app, args.port)
    except OSError:
        server = make_server(app, 0)       # the usual port is taken (another window of the application)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Mapa kódu {__version__}")
    print(f"Aplikace běží na adrese {url}")
    process = None
    if not args.no_browser and not args.browser:
        process = window.open_window(url)
    if process is not None:
        print("Aplikace je otevřená ve vlastním okně. Zavřením okna se ukončí.")
        threading.Thread(target=follow_window, args=(process, server), daemon=True).start()
    else:
        print("Toto okno nechte otevřené. Aplikace se ukončí tlačítkem Ukončit na stránce nebo zavřením tohoto okna.")
        if not args.no_browser:
            webbrowser.open(url)
    sys.stdout.flush()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.close()
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
