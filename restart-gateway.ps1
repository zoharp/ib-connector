# Restart the IB Gateway only.
# Stops whatever is listening on :5000 (the gateway) - not every java.exe on the
# machine - then relaunches it in its own window. You will need to log in again
# at https://localhost:5000 afterwards.

$Root = $PSScriptRoot

$conns = Get-NetTCPConnection -LocalPort 5000 -State Listen -ErrorAction SilentlyContinue
if ($conns) {
    foreach ($procId in ($conns | Select-Object -ExpandProperty OwningProcess -Unique)) {
        $name = (Get-Process -Id $procId -ErrorAction SilentlyContinue).ProcessName
        Write-Host "Stopping IB Gateway ($name, pid $procId) on :5000..." -ForegroundColor Yellow
        Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Seconds 2
} else {
    Write-Host "Nothing listening on :5000." -ForegroundColor Gray
}

Write-Host "Starting IB Gateway..." -ForegroundColor Green
Start-Process cmd -ArgumentList '/k', "cd /d `"$Root`" && _launch_gateway.bat"
Write-Host "Log in at https://localhost:5000 once it is up." -ForegroundColor Gray
