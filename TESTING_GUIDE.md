# BayanAlert - Flood Level Alert System
**Batangas State University — CS 312: Mobile Computing**  
**Group 7 (CS-3101):** Gian Christian V. Vitug, Amber Loveine R. Dadap, Eume C. Derez  

---

## 🏗️ Architecture Overview

The system implements the 3 layers specified in the project proposal:
1. **Sensing Layer (`server/sensor_simulator.py`)**: Simulates the river ultrasonic sensor node (Pallocan West) sending water level readings every 5 seconds.
2. **Service Layer (`server/alert_server.py`)**:
   - Evaluates thresholds:
     - **Level 1 (0.5m+)**: Advisory
     - **Level 2 (1.0m+)**: Warning (prepare to evacuate)
     - **Level 3 (1.5m+)**: Critical Evacuation
   - Manages the **15-Second Resident Acknowledgement Timer**.
   - If the resident app does not acknowledge within 15 seconds, **SMS Fallback** is automatically fired!
   - Hosts the Web Dashboard at: `http://localhost:5000`
3. **Resident Android App (`BantayBayan` / `app`)**:
   - Shows live water level, alert badge, and emergency instructions.
   - High-priority notifications with alarm & vibration pattern.
   - **"ACKNOWLEDGE ALERT (I AM SAFE)"** button that stops the 15s countdown.
   - Built-in Local Simulation buttons (Normal, Lvl 1, Lvl 2, Lvl 3) for quick offline demo directly on the phone!

---

## 🚀 How to Run & Test

### Option A: Quick Test Inside the Android App (Instant Demo Mode)
You can test the resident alert and acknowledgement UI immediately on your phone or emulator without running any servers:
1. Open the app in Android Studio and run it on your emulator or physical phone.
2. In the app, scroll to **Local Threshold Test (Demo Mode)**.
3. Tap **Lvl 1 (0.6m)**, **Lvl 2 (1.2m)**, or **Lvl 3 (1.8m)**.
4. Notice:
   - The banner color changes to Amber / Orange / Red.
   - The status updates with safety instructions.
   - The prominent **ACKNOWLEDGE ALERT (I AM SAFE)** button activates.
   - Tapping **Acknowledge** marks your status as safe!

---

### Option B: Full End-to-End Test (Sensor -> Server -> Phone -> ACK / SMS)

#### Step 1: Start the Alert Server & Dashboard
1. Open a terminal in the project folder or double-click `server/start_alert_server.bat` (or run `python server/alert_server.py`).
2. Open your web browser to:
   ```
   http://localhost:5000
   ```
   You will see the live **BayanAlert Dashboard** showing water level, active residents, active alert countdown timer, and SMS fallback logs.

#### Step 2: Connect the Android App
- **If using Android Emulator:**
  Leave the Server URL as `http://10.0.2.2:5000` (which connects to your PC localhost).
- **If using a physical Android phone over Wi-Fi:**
  Change the Server URL in the app to your PC's local Wi-Fi IP address (e.g., `http://192.168.1.5:5000`).
- Tap **Test Ping** in the app — you should see a green **"Server Online!"** notification.

#### Step 3: Test the 15-Second Acknowledgement & SMS Fallback!
1. On the web dashboard (`http://localhost:5000`), click **Trigger Level 2 (1.20m)**.
2. Watch the dashboard:
   - The alert triggers: **LEVEL 2 (1.20m)**.
   - The **15-second countdown timer** starts ticking down!
3. **Scenario 1 (Resident Acknowledges in time):**
   - In the Android app, tap **ACKNOWLEDGE ALERT (I AM SAFE)** before 15 seconds.
   - Result: The server immediately displays `✅ ACKNOWLEDGED BY RESIDENT! (SMS Fallback Cancelled)`.
4. **Scenario 2 (Resident has no internet or does not acknowledge):**
   - Trigger an alert and do NOT tap acknowledge on the phone.
   - After 15 seconds, the timer reaches 0.
   - Result: **⚠️ SMS FALLBACK FIRED!** The server logs the automated SMS broadcast dispatch to residents!

#### Step 4: Run the River Sensor Simulator
1. Double-click `server/start_sensor_simulator.bat` (or run `python server/sensor_simulator.py rising`).
2. The simulator begins publishing water level readings with sensor noise every 5 seconds.
3. Watch the river level rise in real time on the dashboard and in the app!
