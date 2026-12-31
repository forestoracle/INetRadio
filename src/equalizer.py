"""
3-полосный эквалайзер (Bass / Mid / Treble) для тракта воспроизведения.

Обработка выполняется на чистом Python (без numpy и scipy): полосы реализованы
биквадратными фильтрами по формулам RBJ Audio EQ Cookbook. Состояние фильтров
сохраняется между блоками, поэтому на стыках блоков нет щелчков.
"""

import array
import math

# Полосы эквалайзера: (название, тип фильтра, частота, добротность)
BANDS = (
    ("Bass", "lowshelf", 100.0, 0.707),
    ("Mid", "peaking", 1000.0, 0.9),
    ("Treble", "highshelf", 8000.0, 0.707),
)

# Пределы усиления полосы, дБ
MIN_GAIN = -12.0
MAX_GAIN = 12.0

# Пресеты: усиления полос в дБ (порядок совпадает с BANDS)
PRESETS = {
    "Flat": (0.0, 0.0, 0.0),
    "Rock": (5.0, 0.0, 4.0),
    "Pop": (-2.0, 3.0, 0.0),
    "Jazz": (3.0, 1.0, 2.0),
    "Classical": (3.0, 0.0, 3.0),
    "Bass Boost": (8.0, 0.0, 0.0),
    "Treble Boost": (0.0, 0.0, 8.0),
    "Voice": (-4.0, 5.0, -1.0),
}

# Название пресета, когда ползунки выставлены вручную
CUSTOM_PRESET = "Пользовательский"


