import os
import math
import pymysql
import numpy as np
from dotenv import load_dotenv
from sklearn.neighbors import BallTree

load_dotenv()

def db():
    return pymysql.connect(
        host=os.getenv("MYSQL_HOST", "localhost"),
        port=int(os.getenv("MYSQL_PORT", "3306")),
        user=os.getenv("MYSQL_USER", "root"),
        password=os.getenv("MYSQL_PASSWORD", ""),
        database=os.getenv("MYSQL_DB", "mos_transport"),
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=True
    )

EARTH_R = 6371000.0  # meters

def main():
    con = db()
    try:
        with con.cursor() as cur:
            # 1) метро
            cur.execute("""
                SELECT lon, lat
                FROM metro_stations
                WHERE lon IS NOT NULL AND lat IS NOT NULL
            """)
            metro = cur.fetchall()

            if not metro:
                print("Нет станций метро с координатами в metro_stations")
                return

            metro_rad = np.radians(np.array([[m["lat"], m["lon"]] for m in metro], dtype=float))
            tree = BallTree(metro_rad, metric="haversine")

            # 2) дома (берём только те, что есть в house_features)
            cur.execute("""
                SELECT f.unom, h.lon, h.lat
                FROM house_features f
                JOIN houses h ON h.unom = f.unom
                WHERE h.lon IS NOT NULL AND h.lat IS NOT NULL
            """)
            rows = cur.fetchall()

        print("Домов:", len(rows), "Метро:", len(metro))

        BATCH = 5000
        con2 = db()
        try:
            with con2.cursor() as cur2:
                for i in range(0, len(rows), BATCH):
                    batch = rows[i:i+BATCH]
                    pts = np.radians(np.array([[r["lat"], r["lon"]] for r in batch], dtype=float))

                    dist_rad, _ = tree.query(pts, k=1)
                    dist_m = (dist_rad[:, 0] * EARTH_R).astype(float)

                    upd = [(float(dist_m[j]), int(batch[j]["unom"])) for j in range(len(batch))]

                    cur2.executemany("""
                        UPDATE house_features
                        SET dist_metro_m = %s
                        WHERE unom = %s
                    """, upd)

                    if (i // BATCH) % 10 == 0:
                        print(f"Обработано {i}/{len(rows)}")

        finally:
            con2.close()

        print("Готово ✅")
    finally:
        con.close()

if __name__ == "__main__":
    main()
