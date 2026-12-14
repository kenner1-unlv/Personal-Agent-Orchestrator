# Reviewed local-snapshot adapter. Never calls SendAndReceive/SyncObject.Start or mutates mail.
# Exporter/store/destination arrive only from the pinned private worker configuration.
$ErrorActionPreference = 'Stop'
Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class PaoDesktop {
 [DllImport("user32.dll", SetLastError=true)] public static extern IntPtr OpenInputDesktop(uint f, bool i, uint a);
 [DllImport("user32.dll")] public static extern bool CloseDesktop(IntPtr h);
}
'@
$desktop = [PaoDesktop]::OpenInputDesktop(0, $false, 0x0100)
if ($desktop -eq [IntPtr]::Zero) { throw 'session_unavailable' }
[void][PaoDesktop]::CloseDesktop($desktop)
$outlook = $null; $session = $null; $folder = $null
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
try {
    $outlook = New-Object -ComObject Outlook.Application
    $session = $outlook.GetNamespace('MAPI')
    if ($session.Offline) { throw 'outlook_offline' }
    $matches = 0
    foreach ($store in $session.Stores) {
        try {
            if ($store.DisplayName -eq $env:PAO_WORKER_STORE) {
                $matches++
                if ($matches -eq 1) { $folder = $store.GetDefaultFolder(6) }
            }
        } finally { Release-Com $store }
    }
    if ($matches -ne 1) { throw 'mailbox_not_unique' }
    $cutoff = (Get-Date).AddDays(-[int]$env:PAO_WORKER_DAYS)
    function Snapshot {
        $rows = @(); $items = $null
        try {
            $items = $folder.Items
            # Fail closed on oversized local scope instead of an unbounded mailbox loop.
            if ($items.Count -gt 10000) { throw 'scope_too_large' }
            for ($i = 1; $i -le $items.Count; $i++) {
                $mail = $null
                try {
                    $mail = $items.Item($i)
                    if ($mail.Class -ne 43 -or $mail.ReceivedTime -lt $cutoff) { continue }
                    if ($mail.DownloadState -ne 1) { throw 'download_incomplete' }
                    $rows += ((Hash-Text ($folder.StoreID + ':' + $mail.EntryID)) + ':' +
                        $mail.LastModificationTime.ToUniversalTime().Ticks + ':' + $mail.Attachments.Count)
                } finally { Release-Com $mail }
            }
        } finally { Release-Com $items }
        return @($rows | Sort-Object)
    }
    $before = @(Snapshot)
    & $env:PAO_WORKER_SCRIPT -Destination $env:PAO_WORKER_DEST -StoreName $env:PAO_WORKER_STORE -DaysBack ([int]$env:PAO_WORKER_DAYS)
    $after = @(Snapshot)
    if (($before -join "`n") -cne ($after -join "`n")) { throw 'mail_changed_during_export' }
    $expected = @($before | ForEach-Object { ($_ -split ':')[0] } | Sort-Object)
    $actual = @(Get-ChildItem -LiteralPath $env:PAO_WORKER_DEST -Directory | ForEach-Object {
        if ($_.Name -notmatch '^[a-f0-9]{64}$') { throw 'unexpected_export_directory' }
        $marker = Join-Path $_.FullName 'complete.json'
        $record = Get-Content -LiteralPath $marker -Raw | ConvertFrom-Json
        if ($record.id -cne $_.Name -or -not (Test-Path -LiteralPath (Join-Path $_.FullName 'message.msg')) -or
            -not (Test-Path -LiteralPath (Join-Path $_.FullName 'body.txt'))) { throw 'export_incomplete' }
        foreach ($attachment in $record.attachments) {
            if ([IO.Path]::GetFileName($attachment.file) -cne $attachment.file) { throw 'invalid_attachment_path' }
            $path = Join-Path $_.FullName $attachment.file
            if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant() -cne $attachment.sha256) {
                throw 'attachment_hash_mismatch'
            }
        }
        $_.Name
    } | Sort-Object)
    if (($expected -join "`n") -cne ($actual -join "`n")) { throw 'export_inventory_incomplete' }
    [IO.File]::WriteAllText((Join-Path $env:PAO_WORKER_DEST 'coverage.json'), (@{
        coverage='local_snapshot_only'; downloadedItems=$actual.Count
        inventorySha256=(Hash-Text ($before -join "`n")); serverFreshnessVerified=$false
    } | ConvertTo-Json))
} finally {
    Release-Com $folder
    Release-Com $session
    Release-Com $outlook
}
