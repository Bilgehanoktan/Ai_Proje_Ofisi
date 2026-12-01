param(
    [Parameter(Mandatory)][ValidateSet('quota','list','status','output','job-status')]
    [string]$Operation,
    [string]$Reference,
    [ValidateSet("kaggle","gpu")][string]$BridgeName = "kaggle"
)
$ErrorActionPreference = 'Stop'
if ($BridgeName -eq 'gpu' -and $Operation -notin @('status','output')) { exit 21 }
$expectedName = 'cmux-' + $BridgeName
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$profileTree = [System.Management.Automation.Language.Parser]::ParseFile(
    $PROFILE.CurrentUserCurrentHost, [ref]$null, [ref]$null)
$wrapper = $profileTree.Find({
    param($node)
    $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and
        $node.Name -in @(('global:' + $expectedName),$expectedName)
}, $true)
if (-not $wrapper) { exit 20 }
$call = $wrapper.Body.Find({
    param($node)
    $node -is [System.Management.Automation.Language.CommandAst] -and
        $node.GetCommandName() -in @('wsl','wsl.exe')
}, $true)
if (-not $call -or $call.CommandElements.Count -ne 8) { exit 20 }
$elements = @($call.CommandElements)
if ($elements[1].Extent.Text -notin @('-d','--distribution') -or
    $elements[3].Extent.Text -notin @('-u','--user') -or
    $elements[5].Extent.Text -ne '--exec' -or
    $elements[7].VariablePath.UserPath -ne 'args') { exit 20 }
$distribution = $elements[2].Value
$linuxUser = $elements[4].Value
$bridge = $elements[6].Value
if ($distribution -notmatch '^[\w.-]+$' -or $linuxUser -notmatch '^[\w.-]+$' -or
    $bridge -notmatch ('^/[\w./-]+/' + $expectedName + '(?:\.sh)?$')) { exit 20 }
$wsl = Join-Path $env:SystemRoot 'System32/wsl.exe'
if ($Operation -eq 'job-status') {
    if ($Reference -notmatch '^[a-z0-9_-]+/[a-z0-9_-]+$') { exit 21 }
    $linuxHome = & $wsl -d $distribution -u $linuxUser --exec /usr/bin/printenv HOME
    if ($LASTEXITCODE -ne 0 -or $linuxHome -notmatch '^/[\w./-]+$') { exit 20 }
    & $wsl -d $distribution -u $linuxUser --exec "$linuxHome/.local/bin/kaggle" kernels status $Reference
} else {
    & $wsl -d $distribution -u $linuxUser --exec $bridge $Operation
}
exit $LASTEXITCODE
