@echo off
title IB Gateway
cd /d "%~dp0"
set JAVA="C:\Program Files\Eclipse Adoptium\jdk-25.0.2.10-hotspot\bin\java.exe"
set CP=root\;dist\ibgroup.web.core.iblink.router.clientportal.gw.jar;build\lib\runtime\*
echo Starting IB Client Portal Gateway on https://localhost:5000 ...
echo.
%JAVA% -server -Dvertx.disableDnsResolver=true -Djava.net.preferIPv4Stack=true -classpath "%CP%" ibgroup.web.core.clientportal.gw.GatewayStart
pause
