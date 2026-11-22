# ============================================================
# start_all.ps1 — 视觉 + Agent 一键启动脚本
# 功能: 环境自检(自动安装缺失依赖) → 启动 Bridge/控制台/Agent → 健康检查 → 打开浏览器
# 数据与代码全部位于 E 盘
# ============================================================
$ErrorActionPreference = 'Continue'
$Base = 'E:\defect_project'
$VenvPy = Join-Path $Base '.venv_win\Scripts\python.exe'
$VenvDir = Join-Path $Base '.venv_win'
$WslDistro = 'Ubuntu'
$WslProject = '~/projects/kode-agent-sdk'
$BridgePort = 8765
$ConsolePort = 8080
$AgentPort = 8766
$RagDir = 'E:\projects\multimodal-rag-platform'
$RagPort = 8000

Write-Host '========================================' -ForegroundColor Cyan
Write-Host ' 视觉 + Agent 一键启动' -ForegroundColor Cyan
Write-Host '========================================' -ForegroundColor Cyan

function Test-Url($url) {
    try {
        Invoke-RestMethod -Uri $url -TimeoutSec 5 | Out-Null
        return $true
    } catch { return $false }
}

# ---------- 1. 环境检测: Python ----------
Write-Host "`n[1/7] 检测 Python 环境..." -ForegroundColor Yellow
if (-not (Test-Path $VenvPy)) {
    Write-Host '  未找到 Windows venv，正在创建...' -ForegroundColor DarkYellow
    $basePy = $null
    foreach ($cand in @('E:\MiNiconda\python.exe', 'D:\python\python.exe')) {
        if (Test-Path $cand) { $basePy = $cand; break }
    }
    if (-not $basePy) { $basePy = 'py -3' }
    Write-Host "  使用基准解释器: $basePy"
    if ($basePy -eq 'py -3') { py -3 -m venv $VenvDir }
    else { & $basePy -m venv $VenvDir }
}

$mods = @('fastapi','uvicorn','pydantic','cv2','numpy','ultralytics','matplotlib','PIL','kuzu','httpx')
$missing = @()
foreach ($m in $mods) {
    $code = "import importlib.util as u; print('' if u.find_spec('$m') else '$m')"
    $out = & $VenvPy -c $code 2>$null
    if ($out) { $missing += $out.Trim() }
}
if ($missing.Count -gt 0) {
    Write-Host "  缺失依赖: $($missing -join ', ')，正在自动安装..." -ForegroundColor DarkYellow
    $nameMap = @{ cv2='opencv-python'; PIL='pillow' }
    $pkgs = $missing | ForEach-Object { if ($nameMap[$_]) { $nameMap[$_] } else { $_ } }
    & $VenvPy -m pip install @pkgs --quiet --disable-pip-version-check
    Write-Host '  Python 依赖安装完成' -ForegroundColor Green
} else {
    Write-Host '  Python 依赖完整' -ForegroundColor Green
}

# 模型权重
if (-not (Test-Path (Join-Path $Base 'yolov8n-cls.pt'))) {
    Write-Host '  模型权重缺失，首次运行检测时会由 ultralytics 自动下载 yolov8n-cls.pt' -ForegroundColor DarkYellow
} else {
    Write-Host '  模型权重就绪' -ForegroundColor Green
}

# ---------- 2. 环境检测: WSL Node ----------
Write-Host "`n[2/7] 检测 WSL ($WslDistro) Node 环境..." -ForegroundColor Yellow
$nodeOut = wsl -d $WslDistro -- bash -lc 'node -v' 2>$null
if (-not $nodeOut) {
    Write-Host '  WSL 中未检测到 Node.js，请先安装 (apt install nodejs npm)' -ForegroundColor Red
} else {
    Write-Host "  Node $nodeOut" -ForegroundColor Green
}
$depOut = wsl -d $WslDistro -- bash -lc "cd $WslProject && ls node_modules/@shareai-lab/kode-sdk/package.json >/dev/null 2>&1 && echo OK || echo MISSING" 2>$null
if ($depOut -notmatch 'OK') {
    Write-Host '  Agent 依赖缺失，正在 npm install（可能需要几分钟）...' -ForegroundColor DarkYellow
    wsl -d $WslDistro -- bash -lc "cd $WslProject && npm install --no-audit --no-fund"
} else {
    Write-Host '  Agent npm 依赖完整' -ForegroundColor Green
}

