"""
Диалоги управления списком интернет-станций (radios.json).

StationDialog — форма одной станции (название, URL, жанр) с проверкой полей.
RadiosDialog  — список станций: поиск, фильтр по жанру, добавление, правка, удаление.
"""

from PySide6.QtCore import QSize, QUrl, Qt
from PySide6.QtGui import (
    QAction,
    QColor,
    QIcon,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
    QShortcut)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

# Пункт фильтра «показать все жанры»
ALL_GENRES = "Все жанры"


class StationDialog(QDialog):
    """Диалог добавления/редактирования одной станции."""

    def __init__(self, parent=None, station=None, genres=None, names=None):
        super().__init__(parent)
        self.setWindowTitle("Станция")
        self.setMinimumWidth(460)

        # Имена остальных станций — для проверки уникальности названия
        self._names = set(names or [])
        # Исходная запись: прочие её ключи (например, comment) сохраняем
        self._station = dict(station) if station else {}

        self.editName = QLineEdit()
        self.editName.setPlaceholderText("Название станции")
        self.editUrl = QLineEdit()
        self.editUrl.setPlaceholderText("http://example.com:8000/stream")

        self.cbGenre = QComboBox()
        self.cbGenre.setEditable(True)
        self.cbGenre.addItems(sorted(genres or []))
        self.cbGenre.setCurrentIndex(-1)
        self.cbGenre.lineEdit().setPlaceholderText("Жанр")

        form = QFormLayout()
        form.addRow("Название", self.editName)
        form.addRow("URL", self.editUrl)
        form.addRow("Жанр", self.cbGenre)

        # Стиль приложения убирает рамки/паддинги — задаём минимальные размеры
        for widget in (self.editName, self.editUrl, self.cbGenre):
            widget.setMinimumHeight(24)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        okButton = buttons.button(QDialogButtonBox.StandardButton.Ok)
        cancelButton = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        okButton.setText("Сохранить")
        cancelButton.setText("Отмена")
        for button in (okButton, cancelButton):
            button.setMinimumSize(QSize(96, 28))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

        # Заполнение полей значениями станции
        self.editName.setText(self._station.get("name", ""))
        self.editUrl.setText(self._station.get("url", ""))
        genre = self._station.get("genre", "")
        if genre:
            self.cbGenre.setCurrentText(genre)

    def _warn(self, text: str, widget):
        """Предупреждение с переводом фокуса на проблемное поле."""
        QMessageBox.warning(self, self.windowTitle(), text)
        widget.setFocus()

    def accept(self):
        """Проверка введённых данных перед закрытием диалога."""
        name = self.editName.text().strip()
        url = self.editUrl.text().strip()
        genre = self.cbGenre.currentText().strip()

        if not name:
            self._warn("Укажите название станции.", self.editName)
            return
        if name in self._names:
            self._warn(f"Станция «{name}» уже есть в списке.", self.editName)
            return
        if not url:
            self._warn("Укажите URL потока станции.", self.editUrl)
            return
        parsed = QUrl(url)
        if parsed.scheme().lower() not in ("http", "https") or not parsed.host():
            self._warn("URL должен начинаться с http:// или https:// "
                       "и содержать адрес сервера.", self.editUrl)
            return
        if not genre:
            self._warn("Укажите жанр станции.", self.cbGenre)
            return
        super().accept()

    def station(self) -> dict:
        """Станция в виде словаря (прочие ключи исходной записи сохраняются)."""
        station = dict(self._station)
        station["name"] = self.editName.text().strip()
        station["url"] = self.editUrl.text().strip()
        station["genre"] = self.cbGenre.currentText().strip()
        return station


