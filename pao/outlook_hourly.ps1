# Fixed, one-shot AllMail adapter. Private profile/paths enter only from pinned worker settings.
# Never calls SendAndReceive, SyncObject.Start, Send, Quit, UI input or authentication APIs.
$ErrorActionPreference = 'Stop'
$clock = [Diagnostics.Stopwatch]::StartNew()
$outlook = $null; $session = $null; $root = $null
$stage = 'initializing'
function Release-Com($value) {
    if ($null -ne $value -and [Runtime.InteropServices.Marshal]::IsComObject($value)) {
        [void][Runtime.InteropServices.Marshal]::ReleaseComObject($value)
    }
}
function Hash-Text([string]$text) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return ([BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($text)))).Replace('-','').ToLowerInvariant() }
    finally { $sha.Dispose() }
}
function Get-PaoExportFailureCount([object[]]$messages) {
    $counts = New-Object 'System.Collections.Generic.List[int]'
    foreach ($message in $messages) {
        $text = $message.ToString() -replace '[\r\n]+$',''
        $markers = [regex]::Matches($text,'(?i)Finished\.\s*Failures:').Count
        if ($markers -gt 1 -or ($markers -eq 1 -and $text -match '[\r\n]')) { throw 'export_completion_unverified' }
        $match = [regex]::Match($text,'^Finished\.[ \t]*Failures:[ \t]*([0-9]{1,6})(?:\.(?:[ \t]+.*)?|[ \t]*)$')
        if ($match.Success) { $counts.Add([int]$match.Groups[1].Value) }
    }
    if ($counts.Count -ne 1) { throw 'export_completion_unverified' }
    return $counts[0]
}
function Get-PaoOutlookProcess {
    $sid = [Diagnostics.Process]::GetCurrentProcess().SessionId
    $clients = @(Get-Process -Name OUTLOOK -ErrorAction SilentlyContinue | Where-Object { $_.SessionId -eq $sid })
    if ($clients.Count -gt 1 -or ($clients.Count -eq 1 -and $clients[0].Path -ine $env:PAO_HOURLY_OUTLOOK)) {
        throw 'outlook_start_unavailable'
    }
    if ($clients.Count -eq 1) { return $clients[0] }
}
function Connect-PaoOutlook {
    $signature = Get-AuthenticodeSignature -LiteralPath $env:PAO_HOURLY_OUTLOOK
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation') { throw 'outlook_signature_invalid' }
    $profile = $env:PAO_HOURLY_PROFILE
    if ($profile.Contains('"')) { throw 'profile_invalid' }
    if ($null -eq (Get-PaoOutlookProcess)) {
        Start-Process -FilePath $env:PAO_HOURLY_OUTLOOK -ArgumentList @('/profile',('"'+$profile+'"')) -WindowStyle Hidden
    }
    # A hidden Outlook window need not have registered in the Running Object Table.
    # Do not start a second copy or manipulate focus to make it register.
    for ($i = 0; $i -lt 30; $i++) {
        $client = Get-PaoOutlookProcess
        if ($null -ne $client) {
            try { return [Runtime.InteropServices.Marshal]::GetActiveObject('Outlook.Application') } catch {}
            # Hidden clients have no main-window handle. Give a starting client
            # a short grace period, then attach once by the verified class.
            if ($i -ge 2) {
                $app = Open-PaoOutlookCom
                if ($null -eq $app -or (Get-PaoOutlookProcess).Id -ne $client.Id) {
                    Release-Com $app
                    throw 'outlook_start_unavailable'
                }
                return $app
            }
        }
        Start-Sleep -Seconds 1
    }
    throw 'outlook_start_unavailable'
}
function Test-PaoOutlookRegistration([string]$command, [string]$executable) {
    $path = [regex]::Escape($env:PAO_HOURLY_OUTLOOK)
    if (-not $path) { return $false }
    if ($executable -and $executable -ine $env:PAO_HOURLY_OUTLOOK) { return $false }
    # Exact quoted or unquoted executable. No arbitrary trailing switches.
    return $command -imatch ('\A(?:"' + $path + '"|' + $path + ')(?:[ \t]+/automation)?\z')
}
function Open-PaoOutlookCom {
    $clsid = '{0006F03A-0000-0000-C000-000000000046}'
    $key = "CLSID\$clsid"
    if (Test-Path -LiteralPath "HKCU:\Software\Classes\$key") { throw 'outlook_signature_invalid' }
    $server = [Microsoft.Win32.Registry]::ClassesRoot.OpenSubKey("$key\LocalServer32")
    try {
        if ($null -eq $server -or -not (Test-PaoOutlookRegistration ($server.GetValue('')) ($server.GetValue('ServerExecutable')))) {
            throw 'outlook_signature_invalid'
        }
    } finally { if ($null -ne $server) { $server.Dispose() } }
    return [Activator]::CreateInstance([type]::GetTypeFromCLSID([guid]$clsid))
}
try {
    if (-not [Environment]::UserInteractive) { throw 'user_session_required' }
    # Reject a locked/input-unavailable desktop, never bypass it or manipulate focus.
    Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class PaoHourlyDesktop {
 [DllImport("user32.dll")] public static extern IntPtr OpenInputDesktop(uint f,bool i,uint a);
 [DllImport("user32.dll")] public static extern bool CloseDesktop(IntPtr h);
}
'@
    $desktop = [PaoHourlyDesktop]::OpenInputDesktop(0,$false,0x0100)
    if ($desktop -eq [IntPtr]::Zero) { throw 'user_session_required' }
    [void][PaoHourlyDesktop]::CloseDesktop($desktop)
    $outlook = Connect-PaoOutlook
    $stage = 'profile'
    $session = $outlook.GetNamespace('MAPI')
    if ($session.CurrentProfileName -cne $env:PAO_HOURLY_PROFILE -or $session.Offline) { throw 'profile_or_connection_mismatch' }
    $matches = 0
    foreach ($store in $session.Stores) {
        try {
            if ($store.DisplayName -ceq $env:PAO_HOURLY_STORE) {
                $matches++
                if ($matches -eq 1) { $root = $store.GetRootFolder() }
            }
        } finally { Release-Com $store }
    }
    if ($matches -ne 1) { throw 'store_not_unique' }
    $script:snapshotDeadline = [double]$env:PAO_HOURLY_READY
    function Snapshot {
        if ($clock.Elapsed.TotalSeconds -gt $script:snapshotDeadline) { throw 'readiness_timeout' }
        if ($session.Offline -or $session.CurrentProfileName -cne $env:PAO_HOURLY_PROFILE) { throw 'connection_changed' }
        $rows = New-Object 'System.Collections.Generic.Dictionary[string,string]'
        $script:foldersSeen = 0
        function Walk($folder) {
            $script:foldersSeen++
            if ($script:foldersSeen -gt 1024) { throw 'folder_quota' }
            $items = $null; $folders = $null
            try {
                $items = $folder.Items
                if ($items.Count -gt 50000) { throw 'item_quota' }
                for ($i=1; $i -le $items.Count; $i++) {
                    if ($clock.Elapsed.TotalSeconds -gt $script:snapshotDeadline) { throw 'readiness_timeout' }
                    $mail = $null
                    try {
                        $mail = $items.Item($i)
                        if ($mail.Class -ne 43) { continue }
                        if ($mail.DownloadState -ne 1) { throw 'download_incomplete' }
                        $id = Hash-Text ($folder.StoreID+':'+$mail.EntryID)
                        $row = $id+':'+$mail.LastModificationTime.ToUniversalTime().Ticks+':'+$mail.Attachments.Count
                        # Search views can expose the same underlying item more than once.
                        if ($rows.ContainsKey($id)) {
                            if ($rows[$id] -cne $row) { throw 'mail_changed_during_snapshot' }
                        } else {
                            if ($rows.Count -ge 50000) { throw 'item_quota' }
                            $rows.Add($id,$row)
                        }
                    } finally { Release-Com $mail }
                }
                $folders = $folder.Folders
                for ($j=1; $j -le $folders.Count; $j++) {
                    $child = $null
                    try { $child = $folders.Item($j); Walk $child } finally { Release-Com $child }
                }
            } finally { Release-Com $items; Release-Com $folders }
        }
        Walk $root
        $script:expectedIds = @($rows.Keys | Sort-Object)
        return Hash-Text (($rows.Values | Sort-Object) -join "`n")
    }
    $stage = 'readiness'
    $syncStarted = $clock.Elapsed.TotalSeconds
    while ($clock.Elapsed.TotalSeconds - $syncStarted -lt [int]$env:PAO_HOURLY_SYNC) {
        if ($session.Offline -or $session.CurrentProfileName -cne $env:PAO_HOURLY_PROFILE) { throw 'connection_changed' }
        Start-Sleep -Seconds 1
    }
    $stable = $false
    for ($attempt=0; $attempt -lt 3; $attempt++) {
        try {
            $before = Snapshot
            Start-Sleep -Seconds 10
            if ((Snapshot) -ceq $before) { $stable = $true; break }
        } catch {
            if ($_.Exception.Message -notin @('download_incomplete','mail_changed_during_snapshot')) { throw }
            Start-Sleep -Seconds 5
        }
    }
    if (-not $stable) { throw 'local_sync_not_stable' }
    $ready = @{run_id=$env:PAO_HOURLY_RUN;lease_fence=[int]$env:PAO_HOURLY_FENCE;ready=$true} | ConvertTo-Json -Compress
    $readyPath = $env:PAO_HOURLY_PROOF + '.ready'
    [IO.File]::WriteAllText(($readyPath+'.tmp'),$ready,(New-Object Text.UTF8Encoding($false)))
    [IO.File]::Move(($readyPath+'.tmp'),$readyPath)
    # The worker sealed approved bytes before readiness. Deny writes/deletes while invoking.
    $stage = 'export'
    $exportHandle = [IO.File]::Open($env:PAO_HOURLY_SCRIPT,[IO.FileMode]::Open,[IO.FileAccess]::Read,[IO.FileShare]::Read)
    $exportHash = [Security.Cryptography.SHA256]::Create()
    try {
        $actualHash = ([BitConverter]::ToString($exportHash.ComputeHash($exportHandle))).Replace('-','').ToLowerInvariant()
        if ($actualHash -cne $env:PAO_HOURLY_EXPORTER_SHA) { throw 'sealed_exporter_changed' }
        $output = @(& $env:PAO_HOURLY_SCRIPT -Destination $env:PAO_HOURLY_DEST -StoreName $env:PAO_HOURLY_STORE -AllMail 2>&1 6>&1)
    } finally { $exportHash.Dispose(); $exportHandle.Dispose() }
    $failures = Get-PaoExportFailureCount $output
    if ($failures -ne 0) { throw 'export_reported_failures' }
    $stage = 'post_export'
    $script:snapshotDeadline = $clock.Elapsed.TotalSeconds + 120
    if ((Snapshot) -cne $before) { throw 'mail_changed_during_export' }
    $proof = @{run_id=$env:PAO_HOURLY_RUN;lease_fence=[int]$env:PAO_HOURLY_FENCE;export_success=$true;profile_verified=$true;download_coverage=$true;observed_seconds=[int][Math]::Floor($clock.Elapsed.TotalSeconds-$syncStarted);local_snapshot_sha256=$before;coverage='downloaded_local_allmail_snapshot';message_ids=@($script:expectedIds)} | ConvertTo-Json -Compress
    # Local readiness proof, NOT server mailbox freshness, archive acceptance or filing completion.
    $stage = 'proof_write'
    $bytes = [Text.Encoding]::UTF8.GetBytes($proof)
    $stream = [IO.File]::Open($env:PAO_HOURLY_PROOF,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
    try { $stream.Write($bytes,0,$bytes.Length); $stream.Flush($true) } finally { $stream.Dispose() }
    exit 0
} catch {
    # Fixed enums only: never serialize COM errors, exporter output, paths or mail metadata.
    $allowed = @('user_session_required','outlook_signature_invalid','profile_invalid',
        'outlook_start_unavailable','profile_or_connection_mismatch','store_not_unique',
        'connection_changed','folder_quota','item_quota','readiness_timeout',
        'download_incomplete','mail_changed_during_snapshot','local_sync_not_stable',
        'sealed_exporter_changed','export_completion_unverified','export_reported_failures','mail_changed_during_export')
    $code = 'outlook_operation_failed'
    if ($_.Exception.Message -cin $allowed) { $code = $_.Exception.Message }
    $errorClass = $_.Exception.GetType().Name
    if ($errorClass -cnotin @('COMException','IOException','UnauthorizedAccessException',
        'InvalidOperationException','ParameterBindingException','MethodInvocationException','RuntimeException')) { $errorClass = 'Other' }
    $origin = 'unknown'; $errorLine = 0
    if ($_.InvocationInfo.ScriptName -ceq $env:PAO_HOURLY_SCRIPT) { $origin = 'exporter' }
    elseif ($_.InvocationInfo.ScriptName -ceq $PSCommandPath) { $origin = 'adapter' }
    if ($origin -ne 'unknown' -and $_.InvocationInfo.ScriptLineNumber -ge 0 -and $_.InvocationInfo.ScriptLineNumber -le 100000) { $errorLine = [int]$_.InvocationInfo.ScriptLineNumber }
    try {
        $failure = @{run_id=$env:PAO_HOURLY_RUN;lease_fence=[int]$env:PAO_HOURLY_FENCE;stage=$stage;code=$code;error_class=$errorClass;origin=$origin;line=$errorLine} | ConvertTo-Json -Compress
        $failurePath = $env:PAO_HOURLY_PROOF + '.failure'
        [IO.File]::WriteAllText(($failurePath+'.tmp'),$failure,(New-Object Text.UTF8Encoding($false)))
        [IO.File]::Move(($failurePath+'.tmp'),$failurePath)
    } catch {}
    exit 2
}
finally { Release-Com $root; Release-Com $session; Release-Com $outlook }
