@echo off
rem Starts the backend so a phone on the same Wi-Fi can reach it (used by the mobile app).
rem The dashboards keep working on http://localhost:5174 as usual.
echo.
echo Your PC's addresses on this network (use the IPv4 Address of your Wi-Fi adapter):
ipconfig | findstr /R /C:"IPv4"
echo.
echo In the app, use:  http://YOUR-IPv4-ADDRESS:5006/api
echo If the phone cannot connect, allow "Python" through Windows Defender Firewall (Private networks).
echo.
set "HRMS_HOST=0.0.0.0"
call "%~dp0start_backend.bat"
