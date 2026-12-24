"""Verifica login e chiamate dati contro un finto portale locale che imita
il form ASP.NET di StartWeb e gli endpoint rpc/*.aspx."""
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

FIX = Path(__file__).parent / "fixtures" / "dic_oggi"
ROOT = Path(__file__).resolve().parents[1]
LOGIN_HTML = """<html><body><form method="post" action="./Login.aspx?ReturnUrl=%2fstartweb" id="formLogin">
<input type="hidden" name="__EVENTTARGET" id="__EVENTTARGET" value="" />
<input type="hidden" name="__VIEWSTATE" id="__VIEWSTATE" value="VS123" />
<input type="hidden" name="__EVENTVALIDATION" id="__EVENTVALIDATION" value="EV456" />
<input name="tbUsername" type="text" id="tbUsername" /><input name="tbPassword" type="password" id="tbPassword" />
<span id="lblErrore">{ERR}</span></form></body></html>"""
visti = []


class Finto(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _invia(self, codice, corpo, tipo="text/html", extra=None):
        b = corpo.encode()
        self.send_response(codice)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(b)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path.lower() == "/startweb/login.aspx":
            return self._invia(200, LOGIN_HTML.replace("{ERR}", ""))
        if u.path.lower() == "/startweb/default.aspx":
            return self._invia(200, "<html>home</html>")
        if u.path == "/startweb/rpc/MieRichieste.aspx":
            return self._rpc(u, None)
        self._invia(404, "no")

    def do_POST(self):
        u = urlparse(self.path)
        corpo = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
        if u.path.lower() == "/startweb/login.aspx":
            f = parse_qs(corpo)
            ok = (f.get("__VIEWSTATE") == ["VS123"] and f.get("__EVENTTARGET") == ["btnLogin"]
                  and f.get("tbUsername") == ["mario"] and f.get("tbPassword") == ["segreta"])
            if not ok:
                return self._invia(200, LOGIN_HTML.replace("{ERR}", "Utente o password errati"))
            return self._invia(302, "", extra={"Location": "/startweb/default.aspx",
                                               "Set-Cookie": "ASPXAUTH=ok; Path=/"})
        return self._rpc(u, corpo)

    def _rpc(self, u, corpo):
        if "ASPXAUTH=ok" not in (self.headers.get("Cookie") or ""):
            return self._invia(401, "")
        q = parse_qs(u.query)
        metodo = q["PageMethod"][0]
        visti.append((metodo, q, corpo, self.headers.get("X-Requested-With")))
        nome = {"ConsultaCartellino": "cartellino", "ConsultaRichiesteConDettaglio": "richieste",
                "ConsultaVociGeneriche": "voci", "ConsultaResidui": "residui"}[metodo]
        cartella = FIX
        if metodo == "ConsultaCartellino" and json.loads(corpo)["_dtdatainizio"].startswith("202611"):
            cartella = FIX.parent / "nov"
        self._invia(200, (cartella / f"{nome}.json").read_text(encoding="utf-8"), "application/json")


def avvia():
    srv = HTTPServer(("127.0.0.1", 0), Finto)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_login_e_download(tmp_path):
    srv = avvia()
    env = dict(os.environ, STARTWEB_BASE=f"http://127.0.0.1:{srv.server_port}", STARTWEB_DIR=str(tmp_path),
               STARTWEB_PASSWORD="segreta")
    cmd = [sys.executable, str(ROOT / "startweb_check.py"), "--utente", "mario", "--iddip", "12345",
           "--mese", "2026-12", "--oggi", "2026-12-14", "--no-apri"]
    p = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 1, p.stderr          # 1 = trovati errori (il 7/12)
    assert "Teoriche 56:30" in p.stdout
    metodi = {m for m, *_ in visti}
    assert metodi == {"ConsultaCartellino", "ConsultaRichiesteConDettaglio", "ConsultaVociGeneriche",
                      "ConsultaResidui"}
    cart = next(v for v in visti if v[0] == "ConsultaCartellino")
    corpo = json.loads(cart[2])
    assert cart[1]["iddip"] == ["12345"] and cart[3] == "XMLHttpRequest"
    assert corpo["_dtdatainizio"] == "20261201000000" and corpo["_dtdatafine"] == "20261231000000"
    rich = next(v for v in visti if v[0] == "ConsultaRichiesteConDettaglio")
    assert rich[1]["datainizio"] == ["20260101000000"] and rich[1]["datafine"] == ["20261231000000"]
    # archivio e report
    assert (tmp_path / "cartellino_2026-12.html").exists()
    run = list((tmp_path / "archivio" / "2026-12").iterdir())
    assert len(run) == 1 and (run[0] / "giorni.json").exists() and (run[0] / "cartellino.json").exists()
    assert json.loads((tmp_path / "config.json").read_text())["iddip"] == 12345

    # seconda esecuzione: nessuna modifica rispetto alla prima
    p2 = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60)
    assert "Cambiato dall'ultima esecuzione" not in p2.stdout
    assert len(list((tmp_path / "archivio" / "2026-12").iterdir())) == 2

    # password sbagliata -> messaggio del portale, codice 2
    env["STARTWEB_PASSWORD"] = "sbagliata"
    p3 = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60)
    assert p3.returncode == 2 and "Utente o password errati" in p3.stderr
    srv.shutdown()


def test_rendiconta_scarica_e_usa_la_cache(tmp_path):
    visti.clear()
    srv = avvia()
    (tmp_path / "config.json").write_text(json.dumps({"utente": "mario", "iddip": 12345}))
    (tmp_path / "profilo.yaml").write_text((ROOT / "profilo.esempio.yaml").read_text(encoding="utf-8"))
    env = dict(os.environ, STARTWEB_BASE=f"http://127.0.0.1:{srv.server_port}", STARTWEB_DIR=str(tmp_path),
               STARTWEB_PASSWORD="segreta")
    cmd = [sys.executable, str(ROOT / "startweb_check.py"), "rendiconta", "--dal", "2026-11-01",
           "--al", "2026-12-31", "--oggi", "2026-12-14", "--no-apri"]
    p = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    assert "Totale: SSSA 206:44" in p.stdout
    mesi = [json.loads(c)["_dtdatainizio"][:6] for m, _, c, _ in visti if m == "ConsultaCartellino"]
    assert mesi == ["202611", "202612"]
    assert (tmp_path / "cache" / "cartellino_2026-11.json").exists()

    # seconda esecuzione: novembre è chiuso e viene dalla cache, dicembre si riscarica
    visti.clear()
    p = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0
    mesi = [json.loads(c)["_dtdatainizio"][:6] for m, _, c, _ in visti if m == "ConsultaCartellino"]
    assert mesi == ["202612"]

    # con --aggiorna si riscarica tutto
    visti.clear()
    subprocess.run(cmd + ["--aggiorna"], env=env, capture_output=True, text=True, timeout=60)
    assert len([m for m, *_ in visti if m == "ConsultaCartellino"]) == 2
    srv.shutdown()
