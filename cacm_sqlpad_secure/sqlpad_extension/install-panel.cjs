const fs = require('fs');
const path = require('path');
const publicDir = process.env.SQLPAD_PUBLIC_DIR || '/usr/app/public';
const scripts = ['cacm-login-config.js','cacm-ai-visibility.js','cacm-login-theme.js','cacm-ai-panel.js'];
let count = 0;
for (const name of ['index.html','index-template.html']) {
  const file=path.join(publicDir,name);
  if(!fs.existsSync(file))continue;
  let html=fs.readFileSync(file,'utf8');
  if(!html.includes('</head>') || !html.includes('</body>'))throw Error(`HTML tidak dikenali: ${file}`);
  // Hapus referensi lama agar urutan script konsisten dan tidak terpasang dua kali.
  for(const script of scripts){
    const escaped=script.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
    html=html.replace(new RegExp(`<script\\b[^>]*\\bsrc=["']/`+escaped+`(?:\\?[^"']*)?["'][^>]*>\\s*</script>`,'gi'),'');
  }
  html=html.replace(/<link\b[^>]*href=["']\/cacm-login-theme\.css(?:\?[^"']*)?["'][^>]*>/gi,'');
  if(!html.includes('id="cacm-auth-initial"')) html=html.replace('</head>',`<style id="cacm-auth-initial">html.cacm-auth-page #cacm-ai-extension,html.cacm-auth-page #cacm-ai-panel{display:none!important}</style><script>if(/^\\/(signin|signup|password-reset|forgot-password|reset-password)(\\/|$)/.test(location.pathname))document.documentElement.classList.add('cacm-auth-page');</script></head>`);
  html=html.replace('</body>',scripts.map(s=>`<script src="/${s}" defer></script>`).join('\n')+'\n</body>');
  fs.writeFileSync(file,html);count++;
}
if(!count)throw Error('Template SQLPad tidak ditemukan; build dihentikan.');
console.log(`Aset CACM terpasang pada ${count} template.`);
