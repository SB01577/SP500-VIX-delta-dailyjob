"""Einmaliger Backfill: Schlusskurse von S&P 500 und VIX der letzten Jahre in die CSV schreiben."""
import csv
import sys
from datetime import date, datetime
from pathlib import Path

import yfinance as yf

CSV_DATEI = Path("sp500_vix_tagesdaten.csv")
KOPF = ["Datum", "Uhrzeit", "Kurs S&P500", "VIX S&P500"]
SCHLUSS_UHRZEIT = "22:00"  # Platzhalter: Tagesschlusskurs, UTC-Zeit ist nicht exakt


def schlusskurse(symbol, start, ende):
    daten = yf.Ticker(symbol).history(
        start=start.isoformat(), end=ende.isoformat(), interval="1d", auto_adjust=False
    )
    if daten.empty or "Close" not in daten:
        raise RuntimeError(f"Yahoo lieferte keine Historie für {symbol}.")
    return {i.date(): round(float(k), 2) for i, k in daten["Close"].dropna().items() if k > 0}


def historie(jahre=10, heute=None):
    heute = heute or date.today()
    start = heute.replace(year=heute.year - jahre)
    kurse = schlusskurse("^GSPC", start, heute)
    vix = schlusskurse("^VIX", start, heute)
    # Nur Handelstage, für die beide Werte vorliegen
    return [(tag, kurse[tag], vix[tag]) for tag in sorted(kurse.keys() & vix.keys())]


def _sortschluessel(zeile):
    return (datetime.strptime(zeile[0], "%d-%m-%Y"), zeile[1])


def csv_zusammenfuehren(csv_datei, zeilen):
    vorhanden = []
    if csv_datei.exists() and csv_datei.stat().st_size > 0:
        with csv_datei.open(newline="", encoding="utf-8") as datei:
            leser = csv.reader(datei)
            next(leser, None)
            vorhanden = [z for z in leser if z]
    bekannte_tage = {z[0] for z in vorhanden}
    neu = [
        [tag.strftime("%d-%m-%Y"), SCHLUSS_UHRZEIT, kurs, vix]
        for tag, kurs, vix in zeilen
        if tag.strftime("%d-%m-%Y") not in bekannte_tage
    ]
    with csv_datei.open("w", newline="", encoding="utf-8") as datei:
        schreiber = csv.writer(datei)
        schreiber.writerow(KOPF)
        schreiber.writerows(sorted(neu + vorhanden, key=_sortschluessel, reverse=True))
    return len(neu)


def main():
    try:
        anzahl = csv_zusammenfuehren(CSV_DATEI, historie())
    except Exception as fehler:
        print(f"Fehler: {fehler}", file=sys.stderr)
        return 1
    print(f"{anzahl} historische Handelstage in {CSV_DATEI} eingefügt.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
