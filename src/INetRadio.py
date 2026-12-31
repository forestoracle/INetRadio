import json
import logging
import os
import sys
from collections import deque
from logging.handlers import RotatingFileHandler

import rc_icons  # Иконки (регистрация ресурсов Qt происходит при импорте модуля)
from radios_dialog import RadiosDialog
from equalizer import Equalizer
from equalizer_dialog import EqualizerDialog

from PySide6.QtCore import QSize, QUrl, Qt, QTimer, QSettings, QEvent
from PySide6.QtGui import QIcon, QAction, QShortcut, QKeySequence
from PySide6.QtMultimedia import (
    QMediaPlayer,
    QAudio,
    QAudioOutput,
    QAudioBufferOutput,
    QAudioFormat,
    QAudioSink,
    QMediaDevices,
    QMediaMetaData)
from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QComboBox,
    QSlider,
    QStatusBar,
    QSystemTrayIcon,
    QDialog,
    QMenu)

# Журнал работы приложения: пишется рядом с приложением (см. setup_logging)
LOGGER_NAME = "INetRadio"
LOG_FILENAME = "INetRadio.log"
logger = logging.getLogger(LOGGER_NAME)


def get_app_dirs():
    """
    Каталоги приложения: (resdir, appdir).
    В сборке PyInstaller ресурсы лежат во временном каталоге _MEIPASS,
    а конфиг и журнал пишутся рядом с исполняемым файлом.
    """
    if getattr(sys, "frozen", False):
        resdir = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
        appdir = os.path.dirname(sys.executable)
    else:
        resdir = os.path.dirname(os.path.abspath(__file__))
        appdir = resdir
    return resdir, appdir


def setup_logging(appdir: str) -> logging.Logger:
    """Настройка журнала: файл рядом с приложением (с ротацией) и stderr, если он есть."""
    logger.setLevel(logging.INFO)
    if logger.handlers:
        return logger
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
    try:
        file_handler = RotatingFileHandler(os.path.join(appdir, LOG_FILENAME),
                                           maxBytes=512 * 1024, backupCount=2,
                                           encoding="utf-8")
        file_handler.setFormatter(fmt)
        logger.addHandler(file_handler)
    except OSError as exc:  # например, каталог приложения только для чтения
        logger.warning("Не удалось открыть журнал %s: %s", LOG_FILENAME, exc)
    if sys.stderr is not None:  # в оконной сборке stderr может отсутствовать
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(fmt)
        logger.addHandler(stream_handler)
    return logger


