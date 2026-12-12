SWITCH WIRELESS - HOW TO USE
============================

Hear your Nintendo Switch through your Windows PC over Bluetooth, so you can
play and stay in a call with the same headphones.


BEFORE YOU START
----------------
This app is experimental. It has only been tested with simulated Bluetooth,
and on the one real setup tried so far the Switch said "unable to connect"
right after pairing. It may not work with your Bluetooth adapter. Intel and
CSR chips have been reported to fail.


WHAT YOU NEED (DEPENDENCIES)
----------------------------
  * Windows 10 (version 2004) or newer
  * Bluetooth on your PC
  * A Nintendo Switch with system version 13.0.0 or newer
  * Python 3.11 or newer, from https://www.python.org/downloads/
  * Microsoft Edge WebView2 Runtime (already on most Windows 10/11 PCs)
  * The files switch_wireless.py AND switch_wireless_ui.html, in the same folder
  * These Python packages:
      pywebview   (draws the window)
      pycaw       (sound meter and volume slider)
      winrt-runtime
      winrt-Windows.Foundation
      winrt-Windows.Foundation.Collections
      winrt-Windows.Devices.Enumeration
      winrt-Windows.Media.Audio


INSTALL (only once)
-------------------
1. Install Python. Keep the default options.
2. Open the folder that contains the two files.
3. Click the address bar at the top of the folder window, type cmd and
   press Enter. A black window opens.
4. Paste this as ONE line and press Enter:

py -m pip install pywebview pycaw winrt-runtime winrt-Windows.Foundation winrt-Windows.Foundation.Collections winrt-Windows.Devices.Enumeration winrt-Windows.Media.Audio


START THE APP
-------------
In the same black window, type this and press Enter:

py switch_wireless.py

Keep the app open the whole time you want to hear your Switch.


CONNECT YOUR SWITCH
-------------------
1. Open the app. It tells you the name your PC shows over Bluetooth.
2. On the Switch: System Settings > Bluetooth Audio > Pair Device.
3. Select your PC's name.
4. Allow the pairing on the PC ("Allow", in Hungarian "Engedelyezes").
   No prompt? Click "Pair on PC" in the app and try again.
5. The app connects by itself. When it says "Connected. Audio is streaming
   to PC." you are done.
6. Set your headphones as the Windows default output. Use the Windows volume
   mixer to balance the game against your call. The slider in the app changes
   the volume of the whole PC, and the sound meter shows all PC sound.


IF IT DOES NOT WORK
-------------------
Switch says "unable to connect":
  * Leave the app open, wait 10 seconds, and select your PC on the Switch again.
  * Disconnect other Bluetooth devices from the PC, especially headphones.
  * Remove the pairing on both the PC and the Switch, restart both, try again.
  * Update your PC's Bluetooth driver.

The app keeps saying "No paired device found":
  * The pairing was not saved. Pair again, or click "Refresh".

The Switch cannot see your PC:
  * Click "Show PC as Headphones", accept the admin prompt, restart the PC,
    and try again.


UNDO HEADPHONE MODE
-------------------
"Show PC as Headphones" changes two Windows registry settings, so ALL devices
will see your PC as headphones.

To change it back: open the app, click "Undo / Reset Driver", accept the admin prompt and
restart the PC.


GOOD TO KNOW
------------
  * With Bluetooth audio on, the Switch allows only two wireless controllers.
  * Expect a small delay between picture and sound.
  * Your friends in the call will not hear the game through this app.
