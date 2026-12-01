# BayanAlert backend testing guide

**Batangas State University — CS 312 Mobile Computing**

**Group 7 (CS-3101)** — Gian Christian V. Vitug, Amber Loveine R. Dadap, Eume C. Derez

The service accepts sensor readings, classifies water levels at 0.5, 1.0, and 1.5 m, and gives each alert 15 seconds for an Android ACK. An unacknowledged alert schedules an SMS for each distinct registered phone number.

## Android and offline demo

Build with `gradlew.bat assembleDebug`. Add `app/google-services.json` from the matching Firebase project for real push and token registration. A build without it supports local tests and status polling.

Complete resident setup, then open **Settings**. Use `http://10.0.2.2:5000` on the emulator or the PC's LAN address and port on a physical phone. **Test Ping** saves the URL and checks `/api/status`. **Register Token** also saves the optional SMS phone number and registers it with the current Firebase token. Leave the app open for the status polling fallback in mock or broker mode.

The Settings sheet has **Local Threshold Test** buttons for a local 15-second countdown and acknowledgement. To test a real server ACK, trigger an alert from the server dashboard before tapping **I AM SAFE / ACKNOWLEDGE**. To exercise a late ACK, allow the server window to expire before the request arrives. A 409 shows the expired window. Status polling separately reports whether SMS fallback triggered.

Enable Android notifications for the alarm sound, vibration, and heads-up alert. On Android 14 or later, use **Full-screen alert settings** to allow Level 3 to open the emergency screen on the lock screen. The backend uses high-priority data pushes, which allow the app to record actual receipt. For a notification+data message delivered to the system tray in the background, Android supplies the data when the notification is opened and the app records `push_opened`.

### Phone-side lab timestamps

Enable **SMS lab logging** in Settings on the receiving phone if its installer allows the Android SMS permission. The app matches the BayanAlert message format and logs its receipt time without saving the sender or message text. If the device cannot grant this permission, record the time from its SMS app during the trial.

```powershell
adb logcat -d -s BayanAlertLab:I '*:S' > android-lab.log
```

Use `epoch_ms` from `push_received`, `ack_sent`, and `ack_result` with the server's alert ID for R2. `poll_alert_received` and `push_opened` identify fallback observations. For R3, compare the server trigger and relay events with the recipient phone's `sms_received` timestamp. The SMS text carries severity without an alert ID, so run one no-ACK trial at a time. Synchronize the clocks before collecting data.

## Mock service

From the repository root, with Python 3.10+ and SQLite 3.35+:

```powershell
.\run_test_server.bat mock
```

Open `http://localhost:5000`. Click **Level 2** and enter the lab admin key `bayan-admin-key-2026` at the prompt. ACK the alert on Android within 15 seconds. For the second trial, trigger **Level 3** and let the timer expire. The mock service records simulated FCM and SMS results. The Android app can discover these alerts through status polling. The launcher stores mock data in `server/logs/mock.db` and `server/logs/mock/events.jsonl`.

To feed it simulated readings through the HTTP sensor endpoint:

```powershell
python server/sensor_simulator.py rising --http-only --dropout 0
```

Use `.\run_test_server.bat legacy` to run the original Java token and ACK stub. Use mock mode for the Python dashboard, alert logic, and measurements.

## Mosquitto TLS and broker test

Install Eclipse Mosquitto with its password utility, OpenSSL, and the Python dependencies. Add the executables to PATH.

```powershell
python -m pip install -r server/requirements.txt
python server/mosquitto/generate_certificates.py
mosquitto_passwd -c server/mosquitto/passwords bayan-sensor
mosquitto_passwd server/mosquitto/passwords bayan-server
mosquitto -c server/mosquitto/mosquitto.conf
```

Use `-c` only when creating the password file. Choose distinct passwords for the two accounts. Run the broker with the repository root as its working directory so its relative paths resolve. The broker account needs read access to the password file, ACL, and TLS materials, plus write access to the broker log and persistence directory. The Python service needs read access to the broker log.

