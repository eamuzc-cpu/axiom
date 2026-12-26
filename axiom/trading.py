"""La app de trading del usuario (centro de control FastAPI que corre en WSL, http://127.0.0.1:8765), leída por AXIOM:
lo nuevo de sus fuentes (compras de congresistas, insiders de la SEC, fondos 13F, Alpha Vantage, radar técnico), las
ideas candidatas que siguen vigentes, los setups en zona de entrada, la lista de vigilancia, los agentes y el fondo.

SOLO LECTURA: únicamente pide GET. Aprobar ideas, operar, cambiar ajustes o lanzar escaneos se hace en la app.
Cada fuente va con su historial MEDIDO por la propia app (/api/intel/outcomes: acierto y R medio de sus ideas cerradas),
para que una fuente que pierde (las de noticias) no se presente como oportunidad. Una idea cuyo plan ya tocó el stop o el
objetivo no se ofrece aunque la app la siga marcando «pendiente». Lo usa el servidor MCP (servidores_mcp/trading.py)."""
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from axiom import graficos
from axiom.graficos import num, precio

URL = "http://127.0.0.1:8765"
NOMBRES = {"house_ptr": "Congresistas de EE. UU.", "sec_form4": "Insiders (SEC Form 4)",
           "sec_13f": "Grandes fondos (SEC 13F)", "alphavantage": "Alpha Vantage", "tecnico": "Radar técnico",
           "senales": "Señales", "news_rss": "Noticias RSS", "news_finbert": "Noticias (FinBERT)", "finnhub": "Finnhub",
           "telegram:whale_alert_io": "Whale Alert", "telegram": "Telegram", "whale_alert_api": "Whale Alert (API)"}
NOTICIAS = {"news_rss", "news_finbert", "finnhub"}  # titulares: contexto, no entradas (así lo mide la app)
CERRADAS_MIN = 20  # ideas cerradas para que el historial de una fuente cuente
CERRADA = {"stop", "objetivo", "tiempo"}  # intel/outcomes.py: el plan ya terminó
VEREDICTO = {"candidata": "candidata", "observacion": "observación", "rechazada": "rechazada"}
CACHE_S = 60


class NoDisponible(RuntimeError):
    """La app de trading está apagada o no responde."""


def pct(x, dec: int = 1) -> str:
    return "—" if x is None else f"{'+' if x > 0 else ''}{num(x, dec)} %"


def erre(x) -> str:
    return f"{'+' if x > 0 else ''}{num(x, 2)}R"


