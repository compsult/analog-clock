#!/usr/bin/python3
import datetime
import json
import math
import os
import struct
import subprocess
import tempfile
import threading
import time
import tkinter as tk
import unittest
from unittest import mock
import wave

import clock


class FakeVar:
    def __init__(self, master=None, value=None):
        self._value = value

    def get(self):
        return self._value

    def set(self, value):
        self._value = value


class FakeWidget:
    def __init__(self, master=None, **kwargs):
        self.master = master
        self.options = dict(kwargs)
        self.bindings = {}
        self.protocols = {}
        self.packed = False
        self.pack_kwargs = {}
        self.destroyed = False
        self.focused = False
        self.lifted = 0
        self.deiconified = 0
        self.attrs = {}
        self.geometry_str = None
        self.transient_parent = None
        self._state = "normal"
        self._grab_owner = None
        self.grab_attempts = 0
        self.fail_next_grab = False
        self.after_calls = []
        self.cancelled_after_ids = set()
        self._next_after_id = 1
        self.bell_calls = 0
        self._mapped = False
        self._rootx = 0
        self._rooty = 0
        self._width = 1
        self._height = 1

    def config(self, **kwargs):
        self.options.update(kwargs)

    configure = config

    def __getitem__(self, key):
        return self.options.get(key, "")

    def pack(self, **kwargs):
        self.packed = True
        self.pack_kwargs = dict(kwargs)

    def pack_forget(self):
        self.packed = False
        self.pack_kwargs = {}

    def invoke(self):
        cmd = self.options.get("command")
        if callable(cmd):
            cmd()

    def bind(self, seq, func):
        self.bindings[seq] = func

    def protocol(self, name, func):
        self.protocols[name] = func

    def title(self, text):
        self.options["title"] = text

    def resizable(self, w, h):
        self.options["resizable"] = (w, h)

    def attributes(self, name, value=None):
        if value is None:
            return self.attrs.get(name)
        self.attrs[name] = value

    def state(self, new_state=None):
        if new_state is not None:
            self._state = new_state
        return self._state

    def deiconify(self):
        self.deiconified += 1
        self._state = "normal"

    def lift(self):
        self.lifted += 1

    def focus_set(self):
        self.focused = True

    def focus_force(self):
        self.focused = True

    def transient(self, parent):
        self.transient_parent = parent

    def update_idletasks(self):
        pass

    def winfo_reqwidth(self):
        return 360

    def winfo_reqheight(self):
        return 190

    def winfo_screenwidth(self):
        return 1920

    def winfo_screenheight(self):
        return 1080

    def winfo_ismapped(self):
        return self._mapped

    def winfo_rootx(self):
        return self._rootx

    def winfo_rooty(self):
        return self._rooty

    def winfo_width(self):
        return self._width

    def winfo_height(self):
        return self._height

    def geometry(self, spec):
        self.geometry_str = spec

    def grab_set(self):
        self.grab_attempts += 1
        if self.fail_next_grab:
            self.fail_next_grab = False
            raise tk.TclError("grab failed: another application has grab")
        self._grab_owner = self

    def grab_current(self):
        return self._grab_owner

    def grab_release(self):
        self._grab_owner = None

    def after(self, ms, func, *args):
        after_id = f"after-{self._next_after_id}"
        self._next_after_id += 1
        self.after_calls.append((after_id, ms, func, args))
        return after_id

    def after_cancel(self, after_id):
        self.cancelled_after_ids.add(after_id)

    def run_pending_after(self, min_ms=0):
        pending = list(self.after_calls)
        self.after_calls.clear()
        for after_id, ms, func, args in pending:
            if after_id not in self.cancelled_after_ids and ms >= min_ms:
                func(*args)

    def delete(self, *args):
        if "textvariable" in self.options and self.options["textvariable"] is not None:
            self.options["textvariable"].set("")

    def bell(self):
        self.bell_calls += 1

    def destroy(self):
        self.destroyed = True

    def mainloop(self):
        pass


class FakeCanvas(FakeWidget):
    def __init__(self, master=None, **kwargs):
        super().__init__(master=master, **kwargs)
        self.items = []
        self.item_configs = {}

    def _add(self, kind, *args, **kwargs):
        item_id = len(self.items) + 1
        self.items.append((item_id, kind, args, kwargs))
        return item_id

    def create_oval(self, *args, **kwargs):
        return self._add("oval", *args, **kwargs)

    def create_line(self, *args, **kwargs):
        return self._add("line", *args, **kwargs)

    def create_text(self, *args, **kwargs):
        return self._add("text", *args, **kwargs)

    def create_polygon(self, *args, **kwargs):
        return self._add("polygon", *args, **kwargs)

    def create_arc(self, *args, **kwargs):
        return self._add("arc", *args, **kwargs)

    def delete(self, tag):
        self.items = [
            item for item in self.items
            if item[3].get("tags") != tag and tag not in (item[3].get("tags") or ())
        ]

    def itemconfig(self, tag, **kwargs):
        self.item_configs.setdefault(tag, {}).update(kwargs)


class FakeSoundPlayer:
    def __init__(self):
        self.start_calls = 0
        self.stop_calls = 0
        self.is_playing = False

    def start(self):
        self.start_calls += 1
        self.is_playing = True

    def stop(self):
        self.stop_calls += 1
        self.is_playing = False


class FakeProc:
    def __init__(self, returncode=0, duration=0.0):
        self._returncode = returncode
        self._duration = duration
        self._started = time.monotonic()
        self.terminated = False
        self.killed = False
        self.returncode = None

    def poll(self):
        if self.terminated or self.killed:
            self.returncode = -15 if self.terminated else -9
            return self.returncode
        if time.monotonic() - self._started >= self._duration:
            self.returncode = self._returncode
            return self.returncode
        return None

    def terminate(self):
        self.terminated = True
        self.returncode = -15

    def kill(self):
        self.killed = True
        self.returncode = -9

    def wait(self, timeout=None):
        if self.returncode is None:
            self.returncode = self._returncode
        return self.returncode


