param(
  [string]$Python = "",
  [string]$SupercoderRoot = "",
  [string]$DshHome = "",
  [string]$KnowledgeApi = "http://127.0.0.1:8030",
  [string]$KnowledgeIdentity = "",
  [string]$BundleOutput = ""
)

$ErrorActionPreference = "Stop"

function Fail($msg) {
  Write-Host ""
  Write-Host "[ERROR] $msg" -ForegroundColor Red
  exit 1
}

# The demo package root is the parent of dsh-plugin/ when this script is inside
# the demo zip. For a standalone plugin pack, pass -SupercoderRoot.
if (-not $SupercoderRoot) {
  $candidate = Split-Path -Parent $PSScriptRoot
  if (Test-Path (Join-Path $candidate "mcp_server\server.py")) {
    $SupercoderRoot = $candidate
  }
}
if (-not $SupercoderRoot) {
  $SupercoderRoot = Read-Host "Path to the extracted supercoder demo (the folder containing mcp_server\server.py)"
}
$SupercoderRoot = (Resolve-Path -LiteralPath $SupercoderRoot).Path
if (-not (Test-Path (Join-Path $SupercoderRoot "mcp_server\server.py"))) {
  Fail "mcp_server\server.py not found under $SupercoderRoot"
}

if (-not $Python) {
  $candidates = @(
    (Join-Path $HOME "miniconda3\envs\supercoder\python.exe"),
    (Join-Path $HOME "anaconda3\envs\supercoder\python.exe")
  )
  if ($env:CONDA_PREFIX) { $candidates += (Join-Path $env:CONDA_PREFIX "python.exe") }
  foreach ($p in $candidates) {
    if (Test-Path -LiteralPath $p -PathType Leaf) { $Python = $p; break }
  }
}
if (-not $Python) { $Python = Read-Host "Path to the supercoder environment python.exe" }
$Python = (Resolve-Path -LiteralPath $Python).Path
$env:PYTHONUTF8 = "1"
& $Python -c "from mcp.server.mcpserver import MCPServer; import requests"
if ($LASTEXITCODE -ne 0) { Fail "Install requirements.txt first or specify -Python with the supercoder environment." }
$server = Join-Path $SupercoderRoot "mcp_server\server.py"
if (-not (Select-String -LiteralPath $server -SimpleMatch "def feedback_to_raw(" -Quiet)) {
  Fail "This plugin requires feedback_to_raw. Update the complete demo package before installation."
}

if (-not $DshHome) {
  if ($env:DSH_HOME) { $DshHome = $env:DSH_HOME }
  else { $DshHome = Join-Path $HOME ".dsh" }
}

