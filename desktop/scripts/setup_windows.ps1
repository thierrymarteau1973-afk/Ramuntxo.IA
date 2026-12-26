# Configuration automatique Windows : raccourcis Bureau et démarrage automatique Ramuntxo
$ErrorActionPreference = "Stop"

$RootDir = "c:\Users\thier\Desktop\Ramuntxo.IA"
$PythonW = Join-Path $RootDir ".venv\Scripts\pythonw.exe"
$MainPy  = Join-Path $RootDir "desktop\main.py"
$IconIco = Join-Path $RootDir "assets\ramuntxo.ico"

$DesktopDir = [Environment]::GetFolderPath("Desktop")
$StartupDir = [Environment]::GetFolderPath("Startup")

$ChromeCandidates = @(
    (Join-Path $env:LOCALAPPDATA "Google\Chrome\Application\chrome.exe"),
    "C:\Program Files\Google\Chrome\Application\chrome.exe",
    "C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"
)
$ChromeExe = $ChromeCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
$ChromeProfile = Join-Path $env:LOCALAPPDATA "Google\Chrome\RamuntxoProfile"
New-Item -ItemType Directory -Force -Path $ChromeProfile | Out-Null

$WshShell = New-Object -ComObject WScript.Shell

# 1. Raccourci unique "Ramuntxo" sur le Bureau avec le logo .ico officiel
$RamuntxoLnkPath = Join-Path $DesktopDir "Ramuntxo.lnk"
$sc1 = $WshShell.CreateShortcut($RamuntxoLnkPath)
$sc1.TargetPath = $PythonW
$sc1.Arguments = "`"$MainPy`""
$sc1.WorkingDirectory = $RootDir
$sc1.IconLocation = "$IconIco,0"
$sc1.Description = "Ramuntxo — Assistant Vocal Personnel"
$sc1.Save()
Write-Host "Raccourci Bureau créé : $RamuntxoLnkPath"

# 2. Raccourci dédié "Chrome Ramuntxo" sur le Bureau avec port CDP 9222 actif
if ($ChromeExe) {
    $ChromeLnkPath = Join-Path $DesktopDir "Chrome Ramuntxo.lnk"
    $sc2 = $WshShell.CreateShortcut($ChromeLnkPath)
    $sc2.TargetPath = $ChromeExe
    $sc2.Arguments = "--remote-debugging-port=9222 --user-data-dir=`"$ChromeProfile`" --no-first-run --no-default-browser-check"
    $sc2.WorkingDirectory = Split-Path $ChromeExe
    $sc2.IconLocation = "$ChromeExe,0"
    $sc2.Description = "Google Chrome avec pilotage vocal Ramuntxo (CDP 9222)"
    $sc2.Save()
    Write-Host "Raccourci Bureau créé : $ChromeLnkPath"
} else {
    Write-Warning "Google Chrome introuvable automatiquement."
}

# 3. Démarrage automatique au lancement de Windows (avec annonce vocale "Ramuntxo prêt")
$StartupLnkPath = Join-Path $StartupDir "Ramuntxo.lnk"
$sc3 = $WshShell.CreateShortcut($StartupLnkPath)
$sc3.TargetPath = $PythonW
$sc3.Arguments = "`"$MainPy`""
$sc3.WorkingDirectory = $RootDir
$sc3.IconLocation = "$IconIco,0"
$sc3.Description = "Démarrage automatique de Ramuntxo — Assistant Vocal Personnel"
$sc3.Save()
Write-Host "Démarrage automatique configuré : $StartupLnkPath"
