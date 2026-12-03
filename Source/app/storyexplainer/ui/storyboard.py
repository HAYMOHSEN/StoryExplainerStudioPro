"""Left panel: the list of scenes as cards, with drag-and-drop ordering and file drops."""
from __future__ import annotations

from PySide6.QtCore import QModelIndex, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QAction, QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QListWidget, QListWidgetItem, QMenu,
                               QStyle, QStyledItemDelegate, QToolButton, QVBoxLayout, QWidget)

from ..i18n import fmt_seconds, tr
from . import icons, theme
from .thumbs import ThumbCache
from .widgets import label, tool_button

ROLE_ID = Qt.ItemDataRole.UserRole + 1
CARD_H = 78
THUMB_W, THUMB_H = 104, 58


def two_lines(text: str, font: QFont, width: float) -> tuple[str, str]:
    """First line broken at a word, second line elided: correct for both directions."""
    from PySide6.QtGui import QTextLayout
    fm = QFontMetrics(font)
    if fm.horizontalAdvance(text) <= width:
        return text, ""
    layout = QTextLayout(text, font)
    layout.beginLayout()
    line = layout.createLine()
    line.setLineWidth(width)
    layout.endLayout()
    n = line.textLength()
    first, rest = text[:n].rstrip(), text[n:].lstrip()
    return first, fm.elidedText(rest, Qt.TextElideMode.ElideRight, int(width))


