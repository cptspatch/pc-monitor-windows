@echo off
rem Starts PC Monitor (the Desktop / Start menu shortcuts do the same, without this console flash).
start "" "%~dp0runtime\python\pythonw.exe" "%~dp0app\launch.pyw"
