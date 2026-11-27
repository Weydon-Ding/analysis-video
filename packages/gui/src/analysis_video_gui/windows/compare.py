"""对比人工真值标记与检测结果，在容差内最近匹配，计算 precision/recall，可导出 compare.json 支持检测器调优。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDoubleSpinBox, QHBoxLayout, QHeaderView, QLabel,
                               QPushButton, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from analysis_video.manifest import write_json_atomic

from ..flags import compare_metrics
from ..i18n import tr
from ..session import Session
from . import ChildWindow, fmt_time


class CompareWindow(ChildWindow):
    def __init__(self, session: Session):
        super().__init__(session)
        self.resize(560, 560)

        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        self._tol_label = QLabel()
        top.addWidget(self._tol_label)
        self._tol = QDoubleSpinBox()
        # 仅点击或 Tab 时获取编辑焦点，打开窗口不能抢走全局快捷键；Esc 返回。
        self._tol.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self._tol.setRange(0.5, 10.0)
        self._tol.setSingleStep(0.5)
        self._tol.setValue(2.0)
        self._tol.valueChanged.connect(self._recompute)
        top.addWidget(self._tol)
        top.addStretch()
        self._add_btn = QPushButton()
        self._add_btn.clicked.connect(self._add_flag_here)
        self._del_btn = QPushButton()
        self._del_btn.clicked.connect(self._delete_selected)
        self._export_btn = QPushButton()
        self._export_btn.clicked.connect(self._export)
        for b in (self._add_btn, self._del_btn, self._export_btn):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            top.addWidget(b)
        layout.addLayout(top)

        self._summary = QLabel()
        self._summary.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(self._summary)

        self._table = QTableWidget(0, 4)
        # 四列共享宽度，避免不同语言的标题被默认列宽截断。
        self._table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.cellClicked.connect(self._on_cell_clicked)
        layout.addWidget(self._table)

        self._fp_label = QLabel()
        self._fp_label.setWordWrap(True)
        layout.addWidget(self._fp_label)

        self.bind(session.flags.changed, self._recompute)
        self.bind(session.store.reloaded, self._recompute)
        self.retranslate()

    def retranslate(self) -> None:
        self._tol_label.setText(tr("compare.tolerance"))
        self._tol.setToolTip(tr("compare.tolerance_tip"))
        self._add_btn.setText(tr("compare.add_flag"))
        self._del_btn.setText(tr("compare.delete_selected"))
        self._export_btn.setText(tr("compare.export"))
        self._table.setHorizontalHeaderLabels([
            tr("compare.col_gt"), tr("compare.col_detected"),
            tr("compare.col_gap"), tr("compare.col_verdict")])
        self._recompute()   # 摘要、表格正文与 FP 列表也须重新渲染。

    def _add_flag_here(self) -> None:
        self.session.flags.toggle(self.session.engine.position())

    def _on_cell_clicked(self, row: int, _col: int) -> None:
        # 表格只列当前分析窗口内的标记，不能用全视频数组索引导致跳错行。
        flags = self._scoped_flags()
        if 0 <= row < len(flags):
            self.session.engine.seek(flags[row]["time"])

    def _scoped_flags(self) -> list[dict]:
        """人工标记属于全视频，但指标仅统计当前分析区间，不能把未分析区域计为漏检。"""
        lo, hi = self.session.store.window or [0.0, self.session.store.duration]
        return [f for f in self.session.flags.flags if lo <= f["time"] <= hi]

    def _metrics(self) -> dict:
        detected = [f["time"] for f in self.session.store.frames]
        gt = [f["time"] for f in self._scoped_flags()]
        return compare_metrics(gt, detected, self._tol.value())

    def _recompute(self) -> None:
        m = self._metrics()
        prec = "—" if m["precision"] is None else f"{m['precision']:.1%}"
        rec = "—" if m["recall"] is None else f"{m['recall']:.1%}"
        st = self.session.store
        n_out = len(self.session.flags.flags) - m["n_flags"]
        scope = tr("compare.scope_excluded", count=n_out) if n_out else ""
        self._summary.setText(tr(
            "compare.summary", unit=st.unit, start=st.window[0], end=st.window[1],
            scope=scope, n_flags=m["n_flags"], n_detected=m["n_detected"],
            precision=prec, recall=rec))

        matched_by_flag = {x["flag"]: x for x in m["matched"]}
        flags = self._scoped_flags()
        self._table.setRowCount(len(flags))
        for row, fl in enumerate(flags):
            hit = matched_by_flag.get(fl["time"])
            cells = [fmt_time(fl["time"]),
                     fmt_time(hit["detected"]) if hit else "—",
                     f"{hit['gap']:+.2f}" if hit else "—",
                     tr("compare.tp") if hit else tr("compare.fn")]
            for col, text in enumerate(cells):
                self._table.setItem(row, col, QTableWidgetItem(text))

        if not m["n_flags"]:
            # 无真值时不能列出全部检测为 FP，改为提示用户添加标记。
            self._fp_label.setText(tr("compare.no_gt"))
            return
        fp = m["extra_detected"]
        shown = ", ".join(fmt_time(t) for t in fp[:10])
        more = tr("compare.fp_more", count=len(fp) - 10) if len(fp) > 10 else ""
        self._fp_label.setText(
            tr("compare.fp_list", count=len(fp), shown=shown, more=more) if fp
            else tr("compare.fp_none"))

    def _delete_selected(self) -> None:
        rows = sorted({i.row() for i in self._table.selectedIndexes()}, reverse=True)
        for row in rows:
            self.session.flags.remove(row)

    def _export(self) -> None:
        out = self.session.out_dir / "compare.json"
        write_json_atomic(out, {"flags": self.session.flags.flags, **self._metrics()})
        self._summary.setText(self._summary.text() + tr("compare.exported", name=out.name))
