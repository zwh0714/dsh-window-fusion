@echo off
rem AI 融合窗口 —— 启动器（双击运行，不弹控制台）
setlocal

set "HERE=%~dp0"
where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw "%HERE%fusion.py" %*
    exit /b 0
)

where py >nul 2>nul
if %errorlevel%==0 (
    start "" py -3w "%HERE%fusion.py" %*
    exit /b 0
)

echo 没找到 pythonw / py。请先安装 Python 3.10+，或者手动运行:
echo     python "%HERE%fusion.py"
pause
