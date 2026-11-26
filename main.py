import os
import sys
import subprocess
import json
import tempfile
import time
import re
import requests
import numpy as np
import librosa
import onnxruntime as ort

# Absolute download root
BASE_DOWNLOAD_ROOT = r"E:\spotdlAuto\downloads"


# ---------------------------------------------------------
# Utility: Create playlist folder
# ---------------------------------------------------------
def create_playlist_folder(base_root, playlist_name):
    safe_name = "".join(c for c in playlist_name if c.isalnum() or c in " _-")
    folder = os.path.join(base_root, safe_name)
    os.makedirs(folder, exist_ok=True)
    return folder


# ---------------------------------------------------------
# Utility: Get playlist name from Spotify oEmbed API
# ---------------------------------------------------------
def get_playlist_name_from_spotify(url):
    try:
        api_url = f"https://open.spotify.com/oembed?url={url}"
        response = requests.get(api_url, timeout=10)

        if response.status_code == 200:
            data = response.json()
            title = data.get("title", None)
            if title:
                return title
    except Exception as e:
        print("Error fetching playlist name:", e)

    return "Playlist"


# ---------------------------------------------------------
# Utility: Load playlist metadata via SpotDL
# ---------------------------------------------------------
def load_playlist(url):
    # 1) Get REAL playlist name from Spotify API
    playlist_name = get_playlist_name_from_spotify(url)

    # Sanitize playlist name
    playlist_name = "".join(c for c in playlist_name if c.isalnum() or c in " _-")

    # 2) Load track list using SpotDL
    save_cmd = ["spotdl", "save", url, "--save-file", "playlist.spotdl"]
    save_result = subprocess.run(save_cmd, capture_output=True, text=True)

    if save_result.returncode != 0:
        print("Failed to load playlist metadata.")
        print(save_result.stderr)
        return None, None

    try:
        with open("playlist.spotdl", "r", encoding="utf-8") as f:
            tracks = json.load(f)
    except Exception as e:
        print("Failed to read playlist.spotdl:", e)
        return None, None

    return playlist_name, tracks


# ---------------------------------------------------------
# Utility: Run SpotDL command
# ---------------------------------------------------------
def run_spotdl_command(cmd):
    result = subprocess.run(cmd, capture_output=True, text=True)
    return result.returncode == 0


# ---------------------------------------------------------
# Utility: Scan MP3 files in a folder
# ---------------------------------------------------------
def scan_mp3_files(folder):
    if not os.path.isdir(folder):
        return []
    return [
        os.path.join(folder, f)
        for f in os.listdir(folder)
        if f.lower().endswith(".mp3")
    ]


# ---------------------------------------------------------
# Utility: Check if track is already downloaded
# ---------------------------------------------------------
def track_matches_downloaded(track, mp3_files):
    artist = (track.get("artist") or "").strip().lower()
    title = (track.get("name") or "").strip().lower()

    if not artist or not title:
        return False

    for mp3 in mp3_files:
        base = os.path.splitext(os.path.basename(mp3))[0].lower()
        if artist in base and title in base:
            return True

    return False


# ---------------------------------------------------------
# Stage 4: Detect if Spotify expects vocals
# ---------------------------------------------------------
def expects_vocals(title):
    lowered = title.lower()
    keywords = [
        "instrumental", "karaoke", "acoustic", "live",
        "session", "remix", "edit", "version"
    ]
    return not any(k in lowered for k in keywords)


# ---------------------------------------------------------
# Stage 4: Search YouTube candidates via SpotDL
# ---------------------------------------------------------
def search_youtube_candidates(artist, title):
    query = f"{artist} {title}"
    cmd = ["spotdl", "--search-query", query, "--save-file", "candidates.spotdl"]

    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        return []

    try:
        with open("candidates.spotdl", "r", encoding="utf-8") as f:
            data = json.load(f)
    except:
        return []

    urls = []
    for item in data[:5]:
        url = item.get("url")
        if url:
            urls.append(url)

    return urls


