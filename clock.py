#!/usr/bin/python3
import json
import math
import os
import time
import tkinter as tk
from tkinter import messagebox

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
DIAL_FLASH_BG = "#451a03"
DIAL_FLASH_RIM = "#f59e0b"
DIAL_TIMER_FLASH_BG = "#042f2e"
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
BTN_DISABLED_BG = "#1e293b"
BTN_DISABLED_FG = "#475569"

PLACEHOLDER = "HH:MM AM/PM"
TIMER_DURATION_SECONDS = 30 * 60
TIMER_STATS_FILE = os.path.join(
    os.path.dirname(os.path.realpath(__file__)),
    ".clock_timer_counts.json",
)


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


def format_timer_remaining(seconds_left):
    """Format remaining seconds as MM:SS."""
    total = max(0, int(math.ceil(seconds_left)))
    mins, secs = divmod(total, 60)
    return f"{mins:02d}:{secs:02d}"


def get_today_key(current_time=None):
    """Return the local calendar date key as YYYY-MM-DD."""
    return time.strftime("%Y-%m-%d", current_time or time.localtime())


def load_timer_counts(stats_path=None):
    """Load daily 30-minute timer start counts from disk."""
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
    """Persist daily 30-minute timer start counts to disk."""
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
    """Increment and persist today's 30-minute timer start count."""
    key = today_key or get_today_key()
    disk_counts = load_timer_counts(stats_path)
    merged = dict(disk_counts)
    merged[key] = max(merged.get(key, 0), counts.get(key, 0)) + 1
    counts.clear()
    counts.update(merged)
    save_timer_counts(counts, stats_path)
    return counts[key]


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


def draw_static_face():
    """Draw the static bezel, dial, ticks, and numerals once."""
    # Soft drop shadow behind bezel
    canvas.create_oval(
        CX - BEZEL_RADIUS + 4, CY - BEZEL_RADIUS + 6,
        CX + BEZEL_RADIUS + 4, CY + BEZEL_RADIUS + 6,
        fill=SHADOW_COLOR, outline="", tags="static"
    )

    # Metallic outer bezel
    canvas.create_oval(
        CX - BEZEL_RADIUS, CY - BEZEL_RADIUS,
        CX + BEZEL_RADIUS, CY + BEZEL_RADIUS,
        fill=BEZEL_MID, outline=BEZEL_OUTER, width=3, tags=("static", "bezel")
    )

    # Inner dial face (exact 150px radius -> 300px diameter)
    canvas.create_oval(
        CX - DIAL_RADIUS, CY - DIAL_RADIUS,
        CX + DIAL_RADIUS, CY + DIAL_RADIUS,
        fill=DIAL_BG, outline=BEZEL_HIGHLIGHT, width=2, tags=("static", "dial_face")
    )

    # Subtle inner chapter ring
    canvas.create_oval(
        CX - 144, CY - 144,
        CX + 144, CY + 144,
        fill="", outline=DIAL_INNER_RING, width=1, tags="static"
    )

    # 60 minute/second ticks & emphasized hour markers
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

        canvas.create_line(
            CX + r_outer * cos_a, CY - r_outer * sin_a,
            CX + r_inner * cos_a, CY - r_inner * sin_a,
            width=width, fill=color, capstyle=tk.ROUND, tags="static"
        )

    # Hour numerals
    for i in range(12):
        angle = math.radians(90 - i * 30)
        num_r = 108
        nx = CX + num_r * math.cos(angle)
        ny = CY - num_r * math.sin(angle)
        is_cardinal = (i % 3 == 0)
        font = ("Helvetica", 16, "bold") if is_cardinal else ("Helvetica", 14, "bold")
        color = NUMERAL_CARDINAL if is_cardinal else NUMERAL_COLOR
        canvas.create_text(nx, ny, text=str(12 if i == 0 else i), font=font, fill=color, tags="static")

    # Recessed digital time pill background
    draw_rounded_rect(
        canvas, CX - 72, CY + 34, CX + 72, CY + 70,
        radius=14, fill=PILL_BG, outline=PILL_BORDER, width=1, tags="static"
    )


flash_after_id = None
timer_end_time = None
timer_counts = load_timer_counts()
timer_count_date = get_today_key()


