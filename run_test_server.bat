@echo off
setlocal
cd /d "%~dp0"
if /i "%~1"=="legacy" (
    java server/MockAlertServer.java
    exit /b
)
if /i "%~1"=="broker" goto broker
if /i "%~1"=="live" goto live
if "%~1"=="" goto mock
if /i "%~1"=="mock" goto mock
echo Usage: %~nx0 [mock^|broker^|live^|legacy] 1>&2
exit /b 2

:mock
set "BAYAN_MODE=mock"
set "MQTT_ENABLED=false"
set "BAYAN_FCM_MOCK=true"
set "SMS_PROVIDER=mock"
if not defined BAYAN_DB_PATH set "BAYAN_DB_PATH=server/logs/mock.db"
if not defined BAYAN_LOG_DIR set "BAYAN_LOG_DIR=server/logs/mock"
goto run

:broker
set "BAYAN_MODE=broker"
set "MQTT_ENABLED=true"
set "BAYAN_FCM_MOCK=true"
set "SMS_PROVIDER=mock"
if not defined BAYAN_DB_PATH set "BAYAN_DB_PATH=server/logs/broker.db"
if not defined BAYAN_LOG_DIR set "BAYAN_LOG_DIR=server/logs/broker"
if not defined BAYAN_BROKER_LOG set "BAYAN_BROKER_LOG=server/logs/mosquitto.log"
goto run

:live
set "BAYAN_MODE=live"
set "MQTT_ENABLED=true"
set "SMS_PROVIDER=android_gateway"

:run
if not defined PORT set "PORT=5000"
if not defined PYTHON_EXE set "PYTHON_EXE=python"
echo BayanAlert %BAYAN_MODE% - http://localhost:%PORT% ^| Android emulator: http://10.0.2.2:%PORT%
"%PYTHON_EXE%" server/alert_server.py
exit /b %ERRORLEVEL%
