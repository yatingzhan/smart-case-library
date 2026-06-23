@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ==================================================
echo   智能案例库 - 正在启动...
echo   工作目录: %CD%
echo ==================================================

REM 检查Python是否可用
python --version >nul 2>&1
if %errorlevel%==0 (
    set PY=python
) else (
    set PY=C:\Users\yating.zhan\.workbuddy\binaries\python\versions\3.13.12\python.exe
)

echo [1/2] 检查依赖...
%PY% -c "import flask" 2>nul
if errorlevel 1 (
    echo   正在安装 flask flask-cors...
    %PY% -m pip install flask flask-cors -q
    if errorlevel 1 (
        echo   [错误] 依赖安装失败，请手动执行: pip install flask flask-cors
        pause
        exit /b 1
    )
)
echo   依赖检查通过 ✓

echo [2/2] 获取网络地址...
REM 获取局域网IP
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /c:"IPv4" ^| findstr /v "192.168.56"') do (
    set LAN_IP=%%a
    set LAN_IP=!LAN_IP: =!
    goto :found_ip
)
:found_ip

echo   本地访问: http://localhost:5000
if defined LAN_IP (
    echo   局域网:   http://!LAN_IP!:5000
    echo.
    echo   将该地址分享给同事即可共同访问！
)
echo   按 Ctrl+C 停止服务
echo ==================================================
%PY% app.py
pause