class SceneDelegate(QStyledItemDelegate):
    def __init__(self, board: "Storyboard"):
        super().__init__(board)
        self.board = board

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        return QSize(option.rect.width(), CARD_H + 6)

    def paint(self, p: QPainter, option, index: QModelIndex):
        t = theme.current()
        doc = self.board.doc
        sid = index.data(ROLE_ID)
        scene = doc.project.scene_by_id(sid)
        if scene is None:
            return
        i = doc.project.scene_index(sid)
        tl = doc.timeline()
        st = tl.scenes[i] if 0 <= i < len(tl.scenes) else None
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rtl = option.direction == Qt.LayoutDirection.RightToLeft
        r = QRectF(option.rect).adjusted(8, 3, -8, -3)
        selected = sid == doc.current_id
        multi = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        path = QPainterPath()
        path.addRoundedRect(r, 10, 10)
        if selected:
            p.fillPath(path, theme.color("accent_soft2"))
        elif multi:
            p.fillPath(path, theme.color("accent_soft"))
        elif hover:
            p.fillPath(path, QColor(t["surface3"]))
        else:
            p.fillPath(path, QColor(t["surface2"]))
        if selected:
            p.setPen(QPen(QColor(t["accent"]), 1.5))
            p.drawPath(path)
            edge = r.right() - 3 if rtl else r.left()
            p.fillRect(QRectF(edge, r.center().y() - 13, 3, 26), QColor(t["accent"]))
        # thumbnail
        tx = r.right() - 8 - THUMB_W if rtl else r.x() + 8
        th_rect = QRectF(tx, r.y() + (r.height() - THUMB_H) / 2, THUMB_W, THUMB_H)
        clip = QPainterPath()
        clip.addRoundedRect(th_rect, 6, 6)
        p.save()
        p.setClipPath(clip)
        missing = False
        if scene.kind == "title":
            from PySide6.QtGui import QLinearGradient
            g = QLinearGradient(th_rect.topLeft(), th_rect.bottomRight())
            g.setColorAt(0, QColor(scene.title_bg1))
            g.setColorAt(1, QColor(scene.title_bg2))
            p.fillRect(th_rect, g)
            p.setPen(QColor(scene.title_fg))
            f = QFont(option.font)
            f.setPixelSize(10)
            f.setBold(True)
            p.setFont(f)
            p.drawText(th_rect.adjusted(6, 20, -6, -3), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                       (scene.title_text or tr("scene.title_card"))[:40])
        elif scene.image:
            img = self.board.thumbs.get(scene.image.path, THUMB_W * 2, THUMB_H * 2)
            if img is not None:
                s = max(th_rect.width() / img.width(), th_rect.height() / img.height())
                w, h = img.width() * s, img.height() * s
                p.drawImage(QRectF(th_rect.center().x() - w / 2, th_rect.center().y() - h / 2, w, h), img)
            else:
                p.fillRect(th_rect, QColor(t["surface3"]))
                missing = not scene.image.exists() or self.board.thumbs.failed(scene.image.path, THUMB_W * 2, THUMB_H * 2)
                p.drawPixmap(QPointF(th_rect.center().x() - 10, th_rect.center().y() - 10),
                             icons.pixmap("warning" if missing else "image", "rose" if missing else "text3", 20, p.device().devicePixelRatioF()))
        else:
            p.fillRect(th_rect, QColor(t["surface3"]))
            p.setPen(QPen(QColor(t["border2"]), 1, Qt.PenStyle.DashLine))
            p.drawRoundedRect(th_rect.adjusted(1, 1, -1, -1), 5, 5)
            p.drawPixmap(QPointF(th_rect.center().x() - 10, th_rect.center().y() - 10),
                         icons.pixmap("image_add", "text3", 20, p.device().devicePixelRatioF()))
        p.restore()
        # index badge on thumbnail
        f = QFont(option.font)
        f.setPixelSize(11)
        f.setBold(True)
        p.setFont(f)
        num = str(i + 1)
        fm = QFontMetrics(f)
        bw = max(20, fm.horizontalAdvance(num) + 10)
        badge = QRectF(th_rect.right() - bw - 4 if rtl else th_rect.x() + 4, th_rect.y() + 4, bw, 18)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 150))
        p.drawRoundedRect(badge, 9, 9)
        p.setPen(QColor("#FFFFFF"))
        p.drawText(badge, Qt.AlignmentFlag.AlignCenter, num)
        # text
        text_x0 = r.x() + 12 if rtl else th_rect.right() + 12
        text_x1 = th_rect.x() - 12 if rtl else r.right() - 10
        text_w = text_x1 - text_x0
        title = scene.display_title(90) or tr("scene.untitled", n=i + 1)
        f2 = QFont(option.font)
        f2.setPixelSize(13)
        f2.setWeight(QFont.Weight.DemiBold)
        p.setFont(f2)
        p.setPen(QColor(t["text"]))
        align = (Qt.AlignmentFlag.AlignRight if rtl else Qt.AlignmentFlag.AlignLeft)
        line1, line2 = two_lines(title, f2, text_w)
        lh = QFontMetrics(f2).height()
        p.drawText(QRectF(text_x0, r.y() + 10, text_w, lh), align | Qt.AlignmentFlag.AlignVCenter, line1)
        if line2:
            p.drawText(QRectF(text_x0, r.y() + 10 + lh, text_w, lh), align | Qt.AlignmentFlag.AlignVCenter, line2)
        # meta line: duration + badges
        f3 = QFont(option.font)
        f3.setPixelSize(11)
        p.setFont(f3)
        meta_y = r.bottom() - 24
        x = text_x1 if rtl else text_x0
        dur = fmt_seconds(st.duration) if st else ""

        def put_icon(name: str, color_key: str, tip_text: str = ""):
            nonlocal x
            pm = icons.pixmap(name, color_key, 14, p.device().devicePixelRatioF())
            if rtl:
                x -= 16
                p.drawPixmap(QPointF(x, meta_y + 2), pm)
                x -= 4
            else:
                p.drawPixmap(QPointF(x, meta_y + 2), pm)
                x += 20

        def put_text(s: str, color_key: str):
            nonlocal x
            w = QFontMetrics(f3).horizontalAdvance(s) + 2
            p.setPen(theme.color(color_key))
            if rtl:
                x -= w
                p.drawText(QRectF(x, meta_y, w, 18), Qt.AlignmentFlag.AlignVCenter, s)
                x -= 8
            else:
                p.drawText(QRectF(x, meta_y, w, 18), Qt.AlignmentFlag.AlignVCenter, s)
                x += w + 8

        put_icon("timer", "text3")
        put_text(dur, "text2")
        if scene.narration:
            if not scene.narration.exists():
                put_icon("warning", "rose")
            elif doc.is_measuring(scene.narration.path):
                put_icon("mic", "text3")
            else:
                put_icon("mic", "teal")
        if scene.caption.strip():
            put_icon("closed_caption", "amber")
        if scene.chapter.strip():
            put_icon("book_open", "accent")
        if missing:
            put_icon("warning", "rose")
        p.restore()