def flash_clock(count=0, flash_bg=DIAL_FLASH_BG, flash_rim=DIAL_FLASH_RIM):
    """Pulse the dial and bezel when an alarm or timer triggers."""
    global flash_after_id
    if count == 0 and flash_after_id is not None:
        root.after_cancel(flash_after_id)
        flash_after_id = None
    if count < 8:
        lit = (count % 2 == 0)
        canvas.itemconfig("dial_face", fill=flash_bg if lit else DIAL_BG,
                          outline=flash_rim if lit else BEZEL_HIGHLIGHT)
        canvas.itemconfig("bezel", outline=flash_rim if lit else BEZEL_OUTER)
        flash_after_id = root.after(350, flash_clock, count + 1, flash_bg, flash_rim)
    else:
        flash_after_id = None
        canvas.itemconfig("dial_face", fill=DIAL_BG, outline=BEZEL_HIGHLIGHT)
        canvas.itemconfig("bezel", outline=BEZEL_OUTER)


def update_clock():
    global timer_count_date
    current_time = time.localtime()
    today_key = get_today_key(current_time)
    if today_key != timer_count_date:
        timer_count_date = today_key
        timer_counts.clear()
        timer_counts.update(load_timer_counts())
        update_timer_count_label()

    hours = current_time.tm_hour % 12 or 12
    minutes = current_time.tm_min
    seconds = current_time.tm_sec

    canvas.delete("dynamic")

    # Date readout in upper dial
    date_str = f"{time.strftime('%a', current_time)} · {time.strftime('%b %d', current_time)}".upper()
    canvas.create_text(
        CX, CY - 52, text=date_str,
        font=("Helvetica", 9, "bold"), fill=DATE_TEXT, tags="dynamic"
    )

    # Active 30-minute timer countdown badge & progress arc on dial
    timer_triggered = False
    if timer_end_time is not None:
        remaining = timer_end_time - time.monotonic()
        if remaining <= 0:
            timer_triggered = True
        else:
            remaining_str = format_timer_remaining(remaining)
            timer_status_label.config(text=f"Running · {remaining_str}", fg=TIMER_ACCENT)
            fraction = min(1.0, remaining / TIMER_DURATION_SECONDS)
            if fraction >= 0.999:
                canvas.create_oval(
                    CX - 144, CY - 144, CX + 144, CY + 144,
                    fill="", outline=TIMER_ACCENT, width=2.5, tags="dynamic"
                )
            elif fraction > 0:
                canvas.create_arc(
                    CX - 144, CY - 144, CX + 144, CY + 144,
                    start=90, extent=360 * fraction,
                    style=tk.ARC, outline=TIMER_ACCENT, width=2.5, tags="dynamic"
                )
            canvas.create_text(
                CX, CY - 34, text=f"TIMER  {remaining_str}",
                font=("Helvetica", 8, "bold"), fill=TIMER_ACCENT, tags="dynamic"
            )

    # Digital time readout in lower pill
    period = "AM" if current_time.tm_hour < 12 else "PM"
    digital_str = f"{hours}:{minutes:02d} {period}"
    canvas.create_text(
        CX, CY + 52, text=digital_str,
        font=("Helvetica", 17, "bold"), fill=DIGITAL_TEXT, tags="dynamic"
    )

    # Active alarm visual marker on dial & badge
    alarm_24 = confirmed_alarm_24.get()
    if alarm_active.get() and alarm_24:
        ah, am = map(int, alarm_24.split(":"))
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
        canvas.create_polygon(marker_pts, fill=ALARM_ACCENT, outline="", tags="dynamic")
        canvas.create_text(
            CX, CY + 82, text=f"ALARM  {confirmed_alarm_time.get()}",
            font=("Helvetica", 8, "bold"), fill=ALARM_ACCENT, tags="dynamic"
        )

    # Hand angles (smooth hour & minute progression, crisp second tick)
    hour_angle = math.radians(90 - (hours + minutes / 60.0 + seconds / 3600.0) * 30)
    minute_angle = math.radians(90 - (minutes + seconds / 60.0) * 6)
    second_angle = math.radians(90 - seconds * 6)

    # Hour hand + drop shadow
    hour_shadow = hand_polygon_points(CX, CY, hour_angle, 84, 18, 5.5, 3.5, 1.8, 2, 3)
    hour_pts = hand_polygon_points(CX, CY, hour_angle, 84, 18, 5.5, 3.5, 1.8)
    canvas.create_polygon(hour_shadow, fill=HAND_SHADOW, outline="", tags="dynamic")
    canvas.create_polygon(hour_pts, fill=HOUR_HAND_COLOR, outline="", tags="dynamic")

    # Minute hand + drop shadow
    min_shadow = hand_polygon_points(CX, CY, minute_angle, 122, 22, 4.2, 2.6, 1.2, 2, 3)
    min_pts = hand_polygon_points(CX, CY, minute_angle, 122, 22, 4.2, 2.6, 1.2)
    canvas.create_polygon(min_shadow, fill=HAND_SHADOW, outline="", tags="dynamic")
    canvas.create_polygon(min_pts, fill=MINUTE_HAND_COLOR, outline="", tags="dynamic")

    # Second hand with counterweight tail + drop shadow
    sx1 = CX - 28 * math.cos(second_angle)
    sy1 = CY + 28 * math.sin(second_angle)
    sx2 = CX + 132 * math.cos(second_angle)
    sy2 = CY - 132 * math.sin(second_angle)
    canvas.create_line(sx1 + 2, sy1 + 3, sx2 + 2, sy2 + 3, width=1.8, fill=HAND_SHADOW, tags="dynamic")
    canvas.create_line(sx1, sy1, sx2, sy2, width=1.8, fill=SECOND_HAND_COLOR, capstyle=tk.ROUND, tags="dynamic")

    # Counterweight circle on second hand tail
    cw_x = CX - 20 * math.cos(second_angle)
    cw_y = CY + 20 * math.sin(second_angle)
    canvas.create_oval(cw_x - 3.5, cw_y - 3.5, cw_x + 3.5, cw_y + 3.5,
                       fill=SECOND_HAND_COLOR, outline="", tags="dynamic")

    # Layered center pinion cap
    canvas.create_oval(CX - 8, CY - 8, CX + 8, CY + 8,
                       fill=BEZEL_MID, outline=TICK_MAJOR, width=1.5, tags="dynamic")
    canvas.create_oval(CX - 4, CY - 4, CX + 4, CY + 4,
                       fill=SECOND_HAND_COLOR, outline="", tags="dynamic")

    # Check alarm trigger
    if alarm_active.get() and alarm_24:
        alarm_hour, alarm_minute = map(int, alarm_24.split(":"))
        if current_time.tm_hour == alarm_hour and current_time.tm_min == alarm_minute and seconds == 0:
            triggered_display = confirmed_alarm_time.get()
            toggle_alarm()  # Disable first to prevent re-triggering
            root.bell()
            canvas.itemconfig("dial_face", fill=DIAL_FLASH_BG, outline=DIAL_FLASH_RIM)
            canvas.itemconfig("bezel", outline=DIAL_FLASH_RIM)
            root.update_idletasks()
            messagebox.showinfo("Alarm", f"Alarm triggered at {triggered_display}!")
            flash_clock()

    # Check timer trigger
    if timer_triggered:
        stop_timer()
        root.bell()
        canvas.itemconfig("dial_face", fill=DIAL_TIMER_FLASH_BG, outline=DIAL_TIMER_FLASH_RIM)
        canvas.itemconfig("bezel", outline=DIAL_TIMER_FLASH_RIM)
        root.update_idletasks()
        messagebox.showinfo("Timer", "30-minute timer finished!")
        flash_clock(flash_bg=DIAL_TIMER_FLASH_BG, flash_rim=DIAL_TIMER_FLASH_RIM)

    root.after(200, update_clock)


