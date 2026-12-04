'use strict';
// Without an Apple Developer ID the app ships unsigned, and macOS refuses to run
// an unsigned arm64 binary at all ("damaged"). An ad-hoc signature lets it run;
// Gatekeeper still asks once (right click > Open).
const { execFileSync } = require('child_process');
const path = require('path');

exports.default = async (context) => {
  if (context.electronPlatformName !== 'darwin') return;
  const app = path.join(context.appOutDir, `${context.packager.appInfo.productFilename}.app`);
  execFileSync('codesign', ['--force', '--deep', '--sign', '-', app], { stdio: 'inherit' });
};
