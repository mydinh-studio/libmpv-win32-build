// canvas_probe.cjs <server_dir>
// Loads node-canvas from <server_dir>/node_modules the way the YouTube token
// helper does (through jsdom) and proves it renders: shapes, text through
// Pango, PNG and JPEG output. Exits non-zero on any failure.
const path = require('path');
const server = path.resolve(process.argv[2]);
const { createCanvas } = require(path.join(server, 'node_modules', 'canvas'));
const { JSDOM } = require(path.join(server, 'node_modules', 'jsdom'));

const canvas = createCanvas(160, 48);
const ctx = canvas.getContext('2d');
ctx.fillStyle = '#ffffff';
ctx.fillRect(0, 0, 160, 48);
ctx.fillStyle = '#000000';
ctx.font = '28px sans-serif';
ctx.fillText('Save4k', 8, 36);
const width = ctx.measureText('Save4k').width;
const data = ctx.getImageData(0, 0, 160, 48).data;
let ink = 0;
for (let i = 0; i < data.length; i += 4) if (data[i] < 128) ink++;
const png = canvas.toBuffer('image/png');
const jpeg = canvas.toBuffer('image/jpeg');

const dom = new JSDOM('<!DOCTYPE html><canvas width="8" height="8"></canvas>');
const jsdomContext = dom.window.document.querySelector('canvas').getContext('2d');

const result = {
  textWidth: Math.round(width),
  inkPixels: ink,
  png: png.length,
  jpeg: jpeg.length,
  jsdomCanvas: jsdomContext !== null,
};
console.log(JSON.stringify(result));
const ok = width > 40 && ink > 100 && png[1] === 0x50 && jpeg[0] === 0xff &&
  result.jsdomCanvas;
if (!ok) {
  console.error('canvas probe failed');
  process.exit(1);
}
