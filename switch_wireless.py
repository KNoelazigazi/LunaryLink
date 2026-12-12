"""Switch Wireless: use your Windows PC as Bluetooth headphones for a Nintendo Switch.

Needs Windows 10 (version 2004) or newer, Bluetooth, and Switch system 13.0.0+.

Install:  py -m pip install winrt-runtime winrt-Windows.Foundation winrt-Windows.Foundation.Collections winrt-Windows.Devices.Enumeration winrt-Windows.Media.Audio
Run:      py switch_wireless.py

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
import tkinter as tk
from tkinter import ttk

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
        report("Windows can't take audio from this device. Is it the Switch?")
        return
    failures = 0
    try:
        await connection.start_async()      # allow the device to connect
        report("Connecting...")
        while True:
            if connection.state == AudioPlaybackConnectionState.OPENED:
                failures = 0
                report("Connected. You should hear your Switch.")
            else:
                try:
                    result = await connection.open_async()
                    ok = result.status == AudioPlaybackConnectionOpenResultStatus.SUCCESS
                    reason = result.status.name.replace("_", " ").lower()
                except OSError as error:
                    ok, reason = False, str(error)
                if ok:
                    continue_text = "Connected. You should hear your Switch."
                else:
                    failures += 1
                    continue_text = (f"Waiting for the Switch ({reason}, try {failures}). "
                                     "On the Switch, select this PC under Bluetooth Audio.")
                report(continue_text)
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


def admin_task(mode):
    from tkinter import messagebox
    window = tk.Tk()
    window.withdraw()
    try:
        set_headphones(mode == "on")
    except (OSError, ValueError) as error:
        messagebox.showerror("Switch Wireless", f"Couldn't change the setting: {error}")
    else:
        messagebox.showinfo("Switch Wireless", "Done. Restart your PC to apply it.")
    window.destroy()


class App:
    def __init__(self, root):
        self.root = root
        self.devices = {}
        self.task = None          # the running connection, if any
        self.search = None        # the running device search, if any
        self.device_id = None     # the device we're connecting to
        self.auto = True          # connect to the Switch as soon as it's paired
        self.ticks = 0
        self.message = "Looking for paired devices..."
        root.title("Switch Wireless")
        root.resizable(False, False)

        # Bluetooth calls run on their own thread so the window never freezes.
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()

        frame = ttk.Frame(root, padding=16)
        frame.grid()

        visible = make_discoverable()
        heading = (f"This PC is now visible over Bluetooth, usually as '{platform.node()}'."
                   if visible else
                   "Couldn't make this PC visible. Click 'Pair on PC' and keep that page open.")
        ttk.Label(frame, justify="left", text=(
            f"{heading}\n\n"
            "First time only:\n"
            "1. On the Switch: System Settings > Bluetooth Audio > Pair Device.\n"
            "2. Select your PC and accept the prompt on the PC (no prompt? click 'Pair on PC').\n"
            "3. The app connects by itself. Leave it open."
        )).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 12))

        self.device_box = ttk.Combobox(frame, state="readonly", width=46)
        self.device_box.grid(row=1, column=0, columnspan=3, sticky="ew", pady=4)

        ttk.Button(frame, text="Pair on PC", command=self.open_settings).grid(row=2, column=0, pady=8)
        ttk.Button(frame, text="Refresh", command=self.refresh).grid(row=2, column=1, pady=8)
        self.connect_button = ttk.Button(frame, text="Connect", command=self.toggle)
        self.connect_button.grid(row=2, column=2, pady=8)

        self.status = ttk.Label(frame, width=52, wraplength=360, justify="left")
        self.status.grid(row=3, column=0, columnspan=3, sticky="w")

        ttk.Label(frame, text="Switch can't see your PC?").grid(
            row=4, column=0, columnspan=3, sticky="w", pady=(14, 4))
        ttk.Button(frame, text="Show PC as headphones",
                   command=lambda: self.change_type("on")).grid(row=5, column=0, columnspan=2)
        ttk.Button(frame, text="Undo",
                   command=lambda: self.change_type("off")).grid(row=5, column=2)

        root.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()
        self.tick()

    def report(self, text):
        self.message = text       # read by the window thread in tick()

    def open_settings(self):
        try:
            os.startfile("ms-settings:bluetooth")
        except (AttributeError, OSError):
            self.report("Open Windows Settings > Bluetooth & devices yourself.")

    def change_type(self, mode):
        try:
            started = run_as_admin(mode)
        except (AttributeError, OSError):
            started = False
        if not started:
            self.report("Nothing changed: this needs admin permission.")

    def refresh(self, quiet=False):
        if self.search:
            return
        self.quiet = quiet
        if not quiet and not self.task:
            self.report("Looking for paired devices...")
        self.search = asyncio.run_coroutine_threadsafe(find_devices(), self.loop)

    def show_devices(self):
        search, self.search = self.search, None
        try:
            self.devices = search.result()
        except Exception as error:
            self.report(f"Couldn't list Bluetooth devices: {error}")
            return
        names = list(self.devices)
        self.device_box["values"] = names
        likely = [n for n in names if "nintendo" in n.lower() or "switch" in n.lower()]
        if self.device_box.get() not in names:
            self.device_box.set((likely or names or [""])[0])
        if self.task:
            if self.device_id not in self.devices.values():   # pairing was removed
                self.disconnect()
                self.report("The pairing was removed. Waiting for you to pair again.")
        elif self.auto and likely:
            self.device_box.set(likely[0])
            self.connect()
        elif not self.quiet:
            self.report("Select your Switch and click Connect." if names else
                        "No paired device found. Follow the steps above.")

    def toggle(self):
        if self.task:
            self.auto = False     # you chose to disconnect, so stay disconnected
            self.disconnect()
            self.report("Disconnected.")
        else:
            self.auto = True
            self.connect()

    def connect(self):
        device_id = self.devices.get(self.device_box.get())
        if not device_id:
            self.report("Pick your Switch first.")
            return
        self.device_id = device_id
        self.report("Connecting...")
        self.task = asyncio.run_coroutine_threadsafe(
            stay_connected(device_id, self.report), self.loop)
        self.connect_button["text"] = "Disconnect"

    def disconnect(self):
        if self.task:
            self.task.cancel()    # closes the Bluetooth connection
            self.task = None
        self.connect_button["text"] = "Connect"

    def tick(self):
        if self.search and self.search.done():
            self.show_devices()
        if self.task and self.task.done():
            if self.task.exception():
                self.report(f"Connection failed: {self.task.exception()}")
            self.auto = False     # don't retry a device that can't work
            self.disconnect()
        self.ticks += 1
        if self.ticks % 5 == 0:   # once a second, look for new or removed pairings
            self.refresh(quiet=True)
        self.status["text"] = self.message
        self.root.after(200, self.tick)

    def close(self):
        self.disconnect()
        self.root.after(200, self.root.destroy)   # give the disconnect a moment


if __name__ == "__main__":
    if sys.argv[1:2] == ["--headphones"] and sys.argv[2:] in (["on"], ["off"]):
        admin_task(sys.argv[2])
        sys.exit()
    window = tk.Tk()
    if IMPORT_ERROR:
        window.title("Switch Wireless")
        ttk.Label(window, padding=16, wraplength=420, text=(
            f"Missing Windows Bluetooth library: {IMPORT_ERROR}\n\n"
            "Run the install command at the top of switch_wireless.py."
        )).pack()
    else:
        App(window)
    window.mainloop()
