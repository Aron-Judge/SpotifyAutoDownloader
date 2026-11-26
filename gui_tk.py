import os
import io
import threading
import queue

from PySide6.QtCore import (
    Qt, QPoint, QRect, Signal, QObject, QEvent, QPropertyAnimation, QEasingCurve
)
from PySide6.QtGui import QPixmap, QFont, QTextDocument
from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QMainWindow,
    QLineEdit,
    QPushButton,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QTextEdit,
    QSplitter,
    QVBoxLayout,
    QHBoxLayout,
    QFrame,
    QMessageBox,
    QFileDialog
)

from PIL import Image
from mutagen import File as MutagenFile
from mutagen.easyid3 import EasyID3
import main

DOWNLOAD_ROOT = r"E:\spotdlAuto\downloads"
log_queue = queue.Queue()


def log(message: str):
    log_queue.put(message)


def list_playlists():
    if not os.path.isdir(DOWNLOAD_ROOT):
        return []
    return sorted(
        d for d in os.listdir(DOWNLOAD_ROOT)
        if os.path.isdir(os.path.join(DOWNLOAD_ROOT, d))
    )


def get_playlist_folder(selected):
    if selected:
        folder = os.path.join(DOWNLOAD_ROOT, selected)
        if os.path.isdir(folder):
            return folder
    subdirs = [
        os.path.join(DOWNLOAD_ROOT, d)
        for d in os.listdir(DOWNLOAD_ROOT)
        if os.path.isdir(os.path.join(DOWNLOAD_ROOT, d))
    ]
    if not subdirs:
        return DOWNLOAD_ROOT
    return sorted(subdirs)[-1]


def get_mp3_files(folder):
    if not os.path.isdir(folder):
        return []
    return sorted(
        os.path.join(folder, f)
        for f in os.listdir(folder)
        if f.lower().endswith(".mp3")
    )


def extract_metadata(mp3_path):
    meta = {
        "title": os.path.basename(mp3_path),
        "artist": "Unknown",
        "album": "Unknown",
        "year": "Unknown",
        "genre": "Unknown",
        "duration": "Unknown",
        "image_data": None,
    }
    try:
        audio = MutagenFile(mp3_path)
        if audio is None:
            return meta

        try:
            easy = EasyID3(mp3_path)
            meta["title"] = easy.get("title", [meta["title"]])[0]
            meta["artist"] = easy.get("artist", [meta["artist"]])[0]
            meta["album"] = easy.get("album", [meta["album"]])[0]
            meta["genre"] = easy.get("genre", [meta["genre"]])[0]
        except Exception:
            pass

        try:
            if "TDRC" in audio:
                meta["year"] = str(audio["TDRC"].text[0])
        except Exception:
            pass

        try:
            if audio.info and audio.info.length:
                sec = int(audio.info.length)
                meta["duration"] = f"{sec // 60}:{sec % 60:02d}"
        except Exception:
            pass

        try:
            pic = None
            if audio.tags:
                for tag in audio.tags.values():
                    if getattr(tag, "FrameID", "") == "APIC":
                        pic = tag
                        break
            if pic:
                img = Image.open(io.BytesIO(pic.data))
                img = img.convert("RGB").resize((300, 300))
                meta["image_data"] = img
        except Exception:
            pass

    except Exception:
        pass

    return meta


class DownloaderSignals(QObject):
    finished = Signal()
    error = Signal(str)


def downloader_thread(url, signals, folder=None):
    log("Starting download...")
    try:
        main.run_downloader(url, log=log, output_folder=folder)
        signals.finished.emit()
    except Exception as e:
        signals.error.emit(str(e))


def fuzzy_match(query, text):
    q = query.lower()
    t = text.lower()
    i = 0
    for c in t:
        if i < len(q) and c == q[i]:
            i += 1
    return i == len(q)


def bold_match_text(full_text, query):
    q = query.lower()
    t = full_text
    out = ""
    qi = 0
    for ch in t:
        if qi < len(q) and ch.lower() == q[qi]:
            out += f"<b>{ch}</b>"
            qi += 1
        else:
            out += ch
    return out


