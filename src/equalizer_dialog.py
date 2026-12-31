"""Диалог 3-полосного эквалайзера (Bass / Mid / Treble)."""

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
)

from equalizer import BANDS, CUSTOM_PRESET, MAX_GAIN, MIN_GAIN, PRESETS


class EqualizerDialog(QDialog):
    """Диалог эквалайзера: включение, пресеты и ползунки полос.

    Изменения применяются сразу (сигнал stateChanged), кнопки «Отмена» нет —
    диалог только закрывают.
    """

    stateChanged = Signal()

    def __init__(self, equalizer, parent=None):
        super().__init__(parent)
        self.eq = equalizer
        self._loading = False
        self.setWindowTitle("Эквалайзер")
        self.setMinimumWidth(360)

        self.cbEnabled = QCheckBox("Включить эквалайзер")
        self.cbEnabled.toggled.connect(self._on_enabled)

        self.cbPreset = QComboBox()
        self.cbPreset.addItems(list(PRESETS.keys()) + [CUSTOM_PRESET])
        self.cbPreset.currentTextChanged.connect(self._on_preset)

        presetLayout = QHBoxLayout()
        presetLayout.addWidget(QLabel("Пресет"))
        presetLayout.addWidget(self.cbPreset, 1)

        # Ползунки полос: значение / ползунок / название с частотой
        self.sliders = []
        self.valueLabels = []
        bandsLayout = QGridLayout()
        bandsLayout.setHorizontalSpacing(24)
        for column, (title, _kind, freq, _q) in enumerate(BANDS):
            labelValue = QLabel(self._format_gain(0))
            labelValue.setAlignment(Qt.AlignmentFlag.AlignCenter)

            slider = QSlider(Qt.Orientation.Vertical)
            slider.setRange(int(MIN_GAIN), int(MAX_GAIN))
            slider.setSingleStep(1)
            slider.setPageStep(3)
            slider.setTickInterval(3)
            slider.setTickPosition(QSlider.TickPosition.TicksBothSides)
            slider.setMinimumHeight(150)
            slider.setMaximumWidth(40)
            slider.setToolTip(f"{title}: {freq:.0f} Гц")
            slider.valueChanged.connect(
                lambda value, index=column: self._on_gain_changed(index, value))

            freq_text = f"{freq:.0f} Гц" if freq < 1000 else f"{freq / 1000:.0f} кГц"
            labelName = QLabel(f"{title}\n{freq_text}")
            labelName.setAlignment(Qt.AlignmentFlag.AlignCenter)

            bandsLayout.addWidget(labelValue, 0, column)
            bandsLayout.addWidget(slider, 1, column, Qt.AlignmentFlag.AlignHCenter)
            bandsLayout.addWidget(labelName, 2, column)

            self.sliders.append(slider)
            self.valueLabels.append(labelValue)

        self.buttonReset = QPushButton("Сброс")
        self.buttonReset.setToolTip("Сбросить все полосы в 0 дБ (пресет Flat)")
        self.buttonReset.setMinimumSize(QSize(96, 28))
        self.buttonReset.clicked.connect(self._on_reset)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("Закрыть")
        buttons.button(QDialogButtonBox.StandardButton.Close).setMinimumSize(QSize(96, 28))
        buttons.rejected.connect(self.reject)

        bottomLayout = QHBoxLayout()
        bottomLayout.addWidget(self.buttonReset)
        bottomLayout.addStretch(1)
        bottomLayout.addWidget(buttons)

        layout = QVBoxLayout(self)
        layout.addWidget(self.cbEnabled)
        layout.addLayout(presetLayout)
        layout.addLayout(bandsLayout, 1)
        layout.addLayout(bottomLayout)

        self.reload()

    # --- Внутреннее ----------------------------------------------------------

    @staticmethod
    def _format_gain(value: int) -> str:
        """Подпись усиления полосы в дБ."""
        return "0 дБ" if value == 0 else f"{value:+d} дБ"

    def reload(self):
        """Синхронизация виджетов с текущими настройками эквалайзера."""
        self._loading = True
        self.cbEnabled.setChecked(self.eq.enabled)
        for index, slider in enumerate(self.sliders):
            value = int(round(self.eq.gain(index)))
            slider.setValue(value)
            self.valueLabels[index].setText(self._format_gain(value))
        self.cbPreset.setCurrentText(self.eq.preset_name())
        self._loading = False

    def _sync_preset(self):
        """Обновление поля пресета после ручного изменения ползунка."""
        self._loading = True
        self.cbPreset.setCurrentText(self.eq.preset_name())
        self._loading = False

    # --- Обработчики ---------------------------------------------------------

    def _on_enabled(self, checked: bool):
        if self._loading:
            return
        self.eq.enabled = bool(checked)
        self.stateChanged.emit()

    def _on_gain_changed(self, index: int, value: int):
        if self._loading:
            return
        self.eq.set_gain(index, value)
        self.valueLabels[index].setText(self._format_gain(value))
        self._sync_preset()
        if not self.cbEnabled.isChecked():
            # Ручная настройка полос сама включает эквалайзер
            self.cbEnabled.setChecked(True)
        else:
            self.stateChanged.emit()

    def _on_preset(self, name: str):
        if self._loading or name == CUSTOM_PRESET:
            return
        self.eq.set_preset(name)
        self.reload()
        if name != "Flat" and not self.cbEnabled.isChecked():
            # Выбор не «плоского» пресета включает эквалайзер
            self.cbEnabled.setChecked(True)
        else:
            self.stateChanged.emit()

    def _on_reset(self):
        self.eq.set_preset("Flat")
        self.reload()
        self.stateChanged.emit()
