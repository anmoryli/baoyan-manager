# 在已有 Windows 桌面外壳上更新前端和学生端服务。
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$ui = "$root\build\win\resources\static"
$stage = "$root\build\win\private\保研全流程管理.exe"
$target = "$root\dist\保研全流程管理.exe"
$payload = "$root\build\win\win-unpacked"

# 每次构建使用独立解包目录，旧缓存不会覆盖本次的模型和服务。
New-Item -ItemType Directory -Path "$root\build\win\private" -Force | Out-Null
$cache = [guid]::NewGuid().ToString('N')
$shellFile = "$root\build\win\private\app-$cache.asar"
& node "$root\electron\pack-shell.cjs" $shellFile
if ($LASTEXITCODE) { throw '桌面外壳构建失败' }
& "$PSScriptRoot\nsis\makensis.exe" /V2 /INPUTCHARSET UTF8 "/DSHELLFILE=$shellFile" "/DUIROOT=$ui" "/DUIHASH=$cache" "/DPAYLOAD=$payload" "/DOUTFILE=$stage" "$PSScriptRoot\nsis\installer.nsi"
if ($LASTEXITCODE) { throw '打包失败' }
& "$root\resources\backend\python\python.exe" -c "import sys,zlib,pathlib; b=pathlib.Path(sys.argv[1]).read_bytes(); sys.exit(0 if b[:2]==b'MZ' and zlib.crc32(b[512:-4])==int.from_bytes(b[-4:],'little') else 1)" $stage
if ($LASTEXITCODE) { throw '安装包校验失败' }
if (Test-Path $target) {
    [IO.File]::Replace($stage, $target, "$root\build\win\private\previous-$cache.exe")
} else {
    Move-Item -LiteralPath $stage -Destination $target
}
Write-Output "已生成 $target，解包目录 desktop-$cache"
