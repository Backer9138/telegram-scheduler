param([Parameter(Mandatory = $true)][string]$Hwnd)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes

if (-not ('TgUiaWin' -as [type])) {
    Add-Type -TypeDefinition @"
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;

public static class TgUiaWin {
    private delegate bool EnumProc(IntPtr h, IntPtr l);
    [DllImport("user32.dll")] private static extern bool EnumWindows(EnumProc p, IntPtr l);
    [DllImport("user32.dll")] private static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);

    public static uint GetPid(IntPtr h) {
        uint p;
        GetWindowThreadProcessId(h, out p);
        return p;
    }

    public static IntPtr[] ProcessWindows(uint pid, IntPtr exclude) {
        var result = new List<IntPtr>();
        EnumWindows((h, l) => {
            if (h == exclude || !IsWindowVisible(h)) return true;
            uint p;
            GetWindowThreadProcessId(h, out p);
            if (p == pid) result.Add(h);
            return true;
        }, IntPtr.Zero);
        return result.ToArray();
    }
}
"@
}

$root = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr][long]$Hwnd)
$condition = [System.Windows.Automation.Condition]::TrueCondition
$scope = [System.Windows.Automation.TreeScope]::Descendants

function Get-RectObject($element) {
    $r = $element.Current.BoundingRectangle
    if ([double]::IsInfinity($r.X) -or [double]::IsNaN($r.X) -or [double]::IsInfinity($r.Y) -or [double]::IsNaN($r.Y)) {
        return @{ x = 0; y = 0; w = 0; h = 0 }
    }
    return @{
        x = [int][math]::Round($r.X)
        y = [int][math]::Round($r.Y)
        w = [int][math]::Round($r.Width)
        h = [int][math]::Round($r.Height)
    }
}

function Send-JsonResponse($obj) {
    $json = $obj | ConvertTo-Json -Compress -Depth 6
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($json)
    # Base64 keeps the bridge ASCII-only regardless of the console code page.
    [Console]::Out.WriteLine('B64:' + [Convert]::ToBase64String($bytes))
    [Console]::Out.Flush()
}

while ($true) {
    $line = [Console]::In.ReadLine()
    if ($null -eq $line) { break }
    if ($line.Trim().Length -eq 0) { continue }
    try {
        $request = $line | ConvertFrom-Json
        $cmd = [string]$request.cmd
        if ($cmd -eq 'close') { break }
        if ($cmd -ne 'snapshot') {
            Send-JsonResponse @{ ok = $false; error = ('unknown cmd: ' + $cmd) }
            continue
        }
        $all = $root.FindAll($scope, $condition)
        $rows = New-Object System.Collections.ArrayList
        $buttons = New-Object System.Collections.ArrayList
        $edits = New-Object System.Collections.ArrayList
        $scheduled = New-Object System.Collections.ArrayList
        $menus = New-Object System.Collections.ArrayList
        foreach ($element in $all) {
            try {
                $controlType = $element.Current.ControlType.ProgrammaticName
                $automationId = [string]$element.Current.AutomationId
                if ($controlType -eq 'ControlType.ListItem') {
                    if ($automationId -match 'Dialogs::InnerWidget') {
                        [void]$rows.Add(@{ name = [string]$element.Current.Name; rect = (Get-RectObject $element) })
                    } elseif ($automationId -match 'ScheduledWidget') {
                        [void]$scheduled.Add(@{ name = [string]$element.Current.Name; rect = (Get-RectObject $element) })
                    }
                } elseif ($controlType -eq 'ControlType.Button') {
                    [void]$buttons.Add(@{ name = [string]$element.Current.Name; rect = (Get-RectObject $element) })
                } elseif ($controlType -eq 'ControlType.MenuItem') {
                    [void]$menus.Add(@{
                        name = [string]$element.Current.Name
                        enabled = [bool]$element.Current.IsEnabled
                        rect = (Get-RectObject $element)
                    })
                } elseif ($controlType -eq 'ControlType.Edit') {
                    $value = ''
                    try {
                        $pattern = $element.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
                        $value = [string]$pattern.Current.Value
                    } catch {
                        $value = ''
                    }
                    [void]$edits.Add(@{
                        name = [string]$element.Current.Name
                        value = $value
                        automationId = $automationId
                        rect = (Get-RectObject $element)
                    })
                }
            } catch {
                # An element can disappear while the tree is walked; skip it.
            }
        }
        # Context menus are separate Qt popup windows, not descendants of the main
        # window. Scan the process's other visible top-level windows for menu items.
        try {
            $procId = [TgUiaWin]::GetPid([IntPtr][long]$Hwnd)
            foreach ($popupHwnd in [TgUiaWin]::ProcessWindows($procId, [IntPtr][long]$Hwnd)) {
                try {
                    $popupRoot = [System.Windows.Automation.AutomationElement]::FromHandle($popupHwnd)
                    $popupAll = $popupRoot.FindAll($scope, $condition)
                    foreach ($pEl in $popupAll) {
                        try {
                            if ($pEl.Current.ControlType.ProgrammaticName -eq 'ControlType.MenuItem') {
                                [void]$menus.Add(@{
                                    name = [string]$pEl.Current.Name
                                    enabled = [bool]$pEl.Current.IsEnabled
                                    rect = (Get-RectObject $pEl)
                                })
                            }
                        } catch {}
                    }
                } catch {}
            }
        } catch {}
        Send-JsonResponse @{
            ok = $true
            rows = @($rows)
            buttons = @($buttons)
            edits = @($edits)
            scheduled = @($scheduled)
            menu_items = @($menus)
        }

    } catch {
        Send-JsonResponse @{ ok = $false; error = $_.Exception.Message }
    }
}
