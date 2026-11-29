@echo off
rem 紧急还原：把上次被接管、但没还原的窗口放回桌面
setlocal
echo 正在尝试还原上次的接管记录...
python "%~dp0fusion.py" --restore
echo.
pause