# ---------- 3. 启动视觉 Bridge ----------
Write-Host "`n[3/7] 启动视觉 Bridge (:$BridgePort)..." -ForegroundColor Yellow
if (Test-Url "http://127.0.0.1:$BridgePort/health") {
    Write-Host '  已在运行' -ForegroundColor Green
} else {
    Start-Process -FilePath $VenvPy -ArgumentList (Join-Path $Base 'vision_bridge_server.py') -WorkingDirectory $Base -WindowStyle Hidden
    Start-Sleep 5
    if (Test-Url "http://127.0.0.1:$BridgePort/health") { Write-Host '  启动成功' -ForegroundColor Green }
    else { Write-Host '  启动失败，请检查日志' -ForegroundColor Red }
}

# ---------- 4. 启动管理控制台 ----------
Write-Host "`n[4/7] 启动管理控制台 (: $ConsolePort)..." -ForegroundColor Yellow
if (Test-Url "http://127.0.0.1:$ConsolePort/api/health") {
    Write-Host '  已在运行' -ForegroundColor Green
} else {
    Start-Process -FilePath $VenvPy -ArgumentList (Join-Path $Base 'console_server.py') -WorkingDirectory $Base -WindowStyle Hidden
    Start-Sleep 5
    if (Test-Url "http://127.0.0.1:$ConsolePort/api/health") { Write-Host '  启动成功' -ForegroundColor Green }
    else { Write-Host '  启动失败，请检查日志' -ForegroundColor Red }
}

# ---------- 5. 启动知识库 RAG 服务（知枢 KnowHub） ----------
Write-Host "`n[5/7] 启动知识库 RAG 服务 (:$RagPort)..." -ForegroundColor Yellow
$RagPy = Join-Path $RagDir '.venv\Scripts\python.exe'
if (Test-Url "http://127.0.0.1:$RagPort/health") {
    Write-Host '  已在运行' -ForegroundColor Green
} elseif (-not (Test-Path $RagPy)) {
    Write-Host "  未找到 RAG venv ($RagPy)，跳过（不影响视觉与 Agent）" -ForegroundColor DarkYellow
} else {
    Start-Process -FilePath $RagPy -ArgumentList '-m','uvicorn','app.main:app','--host','0.0.0.0','--port',"$RagPort" -WorkingDirectory $RagDir -WindowStyle Hidden
    Write-Host '  启动中（嵌入/重排模型加载约 30~60 秒）...' -ForegroundColor DarkYellow
    $ok = $false
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep 3
        if (Test-Url "http://127.0.0.1:$RagPort/health") { $ok = $true; break }
    }
    if ($ok) { Write-Host '  启动成功' -ForegroundColor Green }
    else { Write-Host '  暂未就绪（控制台看门狗会在后台持续拉起）' -ForegroundColor DarkYellow }
}
# ---------- 5. 启动 WSL Agent ----------
Write-Host "`n[6/7] 启动 WSL Agent (:$AgentPort)..." -ForegroundColor Yellow
if (Test-Url "http://127.0.0.1:$AgentPort/health") {
    Write-Host '  已在运行' -ForegroundColor Green
} else {
    # 通过 WSL 内 systemd 服务启动（开机自启、崩溃自动重启）
    $svcScript = 'E:\defect_project\install_agent_service.sh'
    if (-not (wsl -d $WslDistro -- bash -lc 'systemctl is-enabled agent-console >/dev/null 2>&1 && echo ENABLED')) {
        Write-Host '  首次运行：安装 systemd 服务...' -ForegroundColor DarkYellow
        wsl -d $WslDistro -u root -- bash -c "bash < /mnt/e/defect_project/install_agent_service.sh"
    }
    wsl -d $WslDistro -u root -- systemctl restart agent-console
    Write-Host '  已发出启动命令，等待就绪...' -ForegroundColor DarkYellow
    $ok = $false
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep 3
        if (Test-Url "http://127.0.0.1:$AgentPort/health") { $ok = $true; break }
    }
    if ($ok) { Write-Host '  启动成功' -ForegroundColor Green }
    else { Write-Host '  暂未就绪（控制台看门狗会在后台持续重试拉起）' -ForegroundColor DarkYellow }
}

# ---------- 6. 打开浏览器 ----------
Write-Host "`n[7/7] 打开管理控制台页面..." -ForegroundColor Yellow
Start-Process "http://127.0.0.1:$ConsolePort"

Write-Host "`n========================================" -ForegroundColor Cyan
Write-Host ' 启动完成！' -ForegroundColor Green
Write-Host '  控制台: http://127.0.0.1:8080' -ForegroundColor Cyan
Write-Host '  视觉GUI: 双击运行 python 11_gui_vision_app.py，或点击控制台里的按钮' -ForegroundColor Cyan
Write-Host '  交互式 Agent: wsl → cd ~/projects/kode-agent-sdk → npm run dev' -ForegroundColor Cyan
Write-Host '========================================' -ForegroundColor Cyan
