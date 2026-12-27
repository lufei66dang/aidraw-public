@echo off
setlocal EnableExtensions
chcp 65001 >nul
title 打包 EXE
cd /d "%~dp0"

rem ============================================================
rem  AIDraw —— 打包成单文件 EXE
rem
rem  产物： dist\AIDraw.exe   （约 30 MB，双击即用，用户不需要装 Python）
rem  交付方式：把 AIDraw.exe 和 data 文件夹放在同一个目录里发给用户，
rem            整个文件夹可以复制到任何电脑、任何盘符，数据只读写这一份。
rem
rem  打包机需要： pyinstaller  +  tkinterdnd2  +  Pillow
rem  可选： 把本目录做成 venv（venv\Scripts\python.exe）会被自动优先使用。
rem
rem  注意：这里【故意不加 --add-data 打数据文件】。
rem        数据只放 exe 同级的 data\ 目录，程序优先读它，方便用户自己备份、
rem        也避免把别人的预设封进 exe 里带不走。
rem ============================================================

set "APPNAME=AIDraw"

set "PY="
if exist "%~dp0venv\Scripts\python.exe" set "PY=%~dp0venv\Scripts\python.exe"
if not defined PY (
  for /f "delims=" %%i in ('where python.exe 2^>nul') do if not defined PY set "PY=%%i"
)
if not defined PY (
  echo [失败] 没有找到 Python，无法打包。
  pause
  exit /b 1
)
echo 使用的 Python： %PY%

"%PY%" -m PyInstaller --version >nul 2>nul
if errorlevel 1 (
  echo [失败] 未安装 PyInstaller。
  echo    先执行： "%PY%" -m pip install pyinstaller
  pause
  exit /b 1
)

"%PY%" -c "import tkinterdnd2" 1>NUL 2>NUL
if errorlevel 1 (
  echo [失败] 这个 Python 里没有 tkinterdnd2。打出来的 exe 会'静默丢掉拖拽'，体积还小 14 MB，别发出去。
  echo    二选一： "%PY%" -m pip install tkinterdnd2
  echo            或者改用你平时跑本程序的那个 Python / venv 再打包。
  pause
  exit /b 1
)

echo.
echo ---- 开始打包（onefile 单文件版，约 2~4 分钟） ----
rem 品牌图标：brand\AIDraw.ico 在就带上（标题栏 / 任务栏 / exe 文件图标），不在就照旧打包，不报错。
set "ICONARG="
if exist "%~dp0brand\AIDraw.ico" set "ICONARG=--icon "%~dp0brand\AIDraw.ico""
"%PY%" -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name "%APPNAME%" ^
  %ICONARG% ^
  --collect-all tkinterdnd2 ^
  --hidden-import "PIL._tkinter_finder" ^
  "%~dp0app.py"
if errorlevel 1 goto :buildfail

if not exist "%~dp0dist\%APPNAME%.exe" goto :nofile

echo.
echo ---- 把 exe 放到程序目录（和 data 文件夹同级） ----
copy /y "%~dp0dist\%APPNAME%.exe" "%~dp0%APPNAME%.exe" >nul
if not exist "%~dp0data" (
  echo [提醒] 本目录没有 data 文件夹，请连同空白数据一起交付，否则用户首次启动会自己生成默认库。
)

echo.
echo ---- 打包完成 ----
echo 成品： %~dp0%APPNAME%.exe
echo 交付： %APPNAME%.exe + data 文件夹（同一目录）+ 启动程序.bat

for %%F in ("%~dp0%APPNAME%.exe") do set "EXESIZE=%%~zF"
echo 成品大小： %EXESIZE% 字节（正常约 32,112,199 B）
if %EXESIZE% LSS 26000000 (
  echo [警告] 体积明显偏小，多半是 tkinterdnd2 没被打进去 —— 这个 exe 能开、但拖拽导入失效，别发给客户。
)

echo 出图目录会在首次运行时自动创建为  同目录\出图
echo.
echo 自检建议：双击 exe —— 标题栏应显示「AIDraw · AI 绘图工作台 v1.1.1」，副标题末尾有「版本 v1.1.1」，
echo           标题栏左上角和第一页标题「AIDraw · AI 绘图工作台」前面应有 SEE 标志（没有说明 brand 目录没跟过来）。
echo           第一页右下计数应是「268 条」（自带出厂预设库时），LoRA 档案里出厂带 4 个角色 + 13 个风格，窗口副标题里的 ComfyUI 路径应是你自己电脑上的。
echo.
pause
exit /b 0

:buildfail
echo.
echo [失败] PyInstaller 打包过程报错，请把上面的输出截图反馈。
pause
exit /b 1

:nofile
echo.
echo [失败] 打包命令没报错，但 dist\%APPNAME%.exe 不存在，请检查 dist 目录。
pause
exit /b 1
