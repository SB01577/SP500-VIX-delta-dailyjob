from datetime import datetime, timedelta, timezone
import math
import numpy as np
import pandas as pd
import yfinance as yf


def extract_close(df: pd.DataFrame, ticker: str) -> pd.Series:
    if df is None or df.empty:
        raise RuntimeError(f"Keine Daten für {ticker} erhalten.")

    if isinstance(df.columns, pd.MultiIndex):
        if ("Close", ticker) in df.columns:
            series = df[("Close", ticker)]
        elif "Close" in df.columns.get_level_values(0):
            series = df["Close"].iloc[:, 0]
        else:
            raise RuntimeError(f"Keine Close-Spalte in MultiIndex für {ticker}.")
    else:
        if "Close" not in df.columns:
            raise RuntimeError(f"Keine Close-Spalte für {ticker}.")
        series = df["Close"]

    series = pd.to_numeric(series, errors="coerce")
    series.index = pd.to_datetime(series.index).tz_localize(None)
    return series


def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def bs_greeks(
    spot: float,
    strike: float,
    time_to_expiry_years: float,
    rate: float,
    iv: float,
    option_type: str,
) -> tuple[float, float]:
    """Berechnet Black-Scholes Delta und Gamma; gibt (nan, nan) bei ungültigen Inputs zurück."""
    if (
        spot <= 0
        or strike <= 0
        or time_to_expiry_years <= 0
        or iv <= 0
        or any(math.isnan(v) or math.isinf(v) for v in (spot, strike, time_to_expiry_years, rate, iv))
    ):
        return (math.nan, math.nan)

    sqrt_t = math.sqrt(time_to_expiry_years)
    d1 = (math.log(spot / strike) + (rate + 0.5 * iv * iv) * time_to_expiry_years) / (iv * sqrt_t)
    gamma = norm_pdf(d1) / (spot * iv * sqrt_t)

    if option_type == "call":
        delta = norm_cdf(d1)
    elif option_type == "put":
        delta = norm_cdf(d1) - 1.0
    else:
        return (math.nan, math.nan)

    return (delta, gamma)


