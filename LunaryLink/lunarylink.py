"""LunaryLink: use your Windows PC as Bluetooth headphones for a Nintendo Switch.

Needs Windows 10 (version 2004) or newer, Bluetooth, and Switch system 13.0.0+.

Install:  py -m pip install pywebview pycaw winrt-runtime winrt-Windows.Foundation winrt-Windows.Foundation.Collections winrt-Windows.Devices.Enumeration winrt-Windows.Media.Audio
Run:      py lunarylink.py   (lunarylink_ui.html must be in the same folder)

While the app is open, the PC is discoverable over Bluetooth. "Show PC as
headphones" changes two Windows registry values (needs admin and a restart) so
other devices see an audio device instead of a computer. "Undo" puts them back.
"""
import asyncio
import ctypes
import json
import os
import platform
import sys
import threading
from pathlib import Path

try:
    from winrt.windows.devices.enumeration import DeviceInformation
    from winrt.windows.media.audio import (AudioPlaybackConnection,
                                           AudioPlaybackConnectionOpenResultStatus,
                                           AudioPlaybackConnectionState)
    import winrt.windows.foundation               # noqa: F401 (needed at runtime)
    import winrt.windows.foundation.collections   # noqa: F401 (needed at runtime)
    IMPORT_ERROR = None
except ImportError as error:
    IMPORT_ERROR = error


async def find_devices():
    """Paired Bluetooth devices that can send audio to this PC, as {name: id}."""
    selector = AudioPlaybackConnection.get_device_selector()
    found = {}
    for device in await DeviceInformation.find_all_async(selector, []):
        name = device.name
        if name in found:
            name = f"{name} ({len(found) + 1})"
        found[name] = device.id
    return found


async def stay_connected(device_id, report, retry_seconds=3):
    """Accept the device's audio and keep reconnecting until cancelled."""
    connection = AudioPlaybackConnection.try_create_from_id(device_id)
    if connection is None:
        report("idle", "Windows can't take audio from this device. Is it the Switch?")
        return
    failures = 0
    try:
        await connection.start_async()      # allow the device to connect
        report("waiting", "Connecting...")
        while True:
            if connection.state == AudioPlaybackConnectionState.OPENED:
                failures = 0
                report("connected", "Connected. Audio is streaming to PC.")
            else:
                try:
                    result = await connection.open_async()
                    ok = result.status == AudioPlaybackConnectionOpenResultStatus.SUCCESS
                    reason = result.status.name.replace("_", " ").lower()
                except OSError as error:
                    ok, reason = False, str(error)
                if ok:
                    report("connected", "Connected. Audio is streaming to PC.")
                else:
                    failures += 1
                    report("waiting", "Waiting for the Switch. Select this PC under "
                                      f"Bluetooth Audio. (try {failures}: {reason})")
            await asyncio.sleep(retry_seconds)
    finally:
        connection.close()


def make_discoverable():
    """Let other devices find this PC. Lasts only while this program is running."""
    try:
        bluetooth = ctypes.WinDLL("bthprops.cpl")
    except (AttributeError, OSError):
        return False
    for name, args in (("BluetoothEnableIncomingConnections", [ctypes.c_void_p, ctypes.c_int]),
                       ("BluetoothEnableDiscovery", [ctypes.c_void_p, ctypes.c_int]),
                       ("BluetoothIsDiscoverable", [ctypes.c_void_p])):
        getattr(bluetooth, name).argtypes = args
    bluetooth.BluetoothEnableIncomingConnections(None, True)    # None = every radio
    bluetooth.BluetoothEnableDiscovery(None, True)
    return bool(bluetooth.BluetoothIsDiscoverable(None))


# Documented by Microsoft under "Bluetooth registry entries".
CLASS_KEY = r"SYSTEM\CurrentControlSet\Services\BTHPORT\Parameters"
HEADPHONES = {"COD Major": 0x04, "COD Type": 0x06}    # audio/video, headphones
BACKUP = "SwitchWireless backup"


def set_headphones(enable):
    """Change (or restore) the device type this PC reports. Needs admin rights."""
    import winreg
    access = winreg.KEY_READ | winreg.KEY_WRITE | winreg.KEY_WOW64_64KEY
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, CLASS_KEY, 0, access) as key:
        def read(name):
            try:
                return winreg.QueryValueEx(key, name)[0]
            except FileNotFoundError:
                return None

        saved = read(BACKUP)
        if enable:
            if saved is None:     # remember the original values only once
                original = {name: read(name) for name in HEADPHONES}
                winreg.SetValueEx(key, BACKUP, 0, winreg.REG_SZ, json.dumps(original))
            for name, value in HEADPHONES.items():
                winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, value)
        elif saved is not None:
            for name, value in json.loads(saved).items():
                if value is None:
                    if read(name) is not None:
                        winreg.DeleteValue(key, name)
                else:
                    winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, value)
            winreg.DeleteValue(key, BACKUP)


