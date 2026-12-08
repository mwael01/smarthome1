#Requires -Version 5.1
[CmdletBinding()]
param(
    [ValidatePattern('^COM[1-9][0-9]*$')]
    [string]$CameraPort = 'COM8',
    [string]$Wifi = 'Wi-Fi',
    [string]$PrivateDirectory = (Join-Path $env:LOCALAPPDATA 'SmartHome\wired-bench'),
    [string]$Python = 'python',
    [string]$Caddy = 'caddy',
    [switch]$CheckOnly
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$envFile = Join-Path $repo '.env'
$config = Join-Path $repo 'Caddyfile.uart'
$hostname = 'smart-home.home.arpa'
$hubAddress = '192.168.4.1'
$laptopAddress = '192.168.4.2'
$ssid = 'SmartHome-Net'
$keyNames = 'SMARTHOME_GATEWAY_KEY', 'SMARTHOME_BRIDGE_KEY', 'SMARTHOME_UART_CAMERA_KEY'
$pythonExe = (Get-Command $Python -CommandType Application).Source
$caddyExe = (Get-Command $Caddy -CommandType Application -ErrorAction SilentlyContinue).Source
if (-not $caddyExe -and $Caddy -eq 'caddy') {
    foreach ($candidate in @(
        (Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Links\caddy.exe'),
        (Join-Path $env:ProgramFiles 'WinGet\Links\caddy.exe')
    )) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            $caddyExe = $candidate
            break
        }
    }
}
if (-not $caddyExe) {
    throw "Caddy was not found. Run 'winget install --id CaddyServer.Caddy --exact', then open a fresh PowerShell window. If Caddy is already installed, pass -Caddy with its full executable path."
}

function Invoke-Checked {
    param([string]$Program, [string[]]$Arguments, [string]$Failure)
    & $Program @Arguments | Out-Null
    if ($LASTEXITCODE -ne 0) { throw $Failure }
}

$credentialsPath = Join-Path $PrivateDirectory 'credentials.json'
if (-not (Test-Path -LiteralPath $credentialsPath -PathType Leaf)) {
    throw "No credentials.json in $PrivateDirectory. Provision both boards first or supply -PrivateDirectory."
}
$credentials = Get-Content -LiteralPath $credentialsPath -Raw | ConvertFrom-Json
if ($credentials.wifi -cnotmatch '^[A-Za-z0-9_-]{8,63}$') {
    throw 'The private credentials file does not contain a valid provisioned Wi-Fi password.'
}
foreach ($name in $keyNames) {
    if ($credentials.$name -cnotmatch '^[0-9a-f]{64}$') {
        throw "The private credentials file is missing a valid $name."
    }
    $current = [Environment]::GetEnvironmentVariable($name, 'Process')
    if ($null -ne $current -and $current -cne $credentials.$name) {
        throw "The current PowerShell environment overrides $name with a different value. Clear that variable or open a fresh PowerShell window."
    }
}

if (Test-Path -LiteralPath $envFile -PathType Leaf) {
    $settings = @{}
    foreach ($line in Get-Content -LiteralPath $envFile) {
        if ($line -match '^\s*(SMARTHOME_[A-Z_]+)\s*=\s*(.*)\s*$') {
            $settings[$Matches[1]] = $Matches[2].Trim()
        }
    }
    foreach ($name in $keyNames) {
        if ($settings[$name] -cne $credentials.$name) {
            throw "Local .env and credentials.json differ for $name. Back up .env and rerun with the original provisioning directory."
        }
    }
} elseif (-not $CheckOnly) {
    Invoke-Checked $pythonExe @((Join-Path $PSScriptRoot 'configure_uart_env.py'), $credentialsPath) 'Could not create the local .env.'
}