def fetch_atm_greeks_proxy(proxy_ticker: str = "SPY", risk_free_rate: float = 0.04) -> dict:
    """
    Versucht, aus der nächstliegenden Verfallskette eines Proxy-ETFs (z. B. SPY)
    ungefähre ATM-Delta- und Gamma-Werte zu bestimmen.
    Fällt bei fehlenden/ungültigen Daten sauber auf NaN zurück.
    """
    result = {
        "Options_Proxy": proxy_ticker,
        "Options_Expiry": "",
        "Options_Status": "missing",
        "Proxy_Spot": math.nan,
        "ATM_Call_Delta": math.nan,
        "ATM_Call_Gamma": math.nan,
        "ATM_Put_Delta": math.nan,
        "ATM_Put_Gamma": math.nan,
        "Net_ATM_Gamma_Proxy": math.nan,
    }

    try:
        ticker_obj = yf.Ticker(proxy_ticker)
        expirations = getattr(ticker_obj, "options", None) or []
        if not expirations:
            result["Options_Status"] = "no_expirations"
            return result

        hist = ticker_obj.history(period="5d")
        if hist is None or hist.empty or "Close" not in hist.columns:
            result["Options_Status"] = "no_spot"
            return result

        spot = float(pd.to_numeric(hist["Close"], errors="coerce").dropna().iloc[-1])
        result["Proxy_Spot"] = round(spot, 4)

        now_utc = datetime.now(timezone.utc)
        chosen_expiry = None
        time_to_expiry = 0.0

        # Bevorzuge Verfälle mit mindestens 1 Tag Restlaufzeit
        for exp_str in expirations:
            try:
                exp_dt = datetime.strptime(exp_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
                days = (exp_dt - now_utc).total_seconds() / 86400.0
                if days >= 1.0:
                    chosen_expiry = exp_str
                    time_to_expiry = days / 365.0
                    break
            except ValueError:
                continue

        if not chosen_expiry:
            result["Options_Status"] = "no_valid_expiry"
            return result

        chain = ticker_obj.option_chain(chosen_expiry)
        calls = getattr(chain, "calls", None)
        puts = getattr(chain, "puts", None)
        if calls is None or puts is None or calls.empty or puts.empty:
            result["Options_Status"] = "empty_chain"
            return result

        result["Options_Expiry"] = chosen_expiry

        # Nächsten Strike zum Spot (ATM) wählen
        calls = calls.copy()
        puts = puts.copy()
        calls["strike"] = pd.to_numeric(calls["strike"], errors="coerce")
        puts["strike"] = pd.to_numeric(puts["strike"], errors="coerce")
        calls["impliedVolatility"] = pd.to_numeric(calls.get("impliedVolatility"), errors="coerce")
        puts["impliedVolatility"] = pd.to_numeric(puts.get("impliedVolatility"), errors="coerce")

        calls_valid = calls.dropna(subset=["strike"])
        puts_valid = puts.dropna(subset=["strike"])
        if calls_valid.empty or puts_valid.empty:
            result["Options_Status"] = "invalid_strikes"
            return result

        call_row = calls_valid.iloc[(calls_valid["strike"] - spot).abs().argsort().iloc[0]]
        put_row = puts_valid.iloc[(puts_valid["strike"] - spot).abs().argsort().iloc[0]]

        call_iv = float(call_row["impliedVolatility"]) if pd.notna(call_row["impliedVolatility"]) else math.nan
        put_iv = float(put_row["impliedVolatility"]) if pd.notna(put_row["impliedVolatility"]) else math.nan

        call_delta, call_gamma = bs_greeks(
            spot=spot,
            strike=float(call_row["strike"]),
            time_to_expiry_years=time_to_expiry,
            rate=risk_free_rate,
            iv=call_iv,
            option_type="call",
        )
        put_delta, put_gamma = bs_greeks(
            spot=spot,
            strike=float(put_row["strike"]),
            time_to_expiry_years=time_to_expiry,
            rate=risk_free_rate,
            iv=put_iv,
            option_type="put",
        )

        # Falls direkte Griechen-Spalten existieren würden, optional nutzen; sonst BS-Proxy
        if "delta" in call_row and pd.notna(call_row["delta"]):
            call_delta = float(call_row["delta"])
        if "gamma" in call_row and pd.notna(call_row["gamma"]):
            call_gamma = float(call_row["gamma"])
        if "delta" in put_row and pd.notna(put_row["delta"]):
            put_delta = float(put_row["delta"])
        if "gamma" in put_row and pd.notna(put_row["gamma"]):
            put_gamma = float(put_row["gamma"])

        result["ATM_Call_Delta"] = call_delta
        result["ATM_Call_Gamma"] = call_gamma
        result["ATM_Put_Delta"] = put_delta
        result["ATM_Put_Gamma"] = put_gamma

        if not (math.isnan(call_gamma) and math.isnan(put_gamma)):
            call_oi = float(call_row["openInterest"]) if "openInterest" in call_row and pd.notna(call_row["openInterest"]) else 0.0
            put_oi = float(put_row["openInterest"]) if "openInterest" in put_row and pd.notna(put_row["openInterest"]) else 0.0
            c_g = 0.0 if math.isnan(call_gamma) else call_gamma
            p_g = 0.0 if math.isnan(put_gamma) else put_gamma
            result["Net_ATM_Gamma_Proxy"] = (c_g * call_oi) - (p_g * put_oi)

        has_any = any(
            not math.isnan(result[k])
            for k in ("ATM_Call_Delta", "ATM_Call_Gamma", "ATM_Put_Delta", "ATM_Put_Gamma")
        )
        result["Options_Status"] = "ok_bs_proxy" if has_any else "missing_iv_or_greeks"
        return result

    except Exception as exc:
        result["Options_Status"] = f"error:{type(exc).__name__}"
        return result


def main() -> None:
    end_dt = datetime.now(timezone.utc) + timedelta(days=1)
    start_dt = end_dt - timedelta(days=5 * 365 + 10)

    sp500_raw = yf.download(
        "^GSPC",
        start=start_dt.strftime("%Y-%m-%d"),
        end=end_dt.strftime("%Y-%m-%d"),
        auto_adjust=False,
        progress=False,
    )
    vix_raw = yf.download(
        "^VIX",
        start=start_dt.strftime("%Y-%m-%d"),
        end=end_dt.strftime("%Y-%m-%d"),
        auto_adjust=False,
        progress=False,
    )

    sp500_close = extract_close(sp500_raw, "^GSPC")
    vix_close = extract_close(vix_raw, "^VIX")

    df = pd.DataFrame(
        {
            "SP500_Close": sp500_close,
            "VIX_Close": vix_close,
        }
    ).sort_index()

    df = df.dropna(how="any")
    if df.empty:
        raise RuntimeError("Zusammengeführter Datensatz ist leer.")

    df["SP500_Return_Pct"] = (df["SP500_Close"].pct_change() * 100).round(2)
    df["VIX_SP500_Ratio"] = (df["VIX_Close"] / df["SP500_Close"]).round(6)

    # Neue Options-Spalten initialisieren (damit historische Zeilen sauber leer bleiben)
   # Neue Options-Spalten initialisieren
# Textspalten erhalten den Datentyp object,
# numerische Spalten den Datentyp float64.

text_cols = [
    "Options_Proxy",
    "Options_Expiry",
    "Options_Status",
]

numeric_cols = [
    "Proxy_Spot",
    "ATM_Call_Delta",
    "ATM_Call_Gamma",
    "ATM_Put_Delta",
    "ATM_Put_Gamma",
    "Net_ATM_Gamma_Proxy",
]

greek_cols = text_cols + numeric_cols

for col in text_cols:
    if col not in df.columns:
        df[col] = pd.Series(index=df.index, dtype="object")

for col in numeric_cols:
    if col not in df.columns:
        df[col] = np.nan

    greeks = fetch_atm_greeks_proxy(proxy_ticker="SPY", risk_free_rate=0.04)
    latest_date = df.index[-1]

    for col in greek_cols:
        df.loc[latest_date, col] = greeks[col]

    df.index.name = "Date"
    output_file = "sp500_vix_tagesdaten.csv"
    df.to_csv(output_file, float_format="%.6f")

    print(
        f"OK: {len(df)} Zeilen in {output_file} gespeichert "
        f"(Stand {latest_date.strftime('%Y-%m-%d')}: S&P 500={df.loc[latest_date, 'SP500_Close']:.2f}, "
        f"VIX={df.loc[latest_date, 'VIX_Close']:.2f}, Options_Status={greeks['Options_Status']})."
    )


if __name__ == "__main__":
    main()
