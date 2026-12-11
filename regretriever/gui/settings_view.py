"""Settings screen: save folder, switches, appearance."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from tkinter import filedialog
from typing import TYPE_CHECKING

import customtkinter as ctk

from regretriever.engine import open_path
from regretriever.gui import theme as t

if TYPE_CHECKING:
    from regretriever.gui.app import App

SWITCHES = (
    (
        "refresh_catalog_on_start",
        "Update the document list when the app opens",
        "Gets fixed web addresses and newly added documents. Takes a second and needs "
        "internet. Takes effect the next time the app opens.",
    ),
    (
        "browser_fallback",
        "Use Microsoft Edge when a website blocks a download",
        "Some government sites refuse plain downloads. RegRetriever can ask Edge (or Chrome), "
        "already on your PC, to fetch the file instead. The browser stays hidden.",
    ),
)
APPEARANCE = {"Dark": "dark", "Light": "light", "System": "system"}


def app_version() -> str:
    try:
        return version("regretriever")
    except PackageNotFoundError:
        return "(development copy)"


class SettingsView(ctk.CTkFrame):
    def __init__(self, app: "App") -> None:
        super().__init__(app.body, fg_color="transparent")
        self.app = app
        self.grid_columnconfigure(0, weight=1)
        pad = {"padx": 40, "sticky": "ew"}

        ctk.CTkLabel(
            self, text="Settings", font=t.font(24, "bold"), text_color=t.TEXT, anchor="w"
        ).grid(row=0, column=0, pady=(24, 16), **pad)

        box = self._section(1)
        ctk.CTkLabel(
            box,
            text="Where documents are saved",
            font=t.font(16, "bold"),
            text_color=t.TEXT,
            anchor="w",
        ).grid(row=0, column=0, columnspan=3, sticky="ew", padx=22, pady=(18, 10))
        self.folder = ctk.CTkLabel(
            box,
            text="",
            font=t.font(14),
            text_color=t.TEXT,
            fg_color=t.FIELD,
            corner_radius=6,
            anchor="w",
        )
        self.folder.grid(row=1, column=0, sticky="ew", padx=(22, 10), ipady=8, ipadx=10)
        for col, (text, cmd) in enumerate(
            (("Browse…", self._browse), ("Open", lambda: open_path(self.app.folder))), start=1
        ):
            ctk.CTkButton(
                box,
                text=text,
                width=110,
                height=40,
                font=t.font(14),
                fg_color=t.SECONDARY,
                hover_color=t.SECONDARY_HOVER,
                text_color=t.TEXT,
                command=cmd,
            ).grid(row=1, column=col, padx=(0, 22 if col == 2 else 10))
        ctk.CTkLabel(
            box,
            text="Each framework gets its own folder inside, plus a record of where and when "
            "every file came from.",
            font=t.font(13),
            text_color=t.MUTED,
            anchor="w",
        ).grid(row=2, column=0, columnspan=3, sticky="ew", padx=22, pady=(8, 18))

        box = self._section(2)
        self.vars: dict[str, ctk.BooleanVar] = {}
        for i, (key, label, help_text) in enumerate(SWITCHES):
            var = ctk.BooleanVar(value=bool(getattr(app.settings, key)))
            self.vars[key] = var
            ctk.CTkLabel(
                box, text=label, font=t.font(14, "bold"), text_color=t.TEXT, anchor="w"
            ).grid(row=i * 2, column=0, sticky="ew", padx=22, pady=(16, 2))
            ctk.CTkLabel(
                box,
                text=help_text,
                font=t.font(13),
                text_color=t.MUTED,
                anchor="w",
                justify="left",
                wraplength=720,
            ).grid(row=i * 2 + 1, column=0, sticky="ew", padx=22, pady=(0, 16))
            ctk.CTkSwitch(
                box,
                text="",
                variable=var,
                width=48,
                progress_color=t.ACCENT,
                command=lambda k=key, v=var: self.app.change_setting(k, v.get()),
            ).grid(row=i * 2, column=1, rowspan=2, padx=22)

        box = self._section(3)
        ctk.CTkLabel(box, text="Appearance", font=t.font(16, "bold"), text_color=t.TEXT).grid(
            row=0, column=0, sticky="w", padx=22, pady=18
        )
        current = next(k for k, v in APPEARANCE.items() if v == app.settings.appearance)
        mode = ctk.StringVar(value=current)
        ctk.CTkSegmentedButton(
            box,
            values=list(APPEARANCE),
            variable=mode,
            font=t.font(13),
            selected_color=t.ACCENT,
            selected_hover_color=t.ACCENT_HOVER,
            command=lambda v: self.app.change_setting("appearance", APPEARANCE[v]),
        ).grid(row=0, column=1, sticky="e", padx=22, pady=18)

        ctk.CTkLabel(
            self,
            text=f"RegRetriever {app_version()}",
            font=t.font(13),
            text_color=t.MUTED,
            anchor="w",
        ).grid(row=4, column=0, pady=(16, 0), **pad)

    def _section(self, row: int) -> ctk.CTkFrame:
        box = ctk.CTkFrame(self, fg_color=t.PANEL, corner_radius=8)
        box.grid(row=row, column=0, padx=40, pady=(0, 14), sticky="ew")
        box.grid_columnconfigure(0, weight=1)
        return box

    def refresh(self) -> None:
        self.folder.configure(text=str(self.app.folder))

    def _browse(self) -> None:
        picked = filedialog.askdirectory(
            initialdir=str(self.app.folder), title="Where should RegRetriever save documents?"
        )
        if picked:
            self.app.set_folder(Path(picked))
