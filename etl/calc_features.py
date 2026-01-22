import os
import math
import numpy as np
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sklearn.neighbors import BallTree
from sklearn.preprocessing import StandardScaler
from sklearn.cluster import KMeans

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

EARTH_R = 6371000.0  # meters
RADII = [200, 500, 800, 1000]

def fetch_points(sql: str):
    with engine.begin() as conn:
        rows = conn.execute(text(sql)).mappings().all()
    return rows

def to_radians_latlon(rows, lat_key="lat", lon_key="lon"):
    # BallTree expects [lat, lon] in radians
    arr = np.array([[float(r[lat_key]), float(r[lon_key])] for r in rows], dtype=np.float64)
    return np.deg2rad(arr)

def main():
    print("Loading houses...")
    houses = fetch_points("""
        SELECT unom, lon, lat
        FROM houses
        WHERE lon IS NOT NULL AND lat IS NOT NULL
    """)
    print("houses:", len(houses))

    print("Loading bus stops...")
    stops = fetch_points("""
        SELECT id, lon, lat
        FROM bus_stops
        WHERE lon IS NOT NULL AND lat IS NOT NULL
    """)
    print("stops:", len(stops))

    print("Loading metro...")
    metro = fetch_points("""
        SELECT id, lon, lat
        FROM metro_stations
        WHERE lon IS NOT NULL AND lat IS NOT NULL
    """)
    print("metro:", len(metro))

    if len(houses) == 0 or len(stops) == 0:
        raise RuntimeError("Нет домов/остановок с координатами — проверь БД.")

    # Build trees
    stops_rad = to_radians_latlon(stops)
    tree_stops = BallTree(stops_rad, metric="haversine")

    tree_metro = None
    if len(metro) > 0:
        metro_rad = to_radians_latlon(metro)
        tree_metro = BallTree(metro_rad, metric="haversine")

    # Houses array
    houses_rad = to_radians_latlon(houses)

    # 1) nearest stop distance
    print("Computing nearest stop distances...")
    dist_stop, _ = tree_stops.query(houses_rad, k=1)
    dist_stop_m = dist_stop[:, 0] * EARTH_R

    # 2) stop densities in radii
    print("Computing stop counts in radii...")
    counts = {}
    for r in RADII:
        ind = tree_stops.query_radius(houses_rad, r=r / EARTH_R)
        counts[r] = np.array([len(x) for x in ind], dtype=np.int32)

    # 3) nearest metro distance
    if tree_metro is not None:
        print("Computing nearest metro distances...")
        dist_m, _ = tree_metro.query(houses_rad, k=1)
        dist_metro_m = dist_m[:, 0] * EARTH_R
    else:
        print("Metro has 0 points with coords -> dist_metro_m will be NULL")
        dist_metro_m = np.array([np.nan] * len(houses), dtype=np.float64)

    # Build feature matrix (for clustering)
    # If metro is missing, we cluster only by stops metrics.
    X_list = [
        dist_stop_m,
        counts[500],
        counts[1000],
    ]
    use_metro = np.isfinite(dist_metro_m).all()
    if use_metro:
        X_list.insert(1, dist_metro_m)

    X = np.vstack(X_list).T.astype(np.float64)

    # Scale + KMeans
    print("Clustering (KMeans, k=3)...")
    scaler = StandardScaler()
    Xs = scaler.fit_transform(X)

    km = KMeans(n_clusters=3, n_init=10, random_state=42)
    cluster = km.fit_predict(Xs).astype(np.int32)

    # IMPORTANT: make cluster ordering meaningful: 0=best, 2=worst (by dist_stop_m)
    # We reorder clusters by avg dist_stop
    means = []
    for c in range(3):
        means.append((c, float(dist_stop_m[cluster == c].mean())))
    means.sort(key=lambda t: t[1])  # smaller dist => better
    remap = {old: new for new, (old, _) in enumerate(means)}
    cluster_ordered = np.array([remap[int(c)] for c in cluster], dtype=np.int32)

    # Prepare rows for DB
    print("Writing house_features...")
    rows_out = []
    for i, h in enumerate(houses):
        rows_out.append({
            "unom": int(h["unom"]),
            "dist_stop_m": float(dist_stop_m[i]),
            "dist_metro_m": None if not np.isfinite(dist_metro_m[i]) else float(dist_metro_m[i]),
            "stops_200": int(counts[200][i]),
            "stops_500": int(counts[500][i]),
            "stops_800": int(counts[800][i]),
            "stops_1000": int(counts[1000][i]),
            "cluster_id": int(cluster_ordered[i]),
        })

    sql = text("""
        INSERT INTO house_features
          (unom, dist_stop_m, dist_metro_m, stops_200, stops_500, stops_800, stops_1000, cluster_id)
        VALUES
          (:unom, :dist_stop_m, :dist_metro_m, :stops_200, :stops_500, :stops_800, :stops_1000, :cluster_id)
        ON DUPLICATE KEY UPDATE
          dist_stop_m = VALUES(dist_stop_m),
          dist_metro_m = VALUES(dist_metro_m),
          stops_200 = VALUES(stops_200),
          stops_500 = VALUES(stops_500),
          stops_800 = VALUES(stops_800),
          stops_1000 = VALUES(stops_1000),
          cluster_id = VALUES(cluster_id);
    """)

    with engine.begin() as conn:
        batch = 2000
        for i in range(0, len(rows_out), batch):
            conn.execute(sql, rows_out[i:i+batch])

    print("DONE. Features rows:", len(rows_out))

if __name__ == "__main__":
    main()
