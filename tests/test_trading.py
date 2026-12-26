"""La app de trading leída por AXIOM (axiom/trading.py + servidores_mcp/trading.py), con una app falsa."""
import asyncio
import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from axiom import carpetas
from axiom.trading import AppTrading, NoDisponible, tipo_de

AHORA = datetime(2026, 10, 30, 12, 0, tzinfo=timezone.utc)


def _iso(horas_atras: float) -> str:
    return (AHORA - timedelta(hours=horas_atras)).isoformat()


def _idea(idea_id, fuente, simbolo, titulo, veredicto="observacion", estado="pendiente", horas=2, puntaje=80, plan=None):
    return {"idea_id": idea_id, "source": fuente, "kind": "x", "symbol": simbolo, "asset_kind": "stock",
            "direction": "long", "title": titulo, "detail": "detalle de la fuente.", "first_seen": _iso(horas),
            "published_at": _iso(horas), "verdict": veredicto, "score": puntaje, "status": estado,
            "validation": {"plan": plan or {}, "checks": [{"name": "consenso", "status": "aviso"}]}}


def _velas(n=80, base=100.0):
    t0 = int(AHORA.timestamp()) - n * 86400
    return {"t": [t0 + i * 86400 for i in range(n)], "o": [base + i * 0.5 for i in range(n)],
            "h": [base + i * 0.5 + 2 for i in range(n)], "l": [base + i * 0.5 - 2 for i in range(n)],
            "c": [base + i * 0.5 + 1 for i in range(n)], "v": [1000 + i for i in range(n)],
            "s20": [base + i * 0.45 for i in range(n)], "s50": [base + i * 0.4 for i in range(n)], "markers": []}


SETUP = {"symbol": "PLTR", "kind": "stock", "setup": "pullback", "name": "Pullback", "state": "en zona de entrada",
         "entry": 194.1, "stop": 184.8, "target": 214.6, "rr": 2.2, "rr_ok": True, "p": 0.3, "ev_r": 0.31, "n_hist": 21,
         "zone_low": 191.8, "zone_high": 196.4, "why": "Retroceso.", "review": {"decision": "pasa"}}