$skillSrc = Join-Path $PSScriptRoot "skill\team-project\SKILL.md"
$bundleSrc = Join-Path $PSScriptRoot "bundle\team-project"
if (-not (Test-Path -LiteralPath $skillSrc)) {
  $skillSrc = Join-Path $PSScriptRoot "skills\team-project\SKILL.md"
  $bundleSrc = Join-Path $PSScriptRoot "team-project"
}
$bundleDir = Join-Path $PSScriptRoot "bundle-built\team-project"
if ($BundleOutput) { $bundleDir = $BundleOutput }
if (-not $KnowledgeIdentity) {
  $KnowledgeIdentity = Join-Path $DshHome "supercoder-team-identity.json"
  if ($KnowledgeApi -ne "http://127.0.0.1:8030") { $KnowledgeIdentity = Join-Path $DshHome "supercoder-knowledge-identity.json" }
}
New-Item -ItemType Directory -Force $bundleDir | Out-Null
$bundleDir = (Resolve-Path -LiteralPath $bundleDir).Path
Copy-Item -LiteralPath (Join-Path $bundleSrc "package.json") -Destination $bundleDir -Force
Copy-Item -LiteralPath (Join-Path $bundleSrc "knowledge.mjs") -Destination $bundleDir -Force
& node (Join-Path $SupercoderRoot "web/build-harness.mjs") (Join-Path $bundleSrc "knowledge.jsx") (Join-Path $bundleDir "client.js")
if ($LASTEXITCODE -ne 0) { Fail "Build knowledge client failed. Install web dependencies first." }
$guard = Join-Path $bundleSrc 'guard.mjs'
if (-not (Test-Path -LiteralPath $guard)) { Fail 'Team Project guard.mjs is missing.' }
# DSH resolves client metadata from the nearest package.json for each loader.
# The preset guard is server-only and must not advertise the parent client.
$guardDir = Join-Path $bundleDir 'server-guard'
New-Item -ItemType Directory -Force $guardDir | Out-Null
[System.IO.File]::WriteAllText(
  (Join-Path $guardDir 'package.json'),
  '{"name":"@local/dsh-team-project-guard","private":true,"type":"module","version":"1.0.0"}',
  [System.Text.UTF8Encoding]::new($false)
)
Copy-Item -LiteralPath $guard -Destination $guardDir -Force
Copy-Item -LiteralPath (Join-Path $bundleSrc 'workspace.mjs') -Destination $guardDir -Force
$guardUri = ([System.Uri]::new((Resolve-Path -LiteralPath (Join-Path $guardDir 'guard.mjs')).Path)).AbsoluteUri
$template = Join-Path $bundleSrc "cordis.patch.yml.template"
$text = [System.IO.File]::ReadAllText($template, [System.Text.Encoding]::UTF8)
$text = $text.Replace("__TEAM_GUARD_URI__", $guardUri.Replace("'", "''"))
$text = $text.Replace("__PYTHON__", $Python.Replace("\", "/").Replace("'", "''"))
$text = $text.Replace("__SUPERCODER_ROOT__", $SupercoderRoot.Replace("\", "/").Replace("'", "''"))
$text = $text.Replace("__KNOWLEDGE_API__", $KnowledgeApi.TrimEnd("/").Replace("'", "''"))
$text = $text.Replace("__KNOWLEDGE_IDENTITY__", $KnowledgeIdentity.Replace("\", "/").Replace("'", "''"))
[System.IO.File]::WriteAllText(
  (Join-Path $bundleDir "cordis.patch.yml"),
  $text,
  [System.Text.UTF8Encoding]::new($false)
)

$checkBundle = Join-Path $PSScriptRoot "check_bundle.mjs"
if (Test-Path -LiteralPath $checkBundle) {
  & node $checkBundle $bundleDir
  if ($LASTEXITCODE -ne 0) { Fail "DSH bundle verification failed." }
}
$skillDir = Join-Path $DshHome "skills\team-project"
New-Item -ItemType Directory -Force $skillDir | Out-Null
$dest = Join-Path $skillDir "SKILL.md"
if ((Test-Path -LiteralPath $dest) -and ((Get-FileHash -LiteralPath $dest).Hash -ne (Get-FileHash -LiteralPath $skillSrc).Hash)) {
  Copy-Item -LiteralPath $dest -Destination "$dest.$([guid]::NewGuid()).bak"
}
Copy-Item -LiteralPath $skillSrc -Destination $dest -Force
Write-Host "DSH plugin prepared." -ForegroundColor Green
Write-Host "  Local login after backend startup (PowerShell):"
Write-Host ('  & "{0}" "{1}" --login' -f $Python, $server)
Write-Host "  Skill:  $skillDir"
Write-Host "  Bundle: $bundleDir"
Write-Host "  Python: $Python"
Write-Host ""
Write-Host "Next steps:" -ForegroundColor Cyan
Write-Host "  1. Start the backend with python run.py."
Write-Host "  2. Open DeepSeek Harness -> Plugins -> Add plugin."
Write-Host "     Choose this local directory:"
Write-Host "       $bundleDir"
Write-Host "  3. Open a normal DSH session. Select knowledge beside the composer."
Write-Host "  4. For the legacy training workflow only, use Team Project."
Write-Host ""
Write-Host "If your DSH has a CLI, you can also run:"
Write-Host "  dsh plugin --profile desktop add `"$bundleDir`""
Write-Host ""
