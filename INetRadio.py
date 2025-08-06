import json
import os
import sys  # Этот модуль нужен для доступа к аргументам командной строки
# import rc_icons  # Иконки
import rc_icons  # Иконки

from PySide6.QtCore import (QSize, QUrl, Qt)
from PySide6.QtGui import QIcon, QPalette, QColor
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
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
    QStatusBar)


# :TODO: Добавить обработку ошибок и сообщения о них

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.config = {}
        self.radios = []
        self.basedir = os.path.dirname(__file__)
        """
        palette = QPalette()
        palette.setColor(QPalette.ColorRole.Window, QColor(2, 87, 119))
        palette.setColor(QPalette.ColorRole.WindowText, QColor(250, 250, 250))
        palette.setColor(QPalette.ColorRole.Button, QColor(2, 87, 119))
        palette.setColor(QPalette.ColorRole.Text, QColor(250, 250, 256))
        self.setPalette(palette)
        """

        self.iconPause = QIcon(":/icons/pause.png")
        self.iconStart = QIcon(":/icons/start.png")
        self.title = "Internet Radio v1.0"
        self.setWindowTitle(self.title)
        self.setWindowIconText(self.title)
        self.setFixedSize(QSize(400, 150))
        self.setStatusBar(QStatusBar(self))

        self.setWindowIcon(QIcon(":/icons/INetRadio.png"))
        self.audioOutput = QAudioOutput()
        self.player = QMediaPlayer(None)
        self.player.setAudioOutput(self.audioOutput)
        self.player.errorOccurred.connect(self.error)
        self.audioOutput.setVolume(5)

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

        self.cbGenres = QComboBox()
        self.cbGenres.currentIndexChanged.connect(self.genre_changed)

        self.cbRadios = QComboBox()
        self.cbRadios.currentIndexChanged.connect(self.radio_changed)

        layout2.addWidget(labelGenre, 0, 0)
        layout2.addWidget(labelStation, 1, 0)
        layout2.addWidget(self.cbGenres, 0, 1)
        layout2.addWidget(self.cbRadios, 1, 1)

        self.button = QPushButton("Play")
        self.button.setCheckable(True)
        self.button.released.connect(self.button_released)
        self.button.setIcon(self.iconStart)
        self.button.setMaximumSize(QSize(100, 30))
        #self.button.setPalette(palette)
        layout3.addWidget(self.button)

        layout1.addLayout(layout2)
        layout1.addLayout(layout3)
        widget = QWidget()
        widget.setLayout(layout1)
        self.setCentralWidget(widget)
        self.load_config()
        self.load_radios()
        self.load_genres()
        self.cbGenres.setCurrentIndex(self.config.get("genre"))
        self.cbRadios.setCurrentIndex(self.config.get("radio"))

        # Установка стиля по умолчанию
        self.setStyleSheet(self.load_default_style())

    def set_statusbar_text(self):
        if self.button.isChecked():
            _preamble = "Playing: "
        else:
            _preamble = "Paused: "
        self.statusBar().showMessage(_preamble + self.player.source().url())

    def button_released(self):
        if self.button.isChecked():
            self.player.play()
            self.button.setText("Pa&use")
            self.button.setIcon(self.iconPause)
        else:
            self.player.pause()
            self.button.setText("Pl&ay")
            self.button.setIcon(self.iconStart)

        self.set_statusbar_text()

    def load_genres(self):
        with open(os.path.join(self.basedir, 'genres.json')) as f:
            _genres = json.load(f)
            f.close()
        self.cbGenres.addItems(_genres)
        self.cbGenres.model().sort(0)

    def load_radios(self):
        with open(os.path.join(self.basedir, 'radios.json')) as f:
            self.radios = json.load(f)

    def load_default_style(self) -> str:
        """
        Загрузка стиля по умолчанию
        :return: Строка с CSS
        """
        with open(os.path.join(self.basedir, 'style.css')) as f:
            return str(f.read())

    def filter_radios(self, genre: str) -> list:
        _filtered_radios = filter(lambda radio: radio.get("genre") == genre, self.radios)
        return list(_filtered_radios)

    def genre_changed(self):
        _filtered_radios = self.filter_radios(self.cbGenres.currentText())
        self.cbRadios.clear()
        for _radio in _filtered_radios:
            self.cbRadios.addItem(_radio.get("name"), userData=_radio.get("url"))
        self.cbRadios.model().sort(0)

    def radio_changed(self):
        url = self.cbRadios.itemData(self.cbRadios.currentIndex())
        if url:
            self.player.setSource(QUrl(url))
        if self.button.isChecked():
            self.player.play()
        self.set_statusbar_text()

    def save_config(self):
        self.config["genre"] = self.cbGenres.currentIndex()
        self.config["radio"] = self.cbRadios.currentIndex()
        with open(os.path.join(self.basedir, 'config.json'), "w") as f:
            json.dump(self.config, f)

    def load_config(self):
        with open(os.path.join(self.basedir, 'config.json'), "r") as f:
            self.config = json.load(f)

    def error(self, error, error_string):
        self.statusBar().showMessage(f"Error: {error_string}")


app = QApplication(sys.argv)
rc_icons.qInitResources()
#app.setStyle('windows')
window = MainWindow()
window.show()
app.exec()
window.save_config()
