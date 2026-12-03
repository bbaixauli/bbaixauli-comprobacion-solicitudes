"""LLM simulado para la prueba con Compose: siempre responde «DNI» con un nombre."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Manejador(BaseHTTPRequestHandler):
    def do_POST(self):
        cuerpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        formato = cuerpo.get("response_format")
        propiedades = formato["json_schema"]["schema"]["properties"] if formato else {}
        if not formato:
            visto = "AYUDA" if "Título: AYUDA" in cuerpo["messages"][1]["content"] else "nada"
            r = f"Informe con {visto}"
        elif "tipo" in propiedades:
            r = {"tipo": propiedades["tipo"]["enum"][0], "confianza": "alta", "motivo": "Prueba",
                 "varios_documentos": False}  # fmt: skip
        else:
            r = {"titulo": {"valor": "AYUDA", "pagina": 1, "cita": "SOLICITUD DE AYUDA"}}
        mensaje = {"role": "assistant", "content": r if isinstance(r, str) else json.dumps(r)}
        datos = json.dumps(
            {"id": "1", "object": "chat.completion", "created": 1, "model": "m",
             "choices": [{"index": 0, "finish_reason": "stop", "message": mensaje}]}
        ).encode()  # fmt: skip
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(datos)))
        self.end_headers()
        self.wfile.write(datos)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 9000), Manejador).serve_forever()  # noqa: S104