class Storyboard(QListWidget):
    files_dropped = Signal(list, int)        # paths, insert index
    order_changed = Signal(list)             # scene ids
    context_requested = Signal(str, object)  # scene id, global pos

    def __init__(self, doc, thumbs: ThumbCache, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.thumbs = thumbs
        self.setObjectName("Storyboard")
        self.setItemDelegate(SceneDelegate(self))
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setMouseTracking(True)
        self.setUniformItemSizes(True)
        self.setSpacing(0)
        self.setAccessibleName(tr("storyboard.title"))
        self._syncing = False
        thumbs.updated.connect(lambda _p: self.viewport().update())
        doc.changed.connect(self._on_doc_changed)
        doc.selection_changed.connect(self._on_selection)
        self.currentItemChanged.connect(self._on_current)
        self.rebuild()

    def rebuild(self):
        self._syncing = True
        ids = [s.id for s in self.doc.project.scenes]
        existing = [self.item(i).data(ROLE_ID) for i in range(self.count())]
        if ids != existing:
            self.clear()
            for sid in ids:
                it = QListWidgetItem()
                it.setData(ROLE_ID, sid)
                s = self.doc.project.scene_by_id(sid)
                it.setData(Qt.ItemDataRole.AccessibleTextRole, s.display_title() if s else sid)
                it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsDragEnabled)
                self.addItem(it)
        self._select_current()
        self._syncing = False
        self.viewport().update()

    def _select_current(self):
        cur = self.doc.current_id
        for i in range(self.count()):
            if self.item(i).data(ROLE_ID) == cur:
                if self.currentRow() != i:
                    self.setCurrentRow(i)
                self.scrollToItem(self.item(i))
                return

    def _on_doc_changed(self, kind: str):
        if kind in ("structure", "reset"):
            self.rebuild()
        else:
            self.viewport().update()

    def _on_selection(self, sid: str):
        self._syncing = True
        self._select_current()
        self._syncing = False
        self.viewport().update()

    def _on_current(self, cur, _prev):
        if self._syncing or cur is None:
            return
        self.doc.select(cur.data(ROLE_ID))

    def selected_ids(self) -> list[str]:
        ids = [it.data(ROLE_ID) for it in self.selectedItems()]
        if not ids and self.doc.current_id:
            ids = [self.doc.current_id]
        return ids

    # ------------------------------------------------------------- drag & drop
    def dragEnterEvent(self, e):  # noqa: N802
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):  # noqa: N802
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):  # noqa: N802
        if e.mimeData().hasUrls():
            paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
            idx = self.indexAt(e.position().toPoint())
            row = idx.row() + 1 if idx.isValid() else self.count()
            e.acceptProposedAction()
            self.files_dropped.emit(paths, row)
            return
        super().dropEvent(e)
        ids = [self.item(i).data(ROLE_ID) for i in range(self.count())]
        if ids != [s.id for s in self.doc.project.scenes]:
            self.order_changed.emit(ids)

    def contextMenuEvent(self, e):  # noqa: N802
        it = self.itemAt(e.pos())
        if it is not None:
            self.doc.select(it.data(ROLE_ID))
        self.context_requested.emit(it.data(ROLE_ID) if it else "", e.globalPos())


class StoryboardPanel(QWidget):
    def __init__(self, doc, thumbs, parent=None):
        super().__init__(parent)
        self.setObjectName("PanelLeft")
        self.doc = doc
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 12, 0, 8)
        lay.setSpacing(8)
        head = QHBoxLayout()
        head.setContentsMargins(16, 0, 10, 0)
        self.title = label(tr("storyboard.title"), "H2")
        self.count = label("", "Faint")
        head.addWidget(self.title)
        head.addStretch(1)
        self.add_btn = tool_button("add", tr("storyboard.add_tip"))
        self.add_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        head.addWidget(self.add_btn)
        lay.addLayout(head)
        sub = QHBoxLayout()
        sub.setContentsMargins(16, 0, 16, 0)
        sub.addWidget(self.count)
        sub.addStretch(1)
        lay.addLayout(sub)
        self.list = Storyboard(doc, thumbs, self)
        lay.addWidget(self.list, 1)
        bar = QHBoxLayout()
        bar.setContentsMargins(10, 0, 10, 0)
        bar.setSpacing(2)
        self.up_btn = tool_button("arrow_up", tr("storyboard.move_up") + "  (Alt+↑)")
        self.down_btn = tool_button("arrow_down", tr("storyboard.move_down") + "  (Alt+↓)")
        self.dup_btn = tool_button("copy", tr("storyboard.duplicate") + "  (Ctrl+D)")
        self.del_btn = tool_button("delete", tr("storyboard.delete") + "  (Del)")
        for b in (self.up_btn, self.down_btn, self.dup_btn):
            bar.addWidget(b)
        bar.addStretch(1)
        bar.addWidget(self.del_btn)
        lay.addLayout(bar)
        doc.changed.connect(lambda _k: self.refresh())
        doc.selection_changed.connect(lambda _s: self.refresh())
        self.refresh()

    def refresh(self):
        tl = self.doc.timeline()
        n = len(self.doc.project.scenes)
        self.count.setText(tr("storyboard.count", n=n, dur=fmt_seconds(tl.total, long=True)))
        has = self.doc.current_scene() is not None
        i = self.doc.current_index()
        self.up_btn.setEnabled(has and i > 0)
        self.down_btn.setEnabled(has and 0 <= i < n - 1)
        self.dup_btn.setEnabled(has)
        self.del_btn.setEnabled(has)