def _fecha(iso: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(iso).astimezone() if iso else None
    except ValueError:
        return None


def hora(iso: str | None) -> str:
    d = _fecha(iso)
    return d.strftime("%d/%m %H:%M") if d else "—"


class AppTrading:
    def __init__(self, url: str = URL, get=None, carpeta: Path | None = None, reloj=time.time):
        self.url = url.rstrip("/")
        self._get = get or self._http
        self._reloj = reloj
        self._cache: dict[str, tuple[float, object]] = {}
        self.carpeta = carpeta  # dónde quedan los gráficos (Documentos\AXIOM\Trading)

    # ---------- lectura ----------

    def _http(self, ruta: str):
        try:
            with urllib.request.urlopen(self.url + ruta, timeout=60) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            try:
                detalle = json.loads(e.read()).get("detail", "")
            except (ValueError, AttributeError):
                detalle = ""
            raise ValueError(f"la app respondió {e.code}{': ' + str(detalle) if detalle else ''}") from e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            raise NoDisponible(f"La app de trading no responde en {self.url}: ábrela (TradingAgent.bat) y vuelve a "
                               "pedírmelo.") from e

    def leer(self, ruta: str):
        """GET con caché corta: un resumen pide lo mismo varias veces y la app no se carga de más."""
        guardado = self._cache.get(ruta)
        if guardado and self._reloj() - guardado[0] < CACHE_S:
            return guardado[1]
        datos = self._get(ruta)
        self._cache[ruta] = (self._reloj(), datos)
        return datos

    def historial(self) -> dict[str, dict]:
        return {r["grp"]: r for r in self.leer("/api/intel/outcomes").get("by_source", [])}

    def resultado(self, idea_id: str) -> dict | None:
        """Lo que pasó con el plan de la idea (abierta, stop, objetivo…). None si la app no tiene precios ahora."""
        try:
            return self.leer(f"/api/intel/ideas/{idea_id}/chart").get("outcome")
        except ValueError:
            return None

    def _ahora(self) -> datetime:
        return datetime.fromtimestamp(self._reloj(), timezone.utc)

    # ---------- piezas de texto ----------

    @staticmethod
    def fiabilidad(h: dict | None) -> str:
        if not h or not h.get("closed"):
            return "sin ideas cerradas aún"
        texto = f"acierta {round(h['hit'] * 100)} %, {erre(h['avg_r'])} de media en {h['closed']} cerradas"
        return texto if h["closed"] >= CERRADAS_MIN else f"{texto} (aún pocas)"

    @staticmethod
    def rinde(h: dict | None) -> bool:
        return bool(h) and h.get("closed", 0) >= CERRADAS_MIN and (h.get("avg_r") or 0) > 0

    @staticmethod
    def linea_idea(i: dict) -> str:
        detalle = (i.get("detail") or "").strip().rstrip(".")
        detalle = f" · {detalle[:110]}" if detalle and i["source"] not in NOTICIAS else ""
        return (f"{i['symbol']}: {i['title'][:140]}{detalle} · {VEREDICTO.get(i.get('verdict'), 'sin validar')} "
                f"{round(i.get('score') or 0)}")

    @staticmethod
    def linea_plan(plan: dict | None) -> str:
        if not plan or not plan.get("entry"):
            return ""
        return f"entrada {precio(plan['entry'])} · stop {precio(plan.get('stop'))} · objetivo {precio(plan.get('target'))}"

    def vigentes(self, todas_las_fuentes: bool = False, limite: int = 6) -> list[tuple[dict, dict | None]]:
        """Candidatas pendientes cuyo plan no terminó, de las fuentes que ganan en el historial primero."""
        hist = self.historial()
        ideas = [i for i in self.leer("/api/intel/ideas")["ideas"]
                 if i.get("verdict") == "candidata" and i.get("status") == "pendiente"
                 and (todas_las_fuentes or self.rinde(hist.get(i["source"])))]
        ideas.sort(key=lambda i: (not self.rinde(hist.get(i["source"])), -(i.get("score") or 0)))
        elegidas = []
        for i in ideas:
            r = self.resultado(i["idea_id"])
            if r and r.get("result") in CERRADA:
                continue  # la app aún la lista, pero su plan ya tocó stop u objetivo
            elegidas.append((i, r))
            if len(elegidas) >= limite:
                break
        return elegidas

    def setups(self) -> list[dict]:
        """Setups técnicos en zona de entrada que pasan la revisión de riesgo de la app, del mejor EV al peor."""
        s = self.leer("/api/signals")
        buenos = [x for x in s.get("setups", []) if x.get("rr_ok") and (x.get("review") or {}).get("decision") == "pasa"]
        return sorted(buenos, key=lambda x: -(x.get("ev_r") or 0))

    def linea_setup(self, x: dict) -> str:
        vivo = (self.leer("/api/signals").get("live") or {}).get(x["setup"], {})
        en_vivo = f" · en vivo {vivo['wins']} de {vivo['n']} ganadas" if vivo.get("n") else ""
        return (f"{x['symbol']} {x.get('name', x['setup']).lower()} ({x.get('state', '')}) · entrada {precio(x['entry'])} · "
                f"stop {precio(x['stop'])} · objetivo {precio(x['target'])} ({num(x['rr'], 1)}R) · prob. "
                f"{round((x.get('p') or 0) * 100)} %, EV {erre(x.get('ev_r') or 0)} en {x.get('n_hist', 0)} casos{en_vivo}")

    # ---------- lo que piden las herramientas ----------

    def resumen_del_dia(self, horas: int = 24, con_graficos: bool = True) -> str:
        ahora = self._ahora()
        desde = ahora - timedelta(hours=horas)
        ideas = self.leer("/api/intel/ideas")
        hist = self.historial()
        fuentes = self.leer("/api/intel/sources")
        lineas = [f"📈 Novedades de tu app de trading · {ahora.astimezone():%d/%m %H:%M}",
                  f"(fuentes revisadas {hora((ideas.get('last_scan') or {}).get('ran_at'))} · señales "
                  f"{hora(self.leer('/api/signals').get('computed_at'))})"]

        # 1) lo nuevo por fuente, de la que más rinde a la que menos
        nuevas: dict[str, list[dict]] = {}
        for i in ideas["ideas"]:
            visto = _fecha(i.get("first_seen"))
            if visto and visto >= desde:
                nuevas.setdefault(i["source"], []).append(i)
        lineas.append(f"\n🆕 Lo nuevo en {horas} h, por fuente:")
        orden = sorted((f for f in nuevas if f not in NOTICIAS),
                       key=lambda f: -((hist.get(f) or {}).get("avg_r") or -9))
        for f in orden:
            grupo = sorted(nuevas[f], key=lambda i: -(i.get("score") or 0))
            lineas.append(f"• {NOMBRES.get(f, f)} ({self.fiabilidad(hist.get(f))}): {len(grupo)} nueva"
                          f"{'s' if len(grupo) != 1 else ''}")
            lineas += [f"   – {self.linea_idea(i)}" for i in grupo[:3]]
        titulares = sum(len(nuevas.get(f, [])) for f in NOTICIAS)
        if titulares:
            peores = [hist[f] for f in NOTICIAS if f in hist and hist[f].get("closed")]
            medida = (f": en tu historial aciertan {min(round(h['hit'] * 100) for h in peores)}-"
                      f"{max(round(h['hit'] * 100) for h in peores)} %") if peores else ""
            lineas.append(f"• Noticias (RSS, FinBERT, Finnhub): {titulares} titulares, como contexto y no como "
                          f"entrada{medida}.")
        if not orden and not titulares:
            lineas.append("• Nada nuevo en las fuentes.")
        for s in fuentes.get("sources", []):
            corrida = s.get("last_run") or {}
            if corrida.get("error") and s.get("ready"):
                ultima = max((i["first_seen"] for i in ideas["ideas"] if i["source"] == s["id"]), default=None)
                desde_cuando = f"sin ideas nuevas desde el {hora(ultima)[:5]}" if ultima else "sin ideas"
                falla = ("su API de noticias pasó a ser de pago (premium)" if "premium" in corrida["error"].lower()
                         else corrida["error"][:120])
                lineas.append(f"⚠️ {NOMBRES.get(s['id'], s['name'])}: {desde_cuando}; {falla}.")

        # 2) candidatas vigentes de fuentes que ganan
        vigentes = self.vigentes(limite=4)
        lineas.append("\n⭐ Candidatas vigentes de fuentes que ganan en tu historial:")
        if vigentes:
            for n, (i, r) in enumerate(vigentes, 1):
                estado = {"abierta": "ya entró, sigue abierta", "esperando": "esperando la entrada"}.get(
                    (r or {}).get("result"), "")
                plan = self.linea_plan((i.get("validation") or {}).get("plan"))
                lineas.append(f"{n}. {self.linea_idea(i)} · {NOMBRES.get(i['source'], i['source'])}"
                              f"{' · ' + estado if estado else ''}{' · ' + plan if plan else ''}")
        else:
            lineas.append("• Ninguna por ahora (las candidatas pendientes ya cerraron su plan o vienen de fuentes que "
                          "pierden).")

        # 3) setups técnicos
        setups = self.setups()
        positivos = [x for x in setups if (x.get("ev_r") or 0) > 0]  # «se ven bien» = valor esperado a favor
        lineas.append("\n🎯 Setups en zona de entrada con valor esperado a favor (pasan la revisión de riesgo):")
        lineas += [f"• {self.linea_setup(x)}" for x in positivos[:4]] or ["• Ninguno ahora."]
        if len(setups) > len(positivos):
            otros = ", ".join(x["symbol"] for x in setups if x not in positivos)
            lineas.append(f"   Con valor esperado en contra (no los cuento como oportunidad): {otros}")

        # 4) tu lista
        lista = self.leer("/api/watchlist")["symbols"]
        umbral = (self.leer("/api/overview").get("settings") or {}).get("watch_move_pct", 5.0)
        con_cambio = sorted((w for w in lista if w.get("change_pct") is not None), key=lambda w: -w["change_pct"])
        suben = [f"{w['symbol']} {pct(w['change_pct'])}" for w in con_cambio if w["change_pct"] > 0][:4]
        bajan = [f"{w['symbol']} {pct(w['change_pct'])}{' ⚠️' if w['change_pct'] <= -umbral else ''}"
                 for w in reversed(con_cambio) if w["change_pct"] < 0][:4]
        lineas.append(f"\n👀 Tu lista ({len(lista)}): suben {', '.join(suben) or 'ninguna'} · bajan "
                      f"{', '.join(bajan) or 'ninguna'}")
        en_lista = {w["symbol"] for w in lista}
        con_setup = [x["symbol"] for x in setups if x["symbol"] in en_lista]
        if con_setup:
            lineas.append(f"   Con setup hoy: {', '.join(dict.fromkeys(con_setup))}")

        # 5) agentes y fondo
        lineas.append(f"\n🤖 {self._linea_agentes()}")

        # 6) calendario
        eventos = [e for e in fuentes.get("calendar", []) if e.get("impact") == "High"
                   and ahora <= (_fecha(e.get("at")) or ahora - timedelta(1)) <= ahora + timedelta(hours=36)]
        if eventos:
            lineas.append("\n📅 Próximas 36 h, impacto alto: " + "; ".join(
                f"{hora(e['at'])} {e['currency']} {e['title']}" + (f" (prev. {e['forecast']})" if e.get("forecast") else "")
                for e in eventos[:5]))

        if con_graficos and self.carpeta:
            rutas = self.graficos_del_resumen(vigentes, positivos)
            if rutas:
                lineas.append("\nGráficos: " + "; ".join(str(r) for r in rutas))
        return "\n".join(lineas)

    def _linea_agentes(self) -> str:
        fondo = self.leer("/api/fund")
        agentes = self.leer("/api/agents")
        buenos = [f"{b['name']} ({b['market']})" for b in agentes.get("board", []) if b.get("verdict") in ("fiable", "prometedor")]
        camino = sum(1 for g in agentes.get("gate", []) if g.get("on_track"))
        copia = (agentes.get("copytraders") or {}).get("gain")
        partes = [f"Fondo {num(fondo.get('equity') or 0)} USD ({pct(fondo.get('twr_pct'))}, caída "
                  f"{num(fondo.get('drawdown_pct') or 0, 1)} %)"]
        if buenos:
            partes.append(f"agentes que rinden: {', '.join(buenos[:3])}")
        if copia is not None:
            partes.append(f"copytraders {pct(copia)}")
        partes.append(f"{camino} agentes en camino a promoción")
        return " · ".join(partes)

    def oportunidades(self, todas_las_fuentes: bool = False, limite: int = 6) -> str:
        hist = self.historial()
        vigentes = self.vigentes(todas_las_fuentes, max(1, min(limite, 12)))
        lineas = ["Candidatas vigentes" + (" (todas las fuentes)" if todas_las_fuentes else " de fuentes que ganan") + ":"]
        for n, (i, r) in enumerate(vigentes, 1):
            plan = self.linea_plan((i.get("validation") or {}).get("plan"))
            avisos = [c["name"] for c in (i.get("validation") or {}).get("checks", []) if c.get("status") in ("aviso", "falla")]
            lineas.append(f"{n}. {self.linea_idea(i)} · {NOMBRES.get(i['source'], i['source'])} "
                          f"({self.fiabilidad(hist.get(i['source']))}) · {(r or {}).get('result') or 'sin precio ahora'}"
                          f"{' · ' + plan if plan else ''}{' · revisar: ' + ', '.join(avisos) if avisos else ''}")
        if not vigentes:
            lineas.append("Ninguna vigente.")
        setups = self.setups()
        lineas.append("\nSetups en zona de entrada:")
        lineas += [f"• {self.linea_setup(x)} · {x.get('why', '')}" for x in setups[:limite]] or ["Ninguno ahora."]
        return "\n".join(lineas)

    def vigilancia(self, simbolo: str = "") -> str:
        lista = self.leer("/api/watchlist")["symbols"]
        señales = {a["symbol"]: a for a in self.leer("/api/signals").get("assets", [])}
        if simbolo.strip():
            w = next((x for x in lista if x["symbol"].upper().replace("/", "") == simbolo.upper().replace("/", "")), None)
            if w is None:
                return f"{simbolo} no está en tu lista de vigilancia. Usa activo para verlo igual."
            lista = [w]
        lineas = []
        for w in lista:
            a = señales.get(w["symbol"], {})
            partes = [f"{w['symbol']} {precio(w.get('close'))} ({pct(w.get('change_pct'))})"]
            if a:
                partes.append(f"tendencia {a['trend']['direction']}, sesgo {a.get('bias') or '—'}")
                if a.get("setups"):
                    partes.append("setup " + ", ".join(a["setups"]))
                if (a.get("news") or {}).get("n"):
                    partes.append(f"{a['news']['n']} noticias (tono {num(a['news']['tone'], 2)})")
            if w.get("sim_entry") and w.get("close"):
                partes.append(f"tu simulación: {num(w['sim_amount'], 0)} USD a {precio(w['sim_entry'])} → "
                              f"{pct((w['close'] / w['sim_entry'] - 1) * 100)}")
            f = w.get("forecast") or {}
            if f.get("lo") and f.get("hi"):
                partes.append(f"rango probable próxima sesión {precio(f['lo'])}–{precio(f['hi'])}")
            lineas.append("• " + " · ".join(partes))
            if simbolo.strip():
                idea = w.get("idea") or {}
                if idea:
                    resultado = (idea.get("outcome") or {}).get("result")
                    lineas.append(f"   Idea con la que la agregaste: {idea.get('title', '')} ({VEREDICTO.get(idea.get('verdict'), '')}"
                                  f"{', resultado ' + resultado if resultado else ''})")
                if a:
                    pa = a.get("price_action") or {}
                    lineas.append(f"   Volumen: {a['volume'].get('flow')}, {num(a['volume'].get('rvol') or 0, 1)}x lo normal · "
                                  f"patrón {pa.get('pattern') or 'ninguno'} · {', '.join(a.get('smc_tags') or []) or 'sin zonas SMC'}")
                    lineas += [f"   📰 {t}" for t in dict.fromkeys((a.get("news") or {}).get("titles", []))][:3]
        return "\n".join(lineas) or "Tu lista de vigilancia está vacía."

    def activo(self, simbolo: str, tipo: str = "") -> str:
        consulta = urllib.parse.urlencode({"symbol": simbolo.strip(), **({"kind": tipo} if tipo else {})})
        a = self.leer(f"/api/asset?{consulta}")
        lineas = [f"{a['symbol']} ({a['name']}){' · en tu lista' if a.get('watched') else ''}"]
        try:
            s = self.leer(f"/api/signals/asset/{a['kind']}/{urllib.parse.quote(a['symbol'], safe='/')}")
            an = s["analysis"]
            lineas.append(f"Cierre {precio(an['close'])} ({pct(an['price_action'].get('change_pct'))}) · tendencia "
                          f"{an['trend']['direction']} (ADX {num(an['trend'].get('adx') or 0, 1)}) · volumen "
                          f"{an['volume'].get('flow')} · ATR {num(an['atr_pct'], 1)} %")
            lineas += [f"Setup {x.get('name', x.get('setup'))}: entrada {precio(x['entry'])} · stop {precio(x['stop'])} · "
                       f"objetivo {precio(x['target'])} · {x.get('state', '')} · revisión de riesgo: "
                       f"{(x.get('review') or {}).get('decision', '—')}" for x in an.get("setups", [])]
            lineas += [f"📰 {t}" for t in dict.fromkeys((s.get("news") or {}).get("titles", []))][:3]
        except ValueError:
            lineas.append("Sin análisis técnico todavía (la app lo calcula al agregarlo a la lista o al escanear).")
        fh = a.get("finnhub") or {}
        rec = fh.get("recommendation") or {}
        if rec:
            lineas.append(f"Analistas ({rec.get('period', '')[:7]}): {rec.get('strongBuy', 0) + rec.get('buy', 0)} compra, "
                          f"{rec.get('hold', 0)} mantener, {rec.get('sell', 0) + rec.get('strongSell', 0)} venta")
        res = fh.get("earnings") or {}
        if res.get("date"):
            lineas.append(f"Próximos resultados: {res['date']} (BPA estimado {num(res.get('epsEstimate') or 0)})")
        hist = self.historial()
        ideas = a.get("ideas") or []
        if ideas:
            lineas.append("Ideas de la app sobre este activo:")
            lineas += [f"• {hora(i.get('first_seen'))[:5]} {NOMBRES.get(i['source'], i['source'])} "
                       f"({self.fiabilidad(hist.get(i['source']))}): {self.linea_idea(i)} · {i.get('status', '')}"
                       for i in ideas[:6]]
        return "\n".join(lineas)

    def cartera(self) -> str:
        fondo = self.leer("/api/fund")
        agentes = self.leer("/api/agents")
        cuenta = self.leer("/api/signals").get("account") or {}
        lineas = [f"Fondo común: {num(fondo.get('equity') or 0)} USD aportados {num(fondo.get('contributed') or 0)} · "
                  f"ganancia {num(fondo.get('gain') or 0)} ({pct(fondo.get('twr_pct'))}) · caída desde el máximo "
                  f"{num(fondo.get('drawdown_pct') or 0, 1)} % · modo {fondo.get('mode', '—')}"]
        for nombre, p in (fondo.get("weights") or {}).items():
            lineas.append(f"• estrategia {nombre}: peso {num(p.get('weight') or 0, 2)} · {p.get('trades', 0)} operaciones · "
                          f"{p.get('reason', '')}")
        proy = (fondo.get("projections") or [None])[-1]
        if proy:
            lineas.append(f"Proyección al {proy['due']}: entre {num(proy['p10'])} y {num(proy['p90'])} USD (lo más "
                          f"probable {num(proy['p50'])}), aportando {num(proy['contributed'])}")
        for s in agentes.get("sessions", []):
            lineas.append(f"Prueba en vivo {s['name']}: {pct(s.get('gain'))} con {s.get('trades', 0)} operaciones desde "
                          f"{hora(s.get('since'))[:5]}")
        if (agentes.get("copytraders") or {}).get("gain") is not None:
            lineas.append(f"Copytraders (libro espejo): {pct(agentes['copytraders']['gain'])}")
        tablero = sorted(agentes.get("board", []), key=lambda b: -(b.get("n") or 0))
        buenos = [b for b in tablero if b.get("verdict") in ("fiable", "prometedor")]
        lineas.append(f"Agentes: {len(tablero)} medidos · " + (", ".join(
            f"{b['name']} ({b['market']}) {b['verdict']}: {round((b.get('win_rate') or 0) * 100)} % de {b['n']}" for b in buenos)
            or "ninguno fiable todavía"))
        lineas.append(f"Cuenta de señales: {num(cuenta.get('equity') or 0)} USD · riesgo abierto "
                      f"{num((cuenta.get('open_risk') or 0) * 100, 1)} % · exposición {num((cuenta.get('exposure') or 0) * 100, 1)} %")
        return "\n".join(lineas)

    # ---------- gráficos ----------

    def _destino(self, nombre: str) -> Path:
        carpeta = self.carpeta / f"{self._ahora().astimezone():%Y-%m-%d}"
        carpeta.mkdir(parents=True, exist_ok=True)
        return carpeta / f"{nombre.replace('/', '-')}.png"

    def grafico(self, simbolo: str = "", tipo: str = "", idea_id: str = "") -> Path:
        """Velas con el plan dibujado: de una idea (su gráfico de la app) o de un activo (su análisis de señales).
        Sin símbolo ni idea: el panel de la lista de vigilancia."""
        if not self.carpeta:
            raise ValueError("no hay carpeta para los gráficos")
        if idea_id:
            c = self.leer(f"/api/intel/ideas/{idea_id}/chart")
            idea = next((i for i in self.leer("/api/intel/ideas")["ideas"] if i["idea_id"] == idea_id), {})
            velas = c["candles"][-140:]
            desde = velas[0]["time"]
            medias = {nombre: ([p["value"] for p in c[clave] if p["time"] >= desde], color)
                      for clave, nombre, color in (("sma50", "media 50", graficos.AZUL), ("sma200", "media 200", graficos.AMBAR))
                      if c.get(clave)}
            plan = c.get("plan") or {}
            r = c.get("outcome") or {}
            sub = " · ".join(p for p in (self.linea_plan(plan), f"resultado: {r['result']}" if r.get("result") else "") if p)
            return graficos.velas(
                self._destino(f"{c['symbol']}-idea"), f"{c['symbol']} · {NOMBRES.get(idea.get('source'), 'idea')}",
                (idea.get("title") or "")[:90], sub, [v["time"] for v in velas], [v["open"] for v in velas],
                [v["high"] for v in velas], [v["low"] for v in velas], [v["close"] for v in velas], medias=medias,
                niveles=_niveles(plan))
        if not simbolo.strip():
            return self.panel()
        s = self.leer(f"/api/signals/asset/{tipo or tipo_de(simbolo)}/{urllib.parse.quote(simbolo.strip().upper(), safe='/')}")
        a = {"symbol": s["symbol"]}
        an, ch = s["analysis"], s["analysis"]["chart"]
        n = min(140, len(ch["c"]))
        setup = (an.get("setups") or [None])[0]
        medias = {"media 20": (ch["s20"][-n:], graficos.CIAN), "media 50": (ch["s50"][-n:], graficos.AZUL)}
        sub = (f"{setup.get('name', setup.get('setup'))} · {self.linea_plan({'entry': setup['entry'], 'stop': setup['stop'], 'target': setup['target']})}"
               if setup else f"tendencia {an['trend']['direction']} · volumen {an['volume'].get('flow')}")
        zona = (setup["zone_low"], setup["zone_high"]) if setup and setup.get("zone_low") else None
        return graficos.velas(
            self._destino(a["symbol"]), f"{a['symbol']} · {precio(an['close'])} ({pct(an['price_action'].get('change_pct'))})",
            f"tendencia {an['trend']['direction']} · sesgo {(an.get('smc') or {}).get('bias', {}).get('bias', '—')}", sub,
            ch["t"][-n:], ch["o"][-n:], ch["h"][-n:], ch["l"][-n:], ch["c"][-n:], medias=medias,
            niveles=_niveles(setup or {}), zona=zona, volumen=ch["v"][-n:])

    def panel(self) -> Path:
        """Todos los de tu lista en una imagen: precio, cambio del día y la curva de 3 meses."""
        lista = self.leer("/api/watchlist")["symbols"]
        con_setup = {x["symbol"]: x.get("name", x["setup"]) for x in self.setups()}
        filas = []
        for w in lista:
            try:
                ch = self.leer(f"/api/signals/asset/{w['asset_kind']}/{urllib.parse.quote(w['symbol'], safe='/')}")["analysis"]["chart"]
                cierres = ch["c"][-66:]
            except (ValueError, KeyError):
                cierres = []
            filas.append({"simbolo": w["symbol"], "precio": precio(w.get("close")), "cambio": w.get("change_pct"),
                          "cierres": cierres, "etiqueta": con_setup.get(w["symbol"], "")})
        return graficos.panel(self._destino("panel-vigilancia"), "Tu lista de vigilancia",
                              f"{self._ahora().astimezone():%d/%m %H:%M} · cambio del día y últimos 3 meses", filas)

    def graficos_del_resumen(self, vigentes, setups) -> list[Path]:
        rutas = []
        for hacer in [self.panel, *[lambda i=i: self.grafico(idea_id=i["idea_id"]) for i, _r in vigentes[:2]],
                      *[lambda x=x: self.grafico(x["symbol"], x["kind"]) for x in setups[:2]]]:
            try:
                rutas.append(hacer())
            except (ValueError, KeyError, OSError):
                continue  # un gráfico que no se pudo (sin precios ahora) no tumba el resumen
        return rutas


def tipo_de(simbolo: str) -> str:
    """BTC/USDT o ETHUSDT -> crypto; EURUSD -> fx; lo demás, acción (sin preguntarle a Finnhub solo para un gráfico)."""
    s = simbolo.strip().upper()
    if "/" in s or s.endswith("USDT"):
        return "crypto"
    monedas = {"USD", "EUR", "JPY", "GBP", "CHF", "CAD", "AUD", "NZD"}
    return "fx" if len(s) == 6 and s[:3] in monedas and s[3:] in monedas else "stock"


def _niveles(plan: dict) -> list[tuple[float, str, str]]:
    return [(plan[k], color, nombre) for k, color, nombre in
            (("target", graficos.VERDE, "objetivo"), ("entry", graficos.TEXTO, "entrada"), ("stop", graficos.ROJO, "stop"))
            if plan.get(k)]
