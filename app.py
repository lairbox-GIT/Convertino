import os
import subprocess
import tempfile
import threading
import time
import tkinter as tk
from queue import Empty, Queue
from tkinter import filedialog, messagebox

import customtkinter as ctk
from PIL import Image

from config import (
    AUDIO_BITRATES,
    AUDIO_CODEC_OPTIONS,
    CODECS,
    OUTPUT_FORMATS,
    RESOLUTION_PRESETS,
    TEMPLATE_PRESETS,
    build_standard_templates,
    load_output_directory,
    normalize_codec_value,
    save_output_directory,
    save_templates,
)
from ffmpeg_utils import (
    build_ffmpeg_command,
    estimate_audio_size_mb,
    estimate_output_size_mb,
    extract_first_frame,
    ffmpeg_available,
    format_video_bitrate_ffmpeg,
    get_media_duration,
    get_audio_stream_indexes,
    get_encoder_display_name,
    normalize_preset,
    parse_audio_languages,
    parse_ffmpeg_extra_args,
    parse_video_bitrate_mbps,
    run_ffmpeg,
    validate_ten_bit_support,
)
from i18n import (
    LANGUAGE_CODES_BY_NAME,
    LANGUAGE_NAMES,
    _,
    get_resource_directory,
    load_language,
    ngettext,
    save_language,
    set_language,
)
from queue_store import load_conversion_queue, save_conversion_queue

FFMPEG_STALL_TIMEOUT_SECONDS = 180
SUPPORTED_VIDEO_EXTENSIONS = (".mkv", ".mp4", ".avi", ".mov", ".wmv")


