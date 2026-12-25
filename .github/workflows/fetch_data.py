
import yfinance as yf
import pandas as pd
from pathlib import Path

print("TEST: NEUE SP500-SKRIPTVERSION 2026-12-25")
# S&P 500 abrufen
data = yf.download("^GSPC", period="5d", progress=False)

if data.empty:
    raise RuntimeError("Keine S&P-500-Daten erhalten.")

# Letzten verfügbaren Schlusskurs ermitteln
latest = data["Close"].dropna().iloc[-1]
date = data.index[-1].strftime("%Y-%m-%d")

# Neue Datenzeile erstellen
new_row = pd.DataFrame([{
    "Tagesdatum": date,
    "SP500_Kurs": round(float(latest), 2)
}])

# CSV-Datei
file = Path("sp500_tagesdaten.csv")

# Vorhandene Daten ergänzen
if file.exists():
    df = pd.read_csv(file)
    df = pd.concat([df, new_row], ignore_index=True)
else:
    df = new_row

# Doppelte Tage vermeiden
df = df.drop_duplicates(subset=["Tagesdatum"], keep="last")

# Speichern
df.to_csv(file, index=False)

print(f"S&P 500 am {date}: {float(latest):.2f}")
print(f"Gespeichert in {file}")

# test
