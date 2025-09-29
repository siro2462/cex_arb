@echo off
echo ブラウザをデバッガーポートで起動します...

echo Chrome を起動中...
start "" "C:\Program Files (x86)\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222

timeout /t 2

echo Edge を起動中...
start "" "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" --remote-debugging-port=9223

echo 両ブラウザが起動しました！
echo Chrome: http://localhost:9222/json で確認
echo Edge: http://localhost:9223/json で確認
pause
