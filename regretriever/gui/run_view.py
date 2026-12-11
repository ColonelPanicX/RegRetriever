"""Downloading screen: overall and per-framework progress, with Cancel."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import customtkinter as ctk

from regretriever.engine import Framework, FrameworkResult, JobResults
from regretriever.gui import theme as t

if TYPE_CHECKING:
    from regretriever.gui.app import App

VERB = {
    "downloaded": "Downloading",
    "skipped": "Checking",
    "failed": "Trying",
    "watched": "Checking",
}


class _Row:
    def __init__(self, parent: ctk.CTkFrame, fw: Framework, row: int) -> None:
        self.fw = fw
        self.total = 0
        self.done = 0
        self.new = 0
        ctk.CTkLabel(
            parent, text=fw.label, font=t.font(14), text_color=t.TEXT, anchor="w", width=270
        ).grid(row=row, column=0, sticky="w", padx=(20, 12), pady=14)
        self.bar = ctk.CTkProgressBar(parent, height=8, progress_color=t.ACCENT, fg_color=t.TRACK)
        self.bar.set(0)
        self.bar.grid(row=row, column=1, sticky="ew", pady=14)
        self.text = ctk.CTkLabel(
            parent, text="Waiting", font=t.font(13), text_color=t.MUTED, anchor="e", width=240
        )
        self.text.grid(row=row, column=2, sticky="e", padx=(12, 20), pady=14)


class RunView(ctk.CTkFrame):
    def __init__(self, app: "App") -> None:
        super().__init__(app.body, fg_color="transparent")
        self.app = app
        self.rows: dict[str, _Row] = {}
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(5, weight=1)
        pad = {"padx": 40, "sticky": "ew"}

        self.heading = ctk.CTkLabel(
            self, text="", font=t.font(24, "bold"), text_color=t.TEXT, anchor="w"
        )
        self.heading.grid(row=0, column=0, pady=(28, 4), **pad)
        self.sub = ctk.CTkLabel(self, text="", font=t.font(14), text_color=t.MUTED, anchor="w")
        self.sub.grid(row=1, column=0, pady=(0, 18), **pad)

        overall = ctk.CTkFrame(self, fg_color="transparent")
        overall.grid(row=2, column=0, **pad)
        overall.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(overall, text="Overall", font=t.font(14), text_color=t.TEXT).grid(
            row=0, column=0, sticky="w"
        )
        self.count = ctk.CTkLabel(overall, text="", font=t.font(14), text_color=t.TEXT)
        self.count.grid(row=0, column=1, sticky="e")
        self.overall = ctk.CTkProgressBar(
            overall, height=14, progress_color=t.ACCENT, fg_color=t.TRACK
        )
        self.overall.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(6, 0))

        self.table = ctk.CTkScrollableFrame(self, fg_color=t.PANEL, corner_radius=8, height=200)
        self.table.grid(row=3, column=0, pady=(20, 16), **pad)
        self.table.grid_columnconfigure(1, weight=1)

        now = ctk.CTkFrame(self, fg_color="transparent")
        now.grid(row=4, column=0, **pad)
        now.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(now, text="Now", font=t.font(13), text_color=t.MUTED).grid(
            row=0, column=0, sticky="w"
        )
        self.now = ctk.CTkLabel(
            now,
            text="",
            font=ctk.CTkFont(family="Consolas", size=13),
            text_color=t.TEXT,
            fg_color=t.PANEL,
            corner_radius=6,
            anchor="w",
        )
        self.now.grid(row=1, column=0, sticky="ew", pady=(6, 0), ipady=8, ipadx=10)

        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.grid(row=6, column=0, pady=(0, 28), **pad)
        buttons.grid_columnconfigure(0, weight=1)
        self.cancel_btn = ctk.CTkButton(
            buttons,
            text="Cancel",
            width=140,
            height=42,
            font=t.font(14),
            fg_color=t.SECONDARY,
            hover_color=t.SECONDARY_HOVER,
            text_color=t.TEXT,
            command=self._cancel,
        )
        self.back_btn = ctk.CTkButton(
            buttons,
            text="Back to library",
            width=160,
            height=42,
            font=t.font(14),
            fg_color=t.SECONDARY,
            hover_color=t.SECONDARY_HOVER,
            text_color=t.TEXT,
            command=lambda: app.show("library"),
        )
        self.results_btn = ctk.CTkButton(
            buttons,
            text="See results",
            width=180,
            height=42,
            font=t.font(14, "bold"),
            fg_color=t.ACCENT,
            hover_color=t.ACCENT_HOVER,
            command=lambda: app.show("results"),
        )
        self.buttons = buttons

    # --- a new job -------------------------------------------------------------------

    def begin(self, chosen: list[Framework], expected: dict[str, int]) -> None:
        for child in self.table.winfo_children():
            child.destroy()
        self.rows = {fw.key: _Row(self.table, fw, i) for i, fw in enumerate(chosen)}
        for key, row in self.rows.items():
            row.total = expected[key]
        self.heading.configure(text="Downloading…")
        self.sub.configure(
            text="You can keep using your PC. Cancel stops safely: finished files are kept."
        )
        self.now.configure(text="Starting…")
        self.overall.set(0)
        self._buttons(running=True)
        self._update_overall()

    def _buttons(self, running: bool) -> None:
        for b in (self.cancel_btn, self.back_btn, self.results_btn):
            b.grid_forget()
        if running:
            self.cancel_btn.configure(state="normal", text="Cancel")
            self.cancel_btn.grid(row=0, column=1, sticky="e")
        else:
            self.back_btn.grid(row=0, column=1, sticky="e", padx=(0, 12))
            self.results_btn.grid(row=0, column=2, sticky="e")

    def _cancel(self) -> None:
        self.app.cancel_job()
        self.cancel_btn.configure(state="disabled", text="Stopping…")
        self.now.configure(text="Stopping after the current file…")

    # --- events from the job ---------------------------------------------------------

    def event(self, kind: str, key: str, *args: Any) -> None:
        row = self.rows.get(key)
        if kind == "start" and row:
            row.text.configure(text="Starting", text_color=t.TEXT)
            self.now.configure(text=f"{row.fw.label}: starting")
        elif kind == "status" and row:
            row.text.configure(text="Looking for documents")
            self.now.configure(text=f"{row.fw.label}: {args[0]}")
        elif kind == "total" and row:
            row.total = int(args[0])
            row.text.configure(text=f"0 of {row.total:,}")
        elif kind == "file" and row:
            name, outcome = args
            row.done += 1
            row.new += outcome == "downloaded"
            row.bar.set(row.done / row.total if row.total else 1)
            row.text.configure(text=f"{row.done:,} of {row.total:,}")
            self.now.configure(text=f"{VERB.get(outcome, 'Checking')}  {name}")
        elif kind == "done" and row:
            self._finish_row(row, args[0])
        elif kind == "finished":
            self._finished(args[0])
        self._update_overall()

    def _finish_row(self, row: _Row, result: FrameworkResult) -> None:
        row.bar.set(1 if not result.stopped else row.bar.get())
        problems = len(result.failed) + len(result.manual)
        if result.stopped:
            text, color = "Stopped", t.WARN
        elif problems:
            text, color = f"Done · {problems} need a look", t.WARN
        elif result.downloaded:
            text, color = f"Done · {len(result.downloaded):,} new", t.GOOD
        else:
            text, color = "Done · all up to date", t.GOOD
        row.text.configure(text=text, text_color=color)
        if not result.stopped:
            row.done = row.total = max(row.done, row.total)

    def _update_overall(self) -> None:
        total = sum(r.total for r in self.rows.values())
        done = sum(min(r.done, r.total) for r in self.rows.values())
        self.overall.set(done / total if total else 0)
        self.count.configure(text=f"{done:,} of {total:,} documents")

    def _finished(self, results: JobResults) -> None:
        self._buttons(running=False)
        problems = sum(len(f.failed) + len(f.manual) for f in results.frameworks)
        if results.cancelled:
            self.heading.configure(text="Stopped")
            self.sub.configure(text="Stopped by you. Files already finished are kept.")
            self.now.configure(text="Stopped.")
        else:
            self.heading.configure(text="Finished")
            missing = sum(len(f.watched) for f in results.frameworks)
            parts = [
                f"{results.new:,} new or changed",
                f"{results.ok - results.new:,} already up to date",
                f"{problems:,} need a look",
            ]
            if missing:
                parts.append(f"{missing:,} not published right now")
            self.sub.configure(text=", ".join(parts) + ".")
            self.now.configure(text="All done.")
