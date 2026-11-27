import os
import glob
from datetime import datetime, timedelta
import pandas as pd
from flask import Flask, render_template, jsonify, send_from_directory

app = Flask(__name__)

# Automatically detect current folder path (works on any laptop/drive)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
VIDEO_DIR = os.path.join(BASE_DIR, "preview_videos")


def load_gps_data():
    """Read the CSV file and keep only valid RMC GPS records."""
    csv_files = glob.glob(os.path.join(BASE_DIR, "*.csv"))
    if not csv_files:
        raise FileNotFoundError("No CSV file found in the project folder.")

    df = pd.read_csv(csv_files[0])

    # Keep only valid RMC sentences (contains speed, date, and coordinates)
    df = df[(df["Sentence"] == "RMC") & (df["Status"] == "A")].copy()
    df = df.dropna(subset=["Lat", "Lon"])
    df["Speed"] = pd.to_numeric(df["Speed"], errors="coerce").fillna(0.0)
    return df


def find_video_for_trip(trip_id):
    """Find the matching MP4 video (accounts for the 60-second dashcam file save offset)."""
    if not os.path.exists(VIDEO_DIR):
        return None

    nmea_time = datetime.strptime(trip_id, "%Y%m%d-%H%M%S")
    expected_video_time = nmea_time - timedelta(seconds=60)

    mp4_files = [f for f in os.listdir(VIDEO_DIR) if f.endswith(".mp4")]

    # First check ~60 seconds earlier, then check exact timestamp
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


# Load data once when the server starts
gps_df = load_gps_data()


@app.route("/")
def home():
    """Load the main web dashboard."""
    return render_template("index.html")


@app.route("/api/routes")
def get_routes():
    """Send all trips as map lines (GeoJSON) to the frontend."""
    features = []

    for filename, group in gps_df.groupby("Filename", sort=False):
        trip_id = filename.replace("CH1-", "").replace(".NMEA", "")
        coordinates = [[row["Lon"], row["Lat"]] for _, row in group.iterrows()]

        features.append({
            "type": "Feature",
            "properties": {
                "trip_id": trip_id,
                "avg_speed": round(group["Speed"].mean(), 1)
            },
            "geometry": {
                "type": "LineString",
                "coordinates": coordinates
            }
        })

    return jsonify({"type": "FeatureCollection", "features": features})


@app.route("/api/telemetry/<trip_id>")
def get_trip_details(trip_id):
    """Send second-by-second GPS points and matching video name for a clicked trip."""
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
        "points": points
    })


@app.route("/videos/<filename>")
def stream_video(filename):
    """Serve the 480p MP4 video file to the browser player."""
    return send_from_directory(VIDEO_DIR, filename)


if __name__ == "__main__":
    print(f"Server ready! Loaded {gps_df['Filename'].nunique()} trips.")
    app.run(debug=True, host="0.0.0.0", port=5000)