class TestTimeAndAlarmHelpers(unittest.TestCase):
    def test_validate_time_format(self):
        ok, t24, err = clock.validate_time_format("2:30 PM")
        self.assertTrue(ok)
        self.assertEqual(t24, "14:30")
        self.assertEqual(err, "")

        ok, t24, _ = clock.validate_time_format("12:00AM")
        self.assertTrue(ok)
        self.assertEqual(t24, "00:00")

        ok, t24, _ = clock.validate_time_format("12:15 PM")
        self.assertTrue(ok)
        self.assertEqual(t24, "12:15")

        for bad in (
            "",
            clock.PLACEHOLDER,
            "13:00 PM",
            "0:30 AM",
            "2:60 PM",
            "2:30",
            "ab:cd PM",
            "2:30 XM",
            "230 PM",
            "2:30:00 PM",
            "2:30 PM extra",
        ):
            ok, _, err = clock.validate_time_format(bad)
            self.assertFalse(ok, f"Expected invalid for {bad!r}")
            self.assertTrue(err)

        # Case-insensitivity, whitespace, and no-space variants
        ok, t24, _ = clock.validate_time_format("  9:05   pm ")
        self.assertTrue(ok)
        self.assertEqual(t24, "21:05")

        ok, t24, _ = clock.validate_time_format("1:05am")
        self.assertTrue(ok)
        self.assertEqual(t24, "01:05")

        ok, t24, _ = clock.validate_time_format("12:00 PM")
        self.assertTrue(ok)
        self.assertEqual(t24, "12:00")

    def test_compute_next_alarm_timestamp_same_day_and_next_day(self):
        now = datetime.datetime(2026, 12, 15, 14, 29, 45).timestamp()
        target = clock.compute_next_alarm_timestamp("14:30", now_epoch=now)
        expected = datetime.datetime(2026, 12, 15, 14, 30, 0).timestamp()
        self.assertEqual(target, expected)

        # Past time schedules tomorrow
        target_past = clock.compute_next_alarm_timestamp("14:29", now_epoch=now)
        expected_tomorrow = datetime.datetime(2026, 12, 16, 14, 29, 0).timestamp()
        self.assertEqual(target_past, expected_tomorrow)

        # Exact same second schedules tomorrow (no immediate accidental fire on confirm)
        exact_now = datetime.datetime(2026, 12, 15, 14, 30, 0).timestamp()
        target_exact = clock.compute_next_alarm_timestamp("14:30", now_epoch=exact_now)
        self.assertEqual(target_exact, datetime.datetime(2026, 12, 16, 14, 30, 0).timestamp())

        # Midnight wrap: at 11:55 PM, 12:05 AM is tomorrow
        late_night = datetime.datetime(2026, 12, 15, 23, 55, 0).timestamp()
        target_midnight = clock.compute_next_alarm_timestamp("00:05", now_epoch=late_night)
        self.assertEqual(target_midnight, datetime.datetime(2026, 12, 16, 0, 5, 0).timestamp())

    def test_should_trigger_alarm_even_after_zero_second_skipped(self):
        target = datetime.datetime(2026, 12, 15, 14, 30, 0).timestamp()
        before = datetime.datetime(2026, 12, 15, 14, 29, 59).timestamp()
        exact = target
        delayed = datetime.datetime(2026, 12, 15, 14, 30, 7).timestamp()

        self.assertFalse(clock.should_trigger_alarm(True, target, before))
        self.assertTrue(clock.should_trigger_alarm(True, target, exact))
        self.assertTrue(clock.should_trigger_alarm(True, target, delayed))
        self.assertFalse(clock.should_trigger_alarm(False, target, exact))
        self.assertFalse(clock.should_trigger_alarm(True, None, exact))

    def test_format_timer_remaining(self):
        self.assertEqual(clock.format_timer_remaining(1800), "30:00")
        self.assertEqual(clock.format_timer_remaining(0.2), "00:01")
        self.assertEqual(clock.format_timer_remaining(0), "00:00")
        self.assertEqual(clock.format_timer_remaining(-5), "00:00")

    def test_format_window_title(self):
        dt = time.localtime(datetime.datetime(2026, 12, 31, 11, 8, 0).timestamp())
        self.assertEqual(clock.format_window_title(dt), "Thursday, Dec 31, 2026")

        single_digit_day = time.localtime(datetime.datetime(2026, 1, 5, 9, 0, 0).timestamp())
        self.assertEqual(clock.format_window_title(single_digit_day), "Monday, Jan 5, 2026")

    def test_get_monotonic_seconds_uses_boottime_and_falls_back(self):
        val = clock.get_monotonic_seconds()
        self.assertIsInstance(val, float)
        self.assertGreaterEqual(val, 0.0)

        with mock.patch.object(clock.time, "clock_gettime", side_effect=OSError("unsupported")):
            with mock.patch.object(clock.time, "monotonic", return_value=42.5):
                self.assertEqual(clock.get_monotonic_seconds(), 42.5)

    def test_timer_counts_load_save_sanitize_and_merge(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            stats_path = os.path.join(tmpdir, "counts.json")
            # Missing file returns empty dict
            self.assertEqual(clock.load_timer_counts(stats_path), {})

            # Corrupt JSON returns empty dict
            with open(stats_path, "w", encoding="utf-8") as f:
                f.write("{not valid json")
            self.assertEqual(clock.load_timer_counts(stats_path), {})

            # Non-dict JSON returns empty dict
            with open(stats_path, "w", encoding="utf-8") as f:
                json.dump([1, 2, 3], f)
            self.assertEqual(clock.load_timer_counts(stats_path), {})

            # Sanitizes invalid values (booleans, negatives, strings) while keeping valid ints
            with open(stats_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "2026-12-15": 3,
                        "2026-12-14": True,
                        "2026-12-13": -2,
                        "2026-12-12": "5",
                        "2026-12-11": 0,
                    },
                    f,
                )
            self.assertEqual(
                clock.load_timer_counts(stats_path),
                {"2026-12-15": 3, "2026-12-11": 0},
            )

            # Increment merges higher count from disk (e.g., another process updated disk)
            mem_counts = {"2026-12-15": 1}
            new_val = clock.increment_today_timer_count(mem_counts, "2026-12-15", stats_path)
            self.assertEqual(new_val, 4)
            self.assertEqual(mem_counts["2026-12-15"], 4)
            self.assertEqual(clock.load_timer_counts(stats_path)["2026-12-15"], 4)

            # Save error cleans up tmp file and does not raise
            unwritable = os.path.join(tmpdir, "missing_dir", "counts.json")
            clock.save_timer_counts({"2026-12-15": 1}, unwritable)

    def test_button_hover_handlers_respect_enabled_state(self):
        btn = FakeWidget()
        clock.set_button_style(btn, "#111111", "#222222", enabled=True)
        ev = mock.Mock(widget=btn)
        clock.on_btn_enter(ev)
        self.assertEqual(btn["bg"], "#222222")
        clock.on_btn_leave(ev)
        self.assertEqual(btn["bg"], "#111111")

        clock.set_button_style(btn, "#111111", "#222222", enabled=False)
        clock.on_btn_enter(ev)
        self.assertEqual(btn["bg"], clock.BTN_DISABLED_BG)
        clock.on_btn_leave(ev)
        self.assertEqual(btn["bg"], clock.BTN_DISABLED_BG)