# Validate with exactly the credentials that will be loaded, without writing or printing them in check mode.
$previous = @{}
try {
    foreach ($name in $keyNames) {
        $previous[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
        [Environment]::SetEnvironmentVariable($name, $credentials.$name, 'Process')
    }
    Invoke-Checked $caddyExe @('validate', '--config', $config, '--adapter', 'caddyfile') 'Caddy rejected the wired gateway configuration.'
} finally {
    foreach ($name in $keyNames) {
        [Environment]::SetEnvironmentVariable($name, $previous[$name], 'Process')
    }
}
if ($CheckOnly) {
    Write-Host 'Preflight passed. No network or service settings were changed.'
    return
}

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Open PowerShell as administrator under your own Windows account and rerun this script.'
}
Invoke-Checked $pythonExe @('-c', 'import cv2,face_recognition,serial') 'Install opencv-python, face-recognition, and pyserial in this Python environment first.'
if ($CameraPort -notin [System.IO.Ports.SerialPort]::GetPortNames()) {
    throw "$CameraPort is not available. Connect the camera, then check the port in Device Manager."
}
$adapter = Get-NetAdapter -Name $Wifi
foreach ($port in 443, 8080) {
    if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
        throw "TCP port $port is already in use. Close the other gateway or camera preview before rerunning."
    }
}

$wifiPassword = [Security.SecurityElement]::Escape([string]$credentials.wifi)
$profile = @"
<?xml version="1.0"?>
<WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1">
  <name>$ssid</name>
  <SSIDConfig><SSID><name>$ssid</name></SSID></SSIDConfig>
  <connectionType>ESS</connectionType><connectionMode>manual</connectionMode>
  <MSM><security>
    <authEncryption><authentication>WPA2PSK</authentication><encryption>AES</encryption><useOneX>false</useOneX></authEncryption>
    <sharedKey><keyType>passPhrase</keyType><protected>false</protected><keyMaterial>$wifiPassword</keyMaterial></sharedKey>
  </security></MSM>
  <MacRandomization xmlns="http://www.microsoft.com/networking/WLAN/profile/v3"><enableRandomization>false</enableRandomization></MacRandomization>
</WLANProfile>
"@
$profilePath = Join-Path $env:LOCALAPPDATA "SmartHome-wlan-$([guid]::NewGuid().ToString('N')).xml"
try {
    [IO.File]::WriteAllText($profilePath, $profile)
    Invoke-Checked 'netsh.exe' @('wlan', 'add', 'profile', "filename=$profilePath", "interface=$Wifi", 'user=current') 'Could not install the bench Wi-Fi profile.'
} finally {
    if (Test-Path -LiteralPath $profilePath) { Remove-Item -LiteralPath $profilePath -Force }
}
Invoke-Checked 'netsh.exe' @('wlan', 'connect', "name=$ssid", "ssid=$ssid", "interface=$Wifi") "Could not connect $Wifi to $ssid."
$deadline = [DateTime]::UtcNow.AddSeconds(25)
do {
    $network = Get-NetConnectionProfile -InterfaceIndex $adapter.ifIndex -ErrorAction SilentlyContinue
    if ($network -and $network.Name -eq $ssid) { break }
    Start-Sleep -Milliseconds 500
} while ([DateTime]::UtcNow -lt $deadline)
if (-not $network -or $network.Name -ne $ssid) { throw "Windows did not associate $Wifi with $ssid." }

Invoke-Checked 'netsh.exe' @('interface', 'ipv4', 'set', 'address', "name=$Wifi", 'source=static', "address=$laptopAddress", 'mask=255.255.255.0', 'gateway=none') 'Could not assign the laptop bench IP.'
$deadline = [DateTime]::UtcNow.AddSeconds(15)
$connected = $false
do {
    $client = [Net.Sockets.TcpClient]::new()
    try {
        $client.Client.Bind([Net.IPEndPoint]::new([Net.IPAddress]::Parse($laptopAddress), 0))
        $attempt = $client.ConnectAsync($hubAddress, 80)
        $connected = $attempt.Wait(650) -and $client.Connected
    } catch { $connected = $false }
    finally { $client.Dispose() }
    if (-not $connected) { Start-Sleep -Milliseconds 300 }
} until ($connected -or [DateTime]::UtcNow -ge $deadline)
if (-not $connected) { throw "The hub did not answer at $hubAddress on the bench network." }

