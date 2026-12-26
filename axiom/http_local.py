"""Servidores HTTP locales de AXIOM (panel, webhooks de las rutinas): solo 127.0.0.1 y con el puerto en EXCLUSIVA.
http.server pone SO_REUSEADDR, y en Windows eso deja «arrancar» sobre un puerto que ya usa otro programa: las
peticiones le llegaban a él (visto 2026-10-29: wslrelay de WSL escuchaba en 8766 y 8767 y el panel respondía 404)."""
import socket
from http.server import ThreadingHTTPServer


class ServidorLocal(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self) -> None:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):  # Windows: nadie más puede compartir el puerto
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()