TLS uses port **8883** with hostname verification. Port **1883** is bound to IPv4 loopback and requires the same credentials. The ACL gives `bayan-sensor` write access and `bayan-server` read access on `bayanalert/node1/level` and `bayanalert/node1/status`. Mosquitto's file ACL can acknowledge a subscription filter while withholding all messages the account lacks read access to. Authentication and publish rejection are enforced by the broker.

The certificate helper generates a self-signed lab CA and a broker certificate. To include a hostname or LAN IP used by the sensor, pass `--host 192.168.1.5` or the DNS name when generating the certificates. Distribute `ca.crt` to clients. Keep `server.key` on the broker. For deployment, provision the broker certificate and key for its actual DNS name.

In a separate terminal, set the server password, then run:

```powershell
$env:MQTT_BROKER = '127.0.0.1'
$env:MQTT_CA_FILE = (Resolve-Path server/mosquitto/certs/ca.crt).Path
$env:MQTT_PASSWORD = '<bayan-server password>'
.\run_test_server.bat broker
```

Start the simulator in a third terminal:

```powershell
$env:MQTT_CA_FILE = (Resolve-Path server/mosquitto/certs/ca.crt).Path
$env:MQTT_SENSOR_PASSWORD = '<bayan-sensor password>'
python server/sensor_simulator.py normal --broker 127.0.0.1 --port 8883 --require-mqtt --dropout 0 --count 100 --interval 0.2 --send-log server/logs/sensor-sends.jsonl
```

Use `rising` or `flash_flood` for threshold tests. Use `--require-mqtt` for MQTT loss measurements so HTTP failover cannot mask lost MQTT readings. The simulator publishes retained `ONLINE` status and sets a retained QoS 1 `OFFLINE` Last Will. To check the Will on Wi-Fi loss, run continuously and interrupt the sensor connection without a graceful MQTT disconnect. After the broker detects the loss, the dashboard shows **Offline** and SQLite records the status in `sensor_nodes`. The dashboard's MQTT badge independently shows the server's broker connection.

For loopback-only development on 1883, set `MQTT_PORT=1883` in the server terminal and pass `--port 1883` to the simulator. The broker launcher uses mock push and SMS and stores its own data in `server/logs/broker.db` and `server/logs/broker/events.jsonl`.

### One-command Windows broker demo

With Python, OpenSSL, Mosquitto, and the Python dependencies installed, run this from the repository root:

```powershell
.\run_full_broker_demo.ps1
```

The demo uses temporary credentials and certificates, starts the broker and the alert service on port 5000, publishes ten normal readings over TLS on port 8883, and prints `/api/status`. It stops both processes when it finishes. If existing services use ports 1883 or 5000, choose free ports with `-PlaintextPort` and `-HttpPort`. Use `-MosquittoDir` or `-PythonExe` if your executables are installed in different locations.

## Live FCM and SMS

Set the following in the service environment and run `.\run_test_server.bat live`. On other platforms set `BAYAN_MODE=live` and run `python server/alert_server.py`.

- `GOOGLE_APPLICATION_CREDENTIALS` points to a Firebase service-account JSON file for the same project as the Android app. `FIREBASE_SA_PATH` is also supported. The service starts only if it can initialize Firebase Admin with the file.
- `MQTT_BROKER`, `MQTT_CA_FILE`, and `MQTT_PASSWORD` configure the TLS broker connection. The username defaults to `bayan-server` and TLS defaults to 8883. For a broker on another host, set `BAYAN_BROKER_LOG` to the locally readable copy of that broker's Mosquitto log to collect R4 evidence.
- `ANDROID_GW_URL` is the relay phone's `/send_sms` URL. Set `ANDROID_GW_API_KEY` to the key the phone expects in `X-API-Key`. The phone must validate it and accept JSON `{"phone":"+63…","text":"FLOOD LEVEL 2: 1.2m, rising. Evacuate."}`. A 2xx response is logged as accepted by the gateway. Confirm receipt on the recipient phone when measuring GSM delivery.
- Set distinct `BAYAN_SENSOR_API_KEY`, `BAYAN_ACK_API_KEY`, and `BAYAN_ADMIN_API_KEY` values of at least 16 characters. Build the Android app with the same `BAYAN_ACK_API_KEY` as a Gradle property or environment variable. The app sends it in `X-API-Key` on ACK requests. The built-in lab key works with the default mock and broker configurations.
- Live HTTP binds to `127.0.0.1:5000` by default. For phone access, place it behind a trusted HTTPS ingress or use a private network and set `BAYAN_HTTP_HOST` to the intended interface. The existing Android status and enrollment endpoints have no credentials. Restrict enrollment to your trusted resident devices at the network or ingress. Keep the SQLite file and logs private.

