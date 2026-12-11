"""RegRetriever desktop app: the main window, sidebar and the link to the engine."""

from __future__ import annotations

import os
import queue
import threading
from pathlib import Path
from tkinter import messagebox
from typing import Any, Optional

import customtkinter as ctk

from regretriever import engine
from regretriever.downloaders.base import set_browser_fallback
from regretriever.gui import theme as t
from regretriever.gui.library import LibraryView
from regretriever.gui.results_view import ResultsView
from regretriever.gui.run_view import RunView
from regretriever.gui.settings_view import SettingsView
from regretriever.settings import Settings, load_settings, save_settings

NAV = (
    ("library", "Library"),
    ("run", "Downloading"),
    ("results", "Last results"),
    ("settings", "Settings"),
)


class App(ctk.CTk):
    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or load_settings()
        _apply_environment(self.settings)
        ctk.set_appearance_mode(self.settings.appearance)
        super().__init__(fg_color=t.WINDOW)
        self.title("RegRetriever")
        self.geometry("1200x760")
        self.minsize(1040, 660)

        self.frameworks = engine.frameworks(online=False)
        self.events: "queue.Queue[tuple[Any, ...]]" = queue.Queue()
        self.job: Optional[engine.Job] = None

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()
        self.body = ctk.CTkFrame(self, fg_color="transparent", corner_radius=0)
        self.body.grid(row=0, column=1, sticky="nsew")
        self.body.grid_columnconfigure(0, weight=1)
        self.body.grid_rowconfigure(0, weight=1)

        self.library = LibraryView(self)
        self.run_view = RunView(self)
        self.results_view = ResultsView(self)
        self.settings_view = SettingsView(self)
        self.views: dict[str, ctk.CTkFrame] = {
            "library": self.library,
            "run": self.run_view,
            "results": self.results_view,
            "settings": self.settings_view,
        }
        self.library.refresh()
        self.settings_view.refresh()
        self.results_view.show_results(engine.load_results(self.folder))
        self.show("library")
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(100, self._poll)
        if self.settings.refresh_catalog_on_start:
            threading.Thread(target=self._refresh_online, daemon=True).start()

    # --- layout --------------------------------------------------------------------

    @property
    def folder(self) -> Path:
        return self.settings.folder

    def _build_sidebar(self) -> None:
        bar = ctk.CTkFrame(self, fg_color=t.PANEL, corner_radius=0, width=210)
        bar.grid(row=0, column=0, sticky="ns")
        bar.grid_propagate(False)
        bar.grid_columnconfigure(0, weight=1)
        bar.grid_rowconfigure(len(NAV) + 1, weight=1)
        ctk.CTkLabel(
            bar, text="RegRetriever", font=t.font(20, "bold"), text_color=t.TEXT, anchor="w"
        ).grid(row=0, column=0, sticky="ew", padx=26, pady=(22, 20))
        self.nav: dict[str, ctk.CTkButton] = {}
        for i, (key, label) in enumerate(NAV, start=1):
            button = ctk.CTkButton(
                bar,
                text=label,
                anchor="w",
                height=40,
                font=t.font(14),
                fg_color="transparent",
                hover_color=t.HOVER,
                text_color=t.TEXT,
                command=lambda k=key: self.show(k),
            )
            button.grid(row=i, column=0, sticky="ew", padx=12, pady=2)
            self.nav[key] = button
        self.nav["run"].grid_remove()  # shown once a download has started
        self.side_note = ctk.CTkLabel(
            bar,
            text="",
            font=t.font(12),
            text_color=t.MUTED,
            anchor="w",
            justify="left",
        )
        self.side_note.grid(row=len(NAV) + 2, column=0, sticky="ew", padx=26, pady=(0, 20))
        self._update_side_note()

    def _update_side_note(self, updated: str = "") -> None:
        updated = updated or engine.catalog_date(online=False)
        self.side_note.configure(text=f"Document list from\n{_us_date(updated)}")

    def show(self, name: str) -> None:
        for key, view in self.views.items():
            if key == name:
                view.grid(row=0, column=0, sticky="nsew")
            else:
                view.grid_remove()
        for key, button in self.nav.items():
            active = key == name
            button.configure(
                fg_color=t.ACCENT if active else "transparent",
                hover_color=t.ACCENT_HOVER if active else t.HOVER,
                text_color=("#ffffff", "#ffffff") if active else t.TEXT,
            )
        if name == "library" and not self.job_running:
            self.library.refresh()

    # --- settings ------------------------------------------------------------------

    def set_folder(self, folder: Path) -> None:
        self.settings.data_folder = str(folder)
        save_settings(self.settings)
        self.library.refresh()
        self.settings_view.refresh()
        self.results_view.show_results(engine.load_results(folder))

    def change_setting(self, key: str, value: Any) -> None:
        setattr(self.settings, key, value)
        save_settings(self.settings)
        _apply_environment(self.settings)
        if key == "appearance":
            ctk.set_appearance_mode(value)

    def _refresh_online(self) -> None:
        try:
            fresh = engine.frameworks(online=True)
            updated = engine.catalog_date(online=True)
        except Exception:  # noqa: BLE001 - offline or the site is down: keep the bundled list
            return
        self.events.put(("catalog", "", fresh, updated))

    # --- jobs ----------------------------------------------------------------------

    @property
    def job_running(self) -> bool:
        return self.job is not None and self.job.is_alive()

    def start_job(self, chosen: list[engine.Framework], wanted: dict[str, set[str]]) -> None:
        if self.job_running:
            self.show("run")
            return
        expected = {
            fw.key: len(wanted[fw.key]) if fw.key in wanted else max(fw.expected, 1)
            for fw in chosen
        }
        self.run_view.begin(chosen, expected)
        self.nav["run"].grid()
        self.show("run")
        self.job = engine.Job(
            self.folder, chosen, lambda *e: self.events.put(e), wanted=wanted or None
        )
        self.job.start()

    def cancel_job(self) -> None:
        if self.job is not None:
            self.job.cancel()

    def _poll(self) -> None:
        handled = 0
        while handled < 200:
            try:
                kind, key, *args = self.events.get_nowait()
            except queue.Empty:
                break
            handled += 1
            if kind == "catalog":
                self.frameworks = args[0]
                self._update_side_note(args[1])
                if not self.job_running:
                    self.library.refresh()
                continue
            self.run_view.event(kind, key, *args)
            if kind == "finished":
                self.results_view.show_results(args[0])
                self.library.refresh()
        self.after(50 if handled else 120, self._poll)

    def _on_close(self) -> None:
        if self.job_running:
            if not messagebox.askyesno(
                "Stop downloading?",
                "A download is still running. Stop it and close RegRetriever?\n\n"
                "Files already finished are kept.",
            ):
                return
            self.cancel_job()
            assert self.job is not None
            self.job.join(timeout=15)
        self.destroy()


def _apply_environment(settings: Settings) -> None:
    set_browser_fallback(settings.browser_fallback)
    if settings.refresh_catalog_on_start:
        os.environ.pop("REGRETRIEVER_OFFLINE", None)
    else:
        os.environ["REGRETRIEVER_OFFLINE"] = "1"


def _us_date(iso: str) -> str:
    """2026-12-10 -> 12.10.2026."""
    parts = iso[:10].split("-")
    return f"{parts[1]}.{parts[2]}.{parts[0]}" if len(parts) == 3 else iso


def main() -> None:
    App().mainloop()
