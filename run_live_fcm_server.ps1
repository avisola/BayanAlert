[CmdletBinding()]
param(
    [string]$PythonExe = $(if ($env:PYTHON_EXE) { $env:PYTHON_EXE } else { 'python' }),
    [switch]$VerifyOnly,
    [switch]$CheckConfig
)

$ErrorActionPreference = 'Stop'
if ($VerifyOnly -and $CheckConfig) { throw 'Choose either -VerifyOnly or -CheckConfig.' }
$serviceAccount = Join-Path $PSScriptRoot 'server/firebase-service-account.json'
if (-not (Test-Path -LiteralPath $serviceAccount -PathType Leaf)) {
    throw 'Place the Firebase service account at server/firebase-service-account.json.'
}

$settings = @{
    GOOGLE_APPLICATION_CREDENTIALS = $serviceAccount
    BAYAN_MODE = 'live'
    BAYAN_HTTP_HOST = '0.0.0.0'
}

if (-not $VerifyOnly) {
    $settings.MQTT_ENABLED = 'true'
    $settings.MQTT_TLS = 'true'
    $settings.MQTT_PORT = if ($env:MQTT_PORT) { $env:MQTT_PORT } else { '8883' }
    $settings.MQTT_BROKER = if ($env:MQTT_BROKER) { $env:MQTT_BROKER } else { 'localhost' }
    $settings.MQTT_USERNAME = if ($env:MQTT_USERNAME) { $env:MQTT_USERNAME } else { 'bayan-server' }
    $settings.MQTT_CA_FILE = if ($env:MQTT_CA_FILE) { $env:MQTT_CA_FILE } else {
        Join-Path $PSScriptRoot 'server/mosquitto/certs/ca.crt'
    }
    if (-not (Test-Path -LiteralPath $settings.MQTT_CA_FILE -PathType Leaf)) {
        throw 'Set MQTT_CA_FILE to the broker CA certificate.'
    }
    $settings.MQTT_CA_FILE = (Resolve-Path -LiteralPath $settings.MQTT_CA_FILE).ProviderPath
    $settings.BAYAN_AUTH_ENABLED = 'true'
    $settings.SMS_PROVIDER = 'android_gateway'
    $gatewayUrl = if ($env:ANDROID_GW_URL) { $env:ANDROID_GW_URL } else {
        Read-Host 'Android SMS gateway URL (Enter for localhost test placeholder)'
    }
    # Strip wrapping brackets without disturbing brackets inside an IPv6 URL.
    $gatewayUrl = ([string]$gatewayUrl).Trim()
    while ($gatewayUrl -match '^(?:\[(.*)\]|\{(.*)\}|<(.*)>|\((.*)\))$') {
        $gatewayUrl = ((1..4 | ForEach-Object { $Matches[$_] }) -join '').Trim()
    }
    $settings.ANDROID_GW_URL = if ($gatewayUrl) { $gatewayUrl } else { 'http://127.0.0.1:8080/send_sms' }
    $secretPrompts = [ordered]@{
        MQTT_PASSWORD = "Mosquitto password for $($settings.MQTT_USERNAME)"
        BAYAN_SENSOR_API_KEY = 'Sensor HTTP key (at least 16 characters)'
        BAYAN_ACK_API_KEY = 'ACK key matching the deployed Android build'
        BAYAN_ADMIN_API_KEY = 'Admin HTTP key (at least 16 characters)'
        ANDROID_GW_API_KEY = 'Android SMS gateway API key (Enter for test placeholder)'
    }
    foreach ($name in $secretPrompts.Keys) {
        $value = [Environment]::GetEnvironmentVariable($name, 'Process')
        if ([string]::IsNullOrWhiteSpace($value)) {
            $secret = Read-Host $secretPrompts[$name] -AsSecureString
            try { $value = [Net.NetworkCredential]::new('', $secret).Password }
            finally { $secret.Dispose() }
        }
        if ([string]::IsNullOrWhiteSpace($value)) {
            if ($name -ne 'ANDROID_GW_API_KEY') { throw "$name is required." }
            $value = [Guid]::NewGuid().ToString('N').Substring(0, 24)
        }
        $settings[$name] = $value
    }
}

$previous = @{}
Push-Location -LiteralPath $PSScriptRoot
try {
    foreach ($name in $settings.Keys) {
        $previous[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
        [Environment]::SetEnvironmentVariable($name, $settings[$name], 'Process')
    }
    if ($VerifyOnly) {
        & $PythonExe -B -c 'import sys; sys.path.insert(0, "server"); import fcm_dispatcher; app = fcm_dispatcher.initialize(); assert app.project_id and fcm_dispatcher.provider() == "fcm"; print("FCM=live | Firebase Admin initialized")'
    } elseif ($CheckConfig) {
        & $PythonExe -B -c 'import sys; sys.path.insert(0, "server"); import config; config.validate(); print("Live configuration validated")'
    } else {
        & $PythonExe -B server/alert_server.py
    }
    if ($LASTEXITCODE -ne 0) { throw "BayanAlert exited with code $LASTEXITCODE." }
} finally {
    foreach ($name in $previous.Keys) {
        [Environment]::SetEnvironmentVariable($name, $previous[$name], 'Process')
    }
    Pop-Location
}
