"""播放器提供视频、按钮、滑块、倍速、静音和时间。拖动实时预览，便于在附近寻找所需画面，无需释放后反复确认。"""
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QPushButton, QSlider,
                               QStyle, QStyleOptionSlider, QVBoxLayout, QWidget)

from ..i18n import tr
from ..playback import RATES
from ..session import Session
from . import ChildWindow, fmt_time


class VideoWidget(QWidget):
    def __init__(self):
        super().__init__()
        self._img: QImage | None = None
        self.setMinimumSize(480, 270)

    def set_image(self, img: QImage) -> None:
        self._img = img
        self.update()

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), Qt.GlobalColor.black)
        if self._img is not None:
            scaled = self._img.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                      Qt.TransformationMode.SmoothTransformation)
            x = (self.width() - scaled.width()) // 2
            y = (self.height() - scaled.height()) // 2
            p.drawImage(x, y, scaled)
        p.end()


class SeekSlider(QSlider):
    """滑块点击任意位置即定位手柄并可继续拖动，替代默认的分页跳跃行为。"""

    def mousePressEvent(self, ev) -> None:
        if ev.button() == Qt.MouseButton.LeftButton:
            self.setSliderDown(True)          # 按下滑块开始拖动预览。
            self._set_from_x(ev.position().x())
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev) -> None:
        if self.isSliderDown():
            self._set_from_x(ev.position().x())
            ev.accept()
            return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev) -> None:
        if ev.button() == Qt.MouseButton.LeftButton and self.isSliderDown():
            self.setSliderDown(False)         # 释放滑块结束拖动预览。
            ev.accept()
            return
        super().mouseReleaseEvent(ev)

    def _set_from_x(self, x: float) -> None:
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        style = self.style()
        groove = style.subControlRect(QStyle.ComplexControl.CC_Slider, opt,
                                      QStyle.SubControl.SC_SliderGroove, self)
        handle = style.subControlRect(QStyle.ComplexControl.CC_Slider, opt,
                                      QStyle.SubControl.SC_SliderHandle, self)
        span = max(groove.width() - handle.width(), 1)
        pos = int(x) - groove.x() - handle.width() // 2
        self.setValue(QStyle.sliderValueFromPosition(
            self.minimum(), self.maximum(), pos, span))


class PlayerWindow(ChildWindow):
    def __init__(self, session: Session):
        super().__init__(session)
        e = session.engine
        self.resize(960, 620)

        layout = QVBoxLayout(self)
        self.video = VideoWidget()
        layout.addWidget(self.video, stretch=1)

        bar = QHBoxLayout()

        def btn(text, cb, tip=""):
            b = QPushButton(text)
            b.setFixedWidth(46)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # 防止按钮吞掉 Space。
            b.clicked.connect(cb)
            if tip:
                b.setToolTip(tip)
            bar.addWidget(b)
            return b

        btn("◀10", lambda: e.seek_relative(-10), "J")
        btn("◀5", lambda: e.seek_relative(-5), "←")
        self._play_btn = btn("▶", e.toggle, "Space")
        btn("5▶", lambda: e.seek_relative(5), "→")
        btn("10▶", lambda: e.seek_relative(10), "L")

        self._rate = QComboBox()
        self._rate.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for r in RATES:
            self._rate.addItem(f"{r}x", r)
        self._rate.setCurrentIndex(RATES.index(1.0))
        self._rate.currentIndexChanged.connect(
            lambda i: e.set_rate(self._rate.itemData(i)))
        bar.addWidget(self._rate)

        self._mute = QPushButton("🔊")
        self._mute.setFixedWidth(40)
        self._mute.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._mute.clicked.connect(lambda: e.set_muted(not e.muted))
        bar.addWidget(self._mute)

        self._time = QLabel("00:00.00 / 00:00.00")
        bar.addWidget(self._time)
        layout.addLayout(bar)

        self._slider = SeekSlider(Qt.Orientation.Horizontal)
        self._slider.setRange(0, int(e.duration * 1000))
        self._slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._slider.sliderPressed.connect(e.begin_scrub)
        self._slider.sliderReleased.connect(e.end_scrub)
        # valueChanged 统一处理拖动、槽点击和滚轮；_on_pos 的 blockSignals 避免反馈环。
        self._slider.valueChanged.connect(self._on_slider_value)
        layout.addWidget(self._slider)

        self.bind(e.frameReady, self._on_frame)
        self.bind(e.positionChanged, self._on_pos)
        self.bind(e.stateChanged, self._on_state)
        self.bind(e.mutedChanged, self._on_muted)
        self.bind(e.rateChanged, self._on_rate)
        self.retranslate()

    def retranslate(self) -> None:
        """播放按钮是符号或键名，不翻译，只更新说明。"""
        self._slider.setToolTip(tr("player.slider_tip"))
        self._rate.setToolTip(tr("player.rate_tip"))
        self._mute.setToolTip(tr("player.mute_tip"))

    def _on_frame(self, img: QImage, pts: float) -> None:
        self.video.set_image(img)

    def _on_state(self, playing: bool) -> None:
        self._play_btn.setText("⏸" if playing else "▶")

    def _on_muted(self, muted: bool) -> None:
        self._mute.setText("🔇" if muted else "🔊")

    def _on_slider_value(self, v: int) -> None:
        t = v / 1000.0
        e = self.session.engine
        # 拖动中连续预览，滚轮或键盘操作则正式 seek。
        e.scrub_to(t) if self._slider.isSliderDown() else e.seek(t)

    def _on_pos(self, t: float) -> None:
        if not self._slider.isSliderDown():
            self._slider.blockSignals(True)
            self._slider.setValue(int(t * 1000))
            self._slider.blockSignals(False)
        # 拖动时也更新时间，预览位置即当前位置。
        self._time.setText(f"{fmt_time(t)} / {fmt_time(self.session.engine.duration)}")

    def _on_rate(self, rate: float) -> None:
        self._rate.blockSignals(True)
        self._rate.setCurrentIndex(RATES.index(rate))
        self._rate.blockSignals(False)
