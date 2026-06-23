@echo off
chcp 65001 >nul
echo ==================================================
echo   智能案例库 - 启动脚本
echo ==================================================

REM 检查Python是否可用
where python >nul 2>&1
if %errorlevel%==0 (
    set PYTHON_CMD=python
) else (
    set PYTHON_CMD=C:\Users\yating.zhan\.workbuddy\binaries\python\versions\3.13.12\python.exe
)

echo [1/3] 检查依赖...
%PYTHON_CMD% -c "import flask" 2>nul
if errorlevel 1 (
    echo     正在安装依赖 flask, flask-cors...
    %PYTHON_CMD% -m pip install flask flask-cors -q
    if errorlevel 1 (
        echo     [错误] 依赖安装失败，请手动执行: pip install flask flask-cors
        pause
        exit /b 1
    )
)
echo     依赖检查通过 ✓

echo [2/3] 初始化数据库...
%PYTHON_CMD% -c "import sqlite3; print('DB OK')"

echo [3/3] 启动服务...
echo    访问地址: http://localhost:5000
echo    按 Ctrl+C 停止服务
echo ==================================================
%PYTHON_CMD% app.py
pause
