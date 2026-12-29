import csv
import json
import math
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen
from zoneinfo import ZoneInfo

import pandas as pd
import pandas_market_calendars as mcal
import yfinance as yf


class Datenfehler(Exception):
    pass


def gueltiger_kurs(wert):
    try:
        kurs = float(wert)
    except (TypeError, ValueError):
        raise Datenfehler("Der S&P-500-Kurs fehlt oder ist keine Zahl.") from None
    if not math.isfinite(kurs) or kurs <= 0:
        raise Datenfehler("Der S&P-500-Kurs ist ungültig.")
    return round(kurs, 2)


def handelszeiten(zeitpunkt):
    lokales_datum = zeitpunkt.astimezone(ZoneInfo("America/New_York")).date()
    kalender = mcal.get_calendar("NYSE")
    plan = kalender.schedule(
        start_date=lokales_datum - timedelta(days=30), end_date=lokales_datum
    )
    offen = plan[(plan["market_open"] <= zeitpunkt) & (zeitpunkt < plan["market_close"])]
    abgeschlossen = plan[plan["market_close"] <= zeitpunkt]
    if not offen.empty:
        return offen.iloc[-1], None
    if abgeschlossen.empty:
        raise Datenfehler("Keine abgeschlossene Handelssitzung im Kalender gefunden.")
    return None, abgeschlossen.index[-1].date()


def yahoo_kurs(sitzung, symbol="^GSPC"):
    try:
        daten = yf.Ticker(symbol).history(period="1d", interval="1m", auto_adjust=False)
    except Exception:
        raise Datenfehler("Yahoo-Abruf fehlgeschlagen; Netzwerk und Yahoo-Verfügbarkeit prüfen.") from None
    if daten.empty or "Close" not in daten:
        raise Datenfehler("Yahoo lieferte keinen S&P-500-Kurs.")
    zeitpunkt = datetime.now(timezone.utc)
    try:
        daten = daten.sort_index()
        kurszeit = pd.Timestamp(daten.index[-1])
        if pd.isna(kurszeit) or kurszeit.tzinfo is None:
            raise ValueError
        kurszeit = kurszeit.to_pydatetime()
    except (TypeError, ValueError, IndexError):
        raise Datenfehler("Yahoo lieferte keinen gültigen Kurszeitpunkt mit Zeitzone.") from None
    if not (sitzung["market_open"] <= kurszeit <= zeitpunkt) or zeitpunkt - kurszeit > timedelta(minutes=60):
        raise Datenfehler("Yahoo-Kurszeitpunkt liegt in der Zukunft, vor Handelsbeginn oder ist älter als 60 Minuten.")
    kurs = gueltiger_kurs(daten["Close"].iloc[-1])
    print(f"Quelle: Yahoo Finance ({symbol}), Beobachtung: {kurszeit.isoformat()}")
    return kurs


def yahoo_schlusskurs(sitzungsdatum, symbol="^GSPC"):
    try:
        daten = yf.Ticker(symbol).history(
            start=sitzungsdatum.isoformat(),
            end=(sitzungsdatum + timedelta(days=1)).isoformat(),
            interval="1d", auto_adjust=False,
        )
    except Exception:
        raise Datenfehler("Yahoo-Abruf fehlgeschlagen; Netzwerk und Yahoo-Verfügbarkeit prüfen.") from None
    if daten.empty or "Close" not in daten:
        raise Datenfehler("Yahoo lieferte keinen S&P-500-Schlusskurs.")
    if [i.date() for i in daten.index] != [sitzungsdatum]:
        raise Datenfehler("Yahoo-Schlusskurs gehört nicht zur letzten abgeschlossenen Sitzung.")
    kurs = gueltiger_kurs(daten["Close"].iloc[-1])
    print(f"Quelle: Yahoo Finance ({symbol}), Schlusskurs vom {sitzungsdatum.isoformat()}")
    return kurs


def fred_kurs(sitzungsdatum, serie="SP500"):
    api_key = os.environ.get("FRED_API_KEY")
    if not api_key:
        raise Datenfehler("FRED_API_KEY fehlt; GitHub-Secret bzw. Umgebungsvariable setzen.")
    datum = sitzungsdatum.isoformat()
    parameter = urlencode({
        "series_id": serie, "api_key": api_key, "file_type": "json",
        "observation_start": datum, "observation_end": datum,
    })
    try:
        with urlopen(f"https://api.stlouisfed.org/fred/series/observations?{parameter}", timeout=30) as antwort:
            daten = json.load(antwort)
    except Exception:
        raise Datenfehler("FRED-Abruf fehlgeschlagen; API-Schlüssel, Netzwerk und FRED-Verfügbarkeit prüfen.") from None
    beobachtungen = daten.get("observations") if isinstance(daten, dict) else None
    if not isinstance(beobachtungen, list) or len(beobachtungen) != 1 or not isinstance(beobachtungen[0], dict) or beobachtungen[0].get("date") != datum:
        raise Datenfehler(f"FRED-Schlusskurs für die letzte abgeschlossene Sitzung {datum} fehlt; später erneut ausführen.")
    try:
        kurs = gueltiger_kurs(beobachtungen[0].get("value"))
    except Datenfehler:
        raise Datenfehler(f"FRED-Schlusskurs für die letzte abgeschlossene Sitzung {datum} fehlt oder ist ungültig; später erneut ausführen.") from None
    print(f"Quelle: FRED ({serie}), Beobachtungsdatum: {datum}")
    return kurs


def kurs_abrufen(zeitpunkt, yahoo_symbol="^GSPC", fred_serie="SP500"):
    sitzung, sitzungsdatum = handelszeiten(zeitpunkt)
    if sitzung is not None:
        return yahoo_kurs(sitzung, yahoo_symbol)
    # FRED veröffentlicht den Schlusskurs erst mit Verzögerung; Yahoo ist zuerst verfügbar.
    try:
        return yahoo_schlusskurs(sitzungsdatum, yahoo_symbol)
    except Datenfehler as fehler:
        print(f"Hinweis: {fehler} Weiche auf FRED aus.", file=sys.stderr)
    return fred_kurs(sitzungsdatum, fred_serie)


def csv_anhaengen(csv_datei, kurs, vix, zeitpunkt):
    datei_ist_leer = not csv_datei.exists() or csv_datei.stat().st_size == 0
    if not datei_ist_leer:
        with csv_datei.open("rb") as datei:
            datei.seek(-1, 2)
            braucht_zeilenumbruch = datei.read(1) not in (b"\n", b"\r")
    else:
        braucht_zeilenumbruch = False

    with csv_datei.open("a", newline="", encoding="utf-8") as datei:
        if braucht_zeilenumbruch:
            datei.write("\n")
        writer = csv.writer(datei)
        if datei_ist_leer:
            writer.writerow([
                "Datum", "Uhrzeit", "Kurs S&P500", "VIX S&P500",
                "Gamma S&P500", "Delta S&P500",
            ])
        writer.writerow([zeitpunkt.strftime("%d-%m-%Y"), zeitpunkt.strftime("%H:%M"), kurs, vix, "", ""])


def main():
    try:
        kurs = kurs_abrufen(datetime.now(timezone.utc))
        vix = kurs_abrufen(datetime.now(timezone.utc), "^VIX", "VIXCLS")
        zeitpunkt = datetime.now(timezone.utc)
        csv_anhaengen(Path("sp500_vix_tagesdaten.csv"), kurs, vix, zeitpunkt)
    except Datenfehler as fehler:
        print(f"Fehler: {fehler}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
