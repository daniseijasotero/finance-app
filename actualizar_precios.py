#!/usr/bin/env python3
"""Actualiza el valor liquidativo de los fondos y lo guarda en precios.json.

Se ejecuta una vez al día desde GitHub Actions. Para cada fondo prueba varias
fuentes en orden y se queda con la primera que responda con un precio en euros
y razonable. Si una fuente falla, pasa a la siguiente. Si todas fallan para un
fondo, conserva el último precio guardado.
"""
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone

FUNDS = {
    "IE00BYX5NX33": "Fidelity MSCI World Index Fund P-ACC-EUR",
    "IE0031786696": "Vanguard Emerging Markets Stock Index Fund EUR Acc",
}
CURRENCY = "EUR"
FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "precios.json")
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "en-GB,en;q=0.9",
}


def get(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read().decode("utf-8", "replace")


def today():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def from_yahoo(isin):
    """Busca el ISIN en Yahoo Finance y lee el último precio de una cotización en euros."""
    q = urllib.parse.quote(isin)
    found = json.loads(get(f"https://query2.finance.yahoo.com/v1/finance/search?q={q}&quotesCount=10&newsCount=0"))
    symbols = [x["symbol"] for x in found.get("quotes", []) if x.get("symbol")]
    if not symbols:
        raise RuntimeError("Yahoo no conoce ese ISIN")
    for sym in symbols:
        try:
            data = json.loads(get(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?range=5d&interval=1d"))
            meta = data["chart"]["result"][0]["meta"]
            price, cur = meta.get("regularMarketPrice"), meta.get("currency")
            if price and cur == CURRENCY:
                date = datetime.fromtimestamp(meta["regularMarketTime"], timezone.utc).strftime("%Y-%m-%d")
                return float(price), date, f"yahoo:{sym}"
        except Exception:
            continue
    raise RuntimeError("Yahoo no tiene cotización en euros para ese ISIN")


def from_ft(isin):
    """Lee el precio de la ficha del fondo en Financial Times."""
    html = get(f"https://markets.ft.com/data/funds/tearsheet/summary?s={isin}:{CURRENCY}")
    m = re.search(r"Price \(" + CURRENCY + r"\)</span>\s*<span[^>]*>\s*([\d.,]+)\s*</span>", html, re.S)
    if not m:
        raise RuntimeError("No se encontró el precio en la página de FT")
    return float(m.group(1).replace(",", "")), today(), "ft"


SOURCES = [from_yahoo, from_ft]


def plausible(new, old):
    """Descarta saltos de más del 25 % respecto al último precio guardado."""
    return not old or abs(new / old - 1) <= 0.25


def load():
    try:
        with open(FILE, encoding="utf-8") as f:
            data = json.load(f)
        data.setdefault("funds", {})
        return data
    except Exception:
        return {"updated": None, "funds": {}}


def main():
    data = load()
    changed, ok = False, 0
    for isin, name in FUNDS.items():
        old = (data["funds"].get(isin) or {}).get("price")
        done = False
        for src in SOURCES:
            try:
                price, date, label = src(isin)
                if not plausible(price, old):
                    print(f"[{isin}] {src.__name__}: {price} descartado por salto raro (antes {old})")
                    continue
                print(f"[{isin}] {name}: {price} EUR ({date}) vía {label}")
                if (data["funds"].get(isin) or {}).get("price") != price or (data["funds"].get(isin) or {}).get("date") != date:
                    data["funds"][isin] = {"price": round(price, 4), "date": date, "source": label}
                    changed = True
                done = True
                ok += 1
                break
            except Exception as e:
                print(f"[{isin}] {src.__name__} falló: {e}")
        if not done:
            print(f"[{isin}] {name}: NO SE PUDO OBTENER EL PRECIO (se conserva el anterior: {old})")
    if changed:
        data["updated"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with open(FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
    print(f"Fondos con precio: {ok}/{len(FUNDS)}")
    # Si ninguno ha funcionado, la ejecución sale en rojo y GitHub avisa por correo
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
