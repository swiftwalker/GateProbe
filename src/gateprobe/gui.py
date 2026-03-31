from __future__ import annotations

import asyncio
from dataclasses import replace
import json
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText
from typing import Any

from gateprobe.core.config import DEFAULT_CONFIG_PATH, ConfigError, load_config
from gateprobe.core.metrics import summarize_attempts
from gateprobe.core.models import AppConfig, DefaultsConfig, DoctorResult, GatewayConfig, GatewayResult, PromptsConfig, ProviderName
from gateprobe.core.runner import GateProbeService
from gateprobe.core.storage import default_env_path_for, save_config, save_env_file


def parse_csv(text: str) -> list[str]:
    return [item.strip() for item in text.split(",") if item.strip()]


def parse_headers(text: str) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if ":" not in line:
            raise ValueError(f"Header line must contain ':': {line}")
        key, value = line.split(":", 1)
        parsed[key.strip()] = value.strip()
    return parsed


def headers_to_text(headers: dict[str, str]) -> str:
    return "\n".join(f"{key}: {value}" for key, value in headers.items())


class GateProbeGUI:
    def __init__(
        self,
        config_path: Path = DEFAULT_CONFIG_PATH,
        env_path: Path | None = None,
        service_factory: type[GateProbeService] = GateProbeService,
    ) -> None:
        self.config_path = config_path
        self.env_path = env_path or default_env_path_for(config_path)
        self.service_factory = service_factory
        self.config = self._load_initial_config()
        self.root = tk.Tk()
        self.root.title("GateProbe")
        self.root.geometry("1380x880")
        self.queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.result_lookup: dict[str, Any] = {}
        self.selected_gateway_index: int | None = None
        self.worker_thread: threading.Thread | None = None
        self._build_variables()
        self._build_layout()
        self._sync_config_to_ui()
        self.root.after(100, self._drain_queue)

    def _load_initial_config(self) -> AppConfig:
        try:
            return load_config(self.config_path, env_path=self.env_path)
        except (ConfigError, FileNotFoundError):
            return AppConfig(gateways=[], defaults=DefaultsConfig(), prompts=PromptsConfig())

    def _build_variables(self) -> None:
        defaults = self.config.defaults
        prompts = self.config.prompts
        self.timeout_var = tk.StringVar(value=str(defaults.timeout))
        self.retries_var = tk.StringVar(value=str(defaults.retries))
        self.concurrency_var = tk.StringVar(value=str(defaults.concurrency))
        self.smoke_tokens_var = tk.StringVar(value=str(defaults.smoke_max_tokens))
        self.stream_tokens_var = tk.StringVar(value=str(defaults.stream_max_tokens))
        self.stream_iterations_var = tk.StringVar(value=str(defaults.stream_iterations))
        self.smoke_prompt_var = tk.StringVar(value=prompts.smoke)
        self.stream_prompt_var = tk.StringVar(value=prompts.stream)

        self.name_var = tk.StringVar()
        self.provider_var = tk.StringVar(value=ProviderName.OPENAI_COMPATIBLE.value)
        self.base_url_var = tk.StringVar()
        self.api_key_env_var = tk.StringVar()
        self.api_key_var = tk.StringVar()
        self.model_list_path_var = tk.StringVar()
        self.chat_path_var = tk.StringVar()
        self.candidate_models_var = tk.StringVar()
        self.default_test_model_var = tk.StringVar()
        self.disabled_var = tk.BooleanVar(value=False)
        self.filter_models_var = tk.StringVar()
        self.run_gateway_var = tk.StringVar()
        self.enable_stream_var = tk.BooleanVar(value=True)

    def _build_layout(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)

        root_pane = ttk.Panedwindow(self.root, orient=tk.HORIZONTAL)
        root_pane.grid(row=0, column=0, sticky="nsew")

        left = ttk.Frame(root_pane, padding=12)
        right = ttk.Frame(root_pane, padding=12)
        root_pane.add(left, weight=2)
        root_pane.add(right, weight=3)

        self._build_left_panel(left)
        self._build_right_panel(right)

    def _build_left_panel(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(2, weight=1)

        defaults_frame = ttk.LabelFrame(parent, text="Global Settings", padding=10)
        defaults_frame.grid(row=0, column=0, sticky="ew")
        defaults_frame.columnconfigure(1, weight=1)
        defaults_frame.columnconfigure(3, weight=1)
        fields = [
            ("Timeout", self.timeout_var),
            ("Retries", self.retries_var),
            ("Concurrency", self.concurrency_var),
            ("Smoke Tokens", self.smoke_tokens_var),
            ("Stream Tokens", self.stream_tokens_var),
            ("Stream Iterations", self.stream_iterations_var),
        ]
        for index, (label, variable) in enumerate(fields):
            row = index // 2
            column = (index % 2) * 2
            ttk.Label(defaults_frame, text=label).grid(row=row, column=column, sticky="w", padx=(0, 6), pady=4)
            ttk.Entry(defaults_frame, textvariable=variable).grid(row=row, column=column + 1, sticky="ew", pady=4)
        ttk.Label(defaults_frame, text="Smoke Prompt").grid(row=3, column=0, sticky="w", padx=(0, 6), pady=4)
        ttk.Entry(defaults_frame, textvariable=self.smoke_prompt_var).grid(row=3, column=1, columnspan=3, sticky="ew", pady=4)
        ttk.Label(defaults_frame, text="Stream Prompt").grid(row=4, column=0, sticky="w", padx=(0, 6), pady=4)
        ttk.Entry(defaults_frame, textvariable=self.stream_prompt_var).grid(row=4, column=1, columnspan=3, sticky="ew", pady=4)

        gateways_frame = ttk.LabelFrame(parent, text="Gateways", padding=10)
        gateways_frame.grid(row=1, column=0, sticky="nsew", pady=(12, 0))
        gateways_frame.columnconfigure(1, weight=1)
        gateways_frame.rowconfigure(0, weight=1)

        self.gateway_list = tk.Listbox(gateways_frame, exportselection=False, height=12)
        self.gateway_list.grid(row=0, column=0, sticky="nsw")
        self.gateway_list.bind("<<ListboxSelect>>", self._on_gateway_selected)

        form = ttk.Frame(gateways_frame)
        form.grid(row=0, column=1, sticky="nsew", padx=(12, 0))
        form.columnconfigure(1, weight=1)
        form.columnconfigure(3, weight=1)
        self._labeled_entry(form, "Name", self.name_var, 0, 0)
        self._labeled_combo(
            form,
            "Provider",
            self.provider_var,
            [provider.value for provider in ProviderName],
            0,
            2,
        )
        self._labeled_entry(form, "Base URL", self.base_url_var, 1, 0, span=3)
        self._labeled_entry(form, "API Key Env", self.api_key_env_var, 2, 0)
        self._labeled_entry(form, "API Key", self.api_key_var, 2, 2, show="*")
        self._labeled_entry(form, "Model List Path", self.model_list_path_var, 3, 0)
        self._labeled_entry(form, "Chat Path", self.chat_path_var, 3, 2)
        self._labeled_entry(form, "Candidate Models", self.candidate_models_var, 4, 0, span=3)
        self._labeled_entry(form, "Default Test Model", self.default_test_model_var, 5, 0, span=3)
        ttk.Checkbutton(form, text="Disabled", variable=self.disabled_var).grid(row=6, column=0, sticky="w", pady=4)
        ttk.Label(form, text="Headers (one per line: key: value)").grid(row=7, column=0, columnspan=4, sticky="w", pady=(8, 4))
        self.headers_text = ScrolledText(form, height=5, wrap=tk.WORD)
        self.headers_text.grid(row=8, column=0, columnspan=4, sticky="ew")

        buttons = ttk.Frame(form)
        buttons.grid(row=9, column=0, columnspan=4, sticky="ew", pady=(10, 0))
        for col in range(4):
            buttons.columnconfigure(col, weight=1)
        ttk.Button(buttons, text="New", command=self._new_gateway).grid(row=0, column=0, sticky="ew", padx=(0, 6))
        ttk.Button(buttons, text="Apply Gateway", command=self._apply_gateway).grid(row=0, column=1, sticky="ew", padx=6)
        ttk.Button(buttons, text="Delete", command=self._delete_gateway).grid(row=0, column=2, sticky="ew", padx=6)
        ttk.Button(buttons, text="Save Files", command=self._save_files).grid(row=0, column=3, sticky="ew", padx=(6, 0))

    def _build_right_panel(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(2, weight=1)

        controls = ttk.LabelFrame(parent, text="Run Tests", padding=10)
        controls.grid(row=0, column=0, sticky="ew")
        controls.columnconfigure(1, weight=1)
        controls.columnconfigure(3, weight=1)
        self._labeled_entry(controls, "Gateway Filter", self.run_gateway_var, 0, 0)
        self._labeled_entry(controls, "Model Filter", self.filter_models_var, 0, 2)
        ttk.Checkbutton(controls, text="Enable Stream Tests", variable=self.enable_stream_var).grid(row=1, column=0, columnspan=2, sticky="w", pady=4)
        action_bar = ttk.Frame(controls)
        action_bar.grid(row=1, column=2, columnspan=2, sticky="e")
        self.doctor_button = ttk.Button(action_bar, text="Doctor", command=lambda: self._run_action("doctor"))
        self.discover_button = ttk.Button(action_bar, text="Discover", command=lambda: self._run_action("discover"))
        self.run_button = ttk.Button(action_bar, text="Run", command=lambda: self._run_action("run"))
        self.doctor_button.grid(row=0, column=0, padx=(0, 6))
        self.discover_button.grid(row=0, column=1, padx=6)
        self.run_button.grid(row=0, column=2, padx=(6, 0))

        summary = ttk.LabelFrame(parent, text="Summary", padding=10)
        summary.grid(row=1, column=0, sticky="nsew", pady=(12, 0))
        summary.columnconfigure(0, weight=1)
        self.summary_tree = ttk.Treeview(
            summary,
            columns=("target", "status", "latency", "ttft", "errors"),
            show="headings",
            height=12,
        )
        for column, title, width in (
            ("target", "Target", 260),
            ("status", "Status", 120),
            ("latency", "Latency", 160),
            ("ttft", "TTFT", 160),
            ("errors", "Errors", 220),
        ):
            self.summary_tree.heading(column, text=title)
            self.summary_tree.column(column, width=width, anchor="w")
        self.summary_tree.grid(row=0, column=0, sticky="nsew")
        self.summary_tree.bind("<<TreeviewSelect>>", self._on_result_selected)
        scrollbar = ttk.Scrollbar(summary, orient=tk.VERTICAL, command=self.summary_tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.summary_tree.configure(yscrollcommand=scrollbar.set)

        details_pane = ttk.Panedwindow(parent, orient=tk.VERTICAL)
        details_pane.grid(row=2, column=0, sticky="nsew", pady=(12, 0))

        details_frame = ttk.LabelFrame(details_pane, text="Details", padding=10)
        log_frame = ttk.LabelFrame(details_pane, text="Log", padding=10)
        details_pane.add(details_frame, weight=2)
        details_pane.add(log_frame, weight=1)
        details_frame.columnconfigure(0, weight=1)
        details_frame.rowconfigure(0, weight=1)
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)
        self.details_text = ScrolledText(details_frame, wrap=tk.WORD, height=18)
        self.details_text.grid(row=0, column=0, sticky="nsew")
        self.log_text = ScrolledText(log_frame, wrap=tk.WORD, height=10)
        self.log_text.grid(row=0, column=0, sticky="nsew")

    def _labeled_entry(
        self,
        parent: ttk.Frame,
        label: str,
        variable: tk.StringVar,
        row: int,
        column: int,
        span: int = 1,
        show: str | None = None,
    ) -> None:
        ttk.Label(parent, text=label).grid(row=row, column=column, sticky="w", padx=(0, 6), pady=4)
        entry = ttk.Entry(parent, textvariable=variable, show=show or "")
        entry.grid(row=row, column=column + 1, columnspan=span, sticky="ew", pady=4, padx=(0, 12 if span == 1 else 0))

    def _labeled_combo(
        self,
        parent: ttk.Frame,
        label: str,
        variable: tk.StringVar,
        values: list[str],
        row: int,
        column: int,
    ) -> None:
        ttk.Label(parent, text=label).grid(row=row, column=column, sticky="w", padx=(0, 6), pady=4)
        combo = ttk.Combobox(parent, textvariable=variable, values=values, state="readonly")
        combo.grid(row=row, column=column + 1, sticky="ew", pady=4)

    def _sync_config_to_ui(self) -> None:
        self._refresh_gateway_list()
        if self.config.gateways:
            self.gateway_list.selection_set(0)
            self._load_gateway(0)
        else:
            self._clear_gateway_form()

    def _refresh_gateway_list(self) -> None:
        self.gateway_list.delete(0, tk.END)
        for gateway in self.config.gateways:
            suffix = " [disabled]" if gateway.disabled else ""
            self.gateway_list.insert(tk.END, f"{gateway.name} ({gateway.provider.value}){suffix}")

    def _clear_gateway_form(self) -> None:
        self.selected_gateway_index = None
        self.name_var.set("")
        self.provider_var.set(ProviderName.OPENAI_COMPATIBLE.value)
        self.base_url_var.set("")
        self.api_key_env_var.set("")
        self.api_key_var.set("")
        self.model_list_path_var.set("")
        self.chat_path_var.set("")
        self.candidate_models_var.set("")
        self.default_test_model_var.set("")
        self.disabled_var.set(False)
        self.headers_text.delete("1.0", tk.END)

    def _load_gateway(self, index: int) -> None:
        gateway = self.config.gateways[index]
        self.selected_gateway_index = index
        self.name_var.set(gateway.name)
        self.provider_var.set(gateway.provider.value)
        self.base_url_var.set(gateway.base_url)
        self.api_key_env_var.set(gateway.api_key_env)
        self.api_key_var.set(gateway.api_key or "")
        self.model_list_path_var.set(gateway.model_list_path or "")
        self.chat_path_var.set(gateway.chat_path or "")
        self.candidate_models_var.set(", ".join(gateway.candidate_models))
        self.default_test_model_var.set(gateway.default_test_model or "")
        self.disabled_var.set(gateway.disabled)
        self.headers_text.delete("1.0", tk.END)
        self.headers_text.insert("1.0", headers_to_text(gateway.headers))

    def _on_gateway_selected(self, _event: Any) -> None:
        selection = self.gateway_list.curselection()
        if not selection:
            return
        self._load_gateway(selection[0])

    def _read_config_from_ui(self) -> AppConfig:
        return replace(
            self.config,
            defaults=DefaultsConfig(
                timeout=float(self.timeout_var.get() or 30),
                retries=int(self.retries_var.get() or 1),
                concurrency=int(self.concurrency_var.get() or 4),
                smoke_max_tokens=int(self.smoke_tokens_var.get() or 32),
                stream_max_tokens=int(self.stream_tokens_var.get() or 64),
                stream_iterations=int(self.stream_iterations_var.get() or 2),
            ),
            prompts=PromptsConfig(
                smoke=self.smoke_prompt_var.get().strip() or PromptsConfig().smoke,
                stream=self.stream_prompt_var.get().strip() or PromptsConfig().stream,
            ),
        )

    def _gateway_from_form(self) -> GatewayConfig:
        name = self.name_var.get().strip()
        base_url = self.base_url_var.get().strip()
        api_key_env = self.api_key_env_var.get().strip()
        if not name or not base_url or not api_key_env:
            raise ValueError("Name, Base URL, and API Key Env are required.")
        return GatewayConfig(
            name=name,
            provider=ProviderName(self.provider_var.get()),
            base_url=base_url,
            api_key_env=api_key_env,
            api_key=self.api_key_var.get().strip() or None,
            headers=parse_headers(self.headers_text.get("1.0", tk.END)),
            model_list_path=self.model_list_path_var.get().strip() or None,
            chat_path=self.chat_path_var.get().strip() or None,
            candidate_models=parse_csv(self.candidate_models_var.get()),
            default_test_model=self.default_test_model_var.get().strip() or None,
            disabled=self.disabled_var.get(),
        )

    def _apply_gateway(self) -> None:
        try:
            self.config = self._read_config_from_ui()
            gateway = self._gateway_from_form()
        except ValueError as exc:
            messagebox.showerror("Invalid gateway", str(exc), parent=self.root)
            return
        if self.selected_gateway_index is None:
            self.config.gateways.append(gateway)
            self.selected_gateway_index = len(self.config.gateways) - 1
        else:
            self.config.gateways[self.selected_gateway_index] = gateway
        self._refresh_gateway_list()
        self.gateway_list.selection_clear(0, tk.END)
        self.gateway_list.selection_set(self.selected_gateway_index)
        self._append_log(f"Applied gateway '{gateway.name}'.")

    def _new_gateway(self) -> None:
        self.gateway_list.selection_clear(0, tk.END)
        self._clear_gateway_form()

    def _delete_gateway(self) -> None:
        if self.selected_gateway_index is None:
            return
        gateway = self.config.gateways.pop(self.selected_gateway_index)
        self._refresh_gateway_list()
        self._clear_gateway_form()
        self._append_log(f"Deleted gateway '{gateway.name}' from current config.")

    def _save_files(self) -> None:
        try:
            self.config = self._read_config_from_ui()
            if self.name_var.get().strip():
                gateway = self._gateway_from_form()
                if self.selected_gateway_index is None:
                    existing_names = {item.name for item in self.config.gateways}
                    if gateway.name not in existing_names:
                        self.config.gateways.append(gateway)
                else:
                    self.config.gateways[self.selected_gateway_index] = gateway
            save_config(self.config, self.config_path)
            save_env_file(self.config.gateways, self.env_path)
        except ValueError as exc:
            messagebox.showerror("Save failed", str(exc), parent=self.root)
            return
        self._refresh_gateway_list()
        self._append_log(f"Saved config to {self.config_path} and secrets to {self.env_path}.")
        messagebox.showinfo("Saved", "Config and local secrets saved.", parent=self.root)

    def _set_busy(self, busy: bool) -> None:
        state = tk.DISABLED if busy else tk.NORMAL
        for button in (self.doctor_button, self.discover_button, self.run_button):
            button.configure(state=state)

    def _run_action(self, action: str) -> None:
        if self.worker_thread and self.worker_thread.is_alive():
            messagebox.showinfo("GateProbe", "A test is already running.", parent=self.root)
            return
        try:
            self.config = self._read_config_from_ui()
        except ValueError as exc:
            messagebox.showerror("Invalid settings", str(exc), parent=self.root)
            return
        if not self.config.gateways:
            messagebox.showerror("No gateways", "Add and apply at least one gateway first.", parent=self.root)
            return
        self._set_busy(True)
        self._clear_results()
        gateway_names = parse_csv(self.run_gateway_var.get())
        models = parse_csv(self.filter_models_var.get())
        enable_stream = self.enable_stream_var.get()
        self.worker_thread = threading.Thread(
            target=self._background_task,
            args=(action, gateway_names, models, enable_stream),
            daemon=True,
        )
        self.worker_thread.start()

    def _background_task(
        self,
        action: str,
        gateway_names: list[str],
        models: list[str],
        enable_stream: bool,
    ) -> None:
        service = self.service_factory()

        def progress(message: str) -> None:
            self.queue.put(("log", message))

        try:
            if action == "doctor":
                results = asyncio.run(
                    service.doctor(
                        config=self.config,
                        gateway_names=gateway_names or None,
                        timeout=self.config.defaults.timeout,
                    )
                )
            elif action == "discover":
                results = asyncio.run(
                    service.discover(
                        config=self.config,
                        gateway_names=gateway_names or None,
                        timeout=self.config.defaults.timeout,
                        progress=progress,
                    )
                )
            else:
                results = asyncio.run(
                    service.run(
                        config=self.config,
                        gateway_names=gateway_names or None,
                        explicit_models=models or None,
                        timeout=self.config.defaults.timeout,
                        concurrency=self.config.defaults.concurrency,
                        retries=self.config.defaults.retries,
                        enable_stream=enable_stream,
                        progress=progress,
                    )
                )
            self.queue.put(("result", (action, results)))
        except Exception as exc:
            self.queue.put(("error", str(exc)))
        finally:
            self.queue.put(("done", None))

    def _clear_results(self) -> None:
        for item in self.summary_tree.get_children():
            self.summary_tree.delete(item)
        self.result_lookup.clear()
        self.details_text.delete("1.0", tk.END)
        self.log_text.delete("1.0", tk.END)

    def _drain_queue(self) -> None:
        try:
            while True:
                kind, payload = self.queue.get_nowait()
                if kind == "log":
                    self._append_log(str(payload))
                elif kind == "error":
                    self._append_log(f"[error] {payload}")
                    messagebox.showerror("GateProbe", str(payload), parent=self.root)
                elif kind == "result":
                    action, results = payload
                    self._render_results(action, results)
                elif kind == "done":
                    self._set_busy(False)
        except queue.Empty:
            pass
        self.root.after(100, self._drain_queue)

    def _append_log(self, message: str) -> None:
        self.log_text.insert(tk.END, message + "\n")
        self.log_text.see(tk.END)

    def _render_results(self, action: str, results: list[DoctorResult] | list[GatewayResult]) -> None:
        if action == "doctor":
            assert all(isinstance(item, DoctorResult) for item in results)
            self._render_doctor_results(results)  # type: ignore[arg-type]
        elif action == "discover":
            self._render_discovery_results(results)  # type: ignore[arg-type]
        else:
            self._render_run_results(results)  # type: ignore[arg-type]

    def _add_summary_row(self, values: tuple[str, str, str, str, str], payload: Any) -> None:
        item_id = self.summary_tree.insert("", tk.END, values=values)
        self.result_lookup[item_id] = payload

    def _render_doctor_results(self, results: list[DoctorResult]) -> None:
        for result in results:
            status = "ok" if result.protocol_ok else "fail"
            detail = result.error or f"models={result.discovered_models}"
            self._add_summary_row(
                (
                    f"{result.gateway} ({result.provider.value})",
                    status,
                    "-",
                    "-",
                    detail,
                ),
                result.to_dict(),
            )
        self._append_log(f"Doctor finished for {len(results)} gateway(s).")

    def _render_discovery_results(self, results: list[GatewayResult]) -> None:
        for result in results:
            detail = result.discovery_error or f"{len(result.discovered_models)} model(s)"
            self._add_summary_row(
                (
                    result.gateway,
                    "ok" if result.list_success else "fail",
                    "-",
                    "-",
                    detail,
                ),
                result.to_dict(),
            )
        self._append_log(f"Discovery finished for {len(results)} gateway(s).")

    def _render_run_results(self, results: list[GatewayResult]) -> None:
        for gateway in results:
            for model in gateway.models:
                smoke = summarize_attempts(model.smoke_attempts)
                stream = summarize_attempts(model.stream_attempts)
                errors = dict(smoke["error_counts"])
                for bucket, count in stream["error_counts"].items():
                    errors[bucket] = errors.get(bucket, 0) + count
                self._add_summary_row(
                    (
                        f"{gateway.gateway} / {model.model}",
                        f"call {self._ratio(smoke['success_rate'])}",
                        self._latency_text(smoke),
                        self._ttft_text(stream),
                        ", ".join(f"{key}:{value}" for key, value in sorted(errors.items())) or "-",
                    ),
                    model.to_dict(),
                )
        total_models = sum(len(gateway.models) for gateway in results)
        self._append_log(f"Run finished for {total_models} model probe(s).")

    def _on_result_selected(self, _event: Any) -> None:
        selection = self.summary_tree.selection()
        if not selection:
            return
        payload = self.result_lookup.get(selection[0], {})
        self.details_text.delete("1.0", tk.END)
        self.details_text.insert("1.0", json.dumps(payload, indent=2, ensure_ascii=False))

    @staticmethod
    def _ratio(value: float | None) -> str:
        if value is None:
            return "-"
        return f"{value * 100:.1f}%"

    def _latency_text(self, summary: dict[str, Any]) -> str:
        latency = summary["latency_ms"]
        if latency["p50"] is None:
            return "-"
        return f"p50 {latency['p50']:.0f} / p95 {latency['p95']:.0f} ms"

    def _ttft_text(self, summary: dict[str, Any]) -> str:
        ttft = summary["ttft_ms"]
        if ttft["p50"] is None:
            return "-"
        return f"p50 {ttft['p50']:.0f} / p95 {ttft['p95']:.0f} ms"

    def run(self) -> None:
        self.root.mainloop()


def launch_gui(config_path: Path = DEFAULT_CONFIG_PATH) -> None:
    GateProbeGUI(config_path=config_path).run()
