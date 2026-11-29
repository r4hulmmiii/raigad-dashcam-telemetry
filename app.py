import os
import glob
import math
from datetime import datetime, timedelta
import pandas as pd
from flask import Flask, render_template, jsonify, send_from_directory

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
VIDEO_DIR = os.path.join(BASE_DIR, "preview_videos")


def haversine_km(lat1, lon1, lat2, lon2):
    """Calculate distance in km between two GPS points."""
    radius_km = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius_km * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def calculate_trip_distance_km(group):
    """Add up segment distances for a single trip."""
    coords = group[["Lat", "Lon"]].to_numpy()
    total_km = 0.0
    for i in range(1, len(coords)):
        total_km += haversine_km(coords[i - 1][0], coords[i - 1][1], coords[i][0], coords[i][1])
    return round(total_km, 2)


def pick_gps_csv_file():
    """Safely choose the GPS CSV file from the project folder."""
    csv_files = sorted(glob.glob(os.path.join(BASE_DIR, "*.csv")))
    if not csv_files:
        raise FileNotFoundError("No CSV file found in the project folder.")

    for path in csv_files:
        fname = os.path.basename(path).lower()
        if "gps" in fname:
            return path
    return csv_files[0]


def load_gps_data():
    """Read the GPS CSV file and keep only valid RMC records."""
    chosen_csv = pick_gps_csv_file()
    df = pd.read_csv(chosen_csv)

    df = df[(df["Sentence"] == "RMC") & (df["Status"] == "A")].copy()
    df = df.dropna(subset=["Lat", "Lon"])
    df["Speed"] = pd.to_numeric(df["Speed"], errors="coerce").fillna(0.0)
    return df


def find_video_for_trip(trip_id):
    """Find matching MP4 video (handles 60-second dashcam file save offset)."""
    if not os.path.exists(VIDEO_DIR):
        return None

    nmea_time = datetime.strptime(trip_id, "%Y%m%d-%H%M%S")
    expected_video_time = nmea_time - timedelta(seconds=60)
    mp4_files = [f for f in os.listdir(VIDEO_DIR) if f.endswith(".mp4")]

    for target_time in [expected_video_time, nmea_time]:
        for fname in mp4_files:
            vid_stamp = fname.replace("CH1-", "").replace(".mp4", "")
            try:
                vid_time = datetime.strptime(vid_stamp, "%Y%m%d-%H%M%S")
                if abs((target_time - vid_time).total_seconds()) <= 15:
                    return fname
            except ValueError:
                continue

    return None


gps_df = load_gps_data()


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/api/routes")
def get_routes():
    features = []

    for filename, group in gps_df.groupby("Filename", sort=False):
        trip_id = filename.replace("CH1-", "").replace(".NMEA", "")
        coordinates = [[row["Lon"], row["Lat"]] for _, row in group.iterrows()]

        features.append({
            "type": "Feature",
            "properties": {
                "trip_id": trip_id,
                "avg_speed": round(group["Speed"].mean(), 1),
                "max_speed": round(group["Speed"].max(), 1),
                "distance_km": calculate_trip_distance_km(group),
                "points_count": int(len(group))
            },
            "geometry": {
                "type": "LineString",
                "coordinates": coordinates
            }
        })

    return jsonify({"type": "FeatureCollection", "features": features})


@app.route("/api/telemetry/<trip_id>")
def get_trip_details(trip_id):
    target_file = f"CH1-{trip_id}.NMEA"
    trip_rows = gps_df[gps_df["Filename"] == target_file].reset_index(drop=True)

    points = []
    for sec, row in trip_rows.iterrows():
        points.append({
            "sec": int(sec),
            "time": str(row["Time"]).replace("+00:00", ""),
            "lat": round(float(row["Lat"]), 6),
            "lng": round(float(row["Lon"]), 6),
            "speed": round(float(row["Speed"]), 1)
        })

    video_name = find_video_for_trip(trip_id)

    return jsonify({
        "trip_id": trip_id,
        "video_file": video_name,
        "summary": {
            "avg_speed": round(float(trip_rows["Speed"].mean()), 1) if len(trip_rows) else 0.0,
            "max_speed": round(float(trip_rows["Speed"].max()), 1) if len(trip_rows) else 0.0,
            "distance_km": calculate_trip_distance_km(trip_rows) if len(trip_rows) > 1 else 0.0,
            "duration_sec": int(len(trip_rows))
        },
        "points": points
    })


@app.route("/videos/<filename>")
def stream_video(filename):
    return send_from_directory(VIDEO_DIR, filename)


if __name__ == "__main__":
    print(f"Server ready! Loaded {gps_df['Filename'].nunique()} trips.")
    app.run(debug=True, host="0.0.0.0", port=5000)
