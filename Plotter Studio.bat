@echo off
rem Starts Plotter Studio on Windows and opens it in the browser. Double-click, or from a terminal with
rem the options of idraw_server.py: "Plotter Studio.bat" --lan drawing.svg

setlocal
for %%p in (py python python3) do (
  %%p -c "import lxml" >nul 2>nul && set "python=%%p" && goto found
)
echo Plotter Studio needs Python 3.8 or newer with lxml.
echo Install Python from python.org, then run: py -m pip install lxml
pause
exit /b 1

:found
%python% "%~dp0extensions\idraw_server.py" %*
if errorlevel 1 pause
