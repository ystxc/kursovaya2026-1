import os
import json
import time
import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

load_dotenv()

API_KEY = os.getenv("MOS_API_KEY", "")
BASE = "https://apidata.mos.ru/v1"
OUT_DIR = os.path.join("..", "data", "raw")
os.makedirs(OUT_DIR, exist_ok=True)

DATASETS = [
    ("metro", 1488),
    ("bus_stops", 60662),
    ("houses", 60562),
]

TOP = 1000  # API limitation: $top <= 1000

# Different "empty batch" tolerance:
# - metro / stops: empty means end, so confirm fast
# - houses: empty can be temporary, so confirm longer
EMPTY_LIMIT = {
    "metro": 2,
    "bus_stops": 2,
    "houses": 20
}

def make_session():
    s = requests.Session()
    retry = Retry(
        total=30,
        connect=30,
        read=30,
        backoff_factor=1.0,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=10, pool_maxsize=10)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    return s

SESSION = make_session()

def out_path(name, ds_id):
    return os.path.join(OUT_DIR, f"{name}_{ds_id}.geojson")

def load_existing(path):
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data.get("features", []) or []
    except Exception:
        backup = path + ".broken"
        os.replace(path, backup)
        print(f"Existing file was corrupted. Moved to: {backup}")
        return []

def save_features(path, features):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": features}, f, ensure_ascii=False)
    os.replace(tmp, path)

def fetch_all(name, dataset_id):
    path = out_path(name, dataset_id)
    features = load_existing(path)
    skip = len(features)
    print(f"Resuming: {path} | already have {skip} features")

    empty_streak = 0
    empty_limit = EMPTY_LIMIT.get(name, 5)

    while True:
        params = {"api_key": API_KEY, "$top": TOP, "$skip": skip}
        url = f"{BASE}/features/{dataset_id}"

        try:
            r = SESSION.get(url, params=params, timeout=(20, 180))
        except requests.exceptions.RequestException as e:
            print(f"[{name}] network error at skip={skip}: {e}. sleep 10s...")
            time.sleep(10)
            continue

        if r.status_code != 200:
            # If we ever somehow hit $top-limit error, we still won't loop forever
            txt = r.text[:200]
            print(f"[{name}] HTTP {r.status_code} at skip={skip}: {txt}  sleep 10s...")
            time.sleep(10)
            continue

        data = r.json()
        batch = data.get("features", [])

        # Sometimes API returns empty temporarily; treat differently per dataset
        if not batch:
            empty_streak += 1
            print(f"[{name}] EMPTY batch at skip={skip}. empty_streak={empty_streak}/{empty_limit}")

            if empty_streak < empty_limit:
                # shorter waits for small datasets, longer for houses automatically via higher limit
                time.sleep(min(15, 2 * empty_streak))
                continue
            else:
                print(f"[{name}] confirmed end after {empty_limit} empty batches. done.")
                break

        # got data -> reset empty streak
        empty_streak = 0

        features.extend(batch)
        skip += len(batch)

        save_features(path, features)
        print(f"[{name}] total={len(features)} (+{len(batch)})")

        # small pause to be polite
        time.sleep(0.05)

def main():
    if not API_KEY:
        print("ERROR: MOS_API_KEY is empty. Put your key into .env (MOS_API_KEY=...)")
        return

    for name, ds_id in DATASETS:
        print(f"Downloading {name} (dataset {ds_id}) ...")
        fetch_all(name, ds_id)
        path = out_path(name, ds_id)
        cnt = len(load_existing(path))
        print(f"Saved: {path} | features: {cnt}")

if __name__ == "__main__":
    main()
