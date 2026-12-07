<#
  把 DSH 里安装的 dsh-nx 换成工作区开发版。

  为什么是复制而不是 junction：插件加载器按「外层包 + 内层实体目录」解析依赖 ——
  node_modules\dsh-nx\dsh-nx\lib\ 向上能找到 node_modules\。junction 会把路径跳到
  工作区，链条断开，tools.js 的 import '@deepseek-ai/dsh-tools' 失败，插件
  fiberPhase 变 null，所有 nx_* 工具报 unknown tool。

  用法（先完全退出 DSH 桌面端，并停掉 NX 会话）：
      powershell -ExecutionPolicy Bypass -File .\switch-to-local.ps1 [开发版目录] [profile名]
  参数都可以省略：
      开发版目录  默认 = 本脚本所在目录（也就是这个包自己）
      profile名   默认 = desktop

  回滚：删掉 node_modules\dsh-nx\dsh-nx，把 dsh-nx.profiles-backup 改名回来。
#>
$ErrorActionPreference = 'Stop'

$target = if ($args.Count -ge 1 -and $args[0]) { (Resolve-Path -LiteralPath $args[0]).Path }
          else { $PSScriptRoot }
$profileName = if ($args.Count -ge 2 -and $args[1]) { $args[1] } else { 'desktop' }

$pkgDir  = Join-Path $env:USERPROFILE ('.dsh\profiles\' + $profileName + '\node_modules\dsh-nx')
$inner   = Join-Path $pkgDir 'dsh-nx'
$backup  = Join-Path $pkgDir 'dsh-nx.profiles-backup'

if (-not (Test-Path -LiteralPath $pkgDir)) { throw "profile 里没有 dsh-nx: $pkgDir" }
if (-not (Test-Path -LiteralPath (Join-Path $target 'client.js'))) {
    throw "目标目录不像 dsh-nx 包（缺少 client.js）: $target"
}
if ($target -eq $inner) { "目标就是安装目录本身，无需切换"; exit 0 }

# 已经在用开发版（内容一致）就只报告
function Get-TreeHash($path) {
    $files = Get-ChildItem -LiteralPath $path -Recurse -File -ErrorAction SilentlyContinue |
             Sort-Object FullName
    $sb = New-Object System.Text.StringBuilder
    foreach ($f in $files) {
        $rel = $f.FullName.Substring($path.Length).TrimStart('\')
        $h = (Get-FileHash -LiteralPath $f.FullName -Algorithm SHA256).Hash
        [void]$sb.AppendLine("$rel|$h")
    }
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($sb.ToString())
    $sha = [System.Security.Cryptography.SHA256]::Create()
    return [Convert]::ToBase64String($sha.ComputeHash($bytes))
}

$wantHash = Get-TreeHash $target
if (Test-Path -LiteralPath $inner) {
    $haveHash = Get-TreeHash $inner
    if ($haveHash -eq $wantHash) {
        "安装目录已经是开发版内容（哈希一致），无需切换"
        exit 0
    }
}

# 备份原版（首次才备份，已有备份不覆盖，避免把开发版当原版存进去）
if (-not (Test-Path -LiteralPath $backup)) {
    if (Test-Path -LiteralPath $inner) {
        try {
            Copy-Item -LiteralPath $inner -Destination $backup -Recurse
            "已备份原版 -> dsh-nx.profiles-backup"
        }
        catch {
            $holders = @()
            foreach ($name in 'run_journal', 'ugraf') {
                $procs = Get-Process -Name $name -ErrorAction SilentlyContinue
                if ($procs) { $holders += ("{0}(PID {1})" -f $name, ($procs.Id -join ',')) }
            }
            $hint = if ($holders.Count) {
                "占用进程: $($holders -join '; ')。先停掉 NX 会话（nx_session action=stop，或结束这些进程）再重试。"
            } else {
                "没有发现 NX 进程，请完全退出 DSH 桌面端后再试。"
            }
            throw "备份失败: $($_.Exception.Message)`n$hint"
        }
    }
} else {
    "沿用已有备份 dsh-nx.profiles-backup（不再覆盖）"
}

# 复制开发版内容覆盖安装目录
try {
    if (Test-Path -LiteralPath $inner) {
        Remove-Item -LiteralPath $inner -Recurse -Force
    }
    Copy-Item -LiteralPath $target -Destination $inner -Recurse
}
catch {
    $holders = @()
    foreach ($name in 'run_journal', 'ugraf') {
        $procs = Get-Process -Name $name -ErrorAction SilentlyContinue
        if ($procs) { $holders += ("{0}(PID {1})" -f $name, ($procs.Id -join ',')) }
    }
    $hint = if ($holders.Count) {
        "占用进程: $($holders -join '; ')。先停掉 NX 会话（nx_session action=stop，或结束这些进程）再重试。"
    } else {
        "没有发现 NX 进程，请完全退出 DSH 桌面端后再试。"
    }
    throw "复制失败: $($_.Exception.Message)`n$hint"
}

# 清掉可能残留的 __pycache__，避免 python 版本不一致
$pyc = Join-Path $inner 'python\__pycache__'
if (Test-Path -LiteralPath $pyc) { Remove-Item -LiteralPath $pyc -Recurse -Force -ErrorAction SilentlyContinue }

$ok = Test-Path -LiteralPath (Join-Path $inner 'client.js')
$nowHash = Get-TreeHash $inner
"已改为开发版内容: $inner   (client.js 可见: $ok, 哈希一致: $($nowHash -eq $wantHash))"
"注意：改完代码要重新跑一次本脚本，复制才会同步。"
"现在重新启动 DSH 桌面端即可。"
