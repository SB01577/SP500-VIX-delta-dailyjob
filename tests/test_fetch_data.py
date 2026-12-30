import csv
import importlib.util
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pandas as pd


spec = importlib.util.spec_from_file_location(
    "fetch_data", Path(__file__).resolve().parents[1] / ".github/workflows/fetch_data.py"
)
fetch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fetch)
UTC = timezone.utc


def moment(value):
    return datetime.fromisoformat(value).replace(tzinfo=UTC)


def yahoo_data(timestamp, value=6000):
    return pd.DataFrame({"Close": [value]}, index=pd.DatetimeIndex([timestamp]))


def fred_response(date, value="6000.5"):
    return io.BytesIO(json.dumps({"observations": [{"date": date, "value": value}]}).encode())


class KalenderTests(unittest.TestCase):
    def test_sitzungen_und_letzter_schluss(self):
        cases = [
            ("2025-01-06T14:29:00", None, "2025-01-03"),
            ("2025-01-06T14:30:00", True, None),
            ("2025-01-06T20:59:00", True, None),
            ("2025-01-06T21:00:00", None, "2025-01-06"),
            ("2025-07-03T16:59:00", True, None),
            ("2025-07-03T17:00:00", None, "2025-07-03"),
            ("2025-07-04T18:00:00", None, "2025-07-03"),
            ("2025-07-06T18:00:00", None, "2025-07-03"),
            ("2025-03-07T14:30:00", True, None),
            ("2025-03-10T13:29:00", None, "2025-03-07"),
            ("2025-03-10T13:30:00", True, None),
            ("2025-03-10T20:00:00", None, "2025-03-10"),
        ]
        for zeit, is_open, last_date in cases:
            with self.subTest(zeit=zeit):
                session, last = fetch.handelszeiten(moment(zeit))
                self.assertEqual(session is not None, bool(is_open))
                self.assertEqual(last.isoformat() if last else None, last_date)

    @patch.object(fetch, "fred_kurs", return_value=1)
    @patch.object(fetch, "yahoo_kurs", return_value=2)
    def test_auswahl(self, yahoo, fred):
        self.assertEqual(fetch.kurs_abrufen(moment("2025-07-03T16:00:00")), 2)
        fred.assert_not_called()
        self.assertEqual(fetch.kurs_abrufen(moment("2025-07-04T16:00:00")), 1)
        self.assertEqual(fred.call_args.args[0].isoformat(), "2025-07-03")


class YahooTests(unittest.TestCase):
    def setUp(self):
        self.now = moment("2025-01-06T20:00:00")
        self.session = fetch.handelszeiten(self.now)[0]
        clock = patch.object(fetch, "datetime")
        self.addCleanup(clock.stop)
        clock.start().now.return_value = self.now

    @patch.object(fetch.yf, "Ticker")
    def test_zeit_und_kurs(self, ticker):
        for timestamp, value, valid in [
            ("2025-01-06T19:00:00Z", 6000, True),
            ("2025-01-06T18:59:59Z", 6000, False),
            ("2025-01-06T20:00:01Z", 6000, False),
            ("2025-01-06T19:59:00Z", float("nan"), False),
            ("2025-01-06T19:59:00Z", float("inf"), False),
            ("2025-01-06T19:59:00Z", 0, False),
            ("2025-01-06T19:59:00", 6000, False),
        ]:
            with self.subTest(timestamp=timestamp, value=value):
                ticker.return_value.history.return_value = yahoo_data(timestamp, value)
                if valid:
                    with redirect_stdout(io.StringIO()) as output:
                        self.assertEqual(fetch.yahoo_kurs(self.session), 6000)
                    self.assertIn("Yahoo Finance", output.getvalue())
                    self.assertIn("2025-01-06", output.getvalue())
                else:
                    with self.assertRaises(fetch.Datenfehler):
                        fetch.yahoo_kurs(self.session)
        ticker.assert_called_with("^GSPC")

    @patch.object(fetch.yf, "Ticker")
    def test_leere_daten_und_netzwerkfehler(self, ticker):
        ticker.return_value.history.return_value = pd.DataFrame()
        with self.assertRaises(fetch.Datenfehler):
            fetch.yahoo_kurs(self.session)
        ticker.return_value.history.side_effect = RuntimeError("sensitive exception")
        with self.assertRaises(fetch.Datenfehler) as error:
            fetch.yahoo_kurs(self.session)
        self.assertNotIn("sensitive exception", str(error.exception))

    @patch.object(fetch.yf, "Ticker")
    def test_alter_nach_netzwerkabruf_pruefen(self, ticker):
        def delayed_history(**kwargs):
            fetch.datetime.now.return_value = moment("2025-01-06T20:01:00")
            return yahoo_data("2025-01-06T19:00:00Z")

        ticker.return_value.history.side_effect = delayed_history
        with self.assertRaises(fetch.Datenfehler):
            fetch.yahoo_kurs(self.session)