DATOS = {
    "/api/intel/ideas": {"last_scan": {"ran_at": _iso(1)}, "ideas": [
        _idea("c1", "house_ptr", "GH", "Jonathan Jackson compró GH", "candidata", puntaje=83, horas=200,
              plan={"entry": 185.3, "stop": 168.7, "target": 218.4}),
        _idea("c2", "house_ptr", "ADI", "Rick Larsen compró ADI", "candidata", puntaje=93, horas=300),  # ya tocó stop
        _idea("c3", "news_rss", "XYZ", "Titular optimista", "candidata", puntaje=95, horas=3),  # fuente que pierde
        _idea("n1", "sec_form4", "DINO", "El CEO compró $1,1 M de DINO", horas=5, puntaje=83),
        _idea("n2", "house_ptr", "NVDA", "Una congresista compró NVDA", horas=6, puntaje=70),
        _idea("n3", "news_finbert", "MSFT", "Microsoft levanta deuda", horas=4),
        _idea("v1", "alphavantage", "AMGN", "Noticia vieja de Alpha Vantage", estado="caducada", horas=500),
    ]},
    "/api/intel/outcomes": {"by_source": [
        {"grp": "house_ptr", "closed": 52, "hit": 0.42, "avg_r": 0.29},
        {"grp": "alphavantage", "closed": 458, "hit": 0.47, "avg_r": 0.37},
        {"grp": "sec_form4", "closed": 30, "hit": 0.2, "avg_r": -0.44},
        {"grp": "news_rss", "closed": 94, "hit": 0.01, "avg_r": -0.97},
        {"grp": "news_finbert", "closed": 53, "hit": 0.08, "avg_r": -0.77}]},
    "/api/intel/ideas/c1/chart": {"symbol": "GH", "kind": "stock", "outcome": {"result": "abierta"},
                                  "plan": {"entry": 185.3, "stop": 168.7, "target": 218.4},
                                  "candles": [{"time": t, "open": o, "high": h, "low": l, "close": c} for t, o, h, l, c in
                                              zip(*(_velas()[k] for k in "tohlc"))],
                                  "sma50": [{"time": t, "value": v} for t, v in zip(_velas()["t"], _velas()["s50"])]},
    "/api/intel/ideas/c2/chart": {"outcome": {"result": "stop"}},
    "/api/intel/sources": {"sources": [
        {"id": "alphavantage", "name": "Alpha Vantage", "ready": True,
         "last_run": {"error": "RuntimeError: Thank you for using Alpha Vantage! This is a premium endpoint."}},
        {"id": "house_ptr", "name": "Cámara", "ready": True, "last_run": {"error": ""}}],
        "calendar": [{"title": "GDP", "currency": "USD", "at": _iso(-3), "impact": "High", "forecast": "2.1%"},
                     {"title": "Algo menor", "currency": "EUR", "at": _iso(-2), "impact": "Low"}]},
    "/api/signals": {"computed_at": _iso(1), "setups": [SETUP, {**SETUP, "symbol": "MSFT", "ev_r": -0.08}],
                     "live": {"pullback": {"n": 45, "wins": 17}},
                     "assets": [{"symbol": "PLTR", "kind": "stock", "trend": {"direction": "alcista"}, "bias": "alcista",
                                 "setups": ["pullback"], "news": {"n": 2, "tone": 0.3, "titles": ["PLTR sube"]},
                                 "volume": {"flow": "acumulación", "rvol": 1.2}, "price_action": {"pattern": None},
                                 "smc_tags": []}],
                     "account": {"equity": 100.0}},
    "/api/watchlist": {"symbols": [
        {"symbol": "PLTR", "asset_kind": "stock", "close": 196.4, "change_pct": -0.2, "sim_amount": 50, "sim_entry": 209.0,
         "forecast": {"lo": 190.4, "hi": 202.6}, "idea": {"title": "Pullback en PLTR", "verdict": "candidata"}},
        {"symbol": "BNB/USDT", "asset_kind": "crypto", "close": 698.5, "change_pct": -8.1},
        {"symbol": "MRNA", "asset_kind": "stock", "close": 222.8, "change_pct": 4.0}]},
    "/api/overview": {"settings": {"watch_move_pct": 5.0}},
    "/api/fund": {"equity": 100.0, "contributed": 100.0, "gain": 0.0, "twr_pct": 0.0, "drawdown_pct": 0.0, "weights": {}},
    "/api/agents": {"board": [{"name": "alphavantage", "market": "stock", "verdict": "fiable", "n": 458, "win_rate": 0.47}],
                    "gate": [{"on_track": True}], "copytraders": {"gain": -5.6}, "sessions": []},
    "/api/signals/asset/stock/PLTR": {"symbol": "PLTR", "analysis": {
        "close": 196.4, "trend": {"direction": "alcista"}, "volume": {"flow": "acumulación"},
        "price_action": {"change_pct": -0.2}, "smc": {"bias": {"bias": "alcista"}}, "setups": [SETUP], "chart": _velas()}},
    "/api/signals/asset/stock/MRNA": {"symbol": "MRNA", "analysis": {"chart": _velas(base=200)}},
}


class AppFalsa:
    def __init__(self):
        self.pedidas: list[str] = []

    def __call__(self, ruta: str):
        self.pedidas.append(ruta)
        if ruta not in DATOS:
            raise ValueError("la app respondió 404")
        return DATOS[ruta]


@pytest.fixture
def app(tmp_path):
    falsa = AppFalsa()
    return AppTrading(get=falsa, carpeta=tmp_path, reloj=AHORA.timestamp), falsa


