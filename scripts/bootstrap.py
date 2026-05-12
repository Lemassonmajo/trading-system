#!/usr/bin/env python3
"""
Bootstrap the trading system from a fresh clone.

Checks:
    1. Python version >= 3.11
    2. Required Python packages installed
    3. .env file exists with at least the keys we know about
    4. Connectivity to Binance public API (no auth)
    5. Connectivity to OANDA practice if OANDA_API_KEY set
    6. Connectivity to FRED if FRED_API_KEY set
    7. SQLite journal initialized
    8. DuckDB historical store reachable

Run from repo root:
    python scripts/bootstrap.py
    python scripts/bootstrap.py --download-history    # also fetch initial history
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

REQUIRED_PYTHON = (3, 11)
REPO_ROOT = Path(__file__).resolve().parent.parent

REQUIRED_PACKAGES = ["requests", "duckdb", "yaml"]  # yaml = pyyaml
OPTIONAL_PACKAGES = ["pandas", "pandas_ta", "vectorbt", "binance", "oandapyV20"]

EXPECTED_ENV_KEYS = [
    "BINANCE_TESTNET_API_KEY",
    "BINANCE_TESTNET_SECRET",
    "OANDA_API_KEY",
    "OANDA_ACCOUNT_ID",
    "OANDA_ENV",
    "FRED_API_KEY",
]


def check(label: str, ok: bool, detail: str = "") -> bool:
    mark = "OK  " if ok else "FAIL"
    print(f"  [{mark}] {label}{(': ' + detail) if detail else ''}")
    return ok


def step_python() -> bool:
    actual = sys.version_info[:2]
    ok = actual >= REQUIRED_PYTHON
    return check(f"python >= {REQUIRED_PYTHON[0]}.{REQUIRED_PYTHON[1]}",
                 ok, f"have {actual[0]}.{actual[1]}")


def step_packages() -> bool:
    all_ok = True
    for pkg in REQUIRED_PACKAGES:
        try:
            __import__(pkg)
            check(f"package: {pkg}", True)
        except ImportError:
            check(f"package: {pkg}", False, "install with pip install -r requirements.txt")
            all_ok = False
    for pkg in OPTIONAL_PACKAGES:
        try:
            __import__(pkg)
            check(f"optional: {pkg}", True)
        except ImportError:
            check(f"optional: {pkg}", False, "needed in later phases")
    return all_ok


def step_env() -> bool:
    env_path = REPO_ROOT / ".env"
    example_path = REPO_ROOT / ".env.example"
    if not env_path.exists():
        if example_path.exists():
            check(".env file", False, "missing — copy .env.example to .env and fill in")
        else:
            check(".env file", False, "missing")
        return False
    # Load .env minimally
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    missing = [k for k in EXPECTED_ENV_KEYS if not os.environ.get(k)]
    if missing:
        check(".env keys", False, f"missing: {', '.join(missing)} (optional but recommended)")
    else:
        check(".env keys", True, "all known keys present")
    return True


def step_binance_public() -> bool:
    import requests
    try:
        r = requests.get("https://api.binance.com/api/v3/ping", timeout=5)
        ok = r.status_code == 200
    except Exception as e:
        ok = False
        detail = str(e)
    else:
        detail = "reachable"
    return check("binance public api", ok, detail if ok else "unreachable")


def step_oanda() -> bool:
    if not os.environ.get("OANDA_API_KEY"):
        return check("oanda practice", True, "skipped — OANDA_API_KEY not set")
    import requests
    try:
        r = requests.get("https://api-fxpractice.oanda.com/v3/accounts",
                         headers={"Authorization": f"Bearer {os.environ['OANDA_API_KEY']}"},
                         timeout=10)
        ok = r.status_code == 200
        detail = "auth ok" if ok else f"http {r.status_code}"
    except Exception as e:
        ok = False; detail = str(e)
    return check("oanda practice", ok, detail)


def step_fred() -> bool:
    if not os.environ.get("FRED_API_KEY"):
        return check("fred api", True, "skipped — FRED_API_KEY not set")
    import requests
    try:
        r = requests.get("https://api.stlouisfed.org/fred/series",
                         params={"series_id": "DGS10",
                                 "api_key": os.environ["FRED_API_KEY"],
                                 "file_type": "json"}, timeout=10)
        ok = r.status_code == 200
        detail = "auth ok" if ok else f"http {r.status_code}"
    except Exception as e:
        ok = False; detail = str(e)
    return check("fred api", ok, detail)


def step_init_journal() -> bool:
    init_script = REPO_ROOT / "skills" / "journal" / "scripts" / "init_db.py"
    try:
        out = subprocess.run([sys.executable, str(init_script)],
                             cwd=REPO_ROOT, capture_output=True, text=True, timeout=10)
        ok = out.returncode == 0
        detail = out.stdout.strip() or out.stderr.strip()
    except Exception as e:
        ok = False; detail = str(e)
    return check("journal init", ok, detail)


def step_duckdb() -> bool:
    try:
        import duckdb
        p = REPO_ROOT / "shared" / "db" / "historical.duckdb"
        p.parent.mkdir(parents=True, exist_ok=True)
        conn = duckdb.connect(str(p))
        conn.execute("CREATE TABLE IF NOT EXISTS bootstrap_check (ts TIMESTAMP);")
        conn.close()
        return check("duckdb historical store", True, str(p))
    except Exception as e:
        return check("duckdb historical store", False, str(e))


def step_download_history(pairs: list[str]) -> bool:
    """Optional: fetch initial 30 days of 15m candles for active pairs."""
    print("\n  downloading initial 30-day window of 15m candles...")
    fetch_binance = REPO_ROOT / "skills" / "data-layer" / "scripts" / "binance_fetch.py"
    fetch_oanda   = REPO_ROOT / "skills" / "data-layer" / "scripts" / "oanda_fetch.py"
    duckdb_path = REPO_ROOT / "shared" / "db" / "historical.duckdb"
    all_ok = True
    for p in pairs:
        if p.endswith("USDT"):
            cmd = [sys.executable, str(fetch_binance),
                   "--pair", p, "--interval", "15m", "--limit", "1000",
                   "--output", str(duckdb_path)]
        else:
            cmd = [sys.executable, str(fetch_oanda),
                   "--pair", p, "--granularity", "M15", "--count", "1000",
                   "--output", str(duckdb_path)]
        try:
            out = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=30)
            ok = out.returncode == 0
            detail = out.stdout.strip().split("\n")[-1] if out.stdout else out.stderr.strip()
        except Exception as e:
            ok = False; detail = str(e)
        check(f"history: {p}", ok, detail)
        all_ok = all_ok and ok
    return all_ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--download-history", action="store_true",
                    help="also fetch initial 30 days of 15m history for active pairs")
    args = ap.parse_args()

    print("=" * 60)
    print("Trading System Bootstrap")
    print("=" * 60)

    print("\n[1/7] python version")
    py_ok = step_python()
    print("\n[2/7] python packages")
    pkg_ok = step_packages()
    print("\n[3/7] environment variables")
    env_ok = step_env()
    print("\n[4/7] binance public api")
    binance_ok = step_binance_public()
    print("\n[5/7] oanda practice")
    oanda_ok = step_oanda()
    print("\n[6/7] fred api")
    fred_ok = step_fred()
    print("\n[7/7] data stores")
    db_ok = step_init_journal() and step_duckdb()

    if args.download_history and binance_ok:
        print("\n[bonus] initial history")
        step_download_history(["BTCUSDT", "EUR_USD", "XAU_USD"])

    print("\n" + "=" * 60)
    critical_ok = py_ok and pkg_ok and binance_ok and db_ok
    if critical_ok:
        print("BOOTSTRAP OK — critical checks passed.")
        print("Next: configure .env (if not yet) and run with --download-history")
    else:
        print("BOOTSTRAP INCOMPLETE — see FAIL lines above.")
    print("=" * 60)
    sys.exit(0 if critical_ok else 1)


if __name__ == "__main__":
    main()
