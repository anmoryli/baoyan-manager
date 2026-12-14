# 在已有 Windows 桌面外壳上更新前端、AI 服务和随包配置。
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$ui = "$root\build\win\resources\static"
$config = "$root\build\win\private\ai_api.json"
$stage = "$root\build\win\private\保研全流程管理.exe"
$target = "$root\dist\保研全流程管理.exe"
$payload = "$root\build\win\win-unpacked"
$settings = Get-Content $config -Encoding UTF8 -Raw | ConvertFrom-Json
if (!$settings.api_key -or !$settings.model -or !$settings.base_url) { throw '请先填写随包配置' }

# 每次构建使用独立解包目录，旧缓存不会覆盖本次的模型和服务。
$cache = [guid]::NewGuid().ToString('N')
& "$PSScriptRoot\nsis\makensis.exe" /V2 /INPUTCHARSET UTF8 "/DUIROOT=$ui" "/DUIHASH=$cache" "/DAI_CONFIG=$config" "/DPAYLOAD=$payload" "/DOUTFILE=$stage" "$PSScriptRoot\nsis\installer.nsi"
if ($LASTEXITCODE) { throw '打包失败' }
& "$root\resources\backend\python\python.exe" -c "import sys,zlib,pathlib; b=pathlib.Path(sys.argv[1]).read_bytes(); sys.exit(0 if b[:2]==b'MZ' and zlib.crc32(b[512:-4])==int.from_bytes(b[-4:],'little') else 1)" $stage
if ($LASTEXITCODE) { throw '安装包校验失败' }
if (Test-Path $target) {
    [IO.File]::Replace($stage, $target, "$root\build\win\private\previous-$cache.exe")
} else {
    Move-Item -LiteralPath $stage -Destination $target
}
Write-Output "已生成 $target，解包目录 desktop-$cache"
