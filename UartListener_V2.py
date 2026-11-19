#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
UART Listener V3 - Professional UART monitoring tool
Optimized for EXE/binary compilation with PyInstaller (Windows + Linux)
"""

import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import threading
import queue
import time
import serial
import serial.tools.list_ports
import sys
import os
import json
import shutil
import subprocess
import webbrowser
import re
from pathlib import Path

# Windows-only sound module (optional)
try:
    import winsound  # type: ignore
except ImportError:
    winsound = None

# -----------------------------
# Configuration & Constants
# -----------------------------
IS_WINDOWS = os.name == "nt" or sys.platform.startswith("win")
IS_LINUX = sys.platform.startswith("linux")

# Крос-платформний аналог Windows SystemButtonFace (на Linux такого кольору немає)
UI_LIGHT_BG = "#f0f0f0"

LINE_ENDINGS = {
    "None": b"",
    "LF (\\n)": b"\n",
    "CR (\\r)": b"\r",
    "CRLF (\\r\\n)": b"\r\n",
}

# Valid baud rates (common values)
VALID_BAUD_RATES = [300, 600, 1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200, 230400, 460800, 921600]


def get_app_base_path() -> Path:
    """Base directory of the app (script or frozen binary)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).parent


def get_resource_search_paths() -> list[Path]:
    """Paths where bundled resources (icons, etc.) may live."""
    paths: list[Path] = []
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        paths.append(Path(sys._MEIPASS))
    paths.append(get_app_base_path())
    return paths


# Settings file path (works with EXE / frozen binary)
def get_settings_path():
    """Get path to settings file, works both in development and frozen builds"""
    return get_app_base_path() / "uart_listener_settings.json"


def get_icon_path():
    """
    Get path to icon file (.ico preferred on Windows, .png preferred on Linux).
    Works both in development and frozen builds.
    """
    names = (
        ("uart_listener_icon.png", "uart_listener_icon.ico")
        if IS_LINUX
        else ("uart_listener_icon.ico", "uart_listener_icon.png")
    )
    for base in get_resource_search_paths():
        for name in names:
            icon_path = base / name
            if icon_path.exists():
                return str(icon_path)
    return None


def apply_window_icon(window: tk.Misc) -> None:
    """Set window icon in a cross-platform way."""
    icon_path = get_icon_path()
    if not icon_path:
        return
    try:
        if icon_path.lower().endswith(".ico"):
            window.iconbitmap(icon_path)
            return
    except Exception:
        pass
    try:
        # PNG (and some other formats) via PhotoImage — preferred on Linux
        img = tk.PhotoImage(file=icon_path)
        window.iconphoto(True, img)
        # Keep reference so GC does not drop the image
        setattr(window, "_app_icon_image", img)
    except Exception:
        pass


def play_alarm_beeps() -> None:
    """Play short alarm sequence (Windows Beep / Linux terminal bell fallback)."""
    if IS_WINDOWS and winsound is not None:
        try:
            for freq, ms in ((1400, 120), (1000, 120), (1400, 120)):
                winsound.Beep(freq, ms)
                time.sleep(0.03)
            return
        except Exception:
            try:
                winsound.MessageBeep(winsound.MB_ICONHAND)
                return
            except Exception:
                pass

    # Linux / other: best-effort system sounds, then ASCII bell
    sound_candidates = [
        "/usr/share/sounds/freedesktop/stereo/dialog-error.oga",
        "/usr/share/sounds/freedesktop/stereo/bell.oga",
        "/usr/share/sounds/gnome/default/alerts/bark.ogg",
    ]
    player = shutil.which("paplay") or shutil.which("aplay") or shutil.which("ffplay")
    if player:
        for snd in sound_candidates:
            if not os.path.isfile(snd):
                continue
            try:
                cmd = [player, snd]
                if Path(player).name == "ffplay":
                    cmd = [player, "-nodisp", "-autoexit", "-loglevel", "quiet", snd]
                subprocess.run(
                    cmd,
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=2,
                )
                return
            except Exception:
                continue

    for _ in range(3):
        try:
            sys.stdout.write("\a")
            sys.stdout.flush()
        except Exception:
            pass
        time.sleep(0.15)

# -----------------------------
# Helper Functions
# -----------------------------
def list_com_ports():
    """List all available COM ports with descriptions"""
    try:
        ports_info = []
        for p in serial.tools.list_ports.comports():
            device = p.device
            # Формуємо опис: COM3 - Arduino Uno (USB Serial Port)
            description_parts = []
            if p.description:
                description_parts.append(p.description)
            if p.manufacturer:
                description_parts.append(f"({p.manufacturer})")
            
            if description_parts:
                display_text = f"{device} - {' '.join(description_parts)}"
            else:
                display_text = f"{device} - Unknown device"
            
            ports_info.append((device, display_text))
        return ports_info
    except Exception:
        return []

def validate_baud_rate(baud_str: str) -> tuple[bool, int]:
    """Validate baud rate string, return (is_valid, baud_value)"""
    try:
        baud = int(baud_str.strip())
        if baud > 0 and baud <= 10000000:  # Reasonable upper limit
            return True, baud
        return False, 0
    except ValueError:
        return False, 0

def load_settings() -> dict:
    """Load settings from JSON file"""
    settings_path = get_settings_path()
    default_settings = {
        "port": "",
        "baud": "9600",
        "line_ending": "CRLF (\\r\\n)",
        "trigger_word": "BUTTON",
        "trigger_reply": "T",
        "error_word": "error",
        "firmware_path": "",
        "auto_apply": True,
        # Автоматично ставити RDP=0xBB (рівень 1) після успішної прошивки
        "auto_protect_bb": False,
        # Лічильник успішно прошитих плат (через STM32 програматор)
        "flash_count": 0,
        # Тема інтерфейсу: "light" або "dark"
        "theme": "light",
    }
    
    if settings_path.exists():
        try:
            with open(settings_path, 'r', encoding='utf-8') as f:
                loaded = json.load(f)
                # Merge with defaults to handle missing keys
                default_settings.update(loaded)
        except Exception:
            pass  # Use defaults on error
    
    return default_settings

def save_settings(settings: dict):
    """Save settings to JSON file"""
    settings_path = get_settings_path()
    try:
        with open(settings_path, 'w', encoding='utf-8') as f:
            json.dump(settings, f, indent=2, ensure_ascii=False)
    except Exception:
        pass  # Silently fail if can't save

# -----------------------------
# Serial Worker Thread
# -----------------------------
class SerialWorker:
    """Handles all serial communication in a separate thread"""
    
    def __init__(self, event_q: queue.Queue):
        self.event_q = event_q
        self.ser = None
        self.stop_evt = threading.Event()
        self.thread = None
        self._ser_lock = threading.Lock()

        # Runtime options (set by UI)
        self.trigger_word = "BUTTON"
        self.trigger_reply = "T"
        self.error_word = "error"
        self.case_sensitive = False  # For trigger matching

    def is_connected(self) -> bool:
        """Check if serial port is connected"""
        return self.ser is not None and self.ser.is_open

    def connect(self, port: str, baud: int):
        """Connect to serial port"""
        if self.is_connected():
            return

        self.stop_evt.clear()
        try:
            with self._ser_lock:
                self.ser = serial.Serial(
                    port=port,
                    baudrate=baud,
                    bytesize=serial.EIGHTBITS,
                    parity=serial.PARITY_NONE,
                    stopbits=serial.STOPBITS_ONE,
                    timeout=0.1,  # Non-blocking read
                    write_timeout=0.5,  # Не блокувати UI назавжди на write/flush
                )
                # Clear any pending data
                self.ser.reset_input_buffer()
                self.ser.reset_output_buffer()
        except serial.SerialException as e:
            self.event_q.put(("status", f"Connection failed: {e}"))
            self.event_q.put(("connected", False))
            return
        except Exception as e:
            self.event_q.put(("status", f"Unexpected error: {e}"))
            self.event_q.put(("connected", False))
            return

        self.thread = threading.Thread(target=self._rx_loop, daemon=True, name="SerialRX")
        self.thread.start()
        self.event_q.put(("status", f"✓ Connected to {port} @ {baud} baud"))
        self.event_q.put(("connected", True))

    def get_connection_info(self) -> tuple[str, int] | None:
        """Поточний port/baud, якщо UART відкритий."""
        with self._ser_lock:
            if self.ser and self.ser.is_open:
                try:
                    return (str(self.ser.port), int(self.ser.baudrate))
                except Exception:
                    return None
        return None

    def disconnect(self, join_timeout: float = 2.0, notify: bool = True):
        """Disconnect from serial port"""
        self.stop_evt.set()
        if self.thread and self.thread.is_alive() and threading.current_thread() is not self.thread:
            self.thread.join(timeout=max(0.0, float(join_timeout)))

        with self._ser_lock:
            if self.ser:
                try:
                    self.ser.close()
                except Exception:
                    pass
            self.ser = None
        self.thread = None
        if notify:
            self.event_q.put(("status", "Disconnected"))
            self.event_q.put(("connected", False))

    def _handle_link_lost(self, reason: str):
        """
        Перевести воркер у стан disconnect, якщо дескриптор COM став невалідним.
        Це прибирає ситуацію, коли UI вважає, що порт ще активний.
        """
        self.stop_evt.set()
        with self._ser_lock:
            if self.ser:
                try:
                    self.ser.close()
                except Exception:
                    pass
            self.ser = None
        self.event_q.put(("status", f"⚠ UART link lost: {reason}"))
        self.event_q.put(("connected", False))

    def send_bytes(self, data: bytes):
        """Send data to serial port"""
        if not self.is_connected():
            self.event_q.put(("status", "⚠ Not connected"))
            return False
        try:
            with self._ser_lock:
                if not self.ser or not self.ser.is_open:
                    self.event_q.put(("status", "⚠ Not connected"))
                    return False
                self.ser.write(data)
                # Без flush(): на Windows flush може зависати, коли MCU у reset / COM «ломається».
            return True
        except serial.SerialTimeoutException as e:
            self.event_q.put(("status", f"⚠ Send timeout: {e}"))
            return False
        except serial.SerialException as e:
            self.event_q.put(("status", f"⚠ Send failed: {e}"))
            self._handle_link_lost(str(e))
            return False
        except (PermissionError, OSError) as e:
            self.event_q.put(("status", f"⚠ Send failed: {e}"))
            self._handle_link_lost(str(e))
            return False
        except Exception as e:
            self.event_q.put(("status", f"⚠ Send error: {e}"))
            self._handle_link_lost(str(e))
            return False

    def _rx_loop(self):
        """Main receive loop running in separate thread"""
        buffer = bytearray()

        while not self.stop_evt.is_set():
            chunk = b""
            try:
                # Мінімальний час під lock: лише in_waiting + read.
                # Довгі зависання драйвера COM під час SWD-reset не повинні тримати UI.
                with self._ser_lock:
                    ser = self.ser
                    if ser and ser.is_open:
                        waiting = ser.in_waiting
                        if waiting > 0:
                            chunk = ser.read(min(256, waiting))
            except serial.SerialException as e:
                self.event_q.put(("status", f"⚠ Read error: {e}"))
                self._handle_link_lost(str(e))
                break
            except (PermissionError, OSError) as e:
                self.event_q.put(("status", f"⚠ Read error: {e}"))
                self._handle_link_lost(str(e))
                break
            except Exception as e:
                self.event_q.put(("status", f"⚠ Unexpected read error: {e}"))
                self._handle_link_lost(str(e))
                break

            if chunk:
                buffer.extend(chunk)

                # Process complete lines (ending with \n)
                while b"\n" in buffer:
                    line, _, rest = buffer.partition(b"\n")
                    buffer = bytearray(rest)
                    text = self._decode_line(line + b"\n")
                    self._handle_incoming_text(text)

                # Prevent buffer overflow - flush if too large
                if len(buffer) > 8192:
                    text = self._decode_line(bytes(buffer))
                    buffer.clear()
                    self._handle_incoming_text(text)

            time.sleep(0.01)  # Small delay to prevent CPU spinning

        # Flush remaining buffer on exit
        if buffer:
            text = self._decode_line(bytes(buffer))
            self._handle_incoming_text(text)

    def _decode_line(self, raw: bytes) -> str:
        """Decode bytes to string with error handling"""
        try:
            return raw.decode("utf-8", errors="replace")
        except Exception:
            # Fallback: show decimal representation
            dec_values = ', '.join(str(b) for b in raw)
            return f"[DEC: {dec_values}]"

    def _handle_incoming_text(self, text: str):
        """Process incoming text for triggers and errors"""
        # Push raw text to UI
        self.event_q.put(("rx", text))

        # Trigger reply detection - send reply for EACH occurrence
        if self.trigger_word:
            search_text = text if self.case_sensitive else text.lower()
            search_trigger = self.trigger_word if self.case_sensitive else self.trigger_word.lower()
            
            # Count occurrences and send reply for each one
            count = search_text.count(search_trigger)
            if count > 0:
                # Encode reply as UTF-8 bytes (no line ending - send only the text)
                reply = (self.trigger_reply or "").encode("utf-8", errors="ignore")
                if reply:
                    # Send reply for each occurrence with 100ms delay
                    for i in range(count):
                        # Wait 100ms before sending
                        time.sleep(0.1)
                        self.send_bytes(reply)

        # Error detection (case-insensitive)
        if self.error_word:
            if self.error_word.lower() in text.lower():
                self.event_q.put(("alarm", text))


