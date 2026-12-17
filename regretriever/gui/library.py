"""Library screen: pick frameworks or single documents, then download."""

from __future__ import annotations

from pathlib import Path
from tkinter import filedialog
from typing import TYPE_CHECKING, Optional

import customtkinter as ctk

from regretriever.engine import Document, Framework, documents_for, files_on_disk
from regretriever.gui import theme as t

if TYPE_CHECKING:
    from regretriever.gui.app import App

MAX_DOC_ROWS = 40  # single documents shown under one framework before "search to narrow"


class LibraryView(ctk.CTkFrame):
    def __init__(self, app: "App") -> None:
        super().__init__(app.body, fg_color="transparent")
        self.app = app
        self.chosen: dict[str, bool] = {}
        self.unticked: dict[str, set[str]] = {}  # framework key -> lower-case filenames
        self.opened: set[str] = set()
        self.on_disk: dict[str, int] = {}
        self.docs: dict[str, list[Document]] = {}
        self._search_after: Optional[str] = None

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        main = ctk.CTkFrame(self, fg_color="transparent")
        main.grid(row=0, column=0, sticky="nsew", padx=(24, 12), pady=22)
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(2, weight=1)

        head = ctk.CTkFrame(main, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(head, text="Library", font=t.font(24, "bold"), text_color=t.TEXT).pack(
            side="left"
        )
        ctk.CTkLabel(
            head,
            text="Tick a framework to get all of it, or open it to pick single documents.",
            font=t.font(13),
            text_color=t.MUTED,
        ).pack(side="right")

        self.query = ctk.StringVar()
        self.query.trace_add("write", lambda *_: self._search_soon())
        ctk.CTkEntry(
            main,
            textvariable=self.query,
            placeholder_text="Search titles, e.g. 800-171 or incident reporting",
            height=40,
            font=t.font(14),
            fg_color=t.FIELD,
            border_color=t.FIELD_BORDER,
            text_color=t.TEXT,
        ).grid(row=1, column=0, sticky="ew", pady=(14, 14))

        self.list = ctk.CTkScrollableFrame(main, fg_color=t.PANEL, corner_radius=8)
        self.list.grid(row=2, column=0, sticky="nsew")
        self.list.grid_columnconfigure(0, weight=1)

        self._build_side()

    # --- right-hand panel ------------------------------------------------------------

    def _build_side(self) -> None:
        side = ctk.CTkFrame(self, fg_color=t.PANEL, corner_radius=0, width=290)
        side.grid(row=0, column=1, sticky="ns")
        side.grid_propagate(False)
        side.grid_columnconfigure(0, weight=1)
        side.grid_rowconfigure(6, weight=1)
        pad = {"padx": 20, "sticky": "ew"}

        ctk.CTkLabel(
            side, text="Your selection", font=t.font(17, "bold"), text_color=t.TEXT, anchor="w"
        ).grid(row=0, column=0, pady=(22, 10), **pad)
        stats = ctk.CTkFrame(side, fg_color="transparent")
        stats.grid(row=1, column=0, **pad)
        stats.grid_columnconfigure(0, weight=1)
        self.stat_values: dict[str, ctk.CTkLabel] = {}
        for i, (key, label) in enumerate(
            (("fw", "Frameworks"), ("docs", "Documents"), ("have", "Already on this PC"))
        ):
            ctk.CTkLabel(stats, text=label, font=t.font(14), text_color=t.MUTED).grid(
                row=i, column=0, sticky="w", pady=2
            )
            value = ctk.CTkLabel(stats, text="0", font=t.font(14), text_color=t.TEXT)
            value.grid(row=i, column=1, sticky="e", pady=2)
            self.stat_values[key] = value

        ctk.CTkFrame(side, height=1, fg_color=t.LINE).grid(row=2, column=0, pady=14, **pad)
        ctk.CTkLabel(side, text="Save to", font=t.font(13), text_color=t.MUTED, anchor="w").grid(
            row=3, column=0, **pad
        )
        self.folder_label = ctk.CTkLabel(
            side,
            text="",
            font=t.font(13),
            text_color=t.TEXT,
            fg_color=t.FIELD,
            corner_radius=6,
            anchor="w",
            justify="left",
            wraplength=236,
        )
        self.folder_label.grid(row=4, column=0, pady=(6, 8), ipady=8, ipadx=8, **pad)
        ctk.CTkButton(
            side,
            text="Change folder…",
            height=34,
            font=t.font(14),
            fg_color="transparent",
            border_width=2,
            border_color=t.FIELD_BORDER,
            text_color=t.TEXT,
            hover_color=t.HOVER,
            command=self._change_folder,
        ).grid(row=5, column=0, **pad)

        self.download_btn = ctk.CTkButton(
            side,
            text="Download",
            height=48,
            font=t.font(16, "bold"),
            fg_color=t.ACCENT,
            hover_color=t.ACCENT_HOVER,
            command=self._download,
        )
        self.download_btn.grid(row=7, column=0, pady=(0, 10), **pad)
        self.update_btn = ctk.CTkButton(
            side,
            text="Check for updates",
            height=38,
            font=t.font(14),
            fg_color=t.SECONDARY,
            hover_color=t.SECONDARY_HOVER,
            text_color=t.TEXT,
            command=self._check_updates,
        )
        self.update_btn.grid(row=8, column=0, **pad)
        ctk.CTkLabel(
            side,
            text="Check for updates looks again at everything already on this PC. "
            "Files you have are checked, not downloaded again.",
            font=t.font(12),
            text_color=t.MUTED,
            wraplength=250,
            justify="left",
            anchor="w",
        ).grid(row=9, column=0, pady=(8, 20), **pad)

    # --- data ------------------------------------------------------------------------

    def refresh(self) -> None:
        """Re-read what is on disk and redraw everything."""
        folder = self.app.folder
        self.folder_label.configure(text=str(folder))
        for fw in self.app.frameworks:
            self.on_disk[fw.key] = len(files_on_disk(folder, fw))
            self.docs[fw.key] = documents_for(folder, fw)
            self.chosen.setdefault(fw.key, False)
        self._render()

    def _count(self, fw: Framework) -> int:
        off = self.unticked.get(fw.key)
        if off:
            return max(0, len(self.docs[fw.key]) - len(off))
        return max(fw.expected, len(self.docs[fw.key]))

    def selection(self) -> tuple[list[Framework], dict[str, set[str]]]:
        chosen = [fw for fw in self.app.frameworks if self.chosen.get(fw.key)]
        wanted = {
            fw.key: {d.filename for d in self.docs[fw.key] if d.filename.lower() not in off}
            for fw in chosen
            if (off := self.unticked.get(fw.key))
        }
        return chosen, wanted

    def _update_summary(self) -> None:
        chosen, _ = self.selection()
        docs = sum(self._count(fw) for fw in chosen)
        have = sum(min(self.on_disk.get(fw.key, 0), self._count(fw)) for fw in chosen)
        self.stat_values["fw"].configure(text=str(len(chosen)))
        self.stat_values["docs"].configure(text=f"{docs:,}")
        self.stat_values["have"].configure(text=f"{have:,}")
        self.download_btn.configure(
            text=f"Download {_plural(docs, 'document')}" if docs else "Pick something to download",
            state="normal" if docs else "disabled",
        )
        anything = any(self.on_disk.values())
        self.update_btn.configure(state="normal" if anything else "disabled")

    # --- list ------------------------------------------------------------------------

    def _search_soon(self) -> None:
        if self._search_after:
            self.after_cancel(self._search_after)
        self._search_after = self.after(250, self._render)

    def _render(self) -> None:
        self._search_after = None
        for child in self.list.winfo_children():
            child.destroy()
        q = self.query.get().strip().lower()
        row = 0
        group = None
        shown_any = False
        for fw in self.app.frameworks:
            docs = self.docs.get(fw.key, [])
            name_hit = not q or q in fw.label.lower() or q in fw.group.lower()
            doc_hits = [d for d in docs if q and q in (d.title + " " + d.filename).lower()]
            if not (name_hit or doc_hits):
                continue
            shown_any = True
            if fw.group != group:
                group = fw.group
                ctk.CTkLabel(
                    self.list,
                    text=group.upper(),
                    font=t.font(12, "bold"),
                    text_color=t.MUTED,
                    anchor="w",
                ).grid(row=row, column=0, sticky="ew", padx=16, pady=(12, 2))
                row += 1
            self._fw_row(fw, row, has_docs=bool(docs))
            row += 1
            if fw.key in self.opened or doc_hits:
                listing = doc_hits or docs
                for d in listing[:MAX_DOC_ROWS]:
                    self._doc_row(fw, d, row)
                    row += 1
                extra = len(listing) - MAX_DOC_ROWS
                if not docs:
                    self._note_row("Single documents can be picked after the first download.", row)
                    row += 1
                elif extra > 0:
                    self._note_row(f"+ {extra:,} more. Search to find a single document.", row)
                    row += 1
        if not shown_any:
            self._note_row("Nothing matches that search.", row, indent=16)
        self._update_summary()

    def _fw_row(self, fw: Framework, row: int, has_docs: bool) -> None:
        line = ctk.CTkFrame(self.list, fg_color="transparent", height=42)
        line.grid(row=row, column=0, sticky="ew", padx=6)
        line.grid_columnconfigure(2, weight=1)
        opened = fw.key in self.opened
        ctk.CTkButton(
            line,
            text="▾" if opened else "▸",
            width=28,
            height=28,
            font=t.font(14),
            fg_color="transparent",
            hover_color=t.HOVER,
            text_color=t.TEXT,
            command=lambda k=fw.key: self._toggle_open(k),
        ).grid(row=0, column=0, padx=(4, 4))
        var = ctk.BooleanVar(value=bool(self.chosen.get(fw.key)))
        ctk.CTkCheckBox(
            line,
            text=fw.label,
            variable=var,
            font=t.font(14),
            text_color=t.TEXT,
            fg_color=t.ACCENT,
            hover_color=t.ACCENT_HOVER,
            checkbox_width=20,
            checkbox_height=20,
            command=lambda k=fw.key, v=var: self._toggle_fw(k, v.get()),
        ).grid(row=0, column=1, columnspan=2, sticky="w", pady=7)
        off = self.unticked.get(fw.key)
        count = (
            f"{self._count(fw):,} of {len(self.docs[fw.key]):,}"
            if off and self.chosen.get(fw.key)
            else _plural(max(fw.expected, len(self.docs[fw.key])), "document")
        )
        ctk.CTkLabel(
            line, text=count, font=t.font(13), text_color=t.MUTED, width=110, anchor="e"
        ).grid(row=0, column=3, padx=8)
        have = self.on_disk.get(fw.key, 0)
        ctk.CTkLabel(
            line,
            text=f"{have:,} on this PC" if have else "Not downloaded",
            font=t.font(12),
            text_color=t.GOOD if have else t.MUTED,
            width=130,
            anchor="e",
        ).grid(row=0, column=4, padx=(0, 12))

    def _doc_row(self, fw: Framework, doc: Document, row: int) -> None:
        line = ctk.CTkFrame(self.list, fg_color="transparent")
        line.grid(row=row, column=0, sticky="ew", padx=(78, 12))
        line.grid_columnconfigure(0, weight=1)
        ticked = self.chosen.get(fw.key) and doc.filename.lower() not in self.unticked.get(
            fw.key, set()
        )
        var = ctk.BooleanVar(value=bool(ticked))
        ctk.CTkCheckBox(
            line,
            text=doc.title,
            variable=var,
            font=t.font(13),
            text_color=t.TEXT,
            fg_color=t.ACCENT,
            hover_color=t.ACCENT_HOVER,
            checkbox_width=18,
            checkbox_height=18,
            command=lambda: self._toggle_doc(fw, doc, var.get()),
        ).grid(row=0, column=0, sticky="w", pady=4)
        if doc.title != doc.filename:
            ctk.CTkLabel(line, text=doc.filename, font=t.font(12), text_color=t.MUTED).grid(
                row=0, column=1, sticky="e", padx=(8, 0)
            )

    def _note_row(self, text: str, row: int, indent: int = 112) -> None:
        ctk.CTkLabel(self.list, text=text, font=t.font(12), text_color=t.MUTED, anchor="w").grid(
            row=row, column=0, sticky="ew", padx=(indent, 12), pady=(2, 6)
        )

    # --- actions ---------------------------------------------------------------------

    def _toggle_open(self, key: str) -> None:
        self.opened ^= {key}
        self._render()

    def _toggle_fw(self, key: str, on: bool) -> None:
        self.chosen[key] = on
        self.unticked.pop(key, None)
        if key in self.opened or self.query.get().strip():
            self._render()
        else:
            self._update_summary()

    def _toggle_doc(self, fw: Framework, doc: Document, on: bool) -> None:
        name = doc.filename.lower()
        if on and not self.chosen.get(fw.key):
            # Picking one document of an unticked framework: get just that one.
            self.chosen[fw.key] = True
            self.unticked[fw.key] = {d.filename.lower() for d in self.docs[fw.key]} - {name}
        elif on:
            self.unticked.setdefault(fw.key, set()).discard(name)
        else:
            self.unticked.setdefault(fw.key, set()).add(name)
            if len(self.unticked[fw.key]) >= len(self.docs[fw.key]):
                self.chosen[fw.key] = False
                self.unticked.pop(fw.key)
        if not self.unticked.get(fw.key):
            self.unticked.pop(fw.key, None)
        self._render()

    def _change_folder(self) -> None:
        picked = filedialog.askdirectory(
            initialdir=str(self.app.folder), title="Where should RegRetriever save documents?"
        )
        if picked:
            self.app.set_folder(Path(picked))

    def _download(self) -> None:
        chosen, wanted = self.selection()
        if chosen:
            self.app.start_job(chosen, wanted)

    def _check_updates(self) -> None:
        have = [fw for fw in self.app.frameworks if self.on_disk.get(fw.key)]
        if have:
            self.app.start_job(have, {})


def _plural(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"
