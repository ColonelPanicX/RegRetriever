"""Library screen: tick whole frameworks, a series, or single documents, then download."""

from __future__ import annotations

import webbrowser
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Optional

from PySide6.QtCore import QModelIndex, QPersistentModelIndex, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from regretriever.downloaders.supplied import AlreadyThere, SupplyError
from regretriever.engine import (
    Document,
    Framework,
    add_document,
    documents_for,
    files_on_disk,
)
from regretriever.gui import theme
from regretriever.gui.selection import Picks, PlanItem, names_on_disk, plan, plural
from regretriever.gui.widgets import button, children, label, top_items

if TYPE_CHECKING:
    from regretriever.gui.app import MainWindow, Work

KIND = Qt.ItemDataRole.UserRole  # ("group",) | ("fw", key) | ("section", key) | ("doc", key, name)
ON_PC = Qt.ItemDataRole.UserRole + 1  # True: everything in this row is on this PC
CHECKABLE = Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled
DOCUMENT_FILES = "Documents (*.pdf *.docx *.doc *.xlsx *.xls *.pptx *.csv *.zip);;All files (*)"
TRISTATE = CHECKABLE | Qt.ItemFlag.ItemIsAutoTristate


class _RowDelegate(QStyledItemDelegate):
    """Draws a green dash in the check box of rows already on this PC (until ticked)."""

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        super().paint(painter, option, index)
        if index.column() != 0 or not index.data(ON_PC):
            return
        if Qt.CheckState(index.data(Qt.ItemDataRole.CheckStateRole)) != Qt.CheckState.Unchecked:
            return
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        style = option.widget.style()  # type: ignore[attr-defined]
        where = QStyle.SubElement.SE_ItemViewItemCheckIndicator
        box = QRectF(style.subElementRect(where, opt, option.widget))  # type: ignore[attr-defined]
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(theme.current.good), 2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(QColor(theme.current.good_back))
        painter.drawRoundedRect(box.adjusted(1, 1, -1, -1), 3, 3)
        mid = box.center()
        painter.drawLine(int(mid.x()) - 3, int(mid.y()), int(mid.x()) + 4, int(mid.y()))
        painter.restore()


