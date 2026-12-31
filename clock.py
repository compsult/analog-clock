#!/usr/bin/python3
import datetime
import json
import math
import os
import shutil
import struct
import subprocess
import tempfile
import threading
import time
import tkinter as tk
from tkinter import messagebox
import wave

# --- Theme & Geometry Constants ---
CANVAS_SIZE = 380
CX = CANVAS_SIZE // 2
CY = CANVAS_SIZE // 2
DIAL_RADIUS = 150      # 50% larger than the original 100px radius (300px diameter)
BEZEL_RADIUS = 166

BG_WINDOW = "#0f172a"
BG_PANEL = "#162033"
BORDER_PANEL = "#243247"

SHADOW_COLOR = "#070b14"
BEZEL_OUTER = "#334155"
BEZEL_MID = "#1e293b"
BEZEL_HIGHLIGHT = "#475569"

DIAL_BG = "#111827"
DIAL_INNER_RING = "#1e293b"
DIAL_FLASH_BG = "#78350f"
DIAL_FLASH_RIM = "#f59e0b"
DIAL_TIMER_FLASH_BG = "#115e59"
DIAL_TIMER_FLASH_RIM = "#2dd4bf"

TICK_MINOR = "#475569"
TICK_MAJOR = "#94a3b8"
TICK_CARDINAL = "#f8fafc"
NUMERAL_COLOR = "#cbd5e1"
NUMERAL_CARDINAL = "#ffffff"

PILL_BG = "#162033"
PILL_BORDER = "#293548"
DATE_TEXT = "#64748b"
DIGITAL_TEXT = "#e2e8f0"

HAND_SHADOW = "#070b14"
HOUR_HAND_COLOR = "#f8fafc"
MINUTE_HAND_COLOR = "#7dd3fc"
SECOND_HAND_COLOR = "#f43f5e"
ALARM_ACCENT = "#f59e0b"
TIMER_ACCENT = "#2dd4bf"

ENTRY_BG = "#0f172a"
ENTRY_DISABLED_BG = "#111827"
ENTRY_FG = "#f8fafc"
ENTRY_PLACEHOLDER_FG = "#64748b"

BTN_PRIMARY_BG = "#2563eb"
BTN_PRIMARY_HOVER = "#3b82f6"
BTN_DANGER_BG = "#dc2626"
BTN_DANGER_HOVER = "#ef4444"
BTN_CONFIRM_BG = "#059669"
BTN_CONFIRM_HOVER = "#10b981"
BTN_TIMER_BG = "#0d9488"
BTN_TIMER_HOVER = "#14b8a6"
BTN_SECONDARY_BG = "#334155"
BTN_SECONDARY_HOVER = "#475569"
BTN_DISABLED_BG = "#1e293b"
BTN_DISABLED_FG = "#475569"

ALERT_BANNER_ALARM_BG = "#1f1914"
ALERT_BANNER_TIMER_BG = "#102327"
ALERT_TITLE_ALARM_FG = "#fbbf24"
ALERT_TITLE_TIMER_FG = "#2dd4bf"

PLACEHOLDER = "HH:MM AM/PM"
TIMER_DURATION_SECONDS = 30 * 60
SNOOZE_DURATION_MINUTES = 5
MAX_ALARMS = 5
TIMER_STATS_FILE = os.path.join(
    os.path.dirname(os.path.realpath(__file__)),
    ".clock_timer_counts.json",
)

SYSTEM_ALERT_SOUNDS = (
    "/usr/share/sounds/freedesktop/stereo/alarm-clock-elapsed.oga",
    "/usr/share/sounds/freedesktop/stereo/complete.oga",
    "/usr/share/sounds/freedesktop/stereo/bell.oga",
    "/usr/share/sounds/ubuntu/stereo/bell.ogg",
)
FALLBACK_WAV_PATH = os.path.join(tempfile.gettempdir(), "analog_clock_alert.wav")
ALERT_ESCAPE_GRACE_MS = 750
ALERT_KEEP_ON_TOP_MS = 1000
ALERT_FLASH_INTERVAL_MS = 350


def get_monotonic_seconds():
    """Return a monotonic timestamp that also advances across system suspend when supported."""
    if hasattr(time, "CLOCK_BOOTTIME"):
        try:
            return time.clock_gettime(time.CLOCK_BOOTTIME)
        except OSError:
            pass
    return time.monotonic()


def validate_time_format(time_str):
    """Validate if the input time string is in HH:MM AM/PM format and within valid ranges."""
    time_str = time_str.strip()
    if not time_str or time_str == PLACEHOLDER:
        return False, "", "Alarm time cannot be empty."
    try:
        # Support both "2:30 PM" and "2:30PM"
        upper = time_str.upper()
        if len(upper) >= 2 and upper[-2:] in ("AM", "PM") and " " not in upper:
            time_part, period = upper[:-2].strip(), upper[-2:]
        else:
            parts = time_str.split()
            if len(parts) != 2:
                return False, "", "Invalid format. Use HH:MM AM/PM (e.g., 2:30 PM)."
            time_part, period = parts[0], parts[1].upper()

        if period not in ("AM", "PM"):
            return False, "", "Period must be AM or PM."
        time_parts = time_part.split(":")
        if len(time_parts) != 2:
            return False, "", "Invalid time format. Use HH:MM (e.g., 2:30)."
        hour, minute = map(int, time_parts)
        if not (1 <= hour <= 12):
            return False, "", "Hour must be between 1 and 12."
        if not (0 <= minute <= 59):
            return False, "", "Minute must be between 00 and 59."
        hour_24 = hour % 12 if period == "AM" else (hour % 12) + 12
        return True, f"{hour_24:02d}:{minute:02d}", ""
    except ValueError:
        return False, "", "Invalid format. Use numbers in HH:MM AM/PM (e.g., 2:30 PM)."


def format_display_time(time_24):
    """Convert 24-hour 'HH:MM' into clean 12-hour 'H:MM AM/PM'."""
    h24, m = map(int, time_24.split(":"))
    period = "AM" if h24 < 12 else "PM"
    h12 = h24 % 12 or 12
    return f"{h12}:{m:02d} {period}"


def compute_next_alarm_timestamp(time_24, now_epoch=None):
    """Return the next local epoch timestamp strictly after now_epoch matching HH:MM:00."""
    h24, m = map(int, time_24.split(":"))
    now_val = time.time() if now_epoch is None else float(now_epoch)
    now_dt = datetime.datetime.fromtimestamp(now_val)
    candidate = now_dt.replace(hour=h24, minute=m, second=0, microsecond=0)
    if candidate <= now_dt:
        candidate += datetime.timedelta(days=1)
    return candidate.timestamp()


def should_trigger_alarm(is_active, target_timestamp, now_epoch):
    """Return True if an armed alarm has reached or passed its target timestamp."""
    return bool(is_active and target_timestamp is not None and now_epoch >= target_timestamp)


def format_timer_remaining(seconds_left):
    """Format remaining seconds as MM:SS."""
    total = max(0, int(math.ceil(seconds_left)))
    mins, secs = divmod(total, 60)
    return f"{mins:02d}:{secs:02d}"


def get_today_key(current_time=None):
    """Return the local calendar date key as YYYY-MM-DD."""
    return time.strftime("%Y-%m-%d", current_time or time.localtime())


def format_window_title(current_time=None):
    """Format the window title bar with the day of week and date."""
    t = current_time or time.localtime()
    return f"{time.strftime('%A, %b', t)} {t.tm_mday}, {t.tm_year}"


def load_timer_counts(stats_path=None):
    """Load daily completed 30-minute timer counts from disk."""
    path = stats_path or TIMER_STATS_FILE
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return {
                str(k): int(v)
                for k, v in data.items()
                if isinstance(v, int) and not isinstance(v, bool) and v >= 0
            }
    except (OSError, ValueError, TypeError):
        pass
    return {}


def save_timer_counts(counts, stats_path=None):
    """Persist daily completed 30-minute timer counts to disk."""
    path = stats_path or TIMER_STATS_FILE
    tmp_path = f"{path}.tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(counts, f, indent=2, sort_keys=True)
        os.replace(tmp_path, path)
    except OSError:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass


