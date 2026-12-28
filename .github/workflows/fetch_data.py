import csv
from datetime import datetime
from pathlib import Path

import yfinance as yf
import pandas as pd

print("TEST: NEUE SP500-SKRIPTVERSION 2026-12-25")

csv_datei = Path("sp500_vix_tagesdaten.csv")
zeitpunkt = datetime.now().astimezone()
datei_ist_leer = not csv_datei.exists() or csv_datei.stat().st_size == 0

# Eine vorhandene letzte Zeile gegebenenfalls zuerst abschließen.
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
    writer.writerow([zeitpunkt.strftime("%d-%m-%Y"), zeitpunkt.strftime("%H:%M"), "", "", "", ""])

# S&P 500 abrufen
