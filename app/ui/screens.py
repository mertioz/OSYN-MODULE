from __future__ import annotations

from collections import Counter
from tkinter import ttk

from app.ui.components import (
    Card,
    EmptyState,
    MetricTile,
    ScrollableFrame,
    SectionHeader,
    StatusBadge,
    add_detail_rows,
    clear_children,
)
from app.ui.design import MUTED, VIOLET
from app.ui.viewmodels import (
    DetailRowView,
    EventView,
    JobView,
    ModuleView,
    UISnapshot,
)


class BaseScreen(ttk.Frame):
    def __init__(self, parent) -> None:
        super().__init__(parent, style="Root.TFrame", padding=(18, 8, 18, 16))

    def render(self, snapshot: UISnapshot) -> None:
        raise NotImplementedError


class DashboardScreen(BaseScreen):
    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.columnconfigure((0, 1, 2, 3), weight=1, uniform="dashboard")
        self.rowconfigure(1, weight=1)
        self._metric_frame = ttk.Frame(self, style="Root.TFrame")
        self._metric_frame.grid(
            row=0, column=0, columnspan=4, sticky="nsew", pady=(0, 12)
        )
        self._metrics = tuple(MetricTile(self._metric_frame) for _index in range(4))
        self._metric_columns = 0
        self._metric_frame.bind("<Configure>", self._layout_metrics)
        for index, tile in enumerate(self._metrics):
            tile.grid(row=0, column=index, sticky="nsew")

        self._health_card = Card(self)
        self._health_card.grid(row=1, column=0, columnspan=2, sticky="nsew", padx=(0, 6))
        self._health_card.columnconfigure(0, weight=1)
        ttk.Label(
            self._health_card,
            text="Santé système",
            style="CardTitle.TLabel",
        ).grid(row=0, column=0, sticky="w")
        ttk.Label(
            self._health_card,
            text="Mesures essentielles de l'appareil",
            style="CardMeta.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(3, 9))
        self._health_rows = ttk.Frame(self._health_card, style="Surface.TFrame")
        self._health_rows.grid(row=2, column=0, sticky="nsew")

        self._state_card = Card(self)
        self._state_card.grid(row=1, column=2, columnspan=2, sticky="nsew", padx=(6, 0))
        self._state_card.columnconfigure(0, weight=1)
        ttk.Label(
            self._state_card,
            text="État de la plateforme",
            style="CardTitle.TLabel",
        ).grid(row=0, column=0, sticky="w")
        self._runtime_badge = StatusBadge(self._state_card)
        self._runtime_badge.grid(row=0, column=1, sticky="e")
        self._simulation = ttk.Label(self._state_card, style="Badge.SIMULATION.TLabel")
        self._simulation.grid(row=1, column=0, columnspan=2, sticky="w", pady=(9, 8))
        self._module_rows = ttk.Frame(self._state_card, style="Surface.TFrame")
        self._module_rows.grid(row=2, column=0, columnspan=2, sticky="nsew")

    def _layout_metrics(self, event) -> None:
        columns = 4 if event.width >= 800 else 2
        if columns == self._metric_columns:
            return
        self._metric_columns = columns
        for column in range(4):
            self._metric_frame.columnconfigure(column, weight=0, uniform="")
        for column in range(columns):
            self._metric_frame.columnconfigure(column, weight=1, uniform="metrics")
        for index, tile in enumerate(self._metrics):
            row, column = divmod(index, columns)
            tile.grid(
                row=row,
                column=column,
                sticky="nsew",
                padx=(0 if column == 0 else 5, 0 if column == columns - 1 else 5),
                pady=(0 if row == 0 else 5, 0 if row == (len(self._metrics) - 1) // columns else 5),
            )

    def render(self, snapshot: UISnapshot) -> None:
        dashboard = snapshot.dashboard
        for tile, metric in zip(self._metrics, dashboard.metrics, strict=True):
            tile.render(metric)
        add_detail_rows(self._health_rows, dashboard.health)
        add_detail_rows(self._module_rows, dashboard.module_counts)
        self._runtime_badge.set_status(dashboard.runtime_status)
        self._simulation.configure(text=dashboard.simulation_label)
        if dashboard.simulation_enabled:
            self._simulation.grid()
        else:
            self._simulation.grid_remove()


class ModulesScreen(BaseScreen):
    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self._header = SectionHeader(
            self,
            "Sous-systèmes OSYN",
            "État logique uniquement · aucun accès matériel depuis l'interface",
        )
        self._header.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self._scroll = ScrollableFrame(self)
        self._scroll.grid(row=1, column=0, sticky="nsew")

    def render(self, snapshot: UISnapshot) -> None:
        clear_children(self._scroll.content)
        if not snapshot.modules:
            EmptyState(
                self._scroll.content,
                "Aucun module",
                "Le registre ne contient aucun sous-système.",
            ).pack(fill="x")
            self._scroll.refresh_input_bindings()
            return
        for module in snapshot.modules:
            self._module_card(module).pack(fill="x", pady=(0, 9))
        self._scroll.refresh_input_bindings()

    def _module_card(self, module: ModuleView) -> Card:
        card = Card(self._scroll.content, padding=(16, 12))
        card.columnconfigure(0, weight=1)
        ttk.Label(card, text=module.name, style="CardTitle.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            card,
            text=module.identifier.upper(),
            style="CardMeta.TLabel",
        ).grid(row=0, column=1, sticky="e", padx=(12, 8))
        StatusBadge(card, module.status).grid(row=0, column=2, sticky="e")
        ttk.Label(
            card,
            text=module.description,
            style="Body.TLabel",
            wraplength=570,
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(7, 2))
        ttk.Label(
            card,
            text=module.message,
            style="Muted.TLabel",
            wraplength=650,
        ).grid(row=2, column=0, columnspan=3, sticky="w")
        return card


class JobsScreen(BaseScreen):
    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.columnconfigure((0, 1, 2), weight=1, uniform="jobs")
        self.rowconfigure(2, weight=1)
        self._metrics = tuple(MetricTile(self) for _index in range(3))
        for index, tile in enumerate(self._metrics):
            tile.grid(
                row=0,
                column=index,
                sticky="nsew",
                padx=(0 if index == 0 else 5, 0 if index == 2 else 5),
                pady=(0, 9),
            )
        SectionHeader(
            self,
            "Historique des jobs",
            "Progression et résultats fournis par le runtime OSY-M-42",
        ).grid(row=1, column=0, columnspan=3, sticky="ew", pady=(0, 8))
        self._scroll = ScrollableFrame(self)
        self._scroll.grid(row=2, column=0, columnspan=3, sticky="nsew")

    def render(self, snapshot: UISnapshot) -> None:
        counts = Counter(job.state for job in snapshot.jobs)
        running = counts["RUNNING"]
        queued = counts["QUEUED"]
        metrics = (
            ("JOBS RÉCENTS", str(len(snapshot.jobs)), "Historique affiché", "AVAILABLE"),
            ("EN COURS", str(running), "Traitements actifs", "RUNNING" if running else "AVAILABLE"),
            ("EN ATTENTE", str(queued), "File runtime", "QUEUED" if queued else "AVAILABLE"),
        )
        from app.ui.viewmodels import MetricView

        for tile, values in zip(self._metrics, metrics, strict=True):
            tile.render(MetricView(*values))
        clear_children(self._scroll.content)
        if not snapshot.jobs:
            EmptyState(
                self._scroll.content,
                "Aucun job récent",
                "Les traitements terminés ou actifs apparaîtront ici.",
            ).pack(fill="x")
            self._scroll.refresh_input_bindings()
            return
        for job in snapshot.jobs:
            self._job_card(job).pack(fill="x", pady=(0, 9))
        self._scroll.refresh_input_bindings()

    def _job_card(self, job: JobView) -> Card:
        card = Card(self._scroll.content, padding=(15, 11))
        card.columnconfigure(0, weight=1)
        ttk.Label(card, text=job.name, style="CardTitle.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        if job.simulation:
            StatusBadge(card, "SIMULATION", "SIMULÉ").grid(
                row=0, column=1, sticky="e", padx=(8, 6)
            )
        StatusBadge(card, job.state).grid(row=0, column=2, sticky="e")
        ttk.Label(
            card,
            text=f"#{job.short_id}  ·  {job.timestamp}  ·  {job.resources}",
            style="CardMeta.TLabel",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(5, 0))
        if job.progress_percent is not None:
            progress = ttk.Progressbar(
                card,
                maximum=100,
                value=job.progress_percent,
                style="OSYN.Horizontal.TProgressbar",
            )
            progress.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(8, 3))
            ttk.Label(
                card,
                text=job.progress_text or f"{job.progress_percent:.0f}%",
                style="Muted.TLabel",
            ).grid(row=3, column=0, columnspan=3, sticky="w")
        if job.error:
            ttk.Label(
                card,
                text=job.error,
                style="Muted.TLabel",
                foreground="#FF7078",
            ).grid(row=4, column=0, columnspan=3, sticky="w", pady=(5, 0))
        return card


class EventsScreen(BaseScreen):
    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        SectionHeader(
            self,
            "Flux d'événements",
            "Cycle de vie runtime · les progressions fréquentes restent en mémoire",
        ).grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self._scroll = ScrollableFrame(self)
        self._scroll.grid(row=1, column=0, sticky="nsew")

    def render(self, snapshot: UISnapshot) -> None:
        clear_children(self._scroll.content)
        if not snapshot.events:
            EmptyState(
                self._scroll.content,
                "Aucun événement",
                "Le flux runtime est calme pour le moment.",
            ).pack(fill="x")
            self._scroll.refresh_input_bindings()
            return
        for event in snapshot.events:
            self._event_card(event).pack(fill="x", pady=(0, 8))
        self._scroll.refresh_input_bindings()

    def _event_card(self, event: EventView) -> Card:
        card = Card(self._scroll.content, padding=(15, 10))
        card.columnconfigure(1, weight=1)
        marker = ttk.Label(
            card,
            text="●",
            style="CardTitle.TLabel",
            foreground=VIOLET if event.simulation else MUTED,
        )
        marker.grid(row=0, column=0, rowspan=2, sticky="n", padx=(0, 11))
        ttk.Label(card, text=event.event_type, style="CardTitle.TLabel").grid(
            row=0, column=1, sticky="w"
        )
        ttk.Label(
            card,
            text=event.timestamp,
            style="CardMeta.TLabel",
        ).grid(row=0, column=2, sticky="e")
        ttk.Label(
            card,
            text=f"{event.source}  ·  {event.summary}",
            style="Muted.TLabel",
        ).grid(row=1, column=1, columnspan=2, sticky="w", pady=(3, 0))
        if event.simulation:
            StatusBadge(card, "SIMULATION", "SIMULÉ").grid(
                row=0, column=3, rowspan=2, padx=(10, 0)
            )
        return card


class SystemScreen(BaseScreen):
    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.columnconfigure((0, 1), weight=1, uniform="system")
        self.rowconfigure((0, 1), weight=1, uniform="system")
        self._cards: list[tuple[ttk.Label, ttk.Frame]] = []
        for index in range(4):
            card = Card(self, padding=(16, 13))
            card.grid(
                row=index // 2,
                column=index % 2,
                sticky="nsew",
                padx=(0 if index % 2 == 0 else 6, 6 if index % 2 == 0 else 0),
                pady=(0 if index < 2 else 6, 6 if index < 2 else 0),
            )
            card.columnconfigure(0, weight=1)
            title = ttk.Label(card, style="CardTitle.TLabel")
            title.grid(row=0, column=0, sticky="w", pady=(0, 7))
            rows = ttk.Frame(card, style="Surface.TFrame")
            rows.grid(row=1, column=0, sticky="nsew")
            self._cards.append((title, rows))

    def render(self, snapshot: UISnapshot) -> None:
        for (title, container), panel in zip(
            self._cards, snapshot.system_panels, strict=True
        ):
            title.configure(text=panel.title)
            add_detail_rows(container, panel.rows)