def increment_today_timer_count(counts, today_key=None, stats_path=None):
    """Increment and persist today's completed 30-minute timer count."""
    key = today_key or get_today_key()
    disk_counts = load_timer_counts(stats_path)
    merged = dict(disk_counts)
    merged[key] = max(merged.get(key, 0), counts.get(key, 0)) + 1
    counts.clear()
    counts.update(merged)
    save_timer_counts(counts, stats_path)
    return counts[key]


def generate_chime_wav(wav_path=FALLBACK_WAV_PATH, sample_rate=44100):
    """Generate a crisp 3-pulse dual-tone alert chime WAV file if needed."""
    try:
        if os.path.isfile(wav_path) and os.path.getsize(wav_path) > 44:
            return wav_path
    except OSError:
        pass

    pulse_sec = 0.24
    gap_sec = 0.12
    pulses = 3
    freq_a = 880.0
    freq_b = 1318.5
    amplitude = 26000

    frames = bytearray()
    pulse_samples = int(sample_rate * pulse_sec)
    gap_samples = int(sample_rate * gap_sec)
    attack_samples = max(1, int(sample_rate * 0.01))
    release_samples = max(1, int(sample_rate * 0.04))

    for pulse_idx in range(pulses):
        for i in range(pulse_samples):
            t = i / sample_rate
            if i < attack_samples:
                env = i / attack_samples
            elif i >= pulse_samples - release_samples:
                env = max(0.0, (pulse_samples - i) / release_samples)
            else:
                env = 1.0
            sample = 0.6 * math.sin(2.0 * math.pi * freq_a * t) + 0.4 * math.sin(2.0 * math.pi * freq_b * t)
            val = max(-32767, min(32767, int(amplitude * env * sample)))
            frames.extend(struct.pack("<h", val))
        if pulse_idx < pulses - 1:
            frames.extend(b"\x00\x00" * gap_samples)

    tmp_path = f"{wav_path}.{os.getpid()}.tmp"
    try:
        with open(tmp_path, "wb") as raw_f, wave.open(raw_f, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(bytes(frames))
        os.replace(tmp_path, wav_path)
        return wav_path
    except OSError:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        return None


def find_system_sound(sound_paths=SYSTEM_ALERT_SOUNDS):
    """Return the first existing system alert sound file, or None."""
    for path in sound_paths:
        if path and os.path.isfile(path):
            return path
    return None


def build_sound_commands(system_sound=None, wav_file=None, which=shutil.which):
    """Build an ordered list of audio playback commands with fallbacks."""
    commands = []
    primary = system_sound or wav_file

    paplay = which("paplay")
    if paplay:
        if system_sound:
            commands.append([paplay, system_sound])
        if wav_file and wav_file != system_sound:
            commands.append([paplay, wav_file])

    pw_play = which("pw-play")
    if pw_play and primary:
        commands.append([pw_play, primary])

    aplay = which("aplay")
    if aplay and wav_file:
        commands.append([aplay, "-q", wav_file])

    ffplay = which("ffplay")
    if ffplay and primary:
        commands.append([ffplay, "-nodisp", "-autoexit", "-loglevel", "quiet", primary])

    canberra = which("canberra-gtk-play")
    if canberra:
        if system_sound:
            commands.append([canberra, "-f", system_sound])
        commands.append([canberra, "-i", "alarm-clock-elapsed"])

    return commands


class AlertSoundPlayer:
    """Plays audible alert chimes on a background thread with backend fallbacks."""

    def __init__(
        self,
        sound_paths=SYSTEM_ALERT_SOUNDS,
        wav_path=FALLBACK_WAV_PATH,
        repeat_count=3,
        repeat_delay=1.0,
        popen=subprocess.Popen,
        which=shutil.which,
    ):
        self.sound_paths = sound_paths
        self.wav_path = wav_path
        self.repeat_count = max(1, int(repeat_count))
        self.repeat_delay = max(0.0, float(repeat_delay))
        self._popen = popen
        self._which = which

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread = None
        self._active_proc = None
        self.played_count = 0
        self.last_command = None

    @property
    def is_playing(self):
        thread = self._thread
        return bool(thread is not None and thread.is_alive() and not self._stop_event.is_set())

    def _get_commands(self):
        system_sound = find_system_sound(self.sound_paths)
        wav_file = generate_chime_wav(self.wav_path)
        return build_sound_commands(system_sound=system_sound, wav_file=wav_file, which=self._which)

    def _terminate_proc(self, proc):
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=0.5)
        except OSError:
            pass

    def _play_once(self, commands, stop_event):
        for cmd in commands:
            if stop_event.is_set():
                return False
            proc = None
            try:
                proc = self._popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except OSError:
                continue

            with self._lock:
                self._active_proc = proc

            try:
                while proc.poll() is None:
                    if stop_event.wait(0.05):
                        self._terminate_proc(proc)
                        return False
                if proc.returncode == 0:
                    self.last_command = cmd
                    return True
            finally:
                with self._lock:
                    if self._active_proc is proc:
                        self._active_proc = None
        return False

    def _run_loop(self, stop_event):
        commands = self._get_commands()
        if not commands:
            return
        for idx in range(self.repeat_count):
            if stop_event.is_set():
                break
            played = self._play_once(commands, stop_event)
            if played:
                self.played_count += 1
            else:
                break
            if idx < self.repeat_count - 1 and self.repeat_delay > 0:
                if stop_event.wait(self.repeat_delay):
                    break

    def start(self):
        """Start (or restart) playing alert chimes asynchronously."""
        self.stop()
        with self._lock:
            stop_event = threading.Event()
            self._stop_event = stop_event
            thread = threading.Thread(
                target=self._run_loop,
                args=(stop_event,),
                daemon=True,
                name="AlertSoundPlayer",
            )
            self._thread = thread
        thread.start()

    def stop(self):
        """Stop any active alert sound playback immediately."""
        with self._lock:
            self._stop_event.set()
            proc = self._active_proc
            thread = self._thread
        self._terminate_proc(proc)
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.0)


