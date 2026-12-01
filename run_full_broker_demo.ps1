[CmdletBinding()]
param(
    [string]$MosquittoDir = (Join-Path $env:ProgramFiles 'mosquitto'),
    [string]$PythonExe = $(if ($env:PYTHON_EXE) { $env:PYTHON_EXE } else { 'python' }),
    [ValidateRange(1, 65535)][int]$HttpPort = 5000,
    [ValidateRange(1, 65535)][int]$PlaintextPort = 1883
)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$brokerExe = Join-Path $MosquittoDir 'mosquitto.exe'
$passwordExe = Join-Path $MosquittoDir 'mosquitto_passwd.exe'
foreach ($file in @($brokerExe, $passwordExe)) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing $file" }
}
Get-Command openssl -CommandType Application | Out-Null

$ports = @($PlaintextPort, 8883, $HttpPort)
if (@($ports | Sort-Object -Unique).Count -ne 3) { throw 'The demo needs three distinct ports.' }
$listeners = [System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
$busy = @($listeners.Port | Where-Object { $_ -in $ports } | Sort-Object -Unique)
if ($busy.Count -gt 0) { throw "The demo needs free ports $($ports -join ', '). In use: $($busy -join ', ')." }
$python = & $PythonExe -B -c 'import sys; import paho.mqtt.client; print(sys.executable)'
if ($LASTEXITCODE -ne 0) { throw 'Install the Python dependencies from server/requirements.txt.' }
$statusUrl = "http://127.0.0.1:${HttpPort}/api/status"

function Wait-DemoStatus([scriptblock]$Ready, [string]$Description) {
    $deadline = [Diagnostics.Stopwatch]::StartNew()
    while ($deadline.Elapsed.TotalSeconds -lt 15) {
        if ($broker.HasExited) { throw "Mosquitto exited with code $($broker.ExitCode)." }
        if ($server.HasExited) { throw "The alert service exited with code $($server.ExitCode)." }
        $status = $null
        try {
            $status = Invoke-RestMethod $statusUrl -TimeoutSec 2
        } catch {
            # Retry while the HTTP listener starts.
        }
        if ($status -and (& $Ready $status)) { return $status }
        Start-Sleep -Milliseconds 200
    }
    throw "Timed out waiting for $Description."
}

$temporaryRoot = (Resolve-Path -LiteralPath ([IO.Path]::GetTempPath())).ProviderPath
$work = Join-Path $temporaryRoot ("bayan-broker-demo-" + [Guid]::NewGuid().ToString('N'))
$brokerDir = Join-Path $work 'server/mosquitto'
$logDir = Join-Path $work 'server/logs'
$certificateDir = Join-Path $brokerDir 'certs'
$passwordFile = Join-Path $brokerDir 'passwords'
$brokerLog = Join-Path $logDir 'mosquitto.log'
$originalEnvironment = @{}
$broker = $null
$server = $null

try {
    New-Item -ItemType Directory -Path $brokerDir, $logDir -Force | Out-Null
    Copy-Item -LiteralPath (Join-Path $root 'server/mosquitto/mosquitto.conf'), (Join-Path $root 'server/mosquitto/acl') -Destination $brokerDir
    if ($PlaintextPort -ne 1883) {
        $brokerConfig = Join-Path $brokerDir 'mosquitto.conf'
        $configuration = (Get-Content -LiteralPath $brokerConfig -Raw).Replace('listener 1883 ', "listener $PlaintextPort ")
        [IO.File]::WriteAllText($brokerConfig, $configuration)
    }
    & $python -B (Join-Path $root 'server/mosquitto/generate_certificates.py') --output-dir $certificateDir
    if ($LASTEXITCODE -ne 0) { throw 'Could not generate demo TLS certificates.' }

    $serverPassword = [Guid]::NewGuid().ToString('N')
    $sensorPassword = [Guid]::NewGuid().ToString('N')
    & $passwordExe -c -b $passwordFile bayan-server $serverPassword
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the demo password file.' }
    & $passwordExe -b $passwordFile bayan-sensor $sensorPassword
    if ($LASTEXITCODE -ne 0) { throw 'Could not add the demo sensor account.' }

    $demoEnvironment = @{
        PATH = "$MosquittoDir;$env:PATH"
        PYTHONDONTWRITEBYTECODE = '1'
        BAYAN_MODE = 'broker'
        BAYAN_HTTP_HOST = '127.0.0.1'
        BAYAN_AUTH_ENABLED = 'true'
        BAYAN_SENSOR_API_KEY = [Guid]::NewGuid().ToString('N')
        BAYAN_ACK_API_KEY = [Guid]::NewGuid().ToString('N')
        BAYAN_ADMIN_API_KEY = [Guid]::NewGuid().ToString('N')
        BAYAN_DB_PATH = (Join-Path $logDir 'demo.db')
        BAYAN_LOG_DIR = $logDir
        BAYAN_BROKER_LOG = $brokerLog
        PORT = [string]$HttpPort
        MQTT_ENABLED = 'true'
        MQTT_BROKER = '127.0.0.1'
        MQTT_PORT = '8883'
        MQTT_TLS = 'true'
        MQTT_CA_FILE = (Join-Path $certificateDir 'ca.crt')
        MQTT_USERNAME = 'bayan-server'
        MQTT_PASSWORD = $serverPassword
        MQTT_SENSOR_USERNAME = 'bayan-sensor'
        MQTT_SENSOR_PASSWORD = $sensorPassword
        MQTT_TOPIC_LEVEL = 'bayanalert/node1/level'
        MQTT_TOPIC_STATUS = 'bayanalert/node1/status'
        SMS_PROVIDER = 'mock'
    }
    foreach ($name in $demoEnvironment.Keys) {
        $originalEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
        [Environment]::SetEnvironmentVariable($name, $demoEnvironment[$name], 'Process')
    }

    $broker = Start-Process -FilePath $brokerExe -ArgumentList '-c server/mosquitto/mosquitto.conf' `
        -WorkingDirectory $work -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $logDir 'broker.out') -RedirectStandardError (Join-Path $logDir 'broker.err')
    $server = Start-Process -FilePath $python -ArgumentList 'server/alert_server.py' `
        -WorkingDirectory $root -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $logDir 'server.out') -RedirectStandardError (Join-Path $logDir 'server.err')
    Wait-DemoStatus { param($status) $status.mqtt_connected } 'the alert service and TLS subscription' | Out-Null

    & $python (Join-Path $root 'server/sensor_simulator.py') normal --require-mqtt --count 10 --interval 0.2 --dropout 0
    if ($LASTEXITCODE -ne 0) { throw 'The sensor simulator failed.' }
    $status = Wait-DemoStatus {
        param($snapshot)
        $snapshot.mqtt_connected -and $snapshot.last_seq -eq 10 -and $snapshot.history.Count -eq 10
    } 'all 10 MQTT readings'
    Write-Host "Received 10/10 MQTT readings over TLS port 8883. Alert service port is $HttpPort."
    $status | ConvertTo-Json -Depth 6
} catch {
    foreach ($path in @((Join-Path $logDir 'broker.err'), $brokerLog, (Join-Path $logDir 'server.err'))) {
        if (Test-Path -LiteralPath $path -PathType Leaf) { Get-Content -LiteralPath $path -Tail 12 | Write-Host }
    }
    throw
} finally {
    foreach ($process in @($server, $broker)) {
        if ($null -ne $process -and -not $process.HasExited) {
            Stop-Process -InputObject $process -ErrorAction SilentlyContinue
            [void]$process.WaitForExit(3000)
        }
    }
    foreach ($name in $originalEnvironment.Keys) {
        [Environment]::SetEnvironmentVariable($name, $originalEnvironment[$name], 'Process')
    }
    if (Test-Path -LiteralPath $work -PathType Container) {
        $resolvedWork = (Resolve-Path -LiteralPath $work).ProviderPath
        if ((Split-Path -Parent $resolvedWork) -eq $temporaryRoot.TrimEnd('\', '/') -and
            (Split-Path -Leaf $resolvedWork) -match '^bayan-broker-demo-[0-9a-f]{32}$') {
            Remove-Item -LiteralPath $resolvedWork -Recurse -Force
        }
    }
}
