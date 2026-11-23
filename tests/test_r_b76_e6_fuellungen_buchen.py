"""R-B76 (23.11.2026): Verkaeufe durch den Notfall-Stopp (E6) verbuchen.

Anlass: Am 20.11. 21:30 verkaufte IBKR HUBG ueber den E6-Stopp (400 @ 22.53,
Einstand 37.61 -> -6'032 USD). Der Bot verbuchte das nirgends, weil er den
Verkauf nicht selbst ausgeloest hat. Die M2a-Monatsmessung (R-B71) zaehlt
aber Delta-unrealisiert + realisierte Verkaeufe aus der Handelshistorie: der
Buchverlust verschwand aus "unrealisiert", ohne als realisiert aufzutauchen
-> November ~0.45 pp zu gut. Bei fallenden Maerkten (ETD -29%, KMT -25%)
koennen weitere E6-Verkaeufe folgen.
"""
from datetime import datetime, timezone

import pytest

from app import trader


class _Ex:
    def __init__(self, exec_id, order_id, shares, price, side="SLD",
                 ref="E6_CATASTROPHIC", t=datetime(2026, 11, 20, 20, 30, 58, tzinfo=timezone.utc)):
        self.execId, self.orderId, self.shares, self.price = exec_id, order_id, shares, price
        self.side, self.orderRef, self.time = side, ref, t


class _K:
    def __init__(self, conId, symbol):
        self.conId, self.symbol = conId, symbol


class _F:
    def __init__(self, conId, symbol, ex):
        self.contract, self.execution = _K(conId, symbol), ex


class _IB:
    def __init__(self, fills):
        self._f = fills

    def fills(self):
        return self._f


class _Client:
    def __init__(self, fills):
        self.ib = _IB(fills)

    def _get_ib(self):
        return self.ib


HUBG = [_F(4813067, "HUBG", _Ex("e1", 1300, 200, 22.53)),
        _F(4813067, "HUBG", _Ex("e2", 1300, 100, 22.53)),
        _F(4813067, "HUBG", _Ex("e3", 1300, 100, 22.53))]
HIST = [{"timestamp": "2026-09-02T16:11:26", "action": "SCANNER_BUY", "symbol": "HUBG",
         "position_id": "4813067", "status": "partial", "filled_qty": 400,
         "avg_fill_price": 37.61}]


@pytest.fixture
def gebucht(monkeypatch):
    liste, alerts = [], []
    monkeypatch.setattr(trader, "save_trade", lambda e: liste.append(e))
    monkeypatch.setattr("app.alerts.send_alert",
                        lambda msg, level="INFO", config=None: alerts.append((level, msg)) or True)
    return liste, alerts


def test_hubg_wird_als_ein_verkauf_gebucht(gebucht):
    liste, alerts = gebucht
    out = trader._buche_e6_fuellungen(_Client(HUBG), HIST)
    assert len(out) == 1 and liste == out
    e = out[0]
    assert e["action"] == "E6_STOP_CLOSE" and e["symbol"] == "HUBG"
    assert e["position_id"] == "4813067" and e["status"] == "executed"
    assert e["filled_qty"] == 400 and e["avg_fill_price"] == pytest.approx(22.53)
    assert e["pnl_usd"] == pytest.approx(-6032.0, abs=0.5)
    assert e["pnl_pct"] == pytest.approx(-40.10, abs=0.011)
    assert sorted(e["exec_ids"]) == ["e1", "e2", "e3"]
    assert alerts and "HUBG" in alerts[0][1]


def test_bereits_gebuchte_fuellung_nicht_doppelt(gebucht):
    liste, _ = gebucht
    hist = HIST + [{"action": "E6_STOP_CLOSE", "exec_ids": ["e1", "e2", "e3"]}]
    assert trader._buche_e6_fuellungen(_Client(HUBG), hist) == []
    assert liste == []


def test_nur_e6_verkaeufe(gebucht):
    fills = [_F(1, "X", _Ex("k1", 5, 100, 10.0, side="BOT")),
             _F(2, "Y", _Ex("k2", 6, 100, 10.0, ref="")),
             _F(3, "Z", _Ex("k3", 7, 100, 10.0, side="SLD", ref="SOMETHING"))]
    assert trader._buche_e6_fuellungen(_Client(fills), HIST) == []


def test_einstand_aus_kauf_und_nachkauf():
    hist = [{"action": "SCANNER_BUY", "position_id": "9", "status": "partial",
             "filled_qty": 100, "avg_fill_price": 10.0},
            {"action": "M2A_NACHKAUF", "position_id": "9", "status": "executed",
             "filled_qty": 300, "avg_fill_price": 12.0}]
    assert trader._einstandspreis(hist, "9") == pytest.approx(11.5)


def test_einstand_nach_altem_verkauf_neu():
    """conId-Wiederverwendung (R-A23/R-B70): nur Kaeufe nach dem letzten Close."""
    hist = [{"action": "SCANNER_BUY", "position_id": "9", "status": "executed",
             "filled_qty": 100, "avg_fill_price": 50.0},
            {"action": "STOP_LOSS_CLOSE", "position_id": "9", "status": "executed"},
            {"action": "SCANNER_BUY", "position_id": "9", "status": "executed",
             "filled_qty": 100, "avg_fill_price": 20.0}]
    assert trader._einstandspreis(hist, "9") == pytest.approx(20.0)


def test_unbekannter_einstand_bucht_ohne_pnl(gebucht):
    out = trader._buche_e6_fuellungen(_Client(HUBG), [])
    assert out[0]["pnl_usd"] is None


def test_client_ohne_ib_ist_noop(gebucht):
    assert trader._buche_e6_fuellungen(object(), HIST) == []


def test_im_zyklus_verdrahtet():
    from pathlib import Path
    src = (Path(__file__).parent.parent / "app" / "trader.py").read_text(encoding="utf-8")
    i = src.find("client.reconcile_protective_stops()")
    assert "_buche_e6_fuellungen(client" in src[i - 1500:i + 200]
