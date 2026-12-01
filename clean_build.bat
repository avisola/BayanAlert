@echo off
echo ========================================================
echo  Stopping Gradle Daemons and Cleaning Locked Folders
echo ========================================================
call gradlew.bat --stop
echo Purging build directories...
if exist "app\build" rmdir /s /q "app\build"
if exist "build" rmdir /s /q "build"
echo.
echo Build cache cleanly purged! You can now Build/Run in Android Studio.
