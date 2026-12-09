# Builds Veil (onefile + folder), installer and portable zip; refreshes Downloads.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$ver = (Select-String -Path bridge.py -Pattern 'VERSION = "(.+)"').Matches[0].Groups[1].Value
(Get-Content installer.iss) -replace '#define AppVer ".*"', "#define AppVer `"$ver`"" | Set-Content installer.iss
$common = @("--noconfirm","--windowed","--uac-admin","--name","Veil","--icon","assets\icon.ico",
  "--add-data","web;web","--add-data","assets;assets","--add-data","bin;bin","--hidden-import","pystray._win32","--version-file","version_info.txt","--noupx")
python -m PyInstaller @common --onefile main.py | Out-Null
python -m PyInstaller @common --onedir --distpath dist_dir --workpath build_dir main.py | Out-Null
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" /Q installer.iss
$d = "$env:USERPROFILE\Downloads"
Remove-Item "$d\Veil-*-portable.zip", "$d\VeilInstaller.exe", "$d\Veil\Veil_old*.exe" -ErrorAction SilentlyContinue
Copy-Item installer_out\VeilInstaller.exe $d
Compress-Archive -Path dist_dir\Veil -DestinationPath "$d\Veil-$ver-portable.zip" -Force
New-Item -ItemType Directory -Force "$d\Veil" | Out-Null
try { Copy-Item dist\Veil.exe "$d\Veil\Veil.exe" -Force }
catch { Rename-Item "$d\Veil\Veil.exe" "Veil_old.exe"; Copy-Item dist\Veil.exe "$d\Veil\Veil.exe" }
"Veil $ver released to $d"

# Publish: .\release.ps1 -Publish "what changed"  -> GitHub release vX.Y.Z with installer + zip
if ($args.Count -ge 2 -and $args[0] -eq "-Publish") {
  $gh = "C:\Program Files\GitHub CLI\gh.exe"
  & $gh release create "v$ver" "installer_out\VeilInstaller.exe" "$d\Veil-$ver-portable.zip" --title "Veil $ver" --notes $args[1]
}
