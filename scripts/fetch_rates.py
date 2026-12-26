import json
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

TROY_OUNCE_GRAMS = 31.1034768
TCMB_URL = "https://www.tcmb.gov.tr/kurlar/today.xml"
CDN_BASES = [
    "https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies",
    "https://latest.currency-api.pages.dev/v1/currencies",
]
TARGET_CURRENCIES = [
    "USD", "EUR", "CHF", "GBP", "JPY",
    "SAR", "AUD", "CAD", "RUB", "AZN",
    "CNY", "RON", "AED", "BGN", "KWD",
]
HEADERS = {"User-Agent": "VaktindeRatesBot/1.0 (+https://github.com/mahir2772/vaktinde-rates)"}
OUTPUT_PATH = Path(__file__).resolve().parent.parent / "docs" / "rates.json"


def http_get_bytes(url: str, timeout: int = 15) -> bytes:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status}: {url}")
        return resp.read()


def fetch_currency_api(code: str) -> dict:
    last_err = None
    for base in CDN_BASES:
        url = f"{base}/{code.lower()}.json"
        try:
            return json.loads(http_get_bytes(url).decode("utf-8"))
        except Exception as exc:
            last_err = exc
    raise RuntimeError(f"currency-api ({code}) alinamadi: {last_err}")


def fetch_tcmb_currencies() -> dict[str, float]:
    rates: dict[str, float] = {}
    try:
        xml_bytes = http_get_bytes(TCMB_URL)
        root = ET.fromstring(xml_bytes)
        for cur in root.findall("Currency"):
            code = (cur.attrib.get("CurrencyCode") or "").strip().upper()
            if code not in TARGET_CURRENCIES:
                continue
            unit_text = (cur.findtext("Unit") or "1").strip()
            selling_text = (cur.findtext("ForexSelling") or "").strip()
            buying_text = (cur.findtext("ForexBuying") or "").strip()
            raw_val = selling_text or buying_text
            if not raw_val:
                continue
            unit = float(unit_text.replace(",", "."))
            val = float(raw_val.replace(",", "."))
            if unit > 0 and val > 0:
                rates[code] = round(val / unit, 4)
    except Exception as exc:
        print(f"Uyari: TCMB okunamadi, yedek kaynaga geciliyor ({exc})", file=sys.stderr)
    return rates


def main() -> int:
    currencies = fetch_tcmb_currencies()
    tcmb_count = len(currencies)

    # Eksik dovizleri yedek CDN'den tamamla
    missing = [c for c in TARGET_CURRENCIES if c not in currencies]
    if missing:
        try_data = fetch_currency_api("try").get("try", {})
        for code in missing:
            inv = try_data.get(code.lower())
            if isinstance(inv, (int, float)) and inv > 0:
                currencies[code] = round(1.0 / float(inv), 4)

    # 24 ayar gram altin ve gram gumus (spot ons / 31.1034768)
    xau_try = fetch_currency_api("xau").get("xau", {}).get("try")
    xag_try = fetch_currency_api("xag").get("xag", {}).get("try")

    if not isinstance(xau_try, (int, float)) or xau_try <= 0:
        raise RuntimeError(f"Gecersiz XAU verisi: {xau_try}")
    if not isinstance(xag_try, (int, float)) or xag_try <= 0:
        raise RuntimeError(f"Gecersiz XAG verisi: {xag_try}")

    gold_24k_gram = round(float(xau_try) / TROY_OUNCE_GRAMS, 2)
    silver_gram = round(float(xag_try) / TROY_OUNCE_GRAMS, 2)

    # Guvenlik dogrulamasi: sacma deger gelirse canli dosyayi bozma
    if not (500.0 <= gold_24k_gram <= 500000.0):
        raise RuntimeError(f"Altin fiyati sinir disi: {gold_24k_gram}")
    if not (5.0 <= silver_gram <= 50000.0):
        raise RuntimeError(f"Gumus fiyati sinir disi: {silver_gram}")
    if "USD" not in currencies or "EUR" not in currencies:
        raise RuntimeError("Temel doviz kurlari (USD/EUR) eksik")
    if len(currencies) < 12:
        raise RuntimeError(f"Yetersiz doviz sayisi: {len(currencies)}")

    ordered_currencies = {c: currencies[c] for c in TARGET_CURRENCIES if c in currencies}

    payload = {
        "version": 1,
        "updatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "base": "TRY",
        "sources": {
            "fx": "TCMB + exchange-api" if tcmb_count > 0 else "exchange-api",
            "metals": "exchange-api (XAU/XAG)",
        },
        "metals": {
            "gold24kGram": gold_24k_gram,
            "silverGram": silver_gram,
        },
        "currencies": ordered_currencies,
    }

    # Eski dosyayla fiyatlar birebir ayniysa (ornegin hafta sonu) gereksiz commit atma
    if OUTPUT_PATH.exists():
        try:
            old = json.loads(OUTPUT_PATH.read_text(encoding="utf-8"))
            if old.get("metals") == payload["metals"] and old.get("currencies") == payload["currencies"]:
                print("Kurlar degismedi, dosya korundu.")
                return 0
        except Exception:
            pass

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Guncellendi -> {OUTPUT_PATH}")
    print(f"Altin 24K: {gold_24k_gram} TRY | Gumus: {silver_gram} TRY | Doviz: {len(ordered_currencies)} adet (TCMB: {tcmb_count})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())