def run_as_admin(mode):
    """Restart this script with a Windows admin prompt to change the device type."""
    arguments = f'"{os.path.abspath(__file__)}" --headphones {mode}'
    result = ctypes.windll.shell32.ShellExecuteW(
        None, "runas", sys.executable, arguments, None, 0)
    return result > 32


def message_box(text):
    try:
        ctypes.windll.user32.MessageBoxW(None, text, "LunaryLink", 0)
    except AttributeError:
        print(text)


def admin_task(mode):
    try:
        set_headphones(mode == "on")
    except (OSError, ValueError) as error:
        message_box(f"Couldn't change the setting: {error}")
    else:
        message_box("Done. Restart your PC to apply it.")


class Sound:
    """Volume and level of the Switch's audio only.

    A connected Bluetooth source is played by Windows' own audio service
    (Audiosrv), not by this app, so that service's stream is the one to adjust.
    The PC volume and your call are never touched.
    """

    def __init__(self):
        self.streams = []         # (volume control, level meter)
        self.original = None      # volume to put back when the app closes
        try:
            sys.coinit_flags = 0  # this thread must not be a single-threaded apartment
            import psutil
            from pycaw.api.endpointvolume import IAudioMeterInformation
            from pycaw.pycaw import AudioUtilities
            self._tools = psutil, IAudioMeterInformation, AudioUtilities
        except (ImportError, OSError):
            self._tools = None

    def find(self):
        """Look for the Switch's stream; it only exists while connected."""
        if not self._tools:
            return
        psutil, meter_type, utilities = self._tools
        try:
            service = psutil.win_service_get("audiosrv").pid()
            self.streams = [
                (session.SimpleAudioVolume, session._ctl.QueryInterface(meter_type))
                for session in utilities.GetAllSessions()
                if session.ProcessId == service]
        except Exception:         # no output device, or Windows refused
            self.streams = []

    def forget(self):
        self.streams = []

    def read(self):
        """Return (peak level 0..1, volume 0..100 or None if unavailable)."""
        try:
            if not self.streams:
                return 0.0, None
            return (max(float(meter.GetPeakValue()) for _, meter in self.streams),
                    round(self.streams[0][0].GetMasterVolume() * 100))
        except Exception:
            self.streams = []
            return 0.0, None

    def set_volume(self, percent):
        try:
            value = min(max(float(percent), 0.0), 100.0) / 100
            for volume, _ in self.streams:
                if self.original is None:
                    self.original = volume.GetMasterVolume()
                volume.SetMasterVolume(value, None)
        except Exception:
            self.streams = []

    def restore(self):
        """Windows remembers this level, so put it back before leaving."""
        if self.original is None:
            return
        self.find()
        try:
            for volume, _ in self.streams:
                volume.SetMasterVolume(self.original, None)
        except Exception:
            pass


