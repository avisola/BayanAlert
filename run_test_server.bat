@echo off
title BayanAlert - Test Backend Server (Java)
echo ===============================================================
echo  Starting BayanAlert Minimal Test Backend (Java)
echo  Endpoint: http://localhost:5000
echo  For Android Emulator: http://10.0.2.2:5000
echo ===============================================================
java server/MockAlertServer.java
pause