class RadiosDialog(QDialog):
    """Диалог управления списком станций (radios.json)."""

    def __init__(self, stations, genres, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Управление станциями")
        self.resize(760, 480)

        # Работаем с копией списка: при «Отмена» изменения не сохраняются
        self._stations = [dict(station) for station in (stations or [])
                          if isinstance(station, dict)]
        self._genres = list(genres or [])

        # Фильтры: жанр и поиск по названию/URL
        self.editFilter = QLineEdit()
        self.editFilter.setPlaceholderText("Поиск по названию или URL…")
        self.editFilter.textChanged.connect(self.fill_table)
        # Кнопка очистки — своя (QAction с нарисованным крестиком): штатная
        # setClearButtonEnabled рисуется системной темой и в тёмной теме
        # выглядит тёмным квадратом с неразличимым крестиком
        self.clearFilterAction = QAction(self._clear_icon(), "Очистить", self.editFilter)
        self.clearFilterAction.setToolTip("Очистить строку поиска")
        self.clearFilterAction.triggered.connect(self.editFilter.clear)
        self.editFilter.addAction(self.clearFilterAction,
                                  QLineEdit.ActionPosition.TrailingPosition)
        self.editFilter.textChanged.connect(
            lambda text: self.clearFilterAction.setVisible(bool(text)))
        self.clearFilterAction.setVisible(False)

        self.cbFilterGenre = QComboBox()
        self.cbFilterGenre.currentIndexChanged.connect(self.fill_table)

        # Стиль приложения убирает рамки/паддинги — задаём минимальные размеры
        for widget in (self.editFilter, self.cbFilterGenre):
            widget.setMinimumHeight(24)

        filterLayout = QHBoxLayout()
        filterLayout.addWidget(QLabel("Жанр"))
        filterLayout.addWidget(self.cbFilterGenre)
        filterLayout.addWidget(self.editFilter, 1)

        # Таблица станций: индекс записи хранится в данных первого столбца
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Название", "URL", "Жанр"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.doubleClicked.connect(self.edit_station)
        self.table.itemSelectionChanged.connect(self._update_buttons)

        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setColumnWidth(0, 220)

        self.buttonAdd = QPushButton("Добавить")
        self.buttonAdd.setToolTip("Добавить новую станцию")
        self.buttonAdd.clicked.connect(self.add_station)

        self.buttonEdit = QPushButton("Изменить")
        self.buttonEdit.setToolTip("Изменить выбранную станцию")
        self.buttonEdit.clicked.connect(self.edit_station)

        self.buttonDelete = QPushButton("Удалить")
        self.buttonDelete.setToolTip("Удалить выбранную станцию (Delete)")
        self.buttonDelete.clicked.connect(self.delete_station)

        for button in (self.buttonAdd, self.buttonEdit, self.buttonDelete):
            button.setMinimumSize(QSize(96, 28))

        self.labelCount = QLabel("")

        buttonsLayout = QHBoxLayout()
        buttonsLayout.addWidget(self.buttonAdd)
        buttonsLayout.addWidget(self.buttonEdit)
        buttonsLayout.addWidget(self.buttonDelete)
        buttonsLayout.addWidget(self.labelCount, 1)

        dialogButtons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        okButton = dialogButtons.button(QDialogButtonBox.StandardButton.Ok)
        cancelButton = dialogButtons.button(QDialogButtonBox.StandardButton.Cancel)
        okButton.setText("Сохранить")
        cancelButton.setText("Отмена")
        for button in (okButton, cancelButton):
            button.setMinimumSize(QSize(96, 28))
        dialogButtons.accepted.connect(self.accept)
        dialogButtons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(filterLayout)
        layout.addWidget(self.table, 1)
        layout.addLayout(buttonsLayout)
        layout.addWidget(dialogButtons)

        # Delete — удаление выбранной станции
        QShortcut(QKeySequence("Delete"), self.table, activated=self.delete_station)

        self.fill_table()

    # --- Внутренние помощники -----------------------------------------------

    @staticmethod
    def _clear_icon() -> QIcon:
        """Крестик «×» для кнопки очистки строки поиска.

        Рисуем в коде, а не берём из системной темы: в тёмной теме штатный
        значок QLineEdit получается тёмным на тёмном и не читается.
        """
        pixmap = QPixmap(16, 16)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("darkblue"), 2))
        painter.drawLine(4, 4, 12, 12)
        painter.drawLine(12, 4, 4, 12)
        painter.end()
        return QIcon(pixmap)

    def _all_genres(self) -> list:
        """Все известные жанры: из genres.json и из текущего списка станций."""
        genres = set(self._genres)
        genres.update(s.get("genre") for s in self._stations if s.get("genre"))
        return sorted(genres)

    def _names(self, exclude_index: int = -1) -> set:
        """Имена станций, кроме станции с указанным индексом."""
        return {s.get("name") for i, s in enumerate(self._stations)
                if i != exclude_index and s.get("name")}

    def _station_index(self) -> int:
        """Индекс станции из выделенной строки таблицы (-1 — ничего не выбрано)."""
        row = self.table.currentRow()
        if row < 0:
            return -1
        item = self.table.item(row, 0)
        if item is None:
            return -1
        index = item.data(Qt.ItemDataRole.UserRole)
        return index if isinstance(index, int) else -1

    def _select_station(self, index: int):
        """Выделение строки таблицы, соответствующей станции с указанным индексом."""
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == index:
                self.table.selectRow(row)
                return

    def _sync_filter_genres(self):
        """Обновление списка жанров в фильтре (могли появиться новые)."""
        genres = self._all_genres()
        current_genres = [self.cbFilterGenre.itemText(i)
                          for i in range(1, self.cbFilterGenre.count())]
        if current_genres == genres:
            return
        current = self.cbFilterGenre.currentText()
        self.cbFilterGenre.blockSignals(True)
        self.cbFilterGenre.clear()
        self.cbFilterGenre.addItem(ALL_GENRES)
        self.cbFilterGenre.addItems(genres)
        index = self.cbFilterGenre.findText(current)
        self.cbFilterGenre.setCurrentIndex(index if index >= 0 else 0)
        self.cbFilterGenre.blockSignals(False)

    def _update_buttons(self):
        """Кнопки правки/удаления активны только при выбранной станции."""
        selected = self._station_index() >= 0
        self.buttonEdit.setEnabled(selected)
        self.buttonDelete.setEnabled(selected)

    # --- Наполнение таблицы --------------------------------------------------

    def fill_table(self):
        """Заполнение таблицы станциями с учётом фильтров поиска и жанра."""
        self._sync_filter_genres()
        text = self.editFilter.text().strip().lower()
        genre = self.cbFilterGenre.currentText()

        self.table.setRowCount(0)
        for index, station in enumerate(self._stations):
            name = station.get("name", "")
            url = station.get("url", "")
            if genre != ALL_GENRES and station.get("genre") != genre:
                continue
            if text and text not in name.lower() and text not in url.lower():
                continue
            row = self.table.rowCount()
            self.table.insertRow(row)
            itemName = QTableWidgetItem(name)
            itemName.setData(Qt.ItemDataRole.UserRole, index)
            itemName.setToolTip(name)
            self.table.setItem(row, 0, itemName)
            itemUrl = QTableWidgetItem(url)
            itemUrl.setToolTip(url)
            self.table.setItem(row, 1, itemUrl)
            self.table.setItem(row, 2, QTableWidgetItem(station.get("genre", "")))

        self.labelCount.setText(f"Показано: {self.table.rowCount()} "
                                f"из {len(self._stations)}")
        self._update_buttons()

    # --- Действия над списком ------------------------------------------------

    def add_station(self):
        """Добавление новой станции."""
        dialog = StationDialog(self, genres=self._all_genres(), names=self._names())
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self._stations.append(dialog.station())
        self.fill_table()
        self._select_station(len(self._stations) - 1)

    def edit_station(self):
        """Редактирование выбранной станции."""
        index = self._station_index()
        if index < 0:
            return
        dialog = StationDialog(self, station=self._stations[index],
                               genres=self._all_genres(),
                               names=self._names(exclude_index=index))
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self._stations[index] = dialog.station()
        self.fill_table()
        self._select_station(index)

    def delete_station(self):
        """Удаление выбранной станции (с подтверждением)."""
        index = self._station_index()
        if index < 0:
            return
        name = self._stations[index].get("name", "")
        answer = QMessageBox.question(self, "Удаление станции",
                                      f"Удалить станцию «{name}» из radios.json?")
        if answer != QMessageBox.StandardButton.Yes:
            return
        del self._stations[index]
        self.fill_table()

    def stations(self) -> list:
        """Итоговый список станций (копия)."""
        return [dict(station) for station in self._stations]
