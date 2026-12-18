@echo off
title IB Gateway
cd /d "%~dp0"
REM Use whatever java.exe is on PATH, so JDK auto-updates (which rename the
REM install folder) don't break the launcher. Set IB_JAVA to override.
if defined IB_JAVA (
    set JAVA="%IB_JAVA%"
) else (
    for /f "delims=" %%j in ('where java 2^>nul') do if not defined JAVA set JAVA="%%j"
)
if not defined JAVA (
    echo ERROR: java.exe not found on PATH. Install Java 11+ or set IB_JAVA to its full path.
    pause
    exit /b 1
)
echo Using Java: %JAVA%
set CP=root\;dist\ibgroup.web.core.iblink.router.clientportal.gw.jar;build\lib\runtime\*
echo Starting IB Client Portal Gateway on https://localhost:5000 ...
echo.
%JAVA% -server -Dvertx.disableDnsResolver=true -Djava.net.preferIPv4Stack=true -classpath "%CP%" ibgroup.web.core.clientportal.gw.GatewayStart
pause