class AlertModal:
    """Always-on-top alert dialog for alarm and 30-minute timer alerts."""

    def __init__(
        self,
        root,
        kind,
        title,
        message,
        subtitle,
        accent_color,
        on_dismiss,
        on_snooze=None,
        offset=0,
        grace_ms=ALERT_ESCAPE_GRACE_MS,
        keep_on_top_ms=ALERT_KEEP_ON_TOP_MS,
    ):
        self.root = root
        self.kind = kind
        self.title = title
        self.message = message
        self.subtitle = subtitle
        self.accent_color = accent_color
        self._on_dismiss = on_dismiss
        self._on_snooze = on_snooze
        self.keep_on_top_ms = keep_on_top_ms
        self.dismissed = False
        self.escape_enabled = False
        self._keep_top_after_id = None
        self._grace_after_id = None

        self._ensure_root_visible()

        self.win = tk.Toplevel(root)
        self.win.title(title)
        self.win.configure(bg=accent_color)
        self.win.resizable(False, False)
        try:
            self.win.transient(root)
        except tk.TclError:
            pass
        self.win.attributes("-topmost", True)
        self.win.protocol("WM_DELETE_WINDOW", self.dismiss)

        body = tk.Frame(self.win, bg=BG_PANEL, padx=24, pady=18)
        body.pack(fill=tk.BOTH, expand=True, padx=3, pady=3)

        badge_text = "ALARM RINGING" if kind == "alarm" else "30-MINUTE TIMER COMPLETE"
        tk.Label(
            body,
            text=badge_text,
            font=("Helvetica", 10, "bold"),
            bg=BG_PANEL,
            fg=accent_color,
        ).pack(pady=(0, 8))

        tk.Label(
            body,
            text=message,
            font=("Helvetica", 15, "bold"),
            bg=BG_PANEL,
            fg=ENTRY_FG,
            wraplength=340,
            justify="center",
        ).pack(pady=(0, 6))

        if subtitle:
            tk.Label(
                body,
                text=subtitle,
                font=("Helvetica", 10),
                bg=BG_PANEL,
                fg=NUMERAL_COLOR,
                justify="center",
            ).pack(pady=(0, 14))

        buttons_row = tk.Frame(body, bg=BG_PANEL)
        buttons_row.pack(pady=(0, 8))

        dismiss_label = "Turn Off Alarm" if kind == "alarm" else "Turn Off Timer"
        self.dismiss_button = tk.Button(
            buttons_row,
            text=dismiss_label,
            command=self.dismiss,
            font=("Helvetica", 11, "bold"),
            relief="flat",
            bd=0,
            padx=22,
            pady=8,
            takefocus=False,
        )
        self.dismiss_button.bind("<Enter>", on_btn_enter)
        self.dismiss_button.bind("<Leave>", on_btn_leave)
        set_button_style(self.dismiss_button, BTN_DANGER_BG, BTN_DANGER_HOVER, enabled=True)
        self.dismiss_button.pack(side=tk.LEFT)

        self.snooze_button = None
        if kind == "alarm" and self._on_snooze is not None:
            self.snooze_button = tk.Button(
                buttons_row,
                text=f"Snooze {SNOOZE_DURATION_MINUTES}m",
                command=self._handle_snooze,
                font=("Helvetica", 10, "bold"),
                relief="flat",
                bd=0,
                padx=14,
                pady=8,
                takefocus=False,
            )
            self.snooze_button.bind("<Enter>", on_btn_enter)
            self.snooze_button.bind("<Leave>", on_btn_leave)
            set_button_style(self.snooze_button, BTN_SECONDARY_BG, BTN_SECONDARY_HOVER, fg=ENTRY_FG, enabled=True)
            self.snooze_button.pack(side=tk.LEFT, padx=(10, 0))

        tk.Label(
            body,
            text="Press Esc or click Turn Off to silence",
            font=("Helvetica", 9),
            bg=BG_PANEL,
            fg=DATE_TEXT,
            justify="center",
        ).pack()

        self._center_on_screen(offset=offset)
        self.bring_to_front(force_focus=True)

        if grace_ms <= 0:
            self._enable_escape_dismiss()
        else:
            self._grace_after_id = self.win.after(grace_ms, self._enable_escape_dismiss)
        self._schedule_keep_on_top()

    def _handle_snooze(self):
        if self.dismissed:
            return
        if self._on_snooze is not None:
            self._on_snooze(self)
        else:
            self.dismiss()

    def _ensure_root_visible(self):
        try:
            if self.root.state() in ("iconic", "withdrawn"):
                self.root.deiconify()
            self.root.lift()
            self.root.attributes("-topmost", True)
            self.root.update_idletasks()
        except tk.TclError:
            pass

    def _center_on_screen(self, offset=0):
        try:
            self.win.update_idletasks()
            req_w = max(self.win.winfo_reqwidth(), 350)
            req_h = max(self.win.winfo_reqheight(), 195)
            screen_w = self.win.winfo_screenwidth()
            screen_h = self.win.winfo_screenheight()

            root_mapped = False
            try:
                root_mapped = (
                    bool(self.root.winfo_ismapped())
                    and self.root.winfo_width() > 1
                    and self.root.winfo_height() > 1
                )
            except (tk.TclError, AttributeError):
                root_mapped = False

            if root_mapped:
                root_x = self.root.winfo_rootx()
                root_y = self.root.winfo_rooty()
                root_w = self.root.winfo_width()
                root_h = self.root.winfo_height()
                target_x = root_x + (root_w - req_w) // 2 + offset
                target_y = root_y + max(24, (root_h - req_h) // 4) + offset
            else:
                target_x = (screen_w - req_w) // 2 + offset
                target_y = (screen_h - req_h) // 2 + offset

            x = max(20, min(screen_w - req_w - 20, target_x))
            y = max(20, min(screen_h - req_h - 20, target_y))
            self.win.geometry(f"{req_w}x{req_h}+{x}+{y}")
        except tk.TclError:
            pass

    def bring_to_front(self, force_focus=False):
        """Ensure this alert stays visible and topmost without locking out the main clock window."""
        if self.dismissed:
            return
        try:
            self.win.deiconify()
            self.win.attributes("-topmost", True)
            self.win.lift()
            if force_focus:
                self.win.focus_force()
        except tk.TclError:
            pass

    def _enable_escape_dismiss(self):
        self._grace_after_id = None
        if self.dismissed:
            return
        self.escape_enabled = True
        try:
            self.win.bind("<Escape>", lambda _event: self.dismiss())
        except tk.TclError:
            pass

    def _schedule_keep_on_top(self):
        if self.dismissed or self.keep_on_top_ms <= 0:
            return
        try:
            self._keep_top_after_id = self.win.after(self.keep_on_top_ms, self._keep_on_top_tick)
        except tk.TclError:
            self._keep_top_after_id = None

    def _keep_on_top_tick(self):
        self._keep_top_after_id = None
        if self.dismissed:
            return
        self.bring_to_front(force_focus=False)
        self._schedule_keep_on_top()

    def dismiss(self):
        """Close the modal and notify the parent app."""
        if self.dismissed:
            return
        self.dismissed = True
        for after_id in (self._keep_top_after_id, self._grace_after_id):
            if after_id is not None:
                try:
                    self.win.after_cancel(after_id)
                except tk.TclError:
                    pass
        self._keep_top_after_id = None
        self._grace_after_id = None
        try:
            self.win.destroy()
        except tk.TclError:
            pass
        if self._on_dismiss is not None:
            self._on_dismiss(self)


def draw_rounded_rect(c, x1, y1, x2, y2, radius=10, **kwargs):
    """Draw a smooth rounded rectangle on a Tk canvas."""
    points = [
        x1 + radius, y1,
        x2 - radius, y1,
        x2, y1,
        x2, y1 + radius,
        x2, y2 - radius,
        x2, y2,
        x2 - radius, y2,
        x1 + radius, y2,
        x1, y2,
        x1, y2 - radius,
        x1, y1 + radius,
        x1, y1,
    ]
    return c.create_polygon(points, smooth=True, **kwargs)


def hand_polygon_points(cx, cy, angle, length, tail, base_w, tail_w, tip_w, offset_x=0, offset_y=0):
    """Build coordinates for a tapered watch hand polygon."""
    dx = math.cos(angle)
    dy = -math.sin(angle)
    px = -dy
    py = dx
    ox = cx + offset_x
    oy = cy + offset_y
    shoulder = max(length - 9, 0)
    return [
        ox - dx * tail + px * tail_w, oy - dy * tail + py * tail_w,
        ox + px * base_w, oy + py * base_w,
        ox + dx * shoulder + px * tip_w, oy + dy * shoulder + py * tip_w,
        ox + dx * length, oy + dy * length,
        ox + dx * shoulder - px * tip_w, oy + dy * shoulder - py * tip_w,
        ox - px * base_w, oy - py * base_w,
        ox - dx * tail - px * tail_w, oy - dy * tail - py * tail_w,
    ]


def set_button_style(btn, bg, hover_bg, fg="#ffffff", enabled=True):
    """Apply flat modern styling and hover colors to a Tk button."""
    if enabled:
        btn.config(
            state="normal",
            bg=bg,
            fg=fg,
            activebackground=hover_bg,
            activeforeground=fg,
            cursor="hand2",
        )
        btn._normal_bg = bg
        btn._hover_bg = hover_bg
    else:
        btn.config(
            state="disabled",
            bg=BTN_DISABLED_BG,
            fg=BTN_DISABLED_FG,
            disabledforeground=BTN_DISABLED_FG,
            cursor="arrow",
        )
        btn._normal_bg = BTN_DISABLED_BG
        btn._hover_bg = BTN_DISABLED_BG


def on_btn_enter(event):
    btn = event.widget
    if str(btn["state"]) == "normal":
        btn.config(bg=btn._hover_bg)


def on_btn_leave(event):
    btn = event.widget
    if str(btn["state"]) == "normal":
        btn.config(bg=btn._normal_bg)


class AlarmSlot:
    """State and widgets for a single alarm row."""

    def __init__(self, slot_id, root, parent, removable=False, on_toggle=None, on_confirm=None, on_remove=None, on_focus_in=None, on_focus_out=None, on_key_release=None):
        self.slot_id = slot_id
        self.removable = removable
        self.alarm_time = tk.StringVar(master=root, value=PLACEHOLDER)
        self.alarm_active = tk.BooleanVar(master=root, value=False)
        self.confirmed_alarm_time = tk.StringVar(master=root, value="")
        self.confirmed_alarm_24 = tk.StringVar(master=root, value="")
        self.alarm_target_time = None
        self.alarm_snoozed = False

        self.row_frame = tk.Frame(parent, bg=BG_PANEL)

        self.entry = tk.Entry(
            self.row_frame,
            textvariable=self.alarm_time,
            width=11 if removable else 13,
            justify="center",
            font=("Helvetica", 11),
            bg=ENTRY_BG,
            fg=ENTRY_PLACEHOLDER_FG,
            insertbackground=ENTRY_FG,
            disabledbackground=ENTRY_DISABLED_BG,
            disabledforeground=BTN_DISABLED_FG,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BORDER_PANEL,
            highlightcolor=BTN_PRIMARY_HOVER,
            state="disabled",
        )
        if on_focus_in is not None:
            self.entry.bind("<FocusIn>", lambda e: on_focus_in(self, e))
        if on_focus_out is not None:
            self.entry.bind("<FocusOut>", lambda e: on_focus_out(self, e))
        if on_key_release is not None:
            self.entry.bind("<KeyRelease>", lambda e: on_key_release(self, e))
        if on_confirm is not None:
            self.entry.bind("<Return>", lambda e: on_confirm(self, e))
        self.entry.pack(side=tk.LEFT, ipady=4, padx=(0, 8), fill=tk.X, expand=True)

        self.toggle_button = tk.Button(
            self.row_frame,
            text="Set Alarm",
            command=(lambda: on_toggle(self)) if on_toggle is not None else None,
            font=("Helvetica", 10, "bold"),
            relief="flat",
            bd=0,
            padx=10 if removable else 12,
            pady=5,
        )
        self.toggle_button.bind("<Enter>", on_btn_enter)
        self.toggle_button.bind("<Leave>", on_btn_leave)
        set_button_style(self.toggle_button, BTN_PRIMARY_BG, BTN_PRIMARY_HOVER, enabled=True)
        self.toggle_button.pack(side=tk.LEFT, padx=(0, 6))

        self.confirm_button = tk.Button(
            self.row_frame,
            text="Confirm",
            command=(lambda: on_confirm(self)) if on_confirm is not None else None,
            font=("Helvetica", 10, "bold"),
            relief="flat",
            bd=0,
            padx=10 if removable else 12,
            pady=5,
        )
        self.confirm_button.bind("<Enter>", on_btn_enter)
        self.confirm_button.bind("<Leave>", on_btn_leave)
        set_button_style(self.confirm_button, BTN_CONFIRM_BG, BTN_CONFIRM_HOVER, enabled=False)
        self.confirm_button.pack(side=tk.LEFT)

        self.remove_button = None
        if removable:
            self.remove_button = tk.Button(
                self.row_frame,
                text="×",
                command=(lambda: on_remove(self)) if on_remove is not None else None,
                font=("Helvetica", 10, "bold"),
                relief="flat",
                bd=0,
                padx=7,
                pady=5,
            )
            self.remove_button.bind("<Enter>", on_btn_enter)
            self.remove_button.bind("<Leave>", on_btn_leave)
            set_button_style(self.remove_button, BTN_SECONDARY_BG, BTN_DANGER_BG, fg=ENTRY_FG, enabled=True)
            self.remove_button.pack(side=tk.LEFT, padx=(6, 0))


class AnalogClockApp:
    """Analog clock application with multiple alarms, 30-minute timer, top modal alerts, and audio."""

    def __init__(
        self,
        root=None,
        stats_path=None,
        wall_clock=None,
        localtime_fn=None,
        monotonic_clock=None,
        sound_player=None,
        modal_factory=None,
        info_dialog_fn=None,
        error_dialog_fn=None,
        auto_start=True,
    ):
        self.root = root if root is not None else tk.Tk()
        self.stats_path = stats_path or TIMER_STATS_FILE
        self.wall_clock = wall_clock or time.time
        self.localtime_fn = localtime_fn or time.localtime
        self.monotonic_clock = monotonic_clock or get_monotonic_seconds
        self.sound_player = sound_player if sound_player is not None else AlertSoundPlayer()
        self.modal_factory = modal_factory or AlertModal
        self.info_dialog_fn = info_dialog_fn or messagebox.showinfo
        self.error_dialog_fn = error_dialog_fn or messagebox.showerror

        self._running = True
        self._tick_after_id = None
        self.flash_after_id = None
        self._flash_lit = False
        self._flash_colors = (DIAL_FLASH_BG, DIAL_FLASH_RIM)

        self.alarm_slots = []
        self._next_alarm_slot_id = 1
        self.timer_end_time = None
        self.timer_counts = load_timer_counts(self.stats_path)
        self.timer_count_date = get_today_key(self.localtime_fn(self.wall_clock()))
        self._title_date = None
        self.active_alerts = []
        self._alert_meta = {}
        self.alert_banner_visible = False
        self.bell_count = 0

        self._build_ui()
        self.update_timer_count_label()
        if auto_start:
            self.update_clock()

    @property
    def primary_alarm(self):
        return self.alarm_slots[0]

    @property
    def alarm_target_time(self):
        return self.primary_alarm.alarm_target_time

    @alarm_target_time.setter
    def alarm_target_time(self, value):
        self.primary_alarm.alarm_target_time = value

    @property
    def alarm_snoozed(self):
        return self.primary_alarm.alarm_snoozed

    @alarm_snoozed.setter
    def alarm_snoozed(self, value):
        self.primary_alarm.alarm_snoozed = value

    def _build_ui(self):
        self.update_window_title()
        self.root.configure(bg=BG_WINDOW)
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.bind("<Escape>", self._on_root_escape)

        self.canvas = tk.Canvas(
            self.root,
            width=CANVAS_SIZE,
            height=CANVAS_SIZE,
            bg=BG_WINDOW,
            highlightthickness=0,
            bd=0,
        )
        self.canvas.pack(padx=14, pady=(12, 6))
        self.draw_static_face()

        # In-window active alert control banner (shown automatically whenever an alarm/timer rings)
        self.alert_banner = tk.Frame(
            self.root,
            bg=ALERT_BANNER_ALARM_BG,
            highlightbackground=ALARM_ACCENT,
            highlightthickness=2,
            padx=14,
            pady=10,
        )

        self.alert_banner_title = tk.Label(
            self.alert_banner,
            text="ALARM RINGING",
            font=("Helvetica", 10, "bold"),
            bg=ALERT_BANNER_ALARM_BG,
            fg=ALERT_TITLE_ALARM_FG,
            anchor="w",
        )
        self.alert_banner_title.pack(fill=tk.X, pady=(0, 8))

        self.alert_banner_actions = tk.Frame(self.alert_banner, bg=ALERT_BANNER_ALARM_BG)
        self.alert_banner_actions.pack(fill=tk.X)

        self.turn_off_alert_button = tk.Button(
            self.alert_banner_actions,
            text="Turn Off Alarm",
            command=self.turn_off_top_alert,
            font=("Helvetica", 11, "bold"),
            relief="flat",
            bd=0,
            padx=14,
            pady=7,
            takefocus=False,
        )
        self.turn_off_alert_button.bind("<Enter>", on_btn_enter)
        self.turn_off_alert_button.bind("<Leave>", on_btn_leave)
        set_button_style(self.turn_off_alert_button, BTN_DANGER_BG, BTN_DANGER_HOVER, enabled=True)
        self.turn_off_alert_button.pack(side=tk.LEFT, fill=tk.X, expand=True)

        self.snooze_alert_button = tk.Button(
            self.alert_banner_actions,
            text=f"Snooze {SNOOZE_DURATION_MINUTES}m",
            command=self.snooze_active_alarm,
            font=("Helvetica", 10, "bold"),
            relief="flat",
            bd=0,
            padx=12,
            pady=7,
            takefocus=False,
        )
        self.snooze_alert_button.bind("<Enter>", on_btn_enter)
        self.snooze_alert_button.bind("<Leave>", on_btn_leave)
        set_button_style(self.snooze_alert_button, BTN_SECONDARY_BG, BTN_SECONDARY_HOVER, fg=ENTRY_FG, enabled=True)

        self.alert_banner_hint = tk.Label(
            self.alert_banner,
            text="Press Esc or click Turn Off to silence",
            font=("Helvetica", 8),
            bg=ALERT_BANNER_ALARM_BG,
            fg=DATE_TEXT,
            anchor="w",
        )
        self.alert_banner_hint.pack(fill=tk.X, pady=(6, 0))

        self.alarm_panel = tk.Frame(
            self.root,
            bg=BG_PANEL,
            highlightbackground=BORDER_PANEL,
            highlightthickness=1,
            padx=14,
            pady=10,
        )
        self.alarm_panel.pack(fill=tk.X, padx=16, pady=(0, 14))

        header_row = tk.Frame(self.alarm_panel, bg=BG_PANEL)
        header_row.pack(fill=tk.X, pady=(0, 8))

        tk.Label(
            header_row,
            text="ALARMS",
            font=("Helvetica", 9, "bold"),
            bg=BG_PANEL,
            fg=DATE_TEXT,
        ).pack(side=tk.LEFT)

        self.add_alarm_button = tk.Button(
            header_row,
            text="+ Add",
            command=self.add_alarm_slot,
            font=("Helvetica", 8, "bold"),
            relief="flat",
            bd=0,
            padx=7,
            pady=1,
        )
        self.add_alarm_button.bind("<Enter>", on_btn_enter)
        self.add_alarm_button.bind("<Leave>", on_btn_leave)
        set_button_style(self.add_alarm_button, BTN_SECONDARY_BG, BTN_SECONDARY_HOVER, fg=ENTRY_FG, enabled=True)
        self.add_alarm_button.pack(side=tk.LEFT, padx=(8, 0))

        self.status_label = tk.Label(
            header_row,
            text="Off",
            font=("Helvetica", 9, "bold"),
            bg=BG_PANEL,
            fg=DATE_TEXT,
        )
        self.status_label.pack(side=tk.RIGHT)

        self.alarms_container = tk.Frame(self.alarm_panel, bg=BG_PANEL)
        self.alarms_container.pack(fill=tk.X)

        primary = self._create_alarm_slot(removable=False)
        self.alarm_time = primary.alarm_time
        self.alarm_active = primary.alarm_active
        self.confirmed_alarm_time = primary.confirmed_alarm_time
        self.confirmed_alarm_24 = primary.confirmed_alarm_24
        self.alarm_entry = primary.entry
        self.alarm_button = primary.toggle_button
        self.confirm_button = primary.confirm_button

        tk.Frame(self.alarm_panel, bg=BORDER_PANEL, height=1).pack(fill=tk.X, pady=(10, 8))

        timer_header_row = tk.Frame(self.alarm_panel, bg=BG_PANEL)
        timer_header_row.pack(fill=tk.X, pady=(0, 6))

        tk.Label(
            timer_header_row,
            text="30-MIN TIMER",
            font=("Helvetica", 9, "bold"),
            bg=BG_PANEL,
            fg=DATE_TEXT,
        ).pack(side=tk.LEFT)

        self.timer_count_label = tk.Label(
            timer_header_row,
            text="Today: 0",
            font=("Helvetica", 9, "bold"),
            bg=BG_PANEL,
            fg=DATE_TEXT,
        )
        self.timer_count_label.pack(side=tk.RIGHT)

        timer_row = tk.Frame(self.alarm_panel, bg=BG_PANEL)
        timer_row.pack(fill=tk.X)

        self.timer_status_label = tk.Label(
            timer_row,
            text="Off",
            font=("Helvetica", 10, "bold"),
            bg=BG_PANEL,
            fg=DATE_TEXT,
        )
        self.timer_status_label.pack(side=tk.LEFT)

        self.timer_button = tk.Button(
            timer_row,
            text="30m Timer",
            command=self.toggle_timer,
            font=("Helvetica", 10, "bold"),
            relief="flat",
            bd=0,
            padx=14,
            pady=5,
        )
        self.timer_button.bind("<Enter>", on_btn_enter)
        self.timer_button.bind("<Leave>", on_btn_leave)
        set_button_style(self.timer_button, BTN_TIMER_BG, BTN_TIMER_HOVER, enabled=True)
        self.timer_button.pack(side=tk.RIGHT)

    def draw_static_face(self):
        """Draw the static bezel, dial, ticks, and numerals once."""
        c = self.canvas
        c.create_oval(
            CX - BEZEL_RADIUS + 4, CY - BEZEL_RADIUS + 6,
            CX + BEZEL_RADIUS + 4, CY + BEZEL_RADIUS + 6,
            fill=SHADOW_COLOR, outline="", tags="static",
        )
        c.create_oval(
            CX - BEZEL_RADIUS, CY - BEZEL_RADIUS,
            CX + BEZEL_RADIUS, CY + BEZEL_RADIUS,
            fill=BEZEL_MID, outline=BEZEL_OUTER, width=3, tags=("static", "bezel"),
        )
        c.create_oval(
            CX - DIAL_RADIUS, CY - DIAL_RADIUS,
            CX + DIAL_RADIUS, CY + DIAL_RADIUS,
            fill=DIAL_BG, outline=BEZEL_HIGHLIGHT, width=2, tags=("static", "dial_face"),
        )
        c.create_oval(
            CX - 144, CY - 144,
            CX + 144, CY + 144,
            fill="", outline=DIAL_INNER_RING, width=1, tags="static",
        )

        for i in range(60):
            angle = math.radians(90 - i * 6)
            cos_a = math.cos(angle)
            sin_a = math.sin(angle)
            r_outer = 143
            if i % 15 == 0:
                r_inner = 126
                width = 3.5
                color = TICK_CARDINAL
            elif i % 5 == 0:
                r_inner = 130
                width = 2.5
                color = TICK_MAJOR
            else:
                r_inner = 137
                width = 1.2
                color = TICK_MINOR
            c.create_line(
                CX + r_outer * cos_a, CY - r_outer * sin_a,
                CX + r_inner * cos_a, CY - r_inner * sin_a,
                width=width, fill=color, capstyle=tk.ROUND, tags="static",
            )

        for i in range(12):
            angle = math.radians(90 - i * 30)
            num_r = 108
            nx = CX + num_r * math.cos(angle)
            ny = CY - num_r * math.sin(angle)
            is_cardinal = (i % 3 == 0)
            font = ("Helvetica", 16, "bold") if is_cardinal else ("Helvetica", 14, "bold")
            color = NUMERAL_CARDINAL if is_cardinal else NUMERAL_COLOR
            c.create_text(nx, ny, text=str(12 if i == 0 else i), font=font, fill=color, tags="static")

        draw_rounded_rect(
            c, CX - 72, CY + 34, CX + 72, CY + 70,
            radius=14, fill=PILL_BG, outline=PILL_BORDER, width=1, tags="static",
        )

    def _safe_bell(self):
        self.bell_count += 1
        try:
            self.root.bell()
        except tk.TclError:
            pass

    def start_flashing(self, flash_bg=DIAL_FLASH_BG, flash_rim=DIAL_FLASH_RIM):
        """Continuously pulse the dial and bezel while an alert modal is open."""
        self.stop_flashing(reset_face=False)
        self._flash_colors = (flash_bg, flash_rim)
        self._flash_lit = False
        self._flash_step()

    def _flash_step(self):
        if not self._running or not self.active_alerts:
            self.stop_flashing(reset_face=True)
            return
        self._flash_lit = not self._flash_lit
        flash_bg, flash_rim = self._flash_colors
        self.canvas.itemconfig(
            "dial_face",
            fill=flash_bg if self._flash_lit else DIAL_BG,
            outline=flash_rim if self._flash_lit else BEZEL_HIGHLIGHT,
        )
        self.canvas.itemconfig(
            "bezel",
            outline=flash_rim if self._flash_lit else BEZEL_OUTER,
        )
        self.flash_after_id = self.root.after(ALERT_FLASH_INTERVAL_MS, self._flash_step)

    def stop_flashing(self, reset_face=True):
        """Stop pulsing the dial and optionally restore default colors."""
        if self.flash_after_id is not None:
            try:
                self.root.after_cancel(self.flash_after_id)
            except tk.TclError:
                pass
            self.flash_after_id = None
        self._flash_lit = False
        if reset_face:
            try:
                self.canvas.itemconfig("dial_face", fill=DIAL_BG, outline=BEZEL_HIGHLIGHT)
                self.canvas.itemconfig("bezel", outline=BEZEL_OUTER)
            except tk.TclError:
                pass

    def trigger_alert(
        self,
        kind,
        title,
        message,
        subtitle="",
        flash_bg=DIAL_FLASH_BG,
        flash_rim=DIAL_FLASH_RIM,
        display_label="",
        alarm_slot=None,
    ):
        """Trigger audible noise, dial pulsing, in-window stop controls, and an always-on-top alert."""
        self._safe_bell()
        self.sound_player.start()

        accent = ALARM_ACCENT if kind == "alarm" else TIMER_ACCENT
        offset = len(self.active_alerts) * 28
        modal = self.modal_factory(
            root=self.root,
            kind=kind,
            title=title,
            message=message,
            subtitle=subtitle,
            accent_color=accent,
            on_dismiss=self._on_alert_dismissed,
            on_snooze=(self.snooze_active_alarm if kind == "alarm" else None),
            offset=offset,
        )
        self.active_alerts.append(modal)
        self._alert_meta[modal] = {
            "kind": kind,
            "display_label": display_label,
            "flash_bg": flash_bg,
            "flash_rim": flash_rim,
            "alarm_slot": alarm_slot,
        }
        self.start_flashing(flash_bg=flash_bg, flash_rim=flash_rim)
        self._refresh_alert_ui()
        return modal

    def _get_active_alert_by_kind(self, kind):
        for modal in reversed(self.active_alerts):
            if getattr(modal, "kind", None) == kind:
                return modal
        return None

    def _refresh_alert_ui(self):
        """Sync the in-window alert banner and panel status labels with active alerts."""
        if not self._running:
            return
        if self.active_alerts:
            top_modal = self.active_alerts[-1]
            meta = self._alert_meta.get(top_modal, {})
            kind = meta.get("kind", getattr(top_modal, "kind", "alarm"))
            display_label = meta.get("display_label", "")
            extra_count = len(self.active_alerts) - 1
            extra_suffix = f"  (+{extra_count} more)" if extra_count > 0 else ""

            if kind == "alarm":
                bg_color = ALERT_BANNER_ALARM_BG
                border_color = ALARM_ACCENT
                title_fg = ALERT_TITLE_ALARM_FG
                title_base = f"ALARM RINGING  ·  {display_label}" if display_label else "ALARM RINGING"
                btn_text = "Turn Off Alarm"
                show_snooze = True
            else:
                bg_color = ALERT_BANNER_TIMER_BG
                border_color = TIMER_ACCENT
                title_fg = ALERT_TITLE_TIMER_FG
                title_base = "30-MIN TIMER COMPLETE"
                btn_text = "Turn Off Timer"
                show_snooze = False

            self.alert_banner.config(bg=bg_color, highlightbackground=border_color)
            self.alert_banner_title.config(text=f"{title_base}{extra_suffix}", bg=bg_color, fg=title_fg)
            self.alert_banner_actions.config(bg=bg_color)
            self.alert_banner_hint.config(bg=bg_color)
            self.turn_off_alert_button.config(text=btn_text)

            if show_snooze:
                self.snooze_alert_button.pack(side=tk.LEFT, padx=(8, 0))
            else:
                self.snooze_alert_button.pack_forget()

            if not self.alert_banner_visible:
                self.alert_banner.pack(before=self.alarm_panel, fill=tk.X, padx=16, pady=(0, 10))
                self.alert_banner_visible = True
        else:
            if self.alert_banner_visible:
                self.alert_banner.pack_forget()
                self.alert_banner_visible = False

        self.update_status_label()
        self.update_timer_status_label()

    def turn_off_top_alert(self):
        """Turn off the active alert from the main clock window."""
        if self.active_alerts:
            self.active_alerts[-1].dismiss()
        else:
            self.sound_player.stop()
            self.stop_flashing(reset_face=True)
            self._refresh_alert_ui()

    def turn_off_all_alerts(self):
        """Dismiss every active alert and silence audio/flashing immediately."""
        for modal in list(reversed(self.active_alerts)):
            modal.dismiss()
        if not self.active_alerts:
            self.sound_player.stop()
            self.stop_flashing(reset_face=True)
            self._refresh_alert_ui()

    def _choose_snooze_slot(self, preferred_slot=None):
        if (
            preferred_slot is not None
            and preferred_slot in self.alarm_slots
            and not (preferred_slot.alarm_active.get() and preferred_slot.confirmed_alarm_24.get())
        ):
            return preferred_slot
        for slot in self.alarm_slots:
            if not slot.alarm_active.get():
                return slot
        if len(self.alarm_slots) < MAX_ALARMS:
            return self.add_alarm_slot(auto_arm=False)
        return self.primary_alarm

    def snooze_active_alarm(self, modal=None, minutes=SNOOZE_DURATION_MINUTES):
        """Silence the active alarm alert and re-arm its alarm slot for `minutes` from now."""
        target_modal = modal if modal is not None else self._get_active_alert_by_kind("alarm")
        preferred_slot = None
        if target_modal is not None:
            preferred_slot = self._alert_meta.get(target_modal, {}).get("alarm_slot")
            target_modal.dismiss()

        slot = self._choose_snooze_slot(preferred_slot)
        snooze_epoch = self.wall_clock() + max(1, int(minutes)) * 60
        snooze_local = self.localtime_fn(snooze_epoch)
        time_24 = f"{snooze_local.tm_hour:02d}:{snooze_local.tm_min:02d}"
        display_str = format_display_time(time_24)

        slot.alarm_active.set(True)
        slot.alarm_snoozed = True
        slot.alarm_target_time = snooze_epoch
        slot.confirmed_alarm_time.set(display_str)
        slot.confirmed_alarm_24.set(time_24)
        slot.alarm_time.set(display_str)
        slot.entry.config(state="normal", fg=ENTRY_FG)
        slot.toggle_button.config(text="Cancel")
        set_button_style(slot.toggle_button, BTN_DANGER_BG, BTN_DANGER_HOVER, enabled=True)
        set_button_style(slot.confirm_button, BTN_CONFIRM_BG, BTN_CONFIRM_HOVER, enabled=True)
        self.update_status_label()
        return display_str

    def _on_root_escape(self, _event=None):
        if not self.active_alerts:
            return
        top_modal = self.active_alerts[-1]
        if getattr(top_modal, "escape_enabled", True):
            top_modal.dismiss()

    def _on_alert_dismissed(self, modal):
        if modal in self.active_alerts:
            self.active_alerts.remove(modal)
        self._alert_meta.pop(modal, None)
        if not self._running:
            return
        if self.active_alerts:
            top_modal = self.active_alerts[-1]
            meta = self._alert_meta.get(top_modal, {})
            self.start_flashing(
                flash_bg=meta.get("flash_bg", DIAL_FLASH_BG),
                flash_rim=meta.get("flash_rim", DIAL_FLASH_RIM),
            )
            top_modal.bring_to_front(force_focus=True)
        else:
            self.sound_player.stop()
            self.stop_flashing(reset_face=True)
        self._refresh_alert_ui()

    def tick(self):
        """Run a single clock redraw and alarm/timer trigger check."""
        now_epoch = self.wall_clock()
        current_time = self.localtime_fn(now_epoch)
        today_key = get_today_key(current_time)
        self.update_window_title(current_time)
        if today_key != self.timer_count_date:
            self.timer_count_date = today_key
            self.timer_counts.clear()
            self.timer_counts.update(load_timer_counts(self.stats_path))
            self.update_timer_count_label()

        hours = current_time.tm_hour % 12 or 12
        minutes = current_time.tm_min
        seconds = current_time.tm_sec

        c = self.canvas
        c.delete("dynamic")

        date_str = f"{time.strftime('%a', current_time)} · {time.strftime('%b %d', current_time)}".upper()
        c.create_text(
            CX, CY - 52, text=date_str,
            font=("Helvetica", 9, "bold"), fill=DATE_TEXT, tags="dynamic",
        )

        # Active 30-minute timer countdown badge & progress arc on dial
        timer_triggered = False
        if self.timer_end_time is not None:
            remaining = self.timer_end_time - self.monotonic_clock()
            if remaining <= 0:
                timer_triggered = True
            else:
                remaining_str = format_timer_remaining(remaining)
                self.timer_status_label.config(text=f"Running · {remaining_str}", fg=TIMER_ACCENT)
                fraction = min(1.0, remaining / TIMER_DURATION_SECONDS)
                if fraction >= 0.999:
                    c.create_oval(
                        CX - 144, CY - 144, CX + 144, CY + 144,
                        fill="", outline=TIMER_ACCENT, width=2.5, tags="dynamic",
                    )
                elif fraction > 0:
                    c.create_arc(
                        CX - 144, CY - 144, CX + 144, CY + 144,
                        start=90, extent=360 * fraction,
                        style=tk.ARC, outline=TIMER_ACCENT, width=2.5, tags="dynamic",
                    )
                c.create_text(
                    CX, CY - 34, text=f"TIMER  {remaining_str}",
                    font=("Helvetica", 8, "bold"), fill=TIMER_ACCENT, tags="dynamic",
                )
        elif self._get_active_alert_by_kind("timer") is not None:
            c.create_text(
                CX, CY - 34, text="TIMER COMPLETE",
                font=("Helvetica", 8, "bold"), fill=TIMER_ACCENT, tags="dynamic",
            )

        period = "AM" if current_time.tm_hour < 12 else "PM"
        digital_str = f"{hours}:{minutes:02d} {period}"
        c.create_text(
            CX, CY + 52, text=digital_str,
            font=("Helvetica", 17, "bold"), fill=DIGITAL_TEXT, tags="dynamic",
        )

        armed_slots = self._get_armed_alarm_slots()
        if armed_slots:
            for slot in armed_slots:
                ah, am = map(int, slot.confirmed_alarm_24.get().split(":"))
                alarm_angle = math.radians(90 - ((ah % 12) + am / 60.0) * 30)
                dx = math.cos(alarm_angle)
                dy = -math.sin(alarm_angle)
                px, py = -dy, dx
                tip_r = 136
                base_r = 147
                half_w = 5
                marker_pts = [
                    CX + dx * tip_r, CY + dy * tip_r,
                    CX + dx * base_r + px * half_w, CY + dy * base_r + py * half_w,
                    CX + dx * base_r - px * half_w, CY + dy * base_r - py * half_w,
                ]
                c.create_polygon(marker_pts, fill=ALARM_ACCENT, outline="", tags="dynamic")
            next_slot = armed_slots[0]
            badge_prefix = "SNOOZE" if next_slot.alarm_snoozed else "ALARM"
            extra_count = len(armed_slots) - 1
            extra_suffix = f"  (+{extra_count})" if extra_count > 0 else ""
            c.create_text(
                CX, CY + 82,
                text=f"{badge_prefix}  {next_slot.confirmed_alarm_time.get()}{extra_suffix}",
                font=("Helvetica", 8, "bold"), fill=ALARM_ACCENT, tags="dynamic",
            )
        elif self._get_active_alert_by_kind("alarm") is not None:
            c.create_text(
                CX, CY + 82, text="ALARM RINGING",
                font=("Helvetica", 8, "bold"), fill=ALARM_ACCENT, tags="dynamic",
            )

        hour_angle = math.radians(90 - (hours + minutes / 60.0 + seconds / 3600.0) * 30)
        minute_angle = math.radians(90 - (minutes + seconds / 60.0) * 6)
        second_angle = math.radians(90 - seconds * 6)

        hour_shadow = hand_polygon_points(CX, CY, hour_angle, 84, 18, 5.5, 3.5, 1.8, 2, 3)
        hour_pts = hand_polygon_points(CX, CY, hour_angle, 84, 18, 5.5, 3.5, 1.8)
        c.create_polygon(hour_shadow, fill=HAND_SHADOW, outline="", tags="dynamic")
        c.create_polygon(hour_pts, fill=HOUR_HAND_COLOR, outline="", tags="dynamic")

        min_shadow = hand_polygon_points(CX, CY, minute_angle, 122, 22, 4.2, 2.6, 1.2, 2, 3)
        min_pts = hand_polygon_points(CX, CY, minute_angle, 122, 22, 4.2, 2.6, 1.2)
        c.create_polygon(min_shadow, fill=HAND_SHADOW, outline="", tags="dynamic")
        c.create_polygon(min_pts, fill=MINUTE_HAND_COLOR, outline="", tags="dynamic")

        sx1 = CX - 28 * math.cos(second_angle)
        sy1 = CY + 28 * math.sin(second_angle)
        sx2 = CX + 132 * math.cos(second_angle)
        sy2 = CY - 132 * math.sin(second_angle)
        c.create_line(sx1 + 2, sy1 + 3, sx2 + 2, sy2 + 3, width=1.8, fill=HAND_SHADOW, tags="dynamic")
        c.create_line(sx1, sy1, sx2, sy2, width=1.8, fill=SECOND_HAND_COLOR, capstyle=tk.ROUND, tags="dynamic")

        cw_x = CX - 20 * math.cos(second_angle)
        cw_y = CY + 20 * math.sin(second_angle)
        c.create_oval(
            cw_x - 3.5, cw_y - 3.5, cw_x + 3.5, cw_y + 3.5,
            fill=SECOND_HAND_COLOR, outline="", tags="dynamic",
        )
        c.create_oval(
            CX - 8, CY - 8, CX + 8, CY + 8,
            fill=BEZEL_MID, outline=TICK_MAJOR, width=1.5, tags="dynamic",
        )
        c.create_oval(
            CX - 4, CY - 4, CX + 4, CY + 4,
            fill=SECOND_HAND_COLOR, outline="", tags="dynamic",
        )

        triggered_at = f"{hours}:{minutes:02d}:{seconds:02d} {period}"

        # Check alarm triggers (timestamp-based so skipping seconds == 0 never misses)
        for slot in list(self.alarm_slots):
            if should_trigger_alarm(slot.alarm_active.get(), slot.alarm_target_time, now_epoch):
                triggered_display = slot.confirmed_alarm_time.get()
                self.toggle_alarm_slot(slot)  # Disable first to prevent re-triggering
                self.trigger_alert(
                    kind="alarm",
                    title="Alarm",
                    message=f"Alarm triggered at {triggered_display}!",
                    subtitle=f"Triggered at {triggered_at}",
                    flash_bg=DIAL_FLASH_BG,
                    flash_rim=DIAL_FLASH_RIM,
                    display_label=triggered_display,
                    alarm_slot=slot,
                )

        # Check 30-minute timer trigger
        if timer_triggered:
            self.stop_timer()
            self.timer_count_date = today_key
            new_count = increment_today_timer_count(self.timer_counts, self.timer_count_date, self.stats_path)
            self.update_timer_count_label()
            self.trigger_alert(
                kind="timer",
                title="30-Minute Timer",
                message="30-minute timer finished!",
                subtitle=f"Triggered at {triggered_at}  ·  Completed today: {new_count}",
                flash_bg=DIAL_TIMER_FLASH_BG,
                flash_rim=DIAL_TIMER_FLASH_RIM,
            )

    def update_window_title(self, current_time=None):
        """Update the window title bar when the calendar date changes."""
        t = current_time or self.localtime_fn(self.wall_clock())
        date_key = get_today_key(t)
        if date_key != self._title_date:
            self._title_date = date_key
            self.root.title(format_window_title(t))

    def update_clock(self):
        """Scheduled 200ms loop that survives transient errors and never stalls."""
        if not self._running:
            return
        try:
            self.tick()
        finally:
            if self._running:
                self._tick_after_id = self.root.after(200, self.update_clock)

    def _create_alarm_slot(self, removable=False):
        slot_id = self._next_alarm_slot_id
        self._next_alarm_slot_id += 1
        slot = AlarmSlot(
            slot_id=slot_id,
            root=self.root,
            parent=self.alarms_container,
            removable=removable,
            on_toggle=self.toggle_alarm_slot,
            on_confirm=self.confirm_alarm_slot,
            on_remove=self.remove_alarm_slot,
            on_focus_in=self._on_slot_entry_focus_in,
            on_focus_out=self._on_slot_entry_focus_out,
            on_key_release=self._sync_slot_entry_style,
        )
        pady = (6, 0) if self.alarm_slots else (0, 0)
        slot.row_frame.pack(fill=tk.X, pady=pady)
        self.alarm_slots.append(slot)
        self._update_add_alarm_button()
        return slot

    def _update_add_alarm_button(self):
        can_add = len(self.alarm_slots) < MAX_ALARMS
        set_button_style(
            self.add_alarm_button,
            BTN_SECONDARY_BG,
            BTN_SECONDARY_HOVER,
            fg=ENTRY_FG,
            enabled=can_add,
        )

    def add_alarm_slot(self, auto_arm=True):
        """Add an additional alarm row (up to MAX_ALARMS) and optionally arm it for immediate input."""
        if len(self.alarm_slots) >= MAX_ALARMS:
            return None
        slot = self._create_alarm_slot(removable=True)
        if auto_arm:
            self.toggle_alarm_slot(slot)
        else:
            self.update_status_label()
        return slot

    def remove_alarm_slot(self, slot):
        """Remove a removable additional alarm row and cancel it if armed."""
        if not slot.removable or slot not in self.alarm_slots:
            return
        slot.alarm_active.set(False)
        slot.alarm_snoozed = False
        slot.alarm_target_time = None
        slot.confirmed_alarm_time.set("")
        slot.confirmed_alarm_24.set("")
        self.alarm_slots.remove(slot)
        try:
            slot.row_frame.destroy()
        except tk.TclError:
            pass
        self.root.focus_set()
        self._update_add_alarm_button()
        self.update_status_label()

    def _get_armed_alarm_slots(self):
        armed = [
            slot for slot in self.alarm_slots
            if slot.alarm_active.get() and slot.confirmed_alarm_24.get()
        ]
        armed.sort(key=lambda s: (s.alarm_target_time is None, s.alarm_target_time or 0.0))
        return armed

    def update_status_label(self):
        """Update the alarm status text in the control panel."""
        armed_slots = self._get_armed_alarm_slots()
        ringing_alarm = self._get_active_alert_by_kind("alarm")
        if ringing_alarm is not None:
            display_label = self._alert_meta.get(ringing_alarm, {}).get("display_label", "")
            text = f"Ringing · {display_label}" if display_label else "Ringing"
            self.status_label.config(text=text, fg=ALARM_ACCENT)
        elif len(armed_slots) == 1:
            slot = armed_slots[0]
            prefix = "Snoozed" if slot.alarm_snoozed else "Active"
            self.status_label.config(text=f"{prefix} · {slot.confirmed_alarm_time.get()}", fg=ALARM_ACCENT)
        elif len(armed_slots) > 1:
            next_slot = armed_slots[0]
            self.status_label.config(
                text=f"{len(armed_slots)} Active · Next {next_slot.confirmed_alarm_time.get()}",
                fg=ALARM_ACCENT,
            )
        elif any(slot.alarm_active.get() for slot in self.alarm_slots):
            self.status_label.config(text="Enter time & confirm", fg=NUMERAL_COLOR)
        else:
            self.status_label.config(text="Off", fg=DATE_TEXT)

    def update_timer_status_label(self):
        """Update the 30-minute timer status text when idle or alerting."""
        if self.timer_end_time is not None:
            remaining = max(0.0, self.timer_end_time - self.monotonic_clock())
            self.timer_status_label.config(
                text=f"Running · {format_timer_remaining(remaining)}",
                fg=TIMER_ACCENT,
            )
        elif self._get_active_alert_by_kind("timer") is not None:
            self.timer_status_label.config(text="Complete · Ringing", fg=TIMER_ACCENT)
        else:
            self.timer_status_label.config(text="Off", fg=DATE_TEXT)

    def _sync_slot_entry_style(self, slot, _event=None):
        if str(slot.entry["state"]) != "normal":
            return
        fg = ENTRY_PLACEHOLDER_FG if slot.alarm_time.get() == PLACEHOLDER else ENTRY_FG
        slot.entry.config(fg=fg)

    def _on_slot_entry_focus_in(self, slot, _event):
        if str(slot.entry["state"]) != "normal":
            return
        if slot.alarm_time.get() == PLACEHOLDER:
            slot.entry.delete(0, tk.END)
        slot.entry.config(fg=ENTRY_FG)

    def _on_slot_entry_focus_out(self, slot, _event):
        if str(slot.entry["state"]) != "normal":
            return
        if not slot.alarm_time.get().strip():
            slot.alarm_time.set(PLACEHOLDER)
            slot.entry.config(fg=ENTRY_PLACEHOLDER_FG)
        else:
            self._sync_slot_entry_style(slot)

    def _sync_alarm_entry_style(self, _event=None):
        self._sync_slot_entry_style(self.primary_alarm, _event)

    def on_entry_focus_in(self, _event):
        self._on_slot_entry_focus_in(self.primary_alarm, _event)

    def on_entry_focus_out(self, _event):
        self._on_slot_entry_focus_out(self.primary_alarm, _event)

    def toggle_alarm_slot(self, slot):
        if slot.alarm_active.get():
            slot.alarm_active.set(False)
            slot.alarm_snoozed = False
            slot.alarm_target_time = None
            slot.confirmed_alarm_time.set("")
            slot.confirmed_alarm_24.set("")
            slot.alarm_time.set(PLACEHOLDER)
            slot.entry.config(state="disabled", fg=ENTRY_PLACEHOLDER_FG)
            self.root.focus_set()
            slot.toggle_button.config(text="Set Alarm")
            set_button_style(slot.toggle_button, BTN_PRIMARY_BG, BTN_PRIMARY_HOVER, enabled=True)
            set_button_style(slot.confirm_button, BTN_CONFIRM_BG, BTN_CONFIRM_HOVER, enabled=False)
        else:
            slot.alarm_active.set(True)
            slot.alarm_snoozed = False
            slot.alarm_target_time = None
            slot.toggle_button.config(text="Cancel")
            set_button_style(slot.toggle_button, BTN_DANGER_BG, BTN_DANGER_HOVER, enabled=True)
            set_button_style(slot.confirm_button, BTN_CONFIRM_BG, BTN_CONFIRM_HOVER, enabled=True)
            if slot.alarm_time.get() == PLACEHOLDER:
                slot.alarm_time.set("")
            slot.entry.config(state="normal", fg=ENTRY_FG)
            slot.entry.focus_set()
        self.update_status_label()

    def toggle_alarm(self):
        self.toggle_alarm_slot(self.primary_alarm)

    def confirm_alarm_slot(self, slot, _event=None):
        if not slot.alarm_active.get():
            return
        time_str = slot.alarm_time.get().strip()
        is_valid, time_24, error_message = validate_time_format(time_str)
        if is_valid:
            display_str = format_display_time(time_24)
            slot.alarm_snoozed = False
            slot.alarm_time.set(display_str)
            slot.entry.config(fg=ENTRY_FG)
            slot.confirmed_alarm_time.set(display_str)
            slot.confirmed_alarm_24.set(time_24)
            slot.alarm_target_time = compute_next_alarm_timestamp(time_24, self.wall_clock())
            self.update_status_label()
            self.info_dialog_fn("Alarm Set", f"Alarm set for {display_str}", parent=self.root)
        else:
            self.error_dialog_fn("Invalid Time", error_message, parent=self.root)
            slot.alarm_time.set("")
            slot.entry.config(fg=ENTRY_FG)
            slot.entry.focus_set()

    def confirm_alarm(self, _event=None):
        self.confirm_alarm_slot(self.primary_alarm, _event)

    def update_timer_count_label(self):
        """Update the daily 30-minute timer count display in the control panel."""
        count = self.timer_counts.get(self.timer_count_date, 0)
        self.timer_count_label.config(
            text=f"Today: {count}",
            fg=TIMER_ACCENT if count > 0 else DATE_TEXT,
        )

    def stop_timer(self):
        """Cancel or reset the 30-minute timer."""
        self.timer_end_time = None
        self.timer_button.config(text="30m Timer")
        set_button_style(self.timer_button, BTN_TIMER_BG, BTN_TIMER_HOVER, enabled=True)
        self.update_timer_status_label()

    def toggle_timer(self):
        """Start or cancel the 30-minute countdown timer."""
        if self.timer_end_time is not None:
            self.stop_timer()
        else:
            self.timer_end_time = self.monotonic_clock() + TIMER_DURATION_SECONDS
            self.timer_button.config(text="Cancel 30m")
            set_button_style(self.timer_button, BTN_DANGER_BG, BTN_DANGER_HOVER, enabled=True)
            self.timer_status_label.config(
                text=f"Running · {format_timer_remaining(TIMER_DURATION_SECONDS)}",
                fg=TIMER_ACCENT,
            )

    def on_close(self):
        """Cleanly cancel timers, stop audio, and close the application."""
        self._running = False
        if self._tick_after_id is not None:
            try:
                self.root.after_cancel(self._tick_after_id)
            except tk.TclError:
                pass
            self._tick_after_id = None
        self.stop_flashing(reset_face=False)
        self.sound_player.stop()
        for modal in list(self.active_alerts):
            modal.dismiss()
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def run(self):
        self.root.mainloop()


def main():
    app = AnalogClockApp()
    app.run()


if __name__ == "__main__":
    main()