class SuggestionPopup(QListWidget):
    def __init__(self, parent, select_callback):
        super().__init__(parent)
        self.select_callback = select_callback

        self.setWindowFlags(Qt.ToolTip)
        self.setFocusPolicy(Qt.NoFocus)
        self.setSelectionMode(QListWidget.SingleSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        self.setStyleSheet(
            """
            QListWidget {
                background-color: #0b0b0b;
                color: #ffffff;
                border: 1px solid #444444;
                border-radius: 6px;
            }
            QListWidget::item {
                padding: 6px;
            }
            QListWidget::item:hover {
                background-color: #222222;
            }
            QListWidget::item:selected {
                background-color: #444444;
                color: #ffffff;
            }
            """
        )

        self.itemClicked.connect(self.on_item_clicked)

        self.anim = QPropertyAnimation(self, b"windowOpacity")
        self.anim.setDuration(120)
        self.anim.setStartValue(0.0)
        self.anim.setEndValue(1.0)
        self.anim.setEasingCurve(QEasingCurve.InOutQuad)

    def show_items(self, rect: QRect, items, query=""):
        self.clear()

        for it in items:
            html = bold_match_text(it, query)
            item = QListWidgetItem()
            doc = QTextDocument()
            doc.setHtml(html)
            item.setData(Qt.DisplayRole, doc.toPlainText())
            item.setData(Qt.UserRole, it)
            self.addItem(item)

        if not items:
            self.hide()
            return

        self.setGeometry(rect)
        self.setCurrentRow(0)
        self.setWindowOpacity(0.0)
        self.show()
        self.anim.start()

    def on_item_clicked(self, item):
        self.select_callback(item.data(Qt.UserRole))
        self.hide()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            item = self.currentItem()
            if item:
                self.select_callback(item.data(Qt.UserRole))
            self.hide()
        elif event.key() == Qt.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(event)


class SpotDLWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("SpotDL Auto Downloader")
        self.resize(1200, 680)

        self.current_mp3s = []
        self.all_playlists = []

        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(8, 6, 8, 6)
        main_layout.setSpacing(6)

        self.setStyleSheet(
            """
            QMainWindow {
                background-color: #0b0b0b;
            }
            QWidget {
                background-color: #0b0b0b;
                color: #ffffff;
                font-family: "Segoe UI";
            }
            QLineEdit {
                background-color: #0a0a0a;
                color: #ffffff;
                border: 1px solid #333333;
                padding: 3px;
                border-radius: 4px;
            }
            QPushButton {
                background-color: #0EFFFF;
                color: black;
                border: none;
                padding: 4px 8px;
                border-radius: 4px;
            }
            QPushButton#ArrowButton {
                background-color: #0a0a0a;
                color: #ffffff;
                border: 1px solid #333333;
                padding: 0px;
                border-radius: 4px;
            }
            QTextEdit {
                background-color: #001a2b;
                color: #cfe8ff;
                border: 1px solid #00334d;
                border-radius: 4px;
            }
            QListWidget {
                background-color: #0b0b0b;
                color: #ffffff;
                border: 1px solid #333333;
                border-radius: 4px;
            }
            """
        )

        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)
        main_layout.addLayout(top_bar)

        label = QLabel("Playlist:")
        label.setFont(QFont("Segoe UI", 12))
        top_bar.addWidget(label)

        playlist_frame = QFrame()
        pf_layout = QHBoxLayout(playlist_frame)
        pf_layout.setContentsMargins(0, 0, 0, 0)
        pf_layout.setSpacing(2)

        self.playlist_edit = QLineEdit()
        self.playlist_edit.setFixedWidth(260)
        self.playlist_edit.textChanged.connect(self.on_playlist_text_changed)
        self.playlist_edit.returnPressed.connect(self.on_playlist_return)
        self.playlist_edit.installEventFilter(self)

        self.arrow_button = QPushButton("▾")
        self.arrow_button.setObjectName("ArrowButton")
        self.arrow_button.setFixedWidth(24)
        self.arrow_button.clicked.connect(self.on_arrow_clicked)

        pf_layout.addWidget(self.playlist_edit)
        pf_layout.addWidget(self.arrow_button)
        top_bar.addWidget(playlist_frame)

        self.suggestion_popup = SuggestionPopup(self, self.on_suggestion_selected)

        self.url_edit = QLineEdit()
        self.url_edit.setFixedWidth(420)
        top_bar.addWidget(self.url_edit)

        self.download_button = QPushButton("Download")
        self.download_button.setFixedWidth(90)
        self.download_button.clicked.connect(self.on_download_clicked)
        top_bar.addWidget(self.download_button)

        top_bar.addStretch(1)

        splitter = QSplitter(Qt.Horizontal)
        main_layout.addWidget(splitter)

        left_frame = QFrame()
        left_layout = QVBoxLayout(left_frame)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(6)

        inner_splitter = QSplitter(Qt.Vertical)
        left_layout.addWidget(inner_splitter)

        songs_frame = QFrame()
        songs_layout = QVBoxLayout(songs_frame)
        songs_layout.setContentsMargins(10, 8, 10, 10)
        songs_layout.setSpacing(6)

        songs_label = QLabel("Playlist songs")
        songs_label.setFont(QFont("Segoe UI", 13))
        songs_layout.addWidget(songs_label)

        self.songs_list = QListWidget()
        self.songs_list.itemSelectionChanged.connect(self.on_song_selected)
        songs_layout.addWidget(self.songs_list)

        inner_splitter.addWidget(songs_frame)

        log_frame = QFrame()
        log_layout = QVBoxLayout(log_frame)
        log_layout.setContentsMargins(10, 8, 10, 10)
        log_layout.setSpacing(6)

        log_label = QLabel("ACTIVITY LOG")
        log_label.setFont(QFont("Segoe UI", 13))
        log_layout.addWidget(log_label)

        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        log_layout.addWidget(self.log_text)

        inner_splitter.addWidget(log_frame)
        inner_splitter.setSizes([380, 200])

        splitter.addWidget(left_frame)

        right_frame = QFrame()
        right_layout = QVBoxLayout(right_frame)
        right_layout.setContentsMargins(10, 12, 10, 10)
        right_layout.setSpacing(6)

        info_label = QLabel("Song Info")
        info_label.setFont(QFont("Segoe UI", 14))
        info_label.setAlignment(Qt.AlignCenter)
        right_layout.addWidget(info_label)

        self.album_art_label = QLabel()
        self.album_art_label.setAlignment(Qt.AlignCenter)
        right_layout.addWidget(self.album_art_label)

        self.title_label = QLabel("")
        self.title_label.setFont(QFont("Segoe UI", 12))
        self.title_label.setAlignment(Qt.AlignCenter)
        right_layout.addWidget(self.title_label)

        self.artist_label = QLabel("Artist:")
        self.album_label = QLabel("Album:")
        self.year_label = QLabel("Year:")
        self.genre_label = QLabel("Genre:")
        self.duration_label = QLabel("Duration:")

        for lbl in [
            self.artist_label,
            self.album_label,
            self.year_label,
            self.genre_label,
            self.duration_label,
        ]:
            lbl.setFont(QFont("Segoe UI", 11))
            right_layout.addWidget(lbl)

        right_layout.addStretch(1)
        splitter.addWidget(right_frame)
        splitter.setSizes([800, 400])

        self.refresh_playlists()
        self.refresh_songs()
        self.start_log_timer()

    def showEvent(self, event):
        super().showEvent(event)
        self.suggestion_popup.hide()

    def eventFilter(self, obj, event):
        if obj is self.playlist_edit and event.type() == QEvent.KeyPress:
            if event.key() == Qt.Key_Down:
                if self.suggestion_popup.isVisible():
                    self.suggestion_popup.setFocus()
                    return True
                else:
                    self.show_all_playlists_popup()
                    return True

        if event.type() == QEvent.MouseButtonPress:
            if self.suggestion_popup.isVisible():
                if not self.suggestion_popup.geometry().contains(event.globalPosition().toPoint()):
                    self.suggestion_popup.hide()

        return super().eventFilter(obj, event)

    def on_playlist_text_changed(self, text):
        typed = text.strip().lower()

        if typed:
            matches = [p for p in self.all_playlists if fuzzy_match(typed, p)]
        else:
            matches = self.all_playlists[:]

        if matches:
            rect = self.playlist_popup_rect(len(matches))
            self.suggestion_popup.show_items(rect, matches, typed)
        else:
            self.suggestion_popup.hide()

        self.playlist_edit.setFocus()

    def on_playlist_return(self):
        typed = self.playlist_edit.text().strip()
        if typed in self.all_playlists:
            self.playlist_edit.setText(typed)
        else:
            lower = typed.lower()
            for p in self.all_playlists:
                if fuzzy_match(lower, p):
                    self.playlist_edit.setText(p)
                    break
        self.suggestion_popup.hide()
        self.refresh_songs()

    def on_arrow_clicked(self):
        self.show_all_playlists_popup()

    def show_all_playlists_popup(self):
        rect = self.playlist_popup_rect(len(self.all_playlists))
        self.suggestion_popup.show_items(rect, self.all_playlists)

    def playlist_popup_rect(self, count):
        g = self.playlist_edit.geometry()
        p = self.playlist_edit.mapToGlobal(QPoint(0, 0))

        width = g.width() + self.arrow_button.width()

        item_height = 32
        max_height = 360
        min_height = 120

        height = max(min_height, min(max_height, item_height * max(1, count)))

        return QRect(p.x(), p.y() + g.height(), width, height)

    def on_suggestion_selected(self, value):
        self.playlist_edit.setText(value)
        self.suggestion_popup.hide()
        self.refresh_songs()

    def start_download_new(self, url):
        signals = DownloaderSignals()
        signals.finished.connect(self.on_download_finished)
        signals.error.connect(self.on_download_error)
        t = threading.Thread(target=downloader_thread, args=(url, signals, None), daemon=True)
        t.start()

    def start_download_existing(self, url):
        folder = QFileDialog.getExistingDirectory(self, "Select Existing Playlist Folder", DOWNLOAD_ROOT)
        if not folder:
            return

        signals = DownloaderSignals()
        signals.finished.connect(self.on_download_finished)
        signals.error.connect(self.on_download_error)
        t = threading.Thread(target=downloader_thread, args=(url, signals, folder), daemon=True)
        t.start()

    def on_download_clicked(self):
        url = self.url_edit.text().strip()
        if not url:
            return

        box = QMessageBox(self)
        box.setWindowTitle("Download Options")
        box.setText("Where do you want to download this playlist?")
        new_btn = box.addButton("New Folder", QMessageBox.AcceptRole)
        existing_btn = box.addButton("Existing Folder", QMessageBox.ActionRole)
        box.addButton("Cancel", QMessageBox.RejectRole)

        box.exec()

        if box.clickedButton() == new_btn:
            self.start_download_new(url)
        elif box.clickedButton() == existing_btn:
            self.start_download_existing(url)

    def on_download_finished(self):
        log("Download finished")
        self.refresh_playlists()
        self.refresh_songs()

    def on_download_error(self, msg):
        log(f"Error: {msg}")

    def refresh_playlists(self):
        self.all_playlists = list_playlists()
        if self.all_playlists and not self.playlist_edit.text().strip():
            self.playlist_edit.setText(self.all_playlists[-1])
        self.suggestion_popup.hide()

    def refresh_songs(self):
        playlist = self.playlist_edit.text().strip()
        folder = get_playlist_folder(playlist)
        mp3s = get_mp3_files(folder)
        self.current_mp3s = mp3s
        self.songs_list.clear()
        for path in mp3s:
            meta = extract_metadata(path)
            QListWidgetItem(meta["title"], self.songs_list)
        if mp3s:
            self.songs_list.setCurrentRow(0)
            self.show_song_by_index(0)
        else:
            self.clear_song_info()

    def on_song_selected(self):
        idx = self.songs_list.currentRow()
        if idx >= 0:
            self.show_song_by_index(idx)

    def show_song_by_index(self, idx):
        if idx < 0 or idx >= len(self.current_mp3s):
            self.clear_song_info()
            return

        path = self.current_mp3s[idx]
        meta = extract_metadata(path)

        if meta["image_data"] is not None:
            data = io.BytesIO()
            meta["image_data"].save(data, format="PNG")
            pix = QPixmap()
            pix.loadFromData(data.getvalue(), "PNG")
            self.album_art_label.setPixmap(pix)
        else:
            self.album_art_label.clear()

        self.title_label.setText(meta["title"])
        self.artist_label.setText(f"Artist: {meta['artist']}")
        self.album_label.setText(f"Album: {meta['album']}")
        self.year_label.setText(f"Year: {meta['year']}")
        self.genre_label.setText(f"Genre: {meta['genre']}")
        self.duration_label.setText(f"Duration: {meta['duration']}")

    def clear_song_info(self):
        self.album_art_label.clear()
        self.title_label.setText("")
        self.artist_label.setText("Artist:")
        self.album_label.setText("Album:")
        self.year_label.setText("Year:")
        self.genre_label.setText("Genre:")
        self.duration_label.setText("Duration:")

    def start_log_timer(self):
        self.log_timer_id = self.startTimer(100)

    def timerEvent(self, event):
        if event.timerId() == self.log_timer_id:
            try:
                while True:
                    msg = log_queue.get_nowait()
                    self.log_text.append(msg)
            except queue.Empty:
                pass


if __name__ == "__main__":
    app = QApplication([])
    w = SpotDLWindow()
    w.show()
    app.exec()
