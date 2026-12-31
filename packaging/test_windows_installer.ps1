# Install, use and remove the Windows program, as a user would. Meant for a
# test machine: it removes an installed HF Predictor.
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot
$setup = (Get-ChildItem "$root\dist\hf-predictor-*-setup.exe").FullName
$app = "$env:LOCALAPPDATA\Programs\HF Predictor"
$link = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\HF Predictor.lnk"
$out = Join-Path $env:TEMP "hf installer test"
$keys = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*"

function Run($file, $arguments) {
    $done = Start-Process $file $arguments -Wait -PassThru
    if ($done.ExitCode -ne 0) { throw "$file ended with $($done.ExitCode)" }
}
function Listed { @(Get-ItemProperty $keys | Where-Object DisplayName -like "HF Predictor*").Count }

foreach ($round in "new", "over the old one") {
    Run $setup "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CURRENTUSER"
    if (-not (Test-Path $link)) { throw "No entry in the Start menu" }
    if ((Listed) -ne 1) { throw "Not in the list of programs" }
    Remove-Item $out -Recurse -ErrorAction Ignore
    Run "$app\hf-predictor.exe" "--self-test `"$out`""
    if ((Get-Content "$out\result.txt") -ne "passed") { throw "The self-test failed" }
    Write-Output "Installed ($round): works"
}
# While the program is open, the uninstaller must leave everything in place.
$open = Start-Process "$app\hf-predictor.exe" -PassThru
$mutex = $null
for ($i = 0; $i -lt 30; $i++) {
    if ([Threading.Mutex]::TryOpenExisting("HFPredictorRunning", [ref]$mutex)) { break }
    Start-Sleep 1
}
if ($null -eq $mutex) { throw "The open program does not show that it is open" }
$mutex.Dispose()
Start-Process "$app\unins000.exe" "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART" -Wait
Start-Sleep 3
if (-not (Test-Path "$app\_internal\engine\voacapl.exe") -or (Listed) -ne 1) {
    throw "It was removed while it was open"
}
Stop-Process -Id $open.Id
$open.WaitForExit()
Write-Output "Open: not removed"

Run "$app\unins000.exe" "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART"
# The uninstaller finishes from a copy of itself.
for ($i = 0; $i -lt 30 -and (Test-Path $app); $i++) { Start-Sleep 1 }
if ((Test-Path $app) -or (Test-Path $link) -or (Listed) -ne 0) { throw "Something was left behind" }
Write-Output "Removed: nothing left behind"
