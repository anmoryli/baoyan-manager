// Windows 增量打包也要带上最新桌面外壳，文件清单与 builder.yml 保持一致。
const path = require('node:path')
const asar = require('@electron/asar')
const files = ['build', 'build/icon.png', 'vendor', 'vendor/docx-preview.min.js',
  'package.json', 'main.js', 'notice-reader.js', 'preload.js', 'splash.html', 'error.html', 'docx-convert.html']
asar.createPackageFromFiles(__dirname, process.argv[2], files.map(file => path.join(__dirname, file)))
  .catch(error => { console.error('桌面外壳打包失败', error); process.exitCode = 1 })