class Controller:
    """Everything behind the window. All of it runs on one background thread."""

    def __init__(self):
        self.devices = {}
        self.selected = ""
        self.task = None          # the running connection, if any
        self.search = None        # the running device search, if any
        self.device_id = None     # the device we're connecting to
        self.auto = True          # connect to the Switch as soon as it's paired
        self.quiet = False
        self.link = "idle"        # idle, waiting or connected
        self.message = "Starting..."
        self.sound = None
        self.state = self.snapshot()
        self.loop = asyncio.new_event_loop()

    def start(self):
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        asyncio.run_coroutine_threadsafe(self.run(), self.loop)

    def do(self, action, *args):
        """Run an action from the window on the background thread."""
        self.loop.call_soon_threadsafe(action, *args)

    async def run(self):
        self.sound = Sound()
        if not make_discoverable():
            self.report("idle", "Couldn't make this PC visible. Click 'Pair on PC' and keep that page open.")
        else:
            self.report("idle", "This PC is visible. Pair your Switch to begin.")
        self.quiet = True
        self.search = asyncio.ensure_future(find_devices())
        ticks = 0
        while True:
            self.tick()
            if self.link != "connected":
                self.sound.forget()
            elif ticks % 10 == 0 or not self.sound.streams and ticks % 3 == 0:
                self.sound.find()
            ticks += 1
            if ticks % 10 == 0:       # every second, look for new or removed pairings
                self.refresh(quiet=True)
            level, volume = self.sound.read()
            self.state = self.snapshot(level, volume)
            await asyncio.sleep(0.1)

    def snapshot(self, level=0.0, volume=None):
        return {"pc": platform.node(), "devices": list(self.devices),
                "selected": self.selected, "active": self.task is not None,
                "link": self.link, "message": self.message,
                "level": level, "volume": volume}

    def report(self, link, message):
        self.link, self.message = link, message

    def tick(self):
        if self.search and self.search.done():
            self.show_devices()
        if self.task and self.task.done():
            if not self.task.cancelled() and self.task.exception():
                self.report("idle", f"Connection failed: {self.task.exception()}")
            self.auto = False         # don't retry a device that can't work
            self.task = None
            self.link = "idle"

    def refresh(self, quiet=False):
        if self.search:
            return
        self.quiet = quiet
        if not quiet and not self.task:
            self.report("idle", "Looking for paired devices...")
        self.search = asyncio.ensure_future(find_devices())

    def show_devices(self):
        search, self.search = self.search, None
        try:
            self.devices = search.result()
        except Exception as error:
            if not self.task:
                self.report("idle", f"Couldn't list Bluetooth devices: {error}")
            return
        names = list(self.devices)
        likely = [n for n in names if "nintendo" in n.lower() or "switch" in n.lower()]
        if self.selected not in names:
            self.selected = (likely or names or [""])[0]
        if self.task:
            if self.device_id not in self.devices.values():   # pairing was removed
                self.disconnect()
                self.report("idle", "The pairing was removed. Waiting for you to pair again.")
        elif self.auto and likely:
            self.selected = likely[0]
            self.connect()
        elif not self.quiet:
            self.report("idle", "Select your Switch and click Connect." if names else
                        "No paired device found. Follow the pairing guide below.")

    def select(self, name):
        if name in self.devices and name != self.selected:
            was_active = self.task is not None
            self.disconnect()
            self.selected = name
            if was_active:
                self.connect()

    def toggle(self):
        if self.task:
            self.auto = False         # you chose to disconnect, so stay disconnected
            self.disconnect()
            self.report("idle", "Disconnected.")
        else:
            self.auto = True
            self.connect()

    def connect(self):
        self.device_id = self.devices.get(self.selected)
        if not self.device_id:
            self.report("idle", "Pair your Switch first.")
            return
        self.report("waiting", "Connecting...")
        self.task = asyncio.ensure_future(stay_connected(self.device_id, self.report))

    def disconnect(self):
        if self.task:
            self.task.cancel()        # closes the Bluetooth connection
            self.task = None
        self.link = "idle"

    def set_volume(self, percent):
        if self.sound:
            self.sound.set_volume(percent)

    async def shutdown(self):
        if self.sound:
            self.sound.restore()      # before disconnecting, while the stream exists
        self.disconnect()
        await asyncio.sleep(0.2)      # let the connection close

    def stop(self):
        try:
            asyncio.run_coroutine_threadsafe(self.shutdown(), self.loop).result(timeout=3)
        except Exception:
            pass

    def pair(self):
        try:
            os.startfile("ms-settings:bluetooth")
        except (AttributeError, OSError):
            self.report(self.link, "Open Windows Settings > Bluetooth & devices yourself.")

    def change_type(self, mode):
        try:
            started = mode in ("on", "off") and run_as_admin(mode)
        except (AttributeError, OSError):
            started = False
        if not started:
            self.report(self.link, "Nothing changed: this needs admin permission.")


class Api:
    """What the window's buttons are allowed to call."""

    def __init__(self, controller):
        self._controller = controller     # underscore: not exposed to the page

    def get_state(self):
        return self._controller.state

    def pair(self):
        self._controller.do(self._controller.pair)

    def refresh(self):
        self._controller.do(self._controller.refresh)

    def toggle(self):
        self._controller.do(self._controller.toggle)

    def select(self, name):
        self._controller.do(self._controller.select, name)

    def set_volume(self, percent):
        self._controller.do(self._controller.set_volume, percent)

    def change_type(self, mode):
        self._controller.do(self._controller.change_type, mode)


def dark_title_bar():
    try:
        window = ctypes.windll.user32.FindWindowW(None, "LunaryLink")
        on = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(window), 20, ctypes.byref(on), ctypes.sizeof(on))
    except (AttributeError, OSError):
        pass


def main():
    if IMPORT_ERROR:
        message_box(f"Missing Windows Bluetooth library: {IMPORT_ERROR}\n\n"
                    "Run the install command at the top of lunarylink.py.")
        return
    try:
        import webview
    except ImportError as error:
        message_box(f"Missing window library: {error}\n\nRun: py -m pip install pywebview")
        return
    page = Path(__file__).with_name("lunarylink_ui.html")
    if not page.exists():
        message_box("Put lunarylink_ui.html in the same folder as lunarylink.py.")
        return
    controller = Controller()
    window = webview.create_window(
        "LunaryLink", html=page.read_text(encoding="utf-8"), js_api=Api(controller),
        width=1040, height=710, min_size=(780, 540), background_color="#1f2429")
    window.events.shown += dark_title_bar
    controller.start()
    webview.start()               # returns when the window is closed
    controller.stop()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--headphones"] and sys.argv[2:] in (["on"], ["off"]):
        admin_task(sys.argv[2])
        sys.exit()
    main()
