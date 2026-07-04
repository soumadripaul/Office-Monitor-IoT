param(
    [switch]$WithBot,
    [switch]$Clean,
    [int]$Port = 8000
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$logDir = Join-Path $root "logs"
if (-not (Test-Path $logDir)) {
    New-Item -ItemType Directory -Path $logDir | Out-Null
}

function Start-LoggedProcess {
    param(
        [string]$Name,
        [string]$FilePath,
        [string[]]$Arguments
    )

    $stdout = Join-Path $logDir "$Name.out.log"
    $stderr = Join-Path $logDir "$Name.err.log"

    return Start-Process -FilePath $FilePath -ArgumentList $Arguments -WorkingDirectory $root -PassThru -RedirectStandardOutput $stdout -RedirectStandardError $stderr
}

if ($Clean) {
    Get-CimInstance Win32_Process |
        Where-Object {
            $_.CommandLine -like "*manage.py simulate*" -or
            $_.CommandLine -like "*manage.py run_alerts*" -or
            $_.CommandLine -like "*python -m discord_bot*" -or
            $_.CommandLine -like "*manage.py runserver*" -or
            $_.CommandLine -like "* -m daphne *office_monitor.asgi:application*" -or
            $_.CommandLine -like "*daphne*office_monitor.asgi:application*"
        } |
        ForEach-Object {
            Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
        }
}

$jobs = @()
$jobs += Start-LoggedProcess -Name "web" -FilePath "python" -Arguments @("manage.py", "runserver", "127.0.0.1:$Port")
$jobs += Start-LoggedProcess -Name "simulate" -FilePath "python" -Arguments @("manage.py", "simulate")
$jobs += Start-LoggedProcess -Name "alerts" -FilePath "python" -Arguments @("manage.py", "run_alerts")

if ($WithBot) {
    $jobs += Start-LoggedProcess -Name "bot" -FilePath "python" -Arguments @("-m", "discord_bot")
}

Write-Host "Started $($jobs.Count) process(es). Logs are under .\logs\"
foreach ($job in $jobs) {
    Write-Host "$($job.ProcessName) PID=$($job.Id)"
}