def test_el_resumen_ordena_las_fuentes_por_lo_que_aciertan_y_no_vende_humo(app):
    trading, falsa = app
    texto = trading.resumen_del_dia(con_graficos=False)
    nuevas = texto.split("🆕")[1].split("⭐")[0]
    assert nuevas.index("Congresistas") < nuevas.index("Insiders")  # +0,29R antes que -0,44R
    assert "acierta 42 %, +0,29R de media en 52 cerradas" in nuevas and "NVDA" in nuevas and "DINO" in nuevas
    assert "2 titulares, como contexto y no como entrada" in nuevas and "Microsoft levanta deuda" not in nuevas
    assert "⚠️ Alpha Vantage: sin ideas nuevas desde el" in texto and "pasó a ser de pago" in texto
    candidatas = texto.split("⭐")[1].split("🎯")[0]
    assert "GH" in candidatas and "ya entró, sigue abierta" in candidatas and "entrada 185,30" in candidatas
    assert "ADI" not in candidatas  # su plan ya tocó el stop aunque la app la liste «pendiente»
    assert "XYZ" not in candidatas  # candidata de una fuente que pierde
    setups = texto.split("🎯")[1].split("👀")[0]
    assert "PLTR pullback" in setups and "EV +0,31R" in setups and "en vivo 17 de 45" in setups
    assert "Con valor esperado en contra (no los cuento como oportunidad): MSFT" in setups
    assert "BNB/USDT -8,1 % ⚠️" in texto and "MRNA +4,0 %" in texto and "Con setup hoy: PLTR" in texto
    assert "agentes que rinden: alphavantage (stock)" in texto and "copytraders -5,6 %" in texto
    assert "USD GDP (prev. 2.1%)" in texto and "Algo menor" not in texto


def test_solo_lee_nunca_pide_nada_que_cambie_la_app(app):
    trading, falsa = app
    for hacer in (trading.resumen_del_dia, trading.oportunidades, trading.vigilancia, trading.cartera):
        hacer()
    prohibido = ("approve", "decision", "scan", "run", "delete", "stop", "start", "promote", "withdraw", "settings",
                 "secrets", "digest", "deposit")
    assert falsa.pedidas and all(r.startswith("/api/") for r in falsa.pedidas)
    assert not [r for r in falsa.pedidas if any(p in r.split("?")[0].rsplit("/", 1)[-1] for p in prohibido)]
    assert not hasattr(trading, "post")


def test_graficos_del_resumen_panel_idea_y_setup(app, tmp_path):
    trading, _ = app
    texto = trading.resumen_del_dia()
    rutas = [Path(r) for r in texto.split("Gráficos: ")[1].split("; ")]
    assert [r.name for r in rutas] == ["panel-vigilancia.png", "GH-idea.png", "PLTR.png"]
    assert all(r.is_file() and r.stat().st_size > 10_000 and r.is_relative_to(tmp_path) for r in rutas)
    assert trading.grafico("PLTR").name == "PLTR.png"
    with pytest.raises(ValueError):
        trading.grafico("NOEXISTE")


def test_vigilancia_oportunidades_y_tipo_de_activo(app):
    trading, _ = app
    pltr = trading.vigilancia("pltr")
    assert "tu simulación: 50 USD a 209,00 → -6,0 %" in pltr and "rango probable próxima sesión 190,40–202,60" in pltr
    assert "📰 PLTR sube" in pltr and "no está en tu lista" in trading.vigilancia("TSLA")
    op = trading.oportunidades(todas_las_fuentes=True)
    assert "XYZ" in op and "ADI" not in op and "revisar: consenso" in op
    assert (tipo_de("BTC/USDT"), tipo_de("ethusdt"), tipo_de("EURUSD"), tipo_de("MSFT")) == ("crypto", "crypto", "fx", "stock")


def test_app_apagada_lo_dice_claro():
    with pytest.raises(NoDisponible, match="no responde"):
        AppTrading("http://127.0.0.1:9").resumen_del_dia()


def test_el_servidor_mcp_expone_sus_herramientas(monkeypatch):
    monkeypatch.setattr(carpetas, "configurar", lambda *a, **k: None)  # que no saque las pruebas de su carpeta temporal
    spec = importlib.util.spec_from_file_location("mcp_trading", Path(__file__).resolve().parents[1] / "servidores_mcp" / "trading.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    nombres = {h.name for h in asyncio.run(modulo.servidor.list_tools())}
    assert nombres == {"resumen_del_dia", "oportunidades", "vigilancia", "activo", "cartera", "grafico"}
    modulo._app = AppTrading("http://127.0.0.1:9")
    assert "no responde" in modulo.resumen_del_dia()  # error como texto para el modelo, no excepción
