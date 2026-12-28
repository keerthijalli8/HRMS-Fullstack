# HRMS mobile app (Employee and Admin)

One Flutter app for phones. It uses **the same backend and the same database as the web dashboards**,
so anything done in the app shows on the dashboards and the other way round. There is no sample or
demo data in the app: every screen reads and writes the backend.

## Who sees what

| Sign-in role | Side of the app |
| --- | --- |
| Admin (company admin) | **Admin side**: live attendance board, employees, approvals, announcements, audit log |
| HR, Manager, Team Lead, IT Admin, Employee | **Employee side**: check-in/out, leave, payslips, documents, help desk, profile |
| Super Admin | Not in the app. Uses the web portal (the app says so) |

* HR and Managers also get **Team leave approvals** (same list as their dashboards). A Team Lead does
  not, because the backend gives Team Leads only their own leave, exactly like the Team Lead dashboard.
* Sign-in is the work email (or employee ID) and password, the same as the web portal.
  **Face recognition is turned off** for now.
* The admin can switch app modules (Attendance, Leave, Payslips, Documents) off per employee, change
  roles, suspend check-in for a period, and sign a person out of every device. These are saved in
  the database, and the employee cannot switch them back on themselves.
* Employees see a payslip once that month's pay run is **approved**. The PDF is the same file the
  dashboards download.
* Check-in records the phone's GPS position. If HR has added office coordinates under
  Organization > Locations, check-in outside 300 m asks the person to check in as Remote instead.

---

## Step-by-step on Windows

### 1. Install the tools (one time)

1. Install **Flutter**: https://docs.flutter.dev/get-started/install/windows/mobile
   (unzip it, for example to `C:\src\flutter`, and add `C:\src\flutter\bin` to your PATH).
2. Install **Android Studio**: https://developer.android.com/studio
   During setup keep "Android SDK" and "Android Virtual Device" ticked.
3. Open a new **Command Prompt** and run:
   ```
   flutter doctor
   flutter doctor --android-licenses
   ```
   Press `y` to accept the licences. Fix anything `flutter doctor` marks with a red cross.

### 2. Start the backend

The app needs the HRMS backend running (the same one the dashboards use).

* **Emulator on this PC:** double-click `start_backend.bat` in the project folder.
* **Real phone:** double-click `start_backend_for_phone.bat`. It prints your PC's IPv4 address
  (for example `192.168.1.20`) and starts the backend so the phone can reach it.
  The first time, Windows asks about the firewall: tick **Private networks** and click **Allow**.

Check it works: open http://localhost:5006/api/v1/health in a browser on the PC.

### 3. Get the app's packages

```
cd mobile_app
flutter pub get
```

### 4a. Run on the Android emulator

1. Android Studio > **Device Manager** > create a phone (any recent Pixel) > press ▶ to start it.
2. In the Command Prompt (inside `mobile_app`):
   ```
   flutter run
   ```
   The emulator reaches your PC at `10.0.2.2`, which the app uses by default
   (`http://10.0.2.2:5006/api`), so nothing else is needed.

### 4b. Run on a real Android phone (same Wi-Fi as the PC)

1. On the phone: Settings > About phone > tap **Build number** 7 times, then Settings > Developer
   options > turn on **USB debugging**. Connect the phone with a USB cable and allow the PC.
2. Make sure the phone and the PC are on the **same Wi-Fi**.
3. Run, putting your PC's IPv4 address in place of `192.168.1.20`:
   ```
   flutter run --dart-define=HRMS_API_BASE_URL=http://192.168.1.20:5006/api
   ```
4. If the app says it cannot reach the server: open `http://192.168.1.20:5006/api/v1/health`
   in the phone's browser. If that fails too, it is the Windows firewall or a different Wi-Fi.

### 5. Make an installable APK

```
flutter build apk --release --dart-define=HRMS_API_BASE_URL=http://192.168.1.20:5006/api
```
The file is `mobile_app\build\app\outputs\flutter-apk\app-release.apk`. Copy it to the phone and open it.
For a server on the internet use its address instead, for example
`--dart-define=HRMS_API_BASE_URL=https://hrms.yourcompany.com/api` (use https for a live server).

The server address the app is using is shown at the bottom of the sign-in screen and the profile screen.

### 6. Check the code (optional)

```
flutter analyze
flutter test
```

---

## How it connects

* `lib/core/app_config.dart`: server address (`HRMS_API_BASE_URL`), face login switch (off), geofence settings.
* `lib/core/hrms_api.dart`: the only place that talks to the backend (sign-in, token refresh, sign-out).
* `lib/employee/`: Employee side screens. `lib/admin/`: Admin side screens. `lib/auth/login_page.dart`: sign-in.
* Open screens refresh every 20 seconds and right after any change, so dashboard changes appear in the app.

## Not in the app (use the web dashboard)

* Uploading documents (the app lists and opens them).
* Payroll processing, recruitment, settings and the other admin modules.
* The Super Admin portal.
* Face recognition (turned off).