class TestAlertSoundPlayer(unittest.TestCase):
    def test_generate_chime_wav_is_valid_audible_pcm(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            wav_path = os.path.join(tmpdir, "test_chime.wav")
            result = clock.generate_chime_wav(wav_path=wav_path)
            self.assertEqual(result, wav_path)
            self.assertTrue(os.path.isfile(wav_path))

            with wave.open(wav_path, "rb") as wf:
                self.assertEqual(wf.getnchannels(), 1)
                self.assertEqual(wf.getsampwidth(), 2)
                self.assertEqual(wf.getframerate(), 44100)
                nframes = wf.getnframes()
                self.assertGreater(nframes, 30000)
                raw = wf.readframes(nframes)

            samples = struct.unpack(f"<{nframes}h", raw)
            rms = math.sqrt(sum(s * s for s in samples) / nframes)
            self.assertGreater(rms, 3000, "Generated chime WAV should have audible amplitude")

    def test_build_sound_commands_priority_and_wav_for_aplay(self):
        available = {
            "paplay": "/usr/bin/paplay",
            "pw-play": "/usr/bin/pw-play",
            "aplay": "/usr/bin/aplay",
            "ffplay": "/usr/bin/ffplay",
            "canberra-gtk-play": "/usr/bin/canberra-gtk-play",
        }
        cmds = clock.build_sound_commands(
            system_sound="/usr/share/sounds/freedesktop/stereo/alarm-clock-elapsed.oga",
            wav_file="/tmp/alert.wav",
            which=available.get,
        )
        binaries = [os.path.basename(c[0]) for c in cmds]
        self.assertEqual(binaries[0], "paplay")
        self.assertIn("aplay", binaries)
        self.assertLess(binaries.index("aplay"), binaries.index("canberra-gtk-play"))
        aplay_cmd = next(c for c in cmds if os.path.basename(c[0]) == "aplay")
        self.assertEqual(aplay_cmd[-1], "/tmp/alert.wav")

    def test_sound_player_fallback_when_primary_backend_fails(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            wav_path = os.path.join(tmpdir, "alert.wav")
            launched = []

            def fake_popen(cmd, stdout=None, stderr=None):
                launched.append(cmd)
                # Simulate paplay failing (e.g., PulseAudio unavailable), aplay succeeding
                if cmd[0].endswith("paplay"):
                    return FakeProc(returncode=1, duration=0.0)
                return FakeProc(returncode=0, duration=0.0)

            available = {
                "paplay": "/usr/bin/paplay",
                "aplay": "/usr/bin/aplay",
            }
            player = clock.AlertSoundPlayer(
                sound_paths=("/nonexistent/sound.oga",),
                wav_path=wav_path,
                repeat_count=2,
                repeat_delay=0.01,
                popen=fake_popen,
                which=available.get,
            )
            player.start()
            player._thread.join(timeout=2.0)

            self.assertEqual(player.played_count, 2)
            self.assertIsNotNone(player.last_command)
            self.assertEqual(os.path.basename(player.last_command[0]), "aplay")
            self.assertTrue(any(os.path.basename(c[0]) == "paplay" for c in launched))
            self.assertTrue(any(os.path.basename(c[0]) == "aplay" for c in launched))

    def test_sound_player_stop_terminates_active_process_immediately(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            wav_path = os.path.join(tmpdir, "alert.wav")
            started_event = threading.Event()
            active_procs = []

            def fake_popen(cmd, stdout=None, stderr=None):
                proc = FakeProc(returncode=0, duration=10.0)
                active_procs.append(proc)
                started_event.set()
                return proc

            player = clock.AlertSoundPlayer(
                sound_paths=(),
                wav_path=wav_path,
                repeat_count=3,
                repeat_delay=0.5,
                popen=fake_popen,
                which=lambda name: "/usr/bin/paplay" if name == "paplay" else None,
            )
            player.start()
            self.assertTrue(started_event.wait(timeout=1.0))

            t0 = time.monotonic()
            player.stop()
            elapsed = time.monotonic() - t0

            self.assertLess(elapsed, 0.5)
            self.assertEqual(len(active_procs), 1)
            self.assertTrue(active_procs[0].terminated)
            self.assertFalse(player.is_playing)

    def test_sound_player_handles_missing_audio_tools_gracefully(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            player = clock.AlertSoundPlayer(
                sound_paths=(),
                wav_path=os.path.join(tmpdir, "alert.wav"),
                repeat_count=2,
                repeat_delay=0.0,
                which=lambda _name: None,
            )
            player.start()
            player._thread.join(timeout=1.0)
            self.assertEqual(player.played_count, 0)
            self.assertIsNone(player.last_command)

    def test_find_system_sound_and_cached_or_failed_wav(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            existing = os.path.join(tmpdir, "bell.oga")
            with open(existing, "wb") as f:
                f.write(b"audio")
            self.assertEqual(clock.find_system_sound((None, "/no/such/file", existing)), existing)
            self.assertIsNone(clock.find_system_sound(("/no/such/a", "/no/such/b")))

            # Cached WAV is returned without rewriting
            wav_path = os.path.join(tmpdir, "cached.wav")
            first = clock.generate_chime_wav(wav_path=wav_path)
            self.assertEqual(first, wav_path)
            mtime_before = os.path.getmtime(wav_path)
            second = clock.generate_chime_wav(wav_path=wav_path)
            self.assertEqual(second, wav_path)
            self.assertEqual(os.path.getmtime(wav_path), mtime_before)

            # Unwritable path returns None cleanly
            bad_wav = os.path.join(tmpdir, "no_such_dir", "alert.wav")
            self.assertIsNone(clock.generate_chime_wav(wav_path=bad_wav))

    def test_sound_player_handles_popen_oserror_and_kill_escalation(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            wav_path = os.path.join(tmpdir, "alert.wav")
            attempts = []

            def fake_popen(cmd, stdout=None, stderr=None):
                attempts.append(os.path.basename(cmd[0]))
                if cmd[0].endswith("paplay"):
                    raise OSError("exec failed")
                return FakeProc(returncode=0, duration=0.0)

            available = {"paplay": "/usr/bin/paplay", "aplay": "/usr/bin/aplay"}
            player = clock.AlertSoundPlayer(
                sound_paths=(),
                wav_path=wav_path,
                repeat_count=1,
                repeat_delay=0.0,
                popen=fake_popen,
                which=available.get,
            )
            player.start()
            player._thread.join(timeout=2.0)
            self.assertEqual(player.played_count, 1)
            self.assertIn("paplay", attempts)
            self.assertIn("aplay", attempts)

            # Escalate to kill() if terminate() times out
            stubborn = mock.Mock()
            stubborn.poll.return_value = None
            stubborn.wait.side_effect = [subprocess.TimeoutExpired(cmd="x", timeout=0.5), 0]
            player._terminate_proc(stubborn)
            stubborn.terminate.assert_called_once()
            stubborn.kill.assert_called_once()

            # Terminating None or raising OSError is safely ignored
            player._terminate_proc(None)
            broken = mock.Mock()
            broken.poll.side_effect = OSError("already gone")
            player._terminate_proc(broken)


class HeadlessClockTestCase(unittest.TestCase):
    """Base test case running AnalogClockApp deterministically with fake Tk widgets."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.stats_path = os.path.join(self.tmpdir.name, "timer_counts.json")
        self.now_epoch = datetime.datetime(2026, 12, 15, 14, 29, 0).timestamp()
        self.mono_now = 1000.0
        self.sound_player = FakeSoundPlayer()
        self.info_dialogs = []
        self.error_dialogs = []

        self.tk_patches = [
            mock.patch.object(clock.tk, "Canvas", FakeCanvas),
            mock.patch.object(clock.tk, "Frame", FakeWidget),
            mock.patch.object(clock.tk, "Label", FakeWidget),
            mock.patch.object(clock.tk, "Entry", FakeWidget),
            mock.patch.object(clock.tk, "Button", FakeWidget),
            mock.patch.object(clock.tk, "Toplevel", FakeWidget),
            mock.patch.object(clock.tk, "StringVar", FakeVar),
            mock.patch.object(clock.tk, "BooleanVar", FakeVar),
        ]
        for p in self.tk_patches:
            p.start()

        self.root = FakeWidget()
        self.app = clock.AnalogClockApp(
            root=self.root,
            stats_path=self.stats_path,
            wall_clock=lambda: self.now_epoch,
            localtime_fn=time.localtime,
            monotonic_clock=lambda: self.mono_now,
            sound_player=self.sound_player,
            info_dialog_fn=lambda title, msg, **kw: self.info_dialogs.append((title, msg, kw)),
            error_dialog_fn=lambda title, msg, **kw: self.error_dialogs.append((title, msg, kw)),
            auto_start=False,
        )

    def tearDown(self):
        self.app.on_close()
        for p in reversed(self.tk_patches):
            p.stop()
        self.tmpdir.cleanup()


class TestTimerAndAlarmTriggers(HeadlessClockTestCase):
    def test_30_min_timer_triggers_top_modal_sound_flash_and_persists_count(self):
        # Start 30-minute timer
        self.app.toggle_timer()
        self.assertEqual(self.app.timer_end_time, 1000.0 + 1800)
        self.assertEqual(self.app.timer_button["text"], "Cancel 30m")

        # Tick just before 30 minutes: should NOT trigger yet
        self.mono_now = 1000.0 + 1799.5
        self.app.tick()
        self.assertEqual(len(self.app.active_alerts), 0)
        self.assertEqual(self.sound_player.start_calls, 0)
        self.assertIn("00:01", self.app.timer_status_label["text"])

        # Minimize root right before expiration to verify modal restores it
        self.root.state("iconic")

        # Hit 30 minutes
        self.mono_now = 1000.0 + 1800.0
        self.app.tick()

        self.assertEqual(len(self.app.active_alerts), 1)
        modal = self.app.active_alerts[0]
        self.assertEqual(modal.kind, "timer")
        self.assertEqual(modal.title, "30-Minute Timer")
        self.assertIn("30-minute timer finished", modal.message)
        self.assertIn("Completed today: 1", modal.subtitle)

        # Verify top alert guarantees without locking out the main clock window
        self.assertTrue(modal.win.attributes("-topmost"))
        self.assertIs(modal.win.transient_parent, self.root)
        self.assertGreaterEqual(modal.win.lifted, 1)
        self.assertTrue(modal.win.focused)
        self.assertIsNone(modal.win.grab_current())
        self.assertEqual(modal.dismiss_button["text"], "Turn Off Timer")
        self.assertIsNone(modal.snooze_button)
        self.assertEqual(self.root.state(), "normal")
        self.assertGreaterEqual(self.root.deiconified, 1)
        self.assertIsNotNone(modal.win.geometry_str)

        # Verify in-window alert banner is visible with Turn Off Timer button
        self.assertTrue(self.app.alert_banner_visible)
        self.assertTrue(self.app.alert_banner.packed)
        self.assertEqual(self.app.turn_off_alert_button["text"], "Turn Off Timer")
        self.assertFalse(self.app.snooze_alert_button.packed)
        self.assertEqual(self.app.timer_status_label["text"], "Complete · Ringing")

        # Verify noise & flashing started
        self.assertEqual(self.sound_player.start_calls, 1)
        self.assertTrue(self.sound_player.is_playing)
        self.assertEqual(self.root.bell_calls, 1)
        self.assertIsNotNone(self.app.flash_after_id)
        self.assertEqual(self.app.canvas.item_configs["dial_face"]["fill"], clock.DIAL_TIMER_FLASH_BG)

        # Verify daily count persisted and UI reset
        self.assertIsNone(self.app.timer_end_time)
        self.assertEqual(self.app.timer_button["text"], "30m Timer")
        self.assertEqual(self.app.timer_count_label["text"], "Today: 1")
        with open(self.stats_path, "r", encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual(saved["2026-12-15"], 1)

        # Subsequent ticks must NOT double-fire
        self.mono_now += 5.0
        self.app.tick()
        self.assertEqual(len(self.app.active_alerts), 1)
        self.assertEqual(self.sound_player.start_calls, 1)

        # Dismissing stops sound, hides banner, resets dial and timer status
        modal.dismiss()
        self.assertEqual(len(self.app.active_alerts), 0)
        self.assertFalse(self.app.alert_banner_visible)
        self.assertFalse(self.app.alert_banner.packed)
        self.assertEqual(self.app.timer_status_label["text"], "Off")
        self.assertFalse(self.sound_player.is_playing)
        self.assertEqual(self.sound_player.stop_calls, 1)
        self.assertEqual(self.app.canvas.item_configs["dial_face"]["fill"], clock.DIAL_BG)

    def test_30_min_timer_triggers_even_if_clock_overshoots_after_lag_or_suspend(self):
        self.app.toggle_timer()
        # Jump directly past 30m by 45 seconds (e.g., wake from suspend)
        self.mono_now = 1000.0 + 1845.0
        self.app.tick()

        self.assertEqual(len(self.app.active_alerts), 1)
        self.assertEqual(self.app.active_alerts[0].kind, "timer")
        self.assertEqual(self.sound_player.start_calls, 1)
        self.assertEqual(self.app.timer_count_label["text"], "Today: 1")

    def test_canceled_timer_does_not_trigger(self):
        self.app.toggle_timer()
        self.mono_now = 1000.0 + 600.0
        self.app.toggle_timer()  # Cancel
        self.mono_now = 1000.0 + 2000.0
        self.app.tick()
        self.assertEqual(len(self.app.active_alerts), 0)
        self.assertEqual(self.sound_player.start_calls, 0)

    def test_alarm_triggers_at_exact_time_with_top_modal_and_noise(self):
        # Current time: 2:29:00 PM -> set alarm for 2:30 PM
        self.app.toggle_alarm()
        self.app.alarm_time.set("2:30 PM")
        self.app.confirm_alarm()

        self.assertEqual(len(self.info_dialogs), 1)
        self.assertTrue(self.app.alarm_active.get())
        self.assertIsNotNone(self.app.alarm_target_time)

        # At 2:29:59 PM -> not yet
        self.now_epoch = datetime.datetime(2026, 12, 15, 14, 29, 59).timestamp()
        self.app.tick()
        self.assertEqual(len(self.app.active_alerts), 0)

        # At 2:30:00 PM -> triggers!
        self.now_epoch = datetime.datetime(2026, 12, 15, 14, 30, 0).timestamp()
        self.app.tick()

        self.assertEqual(len(self.app.active_alerts), 1)
        modal = self.app.active_alerts[0]
        self.assertEqual(modal.kind, "alarm")
        self.assertIn("2:30 PM", modal.message)
        self.assertTrue(modal.win.attributes("-topmost"))
        self.assertIsNone(modal.win.grab_current())
        self.assertEqual(modal.dismiss_button["text"], "Turn Off Alarm")
        self.assertIsNotNone(modal.snooze_button)
        self.assertEqual(modal.snooze_button["text"], "Snooze 5m")
        self.assertTrue(self.app.alert_banner_visible)
        self.assertTrue(self.app.alert_banner.packed)
        self.assertEqual(self.app.turn_off_alert_button["text"], "Turn Off Alarm")
        self.assertTrue(self.app.snooze_alert_button.packed)
        self.assertEqual(self.app.status_label["text"], "Ringing · 2:30 PM")
        self.assertEqual(self.sound_player.start_calls, 1)
        self.assertTrue(self.sound_player.is_playing)
        self.assertEqual(self.root.bell_calls, 1)
        self.assertFalse(self.app.alarm_active.get())
        self.assertIsNone(self.app.alarm_target_time)

        # Next tick must not double-fire
        self.now_epoch = datetime.datetime(2026, 12, 15, 14, 30, 1).timestamp()
        self.app.tick()
        self.assertEqual(len(self.app.active_alerts), 1)
        self.assertEqual(self.sound_player.start_calls, 1)

    def test_alarm_still_triggers_when_zero_second_is_skipped(self):
        # Regression test: previously `seconds == 0` missed if event loop stalled > 1s
        self.app.toggle_alarm()
        self.app.alarm_time.set("2:30 PM")
        self.app.confirm_alarm()

        # Tick at 2:29:59, then skip straight to 2:30:04 (never seeing seconds == 0!)
        self.now_epoch = datetime.datetime(2026, 12, 15, 14, 29, 59).timestamp()
        self.app.tick()
        self.assertEqual(len(self.app.active_alerts), 0)

        self.now_epoch = datetime.datetime(2026, 12, 15, 14, 30, 4).timestamp()
        self.app.tick()

        self.assertEqual(len(self.app.active_alerts), 1)
        self.assertEqual(self.app.active_alerts[0].kind, "alarm")
        self.assertEqual(self.sound_player.start_calls, 1)

    def test_simultaneous_alarm_and_timer_both_trigger_and_manage_grab_cleanly(self):
        self.app.toggle_alarm()
        self.app.alarm_time.set("2:30 PM")
        self.app.confirm_alarm()
        self.app.toggle_timer()

        # Advance both wall clock and monotonic clock to trigger together
        self.now_epoch = datetime.datetime(2026, 12, 15, 14, 30, 0).timestamp()
        self.mono_now = 1000.0 + 1800.0
        self.app.tick()

        self.assertEqual(len(self.app.active_alerts), 2)
        kinds = [m.kind for m in self.app.active_alerts]
        self.assertEqual(kinds, ["alarm", "timer"])
        self.assertEqual(self.sound_player.start_calls, 2)
        self.assertTrue(self.sound_player.is_playing)

        alarm_modal, timer_modal = self.app.active_alerts
        # Second modal is slightly offset from first so both are visible
        self.assertNotEqual(alarm_modal.win.geometry_str, timer_modal.win.geometry_str)

        # In-window banner shows the top (timer) alert and "+1 more" indicator
        self.assertTrue(self.app.alert_banner_visible)
        self.assertIn("TIMER COMPLETE", self.app.alert_banner_title["text"])
        self.assertIn("+1 more", self.app.alert_banner_title["text"])
        self.assertEqual(self.app.turn_off_alert_button["text"], "Turn Off Timer")
        self.assertFalse(self.app.snooze_alert_button.packed)

        # Dismissing the top (timer) modal keeps sound playing, re-focuses alarm modal,
        # switches dial flash back to alarm amber, and updates banner to Turn Off Alarm
        prev_lifts = alarm_modal.win.lifted
        timer_modal.dismiss()
        self.assertEqual(len(self.app.active_alerts), 1)
        self.assertTrue(self.sound_player.is_playing)
        self.assertGreater(alarm_modal.win.lifted, prev_lifts)
        self.assertEqual(self.app.canvas.item_configs["dial_face"]["fill"], clock.DIAL_FLASH_BG)
        self.assertEqual(self.app.turn_off_alert_button["text"], "Turn Off Alarm")
        self.assertTrue(self.app.snooze_alert_button.packed)
        self.assertEqual(self.app.timer_status_label["text"], "Off")
        self.assertEqual(self.app.status_label["text"], "Ringing · 2:30 PM")

        # Dismissing the final modal stops sound, hides banner, and resets dial
        alarm_modal.dismiss()
        self.assertEqual(len(self.app.active_alerts), 0)
        self.assertFalse(self.app.alert_banner_visible)
        self.assertFalse(self.sound_player.is_playing)
        self.assertEqual(self.app.status_label["text"], "Off")
        self.assertEqual(self.app.canvas.item_configs["dial_face"]["fill"], clock.DIAL_BG)

    def test_modal_prevents_accidental_instant_dismiss_and_keeps_topmost(self):
        self.app.toggle_timer()
        self.mono_now = 1000.0 + 1800.0
        self.app.tick()

        modal = self.app.active_alerts[0]
        # Space and Return must NOT be bound to dismiss
        self.assertNotIn("<space>", modal.win.bindings)
        self.assertNotIn("<Return>", modal.win.bindings)
        self.assertFalse(modal.dismiss_button["takefocus"])
        # Escape is not bound during the initial grace window on modal or root
        self.assertFalse(modal.escape_enabled)
        self.assertNotIn("<Escape>", modal.win.bindings)
        self.root.bindings["<Escape>"](None)
        self.assertFalse(modal.dismissed)

        # Keep-on-top periodic check lifts modal without locking out root with grab_set
        prev_lifts = modal.win.lifted
        modal.win.run_pending_after()

        self.assertTrue(modal.escape_enabled)
        self.assertIn("<Escape>", modal.win.bindings)
        self.assertGreater(modal.win.lifted, prev_lifts)
        self.assertTrue(modal.win.attributes("-topmost"))
        self.assertIsNone(modal.win.grab_current())

        # Escape works after grace period
        modal.win.bindings["<Escape>"](None)
        self.assertTrue(modal.dismissed)
        self.assertEqual(len(self.app.active_alerts), 0)

    def test_turn_off_alarm_from_in_window_banner_stops_sound_flashing_and_modal(self):
        self.app.toggle_alarm()
        self.app.alarm_time.set("2:30 PM")
        self.app.confirm_alarm()

        self.now_epoch = datetime.datetime(2026, 12, 15, 14, 30, 0).timestamp()
        self.app.tick()

        self.assertTrue(self.app.alert_banner_visible)
        self.assertEqual(len(self.app.active_alerts), 1)
        modal = self.app.active_alerts[0]

        # Click the in-window "Turn Off Alarm" button directly on the clock window
        self.app.turn_off_alert_button.invoke()

        self.assertTrue(modal.dismissed)
        self.assertEqual(len(self.app.active_alerts), 0)
        self.assertFalse(self.app.alert_banner_visible)
        self.assertFalse(self.app.alert_banner.packed)
        self.assertFalse(self.sound_player.is_playing)
        self.assertEqual(self.sound_player.stop_calls, 1)
        self.assertEqual(self.app.status_label["text"], "Off")
        self.assertEqual(self.app.canvas.item_configs["dial_face"]["fill"], clock.DIAL_BG)
        # Main clock app remains alive and running
        self.assertFalse(self.root.destroyed)
        self.assertTrue(self.app._running)

    def test_root_escape_turns_off_alarm_after_grace_period(self):
        self.app.toggle_alarm()
        self.app.alarm_time.set("2:30 PM")
        self.app.confirm_alarm()

        self.now_epoch = datetime.datetime(2026, 12, 15, 14, 30, 0).timestamp()
        self.app.tick()

        modal = self.app.active_alerts[0]
        # Ignored during grace window
        self.root.bindings["<Escape>"](None)
        self.assertFalse(modal.dismissed)

        # Enabled after grace window
        modal.win.run_pending_after()
        self.root.bindings["<Escape>"](None)
        self.assertTrue(modal.dismissed)
        self.assertEqual(len(self.app.active_alerts), 0)
        self.assertFalse(self.app.alert_banner_visible)
        self.assertFalse(self.sound_player.is_playing)

    def test_snooze_5m_from_banner_silences_alert_and_rearms_alarm(self):
        self.app.toggle_alarm()
        self.app.alarm_time.set("2:30 PM")
        self.app.confirm_alarm()
        initial_info_count = len(self.info_dialogs)

        self.now_epoch = datetime.datetime(2026, 12, 15, 14, 30, 0).timestamp()
        self.app.tick()
        self.assertEqual(len(self.app.active_alerts), 1)
        first_modal = self.app.active_alerts[0]

        # Click Snooze 5m on the in-window banner
        self.app.snooze_alert_button.invoke()

        self.assertTrue(first_modal.dismissed)
        self.assertEqual(len(self.app.active_alerts), 0)
        self.assertFalse(self.app.alert_banner_visible)
        self.assertFalse(self.sound_player.is_playing)
        # No blocking messagebox popup on snooze
        self.assertEqual(len(self.info_dialogs), initial_info_count)
        # Alarm is re-armed for 2:35 PM
        self.assertTrue(self.app.alarm_active.get())
        self.assertTrue(self.app.alarm_snoozed)
        self.assertEqual(self.app.confirmed_alarm_time.get(), "2:35 PM")
        self.assertEqual(self.app.status_label["text"], "Snoozed · 2:35 PM")
        self.assertEqual(self.app.alarm_button["text"], "Cancel")

        # At 2:34:59 PM -> not yet
        self.now_epoch = datetime.datetime(2026, 12, 15, 14, 34, 59).timestamp()
        self.app.tick()
        self.assertEqual(len(self.app.active_alerts), 0)

        # At 2:35:00 PM -> triggers again!
        self.now_epoch = datetime.datetime(2026, 12, 15, 14, 35, 0).timestamp()
        self.app.tick()
        self.assertEqual(len(self.app.active_alerts), 1)
        self.assertIn("2:35 PM", self.app.active_alerts[0].message)
        self.assertEqual(self.sound_player.start_calls, 2)

    def test_snooze_5m_from_modal_preserves_simultaneous_timer_alert(self):
        self.app.toggle_alarm()
        self.app.alarm_time.set("2:30 PM")
        self.app.confirm_alarm()
        self.app.toggle_timer()

        self.now_epoch = datetime.datetime(2026, 12, 15, 14, 30, 0).timestamp()
        self.mono_now = 1000.0 + 1800.0
        self.app.tick()
        alarm_modal, timer_modal = self.app.active_alerts

        alarm_modal.snooze_button.invoke()

        self.assertTrue(alarm_modal.dismissed)
        self.assertFalse(timer_modal.dismissed)
        self.assertEqual(self.app.active_alerts, [timer_modal])
        self.assertTrue(self.app.alarm_active.get())
        self.assertEqual(self.app.confirmed_alarm_time.get(), "2:35 PM")

    def test_modal_centers_over_mapped_root_window_instead_of_virtual_screen_seam(self):
        # Simulate clock placed on the right side of a screen (e.g., 1400, 100)
        self.root._mapped = True
        self.root._rootx = 1400
        self.root._rooty = 100
        self.root._width = 408
        self.root._height = 560

        self.app.toggle_alarm()
        self.app.alarm_time.set("2:30 PM")
        self.app.confirm_alarm()
        self.now_epoch = datetime.datetime(2026, 12, 15, 14, 30, 0).timestamp()
        self.app.tick()

        modal = self.app.active_alerts[0]
        # Geometry format: WxH+X+Y
        _, pos = modal.win.geometry_str.split("+", 1)
        x_str, y_str = pos.split("+")
        x_pos, y_pos = int(x_str), int(y_str)
        # Should be centered horizontally over root (1400 + (408-360)//2 = 1424)
        self.assertEqual(x_pos, 1424)
        # Should sit over the upper dial (100 + (560-195)//4 = 191)
        self.assertGreaterEqual(y_pos, 124)
        self.assertLessEqual(y_pos, 220)

    def test_update_clock_reschedules_even_if_tick_raises(self):
        with mock.patch.object(self.app, "tick", side_effect=RuntimeError("transient error")):
            with self.assertRaises(RuntimeError):
                self.app.update_clock()
        self.assertIsNotNone(self.app._tick_after_id)
        self.assertEqual(len(self.root.after_calls), 1)
        self.assertEqual(self.root.after_calls[0][1], 200)

    def test_alarm_entry_stays_bright_white_on_repeated_set_cancel_and_trigger(self):
        # 1st time clicking Set Alarm: clears placeholder and uses bright white text
        self.app.toggle_alarm()
        self.assertEqual(self.app.alarm_entry["state"], "normal")
        self.assertEqual(self.app.alarm_entry["fg"], clock.ENTRY_FG)
        self.assertEqual(self.app.alarm_time.get(), "")

        self.app.alarm_time.set("2:30 PM")
        self.app.confirm_alarm()
        self.assertEqual(self.app.alarm_entry["fg"], clock.ENTRY_FG)

        # Cancel alarm: disables entry and moves focus off the entry onto root
        self.root.focused = False
        self.app.toggle_alarm()
        self.assertEqual(self.app.alarm_entry["state"], "disabled")
        self.assertEqual(self.app.alarm_time.get(), clock.PLACEHOLDER)
        self.assertTrue(self.root.focused)

        # 2nd time clicking Set Alarm (even without <FocusIn> re-firing): bright white, no placeholder
        self.app.toggle_alarm()
        self.assertEqual(self.app.alarm_entry["state"], "normal")
        self.assertEqual(self.app.alarm_entry["fg"], clock.ENTRY_FG)
        self.assertEqual(self.app.alarm_time.get(), "")

        # Confirm, let alarm trigger, dismiss, then set a 3rd time
        self.app.alarm_time.set("2:30 PM")
        self.app.confirm_alarm()
        self.now_epoch = datetime.datetime(2026, 12, 15, 14, 30, 0).timestamp()
        self.app.tick()
        self.app.turn_off_top_alert()

        self.app.toggle_alarm()
        self.assertEqual(self.app.alarm_entry["state"], "normal")
        self.assertEqual(self.app.alarm_entry["fg"], clock.ENTRY_FG)
        self.assertEqual(self.app.alarm_time.get(), "")

    def test_alarm_entry_invalid_time_and_focus_transitions_keep_correct_color(self):
        self.app.toggle_alarm()
        self.app.alarm_time.set("not-a-time")
        self.app.confirm_alarm()

        # After invalid time dialog, entry is cleared and ready to type in bright white
        self.assertEqual(len(self.error_dialogs), 1)
        self.assertEqual(self.app.alarm_time.get(), "")
        self.assertEqual(self.app.alarm_entry["fg"], clock.ENTRY_FG)

        # Focusing out while empty shows placeholder in dim gray
        self.app.on_entry_focus_out(None)
        self.assertEqual(self.app.alarm_time.get(), clock.PLACEHOLDER)
        self.assertEqual(self.app.alarm_entry["fg"], clock.ENTRY_PLACEHOLDER_FG)

        # Focusing back in clears placeholder and restores bright white
        self.app.on_entry_focus_in(None)
        self.assertEqual(self.app.alarm_time.get(), "")
        self.assertEqual(self.app.alarm_entry["fg"], clock.ENTRY_FG)

        # KeyRelease safety net ensures typed text is never left in placeholder gray
        self.app.alarm_entry.config(fg=clock.ENTRY_PLACEHOLDER_FG)
        self.app.alarm_time.set("3:15 PM")
        self.app.alarm_entry.bindings["<KeyRelease>"](None)
        self.assertEqual(self.app.alarm_entry["fg"], clock.ENTRY_FG)

        # Focus events while disabled do not clear placeholder or change disabled styling
        self.app.toggle_alarm()
        self.assertEqual(self.app.alarm_entry["state"], "disabled")
        self.app.on_entry_focus_in(None)
        self.assertEqual(self.app.alarm_time.get(), clock.PLACEHOLDER)
        self.assertEqual(self.app.alarm_entry["fg"], clock.ENTRY_PLACEHOLDER_FG)

    def test_window_title_shows_day_of_week_and_date_and_updates_at_midnight(self):
        # Initial time in setUp is Tuesday, Dec 15, 2026
        self.assertEqual(self.root["title"], "Tuesday, Dec 15, 2026")

        # Advance past midnight to Wednesday, Dec 16, 2026
        self.now_epoch = datetime.datetime(2026, 12, 16, 0, 0, 1).timestamp()
        self.app.tick()
        self.assertEqual(self.root["title"], "Wednesday, Dec 16, 2026")

    def test_additional_alarms_can_be_added_drawn_and_triggered_independently(self):
        # Arm primary alarm for 4:00 PM
        self.app.toggle_alarm()
        self.app.alarm_time.set("4:00 PM")
        self.app.confirm_alarm()

        # Click "+ Add" to add a second alarm (auto-armed, bright white, ready for typing)
        self.app.add_alarm_button.invoke()
        self.assertEqual(len(self.app.alarm_slots), 2)
        slot2 = self.app.alarm_slots[1]
        self.assertTrue(slot2.removable)
        self.assertTrue(slot2.alarm_active.get())
        self.assertEqual(slot2.entry["state"], "normal")
        self.assertEqual(slot2.entry["fg"], clock.ENTRY_FG)
        self.assertEqual(slot2.alarm_time.get(), "")

        # Confirm second alarm for earlier time: 2:30 PM
        slot2.alarm_time.set("2:30 PM")
        slot2.confirm_button.invoke()

        # Status label reflects both alarms with earliest upcoming shown as Next
        self.assertEqual(self.app.status_label["text"], "2 Active · Next 2:30 PM")

        # Tick before either triggers -> dial shows 2 amber markers and "(+1)" badge
        self.app.tick()
        alarm_polygons = [
            item for item in self.app.canvas.items
            if item[1] == "polygon" and item[3].get("fill") == clock.ALARM_ACCENT
        ]
        self.assertEqual(len(alarm_polygons), 2)
        dial_texts = [item[3].get("text", "") for item in self.app.canvas.items if item[1] == "text"]
        self.assertIn("ALARM  2:30 PM  (+1)", dial_texts)

        # At 2:30 PM -> slot2 triggers while primary alarm (4:00 PM) stays armed
        self.now_epoch = datetime.datetime(2026, 12, 15, 14, 30, 0).timestamp()
        self.app.tick()
        self.assertEqual(len(self.app.active_alerts), 1)
        self.assertIn("2:30 PM", self.app.active_alerts[0].message)
        self.assertFalse(slot2.alarm_active.get())
        self.assertTrue(self.app.primary_alarm.alarm_active.get())
        self.assertEqual(self.app.status_label["text"], "Ringing · 2:30 PM")

        # Dismissing first alert restores status to the remaining armed alarm
        self.app.turn_off_top_alert()
        self.assertEqual(self.app.status_label["text"], "Active · 4:00 PM")

        # At 4:00 PM -> primary alarm triggers independently
        self.now_epoch = datetime.datetime(2026, 12, 15, 16, 0, 0).timestamp()
        self.app.tick()
        self.assertEqual(len(self.app.active_alerts), 1)
        self.assertIn("4:00 PM", self.app.active_alerts[0].message)

    def test_snoozing_additional_alarm_preserves_primary_alarm(self):
        # Primary at 4:00 PM, additional alarm at 2:30 PM
        self.app.toggle_alarm()
        self.app.alarm_time.set("4:00 PM")
        self.app.confirm_alarm()

        slot2 = self.app.add_alarm_slot()
        slot2.alarm_time.set("2:30 PM")
        self.app.confirm_alarm_slot(slot2)

        # Trigger slot2 at 2:30 PM, then Snooze 5m
        self.now_epoch = datetime.datetime(2026, 12, 15, 14, 30, 0).timestamp()
        self.app.tick()
        self.app.snooze_alert_button.invoke()

        # slot2 is snoozed for 2:35 PM; primary alarm remains untouched at 4:00 PM
        self.assertTrue(slot2.alarm_active.get())
        self.assertTrue(slot2.alarm_snoozed)
        self.assertEqual(slot2.confirmed_alarm_time.get(), "2:35 PM")
        self.assertTrue(self.app.primary_alarm.alarm_active.get())
        self.assertFalse(self.app.primary_alarm.alarm_snoozed)
        self.assertEqual(self.app.primary_alarm.confirmed_alarm_time.get(), "4:00 PM")
        self.assertEqual(self.app.status_label["text"], "2 Active · Next 2:35 PM")

        # At 2:35 PM, snoozed slot2 fires again
        self.now_epoch = datetime.datetime(2026, 12, 15, 14, 35, 0).timestamp()
        self.app.tick()
        self.assertEqual(len(self.app.active_alerts), 1)
        self.assertIn("2:35 PM", self.app.active_alerts[0].message)

    def test_removing_additional_alarm_and_max_alarms_cap(self):
        # Fill up to MAX_ALARMS
        while len(self.app.alarm_slots) < clock.MAX_ALARMS:
            self.assertEqual(self.app.add_alarm_button["state"], "normal")
            self.app.add_alarm_button.invoke()

        self.assertEqual(len(self.app.alarm_slots), clock.MAX_ALARMS)
        self.assertEqual(self.app.add_alarm_button["state"], "disabled")
        self.assertIsNone(self.app.add_alarm_slot())

        # Arm the last slot, then remove it via its × button -> cancels it and re-enables + Add
        last_slot = self.app.alarm_slots[-1]
        last_slot.alarm_time.set("2:30 PM")
        self.app.confirm_alarm_slot(last_slot)
        last_slot.remove_button.invoke()

        self.assertEqual(len(self.app.alarm_slots), clock.MAX_ALARMS - 1)
        self.assertTrue(last_slot.row_frame.destroyed)
        self.assertEqual(self.app.add_alarm_button["state"], "normal")

        # Removed alarm must not trigger at 2:30 PM
        self.now_epoch = datetime.datetime(2026, 12, 15, 14, 30, 0).timestamp()
        self.app.tick()
        self.assertEqual(len(self.app.active_alerts), 0)

        # Primary alarm slot is never removable
        self.app.remove_alarm_slot(self.app.primary_alarm)
        self.assertIn(self.app.primary_alarm, self.app.alarm_slots)

    def test_simultaneous_same_time_alarms_trigger_stack_and_dismiss_or_snooze_independently(self):
        # Set 3 alarms all for the exact same time: 2:30 PM
        self.app.toggle_alarm()
        self.app.alarm_time.set("2:30 PM")
        self.app.confirm_alarm()

        slot2 = self.app.add_alarm_slot()
        slot2.alarm_time.set("2:30 PM")
        self.app.confirm_alarm_slot(slot2)

        slot3 = self.app.add_alarm_slot()
        slot3.alarm_time.set("2:30 PM")
        self.app.confirm_alarm_slot(slot3)

        self.assertEqual(self.app.status_label["text"], "3 Active · Next 2:30 PM")

        # At 2:30 PM -> all 3 trigger with staggered positions
        self.now_epoch = datetime.datetime(2026, 12, 15, 14, 30, 0).timestamp()
        self.app.tick()

        self.assertEqual(len(self.app.active_alerts), 3)
        geometries = {m.win.geometry_str for m in self.app.active_alerts}
        self.assertEqual(len(geometries), 3)
        self.assertIn("+2 more", self.app.alert_banner_title["text"])
        self.assertTrue(self.sound_player.is_playing)

        # Snooze the top alert (slot3) -> slot3 re-arms for 2:35 PM while 2 alerts remain ringing
        self.app.snooze_alert_button.invoke()
        self.assertEqual(len(self.app.active_alerts), 2)
        self.assertTrue(slot3.alarm_active.get())
        self.assertEqual(slot3.confirmed_alarm_time.get(), "2:35 PM")
        self.assertTrue(self.sound_player.is_playing)
        self.assertIn("+1 more", self.app.alert_banner_title["text"])

        # Dismiss second alert -> 1 alert still ringing
        self.app.turn_off_top_alert()
        self.assertEqual(len(self.app.active_alerts), 1)
        self.assertTrue(self.sound_player.is_playing)

        # Dismiss final alert -> sound stops, banner hides, status reflects snoozed slot3
        self.app.turn_off_top_alert()
        self.assertEqual(len(self.app.active_alerts), 0)
        self.assertFalse(self.app.alert_banner_visible)
        self.assertFalse(self.sound_player.is_playing)
        self.assertEqual(self.app.status_label["text"], "Snoozed · 2:35 PM")

    def test_three_way_simultaneous_two_alarms_and_timer_turn_off_all(self):
        self.app.toggle_alarm()
        self.app.alarm_time.set("2:30 PM")
        self.app.confirm_alarm()

        slot2 = self.app.add_alarm_slot()
        slot2.alarm_time.set("2:30 PM")
        self.app.confirm_alarm_slot(slot2)

        self.app.toggle_timer()

        self.now_epoch = datetime.datetime(2026, 12, 15, 14, 30, 0).timestamp()
        self.mono_now = 1000.0 + 1800.0
        self.app.tick()

        self.assertEqual(len(self.app.active_alerts), 3)
        self.assertEqual([m.kind for m in self.app.active_alerts], ["alarm", "alarm", "timer"])

        # turn_off_all_alerts clears every modal, stops sound, hides banner, resets dial
        self.app.turn_off_all_alerts()
        self.assertEqual(len(self.app.active_alerts), 0)
        self.assertFalse(self.app.alert_banner_visible)
        self.assertFalse(self.sound_player.is_playing)
        self.assertEqual(self.app.canvas.item_configs["dial_face"]["fill"], clock.DIAL_BG)

        # Calling turn_off_top_alert when nothing is active is safe
        self.app.turn_off_top_alert()
        self.assertFalse(self.sound_player.is_playing)

    def test_snooze_slot_selection_fallbacks_when_original_slot_removed_or_rearmed(self):
        # Case 1: Original slot removed while ringing -> picks an inactive slot if available
        slot2 = self.app.add_alarm_slot()
        slot2.alarm_time.set("2:30 PM")
        self.app.confirm_alarm_slot(slot2)

        self.now_epoch = datetime.datetime(2026, 12, 15, 14, 30, 0).timestamp()
        self.app.tick()
        self.assertEqual(len(self.app.active_alerts), 1)

        # User removes slot2 while its alert is ringing, then clicks Snooze 5m
        self.app.remove_alarm_slot(slot2)
        self.app.snooze_alert_button.invoke()
        self.assertTrue(self.app.primary_alarm.alarm_active.get())
        self.assertTrue(self.app.primary_alarm.alarm_snoozed)
        self.assertEqual(self.app.primary_alarm.confirmed_alarm_time.get(), "2:35 PM")

        # Case 2: All existing slots armed and below MAX_ALARMS -> creates a new slot for snooze
        self.app.toggle_alarm()  # reset primary
        self.app.toggle_alarm()
        self.app.alarm_time.set("2:31 PM")
        self.app.confirm_alarm()

        self.now_epoch = datetime.datetime(2026, 12, 15, 14, 31, 0).timestamp()
        self.app.tick()
        # User manually re-arms primary for 5:00 PM while the 2:31 PM alert is still open
        self.app.toggle_alarm()
        self.app.alarm_time.set("5:00 PM")
        self.app.confirm_alarm()

        # Snoozing the open alert should NOT overwrite 5:00 PM; it allocates a new slot
        self.app.snooze_alert_button.invoke()
        self.assertEqual(len(self.app.alarm_slots), 2)
        self.assertEqual(self.app.primary_alarm.confirmed_alarm_time.get(), "5:00 PM")
        self.assertEqual(self.app.alarm_slots[1].confirmed_alarm_time.get(), "2:36 PM")
        self.assertTrue(self.app.alarm_slots[1].alarm_snoozed)

        # Case 3: All MAX_ALARMS slots armed -> falls back safely to primary_alarm
        while len(self.app.alarm_slots) < clock.MAX_ALARMS:
            s = self.app.add_alarm_slot()
            s.alarm_time.set("6:00 PM")
            self.app.confirm_alarm_slot(s)
        chosen = self.app._choose_snooze_slot(preferred_slot=None)
        self.assertIs(chosen, self.app.primary_alarm)

    def test_chronological_next_alarm_ordering_across_midnight_wrap(self):
        # Current time: 2:29 PM
        # Slot 1: 1:00 PM (tomorrow!), Slot 2: 3:00 PM (today), Slot 3: 2:35 PM (today, earliest!)
        self.app.toggle_alarm()
        self.app.alarm_time.set("1:00 PM")
        self.app.confirm_alarm()

        slot2 = self.app.add_alarm_slot()
        slot2.alarm_time.set("3:00 PM")
        self.app.confirm_alarm_slot(slot2)

        slot3 = self.app.add_alarm_slot()
        slot3.alarm_time.set("2:35 PM")
        self.app.confirm_alarm_slot(slot3)

        self.assertEqual(self.app.status_label["text"], "3 Active · Next 2:35 PM")

        # Cancel slot3 (2:35 PM) -> Next becomes 3:00 PM
        self.app.toggle_alarm_slot(slot3)
        self.assertEqual(self.app.status_label["text"], "2 Active · Next 3:00 PM")

        # Cancel slot2 (3:00 PM) -> Only tomorrow's 1:00 PM remains
        self.app.toggle_alarm_slot(slot2)
        self.assertEqual(self.app.status_label["text"], "Active · 1:00 PM")

    def test_additional_slot_entry_validation_return_key_and_bright_white_color(self):
        slot2 = self.app.add_alarm_slot()

        # Invalid time on slot2 clears slot2 to bright white and does not disturb primary
        slot2.alarm_time.set("bad")
        slot2.entry.bindings["<Return>"](None)
        self.assertEqual(len(self.error_dialogs), 1)
        self.assertEqual(slot2.alarm_time.get(), "")
        self.assertEqual(slot2.entry["fg"], clock.ENTRY_FG)
        self.assertFalse(self.app.primary_alarm.alarm_active.get())

        # Focus out while empty -> placeholder gray; focus out with text -> bright white
        slot2.entry.bindings["<FocusOut>"](None)
        self.assertEqual(slot2.alarm_time.get(), clock.PLACEHOLDER)
        self.assertEqual(slot2.entry["fg"], clock.ENTRY_PLACEHOLDER_FG)

        slot2.entry.bindings["<FocusIn>"](None)
        self.assertEqual(slot2.alarm_time.get(), "")
        self.assertEqual(slot2.entry["fg"], clock.ENTRY_FG)

        slot2.alarm_time.set("3:45 PM")
        slot2.entry.bindings["<FocusOut>"](None)
        self.assertEqual(slot2.entry["fg"], clock.ENTRY_FG)

        # Pressing Return confirms slot2 specifically
        slot2.entry.bindings["<Return>"](None)
        self.assertEqual(slot2.confirmed_alarm_time.get(), "3:45 PM")
        self.assertEqual(self.app.primary_alarm.confirmed_alarm_time.get(), "")

        # Canceling and re-enabling slot2 keeps bright white text
        slot2.toggle_button.invoke()
        self.assertEqual(slot2.entry["state"], "disabled")
        # Confirming a disabled slot is a no-op
        self.app.confirm_alarm_slot(slot2)
        self.assertEqual(slot2.confirmed_alarm_time.get(), "")
        # FocusOut while disabled is a no-op
        slot2.entry.bindings["<FocusOut>"](None)
        self.assertEqual(slot2.alarm_time.get(), clock.PLACEHOLDER)

        slot2.toggle_button.invoke()
        self.assertEqual(slot2.entry["state"], "normal")
        self.assertEqual(slot2.entry["fg"], clock.ENTRY_FG)
        self.assertEqual(slot2.alarm_time.get(), "")

    def test_timer_full_circle_dial_and_midnight_count_rollover(self):
        self.app.toggle_timer()
        # Tick immediately (remaining == 1800 -> fraction == 1.0 -> draws full oval arc)
        self.app.tick()
        timer_ovals = [
            item for item in self.app.canvas.items
            if item[1] == "oval" and item[3].get("outline") == clock.TIMER_ACCENT
        ]
        self.assertEqual(len(timer_ovals), 1)

        # Complete timer on Dec 15 -> count becomes 1
        self.mono_now = 1000.0 + 1800.0
        self.app.tick()
        self.assertEqual(self.app.timer_count_label["text"], "Today: 1")
        self.app.turn_off_all_alerts()

        # Roll over to Dec 16 -> daily count resets to 0 for the new day
        self.now_epoch = datetime.datetime(2026, 12, 16, 0, 1, 0).timestamp()
        self.app.tick()
        self.assertEqual(self.app.timer_count_label["text"], "Today: 0")
        self.assertEqual(self.app.timer_count_date, "2026-12-16")
        # Dec 15 count is preserved on disk
        self.assertEqual(clock.load_timer_counts(self.stats_path)["2026-12-15"], 1)

    def test_flash_step_and_modal_edge_cases(self):
        # Test AlertModal with grace_ms=0, idempotent dismiss, and snooze without callback
        dismissed = []
        modal = clock.AlertModal(
            root=self.root,
            kind="alarm",
            title="Test",
            message="Ring",
            subtitle="",
            accent_color=clock.ALARM_ACCENT,
            on_dismiss=dismissed.append,
            on_snooze=None,
            grace_ms=0,
            keep_on_top_ms=0,
        )
        self.assertTrue(modal.escape_enabled)
        self.assertIn("<Escape>", modal.win.bindings)

        # _handle_snooze with on_snooze=None falls back to dismiss
        modal._handle_snooze()
        self.assertTrue(modal.dismissed)
        self.assertEqual(len(dismissed), 1)

        # Post-dismiss operations are safe no-ops
        modal.dismiss()
        modal._handle_snooze()
        modal.bring_to_front(force_focus=True)
        modal._enable_escape_dismiss()
        modal._keep_on_top_tick()
        self.assertEqual(len(dismissed), 1)

        # Flash step toggles lit/unlit and stops when no alerts remain
        self.app.toggle_timer()
        self.mono_now = 1000.0 + 1800.0
        self.app.tick()
        self.assertTrue(self.app._flash_lit)
        self.app._flash_step()
        self.assertFalse(self.app._flash_lit)
        self.app.active_alerts.clear()
        self.app._flash_step()
        self.assertIsNone(self.app.flash_after_id)

    def test_auto_start_and_main_entry_point(self):
        root2 = FakeWidget()
        app2 = clock.AnalogClockApp(
            root=root2,
            stats_path=self.stats_path,
            wall_clock=lambda: self.now_epoch,
            monotonic_clock=lambda: self.mono_now,
            sound_player=FakeSoundPlayer(),
            auto_start=True,
        )
        self.assertIsNotNone(app2._tick_after_id)
        tick_id = app2._tick_after_id
        app2.on_close()
        self.assertIsNone(app2._tick_after_id)
        self.assertIn(tick_id, root2.cancelled_after_ids)
        self.assertTrue(root2.destroyed)

        with mock.patch.object(clock, "AnalogClockApp") as mock_cls:
            clock.main()
            mock_cls.assert_called_once_with()
            mock_cls.return_value.run.assert_called_once_with()


class TestRealTkModalIntegration(unittest.TestCase):
    """Runs against a real Tk display when DISPLAY is available."""

    def test_real_tk_alert_modal_is_topmost_and_modal(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"No Tk display available in this environment: {exc}")

        dismissed = []
        try:
            root.withdraw()
            modal = clock.AlertModal(
                root=root,
                kind="alarm",
                title="Alarm",
                message="Alarm triggered at 2:30 PM!",
                subtitle="Triggered at 2:30:00 PM",
                accent_color=clock.ALARM_ACCENT,
                on_dismiss=dismissed.append,
                on_snooze=lambda m: m.dismiss(),
                grace_ms=10,
                keep_on_top_ms=100,
            )
            root.update()
            self.assertEqual(int(modal.win.attributes("-topmost")), 1)
            self.assertEqual(modal.win.winfo_exists(), 1)
            self.assertEqual(modal.dismiss_button["text"], "Turn Off Alarm")
            self.assertIsNotNone(modal.snooze_button)
            self.assertIsNone(modal.win.grab_current())
            modal.dismiss()
            root.update()
            self.assertEqual(len(dismissed), 1)
        finally:
            try:
                root.destroy()
            except tk.TclError:
                pass

    def test_real_tk_in_window_alert_banner_shows_and_turns_off_cleanly(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"No Tk display available in this environment: {exc}")

        with tempfile.TemporaryDirectory() as tmpdir:
            stats_path = os.path.join(tmpdir, "timer_counts.json")
            sound_player = FakeSoundPlayer()
            app = None
            try:
                root.withdraw()
                app = clock.AnalogClockApp(
                    root=root,
                    stats_path=stats_path,
                    sound_player=sound_player,
                    auto_start=False,
                )
                root.update()
                self.assertFalse(app.alert_banner_visible)

                modal = app.trigger_alert(
                    kind="alarm",
                    title="Alarm",
                    message="Alarm triggered at 2:30 PM!",
                    subtitle="Triggered at 2:30:00 PM",
                    display_label="2:30 PM",
                )
                root.update()
                self.assertTrue(app.alert_banner_visible)
                self.assertEqual(app.turn_off_alert_button["text"], "Turn Off Alarm")
                self.assertIsNone(modal.win.grab_current())

                app.turn_off_alert_button.invoke()
                root.update()
                self.assertFalse(app.alert_banner_visible)
                self.assertEqual(len(app.active_alerts), 0)
                self.assertFalse(sound_player.is_playing)
            finally:
                if app is not None:
                    app.on_close()
                else:
                    try:
                        root.destroy()
                    except tk.TclError:
                        pass

    def test_real_tk_multiple_alarms_add_bright_text_trigger_snooze_and_remove(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"No Tk display available in this environment: {exc}")

        with tempfile.TemporaryDirectory() as tmpdir:
            stats_path = os.path.join(tmpdir, "timer_counts.json")
            sound_player = FakeSoundPlayer()
            now_box = [datetime.datetime(2026, 12, 31, 14, 29, 0).timestamp()]
            app = None
            try:
                root.withdraw()
                app = clock.AnalogClockApp(
                    root=root,
                    stats_path=stats_path,
                    wall_clock=lambda: now_box[0],
                    sound_player=sound_player,
                    info_dialog_fn=lambda *_a, **_kw: None,
                    error_dialog_fn=lambda *_a, **_kw: None,
                    auto_start=False,
                )
                root.update()
                self.assertEqual(root.title(), "Thursday, Dec 31, 2026")

                # Primary alarm for 4:00 PM
                app.alarm_button.invoke()
                root.update()
                self.assertEqual(app.alarm_entry["fg"], clock.ENTRY_FG)
                app.alarm_time.set("4:00 PM")
                app.confirm_button.invoke()

                # Add second alarm via + Add button -> bright white, confirm for 2:30 PM
                app.add_alarm_button.invoke()
                root.update()
                self.assertEqual(len(app.alarm_slots), 2)
                slot2 = app.alarm_slots[1]
                self.assertEqual(slot2.entry["fg"], clock.ENTRY_FG)
                slot2.alarm_time.set("2:30 PM")
                slot2.confirm_button.invoke()
                root.update()
                self.assertEqual(app.status_label["text"], "2 Active · Next 2:30 PM")

                # Trigger second alarm, snooze it, verify primary stays at 4:00 PM
                now_box[0] = datetime.datetime(2026, 12, 31, 14, 30, 0).timestamp()
                app.tick()
                root.update()
                self.assertEqual(len(app.active_alerts), 1)
                app.snooze_alert_button.invoke()
                root.update()
                self.assertEqual(slot2.confirmed_alarm_time.get(), "2:35 PM")
                self.assertEqual(app.primary_alarm.confirmed_alarm_time.get(), "4:00 PM")

                # Remove second alarm slot cleanly
                slot2.remove_button.invoke()
                root.update()
                self.assertEqual(len(app.alarm_slots), 1)
                self.assertEqual(app.status_label["text"], "Active · 4:00 PM")
            finally:
                if app is not None:
                    app.on_close()
                else:
                    try:
                        root.destroy()
                    except tk.TclError:
                        pass


if __name__ == "__main__":
    unittest.main()