# ---------------------------------------------------------
# Stage 4: Download 10-second audio sample
# ---------------------------------------------------------
def download_audio_sample(url, temp_path):
    cmd = [
        "ffmpeg", "-y",
        "-i", url,
        "-t", "10",
        "-ac", "1",
        "-ar", "16000",
        temp_path
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    return result.returncode == 0


# ---------------------------------------------------------
# Stage 4: Load ONNX vocal model
# ---------------------------------------------------------
def load_vocal_model():
    model_path = os.path.join("models", "vocal_model.onnx")
    if not os.path.exists(model_path):
        print("Missing ONNX model at models/vocal_model.onnx")
        sys.exit(1)
    return ort.InferenceSession(model_path)


# ---------------------------------------------------------
# Stage 4: Prepare mel-spectrogram for ONNX model
# ---------------------------------------------------------
def extract_melspectrogram(wav_path):
    y, sr = librosa.load(wav_path, sr=16000)
    mel = librosa.feature.melspectrogram(
        y=y, sr=sr,
        n_fft=1024,
        hop_length=256,
        n_mels=64
    )
    mel_db = librosa.power_to_db(mel, ref=np.max)
    mel_db = mel_db.astype(np.float32)
    mel_db = mel_db[None, None, :, :]
    return mel_db


# ---------------------------------------------------------
# Stage 4: ONNX vocal detection
# ---------------------------------------------------------
def onnx_detect_vocals(model, wav_path):
    mel = extract_melspectrogram(wav_path)
    input_name = model.get_inputs()[0].name
    output_name = model.get_outputs()[0].name
    result = model.run([output_name], {input_name: mel})
    return float(result[0][0][0])


# ---------------------------------------------------------
# Stage 4: Full fallback logic
# ---------------------------------------------------------
def fallback_download(track, output_folder):
    title = track.get("name", "")
    artist = track.get("artist", "")
    spotify_url = track.get("url", "")

    print("Fallback: Searching YouTube candidates...")

    urls = search_youtube_candidates(artist, title)
    if not urls:
        print("Fallback: No candidates found.")
        return False

    need_vocals = expects_vocals(title)
    model = load_vocal_model()

    best_url = None
    best_prob = -1.0

    for url in urls:
        temp_path = os.path.join(tempfile.gettempdir(), f"sample_{int(time.time())}.wav")

        ok = download_audio_sample(url, temp_path)
        if not ok:
            if os.path.exists(temp_path):
                os.remove(temp_path)
            continue

        vocal_prob = onnx_detect_vocals(model, temp_path)
        os.remove(temp_path)

        if need_vocals:
            if vocal_prob > best_prob:
                best_prob = vocal_prob
                best_url = url
        else:
            if vocal_prob < 0.10:
                best_url = url
                break

    if need_vocals and best_prob < 0.75:
        print("Fallback: No strong vocal candidate.")
        return False

    if not best_url:
        print("Fallback: No valid candidate.")
        return False

    print("Fallback: Downloading final track:", best_url)

    cmd = ["spotdl", best_url, "--format", "mp3", "--output", output_folder]
    return run_spotdl_command(cmd)


# ---------------------------------------------------------
# Main track downloader
# ---------------------------------------------------------
def download_track(track, output_folder, log=None, index=None, total=None):
    title = track.get("name", "")
    artist = track.get("artist", "")
    spotify_url = track.get("url", "")

    prefix = f"{index}/{total} " if index and total else ""

    msg = f"Downloading: {prefix}{artist} - {title}"
    print(msg)
    if log:
        log(msg)

    # Stage 1
    cmd = [
        "spotdl",
        spotify_url,
        "--audio", "youtube-music",
        "--format", "mp3",
        "--output", output_folder
    ]
    if run_spotdl_command(cmd):
        done = f"{artist} - {title} | Done"
        print(done)
        if log:
            log(done)
        return True

    # Stage 2
    search_query = (
        f"{artist} {title} official audio "
        "-live -concert -session -acoustic -cover -remix "
        "-karaoke -drumless -guitar hero -fanmade -fan-made -reupload"
    )
    cmd = [
        "spotdl",
        spotify_url,
        "--search-query", search_query,
        "--format", "mp3",
        "--output", output_folder
    ]
    if run_spotdl_command(cmd):
        done = f"{artist} - {title} | Done"
        print(done)
        if log:
            log(done)
        return True

    # Stage 3
    cmd = ["spotdl", spotify_url, "--format", "mp3", "--output", output_folder]
    if run_spotdl_command(cmd):
        done = f"{artist} - {title} | Done"
        print(done)
        if log:
            log(done)
        return True

    # Stage 4 fallback
    success = fallback_download(track, output_folder)
    if success:
        done = f"{artist} - {title} | Done"
        print(done)
        if log:
            log(done)
    else:
        fail = f"Failed: {artist} - {title}"
        print(fail)
        if log:
            log(fail)

    return success


# ---------------------------------------------------------
# GUI entry point
# ---------------------------------------------------------
def run_downloader(playlist_url, log=None, output_folder=None):
    if log:
        log("Loading playlist metadata...")
    print("Loading playlist metadata...")

    playlist_name, tracks = load_playlist(playlist_url)
    if playlist_name is None or tracks is None:
        if log:
            log("Failed to load playlist.")
        return

    if log:
        log(f"Playlist name: {playlist_name}")
    print(f"Playlist name: {playlist_name}")

    # If GUI provided a folder, use it. Otherwise create a new one.
    if output_folder is None:
        output_folder = create_playlist_folder(BASE_DOWNLOAD_ROOT, playlist_name)

    if log:
        log(f"Output folder: {output_folder}")
    print(f"Output folder: {output_folder}")

    total = len(tracks)
    if log:
        log(f"Total tracks: {total}")
    print(f"Total tracks: {total}")

    # Build playlist.spotdl inside the playlist folder with four-digit positions
    playlist_spotdl_path = os.path.join(output_folder, "playlist.spotdl")
    playlist_entries = []
    for index, track in enumerate(tracks, start=1):
        entry = {
            "list_position": index - 1,
            "list_position_str": f"{index - 1:04d}",
            "artist": track.get("artist", ""),
            "name": track.get("name", ""),
            "url": track.get("url", "")
        }
        playlist_entries.append(entry)

    with open(playlist_spotdl_path, "w", encoding="utf-8") as f:
        json.dump(playlist_entries, f, indent=2, ensure_ascii=False)

    # Scan existing MP3s once
    existing_mp3s = scan_mp3_files(output_folder)

    for index, track in enumerate(tracks, start=1):
        if track_matches_downloaded(track, existing_mp3s):
            msg = f"Skipping already downloaded: {track.get('artist', '')} - {track.get('name', '')}"
            print(msg)
            if log:
                log(msg)
            continue

        download_track(track, output_folder, log=log, index=index, total=total)

    if log:
        log("Download complete.")
    print("Download complete.")


# ---------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------
def main():
    if len(sys.argv) < 2:
        print("Usage: python main.py <spotify_playlist_url>")
        return

    run_downloader(sys.argv[1])


if __name__ == "__main__":
    main()
