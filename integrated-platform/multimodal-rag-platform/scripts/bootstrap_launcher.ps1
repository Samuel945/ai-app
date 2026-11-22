[CmdletBinding()]
param(
    [switch]$CheckOnly
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$venvDir = Join-Path $projectRoot ".venv"
$venvPython = Join-Path $venvDir "Scripts\python.exe"
$venvPythonw = Join-Path $venvDir "Scripts\pythonw.exe"
$launcherPath = Join-Path $projectRoot "knowhub_launcher.pyw"
Add-Type -AssemblyName System.Windows.Forms

function Show-LauncherError {
    param([string]$Message)
    Add-Type -AssemblyName System.Windows.Forms
    [System.Windows.Forms.MessageBox]::Show(
        $Message,
        "知枢 KnowHub 启动器",
        [System.Windows.Forms.MessageBoxButtons]::OK,
        [System.Windows.Forms.MessageBoxIcon]::Error
    ) | Out-Null
}

function Test-PythonExecutable {
    param([string]$PythonExe)
    if (-not $PythonExe -or -not (Test-Path -LiteralPath $PythonExe)) {
        return $false
    }
    try {
        & $PythonExe -c "import sys, tkinter; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" 2>$null
        return ($LASTEXITCODE -eq 0)
    }
    catch {
        return $false
    }
}

function Find-UsablePython {
    $pyLauncher = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($pyLauncher) {
        foreach ($version in @("3.13", "3.12", "3.11", "3.10")) {
            try {
                $candidate = & py.exe "-$version" -c "import sys; print(sys.executable)" 2>$null
                if ($LASTEXITCODE -eq 0 -and (Test-PythonExecutable $candidate.Trim())) {
                    return $candidate.Trim()
                }
            }
            catch {
                continue
            }
        }
    }

    foreach ($name in @("python.exe", "python3.exe")) {
        $command = Get-Command $name -ErrorAction SilentlyContinue
        if ($command -and (Test-PythonExecutable $command.Source)) {
            return $command.Source
        }
    }
    return $null
}

function Refresh-Path {
    $machinePath = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = (($machinePath, $userPath) -join ";")
}

function Install-Python {
    $winget = Get-Command winget.exe -ErrorAction SilentlyContinue
    if ($winget) {
        try {
            & winget.exe install --id Python.Python.3.13 --exact `
                --silent --accept-package-agreements --accept-source-agreements
            Refresh-Path
            $installed = Find-UsablePython
            if ($installed) {
                return $installed
            }
        }
        catch {
            # Fall through to the official standalone installer.
        }
    }

    $installerPath = Join-Path $env:TEMP "knowhub-python-3.13.0-amd64.exe"
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest `
            -Uri "https://www.python.org/ftp/python/3.13.0/python-3.13.0-amd64.exe" `
            -OutFile $installerPath `
            -UseBasicParsing
        $arguments = @(
            "/quiet",
            "InstallAllUsers=0",
            "PrependPath=1",
            "Include_launcher=1",
            "Include_tcltk=1",
            "Include_test=0",
            "Shortcuts=0"
        )
        $process = Start-Process -FilePath $installerPath -ArgumentList $arguments -Wait -PassThru
        if ($process.ExitCode -ne 0) {
            throw "Python 安装程序退出码：$($process.ExitCode)"
        }
        Refresh-Path
    }
    finally {
        if (Test-Path -LiteralPath $installerPath) {
            Remove-Item -LiteralPath $installerPath -Force -ErrorAction SilentlyContinue
        }
    }

    $installed = Find-UsablePython
    if (-not $installed) {
        $fallback = Join-Path $env:LOCALAPPDATA "Programs\Python\Python313\python.exe"
        if (Test-PythonExecutable $fallback) {
            return $fallback
        }
    }
    return $installed
}

try {
    if (-not (Test-Path -LiteralPath $launcherPath)) {
        throw "找不到启动中心：$launcherPath"
    }

    if (-not (Test-PythonExecutable $venvPython)) {
        $pythonExe = Find-UsablePython
        if (-not $pythonExe) {
            [System.Windows.Forms.MessageBox]::Show(
                "未检测到可用的 Python，正在自动安装 Python 3.13。",
                "知枢 KnowHub 启动器",
                [System.Windows.Forms.MessageBoxButtons]::OK,
                [System.Windows.Forms.MessageBoxIcon]::Information
            ) | Out-Null
            $pythonExe = Install-Python
        }
        if (-not $pythonExe) {
            throw "Python 自动安装失败，请手动安装 Python 3.10+ 后重试。"
        }

        if (-not (Test-Path -LiteralPath $venvPython)) {
            & $pythonExe -m venv $venvDir
            if ($LASTEXITCODE -ne 0) {
                throw "创建项目虚拟环境失败，退出码：$LASTEXITCODE"
            }
        }
    }

    if (-not (Test-PythonExecutable $venvPython)) {
        throw "项目虚拟环境不可用。请删除或重命名 .venv 后重新启动。"
    }

    if ($CheckOnly) {
        Write-Output "bootstrap-check-ok"
        exit 0
    }

    $runExecutable = if (Test-Path -LiteralPath $venvPythonw) { $venvPythonw } else { $venvPython }
    Start-Process `
        -FilePath $runExecutable `
        -ArgumentList @("`"$launcherPath`"") `
        -WorkingDirectory $projectRoot `
        -WindowStyle Hidden
}
catch {
    Show-LauncherError $_.Exception.Message
    exit 1
}
