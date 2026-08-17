@echo off
chcp 65001 > NUL
cd /d "%~dp0"
echo 正在启动综区规划可视化服务...
echo 浏览器访问：http://127.0.0.1:8765/
python -m backend.main --host 127.0.0.1 --port 8765
pause
