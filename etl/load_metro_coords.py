import json
import os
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

GEOJSON_PATH = "export.geojson"

def main():
    if not os.path.exists(GEOJSON_PATH):
        raise FileNotFoundError(f"Не найден {GEOJSON_PATH}. Положи файл в папку etl.")

    with open(GEOJSON_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)

    feats = data.get("features", [])
    rows = []
    seen = set()

    for ft in feats:
        props = ft.get("properties") or {}
        geom = ft.get("geometry") or {}
        if geom.get("type") != "Point":
            continue

        coords = geom.get("coordinates")
        if not coords or len(coords) < 2:
            continue

        lon, lat = coords[0], coords[1]

        # Overpass/OSM: name often stored in properties["tags"]["name"] or properties["name"]
        tags = props.get("tags") or {}
        name = tags.get("name") or props.get("name")

        if not name:
            continue

        name = str(name).strip()
        if name in seen:
            continue
        seen.add(name)

        rows.append({"name": name, "lon": float(lon), "lat": float(lat)})

    print(f"Parsed metro coords: {len(rows)}")

    sql = text("""
        INSERT INTO metro_coords (name, lon, lat)
        VALUES (:name, :lon, :lat)
        ON DUPLICATE KEY UPDATE
          lon = VALUES(lon),
          lat = VALUES(lat);
    """)

    with engine.begin() as conn:
        batch = 2000
        for i in range(0, len(rows), batch):
            conn.execute(sql, rows[i:i+batch])

    print("Inserted/updated metro_coords successfully.")

if __name__ == "__main__":
    main()