class Equalizer:
    """Эквалайзер: настройки полос и фильтрация блоков PCM."""

    def __init__(self):
        self.enabled = False
        self._gains = [0.0] * len(BANDS)
        self._rate = 0
        self._coeffs = [None] * len(BANDS)
        # Состояние фильтров: по одному [x1, x2, y1, y2] на канал каждой полосы
        self._state = [[[0.0, 0.0, 0.0, 0.0]] for _ in BANDS]

    # --- Настройки -----------------------------------------------------------

    def gain(self, index: int) -> float:
        """Усиление полосы в дБ."""
        return self._gains[index]

    def gains(self) -> list:
        """Усиления всех полос в дБ."""
        return list(self._gains)

    def set_gain(self, index: int, value: float):
        """Установка усиления полосы (значение ограничивается MIN_GAIN..MAX_GAIN)."""
        self._gains[index] = max(MIN_GAIN, min(MAX_GAIN, float(value)))
        self._coeffs[index] = None

    def set_gains(self, values):
        """Установка усилений всех полос списком/кортежем."""
        for index, value in enumerate(list(values)[:len(BANDS)]):
            self.set_gain(index, value)

    def set_preset(self, name: str):
        """Установка пресета по названию."""
        gains = PRESETS.get(name)
        if gains is not None:
            self.set_gains(gains)

    def preset_name(self) -> str:
        """Название текущего пресета или CUSTOM_PRESET при ручной настройке."""
        gains = tuple(round(gain, 1) for gain in self._gains)
        for name, preset in PRESETS.items():
            if tuple(round(gain, 1) for gain in preset) == gains:
                return name
        return CUSTOM_PRESET

    def is_flat(self) -> bool:
        """Все полосы в нуле — фильтровать нечего."""
        return all(abs(gain) < 0.05 for gain in self._gains)

    def reset(self):
        """Сброс состояния фильтров (например, при смене станции)."""
        self._state = [[[0.0, 0.0, 0.0, 0.0]] for _ in BANDS]

    def settings(self) -> dict:
        """Настройки для сохранения в config.json."""
        return {"enabled": bool(self.enabled),
                "preset": self.preset_name(),
                "gains": [round(gain, 1) for gain in self._gains]}

    def apply_settings(self, data):
        """Применение настроек из config.json (устойчиво к мусору в файле)."""
        if not isinstance(data, dict):
            return
        self.enabled = bool(data.get("enabled"))
        gains = data.get("gains")
        if isinstance(gains, (list, tuple)) and len(gains) >= len(BANDS):
            for index, value in enumerate(list(gains)[:len(BANDS)]):
                if isinstance(value, (int, float)):
                    self.set_gain(index, value)
        elif isinstance(data.get("preset"), str):
            self.set_preset(data["preset"])

    # --- Фильтрация ----------------------------------------------------------

    @staticmethod
    def _design(kind: str, freq: float, q: float, gain_db: float, rate: int):
        """Коэффициенты биквадратного фильтра (b0, b1, b2, a1, a2) по RBJ Cookbook."""
        freq = min(freq, rate * 0.45)  # не выходим за половину частоты дискретизации
        amp = 10.0 ** (gain_db / 40.0)
        w0 = 2.0 * math.pi * freq / rate
        cos_w0 = math.cos(w0)
        sin_w0 = math.sin(w0)

        if kind == "peaking":
            alpha = sin_w0 / (2.0 * q)
            b0 = 1.0 + alpha * amp
            b1 = -2.0 * cos_w0
            b2 = 1.0 - alpha * amp
            a0 = 1.0 + alpha / amp
            a1 = -2.0 * cos_w0
            a2 = 1.0 - alpha / amp
        else:
            # Полка с наклоном S = 1
            alpha = sin_w0 / 2.0 * math.sqrt(2.0)
            sqrt_amp = math.sqrt(amp)
            plus = (amp + 1.0) + (amp - 1.0) * cos_w0
            minus = (amp + 1.0) - (amp - 1.0) * cos_w0
            if kind == "lowshelf":
                b0 = amp * (minus + 2.0 * sqrt_amp * alpha)
                b1 = 2.0 * amp * ((amp - 1.0) - (amp + 1.0) * cos_w0)
                b2 = amp * (minus - 2.0 * sqrt_amp * alpha)
                a0 = plus + 2.0 * sqrt_amp * alpha
                a1 = -2.0 * ((amp - 1.0) + (amp + 1.0) * cos_w0)
                a2 = plus - 2.0 * sqrt_amp * alpha
            else:  # highshelf
                b0 = amp * (plus + 2.0 * sqrt_amp * alpha)
                b1 = -2.0 * amp * ((amp - 1.0) + (amp + 1.0) * cos_w0)
                b2 = amp * (plus - 2.0 * sqrt_amp * alpha)
                a0 = minus + 2.0 * sqrt_amp * alpha
                a1 = 2.0 * ((amp - 1.0) - (amp + 1.0) * cos_w0)
                a2 = minus - 2.0 * sqrt_amp * alpha

        return (b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0)

    def _coefficients(self, index: int):
        """Коэффициенты полосы (пересчитываются после изменения усиления)."""
        coeffs = self._coeffs[index]
        if coeffs is None:
            _, kind, freq, q = BANDS[index]
            coeffs = self._design(kind, freq, q, self._gains[index], self._rate)
            self._coeffs[index] = coeffs
        return coeffs

    def _apply_band(self, samples, index: int, channels: int):
        """Применение полосы к массиву float-сэмплов (interleaved) на месте."""
        b0, b1, b2, a1, a2 = self._coefficients(index)
        states = self._state[index]
        while len(states) < channels:
            states.append([0.0, 0.0, 0.0, 0.0])
        total = len(samples)
        for channel in range(channels):
            x1, x2, y1, y2 = states[channel]
            for i in range(channel, total, channels):
                x = samples[i]
                y = b0 * x + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
                x2 = x1
                x1 = x
                y2 = y1
                y1 = y
                samples[i] = y
            states[channel] = [x1, x2, y1, y2]

    def process(self, data, sample_format: str = "float", channels: int = 2,
                rate: int = 44100):
        """
        Обработка блока PCM.

        :param data: bytes/memoryview с сэмплами (interleaved)
        :param sample_format: "float" (Float32) или "int16"
        :param channels: количество каналов
        :param rate: частота дискретизации
        :return: bytes с обработанным блоком или исходные данные, если обрабатывать нечего
        """
        if not data or channels < 1 or rate <= 0:
            return data
        if not self.enabled or self.is_flat():
            return data

        # Коэффициенты зависят от частоты дискретизации — пересчёт при её смене
        if rate != self._rate:
            self._rate = rate
            self._coeffs = [None] * len(BANDS)

        is_float = sample_format == "float"
        if is_float:
            samples = array.array("f")
            samples.frombytes(bytes(data))
        else:
            # int16 приводим к диапазону [-1, 1] — фильтры работают в float
            source = array.array("h")
            source.frombytes(bytes(data))
            samples = array.array("f", [value / 32768.0 for value in source])

        for index in range(len(BANDS)):
            if abs(self._gains[index]) >= 0.05:
                self._apply_band(samples, index, channels)

        if is_float:
            # Клиппинг по диапазону [-1, 1]
            for i, value in enumerate(samples):
                if value > 1.0:
                    samples[i] = 1.0
                elif value < -1.0:
                    samples[i] = -1.0
            return samples.tobytes()

        result = array.array("h", bytes(len(samples) * 2))
        for i, value in enumerate(samples):
            value *= 32768.0
            if value > 32767.0:
                value = 32767.0
            elif value < -32768.0:
                value = -32768.0
            result[i] = int(value)
        return result.tobytes()
