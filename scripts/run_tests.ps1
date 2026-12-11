<#
.SYNOPSIS
    Runs the unit tests under cdb, so a native crash prints its stack.

.DESCRIPTION
    Used by CI and the release workflow on Windows runners, which include cdb with the Windows
    SDK. Passes only if unittest reports OK.
#>
$cdb = "${env:ProgramFiles(x86)}\Windows Kits\10\Debuggers\x64\cdb.exe"
$log = Join-Path $env:RUNNER_TEMP 'unittest.log'
# Debug output is dropped. An access violation prints the stack and is handed on; if nothing
# handles it, the stack, registers and the objects they point to are printed.
$commands = 'sxi out; sxe -c ".echo NATIVE EXCEPTION; kn 40; gn" -c2 ".echo NATIVE CRASH; kn 60; r; dps @rcx L4; dps @rbx L4; dps @rdi L4; dps @rsi L4; q" av; g'
$noise = '^ModLoad|NatVis|^\*|^>>>|^ +-|^   \w+ : |^Microsoft \(R\)|^Copyright|search path|^CommandLine|^0:0\d\d> |^\(\w+\.\w+\): Break|^ntdll!LdrpDoDebuggerBreak|int +3$|^Response +Time|^Deferred +srv|^\| |^\+-|^$'
& $cdb -G -c $commands python -X faulthandler -m unittest discover tests -v 2>&1 |
    ForEach-Object { "$_" } | Where-Object { $_ -notmatch $noise } | Tee-Object -FilePath $log
if (-not (Select-String -Path $log -Pattern '^OK( \(.*\))?$' -CaseSensitive -Quiet)) {
    exit 1
}
