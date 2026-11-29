// Only public website files go into the Pages artifact.
const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '..');
const dist = path.join(root, 'dist');
fs.mkdirSync(path.join(root, 'assets/vendor'), {recursive: true});
fs.copyFileSync(path.join(root, 'node_modules/lucide/dist/umd/lucide.min.js'), path.join(root, 'assets/vendor/lucide.min.js'));
fs.copyFileSync(path.join(root, 'node_modules/lucide/LICENSE'), path.join(root, 'assets/vendor/lucide.LICENSE'));
fs.rmSync(dist, {recursive: true, force: true});
fs.mkdirSync(dist);
for (const file of ['index.html', 'privacy.html', 'terms.html', '404.html', 'favicon.ico', 'robots.txt', 'sitemap.xml', 'Zettai_White_Paper.pdf', 'ZettEngine_CXL_PitchDeck_v1.pdf']) {
  fs.copyFileSync(path.join(root, file), path.join(dist, file));
}
for (const directory of ['agent-api', 'forum', 'lease', 'login', 'portal']) {
  fs.mkdirSync(path.join(dist, directory));
  fs.copyFileSync(path.join(root, directory, 'index.html'), path.join(dist, directory, 'index.html'));
}
fs.cpSync(path.join(root, 'assets'), path.join(dist, 'assets'), {recursive: true});
fs.writeFileSync(path.join(dist, '.nojekyll'), '');
console.log('Built static website in dist/ (no API source, databases, or backups).');
