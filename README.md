# Tägliche Finanzdaten

Während der regulären NYSE-Handelszeit verwendet das Skript einen höchstens
60 Minuten alten S&P-500-Kurs von Yahoo Finance. Außerhalb dieser Zeit verwendet
es den FRED-Schlusskurs der letzten abgeschlossenen Handelssitzung. Datum und
Uhrzeit in der CSV bezeichnen den UTC-Zeitpunkt des Schreibens; Quelle und
Beobachtungsdatum stehen im Workflow-Log.

Für FRED muss ein API-Schlüssel als Repository-Secret `FRED_API_KEY` in GitHub
Actions hinterlegt werden (lokal als gleichnamige Umgebungsvariable). FRED kann
den täglichen Schlusskurs erst Stunden nach dem Lauf um 22:30 UTC bereitstellen.
Ist der erwartete Schlusskurs noch nicht verfügbar, schlägt der Workflow ohne
neuen Datensatz fehl und muss später erneut gestartet werden. Ein älterer
Schlusskurs wird nicht ersatzweise verwendet.