def update_status_label():
    """Update the alarm status text in the control panel."""
    if not alarm_active.get():
        status_label.config(text="Off", fg=DATE_TEXT)
    elif confirmed_alarm_time.get():
        status_label.config(text=f"Active · {confirmed_alarm_time.get()}", fg=ALARM_ACCENT)
    else:
        status_label.config(text="Enter time & confirm", fg=NUMERAL_COLOR)


def set_button_style(btn, bg, hover_bg, fg="#ffffff", enabled=True):
    """Apply flat modern styling and hover colors to a Tk button."""
    if enabled:
        btn.config(state="normal", bg=bg, fg=fg, activebackground=hover_bg,
                   activeforeground=fg, cursor="hand2")
        btn._normal_bg = bg
        btn._hover_bg = hover_bg
    else:
        btn.config(state="disabled", bg=BTN_DISABLED_BG, fg=BTN_DISABLED_FG,
                   disabledforeground=BTN_DISABLED_FG, cursor="arrow")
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


def on_entry_focus_in(_event):
    if alarm_time.get() == PLACEHOLDER:
        alarm_entry.delete(0, tk.END)
        alarm_entry.config(fg=ENTRY_FG)


def on_entry_focus_out(_event):
    if not alarm_time.get().strip():
        alarm_time.set(PLACEHOLDER)
        alarm_entry.config(fg=ENTRY_PLACEHOLDER_FG)


