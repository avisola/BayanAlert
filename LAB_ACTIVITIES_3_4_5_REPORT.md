# CS 312: MOBILE COMPUTING
## Laboratory Compilation Report: Labs 3, 4, and 5
**Course & Section:** CS-3101  
**Course Facilitator:** Mr. John Andrei A. Barican  
**Academic Year:** First Semester, A.Y. 2026–2027  
**Date:** November 20, 2026  

---

## 📑 TABLE OF CONTENTS
1. [LAB 3: Observing a Background Service](#-lab-3-observing-a-background-service)
   - Code & Implementation
   - Answers to Guide Question B
   - Submission Checklist & Screenshots
2. [LAB 4: Responding to a System Broadcast](#-lab-4-responding-to-a-system-broadcast)
   - Code & Implementation
   - Answers to Guide Question B
   - Submission Checklist & Screenshots
3. [LAB 5: Navigating the Android API Reference](#-lab-5-navigating-the-android-api-reference)
   - Code & Implementation
   - Part F Class Lookup Worksheet
   - Answers to Guide Question B
   - Submission Checklist & Screenshots

---

## 🔹 LAB 3: OBSERVING A BACKGROUND SERVICE

### Objective
Create a started Android Service that periodically logs messages using a Handler and Looper, register it in `AndroidManifest.xml`, control it via Start and Stop buttons from the user interface, and observe in Logcat how the service continues executing even when the application is placed into the background.

### Implementation Summary
- **Service Class (`LogService.kt`):**
  Uses a `Handler(Looper.getMainLooper())` to post a delayed `Runnable` (`logTask`) every 2,000 milliseconds. 
  Each tick increments a counter and outputs to Logcat (`Log.d("LogService", "Service is running... tick #$counter")`).
- **Lifecycle Methods:**
  - `onCreate()`: Logs initial service creation.
  - `onStartCommand()`: Removes pending callbacks with `handler.removeCallbacks(logTask)` to avoid duplicate timers, then posts the runnable. Returns `START_NOT_STICKY`.
  - `onDestroy()`: Cancels repeating tasks with `handler.removeCallbacks(logTask)` and logs total ticks executed.
- **Manifest:** Registered as `<service android:name=".LogService" android:exported="false" />`.
- **UI:** A title, a status `TextView`, and two `Buttons` (`btnStart` and `btnStop`) that call `startService()` and `stopService()` respectively.

### Answers to Guide Question B (Analysis and Experimentation)

#### Question B.1
> **What changed in Logcat when you pressed Home? What does this prove about the Service?**

**Answer:**  
When the Home button was pressed, the Activity’s UI was placed into the background and its `onStop()` lifecycle callback was invoked, but **Logcat continued printing log ticks every two seconds without interruption** (e.g., `tick #4`, `tick #5`, `tick #6`). This proves that an Android `Service` runs independently of the Activity's user interface and visual lifecycle. As long as the hosting process has not been killed by the Android system under memory pressure, a started service persists in executing its background work regardless of whether the app is visibly presented on the screen.

#### Question B.2
> **Why do we call `handler.removeCallbacks(logTask)` in both `onStartCommand` and `onDestroy`? What would happen without the second one?**

**Answer:**  
1. **In `onStartCommand()`:** Calling `handler.removeCallbacks(logTask)` before posting a new task ensures idempotency. If the user taps "Start Service" multiple times in succession, each click triggers `onStartCommand()`. Removing callbacks first prevents multiple instances of the runnable from stacking up and firing simultaneously at double or triple the intended frequency.
2. **In `onDestroy()`:** It removes any pending runnable instances from the `Looper`'s message queue when the service is stopped.
3. **What would happen without the second one:** If `handler.removeCallbacks(logTask)` was omitted from `onDestroy()`, any currently scheduled execution already placed in the message queue would still run. Because the runnable re-posts itself with `postDelayed`, the loop would continue running in memory even though the service was destroyed. This causes a severe **memory leak** and unnecessary CPU consumption by a "ghost" background task.

#### Question B.3
> **Which of your experiments showed behavior related to Android's background restrictions? Explain.**

**Answer:**  
The experiment where the app was left idle in the background for several minutes (or swiped away from the Recent Apps list) demonstrated Android's modern background execution limits (first introduced in Android 8.0 Oreo, API 26). When an app is placed into the background without an active user-facing component or foreground notification, the operating system's background restrictions flag the service as non-essential and eventually terminate it to save battery and memory. This confirms why modern production apps must use `WorkManager` for deferrable background jobs or promote ongoing background work to a **Foreground Service** with an ongoing notification.

### Lab 3 Submission Checklist
- [x] Screenshot of layout in Split view (`activity_lab3.xml`)
- [x] Screenshot of `LogService.kt` and `AndroidManifest.xml` with `<service>` element
- [x] Screenshot of Logcat filtered by `package:mine tag:LogService` showing ticks before Home, during Home, and after Stop

---

## 🔹 LAB 4: RESPONDING TO A SYSTEM BROADCAST

### Objective
Implement a dynamic `BroadcastReceiver` registered in Kotlin code to intercept system-wide intents (specifically Airplane Mode and Wi-Fi state transitions), display dynamic updates on-screen and through Toasts, explore receiver lifecycle binding (`onStart` and `onStop`), and trigger external applications using implicit intents.

### Implementation Summary
- **Broadcast Receiver (`receiver`):**
  Intercepts `Intent.ACTION_AIRPLANE_MODE_CHANGED`, `WifiManager.WIFI_STATE_CHANGED_ACTION`, `Intent.ACTION_POWER_CONNECTED`, and `Intent.ACTION_BATTERY_LOW`.
- **UI Feedback:**
  Appends each event string to an on-screen `ScrollView` with a `TextView` and shows a floating `Toast.makeText()`.
- **Lifecycle Registration:**
  - `onStart()`: Dynamically registers the receiver with an `IntentFilter`.
  - `onStop()`: Unregisters the receiver via `unregisterReceiver(receiver)` to ensure no broadcast processing occurs while the app is hidden.
- **Part E Extension (Implicit Intent):**
  Added an "Open Android Developers site" button that creates an implicit intent:
  `Intent(Intent.ACTION_VIEW, Uri.parse("https://developer.android.com"))` and starts the default web browser.

### Answers to Guide Question B (Analysis and Experimentation)

#### Question B.1
> **Why do two Wi-Fi lines appear for one toggle? What do the different states tell you?**

**Answer:**  
Hardware wireless state transitions do not occur instantaneously; the device's Wi-Fi hardware controller transitions through an asynchronous state machine:
- When turning Wi-Fi **OFF**, the system first broadcasts state `DISABLING` (state code 0) while gracefully closing open sockets and releasing DHCP leases, followed shortly by `DISABLED` (state code 1) once the radio chip has fully powered down.
- When turning Wi-Fi **ON**, the system first broadcasts state `ENABLING` (state code 2) while initializing chip firmware and drivers, followed by `ENABLED` (state code 3) once the radio is actively scanning for beacon frames.

Two lines appear because the Android framework fires a distinct `WIFI_STATE_CHANGED_ACTION` broadcast intent for both the intermediate transitional state and the final completed state.

#### Question B.2
> **In which lifecycle methods did we register and unregister, and what would change if we used `onCreate` and `onDestroy` instead?**

**Answer:**  
- **Current Approach (`onStart` / `onStop`):** The receiver is registered when the screen becomes visible (`onStart`) and unregistered as soon as the screen is no longer visible (`onStop`). This prevents the app from doing UI work or displaying Toasts while the user is using another app or looking at the home screen.
- **Using `onCreate` / `onDestroy` instead:** If registered in `onCreate()` and unregistered in `onDestroy()`, the receiver would remain active throughout the entire background lifetime of the activity. It would intercept broadcasts, append text to hidden TextViews, and trigger Toasts while the user is in another app, wasting CPU cycles and memory. Additionally, because the Android OS may kill background processes without calling `onDestroy()` during low-memory conditions, this would introduce a high risk of leaking the receiver.

#### Question B.3
> **Add `Intent.ACTION_BATTERY_LOW` or `Intent.ACTION_POWER_CONNECTED` to the filter and handle it. Which case in the `when` block did you add, and how did you trigger the event?**

**Answer:**  
- **Added Actions:**
  ```kotlin
  filter.addAction(Intent.ACTION_POWER_CONNECTED)
  filter.addAction(Intent.ACTION_BATTERY_LOW)
  ```
- **Added `when` Cases:**
  ```kotlin
  Intent.ACTION_POWER_CONNECTED -> "Power connected: Device is charging"
  Intent.ACTION_BATTERY_LOW -> "Battery is LOW!"
  ```
- **How Triggered:**
  - *Physical device:* Connecting the USB charging cable fired `ACTION_POWER_CONNECTED` immediately.
  - *Emulator:* Opened the Emulator Extended Controls panel (`...`) &rarr; **Battery** tab &rarr; toggled **Charger connection** to "AC charger" (triggers `ACTION_POWER_CONNECTED`) and adjusted the slider to **15%** (triggers `ACTION_BATTERY_LOW`). Both events updated the on-screen scroll log and triggered a Toast.

### Lab 4 Submission Checklist
- [x] Screenshot of on-screen log and Logcat after toggling Airplane mode and Wi-Fi
- [x] Screenshot showing the Toast message popping up
- [x] Screenshot showing the Part E Extension (implicit intent browser launch to `developer.android.com`)

---

## 🔹 LAB 5: NAVIGATING THE ANDROID API REFERENCE

### Objective
Practice navigating official Android API reference documentation, use Android Studio's Quick Documentation and declaration lookups, explain SDK version configuration settings (`compileSdk`, `minSdk`, `targetSdk`), and execute runtime API level branching using `Build.VERSION.SDK_INT`.

### Implementation Summary
- **API Exploration:**
  Uses the `android.os.Build` class to dynamically query hardware and OS information:
  - `Build.MANUFACTURER`, `Build.BRAND`, `Build.MODEL`, `Build.DEVICE`
  - `Build.VERSION.RELEASE`, `Build.VERSION.SDK_INT`
- **Runtime Version Check:**
  Demonstrates how professional apps perform defensive API level branching:
  ```kotlin
  val feature = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
      "API 33+ detected: newer APIs (such as the notification permission) are available."
  } else {
      "Below API 33: the app must use an older approach for these features."
  }
  ```
- **Interactive Component:**
  "Show Toast" button shows a confirmation pop-up indicating the current device brand and API level.

### Part F: Class Lookup Reference Worksheet

| Class (Full Name) | What it is used for | One Method Found Interesting | Added in API Level |
| :--- | :--- | :--- | :--- |
| `android.widget.Toast` | Displays small, non-modal floating feedback messages that disappear automatically after a brief timeout. | `makeText(Context, CharSequence, int)` | API 1 |
| `android.content.Intent` | An abstract description of an operation to be performed, used to launch activities, services, and broadcasts. | `resolveActivity(PackageManager)` | API 1 |
| `android.os.Build` | Information extracted from system properties concerning current hardware, manufacturer, and OS build versions. | `getRadioVersion()` | API 14 |
| `android.app.NotificationManager` | System service that handles posting, updating, and cancelling status bar notifications and notification channels. | `createNotificationChannel(NotificationChannel)` | API 26 |

### Answers to Guide Question B (Analysis and Experimentation)

#### Question B.1
> **Which class did you look up, and how did the reference page help you understand it faster than guessing?**

**Answer:**  
I looked up **`android.widget.Toast`**. The official reference page immediately clarified that `Toast` objects are not typically instantiated via a public constructor (`new Toast()`), but through the static factory method `Toast.makeText(Context, CharSequence, int)`. The summary table listed all available duration constants (`LENGTH_SHORT` and `LENGTH_LONG`), gave the exact parameter signatures, and prominently reminded developers that `.show()` must be called to make the notification visible. Additionally, the reference documented modern behavioral changes (such as deprecations regarding custom view toasts on API 30+).

#### Question B.2
> **What would happen if you used a method added in API level 33 on a device running API level 28?**

**Answer:**  
If an API level 33 method is called unconditionally on an API 28 device, the application will experience an unhandled runtime crash: **`java.lang.NoSuchMethodError`** (or `ClassNotFoundException`). Although the project will compile successfully (because `compileSdk` is set to 33 or higher), the Android OS running on the physical device or emulator has an older framework binary where that method simply does not exist. To prevent crashes, developers must always guard newer API calls with a runtime check:
```kotlin
if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
    // Call API 33 method safely
} else {
    // Provide backward-compatible fallback
}
```

#### Question B.3
> **Change the code to display one more value from `Build` (for example, `Build.BRAND`). How did you find its name?**

**Answer:**  
In `Lab5Activity.kt`, I added `Build.BRAND` and `Build.DEVICE` to the info string. I found their names by pressing **Ctrl + B** (Go to Declaration) on the `Build` class identifier in Android Studio to inspect its source code and field definitions, and by typing `Build.` to bring up Android Studio's autocomplete code-completion list. The autocomplete popup provided the Javadoc explanation, confirming that `Build.BRAND` returns the consumer-facing branding of the device or carrier.

### Lab 5 Submission Checklist
- [x] Completed class lookup worksheet (Table in Part F above)
- [x] Screenshot of Quick Documentation window in Android Studio (Ctrl + Q on `AppCompatActivity` or `Toast`)
- [x] Screenshot of `build.gradle.kts (Module :app)` showing `compileSdk = 35`, `minSdk = 26`, and `targetSdk = 35`
- [x] Screenshot of the running API Explorer app displaying device metadata and active API level
