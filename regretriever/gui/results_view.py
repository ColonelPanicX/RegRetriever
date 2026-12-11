"""Last results screen: totals, and anything that needs a look explained in plain English."""

from __future__ import annotations

import webbrowser
from datetime import datetime
from typing import TYPE_CHECKING, Optional

import customtkinter as ctk

from regretriever.engine import JobResults, open_path, write_report
from regretriever.gui import theme as t

if TYPE_CHECKING:
    from regretriever.gui.app import App


class _Card(ctk.CTkFrame):
    """One thing worth knowing: a tag, a title, a plain explanation, optional details."""

    def __init__(
        self,
        parent: ctk.CTkFrame,
        tag: str,
        color: tuple[str, str],
        title: str,
        plain: str,
        lines: list[tuple[str, Optional[str]]],
        next_step: str,
    ) -> None:
        super().__init__(parent, fg_color=t.PANEL, corner_radius=8)
        self.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            self,
            text=f" {tag} ",
            font=t.font(11, "bold"),
            text_color=("#ffffff", "#1a1a1a"),
            fg_color=color,
            corner_radius=10,
        ).grid(row=0, column=0, padx=(18, 10), pady=(14, 6), sticky="w")
        ctk.CTkLabel(self, text=title, font=t.font(15, "bold"), text_color=t.TEXT, anchor="w").grid(
            row=0, column=1, sticky="ew", pady=(14, 6)
        )
        self.toggle = ctk.CTkButton(
            self,
            text="Details",
            width=110,
            height=30,
            font=t.font(13),
            fg_color=t.SECONDARY,
            hover_color=t.SECONDARY_HOVER,
            text_color=t.TEXT,
            command=self._flip,
        )
        if lines:
            self.toggle.grid(row=0, column=2, padx=18, pady=(14, 6))
        ctk.CTkLabel(
            self,
            text=plain,
            font=t.font(13),
            text_color=t.MUTED,
            anchor="w",
            justify="left",
            wraplength=760,
        ).grid(row=1, column=0, columnspan=3, sticky="ew", padx=18, pady=(0, 12))
        self.details = ctk.CTkFrame(self, fg_color="transparent")
        self.details.grid_columnconfigure(0, weight=1)
        for i, (text, url) in enumerate(lines):
            ctk.CTkLabel(
                self.details,
                text=text,
                font=ctk.CTkFont(family="Consolas", size=12),
                text_color=t.MUTED,
                anchor="w",
                justify="left",
                wraplength=640,
            ).grid(row=i, column=0, sticky="ew", pady=1)
            if url:
                ctk.CTkButton(
                    self.details,
                    text="Open page",
                    width=100,
                    height=26,
                    font=t.font(12),
                    fg_color=t.SECONDARY,
                    hover_color=t.SECONDARY_HOVER,
                    text_color=t.TEXT,
                    command=lambda u=url: webbrowser.open(u),
                ).grid(row=i, column=1, padx=(8, 0), pady=1)
        ctk.CTkLabel(
            self.details,
            text=f"What RegRetriever does next: {next_step}",
            font=t.font(13),
            text_color=t.TEXT,
            anchor="w",
            justify="left",
            wraplength=760,
        ).grid(row=len(lines), column=0, columnspan=2, sticky="ew", pady=(6, 0))
        self.shown = False

    def _flip(self) -> None:
        self.shown = not self.shown
        if self.shown:
            self.details.grid(row=2, column=0, columnspan=3, sticky="ew", padx=18, pady=(0, 14))
        else:
            self.details.grid_forget()
        self.toggle.configure(text="Hide details" if self.shown else "Details")