$timeProvider = 'HKLM:\SYSTEM\CurrentControlSet\Services\W32Time\TimeProviders\NtpServer'
if ((Get-CimInstance Win32_Service -Filter "Name='W32Time'").StartMode -eq 'Disabled') {
    Set-Service -Name W32Time -StartupType Manual
}
if ((Get-ItemProperty -LiteralPath $timeProvider -Name Enabled).Enabled -ne 1) {
    Set-ItemProperty -LiteralPath $timeProvider -Name Enabled -Value 1
    Restart-Service -Name W32Time
} else {
    Start-Service -Name W32Time
}
$ruleName = 'SmartHome-UartBench-Ntp'
if (-not (Get-NetFirewallRule -Name $ruleName -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -Name $ruleName -DisplayName 'SmartHome bench NTP' -Direction Inbound -Action Allow `
        -Protocol UDP -LocalAddress $laptopAddress -LocalPort 123 -RemoteAddress $hubAddress -InterfaceAlias $Wifi | Out-Null
}
$deadline = [DateTime]::UtcNow.AddSeconds(5)
do {
    $ntpListener = Get-NetUDPEndpoint -LocalPort 123 -ErrorAction SilentlyContinue
    if (-not $ntpListener) { Start-Sleep -Milliseconds 250 }
} until ($ntpListener -or [DateTime]::UtcNow -ge $deadline)
if (-not $ntpListener) {
    throw 'Windows Time did not open UDP port 123. Check that the NTP Server provider is enabled by local policy.'
}

$hostsFile = Join-Path $env:SystemRoot 'System32\drivers\etc\hosts'
$records = @(Get-Content -LiteralPath $hostsFile | ForEach-Object {
    $fields = (($_ -split '#', 2)[0].Trim()) -split '\s+'
    if ($fields.Length -gt 1 -and $hostname -in $fields[1..($fields.Length - 1)]) { $fields[0] }
})
if ($records | Where-Object { $_ -ne '127.0.0.1' }) {
    throw "The hosts file already maps $hostname to another address. Resolve that entry before rerunning."
}
if (-not $records.Count) { Add-Content -LiteralPath $hostsFile -Value "`r`n127.0.0.1 $hostname" -Encoding ASCII }

$logs = Join-Path $PrivateDirectory 'logs'
New-Item -ItemType Directory -Path $logs -Force | Out-Null
$caddyLog = Join-Path $logs 'caddy.log'
$caddyErrors = Join-Path $logs 'caddy-error.log'
# Relative arguments are resolved from the repository even when its path contains spaces.
$gateway = Start-Process -FilePath $caddyExe -WorkingDirectory $repo -WindowStyle Hidden -PassThru `
    -ArgumentList 'run --config Caddyfile.uart --adapter caddyfile --envfile .env' `
    -RedirectStandardOutput $caddyLog -RedirectStandardError $caddyErrors
try {
    $curl = Join-Path $env:SystemRoot 'System32\curl.exe'
    $deadline = [DateTime]::UtcNow.AddSeconds(20)
    do {
        if ($gateway.HasExited) { throw "Caddy stopped. See $caddyErrors." }
        $status = & $curl --noproxy '*' --silent --output NUL --write-out '%{http_code}' --max-time 2 "https://$hostname/api/security/view"
        if ($LASTEXITCODE -eq 0 -and $status -eq '401') { break }
        Start-Sleep -Milliseconds 500
    } while ([DateTime]::UtcNow -lt $deadline)
    if ($status -ne '401') {
        throw "HTTPS authorization check failed (HTTP $status). Check the local CA trust and verify the hub was flashed with these keys. See $caddyErrors."
    }
    Write-Host "Dashboard: https://$hostname . Use the operator password from credentials.json."
    Write-Host 'Press Ctrl+C to stop the bridge and Caddy.'
    & $pythonExe (Join-Path $PSScriptRoot 'laptop_face_bridge.py') --uart-port $CameraPort --resolution qvga
    if ($LASTEXITCODE -ne 0) { throw 'The UART bridge exited with an error.' }
} finally {
    if (-not $gateway.HasExited) { Stop-Process -Id $gateway.Id -ErrorAction SilentlyContinue }
}