The existing `registered_devices`, `alert_history`, `active_alerts`, and `sms_log` tables can be opened in place using `BAYAN_DB_PATH`. New tables track sensor state, alerts and deadlines, pending SMS, and evaluation events. Use a single service instance per database and log directory. A restart restores tracked pending deadlines and SMS requests that had yet to start. If the service stops during a gateway request, check the relay logs for its outcome. The service records the delivery as unknown and avoids a duplicate send.

The service suppresses repeated readings in the same severity and applies a 30-second per-node, per-severity cooldown to recrossings. Each alert keeps its own deadline when the water level changes. An ACK for an unknown ID returns 404 and an ACK after the deadline returns 409.

## Verify R1–R4

Run the isolated checks. The first command exercises the HTTP fallback path and acts as an authenticated test SMS relay. The second also starts an isolated temporary Mosquitto instance and checks TLS and plaintext authentication, the publish ACL, QoS 1 input, and an abrupt disconnect's Last Will.

```powershell
python server/tests/verify_requirements.py --self-test
python server/tests/verify_requirements.py --self-test --mosquitto (Get-Command mosquitto).Source
```

For a lab measurement, start with a fresh database and broker log or select an isolated UTC time window with whole-second boundaries. Synchronize the sensor, broker, and server clocks. Register at least one FCM token and SMS number, collect normal MQTT readings, and run multiple ACK and no-ACK trials. Record the planned no-ACK alert IDs from `/api/status`. Wait for the last fallback attempt and broker log import before measuring.

- **R1** uses sensor send and server receive timestamps for the 3-second target and unique sequence numbers for loss. Pass the sender log to count losses at the start and end of the trial as well as gaps in between. Earlier sensors can still send Unix seconds in `timestamp`. Send high-precision Unix timestamps and a new optional `session_id` per boot for new lab runs.
- **R2** counts an alert within 10 seconds when FCM accepts at least one push and the server receives the matching app ACK within that window. Missing sends or ACKs count against the target. Pass `--expect-no-ack` once per deliberate fallback trial.
- **R3** measures from the threshold trigger to the SMS fallback. A trial counts when the fallback triggers and the first relay request starts after the ACK deadline and within 60 seconds. The report also shows relay acceptance so a failed gateway is visible.
- **R4** sends and counts explicit negative cases. Test the protected HTTP routes without a key and with an invalid key, expecting 401. Test MQTT connection refusal with missing or invalid credentials and MQTT v5 QoS 1 publish denial with the authenticated server account, using an isolated broker so the test account does not disconnect the live subscriber. Record the number of attempted operations and confirm the actual rejection responses. The report compares those counts to the HTTP and broker rejection logs in the selected window.

An example for a live run with one deliberate no-ACK trial, four HTTP probes, and three MQTT probes:

```powershell
python server/tests/verify_requirements.py --db server/bayanalert.db --sensor-sends server/logs/sensor-sends.jsonl --expect-no-ack alert_<id> --r4-http-attempts 4 --r4-mqtt-attempts 3 --csv server/logs/evaluation.csv
```

Use `--since` and `--until` with UTC ISO-8601 values when selecting a window, or `--events` to read an exported JSONL file. Pass `--allow-mock` for mock or broker runs and `--source http` when measuring HTTP sensor delivery. Missing trial categories are marked incomplete and return a nonzero exit code.

SQLite and `server/logs/events.jsonl` contain UTC nanosecond timestamps and correlation IDs for sensor samples, thresholds, FCM attempts and acceptance, ACK, SMS, and security rejections. Mosquitto itself writes whole-second timestamps. Imported broker denials preserve the broker timestamp and include the service's high-precision observation timestamp.
