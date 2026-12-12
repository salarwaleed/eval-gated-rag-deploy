# Run every check that can run on a Windows PC (no containers), one PASS,
# FAIL, SKIP or TODO line each. Windows PowerShell 5.1 or later.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\check-local.ps1
#
# Tools come from PATH (scripts\install-tools.ps1 or by hand, versions in
# tools.lock); %USERPROFILE%\.local\bin is added first if it exists.
# Terraform providers and tflint plugins are kept in TF_PLUGIN_CACHE_DIR and
# TFLINT_PLUGIN_DIR, by default folders next to the repo (the AWS provider is
# several hundred MB, the tflint AWS ruleset about 80 MB).
# Logs of each check go to out\check-local\.

$ErrorActionPreference = 'Continue'
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo

$localBin = Join-Path $env:USERPROFILE '.local\bin'
if (Test-Path $localBin) { $env:PATH = "$localBin;$env:PATH" }
if (-not $env:TF_PLUGIN_CACHE_DIR) {
    $env:TF_PLUGIN_CACHE_DIR = Join-Path (Split-Path -Parent $repo) '.terraform-plugin-cache'
}
New-Item -ItemType Directory -Force -Path $env:TF_PLUGIN_CACHE_DIR | Out-Null
if (-not $env:TFLINT_PLUGIN_DIR) {
    $env:TFLINT_PLUGIN_DIR = Join-Path (Split-Path -Parent $repo) '.tflint-plugins'
}
$env:TF_IN_AUTOMATION = '1'
$env:NO_COLOR = '1'

$logDir = Join-Path $repo 'out\check-local'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$script:failed = 0

# Run a script block; it passes when every native command run through `Run`
# exits 0 and the block does not set $script:ok to $false itself.
function Invoke-Check([string]$Name, [scriptblock]$Body) {
    $log = Join-Path $logDir (($Name -replace '[^A-Za-z0-9]+', '-') + '.log')
    $script:ok = $true
    $output = & $Body 2>&1 | Out-String
    Set-Content -Path $log -Value $output -Encoding ASCII
    if ($script:ok) {
        Write-Output "PASS  $Name"
    } else {
        $script:failed++
        Write-Output "FAIL  $Name  (log: $log)"
        ($output -split "`r?`n" | Where-Object { $_.Trim() } | Select-Object -Last 12) | ForEach-Object { Write-Output "      $_" }
    }
}

# Call a native command and record a failure if it exits non-zero. The exit
# code is cleared first, so a command that cannot start (no exit code at all)
# fails instead of reusing an earlier 0.
function Run {
    $global:LASTEXITCODE = $null
    & $args[0] @($args | Select-Object -Skip 1)
    if ($LASTEXITCODE -ne 0) { $script:ok = $false }
}

function Find-GitBash {
    $git = Get-Command git -ErrorAction SilentlyContinue
    if (-not $git) { return $null }
    # git.exe is in <Git>\cmd or <Git>\mingw64\bin; bash.exe is in <Git>\bin.
    $dir = Split-Path -Parent $git.Source
    for ($i = 0; $i -lt 3 -and $dir; $i++) {
        $candidate = Join-Path $dir 'bin\bash.exe'
        if (Test-Path $candidate) { return $candidate }
        $dir = Split-Path -Parent $dir
    }
    return $null
}

Write-Output "check-local: $repo"

Invoke-Check 'ruff' { Run uv run --frozen ruff check .; Run uv run --frozen ruff format --check . }
Invoke-Check 'pytest' { Run uv run --frozen pytest -q }

Invoke-Check 'eval gate passes the default config' {
    Run uv run --frozen python -m ragapi.eval.gate --config eval/configs/default.toml --out eval-results.json
}
# --expect-fail: exit 0 only if the gate ran and rejected the config on
# measured values; a crash or a pass both fail this check.
Invoke-Check 'eval gate rejects the regressed tokenizer' {
    Run uv run --frozen python -m ragapi.eval.gate --config eval/configs/regressed-tokenizer.toml --expect-fail
}

Invoke-Check 'SHA-pin test' {
    Run uv run --no-project python scripts/check_pins.py --self-test
    Run uv run --no-project python scripts/check_pins.py
}

Invoke-Check 'terraform fmt' { Run terraform -chdir=infra/terraform fmt -recursive -check -diff }
foreach ($root in @('bootstrap', 'envs/dev')) {
    Invoke-Check "terraform init/validate/test $root" {
        $dir = "infra/terraform/$root"
        Run terraform "-chdir=$dir" init -backend=false -lockfile=readonly -input=false
        Run terraform "-chdir=$dir" validate
        Run terraform "-chdir=$dir" test
    }
}
Invoke-Check 'tflint' {
    $config = Join-Path $repo 'infra\terraform\.tflint.hcl'
    Push-Location infra/terraform
    try {
        Run tflint --init "--config=$config"
        Run tflint --recursive "--config=$config"
    } finally { Pop-Location }
}

foreach ($overlay in @('kind', 'prod-example')) {
    Invoke-Check "kustomize build | kubeconform -strict ($overlay)" {
        $rendered = Join-Path $logDir "$overlay.yaml"
        kustomize build "deploy/k8s/overlays/$overlay" | Set-Content -Path $rendered -Encoding ASCII
        if ($LASTEXITCODE -ne 0) { $script:ok = $false }
        Run kubeconform -strict -summary -kubernetes-version 1.37.0 $rendered
    }
}

Invoke-Check 'hadolint' { Run hadolint Dockerfile }
Invoke-Check 'actionlint' {
    $files = @(Get-ChildItem .github/workflows/*.yml, examples/workflows/*.yml | ForEach-Object { $_.FullName })
    Run actionlint @files
}
Invoke-Check 'zizmor' {
    $files = @(Get-ChildItem .github/workflows/*.yml, examples/workflows/*.yml | ForEach-Object { $_.FullName })
    Run uv run --frozen zizmor --offline @files
}

$bash = Find-GitBash
if ($bash) {
    Invoke-Check 'shell scripts parse (bash -n), no command tracing' {
        foreach ($f in @(Get-ChildItem scripts/*.sh, scripts/e2e/*.sh)) { Run $bash -n $f.FullName }
        if (Select-String -Path scripts/*.sh, scripts/e2e/*.sh -Pattern '^\s*set\s+-[a-wyz]*x') {
            Write-Output 'command tracing found'; $script:ok = $false
        }
    }
} else {
    Write-Output 'SKIP  shell scripts parse (Git Bash not found)'
}

git rev-parse --verify --quiet HEAD *> $null
if ($LASTEXITCODE -eq 0) {
    Invoke-Check 'gitleaks (history)' { Run gitleaks git --no-banner --redact --exit-code 1 . }
} else {
    Write-Output 'SKIP  gitleaks (no commits yet)'
}

# Trivy 0.77.0 may not be installed or run before 2026-12-15 (14-day age
# rule, tools.lock). After that, mirror the iac job's trivy config step here.
if (Get-Command trivy -ErrorAction SilentlyContinue) {
    Write-Output 'TODO  trivy config: installed; add the iac job''s fail-closed step here'
} else {
    Write-Output 'TODO  trivy config: Trivy not installed (allowed from 2026-12-15)'
}

if ($script:failed -gt 0) {
    Write-Output "check-local: $($script:failed) check(s) FAILED"
    exit 1
}
Write-Output 'check-local: all checks PASS (TODO and SKIP lines are not run)'
exit 0