class LibraryView(QWidget):
    def __init__(self, win: "MainWindow") -> None:
        super().__init__()
        self.setObjectName("body")
        self.win = win
        self.picks: Picks = {}
        self.docs: dict[str, list[Document]] = {}
        self.on_disk: dict[str, set[str]] = {}
        self.fw_items: dict[str, QTreeWidgetItem] = {}
        self._collapsed: set[str] = set()  # groups the user has closed
        self._building = False
        self._filtering = False
        self._search_opened: list[QTreeWidgetItem] = []

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        main = QVBoxLayout()
        main.setContentsMargins(28, 24, 16, 24)
        main.addWidget(label("Library", "h1"))
        main.addWidget(
            label(
                "Tick a framework to get all of it, or open it to pick single documents.", "muted"
            )
        )
        main.addSpacing(12)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search titles, e.g. 800-171 or incident reporting")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("Search documents")
        self._search_timer = QTimer(self, singleShot=True, interval=250)
        self._search_timer.timeout.connect(self._filter)
        self.search.textChanged.connect(lambda _t: self._search_timer.start())
        main.addWidget(self.search)
        main.addSpacing(10)

        self.tree = QTreeWidget()
        self.tree.setAccessibleName("Frameworks and documents")
        self.tree.setColumnCount(3)
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(22)
        self.tree.setItemDelegate(_RowDelegate(self.tree))
        self.tree.itemClicked.connect(self._clicked)
        self.tree.itemExpanded.connect(lambda it: self._group_toggled(it, True))
        self.tree.itemCollapsed.connect(lambda it: self._group_toggled(it, False))
        self.tree.setUniformRowHeights(True)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(1, 130)
        header.resizeSection(2, 150)
        self.tree.itemChanged.connect(self._item_changed)
        self._summary_timer = QTimer(self, singleShot=True, interval=30)
        self._summary_timer.timeout.connect(self._update_summary)
        main.addWidget(self.tree, 1)
        self.empty = label("Nothing matches that search.", "muted")
        self.empty.hide()
        main.addWidget(self.empty)
        row.addLayout(main, 1)
        row.addWidget(self._build_side())

    # --- right-hand panel ------------------------------------------------------------

    def _build_side(self) -> QFrame:
        side = QFrame()
        side.setObjectName("side")
        side.setFixedWidth(300)
        s = QVBoxLayout(side)
        s.setContentsMargins(22, 26, 22, 22)
        self.stats: dict[str, QLabel] = {}
        for heading, rows in (
            ("On this PC", (("here_fw", "Frameworks"), ("here", "Documents"))),
            (
                "Your selection",
                (
                    ("fw", "Frameworks"),
                    ("docs", "Documents"),
                    ("missing", "To download"),
                ),
            ),
        ):
            if self.stats:
                s.addSpacing(14)
            s.addWidget(label(heading, "h2"))
            s.addSpacing(8)
            s.addWidget(self._stat_card(rows))
        s.addSpacing(14)
        s.addWidget(label("Save to", "small"))
        self.folder_label = label("", "path")
        self.folder_label.setWordWrap(True)
        s.addWidget(self.folder_label)
        change = button("Change folder…", "outline")
        change.clicked.connect(self._change_folder)
        s.addWidget(change)
        s.addStretch()
        self.download_btn = button("Download", "primary")
        self.download_btn.clicked.connect(self._download)
        s.addWidget(self.download_btn)
        self.download_sub = label("", "small")
        self.download_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.download_sub.setWordWrap(True)
        s.addWidget(self.download_sub)
        s.addSpacing(8)
        self.update_btn = button("Check for updates")
        self.update_btn.clicked.connect(self._check_updates)
        s.addWidget(self.update_btn)
        note = label(
            "Check for updates looks again at everything already on this PC. Files you "
            "have are checked, not downloaded again.",
            "small",
        )
        note.setWordWrap(True)
        s.addWidget(note)
        return side

    def _stat_card(self, rows: tuple[tuple[str, str], ...]) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        grid = QGridLayout(card)
        grid.setContentsMargins(14, 10, 14, 10)
        for i, (key, text) in enumerate(rows):
            grid.addWidget(label(text, "muted"), i, 0)
            value = label("0", "h3")
            value.setAlignment(Qt.AlignmentFlag.AlignRight)
            grid.addWidget(value, i, 1)
            self.stats[key] = value
        return card

    # --- data ------------------------------------------------------------------------

    def refresh(self) -> None:
        """Re-read what is on disk and rebuild the list, keeping the ticks."""
        if not self._building and self.fw_items:
            self.picks = self.read_picks()
        folder = self.win.folder
        self.folder_label.setText(str(folder))
        for fw in self.win.frameworks:
            self.docs[fw.key] = documents_for(folder, fw)
            self.on_disk[fw.key] = names_on_disk(files_on_disk(folder, fw))
        self._build_tree()
        self._filter()

    def set_picks(self, picks: Picks) -> None:
        """Rebuild from disk with *picks* as the ticks."""
        self.fw_items = {}
        self.picks = dict(picks)
        self.refresh()

    def plan(self) -> list[PlanItem]:
        return plan(self.win.frameworks, self.docs, self.on_disk, self.read_picks())

    # --- tree ------------------------------------------------------------------------

    def _build_tree(self) -> None:
        c = theme.current
        muted, good, warn = QColor(c.muted), QColor(c.good), QColor(c.warn)
        expanded = {
            self._key_of(it)
            for it in self._walk()
            if it.isExpanded() and it.parent() and it not in self._search_opened
        }
        self._building = True
        self.tree.clear()
        self.fw_items = {}
        self._search_opened = []
        base = QFont(self.tree.font())
        bold = QFont(base)
        bold.setBold(True)
        small_caps = QFont(base)
        small_caps.setBold(True)
        small_caps.setPointSizeF(max(base.pointSizeF() - 1.5, 7))
        small_caps.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 108)

        here_fw = here_docs = 0
        group_item: Optional[QTreeWidgetItem] = None
        group_name = None
        for fw in self.win.frameworks:
            if fw.group != group_name:
                group_name = fw.group
                group_item = QTreeWidgetItem(self.tree, [fw.group.upper()])
                group_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                group_item.setFont(0, small_caps)
                group_item.setForeground(0, muted)
                group_item.setFirstColumnSpanned(True)
                group_item.setData(0, KIND, ("group", fw.group))
                if fw.supplied:
                    note = QTreeWidgetItem(
                        group_item,
                        ["Sold by their publisher, or behind a login. Get your copy, then add it."],
                    )
                    note.setFlags(Qt.ItemFlag.ItemIsEnabled)
                    note.setForeground(0, muted)
                    note.setFirstColumnSpanned(True)
            assert group_item is not None
            docs = self.docs.get(fw.key, [])
            here = self.on_disk.get(fw.key, set())
            have = sum(1 for d in docs if d.filename.lower() in here) if docs else len(here)
            here_docs += have
            here_fw += 1 if have else 0
            if fw.supplied:
                self._build_supplied(group_item, fw, docs, have, bold)
                continue
            total = max(fw.expected, len([d for d in docs if not d.watched]))
            item = QTreeWidgetItem(
                group_item,
                [fw.label, plural(total, "document"), self._have_text(have, total)],
            )
            item.setFlags(TRISTATE if docs else CHECKABLE)
            item.setData(0, KIND, ("fw", fw.key))
            item.setFont(0, bold)
            item.setForeground(1, muted)
            item.setForeground(2, good if have else muted)
            if have and have >= total:
                item.setForeground(0, good)
                item.setData(0, ON_PC, True)
            for col in (1, 2):
                item.setTextAlignment(col, Qt.AlignmentFlag.AlignRight | _VCENTER)
            item.setCheckState(0, Qt.CheckState.Unchecked)
            self.fw_items[fw.key] = item
            sections = {d.section for d in docs if d.section}
            parents: dict[str, QTreeWidgetItem] = {}
            for d in sorted(docs, key=lambda d: bool(d.section)):  # single documents first
                parent = item
                if len(sections) > 1 and d.section:
                    name = d.section
                    if name not in parents:
                        sec = QTreeWidgetItem(item, [name, "", ""])
                        sec.setFlags(TRISTATE)
                        sec.setData(0, KIND, ("section", fw.key, name))
                        sec.setForeground(1, muted)
                        sec.setForeground(2, muted)
                        for col in (1, 2):
                            sec.setTextAlignment(col, Qt.AlignmentFlag.AlignRight | _VCENTER)
                        sec.setCheckState(0, Qt.CheckState.Unchecked)
                        parents[name] = sec
                    parent = parents[name]
                on_pc = d.filename.lower() in here
                status = "On this PC" if on_pc else ("Not published" if d.watched else "")
                leaf = QTreeWidgetItem(parent, [d.title, "", status])
                leaf.setFlags(CHECKABLE | Qt.ItemFlag.ItemNeverHasChildren)
                leaf.setData(0, KIND, ("doc", fw.key, d.filename.lower()))
                leaf.setToolTip(
                    0, d.filename if d.title == d.filename else f"{d.title}\n{d.filename}"
                )
                leaf.setForeground(2, good if on_pc else warn)
                if on_pc:
                    leaf.setForeground(0, good)
                    leaf.setData(0, ON_PC, True)
                leaf.setTextAlignment(2, Qt.AlignmentFlag.AlignRight | _VCENTER)
                if not status:
                    leaf.setFirstColumnSpanned(True)  # room for the whole title
                leaf.setCheckState(0, Qt.CheckState.Unchecked)
            for sec in parents.values():
                n = sec.childCount()
                got = sum(1 for c in children(sec) if c.text(2) == "On this PC")
                sec.setText(1, plural(n, "document"))
                sec.setText(2, f"{got:,} on this PC" if got else "")
                sec.setForeground(2, good if got else muted)
                if got == n:
                    sec.setText(2, "All on this PC")
                    sec.setForeground(0, good)
                    sec.setData(0, ON_PC, True)
        self.stats["here_fw"].setText(f"{here_fw:,}")
        self.stats["here"].setText(f"{here_docs:,}")
        self._apply_picks(self.picks)
        for group in top_items(self.tree):
            group.setExpanded(group.text(0) not in self._collapsed)
        for it in self._walk():
            if self._key_of(it) in expanded:
                it.setExpanded(True)
        for col in range(1, 3):
            self.tree.resizeColumnToContents(col)
        self._building = False
        self._update_summary()

    def _build_supplied(
        self,
        group: QTreeWidgetItem,
        fw: Framework,
        docs: list[Document],
        have: int,
        bold: QFont,
    ) -> None:
        """A set whose documents the user adds: placeholders with buttons, nothing to tick."""
        muted, good = QColor(theme.current.muted), QColor(theme.current.good)
        count = f"{have} of {len(docs)} added" if fw.documents else f"{have} added"
        item = QTreeWidgetItem(group, [fw.label, count, ""])
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        item.setData(0, KIND, ("fw", fw.key))
        item.setFont(0, bold)
        item.setForeground(1, good if have else muted)
        item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | _VCENTER)
        what = "Add other files…" if fw.documents else "Add files…"
        self._row_button(item, 2, what, f"{what[:-1]} to {fw.label}", partial(self._add_other, fw))
        if not docs:  # no placeholders to carry the link
            item.setText(1, "")
            self._row_link(item, fw.get_from, fw.label)
        here = self.on_disk.get(fw.key, set())
        for d in docs:
            added = d.filename.lower() in here
            leaf = QTreeWidgetItem(item, [d.title, "", "" if d.placeholder else "Added"])
            leaf.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemNeverHasChildren)
            leaf.setData(0, KIND, ("doc", fw.key, d.filename.lower()))
            leaf.setToolTip(0, f"{d.title}\n{d.filename}" if added else d.title)
            leaf.setForeground(0, good if added else QColor(theme.current.text))
            leaf.setForeground(2, good)
            leaf.setTextAlignment(2, Qt.AlignmentFlag.AlignRight | _VCENTER)
            if d.placeholder:
                text = "Replace…" if added else "Add file…"
                self._row_button(
                    leaf, 2, text, f"{text[:-1]}: {d.title}", partial(self._add_one, fw, d, added)
                )
                if added:
                    leaf.setText(1, "Added")
                    leaf.setForeground(1, good)
                    leaf.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | _VCENTER)
                else:
                    self._row_link(leaf, d.get_from, d.title)

    def _row_button(
        self, item: QTreeWidgetItem, column: int, text: str, spoken: str, run: Callable[[], Any]
    ) -> None:
        b = button(text, "link")
        b.setAccessibleName(spoken)
        b.clicked.connect(lambda _checked=False: run())
        b.setEnabled(column != 2 or not self.win.job_running)  # adding waits for a download
        self.tree.setItemWidget(item, column, b)

    def _row_link(self, item: QTreeWidgetItem, url: str, title: str) -> None:
        self._row_button(
            item, 1, "Where to get it", f"Where to get {title}", partial(webbrowser.open, url)
        )

    @staticmethod
    def _have_text(have: int, total: int) -> str:
        if not have:
            return "Not downloaded"
        return "All on this PC" if have >= total else f"{have:,} on this PC"

    def _apply_picks(self, picks: Picks) -> None:
        for key, item in self.fw_items.items():
            chosen = picks.get(key, frozenset()) if key in picks else frozenset()
            if key in picks and chosen is None:
                item.setCheckState(0, Qt.CheckState.Checked)
                continue
            if item.childCount() == 0:
                item.setCheckState(0, Qt.CheckState.Unchecked)
                continue
            for leaf in _leaves(item):
                _, _, name = leaf.data(0, KIND)
                on = name in (chosen or ())
                leaf.setCheckState(0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)

    def read_picks(self) -> Picks:
        picks: Picks = {}
        for key, item in self.fw_items.items():
            state = item.checkState(0)
            if state == Qt.CheckState.Checked:
                picks[key] = None
            elif state == Qt.CheckState.PartiallyChecked:
                picks[key] = frozenset(
                    leaf.data(0, KIND)[2]
                    for leaf in _leaves(item)
                    if leaf.checkState(0) == Qt.CheckState.Checked
                )
        return picks

    def _walk(self) -> list[QTreeWidgetItem]:
        out: list[QTreeWidgetItem] = []
        stack = top_items(self.tree)
        while stack:
            it = stack.pop()
            out.append(it)
            stack.extend(children(it))
        return out

    @staticmethod
    def _key_of(item: QTreeWidgetItem) -> tuple[str, ...]:
        return tuple(item.data(0, KIND) or ())

    def _clicked(self, item: QTreeWidgetItem, _column: int) -> None:
        """A click anywhere on a group heading opens or closes it, not just on the arrow."""
        if item.parent() is None:
            item.setExpanded(not item.isExpanded())

    def _group_toggled(self, item: QTreeWidgetItem, opened: bool) -> None:
        if self._building or self._filtering or item.parent() is not None:
            return
        if opened:
            self._collapsed.discard(item.text(0))
        else:
            self._collapsed.add(item.text(0))

    def _item_changed(self, _item: QTreeWidgetItem, column: int) -> None:
        if column == 0 and not self._building:
            self._summary_timer.start()

    # --- search ----------------------------------------------------------------------

    def _filter(self) -> None:
        q = self.search.text().strip().lower()
        self._filtering = True  # opening groups for a search is not the user's choice
        for it in self._search_opened:
            it.setExpanded(False)
        self._search_opened = []
        shown_any = False
        for group in top_items(self.tree):
            group_hit = bool(q) and q in group.text(0).lower()
            group_shown = False
            for fw in children(group):
                fw_hit = not q or group_hit or q in fw.text(0).lower()
                doc_hit = False
                for leaf in _leaves(fw):
                    hit = bool(q) and (q in leaf.text(0).lower() or q in leaf.data(0, KIND)[2])
                    leaf.setHidden(not (fw_hit or hit))
                    doc_hit = doc_hit or hit
                for sec in children(fw):
                    inner = children(sec)
                    if inner:
                        visible = any(not c.isHidden() for c in inner)
                        sec.setHidden(not visible)
                        if q and not fw_hit and visible:
                            self._open(sec)
                fw.setHidden(not (fw_hit or doc_hit))
                if q and doc_hit and not fw_hit:
                    self._open(fw)
                group_shown = group_shown or not fw.isHidden()
            group.setHidden(not group_shown)
            if q and group_shown:
                self._open(group)
            shown_any = shown_any or group_shown
        self.empty.setVisible(not shown_any)
        self._filtering = False

    def _open(self, item: QTreeWidgetItem) -> None:
        if not item.isExpanded():
            item.setExpanded(True)
            self._search_opened.append(item)

    # --- summary ---------------------------------------------------------------------

    def _update_summary(self) -> None:
        items = self.plan()
        missing = sum(p.missing for p in items)
        have = sum(p.have for p in items)
        gone = sum(p.not_published for p in items)
        self.stats["fw"].setText(str(len(items)))
        self.stats["docs"].setText(f"{missing + have + gone:,}")
        self.stats["missing"].setText(f"{missing:,}")
        if missing:
            self.download_btn.setText(f"Download {plural(missing, 'document')}")
            self.download_btn.setEnabled(not self.win.job_running)
        elif items:
            self.download_btn.setText("Everything ticked is here")
            self.download_btn.setEnabled(False)
        else:
            self.download_btn.setText("Pick something to download")
            self.download_btn.setEnabled(False)
        notes = []
        if have:
            notes.append(f"{have:,} ticked, already on this PC")
        if gone:
            notes.append(f"{gone:,} not published right now")
        if items and not missing and have:
            notes.append("use Check for updates to look for newer versions")
        self.download_sub.setText(" · ".join(notes))
        here = any(self.on_disk.get(fw.key) for fw in self._fetched())
        self.update_btn.setEnabled(here and not self.win.job_running)

    # --- actions ---------------------------------------------------------------------

    def _change_folder(self) -> None:
        picked = QFileDialog.getExistingDirectory(
            self, "Where should RegRetriever save documents?", str(self.win.folder)
        )
        if picked:
            self.win.set_folder(Path(picked))

    def _fetched(self) -> list[Framework]:
        """The frameworks RegRetriever downloads, without the ones the user supplies."""
        return [fw for fw in self.win.frameworks if not fw.supplied]

    def _add_one(self, fw: Framework, doc: Document, replace: bool) -> None:
        picked, _ = QFileDialog.getOpenFileName(
            self, f"Your copy of {doc.title}", str(Path.home()), DOCUMENT_FILES
        )
        if picked and self._file_it(fw, Path(picked), doc.placeholder, replace):
            self.refresh()

    def _add_other(self, fw: Framework) -> None:
        picked, _ = QFileDialog.getOpenFileNames(
            self, f"Add files to {fw.label}", str(Path.home()), DOCUMENT_FILES
        )
        if [name for name in picked if self._file_it(fw, Path(name))]:
            self.refresh()

    def _file_it(
        self, fw: Framework, source: Path, placeholder: str = "", replace: bool = False
    ) -> bool:
        """Copy one of the user's files into the folder. Says what went wrong, if anything."""
        if self.win.job_running:  # the download writes the same record of files
            return False
        try:
            add_document(self.win.folder, fw, source, placeholder, replace)
            return True
        except AlreadyThere as exc:
            answer = QMessageBox.question(self, "Replace the file?", f"{exc} Replace it?")
            return answer == QMessageBox.StandardButton.Yes and self._file_it(
                fw, source, placeholder, True
            )
        except (SupplyError, OSError) as exc:
            QMessageBox.warning(self, "The file was not added", str(exc))
            return False

    def _download(self) -> None:
        work = [(p.framework, p.wanted) for p in self.plan() if p.missing]
        if work:
            self.picks = self.read_picks()
            self.win.start_job(work)

    def _check_updates(self) -> None:
        have: Work = [(fw, None) for fw in self._fetched() if self.on_disk.get(fw.key)]
        if have:
            self.picks = self.read_picks()
            self.win.start_job(have, check_only=True)


_VCENTER = Qt.AlignmentFlag.AlignVCenter


def _leaves(item: QTreeWidgetItem) -> list[QTreeWidgetItem]:
    out = []
    stack = children(item)
    while stack:
        it = stack.pop()
        kind = it.data(0, KIND)
        if kind and kind[0] == "doc":
            out.append(it)
        else:
            stack.extend(children(it))
    return out