def toggle_alarm():
    if alarm_active.get():
        alarm_active.set(False)
        confirmed_alarm_time.set("")
        confirmed_alarm_24.set("")
        alarm_time.set(PLACEHOLDER)
        alarm_entry.config(state="disabled", fg=ENTRY_PLACEHOLDER_FG)
        alarm_button.config(text="Set Alarm")
        set_button_style(alarm_button, BTN_PRIMARY_BG, BTN_PRIMARY_HOVER, enabled=True)
        set_button_style(confirm_button, BTN_CONFIRM_BG, BTN_CONFIRM_HOVER, enabled=False)
    else:
        alarm_active.set(True)
        alarm_button.config(text="Cancel")
        set_button_style(alarm_button, BTN_DANGER_BG, BTN_DANGER_HOVER, enabled=True)
        set_button_style(confirm_button, BTN_CONFIRM_BG, BTN_CONFIRM_HOVER, enabled=True)
        alarm_entry.config(state="normal", fg=ENTRY_PLACEHOLDER_FG if alarm_time.get() == PLACEHOLDER else ENTRY_FG)
        alarm_entry.focus_set()
    update_status_label()


def confirm_alarm(_event=None):
    if not alarm_active.get():
        return
    time_str = alarm_time.get().strip()
    is_valid, time_24, error_message = validate_time_format(time_str)
    if is_valid:
        display_str = format_display_time(time_24)
        alarm_time.set(display_str)
        alarm_entry.config(fg=ENTRY_FG)
        confirmed_alarm_time.set(display_str)
        confirmed_alarm_24.set(time_24)
        update_status_label()
        messagebox.showinfo("Alarm Set", f"Alarm set for {display_str}")
    else:
        messagebox.showerror("Invalid Time", error_message)
        alarm_time.set(PLACEHOLDER)
        alarm_entry.config(fg=ENTRY_PLACEHOLDER_FG)
        alarm_entry.focus_set()


def update_timer_count_label():
    """Update the daily 30-minute timer count display in the control panel."""
    count = timer_counts.get(timer_count_date, 0)
    timer_count_label.config(
        text=f"Today: {count}",
        fg=TIMER_ACCENT if count > 0 else DATE_TEXT,
    )


def stop_timer():
    """Cancel or reset the 30-minute timer."""
    global timer_end_time
    timer_end_time = None
    timer_button.config(text="30m Timer")
    set_button_style(timer_button, BTN_TIMER_BG, BTN_TIMER_HOVER, enabled=True)
    timer_status_label.config(text="Off", fg=DATE_TEXT)


def toggle_timer():
    """Start or cancel the 30-minute countdown timer."""
    global timer_end_time, timer_count_date
    if timer_end_time is not None:
        stop_timer()
    else:
        timer_count_date = get_today_key()
        increment_today_timer_count(timer_counts, timer_count_date)
        update_timer_count_label()
        timer_end_time = time.monotonic() + TIMER_DURATION_SECONDS
        timer_button.config(text="Cancel 30m")
        set_button_style(timer_button, BTN_DANGER_BG, BTN_DANGER_HOVER, enabled=True)
        timer_status_label.config(text=f"Running · {format_timer_remaining(TIMER_DURATION_SECONDS)}", fg=TIMER_ACCENT)


# --- Main Window Setup ---
root = tk.Tk()
root.title("Analog Clock with Alarm & Timer")
root.configure(bg=BG_WINDOW)
root.resizable(False, False)
root.attributes("-topmost", True)

# Clock canvas
canvas = tk.Canvas(
    root, width=CANVAS_SIZE, height=CANVAS_SIZE,
    bg=BG_WINDOW, highlightthickness=0, bd=0
)
canvas.pack(padx=14, pady=(12, 6))
draw_static_face()

# Alarm control panel
alarm_panel = tk.Frame(
    root, bg=BG_PANEL,
    highlightbackground=BORDER_PANEL, highlightthickness=1,
    padx=14, pady=10
)
alarm_panel.pack(fill=tk.X, padx=16, pady=(0, 14))

# Header row (label + status)
header_row = tk.Frame(alarm_panel, bg=BG_PANEL)
header_row.pack(fill=tk.X, pady=(0, 8))

