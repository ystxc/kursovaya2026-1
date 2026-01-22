import os
import json
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

load_dotenv()

MYSQL_HOST = os.getenv("MYSQL_HOST", "localhost")
MYSQL_PORT = os.getenv("MYSQL_PORT", "3306")
MYSQL_DB = os.getenv("MYSQL_DB", "mos_transport")
MYSQL_USER = os.getenv("MYSQL_USER", "root")
MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "")

engine = create_engine(
    f"mysql+pymysql://{MYSQL_USER}:{MYSQL_PASSWORD}@{MYSQL_HOST}:{MYSQL_PORT}/{MYSQL_DB}?charset=utf8mb4",
    pool_pre_ping=True,
)

RAW_DIR = os.path.join("..", "data", "raw")


# ---------- utils ----------

def extract_point(feature):
    """Extract first (lon, lat) from GeoJSON coordinates (any nesting)."""
    geom = feature.get("geometry") or {}
    coords = geom.get("coordinates")
    if coords is None:
        return None

    def to_float(v):
        if isinstance(v, (int, float)):
            return float(v)
        if isinstance(v, str):
            try:
                return float(v.replace(",", "."))
            except ValueError:
                return None
        return None

    def find_pair(x, depth=0):
        if depth > 10:
            return None
        if isinstance(x, (list, tuple)):
            if len(x) >= 2:
                a = to_float(x[0])
                b = to_float(x[1])
                if a is not None and b is not None:
                    return a, b
            for item in x:
                res = find_pair(item, depth + 1)
                if res is not None:
                    return res
        return None

    return find_pair(coords)


def get_attrs(feature):
    props = feature.get("properties") or {}
    attrs = props.get("attributes") or props.get("Attributes") or {}
    if attrs is None:
        attrs = {}
    return props, attrs


def pick_value(props, attrs, candidates):
    for k in candidates:
        if k in attrs and attrs[k] not in (None, ""):
            return attrs[k]
        if k in props and props[k] not in (None, ""):
            return props[k]
    return None


def find_file(prefix):
    for fn in os.listdir(RAW_DIR):
        if fn.startswith(prefix) and fn.endswith(".geojson"):
            return os.path.join(RAW_DIR, fn)
    return None


# ---------- houses ----------

def load_houses(path):
    """Load ALL houses (by UNOM). Coordinates may be NULL."""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    rows = []
    for ft in data.get("features", []):
        props, attrs = get_attrs(ft)

        unom = pick_value(props, attrs, ["UNOM", "Unom", "unom"])
        if unom is None:
            continue

        address = pick_value(props, attrs, ["ADDRESS", "Address", "ADRES", "FULL_ADDRESS", "FULLADDRESS"])
        adm_area = pick_value(props, attrs, ["ADM_AREA", "AdmArea", "ADMINISTRATIVE_AREA"])
        district = pick_value(props, attrs, ["DISTRICT", "District"])

        pt = extract_point(ft)
        if pt:
            lon, lat = pt
        else:
            lon, lat = None, None

        rows.append({
            "unom": int(unom),
            "address": address,
            "adm_area": adm_area,
            "district": district,
            "lon": float(lon) if lon is not None else None,
            "lat": float(lat) if lat is not None else None,
        })

    print(f"HOUSES parsed rows: {len(rows)}")

    sql = text("""
        INSERT INTO houses (unom, address, adm_area, district, lon, lat)
        VALUES (:unom, :address, :adm_area, :district, :lon, :lat)
        ON DUPLICATE KEY UPDATE
          address = VALUES(address),
          adm_area = VALUES(adm_area),
          district = VALUES(district),
          lon = VALUES(lon),
          lat = VALUES(lat);
    """)

    with engine.begin() as conn:
        for i in range(0, len(rows), 5000):
            conn.execute(sql, rows[i:i+5000])


# ---------- metro ----------

def load_metro_no_geom(path):
    """Load metro stations without geometry (lon/lat = NULL)."""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    rows = []
    for ft in data.get("features", []):
        props = ft.get("properties") or {}
        attrs = props.get("attributes") or {}
        if not attrs:
            continue

        obj_id = attrs.get("ID") or attrs.get("global_id")
        name = attrs.get("Station")
        line = attrs.get("Line")

        if obj_id is None or not name:
            continue

        rows.append({
            "id": int(obj_id),
            "name": str(name),
            "line": str(line) if line else None,
            "lon": None,
            "lat": None,
        })

    print(f"metro_stations parsed rows: {len(rows)}")

    sql = text("""
        INSERT INTO metro_stations (id, name, line, lon, lat)
        VALUES (:id, :name, :line, :lon, :lat)
        ON DUPLICATE KEY UPDATE
          name = VALUES(name),
          line = VALUES(line),
          lon = VALUES(lon),
          lat = VALUES(lat);
    """)

    with engine.begin() as conn:
        for i in range(0, len(rows), 5000):
            conn.execute(sql, rows[i:i+5000])


# ---------- bus stops (FIXED) ----------

def load_bus_stops(path):
    """
    Load bus stops with correct names.
    IMPORTANT: id = global_id (stable key!)
    """
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    rows = []
    for ft in data.get("features", []):
        pt = extract_point(ft)
        if not pt:
            continue
        lon, lat = pt

        props, attrs = get_attrs(ft)

        # ВАЖНО: используем ТОЛЬКО global_id
        obj_id = attrs.get("global_id")
        if obj_id is None:
            continue

        # Название остановки
        name = pick_value(
            props,
            attrs,
            ["stop_name", "StopName", "Name", "NAME", "name", "Caption", "StationName"]
        )
        if isinstance(name, str) and name.strip() == "":
            name = None

        rows.append({
            "id": int(obj_id),
            "name": name,
            "lon": float(lon),
            "lat": float(lat),
        })

    print(f"bus_stops parsed rows: {len(rows)}")

    sql = text("""
        INSERT INTO bus_stops (id, name, lon, lat)
        VALUES (:id, :name, :lon, :lat)
        ON DUPLICATE KEY UPDATE
          name = VALUES(name),
          lon = VALUES(lon),
          lat = VALUES(lat);
    """)

    with engine.begin() as conn:
        for i in range(0, len(rows), 5000):
            conn.execute(sql, rows[i:i+5000])


# ---------- main ----------

def main():
    houses_path = find_file("houses_")
    metro_path = find_file("metro_")
    stops_path = find_file("bus_stops_")

    if not (houses_path and metro_path and stops_path):
        raise FileNotFoundError("Не найдены geojson-файлы в ../data/raw.")

    load_houses(houses_path)
    load_metro_no_geom(metro_path)
    load_bus_stops(stops_path)

    print("DONE")


if __name__ == "__main__":
    main()
