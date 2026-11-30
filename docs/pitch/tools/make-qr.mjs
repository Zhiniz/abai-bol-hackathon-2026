// QR-коды для последнего слайда: демо и репозиторий → docs/pitch/assets/qr-*.svg
import QRCode from 'qrcode';
import { writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const ASSETS = resolve(dirname(fileURLToPath(import.meta.url)), '../assets');
const codes = {
  'qr-demo': 'https://zhiniz.github.io/abai-bol-hackathon-2026/',
  'qr-repo': 'https://github.com/Zhiniz/abai-bol-hackathon-2026',
};
for (const [name, url] of Object.entries(codes)) {
  const svg = await QRCode.toString(url, { type: 'svg', margin: 0, errorCorrectionLevel: 'M', color: { dark: '#2a2a20', light: '#00000000' } });
  writeFileSync(`${ASSETS}/${name}.svg`, svg);
  console.log(name, url);
}