tk.Label(
    header_row, text="ALARM", font=("Helvetica", 9, "bold"),
    bg=BG_PANEL, fg=DATE_TEXT
).pack(side=tk.LEFT)

status_label = tk.Label(
    header_row, text="Off", font=("Helvetica", 9, "bold"),
    bg=BG_PANEL, fg=DATE_TEXT
)
status_label.pack(side=tk.RIGHT)

# Controls row (entry + buttons)
controls_row = tk.Frame(alarm_panel, bg=BG_PANEL)
controls_row.pack(fill=tk.X)

alarm_time = tk.StringVar(value=PLACEHOLDER)
alarm_active = tk.BooleanVar(value=False)
confirmed_alarm_time = tk.StringVar(value="")
confirmed_alarm_24 = tk.StringVar(value="")

alarm_entry = tk.Entry(
    controls_row, textvariable=alarm_time, width=13, justify="center",
    font=("Helvetica", 11),
    bg=ENTRY_BG, fg=ENTRY_PLACEHOLDER_FG, insertbackground=ENTRY_FG,
    disabledbackground=ENTRY_DISABLED_BG, disabledforeground=BTN_DISABLED_FG,
    relief="flat", highlightthickness=1,
    highlightbackground=BORDER_PANEL, highlightcolor=BTN_PRIMARY_HOVER,
    state="disabled"
)
alarm_entry.bind("<FocusIn>", on_entry_focus_in)
alarm_entry.bind("<FocusOut>", on_entry_focus_out)
alarm_entry.bind("<Return>", confirm_alarm)
alarm_entry.pack(side=tk.LEFT, ipady=4, padx=(0, 8), fill=tk.X, expand=True)

alarm_button = tk.Button(
    controls_row, text="Set Alarm", command=toggle_alarm,
    font=("Helvetica", 10, "bold"), relief="flat", bd=0, padx=12, pady=5
)
alarm_button.bind("<Enter>", on_btn_enter)
alarm_button.bind("<Leave>", on_btn_leave)
set_button_style(alarm_button, BTN_PRIMARY_BG, BTN_PRIMARY_HOVER, enabled=True)
alarm_button.pack(side=tk.LEFT, padx=(0, 6))

confirm_button = tk.Button(
    controls_row, text="Confirm", command=confirm_alarm,
    font=("Helvetica", 10, "bold"), relief="flat", bd=0, padx=12, pady=5
)
confirm_button.bind("<Enter>", on_btn_enter)
confirm_button.bind("<Leave>", on_btn_leave)
set_button_style(confirm_button, BTN_CONFIRM_BG, BTN_CONFIRM_HOVER, enabled=False)
confirm_button.pack(side=tk.LEFT)

# Divider between alarm and timer controls
tk.Frame(alarm_panel, bg=BORDER_PANEL, height=1).pack(fill=tk.X, pady=(10, 8))

# 30-minute timer header row (label + daily counter)
timer_header_row = tk.Frame(alarm_panel, bg=BG_PANEL)
timer_header_row.pack(fill=tk.X, pady=(0, 6))

tk.Label(
    timer_header_row, text="30-MIN TIMER", font=("Helvetica", 9, "bold"),
    bg=BG_PANEL, fg=DATE_TEXT
).pack(side=tk.LEFT)

timer_count_label = tk.Label(
    timer_header_row, text="Today: 0", font=("Helvetica", 9, "bold"),
    bg=BG_PANEL, fg=DATE_TEXT
)
timer_count_label.pack(side=tk.RIGHT)

# 30-minute timer controls row (status + button)
timer_row = tk.Frame(alarm_panel, bg=BG_PANEL)
timer_row.pack(fill=tk.X)

timer_status_label = tk.Label(
    timer_row, text="Off", font=("Helvetica", 10, "bold"),
    bg=BG_PANEL, fg=DATE_TEXT
)
timer_status_label.pack(side=tk.LEFT)

timer_button = tk.Button(
    timer_row, text="30m Timer", command=toggle_timer,
    font=("Helvetica", 10, "bold"), relief="flat", bd=0, padx=14, pady=5
)
timer_button.bind("<Enter>", on_btn_enter)
timer_button.bind("<Leave>", on_btn_leave)
set_button_style(timer_button, BTN_TIMER_BG, BTN_TIMER_HOVER, enabled=True)
timer_button.pack(side=tk.RIGHT)

update_timer_count_label()
update_clock()
root.mainloop()