def find_supported_video_files(directory, progress_callback=None):
    with os.scandir(directory) as directory_entries:
        entries = list(directory_entries)

    total = len(entries)
    progress_step = max(1, (total + 99) // 100)
    files = []
    for processed, entry in enumerate(entries, start=1):
        if entry.name.lower().endswith(SUPPORTED_VIDEO_EXTENSIONS) and entry.is_file():
            files.append(entry.path)
        if progress_callback is not None and (
            processed % progress_step == 0 or processed == total
        ):
            progress_callback(processed, total)
    return sorted(files)


def get_unique_output_path(directory, base_name, extension, reserved_paths):
    suffix = 1
    while True:
        suffix_text = "" if suffix == 1 else f" ({suffix})"
        output_path = os.path.join(
            directory,
            f"{base_name}{suffix_text}.{extension}",
        )
        output_key = os.path.normcase(os.path.abspath(output_path))
        if not os.path.exists(output_path) and output_key not in reserved_paths:
            return output_path
        suffix += 1


class VideoConverterApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.language_code = load_language()
        self.selected_language_code = self.language_code
        set_language(self.language_code)
        self.title(_("Convertitore Video Modulare"))
        self.iconbitmap(os.path.join(get_resource_directory(), "convertino.ico"))
        screen_height = self.winfo_screenheight()
        window_height = min(740, max(520, screen_height - 100))
        self.geometry(f"1080x{window_height}")
        self.minsize(940, min(620, window_height))
        self.resizable(True, True)

        self.cartella_input = tk.StringVar()
        self.output_directory_var = tk.StringVar(value=load_output_directory())
        self.use_qsv = tk.BooleanVar(value=True)
        self.use_nvenc = tk.BooleanVar(value=False)
        self.use_amd = tk.BooleanVar(value=False)
        self.hardware_encoder = tk.StringVar(value="qsv")
        self.output_10bit = tk.BooleanVar(value=False)
        self.includi_sottotitoli = tk.BooleanVar(value=True)
        self.include_untagged_audio = tk.BooleanVar(value=True)
        self.video_copy = tk.BooleanVar(value=False)
        self.fix_timestamps = tk.BooleanVar(value=False)
        self.video_bitrate_var = tk.StringVar(value="5")
        self.file_status = {}
        self.file_rows = {}
        self.queue_paths = []
        self.queue_records = {}
        self.queue_load_error = None
        self.queue_save_error_shown = False
        try:
            for entry in load_conversion_queue():
                path = entry["path"]
                self.queue_paths.append(path)
                self.queue_records[path] = {
                    "template_name": entry["template_name"],
                    "template": entry["template"],
                    "output_path": entry["output_path"],
                }
                self.file_status[path] = {
                    "percent": entry["percent"],
                    "state": entry["state"],
                }
        except (OSError, ValueError) as error:
            self.queue_load_error = str(error)
        self.selected_queue_path = (
            self.queue_paths[0] if self.queue_paths else None
        )
        self.background_results = Queue()
        self.background_poll_scheduled = False
        self.folder_scan_active = False
        self.folder_scan_determinate = False
        self.preview_request_id = 0
        self.preview_tasks = set()
        self.stop_event = threading.Event()
        self.active_process = None
        self.preview_image = None
        self.preview_source_image = None
        self.preview_display_size = None
        transparent_image = Image.new("RGBA", (1, 1), (0, 0, 0, 0))
        self.empty_preview_image = ctk.CTkImage(
            light_image=transparent_image,
            dark_image=transparent_image,
            size=(1, 1),
        )
        self.preview_dir = os.path.join(tempfile.gettempdir(), "convertino_preview")
        os.makedirs(self.preview_dir, exist_ok=True)
        self.log_file_path = os.path.join(tempfile.gettempdir(), "convertino_ffmpeg.log")
        with open(self.log_file_path, "w", encoding="utf-8"):
            pass

        top_bar = ctk.CTkFrame(self, fg_color="transparent")
        top_bar.pack(fill="x", padx=12, pady=(10, 4))
        self.view_selector = ctk.CTkSegmentedButton(
            top_bar,
            values=[_("Conversione"), _("Impostazioni")],
            command=self.seleziona_scheda,
        )
        self.view_selector.set(_("Conversione"))
        self.view_selector.pack(side="left")
        ctk.CTkLabel(top_bar, text=_("Lingua:")).pack(side="left", padx=(12, 4))
        self.language_selector = ctk.CTkComboBox(
            top_bar,
            values=list(LANGUAGE_NAMES.values()),
            state="readonly",
            width=120,
            command=self.cambia_lingua,
        )
        self.language_selector.set(LANGUAGE_NAMES[self.language_code])
        self.language_selector.pack(side="left")

        action_bar = ctk.CTkFrame(top_bar, fg_color="transparent")
        action_bar.pack(side="right")
        self.btn_avvia = ctk.CTkButton(
            action_bar,
            text=_("Avvia conversione"),
            width=150,
            height=30,
            fg_color="green",
            hover_color="darkgreen",
            font=("Arial", 11, "bold"),
            command=self.avvia_thread_conversione,
        )
        self.btn_avvia.pack(side="left", padx=(0, 5))
        self.btn_stop = ctk.CTkButton(
            action_bar,
            text=_("Stop"),
            width=90,
            height=30,
            fg_color="#b3261e",
            hover_color="#8f1d18",
            state="disabled",
            command=self.stop_encoding,
        )
        self.btn_stop.pack(side="left", padx=(5, 0))

        encoding_indicator = ctk.CTkFrame(top_bar, fg_color="transparent")
        encoding_indicator.pack(side="right", padx=(8, 10))
        ctk.CTkLabel(
            encoding_indicator,
            text="ENCODING",
            font=("Arial", 10, "bold"),
        ).pack(side="left", padx=(0, 5))
        self.lbl_encoder_active = ctk.CTkLabel(
            encoding_indicator,
            text="",
            font=("Arial", 10, "bold"),
        )
        self.lbl_encoder_active.pack(side="left")

        self.content_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.content_frame.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.content_frame.grid_rowconfigure(0, weight=1)
        self.content_frame.grid_columnconfigure(0, weight=1)
        settings_tab = ctk.CTkFrame(self.content_frame, fg_color="transparent")
        settings_tab.grid(row=0, column=0, sticky="nsew")
        execution_tab = ctk.CTkFrame(self.content_frame, fg_color="transparent")
        execution_tab.grid(row=0, column=0, sticky="nsew")
        self.main_frame = ctk.CTkScrollableFrame(settings_tab, fg_color="transparent")
        self.main_frame.pack(fill="both", expand=True, padx=4, pady=4)
        self.main_frame.grid_columnconfigure(0, weight=1, uniform="settings")
        self.main_frame.grid_columnconfigure(1, weight=2, uniform="settings")
        self.execution_frame = ctk.CTkFrame(execution_tab, fg_color="transparent")
        self.execution_frame.pack(fill="both", expand=True, padx=4, pady=4)
        self.execution_frame.grid_columnconfigure(0, weight=1)

        self.folder_sections = {}

        left_settings_panel = ctk.CTkFrame(self.main_frame, fg_color="transparent")
        left_settings_panel.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)
        left_settings_panel.grid_columnconfigure(0, weight=1)

        self.crea_sezione_template(row=0, column=0, parent=left_settings_panel)
        self.crea_sezione_codec(row=0, column=1, columnspan=1)
        self.crea_sezione_calcolatore(
            row=1,
            column=0,
            columnspan=1,
            parent=left_settings_panel,
        )
        self.crea_sezione_esecuzione(row=0, column=0, columnspan=1)
        self.execution_tab = execution_tab
        self.settings_tab = settings_tab
        self.seleziona_scheda(_("Conversione"))

        self.apply_template(self._first_template_name())
        self.on_codec_change()
        if self.queue_load_error is not None:
            messagebox.showerror(
                _("Coda non caricata"),
                _("Impossibile recuperare la coda salvata:\n{error}").format(
                    error=self.queue_load_error
                ),
            )

    def seleziona_scheda(self, nome_scheda):
        tab = self.settings_tab if nome_scheda == _("Impostazioni") else self.execution_tab
        self.view_selector.set(nome_scheda)
        tab.tkraise()

    def cambia_lingua(self, language_name):
        language = LANGUAGE_CODES_BY_NAME.get(language_name)
        if language is None or language == self.selected_language_code:
            return

        try:
            save_language(language)
        except OSError as error:
            self.language_selector.set(
                LANGUAGE_NAMES[self.selected_language_code]
            )
            messagebox.showerror(
                _("Errore"),
                _("Impossibile salvare la lingua: {error}").format(error=error),
            )
            return

        self.selected_language_code = language
        messagebox.showinfo(
            _("Lingua salvata"),
            _("Riavvia l'applicazione per applicare la nuova lingua."),
        )

    def _first_template_name(self):
        return next(iter(TEMPLATE_PRESETS.keys()), "AV1 - Qualità massima")

    def _template_names(self):
        return list(TEMPLATE_PRESETS.keys())

    def _standard_template_names(self):
        return set(build_standard_templates().keys())

    def _template_display_name(self, template_name):
        return _(template_name) if template_name in self._standard_template_names() else template_name

    def _template_key(self, display_name):
        if display_name in TEMPLATE_PRESETS:
            return display_name
        for template_name in self._template_names():
            if self._template_display_name(template_name) == display_name:
                return template_name
        return display_name

    def _audio_codec_display_name(self, codec):
        return _(codec) if codec in {"Copia", "Nessuno"} else codec

    def _audio_codec_value(self, display_name):
        for codec in ("Copia", "Nessuno"):
            if self._audio_codec_display_name(codec) == display_name:
                return codec
        return display_name

    def _resolution_display_name(self, resolution):
        return _("Originale") if resolution == "Originale" else resolution

    def _resolution_value(self, display_name):
        return "Originale" if display_name == _("Originale") else display_name

    def _current_template_data(self):
        audio_codec = self._audio_codec_value(self.cmb_audio_codec.get())
        return {
            "codec": self.cmb_codec.get(),
            "output": self.cmb_output.get(),
            "qsv": self.hardware_encoder.get() == "qsv",
            "hardware_encoder": self.hardware_encoder.get(),
            "audio": audio_codec != "Nessuno",
            "audio_codec": audio_codec,
            "audio_bitrate": self.cmb_audio_bitrate.get(),
            "audio_languages": self.in_audio_languages.get().strip(),
            "include_untagged_audio": bool(self.include_untagged_audio.get()),
            "subtitles": bool(self.includi_sottotitoli.get()),
            "resolution": self._resolution_value(self.cmb_resolution.get()),
            "crf": int(self.sld_qualita.get()),
            "preset": self.cmb_preset.get(),
            "rate_control": (
                "bitrate"
                if self.cmb_rate_control.get() == _("Bitrate medio")
                else "quality"
            ),
            "video_bitrate": self.cmb_video_bitrate.get(),
            "ten_bit": bool(self.output_10bit.get()),
            "video_copy": bool(self.video_copy.get()),
            "fix_timestamps": bool(self.fix_timestamps.get()),
            "extra_ffmpeg_args": self.in_extra_ffmpeg_args.get(),
        }

    def refresh_template_list(self):
        names = self._template_names()
        display_names = [self._template_display_name(name) for name in names]
        self.cmb_template.configure(values=display_names)
        if hasattr(self, "cmb_queue_template"):
            self.cmb_queue_template.configure(values=display_names)
            if (
                self._template_key(self.cmb_queue_template.get()) not in names
                and names
            ):
                self.cmb_queue_template.set(display_names[0])
        if names:
            current = self._template_key(self.cmb_template.get())
            if current not in names:
                current = names[0]
            self.cmb_template.set(self._template_display_name(current))

    def add_folder_section(self, title, builder, row, column, columnspan=1, collapsible=True, parent=None):
        parent = parent if parent is not None else self.main_frame
        container = ctk.CTkFrame(parent, corner_radius=12, border_width=1, fg_color="#1a1a1a")
        container.grid(row=row, column=column, columnspan=columnspan, sticky="nsew", padx=4, pady=4)
        display_title = _(title)

        if collapsible:
            header = ctk.CTkButton(
                container,
                text=f"▾ {display_title}",
                height=32,
                anchor="w",
                fg_color="#202942",
                hover_color="#2a3d64",
                command=lambda: self.toggle_section(title),
            )
        else:
            header = ctk.CTkLabel(
                container,
                text=display_title,
                height=32,
                anchor="w",
                font=("Arial", 13, "bold"),
            )
        header.pack(fill="x", padx=10, pady=(6, 0))

        content = ctk.CTkFrame(container, fg_color="transparent")
        content.pack(fill="x", padx=8, pady=(0, 6))

        builder(content)
        if collapsible:
            self.folder_sections[title] = {
                "header": header,
                "content": content,
                "open": True,
                "title": display_title,
            }

    def toggle_section(self, title):
        section = self.folder_sections[title]
        section["open"] = not section["open"]
        if section["open"]:
            section["content"].pack(fill="x", padx=10, pady=(0, 10))
            section["header"].configure(text=f"▾ {section['title']}")
        else:
            section["content"].pack_forget()
            section["header"].configure(text=f"▸ {section['title']}")

    def crea_sezione_cartelle(self, parent):
        ctk.CTkLabel(parent, text=_("Aggiungi alla coda"), font=("Arial", 12, "bold")).pack(anchor="w", padx=10, pady=(10, 4))
        actions = ctk.CTkFrame(parent, fg_color="transparent")
        actions.pack(fill="x", padx=8, pady=(0, 4))
        self.btn_aggiungi_cartella = ctk.CTkButton(
            actions,
            text=_("Aggiungi cartella"),
            command=self.seleziona_cartella,
        )
        self.btn_aggiungi_cartella.pack(fill="x", pady=3)
        self.btn_aggiungi_file = ctk.CTkButton(
            actions,
            text=_("Aggiungi file"),
            command=self.seleziona_file,
        )
        self.btn_aggiungi_file.pack(fill="x", pady=3)
        ctk.CTkLabel(
            parent,
            text=_("Destinazione (vuota = cartella Convertiti accanto al video):"),
            font=("Arial", 10, "bold"),
            anchor="w",
            justify="left",
            wraplength=300,
        ).pack(fill="x", padx=10, pady=(6, 2))
        output_actions = ctk.CTkFrame(parent, fg_color="transparent")
        output_actions.pack(fill="x", padx=8, pady=(0, 4))
        self.in_output_directory = ctk.CTkEntry(
            output_actions,
            textvariable=self.output_directory_var,
            placeholder_text=_("es. C:\\conversioni"),
        )
        self.in_output_directory.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.in_output_directory.bind(
            "<FocusOut>",
            lambda *_: self.salva_destinazione_output(),
        )
        self.btn_scegli_output = ctk.CTkButton(
            output_actions,
            text=_("Scegli"),
            width=65,
            command=self.scegli_destinazione_output,
        )
        self.btn_scegli_output.pack(side="left", padx=(0, 4))
        self.btn_auto_output = ctk.CTkButton(
            output_actions,
            text=_("Auto"),
            width=55,
            command=self.ripristina_destinazione_output,
        )
        self.btn_auto_output.pack(side="left")
        self.lbl_cartella = ctk.CTkLabel(parent, text=_("Coda vuota"), text_color="gray", anchor="w", justify="left", wraplength=300)
        self.lbl_cartella.pack(fill="x", padx=10, pady=(0, 8))
        self.barra_indicizzazione = ctk.CTkProgressBar(
            parent,
            height=8,
            mode="indeterminate",
        )
        self.barra_indicizzazione.pack(fill="x", padx=10, pady=(0, 8))
        self.barra_indicizzazione.pack_forget()

    def crea_sezione_template(self, row, column, parent=None):
        def builder(frame):
            ctk.CTkLabel(frame, text=_("Template predefiniti:"), font=("Arial", 10, "bold")).pack(pady=(3, 2))
            template_names = [self._template_display_name(name) for name in self._template_names()]
            self.cmb_template = ctk.CTkComboBox(frame, values=template_names)
            self.cmb_template.set(self._template_display_name(self._first_template_name()))
            self.cmb_template.pack(pady=2)

            self.txt_nome_preset = ctk.CTkEntry(frame, placeholder_text=_("Nome nuovo preset"))
            self.txt_nome_preset.pack(fill="x", pady=(5, 2))

            buttons = ctk.CTkFrame(frame, fg_color="transparent")
            buttons.pack(fill="x", pady=(2, 4))
            buttons.grid_columnconfigure(0, weight=1)
            buttons.grid_columnconfigure(1, weight=1)

            ctk.CTkButton(buttons, text=_("Applica template"), command=self.applica_template_selezionato).grid(row=0, column=0, sticky="ew", padx=(0, 4))
            ctk.CTkButton(buttons, text=_("Salva preset"), command=self.salva_preset_corrente).grid(row=0, column=1, sticky="ew", padx=(4, 0))
            ctk.CTkButton(frame, text=_("Elimina preset personalizzato"), command=self.elimina_preset_corrente).pack(pady=(0, 4))

        self.add_folder_section(
            "Template",
            builder,
            row,
            column,
            collapsible=False,
            parent=parent,
        )

    def crea_sezione_codec(self, row, column, columnspan):
        def builder(frame):
            frame.grid_columnconfigure(0, weight=1, uniform="codec")
            frame.grid_columnconfigure(1, weight=1, uniform="codec")
            video_frame = ctk.CTkFrame(frame, fg_color="transparent")
            video_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
            audio_frame = ctk.CTkFrame(frame, fg_color="transparent")
            audio_frame.grid(row=0, column=1, sticky="nsew", padx=(8, 0))

            ctk.CTkLabel(video_frame, text=_("Codec video:"), font=("Arial", 10, "bold")).pack(pady=(3, 1))
            self.cmb_codec = ctk.CTkComboBox(video_frame, values=[codec.label for codec in CODECS])
            self.cmb_codec.set("AV1")
            self.cmb_codec.pack(pady=1, fill="x")
            self.cmb_codec.bind("<<ComboboxSelected>>", lambda *_: self.on_codec_change())

            ctk.CTkLabel(video_frame, text=_("Formato output:"), font=("Arial", 10, "bold")).pack(pady=(3, 1))
            self.cmb_output = ctk.CTkComboBox(video_frame, values=OUTPUT_FORMATS)
            self.cmb_output.set("mkv")
            self.cmb_output.pack(pady=1, fill="x")

            ctk.CTkLabel(video_frame, text=_("Risoluzione output:"), font=("Arial", 10, "bold")).pack(pady=(3, 1))
            self.cmb_resolution = ctk.CTkComboBox(
                video_frame,
                values=[self._resolution_display_name(value) for value in RESOLUTION_PRESETS],
                state="readonly",
            )
            self.cmb_resolution.set(self._resolution_display_name("Originale"))
            self.cmb_resolution.pack(pady=1, fill="x")

            ctk.CTkLabel(
                video_frame,
                text=_("Encoder hardware:"),
                font=("Arial", 10, "bold"),
            ).pack(anchor="w", pady=(3, 1))
            hardware_checks = ctk.CTkFrame(video_frame, fg_color="transparent")
            hardware_checks.pack(fill="x", pady=2)
            self.chk_qsv = ctk.CTkCheckBox(
                hardware_checks,
                text="QSV",
                variable=self.use_qsv,
                command=lambda: self.on_hardware_encoder_toggle("qsv"),
            )
            self.chk_qsv.pack(side="left", padx=(0, 6))
            self.chk_nvenc = ctk.CTkCheckBox(
                hardware_checks,
                text="NVENC",
                variable=self.use_nvenc,
                command=lambda: self.on_hardware_encoder_toggle("nvenc"),
            )
            self.chk_nvenc.pack(side="left", padx=6)
            self.chk_amd = ctk.CTkCheckBox(
                hardware_checks,
                text="AMD",
                variable=self.use_amd,
                command=lambda: self.on_hardware_encoder_toggle("amd"),
            )
            self.chk_amd.pack(side="left", padx=6)

            self.chk_10bit = ctk.CTkCheckBox(
                video_frame,
                text=_("Output 10-bit"),
                variable=self.output_10bit,
            )
            self.chk_10bit.pack(anchor="w", pady=(3, 1))

            self.chk_video_copy = ctk.CTkCheckBox(
                video_frame,
                text=_("Copia traccia video (senza ricodifica)"),
                variable=self.video_copy,
                command=self.on_video_copy_change,
            )
            self.chk_video_copy.pack(anchor="w", pady=(3, 1))
            self.chk_fix_timestamps = ctk.CTkCheckBox(
                video_frame,
                text=_("Riallinea timestamp audio/video"),
                variable=self.fix_timestamps,
                command=self.on_fix_timestamps_change,
            )
            self.chk_fix_timestamps.pack(anchor="w", pady=(3, 1))

            quality_preset_frame = ctk.CTkFrame(video_frame, fg_color="transparent")
            quality_preset_frame.pack(fill="x", pady=(3, 1))
            quality_preset_frame.grid_columnconfigure(0, weight=3)
            quality_preset_frame.grid_columnconfigure(1, weight=2)
            quality_frame = ctk.CTkFrame(quality_preset_frame, fg_color="transparent")
            quality_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
            preset_frame = ctk.CTkFrame(quality_preset_frame, fg_color="transparent")
            preset_frame.grid(row=0, column=1, sticky="nsew", padx=(8, 0))

            ctk.CTkLabel(
                quality_frame,
                text=_("Qualità di codifica (CRF):"),
                font=("Arial", 10, "bold"),
            ).pack(anchor="w", pady=(0, 1))
            self.sld_qualita = ctk.CTkSlider(
                quality_frame,
                from_=18,
                to=40,
                number_of_steps=22,
                command=self.aggiorna_label_crf,
            )
            self.sld_qualita.set(28)
            self.sld_qualita.pack(fill="x", pady=1)
            self.lbl_crf = ctk.CTkLabel(quality_frame, text="CRF: 28", text_color="cyan")
            self.lbl_crf.pack(anchor="w", pady=2)
            ctk.CTkLabel(
                preset_frame,
                text=_("Preset di encoding:"),
                font=("Arial", 10, "bold"),
            ).pack(anchor="w", pady=(0, 1))
            self.cmb_preset = ctk.CTkComboBox(
                preset_frame,
                values=["Fast", "Medium", "Slow"],
                state="readonly",
                width=130,
            )
            self.cmb_preset.set("Slow")
            self.cmb_preset.pack(fill="x", pady=1)

            ctk.CTkLabel(
                audio_frame,
                text=_("Codec audio (Copia = nessuna ricodifica):"),
                font=("Arial", 10, "bold"),
            ).pack(pady=(3, 1))
            self.cmb_audio_codec = ctk.CTkComboBox(
                audio_frame,
                values=[self._audio_codec_display_name(value) for value in AUDIO_CODEC_OPTIONS],
                state="readonly",
                command=lambda *_: self.on_audio_codec_change(),
            )
            self.cmb_audio_codec.set("AAC")
            self.cmb_audio_codec.pack(pady=1, fill="x")

            ctk.CTkLabel(audio_frame, text=_("Bitrate audio:"), font=("Arial", 10, "bold")).pack(pady=(3, 1))
            self.cmb_audio_bitrate = ctk.CTkComboBox(
                audio_frame,
                values=AUDIO_BITRATES,
                state="readonly",
            )
            self.cmb_audio_bitrate.set("160k")
            self.cmb_audio_bitrate.pack(pady=1, fill="x")

            ctk.CTkLabel(
                audio_frame,
                text=_("Lingue audio (vuoto = tutte):"),
                font=("Arial", 10, "bold"),
            ).pack(pady=(3, 1))
            self.in_audio_languages = ctk.CTkEntry(
                audio_frame,
                placeholder_text=_("es. ita,eng"),
            )
            self.in_audio_languages.pack(pady=1, fill="x")
            self.chk_include_untagged_audio = ctk.CTkCheckBox(
                audio_frame,
                text=_("Includi tracce senza lingua"),
                variable=self.include_untagged_audio,
            )
            self.chk_include_untagged_audio.pack(anchor="w", pady=(2, 4))

            ctk.CTkLabel(
                audio_frame,
                text=_("Modalità video:"),
                font=("Arial", 10, "bold"),
            ).pack(pady=(3, 1))
            self.cmb_rate_control = ctk.CTkComboBox(
                audio_frame,
                values=[_("Qualità (CRF)"), _("Bitrate medio")],
                state="readonly",
                command=self.on_rate_control_change,
            )
            self.cmb_rate_control.set(_("Qualità (CRF)"))
            self.cmb_rate_control.pack(pady=1, fill="x")

            ctk.CTkLabel(
                audio_frame,
                text=_("Bitrate video (Mbps o kbit/s, es. 850k):"),
                font=("Arial", 10, "bold"),
            ).pack(pady=(3, 1))
            self.cmb_video_bitrate = ctk.CTkComboBox(
                audio_frame,
                values=[
                    "0.5", "0.85", "1", "1.5", "2", "3", "4", "5",
                    "6", "8", "10", "12", "15", "20",
                ],
                variable=self.video_bitrate_var,
                state="disabled",
            )
            self.cmb_video_bitrate.pack(pady=1, fill="x")
            self.lbl_rate_control_info = ctk.CTkLabel(
                audio_frame,
                text=_("In modalità CRF il bitrate è solo un riferimento."),
                text_color="gray",
                wraplength=250,
                justify="left",
            )
            self.lbl_rate_control_info.pack(anchor="w", pady=(1, 3))

            self.chk_subs = ctk.CTkCheckBox(
                audio_frame,
                text=_("Includi sottotitoli (formato originale in MKV)"),
                variable=self.includi_sottotitoli,
            )
            self.chk_subs.pack(anchor="w", pady=(6, 3))

            extra_args_frame = ctk.CTkFrame(frame, fg_color="transparent")
            extra_args_frame.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
            ctk.CTkLabel(
                extra_args_frame,
                text=_("Opzioni FFmpeg aggiuntive:"),
                font=("Arial", 10, "bold"),
            ).pack(anchor="w", pady=(0, 1))
            self.in_extra_ffmpeg_args = ctk.CTkEntry(
                extra_args_frame,
                placeholder_text=_('es. -movflags +faststart'),
            )
            self.in_extra_ffmpeg_args.pack(fill="x", pady=(1, 4))

        self.add_folder_section("Codec & qualità", builder, row, column, columnspan)

    def crea_sezione_calcolatore(self, row, column, columnspan, parent=None):
        def builder(frame):
            ctk.CTkLabel(
                frame,
                text=_("Durata filmato (minuti):"),
                font=("Arial", 10, "bold"),
            ).pack(anchor="w", pady=(3, 1))
            self.in_duration_minutes = ctk.CTkEntry(
                frame,
                placeholder_text=_("es. 90"),
            )
            self.in_duration_minutes.pack(fill="x", pady=2)

            ctk.CTkLabel(
                frame,
                text=_("Bitrate video per il calcolo (Mbps o kbit/s, es. 850k):"),
                font=("Arial", 10, "bold"),
            ).pack(anchor="w", pady=(5, 1))
            self.in_calc_video_bitrate = ctk.CTkEntry(
                frame,
                textvariable=self.video_bitrate_var,
            )
            self.in_calc_video_bitrate.pack(fill="x", pady=2)

            ctk.CTkLabel(
                frame,
                text=_("Quantità tracce (bitrate da impostazioni)"),
                font=("Arial", 10, "bold"),
            ).pack(anchor="w", pady=(5, 1))

            self.in_audio_track_count = ctk.CTkEntry(
                frame,
                placeholder_text="0",
            )
            self.in_audio_track_count.insert(0, "0")
            self.in_audio_track_count.pack(fill="x", pady=(5, 2))
            ctk.CTkButton(
                frame,
                text=_("Calcola dimensione"),
                command=self.calcola_dimensione_video,
            ).pack(fill="x", pady=(4, 2))
            self.lbl_estimated_size = ctk.CTkLabel(
                frame,
                text=_("Stima teorica: overhead del contenitore escluso."),
                text_color="gray",
                wraplength=300,
                justify="left",
            )
            self.lbl_estimated_size.pack(anchor="w", pady=(2, 3))

        self.add_folder_section(
            "Calcolatore dimensione",
            builder,
            row,
            column,
            columnspan,
            parent=parent,
        )

    def crea_sezione_esecuzione(self, row, column, columnspan):
        self.execution_frame.grid_rowconfigure(0, weight=1)
        self.execution_frame.grid_columnconfigure(0, weight=1)
        layout = ctk.CTkFrame(self.execution_frame, fg_color="transparent")
        layout.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)
        layout.grid_rowconfigure(0, weight=1)
        layout.grid_columnconfigure(0, weight=1)
        layout.grid_columnconfigure(1, weight=2)

        left_panel = ctk.CTkFrame(layout, fg_color="transparent")
        left_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self.crea_sezione_cartelle(left_panel)
        preview_panel = ctk.CTkFrame(left_panel, fg_color="#101010", corner_radius=12)
        preview_panel.pack(fill="both", expand=True, padx=4, pady=(2, 8))
        ctk.CTkLabel(preview_panel, text=_("Anteprima"), font=("Arial", 12, "bold")).pack(anchor="w", padx=10, pady=(10, 4))
        self.preview_image_frame = ctk.CTkFrame(
            preview_panel,
            width=230,
            height=130,
            fg_color="transparent",
        )
        self.preview_image_frame.pack(expand=True, padx=10, pady=(0, 10))
        self.preview_image_frame.pack_propagate(False)
        self.preview_label = ctk.CTkLabel(
            self.preview_image_frame,
            text=_("Seleziona un file in coda"),
            width=230,
            height=130,
            corner_radius=10,
            fg_color="#181d2a",
            text_color="gray",
            anchor="center",
        )
        self.preview_label.pack(fill="both", expand=True)
        self.preview_label.bind("<Configure>", self._resize_preview)

        queue_panel = ctk.CTkFrame(layout, fg_color="#101010", corner_radius=12)
        queue_panel.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        queue_panel.grid_rowconfigure(5, weight=1)
        queue_panel.grid_columnconfigure(0, weight=1)
        queue_header = ctk.CTkFrame(queue_panel, fg_color="transparent")
        queue_header.grid(row=0, column=0, sticky="ew", padx=10, pady=(8, 4))
        ctk.CTkLabel(queue_header, text=_("Coda di lavorazione"), font=("Arial", 13, "bold")).pack(side="left")
        self.lbl_queue_count = ctk.CTkLabel(
            queue_header,
            text=ngettext("{count} file", "{count} files", 0),
            text_color="gray",
        )
        self.lbl_queue_count.pack(side="right")
        queue_actions = ctk.CTkFrame(queue_panel, fg_color="transparent")
        queue_actions.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 4))
        self.btn_rimuovi_coda = ctk.CTkButton(
            queue_actions,
            text=_("Rimuovi selezionato"),
            width=150,
            command=self.rimuovi_file_coda,
        )
        self.btn_rimuovi_coda.pack(side="left", padx=(0, 4))
        self.btn_svuota_coda = ctk.CTkButton(
            queue_actions,
            text=_("Svuota"),
            width=80,
            fg_color="#5a3030",
            hover_color="#743b3b",
            command=self.svuota_coda,
        )
        self.btn_svuota_coda.pack(side="left", padx=4)
        queue_template_controls = ctk.CTkFrame(
            queue_panel,
            fg_color="transparent",
        )
        queue_template_controls.grid(
            row=2,
            column=0,
            sticky="ew",
            padx=8,
            pady=(0, 4),
        )
        queue_template_controls.grid_columnconfigure(0, weight=1)
        self.cmb_queue_template = ctk.CTkComboBox(
            queue_template_controls,
            values=[
                self._template_display_name(name)
                for name in self._template_names()
            ],
            state="readonly",
        )
        self.cmb_queue_template.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.cmb_queue_template.set(
            self._template_display_name(self._first_template_name())
        )
        self.btn_assign_queue_template = ctk.CTkButton(
            queue_template_controls,
            text=_("Applica a tutta la coda"),
            width=190,
            command=self.assign_template_to_queue,
        )
        self.btn_assign_queue_template.grid(row=0, column=1, padx=(4, 0))
        self.barra_progresso = ctk.CTkProgressBar(queue_panel)
        self.barra_progresso.set(0)
        self.barra_progresso.grid(row=3, column=0, sticky="ew", padx=12, pady=(2, 0))
        self.lbl_stato = ctk.CTkLabel(queue_panel, text=_("Pronto"), text_color="gray", anchor="w")
        self.lbl_stato.grid(row=4, column=0, sticky="ew", padx=12, pady=(0, 4))
        self.file_list_frame = ctk.CTkScrollableFrame(queue_panel, fg_color="#171717")
        self.file_list_frame.grid(row=5, column=0, sticky="nsew", padx=8, pady=(2, 8))

        log_panel = ctk.CTkFrame(self.execution_frame, fg_color="transparent")
        log_panel.grid(row=1, column=0, sticky="ew", padx=4, pady=(0, 4))
        log_panel.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(log_panel, text=_("Registro FFmpeg"), font=("Arial", 10, "bold"), text_color="gray").grid(
            row=0, column=0, sticky="w", padx=4
        )
        self.txt_log = ctk.CTkTextbox(
            log_panel,
            height=48,
            font=("Courier New", 9),
            fg_color="#101010",
            text_color="#00FF00",
        )
        self.txt_log.grid(row=1, column=0, sticky="ew", padx=4, pady=3)
        self.txt_log.configure(state="disabled")
        self.btn_copia_log = ctk.CTkButton(
            log_panel,
            text=_("Copia log"),
            width=100,
            height=26,
            command=self.copia_log,
        )
        self.btn_copia_log.grid(row=2, column=0, sticky="e", padx=4, pady=(0, 4))
        self.aggiorna_lista_coda()
        if self.selected_queue_path in self.queue_records:
            self.mostra_preview_video(self.selected_queue_path)

    def reset_status_file_list(self, file_names):
        for path in file_names:
            current = self.file_status.get(path, {})
            if not current.get("state", "").startswith("Completato"):
                self.file_status[path] = {"percent": 0, "state": "In attesa"}
        self.after(0, self.build_file_status_rows)

    def update_file_status(self, file_name, percent, state):
        previous = self.file_status.get(file_name)
        self.file_status[file_name] = {"percent": percent, "state": state}
        if (
            previous is None
            or previous.get("state") != state
            or percent == 100
        ):
            self._save_conversion_queue()
        self.after(0, self.update_file_status_row, file_name, percent, state)

    def _save_conversion_queue(self):
        entries = []
        for path in self.queue_paths:
            record = self.queue_records.get(path)
            if record is None:
                continue
            status = self.file_status.get(
                path,
                {"percent": 0, "state": "In attesa"},
            )
            entries.append(
                {
                    "path": path,
                    "template_name": record["template_name"],
                    "template": record["template"],
                    "output_path": record.get("output_path"),
                    "percent": status["percent"],
                    "state": status["state"],
                }
            )
        try:
            save_conversion_queue(entries)
        except (OSError, TypeError, ValueError) as error:
            if not self.queue_save_error_shown:
                self.queue_save_error_shown = True
                self.after(
                    0,
                    messagebox.showerror,
                    _("Coda non salvata"),
                    _("Impossibile salvare la coda:\n{error}").format(error=error),
                )
        else:
            self.queue_save_error_shown = False

    def build_file_status_rows(self):
        for child in self.file_list_frame.winfo_children():
            child.destroy()
        self.file_rows = {}

        if not self.queue_paths:
            ctk.CTkLabel(
                self.file_list_frame,
                text=_("Aggiungi una cartella o uno o piu file"),
                text_color="gray",
            ).pack(pady=18)

        for path in self.queue_paths:
            details = self.file_status.get(path, {"percent": 0, "state": "In attesa"})
            row = ctk.CTkFrame(
                self.file_list_frame,
                fg_color="#202942" if path == self.selected_queue_path else "transparent",
            )
            row.pack(fill="x", padx=4, pady=5)
            row.grid_columnconfigure(0, weight=1)

            file_label = ctk.CTkLabel(
                row,
                text=os.path.basename(path),
                anchor="w",
                justify="left",
                wraplength=240,
            )
            file_label.grid(row=0, column=0, sticky="ew", padx=(2, 8))
            file_label.bind("<Button-1>", lambda _event, selected_path=path: self.seleziona_file_coda(selected_path))

            record = self.queue_records.get(path, {})
            template_label = ctk.CTkLabel(
                row,
                text=_("Template: {name}").format(
                    name=self._template_display_name(
                        record.get("template_name", self._first_template_name())
                    )
                ),
                anchor="w",
                text_color="gray",
            )
            template_label.grid(row=1, column=0, sticky="ew", padx=(2, 8))

            status_label = ctk.CTkLabel(
                row,
                text=f"{details['percent']:3d}%  {_(details['state'])}",
                width=110,
                anchor="e",
            )
            status_label.grid(row=0, column=1, sticky="e", padx=2)

            progress_bar = ctk.CTkProgressBar(
                row,
                height=8,
                progress_color="#2fa866",
                fg_color="#343a40",
                corner_radius=4,
            )
            progress_bar.set(details["percent"] / 100)
            progress_bar.grid(row=2, column=0, columnspan=2, sticky="ew", padx=2, pady=(4, 0))

            self.file_rows[path] = (status_label, progress_bar, template_label)

    def update_file_status_row(self, file_path, percent, state):
        widgets = self.file_rows.get(file_path)
        if widgets is None:
            return

        status_label, progress_bar = widgets[:2]
        status_label.configure(text=f"{percent:3d}%  {_(state)}")
        progress_bar.set(percent / 100)

    def aggiorna_lista_coda(self):
        self.lbl_queue_count.configure(
            text=ngettext("{count} file", "{count} files", len(self.queue_paths))
        )
        self.build_file_status_rows()

    def _schedule_background_poll(self):
        if not self.background_poll_scheduled:
            self.background_poll_scheduled = True
            self.after(100, self._poll_background_results)

    def _poll_background_results(self):
        self.background_poll_scheduled = False
        while True:
            try:
                result = self.background_results.get_nowait()
            except Empty:
                break

            if result[0] == "folder_scan_complete":
                self._finish_folder_scan(*result[1:])
            elif result[0] == "folder_scan_progress":
                self._update_folder_scan_progress(*result[1:])
            elif result[0] == "preview_complete":
                self._finish_preview(*result[1:])

        if self.folder_scan_active or self.preview_tasks:
            self._schedule_background_poll()

    def _scan_folder_worker(self, directory):
        def report_progress(processed, total):
            self.background_results.put(
                ("folder_scan_progress", directory, processed, total)
            )

        try:
            files = find_supported_video_files(directory, report_progress)
        except OSError as error:
            self.background_results.put(("folder_scan_complete", directory, [], str(error)))
        else:
            self.background_results.put(("folder_scan_complete", directory, files, None))

    def _update_folder_scan_progress(self, directory, processed, total):
        if not self.folder_scan_determinate:
            self.barra_indicizzazione.stop()
            self.barra_indicizzazione.configure(mode="determinate")
            self.folder_scan_determinate = True

        percent = int(processed * 100 / total)
        self.barra_indicizzazione.set(percent / 100)
        self.lbl_cartella.configure(
            text=_("Indicizzazione di {folder}: {percent}% ({processed}/{total})").format(
                folder=os.path.basename(directory),
                percent=percent,
                processed=processed,
                total=total,
            ),
            text_color="cyan",
        )

    def _finish_folder_scan(self, directory, files, error):
        self.folder_scan_active = False
        self.barra_indicizzazione.stop()
        self.barra_indicizzazione.pack_forget()
        self.folder_scan_determinate = False
        self.set_queue_editing_enabled(True)
        self.btn_avvia.configure(state="normal")

        if error is not None:
            self.lbl_cartella.configure(
                text=_("Errore durante l'indicizzazione di {folder}").format(
                    folder=os.path.basename(directory)
                ),
                text_color="red",
            )
            messagebox.showerror(
                _("Errore durante l'indicizzazione"),
                _("Impossibile leggere la cartella selezionata:\n{error}").format(error=error),
            )
            return

        added = sum(self.aggiungi_file_coda(file_path, refresh=False) for file_path in files)
        if added:
            self.aggiorna_lista_coda()
            self._save_conversion_queue()
        skipped = len(files) - added
        self.lbl_cartella.configure(
            text=_("{folder}: {added} aggiunti, {skipped} gia in coda").format(
                folder=os.path.basename(directory),
                added=added,
                skipped=skipped,
            ),
            text_color="white",
        )
        if not files:
            messagebox.showinfo(
                _("Cartella vuota"),
                _("Non ho trovato video supportati nella cartella selezionata."),
            )

    def aggiungi_file_coda(self, file_path, refresh=True):
        normalized_path = os.path.abspath(file_path)
        normalized_key = os.path.normcase(normalized_path)
        if any(os.path.normcase(path) == normalized_key for path in self.queue_paths):
            return False

        self.queue_paths.append(normalized_path)
        template_name = self._template_key(self.cmb_template.get())
        self.queue_records[normalized_path] = {
            "template_name": template_name,
            "template": self._current_template_data(),
            "output_path": None,
        }
        self.file_status[normalized_path] = {"percent": 0, "state": "In attesa"}
        if self.selected_queue_path is None:
            self.selected_queue_path = normalized_path
            self.mostra_preview_video(normalized_path)
        if refresh:
            self.aggiorna_lista_coda()
            self._save_conversion_queue()
        return True

    def seleziona_file_coda(self, file_path):
        self.selected_queue_path = file_path
        self.mostra_preview_video(file_path)
        self.build_file_status_rows()

    def assign_template_to_queue(self):
        template_name = self._template_key(self.cmb_queue_template.get())
        if not self.queue_paths or template_name not in TEMPLATE_PRESETS:
            return

        template = dict(TEMPLATE_PRESETS[template_name])
        changed_any = False
        for path in self.queue_paths:
            record = self.queue_records[path]
            changed = (
                record["template_name"] != template_name
                or record["template"] != template
            )
            if not changed:
                continue

            self.queue_records[path] = {
                "template_name": template_name,
                "template": dict(template),
                "output_path": None,
            }
            status = self.file_status.get(path, {})
            if status.get("state", "").startswith("Completato"):
                self.file_status[path] = {
                    "percent": 0,
                    "state": "In attesa",
                }
            changed_any = True

        if changed_any:
            self._save_conversion_queue()
            self.build_file_status_rows()

    def rimuovi_file_coda(self):
        if self.selected_queue_path not in self.queue_paths:
            return
        removed_path = self.selected_queue_path
        self.queue_paths.remove(removed_path)
        self.queue_records.pop(removed_path, None)
        self.file_status.pop(removed_path, None)
        self.selected_queue_path = self.queue_paths[0] if self.queue_paths else None
        if self.selected_queue_path:
            self.mostra_preview_video(self.selected_queue_path)
        else:
            self.mostra_messaggio_preview(_("Seleziona un file in coda"))
        self.aggiorna_lista_coda()
        self._save_conversion_queue()

    def svuota_coda(self):
        if self.active_process is not None:
            self.lbl_stato.configure(
                text=_("Attendi la fine o interrompi il file in corso prima di svuotare la coda"),
                text_color="orange",
            )
            return
        self.queue_paths.clear()
        self.queue_records.clear()
        self.file_status.clear()
        self.selected_queue_path = None
        self.mostra_messaggio_preview(_("Seleziona un file in coda"))
        self.barra_progresso.set(0)
        self.lbl_stato.configure(text=_("Pronto"), text_color="gray")
        self.lbl_cartella.configure(text=_("Coda vuota"), text_color="gray")
        self.aggiorna_lista_coda()
        self._save_conversion_queue()

    def set_queue_editing_enabled(self, enabled):
        state = "normal" if enabled else "disabled"
        for button in (
            self.btn_aggiungi_cartella,
            self.btn_aggiungi_file,
            self.btn_rimuovi_coda,
            self.btn_svuota_coda,
            self.btn_scegli_output,
            self.btn_auto_output,
            self.btn_assign_queue_template,
        ):
            button.configure(state=state)
        self.cmb_queue_template.configure(state="readonly" if enabled else "disabled")
        self.in_output_directory.configure(state=state)

    def on_audio_codec_change(self):
        codec = self._audio_codec_value(self.cmb_audio_codec.get())
        encoder = AUDIO_CODEC_OPTIONS[codec]
        bitrate_state = "disabled" if encoder in {"copy", "flac", "none"} else "readonly"
        self.cmb_audio_bitrate.configure(state=bitrate_state)
        audio_state = "disabled" if encoder == "none" else "normal"
        self.in_audio_languages.configure(state=audio_state)
        self.chk_include_untagged_audio.configure(state=audio_state)

    def set_hardware_encoder(self, encoder):
        if encoder not in {"software", "qsv", "nvenc", "amd"}:
            raise ValueError(f"Unsupported hardware encoder: {encoder}")
        if encoder != "software" and hasattr(self, "cmb_codec"):
            codec_label = self.cmb_codec.get()
            codec = next(
                (codec for codec in CODECS if codec.label == codec_label),
                None,
            )
            if codec is not None and not codec.qsv_supported:
                encoder = "software"
        self.hardware_encoder.set(encoder)
        self.use_qsv.set(encoder == "qsv")
        self.use_nvenc.set(encoder == "nvenc")
        self.use_amd.set(encoder == "amd")
        self.update_encoding_indicator(hardware_encoder=encoder)

    def update_encoding_indicator(self, codec_value=None, hardware_encoder=None):
        if not hasattr(self, "lbl_encoder_active"):
            return
        if codec_value is None:
            codec_value = "av1"
            if hasattr(self, "cmb_codec"):
                codec_label = self.cmb_codec.get()
                codec_value = next(
                    (codec.value for codec in CODECS if codec.label == codec_label),
                    codec_value,
                )
        if hardware_encoder is None:
            hardware_encoder = self.hardware_encoder.get()

        encoder_name = get_encoder_display_name(codec_value, hardware_encoder)
        if hardware_encoder == "software":
            indicator_text = f"🔴 SOFTWARE - {encoder_name}"
            indicator_color = "#e53935"
        else:
            indicator_text = f"🟢 HARDWARE - {encoder_name}"
            indicator_color = "#43a047"
        self.lbl_encoder_active.configure(
            text=indicator_text,
            text_color=indicator_color,
        )
        self.update_idletasks()

    def on_hardware_encoder_toggle(self, encoder):
        variables = {
            "qsv": self.use_qsv,
            "nvenc": self.use_nvenc,
            "amd": self.use_amd,
        }
        selected_encoder = encoder if variables[encoder].get() else "software"
        self.set_hardware_encoder(selected_encoder)

    def on_rate_control_change(self, selected_mode=None):
        if selected_mode is None:
            selected_mode = self.cmb_rate_control.get()
        bitrate_mode = selected_mode == _("Bitrate medio")
        self.cmb_video_bitrate.configure(state="normal" if bitrate_mode else "disabled")
        self.sld_qualita.configure(state="disabled" if bitrate_mode else "normal")
        self.lbl_crf.configure(text_color="gray" if bitrate_mode else "cyan")
        if bitrate_mode:
            self.lbl_rate_control_info.configure(
                text=_("Il bitrate scelto viene applicato al video."),
            )
        else:
            self.lbl_rate_control_info.configure(
                text=_("In modalità CRF il bitrate è solo un riferimento."),
            )

    def calcola_dimensione_video(self):
        try:
            duration_minutes = float(
                self.in_duration_minutes.get().strip().replace(",", ".")
            )
            video_bitrate_mbps = parse_video_bitrate_mbps(
                self.in_calc_video_bitrate.get()
            )
            audio_bitrate_kbps = float(
                self.cmb_audio_bitrate.get().lower().replace("k", "")
            )
            audio_track_count = int(self.in_audio_track_count.get().strip())
            estimated_size_mb = estimate_output_size_mb(
                duration_minutes,
                video_bitrate_mbps,
                audio_bitrate_kbps,
                audio_track_count,
            )
            estimated_audio_mb = estimate_audio_size_mb(
                duration_minutes,
                audio_bitrate_kbps,
                audio_track_count,
            )
        except ValueError:
            self.lbl_estimated_size.configure(
                text=_("Inserisci durata e bitrate validi e una quantità tracce da 0 in su."),
                text_color="red",
            )
            return

        self.lbl_estimated_size.configure(
            text=(
                _("~{size:.0f} MB ({gigabytes:.2f} GB), di cui {audio_size:.1f} MB per l'audio").format(
                    size=estimated_size_mb,
                    gigabytes=estimated_size_mb / 1000,
                    audio_size=estimated_audio_mb,
                )
            ),
            text_color="cyan",
        )

    def on_codec_change(self):
        if not hasattr(self, "cmb_codec"):
            return
        codec = next((c for c in CODECS if c.label == self.cmb_codec.get()), CODECS[0])
        self.sld_qualita.configure(from_=codec.min_crf, to=codec.max_crf)
        if self.sld_qualita.get() < codec.min_crf or self.sld_qualita.get() > codec.max_crf:
            self.sld_qualita.set(codec.default_crf)
        self.aggiorna_label_crf(self.sld_qualita.get())

        if not codec.qsv_supported:
            self.set_hardware_encoder("software")
            for checkbox in (self.chk_qsv, self.chk_nvenc, self.chk_amd):
                checkbox.configure(state="disabled")
        else:
            for checkbox in (self.chk_qsv, self.chk_nvenc, self.chk_amd):
                checkbox.configure(state="normal")
        self.update_encoding_indicator(codec.value)

    def applica_template_selezionato(self):
        nome = self._template_key(self.cmb_template.get())
        self.apply_template(nome)

    def salva_preset_corrente(self):
        nome = self.txt_nome_preset.get().strip()
        if not nome:
            messagebox.showerror(_("Errore"), _("Inserisci un nome per salvare il preset."))
            return

        TEMPLATE_PRESETS[nome] = self._current_template_data()
        save_templates(TEMPLATE_PRESETS)
        self.refresh_template_list()
        self.cmb_template.set(nome)
        self.txt_nome_preset.delete(0, tk.END)
        messagebox.showinfo(_("Preset salvato"), _("Preset '{name}' salvato correttamente.").format(name=nome))

    def elimina_preset_corrente(self):
        nome = self._template_key(self.cmb_template.get())
        if nome in self._standard_template_names():
            messagebox.showinfo(_("Info"), _("I preset standard non possono essere eliminati."))
            return

        del TEMPLATE_PRESETS[nome]
        save_templates(TEMPLATE_PRESETS)
        self.refresh_template_list()

    def apply_template(self, template_name):
        template_name = self._template_key(template_name)
        template = TEMPLATE_PRESETS.get(template_name, TEMPLATE_PRESETS[self._first_template_name()])
        codec_value = normalize_codec_value(str(template["codec"]))
        codec = next((c for c in CODECS if c.value == codec_value), CODECS[0])

        self.cmb_codec.set(codec.label)
        self.cmb_output.set(str(template["output"]))
        self.cmb_resolution.set(
            self._resolution_display_name(str(template.get("resolution", "Originale")))
        )
        self.set_hardware_encoder(
            template.get(
                "hardware_encoder",
                "qsv" if bool(template.get("qsv", True)) else "software",
            )
        )
        audio_default = "AAC" if bool(template["audio"]) else "Nessuno"
        audio_codec = str(template.get("audio_codec", audio_default))
        self.cmb_audio_codec.set(self._audio_codec_display_name(audio_codec))
        self.cmb_audio_bitrate.set(str(template.get("audio_bitrate", "160k")))
        self.in_audio_languages.delete(0, tk.END)
        self.in_audio_languages.insert(
            0,
            str(template.get("audio_languages", "")),
        )
        self.include_untagged_audio.set(
            bool(template.get("include_untagged_audio", True))
        )
        self.includi_sottotitoli.set(bool(template["subtitles"]))
        self.sld_qualita.set(int(template["crf"]))
        self.cmb_preset.set(normalize_preset(str(template["preset"])).title())
        rate_control = str(template.get("rate_control", "quality"))
        self.cmb_rate_control.set(
            _("Bitrate medio") if rate_control == "bitrate" else _("Qualità (CRF)")
        )
        self.cmb_video_bitrate.set(str(template.get("video_bitrate", "5")))
        self.output_10bit.set(bool(template.get("ten_bit", False)))
        self.video_copy.set(bool(template.get("video_copy", False)))
        self.fix_timestamps.set(bool(template.get("fix_timestamps", False)))
        self.in_extra_ffmpeg_args.delete(0, tk.END)
        self.in_extra_ffmpeg_args.insert(
            0,
            str(template.get("extra_ffmpeg_args", "")),
        )
        self.on_video_copy_change()
        self.on_fix_timestamps_change()
        self.on_codec_change()
        self.on_audio_codec_change()
        self.on_rate_control_change()

    def on_video_copy_change(self):
        state = "disabled" if self.video_copy.get() else "normal"
        self.chk_fix_timestamps.configure(state=state)

    def on_fix_timestamps_change(self):
        state = "disabled" if self.fix_timestamps.get() else "normal"
        self.chk_video_copy.configure(state=state)

    def aggiorna_label_crf(self, valore):
        self.lbl_crf.configure(text=f"CRF: {int(valore)}")

    def mostra_messaggio_preview(self, testo):
        self.preview_label.configure(image=self.empty_preview_image)
        self.preview_image = None
        self.preview_source_image = None
        self.preview_display_size = None
        self.preview_label.configure(
            text=testo,
            width=230,
            height=130,
            compound="center",
        )

    def mostra_preview_video(self, input_path: str):
        if not input_path or not os.path.exists(input_path):
            self.preview_request_id += 1
            self.mostra_messaggio_preview(_("Seleziona un file in coda"))
            return

        self.preview_request_id += 1
        request_id = self.preview_request_id
        preview_path = os.path.join(self.preview_dir, f"{request_id}_preview.png")
        self.preview_tasks.add(request_id)
        self.mostra_messaggio_preview(_("Caricamento anteprima..."))

        def create_preview():
            try:
                available = extract_first_frame(input_path, preview_path, width=960)
            except OSError:
                available = False
            self.background_results.put(
                ("preview_complete", request_id, input_path, preview_path, available)
            )

        threading.Thread(target=create_preview, daemon=True).start()
        self._schedule_background_poll()

    def _finish_preview(self, request_id, input_path, preview_path, available):
        self.preview_tasks.discard(request_id)
        if request_id != self.preview_request_id or input_path != self.selected_queue_path:
            return

        if available:
            try:
                with Image.open(preview_path) as source_image:
                    self.preview_source_image = source_image.copy()
                self.preview_display_size = None
                self._resize_preview()
                return
            except (OSError, tk.TclError, ValueError):
                pass

        self.mostra_messaggio_preview(_("Anteprima non disponibile"))

    def _resize_preview(self, event=None):
        if self.preview_source_image is None:
            return

        width = event.width if event is not None else self.preview_label.winfo_width()
        height = event.height if event is not None else self.preview_label.winfo_height()
        if width <= 1 or height <= 1:
            return

        scale = min(
            width / self.preview_source_image.width,
            height / self.preview_source_image.height,
        )
        display_size = (
            max(1, int(self.preview_source_image.width * scale)),
            max(1, int(self.preview_source_image.height * scale)),
        )
        if display_size == self.preview_display_size:
            return

        self.preview_display_size = display_size
        self.preview_image = ctk.CTkImage(
            light_image=self.preview_source_image,
            dark_image=self.preview_source_image,
            size=display_size,
        )
        self.preview_label.configure(
            text="",
            image=self.preview_image,
            compound="center",
        )

    def seleziona_cartella(self):
        if self.folder_scan_active:
            return
        directory = filedialog.askdirectory()
        if not directory:
            return

        self.cartella_input.set(directory)
        self.folder_scan_active = True
        self.folder_scan_determinate = False
        self.lbl_cartella.configure(
            text=_("Indicizzazione di {folder} in corso...").format(
                folder=os.path.basename(directory)
            ),
            text_color="cyan",
        )
        self.barra_indicizzazione.stop()
        self.barra_indicizzazione.configure(mode="indeterminate")
        self.barra_indicizzazione.set(0)
        self.barra_indicizzazione.pack(fill="x", padx=10, pady=(0, 8))
        self.barra_indicizzazione.start()
        self.set_queue_editing_enabled(False)
        self.btn_avvia.configure(state="disabled")
        threading.Thread(
            target=self._scan_folder_worker,
            args=(directory,),
            daemon=True,
        ).start()
        self._schedule_background_poll()

    def salva_destinazione_output(self):
        try:
            save_output_directory(self.output_directory_var.get().strip())
        except OSError as error:
            messagebox.showerror(
                _("Errore destinazione"),
                _("Impossibile salvare la cartella predefinita:\n{error}").format(error=error),
            )

    def scegli_destinazione_output(self):
        current_directory = self.output_directory_var.get().strip()
        initial_directory = (
            current_directory
            if os.path.isdir(current_directory)
            else os.path.expanduser("~")
        )
        directory = filedialog.askdirectory(
            title=_("Scegli la cartella di destinazione"),
            initialdir=initial_directory,
        )
        if directory:
            self.output_directory_var.set(os.path.abspath(directory))
            self.salva_destinazione_output()

    def ripristina_destinazione_output(self):
        self.output_directory_var.set("")
        self.salva_destinazione_output()

    def seleziona_file(self):
        file_path = filedialog.askopenfilename(
            filetypes=[
                (_("Video"), "*.mkv *.mp4 *.avi *.mov *.wmv"),
                (_("Tutti i file"), "*.*"),
            ]
        )
        if file_path:
            added = self.aggiungi_file_coda(file_path)
            self.lbl_cartella.configure(
                text=f"{os.path.basename(file_path)}" if added else _("File gia presente in coda"),
                text_color="white" if added else "gray",
            )

    def scrivi_nel_log(self, testo):
        self.txt_log.configure(state="normal")
        self.txt_log.insert(tk.END, testo)
        self.txt_log.see(tk.END)
        self.txt_log.configure(state="disabled")
        if self.log_file_path:
            try:
                with open(self.log_file_path, "a", encoding="utf-8") as log_file:
                    log_file.write(testo)
            except OSError:
                self.log_file_path = None
        self.update_idletasks()

    def pulisci_log(self):
        self.txt_log.configure(state="normal")
        self.txt_log.delete("1.0", tk.END)
        self.txt_log.configure(state="disabled")
        if self.log_file_path:
            try:
                with open(self.log_file_path, "w", encoding="utf-8"):
                    pass
            except OSError:
                self.log_file_path = None

    def copia_log(self):
        testo = self.txt_log.get("1.0", "end-1c")
        self.clipboard_clear()
        self.clipboard_append(testo)
        self.btn_copia_log.configure(text=_("Copiato"))
        self.after(1500, lambda: self.btn_copia_log.configure(text=_("Copia log")))

    def avvia_thread_conversione(self):
        t = threading.Thread(target=self.avvia_processo, daemon=True)
        t.start()

    def stop_encoding(self):
        self.stop_event.set()
        processo = self.active_process
        if processo is not None and processo.poll() is None:
            processo.terminate()
        self.btn_stop.configure(state="disabled")
        self.lbl_stato.configure(text=_("Arresto encoding in corso..."), text_color="orange")

    def _run_ffmpeg_with_progress(self, command, input_path, duration, index, total):
        processo = run_ffmpeg(command)
        self.active_process = processo
        if self.stop_event.is_set() and processo.poll() is None:
            processo.terminate()

        output_queue = Queue()
        end_of_output = object()

        def collect_stderr():
            for output_line in processo.stderr:
                output_queue.put(output_line)
            output_queue.put(end_of_output)

        reader = threading.Thread(target=collect_stderr, daemon=True)
        reader.start()
        last_progress_time = time.monotonic()
        last_frame = -1
        reader_finished = False
        stalled = False

        while not reader_finished or processo.poll() is None:
            try:
                riga = output_queue.get(timeout=0.5)
            except Empty:
                riga = None

            if riga is end_of_output:
                reader_finished = True
            elif riga is not None:
                if riga.startswith("out_time_ms="):
                    try:
                        output_time_us = int(riga.split("=", 1)[1])
                        if duration and output_time_us >= 0:
                            percentuale = min(
                                99,
                                int(output_time_us / 1_000_000 / duration * 100),
                            )
                            self.update_file_status(input_path, percentuale, "In corso")
                            self.barra_progresso.set((index + percentuale / 100) / total)
                    except ValueError:
                        pass
                elif riga.startswith("frame="):
                    try:
                        frame_corrente = int(riga.split("=", 1)[1])
                        if frame_corrente > last_frame:
                            last_frame = frame_corrente
                            last_progress_time = time.monotonic()
                    except ValueError:
                        pass
                self.scrivi_nel_log(riga)

            if (
                processo.poll() is None
                and not stalled
                and time.monotonic() - last_progress_time >= FFMPEG_STALL_TIMEOUT_SECONDS
            ):
                self.scrivi_nel_log(
                    f"\nNessun nuovo frame da {FFMPEG_STALL_TIMEOUT_SECONDS} secondi; termino FFmpeg.\n"
                )
                processo.kill()
                stalled = True

        processo.wait()
        reader.join(timeout=1)
        self.active_process = None
        return processo.returncode

    def avvia_processo(self):
        if not ffmpeg_available():
            messagebox.showerror(_("Errore"), _("FFmpeg non trovato nel PATH del sistema."))
            return

        queued_paths = list(self.queue_paths)
        if not queued_paths:
            messagebox.showerror(_("Coda vuota"), _("Aggiungi almeno un video alla coda prima di avviare."))
            return

        file_da_convertire = [
            path
            for path in queued_paths
            if not self.file_status.get(path, {}).get("state", "").startswith(
                "Completato"
            )
        ]
        if not file_da_convertire:
            messagebox.showinfo(
                _("Coda completata"),
                _("Non ci sono conversioni in attesa."),
            )
            return

        output_directory = self.output_directory_var.get().strip()
        if output_directory:
            output_directory = os.path.abspath(
                os.path.expandvars(os.path.expanduser(output_directory))
            )
            try:
                os.makedirs(output_directory, exist_ok=True)
            except OSError as error:
                messagebox.showerror(
                    _("Destinazione non valida"),
                    _("Impossibile creare la cartella di destinazione:\n{error}").format(error=error),
                )
                return
        self.salva_destinazione_output()

        self.reset_status_file_list(queued_paths)
        self.stop_event.clear()
        self.btn_avvia.configure(state="disabled", text=_("Conversione in corso..."))
        self.btn_stop.configure(state="normal")
        self.set_queue_editing_enabled(False)
        self.pulisci_log()
        totale = len(file_da_convertire)
        reserved_output_paths = set()

        for indice, input_path in enumerate(file_da_convertire):
            if self.stop_event.is_set():
                break
            template = self.queue_records[input_path]["template"]
            codec_value = normalize_codec_value(str(template.get("codec", "AV1")))
            output_ext = str(template.get("output", "mkv"))
            hardware_encoder = str(
                template.get(
                    "hardware_encoder",
                    "qsv" if bool(template.get("qsv", True)) else "software",
                )
            )
            if codec_value == "vp9":
                hardware_encoder = "software"
            video_copy = bool(template.get("video_copy", False))
            hardware_active = hardware_encoder != "software" and not video_copy
            ten_bit = bool(template.get("ten_bit", False))
            audio_codec = self._audio_codec_value(
                str(template.get("audio_codec", "AAC"))
            )
            audio_bitrate = str(template.get("audio_bitrate", "160k"))
            include_subtitles = bool(template.get("subtitles", True))
            fix_timestamps = bool(template.get("fix_timestamps", False))
            extra_ffmpeg_args = str(template.get("extra_ffmpeg_args", ""))
            rate_control = str(template.get("rate_control", "quality"))
            preset = str(template.get("preset", "slow"))
            resolution = str(template.get("resolution", "Originale"))
            try:
                if hardware_encoder not in {"software", "qsv", "nvenc", "amd"}:
                    raise ValueError(
                        _("Encoder hardware non valido nel template.")
                    )
                if ten_bit and not video_copy:
                    validate_ten_bit_support(codec_value, hardware_encoder)
                normalize_preset(preset)
                if resolution not in RESOLUTION_PRESETS:
                    raise ValueError(_("Risoluzione non valida nel template."))
                parse_ffmpeg_extra_args(extra_ffmpeg_args)
                if video_copy and fix_timestamps:
                    raise ValueError(
                        _("La copia video non può essere combinata con il riallineamento.")
                    )
                if (
                    fix_timestamps
                    and AUDIO_CODEC_OPTIONS[audio_codec] == "copy"
                ):
                    raise ValueError(
                        _(
                            "Per riallineare l'audio, seleziona un codec audio diverso "
                            "da 'Copia' oppure disattiva il riallineamento."
                        )
                    )
                if rate_control not in {"quality", "bitrate"}:
                    raise ValueError(_("Modalità bitrate non valida nel template."))
                video_bitrate_mbps = (
                    parse_video_bitrate_mbps(
                        str(template.get("video_bitrate", "5"))
                    )
                    if rate_control == "bitrate"
                    else 5
                )
                audio_languages = str(template.get("audio_languages", "")).strip()
                selected_audio_languages = parse_audio_languages(audio_languages)
                audio_stream_indexes = None
                if (
                    AUDIO_CODEC_OPTIONS[audio_codec] != "none"
                    and selected_audio_languages
                ):
                    audio_stream_indexes = get_audio_stream_indexes(
                        input_path,
                        audio_languages,
                        bool(template.get("include_untagged_audio", True)),
                    )
            except (KeyError, OSError, ValueError) as error:
                self.update_file_status(input_path, 0, "Errore")
                self.btn_avvia.configure(state="normal", text=_("Avvia conversione"))
                self.btn_stop.configure(state="disabled")
                self.set_queue_editing_enabled(True)
                messagebox.showerror(
                    _("Impostazioni non valide"),
                    _("Impossibile elaborare {file}:\n{error}").format(
                        file=os.path.basename(input_path),
                        error=error,
                    ),
                )
                return

            video_bitrate = format_video_bitrate_ffmpeg(video_bitrate_mbps)
            self.update_encoding_indicator(codec_value, hardware_encoder)
            file = os.path.basename(input_path)
            nome_base = os.path.splitext(file)[0]
            output_path = self.queue_records[input_path].get("output_path")
            if output_path is None and output_directory:
                output_path = get_unique_output_path(
                    output_directory,
                    nome_base,
                    output_ext,
                    reserved_output_paths,
                )
                reserved_output_paths.add(os.path.normcase(os.path.abspath(output_path)))
            elif output_path is None:
                cartella_output = os.path.join(os.path.dirname(input_path), "Convertiti")
                os.makedirs(cartella_output, exist_ok=True)
                output_path = os.path.join(cartella_output, f"{nome_base}.{output_ext}")
            self.queue_records[input_path]["output_path"] = output_path
            reserved_output_paths.add(
                os.path.normcase(os.path.abspath(output_path))
            )
            self._save_conversion_queue()
            durata_video = get_media_duration(input_path)

            self.update_file_status(input_path, 0, "In corso")
            self.lbl_stato.configure(
                text=_("Elaborazione {current} di {total}: {file}").format(
                    current=indice + 1,
                    total=totale,
                    file=file,
                ),
                text_color="yellow",
            )
            self.barra_progresso.set(indice / totale)
            self.after(0, self.mostra_preview_video, input_path)
            self.scrivi_nel_log(_("\n===== AVVIO: {file} =====\n").format(file=file))

            command_options = {
                "input_path": input_path,
                "output_path": output_path,
                "codec_value": codec_value,
                "crf": int(template.get("crf", 28)),
                "preset": preset,
                "audio_codec": audio_codec,
                "audio_bitrate": audio_bitrate,
                "include_subtitles": include_subtitles,
                "resolution": resolution,
                "audio_stream_indexes": audio_stream_indexes,
                "rate_control": rate_control,
                "video_bitrate": video_bitrate,
                "hardware_encoder": hardware_encoder,
                "ten_bit": ten_bit,
                "video_copy": video_copy,
                "fix_timestamps": fix_timestamps,
                "extra_ffmpeg_args": extra_ffmpeg_args,
            }
            try:
                comando = build_ffmpeg_command(
                    use_qsv=hardware_encoder == "qsv",
                    **command_options,
                )
            except (KeyError, ValueError) as error:
                self.update_file_status(input_path, 0, "Errore")
                self.btn_avvia.configure(state="normal", text=_("Avvia conversione"))
                self.btn_stop.configure(state="disabled")
                self.set_queue_editing_enabled(True)
                messagebox.showerror(
                    _("Impostazioni non valide"),
                    _("Impossibile elaborare {file}:\n{error}").format(
                        file=file,
                        error=error,
                    ),
                )
                return
            self.scrivi_nel_log(
                "FFmpeg command: " + subprocess.list2cmdline(comando) + "\n"
            )
            returncode = self._run_ffmpeg_with_progress(
                comando, input_path, durata_video, indice, totale
            )

            if self.stop_event.is_set():
                self.update_file_status(input_path, 0, "Interrotto")
                self.lbl_stato.configure(text=_("Encoding interrotto"), text_color="orange")
                self.btn_avvia.configure(state="normal", text=_("Avvia conversione"))
                self.btn_stop.configure(state="disabled")
                self.set_queue_editing_enabled(True)
                return

            conversion_failed = (
                returncode != 0
                or not os.path.exists(output_path)
                or os.path.getsize(output_path) == 0
            )
            used_software_fallback = False
            if conversion_failed and hardware_active:
                self.update_encoding_indicator(codec_value, "software")
                self.lbl_stato.configure(
                    text="Hardware encoder failed. Switching to software encoder.",
                    text_color="orange",
                )
                self.update_idletasks()
                self.scrivi_nel_log(
                    "Hardware encoder failed. Switching to software encoder.\n"
                )
                fallback_options = dict(command_options)
                fallback_options["hardware_encoder"] = "software"
                comando = build_ffmpeg_command(use_qsv=False, **fallback_options)
                self.scrivi_nel_log(
                    "FFmpeg command: " + subprocess.list2cmdline(comando) + "\n"
                )
                returncode = self._run_ffmpeg_with_progress(
                    comando, input_path, durata_video, indice, totale
                )
                used_software_fallback = True
                conversion_failed = (
                    returncode != 0
                    or not os.path.exists(output_path)
                    or os.path.getsize(output_path) == 0
                )

            if self.stop_event.is_set():
                self.update_file_status(input_path, 0, "Interrotto")
                self.lbl_stato.configure(text=_("Encoding interrotto"), text_color="orange")
                self.btn_avvia.configure(state="normal", text=_("Avvia conversione"))
                self.btn_stop.configure(state="disabled")
                self.set_queue_editing_enabled(True)
                return

            if conversion_failed:
                self.update_file_status(input_path, 0, "Errore")
                self.btn_avvia.configure(state="normal", text=_("Avvia conversione"))
                self.btn_stop.configure(state="disabled")
                self.set_queue_editing_enabled(True)
                self.lbl_stato.configure(text=_("Errore durante la conversione"), text_color="red")
                messagebox.showerror(
                    _("Errore FFmpeg"),
                    _("FFmpeg ha fallito su:\n{file}").format(file=file),
                )
                return

            completion_status = (
                "Completato (software)" if used_software_fallback else "Completato"
            )
            self.update_file_status(input_path, 100, completion_status)
            if used_software_fallback:
                self.scrivi_nel_log(_("✓ File completato con encoder software.\n"))
            else:
                self.scrivi_nel_log(_("✓ File completato con successo!\n"))

        self.barra_progresso.set(1.0)
        self.lbl_stato.configure(text=_("Tutti i file sono stati convertiti con successo!"), text_color="green")
        self.btn_avvia.configure(state="normal", text=_("Avvia conversione"))
        self.btn_stop.configure(state="disabled")
        self.set_queue_editing_enabled(True)
        if output_directory:
            completion_message = _("Conversione completata in:\n{directory}").format(
                directory=output_directory
            )
        else:
            output_directories = {
                os.path.join(os.path.dirname(path), "Convertiti") for path in file_da_convertire
            }
            if len(output_directories) == 1:
                completion_message = _("Conversione completata in:\n{directory}").format(
                    directory=next(iter(output_directories))
                )
            else:
                completion_message = (
                    _("Conversione completata. I file sono nelle cartelle Convertiti "
                      "accanto ai rispettivi originali.")
                )
        messagebox.showinfo(_("Successo"), completion_message)


def main():
    ctk.set_appearance_mode("System")
    ctk.set_default_color_theme("blue")
    app = VideoConverterApp()
    app.mainloop()


if __name__ == "__main__":
    main()
