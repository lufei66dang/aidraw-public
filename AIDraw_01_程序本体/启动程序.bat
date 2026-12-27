@echo off
setlocal EnableExtensions
chcp 65001 >nul
title AIDraw · AI 绘图工作台
cd /d "%~dp0"

rem ============================================================
rem  AIDraw · AI 绘图工作台 —— 双击启动
rem  本文件：有 AIDraw.exe 就直接开 exe；没有就找 Python 跑 app.py
rem  程序的所有数据都在本目录（data 文件夹）里，不会写到别处。
rem ============================================================

rem 0) 如果本目录已有打好的 AIDraw.exe，双击它就行，这里直接帮你打开
if exist "%~dp0AIDraw.exe" (
  start "" "%~dp0AIDraw.exe"
  exit /b 0
)

set "PY="
set "PYW="

rem 1) 优先用本目录下的 venv（如果你自己建了虚拟环境）
if exist "%~dp0venv\Scripts\python.exe" set "PY=%~dp0venv\Scripts\python.exe"
if exist "%~dp0venv\Scripts\pythonw.exe" set "PYW=%~dp0venv\Scripts\pythonw.exe"

rem 2) 否则用系统里第一个能找到的 Python
if not defined PY (
  for /f "delims=" %%i in ('where python.exe 2^>nul') do if not defined PY set "PY=%%i"
)
if not defined PYW (
  for /f "delims=" %%i in ('where pythonw.exe 2^>nul') do if not defined PYW set "PYW=%%i"
)
if not defined PYW if defined PY set "PYW=%PY%"

if not defined PY goto :nopython

rem 3) tkinter 是硬性依赖，缺了直接开不了窗口
"%PY%" -c "import tkinter" >nul 2>nul
if errorlevel 1 goto :notk

rem 4) 可选依赖：缺了只提示，不拦启动（Pillow 管预览，tkinterdnd2 管拖拽）
"%PY%" -c "import PIL" >nul 2>nul
if errorlevel 1 echo [提示] 未安装 Pillow，生成后的图片预览可能不显示，出图不受影响。
"%PY%" -c "import tkinterdnd2" >nul 2>nul
if errorlevel 1 echo [提示] 未安装 tkinterdnd2，不支持把文件拖进窗口，可用「导入」按钮代替。

echo 正在启动 AI 绘图工作台 ...
start "" "%PYW%" "%~dp0app.py"
exit /b 0

:nopython
echo.
echo [无法启动] 这台电脑上没有找到 Python。
echo.
echo 请按下面任一种方式装好后，再双击本文件：
echo   1. 官网下载安装包： https://www.python.org/downloads/
echo      安装时务必勾选 "Add python.exe to PATH"
echo   2. 或 Microsoft Store 搜索 "Python 3.12" 安装
echo.
echo 装好后如需依赖包，在本目录按住 Shift 右键 -「在此处打开命令行」，执行：
echo   python -m pip install -r requirements.txt
echo.
pause
exit /b 1

:notk
echo.
echo [无法启动] 找到的 Python 缺少 tkinter 图形库。
echo   使用的 Python： %PY%
echo.
echo Windows 版 Python 一般自带 tkinter，出现该提示多为精简版/绿色版 Python。
echo 请改用官网安装包重装： https://www.python.org/downloads/
echo 安装时勾选 "tcl/tk and IDLE" 组件。
echo.
pause
exit /b 1