class ResultsView(ctk.CTkFrame):
    def __init__(self, app: "App") -> None:
        super().__init__(app.body, fg_color="transparent")
        self.app = app
        self.results: Optional[JobResults] = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(4, weight=1)
        pad = {"padx": 32, "sticky": "ew"}

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, pady=(24, 16), **pad)
        ctk.CTkLabel(head, text="Last results", font=t.font(24, "bold"), text_color=t.TEXT).pack(
            side="left"
        )
        self.when = ctk.CTkLabel(head, text="", font=t.font(13), text_color=t.MUTED)
        self.when.pack(side="right")

        tiles = ctk.CTkFrame(self, fg_color="transparent")
        tiles.grid(row=1, column=0, **pad)
        self.tiles: list[ctk.CTkLabel] = []
        for i, (label, color) in enumerate(
            (
                ("Downloaded or up to date", t.GOOD),
                ("Need your help", t.TEXT),
                ("Not published right now", t.WARN),
                ("Could not be found", t.BAD),
            )
        ):
            tiles.grid_columnconfigure(i, weight=1, uniform="tile")
            box = ctk.CTkFrame(tiles, fg_color=t.PANEL, corner_radius=8)
            box.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 12, 0))
            number = ctk.CTkLabel(box, text="0", font=t.font(30, "bold"), text_color=color)
            number.pack(anchor="w", padx=18, pady=(14, 0))
            ctk.CTkLabel(box, text=label, font=t.font(13), text_color=t.MUTED).pack(
                anchor="w", padx=18, pady=(0, 14)
            )
            self.tiles.append(number)

        ctk.CTkLabel(
            self, text="Worth knowing", font=t.font(16, "bold"), text_color=t.TEXT, anchor="w"
        ).grid(row=2, column=0, pady=(20, 8), **pad)
        self.cards = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.cards.grid(row=4, column=0, sticky="nsew", padx=26)
        self.cards.grid_columnconfigure(0, weight=1)

        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.grid(row=5, column=0, pady=(12, 24), **pad)
        buttons.grid_columnconfigure(0, weight=1)
        self.saved = ctk.CTkLabel(buttons, text="", font=t.font(12), text_color=t.MUTED)
        self.saved.grid(row=0, column=0, sticky="w")
        for col, (text, cmd, primary) in enumerate(
            (
                ("Back to library", lambda: app.show("library"), False),
                ("Save report", self._save_report, False),
                ("Open folder", lambda: open_path(app.folder), True),
            ),
            start=1,
        ):
            ctk.CTkButton(
                buttons,
                text=text,
                width=160,
                height=42,
                font=t.font(14, "bold" if primary else "normal"),
                fg_color=t.ACCENT if primary else t.SECONDARY,
                hover_color=t.ACCENT_HOVER if primary else t.SECONDARY_HOVER,
                text_color=("#ffffff", "#ffffff") if primary else t.TEXT,
                command=cmd,
            ).grid(row=0, column=col, padx=(12, 0))

    def show_results(self, results: Optional[JobResults]) -> None:
        self.results = results
        self.saved.configure(text="")
        for child in self.cards.winfo_children():
            child.destroy()
        if results is None:
            self.when.configure(text="")
            for tile in self.tiles:
                tile.configure(text="0")
            self._empty("No downloads yet. Pick documents in the Library and press Download.")
            return
        when = datetime.fromisoformat(results.finished or results.started)
        names = ", ".join(f.label for f in results.frameworks) or "nothing"
        self.when.configure(
            text=f"{when:%m.%d.%Y, %I:%M %p}{' · stopped early' if results.cancelled else ''}"
        )
        fws = results.frameworks
        self.tiles[0].configure(text=f"{results.ok:,}")
        self.tiles[1].configure(text=str(sum(len(f.manual) for f in fws)))
        self.tiles[2].configure(text=str(sum(len(f.watched) for f in fws)))
        self.tiles[3].configure(text=str(sum(len(f.failed) for f in fws)))

        row = 0
        for f in fws:
            for card in self._cards_for(f):
                card.grid(row=row, column=0, sticky="ew", pady=(0, 10), padx=6)
                row += 1
        if row == 0:
            self._empty(f"Nothing needs your attention. Checked: {names}.")

    def _cards_for(self, f) -> list[_Card]:  # type: ignore[no-untyped-def]
        cards = []
        n = len(f.watched)
        if n:
            cards.append(
                _Card(
                    self.cards,
                    "NOT PUBLISHED",
                    t.WARN,
                    f"{f.label}: {n} required document{'s' if n > 1 else ''} not published",
                    "A regulation lists these, but the publisher's website does not have them "
                    "right now.",
                    [(w, None) for w in f.watched],
                    "check again on every run and download them as soon as they are back.",
                )
            )
        if f.manual:
            cards.append(
                _Card(
                    self.cards,
                    "NEEDS YOUR HELP",
                    t.TEXT,
                    f"{f.label}: the website refused {len(f.manual)} file"
                    f"{'s' if len(f.manual) > 1 else ''}",
                    "Some government sites refuse automated downloads from certain networks. "
                    "Open each page and save the file into the folder RegRetriever uses, under "
                    "the name shown. A home or office connection often works.",
                    [(name, url) for name, url in f.manual],
                    "try again on the next run.",
                )
            )
        if f.failed:
            cards.append(
                _Card(
                    self.cards,
                    "NOT FOUND",
                    t.BAD,
                    f"{f.label}: {len(f.failed)} file{'s' if len(f.failed) > 1 else ''} could "
                    f"not be downloaded",
                    "The publisher's site answered, but the file was not there or was not a "
                    "real document.",
                    [(f"{name}: {msg}", None) for name, msg, _url in f.failed],
                    "try again on the next run, and drop the file if the publisher has removed "
                    "it for good.",
                )
            )
        for note in f.notices:
            if note.startswith("Still not published") or "refused by the site" in note:
                continue
            stopped = f.stopped and note == f.notices[0]
            cards.append(
                _Card(
                    self.cards,
                    "STOPPED" if stopped else "GOOD TO KNOW",
                    t.WARN if stopped else t.MUTED,
                    f.label,
                    note,
                    [],
                    "",
                )
            )
        return cards

    def _empty(self, text: str) -> None:
        ctk.CTkLabel(self.cards, text=text, font=t.font(14), text_color=t.MUTED, anchor="w").grid(
            row=0, column=0, sticky="ew", padx=6, pady=6
        )

    def _save_report(self) -> None:
        if self.results is None:
            return
        path = write_report(self.app.folder, self.results)
        self.saved.configure(text=f"Saved: {path.name} (in the Reports folder)")