class FredTests(unittest.TestCase):
    def setUp(self):
        self.date = datetime(2025, 7, 3).date()
        self.env = patch.dict(os.environ, {"FRED_API_KEY": "test-key"}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)

    @patch.object(fetch, "urlopen")
    def test_aktueller_schluss(self, urlopen):
        urlopen.return_value = fred_response("2025-07-03")
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(fetch.fred_kurs(self.date), 6000.5)
        self.assertIn("FRED", output.getvalue())
        self.assertIn("2025-07-03", output.getvalue())
        self.assertIn("observation_start=2025-07-03", urlopen.call_args.args[0])

    @patch.object(fetch, "urlopen")
    def test_fehlender_alter_oder_ungueltiger_schluss(self, urlopen):
        for response in [
            fred_response("2025-07-02"),
            fred_response("2025-07-03", "."),
            fred_response("2025-07-03", "NaN"),
            io.BytesIO(b'{"observations": []}'),
            io.BytesIO(b'{"error_message": "test-key"}'),
            io.BytesIO(b"not json"),
        ]:
            with self.subTest(response=response):
                urlopen.return_value = response
                with self.assertRaises(fetch.Datenfehler) as error:
                    fetch.fred_kurs(self.date)
                self.assertNotIn("test-key", str(error.exception))

    @patch.object(fetch, "urlopen")
    def test_api_fehler_und_fehlender_schluessel(self, urlopen):
        urlopen.side_effect = RuntimeError("https://example.invalid/?api_key=test-key")
        with self.assertRaises(fetch.Datenfehler) as error:
            fetch.fred_kurs(self.date)
        self.assertNotIn("test-key", str(error.exception))
        del os.environ["FRED_API_KEY"]
        with self.assertRaisesRegex(fetch.Datenfehler, "FRED_API_KEY"):
            fetch.fred_kurs(self.date)


class CsvTests(unittest.TestCase):
    def test_initialisierung_und_anhaengen(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "data.csv"
            for existing in (None, b"", b"header\nold,row\n", b"header\nold,row"):
                with self.subTest(existing=existing):
                    if path.exists():
                        path.unlink()
                    if existing is not None:
                        path.write_bytes(existing)
                    fetch.csv_anhaengen(path, 6000.5, 15.25, moment("2025-07-03T17:02:00"))
                    with path.open(newline="", encoding="utf-8") as file:
                        rows = list(csv.reader(file))
                    if not existing:
                        self.assertEqual(rows[0], ["Datum", "Uhrzeit", "Kurs S&P500", "VIX S&P500"])
                        self.assertEqual(len(rows), 2)
                    else:
                        self.assertEqual(rows[0], ["header"])
                        self.assertEqual(rows[-1], ["old", "row"])
                        self.assertEqual(len(rows), 3)
                    self.assertEqual(rows[1], ["03-07-2025", "17:02", "6000.5", "15.25"])

    def test_keine_aenderung_bei_fehler_und_utc_zeit_nach_abruf(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "data.csv"
            path.write_bytes(b"existing")
            with patch.object(fetch, "Path", return_value=path), \
                 patch.object(fetch, "kurs_abrufen", side_effect=fetch.Datenfehler("fehlend")), \
                 redirect_stderr(io.StringIO()):
                self.assertEqual(fetch.main(), 1)
            self.assertEqual(path.read_bytes(), b"existing")
            with patch.object(fetch, "Path", return_value=path), \
                 patch.object(fetch, "kurs_abrufen", side_effect=[6000, 15.5]), \
                 patch.object(fetch, "datetime") as clock:
                clock.now.side_effect = [moment("2025-07-03T17:00:00"), moment("2025-07-03T17:00:30"), moment("2025-07-03T17:01:00")]
                self.assertEqual(fetch.main(), 0)
                self.assertEqual(clock.now.call_args_list[2].args, (UTC,))
            self.assertTrue(path.read_bytes().startswith(b"existing\r\n03-07-2025,17:01,6000,15.5\r\n"))


if __name__ == "__main__":
    unittest.main()