# -----------------------------
# Settings Window
# -----------------------------
class SettingsWindow(tk.Toplevel):
    """Settings window for advanced configuration"""
    
    def __init__(self, parent, settings_dict, apply_callback):
        super().__init__(parent)
        self.parent = parent
        self.settings_dict = settings_dict
        self.apply_callback = apply_callback
        
        self.title("Налаштування")
        self.geometry("480x240")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()  # Modal window
        
        # Set window icon (inherit from parent, cross-platform)
        apply_window_icon(self)
        
        # Variables
        self.le_var = tk.StringVar(value=settings_dict.get("line_ending", "CRLF (\\r\\n)"))
        self.trigger_var = tk.StringVar(value=settings_dict.get("trigger_word", "BUTTON"))
        self.reply_var = tk.StringVar(value=settings_dict.get("trigger_reply", "T"))
        self.error_var = tk.StringVar(value=settings_dict.get("error_word", "error"))
        
        self._build_ui()
        
        # Center window
        self.update_idletasks()
        x = (self.winfo_screenwidth() // 2) - (self.winfo_width() // 2)
        y = (self.winfo_screenheight() // 2) - (self.winfo_height() // 2)
        self.geometry(f"+{x}+{y}")
    
    def _build_ui(self):
        """Build settings UI"""
        main_frame = ttk.Frame(self, padding=15)
        main_frame.pack(fill=tk.BOTH, expand=True)
        
        # Line ending
        ttk.Label(main_frame, text="Перенос рядка (при відправці):", font=("Arial", 9)).grid(row=0, column=0, sticky="w", pady=(0, 8))
        le_combo = ttk.Combobox(main_frame, textvariable=self.le_var, state="readonly",
                               values=list(LINE_ENDINGS.keys()), width=28, font=("Arial", 9))
        le_combo.grid(row=0, column=1, sticky="w", pady=(0, 8), padx=(12, 0))
        
        # Trigger word
        ttk.Label(main_frame, text="Тригер-слово:", font=("Arial", 9)).grid(row=1, column=0, sticky="w", pady=(0, 8))
        ttk.Entry(main_frame, textvariable=self.trigger_var, width=31, font=("Arial", 9)).grid(row=1, column=1, sticky="w", pady=(0, 8), padx=(12, 0))
        
        # Auto reply
        ttk.Label(main_frame, text="Автовідповідь:", font=("Arial", 9)).grid(row=2, column=0, sticky="w", pady=(0, 8))
        ttk.Entry(main_frame, textvariable=self.reply_var, width=31, font=("Arial", 9)).grid(row=2, column=1, sticky="w", pady=(0, 8), padx=(12, 0))
        
        # Error word
        ttk.Label(main_frame, text="Слово помилки:", font=("Arial", 9)).grid(row=3, column=0, sticky="w", pady=(0, 8))
        ttk.Entry(main_frame, textvariable=self.error_var, width=31, font=("Arial", 9)).grid(row=3, column=1, sticky="w", pady=(0, 10), padx=(12, 0))
        
        # Info label
        info_text = "При отриманні тригер-слова автоматично відправляється автовідповідь (без переносу рядка).\nСлово помилки викликає звукове сповіщення."
        ttk.Label(main_frame, text=info_text, font=("Arial", 8), foreground="gray", 
                 wraplength=420, justify="left").grid(row=4, column=0, columnspan=2, pady=(0, 12))
        
        # Buttons
        btn_frame = ttk.Frame(main_frame)
        btn_frame.grid(row=5, column=0, columnspan=2, pady=(10, 0))
        
        ttk.Button(btn_frame, text="💾 Зберегти", command=self._save_and_close).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="❌ Скасувати", command=self.destroy).pack(side=tk.LEFT, padx=5)
    
    def _save_and_close(self):
        """Save settings and close window"""
        self.settings_dict["line_ending"] = self.le_var.get()
        self.settings_dict["trigger_word"] = self.trigger_var.get().strip()
        self.settings_dict["trigger_reply"] = self.reply_var.get().strip()
        self.settings_dict["error_word"] = self.error_var.get().strip()
        
        # Update parent's variables
        if hasattr(self.parent, 'le_var'):
            self.parent.le_var.set(self.le_var.get())
            self.parent.trigger_var.set(self.trigger_var.get())
            self.parent.reply_var.set(self.reply_var.get())
            self.parent.error_var.set(self.error_var.get())
        
        # Apply settings to worker and save to file
        if self.apply_callback:
            self.apply_callback()
            self.parent._save_settings()
        
        self.destroy()


# -----------------------------
# Main Application
# -----------------------------
class App(tk.Tk):
    """Main Tkinter application window"""
    
    def __init__(self):
        super().__init__()
        self.title("UART Listener V3")
        # Визначаємо екран ДО побудови UI, щоб увімкнути compact-режим для 800x600
        self.update_idletasks()
        self._screen_w = max(640, int(self.winfo_screenwidth() or 800))
        self._screen_h = max(480, int(self.winfo_screenheight() or 600))
        self._compact_ui = self._screen_w <= 900 or self._screen_h <= 700
        self.minsize(min(640, self._screen_w), min(480, self._screen_h))

        # Set window icon (Windows .ico / Linux .png)
        apply_window_icon(self)

        # Load saved settings
        self.settings = load_settings()

        # Event queue for thread communication
        self.event_q = queue.Queue()
        self.worker = SerialWorker(self.event_q)
        
        # Apply loaded settings to worker immediately
        self.worker.trigger_word = self.settings.get("trigger_word", "BUTTON")
        self.worker.trigger_reply = self.settings.get("trigger_reply", "T")
        self.worker.error_word = self.settings.get("error_word", "error")

        # UI state
        self._flash_job = None
        self._flash_state = False
        self._flash_ticks_left = 0
        self._last_alarm_ts = 0.0
        self._alarm_cooldown_sec = 1.0
        self._alarm_banner_hide_job = None
        self._alt_reload_held = False
        # Стан обліку поточної плати (після прошивки):
        # "none"            -> немає активної плати для пост-перевірки
        # "counted_ok"      -> плату вже додано в лічильник (+1)
        # "failed_deducted" -> після помилки плату вже віднято (-1), повторно не віднімаємо
        self._board_count_state = "none"
        self._stats = {"rx_bytes": 0, "tx_bytes": 0, "errors": 0, "triggers": 0}
        self.port_mapping = {}  # Mapping display text -> device name
        self.settings_window = None  # Reference to settings window

        # STM32 programmer state
        self.stm32_cli_path = None
        self.prog_running = False
        self._erase_chain_active = False  # для послідовних кроків erase (RDP=0 → mass erase)
        self._reflash_chain_active = False  # для ланцюжка reflash (RDP=0 -> erase -> flash)
        # Якщо UART був відкритий перед програмуванням — запам'ятовуємо (port, baud) для авто-повернення
        self._uart_resume_info: tuple[str, int] | None = None
        self._flash_arm = False
        # Лічильник прошитих плат (STM32 через програматор)
        self.flash_count = int(self.settings.get("flash_count", 0) or 0)
        self.flash_count_var = tk.IntVar(value=self.flash_count)
        # Поточна тема інтерфейсу: "light" або "dark"
        self.theme = self.settings.get("theme", "light") or "light"
        
        # Settings variables (loaded from settings dict)
        self.le_var = tk.StringVar()
        self.trigger_var = tk.StringVar()
        self.reply_var = tk.StringVar()
        self.error_var = tk.StringVar()

        self._build_ui()
        self._fit_window_to_screen()
        # Try to locate STM32_Programmer_CLI (no blocking install here)
        self.stm32_cli_path = self._find_stm32_cli()
        self._load_ui_settings()
        self._refresh_ports()
        
        # Start event polling
        self.after(50, self._poll_events)

    def _fit_window_to_screen(self):
        """Підігнати стартовий розмір вікна під реальний екран (включно з 800x600)."""
        sw = getattr(self, "_screen_w", 800)
        sh = getattr(self, "_screen_h", 600)
        # Залишаємо місце під панель задач / декорації вікна
        margin_x = 8 if sw <= 900 else 40
        margin_y = 48 if sh <= 700 else 80
        w = max(640, min(1200, sw - margin_x))
        h = max(480, min(700, sh - margin_y))
        self.minsize(min(640, sw), min(480, sh))
        self.geometry(f"{w}x{h}+0+0")

    def _build_ui(self):
        """Build the user interface"""
        compact = bool(getattr(self, "_compact_ui", False))
        pad = 4 if compact else 10
        port_w = 18 if compact else 40
        theme_w = 10 if compact else 18

        # Top control panel - minimalistic
        top = ttk.Frame(self, padding=pad)
        top.pack(side=tk.TOP, fill=tk.X)

        # Connection controls (на вузьких екранах — у 2 ряди)
        ttk.Label(top, text="Port:", font=("Arial", 9)).grid(row=0, column=0, sticky="w")
        self.port_var = tk.StringVar(value="")
        self.port_combo = ttk.Combobox(top, textvariable=self.port_var, width=port_w, state="readonly")
        self.port_combo.grid(row=0, column=1, padx=4, sticky="we")

        # Без emoji: на Windows завантаження emoji-шрифтів сильно гальмує старт UI
        self.btn_refresh = ttk.Button(top, text="Upd", command=self._refresh_ports, width=4)
        self.btn_refresh.grid(row=0, column=2, padx=2)

        ttk.Label(top, text="Baud:", font=("Arial", 9)).grid(row=0, column=3, sticky="w", padx=(8, 0))
        self.baud_var = tk.StringVar(value="9600")
        self.baud_combo = ttk.Combobox(top, textvariable=self.baud_var, width=10, state="readonly",
                                       values=[str(b) for b in VALID_BAUD_RATES])
        self.baud_combo.grid(row=0, column=4, padx=4, sticky="w")

        self.btn_connect = ttk.Button(top, text="Connect", command=self._connect)
        self.btn_connect.grid(row=0, column=5, padx=(8, 4))

        self.btn_disconnect = ttk.Button(top, text="Disconnect", command=self._disconnect, state="disabled")
        self.btn_disconnect.grid(row=0, column=6, padx=4)

        ctrl_row = 1 if compact else 0
        ctrl_col = 0 if compact else 7
        self.btn_settings = ttk.Button(top, text="Cfg", command=self._open_settings, width=4)
        self.btn_settings.grid(row=ctrl_row, column=ctrl_col, padx=(0 if compact else 8, 0), pady=(4 if compact else 0, 0))

        # Вибір теми оформлення (випадаючий список)
        ttk.Label(top, text="Тема:", font=("Arial", 9)).grid(
            row=ctrl_row, column=ctrl_col + 1, sticky="e", padx=(8, 4), pady=(4 if compact else 0, 0)
        )
        self.theme_var = tk.StringVar()
        # mapping: внутрішній код -> текст у комбобоксі
        self._theme_options = {
            "light": "Світла",
            "dark": "Темна",
            "pink": "Рожева",
        }
        self.theme_combo = ttk.Combobox(
            top,
            textvariable=self.theme_var,
            state="readonly",
            width=theme_w,
            values=list(self._theme_options.values()),
        )
        self.theme_combo.grid(row=ctrl_row, column=ctrl_col + 2, sticky="w", padx=(0, 0), pady=(4 if compact else 0, 0))
        self.theme_combo.bind("<<ComboboxSelected>>", self._on_theme_changed)
        if compact:
            top.columnconfigure(1, weight=1)

        # Неблокуюча панель помилки (видима лише під час alarm)
        self.error_banner_var = tk.StringVar(value="")
        self.error_banner = tk.Label(
            self,
            textvariable=self.error_banner_var,
            anchor="w",
            justify="left",
            padx=8,
            pady=4,
            bg="#b00020",
            fg="white",
            font=("Arial", 9, "bold"),
        )

        # Middle: split area - left UART log, right STM32 programmer
        mid = ttk.Frame(self, padding=(pad, 0, pad, pad))
        self.mid_frame = mid
        mid.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        # На вузьких екранах — вертикальний split, щоб все вміщалось
        paned_orient = tk.VERTICAL if compact else tk.HORIZONTAL
        paned = ttk.Panedwindow(mid, orient=paned_orient)
        paned.pack(fill=tk.BOTH, expand=True)

        # Left/Top: UART log
        uart_frame = ttk.Frame(paned)
        paned.add(uart_frame, weight=2 if compact else 3)

        # Text widget with scrollbar
        text_frame = ttk.Frame(uart_frame)
        text_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.text = tk.Text(text_frame, wrap="word", font=("Consolas", 8 if compact else 9), bg="#f8f8f8", height=6 if compact else 1)
        self.text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # Зберігаємо скролбар як атрибут, щоб змінювати його кольори в _apply_theme
        # Використовуємо класичний tk.Scrollbar, бо він краще піддається фарбуванню.
        self.uart_scrollbar = tk.Scrollbar(
            text_frame,
            command=self.text.yview,
            orient=tk.VERTICAL,
        )
        self.uart_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.text.configure(yscrollcommand=self.uart_scrollbar.set)

        # Configure text tags for coloring
        self.text.tag_configure("rx", foreground="#000000")
        self.text.tag_configure("tx", foreground="#0066cc", font=("Consolas", 8 if compact else 9, "bold"))
        self.text.tag_configure("err", foreground="#cc0000", font=("Consolas", 8 if compact else 9, "bold"))
        self.text.tag_configure("status", foreground="#666666", font=("Consolas", 8))
        self.text.tag_configure("trigger", foreground="#009900", font=("Consolas", 8 if compact else 9, "bold"))

        # Right/Bottom: STM32 programmer panel
        prog_frame = ttk.Frame(paned)
        paned.add(prog_frame, weight=3 if compact else 2)
        self._build_programmer_ui(prog_frame)

        # Bottom: Send controls
        bottom = ttk.Frame(self, padding=pad)
        bottom.pack(side=tk.BOTTOM, fill=tk.X)

        ttk.Label(bottom, text="Send:", font=("Arial", 9)).pack(side=tk.LEFT)
        self.send_var = tk.StringVar(value="")
        self.send_entry = ttk.Entry(bottom, textvariable=self.send_var, font=("Consolas", 9))
        self.send_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=6)
        self.send_entry.bind("<Return>", lambda e: self._send_manual())
        self.send_entry.bind("<Control-Return>", lambda e: self._send_manual())

        self.btn_send = ttk.Button(bottom, text="Send", command=self._send_manual)
        self.btn_send.pack(side=tk.LEFT, padx=6)

        self.btn_clear = ttk.Button(bottom, text="Clear", command=self._clear_log)
        self.btn_clear.pack(side=tk.LEFT, padx=6)

        self.btn_reload_uart = ttk.Button(bottom, text="Reload", command=lambda: self._send_quick_uart("Reload"))
        self.btn_reload_uart.pack(side=tk.LEFT, padx=6)

        self.btn_safe_uart = ttk.Button(bottom, text="Safe", command=lambda: self._send_quick_uart("Safe"))
        self.btn_safe_uart.pack(side=tk.LEFT, padx=6)

        # Handle window close
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        # Керування пробілом:
        #  - класові биндинги кнопок не реагують на пробіл (щоб не дублювати їх дію)
        #  - глобальний хендлер прошиває STM32, якщо фокус не в полі вводу
        self.bind_class("Button", "<space>", lambda e: None)
        self.bind_class("TButton", "<space>", lambda e: None)
        self.bind_all("<space>", self._on_space_key)
        # Alt = швидкий Reflash (RDP=0 -> erase -> flash)
        self.bind_all("<KeyPress-Alt_L>", self._on_alt_reload_press)
        self.bind_all("<KeyPress-Alt_R>", self._on_alt_reload_press)
        self.bind_all("<KeyRelease-Alt_L>", self._on_alt_reload_release)
        self.bind_all("<KeyRelease-Alt_R>", self._on_alt_reload_release)

        # Ініціалізувати та застосувати тему після створення всіх віджетів
        self._sync_theme_ui()
        self._apply_theme()

    def _find_stm32_cli(self) -> str | None:
        """Try to find STM32_Programmer_CLI in common locations or PATH (Windows/Linux)."""
        # 1) Environment variable override
        env_path = os.environ.get("STM32_CLI_PATH")
        if env_path and os.path.isfile(env_path):
            return env_path

        # 2) Typical default installation paths
        home = Path.home()
        default_paths: list[str] = []
        if IS_WINDOWS:
            default_paths = [
                r"C:\Program Files\STMicroelectronics\STM32Cube\STM32CubeProgrammer\bin\STM32_Programmer_CLI.exe",
                r"C:\Program Files\STMicroelectronics\STM32CubeProgrammer\bin\STM32_Programmer_CLI.exe",
            ]
        else:
            default_paths = [
                "/usr/local/STMicroelectronics/STM32Cube/STM32CubeProgrammer/bin/STM32_Programmer_CLI",
                "/opt/st/stm32cubeprogrammer/bin/STM32_Programmer_CLI",
                str(home / "STMicroelectronics/STM32Cube/STM32CubeProgrammer/bin/STM32_Programmer_CLI"),
                str(home / "STM32CubeProgrammer/bin/STM32_Programmer_CLI"),
            ]
        for p in default_paths:
            if os.path.isfile(p):
                return p

        # 3) Search in PATH (with and without .exe)
        for name in ("STM32_Programmer_CLI", "STM32_Programmer_CLI.exe"):
            which_path = shutil.which(name)
            if which_path and os.path.isfile(which_path):
                return which_path

        return None

    def _ensure_stm32_cli(self) -> bool:
        """
        Ensure STM32_Programmer_CLI is available.
        On Windows: optionally quiet-install if installer is next to the app.
        On Linux: guide user to install STM32CubeProgrammer / set STM32_CLI_PATH.
        """
        if self.stm32_cli_path and os.path.isfile(self.stm32_cli_path):
            return True

        self.stm32_cli_path = self._find_stm32_cli()
        if self.stm32_cli_path:
            return True

        # 1) Windows only: quiet install if installer sits next to the app
        installer_path = None
        if IS_WINDOWS:
            try:
                base_path = get_app_base_path()
                candidate_names = [
                    "SetupSTM32CubeProgrammer.exe",
                    "STM32CubeProgrammer.exe",
                    "en.stm32cubeprg-win.exe",
                ]
                for name in candidate_names:
                    p = base_path / name
                    if p.is_file():
                        installer_path = p
                        break
            except Exception:
                installer_path = None

        if installer_path is not None:
            if messagebox.askyesno(
                "STM32CubeProgrammer не встановлено",
                "Не знайдено STM32_Programmer_CLI.exe,\n"
                f"але знайдено інсталятор:\n{installer_path}\n\n"
                "Виконати автоматичне (тихе) встановлення зараз?\n"
                "Можуть знадобитися права адміністратора.",
            ):
                try:
                    startupinfo = None
                    creationflags = 0
                    if IS_WINDOWS:
                        startupinfo = subprocess.STARTUPINFO()
                        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                        creationflags = subprocess.CREATE_NO_WINDOW
                    subprocess.run(
                        [str(installer_path), "/S"],
                        check=False,
                        startupinfo=startupinfo,
                        creationflags=creationflags,
                    )
                except Exception as e:
                    messagebox.showerror(
                        "Помилка встановлення STM32CubeProgrammer",
                        f"Не вдалося запустити інсталятор:\n{e}",
                    )
                self.stm32_cli_path = self._find_stm32_cli()
                if self.stm32_cli_path and os.path.isfile(self.stm32_cli_path):
                    return True
                messagebox.showerror(
                    "STM32CubeProgrammer",
                    "Інсталятор було виконано, але STM32_Programmer_CLI.exe все ще не знайдено.\n"
                    "Перевірте встановлення вручну.",
                )

        # 2) Download page hint (platform-aware text)
        cli_name = "STM32_Programmer_CLI.exe" if IS_WINDOWS else "STM32_Programmer_CLI"
        if IS_LINUX:
            msg = (
                f"Не знайдено {cli_name}.\n\n"
                "Встановіть STM32CubeProgrammer для Linux від STMicroelectronics,\n"
                "додайте CLI у PATH або задайте повний шлях у змінній STM32_CLI_PATH.\n\n"
                "Типові шляхи:\n"
                "  /usr/local/STMicroelectronics/STM32Cube/STM32CubeProgrammer/bin/STM32_Programmer_CLI\n"
                "  ~/STMicroelectronics/STM32Cube/STM32CubeProgrammer/bin/STM32_Programmer_CLI"
            )
        else:
            msg = (
                f"Не знайдено {cli_name}.\n\n"
                "Будь ласка, встановіть STM32CubeProgrammer від STMicroelectronics.\n"
                f"Після встановлення переконайтесь, що {cli_name} доступний у PATH,\n"
                "або задайте повний шлях у змінній оточення STM32_CLI_PATH.\n\n"
                "Порада: ви можете завантажити інсталятор у цю ж папку з програмою,\n"
                "і наступного разу він буде встановлений автоматично (тихо)."
            )
        if messagebox.askyesno(
            "STM32CubeProgrammer не встановлено",
            msg + "\n\nВідкрити сторінку завантаження у браузері (Yes/Так)?",
        ):
            try:
                webbrowser.open("https://www.st.com/en/development-tools/stm32cubeprog.html")
            except Exception:
                pass
        return False

    def _build_programmer_ui(self, parent: ttk.Frame):
        """Build right-side STM32 programmer UI"""
        compact = bool(getattr(self, "_compact_ui", False))
        pad = 4 if compact else 6

        # STM32 програматор — SN ST-Link, Оновити, Інтерфейс, Частота
        conn_frame = ttk.LabelFrame(parent, text="STM32 програматор", padding=pad)
        conn_frame.pack(side=tk.TOP, fill=tk.X, pady=(0, 4 if compact else 6))

        ttk.Label(conn_frame, text="ST-Link:", font=("Arial", 9)).grid(row=0, column=0, sticky="w", padx=(0, 4))
        self.prog_stlink_sn_var = tk.StringVar(value="— (авто)")
        self.prog_stlink_combo = ttk.Combobox(
            conn_frame,
            textvariable=self.prog_stlink_sn_var,
            state="readonly",
            width=14 if compact else 24,
        )
        self.prog_stlink_combo.grid(row=0, column=1, sticky="we", padx=(0, 4))
        # Значення для підключення: вибраний SN або index (заповнюється при оновленні)
        self._stlink_choice_to_conn = {"— (авто)": None}
        ttk.Button(conn_frame, text="Upd", command=self._refresh_stlink_serial, width=4 if compact else 10).grid(
            row=0, column=2, sticky="w", padx=(0, 6)
        )
        iface_row = 1 if compact else 0
        iface_col = 0 if compact else 3
        ttk.Label(conn_frame, text="Інтерфейс:", font=("Arial", 9)).grid(
            row=iface_row, column=iface_col, sticky="w", padx=(0, 4), pady=(4 if compact else 0, 0)
        )
        self.prog_iface_var = tk.StringVar(value="SWD")
        self.prog_iface_combo = ttk.Combobox(
            conn_frame,
            textvariable=self.prog_iface_var,
            state="readonly",
            values=["SWD", "UART"],
            width=6,
        )
        self.prog_iface_combo.grid(
            row=iface_row, column=iface_col + 1, sticky="w", padx=(0, 8), pady=(4 if compact else 0, 0)
        )
        self.prog_iface_combo.bind("<<ComboboxSelected>>", lambda e: self._update_prog_connection_label())
        ttk.Label(conn_frame, text="kHz:", font=("Arial", 9)).grid(
            row=iface_row, column=iface_col + 2, sticky="w", padx=(0, 4), pady=(4 if compact else 0, 0)
        )
        self.prog_freq_var = tk.StringVar(value="480")
        self.prog_freq_entry = ttk.Entry(conn_frame, textvariable=self.prog_freq_var, width=6)
        self.prog_freq_entry.grid(row=iface_row, column=iface_col + 3, sticky="w", pady=(4 if compact else 0, 0))
        conn_frame.columnconfigure(1, weight=1)

        # Змінна для підпису підключення (використовується в _update_prog_connection_label, не показується в UI)
        self.prog_conn_label_var = tk.StringVar(value="")

        # Firmware section
        fw_frame = ttk.LabelFrame(parent, text="Прошивка", padding=pad)
        fw_frame.pack(side=tk.TOP, fill=tk.X, pady=(0, 4 if compact else 6))

        ttk.Label(fw_frame, text="Файл:", font=("Arial", 9)).grid(row=0, column=0, sticky="w")
        self.fw_path_var = tk.StringVar(value="")
        self.fw_path_entry = ttk.Entry(fw_frame, textvariable=self.fw_path_var, width=20 if compact else 45)
        self.fw_path_entry.grid(row=0, column=1, sticky="we", padx=(4, 4))
        fw_frame.columnconfigure(1, weight=1)

        ttk.Button(fw_frame, text="Обрати...", command=self._choose_firmware).grid(row=0, column=2, sticky="w")

        # Захист прошивки
        prot_frame = ttk.LabelFrame(parent, text="Захист прошивки", padding=pad)
        prot_frame.pack(side=tk.TOP, fill=tk.X, pady=(0, 4 if compact else 6))

        self.protection_level_var = tk.StringVar(value="Рівень: —")
        ttk.Label(prot_frame, textvariable=self.protection_level_var, font=("Arial", 9, "bold")).grid(
            row=0, column=0, sticky="w", padx=(0, 6)
        )
        ttk.Label(prot_frame, text="RDP:", font=("Arial", 9)).grid(row=0, column=1, sticky="w", padx=(0, 4))
        self.rdp_level_var = tk.StringVar(value="0 (немає)")
        self.rdp_combo = ttk.Combobox(
            prot_frame,
            textvariable=self.rdp_level_var,
            state="readonly",
            values=["0 (немає)", "1 (захист читання)", "2 (повний, незворотний)"],
            width=14 if compact else 22,
        )
        self.rdp_combo.grid(row=0, column=2, sticky="w", padx=(0, 6))
        rdp_btn_row = 1 if compact else 0
        rdp_btn_col = 0 if compact else 3
        self.btn_read_info = ttk.Button(prot_frame, text="Зчитати", command=self._read_stm32_info)
        self.btn_read_info.grid(row=rdp_btn_row, column=rdp_btn_col, sticky="w", padx=(0, 6), pady=(4 if compact else 0, 0))
        self.btn_apply_rdp = ttk.Button(prot_frame, text="Застосувати", command=self._apply_rdp_protection)
        self.btn_apply_rdp.grid(row=rdp_btn_row, column=rdp_btn_col + 1, sticky="w", pady=(4 if compact else 0, 0))

        # Actions (прошивання) & статус
        action_frame = ttk.Frame(parent, padding=(0, 2, 0, 0))
        action_frame.pack(side=tk.TOP, fill=tk.X)

        self.btn_flash = ttk.Button(action_frame, text="Прошити STM32", command=self._flash_stm32)
        self.btn_flash.pack(side=tk.LEFT)

        self.auto_protect_bb_var = tk.BooleanVar(
            value=bool(self.settings.get("auto_protect_bb", False))
        )
        self.chk_auto_protect_bb = ttk.Checkbutton(
            action_frame,
            text="Захист BB після прошивки" if not compact else "BB після flash",
            variable=self.auto_protect_bb_var,
            command=self._on_auto_protect_bb_toggle,
        )
        self.chk_auto_protect_bb.pack(side=tk.LEFT, padx=(8, 0))

        self.prog_status_var = tk.StringVar(value="Готово.")
        ttk.Label(action_frame, textvariable=self.prog_status_var, font=("Arial", 8), foreground="gray").pack(
            side=tk.LEFT, padx=(8, 0)
        )

        # Лічильник кількості прошитих плат
        counter_frame = ttk.Frame(action_frame if not compact else parent)
        if compact:
            counter_frame.pack(side=tk.TOP, fill=tk.X, pady=(2, 0))
        else:
            counter_frame.pack(side=tk.RIGHT)
        ttk.Label(counter_frame, text="Прошито:", font=("Arial", 8)).pack(side=tk.LEFT, padx=(0, 4))
        self.flash_count_label = ttk.Label(counter_frame, textvariable=self.flash_count_var, font=("Arial", 8, "bold"))
        self.flash_count_label.pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(counter_frame, text="+", width=3, command=self._increment_flash_counter).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(counter_frame, text="-", width=3, command=self._decrement_flash_counter).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(counter_frame, text="Скинути", command=self._reset_flash_counter).pack(side=tk.LEFT)

        # Programmer log text box
        log_frame = ttk.Frame(parent, padding=0)
        log_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True, pady=(2, 0))

        self.prog_text = tk.Text(log_frame, wrap="word", font=("Consolas", 8), height=4 if compact else 10, bg="#f4f4ff")
        self.prog_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        # Вертикальний скролбар для логу програматора (також tk.Scrollbar для кращого контролю кольорів)
        self.prog_scrollbar = tk.Scrollbar(
            log_frame,
            command=self.prog_text.yview,
            orient=tk.VERTICAL,
        )
        self.prog_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.prog_text.configure(yscrollcommand=self.prog_scrollbar.set)

        # Кнопки Erase / Reflash під вікном логу
        danger_frame = ttk.Frame(parent, padding=(0, 2, 0, 0))
        danger_frame.pack(side=tk.TOP, fill=tk.X)
        self.btn_erase = ttk.Button(
            danger_frame,
            text="Erase" if compact else "Erase memory (RDP=0 + повне стирання)",
            command=self._erase_stm32_memory,
        )
        self.btn_erase.pack(side=tk.LEFT)
        self.btn_reflash = ttk.Button(
            danger_frame,
            text="Reflash" if compact else "Reflash (зняти захист -> erase -> прошити)",
            command=self._reflash_stm32_memory,
        )
        self.btn_reflash.pack(side=tk.LEFT, padx=(6, 0))

        self._update_prog_connection_label()

    def _update_prog_connection_label(self):
        """Update connection label using selected interface and UART settings."""
        iface = self.prog_iface_var.get()
        # Для UART беремо COM/baud прямо з лівої панелі
        if iface == "UART":
            port = ""
            baud = ""
            if hasattr(self, "port_var"):
                current_display = self.port_var.get()
                if current_display:
                    if hasattr(self, "port_mapping") and current_display in self.port_mapping:
                        port = self.port_mapping[current_display]
                    else:
                        port = current_display.split(" - ")[0].strip() if " - " in current_display else current_display
            if hasattr(self, "baud_var"):
                baud = self.baud_var.get()
            self.prog_conn_label_var.set(
                f"Підключення STM32: UART (COM/baud як у лівій панелі) — порт={port or 'не вибрано'}, baud={baud or 'не вибрано'}"
            )
        else:
            # SWD — без додаткових параметрів
            self.prog_conn_label_var.set("Підключення STM32: SWD (стандартні налаштування)")

    def _choose_firmware(self):
        """Open file dialog to choose firmware file."""
        file_path = filedialog.askopenfilename(
            title="Обрати файл прошивки",
            filetypes=[
                ("STM32 firmware", "*.bin *.hex *.srec *.elf"),
                ("Усі файли", "*.*"),
            ],
        )
        if file_path:
            self.fw_path_var.set(file_path)
            self._save_settings()

    def _refresh_stlink_serial(self):
        """Оновити список ST-Link (виклик -l у фоні), парсити серійники/індекси, показати вибір."""
        if not self._ensure_stm32_cli():
            return

        def worker():
            try:
                # На Windows ховаємо консольне вікно при виклику -l
                startupinfo = None
                creationflags = 0
                if os.name == "nt":
                    startupinfo = subprocess.STARTUPINFO()
                    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                    creationflags = subprocess.CREATE_NO_WINDOW
                # -l без аргументів або -l stlink (залежить від версії CLI)
                for cmd_args in [[self.stm32_cli_path, "-l"], [self.stm32_cli_path, "-l", "stlink"]]:
                    proc = subprocess.run(
                        cmd_args,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=15,
                        startupinfo=startupinfo,
                        creationflags=creationflags,
                    )
                    out = (proc.stdout or "") + (proc.stderr or "")
                    devices = self._parse_stlink_list_output(out)
                    if devices:
                        self.event_q.put(("stlink_list", devices))
                        return
                self.event_q.put(("stlink_list", []))
            except Exception as e:
                self.event_q.put(("stlink_list", []))
                self.event_q.put(("stlink_sn", f"помилка: {e}"))

        threading.Thread(target=worker, daemon=True, name="STLinkList").start()

    def _parse_stlink_list_output(self, out: str) -> list:
        """Парсити вивід STM32_Programmer_CLI -l: повернути [(display, conn_param), ...]."""
        lines = out.splitlines()
        serials = []
        indices = []
        # Кількість зондів: "Found N", "Number of ... N", "N ST-Link"
        count_from_text = None
        for line in lines:
            lower = line.lower()
            m = re.search(r"found\s+(\d+)|number\s+of.*?(\d+)|(\d+)\s*st-link|st-link\s*.*?(\d+)", lower)
            if m:
                n = next((int(g) for g in m.groups() if g is not None), None)
                if n is not None and n > 0:
                    count_from_text = n
                    break
        # Пошук серійників: після "serial", "Serial", "SN", "sn"
        for line in lines:
            lower = line.lower()
            if "serial" in lower or " sn " in lower or "sn=" in lower:
                rest = re.sub(r"^.*?(serial|sn)\s*[=:\s]+", "", line, flags=re.I).strip()
                match = re.search(r"([0-9a-fA-F]{6,})", rest)  # hex серійник
                if match:
                    serials.append(match.group(1))
                else:
                    match = re.search(r"(\d{8,})", rest)  # цифровий серійник
                    if match:
                        serials.append(match.group(1))
        # Пошук індексів: "Index 0", "index=0", "[0]", "ST-Link 0", "  [0] "
        for line in lines:
            lower = line.lower()
            if "index" in lower or "st-link" in lower or "stlink" in lower or re.match(r"^\s*\[\d+\]", line):
                for match in re.finditer(r"index\s*[=:]?\s*(\d+)|\[(\d+)\]|st-link\s*(\d+)", lower):
                    idx = next((g for g in match.groups() if g is not None), None)
                    if idx is not None:
                        i = int(idx)
                        if i not in indices:
                            indices.append(i)
        indices.sort()
        if not indices and count_from_text:
            indices = list(range(count_from_text))
        # Зібрати список пристроїв
        devices = []
        if serials:
            for sn in serials:
                display = f"SN {sn[:20]}{'…' if len(sn) > 20 else ''}"
                devices.append((display, f"sn={sn}"))
        if not devices and indices:
            for i in indices:
                devices.append((f"ST-Link {i}", f"index={i}"))
        return devices

    def _append_prog_log(self, text: str):
        """Append line to programmer log text box."""
        self.prog_text.insert(tk.END, text + "\n")
        self.prog_text.see(tk.END)

    def _pause_uart_for_programmer(self):
        """
        Тимчасово закрити pyserial на час STM32CubeProgrammer.
        Інакше під час SWD-reset COM може зависати, а для flash через UART
        порт має бути вільним для CLI.
        """
        if self._uart_resume_info is not None:
            return
        info = self.worker.get_connection_info()
        if not info:
            return
        self._uart_resume_info = info
        self._log(
            f"UART: тимчасово відключено на час програмування ({info[0]} @ {info[1]}).",
            tag="status",
        )
        # Короткий join — не тримати UI на 2 секунди, якщо RX-потік залип.
        self.worker.disconnect(join_timeout=0.35, notify=False)
        self.btn_connect.configure(state="disabled")
        self.btn_disconnect.configure(state="disabled")

    def _resume_uart_after_programmer(self):
        """Повернути UART після завершення ланцюжка програмування."""
        info = self._uart_resume_info
        self._uart_resume_info = None
        if not info:
            return
        port, baud = info
        self._log(f"UART: відновлення підключення ({port} @ {baud})...", tag="status")
        self.worker.connect(port, baud)

    def _run_programmer_cli(self, args: list[str], purpose: str, ignore_busy: bool = False):
        """Run STM32_Programmer_CLI in a background thread and stream logs.
        ignore_busy: дозволяє запускати внутрішні послідовні кроки (наприклад, erase step2),
        навіть якщо prog_running ще True.
        """
        if not self._ensure_stm32_cli():
            return

        if self.prog_running and not ignore_busy:
            messagebox.showwarning("Програматор зайнятий", "Операція програмування вже виконується.")
            return

        # Safe вже має бути надіслано ДО цього виклику (див. _flash_stm32).
        self._pause_uart_for_programmer()

        self.prog_running = True
        self.prog_status_var.set(f"{purpose}...")
        self.btn_flash.configure(state="disabled")
        self.btn_erase.configure(state="disabled")
        self.btn_reflash.configure(state="disabled")
        self.btn_read_info.configure(state="disabled")
        self.btn_apply_rdp.configure(state="disabled")
        if hasattr(self, "chk_auto_protect_bb"):
            self.chk_auto_protect_bb.configure(state="disabled")

        def worker():
            cmd = [self.stm32_cli_path] + args
            self.event_q.put(("prog_log", f"$ {' '.join(cmd)}"))
            # На Windows ховаємо консольні вікна STM32_Programmer_CLI
            startupinfo = None
            creationflags = 0
            if os.name == "nt":
                startupinfo = subprocess.STARTUPINFO()
                startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                creationflags = subprocess.CREATE_NO_WINDOW
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    startupinfo=startupinfo,
                    creationflags=creationflags,
                )
            except Exception as e:
                self.event_q.put(("prog_log", f"Помилка запуску STM32_Programmer_CLI: {e}"))
                self.event_q.put(("prog_done", (1, purpose)))
                return

            for line in proc.stdout:
                line = line.rstrip("\r\n")
                self.event_q.put(("prog_log", line))

                # Try to detect readout protection level in output
                lower = line.lower()
                detected_level = None
                # 1) Рядки з полем rdp та значенням 0xAA/0xBB/0xCC
                if "rdp" in lower and "0x" in lower:
                    idx = lower.find("0x")
                    if idx != -1 and idx + 4 <= len(line):
                        hex_val = lower[idx : idx + 4]  # у lower вже є 0x..
                        if hex_val == "0xaa":
                            detected_level = "0"
                        elif hex_val == "0xbb":
                            detected_level = "1"
                        elif hex_val == "0xcc":
                            detected_level = "2"
                # 2) Або рядки виду "RDP level: 1"
                if detected_level is None and "rdp level" in lower:
                    for lvl in ("0", "1", "2"):
                        if f"level {lvl}" in lower:
                            detected_level = lvl
                            break
                if detected_level is not None:
                    self.event_q.put(("prog_protection", detected_level))

            proc.wait()
            self.event_q.put(("prog_done", (proc.returncode, purpose)))

        threading.Thread(target=worker, daemon=True, name="STM32Programmer").start()

    def _build_cli_connection_args(self, under_reset: bool = False) -> list[str] | None:
        """Build -c ... arguments for STM32_Programmer_CLI based on UI.
        under_reset: для SWD додати mode=UR (підключення під reset — потрібно для mass erase при захисті RDP).
        """
        iface = self.prog_iface_var.get()
        if not iface:
            messagebox.showerror("Помилка", "Будь ласка, оберіть інтерфейс (SWD або UART).")
            return None

        if iface == "SWD":
            freq = (getattr(self, "prog_freq_var", None) and self.prog_freq_var.get().strip()) or "480"
            conn = ["-c", "port=SWD", f"freq={freq}"]
            # Якщо обрано конкретний ST-Link (SN або index)
            selected = getattr(self, "prog_stlink_sn_var", None) and self.prog_stlink_sn_var.get().strip()
            if selected and selected != "— (авто)":
                conn_param = getattr(self, "_stlink_choice_to_conn", {}).get(selected)
                if conn_param:
                    conn.append(conn_param)
            if under_reset:
                conn.extend(["mode=UR"])  # Under Reset — дозволяє mass erase навіть при RDP
        else:
            # UART: використовуємо COM/baud з основної (UART) панелі
            port = ""
            baud = ""
            if hasattr(self, "port_var"):
                current_display = self.port_var.get()
                if current_display:
                    if hasattr(self, "port_mapping") and current_display in self.port_mapping:
                        port = self.port_mapping[current_display]
                    else:
                        port = current_display.split(" - ")[0].strip() if " - " in current_display else current_display
            if hasattr(self, "baud_var"):
                baud = self.baud_var.get()
            if not port:
                messagebox.showerror("Помилка", "Для UART необхідно вибрати COM порт у лівій панелі.")
                return None
            if not baud:
                messagebox.showerror("Помилка", "Для UART необхідно вказати швидкість (baud) у лівій панелі.")
                return None
            conn = ["-c", f"port={port}", f"baud={baud}"]

        self._update_prog_connection_label()
        return conn

    def _read_stm32_info(self):
        """Read STM32 device info and protection levels using CLI."""
        conn_args = self._build_cli_connection_args()
        if not conn_args:
            return
        # Use option bytes display to get protection bits
        args = conn_args + ["-ob", "displ"]
        self._run_programmer_cli(args, purpose="Зчитування інформації STM32")

    def _apply_rdp_protection(self):
        """Apply selected RDP (read protection) level via option bytes."""
        conn_args = self._build_cli_connection_args()
        if not conn_args:
            return

        choice = self.rdp_level_var.get()
        # Для STM32 значення RDP зазвичай такі:
        # 0xAA — рівень 0 (без захисту)
        # 0xBB — рівень 1 (захист від читання/частково від запису)
        # 0xCC — рівень 2 (максимальний, практично незворотний)
        if "0 (" in choice or choice == "0":
            rdp_value = "0xAA"  # Level 0 — без захисту
        elif "1 (" in choice or choice == "1":
            rdp_value = "0xBB"  # Level 1 — захист читання
        elif "2 (" in choice or choice == "2":
            if not messagebox.askyesno(
                "Підтвердження RDP Level 2",
                "RDP Level 2 робить читання флешу незворотним на багатьох мікроконтролерах.\n"
                "Продовжити?",
                icon="warning",
            ):
                return
            rdp_value = "0xCC"  # Level 2 — максимальний захист
        else:
            messagebox.showerror("Помилка", "Оберіть рівень RDP (0, 1 або 2).")
            return

        args = conn_args + ["-ob", f"RDP={rdp_value}", "-ob", "displ", "-rst"]
        self._run_programmer_cli(args, purpose="Встановлення захисту RDP")

    def _on_auto_protect_bb_toggle(self):
        """Зберегти стан галочки авто-захисту BB."""
        try:
            self._save_settings()
        except Exception:
            pass

    def _start_auto_bb_after_flash(self) -> bool:
        """Запустити RDP=0xBB після успішної прошивки. True — крок стартував."""
        if not hasattr(self, "auto_protect_bb_var") or not self.auto_protect_bb_var.get():
            return False
        conn_args = self._build_cli_connection_args()
        if not conn_args:
            self._log(
                "AUTO-BB: галочка увімкнена, але не вдалося зібрати параметри підключення програматора.",
                tag="err",
            )
            return False
        args = conn_args + ["-ob", "RDP=0xBB", "-ob", "displ", "-rst"]
        self._run_programmer_cli(
            args,
            purpose="Авто захист BB після прошивки",
            ignore_busy=True,
        )
        return True

    def _flash_stm32(self):
        """Flash firmware to STM32 using CLI."""
        if self.prog_running or getattr(self, "_flash_arm", False):
            return

        fw_path = self.fw_path_var.get().strip()
        if not fw_path:
            messagebox.showerror("Помилка", "Будь ласка, оберіть файл прошивки.")
            return
        if not os.path.isfile(fw_path):
            messagebox.showerror("Помилка", f"Файл прошивки не знайдено:\n{fw_path}")
            return

        conn_args = self._build_cli_connection_args()
        if not conn_args:
            return

        # Старт нової сесії для поточної плати: попередній стан обліку скидаємо.
        # Це дозволяє зробити максимум +1 або -1 для однієї прошивки.
        self._board_count_state = "none"

        # Перед прошивкою надсилаємо Safe в UART (коротко), далі UART буде
        # тимчасово закритий у _run_programmer_cli, щоб не зависати на reset.
        self._flash_arm = True
        self._send_safe_before_flash()
        args = conn_args + ["-w", fw_path, "0x08000000", "-v", "-rst"]

        def _start_flash():
            self._flash_arm = False
            self._run_programmer_cli(args, purpose="Прошивання STM32")

        self.after(3, _start_flash)

    def _send_safe_before_flash(self):
        """Надіслати Safe у UART перед стартом прошивки (якщо UART підключений)."""
        if not self.worker.is_connected():
            self._log("TX skipped: UART not connected (Safe before flash)", tag="status")
            return

        msg = "Safe"
        le = LINE_ENDINGS.get(self.le_var.get(), b"\r\n")
        payload = msg.encode("utf-8", errors="ignore") + le
        if self.worker.send_bytes(payload):
            self._log(f"TX(auto): {msg!r} + {self.le_var.get()}", tag="tx")
            self._stats["tx_bytes"] += len(payload)
        else:
            self._log("TX failed: auto Safe before flash", tag="err")

    def _deduct_counter_once_after_post_flash_error(self):
        """Відняти 1 від лічильника лише один раз для поточної плати після прошивки."""
        if self._board_count_state != "counted_ok":
            return

        try:
            current = int(self.flash_count_var.get() or 0)
        except Exception:
            current = int(getattr(self, "flash_count", 0) or 0)

        if current > 0:
            current -= 1
            self.flash_count = current
            self.flash_count_var.set(current)
            try:
                self._save_settings()
            except Exception:
                pass

        self._board_count_state = "failed_deducted"
        self._log("POST-CHECK: зафіксовано помилку після прошивки, лічильник -1 (одноразово).", tag="status")

    def _reset_flash_counter(self):
        """Скинути лічильник прошитих плат до нуля."""
        if messagebox.askyesno(
            "Скинути лічильник",
            "Скинути лічильник прошитих плат до нуля?",
        ):
            prev = int(self.flash_count_var.get() or 0)
            self.flash_count = 0
            self.flash_count_var.set(0)
            try:
                self._save_settings()
            except Exception:
                pass
            self._log(f"COUNTER: скидання лічильника ({prev} -> 0).", tag="status")

    def _increment_flash_counter(self):
        """Ручне збільшення лічильника прошитих плат на 1."""
        try:
            current = int(self.flash_count_var.get() or 0)
        except Exception:
            current = int(getattr(self, "flash_count", 0) or 0)
        current += 1
        self.flash_count = current
        self.flash_count_var.set(current)
        try:
            self._save_settings()
        except Exception:
            pass
        self._log(f"COUNTER: плата додана вручну (+1). Поточне значення: {current}.", tag="status")

    def _decrement_flash_counter(self):
        """Ручне зменшення лічильника прошитих плат на 1 (не нижче 0)."""
        try:
            current = int(self.flash_count_var.get() or 0)
        except Exception:
            current = int(getattr(self, "flash_count", 0) or 0)
        if current <= 0:
            return
        current -= 1
        self.flash_count = current
        self.flash_count_var.set(current)
        try:
            self._save_settings()
        except Exception:
            pass
        self._log(f"COUNTER: плата віднята вручну (-1). Поточне значення: {current}.", tag="status")

    def _decrement_counter_after_erase(self):
        """Відняти 1 після успішного mass erase, якщо лічильник > 0."""
        try:
            current = int(self.flash_count_var.get() or 0)
        except Exception:
            current = getattr(self, "flash_count", 0)
        if current <= 0:
            return
        current -= 1
        self.flash_count = current
        self.flash_count_var.set(current)
        try:
            self._save_settings()
        except Exception:
            pass
        self._log(
            f"COUNTER: плата віднята після erase (-1). Поточне значення: {current}.",
            tag="status",
        )

    def _erase_stm32_memory(self):
        """Повністю очистити чип: спершу RDP=0 (0xAA), потім повний mass erase флешу."""
        if not messagebox.askyesno(
            "Erase memory",
            "Ця дія виконає два кроки:\n"
            "  • спробує зняти захист читання (RDP → 0, рівень 0);\n"
            "  • повністю стерє всю флеш-пам'ять мікроконтролера (mass erase).\n\n"
            "Операція незворотна: усі дані та прошивка будуть втрачені.\n\n"
            "Продовжити?",
            icon="warning",
        ):
            return
        # Крок 1: виставляємо RDP=0 (0xAA), без erase
        conn_args = self._build_cli_connection_args()
        if not conn_args:
            return
        self._erase_chain_active = True
        self._reflash_chain_active = False
        args_step1 = conn_args + ["-ob", "RDP=0xAA", "-ob", "displ"]
        self._run_programmer_cli(args_step1, purpose="Erase step1: RDP=0")

    def _reflash_stm32_memory(self):
        """Повний reflash: RDP=0, mass erase, потім запис нової прошивки."""
        fw_path = self.fw_path_var.get().strip()
        if not fw_path:
            messagebox.showerror("Помилка", "Будь ласка, оберіть файл прошивки.")
            return
        if not os.path.isfile(fw_path):
            messagebox.showerror("Помилка", f"Файл прошивки не знайдено:\n{fw_path}")
            return

        # Крок 1: RDP=0 (без підтвердження — одразу виконуємо)
        conn_args = self._build_cli_connection_args()
        if not conn_args:
            return
        self._erase_chain_active = True
        self._reflash_chain_active = True
        self._board_count_state = "none"
        args_step1 = conn_args + ["-ob", "RDP=0xAA", "-ob", "displ"]
        self._run_programmer_cli(args_step1, purpose="Erase step1: RDP=0")

    def _load_ui_settings(self):
        """Load saved settings into UI"""
        saved_port = self.settings.get("port", "")
        # Якщо збережений порт - це просто COM name, залишаємо як є
        # Після refresh він буде оновлений до повного опису
        self.port_var.set(saved_port)
        self.baud_var.set(self.settings.get("baud", "9600"))
        self.fw_path_var.set(self.settings.get("firmware_path", ""))
        if hasattr(self, "auto_protect_bb_var"):
            self.auto_protect_bb_var.set(bool(self.settings.get("auto_protect_bb", False)))
        
        # Load settings into variables
        self.le_var.set(self.settings.get("line_ending", "CRLF (\\r\\n)"))
        self.trigger_var.set(self.settings.get("trigger_word", "BUTTON"))
        self.reply_var.set(self.settings.get("trigger_reply", "T"))
        self.error_var.set(self.settings.get("error_word", "error"))
        
        # Apply settings to worker
        self._apply_settings()

    def _save_settings(self):
        """Save current UI settings to file"""
        # Зберігаємо тільки device name, не повний опис
        port_display = self.port_var.get()
        if hasattr(self, 'port_mapping') and port_display in self.port_mapping:
            port_to_save = self.port_mapping[port_display]
        else:
            # Fallback: витягуємо COM name
            port_to_save = port_display.split(" - ")[0].strip() if " - " in port_display else port_display
        
        self.settings.update({
            "port": port_to_save,
            "baud": self.baud_var.get(),
            "line_ending": self.le_var.get(),
            "trigger_word": self.trigger_var.get(),
            "trigger_reply": self.reply_var.get(),
            "error_word": self.error_var.get(),
            "firmware_path": self.fw_path_var.get().strip() if hasattr(self, "fw_path_var") else "",
            "auto_apply": self.settings.get("auto_apply", True),
            "auto_protect_bb": bool(self.auto_protect_bb_var.get()) if hasattr(self, "auto_protect_bb_var") else False,
            "flash_count": int(self.flash_count_var.get() if hasattr(self, "flash_count_var") else 0),
            "theme": getattr(self, "theme", "light"),
        })
        save_settings(self.settings)

    def _refresh_ports(self):
        """Refresh list of available COM ports"""
        ports_info = list_com_ports()
        if ports_info:
            # Створюємо mapping для збереження device name
            self.port_mapping = {display: device for device, display in ports_info}
            device_to_display = {device: display for device, display in ports_info}
            display_list = [display for _, display in ports_info]
            self.port_combo["values"] = display_list
            
            # Встановлюємо поточний порт або перший доступний
            current_display = self.port_var.get()
            if current_display and current_display in self.port_mapping:
                # Якщо поточний порт все ще доступний, залишаємо його
                pass
            else:
                # Спробуємо знайти порт за device name (якщо збережений як "COM3")
                current_device = current_display.split(" - ")[0].strip() if " - " in current_display else current_display
                if current_device and current_device in device_to_display:
                    self.port_var.set(device_to_display[current_device])
                elif display_list:
                    self.port_var.set(display_list[0])
                else:
                    self.port_var.set("")
        else:
            self.port_mapping = {}
            self.port_combo["values"] = []
            self.port_var.set("")

    def _apply_settings(self):
        """Apply settings to worker"""
        self.worker.trigger_word = self.trigger_var.get().strip()
        self.worker.trigger_reply = self.reply_var.get().strip()
        self.worker.error_word = self.error_var.get().strip()

    def _sync_theme_ui(self):
        """Синхронізувати значення комбобокса теми з поточним self.theme."""
        if not hasattr(self, "theme_combo"):
            return
        code = getattr(self, "theme", "light")
        display = self._theme_options.get(code, self._theme_options.get("light", "Світла тема"))
        self.theme_var.set(display)

    def _apply_theme(self):
        """Застосувати кольори для світлої/темної теми."""
        # Створюємо/беремо стиль ttk
        if not hasattr(self, "style"):
            self.style = ttk.Style(self)

        # Використовуємо один і той самий базовий стиль ("clam") для обох тем,
        # щоб геометрія/розмір кнопок не відрізнялися між світлим і темним режимом.
        try:
            self.style.theme_use("clam")
        except Exception:
            pass

        theme = getattr(self, "theme", "light")

        # Мапа тем:
        #  - light → класична світла
        #  - dark  → м'яка темна (синьо-сіра)
        #  - pink  → контрастна рожева

        if theme == "dark":
            # М'яка СВІТЛІША темна тема (аналог Opera / Discord)
            bg = "#111827"          # загальний фон вікна (темно-синьо-сірий, але не чорний)
            panel_bg = "#1F2933"    # панелі / рамки / верхні блоки (ще трохи світліші)
            log_bg = "#0F172A"      # фон UART логу
            prog_log_bg = "#0F172A" # фон логу програматора
            fg = "#F9FAFB"          # майже білий текст

            self.configure(bg=bg)
            # Базові стилі ttk
            self.style.configure("TFrame", background=panel_bg)
            self.style.configure("TLabel", background=panel_bg, foreground=fg)
            self.style.configure("TLabelframe", background=panel_bg, foreground=fg)
            self.style.configure("TLabelframe.Label", background=panel_bg, foreground=fg)
            self.style.configure("TButton", background=panel_bg, foreground=fg, padding=(8, 4))
            self.style.configure("TCombobox", fieldbackground=panel_bg, foreground=fg)
            self.style.configure("TEntry", fieldbackground=panel_bg, foreground=fg)
            # Карта кольорів для кнопок/комбобоксів у різних станах
            self.style.map(
                "TButton",
                background=[("active", "#3a3d41"), ("pressed", "#45494e")],
                foreground=[("disabled", "#777777")],
            )
            self.style.map(
                "TCombobox",
                fieldbackground=[("readonly", panel_bg)],
                foreground=[("readonly", fg)],
            )

            # Текстові вікна
            if hasattr(self, "text"):
                self.text.configure(bg=log_bg, fg=fg, insertbackground=fg)
                self.text.tag_configure("rx", foreground="#f0f0f0")
                self.text.tag_configure("tx", foreground="#4FC3F7", font=("Consolas", 9, "bold"))
                self.text.tag_configure("err", foreground="#FF6E6E", font=("Consolas", 9, "bold"))
                self.text.tag_configure("status", foreground="#B0BEC5", font=("Consolas", 8))
                self.text.tag_configure("trigger", foreground="#AED581", font=("Consolas", 9, "bold"))
            if hasattr(self, "prog_text"):
                self.prog_text.configure(bg=prog_log_bg, fg=fg, insertbackground=fg)

            # Кольори скролбарів у темній темі
            if hasattr(self, "uart_scrollbar"):
                try:
                    self.uart_scrollbar.configure(
                        bg=panel_bg,
                        troughcolor=bg,
                        activebackground=panel_bg,
                        highlightcolor=panel_bg,
                        relief=tk.FLAT,
                        bd=0,
                    )
                except Exception:
                    pass
            if hasattr(self, "prog_scrollbar"):
                try:
                    self.prog_scrollbar.configure(
                        bg=panel_bg,
                        troughcolor=bg,
                        activebackground=panel_bg,
                        highlightcolor=panel_bg,
                        relief=tk.FLAT,
                        bd=0,
                    )
                except Exception:
                    pass

        elif theme == "pink":
            # Контрастна рожева тема
            bg = "#2a001f"          # загальний фон вікна (темно-малиновий)
            panel_bg = "#4b0036"    # панелі / рамки / верхні блоки
            log_bg = "#1b0016"      # фон UART логу
            prog_log_bg = "#1b0016" # фон логу програматора
            fg = "#FFE4FF"          # світлий рожево-білий текст

            self.configure(bg=bg)
            # Базові стилі ttk
            self.style.configure("TFrame", background=panel_bg)
            self.style.configure("TLabel", background=panel_bg, foreground=fg)
            self.style.configure("TLabelframe", background=panel_bg, foreground=fg)
            self.style.configure("TLabelframe.Label", background=panel_bg, foreground=fg)
            self.style.configure("TButton", background=panel_bg, foreground=fg, padding=(8, 4))
            self.style.configure("TCombobox", fieldbackground=panel_bg, foreground=fg)
            self.style.configure("TEntry", fieldbackground=panel_bg, foreground=fg)
            # Карта кольорів для кнопок/комбобоксів у різних станах
            self.style.map(
                "TButton",
                background=[("active", "#3a3d41"), ("pressed", "#45494e")],
                foreground=[("disabled", "#777777")],
            )
            self.style.map(
                "TCombobox",
                fieldbackground=[("readonly", panel_bg)],
                foreground=[("readonly", fg)],
            )

            # Текстові вікна
            if hasattr(self, "text"):
                self.text.configure(bg=log_bg, fg=fg, insertbackground=fg)
                self.text.tag_configure("rx", foreground="#f0f0f0")
                self.text.tag_configure("tx", foreground="#4FC3F7", font=("Consolas", 9, "bold"))
                self.text.tag_configure("err", foreground="#FF6E6E", font=("Consolas", 9, "bold"))
                self.text.tag_configure("status", foreground="#B0BEC5", font=("Consolas", 8))
                self.text.tag_configure("trigger", foreground="#AED581", font=("Consolas", 9, "bold"))
            if hasattr(self, "prog_text"):
                self.prog_text.configure(bg=prog_log_bg, fg=fg, insertbackground=fg)

            # Кольори скролбарів у темній темі
            if hasattr(self, "uart_scrollbar"):
                try:
                    self.uart_scrollbar.configure(
                        bg=panel_bg,
                        troughcolor=bg,
                        activebackground=panel_bg,
                        highlightcolor=panel_bg,
                        relief=tk.FLAT,
                        bd=0,
                    )
                except Exception:
                    pass
            if hasattr(self, "prog_scrollbar"):
                try:
                    self.prog_scrollbar.configure(
                        bg=panel_bg,
                        troughcolor=bg,
                        activebackground=panel_bg,
                        highlightcolor=panel_bg,
                        relief=tk.FLAT,
                        bd=0,
                    )
                except Exception:
                    pass

        else:
            # Світла тема (значення за замовчуванням)
            bg = UI_LIGHT_BG
            fg = "#000000"
            panel_bg = UI_LIGHT_BG
            log_bg = "#f8f8f8"
            prog_log_bg = "#f4f4ff"

            self.configure(bg=bg)
            self.style.configure("TFrame", background=panel_bg, foreground=fg)
            self.style.configure("TLabel", background=panel_bg, foreground=fg)
            self.style.configure("TLabelframe", background=panel_bg, foreground=fg)
            self.style.configure("TLabelframe.Label", background=panel_bg, foreground=fg)
            self.style.configure("TButton", background=panel_bg, foreground=fg, padding=(8, 4))
            self.style.configure("TCombobox", fieldbackground="white", foreground=fg)
            self.style.configure("TEntry", fieldbackground="white", foreground=fg)
            # Перезаписати map для кнопок/комбобоксів (щоб не тягнути темні значення з dark-теми)
            self.style.map(
                "TButton",
                background=[("active", panel_bg), ("pressed", panel_bg)],
                foreground=[("disabled", "#777777")],
            )
            self.style.map(
                "TCombobox",
                fieldbackground=[("readonly", "white")],
                foreground=[("readonly", fg)],
            )
            if hasattr(self, "text"):
                self.text.configure(bg=log_bg, fg="#000000", insertbackground="#000000")
                # Повертаємо базові кольори тегів
                self.text.tag_configure("rx", foreground="#000000")
                self.text.tag_configure("tx", foreground="#0066cc", font=("Consolas", 9, "bold"))
                self.text.tag_configure("err", foreground="#cc0000", font=("Consolas", 9, "bold"))
                self.text.tag_configure("status", foreground="#666666", font=("Consolas", 8))
                self.text.tag_configure("trigger", foreground="#009900", font=("Consolas", 9, "bold"))
            if hasattr(self, "prog_text"):
                self.prog_text.configure(bg=prog_log_bg, fg="#000000", insertbackground="#000000")

            # Кольори скролбарів у світлій темі (повертаємо до світлих значень)
            if hasattr(self, "uart_scrollbar"):
                try:
                    self.uart_scrollbar.configure(
                        bg=panel_bg,
                        troughcolor=panel_bg,
                        activebackground=panel_bg,
                        highlightcolor=panel_bg,
                        relief=tk.FLAT,
                        bd=0,
                    )
                except Exception:
                    pass
            if hasattr(self, "prog_scrollbar"):
                try:
                    self.prog_scrollbar.configure(
                        bg=panel_bg,
                        troughcolor=panel_bg,
                        activebackground=panel_bg,
                        highlightcolor=panel_bg,
                        relief=tk.FLAT,
                        bd=0,
                    )
                except Exception:
                    pass

    def _on_theme_changed(self, event=None):
        """Обробити зміну теми з комбобокса."""
        if not hasattr(self, "_theme_options"):
            return
        display = self.theme_var.get().strip()
        code = None
        for k, v in self._theme_options.items():
            if v == display:
                code = k
                break
        if not code:
            return
        self.theme = code
        try:
            self._apply_theme()
            self._save_settings()
        except Exception:
            pass
    
    def _open_settings(self):
        """Open settings window"""
        if self.settings_window is not None and self.settings_window.winfo_exists():
            self.settings_window.lift()
            return
        
        # Оновлюємо settings dict з поточних значень перед відкриттям
        self.settings["line_ending"] = self.le_var.get()
        self.settings["trigger_word"] = self.trigger_var.get()
        self.settings["trigger_reply"] = self.reply_var.get()
        self.settings["error_word"] = self.error_var.get()
        
        self.settings_window = SettingsWindow(self, self.settings, self._apply_settings)

    def _connect(self):
        """Connect to selected COM port"""
        port_display = self.port_var.get().strip()
        if not port_display:
            messagebox.showerror("Error", "Please select a COM port.")
            return

        # Витягуємо реальний device name з mapping
        if hasattr(self, 'port_mapping') and port_display in self.port_mapping:
            port = self.port_mapping[port_display]
        else:
            # Fallback: якщо mapping відсутній, намагаємося витягти COM name
            # (на випадок якщо користувач ввів вручну)
            if port_display.startswith("COM"):
                # Спробуємо витягти COM3 з "COM3 - Description"
                port = port_display.split(" - ")[0].strip()
            else:
                port = port_display

        is_valid, baud = validate_baud_rate(self.baud_var.get())
        if not is_valid:
            messagebox.showerror("Error", f"Invalid baud rate: {self.baud_var.get()}\n"
                                         f"Please enter a valid number (e.g., 9600, 115200)")
            return

        # Apply current settings before connecting
        self._apply_settings()
        
        # Attempt connection
        self.worker.connect(port, baud)

    def _disconnect(self):
        """Disconnect from COM port"""
        self.worker.disconnect()

    def _send_manual(self):
        """Send manual message"""
        msg = self.send_var.get()
        if not msg:
            return

        if not self.worker.is_connected():
            messagebox.showwarning("Warning", "Not connected to COM port.")
            return

        le = LINE_ENDINGS.get(self.le_var.get(), b"\r\n")
        payload = msg.encode("utf-8", errors="ignore") + le
        if self.worker.send_bytes(payload):
            self._log(f"TX: {msg!r} + {self.le_var.get()}", tag="tx")
            self._stats["tx_bytes"] += len(payload)
            self.send_var.set("")

    def _send_reload_after_flash(self):
        """
        Через 100мс після успішної прошивки відправити в UART команду Reload.
        Відправляємо з поточним line ending (як у ручній відправці).
        """
        if not self.worker.is_connected():
            self._log("TX skipped: UART not connected (Reload)", tag="status")
            return
        msg = "Reload"
        le = LINE_ENDINGS.get(self.le_var.get(), b"\r\n")
        payload = msg.encode("utf-8", errors="ignore") + le
        if self.worker.send_bytes(payload):
            self._log(f"TX(auto): {msg!r} + {self.le_var.get()}", tag="tx")
            self._stats["tx_bytes"] += len(payload)
        else:
            self._log("TX failed: auto Reload", tag="err")

    def _send_quick_uart(self, msg: str):
        """Надіслати швидку команду в UART з поточним переносом рядка."""
        if not self.worker.is_connected():
            messagebox.showwarning("Warning", "Not connected to COM port.")
            return
        le = LINE_ENDINGS.get(self.le_var.get(), b"\r\n")
        payload = msg.encode("utf-8", errors="ignore") + le
        if self.worker.send_bytes(payload):
            self._log(f"TX: {msg!r} + {self.le_var.get()}", tag="tx")
            self._stats["tx_bytes"] += len(payload)
        else:
            self._log(f"TX failed: {msg}", tag="err")

    def _on_alt_reload_press(self, event):
        """Alt (ліва/права) запускає Reflash лише один раз за одне утримання."""
        if self._alt_reload_held:
            return "break"
        self._alt_reload_held = True
        self._reflash_stm32_memory()
        return "break"

    def _on_alt_reload_release(self, event):
        """Скинути стан утримання Alt, щоб наступне натискання спрацювало знову."""
        self._alt_reload_held = False
        return "break"

    def _on_space_key(self, event):
        """
        Глобальний обробник пробілу:
        - якщо фокус у полі вводу (Entry/Text) — дозволяємо вставку пробілу;
        - інакше прошиваємо STM32 і блокуємо подальшу обробку події.
        """
        widget = self.focus_get()
        if isinstance(widget, (tk.Entry, ttk.Entry, tk.Text)):
            return  # звичайна поведінка пробілу всередині тексту
        if self.prog_running:
            return "break"
        # Запускаємо прошивку STM32 (аналог натискання кнопки)
        self._flash_stm32()
        return "break"

    def _clear_log(self):
        """Clear the log display"""
        self.text.delete("1.0", tk.END)
        self._stats = {"rx_bytes": 0, "tx_bytes": 0, "errors": 0, "triggers": 0}

    def _log(self, s: str, tag="rx"):
        """Add message to log with timestamp"""
        timestamp = time.strftime("%H:%M:%S")
        self.text.insert(tk.END, f"[{timestamp}] {s}\n", tag)
        self.text.see(tk.END)
        
        # Limit log size to prevent memory issues (keep last 10000 lines)
        line_count = int(self.text.index("end-1c").split(".")[0])
        if line_count > 10000:
            self.text.delete("1.0", f"{line_count - 10000}.0")

    def _poll_events(self):
        """Poll events from worker thread"""
        # Обмежуємо пачку за один tick — інакше шквал prog_log/RX під час flash
        # блокує Tk mainloop і виглядає як «зависання».
        max_events = 80
        processed = 0
        try:
            while processed < max_events:
                kind, payload = self.event_q.get_nowait()
                processed += 1
                
                if kind == "rx":
                    line = payload.rstrip("\n\r")
                    self._stats["rx_bytes"] += len(payload.encode('utf-8', errors='replace'))
                    
                    # Check for error word
                    if self.worker.error_word and self.worker.error_word.lower() in line.lower():
                        self._log(f"RX: {line}", tag="err")
                        self._stats["errors"] += 1
                    else:
                        self._log(f"RX: {line}", tag="rx")
                        
                elif kind == "tx":
                    # Log transmitted message
                    self._log(payload, tag="tx")
                    self._stats["tx_bytes"] += len(payload.encode('utf-8', errors='replace'))
                    
                elif kind == "status":
                    # Show status messages in log so користувач бачить помилки підключення
                    self._log(str(payload), tag="status")
                        
                elif kind == "connected":
                    connected = bool(payload)
                    self.btn_connect.configure(state=("disabled" if connected else "normal"))
                    self.btn_disconnect.configure(state=("normal" if connected else "disabled"))
                    if connected:
                        self._save_settings()  # Save port/baud on successful connection
                        
                elif kind == "alarm":
                    self._stats["errors"] += 1
                    # Якщо помилка сталася після успішної прошивки поточної плати —
                    # віднімаємо 1 лише один раз (без повторного віднімання при дублях).
                    self._deduct_counter_once_after_post_flash_error()
                    self._alarm(payload)

                elif kind == "prog_log":
                    self._append_prog_log(str(payload))

                elif kind == "prog_done":
                    if isinstance(payload, tuple):
                        code, purpose = payload
                    else:
                        code, purpose = int(payload), ""
                    # Ланцюжок erase: якщо це був крок 1 (RDP=0), відразу запускаємо mass erase як крок 2
                    if self._erase_chain_active and purpose == "Erase step1: RDP=0" and code == 0:
                        conn_args = self._build_cli_connection_args(under_reset=(self.prog_iface_var.get() == "SWD"))
                        if conn_args:
                            args_step2 = conn_args + ["-e", "all", "-ob", "displ"]
                            # друга команда піде як окрема операція (в тому ж "сеансі"), кнопки вже вимкнені
                            self._run_programmer_cli(args_step2, purpose="Erase step2: mass erase", ignore_busy=True)
                            continue
                    if self._erase_chain_active and self._reflash_chain_active and purpose == "Erase step2: mass erase" and code == 0:
                        self._decrement_counter_after_erase()
                        conn_args = self._build_cli_connection_args()
                        if conn_args:
                            fw_path = self.fw_path_var.get().strip()
                            if fw_path and os.path.isfile(fw_path):
                                # UART уже на паузі з початку ланцюжка — Safe пропускаємо.
                                args_step3 = conn_args + ["-w", fw_path, "0x08000000", "-v", "-rst"]
                                self._run_programmer_cli(args_step3, purpose="Reflash step3: Прошивання STM32", ignore_busy=True)
                                continue
                        # якщо не вдалося сформувати крок 3, завершуємо ланцюжок з помилкою
                        self.prog_status_var.set("Reflash перервано: не вдалося запустити крок прошивки.")
                        self._erase_chain_active = False
                        self._reflash_chain_active = False
                    if code == 0:
                        if purpose in ("Прошивання STM32", "Reflash step3: Прошивання STM32"):
                            # Додати плату в лічильник лише один раз для цієї сесії прошивки.
                            if self._board_count_state == "none":
                                try:
                                    self.flash_count += 1
                                except Exception:
                                    self.flash_count = int(self.flash_count_var.get() or 0) + 1
                                self.flash_count_var.set(self.flash_count)
                                try:
                                    self._save_settings()
                                except Exception:
                                    pass
                                self._board_count_state = "counted_ok"
                                self._log(
                                    f"COUNTER: плата додана після успішної прошивки (+1). Поточне значення: {self.flash_count}.",
                                    tag="status",
                                )
                            if purpose == "Reflash step3: Прошивання STM32":
                                self.prog_status_var.set("Reflash: прошивку записано, далі захист BB..." if self.auto_protect_bb_var.get() else "Reflash завершено: захист знято, flash очищено, прошивку записано.")
                                self._erase_chain_active = False
                                self._reflash_chain_active = False
                            else:
                                self.prog_status_var.set(
                                    "Прошивання завершено, встановлюється захист BB..."
                                    if self.auto_protect_bb_var.get()
                                    else "Прошивання завершено. З'єднання з програматором закрито."
                                )
                            # Якщо галочка увімкнена — наступний крок RDP=0xBB, Reload після нього.
                            if self._start_auto_bb_after_flash():
                                continue
                            # Через 100мс після завершення прошивки надіслати Reload у UART
                            self.after(100, self._send_reload_after_flash)
                        elif purpose == "Авто захист BB після прошивки":
                            self.protection_level_var.set("Рівень: 1")
                            self.rdp_level_var.set("1 (захист читання)")
                            self.prog_status_var.set("Прошивання + захист BB (RDP=0xBB) завершено.")
                            self.after(100, self._send_reload_after_flash)
                        elif purpose == "Erase step2: mass erase":
                            if self._reflash_chain_active:
                                self.prog_status_var.set("Reflash: крок erase завершено, запускається прошивка...")
                            else:
                                self._decrement_counter_after_erase()
                                self.prog_status_var.set("Erase memory завершено (RDP=0, флеш стерта).")
                        else:
                            self.prog_status_var.set("Операція завершена успішно.")
                    else:
                        if purpose == "Авто захист BB після прошивки":
                            self.prog_status_var.set(
                                f"Прошивку записано, але авто-захист BB завершився з помилкою (код {code})."
                            )
                            # Reload все одно — прошивка вже на платі
                            self.after(100, self._send_reload_after_flash)
                        else:
                            self.prog_status_var.set(f"Операція завершена з помилкою (код {code}).")
                    if purpose in ("Erase step1: RDP=0", "Erase step2: mass erase", "Reflash step3: Прошивання STM32"):
                        # ланцюжок завершено (успішно або з помилкою)
                        if purpose in ("Erase step2: mass erase", "Reflash step3: Прошивання STM32") or code != 0:
                            self._erase_chain_active = False
                            self._reflash_chain_active = False
                    self.prog_running = False
                    self.btn_flash.configure(state="normal")
                    self.btn_erase.configure(state="normal")
                    self.btn_reflash.configure(state="normal")
                    self.btn_read_info.configure(state="normal")
                    self.btn_apply_rdp.configure(state="normal")
                    if hasattr(self, "chk_auto_protect_bb"):
                        self.chk_auto_protect_bb.configure(state="normal")
                    # Повернути UART після повного завершення (не між кроками ланцюжка)
                    self._resume_uart_after_programmer()

                elif kind == "prog_protection":
                    # payload тут – це вже НОМЕР рівня (\"0\", \"1\" або \"2\")
                    level = str(payload).strip()
                    self.protection_level_var.set(f"Рівень: {level}")

                elif kind == "stlink_sn":
                    self.prog_stlink_sn_var.set(str(payload).strip())

                elif kind == "stlink_list":
                    # payload: list of (display, conn_param)
                    devices = payload if isinstance(payload, list) else []
                    self._stlink_choice_to_conn = {"— (авто)": None}
                    choices = ["— (авто)"]
                    for item in devices:
                        if isinstance(item, (list, tuple)) and len(item) >= 2:
                            disp, conn_param = item[0], item[1]
                            choices.append(str(disp))
                            self._stlink_choice_to_conn[str(disp)] = conn_param
                    self.prog_stlink_combo["values"] = choices
                    current = self.prog_stlink_sn_var.get().strip()
                    if current not in choices:
                        self.prog_stlink_sn_var.set("— (авто)")
                    
        except queue.Empty:
            pass

        self.after(50, self._poll_events)

    def _alarm(self, text: str):
        """Handle error alarm without blocking the UI thread."""
        now = time.time()
        if now - self._last_alarm_ts < self._alarm_cooldown_sec:
            return
        self._last_alarm_ts = now

        # Play sound in background thread so UI does not freeze.
        threading.Thread(target=self._play_alarm_sound_async, daemon=True, name="AlarmSound").start()

        # Flash title/window for a few ticks, then auto-stop.
        self._start_flash(ticks=10)

        # Show non-blocking in-window banner.
        self._show_alarm_banner(text)

    def _play_alarm_sound_async(self):
        """Play short alarm sequence without blocking UI (Windows/Linux)."""
        try:
            play_alarm_beeps()
        except Exception:
            pass

    def _show_alarm_banner(self, text: str):
        """Show lightweight non-blocking alarm banner inside main window."""
        compact = (text or "").strip().replace("\n", " ")
        if len(compact) > 140:
            compact = compact[:137] + "..."
        self.error_banner_var.set(
            f"UART ERROR: знайдено '{self.worker.error_word}'. Повідомлення: {compact or '(порожнє)'}"
        )
        before_widget = self.mid_frame if hasattr(self, "mid_frame") else None
        if before_widget:
            self.error_banner.pack(side=tk.TOP, fill=tk.X, padx=10, pady=(0, 6), before=before_widget)
        else:
            self.error_banner.pack(side=tk.TOP, fill=tk.X, padx=10, pady=(0, 6))

        # Restart auto-hide timer if new alarms come in.
        if self._alarm_banner_hide_job is not None:
            try:
                self.after_cancel(self._alarm_banner_hide_job)
            except Exception:
                pass
        self._alarm_banner_hide_job = self.after(5000, self._hide_alarm_banner)

    def _hide_alarm_banner(self):
        """Hide in-window alarm banner."""
        self._alarm_banner_hide_job = None
        try:
            self.error_banner.pack_forget()
        except Exception:
            pass

    def _window_bg_for_current_theme(self) -> str:
        """Фон головного вікна для поточної теми (без Windows-only кольорів)."""
        theme = getattr(self, "theme", "light")
        if theme == "dark":
            return "#111827"
        if theme == "pink":
            return "#2a001f"
        return UI_LIGHT_BG

    def _restore_window_bg(self):
        """Повернути фон вікна після alarm-flash."""
        try:
            self.configure(bg=self._window_bg_for_current_theme())
        except Exception:
            pass

    def _start_flash(self, ticks: int = 0):
        """Start flashing window title for optional number of ticks."""
        if self._flash_job is not None:
            return
        self._flash_ticks_left = int(ticks) if ticks and ticks > 0 else 0

        def tick():
            if self._flash_ticks_left > 0:
                self._flash_ticks_left -= 1
            self._flash_state = not self._flash_state
            if self._flash_state:
                self.title("🚨 !!! UART ERROR - CHECK DEVICE !!! 🚨")
                try:
                    self.configure(bg="red")
                except Exception:
                    pass
            else:
                self.title("UART Listener V3")
                self._restore_window_bg()
            # Auto-stop if finite ticks requested.
            if self._flash_ticks_left == 0 and ticks > 0:
                self._stop_flash()
                return
            self._flash_job = self.after(300, tick)

        tick()

    def _stop_flash(self):
        """Stop flashing window title"""
        if self._flash_job is not None:
            try:
                self.after_cancel(self._flash_job)
            except Exception:
                pass
        self._flash_job = None
        self._flash_state = False
        self.title("UART Listener V3")
        self._restore_window_bg()

    def _on_close(self):
        """Handle window close event"""
        try:
            self.worker.disconnect()
            self._save_settings()
        except Exception:
            pass
        self.destroy()


# -----------------------------
# Entry Point
# -----------------------------
if __name__ == "__main__":
    try:
        app = App()
        app.mainloop()
    except KeyboardInterrupt:
        print("\nApplication interrupted by user")
    except Exception as e:
        messagebox.showerror("Fatal Error", f"Application crashed:\n\n{e}")
        raise
