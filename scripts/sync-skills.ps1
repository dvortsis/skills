#requires -Version 7.0
param([switch]$Offline, [string]$ProfileRoot = $env:USERPROFILE)
$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot
$state = Join-Path $ProfileRoot '.skill-sync'
[void][IO.Directory]::CreateDirectory($state)
$lock = [IO.File]::Open("$state\sync.lock", 'OpenOrCreate', 'ReadWrite', 'None')
$env:GIT_TERMINAL_PROMPT = '0'
$env:GCM_INTERACTIVE = 'never'

function Invoke-SkillGit {
    $result = git -C $repo @args
    if ($LASTEXITCODE) { throw "Git failed: $args" }
    return $result
}

function Ensure-SkillLink([string]$Path, [string]$Target) {
    $existing = Get-Item -Force -LiteralPath $Path -ErrorAction SilentlyContinue
    if ($existing) {
        if ($existing.LinkType -notin 'Junction','SymbolicLink' -or $existing.Target -ne $Target) {
            throw "Conflicting installation at $Path. Existing files preserved."
        }
        return
    }
    [void][IO.Directory]::CreateDirectory((Split-Path $Path))
    New-Item -ItemType Junction -Path $Path -Target $Target | Out-Null
}

try {
    if (!$Offline) {
        if ((Invoke-SkillGit branch --show-current) -ne 'main' -or (Invoke-SkillGit status --porcelain)) {
            throw 'Automatic updates require a clean main checkout.'
        }
        Invoke-SkillGit fetch origin main
        $current = Invoke-SkillGit rev-parse HEAD
        $latest = Invoke-SkillGit rev-parse FETCH_HEAD
        if ($current -ne $latest) {
            Invoke-SkillGit merge-base --is-ancestor $current $latest
            $backup = Join-Path $state "$current.zip"
            Invoke-SkillGit archive --format=zip "--output=$backup" HEAD
            Invoke-SkillGit merge --ff-only $latest
        }
    }
    $config = Get-Content -Raw "$repo\skills-manifest.json" | ConvertFrom-Json
    $catalog = python "$PSScriptRoot\verify-skills.py" --list
    if ($LASTEXITCODE) { throw 'Skill validation failed.' }
    $skills = $catalog | ConvertFrom-Json -AsHashtable
    $shared = Join-Path $ProfileRoot '.agents\skills'
    foreach ($name in $skills.Keys) {
        Ensure-SkillLink "$shared\$name" $skills[$name]
    }
    foreach ($name in (@($skills.Keys) + $config.localOnly | Sort-Object -Unique)) {
        if (!(Test-Path -LiteralPath "$shared\$name\SKILL.md")) { continue }
        foreach ($provider in $config.providers) {
            Ensure-SkillLink "$ProfileRoot\$provider\$name" "$shared\$name"
        }
    }
    python "$PSScriptRoot\verify-skills.py" --verify-links $ProfileRoot
    if ($LASTEXITCODE) { throw 'Skill verification failed.' }
    python "$PSScriptRoot\verify-skills.py" --zip "$repo\dist"
    if ($LASTEXITCODE) { throw 'Skill zip packaging failed.' }
    "$(Get-Date -Format o) OK $(Invoke-SkillGit rev-parse HEAD)" | Add-Content "$state\sync.log"
} catch {
    "$(Get-Date -Format o) ERROR $_" | Add-Content "$state\sync.log"
    throw
} finally {
    $lock.Dispose()
}