class MainWindow(QMainWindow):
    # Специальные "виртуальные" жанры
    FAVORITES = "★ Избранное"
    HISTORY = "🕘 История"

    # Параметры автоповтора при обрыве потока
    MAX_RECONNECT_ATTEMPTS = 10
    MAX_RECONNECT_DELAY = 30  # секунд
    HISTORY_LIMIT = 15

    # Файл стиля по умолчанию; переопределяется ключом "style" в config.json
    DEFAULT_STYLE = "style.css"

    # Предельный объём очереди аудио-буфера эквалайзера (секунды):
    # плеер декодирует с опережением, лишнее отбрасываем, чтобы не отстать от эфира
    MAX_AUDIO_QUEUE_SEC = 1.0

    # Символы индикатора состояния (одиночный символ — размер не «дёргается»)
    STATE_STOP = "■"
    STATE_PLAY = "▶"
    STATE_PAUSE = "⏸"
    STATE_BUFFER = "⧗"
    STATE_ERROR = "⚠"
    STATE_RECONNECT = "↻"

    def __init__(self):
        super().__init__()
        self.config = {}
        self.radios = []
        self.genres = []
        self.styleFile = self.DEFAULT_STYLE  # текущий файл стиля (ключ "style")
        self._loading = True  # пока True — не пишем в историю (инициализация)
        self._radiosByGenre = None  # кэш станций по жанрам (см. filter_radios)
        self._bitrate = 0  # битрейт текущего потока, бит/с (из метаданных)

        # Пути к данным: ресурсы (read-only) и каталог приложения (для записи)
        self.resdir, self.appdir = get_app_dirs()

        self.iconPause = QIcon(":/icons/pause.png")
        self.iconStart = QIcon(":/icons/start.png")
        self.title = "Internet Radio v1.0"
        self.setWindowTitle(self.title)
        # Гибкий размер окна (можно растянуть, чтобы видеть длинные названия)
        self.setMinimumSize(QSize(440, 210))
        self.setStatusBar(QStatusBar(self))

        self.setWindowIcon(QIcon(":/icons/INetRadio.png"))
        self.audioOutput = QAudioOutput()
        self.player = QMediaPlayer(None)
        self.player.setAudioOutput(self.audioOutput)
        self.player.errorOccurred.connect(self.error)
        self.player.metaDataChanged.connect(self.meta_changed)
        self.player.playbackStateChanged.connect(self.state_changed)
        self.player.mediaStatusChanged.connect(self.media_status_changed)
        # Громкость задаётся в диапазоне 0.0 - 1.0
        self.audioOutput.setVolume(0.5)

        # Эквалайзер: декодированный звук забирается через QAudioBufferOutput,
        # обрабатывается и выводится собственным QAudioSink (штатный вывод глушится)
        self.eq = Equalizer()
        self.eqDialog = None
        self._eqPathActive = False
        self.audioSink = None
        self.audioSinkFormat = None
        self.audioSinkDevice = None
        self.audioQueue = deque()
        self.audioQueueBytes = 0
        self.bufferOutput = QAudioBufferOutput(self)
        self.bufferOutput.audioBufferReceived.connect(self.audio_buffer_received)
        self.audioTimer = QTimer(self)
        self.audioTimer.setInterval(20)
        self.audioTimer.timeout.connect(self.pump_audio)

        # Таймер автоповтора при обрыве потока
        self._reconnect_attempts = 0
        self.reconnectTimer = QTimer(self)
        self.reconnectTimer.setSingleShot(True)
        self.reconnectTimer.timeout.connect(self.reconnect)

        layout1 = QVBoxLayout()
        layout2 = QGridLayout()
        layout3 = QHBoxLayout()

        labelGenre = QLabel("Genre")
        labelGenre.setMaximumSize(QSize(65, 30))
        labelGenre.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTrailing | Qt.AlignmentFlag.AlignVCenter)

        labelStation = QLabel("Radio")
        labelStation.setMaximumSize(QSize(65, 30))
        labelStation.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTrailing | Qt.AlignmentFlag.AlignVCenter)

        labelVolume = QLabel("Volume")
        labelVolume.setMaximumSize(QSize(65, 30))
        labelVolume.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTrailing | Qt.AlignmentFlag.AlignVCenter)

        self.cbGenres = QComboBox()
        self.cbGenres.currentIndexChanged.connect(self.genre_changed)

        self.cbRadios = QComboBox()
        self.cbRadios.setPlaceholderText("Нет станций")
        self.cbRadios.currentIndexChanged.connect(self.radio_changed)

        # Кнопка открытия диалога управления станциями (radios.json)
        self.buttonStations = QPushButton("⚙")
        self.buttonStations.setToolTip("Управление станциями (radios.json)")
        self.buttonStations.setMaximumSize(QSize(35, 30))
        self.buttonStations.released.connect(self.manage_radios)

        # Слайдер громкости: 0..100 -> 0.0..1.0
        self.sliderVolume = QSlider(Qt.Orientation.Horizontal)
        self.sliderVolume.setRange(0, 100)
        self.sliderVolume.setValue(50)
        self.sliderVolume.setMaximumHeight(30)
        self.sliderVolume.valueChanged.connect(self.volume_changed)

        layout2.addWidget(labelGenre, 0, 0)
        layout2.addWidget(labelStation, 1, 0)
        layout2.addWidget(labelVolume, 2, 0)
        layout2.addWidget(self.cbGenres, 0, 1)
        layout2.addWidget(self.cbRadios, 1, 1)
        layout2.addWidget(self.sliderVolume, 2, 1)

        self.buttonFav = QPushButton("★")
        self.buttonFav.setToolTip("Добавить/убрать из избранного")
        self.buttonFav.setCheckable(True)
        self.buttonFav.setMaximumSize(QSize(35, 30))
        self.buttonFav.released.connect(self.toggle_favorite)

        self.buttonPrev = QPushButton("«")
        self.buttonPrev.setToolTip("Предыдущая станция")
        self.buttonPrev.setMaximumSize(QSize(35, 30))
        self.buttonPrev.released.connect(self.prev_station)

        # Play/Pause: фиксированная ширина + символы Юникода,
        # чтобы кнопка не «дёргалась» при смене состояния.
        self.button = QPushButton("▶")
        self.button.setCheckable(True)
        self.button.setToolTip("Play / Pause (Пробел)")
        self.button.released.connect(self.button_released)
        self.button.setFixedSize(QSize(80, 30))

        self.buttonStop = QPushButton("■")
        self.buttonStop.setToolTip("Стоп")
        self.buttonStop.setMaximumSize(QSize(35, 30))
        self.buttonStop.released.connect(self.stop)

        self.buttonNext = QPushButton("»")
        self.buttonNext.setToolTip("Следующая станция")
        self.buttonNext.setMaximumSize(QSize(35, 30))
        self.buttonNext.released.connect(self.next_station)

        self.buttonEq = QPushButton("EQ")
        self.buttonEq.setToolTip("Эквалайзер (Bass / Mid / Treble)")
        self.buttonEq.setMaximumSize(QSize(35, 30))
        self.buttonEq.released.connect(self.show_equalizer)

        # Индикатор состояния — одиночный символ (буферизация/играет/пауза/ошибка)
        self.labelState = QLabel(self.STATE_STOP)
        self.labelState.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.labelState.setFixedWidth(24)
        self.labelState.setToolTip("Остановлено")

        # Показатель доступности станции (зависит от переходов и сбоев)
        self.labelAvailability = QLabel("")
        self.labelAvailability.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.labelAvailability.setToolTip(
            "Доступность = переходы / (переходы + сбои)")

        layout3.addWidget(self.buttonFav)
        layout3.addWidget(self.buttonPrev)
        layout3.addWidget(self.button)
        layout3.addWidget(self.buttonStop)
        layout3.addWidget(self.buttonNext)
        layout3.addWidget(self.buttonStations)
        layout3.addWidget(self.buttonEq)
        layout3.addWidget(self.labelState)
        layout3.addWidget(self.labelAvailability)

        # Строка с текущей композицией (метаданные потока ICY)
        self.labelTrack = QLabel("")
        self.labelTrack.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.labelTrack.setMinimumHeight(20)
        self.labelTrack.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        layout1.addLayout(layout2)
        layout1.addWidget(self.labelTrack)
        layout1.addLayout(layout3)
        widget = QWidget()
        widget.setLayout(layout1)
        self.setCentralWidget(widget)

        # Загрузка данных и восстановление последнего выбора.
        self.load_config()
        self.eq.apply_settings(self.config.get("equalizer"))
        self.load_radios()
        self.load_genres()
        self.restore_state()
        self._set_equalizer_active(self.eq.enabled)

        # Установка стиля: файл берётся из config.json (ключ "style")
        self.setStyleSheet(self.load_style())

        # Инициализация трей-иконки (сворачивание в трей и меню управления)
        self._quitting = False
        self.trayIcon = QSystemTrayIcon(QIcon(":/icons/INetRadio.png"), self)
        self.trayIcon.setToolTip(self.title)
        self.trayIcon.activated.connect(self.tray_activated)
        self._build_tray_menu()
        self.trayIcon.show()

        # Горячие клавиши: пробел — Play/Pause, стрелки — переключение станций
        QShortcut(QKeySequence(Qt.Key_Space), self, activated=self.toggle_play)
        QShortcut(QKeySequence(Qt.Key_Left), self, activated=self.prev_station)
        QShortcut(QKeySequence(Qt.Key_Right), self, activated=self.next_station)

        # Восстановление сохранённой геометрии окна
        self.settings = QSettings("INetRadio", "INetRadio")
        geometry = self.settings.value("geometry")
        if geometry is not None:
            self.restoreGeometry(geometry)

        self._loading = False

    # --- Трей-иконка ---------------------------------------------------------

    def _build_tray_menu(self):
        """Формирование контекстного меню трей-иконки."""
        menu = QMenu(self)

        self.actionShow = QAction("Показать окно", self)
        self.actionShow.triggered.connect(self.show_window)
        menu.addAction(self.actionShow)

        self.actionPlay = QAction("Play/Pause", self)
        self.actionPlay.triggered.connect(self.toggle_play)
        menu.addAction(self.actionPlay)

        menu.addSeparator()

        actionPrev = QAction("Предыдущая", self)
        actionPrev.triggered.connect(self.prev_station)
        menu.addAction(actionPrev)

        actionNext = QAction("Следующая", self)
        actionNext.triggered.connect(self.next_station)
        menu.addAction(actionNext)

        actionStop = QAction("Стоп", self)
        actionStop.triggered.connect(self.stop)
        menu.addAction(actionStop)

        menu.addSeparator()

        actionStations = QAction("Управление станциями…", self)
        actionStations.triggered.connect(self.manage_radios)
        menu.addAction(actionStations)

        actionEq = QAction("Эквалайзер…", self)
        actionEq.triggered.connect(self.show_equalizer)
        menu.addAction(actionEq)

        menu.addSeparator()

        actionQuit = QAction("Выход", self)
        actionQuit.triggered.connect(self.quit_app)
        menu.addAction(actionQuit)

        self.trayIcon.setContextMenu(menu)

    def tray_activated(self, reason):
        """Двойной клик по иконке — показать/скрыть окно."""
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            if self.isVisible():
                self.hide()
            else:
                self.show_window()

    def show_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def toggle_play(self):
        self.button.setChecked(not self.button.isChecked())
        self.button_released()

    def quit_app(self):
        self._quitting = True
        self.close()
        QApplication.instance().quit()

    # --- Статус-бар и громкость ---------------------------------------------

    def set_statusbar_text(self):
        if self.button.isChecked():
            _preamble = "Playing: "
        else:
            _preamble = "Paused: "
        self.statusBar().showMessage(_preamble + self.player.source().url())
        if hasattr(self, "trayIcon"):
            station = self.cbRadios.currentText() or self.title
            self.trayIcon.setToolTip(f"{self.title}\n{station}")

    def volume_changed(self, value: int):
        """Слайдер 0..100 -> громкость 0.0..1.0."""
        volume = value / 100.0
        self.audioOutput.setVolume(volume)
        if self.audioSink is not None:
            self.audioSink.setVolume(volume)

    # --- Индикатор состояния -------------------------------------------------

    def set_state(self, symbol: str, tooltip: str = ""):
        """Установка одиночного символа состояния и подсказки."""
        self.labelState.setText(symbol)
        self.labelState.setToolTip(tooltip)

    def state_changed(self, state):
        """Обновление индикатора при изменении состояния воспроизведения."""
        if self.player.mediaStatus() in (
                QMediaPlayer.MediaStatus.BufferingMedia,
                QMediaPlayer.MediaStatus.LoadingMedia,
                QMediaPlayer.MediaStatus.StalledMedia):
            # Буферизация отображается через media_status_changed
            return
        if state == QMediaPlayer.PlaybackState.PlayingState:
            # Успешное воспроизведение — сбрасываем счётчик переподключений
            self._reconnect_attempts = 0
            if self.reconnectTimer.isActive():
                self.reconnectTimer.stop()
            self.set_state(self.STATE_PLAY, "Играет")
        elif state == QMediaPlayer.PlaybackState.PausedState:
            self.set_state(self.STATE_PAUSE, "Пауза")
        else:
            self.set_state(self.STATE_STOP, "Остановлено")

    def media_status_changed(self, status):
        """Обновление индикатора по состоянию медиапотока (буферизация, ошибки)."""
        if status in (QMediaPlayer.MediaStatus.LoadingMedia,
                      QMediaPlayer.MediaStatus.BufferingMedia):
            self.set_state(self.STATE_BUFFER, "Буферизация…")
        elif status == QMediaPlayer.MediaStatus.StalledMedia:
            self.set_state(self.STATE_BUFFER, "Буферизация…")
            self.schedule_reconnect()
        elif status == QMediaPlayer.MediaStatus.InvalidMedia:
            self.set_state(self.STATE_ERROR, "Ошибка")
            self.register_failure(self.cbRadios.currentText())
            self._update_availability_label()
            self.schedule_reconnect()
        elif status == QMediaPlayer.MediaStatus.EndOfMedia:
            self.set_state(self.STATE_STOP, "Остановлено")
            self.schedule_reconnect()
        elif status == QMediaPlayer.MediaStatus.BufferedMedia:
            # Поток готов — уточняем по состоянию воспроизведения
            self.state_changed(self.player.playbackState())

    # --- Метаданные трека ----------------------------------------------------

    def meta_changed(self):
        """Обновление строки с текущей композицией и подсказки с URL/битрейтом."""
        md = self.player.metaData()
        title = md.stringValue(QMediaMetaData.Key.Title) or ""
        artist = (md.stringValue(QMediaMetaData.Key.ContributingArtist)
                  or md.stringValue(QMediaMetaData.Key.AlbumArtist)
                  or "")
        if artist and title:
            self.labelTrack.setText(f"{artist} — {title}")
        else:
            self.labelTrack.setText(title or artist)
        self._update_bitrate(md)

    def _update_bitrate(self, meta_data):
        """Битрейт потока из метаданных (бит/с -> кбит/с) для подсказки с URL."""
        value = meta_data.value(QMediaMetaData.Key.AudioBitRate)
        bitrate = int(value) if isinstance(value, (int, float)) and value > 0 else 0
        if bitrate != self._bitrate:
            self._bitrate = bitrate
            self._update_url_tooltip()

    def _update_url_tooltip(self):
        """Подсказка к списку станций и окну: URL потока и битрейт (если известен)."""
        url = self.cbRadios.itemData(self.cbRadios.currentIndex())
        if not url:
            return
        text = url
        if self._bitrate > 0:
            text += f"\nБитрейт: {round(self._bitrate / 1000)} кбит/с"
        self.cbRadios.setToolTip(text)
        self.setToolTip(text)

    # --- Управление воспроизведением ----------------------------------------

    def button_released(self):
        if self.button.isChecked():
            self.player.play()
            self.button.setText("⏸")
            self._pause_audio_sink(False)
        else:
            self.player.pause()
            self.button.setText("▶")
            self._pause_audio_sink(True)

        self.set_statusbar_text()

    def stop(self):
        """Полная остановка воспроизведения."""
        self.reconnectTimer.stop()
        self._reconnect_attempts = 0
        self.player.stop()
        self._reset_audio_pipeline()
        self.button.setChecked(False)
        self.button.setText("▶")
        self.set_state(self.STATE_STOP, "Остановлено")
        self.set_statusbar_text()

    def _switch_station(self, step: int):
        """Переключение станции внутри текущего списка с зацикливанием."""
        count = self.cbRadios.count()
        if count == 0:
            return
        idx = (self.cbRadios.currentIndex() + step) % count
        self.cbRadios.setCurrentIndex(idx)

    def prev_station(self):
        self._switch_station(-1)

    def next_station(self):
        self._switch_station(1)

    # --- Автоповтор при обрыве потока ---------------------------------------

    def schedule_reconnect(self):
        """Планирует переподключение к текущей станции с нарастающей задержкой."""
        if not self.button.isChecked() or self.player.source().isEmpty():
            return
        if self.reconnectTimer.isActive():
            return
        if self._reconnect_attempts >= self.MAX_RECONNECT_ATTEMPTS:
            self.set_state(self.STATE_ERROR, "Ошибка")
            self.statusBar().showMessage("Не удалось восстановить поток")
            return
        delay = min(self.MAX_RECONNECT_DELAY, 2 ** (self._reconnect_attempts + 1))
        self._reconnect_attempts += 1
        self.set_state(self.STATE_RECONNECT,
                       f"Переподключение… ({self._reconnect_attempts})")
        self.reconnectTimer.start(delay * 1000)

    def reconnect(self):
        """Переподключение к потоку текущей станции."""
        if not self.button.isChecked():
            return
        source = self.player.source()
        if source.isEmpty():
            return
        self.player.stop()
        self._reset_audio_pipeline()
        self.player.setSource(source)
        self.player.play()

    # --- Статистика доступности станций -------------------------------------

    def _get_stats(self) -> dict:
        """Словарь статистики: {имя: {"visits": int, "failures": int}}."""
        stats = self.config.get("stats")
        if not isinstance(stats, dict):
            stats = {}
            self.config["stats"] = stats
        return stats

    def _get_station_stats(self, name: str) -> dict:
        stats = self._get_stats()
        entry = stats.get(name)
        if not isinstance(entry, dict):
            entry = {"visits": 0, "failures": 0}
            stats[name] = entry
        entry.setdefault("visits", 0)
        entry.setdefault("failures", 0)
        return entry

    def register_visit(self, name: str):
        """Учёт перехода на станцию."""
        if not name:
            return
        self._get_station_stats(name)["visits"] += 1

    def register_failure(self, name: str):
        """Учёт недоступности (сбоя) станции."""
        if not name:
            return
        self._get_station_stats(name)["failures"] += 1

    @staticmethod
    def _availability(visits: int, failures: int) -> float:
        """
        Показатель доступности в процентах.
        = успешные подключения / все попытки = visits / (visits + failures).
        """
        total = visits + failures
        if total <= 0:
            return 0.0
        return visits / total * 100.0

    def _update_availability_label(self):
        """Обновление индикатора доступности текущей станции."""
        name = self.cbRadios.currentText()
        if not name:
            self.labelAvailability.setText("")
            return
        entry = self._get_station_stats(name)
        visits, failures = entry["visits"], entry["failures"]
        percent = self._availability(visits, failures)
        self.labelAvailability.setText(f"Доступность: {percent:.0f}%")
        self.labelAvailability.setToolTip(
            f"{name}\nПереходы: {visits}\nСбои: {failures}\n"
            f"Доступность = {visits} / ({visits} + {failures}) = {percent:.1f}%")

    # --- Избранное -----------------------------------------------------------

    def _is_favorite(self, name: str) -> bool:
        return name in self.config.get("favorites", [])

    def _update_fav_button(self):
        self.buttonFav.setChecked(self._is_favorite(self.cbRadios.currentText()))

    def toggle_favorite(self):
        """Добавление/удаление текущей станции из избранного."""
        name = self.cbRadios.currentText()
        if not name:
            return
        favorites = list(self.config.get("favorites", []))
        if name in favorites:
            favorites.remove(name)
        else:
            favorites.insert(0, name)
        self.config["favorites"] = favorites
        self._update_fav_button()
        # Если открыт список избранного — обновляем его содержимое
        if self.cbGenres.currentText() == self.FAVORITES:
            self.genre_changed()

    # --- История -------------------------------------------------------------

    def _add_to_history(self, name: str):
        if not name:
            return
        history = [n for n in self.config.get("history", []) if n != name]
        history.insert(0, name)
        self.config["history"] = history[:self.HISTORY_LIMIT]

    # --- Наполнение списка станций ------------------------------------------

    def _fill_radios_by_names(self, names):
        """Заполнение cbRadios станциями из списка имён (сохраняя порядок)."""
        by_name = {radio.get("name"): radio for radio in self.radios}
        self.cbRadios.blockSignals(True)
        self.cbRadios.clear()
        for name in names:
            radio = by_name.get(name)
            if radio:
                self.cbRadios.addItem(radio.get("name"), userData=radio.get("url"))
        self.cbRadios.blockSignals(False)

    def genre_changed(self):
        genre = self.cbGenres.currentText()
        if genre == self.FAVORITES:
            self._fill_radios_by_names(self.config.get("favorites", []))
        elif genre == self.HISTORY:
            self._fill_radios_by_names(self.config.get("history", []))
        else:
            _filtered_radios = self.filter_radios(genre)
            self.cbRadios.blockSignals(True)
            self.cbRadios.clear()
            for _radio in _filtered_radios:
                self.cbRadios.addItem(_radio.get("name"), userData=_radio.get("url"))
            self.cbRadios.model().sort(0)
            self.cbRadios.blockSignals(False)

    def radio_changed(self):
        self._reset_audio_pipeline()  # станция сменилась — сбрасываем очередь и фильтры
        self._bitrate = 0  # битрейт придёт из метаданных нового потока
        url = self.cbRadios.itemData(self.cbRadios.currentIndex())
        if url:
            self.player.setSource(QUrl(url))
            self.set_state(self.STATE_BUFFER, "Буферизация…")
        self.labelTrack.setText("")
        self._update_fav_button()
        if not self._loading:
            name = self.cbRadios.currentText()
            self._add_to_history(name)
            self.register_visit(name)
        self._update_availability_label()
        if self.button.isChecked():
            self.player.play()
        # Название станции в заголовке окна и URL (с битрейтом) в подсказке
        name = self.cbRadios.currentText()
        self.setWindowTitle(f"{name} — {self.title}" if name else self.title)
        if url:
            self._update_url_tooltip()
        self.set_statusbar_text()

    # --- Управление списком станций (radios.json) ----------------------------

    def manage_radios(self):
        """Диалог управления интернет-станциями: правка radios.json."""
        dialog = RadiosDialog(self.radios, self.genres, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.radios = dialog.stations()
        self._radiosByGenre = None  # список изменился — сбрасываем кэш фильтра
        self._write_json('radios.json', self.radios)
        self._sync_genres()
        self._refresh_stations()

    def _sync_genres(self):
        """Добавление в genres.json жанров, появившихся в станциях."""
        known = set(self.genres)
        extra = sorted({radio.get("genre") for radio in self.radios
                        if radio.get("genre") and radio.get("genre") not in known})
        if not extra:
            return
        self.genres = sorted(known | set(extra))
        self._write_json('genres.json', self.genres)

    def _refresh_stations(self):
        """Обновление списков жанров и станций после правки radios.json."""
        genre = self.cbGenres.currentText()
        name = self.cbRadios.currentText()
        url = self.cbRadios.itemData(self.cbRadios.currentIndex())

        # Перезаполнение жанров (могли появиться новые) с сохранением выбора
        self._fill_genres()
        index = self.cbGenres.findText(genre)
        self.cbGenres.blockSignals(True)
        self.cbGenres.setCurrentIndex(index if index >= 0 else 0)
        self.cbGenres.blockSignals(False)
        self.genre_changed()

        # В текущем жанре не осталось станций — переходим к первому непустому
        if self.cbRadios.count() == 0:
            self._select_filled_genre()

        # Возвращаемся к прежней станции, если она ещё существует
        index = self.cbRadios.findText(name)
        if index < 0:
            index = 0 if self.cbRadios.count() else -1
        self.cbRadios.blockSignals(True)
        self.cbRadios.setCurrentIndex(index)
        self.cbRadios.blockSignals(False)

        if self.cbRadios.itemData(self.cbRadios.currentIndex()) != url:
            # Станция изменилась или удалена — обновляем источник и заголовок
            self.radio_changed()
        else:
            self._update_fav_button()
            self._update_availability_label()

    def _select_filled_genre(self):
        """Переключение на первый жанр, в котором есть станции."""
        current = self.cbGenres.currentIndex()
        for i in range(self.cbGenres.count()):
            if self.cbGenres.itemText(i) in (self.FAVORITES, self.HISTORY):
                continue
            self.cbGenres.blockSignals(True)
            self.cbGenres.setCurrentIndex(i)
            self.cbGenres.blockSignals(False)
            self.genre_changed()
            if self.cbRadios.count():
                return
        # Станций нет ни в одном жанре — возвращаем прежний выбор
        self.cbGenres.blockSignals(True)
        self.cbGenres.setCurrentIndex(current)
        self.cbGenres.blockSignals(False)
        self.genre_changed()

    # --- Эквалайзер ----------------------------------------------------------

    def show_equalizer(self):
        """Диалог эквалайзера (изменения применяются на лету)."""
        dialog = EqualizerDialog(self.eq, self)
        dialog.stateChanged.connect(self._apply_equalizer)
        self.eqDialog = dialog
        dialog.exec()
        self.eqDialog = None
        self._apply_equalizer()

    def _apply_equalizer(self):
        """Применение текущего состояния эквалайзера к тракту вывода."""
        self._set_equalizer_active(self.eq.enabled)

    def _set_equalizer_active(self, active: bool):
        """Включение/выключение тракта эквалайзера."""
        active = bool(active)
        if active == self._eqPathActive:
            return
        self._eqPathActive = active
        if active:
            # Штатный вывод глушим: звук пойдёт через наш QAudioSink
            self._reset_audio_pipeline()
            self.audioOutput.setMuted(True)
            self.player.setAudioBufferOutput(self.bufferOutput)
            self.audioTimer.start()
        else:
            self.audioTimer.stop()
            self.player.setAudioBufferOutput(None)
            self._reset_audio_pipeline()
            self.audioOutput.setMuted(False)

    def _reset_audio_pipeline(self):
        """Сброс очереди, фильтров и устройства вывода (смена станции, стоп…)."""
        self.audioQueue.clear()
        self.audioQueueBytes = 0
        self.eq.reset()
        self._stop_audio_sink()

    def _stop_audio_sink(self):
        """Остановка и удаление QAudioSink."""
        if self.audioSink is not None:
            self.audioSink.stop()
            self.audioSink.deleteLater()
        self.audioSink = None
        self.audioSinkFormat = None
        self.audioSinkDevice = None

    def _pause_audio_sink(self, paused: bool):
        """Пауза/продолжение собственного вывода звука (синхронно с плеером)."""
        if self.audioSink is None:
            return
        if paused:
            if self.audioSink.state() == QAudio.State.ActiveState:
                self.audioSink.suspend()
        elif self.audioSink.state() == QAudio.State.SuspendedState:
            self.audioSink.resume()

    def _ensure_audio_sink(self, sample_format, channels: int, rate: int) -> bool:
        """Создание QAudioSink под формат потока (пересоздаётся при смене формата)."""
        key = (rate, channels, sample_format)
        if self.audioSink is not None and self.audioSinkFormat == key:
            return True

        self._stop_audio_sink()
        audio_format = QAudioFormat()
        audio_format.setSampleRate(rate)
        audio_format.setChannelCount(channels)
        audio_format.setSampleFormat(sample_format)

        sink = QAudioSink(QMediaDevices.defaultAudioOutput(), audio_format, self)
        bytes_per_sample = 4 if sample_format == QAudioFormat.SampleFormat.Float else 2
        # Буфер устройства ~0.25 с: небольшая задержка и быстрый отклик на стоп
        sink.setBufferSize(int(rate * channels * bytes_per_sample * 0.25))
        sink.setVolume(self.sliderVolume.value() / 100.0)
        device = sink.start()
        if device is None or not device.isOpen():
            sink.deleteLater()
            self._disable_equalizer_on_error()
            return False

        self.audioSink = sink
        self.audioSinkFormat = key
        self.audioSinkDevice = device
        return True

    def _disable_equalizer_on_error(self):
        """Устройство не приняло формат потока — откат на штатный вывод звука."""
        self.eq.enabled = False
        self._set_equalizer_active(False)
        self.statusBar().showMessage(
            "Эквалайзер недоступен: устройство вывода не приняло формат потока. "
            "Включён обычный вывод звука.", 10000)
        if self.eqDialog is not None:
            self.eqDialog.reload()

    def audio_buffer_received(self, buffer):
        """Приём декодированного блока PCM из плеера, обработка и постановка в очередь."""
        if not self._eqPathActive or buffer is None or not buffer.isValid():
            return
        audio_format = buffer.format()
        sample_format = audio_format.sampleFormat()
        rate = audio_format.sampleRate()
        channels = audio_format.channelCount()
        if sample_format == QAudioFormat.SampleFormat.Float:
            format_name, bytes_per_sample = "float", 4
        elif sample_format == QAudioFormat.SampleFormat.Int16:
            format_name, bytes_per_sample = "int16", 2
        else:
            return
        if channels < 1 or rate <= 0:
            return
        if not self._ensure_audio_sink(sample_format, channels, rate):
            return

        data = self.eq.process(buffer.constData(), format_name, channels, rate)
        if not isinstance(data, (bytes, bytearray)):
            data = bytes(data)
        self.audioQueue.append(data)
        self.audioQueueBytes += len(data)

        # Плеер декодирует с опережением: держим в очереди не больше лимита,
        # иначе радио отстанет от эфира (отбрасываем самые старые блоки)
        limit = int(rate * channels * bytes_per_sample * self.MAX_AUDIO_QUEUE_SEC)
        while self.audioQueueBytes > limit and len(self.audioQueue) > 1:
            self.audioQueueBytes -= len(self.audioQueue.popleft())
            self.eq.reset()

    def pump_audio(self):
        """Подача очереди в QAudioSink по мере освобождения буфера устройства."""
        if self.audioSink is None or self.audioSinkDevice is None:
            return
        while self.audioQueue:
            free = self.audioSink.bytesFree()
            if free <= 0:
                return
            chunk = self.audioQueue[0]
            if len(chunk) <= free:
                self.audioSinkDevice.write(chunk)
                self.audioQueue.popleft()
                self.audioQueueBytes -= len(chunk)
            else:
                self.audioSinkDevice.write(chunk[:free])
                self.audioQueue[0] = chunk[free:]
                self.audioQueueBytes -= free
                return

    # --- Загрузка данных -----------------------------------------------------

    @staticmethod
    def is_valid_station(radio) -> bool:
        """Проверка записи станции: словарь с непустыми name и genre
        и корректным URL (http/https с адресом сервера)."""
        if not isinstance(radio, dict):
            return False
        name = radio.get("name")
        url = radio.get("url")
        genre = radio.get("genre")
        if not isinstance(name, str) or not name.strip():
            return False
        if not isinstance(genre, str) or not genre.strip():
            return False
        if not isinstance(url, str):
            return False
        parsed = QUrl(url.strip())
        return parsed.scheme().lower() in ("http", "https") and bool(parsed.host())

    def _notify_error(self, message: str, detail=None):
        """Сообщение об ошибке: подробности в журнал, кратко — в строку состояния.

        Модальные окна для ошибок загрузки/сохранения не используем, чтобы
        не мешать при старте программы (см. docs/plans.md, «Логирование»).
        """
        text = f"{message}: {detail}" if detail else message
        logger.error(text)
        self.statusBar().showMessage(text.replace("\n", " "), 10000)

    def _data_paths(self, filename) -> list:
        """
        Пути поиска файлов данных: сначала рядом с приложением
        (пользовательские правки), затем в каталоге ресурсов.
        """
        paths = [os.path.join(self.appdir, filename)]
        res_path = os.path.join(self.resdir, filename)
        if res_path not in paths:
            paths.append(res_path)
        return paths

    def _read_json(self, filename):
        """Чтение JSON-файла данных. Возвращает (данные, ошибка)."""
        error = None
        for path in self._data_paths(filename):
            try:
                with open(path, encoding='utf-8') as f:
                    return json.load(f), None
            except (OSError, ValueError) as exc:
                error = exc
        return None, error

    def _write_json(self, filename, data) -> bool:
        """Сохранение JSON-файла данных рядом с приложением."""
        path = os.path.join(self.appdir, filename)
        try:
            with open(path, "w", encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except OSError as exc:
            self._notify_error(f"Не удалось сохранить {filename}", exc)
            return False
        return True

    def _fill_genres(self):
        """Заполнение cbGenres жанрами из genres.json и виртуальными жанрами."""
        current = self.cbGenres.currentText()
        self.cbGenres.blockSignals(True)
        self.cbGenres.clear()
        self.cbGenres.addItems(self.genres)
        self.cbGenres.model().sort(0)
        # Виртуальные жанры — наверху списка
        self.cbGenres.insertItem(0, self.HISTORY)
        self.cbGenres.insertItem(0, self.FAVORITES)
        index = self.cbGenres.findText(current) if current else -1
        if index >= 0:
            self.cbGenres.setCurrentIndex(index)
        self.cbGenres.blockSignals(False)

    def load_genres(self):
        _genres, error = self._read_json('genres.json')
        if error is not None:
            self._notify_error("Не удалось загрузить genres.json", error)
        self.genres = _genres if isinstance(_genres, list) else []
        self._fill_genres()
        self.genre_changed()

    def load_radios(self):
        """Загрузка списка станций; битые записи пропускаются с предупреждением."""
        _radios, error = self._read_json('radios.json')
        if error is not None:
            self._notify_error("Не удалось загрузить radios.json", error)
        stations = _radios if isinstance(_radios, list) else []

        valid, skipped = [], []
        for radio in stations:
            if self.is_valid_station(radio):
                valid.append(radio)
            else:
                skipped.append(radio)

        if skipped:
            names = ", ".join(
                str(radio.get("name") if isinstance(radio, dict) else radio)[:40]
                for radio in skipped[:5])
            message = (f"radios.json: пропущено некорректных записей — {len(skipped)} "
                       f"(нужны name, genre и URL http/https): {names}")
            logger.warning(message)
            self.statusBar().showMessage(message, 15000)

        logger.info("Станций загружено: %d, пропущено: %d", len(valid), len(skipped))
        self.radios = valid
        self._radiosByGenre = None  # список изменился — сбрасываем кэш фильтра

    def load_style(self) -> str:
        """
        Загрузка стиля (CSS). Файл задаётся ключом "style" в config.json:
        относительное имя ищется рядом с приложением, затем в каталоге ресурсов;
        можно указать и полный путь. Если файл не найден — берётся style.css.
        :return: Строка с CSS
        """
        name = self.config.get("style")
        name = name.strip() if isinstance(name, str) else ""
        if not name:
            name = self.DEFAULT_STYLE

        css = self._read_style(name)
        if css is not None:
            self.styleFile = name
            return css

        # Файл из конфига не найден — откат на стиль по умолчанию
        if name != self.DEFAULT_STYLE:
            self.statusBar().showMessage(
                f"Файл стиля «{name}» не найден или не читается — "
                f"используется {self.DEFAULT_STYLE}", 8000)
        self.styleFile = self.DEFAULT_STYLE
        css = self._read_style(self.DEFAULT_STYLE)
        return css if css is not None else ""

    def _read_style(self, name):
        """Чтение CSS-файла: полный путь как есть, иначе поиск в appdir и resdir."""
        paths = [name] if os.path.isabs(name) else self._data_paths(name)
        for path in paths:
            try:
                with open(path, encoding='utf-8') as f:
                    return f.read()
            except (OSError, ValueError):
                continue
        return None

    def filter_radios(self, genre: str) -> list:
        """Станции выбранного жанра (из кэша индекса по жанрам)."""
        if self._radiosByGenre is None:
            self._index_radios()
        return list(self._radiosByGenre.get(genre, []))

    def _index_radios(self):
        """Индекс станций по жанрам: строится один раз, сбрасывается при правке списка."""
        index = {}
        for radio in self.radios:
            index.setdefault(radio.get("genre"), []).append(radio)
        self._radiosByGenre = index

    def restore_state(self):
        """Восстановление выбранных жанра и станции из конфига (по имени)."""
        genre = self.config.get("genre")
        index = self.cbGenres.findText(genre) if genre else -1
        if index >= 0:
            self.cbGenres.setCurrentIndex(index)
        else:
            # В конфиге жанра нет (или он не найден) — берём первый непустой
            self._select_filled_genre()

        radio = self.config.get("radio")
        if radio:
            idx = self.cbRadios.findText(radio)
            if idx >= 0:
                self.cbRadios.setCurrentIndex(idx)

        volume = self.config.get("volume")
        if isinstance(volume, int) and 0 <= volume <= 100:
            self.sliderVolume.setValue(volume)

        self.radio_changed()

    def save_config(self):
        self.config["genre"] = self.cbGenres.currentText()
        self.config["radio"] = self.cbRadios.currentText()
        self.config["volume"] = self.sliderVolume.value()
        self.config["style"] = self.styleFile
        self.config["stats"] = self._get_stats()
        self.config["equalizer"] = self.eq.settings()
        try:
            with open(os.path.join(self.appdir, 'config.json'), "w", encoding='utf-8') as f:
                json.dump(self.config, f, ensure_ascii=False, indent=1)
        except OSError as exc:
            self._notify_error("Не удалось сохранить config.json", exc)

    def load_config(self):
        """Чтение настроек: config.json рядом с приложением, затем в ресурсах,
        затем шаблон config.default.json."""
        for path in (os.path.join(self.appdir, 'config.json'),
                     os.path.join(self.resdir, 'config.json'),
                     os.path.join(self.resdir, 'config.default.json')):
            try:
                with open(path, encoding='utf-8') as f:
                    self.config = json.load(f)
                logger.info("Настройки загружены из %s", path)
                return
            except (OSError, ValueError):
                continue
        logger.info("Файл настроек не найден — используются значения по умолчанию")
        self.config = {}

    def changeEvent(self, event):
        # При минимизации окна сворачиваем приложение в трей.
        if (event.type() == QEvent.Type.WindowStateChange
                and self.isMinimized()):
            QTimer.singleShot(0, self.hide)
            if self.trayIcon.isVisible():
                self.trayIcon.showMessage(
                    self.title,
                    "Приложение свёрнуто в трей",
                    QSystemTrayIcon.MessageIcon.Information,
                    2000)
        super().changeEvent(event)

    def closeEvent(self, event):
        # При закрытии окна приложение завершается (выход).
        self.reconnectTimer.stop()
        self.audioTimer.stop()
        self._stop_audio_sink()
        self.settings.setValue("geometry", self.saveGeometry())
        self.save_config()
        super().closeEvent(event)

    def error(self, error, error_string):
        self.set_state(self.STATE_ERROR, "Ошибка")
        self.statusBar().showMessage(f"Error: {error_string}")
        if error in (QMediaPlayer.Error.ResourceError,
                     QMediaPlayer.Error.NetworkError):
            self.register_failure(self.cbRadios.currentText())
            self._update_availability_label()
            self.schedule_reconnect()


def main():
    # Журнал настраивается до создания окна: ошибки загрузки данных попадут в файл
    _, appdir = get_app_dirs()
    setup_logging(appdir)
    logger.info("Запуск INetRadio, каталог приложения: %s", appdir)
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    exit_code = app.exec()
    logger.info("Завершение работы, код: %s", exit_code)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())