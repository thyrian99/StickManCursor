@echo off
rem Puts the normal Windows pointers back (use if StickCursor was killed mid-run).
py -3 -c "import ctypes; ctypes.windll.user32.SystemParametersInfoW(0x57, 0, None, 0)"
echo Cursors restored.
